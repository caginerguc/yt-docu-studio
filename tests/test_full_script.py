"""Senaryo hattının tamamı gerçek kodla, sahte modelle: anlatı planı, beş bölüm, eleştirmen, denetimler, kesitler, başlık.

27.12.2026: 1. bölümün isteğini kuran satırda bir yazım hatası vardı ve hiçbir kontrol o satırı çalıştırmıyordu (öteki
kontroller bu adımların yerine sahtesini koyar). Burada yalnızca modelin cevabı sahtedir.
"""

import copy
import re

from common import done, load_json, ok

from src import agent_researcher as AR, agents_editorial as E, config, history, llm as LL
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
ANSWER = next(f for s in ACTS[2].sentences for f in s.fact_ids if f not in (TWIST, FINALE, FACT))
TURNS = {i: next(f for s in ACTS[i].sentences[2:] for f in s.fact_ids if f not in (TWIST, FACT, ANSWER) and not any(
    f in x.fact_ids for a in PLAN.acts if a.act_id != i for x in a.sentences)) for i in (2, 3, 4)}


class Model:
    """Her isteğe yayınlanmış senaryodan cevap verir; istek metinlerini saklar."""

    last_model = "sahte"
    fix = None
    short_ok = True
    heavy, pick, ending, kwargs = False, 2, None, {}       # konu ağır mı, eleştirmenin seçimi, 5. bölümün son cümlesi
    ideas = ["Wir sollten daraus lernen.", "Die Zeit heilt alle Wunden.", "Ein Fehler dauert Sekunden. Seine Folgen bleiben.",
             "Manche Schuld wird erst gesehen, wenn niemand mehr sie tragen kann.", "Vorsicht ist besser?"]

    def __init__(self):
        self.used, self.prompts = {}, {}

    def generate_json(self, prompt, schema, validate=None, label="", **kwargs):
        self.prompts.setdefault(label, []).append(prompt)
        self.kwargs = {**self.kwargs, label: kwargs}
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
            return schema(working_title=PLAN.working_title, twist_fact_id=TWIST, finale_fact_id=FINALE, acts=acts, title_name=NAME, title_name_fact_id=FACT, first_answer_fact_id=ANSWER, conflict_fact_id=ANSWER,
                          aphorism_fits=self.heavy)
        if schema is E.AphorismIdeas:
            return schema(lines=self.ideas) if self.ideas else None
        if schema is E.AphorismChoice:
            return schema(pick=self.pick, reason="r")
        if schema is E.ActDraft:
            act = ACTS[int(re.search(r"act(\d)", label)[1])]
            out = [E.SentenceOut(**s.model_dump(include={"text", "evidence", "fact_ids", "pause_before"})) for s in act.sentences]
            if act.act_id == 5 and self.ending:
                out = [s for s in out if FINALE not in s.fact_ids] + [E.SentenceOut(text=self.ending, evidence="belegt", fact_ids=[FINALE], pause_before="none")]
            return schema(sentences=out)
        if schema is E.Critique:
            first = label == "critique" and len(self.prompts[label]) == 1
            score = 5 if first else 8
            bad = [E.Issue(sentence_id=PLAN.acts[1].sentences[2].id, problem="p", fix="f")] if first else []
            return schema(hook_score=score, pacing_score=score, clarity_score=score, originality_score=score, overall=score,
                          acts_to_rewrite=[], issues=bad, passing_names=["Erwin Beispiel"])
        if schema is E.RepairResult and self.fix:
            return schema(fixes=[self.fix])
        if schema is E.ActShots:
            shot = E.ShotOut(source="archive_photo", stock_query_en="old desk", archive_query_en="Gundremmingen nuclear plant",
                             archive_subject=NAME, ai_prompt_en="", camera="zoom_in")
            return schema(sentences=[E.SentenceShots(sentence_id=i, shots=[shot]) for i in re.findall(r"^(\S+) \(needs", prompt, re.M)])
        if schema is E.SeoOut:
            seo = PLAN.seo.model_dump()
            seo.update(chapter_titles=[a.chapter_title or a.name for a in PLAN.acts], thumbnail_object="Block A", music_mood="grave")
            return schema(**{k: v for k, v in seo.items() if k in schema.model_fields})
        if schema is E.ShortStoryOut and self.short_ok:
            told = [(s, next((f for f in s.fact_ids if f"\n{f} | " in prompt), "")) for s in PLAN.sentences() if s.fact_ids]
            keep = [(s, f) for s, f in told if f and not E.numbers_in(s.text) and len(s.text.split()) <= 14 and not s.text.endswith("?") and not E._DATED.search(s.text) and not E.stilbuch.is_open_claim(s.text)][:7]
            keep.sort(key=lambda x: len(x[0].text.split()) > E.SHORT_OPENING[0])      # ilk cümle kısa olmalı
            door = re.findall(r"^(\S+) HELD BACK \| ", prompt, re.M)[:1]          # son cümle saklanan olguya işaret eder
            return schema(main_point="Ein Unfall beendet einen Block.", opening_fact=keep[0][1], conflict_fact=keep[0][1], door="Warum?", lines=[dict(text=s.text, evidence="belegt", fact_ids=[f, *(door if s is keep[-1][0] else [])], picture_id=s.id) for s, f in keep], hook_text="Was geschah in Gundremmingen?",
                          title="Was in Gundremmingen wirklich geschah", cover_text="Ein Kraftwerk und sein erster Block", cover_object=re.findall(r"\b[A-ZÄÖÜ][a-zäöüß]{5,}", " ".join(s.text for s, _ in keep))[0],
                          cover_prompt_en="A reactor building at dusk")
        if schema is E.ShortFacts:
            return schema(problems=[], gives_away=[])
        if schema is E.ShortReader:
            return schema(who="w", what_happened="h", conflict="c", background=[], still_open="o", just_stops=False, unclear=[], understood=True)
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
ok(f"Sentence 2 tells the conflict behind it (fact {ANSWER})" in first and "Sentence 3 asks the film's central question" in first and "Sentence 4 is exactly 'Öffnen" in first,
   "1. bölümün isteği: olay, çatışma, soru, imza")
ok("FIRST MINUTE" in first and f"central question (fact {ANSWER})" in first and "how large it was" not in first and f"\n{ANSWER} | " in first.split("ALREADY TOLD")[0],
   "1. bölümün isteği: ilk dakika olayın içinde, cevabın ilk parçası bu bölümün olguları arasında")
ok("CODE FIRST MINUTE CHECK" in judge.prompts["critique"][0] and "do not lower overall" in judge.prompts["critique"][0], "eleştirmen ilk dakikaya bakar, genel puan etkilenmez")
ok("Frage 1?" in writer.prompts["act2"][0] and "Was wir nicht wissen" in writer.prompts["act5"][0], "bölümler birbirine soruyla bağlanır")
ok(f"It tells fact {FINALE}" in writer.prompts["act5"][0] and "MAIN OPEN POINT (before the finale): Frage 5?" in writer.prompts["act5"][0],
   "5. bölümün isteği: önce bilinmeyenler, en sonda final olgusu")
ok(all(f"TURN: near the middle of this act tell fact {TURNS[i]}" in writer.prompts[f"act{i}"][0] for i in (2, 3, 4)), "2., 3. ve 4. bölümün ortasında dönüm noktası")
ok((plan.twist_fact, plan.finale_fact, plan.turn_facts) == (TWIST, FINALE, {str(i): f for i, f in TURNS.items()}), "dönüm noktaları planla birlikte saklanır")
ok("CODE ENDING CHECK" in judge.prompts["critique"][0] and "strong_ending" in plan.critique, "eleştirmen sonu ayrıca puanlar")
ok({"critique", "factcheck", "shots-act1", "shots-act5", "seo"} <= judge.prompts.keys(), f"denetim, kesit ve başlık adımları çalıştı: {sorted(judge.prompts)}")
ok(all(s.shots for a in plan.acts for s in a.sentences), "her cümlenin görüntü planı var")
ok(plan.short.lines and [x.picture for x in plan.short.lines] == plan.short.sentence_ids and {"short-story", "short-facts", "short-reader"} <= judge.prompts.keys() and "short" not in judge.prompts,
   f"Short kendi hikâyesini anlatır: {len(plan.short.lines)} cümle")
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

# --- Aforizma: konu karar verir, yalnızca güçlü finalden sonra
END = "Zuletzt geht auch Block C vom Netz."


def film(heavy, ending=END, pick=2, ideas=Model.ideas):
    global judge
    w, judge = Model(), Model()
    w.heavy, w.ending, judge.pick, judge.ideas = heavy, ending, pick, ideas
    c = E.EditorialCrew(w, "de", judge)
    return c, c.produce(dossier()), judge


ok("aphorism" not in judge.prompts and not any(s.aphorism for s in plan.sentences()), "konu gerektirmiyorsa aforizma yok, istek de yok")
crew, plan, j = film(True)
last, before = plan.sentences()[-1], plan.sentences()[-2]
ok(last.aphorism and last.text == Model.ideas[3] and before.text == END and last.pause_before == before.pause_before == "long",
   f"ağır konuda finalden sonra: {before.text} / {last.text}")
ok(last.id == f"A5-{len(plan.acts[-1].sentences) - 1:02d}" and last.evidence == "ueberleitung" and not last.fact_ids and not last.year and len(last.shots) == 1,
   "olgu sayılmaz, tek görüntüsü var")
ok("closing thought of the film" in j.prompts["shots-act5"][0] and "closing thought" not in j.prompts["shots-act4"][0], "görüntüsü filmin kişisi ya da yeri")
asked = j.prompts["aphorism-pick"][0]
ok("1. Ein Fehler dauert" in asked and "lernen" not in asked and "Wunden" not in asked and "besser?" not in asked, "öğüt, bilinen söz ve soru eleştirmene bile gitmez")
ok(j.kwargs["aphorism"]["main"] == config.WRITER_MODELS[: config.WRITER_MAIN_COUNT] and j.kwargs["aphorism"]["waits"] == () and
   all("aphorism" not in v for v in crew.llm.used.values()), "asıl yazar bir kez yazar, beklenmez")
ask = j.prompts["short-story"][0]
ok(last.text not in ask and END not in ask and f"\n{FINALE} HELD BACK | " in ask, "ne aforizma ne filmin son cümlesi Short'un hikâyesine girer")
j.short_ok = False
crew.make_short(plan.acts, plan.seo, dossier())
ok(last.text not in j.prompts["short"][0] and END not in j.prompts["short"][0] and any(s.text in j.prompts["short"][0] for s in plan.acts[0].sentences), "yedek yolda da Short'a girmez")
j.short_ok = True
ok(not any(last.text in p for k in ("critique", "factcheck", "proofread") for p in j.prompts[k]), "metin denetimlerini etkilemez")
ok("Already used" not in asked and "One of the last films" not in asked and "one film in three or four" in asked, "yakın zamanda kullanılmadıysa olağan seçicilik")
ok("artificial or stuck on" in asked and "not like a slogan" in j.prompts["aphorism"][0], "yapay duran cümle elenir")


def past(*lines):
    history.save([dict(topic_id=f"t{i}", status="uploaded", language="de", date=f"2026-11-{i + 1:02d}T10:00:00+01:00", title="T", structure="countdown",
                       **({"aphorism": x} if x is not None else {})) for i, x in enumerate(lines)])


OLD = "Eine Strafe lässt sich erlassen. Verlorene Jahre nicht."
for lines, soon in ((("", OLD, ""), True), ((OLD, "", "", None), False), ((None, OLD), True)):
    past(*lines)
    _, p, k = film(True)
    ok((f"  {OLD}" in k.prompts["aphorism"][0], "One of the last films" in k.prompts["aphorism-pick"][0], p.aphorism() != "") == (True, soon, True),
       f"eskisi tekrarlanmaz; son 3 videoda {'vardı: yalnızca çok güçlüsü' if soon else 'yoktu'}, yine de konu karar verir")
history.save([])
for what, args in (("eleştirmen hiçbirini seçmezse", dict(pick=0)), ("geçersiz seçim", dict(pick=9)), ("model yanıt vermezse", dict(ideas=[])),
                   ("öneriler kurala uymazsa", dict(ideas=["Nie wieder."])), ("final zayıfsa", dict(ending=None))):
    ok(not any(s.aphorism for s in film(True, **args)[1].sentences()), f"film finalle biter: {what}")
config.APHORISM = False
ok(not film(True)[1].sentences()[-1].aphorism, "tek ayarla kapanır")
config.APHORISM = True

# Saklanan senaryonun onarımı: aforizma zayıf son sanılmaz, aynen kalır, yeniden istenmez
judge = Model()
crew = E.EditorialCrew(Model(), "de", judge)
seen = ProductionPlan.model_validate_json(plan.model_dump_json())
fixed = crew.repair(seen, dossier())
ok([s.text for s in fixed.sentences()][-2:] == [END, last.text] and fixed.sentences()[-1].shots and "aphorism" not in judge.prompts, "onarımdan sonra aynı aforizma")
ok(not any(last.text in p for p in judge.prompts["critique"]) and seen == plan, "eleştirmene gitmez, eldeki plan değişmez")
for heavy, end, want in ((True, "Zuletzt geht Block C vom Netz.", True), (True, "Was geschieht mit Block C?", False), (False, "Zuletzt geht Block C vom Netz.", True)):
    judge, w = Model(), Model()
    seen = plan.model_copy(deep=True, update={"aphorism_fits": heavy})
    seen.seo = seen.seo.model_copy(update={"title": "Warum Block C vom Netz ging", "thumbnail_text": "Block C", "thumbnail_tag": NAME})
    w.fix = E.SentenceFix(sentence_id=before.id, action="rewrite", text=end, evidence="belegt", fact_ids=[FINALE])
    out = E.EditorialCrew(w, "de", judge).repair(seen, dossier())
    tail = [s.text for s in out.sentences()][-2:]
    ok(tail[want ^ 1] == end and (tail[1] == last.text) == want and all(s.shots for s in out.sentences()) and "aphorism" not in judge.prompts and
       sum(s.aphorism for s in out.sentences()) == want, f"onarım son cümleyi değiştirdi: {tail}")
raw_g = E.GraphicsPlan(graphics=[E.GraphicOut(kind="dossier", title="T", sentence_id=last.id, fact_ids=[FINALE], items=[E.GraphicItemOut(key=FINALE, text="")])])
ok(E.apply_graphics(raw_g, copy.deepcopy(plan.acts), dossier(), 3, geocode=lambda *_: None) == 0, "üstüne grafik konmaz")

# Onarımda Short: görüntüsü duran hikâye kalır (cümle numaraları kaysa da), görüntüsü değişen yeniden yazılır
base = plan.model_copy(deep=True)
base.seo = base.seo.model_copy(update={"title": "Warum Block C vom Netz ging", "thumbnail_text": "Block C", "thumbnail_tag": NAME})
used = set(base.short.sentence_ids) | {x.id for x in base.sentences() if E.stilbuch.is_ritual(x.text)}
act = next(a for a in base.acts if any(x.id not in used and any(y.id in used for y in a.sentences[k + 1 :]) for k, x in enumerate(a.sentences[1:-1], 1)))
spare = next(x.id for k, x in enumerate(act.sentences[1:-1], 1) if x.id not in used and any(y.id in used for y in act.sentences[k + 1 :]))
texts = {x.id: x.text for x in base.sentences()}
for sid, how, text, kept in ((spare, "insert_after", "Zuletzt geht Block C vom Netz.", True), (base.short.sentence_ids[1], "rewrite", "Zuletzt geht auch Block A vom Netz.", False)):
    judge, w = Model(), Model()
    w.fix = E.SentenceFix(sentence_id=sid, action=how, text=text, evidence="belegt", fact_ids=[FACT])
    out = E.EditorialCrew(w, "de", judge).repair(base, dossier())
    now = {x.id: x.text for x in out.sentences()}
    ok(text in now.values() and set(out.short.sentence_ids) <= now.keys() and [x.picture for x in out.short.lines] == out.short.sentence_ids, f"onarım metni değiştirdi ({how}), Short geçerli")
    if kept:
        ok(out.short.sentence_ids != base.short.sentence_ids and [now[i] for i in out.short.sentence_ids] == [texts[i] for i in base.short.sentence_ids]
           and [x.text for x in out.short.lines] == [x.text for x in base.short.lines] and "short-story" not in judge.prompts, "hikâye kalır, görüntüleri yeni numaraları izler")
    else:
        ok(len(judge.prompts["short-story"]) == 1 and out.short.lines, "görüntüsü değişen Short yeniden yazılır")
done()
