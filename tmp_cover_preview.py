"""GEÇİCİ deneme (21.12.2026): üç kapak türünü yan yana önizler. YouTube'a hiçbir şey yüklenmez, YouTube API'si
kullanılmaz. Kanal sahibi onayladı: "Evet, üç kapağı önizleme olarak üret göster".

  1) gerçek arşiv görseli (Wikimedia, kamu malı / CC0 / CC BY)
  2) aynı gerçek görsele dayalı yapay zekâ (Cloudflare Workers AI, referans görselli model)
  3) tamamen yapay zekâ (aynı model, referanssız)

Üçüne de aynı başlık, etiket ve yıl src/thumbnail.build_thumbnail ile basılır; fark yalnızca görseldedir.
Yaşayan kişi üretilmez (Flick için kurucu Friedrich Flick, 1883-1972). Deneme bitince dosya kaldırılır.
"""
from __future__ import annotations

import base64
import io
import json
import os
import sys
import textwrap
import time
from pathlib import Path

import requests
from PIL import Image, ImageDraw, ImageFont

from src import config, thumbnail
from src.archives import cc_by

OUT = Path("cover_preview")
CELL_W, CELL_H = 480, 270
AI_W, AI_H = 1024, 576
REF_MAX = 512                      # Workers AI referans görseli en çok 512x512

UA = (f"MakroKontextBot/3.2 (https://github.com/caginerguc/yt-docu-studio; "
      f"{config.WIKI_CONTACT or 'contact-not-set'})")
WIKI = requests.Session()
WIKI.headers["User-Agent"] = UA

CF = f"https://api.cloudflare.com/client/v4/accounts/{config.CF_ACCOUNT_ID}/ai"
CF_H = {"Authorization": f"Bearer {config.CF_API_TOKEN}"}
REF_MODELS = ["@cf/black-forest-labs/flux-2-dev", "@cf/black-forest-labs/flux-2-klein-9b",
              "@cf/black-forest-labs/flux-2-klein-4b"]
TXT_MODELS = REF_MODELS + ["@cf/leonardo/lucid-origin", "@cf/leonardo/phoenix-1.0",
                           "@cf/black-forest-labs/flux-1-schnell"]

PERSON = ("Cinematic 16:9 composition: the man stands on the right third of the frame, the left third is dark, calm "
          "and empty. Photorealistic, natural skin texture, shallow depth of field, subtle film grain, moody low-key "
          "light. No text, no letters, no logos, no watermark, no frame.")
SCENE = ("Cinematic 16:9 composition: the main subject on the right half, darker and calmer sky on the left. "
         "Photorealistic, dramatic contrast, subtle film grain. No text, no letters, no logos, no watermark, no frame.")
IDENTITY = ("Use the reference image for the man's identity: keep his face, facial proportions, nose, eyes, age and "
            "hair exactly as in the reference. ")

SUBJECTS = [
    {
        "key": "paganini", "name": "Paganini", "video": "6BmgdCDcCOM",
        "headline": "KLANG ODER PHYSIK?", "year": "1828", "tag": "HISTORISCHE AKTE",
        "article": {"de": "Niccolò Paganini", "en": "Niccolò Paganini"}, "file": "Paganini Litho.jpg",
        "keys": ["paganini"],
        "ref": IDENTITY + ("Create a photorealistic cinematic color photograph of this man, the violinist Niccolò "
                           "Paganini around 1830: dark tailcoat, high white cravat, holding a violin, looking straight "
                           "into the camera with an intense gaze. Background: dim old library with bookshelves, warm "
                           "candle light from the right. ") + PERSON,
        "txt": ("A photorealistic cinematic color photograph of the Italian violin virtuoso Niccolò Paganini around "
                "1830: gaunt pale face, long dark curly hair, dark tailcoat, high white cravat, holding a violin, "
                "looking straight into the camera with an intense gaze. Background: dim old library with "
                "bookshelves, warm candle light from the right. ") + PERSON,
    },
    {
        "key": "flick", "name": "Flick", "video": "oHvVEAB9iic",
        "headline": "DEUTSCHLAND GEKAUFT?", "year": "", "tag": "HISTORISCHE AKTE",
        "article": {"de": "Friedrich Flick", "en": "Friedrich Flick"}, "file": "",
        "keys": ["flick"],
        "ref": IDENTITY + ("Create a photorealistic cinematic color photograph of this man, the German industrialist "
                           "Friedrich Flick in the 1940s: dark three-piece suit and tie, serious expression, looking "
                           "into the camera. Background: dim wood-panelled office; through a window behind him the "
                           "orange glow of a steel works at night. ") + PERSON,
        "txt": ("A photorealistic cinematic color photograph of the German industrialist Friedrich Flick in the 1940s, "
                "an elderly man with grey hair: dark three-piece suit and tie, serious expression, looking into the "
                "camera. Background: dim wood-panelled office; through a window behind him the orange glow of a "
                "steel works at night. ") + PERSON,
    },
    {
        "key": "pearl", "name": "Pearl Harbor", "video": "Cl0zuiE9ALw",
        "headline": "WARNUNG IGNORIERT?", "year": "1941", "tag": "HISTORISCHE AKTE",
        "article": {"de": "Angriff auf Pearl Harbor", "en": "Attack on Pearl Harbor"}, "file": "",
        "keys": ["pearl", "arizona", "harbor", "harbour"],
        "ref": ("Turn the historical black-and-white photograph in the reference image into a sharp, photorealistic "
                "cinematic color photograph of the same scene: keep the ships, the smoke and the composition. "
                "Pearl Harbor, 7 December 1941, morning: burning US warships, huge black smoke, orange fire. ") + SCENE,
        "txt": ("A photorealistic cinematic color photograph of the Japanese attack on Pearl Harbor, 7 December 1941, "
                "morning: a US battleship burning at its mooring, a huge black smoke column, orange fire, small "
                "aircraft in the distant sky. ") + SCENE,
    },
]

REPORT: dict = {"models": [], "subjects": {}}


def log(msg: str) -> None:
    print(msg, flush=True)


# --------------------------------------------------------------------------- #
# Wikimedia: gerçek arşiv görseli
# --------------------------------------------------------------------------- #
def license_ok(meta: dict) -> tuple[bool, str]:
    """src/media_generator._license_ok ile aynı kural: kamu malı / CC0 ya da CC BY (SA/NC/ND değil)."""
    short = str(meta.get("LicenseShortName", {}).get("value", "")).lower()
    lic = str(meta.get("License", {}).get("value", "")).lower()
    if ("public domain" in short or "cc0" in short or "cc0" in lic or lic.startswith("pd")
            or any(a == short or a == lic for a in config.WIKIMEDIA_ALLOWED_LICENSES)):
        return True, short or lic
    label = cc_by(short)[0] or cc_by(lic)[0]
    return bool(label), label or short or lic


def article_images(lang: str, title: str) -> tuple[str, list[str]]:
    r = WIKI.get(f"https://{lang}.wikipedia.org/w/api.php", timeout=30, params={
        "action": "query", "format": "json", "titles": title, "redirects": 1,
        "prop": "pageimages|images", "piprop": "name", "imlimit": 100})
    r.raise_for_status()
    page = next(iter(r.json().get("query", {}).get("pages", {}).values()), {})
    return page.get("pageimage", ""), [i["title"].split(":", 1)[1] for i in page.get("images", [])]


def commons_info(name: str) -> dict | None:
    r = WIKI.get("https://commons.wikimedia.org/w/api.php", timeout=30, params={
        "action": "query", "format": "json", "titles": f"File:{name}", "prop": "imageinfo",
        "iiprop": "url|size|mime|extmetadata", "iiurlwidth": 1920})
    r.raise_for_status()
    page = next(iter(r.json().get("query", {}).get("pages", {}).values()), {})
    return (page.get("imageinfo") or [None])[0]


def archive_image(s: dict) -> tuple[Image.Image | None, dict]:
    names: list[str] = [s["file"]] if s.get("file") else []
    extra: list[str] = []
    for lang in ("de", "en"):
        try:
            lead, imgs = article_images(lang, s["article"][lang])
        except (requests.RequestException, ValueError) as e:
            log(f"  {lang}wiki okunamadı: {type(e).__name__}")
            continue
        if lead:
            names.append(lead)
        extra += [n for n in imgs if any(k in n.lower() for k in s["keys"])]
    tried: list[str] = []
    small: tuple[int, Image.Image, dict] | None = None      # kapak için küçük ama referans için yeterli görsel
    for name in dict.fromkeys(n.replace("_", " ") for n in names + extra):
        if len(tried) >= 14:
            break
        if not name.lower().endswith((".jpg", ".jpeg", ".png", ".tif", ".tiff")):
            continue
        tried.append(name)
        try:
            ii = commons_info(name)
        except (requests.RequestException, ValueError) as e:
            log(f"  {name}: Commons okunamadı ({type(e).__name__})")
            continue
        if not ii:
            log(f"  {name}: Commons'ta yok")
            continue
        ok, lic = license_ok(ii.get("extmetadata", {}))
        if not ok:
            log(f"  {name}: lisans uygun değil ({lic})")
            continue
        big = max(ii.get("width", 0), ii.get("height", 0)) >= 900
        if not big:
            log(f"  {name}: küçük ({ii.get('width')}x{ii.get('height')})")
            if max(ii.get("width", 0), ii.get("height", 0)) < 400 or (small and small[0] >= ii.get("width", 0) * ii.get("height", 0)):
                continue
        try:
            r = WIKI.get(ii.get("thumburl") or ii["url"], timeout=60)
            r.raise_for_status()
            img = Image.open(io.BytesIO(r.content))
            img.load()
        except (requests.RequestException, OSError, KeyError) as e:
            log(f"  {name}: indirilemedi ({type(e).__name__})")
            continue
        info = {"file": name, "license": lic, "page": ii.get("descriptionurl", ""), "size": f"{img.width}x{img.height}"}
        if not big:
            small = (img.width * img.height, img.convert("RGB"), {**info, "small": True})
            continue
        log(f"  arşiv görseli: {name} ({lic}, {img.width}x{img.height})")
        return img.convert("RGB"), info
    if small:
        log(f"  yalnızca küçük arşiv görseli: {small[2]['file']} ({small[2]['size']}); kapakta bulanık, referans için yeterli")
        return small[1], small[2]
    return None, {"error": "uygun lisanslı görsel bulunamadı", "tried": tried}


def current_cover(video: str) -> Image.Image | None:
    for size in ("maxresdefault", "sddefault", "hqdefault"):
        try:
            r = requests.get(f"https://i.ytimg.com/vi/{video}/{size}.jpg", timeout=30)
        except requests.RequestException:
            continue
        if r.status_code == 200 and len(r.content) > 5000:
            try:
                img = Image.open(io.BytesIO(r.content))
                img.load()
                return img.convert("RGB")
            except OSError:
                continue
    return None


# --------------------------------------------------------------------------- #
# Cloudflare Workers AI
# --------------------------------------------------------------------------- #
QUOTA_OUT = False
BAD_MODELS: set[str] = set()


def list_models() -> list[str]:
    try:
        r = requests.get(f"{CF}/models/search", headers=CF_H, timeout=30,
                         params={"task": "Text-to-Image", "per_page": 100})
    except requests.RequestException as e:
        log(f"model listesi alınamadı: {type(e).__name__}")
        return []
    if not r.ok:
        log(f"model listesi HTTP {r.status_code}: {r.text[:200]}")
        return []
    return sorted({m.get("name", "") for m in r.json().get("result", []) if m.get("name")})


def _payload(model: str, prompt: str, ref: bytes | None, steps: bool) -> dict | None:
    if "flux-2" in model:
        form = {"prompt": (None, prompt), "width": (None, str(AI_W)), "height": (None, str(AI_H))}
        if steps and "dev" in model:
            form["steps"] = (None, "20")
        if ref is not None:
            form["input_image_0"] = ("ref.jpg", ref, "image/jpeg")
        return {"files": form}
    if ref is not None:
        return None                                    # referans almayan model
    if "flux-1-schnell" in model:
        return {"json": {"prompt": prompt[:2000], "steps": 8}}
    return {"json": {"prompt": prompt[:2000], "width": AI_W, "height": AI_H}}


def cf_run(model: str, prompt: str, ref: bytes | None) -> tuple[Image.Image | None, str]:
    global QUOTA_OUT
    for steps in (True, False):
        kw = _payload(model, prompt, ref, steps)
        if kw is None:
            return None, "referans görsel almıyor"
        t0 = time.monotonic()
        try:
            r = requests.post(f"{CF}/run/{model}", headers=CF_H, timeout=240, **kw)
        except requests.RequestException as e:
            return None, type(e).__name__
        dt = time.monotonic() - t0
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
                return img.convert("RGB"), f"{dt:.0f} sn"
            except OSError:
                return None, "görsel okunamadı"
        body = " ".join(r.text.split())[:300]
        low = body.lower()
        if r.status_code == 429 or "neuron" in low or "daily" in low or "quota" in low:
            QUOTA_OUT = True
            return None, f"kota: HTTP {r.status_code} {body}"
        if r.status_code == 400 and steps and "steps" in low:
            continue                                   # adım alanını kabul etmiyor: bir kez onsuz dene
        return None, f"HTTP {r.status_code} {body}"
    return None, "başarısız"


def generate(prompt: str, ref_img: Image.Image | None, models: list[str]) -> tuple[Image.Image | None, dict]:
    ref = None
    if ref_img is not None:
        small = ref_img.copy()
        small.thumbnail((REF_MAX, REF_MAX), Image.Resampling.LANCZOS)
        buf = io.BytesIO()
        small.save(buf, "JPEG", quality=92)
        ref = buf.getvalue()
    errors = []
    for model in models:
        if QUOTA_OUT:
            errors.append("Cloudflare günlük ücretsiz kotası doldu")
            break
        if model in BAD_MODELS:
            continue
        img, note = cf_run(model, prompt, ref)
        log(f"    {model}: {'tamam ' + note if img else note}")
        if img is not None:
            return img, {"model": model, "time": note}
        errors.append(f"{model.split('/')[-1]}: {note[:120]}")
        if note.startswith(("HTTP 400", "HTTP 404")) and ("model" in note.lower() or "not found" in note.lower()
                                                          or "no route" in note.lower()):
            BAD_MODELS.add(model)
    return None, {"error": "; ".join(errors) or "uygun model yok"}


# --------------------------------------------------------------------------- #
# Kapaklar ve karşılaştırma tablosu
# --------------------------------------------------------------------------- #
def font(size: int) -> ImageFont.FreeTypeFont:
    for p in ("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf", *map(str, config.THUMB_FONT_CANDIDATES)):
        if Path(p).is_file():
            return ImageFont.truetype(p, size)
    return ImageFont.load_default()


def blank(reason: str) -> Image.Image:
    img = Image.new("RGB", (thumbnail.W, thumbnail.H), (38, 38, 42))
    d = ImageDraw.Draw(img)
    d.text((60, 60), "üretilemedi", font=font(64), fill=(230, 230, 230))
    for i, line in enumerate(textwrap.wrap(reason, 46)[:8]):
        d.text((60, 170 + i * 56), line, font=font(40), fill=(190, 190, 190))
    return img


def sheet(rows: list[tuple[str, list[Image.Image]]], out: Path) -> None:
    cols = ["Şu anki kapak", "1 · Gerçek arşiv", "2 · Gerçek görsele dayalı YZ", "3 · Tamamen YZ"]
    gap, head, band = 10, 46, 40
    w = len(cols) * CELL_W + (len(cols) + 1) * gap
    h = head + len(rows) * (band + CELL_H + gap) + gap
    canvas = Image.new("RGB", (w, h), (16, 16, 18))
    d = ImageDraw.Draw(canvas)
    f, fr = font(24), font(24)
    for i, c in enumerate(cols):
        d.text((gap + i * (CELL_W + gap) + 8, 12), c, font=f, fill=(255, 214, 0))
    y = head
    for title, cells in rows:
        d.text((gap + 8, y + 8), title, font=fr, fill=(255, 255, 255))
        y += band
        for i, img in enumerate(cells):
            canvas.paste(img.resize((CELL_W, CELL_H), Image.Resampling.LANCZOS), (gap + i * (CELL_W + gap), y))
        y += CELL_H + gap
    canvas.save(out, "JPEG", quality=86, optimize=True)


def main() -> int:
    OUT.mkdir(exist_ok=True)
    if not (config.CF_ACCOUNT_ID and config.CF_API_TOKEN):
        log("::warning::Cloudflare anahtarları yok; yapay zekâ sütunları boş kalacak.")
    listed = list_models() if config.CF_ACCOUNT_ID and config.CF_API_TOKEN else []
    REPORT["models"] = listed
    log(f"Workers AI metinden görsel modelleri ({len(listed)}): {', '.join(listed) or '-'}")
    ref_models = [m for m in REF_MODELS if not listed or m in listed]
    txt_models = [m for m in TXT_MODELS if not listed or m in listed]
    log(f"referanslı sıra: {ref_models}\nreferanssız sıra: {txt_models}")

    only = os.environ.get("ONLY", "").strip()
    subjects = [s for s in SUBJECTS if not only or s["key"] == only]
    covers: dict[str, dict[str, Image.Image]] = {}
    archive: dict[str, Image.Image | None] = {}
    for s in subjects:
        log(f"== {s['name']}")
        rep = REPORT["subjects"].setdefault(s["key"], {"headline": s["headline"], "year": s["year"]})
        cur = current_cover(s["video"])
        rep["current"] = "ok" if cur else "alınamadı"
        img, info = archive_image(s)
        rep["archive"] = info
        archive[s["key"]] = img
        covers[s["key"]] = {"0": cur or blank("şu anki kapak alınamadı")}
        if img is not None:
            p = OUT / f"{s['key']}_1.jpg"
            thumbnail.build_thumbnail(img, s["headline"], 0, s["tag"], p, seed=7, year=s["year"] or None)
            covers[s["key"]]["1"] = Image.open(p).convert("RGB")
        else:
            covers[s["key"]]["1"] = blank(info.get("error", "arşiv görseli yok"))

    # Sıra: kota biterse önce her konunun referanslı kapağı ve Paganini'nin tam YZ kapağı elde olsun.
    jobs = [("paganini", "2"), ("paganini", "3"), ("flick", "2"), ("pearl", "2"), ("flick", "3"), ("pearl", "3")]
    by_key = {s["key"]: s for s in subjects}
    for key, kind in [j for j in jobs if j[0] in by_key]:
        s, rep = by_key[key], REPORT["subjects"][key]
        log(f"== {s['name']} · {'gerçek görsele dayalı' if kind == '2' else 'tamamen'} YZ")
        if not (config.CF_ACCOUNT_ID and config.CF_API_TOKEN):
            img, info = None, {"error": "Cloudflare anahtarı yok"}
        elif kind == "2" and archive[key] is None:
            img, info = None, {"error": "referans için gerçek görsel yok"}
        elif kind == "2":
            img, info = generate(s["ref"], archive[key], ref_models)
        else:
            img, info = generate(s["txt"], None, txt_models)
        rep["ai_ref" if kind == "2" else "ai_txt"] = info
        if img is not None:
            img.save(OUT / f"{key}_{kind}_raw.jpg", "JPEG", quality=90)
            p = OUT / f"{key}_{kind}.jpg"
            thumbnail.build_thumbnail(img, s["headline"], 0, s["tag"], p, seed=7, year=s["year"] or None)
            covers[key][kind] = Image.open(p).convert("RGB")
        else:
            covers[key][kind] = blank(info.get("error", "üretilemedi"))

    rows = [(f"{s['name']} — {s['headline']}", [covers[s["key"]][k] for k in "0123"]) for s in subjects]
    sheet(rows, OUT / "sheet.jpg")
    for s in subjects:
        for k in "123":
            p = OUT / f"{s['key']}_{k}.jpg"
            if p.exists():
                Image.open(p).convert("RGB").resize((960, 540), Image.Resampling.LANCZOS).save(
                    OUT / f"view_{s['key']}_{k}.jpg", "JPEG", quality=84, optimize=True)
    log("== RAPOR\n" + json.dumps(REPORT, ensure_ascii=False, indent=1))
    for p in [OUT / "sheet.jpg", *sorted(OUT.glob("view_*.jpg"))]:
        b = base64.b64encode(p.read_bytes()).decode()
        parts = [b[i:i + 3000] for i in range(0, len(b), 3000)]
        for i, part in enumerate(parts):
            print(f"IMGPART {p.name} {i} {len(parts)} {part}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
