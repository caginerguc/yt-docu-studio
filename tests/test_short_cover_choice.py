"""Short kapağı: gerçek görsel yalnızca ilgi çekiciyse yapay zekâyla yeniden çizilir (PR #63)."""

import types

from common import TMP as tmp, config, done, load_plan, ok
from PIL import Image

from src import ai_cover as A, thumb_pick as TP
from src.media_generator import MediaGenerator

OWN, SCENE, FACE = ("3", "text"), ("2", "scene"), ("2", "person")


def subject(**k):
    return A.Subject(title="t", plan_prompt="Flooded hall", short_prompt="Valve", ref=Image.new("RGB", (900, 600)), **k)


face = dict(ref_is_person=True, person="X")
# --- sıra
ok(A.methods(subject(), "v") == [OWN, OWN], "sıradan gerçek görsel Short kapağına girmez, nesne iki kez denenir")
ok(A.methods(subject(striking=True), "v") == [SCENE, OWN], "ilgi çekici görsel yeniden çizilir, olmazsa nesne")
ok(A.methods(subject(striking=True, short_own_event=True), "v") == [OWN, SCENE], "başka olay: önce kendi nesnesi")
ok(A.methods(subject(striking=True, person_state="dead", **face), "v") == [FACE, OWN], "ilgi çekici tarihî portre")
ok(A.methods(subject(person_state="dead", **face), "v") == [OWN, OWN], "sıradan portre kullanılmaz")
for state in ("living", "unknown"):
    ok(A.methods(subject(striking=True, person_state=state, **face), "v") == [OWN, OWN], f"yüz çizilmez: {state}")
ok(A.methods(subject(), "h") == [SCENE, OWN], "uzun video: sıra değişmedi")
ok(A.methods(A.Subject(title="t", plan_prompt="Hall"), "v") == [OWN, OWN], "gerçek görsel yoksa nesne")
config.COVER_OWN_FIRST = ["h", "v"]
ok(A.methods(subject(), "h") == [OWN, OWN], "aynı kural ayarla uzun videoya da açılabilir")
config.COVER_OWN_FIRST = ["v"]


# --- üretim: çizilen görseller ve denetim sayısı
def run(s, verdicts):
    gens, it = [], iter(verdicts)
    old = A.generate, A.check

    def gen(prompt, ref, size):
        gens.append(("v" if size == A.V_SIZE else "h", ref is not None))
        return Image.new("RGB", size), "test"

    def check(images, *a, **k):
        return [
            A.ImageVerdict(n=i + 1, unsafe=False, has_text=False, broken=not good, mismatch=False, reason="-")
            for i, good in enumerate(next(it))
        ]

    A.generate, A.check = gen, check
    try:
        return A.make(s, ("h", "v"), out_dir=tmp / "sc"), gens
    finally:
        A.generate, A.check = old


r, g = run(subject(), [[True], [True]])
ok(r.method == {"h": "2", "v": "3"} and ("v", True) not in g and len(g) == 2, "Short'a gerçek görsel verilmez")
r, g = run(subject(), [[False], [False, False], [True]])
ok(r.method == {"v": "3"} and len(g) == 4, "ikinci deneme de nesneyle; üretim sınırı 4")
r, g = run(subject(striking=True), [[True, True]])
ok(r.method == {"h": "2", "v": "2"} and len(g) == 2, "ilgi çekiciyse ikisi tek denetimde")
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
