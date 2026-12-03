"""Yazar karşılaştırması: aynı araştırma dosyasından her aday modele senaryoyu baştan sona yazdırır.

Her model gerçek hattın yazım adımlarını aynen yapar (anlatı planı + 5 bölüm, kısa taslakta uzatma istekleri).
Eleştirmen yeniden yazımı yapılmaz, böylece modelin ilk elden ne yazdığı görülür. Yedek model kullanılmaz:
bir model yanıt vermezse o model "başarısız" sayılır, başka bir modelin metni onun adına yazılmaz.

Sonra her senaryo için:
  * kelime sayısı, süre, çağrı ve hata sayısı
  * kaynaklarda geçmeyen yıl/sayı içeren cümleler (uydurma göstergesi, kodla ölçülür)
  * tekrar eden cümleler (aynı denetim üretimde de çalışır)
  * yazar adayı olmayan bir modelin (GLM) eleştirmen puanı

Çıktı: output/bakeoff/  (özet + her model için okunabilir senaryo)

  python writer_bakeoff.py
  BAKEOFF_MODELS="nvidia/nemotron-3-ultra-550b-a55b,gemini-3.1-flash-lite" python writer_bakeoff.py
"""
from __future__ import annotations

import copy
import json
import logging
import os
import time
import traceback
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from src import config
from src.agent_researcher import Candidate, Dossier, ResearchAgent, WikiRef
from src.agents_editorial import EditorialCrew, drop_repeated_sentences, pick_variant, renumber
from src.grounding import numbers_in, numbers_missing
from src.llm import LLM
from src.llm_judge import JudgeLLM
from src.plan import PlanAct

log = logging.getLogger("makrokontext.bakeoff")

DEFAULT_MODELS = [
    "nvidia/nemotron-3-ultra-550b-a55b",
    "mistralai/mistral-large-4-1t-a52b",
    "moonshotai/kimi-k3.1-pro",
    "stepfun-ai/step-5-preview",
    "gemini-3.5-flash",
    "gemini-3.1-flash-lite",
]
CRITIC_MODEL = os.environ.get("BAKEOFF_CRITIC", "z-ai/glm-5.3-flash")
OUT = config.OUTPUT_DIR / "bakeoff"

TOPIC = Candidate(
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
)


class Writer:
    """Tek modelli, yedeksiz yazar: her çağrının süresini ve hatasını kaydeder."""

    def __init__(self, model: str):
        self.model = model
        self.is_gemini = model.startswith("gemini")
        self.inner = LLM(models=[model]) if self.is_gemini else JudgeLLM(None, models=[model])  # type: ignore[arg-type]
        self.calls: list[dict] = []

    def generate_json(self, prompt, schema, **kw):
        kw.pop("use_secondary", None)
        kw.pop("allow_fallback", None)
        if self.is_gemini:
            kw["use_secondary"] = False
        else:
            kw["allow_fallback"] = False
        t0 = time.monotonic()
        try:
            out = self.inner.generate_json(prompt, schema, **kw)
            self.calls.append({"label": kw.get("label"), "s": round(time.monotonic() - t0, 1), "ok": True})
            return out
        except Exception as e:
            self.calls.append({"label": kw.get("label"), "s": round(time.monotonic() - t0, 1), "ok": False,
                               "error": str(e)[:300]})
            raise


def build_dossier() -> Dossier:
    cached = OUT / "dossier.json"
    if cached.exists():
        return Dossier.load(cached)
    llm = LLM()
    llm.secondary = JudgeLLM(llm, models=[CRITIC_MODEL])
    d = ResearchAgent(llm, "de").build_dossier(TOPIC)
    if d is None:
        raise SystemExit("Araştırma dosyası oluşturulamadı (kaynak/olgu yetersiz).")
    d.save(cached)
    return d


def write_script(model: str, d: Dossier) -> dict:
    w = Writer(model)
    crew = EditorialCrew(llm=w, lang_code="de", judge=JudgeLLM(None, models=[CRITIC_MODEL]))  # type: ignore[arg-type]
    variant = pick_variant(d.candidate.topic_id)
    target = max(config.TARGET_WORDS[0], min(config.TARGET_WORDS[1], len(d.facts) * 55))
    res: dict = {"model": model, "variant": variant, "target": target, "ok": False}
    t0 = time.monotonic()
    acts: list[PlanAct] = []
    try:
        arc = crew.plan_arc(d, variant, target)
        res["working_title"] = arc.working_title
        arc_by_id = {a.act_id: a for a in arc.acts}
        used: set[str] = set()
        tail = ""
        for cfg in config.ACTS:
            sents = crew.write_act(cfg, arc_by_id[cfg["id"]], d, round(target * cfg["share"]), tail, used, variant)
            acts.append(PlanAct(act_id=cfg["id"], name=cfg["name"], sentences=sents))
            renumber(acts)
            used |= {f for s in sents for f in s.fact_ids}
            tail = " ".join(s.text for s in sents[-3:])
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
    res["_crew"], res["_acts"] = crew, acts
    log.info("[%s] bitti: %d kelime, %ds, %d çağrı (%d hatalı)", model, res["words"], res["seconds"],
             len(w.calls), sum(not c["ok"] for c in w.calls))
    return res


def critique(res: dict, d: Dossier) -> None:
    if not res["_acts"]:
        return
    try:
        c = res["_crew"].critique(res["_acts"], d)
        res["critic"] = {"overall": c.overall, "hook": c.hook_score, "pacing": c.pacing_score,
                         "clarity": c.clarity_score, "originality": c.originality_score,
                         "issues": [i.model_dump() for i in c.issues[:12]]}
    except Exception as e:
        res["critic"] = {"error": f"{type(e).__name__}: {str(e)[:300]}"}


def write_reports(results: list[dict], d: Dossier) -> None:
    rows = ["| Model | Durum | Kelime | Süre | Çağrı (hata) | Kaynaksız sayı | Tekrar | Eleştirmen |",
            "|---|---|---|---|---|---|---|---|"]
    for r in results:
        crit = r.get("critic", {})
        score = crit.get("overall", "-") if "error" not in crit else "hata"
        rows.append(f"| {r['model']} | {'tamam' if r['ok'] else 'YARIDA'} | {r['words']} | {r['seconds'] // 60} dk "
                    f"{r['seconds'] % 60} sn | {len(r['calls'])} ({sum(not c['ok'] for c in r['calls'])}) | "
                    f"{len(r['unsourced_numbers'])} | {len(r['repeats'])} | {score} |")
    summary = [f"# Yazar karşılaştırması: {d.candidate.working_title}",
               f"{len(d.facts)} doğrulanmış olgu, {len(d.sources)} kaynak. Eleştirmen: {CRITIC_MODEL}.", "",
               *rows, ""]
    for r in results:
        if r.get("error"):
            summary.append(f"- **{r['model']}** hata: {r['error']}")
    (OUT / "OZET.md").write_text("\n".join(summary) + "\n", encoding="utf-8")

    for r in results:
        name = r["model"].replace("/", "__")
        lines = [f"# {r['model']}", f"Arbeitstitel: {r.get('working_title', '-')}",
                 f"Struktur: {r['variant']} | Ziel {r['target']} Wörter | Ist {r['words']} | {r['act_words']}", ""]
        for a in r["acts"]:
            lines.append(f"## Akt {a['act_id']}: {a['name']}")
            lines.append(" ".join(s["text"] for s in a["sentences"]))
            lines.append("")
        crit = r.get("critic", {})
        if crit.get("issues"):
            lines.append("## Kritik (GLM)")
            lines += [f"- {i['sentence_id']}: {i['problem']} -> {i['fix']}" for i in crit["issues"]]
        (OUT / f"{name}.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    clean = [{k: v for k, v in r.items() if not k.startswith("_")} for r in results]
    (OUT / "results.json").write_text(json.dumps(clean, ensure_ascii=False, indent=2), encoding="utf-8")


def main() -> int:
    config.ensure_dirs()
    config.setup_logging()
    OUT.mkdir(parents=True, exist_ok=True)
    models = [m.strip() for m in os.environ.get("BAKEOFF_MODELS", "").split(",") if m.strip()] or DEFAULT_MODELS
    d = build_dossier()
    log.info("Araştırma dosyası: %d olgu, %d kaynak. Yazarlar: %s", len(d.facts), len(d.sources), ", ".join(models))
    with ThreadPoolExecutor(max_workers=len(models)) as ex:
        results = list(ex.map(lambda m: write_script(m, d), models))
    for r in results:      # eleştirmen sırayla: tek modele aynı anda yüklenmesin
        critique(r, d)
    write_reports(results, d)
    # Senaryolar kayda da yazılır (artifact indirilemeyen ortamlarda okunabilsin)
    for f in sorted(OUT.glob("*.md")):
        print(f"\n===== {f.name} =====\n{f.read_text(encoding='utf-8')}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
