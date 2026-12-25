"""Kapak: önce olayın kendi yeri ya da nesnesi; gerçek görsel yalnızca ilgi çekiciyse yeniden çizilir (PR #63).
Konunun yazıdan uzak durması ve gerçeğine uyan cihazlar (PR #64); canlı kapak, cihaz yalnızca gerçek fotoğrafından (PR #65).
Cloudflare'ın dolu sunucusu ile biten günlük hakkı ayrılır (PR #67)."""

import io
import json
import types

from common import TMP as tmp, config, done, load_plan, ok
from PIL import Image, ImageDraw

from src import ai_cover as A, cover_refresh as CR, thumb_pick as TP, thumbnail as T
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
G, B, D, I, C = "iyi", "bozuk", "sönük", "uydurma", "yazının altında"


prompts, refs = [], []
GRAY = (90, 92, 95)


# --- üretim: çizilen görseller ve denetim sayısı
def run(s, verdicts, gray=()):
    gens, it = [], iter(verdicts)
    prompts.clear(), refs.clear()
    old = A.generate, A.check

    def gen(prompt, ref, size):
        refs.append(ref)
        gens.append(("v" if size == A.V_SIZE else "h", ref is not None, "bolder view" in prompt))
        prompts.append(prompt)
        return Image.new("RGB", size, GRAY if len(gens) in gray else (len(gens) * 40, 0, 0)), "test"

    def check(images, *a, **k):
        got = next(it)
        return got and [
            A.ImageVerdict(
                n=i + 1,
                unsafe=False,
                has_text=False,
                broken=x == B,
                mismatch=False,
                invented=x == I,
                dull=x == D,
                covered=x == C,
                reason="-",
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
# --- uydurma cihaz: kullanılmaz, ikinci deneme yakından değil uzaktan
r, g = run(subject(), [[I, G], [G]])
ok(red(r.h) == 3 and A.PLAIN_VIEW in prompts[2] and not g[2][2], "uydurma cihaz elenir, ikincisi uzaktan")
r, g = run(subject(), [[I, G], [I]])
ok(not r.h and r.v and len(g) == 3 and any("uydurma cihaz" in n for n in r.notes), "iki kez uydurmaysa kullanılmaz")
# --- konu yazının altında: bir kez daha, daha uzaktan; az kusurlu olan kullanılır
for o, v in (("h", [C, G]), ("v", [G, C])):
    r, g = run(subject(), [v, [G]])
    ok(g[2][0] == o and A.CLEAR_VIEW[o] in prompts[2] and red(getattr(r, o)) == 3, f"{o}: yazı konuyu kapatmasın")
r, g = run(subject(), [[C, G], [D]])
ok(red(r.h) == 1 and len(g) == 3, "ikincisi sönükse yazıya yakın olan ilki kalır")
r, g = run(subject(), [[D, G], [C]])
ok(red(r.h) == 3, "ilki sönükse ikincisi kullanılır")
# --- gerçekçilik
for o in "hv":
    for extra in ("", A.SECOND_VIEW, A.PLAIN_VIEW, A.CLEAR_VIEW[o]):
        long = A.text_prompt("Reactor building at dusk. " * 60, o, again=extra)
        ok(
            all(x in long for x in ("real photograph", A.REAL_THINGS, extra)) and long.endswith(A.TAIL) and len(long) <= 2000,
            f"{o}: en uzun istem de kesilmez ({len(long)})",
        )
q = A.check_prompt(2, False, "", "t", ["CX-52", "valve"], ["h", "v"])
ok("invented: true" in q and "image 1: landscape" in q and "image 2: portrait format" in q, "denetim ikisini de sorar")
ok("REAL\n  one" in A.COVER_IMAGE_RULES and "Never invent one" in A.COVER_IMAGE_RULES, "senaryo gerçek cihazı tarif eder")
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
# --- soluk çizim: denetim beğense de bir kez daha; canlı olan kullanılır
r, g = run(subject(), [[G, G], [G]], gray={1})
ok(red(r.h) == 3 and len(g) == 3 and g[2][0] == "h", "soluk çizim bir kez daha denenir")
r, g = run(subject(), [[G, G], [B]], gray={1})
ok(r.method["h"] == "3" and len(g) == 3, "ikincisi bozuksa soluk olan yine kullanılır")
ok("murky" in A.VIVID_LIGHT and "VIVID" in rules and "nearly without color" in q, "istem ve denetim canlılık ister")
# --- özel cihaz: yalnızca gerçek fotoğrafından, yoksa olayın yeri
for name, title, want in (
    ("CX-52", "Crypto-cx-52-enter-museum.jpg", True),
    ("CX-52", "Crypto CX 520 Prospekt", False),
    ("Enigma", "Enigmamaschine im Museum", True),
    ("Zuse Z3", "Z3 von Konrad Zuse, Nachbau", True),
    ("Zuse Z3", "Konrad Zuse 1975", False),
    ("", "Halle", False),
):
    ok(A.names_device(name, title) is want, f"cihaz adı: {name or '-'} / {title}: {want}")
photo = config.SCENES_DIR / "a2s1_shot1.jpg"
Image.new("RGB", (1400, 900), (10, 20, 200)).save(photo)
known = {photo.name: {"kind": "archive", "title": "Crypto-cx-52-enter-museum.jpg"}}


def with_device(origins, place="Office building in Zug at dusk", short=False):
    p = load_plan()
    seo = p.seo.model_copy(
        update={"thumbnail_prompt_en": "CX-52 cipher machine on a desk", "thumbnail_device": "CX-52"}
        | {"thumbnail_place_en": place}
    )
    more = {"cover_prompt_en": "CX-52 in a case", "cover_device": "CX-52", "cover_place_en": "Border post"}
    return A.subject_from_plan(
        p.model_copy(update={"seo": seo, "short": p.short.model_copy(update=more if short else {})}), origins
    )


s = with_device(known)
ok(A.methods(s, "h") == [("2", "device"), OWN] and s.device["v"] is s.device["h"], "fotoğraf varsa cihaz ondan çizilir")
r, g = run(s, [[G, G]])
ok(r.method == {"h": "2", "v": "2"} and refs[0].size == (1400, 900) and "exactly this device" in prompts[0], "referans odur")
r, g = run(s, [[B, G], [G]])
ok(r.method["h"] == "3" and "Zug at dusk" in prompts[2] and "CX-52" not in prompts[2], "olmazsa yer, cihaz uydurulmaz")
for origins in ({}, {photo.name: {**known[photo.name], "media": "film"}}, {photo.name: {"kind": "ai", "title": "CX-52"}}):
    s = with_device(origins)
    ok(not s.device and A.methods(s, "h") == [OWN, OWN] and "Zug" in s.plan_prompt, "gerçek fotoğraf yoksa yer")
s = with_device(known, short=True)
run(s, [[G, G]])
ok("CX-52 in a case" in prompts[1] and s.short_prompt == "Border post", "Short kendi cihaz istemiyle")
ok(A.methods(with_device({}, place=""), "h") == [], "ne fotoğraf ne yer varsa cihaz yine uydurulmaz")
ok("real device CX-52" in A.check_prompt(1, True, "", "t", device="CX-52"), "denetim cihazı fotoğrafla karşılaştırır")
ok(all(len(A.device_prompt(A.Device("CX-52", "x " * 500, None), o)) <= 2000 for o in "hv"), "cihaz istemi kesilmez")
ok("place_en" in CR.read_prompt("t", "") and "thumbnail_device" in A.device_rules("thumbnail_device", "p"), "alanlar istemde")
old = CR.find_image, A.person_status
A.person_status = lambda *a, **k: "none"
for found, want in ((True, [("2", "device"), OWN]), (False, [OWN, OWN])):
    CR.find_image = lambda art, keys, person="", device="": (
        (Image.new("RGB", (900, 600)), {"file": "cx-52.jpg"}) if device and found else (None, {"error": "yok"})
    )
    cov = CR.OldCover(headline="WER HÖRTE ZU?", prompt_en="CX-52 on a desk", device="CX-52", place_en="Villa in Pullach")
    s, info = CR.subject_for({"title": "Operation Rubikon", "wiki_main": "Operation Rubikon"}, cov)
    ok(A.methods(s, "h") == want and s.plan_prompt == "Villa in Pullach", f"eski kapak, cihaz fotoğrafı {found}")
CR.find_image, A.person_status = old
# --- canlı işleme: yalnızca yapay zekâ kapağı; yazı sol yarıda kalır
flat = Image.new("RGB", (1024, 576), (120, 110, 100))
murky = Image.linear_gradient("L").resize((1024, 576)).point(lambda v: v // 5).convert("RGB")
ImageDraw.Draw(murky).rectangle((600, 150, 960, 450), fill=(70, 50, 38))


def cover(ai, text="WARNUNG IGNORIERT?", img=flat):
    return Image.open(T.build_thumbnail(img, text, 0, "AKTE 1941", tmp / "n.jpg", year="1941", ai=ai)).convert("RGB")


def spot(img):
    return img.crop((900, 250, 1100, 350)).resize((1, 1), Image.Resampling.BOX).getpixel((0, 0))


lo, hi = (70, 50, 38), spot(cover(True, img=murky))
ok(sum(hi) > 1.6 * sum(lo) and hi[0] - hi[2] > 1.5 * (lo[0] - lo[2]), f"karanlık konu parlar ve canlanır: {hi}")
ok(T.colorfulness(flat.convert("L").convert("RGB")) == 0 < T.colorfulness(murky), "renk ölçüsü")
ok(T.vivid(Image.new("RGB", (1080, 1920), (60, 40, 30)), (0.1, 0.33, 0.9, 0.95)).size == (1080, 1920), "Short boyutu")
for text in ("WARNUNG IGNORIERT?", "LETZTE EXPLOSION", "280 °C GEFLUTET"):
    right = cover(True, text).crop((round(1280 * 0.58), 150, 1280, 720))
    ok(all(abs(hi - lo) < 90 for lo, hi in right.getextrema()), f"sağda yazı yok: {text}")
same = cover(False).tobytes()
config.COVER_VIVID = False
ok(cover(True).tobytes() == same, "ayarla arşiv işlemesine dönülür")
config.COVER_VIVID = True


# --- Cloudflare 429: günlük hak bitti ile sunucu geçici dolu ayrılır
class Reply:
    def __init__(self, status, code=0, message=""):
        buf = io.BytesIO()
        flat.save(buf, "JPEG")
        self.status_code, self.content = status, buf.getvalue()
        self.headers = {"Content-Type": "application/json" if code else "image/jpeg"}
        self.data = {"errors": [{"code": code, "message": message}]}
        self.text = json.dumps(self.data)

    def json(self):
        return self.data


FULL = (429, 4006, "you have used up your daily free allocation of 10,000 neurons")
BUSY = (429, 3040, "Capacity temporarily exceeded, please try again.")
STEPS = (400, 5006, "unknown field steps")
posts, slept = [], []
real = A.requests.post, A.time.sleep, config.CF_ACCOUNT_ID, config.CF_API_TOKEN
config.CF_ACCOUNT_ID = config.CF_API_TOKEN = "test"
A.time.sleep = slept.append


def draw(*replies, waited=0.0):
    """Sıradaki yanıtlarla tek çizim: (görsel var mı, istek sayısı, beklemeler, kota bitti mi, not)."""
    todo = [Reply(*r) for r in replies]
    posts.clear(), slept.clear()
    A._quota_out, A._busy_waited = False, waited
    A.requests.post = lambda url, files, **k: (posts.append((url, dict(files))), todo.pop(0))[1]
    img, note = A.generate("Harbor", None, A.H_SIZE)
    return img is not None, len(posts), list(slept), A._quota_out, note


got = draw(FULL)
ok(got[:4] == (False, 1, [], True) and "4006" in got[4], f"günlük hak bitti: beklenmez, kod yazılır: {got[4]}")
ok(draw((429, 3036, "Account limited"))[:4] == (False, 1, [], True), "3036 da günlük haktır")
ok(draw(BUSY, (200,))[:4] == (True, 2, [15], False), "sunucu dolu: kısa bekleyip yeniden dener")
got = draw(*[BUSY] * 6)
ok(got[:4] == (False, 6, [15, 45] * 2, False) and "3040" in got[4], "hep dolu: öbür model de denenir, kota sayılmaz")
ok(draw(BUSY, BUSY, waited=A.BUSY_TOTAL_S)[:4] == (False, 2, [], False), "toplam bekleme sınırlı")
got = draw(STEPS, (200,))
ok(got[:2] == (True, 2) and "steps" in posts[0][1] and "steps" not in posts[1][1], "adım sayısı kabul edilmezse onsuz")
A.requests.post, A.time.sleep, config.CF_ACCOUNT_ID, config.CF_API_TOKEN = real
A._quota_out, A._busy_waited = False, 0.0


# --- eski kapak: cihaz var, yer yok -> bir kez geri sorulur
class Reader:
    def __init__(self, places):
        self.places, self.errors = list(places), []

    def generate_json(self, prompt, schema, validate=None, **k):
        while True:
            o = schema(headline="WER HÖRTE ZU?", prompt_en="CX-52", device="CX-52", place_en=self.places.pop(0))
            try:
                validate(o)
                return o
            except ValueError as e:
                self.errors.append(str(e))


for places, want in ((["", "Villa in Pullach"], "Villa in Pullach"), (["", ""], ""), (["Villa"], "Villa")):
    r = Reader(places)
    ok(CR.read_cover(flat, "Operation Rubikon", "", llm=r).place_en == want and len(r.errors) == len(places) - 1,
       f"yer tarifi: {places}")
done()
