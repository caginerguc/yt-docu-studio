"""Kapak: önce olayın kendi yeri ya da nesnesi; gerçek görsel yalnızca ilgi çekiciyse yeniden çizilir (PR #63)."""

import types

from common import TMP as tmp, config, done, load_plan, ok
from PIL import Image

from src import ai_cover as A, cover_refresh as CR, thumb_pick as TP
from src.media_generator import MediaGenerator

OWN, SCENE, FACE = ("3", "text"), ("2", "scene"), ("2", "person")


def subject(**k):
    return A.Subject(title="t", plan_prompt="Flooded hall", short_prompt="Valve", ref=Image.new("RGB", (900, 600)), **k)


face = dict(ref_is_person=True, person="X")
# --- sıra: uzun video ve Short aynı kural
for o in "hv":
    ok(
        A.methods(subject(), o) == [OWN, OWN],
        f"{o}: sıradan gerçek görsel kapağa girmez, olayın kendisi iki kez denenir",
    )
    ok(A.methods(subject(striking=True), o) == [SCENE, OWN], f"{o}: ilgi çekici görsel yeniden çizilir")
    ok(A.methods(subject(striking=True, person_state="dead", **face), o) == [FACE, OWN], f"{o}: tarihî portre")
    for state in ("living", "unknown"):
        ok(A.methods(subject(striking=True, person_state=state, **face), o) == [OWN, OWN], f"{o}: yüz yok: {state}")
ok(A.methods(subject(striking=True, short_own_event=True), "v") == [OWN, SCENE], "Short başka olay: önce kendi nesnesi")
ok(A.methods(A.Subject(title="t", plan_prompt="Hall"), "v") == [OWN, OWN], "gerçek görsel yoksa olayın kendisi")
config.COVER_OWN_FIRST = ["v"]
ok(A.methods(subject(), "h") == [SCENE, OWN], "eski sıraya ayarla dönülebilir")
config.COVER_OWN_FIRST = ["h", "v"]
G, B, D = "iyi", "bozuk", "sönük"


# --- üretim: çizilen görseller ve denetim sayısı
def run(s, verdicts):
    gens, it = [], iter(verdicts)
    old = A.generate, A.check

    def gen(prompt, ref, size):
        gens.append(("v" if size == A.V_SIZE else "h", ref is not None, "bolder view" in prompt))
        return Image.new("RGB", size, (len(gens) * 40, 0, 0)), "test"

    def check(images, *a, **k):
        got = next(it)
        return got and [
            A.ImageVerdict(
                n=i + 1, unsafe=False, has_text=False, broken=x == B, mismatch=False, dull=x == D, reason="-"
            )
            for i, x in enumerate(got)
        ]

    A.generate, A.check = gen, check
    try:
        return A.make(s, ("h", "v"), out_dir=tmp / "sc"), gens
    finally:
        A.generate, A.check = old


def red(path):
    return round(Image.open(path).convert("RGB").getpixel((5, 5))[0] / 40)


r, g = run(subject(), [[G, G]])
ok(
    r.method == {"h": "3", "v": "3"} and not any(x[1] for x in g) and len(g) == 2,
    "sıradan görsel verilmez, tek denetim",
)
r, g = run(subject(striking=True), [[G, G]])
ok(r.method == {"h": "2", "v": "2"} and len(g) == 2, "ilgi çekiciyse ikisi de ondan, tek denetim")
r, g = run(subject(), [[B, G], [G]])
ok(
    r.method == {"h": "3", "v": "3"} and g[2] == ("h", False, True) and red(r.h) == 3,
    "bozuksa başka açıdan bir kez daha",
)
r, g = run(subject(), [[D, G], [G]])
ok(red(r.h) == 3 and red(r.v) == 2, "sönükse bir kez daha, iyisi kullanılır")
r, g = run(subject(), [[D, G], [B]])
ok(red(r.h) == 1 and r.method["h"] == "3", "ikincisi bozuksa sönük olan yedekten kullanılır")
r, g = run(subject(), [[D, D], [D, D]])
ok(r.h and r.v and len(g) == 4, "ikisi de sönükse yine kapak var, üretim sınırı 4")
r, g = run(subject(), [[D, B], None])
ok(r.h and not r.v and len(g) == 4, "ikinci denetim yapılamazsa denetlenmiş yedek kullanılır")
r, g = run(subject(), [[B, B], [B, B]])
ok(not r.h and not r.v and len(g) == 4, "hepsi bozuksa yapay zekâ kapağı yok")
# --- gerçekçilik
long = A.text_prompt("Reactor building at dusk. " * 60, "v", again=True)
ok("real photograph" in long and long.endswith(A.TAIL) and len(long) <= 2000, "uzun istemde de gerçekçilik kuralı")
ok("artificial at first glance" in A.check_prompt(1, False, "", "t"), "yapay duran görsel elenir")
rules = A.COVER_IMAGE_RULES
ok("PLACE the film is about" in rules and "ordinary people" in rules, "yer ya da nesne")
ok(rules in CR.read_prompt("t", ""), "eski kapakları yenileme aynı kuralı kullanır")
ok("two\nmen" in TP.judge_prompt(2, "t", "h"), "konuyla ilgisi olan sıradan insanlar ilgi çekici sayılmaz")
# --- insanlar: çizilir, yüzleri tanınmaz
p = A.scene_prompt("1977", "v")
ok("People in the reference may be shown" in p and "unrecognizable" in p and len(p) < 2000, "insanlar çizilebilir")
ok("add nobody" in p and "recognizable face" in A.check_prompt(1, True, "", "t"), "denetim yüzü ve eklenen kişiyi eler")
ok("SAME person" in A.check_prompt(1, True, "Paganini", "t"), "tarihî portrenin denetimi aynı")
# --- "ilgi çekici" kararı seçiciden kapağa ulaşır
plan = load_plan()
photo = config.SCENES_DIR / "a1s1_shot1.jpg"
Image.effect_noise((1600, 1000), 90).convert("RGB").save(photo, quality=95)
seen = []


class Model:
    def __init__(self, striking):
        self.striking = striking

    def generate_json(self, prompt, schema, validate=None, **k):
        seen.append(prompt)
        out = schema(choice=1, reason="Halle", **({} if self.striking is None else {"striking": self.striking}))
        validate(out)
        return out


for given, want in ((True, True), (False, False), (None, False)):
    origins = {photo.name: {"kind": "archive", "title": "Maschinenhalle", "source": "Wikimedia Commons"}}
    media = types.SimpleNamespace(plan=plan, origins=origins, scenes_dir=config.SCENES_DIR, thumb_rejected=set())
    real = TP.pick
    TP.pick = lambda *a, **k: real(*a, **{**k, "llm": Model(given)})
    try:
        MediaGenerator._archive_thumb(media, config.SCENES_DIR / "thumb_bg.jpg")
    finally:
        TP.pick = real
    ok(
        origins["thumb_bg.jpg"]["striking"] is want and A.subject_from_plan(plan, origins).striking is want,
        f"seçici {given} derse kapakta {want}",
    )
ok(len(seen) == 3 and "STRIKING" in seen[0] and "When in doubt: false" in seen[0], "seçim başına tek istek")
origins["thumb_bg.jpg"].pop("striking")
ok(A.subject_from_plan(plan, origins).striking is False, "eski kayıt: ilgi çekici sayılmaz")
done()
