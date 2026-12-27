"""Senaryo hattının tamamı gerçek kodla, sahte modelle: anlatı planı, beş bölüm, eleştirmen, denetimler, kesitler, başlık.

27.12.2026: 1. bölümün isteğini kuran satırda bir yazım hatası vardı ve hiçbir kontrol o satırı çalıştırmıyordu (öteki
kontroller bu adımların yerine sahtesini koyar). Burada yalnızca modelin cevabı sahtedir.
"""

import copy
import re

from common import done, load_json, ok

from src import agent_researcher as AR, agents_editorial as E, llm as LL
from src.plan import ProductionPlan

raw = load_json("held_plan.json")
PLAN = ProductionPlan.model_validate(raw["plan"])
AR.Dossier.save = lambda self, *a, **k: None
ProductionPlan.save = lambda self, *a, **k: None
ACTS = {a.act_id: a for a in PLAN.acts}
FACT = next(f for s in ACTS[1].sentences[:3] for f in s.fact_ids)
NAME = "Gundremmingen"
TWIST = next(f for s in ACTS[3].sentences for f in s.fact_ids)
TOLD = [f for s in PLAN.sentences() for f in s.fact_ids]
FINALE = next(f for s in reversed(ACTS[5].sentences) for f in s.fact_ids if TOLD.count(f) == 1)
TURNS = {i: next(f for s in ACTS[i].sentences[2:] for f in s.fact_ids if f not in (TWIST, FACT) and not any(
    f in x.fact_ids for a in PLAN.acts if a.act_id != i for x in a.sentences)) for i in (2, 3, 4)}


class Model:
    """Her isteğe yayınlanmış senaryodan cevap verir; istek metinlerini saklar."""

    last_model = "sahte"

    def __init__(self):
        self.used, self.prompts = {}, {}

    def generate_json(self, prompt, schema, validate=None, label="", **kwargs):
        self.prompts.setdefault(label, []).append(prompt)
        out = self.answer(prompt, schema, label)
        if out is None:
            raise LL.LLMError("sahte modelin cevabı yok")
        if validate:
            try:
                validate(out)
            except ValueError as e:
                raise LL.LLMError(str(e)) from e
        return out

    def answer(self, prompt, schema, label):
        if schema is E.ArcPlan:
            acts = [
                E.ArcAct(act_id=i, beats=["a", "b", "c"], closing_question=f"Frage {i}?", turn_fact_id=TURNS.get(i, ""),
                         fact_ids=sorted({f for s in a.sentences for f in s.fact_ids}))
                for i, a in ACTS.items()
            ]
            return schema(working_title=PLAN.working_title, twist_fact_id=TWIST, finale_fact_id=FINALE, acts=acts, title_name=NAME, title_name_fact_id=FACT)
        if schema is E.ActDraft:
            act = ACTS[int(re.search(r"act(\d)", label)[1])]
            return schema(sentences=[E.SentenceOut(**s.model_dump(include={"text", "evidence", "fact_ids", "pause_before"})) for s in act.sentences])
        if schema is E.Critique:
            first = label == "critique" and len(self.prompts[label]) == 1
            score = 5 if first else 8
            bad = [E.Issue(sentence_id=PLAN.acts[1].sentences[2].id, problem="p", fix="f")] if first else []
            return schema(hook_score=score, pacing_score=score, clarity_score=score, originality_score=score, overall=score,
                          acts_to_rewrite=[], issues=bad, passing_names=["Erwin Beispiel"])
        if schema is E.ActShots:
            shot = E.ShotOut(source="archive_photo", stock_query_en="old desk", archive_query_en="Gundremmingen nuclear plant",
                             archive_subject=NAME, ai_prompt_en="", camera="zoom_in")
            return schema(sentences=[E.SentenceShots(sentence_id=i, shots=[shot]) for i in re.findall(r"^(\S+) \(needs", prompt, re.M)])
        if schema is E.SeoOut:
            seo = PLAN.seo.model_dump()
            seo.update(chapter_titles=[a.chapter_title or a.name for a in PLAN.acts], thumbnail_object="Block A", music_mood="grave")
            return schema(**{k: v for k, v in seo.items() if k in schema.model_fields})
        empty = {E.FactCheckResult: "flags", E.ProofreadResult: "corrections", E.RepairResult: "fixes", E.OpenAnswers: "answers",
                 E.GraphicsPlan: "graphics"}
        return schema(**{empty[schema]: []}) if schema in empty else None


def dossier():
    d = AR.Dossier.from_dict(copy.deepcopy(raw["dossier"]))
    d.audited = True
    return d


writer, judge, saved = Model(), Model(), []
LL.LLM = E.LLM = lambda *a, **k: judge  # küçük işler de sahte modele gider
crew = E.EditorialCrew(writer, "de", judge)
plan = crew.produce(dossier(), save=saved.append)
ok(len(plan.acts) == 5 and all(a.sentences for a in plan.acts), "beş bölüm gerçek yazma adımından geçti")
ok(all(writer.prompts.get(f"act{i}") for i in range(1, 6)), "her bölüm için istek kuruldu")
first = writer.prompts["act1"][0]
ok("OPENING ORDER" in first and f"who or what '{NAME}' is" in first and f"(fact {FACT})" in first and "WHEN and WHERE" in first,
   "1. bölümün isteği: açılış sırası, başlıktaki ad, yer ve zaman")
ok("Frage 1?" in writer.prompts["act2"][0] and "Was wir nicht wissen" in writer.prompts["act5"][0], "bölümler birbirine soruyla bağlanır")
ok(f"It tells fact {FINALE}" in writer.prompts["act5"][0] and "MAIN OPEN POINT (before the finale): Frage 5?" in writer.prompts["act5"][0],
   "5. bölümün isteği: önce bilinmeyenler, en sonda final olgusu")
ok(all(f"TURN: near the middle of this act tell fact {TURNS[i]}" in writer.prompts[f"act{i}"][0] for i in (2, 3, 4)), "2., 3. ve 4. bölümün ortasında dönüm noktası")
ok((plan.twist_fact, plan.finale_fact, plan.turn_facts) == (TWIST, FINALE, {str(i): f for i, f in TURNS.items()}), "dönüm noktaları planla birlikte saklanır")
ok("CODE ENDING CHECK" in judge.prompts["critique"][0] and "strong_ending" in plan.critique, "eleştirmen sonu ayrıca puanlar")
ok({"critique", "factcheck", "shots-act1", "shots-act5", "seo"} <= judge.prompts.keys(), f"denetim, kesit ve başlık adımları çalıştı: {sorted(judge.prompts)}")
ok(all(s.shots for a in plan.acts for s in a.sentences), "her cümlenin görüntü planı var")
ok(plan.seo.title and plan.seo.music_mood == "grave" and len(saved) == 6, "başlık yazıldı, her bölümden sonra kaydedildi")

# Bütün anlatı yapıları ve yeniden yazım isteği
facts = dossier()
arc = {a.act_id: a for a in writer.answer("", E.ArcPlan, "arc").acts}
for variant in E.STRUCTURE_VARIANTS:
    for cfg in E.config.ACTS:
        old = ACTS[cfg["id"]].sentences if variant == E.LEGEND_VARIANT else None
        crew.write_act(cfg, arc[cfg["id"]], facts, 200, "", set(), variant, feedback="x", previous=old)
ok(True, f"{len(E.STRUCTURE_VARIANTS)} anlatı yapısının her bölümü yazılabiliyor")

# Zayıf bulunup saklanan senaryo
fixed = crew.repair(plan, dossier())
ok(len(fixed.acts) == 5, "saklanan senaryonun onarımı da baştan sona çalışır")
done()
