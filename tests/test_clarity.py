"""27.12.2026 belgeselinin (Iva Toguri) analizinden çıkan beş kural: başlıktaki ad ilk 30 saniyede açıklanır, bir daha
dönmeyen kişiler görevleriyle anılır, tekrar kullanılan görüntü cümlesine uyar, müzik konunun havasına göre, Short kendi
sorusunu yanıtlar."""

import os
import random
from types import SimpleNamespace as NS

from common import ROOT, FakeJudge, config, done, load_plan, ok

from src import agents_editorial as E, media_generator as M, video_renderer as V
from src.image_check import FIT, NO, OK, SKIP
from src.plan import PlanAct, PlanSentence


def sent(sid, text, facts=(), evidence="belegt"):
    return PlanSentence(id=sid, act_id=int(sid[1]), text=text, evidence=evidence, fact_ids=list(facts), pause_before="none")


def editor(outs=(), question=()):
    crew = E.EditorialCrew.__new__(E.EditorialCrew)
    crew.system, crew.lang = "", NS(code="de", name="German")
    crew.judge = crew.llm = FakeJudge(list(outs), list(question))
    crew.critic_model = crew.review_model = ""
    crew._prior_writers, crew._compared, crew._answers = set(), set(), {}
    crew.judge.last_model = "sahte"
    return crew


# --- 1. Başlıktaki ad ilk 30 saniyede (metin: yayınlanan belgeselin kendi cümleleri)
OPEN = [
    ("Mit 750.000 Dollar war Iva Toguris Prozess 1949 das bis dahin teuerste amerikanische Gerichtsverfahren.", ["F1"]),
    ("Wie wurde Iva Toguri überhaupt als Tokyo Rose verurteilt?", []),
    ("Öffnen wir die Akte.", []),
    ("Japan, nach Kriegsende 1945.", ["F2"]),
    ("Clark Lee vom International News Service und Harry Brundidge von Cosmopolitan beginnen die Suche.", ["F2"]),
    ("Doch eine einzelne Tokyo Rose gibt es nicht: Sie ist ein Phantom.", ["F3"]),
    ("Um sie zu finden, setzt Brundidge eine Belohnung aus.", ["F4"]),
    ("250 Dollar bietet er für den Kontakt zur gesuchten Person.", ["F4"]),
    ("Für ein Exklusivinterview mit ihr bietet er 2.000 Dollar.", ["F4"]),
]
NAME = ("Soldaten nannten mehrere englischsprachige Radiostimmen aus Tokio einfach Tokyo Rose.", ["F9"])
act1 = PlanAct(act_id=1, name="1", sentences=[sent(f"A1-{i:02d}", *x) for i, x in enumerate(OPEN)])
crew = editor()
crew._title, crew._name = "Wie wurde Iva Toguri als 'Tokyo Rose' verurteilt?", ("Tokyo Rose", "F9")
early = E.early_sentences(act1.sentences)
ok(6 <= len(early) <= 8, f"30 saniye bu metinde {len(early)} cümle")
issue = crew.name_issue([act1])
ok(list(issue) == [early[-2].id] and "Tokyo Rose" in issue[early[-2].id] and "F9" in issue[early[-2].id], "eksikse onarıma gider")
ok("CODE NAME CHECK" in crew._name_line([act1]) and "Tokyo Rose" in crew._name_rule(), "eleştirmen de görür, yazar da")
good = PlanAct(act_id=1, name="1", sentences=[*act1.sentences[:4], sent("A1-09", *NAME), *act1.sentences[4:]])
ok(crew.name_issue([good]) == {} and crew._name_line([good]) == "", "sahneden sonra açıklanınca sorun yok")
late = PlanAct(act_id=1, name="1", sentences=[*act1.sentences, *act1.sentences, sent("A1-19", *NAME)])
ok(crew.name_issue([late]) != {}, "3:08'de açıklamak yetmez")
crew._name = ("Tokyo Rose", "")
ok(crew.name_issue([act1]) == {} and "Tokyo Rose" in crew._name_rule(), "olgu yoksa yalnızca istemdeki kural")


def arc(fid, twist="F5"):
    a = E.ArcPlan(working_title="t", twist_fact_id=twist, title_name="Tokyo Rose", title_name_fact_id=fid, acts=[
        E.ArcAct(act_id=1, beats=[], fact_ids=["F1", "F2"], closing_question=""),
        E.ArcAct(act_id=2, beats=[], fact_ids=["F9", "F4"], closing_question=""),
        E.ArcAct(act_id=3, beats=[], fact_ids=["F9"], closing_question="")])
    E.place_name_fact(a, {"F1", "F2", "F4", "F5", "F9"})
    return a


a = arc("F9")
ok([x.fact_ids for x in a.acts] == [["F9", "F1", "F2"], ["F4"], ["F9"]], "olgu 1. bölüme geçer; tek olgusu o olan bölüm boş kalmaz")
ok(arc("F77").title_name_fact_id == "" and arc("F9", twist="F9").acts[0].fact_ids == ["F1", "F2"], "geçersiz olgu ve dönüm noktası taşınmaz")
old = E.ArcPlan.model_validate({"working_title": "t", "twist_fact_id": "F1", "acts": []})
ok(old.title_name == "" and old.title_name_fact_id == "", "yarım kalmış eski plan yüklenir")
draft = [E.SentenceOut(text=t, evidence="belegt" if f else "ueberleitung", fact_ids=f, pause_before="none") for t, f in OPEN]
fixed = [*draft[:4], E.SentenceOut(text=NAME[0], evidence="belegt", fact_ids=NAME[1], pause_before="none"), *draft[4:]]
crew = editor([{"sentences": [x.model_dump() for x in fixed]}])
crew._name = ("Tokyo Rose", "F9")
got = crew._fix_opening("P", E.ActDraft(sentences=draft), 90, "Tokyo Rose")
ok(got.sentences[4].fact_ids == ["F9"] and "nobody has explained" in crew.llm.prompt, "açılış bir kez geri gönderilir")

# --- 2. Bir daha dönmeyen kişiler
A3 = [
    ("So trat die Moderatorin Foumy Saisho im Programm als Madame Tojo auf.", ["F5"]),
    ("Eine andere Sprecherin namens Myrtle Lipton verwendete den Namen Little Margie.", ["F5"]),
    ("Unter ihnen befinden sich Major Charles Cousens und Captain Wallace Ince.", ["F6"]),
    ("In genau diesem Rahmen schlägt Major Charles Cousens Iva Toguri als Sprecherin vor.", ["F7"]),
    ("Cousens will ihre Stimme bewusst zur Parodierung der Sendung einsetzen.", ["F7"]),
    ("Auch Harry Brundidge kehrt noch einmal zurück.", ["F4"]),
]
act3 = PlanAct(act_id=3, name="3", sentences=[sent(f"A3-{i:02d}", *x) for i, x in enumerate(A3)])
acts = [act1, act3]
title = "Wie wurde Iva Toguri als 'Tokyo Rose' verurteilt?"
want = {"Foumy Saisho": True, "Myrtle Lipton": True, "Charles Cousens": False, "Iva Toguri": False, "Harry Brundidge": False,
        "Ruth Hayakawa": False}
ok(all(E.passing_name(n, acts, title) is v for n, v in want.items()), "kod sayar: dönen kişi ve başlıktaki kişi kalır")
crit = dict(hook_score=5, pacing_score=5, clarity_score=5, originality_score=5, overall=5, acts_to_rewrite=[], issues=[])
D = NS(facts=[], side=[], sources=[], corpus=lambda: "", key_figures=[], open_questions=[])
crew = editor([{**crit, "passing_names": ["Foumy Saisho", "Charles Cousens", "Foumy Saisho"]}])
crew._title = title
c = crew.critique(acts, D)
ok(c.passing_names == ["Foumy Saisho"] and "passing_names" in crew.judge.prompt, "eleştirmenin yanlış önerisi elenir, ek istek yok")
ok(E.Critique(**crit).passing_names == [], "alan yoksa boş")
ok(list(E.name_findings(acts, c.passing_names)) == ["A3-00"], "sorun cümlesiyle yazara gider")
new = "So trat eine weitere Moderatorin im Programm als Madame Tojo auf."
for text, kept in ((new, True), ("So trat Foumy Saisho im Programm als die bekannte Madame Tojo auf.", False)):
    work = [act1.model_copy(deep=True), act3.model_copy(deep=True)]
    crew = editor([{"corrections": [{"sentence_id": "A3-00", "corrected_text": text}]}])
    crew._title, crew._passing = title, ["Foumy Saisho"]
    crew.style_repair(work, D)
    ok((work[1].sentences[0].text == new) is kept, f"üslup onarımı: {'ad yerine görev' if kept else 'ad duruyorsa öneri alınmaz'}")
ok("Name a person only if" in E.narration_rules("de"), "yazar kuralı baştan bilir")

# --- 3. Tekrar kullanılan görüntü cümlesine uyar
plan = load_plan()
first = plan.sentences()[10]
PICS = {"A9-01_shot1.jpg": "Burning ships", "A9-02_shot1.jpg": "Admiral", "A9-03_shot1.jpg": "Press conference", "A9-04_shot1.jpg": "Harbour"}


def refill(scores, text_title="", weak=0.0):
    g = M.MediaGenerator.__new__(M.MediaGenerator)
    M.MediaGenerator.__init__(g, plan)
    seen = []

    def verdict(sid, path, title="", provider=""):
        seen.append(path.name)
        s = scores[path.name] if scores else None
        return (SKIP, 1.0) if s is None else (FIT if s >= 0.5 else OK if s >= 0.3 else NO, s)

    g.check = NS(verdict=verdict)
    for p in config.SCENES_DIR.glob("*"):
        p.unlink()
    tasks, status = [(first.id, 1, first.shots[0], 1, 1)], ["missing"]
    for i, (name, t) in enumerate(PICS.items()):
        (config.SCENES_DIR / name).write_bytes(os.urandom(6000))
        g.origins[name] = {"kind": "archive", "title": t}
        tasks.append((name.split("_shot")[0], 1, first.shots[0], 1, i + 2))
        status.append("ok")
    out = M.MediaGenerator.shot_paths(first.id, 1)[1]
    if weak:
        f = config.SCENES_DIR / "_weak_x.jpg"
        f.write_bytes(b"s" * 6000)
        g._weak[out.stem] = {"score": weak, "file": f, "key": "w", "cc_by": False,
                             "commit": lambda q: g.origins.__setitem__(q.name, {"kind": "stock", "title": "Stock"})}
    g._fill_missing(tasks, status)
    return g.origins[out.name]["title"], seen, g


names = list(PICS)
got, seen, _ = refill(dict(zip(names, (0.1, 0.35, 0.8, 0.9))))
ok(got == "Press conference" and seen == names[:3], "yanan gemiler atlanır, ilk uygun görüntü alınır, gerisi sorulmaz")
ok(refill(dict(zip(names, (0.1, 0.35, 0.2, 0.0))))[0] == "Admiral", "uygunu yoksa en yüksek puanlı")
ok(refill(dict(zip(names, (0.1, 0.2, 0.05, 0.0))), weak=0.25)[0] == "Stock", "hiçbiri uymuyorsa cümle için bulunmuş stok")
got, seen, g = refill(dict(zip(names, (0.1, 0.2, 0.05, 0.0))))
ok(got == "Admiral" and g.stats["reused"] == 1, "stok da yoksa en az kötüsü; kesit boş kalmaz")
got, seen, _ = refill({})
ok(got == "Burning ships" and len(seen) == 1, "denetim kapalıysa eski davranış")
config.IMAGE_REUSE_TRIES, keep = 2, config.IMAGE_REUSE_TRIES
ok(len(refill(dict(zip(names, (0.1, 0.2, 0.9, 0.9))))[1]) == 2, "kesit başına soru sınırı")
config.IMAGE_REUSE_TRIES = keep
PICS["A9-04_shot1.jpg"] = " ".join(first.text.split()[:12])
ok(refill(dict(zip(names, (0.1, 0.35, 0.2, 0.9))))[1][0] == names[3], "adı cümleyle ortak sözcük taşıyan görüntüye önce bakılır")

# --- 4. Müzik konunun havasına göre
music = ROOT / "assets/music/classical"
files = [p for p in music.iterdir() if p.suffix.lower() in V.MUSIC_EXTS]
known = {key: [p for p in files if key in p.name.lower()] for key in config.MUSIC_MOODS}
ok(all(len(v) == 1 for v in known.values()) and len(known) == len(files), "her parça listede bir kez var")
folders = {m: [p for p in (ROOT / "assets/music" / m).iterdir() if p.suffix.lower() in V.MUSIC_EXTS] for m in config.MUSIC_FOLDERS}
ok({m: len(v) for m, v in folders.items()} == {"tension": 17, "grave": 14, "quiet": 12, "bright": 7}, "50 parçalık arşiv yerinde")
listed = (ROOT / "assets/music/KAYNAKLAR.md").read_text(encoding="utf-8")
ok(all(p.name in listed for v in folders.values() for p in v), "her parçanın kaynağı ve lisansı yazılı")
files += [p for v in folders.values() for p in v]
length = {p: 200.0 for p in files}
V.probe_duration = lambda p: length.get(p, 200.0)


def play(mood, need=590, seed=0):
    r = NS(plan=NS(seo=NS(music_mood=mood)), _rng=random.Random(seed))
    return V.VideoRenderer.pick_music(r, need)


def moods(p):
    if p.parent.name in config.MUSIC_FOLDERS:
        return (p.parent.name,)
    return next(m for key, m in config.MUSIC_MOODS.items() if key in p.name.lower())


for old_or_new, mood in (*((m, m) for m in ("tension", "grave", "quiet", "bright")), *config.MUSIC_OLD_MOODS.items()):
    ok(all(mood in moods(p) for seed in range(20) for p in play(old_or_new, seed=seed)), f"{old_or_new}: yalnızca bu havaya uyan parçalar")
ok(not any("Waltz" in p.name for s in range(40) for p in play("tension", seed=s)), "ihanet davasında vals çalmaz")
ok(len({play("tension", seed=s)[0] for s in range(40)}) >= 3, "aynı havada her videoda aynı parça çalmaz")
used = {p.parent.name for s in range(40) for p in play("tension", seed=s)}
ok(used == {"tension", "classical"}, "yeni arşiv ve eski parçalar birlikte çalar")
folders_kept, config.MUSIC_FOLDERS = config.MUSIC_FOLDERS, ()
order = [p.name for p in play("tension", need=5000)]
config.MUSIC_FOLDERS = folders_kept
ok(len(order) == 12 and "1812" in order[-1], "1812 ancak başka parça kalmayınca")
ok(len({p for s in range(120) for p in play("", seed=s)}) == len(files), "hava yazmıyorsa eski davranış")

# --- 5. Short kendi sorusunu yanıtlar
ids = plan.short.sentence_ids
base = dict(sentence_ids=ids, answer_id=ids[0], hook_text="Warum kostete dieser Unfall 2 Menschen das Leben?", title=plan.short.title,
            cover_text="Der erste tödliche AKW-Unfall", cover_object="Ventildeckel", cover_prompt_en="Valve")
better = "Wann geschah der erste tödliche AKW-Unfall?"
crew = editor([base], [dict(answered=False, better_question=better)])
ok(crew.pick_short(plan.acts, plan.seo).hook_text == better, "yanıtsız soru, cümlelerin yanıtladığı soruyla değişir")
crew = editor([base], [dict(answered=True, sentence_id=ids[0])])
ok(crew.pick_short(plan.acts, plan.seo).hook_text == base["hook_text"], "yanıtlanan soru kalır")
bad = [dict(answered=False, better_question=q) for q in ("Kurz?", "Unglaublich: Was geschah hier wirklich an diesem Tag", "Wie starben 777 Menschen im Kraftwerk?")]
crew = editor([base], bad)
ok(crew.pick_short(plan.acts, plan.seo).hook_text == base["hook_text"] and len(crew.judge.asks) == 3, "kurala uymayan öneri alınmaz")
crew = editor([{**base, "answer_id": ""}, base])
ok(crew.pick_short(plan.acts, plan.seo).sentence_ids == ids and "answer_id" in crew.judge.asks[0], "yanıtlayan cümle bir kez sorulur")
crew = editor([{**base, "title": "Warum starben 1975 zwei Männer im Kraftwerk?"}], [dict(answered=False, better_question=better)])
ok(crew.pick_short(plan.acts, plan.seo).title == better, "başlık soruysa o da")
done()
