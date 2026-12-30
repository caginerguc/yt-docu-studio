"""İlk dakika olayın içinde kalır (30.12.2026): Gundremmingen ve Paganini belgesellerinin izlenme grafiği metinleriyle karşılaştırıldı;
ikisinde de sorudan sonra tekrar, teknik bilgi ve ön tarih geliyor, izleyicinin üçte ikisi ilk dakikada çıkıyordu."""

from datetime import date
from types import SimpleNamespace as NS

from common import FakeJudge, config, done, load_plan, ok

from src import agents_editorial as E, analytics as AN
from src.plan import PlanAct, PlanSentence

RITUAL = "Öffnen wir die Akte."


def sents(*rows, act=1):
    return [PlanSentence(id=f"A{act}-{i:02d}", act_id=act, text=t, evidence="belegt" if f else "ueberleitung", fact_ids=list(f), pause_before="none")
            for i, (t, *f) in enumerate(rows)]


def editor(outs=(), answer="", year="1977"):
    crew = E.EditorialCrew.__new__(E.EditorialCrew)
    crew.system, crew.lang = "", NS(code="de", name="German")
    crew.judge = crew.llm = FakeJudge(list(outs), [])
    crew.critic_model = crew.review_model = ""
    crew._prior_writers, crew._compared, crew._answers = set(), set(), {}
    crew.judge.last_model = "sahte"
    crew._answer, crew._year = answer, year
    return crew


# --- 1. Yayınlanan metinler: ikisinde sorun bulunur, olayın içinde kalan açılışta bulunmaz
plan = load_plan()
flat = plan.sentences()
found = {flat[i].text[:28]: why for i, why in E.minute_findings(flat, "1977").items()}
ok([k[:14] for k in found] == ["An diesem Tag ", "Der Reaktor am", "Die Vorgeschic", "Die Vorgeschic", "Am 13. Juli 19"], f"Gundremmingen: {list(found)}")
ok("says again" in found["An diesem Tag endet für Bloc"] and any("1966" in w for w in found.values()) and any("1962" in w for w in found.values()), "tekrar, eski yıl ve ön tarih ayrı ayrı")
PAGANINI = sents(
    ("Paganini nannte die Geige wegen ihres kraftvollen Klangs 'il mio cannone violino', meine Kanonenvioline.", "F1"),
    ("Welches Geheimnis verbirgt sich hinter dem unvergleichlichen Klang dieses weltberühmten Instruments?",),
    (RITUAL,),
    ("Wien, März 1828. Ein italienischer Virtuose versetzt die Musikkritiker der Stadt in Aufruhr.", "F2"),
    ("Der Musikkritiker Ludwig Rellstab behauptet 1829 öffentlich, Paganinis Spiel wirke dämonisch.", "F3"),
    ("Der Musikkritiker Ludwig Rellstab behauptete 1829, Paganinis Spiel wirke dämonisch, als spiele Goethes Mephisto die Violine.", "F3"))
ok(list(E.minute_findings(PAGANINI, "1828")) == [5], "Paganini: aynı söz ikinci kez")
TOGURI = sents(
    ("Mit 750.000 Dollar war Iva Toguris Prozess 1949 das bis dahin teuerste amerikanische Gerichtsverfahren.", "F20"),
    ("Wie wurde Iva Toguri überhaupt als Tokyo Rose verurteilt?",),
    (RITUAL,),
    ("Japan, nach Kriegsende 1945.",),
    ("Doch eine einzelne Tokyo Rose gibt es nicht: Sie ist ein Phantom.", "F30"),
    ("Um sie zu finden, setzt Brundidge eine Belohnung aus.", "F13"),
    ("250 Dollar bietet er für den Kontakt zur gesuchten Person.", "F31"),
    ("Für ein Exklusivinterview mit ihr bietet er 2.000 Dollar.", "F31"),
    ("Iva Toguri gibt Reportern bereitwillig Auskunft, weil sie sich keiner Schuld bewusst ist.", "F16"))
ok(E.minute_findings(TOGURI, "1945") == {}, "olayın içinde kalan açılışa dokunulmaz")

# --- 2. Yanlış alarm yok: imza, soru, önceki yıl, adı açıklayan olgu, bir dakikadan sonrası, Christus öncesi
base = PAGANINI[:4]
old = ("Die Violine entstand im Jahr 1743 in Cremona.", "F7")
ok(list(E.minute_findings([*base, *sents(old)], "1828")) == [4], "eski yıla dönüş bulunur")
ok(E.minute_findings([*base, *sents(old)], "1828", ("F7",)) == {}, "başlıktaki adı ya da cevabı anlatan olgu eski olabilir")
ok(E.minute_findings([*base, *sents(old)], "") == {}, "sahnenin yılı bilinmiyorsa yıl denetlenmez")
ok(E.minute_findings([*base, *sents(("Im Jahr 1827 beginnt der Streit um das Konzert.", "F8"))], "1828") == {}, "bir yıl öncesi olayın parçasıdır")
ok(E.minute_findings([*base, *sents(old, ("Die Scheibe entstand um 1600 v. Chr. in Mitteldeutschland.", "F9"))], "2002") == {}, "Christus öncesi konuda yıl denetlenmez")
filler = sents(*[(f"{w} {w}weg {w}haus {w}berg {w}tal {w}bach {w}dorf {w}wald.", "F5") for w in ("Eich", "Buch", "Lind", "Birk", "Tann", "Esch", "Ulm", "Weid", "Ahorn", "Pappel", "Kiefer", "Erl")])
ok(E.minute_findings([*base, *filler, *sents(old)], "1828") == {}, "bir dakikadan sonra ön tarih serbest")

# --- 3. Cevabın ilk parçası: plan 1. bölüme koyar, kırılma ve final yerinde kalır
def arc(fid, twist="F5", finale="F8"):
    a = E.ArcPlan(working_title="t", twist_fact_id=twist, finale_fact_id=finale, first_answer_fact_id=fid, acts=[
        E.ArcAct(act_id=1, beats=[], fact_ids=["F1"], closing_question=""),
        E.ArcAct(act_id=2, beats=[], fact_ids=["F2", "F3"], closing_question="", turn_fact_id="F3"),
        E.ArcAct(act_id=3, beats=[], fact_ids=["F4", "F5"], closing_question=""),
        E.ArcAct(act_id=5, beats=[], fact_ids=["F8"], closing_question="")])
    E.place_first_answer(a, {f"F{i}" for i in range(1, 9)})
    E.place_story_facts(a, [NS(id=f"F{i}", status="belegt") for i in range(1, 9)])
    return a


a = arc("F4")
ok(a.acts[0].fact_ids == ["F1", "F4"] and a.acts[2].fact_ids == ["F5"], "olgu 1. bölüme geçer, 3. bölümde ikinci kez anlatılmaz")
ok(all(arc(x).first_answer_fact_id == "" and arc(x).acts[0].fact_ids == ["F1"] for x in ("F5", "F8", "F77", "")), "kırılma, final ve geçersiz olgu açılışa alınmaz")
ok(arc("F3").acts[1].turn_fact_id == "", "açılışta anlatılan olgu dönüm noktası sayılmaz")
ok(E.ArcPlan.model_validate({"working_title": "t", "twist_fact_id": "F1", "acts": []}).first_answer_fact_id == "", "yarım kalmış eski plan yüklenir")

# --- 4. Yazar, eleştirmen ve onarım aynı sorunu görür; en çok bir kez geri gider, üretim durmaz
crew = editor(answer="F6", year="1828")
ok(len(crew.minute_problems(PAGANINI)) == 2 and "(fact F6)" in crew._minute_rule() and "WHEN and WHERE" in crew._minute_rule(), "tekrar ve eksik cevap bulunur")
issues = crew.minute_issues([PlanAct(act_id=1, name="1", sentences=PAGANINI)])
ok(issues[0].startswith("A1-05: FIRST MINUTE") and "insert_after" in issues[1] and "F6" in issues[1], "onarıma cümlesiyle gider")
ok(editor().minute_issues([]) == [] and crew.minute_issues([PlanAct(act_id=5, name="5", sentences=sents(old, act=5))]) == [], "boş metinde ve öbür bölümlerde sorun aranmaz")


def draft(rows):
    return {"sentences": [dict(text=s.text, evidence=s.evidence, fact_ids=s.fact_ids, pause_before="none") for s in rows]}


better = [*PAGANINI[:5], *sents(("Wiener Handwerker hatten die Geige kurz zuvor umgebaut.", "F6"))]
for outs, last, why in (([draft(better)], "F6", "daha iyi taslak alınır"), ([draft(PAGANINI)], "F3", "düzelmeyen taslakta eldekiyle sürer"),
                        ([], "F3", "yazar yanıt vermezse eldekiyle sürer")):
    crew, calls = editor(outs, answer="F6", year="1828"), []
    ask = crew.llm.generate_json
    crew.llm.generate_json = lambda *a, **k: calls.append(a[0]) or ask(*a, **k)
    got = crew._fix_opening("P", E.ActDraft.model_validate(draft(PAGANINI)), 60, "Paganini Geige")
    ok(got.sentences[-1].fact_ids == [last] and len(calls) == 1 and "THE RULES FOR THE FIRST MINUTE" in calls[0], why + ", tek istek")

# --- 5. İzlenme grafiği YouTube'un verdiği her noktayla saklanır
curve = [{"elapsedVideoTimeRatio": k / 100, "audienceWatchRatio": 1 - k / 200, "relativeRetentionPerformance": 0.5} for k in range(1, 101)]
c = AN.Collector.__new__(AN.Collector)
c._q = lambda **k: curve
r = c._retention("x", date(2026, 12, 23), date(2026, 12, 26), 600)
ok(len(r["curve"]) == 100 and r["curve"][:2] == [[0.01, 0.995], [0.02, 0.99]] and r["curve"][-1] == [1.0, 0.5], "100 nokta: 10 dakikalık videoda 6 saniyede bir")
ok(r["r30"] == 97.5 and r["r60"] == 95.0 and r["r_half"] == 75.0, "30. ve 60. saniye ölçüleri değişmedi")
ok(config.FIRST_MINUTE_S == 60, "ayar")
done()
