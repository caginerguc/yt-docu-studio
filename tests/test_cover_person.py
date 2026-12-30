"""Kişi hikâyesinde kapak: merkezdeki kişi ve olayın nesnesi birlikte (27.12.2026, kanal sahibinin Iva Toguri kapağı)."""

import types

from common import config, done, load_plan, ok
from PIL import Image

from src import ai_cover as A, cover_refresh as CR, short_renderer as R, thumbnail as T

OWN, FACE = ("3", "text"), ("2", "person")
crowd = Image.effect_noise((1600, 2000), 60).convert("RGB")


def subject(**k):
    base = dict(title="t", plan_prompt="A chrome radio microphone on a table. Night.", short_prompt="A leather suitcase in a hall",
                person="Iva Toguri", objects={"h": "chrome radio microphone", "v": "leather suitcase"})
    return A.Subject(**{**base, "ref": crowd, "ref_is_person": True, "person_state": "dead", **k})


# --- 1. Sıra: fotoğraf "sıradan" bulunsa da kişi önce gelir; yaşayan ya da bilinmeyen kişinin yüzü yine çizilmez
for o in "hv":
    ok(A.methods(subject(), o) == [FACE, OWN], f"{o}: önce kişi ve nesne, olmazsa yalnızca nesne")
    for state in ("living", "unknown"):
        ok(A.methods(subject(person_state=state), o) == [OWN, OWN], f"{o}: yüz çizilmez: {state}")
ok(A.methods(subject(short_own_event=True), "v")[0] == OWN, "Short başka olayı anlatıyorsa önce kendi nesnesi")
config.COVER_PERSON_FIRST = False
ok(A.methods(subject(), "h") == [OWN, OWN], "ayarla eski sıraya dönülür")
config.COVER_PERSON_FIRST = True

# --- 2. İstem: tasarım notları genel çizgidir; gerçek olay ya da başka insan eklenmez
for o in "hv":
    p = A.prompt_for(subject(year="1949"), "person", o)
    ok(all(x in p for x in ("Iva Toguri", "around 1949", "face, facial", "face fully visible", "whatever is natural", "alone", A.PERSON_LIGHT)),
       f"{o}: yüz fotoğraftan ve açıkta, nesne doğal yerinde")
    ok(("microphone" in p) == (o == "h") and ("leather suitcase" in p) == (o == "v"), f"{o}: kendi nesnesi")
    ok("story's own object" not in A.prompt_for(subject(objects={o: ""}), "person", o), f"{o}: nesne yoksa kişi tek başına")
    ok(all(len(x := A.person_prompt("Iva Ikuko Toguri", "1949", "x" * A.DETAIL_MAX, o, again)) <= 2000 and x.endswith(A.TAIL)
           for again in ("", A.SECOND_VIEW, A.CLEAR_VIEW[o])), f"{o}: en uzun istem kesilmez")
q = A.check_prompt(1, True, "Iva Toguri", "t", ["A chrome radio microphone"], ["h"])
ok("SAME person" in q and "historic event" in q and "light, colors and the room may differ" in q and "chrome radio microphone" in q, "denetim kişiye ve nesneye bakar")

# Senaryo kişinin olaydaki gerçek yerini yazdıysa orada durur (30.12.2026: Heinrich, Canossa'nın kapısında)
GATE = "in deep snow before a closed castle gate"
for o in "hv":
    p = A.prompt_for(subject(place=GATE), "person", o)
    ok(f"alone {GATE}, no weapon" in p and "ordinary room" not in p and "story's own object" not in p and "face, facial" in p, f"{o}: kişi olayın yerinde, elinde nesne yok")
    ok(all(len(x := A.person_prompt("Iva Ikuko Toguri", "1949", "", o, again, "x" * A.PLACE_MAX)) <= 2000 and x.endswith(A.TAIL)
           for again in ("", A.SECOND_VIEW, A.CLEAR_VIEW[o])), f"{o}: yerle de istem kesilmez")
q = A.check_prompt(1, True, "König Heinrich", "t", [], ["h"], place=GATE)
ok(f"alone {GATE}. This place belongs to the story and is no mismatch" in q and "SAME person" in q and "belongs to the story" not in A.check_prompt(1, True, "x", "t", [], ["h"]), "denetim yeri kusur saymaz")

# --- 3. Üretim: düzeni kusurlu kişi çizimi bir kez daha kişiyle denenir; yüz tutmazsa nesneye geçilir
G, D, C, B = "iyi", "sönük", "yazının altında", "bozuk"


def run(verdicts, s=None):
    kinds, it = [], iter(verdicts)
    old = A.generate, A.check

    def gen(prompt, ref, size):
        kinds.append("kişi" if ref is not None else "nesne")
        return Image.new("RGB", size, (len(kinds) * 40, 0, 0)), "test"

    def check(images, *a, **k):
        return [A.ImageVerdict(n=i + 1, unsafe=False, has_text=False, broken=False, mismatch=x == B, dull=x == D, covered=x == C,
                               reason="-") for i, x in enumerate(next(it))]

    A.generate, A.check = gen, check
    try:
        return A.make(s or subject(), ("h",), out_dir=config.OUTPUT_DIR / "kisi"), kinds
    finally:
        A.generate, A.check = old


r, kinds = run([[G]])
ok(kinds == ["kişi"] and r.method["h"] == "2" and T.shows_person(Image.open(r.h)), "ilk çizim tutarsa tek çizim, dosyada not")
r, kinds = run([[C], [G]])
ok(kinds == ["kişi", "kişi"] and T.shows_person(Image.open(r.h)), "yazı kapatıyorsa yine kişiyle")
r, kinds = run([[D], [B]])
ok(kinds == ["kişi", "kişi"] and r.method["h"] == "2" and T.shows_person(Image.open(r.h)), "ikincisi tutmazsa yedekteki kişi")
r, kinds = run([[B], [G]])
ok(kinds == ["kişi", "nesne"] and r.method["h"] == "3" and not T.shows_person(Image.open(r.h)), "yüz benzemezse yalnızca nesne")

r, kinds = run([[B], [G]], subject(place=GATE))
ok(kinds == ["kişi", "nesne"] and r.h, "yerli kişi tutmazsa yine olayın sahnesi")

# --- 4. Kalabalık fotoğrafta doğru kişi
asked = []


class Lite:
    def __init__(self, **got):
        self.got = got

    def generate_json(self, prompt, schema, validate=None, **k):
        asked.append((prompt, k))
        out = schema(**self.got)
        validate(out)
        return out


REC = 'File:Correspondents interview "Tokyo Rose." Iva Toguri, American-born Japanese. - NARA - 520994.tif'
SCENES = ["A chrome radio microphone in a Tokyo studio", "A stamped document on a desk"]
THINGS = ["chrome radio microphone", ""]
crop, things = A.focus_person(crowd, "Iva Toguri", REC, SCENES, Lite(people=9, sure=True, box=[400, 300, 700, 600], objects=THINGS))
ok(things == THINGS and SCENES[1] in asked[0][0], "aynı istekte kişiyle görünecek nesne; yazılı belge nesne sayılmaz")
ok(crop is not None and 600 <= crop.width <= 720 and 700 <= crop.height <= 800, f"yalnızca o kişi kesilir: {crop.size}")
ok(REC in asked[0][0] and asked[0][1]["main"] == config.LITE_MODELS and asked[0][1]["images"], "Flash-Lite'a kaydın adıyla sorulur")
ok(A.focus_person(crowd, "X", REC, SCENES, Lite(people=9, sure=False, objects=THINGS)) is None, "hangisi olduğu kesin değilse yüz yok")
ok(A.focus_person(crowd, "X", REC, SCENES, Lite(people=9, sure=True, box=[400, 300, 440, 340], objects=THINGS)) is None, "çok küçükse yüz yok")
ok(A.focus_person(crowd, "X", REC, SCENES, Lite(people=1, sure=True, box=[700, 0, 400, 9], objects=THINGS)) is None, "bozuk yanıt üretimi durdurmaz")

# --- 5. Plandan kapağa
plan = load_plan().model_copy(update={"central_figure": "Iva Toguri"})
photo = config.SCENES_DIR / "thumb_bg.jpg"
crowd.save(photo, quality=95)
origins = {photo.name: {"kind": "archive", "thumb": True, "title": REC, "source": "NARA", "year": "1945", "striking": False}}
made, real = [], (A.make, A.person_status)
A.make = lambda s, orients, llm=None: made.append(s) or A.CoverResult()
A.person_status = lambda name, year="", cats=None: "dead"
A.make_for_plan(plan, origins, llm=Lite(people=9, sure=True, box=[400, 300, 700, 600], objects=THINGS))
ok(A.methods(made[0], "h") == [FACE, OWN] and made[0].ref.width < 800 and made[0].objects["h"] == THINGS[0], "Iva Toguri: kişi önce, örnek yalnızca onun kesiti")
A.make_for_plan(plan, origins, llm=Lite(people=9, sure=False, objects=THINGS))
ok(A.methods(made[1], "h") == [OWN, OWN], "seçilemezse kapakta nesne")
ok(made[0].place == "", "yer yazılmadıysa eskisi gibi")
at_gate = plan.model_copy(update={"seo": plan.seo.model_copy(update={"thumbnail_place_en": GATE, "thumbnail_device": ""})})
ok(A.subject_from_plan(at_gate, origins).place == GATE, "cihaz yoksa yer ana kişinindir")
cased = plan.model_copy(update={"seo": plan.seo.model_copy(update={"thumbnail_place_en": GATE, "thumbnail_device": "CX-52"})})
ok((s := A.subject_from_plan(cased, origins)).place == "" and s.plan_prompt == GATE, "cihaz varsa yer eskisi gibi yedek sahnedir")
A.make_for_plan(plan.model_copy(update={"central_figure": "Adolf Hitler"}),
                {photo.name: {**origins[photo.name], "title": "Adolf Hitler portrait 1933.jpg"}}, llm=Lite(people=1, sure=True, box=[0, 0, 900, 900], objects=THINGS))
ok(FACE not in A.methods(made[2], "h"), "Hitler'in portresi kapağa çizilmez")
A.make, A.person_status = real

known = {"Iva Ikuko Toguri D’Aquino": "dead", "Tokyo Rose": "none", "Prozess gegen Iva Toguri": "none"}
A.person_status = lambda name, year="", cats=None: known.get(name, "unknown")
src = lambda *t: types.SimpleNamespace(sources=[types.SimpleNamespace(title=x, url="https://de.wikipedia.org/wiki/x") for x in t])
ok(A.plan_person_status(src("Tokyo Rose", "Prozess gegen Iva Toguri", "Iva Ikuko Toguri D’Aquino"), "Iva Toguri", "1949") == "dead",
   "madde adı başkaysa planın kaynağından bulunur")
ok(A.plan_person_status(src("Tokyo Rose", "Prozess gegen Iva Toguri"), "Iva Toguri", "1949") == "unknown", "kişi maddesi yoksa bilinmiyor")
A.person_status = real[1]

# --- 6. Yüz yanmaz: kişili kapakta canlı işleme yumuşak
face = Image.new("RGB", (1024, 576), (40, 28, 18))
face.paste((205, 160, 125), (600, 60, 800, 330))
out = config.OUTPUT_DIR / "yuz.jpg"
light = {}
for note in (b"", T.PERSON_NOTE):
    face.save(out, "JPEG", quality=95, comment=note)
    done_ = T.build_thumbnail(out, "FALSCHES GESTÄNDNIS", 0, "AKTE 019", config.OUTPUT_DIR / "kapak.jpg", year="1949", ai=True)
    light[note] = Image.open(done_).convert("L").getpixel((870, 200))
ok(light[T.PERSON_NOTE] < light[b""] - 8, f"yüz {light[b'']} yerine {light[T.PERSON_NOTE]}")
fake = types.SimpleNamespace(work=config.OUTPUT_DIR)
A.V_PATH.parent.mkdir(parents=True, exist_ok=True)
noise = Image.blend(Image.effect_noise((576, 1024), 40).convert("RGB"), Image.new("RGB", (576, 1024), (205, 160, 125)), 0.8)
means = []
for note in (b"", T.PERSON_NOTE):
    noise.save(A.V_PATH, "JPEG", quality=95, comment=note)
    means.append(sum(Image.open(R.ShortRenderer._ai_canvas(fake)).convert("RGB").resize((1, 1)).getpixel((0, 0))))
ok(means[0] != means[1], "Short kapağında da")
A.V_PATH.unlink()

ok("PTdRGRxyYyw" in CR.KEEP, "kanal sahibinin seçtiği kapak korunur")
done()
