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
Gerçekçilik: istem gerçek bir basın fotoğrafı tarif eder (REALISM); ilk bakışta yapay duran görsel denetimden geçmez.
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

from src import config

log = logging.getLogger("makrokontext.aicover")

H_SIZE = (1024, 576)            # yatay kapak (kapakta 1280x720'ye büyütülür)
V_SIZE = (576, 1024)            # dikey Short kapağı (1080x1920'ye büyütülür)
REF_MAX = 512                   # Workers AI FLUX.2 referans görseli en çok 512x512
GEN_TIMEOUT_S = 240
CHECK_DEADLINE_S = 180
OLD_YEAR = 1900                 # olayın yılı bundan eskiyse kişi yaşamıyor (Vikipedi sorgusu gerekmez)
DETAIL_MAX = 160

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
  material, traces of use; no fantasy glow, no collage. Only what the narration supports: no fire, explosion, ruin or
  damage that it does not state. Avoid objects that need
  readable writing or a scale (newspaper, clock face, gauge, map): the image must contain no letters or numbers. No
  real person's face, no blood, no stains that look like blood."""

IDENTITY = ("Use the reference image for this person's identity: keep the face, facial proportions, nose, eyes, "
            "age and hair exactly as in the reference. ")
REF_PEOPLE = (" People in the reference may be shown too: the same number of people, in the same place, posture and "
              "clothing, doing the same thing; add nobody. Their faces stay unrecognizable: turned away, in shadow or "
              "softly out of focus.")
NO_FACES = " Any people appear only small, from behind or in silhouette, never as recognizable faces."
COMPOSITION = {
    ("person", "h"): "Cinematic 16:9 composition: the person on the right third of the frame, the left third dark, "
                     "calm and empty. Photorealistic, natural skin texture, shallow depth of field, subtle film "
                     "grain, moody low-key light.",
    ("person", "v"): "Vertical 9:16 composition: head and shoulders in the lower two thirds of the frame, the top "
                     "third dark, calm and empty. Photorealistic, natural skin texture, shallow depth of field, "
                     "subtle film grain, moody low-key light.",
    ("scene", "h"): "Cinematic 16:9 composition: the main subject on the right half, the left side darker and calm. "
                    "Photorealistic, dramatic light and contrast, subtle film grain.",
    ("scene", "v"): "Vertical 9:16 composition: the main subject in the lower two thirds, the top third darker and "
                    "calm. Photorealistic, dramatic light and contrast, subtle film grain.",
}
REALISM = (" It must look like a real photograph taken on location by a press photographer with a 35mm camera: true "
           "proportions, real materials with wear, dirt and small irregularities, believable light. Not a 3D render, "
           "not CGI, not an illustration or painting; no plastic surfaces, no neon glow, no perfect symmetry.")
SECOND_VIEW = " Choose a bolder view than the obvious one: closer, from a low camera angle, with strong light and shadow."
TAIL = " No text, no letters, no numbers, no logos, no watermark, no frame."

_quota_out = False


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


def person_prompt(person: str, year: str, detail: str, orient: str) -> str:
    when = f"around {year}" if year else "at the time of the story"
    prop = (f" In the background or in the person's hands, a detail from the story: {detail}." if detail else "")
    return (IDENTITY + f"Create a photorealistic cinematic color photograph of this person, {person}, as they looked "
            f"{when}: period-accurate clothing and hairstyle, a serious, intense expression, looking into the "
            f"camera.{prop} " + COMPOSITION[("person", orient)] + TAIL)


def scene_prompt(year: str, orient: str) -> str:
    when = f" ({year})" if year else ""
    return ("Turn the historical image in the reference into a sharp, photorealistic cinematic color photograph of the "
            f"same subject{when}: keep the subject, its shape, its details and the composition; improve light, color, "
            "depth and contrast." + REF_PEOPLE + " " + COMPOSITION[("scene", orient)] + REALISM + TAIL)


def text_prompt(plan_prompt: str, orient: str, again: bool = False) -> str:
    base = " ".join((plan_prompt or "").split()).rstrip(" .")
    base = re.sub(r"(?i),?\s*no text,?\s*no watermark$", "", base)
    return (f"{base[:900]}. No real person's face." + NO_FACES + " " + COMPOSITION[("scene", orient)] +
            (SECOND_VIEW if again else "") + REALISM + TAIL)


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


def run_model(model: str, prompt: str, ref: bytes | None, size: tuple[int, int]) -> tuple[Image.Image | None, str]:
    """Tek üretim. (görsel, not). Günlük ücretsiz kota bittiyse bu çalışmada bir daha denenmez."""
    global _quota_out
    url = f"https://api.cloudflare.com/client/v4/accounts/{config.CF_ACCOUNT_ID}/ai/run/{model}"
    for with_steps in (True, False):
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
        body = " ".join(r.text.split())[:240]
        low = body.lower()
        if r.status_code == 429 or "neuron" in low or "daily" in low or "quota" in low:
            _quota_out = True
            return None, f"kota doldu (HTTP {r.status_code})"
        if r.status_code == 400 and with_steps and "steps" in low:
            continue
        return None, f"HTTP {r.status_code} {body}"
    return None, "başarısız"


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
    dull: bool = False           # kullanılabilir ama sönük: hakkı varsa bir kez daha denenir
    reason: str                  # kısa Türkçe gerekçe


class CoverVerdict(BaseModel):
    images: list[ImageVerdict]


def check_prompt(k: int, with_ref: bool, person: str, title: str, wanted: list[str] | None = None) -> str:
    ref = ("IMAGE 1 is a REAL archive image (the reference). The following images are AI-generated from it.\n"
           if with_ref else "All images are AI-generated (no reference).\n")
    who = (f"The reference shows {person}. A generated image must show the SAME person (same face, same features); "
           "a different-looking person is a mismatch.\n" if with_ref and person else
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
- mismatch: see above (false when neither a reference nor a wanted subject is given);
- dull: true if a stranger scrolling on a phone would not stop: an ordinary view, nothing stands out, the subject is
  small or lost in the dark;
- reason: one short Turkish sentence about what you see.
Return images as a list with one entry per generated image (n = 1-{k})."""


def check(images: list[Image.Image], ref: Image.Image | None, person: str, title: str,
          llm=None, wanted: list[str] | None = None) -> list[ImageVerdict] | None:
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
            lambda: llm.generate_json(check_prompt(k, ref is not None, person, title, wanted), CoverVerdict,
                                      temperature=0.1, validate=validate, images=data, label="ai-cover-check"),
            CHECK_DEADLINE_S, name="ai-cover-check")
        return sorted(got.images, key=lambda v: v.n)
    except Exception as e:  # noqa: BLE001 - denetim yapılamazsa yapay zekâ kapağı kullanılmaz
        log.warning("Yapay zekâ kapağı denetlenemedi (eski kapak kalır): %s", " ".join(str(e).split())[:200])
        return None


def passed(v: ImageVerdict) -> bool:
    return not (v.unsafe or v.has_text or v.broken or v.mismatch)


# --------------------------------------------------------------------------- #
# Karar ve üretim
# --------------------------------------------------------------------------- #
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
    """Denenecek yöntemler sırayla: ('2', 'person'|'scene') ve/veya ('3', 'text'); en çok iki.
    COVER_OWN_FIRST yönelimlerinde gerçek görsel yalnızca ilgi çekiciyse kullanılır, değilse olayın kendi yeri ya da
    nesnesi iki kez denenir. Short başka bir olayı anlatıyorsa belgeselin görseli yanlış olayı gösterir: önce Short'un kendi nesnesi."""
    out: list[tuple[str, str]] = []
    if s.ref is not None:
        if s.ref_is_person:
            if s.person_state == "dead":
                out.append(("2", "person"))
        else:
            out.append(("2", "scene"))
    if object_prompt(s, orient):
        own = ("3", "text")
        if orient in config.COVER_OWN_FIRST and not (s.striking and out):
            return [own, own]
        out.append(own)
    if orient == "v" and s.short_own_event and s.short_prompt.strip():
        out.sort(key=lambda m: m[0] != "3")
    return out


def prompt_for(s: Subject, kind: str, orient: str, again: bool = False) -> str:
    if kind == "person":
        return person_prompt(s.person, s.year, story_detail(s.plan_prompt), orient)
    if kind == "scene":
        return scene_prompt(s.year, orient)
    return text_prompt(object_prompt(s, orient), orient, again)


def make(s: Subject, orients: tuple[str, ...] = ("h",), out_dir: Path | None = None, llm=None) -> CoverResult:
    """methods() sırasıyla. Her turda aynı yöntemi bekleyen yönelimler (yatay/dikey) üretilir ve tek çağrıda
    denetlenir; yönelim başına en çok iki üretim. Geçen ama sönük (dull) görsel yedekte bekler: hakkı kaldıysa bir kez
    daha denenir, daha iyisi çıkmazsa yedek kullanılır."""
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
    drawn: set[str] = set()                          # yöntem 3 bu yönelimde bir kez çizildi
    spare: dict[str, tuple[Image.Image, str, str]] = {}

    def accept(o: str, img: Image.Image, method: str, reason: str) -> None:
        img.save(paths[o], "JPEG", quality=92)
        res.method[o] = method
        if o == "h":
            res.h = paths[o]
        else:
            res.v = paths[o]
        log.info("Yapay zekâ kapağı kabul (yöntem %s, %s): %s", method, ORIENT[o], reason)

    while pending := [o for o in orients if o not in res.method and queue[o]]:
        method, kind = queue[pending[0]][0]
        need = [o for o in pending if queue[o][0] == (method, kind)]
        for o in need:
            queue[o].pop(0)
        made: dict[str, Image.Image] = {}
        for o in need:
            img, note = generate(prompt_for(s, kind, o, again=o in drawn), s.ref if method == "2" else None,
                                 H_SIZE if o == "h" else V_SIZE)
            if method == "3":
                drawn.add(o)
            log.info("Yapay zekâ kapağı (yöntem %s, %s, %s): %s", method, kind, ORIENT[o],
                     note if img is not None else f"üretilemedi: {note}")
            if img is not None:
                made[o] = img
            else:
                res.notes.append(f"yöntem {method} {ORIENT[o]}: {note}")
        if not made:
            continue
        order = list(made)
        verdicts = check([made[o] for o in order], s.ref if method == "2" else None,
                         s.person if kind == "person" else "", s.title, llm=llm,
                         wanted=[story_detail(object_prompt(s, o)) for o in order] if method == "3" else None)
        if verdicts is None:
            res.notes.append("görsel denetim yapılamadı")
            break
        for o, v in zip(order, verdicts):
            if passed(v) and v.dull and queue[o]:
                spare[o] = (made[o], method, v.reason)
                log.info("Yapay zekâ kapağı sönük (yöntem %s, %s), bir kez daha denenecek: %s", method, ORIENT[o],
                         v.reason)
            elif passed(v):
                accept(o, made[o], method, v.reason)
            else:
                flags = [n for n, f in (("yasak/şiddet", v.unsafe), ("yazı", v.has_text), ("bozuk", v.broken),
                                        ("referanstan farklı", v.mismatch)) if f]
                res.notes.append(f"yöntem {method} {ORIENT[o]} reddedildi: {', '.join(flags)} ({v.reason})")
                log.info("Yapay zekâ kapağı reddedildi (yöntem %s, %s): %s - %s", method, ORIENT[o], ", ".join(flags),
                         v.reason)
    for o, (img, method, reason) in spare.items():
        if o not in res.method:
            accept(o, img, method, f"yedekteki görsel ({reason})")
    return res


# --------------------------------------------------------------------------- #
# Yeni üretim: plan + medya kökenleri
# --------------------------------------------------------------------------- #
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
    short = getattr(plan, "short", None)
    if short is not None and getattr(short, "cover_prompt_en", ""):
        from src.short_renderer import short_cover_text
        s.short_prompt = short.cover_prompt_en
        s.short_own_event = short_cover_text(plan, short)[1] != year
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
            s.person_state = person_status(person, year)
            if s.person_state == "dead" and packaging.names_a_thing(person) and person_status(person) == "none":
                s.person_state = "none"             # 1900 öncesi kısayolu: 'Schloss Neuschwanstein' kişi değil
            # Merkezdeki ad bir yer ya da kurum olabilir ("Kernkraftwerk Gundremmingen"): madde kişi değilse görsel
            # portre değil sahnedir. 23.12.2026'da kişi sanıldığı için gerçek fotoğrafa dayalı yöntem denenmedi.
            # Madde okunamadıysa ("unknown") kişi sayılmaya devam eder: yaşayan birinin yüzü üretilmesin.
            if s.person_state == "none":
                s.person, s.person_state, s.ref_is_person = "", "none", False
    return s


def make_for_plan(plan, origins: dict, vertical: bool = False, llm=None) -> CoverResult:
    if not config.COVER_AI:
        return CoverResult(notes=["COVER_AI kapalı"])
    s = subject_from_plan(plan, origins)
    orients = ("h", "v") if vertical else ("h",)
    log.info("Yapay zekâ kapağı: %s", ", ".join(
        f"{ORIENT[o]} " + ("gerçek görselden" if m[0][0] == "2" else "olayın kendi yeri ya da nesnesi")
        for o in orients if (m := methods(s, o))) or "istem yok")
    res = make(s, orients, llm=llm)
    log.info("Kapak görseli: %s", res.summary())
    return res
