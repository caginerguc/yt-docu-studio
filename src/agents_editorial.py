"""Ajan 2-5 — Yazar ekibi.

  Mimar        : 5 perdelik anlatı planı (video başına değişen anlatı yapısı, şablon izlenimini kırar)
  Başyazar     : perde perde yazar; her cümle kanıt etiketi (belegt/behauptet/spekulativ/ueberleitung) taşır.
                 Mimar ve başyazar yazar zincirindedir (src/llm_writer.py: Gemini 4 Helium); eleştirmen, doğrulayıcı
                 ve lektor metni yazandan farklı bir modelle çalışır (ikinci göz: review_json)
  Eleştirmen   : acımasız puanlama; zayıf cümleler tek istekte onarılır ve yeniden puanlanır (en fazla MAX_REVISIONS
                 tur), en yüksek puanlı sürüm kalır (onarım kötüleştirirse geri dönülür)
  Doğrulayıcı  : kod (sayı/yıl kaynakta var mı) + LLM (yine başka model); desteklenmeyen cümle düzeltilir veya silinir
  Sinematograf : cümle başına kesit planı (stok video / arşiv fotoğrafı / AI görsel)
  SEO          : başlık, kapak metni, etiketler, kaynak listesi
"""
from __future__ import annotations

import copy
import difflib
import json
import logging
import os
import re
import zlib
from collections import Counter
from collections.abc import Callable
from typing import Literal

from pydantic import BaseModel

from src import config, history, learning, packaging, stilbuch
from src.ai_cover import COVER_IMAGE_RULES, device_rules
from src.agent_researcher import Dossier, FactOut, ResearchAgent, next_fact_id, same_fact
from src.grounding import numbers_in, numbers_missing, quote_supported
from src.llm import LLM, LLMError, ask_lite, usage_summary
from src.llm_writer import WriterChain
from src.sources import SOURCE_LABELS, source_label
from src.plan import (GraphicItem, PlanAct, PlanFact, PlanGraphic, PlanSentence, PlanShot, ProductionPlan, SeoPlan,
                      ShortLine, ShortPlan, SourceRef)

log = logging.getLogger("makrokontext.editorial")

CRITIC_PASS = int(os.environ.get("CRITIC_PASS", "8"))   # bu genel puan ve üstü: yayın kalitesi, rewrite yok

Evidence = Literal["belegt", "behauptet", "spekulativ", "widerlegt", "ueberleitung"]
Pause = Literal["none", "short", "long"]
Camera = Literal["zoom_in", "zoom_out", "pan_left_to_right", "pan_right_to_left"]
_RANK = {"belegt": 2, "widerlegt": 2, "behauptet": 1, "spekulativ": 0}

STRUCTURE_VARIANTS = {
    "ermittlung": "INVESTIGATION: the narrator follows the evidence trail like a detective; every act answers one "
                  "question and opens a bigger one.",
    "zeitsprung": "TWO TIMELINES: alternate between the historical moment and its later rediscovery, converging "
                  "at the turning point.",
    "gegenspieler": "RIVAL VIEWPOINTS: tell the central conflict through two opposing figures; the twist reveals what "
                    "each of them did not know.",
    "rueckwaerts": "REVERSE REVEAL: start with the consequence, then step backwards through the causes to the origin.",
    # 14.12.2026: araştırmacı içeriğe göre önerir (config.STRUCTURES); karma yedeğinde yoklar
    "countdown": "COUNTDOWN: the film moves toward one decisive moment. Act 1 names the moment and how much time is "
                 "left; every act brings it closer, marked by the dates and times the FACTS give ('Drei Tage "
                 "vorher.', '6. Juni, 4 Uhr.'); Act 3 reaches the moment, Act 4 its immediate consequences. Use only "
                 "time markers that FACTS contain; never invent an hour or a day.",
    "objekt": "THE OBJECT: one object, document or find carries the film. Act 1 shows it and the question it poses; "
              "the acts follow its biography: who made it and why, what happened to it, how it was found or "
              "re-examined, what it proves and what it cannot prove. Every detail about the object (material, date, "
              "place of discovery, where it is kept today) comes from FACTS.",
    # Kanalın imza formatı (pilot): araştırmacı yaygın bir efsane bulduysa ve olgular onu anlatıyorsa seçilir
    "legende": "LEGEND VS. RECORD: Act 1 opens the file (place, year) and states the legend everybody knows. Act 2 "
               "tells the legend fairly, as a claim (who believes or spread it), never as fact. Act 3 opens the record "
               "and tests the legend against it: ONE central question. Act 4 lays out at most three pieces of "
               "evidence, each introduced by what it is, its date and where it is documented. Act 5 is 'Was wir "
               "nicht wissen'. The mystery comes from the gap between story and evidence, never from invention.",
}
LEGEND_VARIANT = "legende"


def length_targets(lang: str | None = None) -> tuple[int, int, int, float]:
    """(bitmiş senaryoda en az kelime, bütçe alt, bütçe üst, ölçülen kelime/dk): son videoların ölçümünden."""
    wpm = history.video_wpm(lang)
    return (*config.length_words(wpm, history.writer_yield(lang)), wpm)


def word_budget(n_facts: int, lang: str | None = None) -> int:
    """Yazara verilen kelime bütçesi: olgu sayısıyla orantılı, video 8:30 ile 10:00 arasında kalacak şekilde."""
    _, lo, hi, _ = length_targets(lang)
    return max(lo, min(hi, n_facts * config.WORDS_PER_FACT))


def predicted_total_s(words: int, wpm: float) -> float:
    """Kelime sayısından bitmiş videonun tahmini süresi (kapanış dahil)."""
    return words / wpm * 60 + (config.OUTRO_LEN_S if config.OUTRO_ENABLED else 0.0)


def pick_variant(topic_id: str, banned: set[str] | frozenset = frozenset()) -> str:
    """Yedek yapı: dört genel yapıdan konu kimliğine göre sabit biri (son videolarda kullanılanlar hariç).
    Öğrenme açıkken seçim, yapıların öğrenilen çarpanlarıyla ağırlıklıdır (src/learning.py); yine sabit."""
    keys = sorted(k for k in config.GENERAL_STRUCTURES if k not in banned) or sorted(config.GENERAL_STRUCTURES)
    h = zlib.crc32(topic_id.encode())
    weights = learning.structure_weights(keys)
    if not weights:
        return keys[h % len(keys)]
    u = (h % 10007) / 10007 * sum(weights)
    for k, w in zip(keys, weights):
        u -= w
        if u < 0:
            return k
    return keys[-1]


def choose_variant(d: Dossier, recent: list[str]) -> tuple[str, str]:
    """Videonun anlatım yapısı ve gerekçesi. Sıra: efsane olgularda geçiyorsa 'legende'; yoksa araştırmacının
    içeriğe göre önerdiği yapı; yoksa karma yedek. Son STRUCTURE_REPEAT_WINDOW videoda kullanılan yapı seçilmez
    (kanal art arda aynı kalıpla anlatmasın; açılış ritüeli bundan bağımsız, her videoda aynı)."""
    banned = set(recent[-config.STRUCTURE_REPEAT_WINDOW:]) if config.STRUCTURE_REPEAT_WINDOW > 0 else set()
    notes = []
    if legend_supported(d):
        if LEGEND_VARIANT not in banned:
            return LEGEND_VARIANT, "efsane olgularda var"
        notes.append("efsane var ama 'legende' son videolarda kullanıldı")
    want = (getattr(d.candidate, "structure", "") or "").strip()
    if want in STRUCTURE_VARIANTS and want != LEGEND_VARIANT:
        if want not in banned:
            return want, "; ".join(notes + ["araştırmacının önerisi"])
        notes.append(f"önerilen '{want}' son videolarda kullanıldı")
    return pick_variant(d.candidate.topic_id, banned), "; ".join(notes + ["yedek (karma)"])


def legend_supported(d: Dossier) -> bool:
    """'Legende vs. Akte' yalnızca olgular efsaneyi de anlatıyorsa: efsane kaynaklarda yoksa anlatılamaz."""
    legend = (getattr(d.candidate, "legend", "") or "").strip()
    if not legend:
        return False
    st = _content_stems(legend)
    return len(st) >= 2 and any(_overlap(st, _content_stems(f.claim)) >= 0.5 for f in d.facts)


def case_header(arc: "ArcPlan", d: Dossier) -> tuple[str, str]:
    """Açılış kartının yeri ve yılı: yalnızca olgularda geçiyorsa (uydurma yer/yıl kartta görünmesin)."""
    claims = " ".join(f"{f.claim} {f.year}" for f in d.facts)
    year = arc.opening_year.strip()
    year = year if re.fullmatch(r"\d{3,4}", year) and year in claims else ""
    place = " ".join(arc.opening_place.split())[:40]
    words = re.findall(r"[^\W\d_]{3,}", place.lower())
    place = place if words and all(w in claims.lower() for w in words) else ""
    return place, year


# ----------------------------- LLM şemaları -------------------------------- #
class ArcAct(BaseModel):
    act_id: int
    beats: list[str]
    fact_ids: list[str]
    closing_question: str
    turn_fact_id: str = ""       # bölüm 2-4: ortada, o ana kadar duyulanı değiştiren olgu


class ArcPlan(BaseModel):
    working_title: str
    twist_fact_id: str
    acts: list[ArcAct]
    opening_place: str = ""      # açılış kartı: "AKTE 062 · <yer> · <yıl>" (kod olgularda geçtiğini denetler)
    opening_year: str = ""
    title_name: str = ""          # başlıktaki, izleyicinin önce anlaması gereken ad ("Tokyo Rose") ...
    finale_fact_id: str = ""      # filmin son cümlesine saklanan olgu; başka bölümde anlatılmaz
    aphorism_fits: bool = False   # konu, finalden sonra bir aforizmayı taşıyacak kadar ağır
    title_name_fact_id: str = ""  # ... ve onun kim ya da ne olduğunu söyleyen olgu: ilk NAME_WITHIN_S saniyede anlatılır
    first_answer_fact_id: str = ""  # filmin sorusuna cevabın ilk parçası: ilk FIRST_MINUTE_S saniyede anlatılır
    conflict_fact_id: str = ""    # açılıştaki olayın ardındaki çatışma (haksızlık, tehlike): 2. cümle, sorudan ve imzadan önce


class SentenceOut(BaseModel):
    text: str
    evidence: Evidence
    fact_ids: list[str]
    pause_before: Pause


class ActDraft(BaseModel):
    sentences: list[SentenceOut]


class Issue(BaseModel):
    sentence_id: str
    problem: str
    fix: str


class Critique(BaseModel):
    hook_score: int
    pacing_score: int
    clarity_score: int
    originality_score: int
    overall: int
    ending_score: int = 0        # yalnızca son üç cümle
    acts_to_rewrite: list[int]
    issues: list[Issue]
    passing_names: list[str] = []    # adı bir kez geçip bir daha dönmeyen kişiler (kod sayar, sonra görevleriyle anılır)


class FactFlag(BaseModel):
    sentence_id: str
    verdict: Literal["unsupported", "overstated", "contradicted", "repeated"]
    reason: str
    replacement_text: str
    replacement_evidence: Evidence


class FactCheckResult(BaseModel):
    flags: list[FactFlag]


class Correction(BaseModel):
    sentence_id: str
    corrected_text: str


class ProofreadResult(BaseModel):
    corrections: list[Correction]


class SentenceFix(BaseModel):
    sentence_id: str
    action: Literal["rewrite", "cut", "insert_after"]
    text: str
    evidence: Evidence
    fact_ids: list[str]


class RepairResult(BaseModel):
    fixes: list[SentenceFix]


class AphorismIdeas(BaseModel):
    lines: list[str]


class AphorismChoice(BaseModel):
    pick: int           # 1'den başlar; 0: hiçbiri
    reason: str = ""


class OpenAnswer(BaseModel):
    """"Bilinmiyor" diyen cümlenin cevabı kaynakta varsa."""
    sentence_id: str
    source_id: str
    evidence_quote: str
    claim: str
    status: Literal["belegt", "behauptet", "spekulativ"]
    year: str


class OpenAnswers(BaseModel):
    answers: list[OpenAnswer]


class ShortOut(BaseModel):
    sentence_ids: list[str]
    hook_text: str
    title: str
    cover_text: str
    cover_object: str            # kapaktaki nesnenin seçilen cümlelerdeki adı ("Ventildeckel"); kod denetler
    cover_prompt_en: str
    cover_device: str = ""
    cover_place_en: str = ""
    answer_id: str = ""          # hook_text'teki soruyu yanıtlayan cümle


class ShortLineOut(BaseModel):
    text: str
    evidence: Evidence
    fact_ids: list[str]
    picture_id: str


class ShortStoryOut(BaseModel):
    main_point: str              # Short'un tek ana noktası; cümlelerden önce yazılır, buna hizmet etmeyen olgu girmez
    opening_fact: str             # en çarpıcı anın olgusu: ilk cümle bunu anlatır
    conflict_fact: str           # çatışmanın olgusu (kim kime karşı, ne haksızlık, ne tehlikede): ilk 10 saniyede söylenir
    door: str                    # son cümleden sonra akılda kalan, yalnızca belgeselin yanıtladığı soru
    lines: list[ShortLineOut]
    hook_text: str
    title: str
    cover_text: str
    cover_object: str
    cover_prompt_en: str
    cover_device: str = ""
    cover_place_en: str = ""


class PackagingProblem(BaseModel):
    field: Literal["title", "thumbnail_text", "description_intro"]
    problem: str


class PackagingTruth(BaseModel):
    """Başlık, kapak yazısı ve açıklama girişi anlatıma uyuyor mu (ikinci model)."""
    title_claim: str             # yalnızca başlığı okuyan birinin inandığı şey: kim, kime, ne yaptı
    problems: list[PackagingProblem]


class ShortProblem(BaseModel):
    line: str
    problem: str


class ShortFacts(BaseModel):
    problems: list[ShortProblem]
    gives_away: list[str]        # belgeselin sakladığı cevabı ya da sonu söyleyen yerler


class ShortReader(BaseModel):
    """Konuyu bilmeyen izleyici: Short'u bir kez duyunca ne anladı, neyi merak ediyor."""
    who: str
    what_happened: str
    conflict: str                # ilk 10 saniyeden sonra bilinen çatışma; yalnızca yer ve konu biliniyorsa boş
    background: list[str]        # yalnızca açıklayan cümleler: tanım, üyelik, önceki adım
    still_open: str
    just_stops: bool             # son cümle merak bırakmıyor, yalnızca bir sonraki olayı söylüyor
    unclear: list[str]
    understood: bool


class QuestionCheck(BaseModel):
    answered: bool
    sentence_id: str = ""
    better_question: str = ""


class ShotOut(BaseModel):
    source: Literal["stock_video", "archive_photo", "ai_image"]
    stock_query_en: str
    archive_query_en: str
    archive_query_local: str = ""
    archive_subject: str = ""
    ai_prompt_en: str
    camera: Camera


class SentenceShots(BaseModel):
    sentence_id: str
    shots: list[ShotOut]


class ActShots(BaseModel):
    sentences: list[SentenceShots]


class GraphicItemOut(BaseModel):
    key: str
    text: str


class GraphicOut(BaseModel):
    sentence_id: str
    kind: Literal["timeline", "number", "dossier", "versus", "map"]
    title: str
    items: list[GraphicItemOut]
    fact_ids: list[str]
    connect: bool = False


class GraphicsPlan(BaseModel):
    graphics: list[GraphicOut]


class SeoOut(BaseModel):
    title: str
    description_intro: str
    chapter_titles: list[str]
    tags: list[str]
    hashtags: list[str]
    thumbnail_text: str
    thumbnail_tag: str
    thumbnail_object: str        # kapaktaki nesnenin anlatımdaki adı; kod denetler
    thumbnail_prompt_en: str
    thumbnail_device: str = ""
    thumbnail_place_en: str = ""
    music_mood: Literal["tension", "grave", "quiet", "bright"]
    shorts_hook: str
    discussion_question: str = ""


# ----------------------------- Yardımcılar --------------------------------- #
def doc_tag(src) -> str:
    """Belge olgusunun işareti: '[DOK: Investigation of the Pearl Harbor attack … (1946)]'."""
    if src is None or not getattr(src, "is_document", False):
        return ""
    y = (getattr(src, "meta", None) or {}).get("year", "")
    short = (getattr(src, "meta", None) or {}).get("short") or src.title
    return f"  [DOK: {short}{f' ({y})' if y and y not in short else ''}]"


def facts_block(d: Dossier, with_quotes: bool = False) -> str:
    lines = []
    srcs = {s.id: s for s in d.sources}
    for f in d.facts:
        line = f"{f.id} | {f.status} | {f.year or '-'} | {f.claim}{doc_tag(srcs.get(f.source_id))}"
        if with_quotes:
            line += f'  [{f.source_id}: "{f.evidence_quote}"]'
        lines.append(line)
    return "\n".join(lines)


def script_view(acts: list[PlanAct]) -> str:
    out = []
    for a in acts:
        out.append(f"## ACT {a.act_id}: {a.name}")
        for s in a.sentences:
            out.append(f"{s.id} [{s.evidence}|{','.join(s.fact_ids) or '-'}|{s.pause_before}] {s.text}")
    return "\n".join(out)


def renumber(acts: list[PlanAct]) -> None:
    for a in acts:
        for i, s in enumerate(a.sentences):
            s.id, s.act_id = f"A{a.act_id}-{i:02d}", a.act_id


def clean_sentence(text: str) -> str:
    t = " ".join(text.replace("\n", " ").split()).strip(' "«»„“”')
    return t if t and t[-1] in ".!?…" else t + "."


def short_line(text: str) -> str:
    """Short cümlesi ekranda altyazıdır: baştaki „ kesilmez (clean_sentence keserdi), yalnızca eksik nokta eklenir."""
    t = " ".join(text.split())
    return t if t.rstrip("“”\"»")[-1:] in tuple(".!?…") else t + "."


# Tekrar denetimi: aynı olguyu ikinci kez anlatan cümleler (perdeler arası yeniden yazımda sık olur)
_DUP_STOP = frozenset("""der die das den dem des ein eine einer eines einem einen und oder aber doch als auch auf aus
bei mit nach von vom zum zur für über unter durch sich nicht nur noch schon dann wird wurde wurden sind ist war waren
hat hatte haben diese dieser dieses diesem diesen sein seine seiner ihre ihrer the and of to in on for with from that
this was were are is has had have bir ve ile bu bunu için olarak gibi daha çok""".split())
ACT_MIN_SHARE = 0.7        # bölüm taslağı, kelime bütçesinin en az %70'i olmalı; değilse uzatılması istenir
ACT_LENGTH_RETRIES = 2     # kısa taslak için en fazla ek deneme (eleştirmen sonrası yeniden yazımda 1)
MAX_EXTEND_ACTS = 3
COVER_LINE_MAX = 62       # Short kapağındaki cümle (karakter)
SHORT_LINES = (5, 9)      # Short'un kendi hikâyesi: cümle sayısı
SHORT_SENTENCE = (5, 11, 14)      # Short'ta konuşulan bir cümle: hedef aralık ve bir kez geri gönderilen sınır (kelime)
SHORT_OPENING = (10, 22)  # ilk cümle en çok bu kadar kelime; çatışma en geç bu kelimeye kadar (yaklaşık 10. saniye)
SHORT_BACKGROUND = 2      # yalnızca geçmişi ya da bağlamı açıklayan cümle: en çok
_ROYAL = re.compile(r"\b(?=[IVX]+\.)X{0,2}(?:IX|IV|V?I{0,3})\.")      # "Heinrich IV.": ses bunu harf harf okuyabilir
SHORT_REWRITES = 1        # olgu hatası ya da anlaşılmayan yer varsa yeniden yazım
SHORT_EXAMPLE = """1949 wird die Amerikanerin Iva Toguri als Landesverräterin verurteilt.
Sie soll „Tokyo Rose“ sein, Japans Propagandastimme.
Doch „Tokyo Rose“ gab es nie.
So nannten amerikanische Soldaten alle englischsprachigen Sprecherinnen von Radio Tokyo.
Iva Toguri ist nur eine von ihnen.
Trotzdem belasten zwei Hauptzeugen sie vor Gericht. Warum, kommt erst 27 Jahre später heraus."""
# Short'un ekran yazıları ve kapağı (kendi hikâyesi de, seçilmiş cümleler de)
SHORT_PACK_RULES = f"""- hook_text: on-screen text for the first 3 seconds, max 70 characters, a concrete question that one of the Short's
  sentences answers in plain words (it sits on top of the finding, so it frames it: 'Wie viel wusste der BND?'). Never ask
  'Warum …' when the sentences only say how much or when. A question in the title must be answered in the same way.
- title: the Short's title, max 80 characters, truthful, grammatically correct, no hashtags, no ALL-CAPS, no
  clickbait words (schockierend, unglaublich, dunkles Geheimnis, niemand spricht darüber).
- cover_text: the line on the Short's own cover: 4-10 words, max {COVER_LINE_MAX} characters, normal spelling. It makes a stranger
  want to know what happened and is true word for word. If the Short's sentences state a striking figure, open with it
  and its unit, then a colon and the event ('265 Grad heißes Wasser: Der erste tödliche Unfall im AKW'); otherwise a
  concrete contradiction or fact from these sentences. It tells the event of the Short, not the full
  film's theme, without a year (printed below it), without graphic words, and never 'vergessen' or 'verschwiegen'
  unless the script itself shows that.
- cover_object: the thing or place shown on that cover, named exactly as in one of the Short's sentences (one word,
  'Ventildeckel').
- cover_prompt_en: English image prompt for the cover, 1-2 sentences, first sentence = the object and its surroundings:
  {COVER_IMAGE_RULES}
{device_rules("cover_device", "cover_place_en")}
- Timeless: no current year, no 'aktuell', 'jetzt', 'this year'."""
EXTEND_ACTS = (2, 3, 4)   # uzatma gövdede: kanca (1) sıkı kalır, kapanış (5) zaten en çok dolgulu bölüm
LENGTH_ROUNDS = 2         # kısa senaryoda en fazla iki uzatma turu
DUP_OVERLAP = 0.6          # küçük cümlenin içerik köklerinin en az %60'ı öncekiyle aynıysa tekrar sayılır
FACT_DUP_OVERLAP = 0.35    # olguları önceki bölümlerde anlatılmış cümlede daha düşük örtüşme yeter (başka sözcüklerle tekrar)
MAX_REPEAT_CUTS = 8        # doğrulayıcının "tekrar" diye kestiği cümle sınırı (fazlası süreyi eritir)
OPENING_RETRIES = 1        # 1. perde açılış sırası bozuksa (vaat, soru, imza) geri bildirimle bir yeniden yazım
_YEAR = config.now_local().year
# Kalıcı içerik: başlık/kapak/açıklamada güncel yıl ve "şimdi"ye bağlı ifadeler yasak
_DATED = re.compile(rf"\b({_YEAR}|{_YEAR + 1}|aktuell\w*|derzeit|kürzlich|jetzt|dieses jahr|letztes jahr|"
                    rf"this year|last year|latest|currently|recently|bu yıl|geçen yıl|şu an)\b", re.I)
_NUM_TOKEN = re.compile(r"\d+(?:[.,]\d+)*")


def card_fix_ok(old: str, new: str, corpus: str) -> bool:
    """Kanıt kartı metninde yalnızca yazım düzeltmesi kabul edilir: sözcük sayısı ve sayılar aynı kalır, değişen her sözcük
    eskisine çok benzer. Büyük harfle başlayan ve kaynakta aynen geçen sözcük (ad) değiştirilemez."""
    a, b = old.split(), new.split()
    if len(a) != len(b) or _NUM_TOKEN.findall(old) != _NUM_TOKEN.findall(new):
        return False
    for x, y in zip(a, b):
        if x == y:
            continue
        w = x.strip(".,;:!?()'\"„“‚‘")
        if (difflib.SequenceMatcher(None, x, y).ratio() < 0.75
                or w[:1].isupper() and re.search(rf"\b{re.escape(w)}\b", corpus)):
            return False
    return True


def _narration_numbers(acts: list[PlanAct]) -> set[str]:
    """Anlatımda geçen yıl ve sayılar (en az 3 hane): ambalaj yalnızca bunları kullanabilir."""
    return numbers_in(" ".join(s.text for a in acts for s in a.sentences))


def _unbacked_numbers(o: "SeoOut", acts: list[PlanAct]) -> list[str]:
    """Başlık / kapak yazısı / kapak etiketinde geçip videoda hiç söylenmeyen yıl ve sayılar (abartı tıklama tuzağı)."""
    said = " ".join(s.text for a in acts for s in a.sentences)
    return sorted({*numbers_missing(f"{o.title} {o.thumbnail_text} {o.thumbnail_tag}", _narration_numbers(acts)),
                   *cover_numbers_missing(o.thumbnail_text, said)})


def cover_numbers_missing(cover: str, said: str) -> list[str]:
    """Kapak yazısındaki her sayı (tek haneli de) anlatımda rakamla geçmeli: '265 GRAD', '3 METER'."""
    return sorted(numbers_in(cover, min_digits=1) - numbers_in(said, min_digits=1))


_FIGURE = re.compile(r"(?<![\d.,])(?!(?:1\d{3}|20\d{2})\b)\d+(?:[.,]\d+)*(?![\d.,])\s+(?!Uhr)[^\W\d]")
FIGURES_MAX = 24


def figure_lines(sentences: list, limit: int = FIGURES_MAX) -> str:
    """Anlatımın söylediği sayılar (yıl ve gün hariç) cümlesiyle: kapak yazısı için aday."""
    return "\n".join(f"- {s.text}" for s in [s for s in sentences if _FIGURE.search(s.text)][:limit]) or "-"


def object_named(name: str, said: str) -> bool:
    """Kapaktaki nesnenin adı metinde geçiyor mu (çekim eki ve bileşik sözcük payıyla: 'Ventil' ~ 'Ventildeckel').
    Ters yön de sayılır: 'Radiomikrofon' bir 'Mikrofon'dur (26.12.2026: metindeki "Mikrofon" yetmemiş, kapağa konuyla
    ilgisi zayıf bir gemi çıkmıştı). Almancada bileşik sözcüğün türünü son parça söyler, bu yüzden yalnızca son parça."""
    low = said.lower()
    words = [w.lower() for w in re.findall(r"[^\W\d_]{4,}", name or "")]
    if any(w[:max(4, len(w) - 2)] in low for w in words):
        return True
    nouns = {n.lower() for n in re.findall(r"\b[A-ZÄÖÜ][^\W\d_]{4,}", said)}
    return any(w.endswith(n[:len(n) - k]) for w in words for n in nouns for k in range(3) if len(n) - k >= 5)


def _content_stems(text: str) -> set[str]:
    out: set[str] = set()
    for w in re.findall(r"[^\W_][\w-]*", text.lower()):
        if w in _DUP_STOP or (len(w) < 4 and not w.isdigit()):
            continue
        out.add(w[:7])     # kaba kök: zahlte/zahlt, prägte/prägt aynı sayılır
    return out


def _overlap(a: set[str], b: set[str]) -> float:
    return len(a & b) / min(len(a), len(b)) if a and b else 0.0


def _standalone_ritual(text: str, lang: str) -> bool:
    return stilbuch.is_ritual(text, lang) and len(text.split()) <= 5


def repair_opening(sents: list[PlanSentence], lang: str) -> list[str]:
    """1. perde açılışının kodla onarımı: model iki denemede de kurala uymadıysa ya da sonraki adımlar (olgu
    denetimi, lektorat, silmeler) sırayı bozduysa. Yalnızca kanalın imza cümlesi ('Öffnen wir die Akte.') yerine
    konur: ilk cümle olamaz; açılış sorusundan hemen sonra gelir; hiç yoksa eklenir. Olgu ve soru cümlelerinin yeri
    değişmez (bağlamları bozulmasın). Dönüş: yapılan değişikliklerin kısa açıklaması."""
    ritual = stilbuch.RITUAL.get(lang)
    if not ritual or not sents:
        return []
    done: list[str] = []
    # 'Öffnen wir die Akte: Aarau, 1896.' ilk cümleyse imza ayrılır, sahne cümlesi kalır
    first = sents[0]
    if stilbuch.is_ritual(first.text, lang) and not _standalone_ritual(first.text, lang):
        rest = first.text.strip()[len(ritual.rstrip(".")):].lstrip(" .:,;-–—")
        if len(rest.split()) >= 2:
            first.text = clean_sentence(rest[0].upper() + rest[1:])
            done.append("ilk cümledeki imza ayrıldı")

    def target(lst: list[PlanSentence]) -> int:        # açılış sorusunun hemen arkası; soru yoksa ilk cümlenin
        q = next((i for i, x in enumerate(lst[:stilbuch.OPENING_RITUAL_MAX]) if x.text.rstrip().endswith("?")), -1)
        return q + 1 if q >= 0 else 1

    k = next((i for i, x in enumerate(sents) if _standalone_ritual(x.text, lang)), -1)
    if k >= 0:
        want = target(sents[:k] + sents[k + 1:])
        if k == 0 or k < want or k > stilbuch.OPENING_RITUAL_MAX:
            node = sents.pop(k)
            want = min(want, len(sents))
            sents.insert(want, node)
            done.append(f"imza {k}. cümleden {want}. cümleye taşındı")
    elif not any(stilbuch.is_ritual(x.text, lang) for x in sents[:stilbuch.OPENING_RITUAL_MAX + 1]):
        want = min(target(sents), len(sents))
        sents.insert(want, PlanSentence(id="", act_id=sents[0].act_id, text=ritual, evidence="ueberleitung",
                                        fact_ids=[], pause_before="short"))
        done.append(f"imza {want}. cümle olarak eklendi")
    return done


_FULL_DATE = re.compile(r"\b(\d{1,2})\. (\w+) (\d{4})\b")
_LEANS_ON = re.compile(r"\b(?:an diesem|diesen|jenem) (?:Tag|Morgen|Abend)\b|^(?:Dort|Darin|Dabei|Damit|Dadurch|Daraus|Dazu|Danach|Davon|Dies|Diese[mnrs]?|Dessen|Deren)\b")


# "Sehen wir uns als Nächstes die Bauweise an": sıradaki konuyu haber veren boş geçiş (22.12.2026 denemesinde 6 tane).
# Bir belge açılırken söylenen ("Sehen wir uns das Zeugnis genauer an") kanalın üslubudur, sayılmaz.
_ANNOUNCES = re.compile(r"^(?:Sehen|Schauen|Wenden|Betrachten|Kommen) wir\b", re.I)
_DOCUMENT = re.compile(r"akte|bericht|brief|zeug|protokoll|urkunde|dokument|gutachten|foto|karte|tagebuch|urteil|zeitung", re.I)


def script_habits(acts: list[PlanAct]) -> dict[str, str]:
    """Kodla bulunan alışkanlıklar (cümle -> onarım istemindeki İngilizce uyarı): filmde ikiden çok cümleyi açan aynı
    kalıp ('Unklar bleibt'), sıradaki konuyu haber veren geçiş ve kaynağın 'Quelle' diye anılması."""
    out: dict[str, str] = {}
    first: dict[str, int] = {}
    for a in acts:
        for s in a.sentences:
            o = " ".join(s.text.split()[:2])
            first[o] = first.get(o, 0) + 1
            if first[o] > 2:
                out[s.id] = f"'{o} …' already opened {first[o] - 1} sentences of the film -> say it in other words"
            if _ANNOUNCES.match(s.text) and not _DOCUMENT.search(s.text):
                out[s.id] = "only announces the next subject -> cut it, or tell a fact that is NOT USED YET instead"
            if re.search(r"\b(?:Primär)?[Qq]uellen?\b", s.text):
                out[s.id] = "speaks of 'Quelle' -> let the person who saw or wrote it speak, or just tell the fact"
    return out


def drop_repeated_sentences(acts: list[PlanAct]) -> list[str]:
    """Filmde ikinci kez anlatılan cümleleri siler (ilk geçen kalır). Perde başına en az 3 cümle korunur.

    İki kural: (1) sözcükleri büyük ölçüde aynı cümle, (2) yalnızca önceki bölümlerde anlatılmış olgulara dayanıp
    o olguyu anlatan cümleyle belirgin örtüşen cümle: aynı bilginin başka sözcüklerle yeniden anlatılması.
    Aynı bölüm içinde bir olguya birkaç cümle ayrılması doğaldır; kural (2) yalnızca bölümler arası uygulanır.
    Sonraki cümle ona dayanıyorsa ('Dort mussten …') cümle kalır: 21.12.2026 denemesinde Berlin'i anan cümle silinince
    sonraki cümle bir önceki kente (Ferrara) bağlandı. Bölümde anlatılan günü değiştiren tarih cümlesi de kalır:
    22.12.2026 denemesinde 'Es ist der 13. Januar 1977' silinince 'an diesem Tag' 1984'e bağlandı."""
    seen: list[set[str]] = []
    told: dict[str, list[set[str]]] = {}         # olgu -> önceki bölümlerde o olguyu anlatan cümlelerin kökleri
    removed: list[str] = []
    for a in acts:
        here: dict[str, list[set[str]]] = {}
        day = last = None                         # bölümde en son söylenen tam tarih; bir önceki kalan cümlenin kökleri
        for s, after in zip(list(a.sentences), [*a.sentences[1:], None]):
            st = _content_stems(s.text)
            dup = len(st) >= 4 and any(_overlap(st, p) >= DUP_OVERLAP for p in seen if len(p) >= 4)
            if not dup and s.fact_ids and s.evidence != "ueberleitung" and len(st) >= 3 \
                    and all(f in told for f in s.fact_ids):
                dup = any(_overlap(st, p) >= FACT_DUP_OVERLAP for f in s.fact_ids for p in told[f] if len(p) >= 3)
            dates = _FULL_DATE.findall(s.text)
            sets_day = bool(dates) and a.act_id > 1 and dates[-1] != day
            # hemen önceki cümlenin aynısıysa dayanak zaten orada: korunmaz
            twin = last is not None and len(st) >= 4 and _overlap(st, last) >= DUP_OVERLAP
            leans = after is not None and _LEANS_ON.search(after.text) is not None
            if dup and len(a.sentences) > 3 and (twin or not (sets_day or leans)):
                a.sentences.remove(s)
                removed.append(s.id)
            else:
                day, last = dates[-1] if dates else day, st
                seen.append(st)
                for f in s.fact_ids:
                    here.setdefault(f, []).append(st)
        for f, v in here.items():
            told.setdefault(f, []).extend(v)
    renumber(acts)
    return removed


PADDING_MAX_SHARE = 0.45   # bölümde olgusuz (geçiş + kaynaksız tahmin) cümle payı hedefi; fazlası eleştirmene bildirilir


def padding_shares(acts: list[PlanAct]) -> dict[int, float]:
    """Bölüm başına olgu kimliği taşımayan (ueberleitung veya kaynaksız tahmin) cümle payı."""
    out: dict[int, float] = {}
    for a in acts:
        n = len(a.sentences)
        out[a.act_id] = (sum(1 for s in a.sentences if s.evidence == "ueberleitung" or not s.fact_ids) / n) if n else 0.0
    return out


_YEAR_CUE = re.compile(
    r"(?:\b(?:im|seit|bis|ab|um|von|vor|nach|anfang|ende|mitte|jahr|jahre|frühjahr|frühling|sommer|herbst|winter|"
    r"januar|februar|märz|april|mai|juni|juli|august|september|oktober|november|dezember|"
    r"in|since|until|by|year|spring|summer|autumn|fall|january|february|march|june|july|october|december|"
    r"yılında|yılı)\s+|^|\.\s+)(1\d{3}|20\d{2})\b(?!\s*(?:vor\s+christus|v\.\s*chr|bc|bce|m\.?ö\.?))", re.I)
_BC = re.compile(r"vor\s+christus|v\.\s*chr|\bbce?\b|m\.\s*ö\.", re.I)


def _plain_year(raw: str) -> str:
    """'1962-02-10' / 'um 1962' -> '1962'; Christus öncesi, gelecek veya belirsiz -> ''."""
    if not raw or _BC.search(raw) or raw.strip().startswith("-"):
        return ""
    m = re.search(r"\b(1\d{3}|20\d{2})\b", raw)
    return m.group(1) if m and int(m.group(1)) <= _YEAR else ""


def assign_years(acts: list[PlanAct], d: Dossier) -> int:
    """Ekrandaki zaman şeridi için her cümleye anlattığı yılı yazar: önce metindeki yıl (yalnızca 'im 1962',
    'Februar 1962' gibi yıl olduğu açık kalıplar; '1500 Soldaten' sayılmaz), yoksa cümlenin ilk olgusunun yılı.
    Filmde Christus öncesi bir tarih geçiyorsa şerit hiç kullanılmaz (iki yönlü eksen yanıltıcı olur)."""
    sents = [s for a in acts for s in a.sentences]
    if any(_BC.search(s.text) for s in sents) or any(_BC.search(f.year or "") for f in d.facts):
        for s in sents:
            s.year = ""
        return 0
    fyear = {f.id: _plain_year(f.year or "") for f in d.facts}
    n = 0
    for s in sents:
        s.year = ""
        m = _YEAR_CUE.search(s.text)
        if m and int(m.group(1)) <= _YEAR:
            s.year = m.group(1)
        elif s.evidence != "ueberleitung":
            s.year = next((fyear[f] for f in s.fact_ids if fyear.get(f)), "")
        n += bool(s.year)
    return n


def padding_report(acts: list[PlanAct]) -> str:
    sh = padding_shares(acts)
    allsents = [s for a in acts for s in a.sentences]
    total = (sum(1 for s in allsents if s.evidence == "ueberleitung" or not s.fact_ids) / len(allsents)) if allsents else 0
    return "; ".join(f"Act {k}: {round(v * 100)}%" for k, v in sh.items()) + f"; whole script: {round(total * 100)}%"


# lektor bunları rakama çeviriyordu: "die 2 Todesopfer", "zum 1. Mal" (22.12.2026)
_WORD_NUMBERS = re.compile(r"\bbeiden?\b|\b(?:ersten|zweiten|dritten)\s+Mal\b", re.I)


def _fits(text: str) -> bool:
    """Her asıl cümle sert sınırın (config.MAX_SENTENCE_WORDS) altında mı? Düzeltme iki cümle olabilir."""
    return max(stilbuch.word_counts(text) or [0]) <= config.MAX_SENTENCE_WORDS


GRAPHIC_MIN_S = {"timeline": 5.0, "number": 4.0, "dossier": 6.0, "versus": 6.5, "map": 5.5}   # giriş + okuma süresi
MAP_MIN_GAP_DEG = 0.25     # bundan yakın iki yer haritada üst üste düşer: ikincisi atılır


def _short(text: str, limit: int) -> str:
    t = " ".join(text.split()).strip()
    if len(t) <= limit:
        return t
    return t[:limit].rsplit(" ", 1)[0].rstrip(",;:-") + " …"


def apply_graphics(res: "GraphicsPlan", acts: list[PlanAct], d: Dossier, limit: int, geocode=None) -> int:
    """Model önerisini doğrular ve plana işler. Kurallara uymayan grafik atılır (yeniden istenmez):
    yıllar/sayılar olgu listesinde geçmek zorunda, akte notunun metni olgunun kendisidir, harita koordinatları
    modelden değil Wikipedia'dan gelir ve yer adı olgularda ya da senaryoda geçmek zorundadır."""
    if geocode is None:
        from src.sources import wiki_coordinates as geocode
    from src.geo import distance_deg
    facts = {f.id: f for f in d.facts}
    told = " ".join([*(f.claim for f in d.facts), *(s.text for a in acts for s in a.sentences)]).lower()
    src_title = {s.id: f"{SOURCE_LABELS.get(getattr(s, 'kind', 'wikipedia'), 'Wikipedia')} – {s.title}"
                 for s in d.sources}
    order = [s for a in acts for s in a.sentences]
    pos = {s.id: i for i, s in enumerate(order)}
    used_acts: set[int] = set()
    taken: set[str] = set()
    placed: list[tuple[int, PlanSentence, PlanGraphic]] = []
    for g in res.graphics:
        why = ""
        s = order[pos[g.sentence_id]] if g.sentence_id in pos else None
        fids = [f for f in dict.fromkeys(g.fact_ids) if f in facts]
        cited = " ".join(f"{facts[f].claim} {facts[f].year}" for f in fids)
        items: list[GraphicItem] = []
        status = "belegt"
        if s is None:
            why = "bilinmeyen cümle"
        elif s.aphorism:
            why = "aforizma görüntüyle durur"
        elif s.act_id in used_acts or s.id in taken:
            why = "bu perdede zaten grafik var"
        elif s.act_id == 1 and s.id in {x.id for x in acts[0].sentences[:2]}:
            why = "açılış görüntüyle başlamalı"
        elif not fids:
            why = "olgu kimliği yok"
        elif g.kind == "timeline":
            years = {f.year for f in d.facts if f.year} | numbers_in(" ".join(f.claim for f in d.facts), 4)
            ok = [x for x in g.items if re.fullmatch(r"\d{4}", x.key.strip()) and x.key.strip() in years]
            ok = sorted({x.key.strip(): x for x in ok}.values(), key=lambda x: int(x.key))
            if len(ok) < 3:
                why = "zaman çizelgesi için olgularda geçen en az 3 yıl gerekir"
            items = [GraphicItem(key=x.key.strip(), text=_short(x.text, 46)) for x in ok[:5]]
        elif g.kind == "number":
            digits = re.sub(r"\D", "", g.items[0].key) if g.items else ""
            if not digits or digits not in numbers_in(cited, 1):
                why = f"sayı ({digits or '-'}) gösterilen olgularda yok"
            unit, _, cap = (g.items[0].text if g.items else "").partition("|")
            items = [GraphicItem(key=digits, text=f"{_short(unit, 24)}|{_short(cap, 70)}")]
        elif g.kind == "dossier":
            fid = g.items[0].key.strip() if g.items else ""
            fid = fid if fid in facts else fids[0]
            f = facts[fid]
            if len(f.claim) > 260:
                why = "olgu metni karta sığmayacak kadar uzun"
            items, status, fids = [GraphicItem(key=fid, text=f.claim)], f.status, [fid, *[x for x in fids if x != fid]]
        elif g.kind == "versus":
            if len(g.items) != 2:
                why = "karşılaştırma tam 2 sütun ister"
            else:
                items = [GraphicItem(key=_short(x.key, 26), text=_short(x.text, 140)) for x in g.items]
                extra = numbers_missing(" ".join(x.text for x in items), numbers_in(cited, 1))
                if extra:
                    why = f"karşılaştırmada olgularda olmayan sayı var: {extra}"
        elif g.kind == "map":
            coords: list[tuple[float, float]] = []
            for x in g.items[:4]:
                label = _short(x.text or x.key, 26)
                words = [w for w in re.findall(r"[^\W\d_]{4,}", f"{x.key} {label}".lower())]
                if not words or not any(w in told for w in words):
                    log.info("Harita yeri atıldı (anlatıda geçmiyor): %s", x.key)
                    continue
                c = geocode(x.key.strip())
                if c is None:
                    log.info("Harita yeri atıldı (Wikipedia koordinatı yok): %s", x.key)
                    continue
                if any(distance_deg(c, o) < MAP_MIN_GAP_DEG for o in coords):
                    continue
                coords.append(c)
                items.append(GraphicItem(key=label, text=f"{c[0]:.4f},{c[1]:.4f}"))
            if not items:
                why = "haritada gösterilecek doğrulanmış yer kalmadı"
        if why:
            log.info("Grafik atıldı (%s, %s): %s", g.kind, g.sentence_id, why)
            continue
        if g.kind != "dossier":     # grafik, gösterdiği en zayıf olgudan daha kesin görünmemeli
            status = min((facts[f].status for f in fids), key=lambda st: _RANK.get(st, 0))
        srcs = list(dict.fromkeys(src_title[facts[f].source_id] for f in fids if facts[f].source_id in src_title))
        pg = PlanGraphic(kind=g.kind, title=_short(g.title, 36), items=items, fact_ids=fids, status=status,
                         source=" · ".join(srcs[:2]),
                         connect=g.kind == "map" and g.connect and len(items) > 1)
        # Cümle grafiği okutacak kadar uzun değilse sonraki cümlenin süresini de kaplar (aynı perdede)
        est = s.words * 60 / config.WORDS_PER_MINUTE
        nxt = order[pos[s.id] + 1] if pos[s.id] + 1 < len(order) else None
        if est < GRAPHIC_MIN_S[g.kind] and nxt is not None and nxt.act_id == s.act_id and nxt.id not in taken:
            pg.span = 2
            taken.add(nxt.id)
        placed.append((pos[s.id], s, pg))
        used_acts.add(s.act_id)
        taken.add(s.id)
        if len(placed) >= limit:
            break
    for i, (_, s, pg) in enumerate(sorted(placed, key=lambda x: x[0]), 1):
        pg.index = i
        s.graphic = pg
        log.info("Grafik %d: %s @ %s (%s)%s", i, pg.kind, s.id, pg.title, " +1 cümle" if pg.span == 2 else "")
    return len(placed)


def early_sentences(sents: list, within: float | None = None) -> list:
    """İlk within (yoksa NAME_WITHIN_S) saniye içinde başlayan cümleler (konuşma hızına göre)."""
    out, t = [], 0.0
    for s in sents:
        if t >= (within or config.NAME_WITHIN_S):
            break
        out.append(s)
        t += len(s.text.split()) * 60 / config.WORDS_PER_MINUTE + config.SENTENCE_GAP_S
    return out


def place_name_fact(arc: ArcPlan, ids: set[str]) -> None:
    """Başlıktaki adı açıklayan olgu 1. bölüme girer, öbür bölümlerin planından çıkar (her olgu filmde bir kez). Filmin
    dönüm noktası olan olgu yerinde kalır: o zaman yalnızca istemdeki kural geçerlidir."""
    fid = arc.title_name_fact_id.strip()
    first = next((a for a in arc.acts if a.act_id == 1), None)
    if fid not in ids or fid == arc.twist_fact_id or first is None:
        arc.title_name_fact_id = ""
        return
    if fid not in first.fact_ids:
        first.fact_ids.insert(0, fid)
    for a in arc.acts:
        if a is not first and fid in a.fact_ids and len(a.fact_ids) > 1:
            a.fact_ids = [f for f in a.fact_ids if f != fid]


def place_first_answer(arc: ArcPlan, ids: set[str], field: str = "first_answer_fact_id") -> None:
    """Cevabın ilk parçası (ya da çatışma: conflict_fact_id) olan olgu 1. bölüme girer, öbürlerinin planından çıkar. Büyük
    kırılma ve final yerinde kalır."""
    fid = getattr(arc, field).strip()
    first = next((a for a in arc.acts if a.act_id == 1), None)
    if fid not in ids or fid in (arc.twist_fact_id, arc.finale_fact_id) or first is None:
        setattr(arc, field, "")
        return
    setattr(arc, field, fid)
    if fid not in first.fact_ids:
        first.fact_ids.append(fid)
    for a in arc.acts:
        if a is not first and fid in a.fact_ids and len(a.fact_ids) > 1:
            a.fact_ids = [f for f in a.fact_ids if f != fid]


MINUTE_REPEAT = 0.5         # ilk dakikada içerik köklerinin yarısı (en az 3'ü) önceki cümleyle aynıysa tekrar sayılır
_PREHISTORY = re.compile(r"\bVorgeschichte\b")
_RELATIVE = re.compile(r", (?:(?:in|mit|von|zu|nach|aus) )?(?:den|dem|denen|dessen|deren|wo)\b")


def bare_definition(text: str, name: str) -> bool:
    """'Canossa ist eine italienische Burg, …': başlıktaki adı yalnızca tanımlayan kısa cümle; içinde bir şey olmaz."""
    return bool(name) and len(text.split()) <= 12 and not _RELATIVE.search(text) and bool(
        re.match(rf"(?:(?:Der|Die|Das) )?{re.escape(name)} (?:ist|war|sind|waren) (?:ein|eine|einer|der|die|das)\b", text, re.I))


def minute_findings(sents: list, year: str = "", keep: tuple[str, ...] = (), name: str = "") -> dict[int, str]:
    """İlk dakikada olaydan uzaklaşan cümleler (sıra -> İngilizce sorun): aynı bilginin ikinci kez söylenmesi, açılış
    sahnesinden (year) en az iki yıl eskiye dönüş ve ön tarihin haber verilmesi. İlk cümle, sorular, imza ve keep olgularını
    (başlıktaki ad, cevabın ilk parçası) anlatanlar sayılmaz. 30.12.2026: Gundremmingen'de ilk dakikada izleyicinin %64'ü,
    Paganini'de %65'i çıkmıştı; ikisinde de sorudan sonra tekrar ve ön tarih geliyor, cevap 2:41 ve 3:17'de başlıyordu."""
    early = early_sentences(sents, config.FIRST_MINUTE_S)
    stems = [set() if s.text.rstrip().endswith("?") or stilbuch.is_ritual(s.text) else _content_stems(s.text) for s in early]
    ancient = any(_BC.search(s.text) for s in early)
    out: dict[int, str] = {}
    for j, s in enumerate(early):
        if not j or not stems[j]:
            continue
        twin = next((i for i in range(j) if len(stems[i] & stems[j]) >= 3 and _overlap(stems[i], stems[j]) >= MINUTE_REPEAT), None)
        told = _YEAR_CUE.search(s.text)
        if twin is not None:
            out[j] = f"says again what '{early[twin].text}' has just said"
        elif bare_definition(s.text, name):
            out[j] = f"only defines '{name}' while nothing happens"
        elif _PREHISTORY.search(s.text):
            out[j] = "announces the prehistory instead of telling the event"
        elif told and year.isdigit() and not ancient and int(told.group(1)) < int(year) - 1 and not set(keep) & set(s.fact_ids):
            out[j] = f"leaves the event of {year} for its prehistory ({told.group(1)})"
    return out


TURN_ACTS = (2, 3, 4)       # ortasında bir dönüm noktası olan bölümler (2-3 dakika sürerler)


def place_story_facts(arc: ArcPlan, facts: list) -> None:
    """Final olgusu 5. bölümün sonuna saklanır, öbür bölümlerin planından çıkar; ara dönüm noktaları kendi bölümlerinde
    kalır. Uymayan kimlik boşaltılır: o zaman yalnızca istemdeki genel kural geçerlidir, üretim durmaz."""
    status = {f.id: f.status for f in facts}
    acts = {a.act_id: a for a in arc.acts}
    fid = arc.finale_fact_id.strip()
    last = acts.get(5)
    alone = any(a is not last and a.fact_ids == [fid] for a in arc.acts)
    if last is None or alone or status.get(fid) not in ("belegt", "behauptet") or \
            fid in (arc.twist_fact_id, arc.title_name_fact_id):
        fid = ""
    arc.finale_fact_id = fid
    if fid:
        for a in arc.acts:
            a.fact_ids = [f for f in a.fact_ids if f != fid]
        last.fact_ids.append(fid)
    taken = {fid, arc.twist_fact_id, arc.title_name_fact_id, arc.first_answer_fact_id, arc.conflict_fact_id}
    for a in arc.acts:
        turn = a.turn_fact_id.strip()
        elsewhere = any(turn in x.fact_ids for x in arc.acts if x is not a)
        a.turn_fact_id = turn if a.act_id in TURN_ACTS and turn in status and turn not in taken and not elsewhere else ""
        if a.turn_fact_id and turn not in a.fact_ids:
            a.fact_ids.append(turn)


def ending_problems(sents: list, finale: str = "", lang: str = "de") -> list[str]:
    """Filmin son cümlesi: kısa, belgeli bir olgu; soru, "bilinmiyor" ya da olgusuz kapanış değil."""
    if not sents:
        return []
    last = sents[-1]
    out = []
    if last.text.rstrip().endswith("?"):
        out.append("the film ends on a question")
    elif not last.fact_ids or last.evidence in ("ueberleitung", "spekulativ") or stilbuch.is_open_claim(last.text, lang):
        out.append("the film ends on a sentence that tells no documented fact")
    if (n := len(last.text.split())) > config.FINALE_MAX_WORDS:
        out.append(f"the last sentence has {n} words (at most {config.FINALE_MAX_WORDS}): split it, the short part comes last")
    if finale and finale not in last.fact_ids:
        out.append(f"the FINALE fact {finale} is not the last sentence")
    return out


def passing_name(name: str, acts: list[PlanAct], title: str = "") -> bool:
    """Eleştirmenin söylediği kişi gerçekten geçip gidiyor mu: metinde en çok iki komşu cümlede anılır, başlıkta yoktur."""
    hits = [i for i, s in enumerate(s for a in acts for s in a.sentences) if packaging.mentions(name, s.text)]
    return bool(hits) and len(hits) <= 2 and hits[-1] - hits[0] <= 1 and not packaging.mentions(name, title)


def name_findings(acts: list[PlanAct], names: list[str]) -> dict[str, list[str]]:
    out: dict[str, list[str]] = {}
    for s in (s for a in acts for s in a.sentences):
        for n in names:
            if packaging.mentions(n, s.text):
                out.setdefault(s.id, []).append(f"names {n}, who never comes back -> say the role instead of the name")
    return out


def shots_for(sentence: PlanSentence) -> int:
    if sentence.aphorism:                # tek, sakin bir görüntü
        return 1
    secs = sentence.words * 60 / config.WORDS_PER_MINUTE
    return max(1, min(4, round(secs / config.SHOT_TARGET_S)))


NARRATION_RULES = f"""NARRATION RULES
- Spoken documentary voice in the HOUSE STYLE below: one piece of information per sentence,
  {stilbuch.SENTENCE_TARGET[0]}-{stilbuch.SENTENCE_TARGET[1]} words, never more than {stilbuch.SENTENCE_MAX}.
- Written for text-to-speech: no abbreviations, no parentheses, no markdown, no stage directions,
  no emojis, no lists. Write years, dates and amounts with digits (1981, 25 Millionen), never spelled out in words.
- Timeless wording: the film must still be accurate in ten years. Never anchor a statement to the present
  moment ('currently', 'recently', 'now', 'this year', 'last year', 'aktuell', 'kürzlich', 'derzeit',
  'dieses Jahr'); name the year instead ('Im Jahr 2023'). 'Bis heute' only for facts that will stay true.
- Every fact is told ONCE in the whole film. Never restate a fact that an earlier act already told; if needed,
  refer back to it in a few words and move on.
- Names cost the listener attention. Name a person only if the film comes back to them later, if everybody knows them,
  or if the sentence reports their own words or testimony. Everybody else appears by role ('ein Reporter', 'zwei weitere
  Sprecherinnen', 'ihr Anwalt'). Never list several new names in a row.
- A source is told as a person who saw or wrote something ('Lobe erinnert sich …'), never as 'die Quelle', 'die
  Primärquelle', 'die Schrift beschreibt'. Name the title of a document once in the film, not every time.
- Every factual statement must come from the FACTS list. Never invent documents, quotes, dates, names or numbers.
  Never invent scene details either (time of day, weather, feelings or thoughts of people).
- Substance over padding: at least 60% of the sentences must carry a documented fact (belegt or behauptet, with
  fact_ids). ueberleitung and unsourced speculation together at most 35%. Never write a sentence whose only job is
  to announce that something will follow ('the puzzle deepened', 'the search continued'). A rhetorical question is
  allowed only as the closing question of an act. When the story runs short, add concrete detail from the FACTS
  (who, where, how many, what exactly), never filler.
- "Not known" is not a filler: at most {config.OPEN_CLAIMS_MAX} sentences of acts 1-4 together may say that something is
  unknown, open or not recorded, and only if a FACT says so (cite it). A gap in the FACTS list is NOT a gap in the
  record.
- Match the strength of every word to the evidence. Words like eindeutig, schlagartig, beweist, endgültig, bricht
  zusammen, revolutioniert, 'proves', 'shatters' are allowed only if a belegt fact says exactly that; an inference
  must sound like one ('deutet darauf hin', 'spricht dafür'). Never build a straw man: contrast two positions
  only if two FACTS state them, and never present an 'official version' that no fact attributes to anyone.
- Never draw a conclusion the facts do not draw. A trait, tool or habit that was common in the whole period
  (for example a genetic or dietary trait) says nothing about where a person came from unless a fact says so.
- Label every sentence with evidence: belegt (documented fact), behauptet (a claim; attribute it explicitly to a
  person or source inside the sentence), spekulativ (a question or a hypothesis, worded as one),
  widerlegt (a popular claim or legend that the FACTS refute: say it as a claim, e.g. 'Lange galt …', and give the
  fact_ids of the refuting facts), ueberleitung (bridge with NO factual claim). belegt, behauptet and widerlegt
  sentences always carry fact_ids. A sentence can never be labelled stronger than its weakest fact (a fact marked
  'behauptet' can only appear in a 'behauptet' or 'spekulativ' sentence). The label is shown on screen as a stamp.
- Mystery comes from real gaps, contradictions and unanswered questions in the record. Never insinuate a
  conspiracy without evidence. Never demonize groups of people.
- No filler ('in this video', 'let's dive in'), no calls to like/subscribe, no clichés.
- pause_before: 'long' only for 1-2 genuine turning points per act, 'short' for dramatic beats, else 'none'."""


def narration_rules(lang: str) -> str:
    return NARRATION_RULES + "\n\n" + stilbuch.rules(lang)


_LAST_CHAPTER = {"de": "Was wir nicht wissen", "en": "What we don't know", "tr": "Bilmediklerimiz"}
_AFTERMATH = {"de": "Was danach geschah", "en": "What came after", "tr": "Sonrasında"}
_OPEN_TITLE = re.compile(r"nicht wissen|don.t know|bilme|offen|open question|ungelöst|unsolved|ungeklärt|rätsel|mystery|"
                         r"geheimnis|çözülme", re.I)


def last_chapter_title(act: PlanAct, title: str, lang: str) -> str:
    """Son bölümün adı. "Was wir nicht wissen" yalnızca bölüm gerçekten açık bir nokta anlatıyorsa: 23.12.2026
    Gundremmingen belgeselinde o bölümde yalnızca kesin bilgiler vardı. Açık nokta yoksa editörün verdiği ad."""
    lang = lang if lang in _LAST_CHAPTER else "en"
    if any(s.evidence == "spekulativ" or stilbuch.is_open_claim(s.text, lang) for s in act.sentences):
        return _LAST_CHAPTER[lang]
    title = " ".join((title or "").split())
    return title if title and not _OPEN_TITLE.search(title) else _AFTERMATH[lang]


# ----------------------------- Ekip ----------------------------------------- #
def side_rule(d: Dossier) -> str:
    """Yan olgular (aynı yerin başka hikâyeleri) için plan kuralı; yoksa boş."""
    return (f"SIDE FACTS: {', '.join(d.side)}. They belong to other stories of the same place or person. Use one only "
            "where it follows from the central event, mostly in Act 5; leave the others out. Never put one between the "
            "beats of the central event.\n\n") if d.side else ""


def unused_facts(d: Dossier, told: set[str], missing_words: int = 0) -> list:
    """Henüz anlatılmamış olgular. Yan olgular ancak ana hikâyenin kalan olguları eksik kelimeyi (olgu başına ~11)
    kapatamıyorsa listeye girer: 23.12.2026'da onarım, uzunluğu yeten metne 2013 ve 2017'nin başka tartışmalarını
    eklemişti; son bölüm konudan kopuk bir listeye döndü."""
    left = [f for f in d.facts if f.id not in told]
    main = [f for f in left if f.id not in d.side]
    return main if 11 * len(main) >= missing_words else left


class EditorialCrew:
    _title = ""          # planın çalışma başlığı (produce doldurur; adayınkinden önce gelir)
    _name = ("", "")     # başlıktaki ad ve onu açıklayan olgu (produce doldurur)
    _answer = _year = ""          # cevabın ilk parçası olan olgu; açılış sahnesinin yılı
    _conflict = ""                # açılıştaki olayın ardındaki çatışmanın olgusu
    _twist = _finale = ""         # büyük kırılmanın ve finalin olgusu
    _turns: dict[int, str] = {}   # bölüm -> ortasındaki dönüm noktasının olgusu
    _aphorism_fits = False        # konu aforizmayı taşır mı (anlatı planının kararı)
    _passing: list[str] = []      # bir daha dönmeyen kişi adları (revise doldurur, style_repair kullanır)

    def __init__(self, llm: WriterChain | None = None, lang_code: str | None = None, judge: LLM | None = None):
        self.llm = llm or WriterChain()
        # Eleştirmen, doğrulayıcı, sinematograf ve SEO: model işin etiketine göre seçilir (config.TASK_MODELS)
        self.judge = judge or LLM()
        self.lang = config.get_lang(lang_code)
        self.critic_model = ""
        self.review_model = ""
        self._prior_writers: set[str] = set()     # saklanan senaryoyu önceki çalışmada yazan modeller (repair)
        self._compared: set[str] = set()          # kaynakla karşılaştırılmış "bilinmiyor" cümleleri (metin)
        self._answers: dict[str, str] = {}        # yanlış "bilinmiyor" cümlesi -> cevabı veren olgu
        self.system = (f"You are the writing room of {config.CHANNEL_NAME}, a documentary channel in the tradition of Arte, "
                       f"Lemmino and Fern. Output language: {self.lang.name}. Accuracy beats drama.")

    def writer_models(self) -> set[str]:
        """Bu senaryoyu yazan modeller (saklanan senaryoda önceki çalışmanınkiler dahil)."""
        return self._prior_writers | set(getattr(self.llm, "used", {}) or ())

    def review_json(self, prompt: str, schema: type, **kw):
        """İkinci göz (eleştirmen, doğrulayıcı, lektor) metni yazandan farklı bir modelle çalışır: senaryoyu yazan
        modeller sıranın sonuna alınır."""
        out = self.judge.generate_json(prompt, schema, system=self.system, avoid=self.writer_models(), **kw)
        self.review_model = self.judge.last_model
        return out

    # -- 1. mimari ----------------------------------------------------------- #
    def plan_arc(self, d: Dossier, variant: str, target: int) -> ArcPlan:
        ids = {f.id for f in d.facts}
        acts_txt = "\n".join(f"Act {a['id']} '{a['name']}' (~{round(target * a['share'])} words): {a['goal']}"
                             for a in config.ACTS)

        def validate(p: ArcPlan) -> None:
            if sorted(a.act_id for a in p.acts) != [1, 2, 3, 4, 5]:
                raise ValueError("acts must contain exactly act_id 1,2,3,4,5")
            if p.twist_fact_id not in ids:
                raise ValueError(f"twist_fact_id must be one of {sorted(ids)}")
            for a in p.acts:
                bad = [f for f in a.fact_ids if f not in ids]
                if bad or not (3 <= len(a.beats) <= 6) or not a.fact_ids:
                    raise ValueError(f"act {a.act_id}: need 3-6 beats and valid fact_ids (bad: {bad})")

        legend = (f"\nTHE LEGEND (tell it as a claim, test it against the record): {d.candidate.legend}"
                  if variant == LEGEND_VARIANT else "")
        prompt = f"""TOPIC: {d.candidate.working_title}
NARRATIVE DEVICE FOR THIS VIDEO: {STRUCTURE_VARIANTS[variant]}{legend}
HOOK CANDIDATE: {d.hook}
OPEN QUESTIONS IN THE RECORD: {'; '.join(d.open_questions) or '-'}

FACTS (id | status | year | claim):
{facts_block(d)}

{side_rule(d)}FIVE-ACT STRUCTURE:
{acts_txt}

TASK: design the arc. The film tells ONE story, the one in TOPIC. Its central event is told in one unbroken sequence
(date, place, what happens, what follows) with nothing else in between. Act 4 explains why it happened and what came out of
it. No act is a list of dated events: every beat explains or changes something about the central question. For every act give 3-6 beats (one line each, in {self.lang.name}), the fact_ids it will use
(spread the facts over the acts; every strong fact should be used once), and a closing_question. The closing
question of acts 1-4 is a REAL question that the FIRST beat of the next act answers with FACTS (no fake
cliffhanger: never promise what the film does not deliver). Act 5's closing_question names the main open point of
the record ('Was wir nicht wissen'). twist_fact_id = the single fact that changes how the viewer understands
everything (Act 3).
turn_fact_id (acts 2, 3 and 4): one fact of that act, not the twist, that changes or contradicts what the viewer has just
heard in this act. It stands near the middle of the act, so that no stretch of the film runs long without a turn. It must be
a real contradiction, setback or surprise in the record; empty if the act has none.
finale_fact_id: the fact held back for the LAST sentence of the film. Choose the one that hits hardest when everything else
is known: a late consequence, an irony of history, a number or date that sends the viewer back to the opening scene. It must
be understandable in one short sentence. Not the twist, and no other act may tell or hint at it.
aphorism_fits: true only if the FACTS tell a heavy human fate that nobody can put right any more: innocent people punished,
lives lost, a wrong that was admitted too late or never. The film may then close with one quiet thought after the finale.
false for objects, art, technology, crime capers, politics and riddles, and whenever you are not sure.
working_title: a precise working title, no clickbait words. It poses the question the film really
answers from the FACTS. If TOPIC claims something no FACT supports (for example that the event is 'vergessen',
'verschwiegen' or 'geheim'), drop that claim: neither the title nor the central question may rest on it.
opening_place and opening_year: where and when the opening scene happens, exactly as named in FACTS (a city,
building or region; a 4-digit year). They are shown on the opening card 'AKTE · place · year'.
title_name: the one name in working_title that a viewer who knows nothing about the topic must understand first (an alias,
a code name, a person, an object, a case). title_name_fact_id: the FACT that says in plain words who or what that is; the
opening act tells it within the first {config.NAME_WITHIN_S} seconds, so no other act plans it. Empty if no FACT says it.
Act 1 lasts about one minute and stays inside the central event: its beats show one concrete scene of it (who does what,
what goes wrong, what it costs). Technical data, founding dates and prehistory belong into act 2 or later.
first_answer_fact_id: the FACT that gives the viewer the first piece of the answer to the film's central question, told
in act 1 so that the viewer sees at once that the film delivers. Not the twist, not the finale. Empty if no FACT fits.
conflict_fact_id: the FACT behind the opening event that makes a stranger care at once: the injustice, the danger, who stands
against whom (the king begs at the gate: the fact that the princes will take his crown). It is the second sentence of the
film. Not the twist, not the finale. Empty if no FACT fits."""
        arc = self.llm.generate_json(prompt, ArcPlan, system=self.system, temperature=0.6, validate=None, label="arc")
        place_name_fact(arc, ids)
        place_first_answer(arc, ids)
        place_first_answer(arc, ids, "conflict_fact_id")
        place_story_facts(arc, d.facts)
        return arc

    # -- 2. yazım ------------------------------------------------------------- #
    @staticmethod
    def act_context(acts: list[PlanAct], act_id: int, arc_by_id: dict[int, ArcAct]) -> dict:
        """Bir bölümü yazan modelin bağlamı. Tekrarın asıl kaynağı bölümlerin birbirinden habersiz yazılmasıydı
        (model yalnızca önceki bölümün son 3 cümlesini görüyordu): artık önceki bölümlerin tamamını, başka
        bölümlerde anlatılmış olguları ve sonraki bölümlere ayrılmış olguları da görür."""
        earlier = [a for a in acts if a.act_id < act_id]
        story = "\n".join(f"[Act {a.act_id}] " + " ".join(s.text for s in a.sentences) for a in earlier)
        tail = " ".join(s.text for s in earlier[-1].sentences[-3:]) if earlier else ""
        told = {f for a in acts if a.act_id != act_id for s in a.sentences for f in s.fact_ids}
        planned = {f for i, x in arc_by_id.items() if i > act_id for f in x.fact_ids}
        prev = arc_by_id.get(act_id - 1)
        question = prev.closing_question.strip() if prev is not None and act_id > 1 else ""
        return {"tail": tail, "used": told, "story": story, "planned": planned, "question": question}

    def write_act(self, act_cfg: dict, arc_act: ArcAct, d: Dossier, budget: int, tail: str,
                  used: set[str], variant: str, feedback: str = "",
                  previous: list[PlanSentence] | None = None, story: str = "",
                  planned: set[str] | frozenset = frozenset(), question: str = "") -> list[PlanSentence]:
        """used: başka bölümlerde anlatılmış olgular; planned: sonraki bölümlere ayrılmış olgular;
        question: önceki bölümün kapanış sorusu (bu bölüm ilk cümlelerinde cevaplar: sahte merak kancası yok)."""
        status = {f.id: f.status for f in d.facts}

        def validate(draft: ActDraft) -> None:
            s = draft.sentences
            if not s:
                raise ValueError("no sentences")
            words = sum(len(x.text.split()) for x in s)
            lo, hi = int(budget * 0.7), int(budget * 1.35)
            if not lo <= words <= hi:
                log.warning(f"act has {words} words; required {lo}-{hi} (target {budget})")
            errs, longs, bridges = [], 0, 0
            for i, x in enumerate(s):
                n = len(x.text.split())
                if n > config.MAX_SENTENCE_WORDS:
                    errs.append(f"sentence {i} has {n} words (max {config.MAX_SENTENCE_WORDS})")
                unknown = [f for f in x.fact_ids if f not in status]
                if unknown:
                    errs.append(f"sentence {i}: unknown fact ids {unknown}")
                    continue
                if x.evidence == "ueberleitung":
                    bridges += 1
                    continue
                if not x.fact_ids:
                    errs.append(f"sentence {i}: evidence '{x.evidence}' needs fact_ids")
                    continue
                weakest = min(_RANK[status[f]] for f in x.fact_ids)
                if _RANK[x.evidence] > weakest:
                    errs.append(f"sentence {i}: label '{x.evidence}' is stronger than its facts allow")
                longs += x.pause_before == "long"
            if longs > 2:
                errs.append("at most 2 'long' pauses per act")
            if bridges > 0.25 * len(s):
                errs.append("too many ueberleitung sentences (max 25%)")
            if errs:
                raise ValueError("; ".join(errs[:6]))

        mine = set(arc_act.fact_ids)
        use = [f for f in d.facts if f.id in mine and f.id not in used]
        again = [f for f in d.facts if f.id in mine and f.id in used]       # planda bu bölümde ama zaten anlatılmış
        # yedek olgular: hiçbir bölümde anlatılmamış ve sonraki bölümlere ayrılmamış olanlar (eskiden hepsi verilirdi;
        # uzatma istenince model anlatılmış olguları yeniden anlatıyordu)
        reserve = [f for f in d.facts if f.id not in mine and f.id not in used and f.id not in planned]
        main = [f for f in reserve if f.id not in d.side]      # yan olgular ancak metin kısa kalırsa yedek olur
        reserve = main or (reserve if previous else [])
        extra = ""
        if act_cfg["id"] == 1:
            ritual = stilbuch.RITUAL.get(self.lang.code, "")
            open_line = (f"Sentence 4 is exactly '{ritual}' (the channel's signature, its own sentence), then the "
                         "scene with place and date in the historical present ('Glienicker Brücke, 10. Februar "
                         "1962.') in which somebody acts. ") if ritual else ("Then open the file: the scene with place and date in the "
                                                     "historical present. ")
            extra = ("OPENING ORDER (viewers decide in the first 10 seconds whether they stay, so the title's promise "
                     "comes first): sentence 1 states the single most startling documented fact, the one the film "
                     f"title promises (working title: '{self._title or d.candidate.working_title}'), plainly, with its fact_ids; no "
                     "scene-setting, no mood, no bridge before it. Sentence 2 tells the conflict behind it"
                     + (f" (fact {self._conflict})" if self._conflict else "") + ": the injustice, the danger, who stands against "
                     "whom, so that a stranger cares before the file is opened. Sentences 1 and 2 are short, together at most 25 "
                     "words. Sentence 3 asks the film's central question, the one the film answers, in plain words without "
                     "abstract nouns. " + open_line
                     + self._name_rule() + self._minute_rule())
        if act_cfg["id"] == 5:
            named = "; ".join(d.open_questions) or "none named by the sources"
            extra = ("This is 'Was wir nicht wissen': state soberly what is settled and what the record leaves open "
                     f"(2-4 open points, each once, labelled spekulativ; candidates: {named}). An open point is a "
                     "question the sources themselves leave unanswered, never a detail that is merely missing from the "
                     "FACTS list. The open points come first; the act does not end on them. " + self._finale_rule())
        if (turn := arc_act.turn_fact_id) and turn in status:
            extra += (f" TURN: near the middle of this act tell fact {turn}, which changes what the viewer has just heard. Put "
                      "the contradiction itself into the sentence and let the next sentences follow it up. Never announce "
                      "it ('Doch dann', 'Das eigentliche Problem beginnt erst jetzt').")
        if variant == LEGEND_VARIANT and act_cfg["id"] == 2:
            extra += (" Tell the legend as the version people know, fairly and attributed ('Lange galt …', 'Es heißt "
                      "…'). Label a legend sentence 'widerlegt' when FACTS refute it, else 'behauptet'.")
        if variant == LEGEND_VARIANT and act_cfg["id"] in (3, 4):
            extra += (" Weigh the legend against the record. Introduce each piece of evidence by what it is, its date "
                      "and where it is documented.")
        srcs = {s.id: s for s in d.sources}
        if act_cfg["id"] > 1 and any(doc_tag(srcs.get(f.source_id)) for f in use + reserve):
            extra += (" FACTS marked [DOK: …] come from an original document of the time (a report, letter, law, "
                      "contemporary book or newspaper page). When you use one, name the document in the sentence: "
                      "what it is and its date ('Im Abschlussbericht des Untersuchungsausschusses von 1946 heißt es, "
                      "…', 'Am 18. April 1912 steht der Name Titanic auf Seite 1 der Staatsbürger-Zeitung.'). Keep "
                      "the attribution: what a document asserts is its author's statement. Name the document once, then "
                      "go on with the person who speaks in it. Use at least one [DOK] "
                      "fact in this act if it fits the beats; the viewer sees the document on screen.")
        if act_cfg["id"] < 5:
            ending = (f"END THE ACT WITH THIS REAL QUESTION (the next act answers it at once): "
                      f"{arc_act.closing_question}")
        else:
            ending = f"MAIN OPEN POINT (before the finale): {arc_act.closing_question}\nEND THE FILM with the FINALE."
        opener = (f"THE PREVIOUS ACT ENDED WITH THIS QUESTION: {question}\nAnswer it from the FACTS within the first "
                  "three sentences of this act (no fake cliffhanger).\n") if question else ""
        prior = ""
        if previous:
            prior = "\nPREVIOUS DRAFT OF THIS ACT (improve it, do not repeat its weaknesses):\n" + \
                    "\n".join(f"{s.id}: {s.text}" for s in previous)
        prompt = f"""NARRATIVE DEVICE: {STRUCTURE_VARIANTS[variant]}
{narration_rules(self.lang.code)}

{opener}WRITE ACT {act_cfg['id']}: '{act_cfg['name']}' — {act_cfg['goal']} {extra}
WORD BUDGET: {budget} words (acceptable {int(budget * 0.85)}-{int(budget * 1.35)}). That is about
{round(budget / 15)} sentences: write AT LEAST {round(budget * 0.85 / 15)} sentences. Drafts that are too short are rejected,
because the video must reach its target length; add documented detail, not filler.
BEATS TO COVER:
{chr(10).join('- ' + b for b in arc_act.beats)}
{ending}

FACTS FOR THIS ACT (id | status | year | claim):
{facts_block(Dossier(d.candidate, d.sources, use)) or '-'}
ALREADY TOLD IN OTHER ACTS (refer back in a few words at most, never explain them again):
{facts_block(Dossier(d.candidate, d.sources, again)) or '-'}
RESERVE FACTS (not told anywhere yet; use them for more detail):
{facts_block(Dossier(d.candidate, d.sources, reserve)) or '-'}
DO NOT USE (told in other acts or saved for later acts): {', '.join(sorted((used | planned) - mine)) or '-'}

STORY SO FAR (the viewer has already heard all of this; never retell any of it, not even in other words):
{story or '(this is the opening act)'}
LAST SENTENCES OF THE PREVIOUS ACT (continue smoothly from here, do not recap): {tail or '(this is the opening act)'}
{('REVIEWER FEEDBACK TO FIX:' + chr(10) + feedback) if feedback else ''}{prior}

Return the sentences of this act only."""
        # Uzunluk denetimi: kısa taslak en fazla 1-2 kez uzatılarak yeniden istenir; en uzun taslak kullanılır.
        # (İş hiçbir zaman bu yüzden durmaz; ikinci denemeler başarısız olursa eldeki en iyi taslakla sürer.)
        min_words = int(budget * ACT_MIN_SHARE)
        retries = 1 if previous else ACT_LENGTH_RETRIES
        draft, best_words, ask = None, -1, prompt
        for attempt in range(retries + 1):
            try:
                got = self.llm.generate_json(ask, ActDraft, system=self.system, temperature=0.75,
                                             validate=None, label=f"act{act_cfg['id']}")
            except LLMError:
                if draft is None:
                    raise
                log.warning("[act%d] uzatma denemesi başarısız, eldeki taslakla devam.", act_cfg["id"])
                break
            words = sum(len(x.text.split()) for x in got.sentences)
            if words > best_words:
                draft, best_words = got, words
            if best_words >= min_words or attempt == retries:
                break
            log.warning("[act%d] taslak kısa: %d kelime (en az %d, hedef %d); uzatılması isteniyor (%d/%d).",
                        act_cfg["id"], words, min_words, budget, attempt + 1, retries)
            ask = (f"{prompt}\n\nYOUR PREVIOUS ANSWER WAS TOO SHORT: {words} words, but this act needs at least "
                   f"{int(budget * 0.9)} words (about {round(budget * 0.9 / 15)} sentences). Write the WHOLE act again: "
                   "keep its strongest sentences and add documented detail from FACTS and RESERVE FACTS (names, places, "
                   "dates, figures, consequences, the human side). Nothing from STORY SO FAR may be told again. "
                   "No filler, no repetition, no recap.\n"
                   "PREVIOUS TOO-SHORT ANSWER:\n" + "\n".join(x.text for x in got.sentences))
        if best_words < min_words:
            log.warning("[act%d] taslak hedefin altında kaldı: %d kelime (hedef %d).", act_cfg["id"], best_words, budget)
        if act_cfg["id"] == 1:
            draft = self._fix_opening(prompt, draft, best_words, self._title or d.candidate.working_title)
        if act_cfg["id"] == 5:
            draft = self._rewrite_if(prompt, draft, best_words, "act5-end", "THE FINALE", "the ending",
                                     lambda sents: ending_problems(sents, self._finale, self.lang.code))
        out = [PlanSentence(id="", act_id=act_cfg["id"], text=clean_sentence(stilbuch.normalize(x.text, self.lang.code)),
                            evidence=x.evidence, fact_ids=[f for f in x.fact_ids if f in status],
                            pause_before=x.pause_before) for x in draft.sentences]
        if act_cfg["id"] == 1:
            fixed = repair_opening(out, self.lang.code)
            if fixed:
                log.info("[act1] açılış kodla düzeltildi: %s", "; ".join(fixed))
        return out

    def _fix_opening(self, prompt: str, draft: ActDraft, words: int, title: str) -> ActDraft:
        """1. perde açılış kuralı (stilbuch.opening_problems): ihlal varsa geri bildirimle yeniden yazdırılır; yeni
        taslak daha az ihlalliyse ve belirgin biçimde kısalmadıysa kullanılır."""
        def check(sents) -> list[str]:
            errs = stilbuch.opening_problems(sents, self.lang.code)
            if not stilbuch.shares_subject(title, " ".join(x.text for x in sents[:2])):
                errs.append(f"the first two sentences must name the film's subject ('{title}'): the viewer must "
                            "know within 10 seconds that the film delivers what its title promises")
            if not self._name_told(sents):
                errs.append(f"nobody has explained the title's name '{self._name[0]}' within the first {config.NAME_WITHIN_S} "
                            f"seconds: one plain sentence says who or what it is (fact_ids {self._name[1]})")
            return errs + self.minute_problems(sents)

        return self._rewrite_if(prompt, draft, words, "act1-open", "THE RULES FOR THE FIRST MINUTE", "the first minute", check)

    def _rewrite_if(self, prompt: str, draft: ActDraft, words: int, label: str, rule: str, part: str,
                    check: Callable[[list], list[str]]) -> ActDraft:
        """Taslak kurala uymuyorsa bir kez geri gönderilir; yenisi yalnızca daha az sorunluysa ve kısalmadıysa alınır."""
        problems = check(draft.sentences)
        for attempt in range(OPENING_RETRIES):
            if not problems:
                break
            log.warning("[%s] kurala uymuyor (%s); yeniden yazdırılıyor (%d/%d).", label, "; ".join(problems),
                        attempt + 1, OPENING_RETRIES)
            ask = (f"{prompt}\n\nYOUR PREVIOUS ANSWER BREAKS {rule}:\n" +
                   "\n".join(f"- {x}" for x in problems) +
                   "\nWrite the WHOLE act again with the same content and length; "
                   f"change only what {part} needs."
                   "\nPREVIOUS ANSWER:\n" + "\n".join(x.text for x in draft.sentences))
            try:
                got = self.llm.generate_json(ask, ActDraft, system=self.system, temperature=0.6, validate=None,
                                             label=label)
            except LLMError as e:
                log.warning("[%s] düzeltme başarısız, eldeki taslakla devam: %s", label, e)
                break
            again = check(got.sentences)
            got_words = sum(len(x.text.split()) for x in got.sentences)
            if len(again) < len(problems) and got_words >= 0.85 * words:
                draft, problems, words = got, again, got_words
        if problems:
            log.info("[%s] kalan sorunlar: %s", label, "; ".join(problems))
        return draft

    # -- 2a. final -------------------------------------------------------------- #
    def _finale_rule(self) -> str:
        fact = f" It tells fact {self._finale}, which no other sentence of the film tells." if self._finale else ""
        return ("FINALE: the last two or three sentences close the circle. Go back in a few words to the place, person or "
                "object of the opening scene, then end on the strongest documented fact, the one that makes the viewer see the "
                f"beginning differently.{fact} The very last sentence is short (at most {config.FINALE_MAX_WORDS} words), "
                "concrete and complete, and nothing follows it: no comment, no summary, no moral, no question, no 'not known'.")

    def ending_issue(self, acts: list[PlanAct]) -> dict[str, str]:
        """Onarım isteğine giren sorun: film zayıf bitiyor."""
        last = next((a for a in acts if a.act_id == 5 and a.sentences), None)
        problems = ending_problems(last.sentences, self._finale, self.lang.code) if last else []
        if not problems:
            return {}
        told = [s.id for a in acts for s in a.sentences if self._finale and self._finale in s.fact_ids]
        fact = f"fact {self._finale}" if self._finale else "the strongest documented fact of the film"
        early = f"; cut {', '.join(told)}, which tells it too early" if told and told != [last.sentences[-1].id] else ""
        return {last.sentences[-1].id: (
            f"WEAK ENDING ({'; '.join(problems)}) -> the film must end on {fact} in one short, plain sentence of at most "
            f"{config.FINALE_MAX_WORDS} words: rewrite this sentence or insert_after{early}")}

    def turn_notes(self, acts: list[PlanAct]) -> str:
        """Eleştirmene: planlanan ara dönüm noktası bölümde yoksa ya da başa veya sona kaçtıysa."""
        out = []
        for a in acts:
            fid = self._turns.get(a.act_id)
            if not fid or not a.sentences:
                continue
            at = next((i / len(a.sentences) for i, s in enumerate(a.sentences) if fid in s.fact_ids), None)
            if at is None:
                out.append(f"act {a.act_id}: its turn (fact {fid}) is missing")
            elif not 0.2 <= at <= 0.8:
                out.append(f"act {a.act_id}: its turn (fact {fid}) stands at the very {'start' if at < 0.2 else 'end'}")
        return "; ".join(out)

    def set_story(self, twist: str, turns: dict, finale: str) -> None:
        self._twist, self._finale = twist, finale
        self._turns = {int(k): v for k, v in turns.items() if v}

    def mark_story(self, acts: list[PlanAct]) -> bool:
        """Son düzen (kod): büyük kırılmadan ve son cümleden önce uzun duraksama; finalin ardındaki olgusuz cümle çıkar.
        Film güçlü bitiyorsa True."""
        for a in acts:
            if a.act_id == 3 and self._twist:
                hit = next((s for s in a.sentences[1:] if self._twist in s.fact_ids), None)
                if hit is not None:
                    hit.pause_before = "long"
        last = next((a for a in acts if a.act_id == 5 and a.sentences), None)
        if last is None:
            return False
        while self._finale and len(last.sentences) > 3 and self._finale in last.sentences[-2].fact_ids and \
                not last.sentences[-1].fact_ids:
            log.info("Finalden sonraki olgusuz cümle çıkarıldı: %s", last.sentences.pop().text)
        problems = ending_problems(last.sentences, self._finale, self.lang.code)
        if not problems:
            last.sentences[-1].pause_before = "long"
        log.info("Final: %s | %s", "güçlü" if not problems else "zayıf (" + "; ".join(problems) + ")", last.sentences[-1].text)
        log.info("Ara dönüm noktaları: %s", self.turn_notes(acts) or f"yerinde ({len(self._turns)} bölüm)")
        return not problems

    # -- 2a'. aforizma ---------------------------------------------------------- #
    @staticmethod
    def take_aphorism(acts: list[PlanAct]) -> PlanSentence | None:
        """Saklanan senaryonun onarımından önce: aforizma metinden ayrılır, denetimler onu zayıf son sanmasın."""
        found = None
        for a in acts:
            found = next((s for s in a.sentences if s.aphorism), found)
            a.sentences = [s for s in a.sentences if not s.aphorism]
        return found

    def add_aphorism(self, acts: list[PlanAct], strong_end: bool, kept: PlanSentence | None = None) -> str:
        """Konu taşıyorsa finalden sonra tek bir düşünce. Kararı konu verir (ArcPlan.aphorism_fits); yazar beş öneri yazar,
        eleştirmen birini seçer ya da hepsini eler. Olgu değildir, bu yüzden bütün metin denetimlerinden sonra eklenir.
        Uygun olmayan konuda istek yapılmaz; her sorunda film finalle biter."""
        last = next((a for a in acts if a.act_id == 5 and a.sentences), None)
        if not (config.APHORISM and last is not None and (self._aphorism_fits or kept is not None)):
            log.info("Aforizma: yok (konu gerektirmiyor).")
            return ""
        if not strong_end:
            log.info("Aforizma: yok (önünde güçlü bir final yok).")
            return ""
        line = kept
        if line is None:
            text = self._choose_aphorism(acts, last.sentences[-1].text)
            if not text:
                return ""
            line = PlanSentence(id="", act_id=5, text=text, evidence="ueberleitung", pause_before="long", aphorism=True)
        last.sentences.append(line)
        renumber(acts)
        log.info("Aforizma: %s", line.text)
        return line.text

    def _choose_aphorism(self, acts: list[PlanAct], finale: str) -> str:
        script = "\n".join(" ".join(s.text for s in a.sentences) for a in acts)
        rules = f"""- In {self.lang.name}, at most {config.APHORISM_MAX_WORDS} words, one or two short plain sentences, easy to grasp by ear.
- It grows out of THIS story and names the bitter truth in it, the thing nobody could change or give back. Someone who has
  seen the film feels it at once; it would not fit any other film equally well.
- It is the narrator's own thought: never an existing proverb or saying, never a line that sounds like a quote of somebody.
- Quiet and exact. No advice, no moral, no appeal, no comfort, no 'wir', no question, no names, no numbers, no pathos.
- No judgement about a people, a party, a religion or today's politics, and nothing that excuses those who did the wrong.
- It sounds like something a thoughtful person would say in this moment, not like a slogan: nothing constructed, no play on
  words, no contrast for its own sake.
- It claims no new fact."""
        past = history.recent_aphorisms(self.lang.code)
        used = [x for x in past if x]
        if used:
            rules += "\n- Already used in earlier films, so never the same thought, image or sentence pattern again:\n" + \
                "\n".join(f"  {x}" for x in used)
        soon = any(past[-config.APHORISM_PACE:])
        pace = "The channel closes about one film in three or four this way, never as a routine. " + (
            "One of the last films already did: pick a line only if it is clearly outstanding here. " if soon else "")
        try:
            ideas = self.judge.generate_json(f"""The documentary below ends on this last sentence:
{finale}

After it there is a short silence, without music. Then the narrator says one last thought, an aphorism. Write five different ones.
{rules}
Tone (another film, about a woman convicted as a traitor and pardoned after 28 years): 'Eine Strafe lässt sich erlassen.
Verlorene Jahre nicht.' or 'Manche Wahrheit kommt erst an, wenn niemand mehr wartet.' Take the calm from these, never the
wording or the pattern. The five lines differ from each other in thought and in form.

SCRIPT:
{script}""", AphorismIdeas, system=self.system, temperature=0.9, label="aphorism",
                                             main=config.WRITER_MODELS[:config.WRITER_MAIN_COUNT],
                                             last_resort=config.WRITER_MODELS[config.WRITER_MAIN_COUNT:], waits=())
            lines = [clean_sentence(x) for x in ideas.lines[:8] if x.strip()]
            good = [x for x in dict.fromkeys(lines) if not stilbuch.aphorism_problems(x, self.lang.code)]
            if not good:
                log.info("Aforizma: yok (önerilerin hiçbiri kurala uymadı: %s).", " | ".join(lines) or "-")
                return ""
            choice = self.review_json(f"""A documentary ends on this sentence: {finale}
After a short silence the narrator may say ONE more thought. Decide whether one of these lines makes the ending stronger.
""" + "\n".join(f"{i}. {x}" for i, x in enumerate(good, 1)) + f"""

RULES FOR THE LINE
{rules}

pick: the number of the best line, only if it is flawless {self.lang.name}, true for this story and stays in the mind. pick 0 if
every line is trite, preachy, unclear, already known as a saying, sounds artificial or stuck on, or is weaker than the silence
after the last sentence. {pace}A film without such a line is the normal case, a mediocre one spoils the ending. reason: one
short sentence.

SCRIPT:
{script}""", AphorismChoice, temperature=0.2, label="aphorism-pick")
        except LLMError as e:
            log.warning("Aforizma: yok (model yanıt vermedi, film finalle biter): %s", e)
            return ""
        if not 1 <= choice.pick <= len(good):
            log.info("Aforizma: yok (eleştirmen hiçbirini seçmedi: %s).", choice.reason or "-")
            return ""
        return good[choice.pick - 1]

    # -- 2b. başlıktaki ad ----------------------------------------------------- #
    def _name_told(self, sents) -> bool:
        """Başlıktaki adı açıklayan olgu ilk NAME_WITHIN_S saniyede anlatılıyor mu (olgu yoksa denetlenmez)."""
        return not self._name[1] or any(self._name[1] in s.fact_ids for s in early_sentences(sents))

    def _name_rule(self) -> str:
        name, fid = self._name
        who = f"'{name}'" if name else "the name in the title"
        return (f"NAME: within the first {config.NAME_WITHIN_S} seconds one plain sentence says who or what {who} is, for a "
                "listener who has never heard of it" + (f" (fact {fid})" if fid else "") + ", without giving away the "
                "film's twist. Say it in passing, inside a sentence in which something happens ('Vor Canossa, einer Burg in "
                "Italien, steht der König'), never as a bare definition ('Canossa ist eine italienische Burg'). ")

    def _name_line(self, acts: list[PlanAct]) -> str:
        first = next((a for a in acts if a.act_id == 1), None)
        if not self._name[1] or first is None or self._name_told(first.sentences):
            return ""
        return (f"CODE NAME CHECK: '{self._name[0]}' stands in the title, but nobody explains it in the first "
                f"{config.NAME_WITHIN_S} seconds. This costs hook_score and clarity_score.\n")

    def name_issue(self, acts: list[PlanAct]) -> dict[str, str]:
        """Onarım isteğine giren sorun: başlıktaki ad açılışta açıklanmıyor."""
        first = next((a for a in acts if a.act_id == 1), None)
        if first is None or self._name_told(first.sentences):
            return {}
        early = early_sentences(first.sentences)
        name, fid = self._name
        return {early[max(0, len(early) - 2)].id: (
            f"the title's name '{name}' is not explained in the first {config.NAME_WITHIN_S} seconds -> insert_after: one "
            f"short, plain sentence saying who or what it is (fact_ids {fid}); if a later sentence tells the same, cut that one")}

    # -- 2c. ilk dakika ------------------------------------------------------- #
    def _minute_rule(self) -> str:
        fact = f" (fact {self._answer})" if self._answer else ""
        return ("FIRST MINUTE (half of the viewers leave here, so this act stays inside the central event): after the scene show "
                "what happens, WHEN and WHERE, who acts, what goes wrong and what it costs, with the documented numbers that show "
                f"how grave it was. Within the first {config.FIRST_MINUTE_S} seconds the viewer also gets the first piece of the "
                f"answer to the central question{fact}, but not the film's twist. Every sentence tells something new: never say "
                "the same thing again in other words. No technical data, no founding dates, permits or careers, and no "
                "announcement that a prehistory follows: all of that comes in a later act, where the viewer needs it.")

    def _minute_check(self, sents: list) -> tuple[dict[int, str], bool]:
        """(olaydan uzaklaşan cümleler, cevabın ilk parçası eksik mi)."""
        early = early_sentences(sents, config.FIRST_MINUTE_S)
        missing = bool(self._answer) and not any(self._answer in s.fact_ids for s in early)
        return minute_findings(sents, self._year, tuple(x for x in (self._name[1], self._answer, self._conflict) if x), self._name[0]), missing

    def _conflict_late(self, sents: list) -> bool:
        """Çatışma imzadan önce ve ilk CONFLICT_WITHIN_S saniyede başlamıyor mu? 30.12.2026'nın Canossa filminde kralın tahtını
        kaybetmek üzere olduğu ilk dakikada hiç söylenmemişti; 16. saniyede izleyicinin %43'ü kalmıştı (Gundremmingen: %84)."""
        early = early_sentences(sents, config.CONFLICT_WITHIN_S)
        at = stilbuch.ritual_index([s.text for s in early], self.lang.code)
        return bool(self._conflict and sents) and not any(self._conflict in s.fact_ids for s in early[:at if at >= 0 else None])

    def minute_problems(self, sents: list) -> list[str]:
        found, missing = self._minute_check(sents)
        out = [f"'{sents[i].text}' {why}: " + ("say it in passing in a sentence in which something happens" if why.startswith("only defines")
                                               else "tell another fact of the event instead") for i, why in found.items()]
        if self._conflict_late(sents):
            out.append("the conflict behind the opening event is missing before the file is opened: sentence 2 tells it in plain words "
                       f"(fact_ids {self._conflict}), the central question follows")
        if missing:
            out.append(f"the first {config.FIRST_MINUTE_S} seconds give no piece of the answer to the central question: one plain "
                       f"sentence tells it (fact_ids {self._answer})")
        return out

    def minute_issues(self, acts: list[PlanAct]) -> list[str]:
        """Onarım isteğine giren sorunlar (1. bölüm bir dakikadan kısaysa 2. bölümün başı da sayılır)."""
        sents = [s for a in acts if a.act_id in (1, 2) for s in a.sentences]
        found, missing = self._minute_check(sents)
        out = [f"{sents[i].id}: FIRST MINUTE: {why} -> " + (
            "rewrite it so that somebody acts and the definition comes in passing" if why.startswith("only defines")
            else "tell an unused fact of the event instead, or cut it") for i, why in found.items()]
        if self._conflict_late(sents):
            out.append(f"{sents[0].id}: FIRST MINUTE: the conflict behind this event comes too late -> insert_after: one short, plain "
                       f"sentence (fact_ids {self._conflict}); if a later sentence tells the same, cut that one")
        if missing and sents:
            early = early_sentences(sents, config.FIRST_MINUTE_S)
            out.append(f"{early[len(early) // 2].id}: FIRST MINUTE: the viewer gets no piece of the answer to the central question -> "
                       f"insert_after: one short, plain sentence (fact_ids {self._answer}); if a later sentence tells the same, cut that one")
        return out

    # -- 3. eleştirmen -------------------------------------------------------- #
    def critique(self, acts: list[PlanAct], d: Dossier) -> Critique:
        ids = {s.id for s in (x for a in acts for x in a.sentences)}
        act_ids = {a.act_id for a in acts}

        padding = padding_report(acts)
        style = stilbuch.check(acts, self.lang.code, d.corpus())
        style_lines = "\n".join(f"{sid}: {'; '.join(msgs)}" for sid, msgs in list(style.findings().items())[:20]) \
            or "(none)"
        first = next((a for a in acts if a.act_id == 1), None)
        opening = stilbuch.opening_problems(first.sentences, self.lang.code) if first else []
        minute_end = early_sentences([s for a in acts for s in a.sentences], config.FIRST_MINUTE_S)[-1].id if ids else "-"
        prompt = f"""You are the merciless chief editor. Judge this documentary script (voice-over, {self.lang.name}).
You did NOT write it. Do not be polite; an average script gets a 5.

VERIFIED FACTS THE WRITERS WERE GIVEN (id | status | year | claim):
{facts_block(d)}

SCRIPT (sentence id [evidence|fact ids|pause] text):
{script_view(acts)}

CODE MEASUREMENT (share of sentences WITHOUT a documented fact, i.e. bridges and unsourced speculation; the target
is at most {round(PADDING_MAX_SHARE * 100)}% per act): {padding}
An act above the target has too much padding: list it in acts_to_rewrite and name its padding sentences as issues
(fix: replace by a concrete documented detail from the FACTS, or cut). Also report overclaiming words, invented
scene details and straw-man 'official versions' as issues.

CODE STYLE CHECK against the channel's house style (archivist narrator: calm, precise, dry; one fact per sentence,
{stilbuch.SENTENCE_TARGET[0]}-{stilbuch.SENTENCE_TARGET[1]} words; certainty language; no 'du'; no invented archive framing): {style.summary()}
Sentences with findings (report the serious ones as issues):
{style_lines}
CODE OPENING CHECK (Act 1 must open with the promised fact, then the conflict, then the central question, then the file is opened):
{'; '.join(opening) or 'ok'}
{self._name_line(acts)}CODE FIRST MINUTE CHECK: {'; '.join(self.minute_issues(acts)) or 'ok'}
The first {config.FIRST_MINUTE_S} seconds (up to {minute_end}) must stay inside the event. Report as an issue every sentence there that repeats an
earlier one in other words, gives technical data or tells prehistory the viewer does not need yet (fix: a concrete fact of the
event, or cut). These issues alone do not lower overall.
CODE ENDING CHECK: {'; '.join(self.ending_issue(acts).values()) or 'ok'}
CODE TURN CHECK (acts 2, 3 and 4 each need one real turn near the middle): {self.turn_notes(acts) or 'ok'}
Also check: does the first part of every act answer the question the previous act ended with? A closing question
that is never answered is a fake cliffhanger (issue on the closing sentence). Does any act drift away from the
topic into a side story? Report it.

SCORE 1-10 (be strict; 8 means broadcast quality): hook_score (judge ONLY the first three sentences, about 15
seconds: do they deliver the most striking documented fact the title promises, a conflict that makes a stranger care, and the
central question? A film
that opens with a ritual phrase, mood or scene-setting before its promise scores at most 5), pacing_score (rhythm,
variety, no sag in the middle), clarity_score (easy to follow by ear, no jargon, no clutter), originality_score (fresh angle, no cliché, no generic AI phrasing), ending_score
(judge ONLY the last three sentences: does the film end on one strong, short, documented fact that sends the viewer back to
the beginning? An ending that trails off in a list of later dates, a summary, a moral, a question or a 'not known' sentence
scores at most 4; a short echo of the opening scene there is wanted and is no repetition), overall.
Also penalize: statements that go beyond the facts above, strong facts that were never used{f" (except {', '.join(d.side)}: other stories of the same place, leaving them out is right)" if d.side else ""}, repetitive
sentence openings, stock phrases, rhetorical-question spam, a flat middle section, and a weak or moralizing ending.
The worst flaw is REPETITION: a sentence that tells the viewer something an earlier sentence already told (even in
other words) makes viewers leave. Any such repetition caps overall at 6; report each one as an issue whose problem
names the earlier sentence id.
List the 8-20 issues that cost the script the most, worst first (sentence_id, problem, fix); sentence_id must be
copied exactly from the script. A writer will repair exactly these sentences, so every fix must be concrete: name
the fact id to use, the sentence to cut, or what the new sentence has to say.
acts_to_rewrite: only acts scoring below 8 in your judgment (at most 3, worst first); empty list if the script is good.
passing_names: every PERSON the script names once and never comes back to, spelled as in the script. Leave out: the central
figure, people everybody knows (heads of state, famous artists), and people whose own words or testimony the sentence reports.
Places, ships, organisations, programmes and stage names are not persons. The writer replaces these names by the role."""
        c = self.review_json(prompt, Critique, temperature=0.3, validate=None, label="critique")
        self.critic_model = self.review_model
        # Reddetmek yerine temizle: model geçersiz perde/cümle numarası döndürürse ek istek harcanmaz.
        for name in ("hook_score", "pacing_score", "clarity_score", "originality_score", "overall"):
            setattr(c, name, max(1, min(10, int(getattr(c, name)))))
        c.ending_score = max(0, min(10, int(c.ending_score)))      # 0: model yazmadı
        c.acts_to_rewrite = [a for a in dict.fromkeys(c.acts_to_rewrite) if a in act_ids]
        c.issues = [i for i in c.issues if i.sentence_id in ids]
        c.passing_names = [n for n in dict.fromkeys(c.passing_names) if passing_name(n, acts, self._title)]
        return c

    # -- 3b. cümle onarımı ---------------------------------------------------- #
    def _checked_fix(self, x: SentenceFix, act_id: int, d: Dossier, corpus_nums: set[str]) -> tuple[str, list[str]] | None:
        """Yazarın önerdiği yeni cümle: kaynaksız sayı, geçersiz olgu, olgudan güçlü etiket ya da (bölüm 1-4'te)
        dayanaksız yeni bir "bilinmiyor" taşıyorsa None; yoksa (metin, olgu kimlikleri)."""
        lang = self.lang.code
        status = {f.id: f.status for f in d.facts}
        text = clean_sentence(stilbuch.normalize(x.text, lang))
        fact_ids = [f for f in x.fact_ids if f in status]
        weakest = min((_RANK[status[f]] for f in fact_ids), default=None)
        claims = x.evidence in ("belegt", "behauptet", "widerlegt")
        empty = act_id < 5 and stilbuch.is_open_claim(text, lang) and not set(fact_ids) & stilbuch.gap_facts(d.facts)
        if not text or not _fits(text) or numbers_missing(text, corpus_nums) or (claims and not fact_ids) or empty or (
                weakest is not None and x.evidence in _RANK and _RANK[x.evidence] > weakest):
            log.info("Onarım önerisi reddedildi (%s, %s): %s", x.sentence_id, x.action, text[:160])
            return None
        return text, fact_ids

    def _insert_after(self, act: PlanAct, s: PlanSentence, text: str, evidence: Evidence, fact_ids: list[str]) -> None:
        """Yeni cümle s'den sonra; bölümün kapanış sorusundan ve filmin son cümlesinden sonra değil, önce."""
        pos = next(i for i, t in enumerate(act.sentences) if t is s) + 1
        if pos == len(act.sentences) and (s.text.rstrip().endswith("?") if act.act_id < 5 else
                                          not ending_problems(act.sentences, self._finale, self.lang.code)):
            pos -= 1
        act.sentences.insert(pos, PlanSentence(id="", act_id=act.act_id, text=text, evidence=evidence,
                                               fact_ids=fact_ids, pause_before="none"))

    def add_facts(self, acts: list[PlanAct], d: Dossier, goal: int) -> int:
        """Onarılan metin goal kelimenin altındaysa kullanılmamış olgularla uzatılır (tek istek). Boş cümleler çıkınca
        metin 8:30'un altına düşer ve onarım seçilmezdi. Sınırı aşan "bilinmiyor" cümlelerinin payı da eklenir ki
        limit_open_claims onları çıkarabilsin. Kullanılmamış olgu yoksa hiçbir şey yapmaz: dolgu yok."""
        by_id = {s.id: s for a in acts for s in a.sentences}
        now = sum(s.words for s in by_id.values())
        empty = sorted(by_id[i].words for i in stilbuch.open_claims(acts, d.facts, self.lang.code))
        goal += sum(empty[:max(0, len(empty) - config.OPEN_CLAIMS_MAX)])
        told = {f for s in by_id.values() for f in s.fact_ids}
        unused = {f.id for f in unused_facts(d, told, goal - now)}
        if now >= goal or not unused:
            return 0
        early = early_sentences([s for a in acts for s in a.sentences], config.FIRST_MINUTE_S)
        prompt = f"""{narration_rules(self.lang.code)}

A finished documentary script is too short: {now} words, it needs at least {goal}. Add sentences that tell facts NOT USED
YET. Change nothing else.

FACTS (id | status | year | claim):
{facts_block(d)}
NOT USED YET: {', '.join(f.id for f in d.facts if f.id in unused)}

SCRIPT (sentence id [evidence|fact ids|pause] text):
{script_view(acts)}

Return about {-(-(goal - now) // 11)} fixes, all with action 'insert_after': sentence_id = the sentence after which the new
one is spoken, text = one new sentence, fact_ids = the fact it tells (each NOT USED YET fact once), evidence = its label.
Put every fact where the story needs it: same subject, right moment in time, mostly acts 2-4, never into the first minute
of the film (up to {early[-1].id if early else '-'}) and never after the last sentence of the film. It must follow from the
sentence before it, and the sentence after it must still refer to the right person and place."""
        try:
            res = self.llm.generate_json(prompt, RepairResult, system=self.system, temperature=0.6, label="repair-more")
        except LLMError as e:
            log.warning("Metin yeni olgularla uzatılamadı (%d kelime, hedef %d): %s", now, goal, e)
            return 0
        corpus_nums = numbers_in(d.corpus(), min_digits=1)
        added = 0
        for x in reversed(res.fixes):                 # aynı cümleden sonrakiler verilen sırada dursun
            s = by_id.get(x.sentence_id)
            act = next((a for a in acts if any(t is s for t in a.sentences)), None)
            if act is None or x.action != "insert_after" or not unused & set(x.fact_ids) or any(
                    s is e for e in early[:-1]):
                continue
            fix = self._checked_fix(x, act.act_id, d, corpus_nums)
            if fix:
                self._insert_after(act, s, fix[0], x.evidence, fix[1])
                unused -= set(fix[1])
                added += 1
        renumber(acts)
        log.info("Metin yeni olgularla uzatıldı: %d cümle, %d -> %d kelime (hedef %d).", added, now,
                 sum(s.words for a in acts for s in a.sentences), goal)
        return added

    def repair_sentences(self, acts: list[PlanAct], d: Dossier, crit: Critique, floor: int = 0) -> int:
        """Eleştirmenin ve kod denetiminin bulduğu cümleleri yazara TEK istekte düzelttirir (yeniden yaz, çıkar,
        kullanılmamış bir olguyla yeni cümle ekle). Bölümleri baştan yazdırmak ~4-8 istek harcıyor ve puanı çoğunlukla
        artırmıyordu (4 çalışmada 5->6, 5->3, 4->4, 4->4). Kaynaksız sayı, geçersiz olgu ya da olgudan güçlü etiket
        taşıyan öneri uygulanmaz. Metin floor kelimenin altına inmez: 21.12.2026 denemesinde yazar 24 cümle çıkarıp
        hiç eklemedi (1077 -> 808 kelime); sonra bölümleri uzatmak dolguyu geri getirirdi. Dönüş: değişiklik sayısı."""
        lang = self.lang.code
        by_id = {s.id: s for a in acts for s in a.sentences}
        style = stilbuch.check(acts, lang, d.corpus()).findings()
        first = self.open_issues(acts, d)
        issues = [f"{sid}: {m}" for sid, m in first.items()]
        issues += [f"{sid}: {m}" for sid, m in {**self.name_issue(acts), **self.ending_issue(acts)}.items()]
        issues += self.minute_issues(acts)
        issues += [f"{sid}: {'; '.join(m)}" for sid, m in name_findings(acts, crit.passing_names).items()]
        issues += [f"{i.sentence_id}: {i.problem} -> {i.fix}" for i in crit.issues
                   if i.sentence_id in by_id and i.sentence_id not in first]
        issues += [f"{sid}: {'; '.join(m)}" for sid, m in list(style.items())[:15]]
        issues += [f"{sid}: {m}" for sid, m in list(script_habits(acts).items())[:15]]
        if not issues and not crit.acts_to_rewrite:
            return 0
        told = {f for s in by_id.values() for f in s.fact_ids}
        ritual = stilbuch.RITUAL.get(lang, "")
        now = sum(s.words for s in by_id.values())
        unused = unused_facts(d, told, round(floor * config.LENGTH_MARGIN) - now)
        kept_out = {f.id for f in d.facts if f.id in d.side} - told - {f.id for f in unused}
        need = min(now, round(floor * config.LENGTH_MARGIN))
        # kısa metne yeni olgu varsa uzunluk payı da istenir (sonraki denetimler birkaç cümle siler)
        goal = min(max(now, round(floor * config.LENGTH_MARGIN)), now + 11 * len(unused))

        def words_after(r: RepairResult) -> int:
            total = now
            for x in r.fixes:
                s = by_id.get(x.sentence_id)
                if s is not None:
                    total += (len(x.text.split()) if x.action != "cut" else 0) - (
                        s.words if x.action != "insert_after" else 0)
            return total

        asked = False

        def long_enough(r: RepairResult) -> None:            # bir kez geri gönderilir; sonra çıkarma sınırlanır
            nonlocal asked
            if not asked and words_after(r) < 0.97 * need:       # birkaç sözcük için istek harcanmaz
                asked = True
                raise ValueError(f"your changes shorten the script from {now} to {words_after(r)} words, but it needs at "
                                 f"least {goal}. Cut less, or tell facts that are NOT USED YET with insert_after.")

        prompt = f"""{narration_rules(lang)}

You are repairing a finished documentary script. The chief editor scored it {crit.overall}/10 (hook {crit.hook_score},
pacing {crit.pacing_score}, clarity {crit.clarity_score}, originality {crit.originality_score}). Do not rewrite the
film: fix the weak sentences so that the whole reads as if one confident human author had written it in one go.

EDITOR'S ISSUES (worst first):
{chr(10).join('- ' + x for x in issues) or '-'}
WEAKEST ACTS (you may also improve other sentences there): {crit.acts_to_rewrite or '-'}

FACTS (id | status | year | claim):
{facts_block(d)}
NOT USED YET (the best material for new or replaced sentences): {', '.join(f.id for f in unused) or '-'}
{f"LEAVE OUT (other stories of the same place; the script is long enough without them): {', '.join(sorted(kept_out))}" if kept_out else ''}

SCRIPT (sentence id [evidence|fact ids|pause] text):
{script_view(acts)}

Return ONLY the changes, each with the sentence_id it refers to:
- action 'rewrite': text = the full new sentence (one or two sentences). Vary the sentence openings and rhythm; do
  not start neighbouring sentences with the same name; use pronouns where the reference is clear.
- action 'cut': the sentence repeats an earlier one or adds nothing (text empty). When you merge two sentences into
  one, also cut the second. The sentence after a cut must still refer to the right person and place.
- action 'insert_after': text = one new sentence after sentence_id that tells a documented fact NOT USED YET.
LENGTH: the script has {now} words and must have at least {goal} after your changes; replace what you cut with facts NOT
USED YET. {f"Keep '{ritual}' and the" if ritual else "Keep the"} closing
questions of acts 1-4 in place, and end the film on one short documented fact. evidence and fact_ids describe the NEW text; belegt, behauptet and widerlegt need
fact_ids, and a label can never be stronger than its weakest fact."""
        res = self.llm.generate_json(prompt, RepairResult, system=self.system, temperature=0.7, validate=long_enough,
                                     label="repair")
        corpus_nums = numbers_in(d.corpus(), min_digits=1)
        done = {"rewrite": 0, "cut": 0, "insert_after": 0}
        seen: set[tuple[str, str]] = set()
        cuts: list[PlanSentence] = []
        for x in res.fixes:
            s = by_id.get(x.sentence_id)
            if s is None or (x.sentence_id, x.action) in seen or stilbuch.is_ritual(s.text, lang) or (
                    x.action == "cut" and (x.sentence_id, "rewrite") in seen) or (
                    x.action == "rewrite" and (x.sentence_id, "cut") in seen):
                continue
            act = next((a for a in acts if any(t is s for t in a.sentences)), None)
            if act is None:
                continue
            if x.action == "cut":
                cuts.append(s)
                seen.add((x.sentence_id, x.action))
                continue
            fix = self._checked_fix(x, act.act_id, d, corpus_nums)
            if fix is None:
                continue
            text, fact_ids = fix
            if kept_out & set(fact_ids):
                log.info("Onarım %s: yan olgu eklenmedi (%s).", s.id, ", ".join(sorted(kept_out & set(fact_ids))))
                continue
            if x.action == "rewrite" and self._finale in s.fact_ids and self._finale not in fact_ids:
                log.info("Onarım %s: finalin olgusunu silen öneri alınmadı.", s.id)
                continue
            if x.action == "rewrite":
                log.info("Onarım %s: %s -> %s", s.id, s.text, text)
                s.text, s.evidence, s.fact_ids = text, x.evidence, fact_ids
            else:
                log.info("Onarım %s sonrasına yeni cümle: %s", s.id, text)
                self._insert_after(act, s, text, x.evidence, fact_ids)
            done[x.action] += 1
            seen.add((x.sentence_id, x.action))
        # Çıkarılacaklar en son ve en çok tekrar edenden başlayarak: metin alt sınırda kalırsa en az tekrar edenler durur
        rest = [s for a in acts for s in a.sentences]
        stems = {id(s): _content_stems(s.text) for s in rest}
        rank = {id(s): max((_overlap(stems[id(s)], stems[id(o)]) for o in rest if o is not s), default=0.0) for s in cuts}
        total = sum(s.words for s in rest)
        for s in sorted(cuts, key=lambda s: -rank[id(s)]):
            act = next(a for a in acts if any(t is s for t in a.sentences))
            closing = s is act.sentences[-1] and (s.text.rstrip().endswith("?") if act.act_id < 5 else
                                                  self._finale in s.fact_ids)
            if len(act.sentences) > 3 and not closing and total - s.words >= need:
                act.sentences = [t for t in act.sentences if t is not s]
                total -= s.words
                done["cut"] += 1
        renumber(acts)
        log.info("Cümle onarımı: %d yeniden yazıldı, %d/%d çıkarıldı, %d eklendi; %d -> %d kelime (en az %d).",
                 done["rewrite"], done["cut"], len(cuts), done["insert_after"], now, total, need)
        return sum(done.values())

    # -- 3c. "bilinmiyor" cümleleri --------------------------------------------- #
    def compare_open_claims(self, acts: list[PlanAct], d: Dossier) -> int:
        """"… ist nicht überliefert" diyen cümleler KAYNAĞIN TAMAMIYLA karşılaştırılır (tek istek; yalnızca daha önce
        bakılmamış cümleler). Yazar yalnızca olgu listesini görür: listede olmayanı "bilinmiyor" sanıyordu ve bu
        çoğu zaman yanlıştı (22.12.2026, Gundremmingen: kazanın nedeni kaynakta yazıyordu). Cevap kaynakta varsa
        olgu olarak dosyaya eklenir ve self._answers'a yazılır. Dönüş: cevabı bulunan cümle sayısı."""
        lang = self.lang.code
        ask = [s for a in acts for s in a.sentences
               if stilbuch.is_open_claim(s.text, lang) and s.text not in self._compared]
        if not ask or not d.sources:
            return 0
        by_id, srcs = {s.id: s for s in ask}, {s.id: s for s in d.sources}
        last_act = {s.id for a in acts if a.act_id == 5 for s in a.sentences}
        texts = "\n\n".join(f"### {s.id}: {s.title}\n{s.text}" for s in d.sources)
        prompt = f"""You are the fact-checker of a documentary in {self.lang.name}. The sentences below tell the viewer that
something is unknown, open or not recorded. Search the SOURCES for each of them: does a source answer it, fully or in
part?

SENTENCES:
{chr(10).join(f"{s.id}: {s.text}" for s in ask)}

FACTS THE FILM ALREADY HAS:
{facts_block(d)}

SOURCES:
{texts}

Return one entry in answers for every sentence a source answers (such a sentence is false and must go): sentence_id;
source_id; evidence_quote = the exact, unchanged words of the source (8-30 words); claim = ONE plain sentence in
{self.lang.name}, at most {stilbuch.SENTENCE_MAX} words, that gives the viewer the answer; status = belegt, behauptet
(attributed or alleged) or spekulativ; year = the year it happened or ''. Leave out sentences the sources do not
answer, and sentences whose answer would only restate the question or a fact listed above: a claim must tell the
viewer something new. Also leave out sentences whose matter really is open: the sources give only a range, conflicting
figures, an estimate or a plan for the future. Never use knowledge from outside the sources."""
        try:
            res = self.review_json(prompt, OpenAnswers, temperature=0.1, label="open-claims")
        except LLMError as e:
            log.warning("'Bilinmiyor' cümleleri kaynakla karşılaştırılamadı (%d cümle): %s", len(ask), e)
            return 0
        self._compared.update(s.text for s in ask)
        found = 0
        for x in res.answers:
            s, src = by_id.get(x.sentence_id), srcs.get(x.source_id)
            claim = clean_sentence(stilbuch.normalize(x.claim, lang)) if x.claim.strip() else ""
            if s is None or src is None or not claim or s.text in self._answers or stilbuch.is_open_claim(claim, lang):
                continue
            if not quote_supported(x.evidence_quote, src.shingle_set()) or \
                    numbers_missing(claim, numbers_in(src.text, min_digits=1)):
                log.info("Kaynaktaki cevap doğrulanamadı (%s): %s", s.id, claim)
                continue
            fact = same_fact(claim, d.facts)
            # 5. bölüm "Was wir nicht wissen": yalnızca kesin bilgi cümleyi yanlış yapar. 22.12.2026 denemesinde kaynağın
            # "200 ile 400 arası" ve "Endlager hazır olunca" demesi bölümün iki açık noktasını sildirdi.
            if s.id in last_act and "belegt" != (fact.status if fact else x.status):
                log.info("5. bölümdeki açık nokta kalıyor (%s): %s | kaynak: %s", s.id, s.text, claim)
                continue
            if fact is None:
                fact = FactOut(id=f"F{next_fact_id(d.facts)}", claim=claim, source_id=src.id,
                               evidence_quote=x.evidence_quote, status=x.status, year=x.year, on_topic=True)
                d.facts.append(fact)
            self._answers[s.text] = fact.id
            found += 1
            log.info("Yanlış 'bilinmiyor' (%s): %s -> kaynakta var, %s: %s", s.id, s.text, fact.id, fact.claim)
        log.info("'Bilinmiyor' diyen %d cümle kaynakla karşılaştırıldı: %d tanesinin cevabı kaynakta.", len(ask), found)
        return found

    def open_issues(self, acts: list[PlanAct], d: Dossier) -> dict[str, str]:
        """Onarım isteğinin başına giren sorunlar: kaynakta cevabı olan ya da dayanaksız "bilinmiyor" cümleleri."""
        facts = {f.id: f for f in d.facts}
        empty = set(stilbuch.open_claims(acts, d.facts, self.lang.code))
        out: dict[str, str] = {}
        for s in (s for a in acts for s in a.sentences):
            fact = facts.get(self._answers.get(s.text, ""))
            if fact is not None:
                out[s.id] = (f"FALSE: the source answers this. {fact.id}: {fact.claim} -> rewrite: tell this answer "
                             f"(fact_ids {fact.id}), or cut the sentence if another one already tells it")
            elif s.id in empty:
                out[s.id] = ("empty: it only says that something is unknown, and no FACT says so -> rewrite it with a "
                             "fact that is NOT USED YET, or cut it; never as another 'not known' sentence")
        return out

    def settle_open_claims(self, acts: list[PlanAct], d: Dossier) -> int:
        """Onarımdan sonra hâlâ duran yanlış "bilinmiyor" cümleleri kodla düzeltilir: yerine kaynaktaki cevap gelir;
        cevap filmde zaten anlatılıyorsa cümle çıkar (bölüm başına en az 3 cümle kalır)."""
        facts = {f.id: f for f in d.facts}
        n = 0
        for a in acts:
            for s in list(a.sentences):
                fact = facts.get(self._answers.get(s.text, ""))
                if fact is None:
                    continue
                told = any(fact.id in o.fact_ids for b in acts for o in b.sentences if o is not s)
                if told and len(a.sentences) > 3:
                    a.sentences = [o for o in a.sentences if o is not s]
                else:
                    s.text, s.evidence, s.fact_ids = clean_sentence(fact.claim), fact.status, [fact.id]
                n += 1
        if n:
            renumber(acts)
            log.info("Yanlış 'bilinmiyor' cümlesi kodla düzeltildi: %d", n)
        return n

    def limit_open_claims(self, acts: list[PlanAct], d: Dossier, floor: int) -> int:
        """Sınırı (OPEN_CLAIMS_MAX) aşan dayanaksız "bilinmiyor" cümleleri çıkarılır; metin floor kelimenin altına
        inmez (kalan fazlalık senaryoyu zayıf sayar: main.hold_reasons). Kısa olanlar önce: en çok cümle öyle çıkar."""
        ids = set(stilbuch.open_claims(acts, d.facts, self.lang.code))
        extra = len(ids) - config.OPEN_CLAIMS_MAX
        total = sum(s.words for a in acts for s in a.sentences)
        cut = 0
        for s in sorted((s for a in acts for s in a.sentences if s.id in ids), key=lambda s: s.words):
            act = next(a for a in acts if any(o is s for o in a.sentences))
            if cut >= extra or total - s.words < floor:
                break
            if len(act.sentences) > 3:
                act.sentences = [o for o in act.sentences if o is not s]
                total -= s.words
                cut += 1
        if cut:
            renumber(acts)
        if extra > 0:
            log.info("Dayanaksız 'bilinmiyor' cümlesi: %d (sınır %d), %d tanesi çıkarıldı.", len(ids),
                     config.OPEN_CLAIMS_MAX, cut)
        return cut

    # -- 4. doğrulayıcı ------------------------------------------------------- #
    def fact_check(self, acts: list[PlanAct], d: Dossier) -> dict[str, object]:
        corpus_nums = numbers_in(d.corpus(), min_digits=1)
        by_id = {s.id: s for a in acts for s in a.sentences}
        det = {sid: numbers_missing(s.text, corpus_nums) for sid, s in by_id.items()}
        det = {k: v for k, v in det.items() if v}

        def validate(r: FactCheckResult) -> None:
            bad = [f.sentence_id for f in r.flags if f.sentence_id not in by_id]
            if bad:
                raise ValueError(f"unknown sentence ids: {bad[:5]}")

        det_txt = "\n".join(f"{k}: numbers not found in any source: {v}" for k, v in det.items())
        style = stilbuch.check(acts, self.lang.code, d.corpus())
        honesty = [f"{sid}: labelled '{by_id[sid].evidence}' but cites no fact" for sid in style.no_facts] + \
                  [f"{sid}: claims that released/declassified files or protocols show something; no FACT says so"
                   for sid in style.archive] + \
                  [f"{sid}: '{by_id[sid].evidence}' sentence stated as plain fact (no attribution or hedge)"
                   for sid in style.no_marker]
        det_txt = "\n".join(x for x in (det_txt, *honesty) if x) or "(none)"
        prompt = f"""You are the fact-checker. Check the voice-over script against the verified facts.

FACTS (id | status | year | claim [source: exact quote]):
{facts_block(d, with_quotes=True)}

SCRIPT:
{script_view(acts)}

AUTOMATIC FINDINGS (must be addressed; numbers/years listed appear in NO source):
{det_txt}

Flag a sentence only if it (a) states something the facts do not support, (b) sounds more certain than the fact's
status allows, (c) contradicts a fact, (d) contains a number/year not in the sources, (e) retells information an
EARLIER sentence already gave (verdict 'repeated'; name the earlier id in reason; flag the later one only),
(f) invents a scene detail (time of day, weather, feelings) or draws an inference no fact draws (e.g. treats a trait
that was common in the whole period as evidence of origin, or pits two findings against each other that no fact
presents as a contradiction), or (g) uses an absolute word (eindeutig, schlagartig, beweist, endgültig, bricht
zusammen, 'proves') where the fact only suggests, attributes or says 'probably' (verdict 'overstated' for f and g),
(h) presents knowledge as coming from released, declassified or newly found files, documents or protocols when no
FACT says so (verdict 'overstated'; the replacement states the fact plainly or names the real source), or
(i) carries the label belegt/behauptet/widerlegt without a supporting fact (verdict 'unsupported').
For each flag give replacement_text: same language, same narrative function, one or two sentences of at most
{stilbuch.SENTENCE_MAX} words each, fixed by hedging, attributing or removing the unsupported detail; a behauptet or
spekulativ replacement must say so in words ('laut …', 'soll', 'vermutlich'), but never write that something 'ist
nicht bekannt/belegt/überliefert' instead: if nothing is left to tell, leave replacement_text empty and the sentence
is cut. replacement_evidence: the correct label. For 'repeated' leave replacement_text empty: the sentence is cut.
The last sentences of the film may name the place or person of the opening again in a few words: that is no repetition.
Return an empty flags list if everything is supported."""
        llm_check = "ok"
        try:
            res = self.review_json(prompt, FactCheckResult, temperature=0.1, validate=validate, label="factcheck")
        except LLMError as e:   # hiçbir model çalışmadı: yalnızca kod tabanlı sayı kontrolü uygulanır
            log.warning("LLM olgu denetimi çalışmadı, yalnızca sayı/yıl kontrolü uygulanıyor: %s", e)
            res, llm_check = FactCheckResult(flags=[]), "skipped"
        stats: dict[str, object] = {"flagged": len(set(det) | {f.sentence_id for f in res.flags}),
                                    "replaced": 0, "deleted": 0, "repeated": 0, "llm_check": llm_check}
        unfixed: set[str] = set()
        order = list(by_id)
        repeats = [f for f in res.flags if f.verdict == "repeated" and f.sentence_id in by_id
                   and f.sentence_id not in det and order.index(f.sentence_id) > 0]
        for f in repeats[:MAX_REPEAT_CUTS]:
            unfixed.add(f.sentence_id)
            stats["repeated"] += 1
        for f in res.flags:
            if f.sentence_id not in by_id or f.verdict == "repeated":
                continue
            s = by_id[f.sentence_id]
            new = clean_sentence(stilbuch.normalize(f.replacement_text, self.lang.code)) \
                if f.replacement_text.strip() else ""
            if new and _fits(new) and not numbers_missing(new, corpus_nums):
                s.text, s.evidence = new, f.replacement_evidence
                stats["replaced"] += 1
            else:
                unfixed.add(s.id)
        # düzeltilemeyen veya hâlâ kaynaksız sayı içeren cümleleri sil (perde başına en az 3 cümle kalsın)
        for a in acts:
            for s in list(a.sentences):
                if (s.id in unfixed or numbers_missing(s.text, corpus_nums)) and len(a.sentences) > 3:
                    a.sentences.remove(s)
                    stats["deleted"] += 1
        renumber(acts)
        log.info("Doğrulama: %s", stats)
        return stats

    def text_snapshot(self, acts: list[PlanAct]) -> dict[int, str]:
        """Olgu denetiminden çıkan metin (cümle nesnesi -> normalize metin); son denetim değişenleri buna göre bulur."""
        return {id(s): clean_sentence(stilbuch.normalize(s.text, self.lang.code)) for a in acts for s in a.sentences}

    # -- 4e. son olgu denetimi ---------------------------------------------------- #
    def recheck_facts(self, acts: list[PlanAct], d: Dossier, before: dict[int, str]) -> dict[str, object]:
        """Üslup onarımı ve lektorat olgu denetiminden SONRA çalışır: o adımların değiştirdiği cümleler yeniden
        denetlenir (yeniden yazım bir 'soll'u düşürüp iddiayı kesinleştirebilir). Düzeltilemeyen cümle olgu
        denetiminden çıkan haline döner; o da yoksa silinir (perde başına en az 3 cümle kalır)."""
        changed = [s for a in acts for s in a.sentences if before.get(id(s)) != s.text]
        stats: dict[str, object] = {"rechecked": len(changed), "replaced": 0, "reverted": 0, "deleted": 0,
                                    "llm_check": "ok"}
        if not changed:
            return stats
        corpus_nums = numbers_in(d.corpus(), min_digits=1)
        ids = {s.id for s in changed}

        def validate(r: FactCheckResult) -> None:
            bad = [f.sentence_id for f in r.flags if f.sentence_id not in ids]
            if bad:
                raise ValueError(f"flag only the sentences to check; unknown or unchanged ids: {bad[:5]}")

        lines = "\n".join(f"{s.id} [{s.evidence}|{','.join(s.fact_ids) or '-'}] {s.text}" for s in changed)
        prompt = f"""You are the fact-checker doing the FINAL check after copy editing. The sentences below were
reworded after the first fact check. Check ONLY these sentences against the verified facts.

FACTS (id | status | year | claim [source: exact quote]):
{facts_block(d, with_quotes=True)}

FULL SCRIPT (context only):
{script_view(acts)}

SENTENCES TO CHECK (id [label|fact ids] text):
{lines}

Flag a sentence only if the rewording (a) states something the facts do not support, (b) sounds more certain than
the fact's status allows (e.g. a dropped 'laut', 'soll' or 'Unklar bleibt'), (c) contradicts a fact, (d) contains a
number/year not in the sources, or (e) carries the label belegt/behauptet/widerlegt without a supporting fact.
For each flag give replacement_text (same language, same narrative function, at most {stilbuch.SENTENCE_MAX} words
per sentence; behauptet/spekulativ must say so in words, but never replace a claim by 'ist nicht bekannt/belegt') and
replacement_evidence. Do not use the verdict
'repeated'. Return an empty flags list if every sentence is supported."""
        try:
            res = self.review_json(prompt, FactCheckResult, temperature=0.1, validate=validate, label="factcheck-final")
        except LLMError as e:
            log.warning("Son olgu denetimi çalışmadı (değişen %d cümle denetlenmedi): %s", len(changed), e)
            stats["llm_check"] = "skipped"
            return stats
        by_id = {s.id: s for s in changed}
        drop: set[int] = set()
        for f in res.flags:
            s = by_id.get(f.sentence_id)
            if s is None:
                continue
            new = clean_sentence(stilbuch.normalize(f.replacement_text, self.lang.code)) \
                if f.replacement_text.strip() else ""
            if new and f.verdict != "repeated" and _fits(new) and not numbers_missing(new, corpus_nums):
                log.info("Son olgu denetimi %s (%s): %s -> %s", s.id, f.verdict, s.text, new)
                s.text, s.evidence = new, f.replacement_evidence
                stats["replaced"] += 1
            elif before.get(id(s)):
                log.info("Son olgu denetimi %s: düzeltilemedi, olgu denetimindeki haline dönüldü", s.id)
                s.text = before[id(s)]
                stats["reverted"] += 1
            else:
                drop.add(id(s))
        for a in acts:
            for s in list(a.sentences):
                if id(s) in drop and len(a.sentences) > 3:
                    a.sentences.remove(s)
                    stats["deleted"] += 1
        if stats["deleted"]:
            renumber(acts)
        return stats

    # -- 4b. lektorat ----------------------------------------------------------- #
    def proofread(self, acts: list[PlanAct], d: Dossier) -> int:
        """Yalnızca yazım/dilbilgisi düzeltir. Anlamı değiştiren veya sayı kaybettiren öneriler reddedilir. Aynı istekte
        kanıt kartlarına yazılacak olgu metinlerinin yazımı da denetlenir (27.12.2026: kartta 'aliierten' çıktı)."""
        by_id = {s.id: s for a in acts for s in a.sentences}
        used = {f for s in by_id.values() for f in s.fact_ids}
        cards = {f.id: f for f in d.facts if f.id in used}
        corpus_nums = numbers_in(d.corpus(), min_digits=1)
        prompt = f"""You are the copy editor of a documentary voice-over in {self.lang.name}.
Fix ONLY spelling, grammar, inflection and punctuation errors (wrong verb forms, missing genitive endings, wrong
case endings, typos). Also rewrite years and amounts that are spelled out in words as digits (e.g. 2008), but never
'beide', 'zum ersten Mal', 'ein' or 'eine'.
Do NOT change wording, style, facts, names or meaning. Return only the sentences you changed, each with its id
and the full corrected sentence. Return an empty list if nothing needs fixing.
The CARD TEXTS are printed on screen as they stand. In them fix ONLY misspelled words (typos, missing or doubled letters):
no rewording, no changed names, quotes or numbers, and do not turn number words into digits. sentence_id = the card's id.

SCRIPT:
{script_view(acts)}

CARD TEXTS:
{chr(10).join(f"{f.id}: {f.claim}" for f in cards.values()) or "-"}"""
        try:
            res = self.review_json(prompt, ProofreadResult, temperature=0.0, label="proofread")
        except LLMError as e:
            log.warning("Lektorat çalışmadı, metin olduğu gibi kullanılıyor: %s", e)
            return 0
        fixed = 0
        for c in res.corrections:
            if c.sentence_id in cards:
                fact, new = cards[c.sentence_id], " ".join(c.corrected_text.split())
                if new and new != fact.claim:
                    good = card_fix_ok(fact.claim, new, d.corpus())
                    log.info("Kart yazımı %s%s: %s -> %s", fact.id, "" if good else " reddedildi", fact.claim, new)
                    if good:
                        fact.claim = new
                        fixed += 1
                continue
            s = by_id.get(c.sentence_id)
            if s is None or not c.corrected_text.strip():
                continue
            new = clean_sentence(c.corrected_text)
            if new == s.text:
                continue
            ratio = difflib.SequenceMatcher(None, s.text, new).ratio()
            lost_nums = set(_NUM_TOKEN.findall(s.text)) - set(_NUM_TOKEN.findall(new))
            if len(_WORD_NUMBERS.findall(new)) < len(_WORD_NUMBERS.findall(s.text)):
                log.info("Lektorat önerisi reddedildi (%s, sözcük yerine rakam): %s", s.id, new)
                continue
            if ratio < 0.8 or lost_nums or numbers_missing(new, corpus_nums) or not _fits(new):
                log.info("Lektorat önerisi reddedildi (%s, benzerlik %.2f): %s", s.id, ratio, new)
                continue
            log.info("Lektorat %s: %s -> %s", s.id, s.text, new)
            s.text = new
            fixed += 1
        return fixed

    # -- 4c. üslup onarımı (Stilbuch) -------------------------------------------- #
    def style_repair(self, acts: list[PlanAct], d: Dossier) -> int:
        """Kod denetiminin bulduğu cümleleri (uzun cümle, 'du', kesinlik ifadesi eksik, uydurma arşiv çerçevesi,
        abartılı sıfat) tek istekte düzelttirir. Olgu ve sayı kaybettiren ya da yeni sayı ekleyen öneri reddedilir;
        düzeltme denetimden daha kötü çıkarsa eski cümle kalır. Onarımdan sonra hâlâ duran, bir daha dönmeyen kişi adları
        da aynı istekte görevleriyle değiştirilir (27.12.2026: 35 saniyede altı ad ve üç takma ad)."""
        lang = self.lang.code
        corpus = d.corpus()
        find = {sid: list(m) for sid, m in stilbuch.check(acts, lang, corpus).findings().items()}
        names = name_findings(acts, [n for n in self._passing if passing_name(n, acts, self._title)])
        for sid, m in names.items():
            find.setdefault(sid, []).extend(m)
        targets = [s for a in acts for s in a.sentences if s.id in find][:30]
        if not targets:
            return 0
        corpus_nums = numbers_in(corpus, min_digits=1)
        lines = "\n".join(f"{s.id} [{s.evidence}|{','.join(s.fact_ids) or '-'}] {s.text}\n    PROBLEMS: "
                          f"{'; '.join(find[s.id])}" for s in targets)
        prompt = f"""You are the line editor of a documentary voice-over in {self.lang.name}. Fix ONLY the listed
problems in these sentences, following the house style below. Keep every fact, name and number (drop a person's name only
where a PROBLEM asks for the role instead); add nothing that
is not in the sentence or in the FACTS. A long sentence may become two short sentences (one fact each). Keep the
evidence label true: a behauptet or spekulativ sentence must say so in words. Return only the sentences you
changed (id + full new text); return an empty list if nothing can be fixed.

{stilbuch.rules(lang)}

FACTS (id | status | year | claim):
{facts_block(d)}

SENTENCES TO FIX:
{lines}"""
        try:
            res = self.review_json(prompt, ProofreadResult, temperature=0.2, label="style")
        except LLMError as e:
            log.warning("Üslup onarımı çalışmadı, metin olduğu gibi kullanılıyor: %s", e)
            return 0
        by_id = {s.id: s for s in targets}
        fixed = 0
        for c in res.corrections:
            s = by_id.get(c.sentence_id)
            if s is None or not c.corrected_text.strip():
                continue
            new = clean_sentence(stilbuch.normalize(c.corrected_text, lang))
            lost = set(_NUM_TOKEN.findall(s.text)) - set(_NUM_TOKEN.findall(new))
            ratio = difflib.SequenceMatcher(None, s.text, new).ratio()
            trial = PlanSentence(id=s.id, act_id=s.act_id, text=new, evidence=s.evidence, fact_ids=s.fact_ids)
            before = len(find.get(s.id, []))
            after = len(stilbuch.check([PlanAct(act_id=s.act_id, name="", sentences=[trial])], lang, corpus)
                        .findings().get(s.id, [])) + sum(packaging.mentions(n, new) for n in self._passing
                                                        if packaging.mentions(n, s.text))
            if lost or numbers_missing(new, corpus_nums) or not _fits(new) or ratio < 0.35 or after >= before:
                log.info("Üslup önerisi reddedildi (%s, benzerlik %.2f, sorun %d->%d): %s", s.id, ratio, before,
                         after, new)
                continue
            log.info("Üslup %s: %s -> %s", s.id, s.text, new)
            s.text = new
            fixed += 1
        return fixed

    def finalize_style(self, acts: list[PlanAct], d: Dossier) -> stilbuch.StyleReport:
        """Son temizlik (kod, token yok): kısaltmalar açılır; olgusu olmayan 'belegt/behauptet/widerlegt' etiketi
        geçişe indirilir (ekranda damga basılmasın); olgusuz ve hâlâ uydurma arşiv çerçevesi ya da 'du' hitabı
        taşıyan cümleler silinir (perde başına en az 3 cümle kalır)."""
        lang = self.lang.code
        for a in acts:
            for s in a.sentences:
                s.text = clean_sentence(stilbuch.normalize(s.text, lang))
        rep = stilbuch.check(acts, lang, d.corpus())
        bad = set(rep.archive) | set(rep.address)
        dropped = []
        for a in acts:
            for s in list(a.sentences):
                if s.id in bad and not s.fact_ids and len(a.sentences) > 3:
                    a.sentences.remove(s)
                    dropped.append(s.id)
                elif s.evidence in ("belegt", "behauptet", "widerlegt") and not s.fact_ids:
                    log.info("Etiket düzeltildi (%s: '%s' ama olgu yok -> ueberleitung): %s", s.id, s.evidence, s.text)
                    s.evidence = "ueberleitung"
        if dropped:
            log.info("Üslup: olgusuz %d cümle silindi (uydurma arşiv çerçevesi / 'du' hitabı): %s", len(dropped),
                     dropped)
        renumber(acts)
        return stilbuch.check(acts, lang, d.corpus())

    # -- 6b. fragman editörü (YouTube Short) ------------------------------------ #
    # -- 4b. Short -------------------------------------------------------------- #
    def make_short(self, acts: list[PlanAct], seo: SeoOut | SeoPlan, d: Dossier) -> ShortPlan:
        """Short'un kendi hikâyesi; yazılamaz ya da olgulara uymazsa eski yol: belgeselden seçilen hazır cümleler."""
        story = None
        if config.SHORT_STORY:
            try:
                story = self.write_short(acts, seo, d)
            except Exception as e:  # noqa: BLE001 - yeni adım senaryoyu durdurmaz
                log.warning("Short hikâyesi yazılamadı: %s", " ".join(str(e).split())[:300] or repr(e))
            if story is None:
                log.warning("Short belgeselin hazır cümlelerinden kurulacak.")
        return story or self.pick_short(acts, seo)

    def write_short(self, acts: list[PlanAct], seo: SeoOut | SeoPlan, d: Dossier) -> ShortPlan | None:
        """Short'un kendi metni (28.12.2026). Belgeselden seçilen cümleler tek başına kopuk kalıyordu: Tokyo Rose Short'unda
        kadının kim olduğu, neyle suçlandığı ve sonu söylenmiyordu ("Niemand blickt durch!"). Yalnızca belgeselde anlatılmış
        olgular; ikinci bir model olguları, konuyu bilmeyen bir okur da anlaşılırlığı denetler. Sorun varsa bir kez yeniden
        yazılır. Olgu hatası kalırsa None; anlaşılmayan yer kalırsa daha az sorunlu olan sürüm kullanılır. Belgeselin kırılması,
        finali ve başlığındaki sorunun cevabı söylenmez, son cümle bir kapıyı açık bırakır (kanal sahibi: "asıl videoda
        anlatacağın herşeyi anlattın"). En çarpıcı an ilk cümlededir: 29.12.2026'nın Canossa Short'unda kralın üç gün yalvarması
        sona kalmış, metin sıradan bir olayla bitmişti. Çatışma ilk 10 saniyede gelir, geçmiş en çok iki kısa cümledir: o
        Short'ta 4-20. saniyeler geçmişi anlatıyordu, izleyicinin çoğu orada gitti (02.01.2027)."""
        lang = self.lang.code
        lo, hi = config.SHORTS_TARGET_S[0], config.SHORTS_TARGET_S[1] - 4      # yıllar okununca uzar, sınır aşılmasın
        told = {f for a in acts for s in a.sentences for f in s.fact_ids} - set(d.side)
        facts = {f.id: f for f in d.facts if f.id in told and f.status in ("belegt", "behauptet")}
        numbers = numbers_in(" ".join(f"{f.claim} {f.year} {f.evidence_quote}" for f in facts.values()))
        gaps = stilbuch.gap_facts(facts.values())
        held = {f for f in (self._twist, self._finale) if f in facts}
        sents = [s for a in acts for s in a.sentences if not s.aphorism]
        covered = {b.id for a, b in zip(sents, sents[1:]) if a.graphic is not None and a.graphic.span > 1}
        seen = {s.id: s for s in sents if s.graphic is None and s.id not in covered        # grafik 9:16'da yarım kalır
                and not held & set(s.fact_ids)}

        def seconds(o: ShortStoryOut) -> float:
            return sum(len(x.text.split()) * 60 / config.WORDS_PER_MINUTE + config.SENTENCE_GAP_S for x in o.lines)

        asked = False

        def validate(o: ShortStoryOut) -> None:
            nonlocal asked
            errs = [] if asked else self._short_cover_errors(o, " ".join(x.text for x in o.lines)) + [
                f"line {i}: '{t}' is too long for one hearing, make it two short sentences"
                for i, x in enumerate(o.lines, 1) for t in stilbuch.split_sentences(x.text) if len(t.split()) > SHORT_SENTENCE[2]] + [
                f"line {i} tells a HELD BACK fact; only the last line may point at one"
                for i, x in enumerate(o.lines[:-1], 1) if held & set(x.fact_ids)] + [
                f"line {i}: write the royal numeral as it is spoken ('Heinrich der Vierte')"
                for i, x in enumerate(o.lines, 1) if lang == "de" and _ROYAL.search(x.text)]
            if not asked and o.lines and o.opening_fact in facts.keys() - held - set(o.lines[0].fact_ids):
                errs.append(f"line 1 must open with your opening_fact {o.opening_fact}; now that moment comes later or never")
            if not asked and o.lines:
                first = stilbuch.split_sentences(o.lines[0].text)[:1]
                if first and len(first[0].split()) > SHORT_OPENING[0]:
                    errs.append(f"line 1: '{first[0]}' is too slow, say the event in at most {SHORT_OPENING[0]} words")
                at = next((i for i, x in enumerate(o.lines, 1) if o.conflict_fact in x.fact_ids), 0)
                by = sum(len(x.text.split()) for x in o.lines[:at])
                if o.conflict_fact in facts.keys() - held and not 0 < by <= SHORT_OPENING[1]:
                    errs.append(f"the conflict (conflict_fact {o.conflict_fact}) must be told within the first {SHORT_OPENING[1]} words, "
                                f"now it {f'ends at word {by}' if at else 'never comes'}: put it right after line 1, explain the past later")
            if not asked and o.lines and held and not held & set(o.lines[-1].fact_ids):
                errs.append("the last line is only the next event of the story; point at a HELD BACK fact without telling it: say "
                            "that there is an answer, not what it is")
            asked = asked or bool(errs)          # bir kez sorulur, Short'u durdurmaz
            if not SHORT_LINES[0] <= len(o.lines) <= SHORT_LINES[1]:
                errs.append(f"write {SHORT_LINES[0]}-{SHORT_LINES[1]} lines")
            if not lo <= seconds(o) <= hi:
                errs.append(f"spoken length is ~{seconds(o):.0f}s; it must be {lo}-{hi}s")
            for i, x in enumerate(o.lines, 1):
                ids = [f for f in x.fact_ids if f in facts]
                bad = numbers_missing(x.text, numbers)
                why = [w for w, hit in (
                    ("needs fact_ids from FACTS", not ids),
                    (f"has more than {stilbuch.SENTENCE_MAX} words", len(x.text.split()) > stilbuch.SENTENCE_MAX),
                    (f"says {', '.join(bad)}, which no FACT says", bool(bad)),
                    ("is a question", x.text.rstrip().endswith("?")),
                    ("says that something is unknown, but its fact does not",
                     stilbuch.is_open_claim(x.text, lang) and not gaps & set(ids)),
                    ("speaks to the viewer", stilbuch.addresses_viewer(x.text, lang)),
                    ("uses the file-opening phrase", stilbuch.is_ritual(x.text, lang)),
                    ("uses time-bound wording", bool(_DATED.search(x.text)))) if hit]
                errs += [f"line {i} {w}" for w in why]
            errs += self._short_title_errors(o)
            if errs:
                raise ValueError("; ".join(errs))

        def picture(s: PlanSentence) -> str:
            return "; ".join(dict.fromkeys(sh.archive_subject for sh in s.shots if sh.archive_subject))

        listed = "\n".join(f"{s.id}{f' [shows: {picture(s)}]' if picture(s) else ''}: {s.text}" for s in seen.values())
        words = [round((x - 7 * config.SENTENCE_GAP_S) * config.WORDS_PER_MINUTE / 60) for x in (lo + 1, hi - 8)]
        base = f"""You write the narration of a vertical YouTube Short of {lo}-{hi} seconds for {config.CHANNEL_NAME}. It is a small story of its
own, spoken by the narrator of the documentary below. The viewer is scrolling, has never heard of this topic, knows none of its
names. After hearing the Short ONCE they know who and what it is about, and want the one answer that only the documentary gives.

ONE POINT (main_point), written first: the single thing this viewer will remember, in one plain sentence in {self.lang.name}.
Every line serves this point. Leave out every fact, figure, name and side story it does not need, however interesting: a Short
that also mentions the cost of the trial, the reward and the number of suspects loses its viewers halfway.
opening_fact, chosen second: the id of the FACT with the most striking moment of the story, the one a stranger sees before their
eyes (a king begs outside a castle for 3 days), but never a HELD BACK one. Line 1 tells it, even if other things happened earlier. Never keep it for the end.
conflict_fact, chosen third: the id of the FACT with the clash or the wrong that makes a stranger angry or curious: who stands against
whom, what injustice was done, what is at stake. Not a HELD BACK one. It is told within the first {SHORT_OPENING[1]} words (10 seconds).
door, written fourth: the one question that stays in the viewer's head after the last line and that only the documentary answers.

THE STORY (lines), in {self.lang.name}
- {SHORT_LINES[0]}-{SHORT_LINES[1]} lines, together {words[0]}-{words[1]} words; stop as soon as the point is told. Each line is one or two spoken
  sentences, at most {stilbuch.SENTENCE_MAX} words, historical present.
- Short, simple sentences: {SHORT_SENTENCE[0]}-{SHORT_SENTENCE[1]} words, one statement each, never more than {SHORT_SENTENCE[2]}. A subclause becomes its own sentence.
- Line 1 is the striking documented event itself, one sentence of at most {SHORT_OPENING[0]} words: who (the name AND what this person or thing
  is: 'die Amerikanerin Iva Toguri', or the role alone if that is shorter), what happens, when. Viewers swipe away within 2-3
  seconds: no setup, no bare figure, no riddle, no mood.
- Lines 2-3 are the conflict, never the background: 'Der deutsche König fleht drei Tage vor einer Burg. Drinnen sitzt sein Gegner: der
  Papst.' Most viewers leave between second 4 and 20, exactly where a Short starts to explain.
- Only then the background, as little as a stranger needs: at most {SHORT_BACKGROUND} short sentences in the whole Short that merely
  explain (a definition, a membership, an earlier step). Then on to the first surprise, told completely: the Short keeps its own promise.
- HELD BACK for the documentary: the answer to the question in its title, its great turn and its ending (what became of the person
  or the matter). Never say or hint what they are, not on screen either.
- The last line leaves exactly one door open (door): a true, concrete statement that shows there is an answer without giving it
  ('Warum, kommt erst 27 Jahre später heraus.' / 'Es sieht aus wie eine Demütigung. Die meisten Historiker sehen darin etwas
  anderes.'). The next event of the story is no door: after 'Dann vermittelt eine Verwandte.' the Short simply stops. Its
  fact_ids name the HELD BACK fact behind the door. No question, no moral, no exaggeration, no empty mystery, and never a word
  about the film, the video or the channel.
- ONE thread: one person or thing, told as cause and consequence. Every line follows from the one before it; 'er' and 'sie' always
  mean the person named last.
- Every name, nickname, office and foreign term is explained in plain words the moment it is first heard. At most two
  people by name; everybody else by role. Nothing may point at something the Short has not told ('der Vertrag', 'das Phantom').
- Each line says only what its fact_ids say. A 'behauptet' fact is told as a claim ('Laut …', 'soll …'). Numbers and dates
  exactly as in FACTS.
- Royal numerals as they are spoken: 'Heinrich der Vierte', never 'Heinrich IV.' (only the title may write it so).
- Calm and exact, no adjectives of excitement. Never speak to the viewer, never 'Öffnen wir die Akte'.
TONE EXAMPLE (another topic; copy the clarity, never the facts):
{SHORT_EXAMPLE}

picture_id for each line: the id of the documentary sentence whose pictures run under it. Choose the one that shows the person,
place or thing of the line; a different id for every line; only ids from DOCUMENTARY.

ON SCREEN
{SHORT_PACK_RULES}

FULL FILM TITLE: {seo.title}

FACTS (id | status | year | claim):
{chr(10).join(f"{f.id}{' HELD BACK' if f.id in held else ''} | {f.status} | {f.year or '-'} | {f.claim}" for f in facts.values())}

DOCUMENTARY (id [what its pictures show]: text):
{listed}"""
        best: tuple[tuple[int, int], ShortStoryOut] | None = None
        ask = base
        for attempt in range(1 + SHORT_REWRITES):
            try:
                o = self.judge.generate_json(ask, ShortStoryOut, system=self.system, temperature=0.6, validate=validate,
                                             label="short-story", main=config.WRITER_MODELS[:config.WRITER_MAIN_COUNT],
                                             last_resort=config.WRITER_MODELS[config.WRITER_MAIN_COUNT:],
                                             waits=config.LLM_ROUND_WAITS_S[:1])
                for x in o.lines:
                    x.text = short_line(stilbuch.normalize(x.text, lang))
                    x.fact_ids = [f for f in x.fact_ids if f in facts]
                wrong, told_all = self._short_fact_problems(o, facts, held, seo.title)
            except LLMError as e:
                if best is None:
                    raise
                log.warning("Short'un ikinci sürümü alınamadı, ilki kullanılıyor: %s", " ".join(str(e).split())[:200])
                break
            weak_arc, foggy = self._short_unclear(o.lines)
            unclear = told_all + weak_arc + foggy
            rank = (len(told_all) + len(weak_arc), len(foggy))       # sonu ele vermek, yavaş başlangıç ve zayıf son ağırdır
            if not wrong and (best is None or rank < best[0]):
                best = (rank, o)
            log.info("Short hikâyesi %d: %d cümle, ~%.0f sn | ana nokta: %s | olgu hatası: %s | konuyu bilmeyen okur: %s",
                     attempt + 1, len(o.lines), seconds(o), " ".join(o.main_point.split()), "; ".join(wrong) or "yok", "; ".join(unclear) or "anladı")
            if not wrong and not unclear:
                break
            ask = (f"{base}\n\nYOUR PREVIOUS VERSION:\n" + "\n".join(f"{i}. {x.text}" for i, x in enumerate(o.lines, 1)) +
                   "\nPROBLEMS FOUND BY THE EDITORS:\n" + "\n".join(f"- {x}" for x in [*wrong, *unclear]) +
                   "\nWrite the whole Short again without these problems.")
        if best is None:
            return None
        o, order, used = best[1], list(seen), []
        for x in o.lines:                 # her cümleye ayrı görüntü; bilinmeyen ya da yinelenen kimlik en yakın boş cümleye
            at = order.index(x.picture_id) if x.picture_id in seen else next(
                (i for i, k in enumerate(order) if set(seen[k].fact_ids) & set(x.fact_ids)), 0)
            free = sorted((i for i, k in enumerate(order) if k not in used), key=lambda i: (abs(i - at), i < at))
            used.append(order[free[0]] if free else order[at])
        lines = [ShortLine(text=x.text, evidence=x.evidence, fact_ids=x.fact_ids, picture=p) for x, p in zip(o.lines, used)]
        log.info("Short metni: %s", " ".join(x.text for x in lines))
        said = [PlanSentence(id=f"L{i}", act_id=0, text=x.text, evidence=x.evidence) for i, x in enumerate(lines, 1)]
        return ShortPlan(sentence_ids=used, lines=lines, **self._short_pack(o, said))

    def _short_fact_problems(self, o: ShortStoryOut, facts: dict, held: set[str], film: str) -> tuple[list[str], list[str]]:
        """İkinci model: Short'un her cümlesi olgulara uyuyor mu, belgeselin cevabını ya da sonunu ele veriyor mu? Denetim
        yapılamazsa LLMError (denetimsiz metin yayınlanmaz)."""
        r = self.review_json(f"""Check the narration of a YouTube Short against the FACTS. It is a new text, so be strict.

LINES:
{chr(10).join(f"{i}. [{', '.join(x.fact_ids)}] {x.text}" for i, x in enumerate(o.lines, 1))}
ON SCREEN: {o.hook_text} | {o.title} | {o.cover_text}

FACTS (id | status | year | claim | source text):
{chr(10).join(f"{f.id} | {f.status} | {f.year or '-'} | {f.claim} | {f.evidence_quote}" for f in facts.values())}

problems: one entry for every line that says something the FACTS do not support: a wrong person, number, date, place or order;
a cause or motive no fact gives; a claim ('behauptet') told as certain; a statement stronger than its fact; or lines that
together suggest something untrue. Shortened wording is fine as long as it is true, and so is a span of years counted correctly
from two dates. line = its number, problem = what is wrong and what the facts say. Empty list if every line is right.
gives_away: the Short must make people open the documentary "{film}". Quote every line or on-screen text that already gives the
answer to the question in that title, or how the story ended{f" ({', '.join(sorted(held))})" if held else ""}. A line that only says there IS an answer, or when
it came out, gives nothing away. Empty list if nothing is given away.""", ShortFacts, temperature=0.0, label="short-facts")
        return ([f"line {x.line}: {' '.join(x.problem.split())}" for x in r.problems if x.problem.strip()],
                [f"gives away what only the documentary should tell: {' '.join(x.split())}" for x in r.gives_away if x.strip()])

    def _short_unclear(self, lines: list[ShortLineOut]) -> tuple[list[str], list[str]]:
        """Konuyu hiç bilmeyen izleyici gözüyle: (çatışmasız başlangıç, uzun geçmiş ya da merak bırakmayan son; bir kez duyunca
        anlaşılmayan yerler). Bakılamazsa boş (Short durmaz)."""
        opening = " ".join(" ".join(x.text for x in lines).split()[:SHORT_OPENING[1]])
        prompt = f"""You are scrolling on your phone and hear this Short ONCE. You have never heard of the topic. Use only what the text says and
nothing you may know about it.

{chr(10).join(x.text for x in lines)}

Answer in English, one short sentence each, only from the text:
who: who or what is it about, and what is this person or thing?
what_happened: what happened, and why?
conflict: the first ten seconds are only these words: "{opening}" After them alone, who stands against whom, what wrong was done or what is
at stake? Empty if they only give a place, a topic or an explanation.
background: quote every sentence that merely explains (a definition, a membership, an earlier step you need in order to follow)
while nothing striking is told. A shot, a death, a threat, a verdict or a surprise is never background. Empty list if none.
still_open: the one concrete thing you now want to know, because the last line says there is an answer (empty if the story feels
finished). This one is left open on purpose: do not list it under unclear.
just_stops: true if the last line is merely one more event and the text breaks off there ('Then a relative steps in.'); false if
it tells you that there is an answer you do not know yet.
unclear: every name, nickname, word, jump or side topic that makes you lose the thread, each with what is missing or what to
leave out (empty list if you could follow everything). Do not list details you would merely like to know: a name that comes
with what it is ('Pope Gregory, head of the Church', 'Canossa, a castle in Italy') is explained.
understood: true only if you could tell a friend who it is about and what happened after hearing it once."""
        try:
            r = ask_lite(self.judge, prompt, ShortReader, None, "short-reader")
        except Exception as e:  # noqa: BLE001 - okur denetimi Short'u durdurmaz
            log.info("Short'un anlaşılırlığı denetlenemedi: %s", " ".join(str(e).split())[:160])
            return [], []
        out = [f"a stranger does not understand: {' '.join(x.split())}" for x in r.unclear if x.strip()]
        if not out and not r.understood:
            out = ["a stranger could not tell what happened after hearing it once"]
        end = []
        if not r.still_open.strip():
            end = ["the last line leaves nothing open: a stranger has no reason to watch the documentary"]
        elif r.just_stops:
            end = [f"the last line '{lines[-1].text}' is only one more event, the Short breaks off there: end with a true statement "
                   "that shows there is an answer"]
        if not r.conflict.strip():
            end.append(f"after the first ten seconds ('{opening}') a stranger knows no conflict, only the setting: tell right after line 1 "
                       "who stands against whom or what wrong was done")
        if len(back := [x for x in r.background if x.strip()]) > SHORT_BACKGROUND:
            end.append(f"{len(back)} sentences merely explain ({' / '.join(back)}): keep at most {SHORT_BACKGROUND} short ones, after the conflict")
        return end, out

    def _short_cover_errors(self, o: ShortOut | ShortStoryOut, told: str) -> list[str]:
        """Short kapağının yazısı ve nesnesi, Short'ta söylenenlere (told) göre."""
        errs = self._short_cover_text_errors(o, told)
        if not object_named(o.cover_object, told):
            errs.append(f"cover_object '{o.cover_object}' does not occur in the Short's sentences: copy the name of "
                        "a thing these sentences mention and show that thing in cover_prompt_en")
        if o.cover_device.strip() and not o.cover_place_en.strip():
            errs.append("cover_place_en is missing: with a cover_device, describe the place of the story too")
        return errs

    def _short_cover_text_errors(self, o: ShortOut | ShortStoryOut, told: str) -> list[str]:
        t, errs = " ".join(o.cover_text.split()), []
        if not 4 <= len(t.split()) <= 10 or not 18 <= len(t) <= COVER_LINE_MAX:
            errs.append(f"cover_text: one line of 4-10 words, 18-{COVER_LINE_MAX} characters")
        if t.isupper():
            errs.append("cover_text: normal spelling, not all capitals")
        word = stilbuch.title_banned(t, self.lang.code) or stilbuch.packaging_graphic(t, self.lang.code) or next(
            (b for b in config.TOPIC_BLOCKLIST if b in t.lower()), "")
        if word:
            errs.append(f"cover_text: the word '{word}' is not allowed")
        if cover_numbers_missing(t, told):
            errs.append("cover_text: its number is not spoken in the Short's sentences")
        if re.search(r"(?<!\d)(1\d{3}|20\d{2})(?!\d)", t):
            errs.append("cover_text: leave the year out, it is printed below")
        return errs

    def _short_title_errors(self, o: ShortOut | ShortStoryOut) -> list[str]:
        errs = []
        if not 8 <= len(o.hook_text) <= 70:
            errs.append("hook_text must be 8-70 characters")
        if not 15 <= len(o.title) <= 80:
            errs.append("title must be 15-80 characters")
        return errs + self._wording_errors(f"{o.title} {o.hook_text}")

    def _short_pack(self, o: ShortOut | ShortStoryOut, said: list[PlanSentence]) -> dict[str, str]:
        """Short'un ekran yazıları ve kapağı: soru gerçekten yanıtlanıyor, kapak söylenenlerden."""
        told = " ".join(s.text for s in said)
        cover = "" if self._short_cover_text_errors(o, told) else " ".join(o.cover_text.split())
        picture = " ".join(o.cover_prompt_en.split()) if object_named(o.cover_object, told) else ""
        hook = self._answered_question(o.hook_text.strip(), said, (8, 70))
        title = o.title.strip()
        if title.endswith("?"):
            title = self._answered_question(title, said, (15, 80))
        log.info("Short kapağı: '%s' | nesne: %s%s", cover or "-", o.cover_object or "-",
                 "" if picture else " (Short'un cümlelerinde yok, belgeselin görüntüsü kullanılır)")
        return {"hook_text": hook, "title": title, "cover_text": cover, "cover_prompt_en": picture,
                "cover_device": o.cover_device.strip() if picture else "",
                "cover_place_en": " ".join(o.cover_place_en.split()) if picture else ""}

    def pick_short(self, acts: list[PlanAct], seo: SeoOut | SeoPlan) -> ShortPlan:
        """Belgeselden 3-7 cümle seçer; Short bu cümlelerin kendi ses ve görüntüsüyle kurgulanır."""
        held = {self._twist, self._finale} - {""}                      # belgeselin kırılması ve finali Short'ta söylenmez
        by_id = {s.id: s for a in acts for s in a.sentences if not s.aphorism and not held & set(s.fact_ids)}
        lo, hi = config.SHORTS_TARGET_S

        def secs(ids: list[str]) -> float:
            return sum(by_id[i].words * 60 / config.WORDS_PER_MINUTE + config.SENTENCE_GAP_S for i in ids)

        asked = False

        def validate(o: ShortOut) -> None:
            nonlocal asked
            told = " ".join(by_id[i].text for i in o.sentence_ids if i in by_id)
            errs = [] if asked else self._short_cover_errors(o, told)     # bir kez geri gönderilir, Short'u durdurmaz
            if not asked and o.answer_id not in o.sentence_ids:
                errs.append("answer_id must be the picked sentence that answers hook_text; if none does, ask a question that "
                            "one of your sentences answers")
            asked = asked or bool(errs)
            bad = [i for i in o.sentence_ids if i not in by_id]
            if bad:
                errs.append(f"unknown sentence ids {bad[:4]}")
            elif not 3 <= len(o.sentence_ids) <= 7 or len(set(o.sentence_ids)) != len(o.sentence_ids):
                errs.append("pick 3-7 different sentence ids")
            elif not lo <= secs(o.sentence_ids) <= hi:
                errs.append(f"spoken length is ~{secs(o.sentence_ids):.0f}s; it must be {lo}-{hi}s")
            if not bad and o.sentence_ids:
                head = by_id[o.sentence_ids[0]]
                if head.evidence != "belegt" or not head.fact_ids or head.text.rstrip().endswith("?"):
                    errs.append(f"the first sentence ({head.id}) must be the striking documented finding itself "
                                "(evidence belegt), not a setup, a bridge or a question")
                if any(stilbuch.is_ritual(by_id[i].text, self.lang.code) for i in o.sentence_ids):
                    errs.append("do not use the file-opening phrase in the Short")
                last = by_id[o.sentence_ids[-1]]
                if last.text.rstrip().endswith("?") or last.evidence in ("spekulativ", "ueberleitung"):
                    errs.append("the last sentence must close the finding (a documented statement), not a question "
                                "or a bridge")
            errs += self._short_title_errors(o)
            if errs:
                raise ValueError("; ".join(errs))

        lines = "\n".join(f"{s.id} (~{s.words * 60 / config.WORDS_PER_MINUTE:.0f}s, {s.evidence}): {s.text}"
                          for s in by_id.values())
        prompt = f"""You are the Shorts editor. From the finished documentary script below, build a vertical YouTube
Short of {lo}-{hi} seconds of narration that tells ONE documented finding completely (a document, a contradiction,
a number) and ends on its own. Output language for hook_text and title: {self.lang.name}.

RULES
- Pick 3-7 sentence ids. They are played in the order you list them, with the original narration and footage,
  so each one must make sense on its own (no 'he', 'this', 'that year' pointing at sentences you left out).
- Structure: the FINDING FIRST. Viewers swipe away within 2-3 seconds unless the first sentence already pays off,
  so the first sentence is the single most striking documented result (a number, a document, a contradiction;
  evidence belegt). Then the setup (place, year, what people believed), then what it means in one sentence.
- Never use the channel's file-opening phrase ('Öffnen wir die Akte') in a Short.
- The LAST sentence is a documented statement, never a question, never 'more on the channel'. The finding itself is
  complete, but the answer to the question in the film's title stays with the film.
- answer_id: the id of the picked sentence that answers hook_text.
{SHORT_PACK_RULES}

FULL FILM TITLE: {seo.title}
SUGGESTED HOOK: {seo.shorts_hook}

SCRIPT (id (~seconds, evidence): text):
{lines}"""
        try:
            o = self.judge.generate_json(prompt, ShortOut, system=self.system, temperature=0.4, validate=validate,
                                         label="short")
            return ShortPlan(sentence_ids=o.sentence_ids, **self._short_pack(o, [by_id[i] for i in o.sentence_ids]))
        except LLMError as e:
            log.warning("Short seçimi yapılamadı, 1. perdeden varsayılan seçim kullanılacak: %s", e)
            return ShortPlan.fallback(acts, seo)

    def _wording_errors(self, text: str) -> list[str]:
        errs = []
        if banned := stilbuch.title_banned(text, self.lang.code):
            errs.append(f"clickbait word '{banned}' is not allowed")
        if graphic := stilbuch.packaging_graphic(text, self.lang.code):
            errs.append(f"graphic word '{graphic}' is not allowed in title or hook_text (advertiser-friendly)")
        if dated := _DATED.search(text):
            errs.append(f"time-bound wording '{dated.group(0)}'")
        return errs

    def _answered_question(self, question: str, picked: list[PlanSentence], size: tuple[int, int]) -> str:
        """Short'un sorusu seçilen cümlelerde yanıtlanıyor mu (27.12.2026: "Warum kostete dieser Prozess 750.000 Dollar?"
        yanıtsız kalmıştı)? Flash-Lite bakar; yanıtlanmıyorsa cümlelerin yanıtladığı soru konur. Kontrol yapılamazsa ya da
        önerilen soru kurallara uymuyorsa soru değişmez."""
        said = {s.id: s.text for s in picked}

        def validate(r: QuestionCheck) -> None:
            if r.answered:
                if r.sentence_id not in said:
                    raise ValueError(f"sentence_id must be one of {list(said)}")
                return
            q = " ".join(r.better_question.split())
            errs = self._wording_errors(q)
            if not size[0] <= len(q) <= size[1] or not q.endswith("?"):
                errs.append(f"better_question: one question of {size[0]}-{size[1]} characters ending with '?'")
            if numbers_missing(q, numbers_in(" ".join(said.values()), 1)):
                errs.append("better_question: use only numbers that the sentences say")
            if errs:
                raise ValueError("; ".join(errs))

        listed = "\n".join(f"{i}: {t}" for i, t in said.items())
        prompt = f"""A short video shows a QUESTION on screen and then plays only these sentences.
QUESTION: {question}
SENTENCES:
{listed}

answered: true only if one sentence gives the answer itself. 'Why …' needs a reason, 'Who …' a person, 'How much …' a figure;
repeating the subject of the question is not an answer.
sentence_id: the sentence that answers it (empty if none).
better_question: only if answered is false: a concrete question in {self.lang.name}, {size[0]}-{size[1]} characters, that one of these
sentences answers in plain words and that makes a stranger curious. No clickbait, no address to the viewer."""
        try:
            got = ask_lite(self.judge, prompt, QuestionCheck, validate, "short-question")
        except Exception as e:  # noqa: BLE001 - soru denetimi Short'u durdurmaz
            log.info("Short sorusu denetlenemedi: %s", " ".join(str(e).split())[:160])
            return question
        if got.answered:
            return question
        new = " ".join(got.better_question.split())
        log.info("Short'un sorusu yanıtsız kalıyordu: '%s' -> '%s'", question, new)
        return new

    # -- 5. sinematograf ------------------------------------------------------ #
    def direct_act(self, act: PlanAct, d: Dossier) -> None:
        want = {s.id: shots_for(s) for s in act.sentences}
        ids = set(want)

        def validate(r: ActShots) -> None:
            # Küçük eksikler kodda tamamlanır; yalnızca cümlelerin üçte birinden fazlası eksikse model düzeltmeye zorlanır.
            missing = ids - {x.sentence_id for x in r.sentences}
            if len(missing) > len(ids) / 3:
                raise ValueError(f"shots missing for sentences {sorted(missing)[:6]}; return every sentence_id")

        lines = "\n".join(f"{s.id} (needs {want[s.id]} shot(s)): {s.text}" for s in act.sentences)
        closing = next((s for s in act.sentences if s.aphorism), None)
        if closing is not None:
            lines += (f"\n({closing.id} is the closing thought of the film: show the person or place the film is about once more, "
                      "calm and still, as archive_photo.)")
        names = searchable_names(d)
        names_line = "; ".join(names) or "-"
        mix = config.SOURCE_MIX
        prompt = f"""You are the cinematographer of a dark, elegant historical documentary. Plan the shots for Act
{act.act_id} '{act.name}' of '{d.candidate.working_title}'.

SENTENCES:
{lines}

SEARCHABLE NAMES (people, places, organisations and Wikipedia articles of this topic):
{names_line}

For each sentence return EXACTLY the number of shots it needs. Each shot has a source:
- archive_photo (~{int(mix['archive_photo'] * 100)}%, the FIRST choice; the channel is built on real records): real historical material
  (photo, document, map, newspaper page or public-domain film of the period). Use it whenever the sentence is about
  a real person, place, building, object, document, organisation or event. archive_query_en = the precise subject
  as it would be titled in an archive (e.g. 'Nikola Tesla portrait', 'Glienicke Bridge 1962', 'Berlin Wall 1961').
  archive_query_local = the same subject as an archive in the film's language ({self.lang.name}) would title it (e.g. 'Glienicker
  Brücke 1962', 'Berliner Mauer 1961'); the sources are museums, libraries and national archives (photos, maps,
  newspaper pages, documents, objects), so name the concrete thing that would be catalogued: never a scene
  description or an idea ('news studio', 'notes on corrections', 'missing letter').
  archive_subject = the NAME of what the shot shows: a person, place, building, organisation, named object, document
  or event, 1-4 words, written as Wikipedia, Wikimedia Commons or an archive catalogue names it (e.g. 'Konrad Kujau',
  'Glienicker Brücke', 'Berliner Mauer', 'Stern (Zeitschrift)'). Archives are searched by this name first, so it
  must be a proper name, never a description. Prefer a name from SEARCHABLE NAMES; if the sentence has no nameable
  subject of its own, take the most closely related name from that list.
  Its stock_query_en (the fallback if no archive item exists) must NOT describe a person (no 'portrait',
  'politician', 'businessman', 'man'): describe a fitting object or place instead (e.g. 'old ledger desk',
  'government building night'). A random stock face shown while a named person is mentioned misleads viewers.
- stock_video (~{int(mix['stock_video'] * 100)}%): ONLY faceless atmosphere for bridges and mood: landscapes, weather, textures, objects,
  empty rooms or streets without identifiable people. stock_query_en = 2-4 concrete English words (e.g. 'candle flame
  dark room', 'old library shelves', 'rain city night', 'typewriter close up'). Never use it as footage of the
  actual event, and never ask for named people, brands or specific historic events.
- ai_image (at most ~{int(mix['ai_image'] * 100)}%, LAST resort): only for a moment no camera or archive could have recorded AND that no
  real object, document, map or place can stand for. A real record of something related beats an invented scene.
  ai_prompt_en = one vivid scene description (composition, light, subject). Rules: never show a real, named person's face (use silhouettes, hands, back views, objects,
  architecture, landscapes); no readable text, no logos; do NOT add style words (a house style is appended later).
stock_query_en is REQUIRED for EVERY shot, whatever its source: it is the fallback search when the primary
source finds nothing (2-4 concrete English words describing what can be filmed). archive_query_en only for
archive_photo (archive_query_local and archive_subject too), ai_prompt_en only for ai_image; otherwise empty strings. Prefer real records: use ai_image only
when nothing archival or filmable fits (it is shown with an 'Illustration' label). camera: vary the movement; match the mood (zoom_in for tension,
pan for reveals). Alternate source types so no more than 2 consecutive shots share a source."""
        res = self.judge.generate_json(prompt, ActShots, system=self.system, temperature=0.6, validate=validate,
                                       max_output_tokens=16000, label=f"shots-act{act.act_id}")
        by_id = {x.sentence_id: x.shots for x in res.sentences}
        prev: list[ShotOut] = []
        for s in act.sentences:
            shots = list(by_id.get(s.id) or [])
            if not shots:   # model bu cümleyi atladıysa: bir önceki cümlenin görüntü dilini sürdür
                shots = [x.model_copy() for x in prev[-1:]] or [ShotOut(
                    source="stock_video", stock_query_en="old documents desk candle", archive_query_en="",
                    ai_prompt_en="old documents on a wooden desk lit by a single candle", camera="zoom_in")]
                log.warning("Sinematograf %s için kesit vermedi; önceki kesit dili kullanıldı.", s.id)
            prev = shots
            while len(shots) < want[s.id]:       # eksikse son kesiti farklı kamerayla çoğalt
                dup = shots[-1].model_copy()
                dup.camera = config.CAMERA_EFFECTS[(config.CAMERA_EFFECTS.index(dup.camera) + 1) % 4]
                shots.append(dup)
            # konu adı: modelinki (betimleme değilse), yoksa cümlede geçen aranabilir ad ('Kujau' -> 'Konrad Kujau')
            fallback = subject_from_text(s.text, names)
            s.shots = [PlanShot(source=x.source, stock_query_en=x.stock_query_en.strip(),
                                archive_query_en=x.archive_query_en.strip(),
                                archive_query_local=x.archive_query_local.strip(),
                                archive_subject=(clean_subject(x.archive_subject) or fallback
                                                 if x.source == "archive_photo" else ""),
                                ai_prompt_en=x.ai_prompt_en.strip(),
                                camera=x.camera) for x in shots[: want[s.id]]]

    @staticmethod
    def finalize_shots(acts: list[PlanAct]) -> dict[str, float]:
        # AI payı hedefi aşarsa fazlası (stok sorgusu olanlar) gerçek stok görüntüye çevrilir, videoya yayılarak.
        every = [sh for a in acts for s in a.sentences for sh in s.shots]
        ai = [sh for sh in every if sh.source == "ai_image" and sh.stock_query_en]
        excess = sum(sh.source == "ai_image" for sh in every) - round(config.SOURCE_MIX["ai_image"] * len(every))
        if excess > 0 and ai:
            step = len(ai) / min(excess, len(ai))
            for k in range(min(excess, len(ai))):
                ai[int(k * step)].source = "stock_video"
            log.info("AI payı hedefi aştı: %d kesit stok görüntüye çevrildi.", min(excess, len(ai)))
        prev = ""
        counts = {"stock_video": 0, "archive_photo": 0, "ai_image": 0}
        for a in acts:
            first = True
            for s in a.sentences:
                for sh in s.shots:
                    if sh.camera == prev:   # arka arkaya aynı kamera hareketi olmasın
                        sh.camera = config.CAMERA_EFFECTS[(config.CAMERA_EFFECTS.index(sh.camera) + 1) % 4]
                    prev = sh.camera
                    sh.transition = "crossfade" if (first and a.act_id > 1) else "cut"
                    first = False
                    counts[sh.source] += 1
                    # alanlar kaynakla uyumlu: boş sorgu varsa AI'ye düş
                    if sh.source == "stock_video" and not sh.stock_query_en:
                        sh.source = "ai_image"
                    if sh.source == "archive_photo" and not sh.archive_query_en:
                        # yerel ad ya da konu adı varsa o da arşiv sorgusudur
                        sh.archive_query_en = sh.archive_query_local or sh.archive_subject
                    if sh.source == "archive_photo" and not sh.archive_query_en:
                        sh.source = "stock_video" if sh.stock_query_en else "ai_image"
                    if sh.source == "ai_image" and not sh.ai_prompt_en:
                        sh.ai_prompt_en = sh.stock_query_en or sh.archive_query_en or "empty dark archive room"
        total = max(1, sum(counts.values()))
        return {k: round(v / total, 2) for k, v in counts.items()}

    # -- 5b. grafik bölümleri -------------------------------------------------- #
    def plan_graphics(self, acts: list[PlanAct], d: Dossier) -> int:
        """Anlatının bir grafikle daha iyi anlaşılacağı 1-3 anı seçer (kanalın 'Akte' şablonu). Başarısız olursa
        video grafiksiz devam eder."""
        limit = config.GRAPHICS_MAX
        prompt = f"""You are the graphics editor of {config.CHANNEL_NAME}. The channel has its own branded explainer
graphics in a 'case file' style. Choose at most {limit} moments in this script where a graphic explains better than
footage. Spread them over the film (at most one per act; never in the first two sentences of Act 1).

KINDS (all text in {self.lang.name}, short, factual, no clickbait):
- timeline: several dated events matter here. items: 3-5 entries, key = a 4-digit year that appears in FACTS,
  text = the event in at most 6 words. Chronological.
- number: one figure is central here. items: exactly 1 entry, key = the number in digits only exactly as in FACTS
  (e.g. 450, 50000), text = 'UNIT|short caption' (e.g. 'Meter|Länge des Tunnels unter der Sektorengrenze').
- dossier: the sentence states a key documented fact or a central claim. items: exactly 1 entry, key = that
  fact's id (e.g. F7), text = '' (the card shows the fact itself, with its evidence status as a stamp).
- versus: a documented contradiction between two versions (best in the twist act). items: exactly 2 entries,
  key = column heading (max 3 words, e.g. 'Offizielle Version', 'Dokumentiert'), text = that version in at most
  18 words. Both sides must be supported by fact_ids.
- map: places matter here (where something happened, a route, two rival capitals). items: 1-4 places, key = the
  exact title of the place's {self.lang.name} Wikipedia article (a city, district, building or region, e.g. 'Berlin',
  'Rudow'), text = the label to show (max 3 words). connect = true only for a real route or movement between
  them, in order. Only places the narration or FACTS mention. Coordinates are looked up automatically.
title: max 4 words. fact_ids: the facts the graphic shows (at least one). sentence_id: the sentence during which the
graphic is on screen; it must illustrate exactly what that sentence says. Fewer graphics are better than a weak one.

FACTS (id | status | year | claim):
{facts_block(d)}

SCRIPT:
{script_view(acts)}"""
        try:
            res = self.judge.generate_json(prompt, GraphicsPlan, system=self.system, temperature=0.4,
                                           max_output_tokens=8000, label="graphics")
        except LLMError as e:
            log.warning("Grafik planı alınamadı, video grafiksiz devam ediyor: %s", e)
            return 0
        return apply_graphics(res, acts, d, limit)

    # -- 6. SEO --------------------------------------------------------------- #
    def build_seo(self, acts: list[PlanAct], d: Dossier, arc: ArcPlan, variant: str, central: str = "") -> SeoOut:
        asked_object = asked_title = asked_place = asked_words = False

        def validate(o: SeoOut) -> None:
            nonlocal asked_object, asked_title, asked_place, asked_words
            errs = []
            if not asked_object and not object_named(o.thumbnail_object, narration):
                asked_object = True                     # bir kez sorulur: kapak nesnesi paketi durdurmaz
                errs.append(f"thumbnail_object '{o.thumbnail_object}' does not occur in the narration: copy the name of "
                            "a thing the narration mentions and show that thing in thumbnail_prompt_en")
            if not asked_place and o.thumbnail_device.strip() and not o.thumbnail_place_en.strip():
                asked_place = True                      # bir kez sorulur
                errs.append("thumbnail_place_en is missing: with a thumbnail_device, describe the place of the story too")
            if not 20 <= len(o.title) <= 95:
                errs.append("title must be 20-95 characters")
            label = stilbuch.title_label(o.title)
            hidden = stilbuch.hidden_unbacked(o.title, narration, self.lang.code)
            if not asked_title and (label or hidden):
                asked_title = True                      # bir kez sorulur: başlık kalıbı paketi durdurmaz
                if label:
                    errs.append(f"the title starts with the topic label '{label}:'. Write ONE sentence that carries the "
                                "name inside it (TITLE SHAPES), without a label and a colon")
                if hidden:
                    errs.append(f"the title says '{hidden}' but the narration never does: use a lost/hidden word only "
                                "when the film itself shows it")
            if len(o.chapter_titles) != 5:
                errs.append("chapter_titles needs exactly 5 entries")
            if len(o.tags) < 8:
                errs.append("at least 8 tags")
            if not asked_words and (not 1 <= len(o.thumbnail_text.split()) <= 3 or len(o.thumbnail_text) > 20):
                asked_words = True                      # bir kez sorulur: uzun yazıyı _sanitize_seo kısaltır
                errs.append("thumbnail_text: 1-3 words, max 20 characters")
            hit = next((b for b in config.TOPIC_BLOCKLIST if b in f"{o.title} {o.thumbnail_text}".lower()), None)
            if hit:
                errs.append(f"forbidden term: {hit}")
            banned = stilbuch.title_banned(f"{o.title} {o.thumbnail_text} {o.shorts_hook}", self.lang.code)
            if banned:
                errs.append(f"clickbait word '{banned}' is not allowed in title, thumbnail_text or shorts_hook")
            graphic = stilbuch.packaging_graphic(f"{o.title} {o.thumbnail_text} {o.thumbnail_tag} {o.shorts_hook} "
                                                 f"{o.description_intro}", self.lang.code)
            if graphic:
                errs.append(f"graphic word '{graphic}' is not allowed in title, thumbnail_text, thumbnail_tag, "
                            "shorts_hook or description_intro (advertiser-friendly packaging): name the event soberly")
            dated = _DATED.search(f"{o.title} {o.thumbnail_text} {o.description_intro}")
            if dated:
                errs.append(f"time-bound wording '{dated.group(0)}': the packaging must stay timeless")
            if opening and not stilbuch.shares_subject(o.title, opening):
                errs.append("the title must promise what the OPENING (first ~10 seconds) delivers: name its subject")
            if central_first and not packaging.mentions(central, o.title):
                errs.append(f"NAME + CONTRADICTION: the title must name the central figure '{central}' "
                            "(inside the sentence, not as a label with a colon) and the contradiction the film resolves")
            invented = _unbacked_numbers(o, acts)
            if invented:
                errs.append(f"number(s) {', '.join(invented)} in title/thumbnail_text/thumbnail_tag do not occur in "
                            "the narration: packaging may only use years and figures the video actually states")
            if errs:
                log.info("Geri gönderilen başlık: '%s' | kapak yazısı: '%s'", o.title, o.thumbnail_text)
                raise ValueError("; ".join(errs))

        narration = " ".join(s.text for a in acts for s in a.sentences)
        first = next((a for a in acts if a.act_id == 1), None)
        opening = " ".join(s.text for s in first.sentences[:2]) if first else ""
        # ad kuralı yalnızca merkezdeki ad 1. perdede de geçiyorsa zorunlu (açılış uyumu kuralıyla çatışmasın)
        central_first = bool(central and first and any(packaging.mentions(central, s.text) for s in first.sentences))
        prompt = f"""You are the YouTube packaging editor. Output language: {self.lang.name}.
TOPIC: {arc.working_title}
CENTRAL FIGURE (the name the narration returns to most often): {central or '-'}
TWIST FACT: {next((f.claim for f in d.facts if f.id == arc.twist_fact_id), '')}
OPENING (the first ~10 seconds of the video): {opening or '-'}
FULL NARRATION OF THE VIDEO (the packaging must be backed by this text):
{narration[:16000]}

OPENING MATCH: most viewers decide in the first 10 seconds whether the video keeps the title's promise. Title and
thumbnail_text must promise exactly what the OPENING delivers (same subject, same fact or question), so the click is
confirmed at once.

PACKAGING TRUTH: viewers who click must get what title and thumbnail promise. Every event, claim, name, year and
figure in title, thumbnail_text and thumbnail_tag must actually occur in the FULL NARRATION above, and the question
the thumbnail raises must be answered in it. Sharpen and dramatise what is there; never add what is not.

TITLE PROMISE: the title promises the film's MAIN THREAD, the question the whole film follows, never a side detail
that only a few sentences cover. The channel's voice is sober and precise: a legend set against the record works
best ('Einstein fiel in Mathe durch? Sein Zeugnis von 1896 sagt etwas anderes.'). Never: schockierend, unglaublich,
dunkles Geheimnis, niemand spricht darüber, 'Die Wahrheit über'. Never call an event 'vergessen' or 'verschwiegen'
unless the narration itself shows it.

NAME + CONTRADICTION (channel decision): YouTube shows a video to people and then measures whether they choose
it. Titles that win in this niche take a well-known NAME and set it against a CONTRADICTION the film resolves:
'Warum [Name] [tat das Unerwartete]?', '[Name] [tat A] – warum dann [B]?', 'Der wahre Grund, warum [Name] [...]'.
The name is the central figure above (a person; if the story has none, the object, place or institution itself).
The contradiction is the film's main thread and stands in the narration: a decision against the person's own
interest, a fact against the legend, a result against the plan. Never invent the contradiction: if the narration
does not support one, ask the film's main question about the name instead.

TITLE SHAPES (channel decision): the title is ONE sentence that carries the name inside it and sounds like something
a person would ask aloud. Never start with a topic label and a colon ('Metropolis 1927: ...', 'Operation X: Warum
...'): the label spends the first words, the ones people read, on a heading instead of on the question. Choose the ONE
shape that fits the film's main thread:
1. WHY / HOW with the most unexpected detail (the default): 'Warum [Name] ausgerechnet [das Unerwartete] brauchte',
   'Wie [Name] auf [Ereignis] reagierte', 'Warum [tat Name das Unerwartete]?'. One question, one concrete detail.
2. LOST OR HIDDEN THING: only when the film itself is about something lost, hidden, secret or found. Name the thing
   and its place: 'Was [Name] unter [Ort] versteckte', 'Der Fund in [Ort], der [Annahme] widerlegt'. Concrete words
   from the narration, no vague mystery.
3. TWO STEPS, joined by a dash: a striking fact, then what became of it: '[Name] [tat A] – was wurde aus [B]?'. Only
   when at least one whole act tells that aftermath, so that the film answers the question.

TASK
- title: curiosity-driven but FULLY answerable inside the video; no false promise, no ALL-CAPS, no 'SCHOCK' bait;
  max 95 characters. Formula: NAME + CONTRADICTION in one of the TITLE SHAPES (above).
- Advertiser-friendly packaging: title, thumbnail_text, thumbnail_tag, shorts_hook and description_intro never
  dwell on violence or death in graphic words (Leiche, Blutbad, Folter, Hinrichtung, grausam ...). Name a violent
  event soberly by what it was and what the documents say.
- description_intro: 2-3 sentences, no timestamps, no hashtags.
- Timeless packaging: the video must still feel current in ten years. No current year, no 'neu', 'aktuell',
  'jetzt', 'gerade', 'this year', 'latest' in title, description_intro or thumbnail_text.
- chapter_titles: exactly 5 short chapter names (one per act, spoiler-free).
- tags: 12-15 niche tags; hashtags: exactly 3 (with #).
- thumbnail_text: 2-3 short, punchy words, max 20 characters, uppercase, that create a question or tension
  (e.g. 'WER WAR ER?', 'GEKAUFT?', 'WUNDER ODER BETRUG?'). The last word is shown in a red box: make it the key word.
  FIRST CHOICE when the main event has a striking figure (temperature, sum, weight, height, minutes): figure + unit +
  key word, a combination that makes people ask what happened ('280 °C GEFLUTET', '3 METER WASSER', '7 TONNEN GOLD').
  Only a figure of the MAIN EVENT, written in digits exactly as the narration states it. Never a figure of a side
  detail, and none when the story lives from a person: then the words about that person are stronger.
  FIGURES IN THE NARRATION:
{figure_lines([s for a in acts for s in a.sentences])}
  When a real portrait exists, the thumbnail shows the central figure together with the story's object
  (thumbnail_prompt_en), and the story's year below the words: the words may refer to that person as ER/SIE/IHN ('ALLE WARNTEN IHN', 'ER ZAHLTE TROTZDEM'), never repeat
  the title and never add a year (the year is printed separately).
- thumbnail_tag: a short truthful label for the corner banner (e.g. 'AKTE 1943', 'UNGELÖST'); no invented claims.
- thumbnail_object: the thing or place shown on the thumbnail, named exactly as the narration names it (one word, 'Ventil').
- thumbnail_prompt_en: English image prompt, 1-3 sentences, first sentence = the object and its surroundings:
  {COVER_IMAGE_RULES}
  The whole object stands large and brightly lit in the right half of the frame; the left half shows only calmer, darker
  surroundings (the headline is printed there).
{device_rules("thumbnail_device", "thumbnail_place_en")}
- music_mood: the mood of the whole story, not of the title: 'tension' (crime, espionage, war, disaster, a trial), 'grave'
  (loss, injustice, persecution, death), 'quiet' (research, invention, archaeology, a slow riddle), 'bright' (art, music,
  a discovery or success that ends well). When in doubt, the graver one. shorts_hook: one-line cliffhanger for a 45-second Short.
- discussion_question: the channel's own first comment under the video (it gets pinned). ONE open question, max
  180 characters, about the video's central unresolved point or the evidence behind it, so that people who
  disagree answer each other (e.g. 'Welche Quelle fehlt in dieser Akte?', 'Welcher Beleg würde den Tausch von 1962
  endgültig erklären?'). Do NOT address the viewer at all: no 'du', no 'Sie', no 'Ihnen', no 'Ihr' (the channel
  speaks like an archive, not to a person). It must rest on what the film establishes: no false either-or, no labels for a person ('Verräter',
  'Held') that the film does not use, no claim about origin or loyalty the facts do not make. No new facts, no
  figures, no emoji, no link, no 'abonnieren'.
EVERGREEN: the video must still make sense in ten years. Title, description and tags must NOT refer to current
events, today's news, AI hype or the trend that inspired the topic; package the timeless story itself."""

        def write(note: str = "") -> SeoOut:
            # Önce kurallarla iste; olmazsa serbest iste ve kodda düzelt.
            try:
                o = self.judge.generate_json(prompt + note, SeoOut, system=self.system, temperature=0.7,
                                             validate=validate, label="seo")
            except LLMError as e:
                log.warning("SEO kurallara uygun üretilemedi, düzeltmeli üretim: %s", e)
                o = self.judge.generate_json(prompt + note, SeoOut, system=self.system, temperature=0.7,
                                             validate=None, label="seo-free")
            return self._sanitize_seo(o, acts, arc, self.lang.code)

        o = self._true_packaging(write, narration, arc.working_title, first)
        label = stilbuch.title_label(o.title)
        log.info("Başlık: '%s'%s", o.title, f" (konu etiketi kaldı: {label})" if label else "")
        return o

    def _packaging_wrong(self, o: SeoOut, narration: str) -> dict[str, str]:
        """İkinci model (başlığı yazan sona alınır): başlık, kapak yazısı ve açıklama girişi anlatımın söylediğinden başka
        bir şey mi söylüyor (alan -> sorun)? Bakılamazsa boş: paket durmaz."""
        wrote = getattr(self.judge, "last_model", "")
        try:
            r = self.judge.generate_json(f"""Check the packaging of a documentary against its narration. The packaging was written by someone
else and may accuse the wrong person, so be strict about WHO did WHAT.

title: {o.title}
thumbnail_text: {o.thumbnail_text}
description_intro: {o.description_intro}

NARRATION:
{narration[:16000]}

title_claim, written first: what a stranger believes after reading only the title, as one plain statement: who did what to whom,
when and why. A question claims what it takes for granted: 'Why X burned down the court' claims that X burned it down.
problems: one entry for every field that says or takes for granted something the narration does not say or that contradicts it: an act put
down to the wrong person or group (the acquitted man set the fire, when protesters did), a wrong cause, order, place, date,
number or outcome, a motive the film does not give. problem = what the field claims and what the narration really says.
Shortened or sharpened wording is fine as long as it is true. So is a fragment or an open question on the thumbnail, and a
figure of speech nobody takes literally ('an acquittal set the city on fire'). Empty list if everything is true.""",
                                         PackagingTruth, system=self.system, temperature=0.0, label="packaging-truth",
                                         avoid=[wrote] if wrote else [])
        except LLMError as e:
            log.warning("Başlığın doğruluğu denetlenemedi: %s", " ".join(str(e).split())[:160])
            return {}
        found = {x.field: " ".join(x.problem.split()) for x in (r.problems if r else []) if x.problem.strip()}
        log.info("Başlık denetimi: %s", "; ".join(f"{k}: {v}" for k, v in found.items()) or "anlatıma uyuyor")
        return found

    def _true_packaging(self, write: Callable[..., SeoOut], narration: str, working_title: str, first: PlanAct | None) -> SeoOut:
        """Paket anlatıma uymuyorsa bir kez yeniden yazılır; ikincisi de uymuyorsa yanlış alanın yerine güvenli metin
        geçer, üretim durmaz. 02.01.2027: güçlü modellerin başlıkları biçim kurallarına takılınca yedek model beraat eden sanık
        için 'Warum Josef Tscharmann … die Wiener Justiz anzündete' yazdı; binayı protestocular yakmıştı."""
        o = write()
        wrong = self._packaging_wrong(o, narration)
        if not wrong:
            return o
        texts = {k: getattr(o, k) for k in wrong}
        try:
            o = write("\n\nYOUR LAST PACKAGE WAS UNTRUE. Write the whole package again and do not repeat these claims:\n"
                      + "\n".join(f"- {k} '{texts[k]}': {why}" for k, why in wrong.items()))
            wrong = self._packaging_wrong(o, narration)
        except LLMError as e:
            log.warning("Başlık yeniden yazılamadı: %s", " ".join(str(e).split())[:160])
        if "title" in wrong:
            bare = working_title.removeprefix(stilbuch.title_label(working_title)).lstrip(" :")
            bare = " ".join((bare if len(bare) >= 20 else working_title).split())[:95]
            o.title = bare[:1].upper() + bare[1:]
            log.warning("Başlık yine anlatıma uymuyor, çalışma başlığı kullanılıyor: '%s'", o.title)
        if "thumbnail_text" in wrong:
            o.thumbnail_text = "WAS GESCHAH?" if self.lang.code == "de" else "WHAT HAPPENED?"
        if "description_intro" in wrong:
            told = [s.text for s in (first.sentences if first else []) if s.evidence == "belegt"][:3]
            o.description_intro = " ".join(told) or o.title
        return o

    @staticmethod
    def _sanitize_seo(o: SeoOut, acts: list[PlanAct], arc: ArcPlan, lang: str = "de") -> SeoOut:
        def cut(text: str, limit: int) -> str:
            t = " ".join(text.split())
            return t if len(t) <= limit else t[:limit].rsplit(" ", 1)[0].rstrip(" ,;:-–")

        o.title = cut(o.title, 95)
        if len(o.title) < 20 or any(b in o.title.lower() for b in config.TOPIC_BLOCKLIST) or stilbuch.title_banned(o.title):
            o.title = cut(arc.working_title, 95)
        names = [a.name for a in acts]
        o.chapter_titles = [cut(c, 60) for c in o.chapter_titles if c.strip()][:len(acts)]
        o.chapter_titles += names[len(o.chapter_titles):]
        o.tags = list(dict.fromkeys(t.strip() for t in o.tags if t.strip()))[:15]
        o.hashtags = [h if h.startswith("#") else f"#{h}" for h in (x.strip().replace(" ", "") for x in o.hashtags) if h][:3]
        words = o.thumbnail_text.upper().split()
        while words and (len(words) > 3 or len(" ".join(words)) > 20):
            words.pop()
        o.thumbnail_text = " ".join(words) or cut(arc.working_title.upper(), 20)
        if any(b in o.thumbnail_text.lower() for b in config.TOPIC_BLOCKLIST):
            o.thumbnail_text = cut(arc.working_title.upper(), 20)
        # Kurallar tutmadığında (serbest üretim) videoda geçmeyen yıl/sayıyı ambalajdan çıkar
        nums = _narration_numbers(acts)
        if numbers_missing(o.title, nums):
            log.warning("SEO: başlıkta videoda geçmeyen sayı var (%s), çalışma başlığı kullanılıyor", o.title)
            o.title = cut(arc.working_title, 95)
        if cover_numbers_missing(o.thumbnail_text, " ".join(s.text for a in acts for s in a.sentences)):
            o.thumbnail_text = cut(arc.working_title.upper(), 20)
        if numbers_missing(o.thumbnail_tag, nums):
            log.warning("SEO: kapak etiketi videoda geçmeyen sayı içeriyor (%s), etiket kaldırıldı", o.thumbnail_tag)
            o.thumbnail_tag = ""
        if "no text" not in o.thumbnail_prompt_en.lower():
            o.thumbnail_prompt_en += ", no text, no watermark"
        q = " ".join(o.discussion_question.split()).strip(' "„“”«»')
        # sabit yorum kanalın sesi: soru değilse, uzunsa, bağlantı/sayı/yasaklı terim içeriyorsa ya da izleyiciye
        # hitap ediyorsa (du/Sie) yerine kanalın sabit sorusu yazılır
        if (not q.endswith("?") or len(q) > 220 or re.search(r"https?://|www\.|@", q) or numbers_missing(q, nums)
                or any(b in q.lower() for b in config.TOPIC_BLOCKLIST) or stilbuch.title_banned(q)
                or re.search(r"\bverräter", q, re.I) or stilbuch.addresses_viewer(q, lang)):
            if q:
                log.warning("SEO: tartışma sorusu kullanılmadı: %s", q[:120])
            q = stilbuch.DEFAULT_QUESTION.get(lang, "")
        o.discussion_question = q
        return o

    # -- 6c. ambalaj lektoratı --------------------------------------------------- #
    def proofread_packaging(self, seo: SeoOut, short: ShortPlan | None) -> int:
        """Başlık, açıklama girişi, tartışma sorusu ve Short metinlerinin yazım/dilbilgisi denetimi (çalışma #61'de
        Short başlığı 'den Moskau verschwand' çıkmıştı). Yalnızca küçük düzeltmeler kabul edilir."""
        fields = {"title": seo.title, "description_intro": seo.description_intro,
                  "discussion_question": seo.discussion_question, "shorts_hook": seo.shorts_hook}
        if short is not None:
            fields |= {"short_title": short.title, "short_hook_text": short.hook_text,
                       "short_cover_text": short.cover_text}
            fields |= {f"short_line_{i}": x.text for i, x in enumerate(short.lines)}
        fields = {k: v for k, v in fields.items() if v.strip()}
        lines = "\n".join(f"{k}: {v}" for k, v in fields.items())
        prompt = f"""You are the copy editor of a YouTube channel in {self.lang.name}. Fix ONLY spelling, grammar,
inflection, wrong verb use (e.g. an intransitive verb used with an object) and punctuation in these texts. Do NOT
change their meaning, tone, names or numbers. Return only the fields you changed (sentence_id = field name,
corrected_text = the full corrected text); an empty list if all are correct.

{lines}"""
        try:
            res = self.judge.generate_json(prompt, ProofreadResult, system=self.system, temperature=0.0,
                                           label="proofread-packaging")
        except LLMError as e:
            log.warning("Ambalaj lektoratı çalışmadı: %s", e)
            return 0
        fixed = 0
        for c in res.corrections:
            old = fields.get(c.sentence_id)
            new = " ".join(c.corrected_text.split()).strip()
            if old is None or not new or new == old:
                continue
            ratio = difflib.SequenceMatcher(None, old, new).ratio()
            if (ratio < 0.7 or set(_NUM_TOKEN.findall(old)) != set(_NUM_TOKEN.findall(new))
                    or stilbuch.title_banned(new, self.lang.code)
                    or (c.sentence_id == "discussion_question" and stilbuch.addresses_viewer(new, self.lang.code))
                    or (c.sentence_id.endswith("title") and len(new) > (95 if c.sentence_id == "title" else 80))
                    or (c.sentence_id == "short_hook_text" and len(new) > 70)
                    or (c.sentence_id == "short_cover_text" and len(new) > COVER_LINE_MAX)):
                log.info("Ambalaj düzeltmesi reddedildi (%s, benzerlik %.2f): %s", c.sentence_id, ratio, new)
                continue
            log.info("Ambalaj lektoratı %s: %s -> %s", c.sentence_id, old, new)
            if c.sentence_id.startswith("short_line_") and short is not None:
                short.lines[int(c.sentence_id.rsplit("_", 1)[1])].text = short_line(new)
            elif c.sentence_id.startswith("short_") and short is not None:
                setattr(short, c.sentence_id.removeprefix("short_"), new)
            else:
                setattr(seo, c.sentence_id, new)
            fixed += 1
        return fixed

    # -- 2b. uzunluk ---------------------------------------------------------- #
    def ensure_length(self, acts: list[PlanAct], d: Dossier, arc_by_id: dict, target: int, variant: str,
                      floor: int, margin: float = 1.0) -> bool:
        """Senaryo bitmiş videonun alt sınırına (floor kelime, kapanış dahil 8:30) yetmiyorsa gövde bölümlerini
        (2-4) bütçe açığı en büyükten başlayarak uzatır; en fazla LENGTH_ROUNDS tur. Olgu denetiminden önce
        margin payıyla, sonra paysız çağrılır; sonraki çağrıda uzatma olduysa olgu denetimi yeniden çalışır.
        Bir bölüm uzatıldıysa True."""
        def words_of(a: PlanAct) -> int:
            return sum(len(s.text.split()) for s in a.sentences)

        need_total = round(floor * margin)
        budgets = {c["id"]: round(target * c["share"]) for c in config.ACTS}
        changed = False
        for rnd in range(LENGTH_ROUNDS):
            total = sum(words_of(a) for a in acts)
            if total >= need_total:
                break
            body = [a for a in acts if a.act_id in EXTEND_ACTS] or list(acts)
            picks = sorted(body, key=lambda a: words_of(a) / max(1, budgets.get(a.act_id, 1)))[:MAX_EXTEND_ACTS]
            per_act = -(-(need_total - total) // max(1, len(picks)))      # yukarı yuvarlanmış pay
            log.warning("Senaryo kısa (tur %d): %d kelime, en az %d gerekiyor (bitmiş video kapanış dahil %d sn); "
                        "uzatılacak bölümler: %s", rnd + 1, total, need_total, config.MIN_TOTAL_S,
                        [a.act_id for a in picks])
            grew = False
            for act in picks:
                words = words_of(act)
                want = max(budgets.get(act.act_id, words), words + per_act + 15)
                cfg = next(c for c in config.ACTS if c["id"] == act.act_id)
                fb = (f"- This act has only {words} words but needs about {want}. Extend it with documented detail "
                      "from FACTS and RESERVE FACTS (context, the people involved, what the documents say, what "
                      "happened next) and never with anything from STORY SO FAR. Keep its strongest sentences and "
                      "its ending question. No filler, no repetition.")
                try:
                    new = self.write_act(cfg, arc_by_id[act.act_id], d, want, variant=variant,
                                         feedback=fb, previous=act.sentences,
                                         **self.act_context(acts, act.act_id, arc_by_id))
                except LLMError as e:
                    log.warning("Bölüm %d uzatılamadı, eski hali kalıyor: %s", act.act_id, e)
                    continue
                if sum(len(s.text.split()) for s in new) > words:
                    act.sentences = new
                    renumber(acts)
                    grew = changed = True
            if not grew:
                break
        if changed:
            log.info("Uzunluk düzeltmesi sonrası: %d kelime (en az %d, bütçe %d).",
                     sum(words_of(a) for a in acts), need_total, target)
        return changed

    def write_draft(self, d: Dossier, arc_by_id: dict[int, ArcAct], variant: str, target: int,
                    acts: list[PlanAct] | None = None,
                    done: Callable[[list[PlanAct]], None] | None = None) -> list[PlanAct]:
        """İlk taslak: bölümler sırayla, her biri öncekilerin tamamını görerek yazılır. acts: yarım kalan çalışmada
        yazılmış ilk bölümler (yeniden yazılmaz); done: her biten bölümden sonra çağrılır."""
        acts = list(acts or [])
        have = {a.act_id for a in acts}
        for cfg in config.ACTS:
            if cfg["id"] in have:
                continue
            sents = self.write_act(cfg, arc_by_id[cfg["id"]], d, round(target * cfg["share"]), variant=variant,
                                   **self.act_context(acts, cfg["id"], arc_by_id))
            acts.append(PlanAct(act_id=cfg["id"], name=cfg["name"], sentences=sents))
            renumber(acts)
            if done is not None:
                done(acts)
        return acts

    def restore_draft(self, draft: dict | None, d: Dossier) -> tuple[str, int, ArcPlan, list[PlanAct]] | None:
        """Yarım kalan çalışmanın yapısı, bütçesi, planı ve biten bölümleri. Plan bu olgulara uymuyorsa ya da kayıt
        bozuksa None (senaryo baştan yazılır; araştırma yine kullanılır)."""
        if not draft or not draft.get("arc"):
            return None
        try:
            variant, target = str(draft["variant"]), int(draft["target"])
            arc = ArcPlan.model_validate(draft["arc"])
            acts = [PlanAct.model_validate(a) for a in draft.get("acts") or []]
            ids = {f.id for f in d.facts}
            used = {f for a in acts for s in a.sentences for f in s.fact_ids}
            order = [c["id"] for c in config.ACTS]
            if variant not in STRUCTURE_VARIANTS or target <= 0 or used - ids or \
                    set(order) - {a.act_id for a in arc.acts} or \
                    [a.act_id for a in acts] != order[:len(acts)] or not all(a.sentences for a in acts):
                raise ValueError("plan ya da bölümler araştırma dosyasına uymuyor")
            writer = {str(m): list(v) for m, v in (draft.get("writer") or {}).items()}
        except Exception as e:  # noqa: BLE001 - bozuk kayıt senaryoyu durdurmaz
            log.warning("Yarım kalan senaryo kullanılamadı, baştan yazılıyor: %s", " ".join(str(e).split())[:200])
            return None
        if isinstance(getattr(self.llm, "used", None), dict):
            for m, labels in writer.items():       # önceki bölümleri yazan modeller de sayılır
                self.llm.used.setdefault(m, [])[:0] = labels
        log.info("Yarım kalan senaryodan devam: plan ve %d bölüm hazır (%d kelime).", len(acts),
                 sum(s.words for a in acts for s in a.sentences))
        return variant, target, arc, acts

    def revise(self, acts: list[PlanAct], d: Dossier, floor: int = 0) -> tuple[list[PlanAct], dict]:
        """Eleştirmen puanlar, zayıf cümleler tek istekte onarılır, yeniden puanlanır (MAX_REVISIONS tur). En yüksek
        puanlı sürüm ve onun puanları döner; onarım kötüleştirdiyse eski metin kalır."""
        best: tuple[tuple[int, int, int], list[PlanAct], dict] | None = None
        self.compare_open_claims(acts, d)

        def over() -> int:                      # sınırı aşan "bilinmiyor" cümleleri (0: sınırın altında)
            return -max(0, len(stilbuch.open_claims(acts, d.facts, self.lang.code)) - config.OPEN_CLAIMS_MAX)

        rounds = max(1, config.MAX_REVISIONS)
        for rnd in range(rounds + 1):
            try:
                crit = self.critique(acts, d)
            except LLMError as e:
                log.warning("Eleştirmen çalışmadı, eldeki en iyi taslakla devam ediliyor: %s", e)
                if best is not None and over() > best[0][0]:      # onarım puanlanamadı ama kodla ölçülen sorun azaldı
                    log.info("Onarılmış metin kullanılıyor: dayanaksız 'bilinmiyor' cümleleri azaldı.")
                    best = ((over(), *best[0][1:]), copy.deepcopy(acts), best[2])
                break
            log.info("Eleştirmen turu %d (%s): genel=%d (kanca %d, tempo %d, açıklık %d, özgünlük %d, final %s), %d sorunlu cümle, "
                     "zayıf bölümler=%s", rnd + 1, self.critic_model or "-", crit.overall, crit.hook_score,
                     crit.pacing_score, crit.clarity_score, crit.originality_score, crit.ending_score or "-", len(crit.issues),
                     crit.acts_to_rewrite)
            # sınırı aşan "bilinmiyor" cümleleri puandan önce gelir (zayıf senaryo sayılır); eşit genel puanda ayrıntı
            # puanları karar verir; onlar da eşitse sorunları giderilmiş olan metin kalır
            key = (over(), crit.overall,
                   crit.hook_score + crit.pacing_score + crit.clarity_score + crit.originality_score + crit.ending_score)
            if best is None or key >= best[0]:
                best = (key, copy.deepcopy(acts),
                        {**crit.model_dump(exclude={"issues"}), "critic_model": self.critic_model})
            if rnd == rounds or (crit.overall >= CRITIC_PASS and not self.open_issues(acts, d)):
                break
            try:
                if not self.repair_sentences(acts, d, crit, floor):
                    break
            except LLMError as e:
                log.warning("Cümle onarımı yapılamadı, eldeki metinle devam ediliyor: %s", e)
                break
        self._passing = list(best[2].get("passing_names") or []) if best is not None else []
        if best is None:
            return acts, {}
        log.info("Kullanılan senaryo sürümü: genel puan %d", best[0][1])    # onarım kötüleştirdiyse eskisi
        return best[1], best[2]

    def verify(self, acts: list[PlanAct], d: Dossier, arc_by_id: dict | None, target: int, variant: str,
               floor: int) -> dict:
        """Olgu denetimi, tekrar temizliği, üslup ve yazım düzeltmesi, son olgu denetimi, uzunluk; plan.critique
        alanlarını döndürür. arc_by_id yoksa (saklanan senaryonun onarımı) bölümler yeniden yazılmaz, metin kısaysa
        kullanılmamış olgular eklenir."""
        self.compare_open_claims(acts, d)           # yalnızca onarım/uzatma yeni "bilinmiyor" cümlesi getirdiyse istek
        self.settle_open_claims(acts, d)
        stats = self.fact_check(acts, d)
        repeats = drop_repeated_sentences(acts)
        if repeats:
            log.info("Tekrar eden %d cümle çıkarıldı: %s", len(repeats), repeats)
        checked = self.text_snapshot(acts)
        styled = self.style_repair(acts, d)
        log.info("Üslup onarımı: %d cümle düzeltildi.", styled)
        fixed = self.proofread(acts, d)
        log.info("Lektorat: %d cümle düzeltildi.", fixed)
        self.finalize_style(acts, d)
        final_check = self.recheck_facts(acts, d, checked)
        log.info("Son olgu denetimi (lektorattan sonra): %s", final_check)
        # Olgu denetimi, tekrar temizliği ve üslup denetimi cümle sildiyse alt sınır yeniden denetlenir (paysız);
        # uzatılan bölümlerin yeni cümleleri de olgu denetiminden geçer
        if arc_by_id is not None:
            grown = self.ensure_length(acts, d, arc_by_id, target, variant, floor)
        else:                  # alt sınırın hemen altındaysa payıyla uzatılır: denetim yeni cümlelerden de silebilir
            short = sum(s.words for a in acts for s in a.sentences) < floor
            grown = short and self.add_facts(acts, d, round(floor * config.LENGTH_MARGIN))
        if grown:
            again = self.fact_check(acts, d)
            stats = {**stats, **{k: stats[k] + v if isinstance(v, int) and isinstance(stats.get(k), int) else v
                                 for k, v in again.items()}}
            more = drop_repeated_sentences(acts)
            if more:
                log.info("Tekrar eden %d cümle çıkarıldı: %s", len(more), more)
            repeats += more
        self.settle_open_claims(acts, d)
        self.limit_open_claims(acts, d, floor)
        if acts and acts[0].act_id == 1:
            opened = repair_opening(acts[0].sentences, self.lang.code)
            if opened:
                log.info("Açılış son düzende kodla düzeltildi: %s", "; ".join(opened))
            problems = stilbuch.opening_problems(acts[0].sentences, self.lang.code)
            if problems:
                log.warning("Açılış sorunları (son metin): %s", "; ".join(problems))
        strong_end = self.mark_story(acts)
        style = self.finalize_style(acts, d)
        if self._name[1]:
            log.info("Başlıktaki ad '%s' ilk %d saniyede açıklandı: %s", self._name[0], config.NAME_WITHIN_S,
                     "evet" if acts and self._name_told(acts[0].sentences) else "HAYIR")
        away = self.minute_issues(acts)
        log.info("İlk dakika: %s", f"{len(away)} sorun kaldı: " + "; ".join(away) if away else "olayın içinde")
        if self._passing:
            log.info("Bir daha dönmeyen kişi adları: %s; metinde kalan: %s", ", ".join(self._passing),
                     ", ".join(n for n in self._passing if passing_name(n, acts, self._title)) or "-")
        log.info("Üslup denetimi (Stilbuch): %s", style.summary())
        if style.errors():
            log.warning("Üslup denetimi hataları: %s", "; ".join(style.errors()))
        log.info("Dolgu payı (olgusuz cümle): %s", padding_report(acts))
        return {"factcheck": stats, "factcheck_final": final_check, "repeats_removed": len(repeats),
                "proofread_fixed": fixed, "style_fixed": styled, "style": style.as_dict(),
                "style_errors": style.errors(), "strong_ending": strong_end,
                "open_claims": len(stilbuch.open_claims(acts, d.facts, self.lang.code)),
                "padding": {str(k): round(v, 2) for k, v in padding_shares(acts).items()}}

    # -- ana akış -------------------------------------------------------------- #
    def produce(self, d: Dossier, draft: dict | None = None,
                save: Callable[[dict], None] | None = None) -> ProductionPlan:
        """draft: aynı araştırma dosyasıyla yarım kalan çalışmanın kaydı (held.load_draft); save: anlatı planı ve
        her biten bölümden sonra kaydedilecek ara durumla çağrılır."""
        cand = d.candidate
        kept = self.restore_draft(draft, d)
        if kept:
            variant, why = kept[0], "yarım kalan çalışmanın yapısı"
        else:
            variant, why = choose_variant(d, history.recent_structures(self.lang.code))
        if getattr(cand, "legend", "") and not legend_supported(d):
            log.info("Efsane olgularda yok, normal yapı kullanılıyor: %s", cand.legend)
        floor, _, _, wpm = length_targets(self.lang.code)
        target = kept[1] if kept else word_budget(len(d.facts), self.lang.code)
        log.info("Üretim: %s | yapı=%s (%s) | hedef=%d kelime (bitmiş senaryoda en az %d; ölçülen hız %.0f "
                 "kelime/dk)", cand.topic_id, variant, why, target, floor, wpm)

        arc = kept[2] if kept else self.plan_arc(d, variant, target)
        self._title, self._name = arc.working_title, (arc.title_name.strip(), arc.title_name_fact_id.strip())
        self.set_story(arc.twist_fact_id, {a.act_id: a.turn_fact_id for a in arc.acts}, arc.finale_fact_id)
        self._aphorism_fits = arc.aphorism_fits
        arc_by_id = {a.act_id: a for a in arc.acts}
        case_place, case_year = case_header(arc, d)
        self._answer, self._year = arc.first_answer_fact_id.strip(), case_year
        self._conflict = arc.conflict_fact_id.strip()

        def keep(done: list[PlanAct]) -> None:
            if save is not None:
                save({"variant": variant, "target": target, "arc": arc.model_dump(),
                      "acts": [a.model_dump(mode="json") for a in done],
                      "writer": {m: list(v) for m, v in (getattr(self.llm, "used", {}) or {}).items()}})

        if not kept:
            keep([])
        acts = self.write_draft(d, arc_by_id, variant, target, kept[3] if kept else None, keep)

        acts, scores = self.revise(acts, d, floor)
        self.ensure_length(acts, d, arc_by_id, target, variant, floor, config.LENGTH_MARGIN)
        checks = self.verify(acts, d, arc_by_id, target, variant, floor)
        self.add_aphorism(acts, checks.get("strong_ending", False))
        log.info("Zaman şeridi: %d cümleye yıl atandı.", assign_years(acts, d))
        for a in acts:
            self.direct_act(a, d)
        mix = self.finalize_shots(acts)
        log.info("Kesit karışımı: %s (hedef %s)", mix, config.SOURCE_MIX)
        graphics = self.plan_graphics(acts, d) if config.GRAPHICS_ENABLED else 0
        central = central_name(acts, d)
        log.info("Merkezdeki ad (başlık ve kapak): %s", central or "-")
        seo = self.build_seo(acts, d, arc, variant, central)
        for a, title in zip(acts, seo.chapter_titles):
            a.chapter_title = title
        if acts and acts[-1].act_id == 5:
            acts[-1].chapter_title = last_chapter_title(acts[-1], acts[-1].chapter_title, self.lang.code)
        short = self.make_short(acts, seo, d) if config.SHORTS_ENABLED else None
        packed = self.proofread_packaging(seo, short)
        if packed:
            log.info("Ambalaj lektoratı: %d metin düzeltildi.", packed)
        if short:
            log.info("Short: %d cümle%s %s | '%s'", len(short.lines or short.sentence_ids),
                     " (kendi hikâyesi), görüntüler" if short.lines else "", short.sentence_ids, short.title)

        plan = ProductionPlan(
            topic_id=cand.topic_id, language=self.lang.code, collection_id=cand.collection_id,
            working_title=arc.working_title, structure_variant=variant, trend_link=cand.trend_link,
            target_words=target,
            sources=[SourceRef(id=s.id, title=s.title, url=s.url, lang=s.lang, kind=getattr(s, "kind", "wikipedia"),
                               meta=dict(getattr(s, "meta", None) or {})) for s in d.sources],
            acts=acts,
            facts=plan_facts(acts, d),
            seo=SeoPlan(title=seo.title, description_intro=seo.description_intro, tags=seo.tags[:15],
                        hashtags=seo.hashtags[:3], thumbnail_text=seo.thumbnail_text,
                        thumbnail_tag=seo.thumbnail_tag, thumbnail_prompt_en=seo.thumbnail_prompt_en,
                        thumbnail_device=seo.thumbnail_device.strip(),
                        thumbnail_place_en=" ".join(seo.thumbnail_place_en.split()) if seo.thumbnail_device.strip() else "",
                        music_mood=seo.music_mood, shorts_hook=seo.shorts_hook,
                        discussion_question=seo.discussion_question),
            short=short,
            case_place=case_place, case_year=case_year, central_figure=central,
            twist_fact=self._twist, turn_facts={str(k): v for k, v in self._turns.items()}, finale_fact=self._finale,
            aphorism_fits=self._aphorism_fits,
            critique={**scores, **checks, "packaging_fixed": packed, "source_mix": mix, "graphics": graphics,
                      "writer": {m: len(v) for m, v in (getattr(self.llm, "used", {}) or {}).items()}},
        )
        plan.recompute()
        writer = getattr(self.llm, "used", None)
        if writer is not None:
            log.info("Senaryoyu yazan: %s | eleştirmen: %s | puan: %s",
                     ", ".join(f"{m} ({', '.join(v)})" for m, v in writer.items()) or "-",
                     scores.get("critic_model") or "-", scores.get("overall", "-"))
        log.info("Harcanan günlük haklar (model başına istek): %s", usage_summary())
        total_s = predicted_total_s(plan.word_count, wpm)
        log.info("Plan hazır: %d kelime, ~%.1f dk, %d kesit, %d cümle; bitmiş video tahmini %d:%02d (kapanış dahil, "
                 "alt sınır %d:%02d)", plan.word_count, plan.est_minutes, plan.shot_count(), len(plan.sentences()),
                 *divmod(round(total_s), 60), *divmod(config.MIN_TOTAL_S, 60))
        return plan

    # -- saklanan senaryonun onarımı --------------------------------------------- #
    def repair(self, plan: ProductionPlan, d: Dossier) -> ProductionPlan:
        """Zayıf bulunup saklanan senaryoyu (src/held.py) aynı araştırma dosyasıyla onarır; yeni konu yazılmaz.
        Bitmiş metin yeniden puanlanır, zayıf cümleler düzeltilir, değişen metin aynı denetimlerden geçer; yalnızca
        değişen cümlelere yeni kesit planlanır. Başlık, kapak ve bölüm adları kalır. ~10-12 istek (yeni senaryo ~30).
        Olguları zayıf olan senaryoda işe yaramaz (22.12.2026, Gundremmingen: puan 6 -> 4, metin kopuk); o durumda aynı
        konu baştan yazılır (main.rebuild_script). d'ye kaynakta bulunan cevaplar eklenir.
        Onarım işe yaramazsa eski metin döner. Girdi plan değiştirilmez."""
        self._prior_writers = set(plan.critique.get("writer") or {})
        self.set_story(plan.twist_fact, plan.turn_facts, plan.finale_fact)
        self._aphorism_fits, self._year = plan.aphorism_fits, plan.case_year
        acts = copy.deepcopy(plan.acts)
        closing = self.take_aphorism(acts)
        old = [s.text for a in acts for s in a.sentences]
        floor = length_targets(self.lang.code)[0]
        acts, scores = self.revise(acts, d, floor)
        if not scores:
            return plan
        self.settle_open_claims(acts, d)
        if [s.text for a in acts for s in a.sentences] != old:
            self.add_facts(acts, d, round(floor * config.LENGTH_MARGIN))     # sonraki denetimler için pay
        if [s.text for a in acts for s in a.sentences] == old:       # en iyi sürüm hâlâ eski metin
            out = plan.model_copy(deep=True)
            out.critique = {**out.critique, **scores}
            return out
        checks = self.verify(acts, d, None, plan.target_words, plan.structure_variant, floor)
        self.add_aphorism(acts, checks.get("strong_ending", False), closing)
        left = _unbacked_numbers(plan.seo, acts)
        if left:
            log.warning("Onarımdan sonra başlık/kapaktaki sayılar metinde geçmiyor (%s); eski senaryo kalıyor.", left)
            return plan
        known = {*old, *([closing.text] if closing is not None else [])}
        fresh = [s for a in acts for s in a.sentences if s.text not in known or not s.shots]
        log.info("Onarımda değişen cümle: %d; zaman şeridi: %d cümleye yıl atandı.", len(fresh), assign_years(acts, d))
        for s in fresh:
            s.graphic = None
        if fresh:
            self.direct_act(PlanAct(act_id=fresh[0].act_id, name="overarbeitete Sätze", sentences=fresh), d)
        mix = self.finalize_shots(acts)
        # Short cümle kimlikleriyle tanımlı: cümleleri duruyorsa yeni kimliklerine çevrilir, yoksa yeniden seçilir
        short = plan.short
        if short is not None:
            texts = {s.id: s.text for s in plan.sentences()}
            now = {s.text: s.id for a in acts for s in a.sentences}
            ids = [now.get(texts.get(i, "")) for i in short.sentence_ids]
            if ids and all(ids):
                short = short.model_copy(deep=True, update={"sentence_ids": ids})
                for x, i in zip(short.lines, ids):
                    x.picture = i
            else:
                short = self.make_short(acts, plan.seo, d)
        writers = Counter(plan.critique.get("writer") or {})
        writers.update({m: len(v) for m, v in (getattr(self.llm, "used", {}) or {}).items()})
        out = plan.model_copy(deep=True)
        out.acts, out.facts, out.short = acts, plan_facts(acts, d), short
        out.critique = {**out.critique, **scores, **checks, "source_mix": mix, "writer": dict(writers)}
        out.recompute()
        log.info("Onarılan senaryo: %d -> %d kelime, puan %s -> %s. Harcanan günlük haklar: %s", plan.word_count,
                 out.word_count, plan.critique.get("overall", "?"), scores.get("overall", "?"), usage_summary())
        return out


def key_figure_names(d: Dossier) -> list[str]:
    """Araştırmanın ana kişi/kurumları, rol açıklaması atılmış ('Konrad Kujau (Fälscher)', 'Gerd Heidemann,
    Reporter' -> ad)."""
    return [" ".join(re.split(r",| – | - ", re.sub(r"\s*\(.*?\)", "", str(n)))[0].split()) for n in d.key_figures]


def central_name(acts: list[PlanAct], d: Dossier) -> str:
    """Filmin merkezindeki ad (başlık ve kapak): ana kişi/kurumlardan, yoksa kaynak maddelerinden. En az iki bölümde
    anılmalı: 22.12.2026 denemesinde yalnızca 1975 kazasında geçen iki işçinin adı 1977 filminin başlığına çıktı."""
    texts = [s.text for a in acts for s in a.sentences]
    for names in (key_figure_names(d), searchable_names(d)):
        names = [packaging.spoken_name(n, texts) for n in names]
        spread = [n for n in names if sum(any(packaging.mentions(n, s.text) for s in a.sentences) for a in acts) >= 2]
        if got := packaging.central_figure(spread, texts):
            return got
    return ""


def searchable_names(d: Dossier) -> list[str]:
    """Arşivlerde adla aranabilecek konular: araştırmanın ana kişi/kurumları ve kaynak Wikipedia makalelerinin adları."""
    out: list[str] = []
    figures = key_figure_names(d)
    for n in figures + [s.title for s in d.sources if getattr(s, "kind", "wikipedia") == "wikipedia"]:
        n = " ".join(n.split())
        if 3 <= len(n) <= 60 and n.casefold() not in {x.casefold() for x in out}:
            out.append(n)
    return out[:24]


# Özel adlarda küçük harfle yazılabilen bağlaçlar ('Library of Congress', 'Haus der Geschichte')
_NAME_LINKS = {"of", "the", "and", "on", "upon", "von", "van", "der", "die", "das", "des", "den", "dem", "und", "am",
               "an", "im", "in", "auf", "bei", "zu", "zum", "zur", "de", "du", "la", "le", "les", "del", "da", "di",
               "al", "el", "y", "e"}


def clean_subject(text: str) -> str:
    """Modelin verdiği konu adı. Özel ad değilse boş: uzun ya da küçük harfli içerik sözcüğü olan betimleme
    ('West German television news studio', 'Stasi headquarters')."""
    t = " ".join(re.sub(r"[\[\]\"“”„:;]", " ", text or "").split()).strip(" .,-")
    if not t or len(t) > 60 or len(t.split()) > 5 or not any(ch.isupper() for ch in t):
        return ""
    for w in re.findall(r"[^\W\d_][\w'’-]*", t):
        if w[0].islower() and w.casefold() not in _NAME_LINKS:
            return ""
    return t


def subject_from_text(text: str, names: list[str]) -> str:
    """Cümlede geçen ilk aranabilir ad (tam adı ya da soyadı)."""
    low = (text or "").casefold()
    cores = [(n, re.sub(r"\s*\(.*?\)", "", n).strip()) for n in names]
    for n, core in cores:
        if len(core) >= 4 and re.search(rf"(?<!\w){re.escape(core.casefold())}(?:e?s)?(?!\w)", low):
            return n
    for n, core in cores:
        parts = core.split()
        if (len(parts) >= 2 and len(parts[-1]) >= 5
                and re.search(rf"(?<!\w){re.escape(parts[-1].casefold())}(?:e?s)?(?!\w)", low)):
            return n
    return ""


def plan_facts(acts: list[PlanAct], d: Dossier) -> list[PlanFact]:
    """Senaryoda kullanılan olgular (cümlelerin fact_ids'i): medya adımı arşiv görseli bulamadığı kesitte bunları
    kanıt kartına yazar."""
    used = {f for a in acts for s in a.sentences for f in s.fact_ids}
    docs = {s.id for s in d.sources if getattr(s, "is_document", False) and s.kind != "newspaper"}
    return [PlanFact(id=f.id, claim=f.claim, status=f.status, year=f.year or "", source_id=f.source_id,
                     quote=f.evidence_quote if f.source_id in docs else "")
            for f in d.facts if f.id in used]


# ----------------------------- Açıklama metni -------------------------------- #
_DISCLOSURE = {
    "de": "Hinweis: Recherche, Text, Bilder und Sprache dieses Videos entstanden mit KI-gestützten Werkzeugen. "
          "Alle Fakten basieren auf den genannten Quellen; Rekonstruktionen sind als solche gedacht.",
    "en": "Note: research, script, images and voice of this video were produced with AI-assisted tools. "
          "All facts are based on the sources listed; reconstructions are illustrative.",
    "tr": "Not: Bu videonun araştırması, metni, görselleri ve seslendirmesi yapay zekâ destekli araçlarla hazırlandı. "
          "Tüm olgular belirtilen kaynaklara dayanır; canlandırmalar örnekleyicidir.",
}
_SOURCES_LABEL = {"de": "Quellen", "en": "Sources", "tr": "Kaynaklar"}


def build_description(plan: ProductionPlan, chapter_starts: list[float] | None = None, related: str = "") -> str:
    parts = [plan.seo.description_intro.strip()]
    if chapter_starts and len(chapter_starts) == len(plan.acts):
        lines = []
        for t, act in zip(chapter_starts, plan.acts):
            m, s = divmod(int(t), 60)
            lines.append(f"{m:02d}:{s:02d} {act.chapter_title or act.name}")
        parts.append("\n".join(lines))
    # kanalın ilgili belgeselleri ve serinin listesi (src/packaging.related_block): izleyici bir sonraki
    # dosyayı açıklamada bulur ("birlikte izlenen videolar")
    parts.append(related.strip())
    # belgeler önce (kanalın vaadi: belgeler ne diyor), sonra Wikipedia maddeleri
    ordered = [s for s in plan.sources if s.is_document] + [s for s in plan.sources if not s.is_document]
    parts.append(f"{_SOURCES_LABEL.get(plan.language, 'Sources')}:\n" +
                 "\n".join(f"- {s.title} ({source_label(s.kind, s.lang)}): {s.url}" for s in ordered))
    parts.append(_DISCLOSURE.get(plan.language, _DISCLOSURE["en"]))
    parts.append(" ".join(plan.seo.hashtags))
    return "\n\n".join(p for p in parts if p)


if __name__ == "__main__":
    import argparse
    from pathlib import Path

    ap = argparse.ArgumentParser(description="Araştırma + yazar ekibi (Adım 1 uçtan uca)")
    ap.add_argument("--lang", default=config.DEFAULT_LANG)
    ap.add_argument("--dossier", default=None, help="hazır dossier.json (araştırmayı atlar)")
    a = ap.parse_args()
    config.ensure_dirs()
    config.setup_logging()
    llm = LLM()
    dossier = Dossier.load(Path(a.dossier)) if a.dossier else ResearchAgent(llm, a.lang).run()
    result = EditorialCrew(WriterChain(), a.lang, judge=llm).produce(dossier)
    out = result.save()
    print(json.dumps({"plan": str(out), "words": result.word_count, "minutes": result.est_minutes,
                      "shots": result.shot_count(), "title": result.seo.title}, ensure_ascii=False, indent=2))


