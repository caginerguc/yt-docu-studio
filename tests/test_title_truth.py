"""Başlık doğru mu: anlatıma uymayan başlık, kapak yazısı ve açıklama bir kez yeniden yazılır, sonra güvenli metin geçer
(02.01.2027: beraat eden sanık başlıkta binayı yakan kişi olmuştu). Kapak yazısının uzunluğu iyi başlığı düşürmez."""

from types import SimpleNamespace as NS

from common import FakeJudge, done, load_plan, ok

from src import agents_editorial as E, config

plan = load_plan()
crew = E.EditorialCrew.__new__(E.EditorialCrew)
crew.system, crew.lang = "", NS(code="de", name="German")
NAME = "Kernkraftwerk Gundremmingen"
seo = plan.seo.model_dump()
base = {k: seo[k] for k in "description_intro tags hashtags thumbnail_tag thumbnail_prompt_en shorts_hook discussion_question".split()}
base |= {"chapter_titles": [a.chapter_title for a in plan.acts], "thumbnail_object": "Ventil", "music_mood": "tension",
         "thumbnail_text": "3 METER WASSER"}
FALSE = "Warum zwei Arbeiter das Kernkraftwerk Gundremmingen absichtlich zerstörten"
GOOD = "Warum ein Kurzschluss das Kernkraftwerk Gundremmingen für immer stilllegte"
WORKING = "Der Unfall von Block A: warum das Kernkraftwerk Gundremmingen nie wieder ans Netz ging"


def build(packages, truth):
    """Her yazma sıradaki paketi alır; truth: her denetimin bulduğu sorunlar."""
    crew.judge = FakeJudge(iter([{**base, **p} for p in packages]), truth=truth)
    out = crew.build_seo(plan.acts, NS(facts=[]), NS(working_title=WORKING, twist_fact_id=""), plan.structure_variant, NAME)
    return out, crew.judge


def bad(field, why="the narration says a short circuit caused it"):
    return {"field": field, "problem": why}


out, judge = build([{"title": GOOD}], [[]])
ok(out.title == GOOD and len(judge.checked) == 1 and not judge.asks, "doğru başlık tek denetimle geçer")
ok(GOOD in judge.checked[0] and plan.acts[4].sentences[-1].text in judge.checked[0] and "3 METER WASSER" in judge.checked[0],
   "denetim başlığı, kapak yazısını ve anlatımın tamamını görür")
out, judge = build([{"title": FALSE}, {"title": GOOD}], [[bad("title")], []])
ok(out.title == GOOD and len(judge.checked) == 2, "yanlış başlık yeniden yazdırılır")
ok("YOUR LAST PACKAGE WAS UNTRUE" in judge.prompt and FALSE in judge.prompt and "short circuit" in judge.prompt,
   "yeniden yazan model neyin yanlış olduğunu görür")
out, judge = build([{"title": FALSE}, {"title": FALSE}], [[bad("title")], [bad("title")]])
ok(out.title == "Warum das Kernkraftwerk Gundremmingen nie wieder ans Netz ging" and len(judge.checked) == 2,
   "ikincisi de yanlışsa etiketi atılmış çalışma başlığı kullanılır, üretim durmaz")
ok(out.description_intro == base["description_intro"] and out.thumbnail_text == "3 METER WASSER", "doğru alanlara dokunulmaz")
out, judge = build([{"title": GOOD}, {"title": GOOD}], [[bad("thumbnail_text"), bad("description_intro")]] * 2)
ok(out.title == GOOD and out.thumbnail_text == "WAS GESCHAH?", "yanlış kapak yazısının yerine tarafsız soru geçer")
told = [s.text for s in plan.acts[0].sentences if s.evidence == "belegt"][:3]
ok(told and out.description_intro == " ".join(told), "yanlış açıklamanın yerine filmin kendi cümleleri geçer")
out, judge = build([{"title": FALSE}], [[bad("title")]])
ok(out.title.startswith("Warum das Kernkraftwerk") and len(judge.checked) == 1, "yeniden yazılamazsa da yanlış başlık yayınlanmaz")
out, judge = build([{"title": GOOD}], [])
ok(out.title == GOOD, "denetim yapılamazsa başlık kalır, üretim durmaz")
# --- kapak yazısının uzunluğu: bir kez sorulur, sonra kod kısaltır; iyi başlık bu yüzden atılmaz
long = {"title": GOOD, "thumbnail_text": "DREI METER WASSER IM GEBÄUDE"}
out, judge = build([long, long], [[]])
ok(out.title == GOOD and len(judge.asks) == 1 and out.thumbnail_text == "DREI METER WASSER", "uzun kapak yazısı kısaltılır")
crew.judge = FakeJudge([{**base, "title": GOOD}], truth=[[]])
crew.judge.last_model = "yazan-model"
crew.build_seo(plan.acts, NS(facts=[]), NS(working_title=WORKING, twist_fact_id=""), plan.structure_variant, NAME)
ok(crew.judge.avoided == ["yazan-model"] and config.task_of("packaging-truth") == "critic", "başlığı yazan model kendi başlığını denetlemez")
done()
