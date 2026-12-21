"""Yazar karşılaştırması: aynı araştırma dosyasından her aday modele senaryoyu baştan sona yazdırır.

Her model gerçek hattın yazım adımlarını aynen yapar (anlatı planı + 5 bölüm, kısa taslakta uzatma istekleri), sonra
üretimdeki eleştirmen metni puanlar. BAKEOFF_REPAIR=1 ise üretimdeki cümle onarımı da bir kez uygulanıp yeniden
puanlanır. Yedek model kullanılmaz: bir model yanıt vermezse "başarısız" sayılır, başka bir modelin metni onun adına
yazılmaz.

KOTA: Güçlü modellerin her birinde günde 20 istek var ve bir senaryo 8-14 istek harcar. Salı/Çarşamba ve
Cumartesi/Pazar çalıştırma: o günlerin kotası belgesele aittir.

Her senaryo için:
  * kelime sayısı, süre, çağrı ve hata sayısı
  * kaynaklarda geçmeyen yıl/sayı içeren cümleler (uydurma göstergesi, kodla ölçülür)
  * tekrar eden cümleler (aynı denetim üretimde de çalışır)
  * Stilbuch denetimi (kodla): 15 kelimeyi aşan cümle payı, 18'i aşan, "du" hitabı, uydurma arşiv çerçevesi,
    olgusuz "belegt" cümle, kaçınılacak sıfatlar; dolgu payı (olgusuz cümle)
  * eleştirmenin puanı (hiçbir model kendi metnini puanlamaz)

Çıktı: output/bakeoff/<konu>/  (özet + her model için okunabilir senaryo) ve output/bakeoff/OZET.md

  python writer_bakeoff.py
  BAKEOFF_MODELS="gemini-4-helium,gemini-3.6-flash" BAKEOFF_TOPICS=glienicke python writer_bakeoff.py

Önceki turlar (NVIDIA modelleriyle, 04-07.12.2026) ve sonuçları: docs/GELISTIRME_GUNLUGU.md.
"""
from __future__ import annotations

import copy
import json
import logging
import os
import time
import traceback
from pathlib import Path

from src import config, stilbuch
from src.agent_researcher import Candidate, Dossier, ResearchAgent, WikiRef
from src.agents_editorial import (EditorialCrew, choose_variant, drop_repeated_sentences, legend_supported,
                                  padding_report, renumber, word_budget)
from src.grounding import numbers_in, numbers_missing
from src.llm import LLM, usage_summary
from src.llm_writer import WriterChain
from src.plan import PlanAct

log = logging.getLogger("makrokontext.bakeoff")

DEFAULT_MODELS = [config.HELIUM, config.HYDROGEN, config.FLASH_36]
DEFAULT_TOPICS = ["gold"]
REPAIR = os.environ.get("BAKEOFF_REPAIR", "0") == "1"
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


class Writer(WriterChain):
    """Tek modelli, yedeksiz yazar: her çağrının süresini ve hatasını kaydeder."""

    def __init__(self, model: str):
        super().__init__([model])
        self.log: list[dict] = []

    def generate_json(self, prompt, schema, *, label="json", **kw):
        t0, err = time.monotonic(), ""
        try:
            return super().generate_json(prompt, schema, label=label, **kw)
        except Exception as e:
            err = str(e)[:300]
            raise
        finally:
            self.log.append({"label": label, "s": round(time.monotonic() - t0, 1), "ok": not err,
                             **({"error": err} if err else {})})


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
    d = ResearchAgent(LLM(), "de").build_dossier(TOPICS[key])
    if d is None:
        raise RuntimeError(f"Araştırma dosyası oluşturulamadı ({key}: kaynak/olgu yetersiz).")
    d.save(cached)
    return d


def write_script(model: str, d: Dossier) -> dict:
    w = Writer(model)
    crew = EditorialCrew(llm=w, lang_code="de", judge=LLM())
    variant, _ = choose_variant(d, [])                          # produce() ile aynı (tekrar sınırı yok)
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
    res["calls"] = w.log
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
             len(w.log), sum(not c["ok"] for c in w.log))
    return res


def critique(res: dict, d: Dossier, key: str = "critic") -> None:
    if not res["_acts"]:
        return
    try:
        c = res["_crew"].critique(res["_acts"], d)
        res[key] = {"by": res["_crew"].judge.last_model, "overall": c.overall, "hook": c.hook_score,
                    "pacing": c.pacing_score, "clarity": c.clarity_score, "originality": c.originality_score,
                    "issues": [i.model_dump() for i in c.issues]}
        res["_critique"] = c
    except Exception as e:
        res[key] = {"error": f"{type(e).__name__}: {str(e)[:300]}"}


def repair(res: dict, d: Dossier) -> None:
    """Üretimdeki tek istekli cümle onarımı ve yeniden puanlama: onarım gerçekten işe yarıyor mu?"""
    if "_critique" not in res or not res["ok"]:
        return
    try:
        res["repairs"] = res["_crew"].repair_sentences(res["_acts"], d, res["_critique"])
    except Exception as e:
        res["error"] = f"onarım: {type(e).__name__}: {str(e)[:300]}"
        return
    res["repaired"] = [a.model_dump() for a in res["_acts"]]
    critique(res, d, "critic_repaired")


def table(results: list[dict]) -> list[str]:
    rows = ["| Model | Durum | Kelime | Süre | Çağrı (hata) | Kaynaksız sayı | Tekrar | >15 kelime | >18 | du | "
            "Arşiv çerçevesi | Olgusuz belegt | Klişe | Perde sonu soru | Eleştirmen |",
            "|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|"]
    for r in results:
        crit, fixed = r.get("critic", {}), r.get("critic_repaired", {})
        score = f"{crit['overall']} ({crit.get('by') or '-'})" if "overall" in crit else ("hata" if crit else "-")
        if "overall" in fixed:
            score += f", onarımdan sonra {fixed['overall']} ({fixed.get('by') or '-'})"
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
                f"Eleştirmen: {', '.join(config.TASK_MODELS['critic'])} (yazan model en sona alınır). Stilbuch hedefi: "
                f"en çok %20 cümle 15 kelimeyi aşsın; du / arşiv çerçevesi / olgusuz belegt 0 olmalı."), "",
               *table(results), ""]
    for r in results:
        if r.get("error"):
            summary.append(f"- **{r['model']}** hata: {r['error']}")
        if r.get("padding"):
            summary.append(f"- {r['model']} dolgu payı: {r['padding']}")
    (out / "OZET.md").write_text("\n".join(summary) + "\n", encoding="utf-8")

    for r in results:
        name = r["model"].replace("/", "__")
        lines = [f"# {r['model']}", f"Arbeitstitel: {r.get('working_title', '-')}",
                 f"Struktur: {r['variant']} | Ziel {r['target']} Wörter | Ist {r['words']} | {r['act_words']}", ""]
        for a in r["acts"]:
            lines.append(f"## Akt {a['act_id']}: {a['name']}")
            lines.append(" ".join(s["text"] for s in a["sentences"]))
            lines.append("")
        if r.get("repaired"):
            lines += ["## Nach der Satzreparatur", ""]
            for a in r["repaired"]:
                lines += [f"### Akt {a['act_id']}: {a['name']}", " ".join(x["text"] for x in a["sentences"]), ""]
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
    keys = [k.strip() for k in os.environ.get("BAKEOFF_TOPICS", "").split(",") if k.strip() in TOPICS] or DEFAULT_TOPICS
    gem = list_gemini_models()                          # anahtarın listesindeki yeni modeller de raporda görünsün
    log.info("Yazarlar: %s", ", ".join(models))
    sections = ["# Yazar karşılaştırması", "", f"Erişilebilen Gemini modelleri: {', '.join(gem) or '-'}", ""]

    def flush(extra: list[str]) -> None:                # her modelden sonra: iş kesilse de o ana kadarki kalır
        (OUT / "OZET.md").write_text("\n".join(sections + extra) + "\n", encoding="utf-8")

    for key in keys:
        out = OUT / key
        out.mkdir(parents=True, exist_ok=True)
        try:
            d = build_dossier(key)
        except Exception as e:
            log.error("[%s] araştırma dosyası yok, konu atlandı: %s", key, e)
            sections += [f"## {TOPICS[key].working_title}", f"Araştırma dosyası oluşturulamadı: {e}", ""]
            continue
        log.info("[%s] araştırma dosyası: %d olgu, %d kaynak, efsane yapısı: %s", key, len(d.facts), len(d.sources),
                 "evet" if legend_supported(d) else "hayır")
        results: list[dict] = []
        for m in models:
            r = write_script(m, d)
            critique(r, d)
            if REPAIR:
                repair(r, d)
            results.append(r)
            flush(write_reports(results, d, out))
        sections += write_reports(results, d, out)
    sections.append(f"Harcanan günlük haklar: {usage_summary()}")
    flush([])
    # Senaryolar kayda da yazılır (artifact indirilemeyen ortamlarda okunabilsin)
    print(f"\n===== OZET.md =====\n{(OUT / 'OZET.md').read_text(encoding='utf-8')}")
    for f in sorted(OUT.glob("*/*.md")):
        if f.name != "OZET.md":
            print(f"\n===== {f.parent.name}/{f.name} =====\n{f.read_text(encoding='utf-8')}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
