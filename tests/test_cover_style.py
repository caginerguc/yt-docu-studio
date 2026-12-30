"""Kapak tarzı: olayın sayısı ve kendi nesnesi, Short kapağında cümle, elle yapılan kapakların korunması (PR #59)."""

import dataclasses
from types import SimpleNamespace as NS

from common import TMP as tmp, FakeJudge, config, done, load_plan, ok
from PIL import Image

from src import agents_editorial as E, ai_cover as A, cover_refresh as CR, short_renderer as R, thumbnail as T
from src.plan import ShortPlan

plan = load_plan()
ss = plan.sentences()
said = " ".join(s.text for s in ss)
# --- yazı yardımcıları
fl = E.figure_lines(ss)
ok(
    "265 Grad" in fl and "14. Dezember 1962" not in fl.split("Megawatt")[0] and fl.count("\n") < 24,
    "sayı adayları: birimli sayılar",
)
ok(T.sanitize_headline("280 °C geflutet") == "280 °C GEFLUTET", "° kapakta kalır")
ok(
    T.keep_units(["280", "°C", "GEFLUTET"]) == ["280\u00a0°C", "GEFLUTET"]
    and T.keep_units(["3", "SPIONE"]) == ["3", "SPIONE"],
    "sayı birimiyle bir satırda",
)
ok(T.keep_units("WER WAR ER?".split()) == ["WER", "WAR", "ER?"], "sayısız yazı aynı")
ok(
    E.cover_numbers_missing("3 METER WASSER", said) == []
    and E.cover_numbers_missing("280 °C GEFLUTET", said) == ["280"],
    "anlatımda olmayan sayı yakalanır (iki haneli de)",
)
ok(E.cover_numbers_missing("7 TONNEN GOLD", "Sie fanden 70 Tonnen") == ["7"], "tek haneli sayı da denetlenir")
ok(
    E.object_named("Ventildeckel", said)
    and E.object_named("Ventile", said)
    and not E.object_named("Isolator", "Wasser am Ventil")
    and not E.object_named("", said),
    "nesne anlatımdan",
)
ok(
    E.object_named("Radiomikrofon", "Toguri tritt am Mikrofon auf.")
    and E.object_named("Banktresor", "Die Tresore standen offen.")
    and not E.object_named("Radiomikrofon", "Das Radioprogramm lief auf dem Schiff.")
    and not E.object_named("Dampfschiff", "Der Dampf entwich am Ventil."),
    "bileşik sözcüğün son parçası yeter (Radiomikrofon ~ Mikrofon), ilk parçası yetmez",
)
# --- Short seçimi
crew = E.EditorialCrew.__new__(E.EditorialCrew)
crew.system = ""
crew.lang = NS(code="de", name="German")
base = dict(
    sentence_ids=plan.short.sentence_ids,
    answer_id=plan.short.sentence_ids[0],
    hook_text=plan.short.hook_text,
    title=plan.short.title,
    cover_object="Ventildeckel",
    cover_prompt_en="Rusted steel valve with an open cover in a dark boiler room. Steam.",
)
line = "265 Grad heißes Wasser: Der erste tödliche Unfall im AKW"
crew.judge = FakeJudge([{**base, "cover_text": "ERSTER AKW-UNFALL"}, {**base, "cover_text": line}])
s = crew.pick_short(plan.acts, plan.seo)
ok(
    s.cover_text == line and s.cover_prompt_en.startswith("Rusted"),
    "cümle ve nesne plana girer; kısa eski biçim geri gönderilir",
)
crew.judge = FakeJudge([{**base, "cover_text": line, "cover_object": "Isolator"}] * 2)
s = crew.pick_short(plan.acts, plan.seo)
ok(
    s.cover_prompt_en == "" and s.cover_text == line and len(crew.judge.asks) == 1,
    "seçilen cümlelerde olmayan nesne: bir kez sorulur, sonra kullanılmaz, Short durmaz",
)
crew.judge = FakeJudge([{**base, "cover_text": "280 Grad heißes Wasser im Reaktorgebäude"}] * 2)
s = crew.pick_short(plan.acts, plan.seo)
ok(s.cover_text == "" and "not spoken" in crew.judge.asks[0], "söylenmeyen sayı kapağa girmez")
ok(
    "gauge" in crew.judge.prompt and "{" not in crew.judge.prompt.split("RULES")[1].split("SCRIPT")[0],
    "istemde doldurulmamış alan yok",
)
# --- SEO
seo = plan.seo.model_dump() | {"music_mood": "tension"}
so = {
    **{
        k: seo[k]
        for k in (
            "title",
            "description_intro",
            "tags",
            "hashtags",
            "thumbnail_tag",
            "thumbnail_prompt_en",
            "music_mood",
            "shorts_hook",
            "discussion_question",
        )
    },
    "chapter_titles": [a.chapter_title for a in plan.acts],
    "thumbnail_object": "Ventil",
}
arc = NS(working_title=plan.working_title, twist_fact_id="")
d = NS(facts=[])
crew.judge = FakeJudge(
    [
        {**so, "thumbnail_text": "280 °C GEFLUTET", "thumbnail_object": "Isolator"},
        {**so, "thumbnail_text": "3 METER WASSER"},
    ]
)
o = crew.build_seo(plan.acts, d, arc, plan.structure_variant, "Kernkraftwerk Gundremmingen")
ok(
    o.thumbnail_text == "3 METER WASSER" and "280" in crew.judge.asks[0] and "thumbnail_object" in crew.judge.asks[0],
    "uzun kapak: söylenmeyen sayı ve yabancı nesne geri gönderilir",
)
ok("- Dieses Wasser hat eine Temperatur von 265 Grad" in crew.judge.prompt, "sayı listesi istemde")
crew.judge = FakeJudge([{**so, "thumbnail_text": "3 METER WASSER", "thumbnail_object": "Isolator"}] * 2)
ok(
    crew.build_seo(plan.acts, d, arc, plan.structure_variant, "").thumbnail_text == "3 METER WASSER"
    and len(crew.judge.asks) == 1,
    "nesne kuralı paketi durdurmaz",
)


# --- görüntü sırası
def P(**k):
    s = A.Subject(title="t", plan_prompt="Flooded reactor hall", ref=Image.new("RGB", (900, 600)), striking=True)
    return dataclasses.replace(s, **k)


ok(A.methods(P(), "h") == [("2", "scene"), ("3", "text")], "uzun video: ilgi çekici gerçek görsel önce")
ok(
    A.methods(P(short_prompt="Valve", short_own_event=True), "v")[0] == ("3", "text")
    and A.methods(P(short_prompt="Valve", short_own_event=True), "h")[0] == ("2", "scene"),
    "başka olayı anlatan Short: önce kendi nesnesi",
)
ok(A.methods(P(short_prompt="Valve"), "v")[0] == ("2", "scene"), "aynı olay, ilgi çekici görsel: önce o")
ok(A.methods(P(ref_is_person=True, person="X", person_state="dead"), "v")[0] == ("2", "person"), "portre kuralı aynı")


def run(subject, verdicts, orients=("h", "v")):
    gens, checks = [], []

    def gen(prompt, ref, size):
        gens.append(("v" if size == A.V_SIZE else "h", ref is not None, prompt))
        return Image.merge("RGB", [Image.effect_noise(size, 50) for _ in "rgb"]), "test"

    it = iter(verdicts)

    def chk(images, ref, person, title, llm=None, wanted=None, orients=None, device="", place=""):
        checks.append((len(images), ref is not None, wanted))
        good = next(it)
        return (
            None
            if good is None
            else [
                A.ImageVerdict(n=i + 1, unsafe=False, has_text=False, broken=False, mismatch=not g, reason="-")
                for i, g in enumerate(good)
            ]
        )

    g0, c0 = A.generate, A.check
    A.generate, A.check = gen, chk
    try:
        return A.make(subject, orients, out_dir=tmp / "th"), gens, checks
    finally:
        A.generate, A.check = g0, c0


r, g, c = run(P(short_prompt="Rusted valve in a boiler room", short_own_event=True), [[True], [True]])
ok(
    r.method == {"h": "2", "v": "3"}
    and any("Rusted valve" in x[2] for x in g if x[0] == "v")
    and c[1][2] == ["Rusted valve in a boiler room"],
    "Short kendi istemiyle; denetim istenen nesneyi bilir",
)
r, g, c = run(P(), [[True, True]])
ok(len(c) == 1 and r.method == {"h": "2", "v": "2"}, "aynı olay: tek denetim çağrısı (kota aynı)")
r, g, c = run(P(short_prompt="Valve", short_own_event=True), [[False], [True, True]])
ok(len(g) == 3 and len(c) == 2 and r.method == {"h": "3", "v": "3"}, "ilk yöntem olmazsa ikincisi, tek denetimde")
r, g, c = run(P(short_prompt="Valve", short_own_event=True), [[False], [False, False], [False]])
ok(len(g) == 4 and not r.h and not r.v, "en çok 4 üretim, sonra eski kapak")
r, g, c = run(P(short_prompt="Valve"), [None])
ok(not r.h and not r.v and len(c) == 1, "denetim yoksa yapay zekâ kapağı yok")
Image.effect_noise((1200, 800), 90).convert("RGB").save(config.SCENES_DIR / "thumb_bg.jpg", quality=95)
p2 = plan.model_copy(
    update={"short": ShortPlan(**{**plan.short.model_dump(), "cover_text": line, "cover_prompt_en": "Valve"})}
)
A.wiki_categories = lambda t: ["Kategorie:Kernkraftwerk"]
sb = A.subject_from_plan(p2, {"thumb_bg.jpg": {"kind": "archive", "thumb": True, "title": "Luftbild"}})
ok(
    sb.short_own_event and sb.short_prompt == "Valve" and sb.year == "1977",
    "1975 Short'u, 1977 belgeseli: ayrı olay algılanır",
)
ok(not A.subject_from_plan(plan, {}).short_prompt, "eski plan yüklenir, eskisi gibi çalışır")
ok(
    "splashes" in A.check_prompt(1, False, "", "t", ["valve"])
    and "- image 1: valve" in A.check_prompt(1, False, "", "t", ["valve"]),
    "kan benzeri leke ve istenen nesne denetimde",
)
ok("sDbIgdeEjpM" in CR.KEEP and "6BmgdCDcCOM" in CR.KEEP, "kendi kapakları korunur")
# --- çizim
Image.linear_gradient("L").resize((R.SW, R.SH)).convert("RGB").save(tmp / "b.png")
Image.new("RGB", (R.SW, R.SH), (205, 215, 225)).save(tmp / "hell.png")
for i, (b, t, y) in enumerate(
    [
        ("b", line, "1975"),
        ("hell", "Der erste tödliche Unfall in einem deutschen Kernkraftwerk", "1975"),
        ("b", "Er verkaufte seine Geige für 20.000 Francs und bereute es nie", ""),
        ("b", "UNFALL IM AKW", "1975"),
    ]
):
    q = R.short_thumbnail(tmp / f"{b}.png", t, tmp / f"s{i}.jpg", y)
    ok(Image.open(q).size == (R.SW, R.SH) and q.stat().st_size < 2_000_000, f"Short kapağı: {t[:40]}")
for i, t in enumerate(["280 °C GEFLUTET", "3 METER WASSER", "WER WAR ER?"]):
    T.build_thumbnail(
        Image.linear_gradient("L").resize((1280, 720)).convert("RGB"), t, 0, "AKTE 021", tmp / f"l{i}.jpg", year="1977"
    )
    ok(Image.open(tmp / f"l{i}.jpg").size == (1280, 720), f"uzun kapak çizildi: {t}")
done()
