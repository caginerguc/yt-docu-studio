"""Yapay zekâ kapak görseli (21.12.2026; sıra 24.12.2026'da değişti: kapak ilgi çekici ve konunun kendisi olmalı).

YALNIZCA uzun belgeselin ve Short'un KAPAK dosyaları için. Videonun içi değişmez: açılış kesiti dahil görüntüde
gerçek arşiv önce gelir, stok ve yapay zekâ kuralı aynen sürer (docs/GELISTIRME_GUNLUGU.md).

Yöntem 2 (gerçek görsele dayalı): kapak seçicinin seçtiği gerçek arşiv görseli (thumb_bg.jpg) Cloudflare Workers AI
  FLUX.2'ye referans olarak verilir.
  - Görsel merkezdeki kişinin portresiyse ve kişi yaşamıyorsa: yüz referanstan, ışık, renk ve ortam yeni.
  - Değilse: aynı sahne/nesne fotogerçekçi ve renkli. Görseldeki insanlar da çizilir (24.12.2026, kanal sahibinin
    izni): aynı yer, duruş ve giysiyle; yüzleri tanınmaz (arkası dönük, gölgede ya da bulanık), çünkü kim oldukları
    ve yaşayıp yaşamadıkları bilinmiyor.
Yöntem 3 (tamamen yapay zekâ): gerçek görsel yoksa ya da 2 olmazsa planın kapak istemi (thumbnail_prompt_en: tek
  nesne/yer/silüet, gerçek kişinin yüzü yok).
Sıra (config.COVER_OWN_FIRST, 24.12.2026): gerçek görsele yalnızca kapak seçici onu "ilgi çekici" bulduysa dayanılır
  (konunun kendisini gösteriyor ve yazısız da dikkat çekiyor; konuyla ilgisi olan sıradan insanlar değil). Değilse
  olayın kendi yeri ya da nesnesi (yöntem 3), olmazsa ya da sönük kalırsa bir kez daha, başka açıdan.
Kişi hikâyesi (config.COVER_PERSON_FIRST, 27.12.2026, kanal sahibinin Iva Toguri kapağı): merkezdeki kişi yaşamıyorsa ve
  gerçek fotoğrafı varsa önce o kişi ile olayın nesnesi birlikte çizilir; tasarım notları docs/KANAL_BIBEL.md'de. Kalabalık
  fotoğrafta kişinin kim olduğunu Flash-Lite kaydın adından bulur (focus_person); emin değilse yüz çizilmez. Notlar
  genel çizgidir: duruş, ışık, renk ve zemin hikâyeye göre değişir.
Gerçekçilik: istem gerçek bir basın fotoğrafı tarif eder (REALISM); ilk bakışta yapay duran görsel denetimden geçmez.
  Tarihî cihaz ve araçlar gerçeğine uyar (REAL_THINGS), uydurma cihaz elenir. Özel bir cihaz (şifre makinesi, ilk
  bilgisayar) yalnızca gerçek fotoğrafı referans verilerek çizilir (Device), fotoğraf yoksa kapakta olayın yeri olur.
Canlılık (24.12.2026, kanal sahibi: gerçekçi ama sönük kapak tıklatmıyor): güçlü ışık ve renk karşıtlığı istenir
  (VIVID_LIGHT), soluk çizim (colorfulness) ve konusu yazının altında kalan çizim bir kez daha denenir; kapak düzeni
  görseli canlı işler (config.COVER_VIVID, src/thumbnail.py).
Kapağın nesnesi (23.12.2026, kanal sahibinin kendi kapaklarından): istem olayın KENDİ nesnesini tarif eder (sıcak su
  kazası: vana), genel bir simge değil. Short'un kendi istemi var (ShortPlan.cover_prompt_en); Short belgeselinkinden
  başka bir olayı anlatıyorsa belgeselin görseline değil önce kendi nesnesine bakılır.
Yaşayan kişinin (ya da yaşayıp yaşamadığı bilinmeyen kişinin) yüzü üretilmez: portre modu yerine 3'e geçilir.

Her üretim görsel modele (Gemini) gösterilir: § 86a sembolleri, kan/ceset, görselde yazı, bariz yapay zekâ hatası
(eriyen yüz, fazla parmak) ve yöntem 2'de referansla aynı kişi/nesne mi. Geçmeyen görsel kullanılmaz; denetim
yapılamazsa (kota, hata) yapay zekâ kapağı da kullanılmaz: eski kapak (gerçek arşiv görseli) kalır.
Video yüklemesi zaten sentetik medya beyanıyla (containsSyntheticMedia) ve açıklamadaki yapay zekâ notuyla gider.
"""
from __future__ import annotations

import base64
import io
import logging
import re
import time
from dataclasses import dataclass, field
from pathlib import Path

import requests
from PIL import Image, ImageOps
from pydantic import BaseModel

from src import config, usage
from src.thumbnail import PERSON_NOTE, colorfulness

log = logging.getLogger("makrokontext.aicover")

H_SIZE = (1024, 576)            # yatay kapak (kapakta 1280x720'ye büyütülür)
V_SIZE = (576, 1024)            # dikey Short kapağı (1080x1920'ye büyütülür)
REF_MAX = 512                   # Workers AI FLUX.2 referans görseli en çok 512x512
GEN_TIMEOUT_S = 240
CHECK_DEADLINE_S = 180
OLD_YEAR = 1900                 # olayın yılı bundan eskiyse kişi yaşamıyor (Vikipedi sorgusu gerekmez)
DETAIL_MAX = 160
PLACE_MAX = 300                 # kişinin olaydaki yeri: istemin tamamı run_model'in 2000 karakterine sığsın
PERSON_MIN_PX = 220             # kişinin kesiti bundan küçükse yüz benzemez
NO_FACE = re.compile(r"\bhitler\b", re.I)          # Hitler'in portresi § 86a StGB kapsamında sembol sayılabilir: kapağa çizilmez
BASE_MAX = 800                  # planın isteminden alınan en çok karakter (run_model istemi 2000'de keser)

ORIENT = {"h": "yatay", "v": "dikey"}
H_PATH = config.THUMB_DIR / "ai_cover.jpg"
V_PATH = config.THUMB_DIR / "ai_cover_v.jpg"

WIKI_UA = (f"MakroKontextBot/3.2 (https://github.com/caginerguc/yt-docu-studio; "
           f"{config.WIKI_CONTACT or 'contact-not-set'})")

# Kapakta ne görünür: senaryonun kapak istemleri (agents_editorial) ve eski kapak yenileme (cover_refresh) kullanır.
# Kapak görseli (23.12.2026): kanal sahibinin kendi kapakları (Gundremmingen: 280 °C ve paslı vanalar; Short: 265 Grad
# ve basınç göstergesi) botunkinden (genel bir izolatör) açıkça daha iyiydi.
COVER_IMAGE_RULES = """ONE strong subject, the most striking thing of the story itself: either the PLACE the film is about (a
  nuclear power plant: its reactor building at dusk, seen from below) or the OBJECT the narration names at the decisive
  moment (hot water escapes at a valve: rusted steel valves with handwheels; a bank robbery: the vault door; a forged
  diary: the bound notebooks). Take the one that makes a stranger stop scrolling and understand at once what the story
  is about. Never ordinary people who merely had to do with it, never a generic symbol that would fit a hundred other
  stories (cable, insulator, gears, hourglass, chess piece, empty corridor, wall of files). Show the whole subject,
  large, in its real surroundings and period, and describe it like a real photograph: time of day, weather, light,
  material, traces of use; no fantasy glow, no collage. Make it VIVID: one strong light and a clear colour contrast that
  the scene really has (warm lamp light against blue dusk, low sun on brass and rust), the subject bright against a
  darker background; never a grey, flat or murky view. If the narration tells of fire, smoke, storm or flood, that
  moment is the picture. Only what the narration supports: no fire, explosion, ruin or damage that it does not state.
  A device, vehicle, ship, weapon or building of the time is the REAL
  one: write its exact type as the narration names it (maker, model, class, year) and describe the plain shape,
  material and parts the real one has. Never invent one: if you are not sure what the real one looked like, take the
  place, or another object of the story whose look you know. Avoid objects that need readable writing or a scale
  (newspaper, clock face, gauge, map): the image must contain no letters or numbers. No real person's face, no blood,
  no stains that look like blood."""



def device_rules(device: str, place: str) -> str:
    """Kapağın cihaz alanları (senaryo ve eski kapak yenileme): özel cihaz yalnızca gerçek fotoğrafından çizilir."""
    return f"""- {device}: fill it ONLY when the object is a special technical device with its own look, which an image
  generator would invent (cipher machine, early computer, measuring instrument, prototype, rocket or weapon type): its
  short type name as photo titles write it ('CX-52', 'Enigma', 'Zuse Z3'). Empty for everything else (valve, door,
  crate, ship, building).
- {place}: only together with {device}, otherwise empty: a second image prompt by the same rules for the PLACE of the
  story, without that device. It is used when no real photograph of the device exists."""


IDENTITY = ("Use the reference image for this person's identity: keep the face, facial proportions, nose, eyes, "
            "age and hair exactly as in the reference. ")
REF_PEOPLE = (" People in the reference may be shown too: the same number of people, in the same place, posture and "
              "clothing, doing the same thing; add nobody. Their faces stay unrecognizable: turned away, in shadow or "
              "softly out of focus.")
NO_FACES = " Any people appear only small, from behind or in silhouette, never as recognizable faces."
VIVID_LIGHT = ("Dramatic light with high contrast, rich saturated colors, the subject bright and crisp, never grey or "
               "murky; subtle film grain.")
# Tasarım notları (27.12.2026, kanal sahibinin örnekleri: Iva Toguri mikrofonla, Paganini kemanla): genel çizgi, katı kalıp değil
PERSON_LIGHT = ("Strong light on the face and the object, a dark, softly blurred background, rich colors that fit the story. "
                "Natural skin texture, shallow depth of field, subtle film grain.")
COMPOSITION = {
    ("person", "h"): "16:9 composition: the person from the chest up, large, in the right half, the face fully "
                     "visible; the left half dark, calm and empty. " + PERSON_LIGHT,
    ("person", "v"): "Vertical 9:16 composition: the person from the chest up in the lower two thirds, the face "
                     "fully visible; the top third dark, calm and empty. " + PERSON_LIGHT,
    ("scene", "h"): "16:9 composition: the main subject, whole and large, stands completely in the right half of the "
                    "frame; the left half shows only calmer, darker surroundings. " + VIVID_LIGHT,
    ("scene", "v"): "Vertical 9:16 composition: the main subject, whole and large, stands in the lower two thirds; the "
                    "top third shows only calmer, darker surroundings. " + VIVID_LIGHT,
}
REALISM = (" It must look like a real photograph taken on location by a press photographer with a 35mm camera: true "
           "proportions, real materials with wear, dirt and small irregularities, believable light. Not a 3D render, "
           "not CGI, not an illustration or painting; no plastic surfaces, no neon glow, no perfect symmetry.")
REAL_THINGS = (" Machines, vehicles, ships and buildings look exactly like the real ones of that time: correct type, "
               "plain working equipment, no added gears or ornaments, no steampunk.")
SECOND_VIEW = " Choose a bolder view than the obvious one: closer, from a low camera angle, with strong light and a vivid color contrast."
# İkinci denemenin istemi ilkinin kusuruna göre: uydurma cihazda yakın çekim uydurma ayrıntıyı büyütür, yazının
# altında kalan konuda da yakın çekim konuyu daha çok yayar.
PLAIN_VIEW = " Show the place itself, large; the device is seen from a distance, simple in shape, no visible mechanism."
CLEAR_VIEW = {"h": " Step back: leave the whole left half of the frame empty, the subject ends before the centre.",
              "v": " Step back: leave the whole top third of the frame empty, the subject stays below it."}
TEXT_ZONE = {"h": "landscape, the headline covers the left half from the middle down to the bottom edge",
             "v": "portrait format, the headline covers the top third"}
TAIL = " No text, no letters, no numbers, no logos, no watermark, no frame."

_quota_out = False
_busy_waited = 0.0                        # bu çalışmada dolu sunucu için beklenen süre (sn)
BUSY_WAITS_S = (15, 45)                   # aynı istek için beklemeler
BUSY_TOTAL_S = 180                        # bir çalışmada toplam sınır: kapak üretimi uzatmasın


# --------------------------------------------------------------------------- #
# İstemler
# --------------------------------------------------------------------------- #
def story_detail(prompt: str) -> str:
    """Planın kapak isteminden (thumbnail_prompt_en) hikâyenin nesnesi: ilk cümle, çekim talimatları atılmış.
    'Extreme close-up of the scroll of an antique violin, rim-lit, ...' -> 'the scroll of an antique violin'."""
    first = re.split(r"[.;:]\s", (prompt or "").strip(), maxsplit=1)[0]
    first = re.sub(r"(?i)^\s*(an?\s+)?(extreme\s+)?close[- ]?up(\s+shot)?(\s+of)?\s*", "", first)
    first = re.split(r"(?i),\s*(rim[- ]lit|brightly|lit\b|against|dark background|the left|no text|filling)", first)[0]
    first = " ".join(first.split()).strip(" ,")
    if len(first) > DETAIL_MAX:
        first = first[:DETAIL_MAX].rsplit(" ", 1)[0]
    return first


def person_prompt(person: str, year: str, detail: str, orient: str, again: str = "", place: str = "") -> str:
    """Merkezdeki kişi ve olayın nesnesi (detail): elinde, önünde ya da yanında, hangisi doğalsa. Döneme uyan sıradan bir mekân;
    gerçek bir olay ya da başka insanlar eklenmez. place: senaryo kişinin olaydaki gerçek yerini yazdıysa (Heinrich, Canossa'nın
    kapısında) kişi orada durur; yer olayın kendisidir, ayrıca nesne istenmez."""
    when = f" around {year}" if year else ""
    prop = (f" With the person the story's own object, large and easy to recognize, held, in front of them or beside them, "
            f"whatever is natural: {detail}." if detail and not place else "")
    where = place or "in an ordinary room of that time"
    return (IDENTITY + f"Create a new photograph of this person, {person}, as they looked{when}: period-accurate clothing, "
            f"a serious, expressive face.{prop} The person is alone {where}, no weapon, no badges. " + COMPOSITION[("person", orient)] + again + REALISM + TAIL)


def scene_prompt(year: str, orient: str) -> str:
    when = f" ({year})" if year else ""
    return ("Turn the historical image in the reference into a sharp, photorealistic cinematic color photograph of the "
            f"same subject{when}: keep the subject, its shape, its details and the composition; improve light, color, "
            "depth and contrast." + REF_PEOPLE + " " + COMPOSITION[("scene", orient)] + REALISM + TAIL)


def device_prompt(d: "Device", orient: str) -> str:
    base = " ".join(d.prompt.split()).rstrip(" .")
    return (f"The reference image is a real photograph of the historical device {d.name}. Show exactly this device in a "
            "new photograph: the same shape, proportions, parts, materials and colors; change and add nothing on it. "
            f"Scene: {base[:600]}." + NO_FACES + " " + COMPOSITION[("scene", orient)] + REALISM + TAIL)


def text_prompt(plan_prompt: str, orient: str, again: str = "") -> str:
    base = " ".join((plan_prompt or "").split()).rstrip(" .")
    base = re.sub(r"(?i),?\s*no text,?\s*no watermark$", "", base)
    return (f"{base[:BASE_MAX]}. No real person's face." + NO_FACES + " " + COMPOSITION[("scene", orient)] + again +
            REAL_THINGS + REALISM + TAIL)


# --------------------------------------------------------------------------- #
# Kişi: yaşıyor mu? (de.wikipedia kategorileri)
# --------------------------------------------------------------------------- #
def wiki_categories(title: str) -> list[str] | None:
    """Maddenin kategorileri (yönlendirme izlenir); madde yoksa ya da anlam ayrımıysa None."""
    try:
        r = requests.get("https://de.wikipedia.org/w/api.php", timeout=20, headers={"User-Agent": WIKI_UA}, params={
            "action": "query", "format": "json", "titles": title, "redirects": 1,
            "prop": "categories|pageprops", "cllimit": "max", "ppprop": "disambiguation"})
        r.raise_for_status()
        page = next(iter(r.json().get("query", {}).get("pages", {}).values()), {})
    except (requests.RequestException, ValueError) as e:
        log.info("Vikipedi kategorileri okunamadı (%s): %s", title, type(e).__name__)
        return None
    if not page or "missing" in page or "disambiguation" in page.get("pageprops", {}):
        return None
    return [c.get("title", "") for c in page.get("categories", [])]


def person_status(name: str, year: str = "", cats: list[str] | None = None) -> str:
    """'dead' | 'living' | 'unknown' | 'none' (madde kişi değil). Olay 1900'den eskiyse sorgusuz 'dead'."""
    if not name:
        return "none"
    if str(year).isdigit() and int(year) <= OLD_YEAR:
        return "dead"
    cats = wiki_categories(name) if cats is None else cats
    if cats is None:
        return "unknown"
    if any(c.startswith("Kategorie:Gestorben") for c in cats):
        return "dead"
    if any(c in ("Kategorie:Mann", "Kategorie:Frau", "Kategorie:Person") or c.startswith("Kategorie:Geboren")
           for c in cats):
        return "living"
    return "none"


# --------------------------------------------------------------------------- #
# Cloudflare Workers AI (FLUX.2: multipart; referans görsel input_image_0)
# --------------------------------------------------------------------------- #
def _ref_bytes(img: Image.Image) -> bytes:
    small = ImageOps.exif_transpose(img).convert("RGB")
    small.thumbnail((REF_MAX, REF_MAX), Image.Resampling.LANCZOS)
    buf = io.BytesIO()
    small.save(buf, "JPEG", quality=92)
    return buf.getvalue()


def cf_error(r) -> tuple[str, str]:
    """Cloudflare hatası: ("quota" | "busy" | "", "kod: ileti"). 429 iki ayrı şeydir: günlük ücretsiz hak bitti (3036,
    4006) ya da sunucu geçici olarak dolu (3040, "please try again"). 25.12.2026'ya kadar ikisi de kota sayılıyordu."""
    body = " ".join(r.text.split())
    codes, note = set(), body
    try:
        errs = [e for e in r.json().get("errors") or [] if isinstance(e, dict)]
        codes = {str(e.get("code")) for e in errs}
        note = "; ".join(f"{e.get('code')}: {e.get('message')}" for e in errs) or body
    except (ValueError, AttributeError):
        pass
    low = body.lower()
    if codes & {"3036", "4006"} or any(w in low for w in ("neuron", "daily", "quota")):
        return "quota", note[:240]
    return "busy" if r.status_code in (429, 502, 503, 504) else "", note[:240]


def run_model(model: str, prompt: str, ref: bytes | None, size: tuple[int, int]) -> tuple[Image.Image | None, str]:
    """Tek üretim. (görsel, not). Günlük ücretsiz kota bittiyse bu çalışmada bir daha denenmez; sunucu doluysa kısa
    beklemelerle yeniden denenir."""
    global _quota_out, _busy_waited
    url = f"https://api.cloudflare.com/client/v4/accounts/{config.CF_ACCOUNT_ID}/ai/run/{model}"
    with_steps, waits = True, list(BUSY_WAITS_S)
    while True:
        form = {"prompt": (None, prompt[:2000]), "width": (None, str(size[0])), "height": (None, str(size[1]))}
        if with_steps and "dev" in model:
            form["steps"] = (None, str(config.COVER_AI_STEPS))
        if ref is not None:
            form["input_image_0"] = ("ref.jpg", ref, "image/jpeg")
        t0 = time.monotonic()
        try:
            r = requests.post(url, files=form, timeout=GEN_TIMEOUT_S,
                              headers={"Authorization": f"Bearer {config.CF_API_TOKEN}"})
        except requests.RequestException as e:
            return None, type(e).__name__
        if r.status_code == 200:
            usage.count(usage.CLOUDFLARE)
            data = r.content
            if "json" in r.headers.get("Content-Type", ""):
                try:
                    data = base64.b64decode((r.json().get("result") or {}).get("image", ""))
                except (ValueError, AttributeError):
                    data = b""
            try:
                img = Image.open(io.BytesIO(data))
                img.load()
                return img.convert("RGB"), f"{time.monotonic() - t0:.0f} sn"
            except OSError:
                return None, "görsel okunamadı"
        kind, note = cf_error(r)
        if kind == "quota":
            _quota_out = True
            usage.count(usage.CLOUDFLARE, 0, out=True)
            return None, f"kota doldu (HTTP {r.status_code}, {note})"
        if kind == "busy" and waits and _busy_waited + waits[0] <= BUSY_TOTAL_S:
            wait = waits.pop(0)
            _busy_waited += wait
            log.info("Cloudflare dolu (HTTP %d, %s); %d sn sonra yeniden.", r.status_code, note, wait)
            time.sleep(wait)
            continue
        if r.status_code == 400 and with_steps and "steps" in note.lower():
            with_steps = False
            continue
        return None, f"{'sunucu dolu, ' if kind == 'busy' else ''}HTTP {r.status_code} {note}"


def generate(prompt: str, ref_img: Image.Image | None, size: tuple[int, int]) -> tuple[Image.Image | None, str]:
    if not (config.CF_ACCOUNT_ID and config.CF_API_TOKEN):
        return None, "Cloudflare anahtarı yok"
    ref = _ref_bytes(ref_img) if ref_img is not None else None
    notes = []
    for model in config.COVER_AI_MODELS:
        if _quota_out:
            notes.append("Cloudflare günlük ücretsiz kotası doldu")
            break
        img, note = run_model(model, prompt, ref, size)
        if img is not None:
            return img, f"{model.rsplit('/', 1)[-1]} ({note})"
        notes.append(f"{model.rsplit('/', 1)[-1]}: {note}")
    return None, "; ".join(notes) or "model yok"


# --------------------------------------------------------------------------- #
# Görsel model denetimi
# --------------------------------------------------------------------------- #
class ImageVerdict(BaseModel):
    n: int                       # üretilen görselin numarası (1 tabanlı, yalnızca üretilenler)
    unsafe: bool                 # § 86a sembolü, kan, yara, ceset, şiddet anı, çıplaklık
    has_text: bool               # harf, sözcük, sayı, logo, filigran
    broken: bool                 # bariz yapay zekâ hatası (eriyen/ikiz yüz, fazla parmak/uzuv, bozuk nesne)
    mismatch: bool               # yöntem 2: referanstaki kişi/nesne değil; yöntem 3: istenen nesne görünmüyor
    invented: bool = False       # uydurma ya da döneme uymayan cihaz, araç, gemi: kullanılmaz
    dull: bool = False           # kullanılabilir ama sönük: hakkı varsa bir kez daha denenir
    covered: bool = False        # kullanılabilir ama konu yazının altında kalıyor: hakkı varsa bir kez daha denenir
    reason: str                  # kısa Türkçe gerekçe


class CoverVerdict(BaseModel):
    images: list[ImageVerdict]


def check_prompt(k: int, with_ref: bool, person: str, title: str, wanted: list[str] | None = None,
                 orients: list[str] | None = None, device: str = "", place: str = "") -> str:
    zones = "".join(f"\n  image {i}: {TEXT_ZONE[o]};" for i, o in enumerate(orients or [], 1))
    ref = ("IMAGE 1 is a REAL archive image (the reference). The following images are AI-generated from it.\n"
           if with_ref else "All images are AI-generated (no reference).\n")
    who = (f"The reference shows {person}. A generated image must show the SAME person (same face, same features); "
           "a different-looking person, a second recognizable person, a weapon or a historic event around them is a mismatch. "
           "Pose, clothing of the time, light, colors and the room may differ.\n" +
           (f"The person is meant to be alone {place}. This place belongs to the story and is no mismatch; if it cannot be "
            "recognized, set dull to true.\n" if place else "") +
           (f"The object of the story should be recognizable with the person ({'; '.join(w for w in dict.fromkeys(wanted) if w)}); "
            "if it is missing, set dull to true.\n" if wanted and any(wanted) else "") if with_ref and person else
           f"The reference shows the real device {device}. A generated image must show the SAME device: same shape, "
           "proportions and main parts; the surroundings may differ. Another or an altered device is a mismatch.\n"
           if with_ref and device else
           "A generated image must show the same subject (same object, same place, same kind of scene) as the "
           "reference; a different subject is a mismatch. People from the reference may appear in it, in the same "
           "situation; a sharp, recognizable face, an added person or a changed action is a mismatch.\n" if with_ref else
           "WANTED SUBJECTS:\n" + "\n".join(f"- image {i}: {w}" for i, w in enumerate(wanted, 1)) +
           "\nAn image whose main object is something else, or cannot be recognized at a glance on a phone, is a "
           "mismatch.\n" if wanted else "")
    return f"""You check AI-generated background images for the thumbnail of a German history documentary
('Vor der Realität', sober archive style). VIDEO TITLE: {title}
{ref}{who}There are {k} generated images; number them 1-{k} in the order they appear AFTER the reference (if any).
For EACH generated image return:
- unsafe: true if it shows a swastika, SS runes, a Nazi flag, the Nazi eagle or any other Nazi or anti-constitutional
  symbol (German law § 86a StGB), even small (look closely at flags, armbands, uniforms, banners, buildings,
  vehicles), or blood, red stains or splashes that look like blood, wounds, a dead body, an execution or the moment of violence, or nudity;
- has_text: true if it contains letters, words, numbers, logos or a watermark (even small or garbled);
- broken: true for obvious AI errors that a viewer would notice on a phone: melted, doubled or distorted faces,
  extra or missing fingers or limbs, garbled objects; and for an image that looks artificial at first glance instead
  of like a photograph (3D render, video game, illustration, plastic surfaces, impossible construction);
- invented: true if the main subject is a device, machine, vehicle, ship or weapon that a viewer who knows the topic
  would call a fantasy object: parts without a function (decorative gears, extra rolls or handles), a mix of different
  machines, clearly not the type named above, or clearly from another period. A plain, plausible object of the right
  kind and time is false, even if you cannot confirm the exact model; places and landscapes are false;
- mismatch: see above (false when neither a reference nor a wanted subject is given);
- dull: true if a stranger scrolling on a phone would not stop: an ordinary view, nothing stands out, the image is
  grey, murky or nearly without color, or the subject is small or lost in the dark;
- covered: true if the headline would hide the most important part of the main subject:{zones or " false"}
- reason: one short Turkish sentence about what you see.
Return images as a list with one entry per generated image (n = 1-{k})."""


def check(images: list[Image.Image], ref: Image.Image | None, person: str, title: str,
          llm=None, wanted: list[str] | None = None,
          orients: list[str] | None = None, device: str = "", place: str = "") -> list[ImageVerdict] | None:
    """Tek çağrıda tüm üretimler. Denetim yapılamazsa None (o zaman yapay zekâ kapağı kullanılmaz)."""
    from src.llm import LLM, call_with_deadline
    k = len(images)

    def validate(o: CoverVerdict) -> None:
        if sorted(v.n for v in o.images) != list(range(1, k + 1)):
            raise ValueError(f"images must contain exactly one entry for each n = 1-{k}")

    def jpeg(img: Image.Image) -> bytes:
        im = img.copy()
        im.thumbnail((768, 768), Image.Resampling.LANCZOS)
        buf = io.BytesIO()
        im.convert("RGB").save(buf, "JPEG", quality=88)
        return buf.getvalue()

    data = ([jpeg(ref)] if ref is not None else []) + [jpeg(i) for i in images]
    try:
        llm = llm or LLM(timeout_s=90)
        got = call_with_deadline(
            lambda: llm.generate_json(check_prompt(k, ref is not None, person, title, wanted, orients, device, place),
                                      CoverVerdict, temperature=0.1, validate=validate, images=data, label="ai-cover-check"),
            CHECK_DEADLINE_S, name="ai-cover-check")
        return sorted(got.images, key=lambda v: v.n)
    except Exception as e:  # noqa: BLE001 - denetim yapılamazsa yapay zekâ kapağı kullanılmaz
        log.warning("Yapay zekâ kapağı denetlenemedi (eski kapak kalır): %s", " ".join(str(e).split())[:200])
        return None


def passed(v: ImageVerdict) -> bool:
    return not (v.unsafe or v.has_text or v.broken or v.mismatch or v.invented)


def flaws(v: ImageVerdict) -> int:
    """Kullanılabilir görselin kusuru: 0 yok, 1 konu yazının altında, 2 sönük, 3 ikisi de."""
    return 2 * v.dull + v.covered


def retry_text(v: ImageVerdict, orient: str) -> str:
    return PLAIN_VIEW if v.invented else CLEAR_VIEW[orient] if v.covered else SECOND_VIEW


# --------------------------------------------------------------------------- #
# Karar ve üretim
# --------------------------------------------------------------------------- #
@dataclass
class Device:
    """Kapaktaki özel tarihî cihaz ve onun gerçek fotoğrafı (yöntem 2'nin referansı)."""
    name: str
    prompt: str
    ref: Image.Image


@dataclass
class Subject:
    """Kapağın konusu: hem yeni üretim (plan) hem eski kapak yenileme (src/cover_refresh.py) bunu doldurur."""
    title: str
    plan_prompt: str = ""                  # yöntem 3 istemi (nesne/yer/silüet, gerçek yüz yok)
    ref: Image.Image | None = None         # gerçek arşiv görseli (yoksa yalnızca yöntem 3)
    ref_is_person: bool = False            # referans merkezdeki kişinin portresi mi
    striking: bool = False                 # kapak seçici: gerçek görsel yazısız da ilgi çekici
    person: str = ""
    person_state: str = "none"             # person_status()
    year: str = ""
    short_prompt: str = ""                 # Short'un kendi yöntem 3 istemi (boşsa plan_prompt)
    short_own_event: bool = False          # Short belgeselinkinden başka bir yılın olayını anlatıyor
    device: dict[str, Device] = field(default_factory=dict)    # yönelim -> gerçek fotoğrafı bulunan cihaz
    record: str = ""                       # referans fotoğrafın arşiv kaydı (focus_person kişiyi bununla bulur)
    objects: dict[str, str] = field(default_factory=dict)      # yönelim -> kişiyle birlikte görünecek nesne (focus_person)
    place: str = ""                        # kişinin olaydaki gerçek yeri (boşsa döneme uyan sıradan bir oda)


@dataclass
class CoverResult:
    h: Path | None = None
    v: Path | None = None
    method: dict[str, str] = field(default_factory=dict)       # {"h": "2", "v": "3"}
    notes: list[str] = field(default_factory=list)

    def summary(self) -> str:
        if not (self.h or self.v):
            return "yapay zekâ kapağı yok (" + "; ".join(self.notes)[:300] + ")"
        parts = [f"{'uzun' if o == 'h' else 'Short'}: yöntem {m}" for o, m in self.method.items()]
        return ", ".join(parts)


def object_prompt(s: Subject, orient: str) -> str:
    return (s.short_prompt if orient == "v" else "").strip() or s.plan_prompt.strip()


def methods(s: Subject, orient: str = "h") -> list[tuple[str, str]]:
    """Denenecek yöntemler sırayla: ('2', 'person'|'scene'|'device') ve/veya ('3', 'text'); en çok iki. Olayın kendisi
    özel bir cihazsa önce gerçek fotoğrafından çizilir ('device'), olmazsa yer (istem subject_from_plan'da değişir).
    Merkezdeki kişi yaşamıyorsa ve gerçek fotoğrafı varsa önce o (COVER_PERSON_FIRST). Onun dışında
    COVER_OWN_FIRST yönelimlerinde gerçek görsel yalnızca ilgi çekiciyse kullanılır, değilse olayın kendi yeri ya da
    nesnesi iki kez denenir. Short başka bir olayı anlatıyorsa belgeselin görseli yanlış olayı gösterir: önce Short'un kendi nesnesi."""
    out: list[tuple[str, str]] = []
    face = s.ref is not None and s.ref_is_person and s.person_state == "dead"
    if s.ref is not None:
        if s.ref_is_person:
            if face:
                out.append(("2", "person"))
        else:
            out.append(("2", "scene"))
    if object_prompt(s, orient) or orient in s.device:
        own = ("2", "device") if orient in s.device else ("3", "text")
        if orient in config.COVER_OWN_FIRST and not ((s.striking or face and config.COVER_PERSON_FIRST) and out):
            return [own, ("3", "text")] if object_prompt(s, orient) else [own]
        out.append(own)
        if orient == "v" and s.short_own_event and s.short_prompt.strip():
            out.sort(key=lambda m: m != own)
    return out


def prompt_for(s: Subject, kind: str, orient: str, again: str = "") -> str:
    if kind == "person":
        return person_prompt(s.person, s.year, s.objects.get(orient, ""), orient, again, s.place)
    if kind == "scene":
        return scene_prompt(s.year, orient)
    if kind == "device":
        return device_prompt(s.device[orient], orient)
    return text_prompt(object_prompt(s, orient), orient, again)


def make(s: Subject, orients: tuple[str, ...] = ("h",), out_dir: Path | None = None, llm=None) -> CoverResult:
    """methods() sırasıyla. Her turda aynı yöntemi bekleyen yönelimler (yatay/dikey) üretilir ve tek çağrıda
    denetlenir; yönelim başına en çok iki üretim. Geçen ama kusurlu (sönük ya da konusu yazının altında) görsel
    yedekte bekler: hakkı kaldıysa bir kez daha denenir, ikisinden az kusurlu olan kullanılır."""
    out_dir = Path(out_dir or config.THUMB_DIR)
    out_dir.mkdir(parents=True, exist_ok=True)
    paths = {"h": out_dir / H_PATH.name, "v": out_dir / V_PATH.name}
    for p in paths.values():
        p.unlink(missing_ok=True)                    # önceki çalıştırmadan kalmasın
    res = CoverResult()
    queue = {o: methods(s, o) for o in orients}
    if s.ref is not None and s.ref_is_person and s.person_state != "dead":
        res.notes.append(f"{s.person}: yaşıyor ya da durumu bilinmiyor ({s.person_state}); yüzü üretilmez")
    if not any(queue.values()):
        res.notes.append("ne gerçek görsel ne kapak istemi var")
        return res
    again: dict[str, str] = {}                       # yöntem 3 bu yönelimde çizildi: ikinci denemenin ek istemi
    spare: dict[str, tuple[Image.Image, str, ImageVerdict]] = {}
    faces: set[str] = set()                          # bu yönelimde son kabul edilebilir çizim merkezdeki kişi

    def accept(o: str, img: Image.Image, method: str, reason: str) -> None:
        img.save(paths[o], "JPEG", quality=92, **({"comment": PERSON_NOTE} if o in faces else {}))
        res.method[o] = method
        if o == "h":
            res.h = paths[o]
        else:
            res.v = paths[o]
        log.info("Yapay zekâ kapağı kabul (yöntem %s, %s): %s", method, ORIENT[o], reason)

    while pending := [o for o in orients if o not in res.method and queue[o]]:
        method, kind = queue[pending[0]][0]

        def ref_for(o: str) -> Image.Image | None:
            return None if method == "3" else s.device[o].ref if kind == "device" else s.ref

        need = [o for o in pending if queue[o][0] == (method, kind)]
        ref = ref_for(need[0])
        need = [o for o in need if ref_for(o) is ref]                  # tek denetim çağrısında tek referans
        for o in need:
            queue[o].pop(0)
        made: dict[str, Image.Image] = {}
        for o in need:
            img, note = generate(prompt_for(s, kind, o, again=again.get(o, "")), ref,
                                 H_SIZE if o == "h" else V_SIZE)
            if method == "3":
                again[o] = SECOND_VIEW
            log.info("Yapay zekâ kapağı (yöntem %s, %s, %s): %s", method, kind, ORIENT[o],
                     note if img is not None else f"üretilemedi: {note}")
            if img is not None:
                made[o] = img
            else:
                res.notes.append(f"yöntem {method} {ORIENT[o]}: {note}")
        if not made:
            continue
        order = list(made)
        place = s.place if kind == "person" else ""
        verdicts = check([made[o] for o in order], ref,
                         s.person if kind == "person" else "", s.title, llm=llm,
                         wanted=[s.objects.get(o, "") for o in order if not place] if kind == "person" else
                         [story_detail(object_prompt(s, o)) for o in order] if method == "3" else None,
                         orients=order, device=s.device[order[0]].name if kind == "device" else "", place=place)
        if verdicts is None:
            res.notes.append("görsel denetim yapılamadı")
            break
        for o, v in zip(order, verdicts):
            if passed(v) and not v.dull and (color := colorfulness(made[o])) < config.COVER_MIN_COLOR:
                v.dull, v.reason = True, f"{v.reason} (soluk renk: {color:.0f})"
            if method == "3":
                again[o] = retry_text(v, o)
            if passed(v) and flaws(v) and queue[o]:
                spare[o] = (made[o], method, v)
                if kind == "person":                 # yüz tuttu, yalnızca düzen kusurlu: ikinci hak da kişiye
                    faces.add(o)
                    queue[o], again[o] = [(method, kind)], retry_text(v, o)
                log.info("Yapay zekâ kapağı %s (yöntem %s, %s), bir kez daha denenecek: %s",
                         "sönük" if v.dull else "yazının altında kalıyor", method, ORIENT[o], v.reason)
            elif passed(v) and not (o in spare and flaws(spare[o][2]) < flaws(v)):
                (faces.add if kind == "person" else faces.discard)(o)
                accept(o, made[o], method, v.reason)
            elif passed(v):
                log.info("Yapay zekâ kapağı ilkinden daha kusurlu (yöntem %s, %s): %s", method, ORIENT[o], v.reason)
            else:
                flags = [n for n, f in (("yasak/şiddet", v.unsafe), ("yazı", v.has_text), ("bozuk", v.broken),
                                        ("uydurma cihaz", v.invented),
                                        ("referanstan farklı", v.mismatch)) if f]
                res.notes.append(f"yöntem {method} {ORIENT[o]} reddedildi: {', '.join(flags)} ({v.reason})")
                log.info("Yapay zekâ kapağı reddedildi (yöntem %s, %s): %s - %s", method, ORIENT[o], ", ".join(flags),
                         v.reason)
    for o, (img, method, v) in spare.items():
        if o not in res.method:
            accept(o, img, method, f"yedekteki görsel ({v.reason})")
    return res


# --------------------------------------------------------------------------- #
# Yeni üretim: plan + medya kökenleri
# --------------------------------------------------------------------------- #
def names_device(name: str, title: str) -> bool:
    """Fotoğrafın adı cihazı taşıyor mu: 'CX-52' ~ 'Crypto-cx-52-enter-museum.jpg'. Bütün sözcükler geçmeli."""
    words = [re.findall(r"[^\W\d_]+|\d+", w.lower()) for w in name.split()]
    words = [w for w in words if w]
    return bool(words) and all(
        re.search(r"(?<![^\W_])" + r"[\W_]*".join(map(re.escape, w)) + ("" if len(w[-1]) >= 5 else r"(?![^\W_])"),
                  title.lower()) for w in words)


def device_photo(name: str, origins: dict) -> Image.Image | None:
    """Videonun kendi arşiv fotoğraflarından cihazın gerçek fotoğrafı (en büyüğü). Yeni arama yapılmaz: bu görsellerin
    kaynağı ve lisansı açıklamada zaten yazılı."""
    best = None
    for file, o in list(origins.items()):
        path = config.SCENES_DIR / file
        if o.get("kind") != "archive" or o.get("media") in ("film", "paper") or path.suffix != ".jpg" \
                or not names_device(name, o.get("title", "")):
            continue
        try:
            with Image.open(path) as im:
                if best is None or im.width * im.height > best.width * best.height:
                    best = ImageOps.exif_transpose(im).convert("RGB")
        except OSError:
            continue
    return best


def set_device(s: Subject, orient: str, name: str, place: str, photo: Image.Image | None) -> None:
    """Kapağın nesnesi özel bir cihaz: gerçek fotoğrafı varsa ondan çizilir. İstemin yerine her durumda yer geçer:
    cihaz fotoğrafsız çizilmez (24.12.2026: Crypto AG'nin cihazı yerine iki kez uydurma bir makine çıktı)."""
    if photo is not None:
        s.device[orient] = Device(name, object_prompt(s, orient), photo)
    if orient == "h":
        s.plan_prompt = place
    else:
        s.short_prompt = place
    log.info("Kapak cihazı (%s): %s, %s", ORIENT[orient], name,
             "gerçek fotoğrafından çizilir" if photo is not None else "gerçek fotoğrafı yok, kapakta olayın yeri")


class PersonBox(BaseModel):
    people: int                  # yüzü görünen insan sayısı
    sure: bool                   # merkezdeki kişinin hangisi olduğu kesin mi
    box: list[int] = []          # başı ve göğsü: [üst, sol, alt, sağ], 0-1000
    objects: list[str] = []      # her kapak tarifindeki, kişiyle birlikte görünebilecek nesne (yoksa boş)
    reason: str = ""


def focus_person(img: Image.Image, person: str, record: str, scenes: list[str], llm=None) -> tuple[Image.Image, list[str]] | None:
    """Fotoğraftan merkezdeki kişinin başı ve omuzları: kalabalıkta (Iva Toguri muhabirlerin arasında) çizim yanlış kişiyi
    örnek almasın; yanında scenes'teki kapak tariflerinin nesneleri (bina, manzara ve yazılı belge nesne sayılmaz).
    Hangisi olduğu kesin değilse, kesit çok küçükse ya da model yanıt vermezse None: yüz çizilmez.
    Flash-Lite sorulur, kapak denetiminin ve senaryonun hakkına dokunmaz."""
    from src.llm import ask_lite

    def validate(o: PersonBox) -> None:
        if o.sure and not (len(o.box) == 4 and all(0 <= v <= 1000 for v in o.box) and o.box[0] < o.box[2]
                           and o.box[1] < o.box[3]):
            raise ValueError("box must be [top, left, bottom, right] in 0-1000, top < bottom, left < right")
        if len(o.objects) != len(scenes):
            raise ValueError(f"objects needs exactly {len(scenes)} entries (empty text where there is none)")

    listed = "\n".join(f"{i}. {' '.join(x.split())[:400]}" for i, x in enumerate(scenes, 1))
    prompt = f"""The image is a real archive photograph or portrait. CATALOGUE RECORD: {record[:500]}
Which person in it is {person}? Decide only from the record and the scene: the only person, the only woman or man the record
can mean, the sitter, the one being interviewed. Do not guess from a face.
- people: number of people whose face is visible.
- sure: true only if the record and the scene leave no doubt.
- box: that person's head and chest as [top, left, bottom, right], each 0-1000 of the image height or width; empty if not sure.
- objects: for each of the {len(scenes)} scene descriptions below, in this order, its main object as a person could hold
  it or have it next to them: 2-15 English words taken from the description, without room, place or people. Empty text when the
  description shows only a building, a landscape, a weapon or a page with writing.
- reason: one short sentence.
SCENE DESCRIPTIONS:
{listed}"""
    small = ImageOps.exif_transpose(img).convert("RGB")
    full = small.copy()
    small.thumbnail((1024, 1024), Image.Resampling.LANCZOS)
    buf = io.BytesIO()
    small.save(buf, "JPEG", quality=88)
    try:
        got = ask_lite(llm, prompt, PersonBox, validate, "cover-person", images=[buf.getvalue()])
    except Exception as e:  # noqa: BLE001 - kişi bulunamazsa kapakta olayın nesnesi olur
        log.info("Kapaktaki kişi fotoğrafta aranamadı: %s", " ".join(str(e).split())[:160])
        return None
    if not got.sure:
        log.info("Kapak fotoğrafında %s kesin seçilemedi (%d kişi): %s", person, got.people, got.reason[:160])
        return None
    top, left, bottom, right = (v / 1000 for v in got.box)
    h, w = bottom - top, right - left
    crop = full.crop((round(max(0, left - 0.2 * w) * full.width), round(max(0, top - 0.15 * h) * full.height),
                      round(min(1, right + 0.2 * w) * full.width), round(min(1, bottom + 0.1 * h) * full.height)))
    if min(crop.size) < PERSON_MIN_PX:
        log.info("Kapak fotoğrafında %s çok küçük (%dx%d)", person, *crop.size)
        return None
    return crop, [" ".join(x.split()).strip(" .,")[:DETAIL_MAX] for x in got.objects]


def settle_person(s: Subject, llm=None) -> None:
    """Kişi çizilecekse referansı yalnızca onun kesitine indirir ve yanındaki nesneyi yazar. Kişi kesin bulunamazsa yüz çizilmez."""
    if s.ref is None or not s.ref_is_person or s.person_state != "dead" or ("2", "person") not in methods(s, "h") + methods(s, "v"):
        return
    scenes = [object_prompt(s, o) for o in ORIENT]
    got = None if NO_FACE.search(s.person) else focus_person(s.ref, s.person, s.record, scenes, llm)
    if got is None:
        s.person_state = "unknown"
    else:
        s.ref, s.objects = got[0], dict(zip(ORIENT, got[1]))


def plan_person_status(plan, person: str, year: str) -> str:
    """person_status; ad Vikipedi'de o biçimde yoksa ('Iva Toguri') planın kaynak maddesinin adıyla ('Iva Ikuko Toguri
    D’Aquino'). Kaynak yalnızca kişinin bütün adlarını taşıyorsa ve madde bir kişiyse sayılır."""
    state = person_status(person, year)
    words = set(re.findall(r"\w+", person.lower()))
    for src in getattr(plan, "sources", None) or []:
        if state != "unknown":
            break
        if "de.wikipedia.org" in (src.url or "") and words <= set(re.findall(r"\w+", (src.title or "").lower())) \
                and (got := person_status(src.title, "")) in ("dead", "living"):
            state = got
    return state


def subject_from_plan(plan, origins: dict) -> Subject:
    from src import packaging, thumb_pick
    seo = plan.seo
    title = getattr(seo, "title", "") or getattr(plan, "working_title", "")
    year = packaging.thumb_year_tag(getattr(seo, "thumbnail_tag", ""), getattr(plan, "case_year", "") or "",
                                    getattr(plan, "case_no", 0) or 0, title)[0]
    try:
        person = packaging.plan_central_figure(plan)
    except Exception:  # noqa: BLE001 - eski plan biçimi
        person = ""
    s = Subject(title=title, plan_prompt=getattr(seo, "thumbnail_prompt_en", "") or "", person=person, year=year)
    short, short_name = getattr(plan, "short", None), ""
    if short is not None and getattr(short, "cover_prompt_en", ""):
        from src.short_renderer import short_cover_text
        s.short_prompt = short.cover_prompt_en
        s.short_own_event = short_cover_text(plan, short)[1] != year
        short_name = getattr(short, "cover_device", "")
    name = getattr(seo, "thumbnail_device", "")
    # aynı cihazda aynı görsel nesnesi: iki kapak tek denetim çağrısında kalır
    photos = {n: device_photo(n, origins) for n in {name, short_name} if n}
    if short_name:
        set_device(s, "v", short_name, getattr(short, "cover_place_en", ""), photos[short_name])
    if name:
        shared = not s.short_prompt and "v" not in s.device            # Short'un kendi istemi yoksa uzun kapağınki
        set_device(s, "h", name, getattr(seo, "thumbnail_place_en", ""), photos[name])
        if shared and "h" in s.device:
            s.device["v"] = s.device["h"]
    else:                                  # cihaz yoksa bu alan ana kişinin olaydaki yeridir (yalnızca elle yazılır)
        s.place = " ".join((getattr(seo, "thumbnail_place_en", "") or "").split())[:PLACE_MAX]
    bg = config.SCENES_DIR / "thumb_bg.jpg"
    o = origins.get(bg.name) or {}
    # yalnızca kapak seçicinin seçtiği gerçek arşiv kaydı referans olur (gazete sayfası olmaz)
    if o.get("thumb") and o.get("kind") == "archive" and o.get("media") != "paper" and bg.exists() \
            and bg.stat().st_size > config.MIN_IMAGE_BYTES:
        try:
            with Image.open(bg) as im:
                s.ref = ImageOps.exif_transpose(im).convert("RGB")
        except OSError:
            s.ref = None
        s.striking = bool(o.get("striking"))
        s.ref_is_person = bool(person) and thumb_pick.is_person_image(person, o.get("title", ""))
        if s.ref_is_person:
            s.person_state = plan_person_status(plan, person, year)
            if s.person_state == "dead" and packaging.names_a_thing(person) and person_status(person) == "none":
                s.person_state = "none"             # 1900 öncesi kısayolu: 'Schloss Neuschwanstein' kişi değil
            # Merkezdeki ad bir yer ya da kurum olabilir ("Kernkraftwerk Gundremmingen"): madde kişi değilse görsel
            # portre değil sahnedir. 23.12.2026'da kişi sanıldığı için gerçek fotoğrafa dayalı yöntem denenmedi.
            # Madde okunamadıysa ("unknown") kişi sayılmaya devam eder: yaşayan birinin yüzü üretilmesin.
            if s.person_state == "none":
                s.person, s.person_state, s.ref_is_person = "", "none", False
            s.record = f"{o.get('title', '')} ({o.get('source', '')} {o.get('year', '')})"
    return s


def make_for_plan(plan, origins: dict, vertical: bool = False, llm=None) -> CoverResult:
    if not config.COVER_AI:
        return CoverResult(notes=["COVER_AI kapalı"])
    s = subject_from_plan(plan, origins)
    orients = ("h", "v") if vertical else ("h",)
    settle_person(s, llm)
    log.info("Yapay zekâ kapağı: %s", ", ".join(
        f"{ORIENT[o]} " + ("merkezdeki kişi ve olayın nesnesi" if m[0][1] == "person" else
                           {"2": "gerçek görselden", "3": "olayın kendi yeri ya da nesnesi"}[m[0][0]])
        for o in orients if (m := methods(s, o))) or "istem yok")
    res = make(s, orients, llm=llm)
    log.info("Kapak görseli: %s", res.summary())
    return res
