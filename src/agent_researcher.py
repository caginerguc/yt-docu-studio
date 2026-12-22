"""Ajan 1 — Baş Araştırmacı.

Akış:
  1. Sinyal topla: Wikipedia'da en çok okunan maddeler (de+en), Google Trends, keşif/arşiv haberleri.
  2. LLM, sinyali "zamansız bir hikâyeye" bağlayan aday konular önerir (koleksiyonlara göre).
  3. Kod filtreler: engel listesi (komplo/nefret anlatıları) ve geçmiş konularla benzerlik.
  4. Aday için Wikipedia kaynak dosyası (>= 3 madde) indirilir.
  5. LLM olguları çıkarır; HER olgu kaynaktan alıntıyla desteklenmek zorundadır ve kod bu alıntıyı
     kaynak metinde doğrular. Doğrulanamayan olgu atılır. Yeterli olgu yoksa sıradaki aday denenir.
"""
from __future__ import annotations

import json
import logging
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Literal

from pydantic import BaseModel

from src import config, history, learning, primary_sources, sources as src_mod, topic_score
from src.grounding import numbers_in, numbers_missing, quote_supported
from src.llm import LLM

log = logging.getLogger("makrokontext.researcher")


# ----------------------------- LLM şemaları -------------------------------- #
class WikiRef(BaseModel):
    lang: str
    title: str


class Candidate(BaseModel):
    topic_id: str
    working_title: str
    collection_id: str
    trend_link: str
    evergreen_reason: str
    wiki_refs: list[WikiRef]
    search_queries: list[str]
    evidence_risk: Literal["low", "medium", "high"]
    viral_score: int
    # Yaygın efsane / herkesin bildiği ama kayıtların çürüttüğü veya karmaşıklaştırdığı versiyon ("Legende vs. Akte").
    # Doluysa senaryo bu yapıyla yazılır (agents_editorial: yapı 'legende'); boşsa normal yapılar.
    legend: str = ""
    # Konu yaklaşan bir yıldönümüne bağlıysa olayın tarihi (GG.AA.YYYY); konu puanında akışla doğrulanır.
    anniversary: str = ""
    # İçeriğe uyan anlatım yapısı (config.STRUCTURES anahtarlarından biri); boşsa yapı koddan seçilir.
    structure: str = ""
    # Ana olayın günü (GG.AA.YYYY), tek bir güne bağlıysa: o günlerin gazete sayfaları aranır (kaynaklarda doğrulanır)
    key_date: str = ""


class CandidateList(BaseModel):
    candidates: list[Candidate]


class FactOut(BaseModel):
    id: str
    claim: str
    source_id: str
    evidence_quote: str
    status: Literal["belegt", "behauptet", "spekulativ"]
    year: str
    # False: olgu konunun kendisini değil genel arka planı anlatıyor (örn. dönem maddesinden "terimi kim icat etti",
    # başka yerdeki bir keşif). Kod bu olguları senaryoya vermez; Tollense videosunda Thomsen 1836 ve Santorini
    # zeytin dalı böyle sızıp 4. perdeyi konudan saptırdı (04.12.2026, çalışma #59).
    on_topic: bool = True


class DossierOut(BaseModel):
    facts: list[FactOut]
    key_figures: list[str]
    open_questions: list[str]
    one_line_hook: str


class FactCorrection(BaseModel):
    """Kaynağın söylediğinden sapan eski olgunun düzeltilmiş hali."""
    fact_id: str
    claim: str
    evidence_quote: str
    status: Literal["belegt", "behauptet", "spekulativ"]


class MoreFactsOut(BaseModel):
    corrections: list[FactCorrection]
    facts: list[FactOut]


class FocusOut(BaseModel):
    """Olgu kimlikleri: core = filmin anlattığı hikâye, side = aynı yerin ya da kişinin başka hikâyeleri."""
    core: list[str]
    side: list[str]


MIN_SALVAGED_MORE = 4       # ek olgu turunda bu kadar tamamlanmış olgu yeter
AUDIT_NEW_FACTS = 20        # ek olgu turunda en az bu kadarı istenir: çıkarılan boş cümlelerin yerini olgu doldursun


def salvage_facts(text: str, schema: type[BaseModel] = DossierOut) -> BaseModel | None:
    """Yarıda kesilen olgu listesi: tamamlanmış olgular kurtarılır; yeterli değilse None. 22.12.2026'da güçlü modelin
    iki yanıtı 19-20 olgudan sonra kesildi, atıldı ve olguları Flash-Lite çıkardı."""
    from pydantic_core import from_json
    try:
        raw = from_json(text, allow_partial=True)
    except ValueError:
        return None
    facts = []
    for f in (raw.get("facts") or [])[:-1] if isinstance(raw, dict) else []:      # sonuncusu yarım olabilir
        try:
            facts.append(FactOut.model_validate(f))
        except ValueError:
            continue
    if len(facts) < (MIN_SALVAGED_MORE if schema is MoreFactsOut else config.MIN_FACTS_PER_VIDEO):
        return None
    if schema is MoreFactsOut:
        fixes = []
        for c in raw.get("corrections") or []:
            try:
                fixes.append(FactCorrection.model_validate(c))
            except ValueError:
                continue
        return MoreFactsOut(corrections=fixes, facts=facts)
    return DossierOut(facts=facts, key_figures=[], open_questions=[], one_line_hook=facts[0].claim)


# ----------------------------- Dosya ---------------------------------------- #
@dataclass
class Dossier:
    candidate: Candidate
    sources: list[src_mod.Source]
    facts: list[FactOut]
    key_figures: list[str] = field(default_factory=list)
    open_questions: list[str] = field(default_factory=list)
    hook: str = ""
    # Olguları güçlü bir model ana maddenin tamamından çıkardı ya da onunla karşılaştırdı mı? Hayırsa üretim günü aynı
    # konu baştan araştırılıp yazılır (main.rebuild_script). Eski kayıtlarda alan yok: hayır sayılır.
    audited: bool = False
    side: list[str] = field(default_factory=list)      # yan olguların kimlikleri (ResearchAgent.focus)

    def corpus(self) -> str:
        """Bütün kaynak metinleri; birincil belgede künyesi de (metinde söylenen belge yılı kaynaksız sayı değildir)."""
        return "\n".join(f"{s.title} {s.meta.get('year', '')}\n{s.text}" if _is_doc(s) else s.text
                         for s in self.sources)

    def to_dict(self) -> dict:
        return {
            "candidate": self.candidate.model_dump(),
            "sources": [{"id": s.id, "lang": s.lang, "title": s.title, "url": s.url, "text": s.text, "kind": _kind(s),
                         "meta": getattr(s, "meta", {})} for s in self.sources],
            "facts": [f.model_dump() for f in self.facts],
            "key_figures": self.key_figures, "open_questions": self.open_questions, "hook": self.hook,
            "audited": self.audited, "side": self.side,
        }

    def save(self, path: Path | None = None) -> Path:
        path = Path(path or (config.CACHE_DIR / "dossier.json"))
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(self.to_dict(), ensure_ascii=False, indent=2), encoding="utf-8")
        return path

    @classmethod
    def load(cls, path: Path) -> "Dossier":
        return cls.from_dict(json.loads(Path(path).read_text(encoding="utf-8")))

    @classmethod
    def from_dict(cls, d: dict) -> "Dossier":
        return cls(
            candidate=Candidate.model_validate(d["candidate"]),
            sources=[src_mod.Source(**s) for s in d["sources"]],
            facts=[FactOut.model_validate(f) for f in d["facts"]],
            key_figures=d.get("key_figures", []), open_questions=d.get("open_questions", []),
            hook=d.get("hook", ""), audited=bool(d.get("audited", False)),
            side=list(d.get("side", [])),
        )


# ----------------------------- Ajan ----------------------------------------- #
_SLUG = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")
_RISK_RANK = {"low": 0, "medium": 1, "high": 2}

SELECT_SYSTEM = f"""You are the chief researcher of {config.CHANNEL_NAME}, a documentary channel for EVERGREEN stories:
hidden history, forgotten scientists, documented secret operations, historic artifacts, financial intrigues.
Today's trend signals are only a springboard: you connect them to a timeless, well-documented story that will
still be watched in five years. You never pick breaking news, never pick conspiracy myths, and never pick
anything whose core claim is not backed by published scholarship or archives. Mystery must come from real,
documented gaps and contradictions, not from invention. The core events of every story ended at least
{config.STORY_MIN_AGE_YEARS} years ago. Never make an ongoing investigation, trial, accusation or suspicion against
a living person the subject, however much it is trending: that is news, not history, and unfair to the person.
Never pick a story whose pull is gruesome detail (torture, mutilation, corpses, abuse, the moment of killing)
rather than a documented question: violence may be part of a story, never its attraction. Never pick a topic that
amounts to health, financial or legal advice (cures, investment tips, what to do in court): the channel tells
history, it does not advise."""

# Güncel konu denetimi (kod seviyesinde): araştırmadan sonra olguların yıllarına bakılır
_ACCUSATION = re.compile(r"verdacht|verdächtig|ermittl|anklage|angeklagt|beschuldig|vorw[uü]rf|vorgeworfen|"
                         r"festgenommen|verhaftet|prozess gegen|suspect|investigat|charged|accused|indicted|"
                         r"arrested|allegation", re.I)


def current_story_reason(facts: list[FactOut], year_now: int | None = None) -> str | None:
    """Konu güncel haber mi? Son RECENT_FACT_YEARS yıla ait olgular, tarihli olguların en az RECENT_SHARE_MAX
    kadarıysa ya da yakın tarihli bir olgu süren bir suçlama/soruşturmadan söz ediyorsa gerekçeyi döndürür."""
    year_now = year_now or config.now_local().year
    cut = year_now - config.RECENT_FACT_YEARS
    dated = [(int(f.year), f) for f in facts if re.fullmatch(r"\d{4}", (f.year or "").strip())]
    recent = [f for y, f in dated if y >= cut]
    if not recent:
        return None
    for f in recent:
        if _ACCUSATION.search(f"{f.claim} {f.evidence_quote}"):
            return f"{f.year}: süren suçlama/soruşturma ({f.claim[:90]})"
    share = len(recent) / len(dated)
    if share >= config.RECENT_SHARE_MAX:
        return f"tarihli olguların %{share * 100:.0f}'i {cut} ve sonrasına ait"
    return None


def _kind(s) -> str:
    return getattr(s, "kind", "wikipedia")


SAME_FACT_OVERLAP = 0.75     # iki olgunun uzun sözcüklerinin bu kadarı ortaksa aynı olgu sayılır


def _words(text: str) -> set[str]:
    return {w[:7] for w in re.findall(r"[^\W_]+", text.lower()) if len(w) >= 4 or w.isdigit()}


def _is_doc(s) -> bool:
    return _kind(s) in src_mod.DOC_KINDS


def prune_documents(srcs: list[src_mod.Source], facts: list[FactOut]) -> list[src_mod.Source]:
    """Doğrulanmış olgusu olmayan belge kaynakda kalmaz (açıklamadaki kaynak listesine de girmez). Wikipedia
    kaynakları eskisi gibi kalır. Kaynak kimlikleri art arda yeniden numaralanır, olgular yeni kimliği gösterir."""
    used = {f.source_id for f in facts}
    keep = [s for s in srcs if not _is_doc(s) or s.id in used]
    for s in srcs:
        if _is_doc(s) and s.id not in used:
            log.info("Belge kullanılmadı (doğrulanmış olgusu yok): %s: %s", s.kind, s.title)
    remap = {s.id: f"S{i}" for i, s in enumerate(keep, 1)}
    for f in facts:
        f.source_id = remap.get(f.source_id, f.source_id)
    for s in keep:
        s.id = remap[s.id]
    return keep


def correct_facts(facts: list[FactOut], fixes: list[FactCorrection], srcs: list[src_mod.Source]) -> dict[str, str]:
    """Kaynaktan sapan olguları yerinde düzeltir. Alıntısı ya da sayısı kaynakta bulunmayan öneri uygulanmaz.
    Dönüş: olgu kimliği -> eski metin."""
    by_id = {f.id: f for f in facts}
    texts = {s.id: s for s in srcs}
    old: dict[str, str] = {}
    for c in fixes:
        f = by_id.get(c.fact_id)
        s = texts.get(f.source_id) if f else None
        claim = " ".join(c.claim.split())
        if not s or not claim or claim == f.claim or f.id in old:
            continue
        if not quote_supported(c.evidence_quote, s.shingle_set()) or numbers_missing(claim, numbers_in(s.text, 1)):
            log.info("Olgu düzeltmesi reddedildi (kaynakta doğrulanamadı): %s: %s", f.id, claim)
            continue
        log.info("Olgu düzeltildi %s: %s -> %s", f.id, f.claim, claim)
        old[f.id] = f.claim
        f.claim, f.evidence_quote, f.status = claim, c.evidence_quote, c.status
    return old


def next_fact_id(facts: list[FactOut]) -> int:
    return 1 + max((int(m.group()) for f in facts if (m := re.search(r"\d+", f.id))), default=0)


def same_fact(claim: str, facts: list[FactOut]) -> FactOut | None:
    """Aynı bilgiyi veren olgu (uzun sözcüklerin SAME_FACT_OVERLAP kadarı ortak); yoksa None."""
    w = _words(claim)
    return next((f for f in facts if (h := _words(f.claim)) and w and len(w & h) / min(len(w), len(h))
                 >= SAME_FACT_OVERLAP), None)


class ResearchAgent:
    def __init__(self, llm: LLM | None = None, lang_code: str | None = None):
        self.llm = llm or LLM()
        self.lang = config.get_lang(lang_code)
        self.scores: dict[str, topic_score.TopicScore] = {}

    # -- 1. sinyaller ------------------------------------------------------- #
    def collect_signals(self) -> dict[str, list]:
        wiki: list[dict] = []
        for project in config.WIKI_PAGEVIEW_PROJECTS:
            for item in src_mod.top_pageviews(project):
                wiki.append({**item, "project": project})
        anniv: list[dict] = []
        if config.TOPIC_SCORING:
            try:
                anniv = topic_score.anniversaries(src_mod.get_json, self.lang.code)
            except Exception as e:  # noqa: BLE001 - yıldönümü sinyali konu seçimini durdurmaz
                log.warning("Yıldönümü akışı okunamadı: %s", " ".join(str(e).split())[:200])
            log.info("Yaklaşan yıldönümleri: %d kayıt", len(anniv))
        return {
            "wiki": wiki,
            "trends": src_mod.google_trends_terms(self.lang),
            "news": src_mod.google_news_titles(self.lang),
            "anniv": anniv,
        }

    # -- 2/3. aday seçimi ---------------------------------------------------- #
    @staticmethod
    def _blocked(text: str) -> str | None:
        low = text.lower()
        return next((b for b in config.TOPIC_BLOCKLIST if b in low), None)

    def _validate_candidates(self, obj: CandidateList) -> None:
        valid_ids = {c["id"] for c in config.COLLECTIONS}
        problems = []
        if not obj.candidates:
            raise ValueError("candidates list is empty")
        for c in obj.candidates:
            if not _SLUG.match(c.topic_id):
                problems.append(f"{c.topic_id!r}: topic_id must be a lowercase-hyphen slug")
            if c.collection_id not in valid_ids:
                problems.append(f"{c.topic_id}: collection_id must be one of {sorted(valid_ids)}")
            if len(c.wiki_refs) < 3:
                problems.append(f"{c.topic_id}: provide at least 3 wiki_refs (main article + related)")
            if c.structure.strip() and c.structure.strip() not in config.STRUCTURES:
                problems.append(f"{c.topic_id}: structure must be one of {sorted(config.STRUCTURES)} or empty")
        if problems:
            raise ValueError("; ".join(problems[:6]))

    def shortlist(self, signals: dict[str, list] | None = None) -> list[Candidate]:
        signals = signals or self.collect_signals()
        recent = history.recent(lang=self.lang.code)
        past = "\n".join(f"- {h.get('topic_id', '')}: {h.get('headline') or h.get('title', '')}" for h in recent[-80:]) \
            or "(none yet)"
        wiki_lines = "\n".join(f"{i + 1}. {w['title']} ({w['project'][:2]}, {w['views']:,} views)"
                               for i, w in enumerate(signals["wiki"][:120])) or "(unavailable)"
        collections = "\n".join(f"- {c['id']}: {c['name']} — {c['brief']}" for c in config.COLLECTIONS)
        structures = "\n".join(f"- {k}: {v}" for k, v in config.STRUCTURES.items())
        anniv = topic_score.anniversary_lines(signals.get("anniv") or [], config.ANNIV_PROMPT_LINES)

        prompt = f"""OUTPUT LANGUAGE for titles/reasons: {self.lang.name}. Wikipedia titles must be exact, real article titles.

COLLECTIONS:
{collections}

TREND SIGNALS
Most-read Wikipedia articles yesterday:
{wiki_lines}
Search trends: {', '.join(signals['trends'][:25]) or '(unavailable)'}
Archive/discovery headlines this week:
{chr(10).join('- ' + t for t in signals['news'][:30]) or '(unavailable)'}
Upcoming anniversaries (in {config.ANNIV_WINDOW_DAYS[0]}-{config.ANNIV_WINDOW_DAYS[1]} days, when the video will be out):
{anniv or '(unavailable)'}

ALREADY COVERED (never repeat or paraphrase these):
{past}

TASK: propose 6 candidate documentaries ({config.TARGET_MINUTES[0]}-{config.TARGET_MINUTES[1]} minutes each). For each: a trend_link explaining which signal
inspired it (a signal may be only loosely related; if no signal fits, say 'evergreen pick'), why it stays
relevant for years, 3-5 wiki_refs (lang 'de' or 'en', exact titles: main article first, then related
articles/people/events), 2-3 search_queries, evidence_risk (low = rich documentation), viral_score 1-100
(curiosity + search demand). Spread candidates across collections. topic_id: lowercase-hyphen slug.
legend: if the topic has a widely believed popular version (a legend, myth or common misconception) that the
documented record contradicts or complicates, state it in one sentence (e.g. 'Einstein fiel in Mathematik durch.');
otherwise an empty string. Never invent a legend: it must be one that sources describe as widespread. Prefer topics
with a real gap between legend and record (the channel's 'Legende vs. Akte' format); at least 2 of the 6 candidates
should have one if the signals allow.
anniversary: if the candidate's core event is one of the UPCOMING ANNIVERSARIES above, its original date as
DD.MM.YYYY (e.g. '12.01.1926'); otherwise an empty string. An anniversary is a bonus for a strong story, never a
reason to pick a weak one.
structure: the narrative structure that fits THIS story's material best (one key, or an empty string if none fits
clearly):
{structures}
key_date: the date of the story's central event as DD.MM.YYYY if it happened on one documented day (e.g.
'16.10.1906'); otherwise an empty string. Never guess: the date must be in the Wikipedia articles.
HISTORY, NOT NEWS: the core events of every candidate ended before {config.now_local().year - config.STORY_MIN_AGE_YEARS}.
A trending person or event may only lead you to an older, closed chapter. No ongoing investigations, trials,
accusations or suspicions against living people.
ADVERTISER-FRIENDLY: no candidate whose draw is gruesome detail (torture, mutilation, corpses, abuse); no health,
financial or legal advice; no topic still in current political dispute."""

        res = self.llm.generate_json(prompt, CandidateList, system=SELECT_SYSTEM, temperature=0.8,
                                     validate=self._validate_candidates, label="shortlist")
        kept: list[Candidate] = []
        for c in res.candidates:
            blob = " ".join([c.topic_id, c.working_title, c.trend_link, c.evergreen_reason,
                             *(r.title for r in c.wiki_refs)])
            hit = self._blocked(blob)
            if hit:
                log.warning("Aday elendi (engel listesi: %s): %s", hit, c.topic_id)
                continue
            dup = history.find_similar(c.topic_id, c.working_title, c.wiki_refs[0].title, recent)
            if dup:
                log.info("Aday elendi (geçmişte benzeri var: %s): %s", dup.get("topic_id"), c.topic_id)
                continue
            kept.append(c)
        kept.sort(key=lambda c: (_RISK_RANK[c.evidence_risk], -c.viral_score))
        if config.TOPIC_SCORING and kept:
            kept = self._score(kept, signals.get("anniv") or [])
        log.info("Kısa liste: %s", [c.topic_id for c in kept])
        return kept

    def _score(self, kept: list[Candidate], anniv: list[dict]) -> list[Candidate]:
        """Ölçülebilir konu puanıyla sıralama (src/topic_score.py). Hata olursa eski sıra korunur."""
        try:
            scored = topic_score.score_candidates(kept, src_mod.get_json, anniv, topic_score.GapChecker.from_uploader())
        except Exception as e:  # noqa: BLE001 - puanlama konu seçimini durdurmaz
            log.warning("Konu puanlama başarısız, eski sıra kullanılıyor: %s", " ".join(str(e).split())[:200])
            return kept
        for _, sc in scored:
            log.info("Konu puanı: %s", sc.line())
        self.scores = {c.topic_id: sc for c, sc in scored}
        return [c for c, _ in scored]

    # -- 4/5. kaynak dosyası ve olgular ------------------------------------- #
    def _gather_sources(self, cand: Candidate) -> list[src_mod.Source]:
        found: list[src_mod.Source] = []
        seen: set[str] = set()

        def add(s: src_mod.Source | None) -> None:
            if s and s.url not in seen and len(found) < 6:
                seen.add(s.url)
                found.append(s)

        for ref in cand.wiki_refs:             # ilk bulunan madde konunun ana maddesi: tamamı okunur
            add(src_mod.resolve_source(ref.lang, ref.title, cand.search_queries,
                                       max_chars=0 if found else config.MAIN_SOURCE_CHARS))
        if len(found) < config.MIN_SOURCES_PER_VIDEO:  # takviye: arama sorguları
            for q in cand.search_queries:
                for lang in dict.fromkeys([self.lang.code, "en"]):
                    for title in src_mod.wiki_search(lang, q, limit=2):
                        add(src_mod.wiki_fetch(lang, title))
        for i, s in enumerate(found, 1):
            s.id = f"S{i}"
        return found

    @staticmethod
    def _source_head(s: src_mod.Source) -> str:
        if _is_doc(s):
            y = s.meta.get("year", "")
            return (f"=== SOURCE {s.id} | PRIMARY DOCUMENT | {s.title}{f' ({y})' if y else ''} | "
                    f"{src_mod.source_label(s.kind, s.lang)} ===")
        return f"=== SOURCE {s.id} | {s.title} ({s.lang}.wikipedia) ==="

    def _extract_facts(self, cand: Candidate, srcs: list[src_mod.Source],
                       known: list[FactOut] | None = None, strong_only: bool = False) -> DossierOut | MoreFactsOut:
        """known verilirse ikinci tur: yalnızca bunlarda olmayan yeni olgular ve kaynaktan sapan olguların düzeltmesi
        istenir. strong_only: Flash-Lite'a düşülmez (hata yükselir)."""
        # gazete sayfası modele verilmez: Fraktur OCR'ından olgu çıkarılmaz, olgusu künyesidir (_newspaper_facts)
        texts = [s for s in srcs if _kind(s) != "newspaper"]
        blocks = "\n\n".join(f"{self._source_head(s)}\n{s.text}" for s in texts)
        doc_rule = ("""
- PRIMARY DOCUMENT sources are original historical texts (a report, letter, law, telegram, speech, a contemporary
  book). Extract 1-4 facts from each: what the document itself says, phrased as the document's statement with its
  date ('Der Abschlussbericht des Untersuchungsausschusses von 1946 hält fest, dass …', 'In der Depesche vom
  13. Juli 1870 heißt es, …'). Such a claim is belegt (the source is the document itself); never turn a document's
  assertion into an unattributed fact. evidence_quote is copied from the document in its own language. '[…]' marks a
  gap between excerpts: never quote across it.""" if any(_is_doc(s) for s in texts) else "")
        legend = (f"\nPOPULAR LEGEND ABOUT THIS TOPIC: {cand.legend}\nIf the sources describe this legend, extract the facts "
                  "that state it (as behauptet: who believes or spread it) and the facts that test it (what the record "
                  "shows).") if cand.legend.strip() else ""
        task = "TASK: extract 24-32 distinct, narratively useful facts about the topic, strictly from the sources above."
        rest = """
- key_figures: main people/institutions; open_questions: only questions that the sources THEMSELVES call unresolved,
  disputed or unknown (never something the sources simply do not mention); an empty list if there is none;
  one_line_hook: the most startling documented moment, as one sentence."""
        if known:
            task = f"""ALREADY EXTRACTED (never repeat any of this, not even in other words):
{chr(10).join(f'- {f.id} | {f.status} | {f.claim}' for f in known)}

TASK 1: extract up to {max(AUDIT_NEW_FACTS, config.FACTS_WANTED + 3 - len(known))} FURTHER facts about the topic, strictly from the sources above, that
the list does not contain. Start with the strongest material the list has missed about the central event: its exact
date, its cause step by step, what people did in the first minutes and hours, what happened to the consequences
(money, waste, victims, decisions). Stay with this story: other episodes of the same place, institution or person that
neither led to it nor follow from it are off topic (on_topic: false). Then look where the first pass did not: what happened before and after, the people around the
main figure and what they did, said or wrote, reactions of the time, single episodes with place and date, money and
quantities, what became of the objects, later examinations. Fewer good facts are better than weak ones.
TASK 2: compare every ALREADY EXTRACTED fact with the sources. If one says something else than the source (for example
money that was only promised is reported as paid, an upper estimate as the measured value, 'most' as 'all'), put it
into corrections: fact_id, the corrected claim, an exact evidence_quote and the status. Leave correct facts out."""
            rest = "\n- corrections: only facts of the list that misstate their source; an empty list if all are right."
        prompt = f"""TOPIC: {cand.working_title}{legend}
OUTPUT LANGUAGE for claim/hook/questions: {self.lang.name} (evidence_quote stays in the source language).

{blocks}

{task}
Rules:
- on_topic: true ONLY if the fact is about THIS story itself (its events, people, places, finds, evidence, scientific
  debate). false if it is general background from a broad overview article (history of an epoch or term, who named
  something, a discovery elsewhere) that the source does not tie directly to this story. Prefer facts from the
  articles that are specifically about the topic; take background from overview articles only if it explains the story.
- id: F1, F2, ... ; source_id: the SOURCE id the fact comes from.
- evidence_quote: an EXACT verbatim excerpt (8-30 words) copied from that source that supports the claim.
  Never paraphrase the quote; it will be machine-checked against the source text.
- status: belegt = the source states it as established fact; behauptet = the source attributes it to someone
  or calls it disputed; spekulativ = the source says possible/unclear/hypothesis.
- year: the 4-digit year if the fact is dated, else an empty string.
- Prefer surprising, concrete, checkable details (names, dates, places, numbers, documents) and contradictions.
- Give each claim everything the source says about it: the full date ('13. Januar 1977', not '1977'), the range
  ('200 bis 400 Kubikmeter', not 'bis zu 400'), who did it, why and how. Never sharpen or soften the source.{doc_rule}{rest}"""
        schema = MoreFactsOut if known else DossierOut
        kw = {"main": config.TASK_MODELS["facts"], "last_resort": () if strong_only else config.LITE_MODELS,
              "waits": config.FACTS_WAITS_S[:1] if known else config.FACTS_WAITS_S}
        return self.llm.generate_json(prompt, schema, temperature=0.2, label="facts-more" if known else "facts",
                                      max_output_tokens=config.FACTS_OUTPUT_TOKENS,
                                      salvage=lambda text: salvage_facts(text, schema), **kw)

    @staticmethod
    def _supported(facts: list[FactOut], srcs: list[src_mod.Source]) -> list[FactOut]:
        """Alıntısı kaynağında gerçekten bulunan olgular."""
        by_id = {s.id: s for s in srcs}
        out: list[FactOut] = []
        for f in facts:
            s = by_id.get(f.source_id)
            if s and quote_supported(f.evidence_quote, s.shingle_set()):
                out.append(f)
            else:
                log.info("Olgu atıldı (alıntı kaynakta doğrulanamadı): %s", f.id)
        return out

    def _more_facts(self, cand: Candidate, srcs: list[src_mod.Source], known: list[FactOut],
                    force: bool = False) -> tuple[list[FactOut], dict[str, str], bool]:
        """Olgu azsa (FACTS_WANTED altı) ya da zayıf modelce çıkarıldıysa (force) aynı kaynaklardan bir istekle yeni
        olgular; eldekiler de kaynakla karşılaştırılır ve sapanlar known içinde düzeltilir. Belgeselin en az 8:30
        olması gerektiği için az olgu dolgu demekti. Hata olursa eldeki olgularla sürer.
        (yeni olgular, düzeltilenlerin eski metni, güçlü model denetledi mi)"""
        if not config.FACTS_WANTED or (len(known) >= config.FACTS_WANTED and not force):
            return [], {}, False
        try:
            out = self._extract_facts(cand, srcs, known, strong_only=True)
        except Exception as e:  # noqa: BLE001 - ek olgu isteğe bağlı
            log.warning("Ek olgu alınamadı, %d olguyla devam ediliyor: %s", len(known), " ".join(str(e).split())[:200])
            return [], {}, False
        fixed = correct_facts(known, getattr(out, "corrections", []), srcs)
        have = [_words(f.claim) for f in known]
        fresh: list[FactOut] = []
        for f in self._supported(out.facts, srcs):
            w = _words(f.claim)
            if not f.on_topic or not w or any(len(w & h) / min(len(w), len(h)) >= SAME_FACT_OVERLAP for h in have if h):
                continue
            have.append(w)
            fresh.append(f)
        log.info("%s: ek olgu turu: %d öneriden %d yeni olgu (toplam %d), %d olgu düzeltildi.", cand.topic_id,
                 len(out.facts), len(fresh), len(known) + len(fresh), len(fixed))
        return fresh, fixed, True

    def focus(self, cand: Candidate, facts: list[FactOut]) -> tuple[list[FactOut], list[FactOut]]:
        """(kalan olgular, kalanların içindeki yan olgular). Uzun maddeden çıkan olgular filmin hikâyesine göre
        ayrılır; yan olgulardan yalnızca FACTS_ENOUGH'a tamamlayacak kadarı kalır. 22.12.2026 denemesinde 1977 kazasını
        anlatan filmin 4. bölümü, tam maddeden gelen 1993-2017 olaylarının dökümüne döndü. Küçük iş: Flash-Lite
        yeter; yapılamazsa bütün olgular kalır."""
        if len(facts) <= config.MIN_FACTS_PER_VIDEO:
            return facts, []
        prompt = f"""A documentary of about 9 minutes tells ONE story.
STORY: {cand.working_title}{f" (key date: {cand.key_date})" if cand.key_date else ""}
WHY IT IS TOLD: {cand.evergreen_reason}

FACTS (id | year | claim), taken from long articles that also tell other stories:
{chr(10).join(f"{i} | {f.year or '-'} | {f.claim}" for i, f in enumerate(facts, 1))}

TASK: sort every id into one of two lists.
- core: this story itself. Its events and people; what led to it (origins, decisions, money, warnings, earlier incidents
  that foreshadow it); its causes; its direct consequences (damage, victims, inquiry, closure, clean-up, costs, what
  finally became of the object or place).
- side: everything else. Other episodes of the same place, institution or person that a viewer of THIS film would not miss:
  later incidents, applications, protests, technical data or politics that neither caused the story nor result from it.
  Put the ones that say most about how the place or debate continued up to today first.
Every id exactly once."""
        try:
            out = self.llm.generate_json(prompt, FocusOut, temperature=0.0, label="focus", main=config.LITE_MODELS,
                                         last_resort=config.TASK_MODELS["facts"], waits=config.LLM_ROUND_WAITS_S[:1])
        except Exception as e:  # noqa: BLE001 - ayıklama isteğe bağlı
            log.warning("Olgular hikâyeye göre ayrılamadı, hepsi kalıyor: %s", " ".join(str(e).split())[:200])
            return facts, []
        by_n = {str(i): f for i, f in enumerate(facts, 1)}
        core = set(out.core)
        side = [by_n[n] for n in dict.fromkeys(out.side) if n in by_n and n not in core]
        room = max(0, config.FACTS_ENOUGH - (len(facts) - len(side)))
        if len(facts) - len(side) < config.MIN_FACTS_PER_VIDEO:
            log.info("Hikâyeye ait olgu az (%d/%d); ayıklama yapılmadı.", len(facts) - len(side), len(facts))
            return facts, []
        dropped = {id(f) for f in side[room:]}
        log.info("%s: hikâyenin olgusu %d, yan olgu %d (%d tanesi çıkarıldı): %s", cand.topic_id,
                 len(facts) - len(side), len(side), len(dropped), "; ".join(f.claim[:60] for f in side[room:]) or "-")
        return [f for f in facts if id(f) not in dropped], side[:room]

    def _documents(self, cand: Candidate, srcs: list[src_mod.Source]) -> list[src_mod.Source]:
        """Birincil belgeler (Wikisource, Internet Archive, Zeitungsportal). Bonus: hata ya da sonuç yoksa boş liste."""
        if not config.PRIMARY_SOURCES:
            return []
        day = primary_sources.parse_key_date(cand.key_date)
        if day and not primary_sources.date_supported(day, [s.text for s in srcs]):
            log.info("%s: anahtar tarih %s Wikipedia kaynaklarında geçmiyor, gazete araması yapılmıyor.",
                     cand.topic_id, cand.key_date)
            day = None
        try:
            return primary_sources.find(cand, srcs, src_mod.get_json, src_mod.get_text, day)
        except Exception as e:  # noqa: BLE001 - belge araması konu seçimini durdurmaz
            log.warning("Birincil kaynak araması başarısız: %s", " ".join(str(e).split())[:200])
            return []

    def _newspaper_facts(self, srcs: list[src_mod.Source]) -> list[FactOut]:
        """Gazete sayfasının tek olgusu künyesidir (gazete, yer, tarih, sayfa, sayfada geçen ad); OCR metni değil."""
        return [FactOut(id=f"N{i}", claim=primary_sources.newspaper_fact_claim(s, self.lang.code), source_id=s.id,
                        evidence_quote=s.text, status="belegt", year=s.meta.get("year", ""), on_topic=True)
                for i, s in enumerate((s for s in srcs if _kind(s) == "newspaper"), 1)]

    def build_dossier(self, cand: Candidate, strong_only: bool = False) -> Dossier | None:
        """strong_only: olguları güçlü model çıkaramazsa Flash-Lite'a düşülmez, hata yükselir (main.rebuild_script)."""
        srcs = self._gather_sources(cand)
        if len(srcs) < config.MIN_SOURCES_PER_VIDEO:
            log.warning("%s: yalnızca %d kaynak bulundu, atlanıyor.", cand.topic_id, len(srcs))
            return None
        srcs += self._documents(cand, srcs)
        for i, s in enumerate(srcs, 1):
            s.id = f"S{i}"
        out = self._extract_facts(cand, srcs, strong_only=strong_only)
        weak = self.llm.last_model in config.LITE_MODELS
        if weak:
            log.warning("%s: olguları son çare model çıkardı (%s); güçlü modelle denetlenecek.", cand.topic_id,
                        self.llm.last_model)
        audited = not weak
        by_id = {s.id: s for s in srcs}
        verified = self._supported(out.facts, srcs)
        log.info("%s: %d/%d olgu doğrulandı.", cand.topic_id, len(verified), len(out.facts))
        verified += [f for f in self._newspaper_facts(srcs) if quote_supported(f.evidence_quote,
                                                                               by_id[f.source_id].shingle_set())]
        off = [f for f in verified if not f.on_topic]
        if off and len(verified) - len(off) >= config.MIN_FACTS_PER_VIDEO:
            verified = [f for f in verified if f.on_topic]
            log.info("%d konu dışı genel arka plan olgusu ayıklandı: %s", len(off),
                     "; ".join(f.claim[:60] for f in off))
        if len(verified) >= config.MIN_FACTS_PER_VIDEO and not current_story_reason(verified):
            fresh, _, checked = self._more_facts(cand, srcs, verified, force=weak)
            verified += fresh
            audited = audited or checked
        why = current_story_reason(verified)
        if why:
            log.warning("Aday elendi (güncel konu, kanal yalnızca kalıcı tarih anlatır: %s): %s", why, cand.topic_id)
            history.add({"topic_id": cand.topic_id, "headline": cand.working_title,
                         "wiki_main": srcs[0].title, "collection": cand.collection_id,
                         "date": config.now_local().isoformat(timespec="seconds"), "language": self.lang.code,
                         "status": "rejected", "reason": f"güncel konu: {why}"})
            return None
        if len(verified) < config.MIN_FACTS_PER_VIDEO:
            return None
        verified, side = self.focus(cand, verified)
        for i, f in enumerate(verified, 1):  # kimlikleri art arda yeniden numaralandır
            f.id = f"F{i}"
        srcs = prune_documents(srcs, verified)
        docs = [s for s in srcs if _is_doc(s)]
        if docs:
            kinds = {s.id: s for s in docs}
            log.info("%s: belge olguları: %d (%s)", cand.topic_id, sum(1 for f in verified if f.source_id in kinds),
                     "; ".join(f"{s.kind}: {s.title} -> {sum(1 for f in verified if f.source_id == s.id)} olgu"
                               for s in docs))
        return Dossier(cand, srcs, verified, out.key_figures, out.open_questions, out.one_line_hook, audited,
                       [f.id for f in side])

    # -- ana akış ------------------------------------------------------------ #
    def run(self) -> Dossier:
        for cand in self.shortlist()[: config.MAX_CANDIDATES_TRIED]:
            log.info("Aday deneniyor: %s", cand.topic_id)
            dossier = self.build_dossier(cand)
            if dossier:
                sc = self.scores.get(cand.topic_id)
                history.add({
                    "topic_id": cand.topic_id, "headline": cand.working_title,
                    "wiki_main": dossier.sources[0].title, "collection": cand.collection_id,
                    "date": config.now_local().isoformat(timespec="seconds"),
                    "language": self.lang.code, "status": "selected",
                    **({"topic_score": sc.as_dict()} if sc else {}),
                    # öğrenen ayarlar: açık / deneme / henüz kapalı (sonradan deneme ile açık karşılaştırılabilsin)
                    "learning": learning.settings().tag,
                    **({"anniversary": cand.anniversary} if cand.anniversary.strip() else {}),
                    **({"documents": [f"{s.kind}: {s.title}" for s in dossier.sources if _is_doc(s)]}
                       if any(_is_doc(s) for s in dossier.sources) else {}),
                })
                dossier.save()
                return dossier
        raise RuntimeError("Hiçbir aday yeterli doğrulanmış kaynak/olguya ulaşamadı.")


if __name__ == "__main__":
    import argparse

    ap = argparse.ArgumentParser(description="Araştırmacıyı tek başına çalıştır")
    ap.add_argument("--lang", default=config.DEFAULT_LANG)
    a = ap.parse_args()
    config.ensure_dirs()
    config.setup_logging()
    d = ResearchAgent(lang_code=a.lang).run()
    print(f"{d.candidate.topic_id}: {len(d.sources)} kaynak, {len(d.facts)} doğrulanmış olgu -> {config.CACHE_DIR / 'dossier.json'}")
