"""Yazar karşılaştırması: aynı araştırma dosyasından her aday modele senaryoyu baştan sona yazdırır.

Her model gerçek hattın yazım adımlarını aynen yapar (anlatı planı + 5 bölüm, kısa taslakta uzatma istekleri).
Eleştirmen yeniden yazımı yapılmaz, böylece modelin ilk elden ne yazdığı görülür. Yedek model kullanılmaz:
bir model yanıt vermezse o model "başarısız" sayılır, başka bir modelin metni onun adına yazılmaz.

4. tur (07.12.2026): 3. turda hiçbir model senaryoyu bitiremedi. Anahtarın Pro'su yok (listedeki tek Pro 404),
Flash'ın kotası canlı çalışmada bitmişti, NIM modelleri ilk bölümde 16000 belirteç sınırında boş yanıt verdi. Şimdi:
NIM yazarları üretimle aynı WRITER_NIM_MAX_TOKENS (32000) sınırıyla yazar; anahtarın listesindeki yeni Flash (3.8)
ve Gemini 4 modelleri eklendi; 3 turdur süreye/boş yanıta takılan Mistral, MiniMax, Inkling ve Step çıkarıldı
(BAKEOFF_MODELS ile yine eklenebilir). Canlı çalışma olmayan bir gün, Flash kotası tazeyken çalıştırılmalı.

3. tur (06.12.2026): Gemini Pro, Kimi K3.1 Pro ve Nemotron 3.5 Super VL başa alındı (2. tur hiç çalıştırılmadı).

2. tur (05.12.2026): iki konu (Operation Gold + Glienicker Brücke, ikincisi "Legende vs. Akte" yapısıyla), yazarlar
yeni Stilbuch kurallarıyla yazar; başlamadan her model kısa bir yoklamayla denenir, yanıt vermeyen elenir.

Sonra her senaryo için:
  * kelime sayısı, süre, çağrı ve hata sayısı
  * kaynaklarda geçmeyen yıl/sayı içeren cümleler (uydurma göstergesi, kodla ölçülür)
  * tekrar eden cümleler (aynı denetim üretimde de çalışır)
  * Stilbuch denetimi (kodla): 15 kelimeyi aşan cümle payı, 18'i aşan, "du" hitabı, uydurma arşiv çerçevesi,
    olgusuz "belegt" cümle, kaçınılacak sıfatlar; dolgu payı (olgusuz cümle)
  * üretimdeki eleştirmenin (Nemotron Ultra; kendi metnini de puanlar, raporda belirtilir) puanı

Çıktı: output/bakeoff/<konu>/  (özet + her model için okunabilir senaryo) ve output/bakeoff/OZET.md

  python writer_bakeoff.py
  BAKEOFF_MODELS="nvidia/nemotron-3-ultra-550b-a55b,gemini-3.5-flash" BAKEOFF_TOPICS=glienicke python writer_bakeoff.py
"""
from __future__ import annotations

import copy
import json
import logging
import os
import re
import time
import traceback
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from pydantic import BaseModel

from src import config, stilbuch
from src.agent_researcher import Candidate, Dossier, ResearchAgent, WikiRef
from src.agents_editorial import (LEGEND_VARIANT, EditorialCrew, drop_repeated_sentences, legend_supported,
                                  padding_report, pick_variant, renumber, word_budget)
from src.grounding import numbers_in, numbers_missing
from src.llm import LLM
from src.llm_judge import JudgeLLM
from src.llm_writer import is_pro, resolve_models
from src.plan import PlanAct

log = logging.getLogger("makrokontext.bakeoff")

DEFAULT_MODELS = [
    # Sıra önemli: süre biterse sondakiler başlatılmaz. Gemini'ler hızlı (senaryo başına ~4 dk), NIM'ler 20-40 dk.
    "gemini-pro",                                 # anahtarın listesindeki Pro adayları (07.12: hiçbiri erişilebilir değil)
    "gemini-3.8-flash",                           # anahtarın listesindeki en yeni Flash (üretimde 3.5 kullanılıyor)
    # Anahtarın listesinde (07.12.2026); adları kod adı gibi, ne oldukları bilinmiyor: yoklamadan geçenler yazar
    "gemini-4-argon",
    "gemini-4-carbon",
    "gemini-4-hydrogen",
    "gemini-4-neon",
    "gemini-3.5-flash",                           # üretimdeki 1. fiili yazar: karşılaştırma tabanı
    # Kullanıcı önerisi (06.12.2026): ~1M bağlam, uzun senaryo, karakter ve olay örgüsü takibi. 3. turda NIM o an
    # aşırı yoğun olduğu için (503) yoklamada elendi
    "moonshotai/kimi-k3.1-pro",
    # Kullanıcı önerisi (06.12.2026): 1M bağlam, hızlı taslak
    "nvidia/nemotron-3.5-super-vl-120b-a12b",
    "nvidia/nemotron-3-ultra-550b-a55b",          # üretimdeki NIM yedeği
    # Çıkarılanlar (3 tur boyunca süreye/boş yanıta takıldı): mistralai/mistral-large-4-1t-a52b,
    # minimaxai/minimax-m3.1-flash, thinkingmachines/inkling-2-small, stepfun-ai/step-5-preview.
    # DeepSeek V4.1 Flash (kullanıcı önerisi) NVIDIA NIM'de yok (06.12.2026); başka sağlayıcı kullanılmıyor.
]
# Süre: üretimde hız önemli değil, yalnızca GitHub'ın iş sınırı (330 dk) aşılmamalı. Her model bir konu için en çok
# MODEL_BUDGET dakika yazar (aşan yarıda kalır, yazdığı kadarı raporlanır); DEADLINE'a yetmeyecek model başlatılmaz.
# Rapor her modelden sonra yeniden yazılır: iş bir sebeple kesilse de o ana kadarki sonuçlar kayıtta kalır.
T_START = time.monotonic()
DEADLINE_S = float(os.environ.get("BAKEOFF_DEADLINE_MIN", "300")) * 60
MODEL_BUDGET_S = float(os.environ.get("BAKEOFF_MODEL_BUDGET_MIN", "30")) * 60    # en az; kalan süre bölünür


def remaining_s() -> float:
    return DEADLINE_S - (time.monotonic() - T_START)
# Eleştirmen zinciri = üretimdeki eleştirmen (Nemotron Ultra), yedek Mistral Large 4, en son Gemini. 1. turda GLM
# eleştirmenliği bozuk JSON verdi. Not: Nemotron Ultra aynı zamanda yazar adayı; kendi metnini puanlaması raporda yazar.
CRITIC_MODELS = [m.strip() for m in os.environ.get(
    "BAKEOFF_CRITIC", "nvidia/nemotron-3-ultra-550b-a55b,mistralai/mistral-large-4-1t-a52b").split(",") if m.strip()]
CRITIC_MODEL = CRITIC_MODELS[0]
# Yazarlar varsayılan olarak SIRAYLA çalışır: üretimde de tek yazar çalışır; ilk çalıştırmada altı yazar aynı anda
# istek atınca büyük NIM modelleri ilk çağrıda 300 sn sınırına takıldı. BAKEOFF_PARALLEL=1 eski davranış.
PARALLEL = os.environ.get("BAKEOFF_PARALLEL", "0") == "1"
OUT = config.OUTPUT_DIR / "bakeoff"

TOPICS = {
    "gold": Candidate(
        topic_id="bakeoff-operation-gold",
        working_title="Operation Gold: Der Spionagetunnel unter Berlin",
        collection_id="bakeoff",
        trend_link="-",
        evergreen_reason="Kalter Krieg, dokumentierte Geheimoperation",
        wiki_refs=[WikiRef(lang="de", title="Operation Gold"), WikiRef(lang="en", title="Operation Gold"),
                   WikiRef(lang="en", title="George Blake")],
        search_queries=["Operation Gold Berliner Spionagetunnel", "Berlin Tunnel CIA MI6 1956", "George Blake KGB"],
        evidence_risk="low",
        viral_score=7,
    ),
    # Kanalın yeni imza yapısı: yaygın efsane ve belgelerin söylediği (efsane yalnızca araştırma ipucu; olgularda
    # geçmezse yapı kullanılmaz, legend_supported karar verir)
    "glienicke": Candidate(
        topic_id="bakeoff-glienicker-bruecke",
        working_title="Die Glienicker Brücke: Wie oft wurden hier wirklich Agenten getauscht?",
        collection_id="bakeoff",
        trend_link="-",
        evergreen_reason="Kalter Krieg, Agentenaustausch, Legende und Akte",
        wiki_refs=[WikiRef(lang="de", title="Glienicker Brücke"), WikiRef(lang="en", title="Glienicke Bridge"),
                   WikiRef(lang="en", title="Francis Gary Powers")],
        search_queries=["Glienicker Brücke Agentenaustausch 1962 1985 1986", "Abel Powers Austausch Glienicker Brücke",
                        "Wolfgang Vogel Agentenaustausch"],
        evidence_risk="low",
        viral_score=7,
        legend="Auf der Glienicker Brücke wurden im Kalten Krieg ständig Agenten ausgetauscht.",
    ),
}


class Writer:
    """Tek modelli, yedeksiz yazar: her çağrının süresini ve hatasını kaydeder."""

    def __init__(self, model: str, budget_s: float = MODEL_BUDGET_S):
        self.model = model
        self.budget_s = budget_s
        self.is_gemini = model.startswith("gemini")
        # NIM: çağrı başına 15 dk (JUDGE_TIMEOUT_S), en çok 2 deneme: yavaş ama iyi model hızından elenmesin
        if self.is_gemini:
            # Pro ve adı tanınmayan yeni Gemini'ler ('gemini-4-...') uzun düşünebilir: Pro zaman aşımı
            slow = is_pro(model) or not re.search(r"flash|lite", model)
            self.inner = LLM(models=[model], timeout_s=config.WRITER_PRO_TIMEOUT_S if slow else None)
        else:
            self.inner = JudgeLLM(None, models=[model], max_attempts=2)  # type: ignore[arg-type]
            self.inner.min_tokens = config.WRITER_NIM_MAX_TOKENS         # üretimdeki NIM yazarıyla aynı sınır
        self.calls: list[dict] = []
        self.t0: float | None = None

    def generate_json(self, prompt, schema, **kw):
        kw.pop("use_secondary", None)
        kw.pop("allow_fallback", None)
        if self.is_gemini:
            kw["use_secondary"] = False
        else:
            kw["allow_fallback"] = False
        t0 = time.monotonic()
        self.t0 = self.t0 or t0
        # bir NIM çağrısı en kötü 2 x 15 dk sürebilir: bitişi DEADLINE'ı aşacaksa hiç başlatılmaz
        if t0 - self.t0 > self.budget_s or remaining_s() < (600 if self.is_gemini else 1800):
            self.calls.append({"label": kw.get("label"), "s": 0, "ok": False, "error": "süre bütçesi doldu"})
            raise TimeoutError(f"model bütçesi doldu ({(t0 - self.t0) / 60:.0f} dk yazdı, sınır "
                               f"{self.budget_s / 60:.0f} dk)")
        try:
            out = self.inner.generate_json(prompt, schema, **kw)
            self.calls.append({"label": kw.get("label"), "s": round(time.monotonic() - t0, 1), "ok": True})
            return out
        except Exception as e:
            self.calls.append({"label": kw.get("label"), "s": round(time.monotonic() - t0, 1), "ok": False,
                               "error": str(e)[:300]})
            raise


class Pong(BaseModel):
    ok: bool


def ping(model: str) -> str:
    """Yazımdan önce kısa yoklama: model 150 sn içinde geçerli JSON döndürmüyorsa elenir (1. turda yanıt vermeyen
    modeller saatlerce bekletti). Dönüş: '' = canlı, aksi halde hata özeti."""
    t0 = time.monotonic()
    try:
        if model.startswith("gemini"):
            LLM(models=[model]).generate_json('Return the JSON object {"ok": true}.', Pong, label="ping",
                                              use_secondary=False)
        else:
            j = JudgeLLM(None, models=[model], max_attempts=1)   # type: ignore[arg-type]
            j.timeout, j.stall_s = 150.0, 90.0
            j.generate_json('Return the JSON object {"ok": true}.', Pong, label="ping", allow_fallback=False,
                            max_output_tokens=2048)
        log.info("[%s] yoklama tamam (%.0f sn)", model, time.monotonic() - t0)
        return ""
    except Exception as e:
        log.warning("[%s] yoklamada yanıt yok (%.0f sn): %s", model, time.monotonic() - t0, str(e)[:200])
        return f"{type(e).__name__}: {str(e)[:200]}"


def list_gemini_models() -> list[str]:
    """API anahtarının erişebildiği Gemini metin modelleri (hangi 'Pro' sürümü var, adı ne: üretim için bilgi)."""
    try:
        from google import genai
        client = genai.Client(api_key=config.GEMINI_API_KEY)
        names = sorted(m.name.removeprefix("models/") for m in client.models.list()
                       if "gemini" in m.name and "generateContent" in (getattr(m, "supported_actions", None) or []))
        log.info("Erişilebilen Gemini modelleri: %s", ", ".join(names) or "-")
        return names
    except Exception as e:
        log.warning("Gemini model listesi alınamadı: %s", str(e)[:200])
        return []


def build_dossier(key: str) -> Dossier:
    cached = OUT / key / "dossier.json"
    if cached.exists():
        return Dossier.load(cached)
    llm = LLM()
    llm.secondary = JudgeLLM(llm, models=[CRITIC_MODEL])
    d = ResearchAgent(llm, "de").build_dossier(TOPICS[key])
    if d is None:
        raise RuntimeError(f"Araştırma dosyası oluşturulamadı ({key}: kaynak/olgu yetersiz).")
    d.save(cached)
    return d


def budget_for(pairs_left: int) -> float:
    """Dinamik bütçe: kalan süre, kalan (model, konu) işlerine bölünür; en az MODEL_BUDGET_S. Erken bitiren veya
    yanıtsız modelin artan süresi yavaş ama iyi modellere kalır (DEADLINE denetimi taşmayı yine engeller)."""
    return max(MODEL_BUDGET_S, (remaining_s() - 900) / max(1, pairs_left))


def write_script(model: str, d: Dossier, budget_s: float = MODEL_BUDGET_S) -> dict:
    w = Writer(model, budget_s)
    judge = JudgeLLM(LLM(models=["gemini-3.5-flash", "gemini-3.1-flash-lite"]), models=CRITIC_MODELS)
    crew = EditorialCrew(llm=w, lang_code="de", judge=judge)  # type: ignore[arg-type]
    variant = LEGEND_VARIANT if legend_supported(d) else pick_variant(d.candidate.topic_id)  # produce() ile aynı
    target = word_budget(len(d.facts), "de")                     # produce() ile aynı
    res: dict = {"model": model, "variant": variant, "target": target, "ok": False}
    t0 = time.monotonic()
    acts: list[PlanAct] = []
    try:
        arc = crew.plan_arc(d, variant, target)
        res["working_title"] = arc.working_title
        arc_by_id = {a.act_id: a for a in arc.acts}
        for cfg in config.ACTS:    # produce() -> write_draft() ile aynı; yarıda kalırsa yazılan bölümler raporlanır
            sents = crew.write_act(cfg, arc_by_id[cfg["id"]], d, round(target * cfg["share"]), variant=variant,
                                   **crew.act_context(acts, cfg["id"], arc_by_id))
            acts.append(PlanAct(act_id=cfg["id"], name=cfg["name"], sentences=sents))
            renumber(acts)
        res["ok"] = True
    except Exception as e:
        res["error"] = f"{type(e).__name__}: {str(e)[:400]}"
        log.warning("[%s] yazım yarıda kaldı: %s", model, res["error"])
        log.debug(traceback.format_exc())
    res["seconds"] = round(time.monotonic() - t0)
    res["calls"] = w.calls
    res["acts"] = [a.model_dump() for a in acts]
    res["words"] = sum(s.words for a in acts for s in a.sentences)
    res["act_words"] = {a.act_id: sum(s.words for s in a.sentences) for a in acts}
    corpus = numbers_in(d.corpus(), min_digits=1)
    res["unsourced_numbers"] = [(s.id, numbers_missing(s.text, corpus)) for a in acts for s in a.sentences
                                if numbers_missing(s.text, corpus)]
    res["repeats"] = drop_repeated_sentences(copy.deepcopy(acts)) if acts else []
    if acts:
        style = stilbuch.check(acts, "de", d.corpus())
        res["style"] = style.as_dict()
        res["style_errors"] = style.errors()
        res["padding"] = padding_report(acts)
        res["closing_questions"] = sum(1 for a in acts[:-1] if a.sentences and a.sentences[-1].text.rstrip().endswith("?"))
    res["_crew"], res["_acts"] = crew, acts
    log.info("[%s] bitti: %d kelime, %ds, %d çağrı (%d hatalı)", model, res["words"], res["seconds"],
             len(w.calls), sum(not c["ok"] for c in w.calls))
    return res


def critique(res: dict, d: Dossier) -> None:
    if not res["_acts"]:
        return
    try:
        c = res["_crew"].critique(res["_acts"], d)
        judge = res["_crew"].judge
        res["critic"] = {"by": judge.last_model if judge.fallback_calls == 0 else "gemini (yedek)",
                         "overall": c.overall, "hook": c.hook_score, "pacing": c.pacing_score,
                         "clarity": c.clarity_score, "originality": c.originality_score,
                         "issues": [i.model_dump() for i in c.issues[:12]]}
    except Exception as e:
        res["critic"] = {"error": f"{type(e).__name__}: {str(e)[:300]}"}


def table(results: list[dict]) -> list[str]:
    rows = ["| Model | Durum | Kelime | Süre | Çağrı (hata) | Kaynaksız sayı | Tekrar | >15 kelime | >18 | du | "
            "Arşiv çerçevesi | Olgusuz belegt | Klişe | Perde sonu soru | Eleştirmen |",
            "|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|"]
    for r in results:
        if r.get("dead"):
            label = "SÜRE YETMEDİ" if r.get("skipped") else "YANITSIZ"
            rows.append(f"| {r['model']} | {label} | - | - | - | - | - | - | - | - | - | - | - | - | - |")
            continue
        crit = r.get("critic", {})
        score = f"{crit['overall']} ({crit.get('by') or '-'})" if "overall" in crit else ("hata" if crit else "-")
        st = r.get("style") or {}
        rows.append(f"| {r['model']} | {'tamam' if r['ok'] else 'YARIDA'} | {r['words']} | {r['seconds'] // 60} dk "
                    f"{r['seconds'] % 60} sn | {len(r['calls'])} ({sum(not c['ok'] for c in r['calls'])}) | "
                    f"{len(r['unsourced_numbers'])} | {len(r['repeats'])} | {round(st.get('long_share', 0) * 100)}% | "
                    f"{st.get('too_long', '-')} | {st.get('address', '-')} | {st.get('archive_framing', '-')} | "
                    f"{st.get('no_facts', '-')} | {st.get('avoid_words', '-')} | {r.get('closing_questions', '-')}/4 | "
                    f"{score} |")
    return rows


def write_reports(results: list[dict], d: Dossier, out: Path) -> list[str]:
    summary = [f"## {d.candidate.working_title}",
               (f"{len(d.facts)} doğrulanmış olgu, {len(d.sources)} kaynak. Yapı: {results[0].get('variant', '-')}. "
                f"Eleştirmen zinciri: {', '.join(CRITIC_MODELS)} → Gemini (Nemotron Ultra kendi metnini de puanlar). "
                f"Yazarlar {'aynı anda' if PARALLEL else 'sırayla'} çalıştı. Stilbuch hedefi: en çok %20 cümle "
                f"15 kelimeyi aşsın; du / arşiv çerçevesi / olgusuz belegt 0 olmalı."), "",
               *table(results), ""]
    for r in results:
        if r.get("error"):
            summary.append(f"- **{r['model']}** hata: {r['error']}")
        if r.get("padding"):
            summary.append(f"- {r['model']} dolgu payı: {r['padding']}")
    (out / "OZET.md").write_text("\n".join(summary) + "\n", encoding="utf-8")

    for r in results:
        if r.get("dead"):
            continue
        name = r["model"].replace("/", "__")
        lines = [f"# {r['model']}", f"Arbeitstitel: {r.get('working_title', '-')}",
                 f"Struktur: {r['variant']} | Ziel {r['target']} Wörter | Ist {r['words']} | {r['act_words']}", ""]
        for a in r["acts"]:
            lines.append(f"## Akt {a['act_id']}: {a['name']}")
            lines.append(" ".join(s["text"] for s in a["sentences"]))
            lines.append("")
        crit = r.get("critic", {})
        if r.get("style_errors"):
            lines.append("## Stilbuch-Fehler")
            lines += [f"- {e}" for e in r["style_errors"]]
        if crit.get("issues"):
            lines.append(f"## Kritik ({crit.get('by') or '-'})")
            lines += [f"- {i['sentence_id']}: {i['problem']} -> {i['fix']}" for i in crit["issues"]]
        (out / f"{name}.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    clean = [{k: v for k, v in r.items() if not k.startswith("_")} for r in results]
    (out / "results.json").write_text(json.dumps(clean, ensure_ascii=False, indent=2), encoding="utf-8")
    return summary


def main() -> int:
    config.ensure_dirs()
    config.setup_logging()
    OUT.mkdir(parents=True, exist_ok=True)
    models = [m.strip() for m in os.environ.get("BAKEOFF_MODELS", "").split(",") if m.strip()] or DEFAULT_MODELS
    keys = [k.strip() for k in os.environ.get("BAKEOFF_TOPICS", "").split(",") if k.strip() in TOPICS] or list(TOPICS)
    gem = list_gemini_models()
    models = resolve_models(models, lambda: gem)        # 'gemini-pro' -> en yeni Pro (yoksa listeden çıkar)
    dead = {m: err for m in models if (err := ping(m))}
    alive = [m for m in models if m not in dead]
    pros = [m for m in alive if is_pro(m)]
    if len(pros) > 1:                       # Pro adaylarından yalnızca yanıt veren ilki yazar (aynı aileyi iki kez yazdırma)
        log.info("Gemini Pro yazarı: %s (yanıt veren diğer Pro'lar atlandı: %s)", pros[0], ", ".join(pros[1:]))
        alive = [m for m in alive if m not in pros[1:]]
    log.info("Yazarlar: %s | yanıtsız: %s", ", ".join(alive) or "-", ", ".join(dead) or "-")
    overall = ["# Yazar karşılaştırması, 4. tur", "",
               f"Erişilebilen Gemini modelleri: {', '.join(gem) or '-'}", "",
               f"Süre: kalan süre kalan model-konu işlerine bölünür, iş başına en az {MODEL_BUDGET_S / 60:.0f} dk; "
               "NIM çağrısı başına 15 dk.", "",
               *(f"- {m}: yoklamada yanıt yok ({e})" for m, e in dead.items()), ""]
    done_sections: list[str] = []

    def flush(section: list[str]) -> None:
        (OUT / "OZET.md").write_text("\n".join(overall + done_sections + section) + "\n", encoding="utf-8")

    for key in keys:
        out = OUT / key
        out.mkdir(parents=True, exist_ok=True)
        try:
            d = build_dossier(key)
        except Exception as e:
            log.error("[%s] araştırma dosyası yok, konu atlandı: %s", key, e)
            overall += [f"## {TOPICS[key].working_title}", f"Araştırma dosyası oluşturulamadı: {e}", ""]
            continue
        log.info("[%s] araştırma dosyası: %d olgu, %d kaynak, efsane yapısı: %s", key, len(d.facts), len(d.sources),
                 "evet" if legend_supported(d) else "hayır")
        dead_rows = [{"model": m, "dead": True, "ok": False, "calls": [], "acts": [], "words": 0} for m in dead]
        results: list[dict] = []
        if PARALLEL:
            with ThreadPoolExecutor(max_workers=max(1, len(alive))) as ex:
                results = list(ex.map(lambda m: write_script(m, d), alive))
            for r in results:      # eleştirmen sırayla: tek modele aynı anda yüklenmesin
                critique(r, d)
        else:
            for i, m in enumerate(alive):
                if remaining_s() < MODEL_BUDGET_S * 0.5 + 900:
                    log.warning("[%s] süre yetmez (kalan %.0f dk), başlatılmadı.", m, remaining_s() / 60)
                    results.append({"model": m, "dead": True, "skipped": True, "ok": False, "calls": [], "acts": [],
                                    "words": 0})
                    continue
                pairs_left = (len(alive) - i) + len(alive) * (len(keys) - keys.index(key) - 1)
                budget = budget_for(pairs_left)
                log.info("[%s] %s: süre bütçesi %.0f dk (kalan %d iş)", key, m, budget / 60, pairs_left)
                r = write_script(m, d, budget)
                r["budget_min"] = round(budget / 60)
                if remaining_s() > 1600:          # eleştirmen çağrısı en çok JUDGE_CALL_BUDGET_S (1500 sn)
                    critique(r, d)
                results.append(r)
                flush(write_reports(results + dead_rows, d, out))     # ara rapor
        done_sections += write_reports(results + dead_rows, d, out)
        flush([])
    flush([])
    # Senaryolar kayda da yazılır (artifact indirilemeyen ortamlarda okunabilsin)
    print(f"\n===== OZET.md =====\n{(OUT / 'OZET.md').read_text(encoding='utf-8')}")
    for f in sorted(OUT.glob("*/*.md")):
        if f.name != "OZET.md":
            print(f"\n===== {f.parent.name}/{f.name} =====\n{f.read_text(encoding='utf-8')}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
