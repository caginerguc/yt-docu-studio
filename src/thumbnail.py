"""Vor der Realität — Thumbnail kompozitörü (Pillow + numpy, tamamen ücretsiz/offline).

Neden AI'dan metin istemiyoruz: Flux yazıyı tutarsız çizer, umlaut'ları bozar.
Arka planı AI/arşiv görseli sağlar; başlığı, rengi, vinyeti ve ışığı burada kendimiz basarız:

  1. Kırp + renk derecelendirme (shadow/highlight tonlama)
  2. Odak noktasına spot ışık + kenar karartma (vignette)
  3. Metin okunurlüğü için alt/sol gradyan
  4. Otomatik sığdırılan dev başlık (kalın kontur + gölge, son kelime vurgulu)
  5. Etiket bandı + marka damgası + ince film greni
  6. 3 varyant (renk / yerleşim) — YouTube'a en iyisi yüklenir
  7. Portre düzeni (20.12.2026): dikey arşiv portresi kırpılmaz; yüz sağda büyük, solda koyu zemin ve yazı.
     Yazının altında açılış kartının yılı (src/packaging.thumb_year_tag).
"""
from __future__ import annotations

import argparse
import itertools
import logging
import re
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageEnhance, ImageFilter, ImageFont, ImageOps

from src import config

log = logging.getLogger("makrokontext.thumbnail")

W, H = config.THUMB_W, config.THUMB_H

BRAND_RED = (196, 18, 28)                                # kanal kırmızısı (banner/profil ile uyumlu)
PALETTES = (
    {"fill": (255, 214, 0),   "accent": BRAND_RED, "tint": (255, 150, 40)},    # sarı + kırmızı kutu (yüklenen)
    {"fill": (255, 255, 255), "accent": BRAND_RED, "tint": (255, 170, 90)},    # beyaz + kırmızı kutu
    {"fill": (240, 228, 200), "accent": BRAND_RED, "tint": (230, 180, 120)},   # kağıt beji + kırmızı kutu
)
ZOOM = 1.12            # nesneyi büyütmek için odak noktasına doğru hafif yakınlaştırma
PORTRAIT_BAND = 0.56   # portrenin üstten bu kadarı (baş ve omuzlar) kapağın tam yüksekliğine yayılır: yüz büyük görünür
PORTRAIT_TOP = 0.03    # portrenin üstünden kırpılan pay (görsel yüksekliğine oranla)
PORTRAIT_MAX_W = 0.52  # portre en çok kapağın bu kadarını kaplar; daha genişse yanlardan eşit kırpılır (yazıya yer)
PORTRAIT_TEXT_OVER = 0.14  # yazı, portrenin zemine karışan sol kenarına bu oranda taşabilir (yazı daha büyük olur)
GLARE_LEVEL = 0.72     # portrede bundan parlak (0-1) pikseller kontrast ve spot ışıktan sonra bembeyaz olur
GLARE_FROM, GLARE_FULL = 0.12, 0.45   # yüz çevresinde böyle piksellerin payı: ilkinden sonra kontrast ve ışık azalır
PERSON_NOTE = b"person"
AI_TEXT_W = 0.54  # yapay zekâ kapağında yazı en çok bu genişlikte: sağ yarıdaki konu açıkta kalır
FACE_VIVID = 0.3  # kişili yapay zekâ kapağında canlı işlemenin payı: tamamı yüzü bembeyaz yapıyordu (27.12.2026)
AI_GRAIN = 2.0    # yapay zekâ kapağında çok hafif kumlanma (arşiv görselinde 4.5 ve keskinleştirme)
# (odak x, odak y, yerleşim, max metin genişliği oranı, max metin yüksekliği oranı)
LAYOUTS = (
    (0.64, 0.40, "left",   0.62, 0.50),
    (0.50, 0.38, "center", 0.92, 0.40),
    (0.68, 0.46, "left",   0.58, 0.58),
)


# --------------------------------------------------------------------------- #
# Yardımcılar
# --------------------------------------------------------------------------- #
def find_font_path() -> Path | None:
    for p in config.THUMB_FONT_CANDIDATES:
        if Path(p).is_file():
            return Path(p)
    return None


def load_font(size: int, path: Path | None = None) -> ImageFont.FreeTypeFont:
    path = path or find_font_path()
    if path:
        return ImageFont.truetype(str(path), size)
    return ImageFont.load_default(size=size)


def sanitize_headline(text: str, max_words: int = 3, max_chars: int = 20) -> str:
    """'VERBOTENE AKTE: Was das FBI ...' -> 'VERBOTENE AKTE' (ilk 2-4 kelime, büyük harf)."""
    head = text.split(":")[0]
    head = re.sub(r"[^\w\s?!.,\-ÄÖÜäöüß°%€]", "", head, flags=re.UNICODE)
    words = head.upper().split()[:max_words]
    out = " ".join(words)
    while len(out) > max_chars and len(words) > 1:
        words.pop()
        out = " ".join(words)
    return out or "GEHEIMAKTE"


def _cover_resize(img: Image.Image, focus: tuple[float, float], zoom: float = ZOOM) -> Image.Image:
    img = img.convert("RGB")
    scale = max(W / img.width, H / img.height) * zoom
    nw, nh = max(W, round(img.width * scale)), max(H, round(img.height * scale))
    img = img.resize((nw, nh), Image.Resampling.LANCZOS)
    left = int(min(max(focus[0] * nw - W / 2, 0), nw - W))
    top = int(min(max(focus[1] * nh - H / 2, 0), nh - H))
    return img.crop((left, top, left + W, top + H))


def is_portrait(img: Image.Image) -> bool:
    """Dikey ya da kareye yakın görsel: 16:9'a kırpılınca yüz kesilir, portre düzeniyle yerleştirilir."""
    return img.height >= img.width * 0.95


def portrait_canvas(img: Image.Image) -> tuple[Image.Image, tuple[float, float], int]:
    """Portre düzeni: aynı görselin bulanık ve koyu hali zemin; portrenin üst kısmı (baş ve omuzlar) kapak
    yüksekliğinde sağa yaslı, sol kenarı zemine yumuşakça karışır. Yüz tespiti yok: portrelerde baş üst yarıdadır.
    (tuval, yüzün odak noktası, portrenin sol kenarı x)"""
    img = img.convert("RGB")
    bg = _cover_resize(img, (0.5, 0.35)).filter(ImageFilter.GaussianBlur(28))
    bg = ImageEnhance.Brightness(bg).enhance(0.32)
    top = round(img.height * PORTRAIT_TOP)
    band = img.crop((0, top, img.width, min(img.height, top + round(img.height * PORTRAIT_BAND))))
    ph, pw, maxw = H, round(band.width * H / band.height), round(W * PORTRAIT_MAX_W)
    if pw > maxw:                                  # yüz çoğunlukla ortada: yanlardan eşit kırp
        keep = round(band.width * maxw / pw)
        off = (band.width - keep) // 2
        band, pw = band.crop((off, 0, off + keep, band.height)), maxw
    fg = ImageOps.autocontrast(band.resize((pw, ph), Image.Resampling.LANCZOS), cutoff=1)   # soluk kalem çizimi
    x, y = W - pw, 0
    mask = np.ones((ph, pw), np.float32)
    edge = max(2, round(pw * 0.24))
    mask[:, :edge] *= (np.linspace(0, 1, edge, dtype=np.float32) ** 1.4)[None, :]
    bg.paste(fg, (x, y), Image.fromarray((mask * 255).astype(np.uint8)))
    focus = ((x + pw * 0.5) / W, 0.42)
    return bg, focus, x


def compose_base(img: Image.Image, focus: tuple[float, float]) -> tuple[Image.Image, tuple[float, float], int]:
    """Kapağın görsel katmanı: portreyse portre düzeni, değilse odak noktasına göre 16:9 kırpma.
    (görsel, odak, yazı için serbest genişlik x)"""
    if config.THUMB_PORTRAIT and is_portrait(img):
        return portrait_canvas(img)
    return _cover_resize(img, focus), focus, W


def procedural_background(seed: int = 0) -> Image.Image:
    """Test/demo için duman dokulu karanlık arka plan + silüet (gerçek akışta AI görseli gelir)."""
    rng = np.random.default_rng(seed)
    base = np.zeros((H, W), np.float32)
    for s, amp in ((6, 0.5), (12, 0.3), (24, 0.2)):
        small = rng.random((s * 9 // 16 + 2, s + 2)).astype(np.float32)
        im = Image.fromarray((small * 255).astype(np.uint8)).resize((W, H), Image.Resampling.BICUBIC)
        base += amp * np.asarray(im, np.float32) / 255
    base = (base - base.min()) / (base.max() - base.min() + 1e-6)
    yy, xx = np.mgrid[0:H, 0:W].astype(np.float32)
    head = (((xx - 0.66 * W) / (0.085 * W)) ** 2 + ((yy - 0.36 * H) / (0.17 * H)) ** 2) < 1
    body = (((xx - 0.66 * W) / (0.20 * W)) ** 2 + ((yy - 0.82 * H) / (0.34 * H)) ** 2) < 1
    img = np.stack([base * 90 + 14, base * 75 + 16, base * 95 + 26], axis=-1)
    img[head | body] *= 0.22
    return Image.fromarray(np.clip(img, 0, 255).astype(np.uint8))


# --------------------------------------------------------------------------- #
# Görüntü işleme (numpy)
# --------------------------------------------------------------------------- #
def _glare(img: Image.Image, focus: tuple[float, float]) -> float:
    """Yüz çevresinin ne kadarı bembeyaz olacak (0: sorun yok, 1: büyük kısmı). Gravür ve kalem çizimlerinde kontrast
    ve spot ışık yüzü beyaz bir lekeye çeviriyordu (22.12.2026 denemesi)."""
    lum = np.asarray(img.convert("L"), np.float32) / 255
    x, y = int(focus[0] * W), int(focus[1] * H)
    face = lum[max(0, y - H // 4):y + H // 4, max(0, x - W // 8):x + W // 8]
    return float(np.clip(((face > GLARE_LEVEL).mean() - GLARE_FROM) / (GLARE_FULL - GLARE_FROM), 0, 1))


def _process_base(img: Image.Image, palette: dict, focus: tuple[float, float], layout: str,
                  portrait: bool = False) -> Image.Image:
    img = ImageOps.autocontrast(img, cutoff=1)
    glare = _glare(img, focus) if portrait else 0.0
    img = ImageEnhance.Contrast(img).enhance(1.25 - 0.20 * glare)
    if glare:                          # orta tonları koyult: yüz hatları ve kâğıt dokusu görünür kalır
        img = img.point([round(255 * (v / 255) ** (1 + 0.75 * glare)) for v in range(256)] * 3)
    img = ImageEnhance.Color(img).enhance(1.10)
    img = ImageEnhance.Brightness(img).enhance(1.0)
    arr = np.asarray(img, dtype=np.float32)

    # split-toning: gölgeler soğuk lacivert, vurgular palet tonu
    lum = arr.mean(axis=2, keepdims=True) / 255.0
    shadow = np.array([10, 16, 38], dtype=np.float32)
    tint = np.array(palette["tint"], dtype=np.float32)
    arr = arr * (1 - 0.12 * (1 - lum)) + shadow * 0.12 * (1 - lum)
    arr = arr + (tint - 128.0) * 0.10 * lum

    yy, xx = np.mgrid[0:H, 0:W].astype(np.float32)
    fx, fy = focus[0] * W, focus[1] * H

    # odak noktasına spot ışık
    sigma = 0.28 * W
    spot = np.exp(-(((xx - fx) ** 2) + ((yy - fy) ** 2)) / (2 * sigma**2))[..., None]
    spot = spot * (1 - glare)                                     # zaten açık portreye ışık eklenmez
    arr = arr * (1 + 0.30 * spot) + spot * (tint * 0.15)          # nesneyi aydınlat (pozlama + sıcak ışık)

    # vignette
    r = np.sqrt(((xx - W / 2) / (W / 2)) ** 2 + ((yy - H / 2) / (H / 2)) ** 2)
    vig = 1 - 0.35 * np.clip((r - 0.5) / 0.9, 0, 1) ** 1.6
    arr = arr * vig[..., None]

    # metin okunurluğu: alttan ve (sol yerleşimde) soldan gradyan
    ramp = np.clip((yy - H * 0.40) / (H * 0.60), 0, 1) ** 1.4
    dark = 0.70 * ramp
    if layout == "left":
        dark = np.maximum(dark, 0.55 * np.clip(1 - xx / (W * 0.62), 0, 1) ** 1.3)
    arr = arr * (1 - dark[..., None])

    return Image.fromarray(np.clip(arr, 0, 255).astype(np.uint8)).convert("RGBA")


def colorfulness(img: Image.Image) -> float:
    """Renk canlılığı (Hasler/Süsstrunk): 0 gri; 24.12.2026 denemesinde soluk çizim 8, canlı çizimler 20-50."""
    a = np.asarray(img.convert("RGB").resize((320, 180)), np.float32)
    rg, yb = a[..., 0] - a[..., 1], (a[..., 0] + a[..., 1]) / 2 - a[..., 2]
    return float(np.hypot(rg.std(), yb.std()) + 0.3 * np.hypot(rg.mean(), yb.mean()))


def vivid(img: Image.Image, box: tuple[float, float, float, float] = (0.5, 0.15, 1.0, 0.9)) -> Image.Image:
    """Yapay zekâ kapağının canlı işlemesi (24.12.2026, kanal sahibi: "renkler daha canlı … tıklamayı teşvik ediyor"):
    konunun durduğu alan (box: sol, üst, sağ, alt) karanlıksa aydınlanır, kontrast ve renk güçlenir. Sarı ton ve sert
    kenar keskinleştirme yok: onlar gerçekçi çizimi yapay gösteriyordu."""
    img = ImageOps.autocontrast(img.convert("RGB"), cutoff=(0.5, 0.5), preserve_tone=True)
    a = np.asarray(img, np.float32) / 255
    weights = np.array([0.299, 0.587, 0.114], np.float32)
    lum, (h, w) = a @ weights, a.shape[:2]
    subject = lum[int(h * box[1]):int(h * box[3]), int(w * box[0]):int(w * box[2])]
    bright = float(np.clip(np.percentile(subject, 75), 0.02, 0.98))
    tone = lum ** float(np.clip(np.log(0.56) / np.log(bright), 0.55, 1.0))      # karanlık konu aydınlanır
    tone = np.clip(tone - 0.08 * np.sin(2 * np.pi * tone), 0, 1)                # kontrast (S eğrisi)
    a = np.clip(a * (tone / np.maximum(lum, 1e-3))[..., None], 0, 1)
    lum = (a @ weights)[..., None]
    pale = 1 - (a.max(axis=2, keepdims=True) - a.min(axis=2, keepdims=True))    # soluk renk daha çok canlanır
    lit = np.clip((lum - 0.05) / 0.20, 0, 1)                                    # koyu gölgede renk lekesi çıkmasın
    a = np.clip(lum + (a - lum) * (1 + 0.55 * pale * lit), 0, 1)
    out = Image.fromarray((a * 255).astype(np.uint8))
    return out.filter(ImageFilter.UnsharpMask(radius=round(w / 53), percent=32, threshold=2))


def shows_person(img: Image.Image) -> bool:
    """Kapak görselinde merkezdeki kişi mi çizildi? ai_cover dosyaya not düşer (JPEG açıklaması)."""
    return img.info.get("comment") == PERSON_NOTE


def _vivid_base(img: Image.Image, layout: str, person: bool = False) -> Image.Image:
    """Canlı işleme + yalnızca yazının arkasında karartma (solda ve sol altta; ortalı yerleşimde altta)."""
    bright = vivid(img)
    arr = np.asarray(Image.blend(img.convert("RGB"), bright, FACE_VIVID) if person else bright, dtype=np.float32)
    yy, xx = np.mgrid[0:H, 0:W].astype(np.float32)
    dark = 0.45 * np.clip((yy - H * 0.45) / (H * 0.55), 0, 1) ** 1.4
    if layout == "left":
        dark = dark * np.clip(1.15 - 1.1 * xx / W, 0, 1)
        dark = np.maximum(dark, 0.40 * np.clip(1 - xx / (W * 0.62), 0, 1) ** 1.3)
    arr = arr * (1 - dark[..., None])
    return Image.fromarray(np.clip(arr, 0, 255).astype(np.uint8)).convert("RGBA")


def _grain_and_sharpen(img: Image.Image, seed: int, ai: bool = False) -> Image.Image:
    rng = np.random.default_rng(seed)
    arr = np.asarray(img.convert("RGB"), dtype=np.float32)
    arr = arr + rng.normal(0, AI_GRAIN if ai else 4.5, (H, W, 1)).astype(np.float32)
    out = Image.fromarray(np.clip(arr, 0, 255).astype(np.uint8))
    if ai:
        return out
    out = out.filter(ImageFilter.UnsharpMask(radius=10, percent=35, threshold=2))   # netlik: nesne öne çıkar
    return out.filter(ImageFilter.UnsharpMask(radius=1.2, percent=60, threshold=3))


# --------------------------------------------------------------------------- #
# Metin: otomatik sığdırma ve çizim
# --------------------------------------------------------------------------- #
def _partitions(words: list[str], n: int):
    for cuts in itertools.combinations(range(1, len(words)), n - 1):
        idx = (0, *cuts, len(words))
        yield [words[idx[i]: idx[i + 1]] for i in range(n)]


def _metrics(font: ImageFont.FreeTypeFont, sw: int, size: int):
    top = font.getbbox("H", anchor="ls")[1]
    cap_h = -top
    pitch = int(cap_h * 1.16 + sw)
    return cap_h, pitch


def keep_units(words: list[str]) -> list[str]:
    """Sayı birimiyle aynı satırda kalır: ['280', '°C', 'GEFLUTET'] -> ['280\\u00a0°C', 'GEFLUTET']. Son sözcük vurgu
    kutusuna girdiği için iki sözcüklük yazı ('3 SPIONE') ayrı kalır."""
    out: list[str] = []
    for i, w in enumerate(words):
        if out and re.fullmatch(r"\d[\d.,]*", words[i - 1]) and i < len(words) - 1:
            out[-1] += "\u00a0" + w
        else:
            out.append(w)
    return out


def fit_headline(text: str, max_w: int, max_h: int, font_path: Path | None, max_lines: int = 3):
    """En büyük puntoyu veren satır bölümünü seçer. (satırlar, punto, stroke, cap_h, pitch)"""
    words = keep_units(text.split())
    probe = ImageDraw.Draw(Image.new("RGB", (8, 8)))
    best = None
    for n in range(1, min(max_lines, len(words)) + 1):
        for part in _partitions(words, n):
            lines = [" ".join(p) for p in part]
            lo, hi, fit = 50, 360, None
            while lo <= hi:
                size = (lo + hi) // 2
                font = load_font(size, font_path)
                sw = max(6, size // 14)
                widest = max(
                    probe.textbbox((0, 0), ln, font=font, stroke_width=sw, anchor="ls")[2]
                    - probe.textbbox((0, 0), ln, font=font, stroke_width=sw, anchor="ls")[0]
                    for ln in lines
                )
                cap_h, pitch = _metrics(font, sw, size)
                height = cap_h + (n - 1) * pitch + 2 * sw
                if widest <= max_w and height <= max_h:
                    fit = (lines, size, sw, cap_h, pitch)
                    lo = size + 1
                else:
                    hi = size - 1
            if fit and (best is None or fit[1] > best[1] or (fit[1] == best[1] and len(fit[0]) < len(best[0]))):
                best = fit
    if best is None:  # çok uzun metin: tek satır, küçük punto
        font = load_font(50, font_path)
        best = ([text], 50, 6, *_metrics(font, 6, 50))
    return best


def _draw_block(draw, lines, font, sw, cap_h, pitch, x0, y0, align, block_w, colors, dx=0, dy=0, shadow=False):
    last_line = len(lines) - 1
    for i, line in enumerate(lines):
        base_y = y0 + cap_h + i * pitch + dy
        lw = draw.textlength(line, font=font)
        x = x0 + dx if align == "left" else x0 + (block_w - lw) / 2 + dx
        words = line.split(" ")
        for j, word in enumerate(words):
            is_accent = (i == last_line and j == len(words) - 1 and len(lines) + len(words) > 2)
            if is_accent and colors["use_accent"]:
                # vurgu kelimesi: kanal kırmızısı kutu içinde beyaz yazı ("dosya damgası")
                pad = max(8, int(cap_h * 0.16))
                ww = draw.textlength(word, font=font)
                box = [x - pad, base_y - cap_h - pad, x + ww + pad, base_y + pad]
                if shadow:
                    draw.rectangle(box, fill=(0, 0, 0, 235))
                else:
                    draw.rectangle(box, fill=colors["accent"])
                    draw.text((x, base_y), word, font=font, fill=(255, 255, 255, 255), anchor="ls")
            elif shadow:
                draw.text((x, base_y), word, font=font, fill=(0, 0, 0, 235), stroke_width=sw,
                          stroke_fill=(0, 0, 0, 235), anchor="ls")
            else:
                draw.text((x, base_y), word, font=font, fill=colors["fill"], stroke_width=sw,
                          stroke_fill=(0, 0, 0, 255), anchor="ls")
            x += draw.textlength(word + " ", font=font)


# --------------------------------------------------------------------------- #
# Ana API
# --------------------------------------------------------------------------- #
def build_thumbnail(
    bg: Image.Image | Path | str,
    headline: str,
    variant: int = 0,
    tag: str | None = None,
    out_path: Path | str | None = None,
    seed: int = 0,
    year: str | None = None,
    ai: bool = False,
) -> Path:
    """ai: yapay zekâ görseli (config.COVER_VIVID açıksa); canlı işlenir, yakınlaştırılmaz, yazı dar kalır."""
    ai = ai and config.COVER_VIVID
    palette = PALETTES[variant % len(PALETTES)]
    fx, fy, layout, w_ratio, h_ratio = LAYOUTS[variant % len(LAYOUTS)]
    font_path = find_font_path()

    img = Image.open(bg) if isinstance(bg, (str, Path)) else bg
    person = shows_person(img)
    if ai:
        base, free_x = _cover_resize(img, (fx, fy), zoom=1.0), W
        w_ratio = min(w_ratio, AI_TEXT_W) if layout == "left" else w_ratio
    else:
        base, (fx, fy), free_x = compose_base(img, (fx, fy))
    if free_x < W:                     # portre sağda: yazı solda kalır, yüzün üstüne taşmaz
        layout = "left"
        w_ratio = min(w_ratio, max(0.40, (free_x + PORTRAIT_TEXT_OVER * (W - free_x) - 70) / W))
    canvas = (_vivid_base(base, layout, person) if ai else
              _process_base(base, palette, (fx, fy), layout, portrait=free_x < W))

    text = sanitize_headline(headline)
    year = (year or "").strip()
    if year:
        h_ratio = min(h_ratio, 0.46)          # yıl satırı (beyaz, yazının altında) için yer
    max_w, max_h = int(W * w_ratio * 0.94), int(H * h_ratio)          # vurgu kutusunun payı
    lines, size, sw, cap_h, pitch = fit_headline(text, max_w, max_h, font_path)
    font = load_font(size, font_path)

    probe = ImageDraw.Draw(canvas)
    yfont = ygap = yh = None
    if year:
        ysize = max(60, min(104, int(size * 0.58)))
        yfont = load_font(ysize, font_path)
        ygap = max(14, int(cap_h * 0.22))
        yh = -yfont.getbbox(year, anchor="ls")[1] + ygap + 6
    block_w = max(int(probe.textlength(ln, font=font)) + 2 * sw for ln in lines)
    block_h = cap_h + (len(lines) - 1) * pitch + 2 * sw
    total_h = block_h + (yh or 0)
    if layout == "center":
        x0 = (W - block_w) // 2
        y0 = H - total_h - 64
    else:
        x0 = 52
        y0 = H - total_h - 64 if variant % 3 == 0 else int((H - total_h) / 2) + 30

    colors = {"fill": palette["fill"] + (255,), "accent": palette["accent"] + (255,), "use_accent": True}

    # gölge katmanı (bulanık), sonra ana metin
    shadow_layer = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    _draw_block(ImageDraw.Draw(shadow_layer), lines, font, sw, cap_h, pitch, x0, y0, "left" if layout == "left" else "center",
                block_w, colors, dx=7, dy=10, shadow=True)
    canvas = Image.alpha_composite(canvas, shadow_layer.filter(ImageFilter.GaussianBlur(9)))
    draw = ImageDraw.Draw(canvas)

    _draw_block(draw, lines, font, sw, cap_h, pitch, x0, y0, "left" if layout == "left" else "center", block_w, colors)

    if year and yfont is not None:
        ycap = -yfont.getbbox(year, anchor="ls")[1]
        yy = y0 + block_h + ygap + ycap
        ysw = max(3, ysize // 16)
        yw = draw.textlength(year, font=yfont)
        yx = x0 + sw if layout == "left" else (W - yw) / 2
        draw.text((yx + 4, yy + 6), year, font=yfont, fill=(0, 0, 0, 200), stroke_width=ysw,
                  stroke_fill=(0, 0, 0, 200), anchor="ls")
        draw.text((yx, yy), year, font=yfont, fill=(255, 255, 255, 255), stroke_width=ysw,
                  stroke_fill=(0, 0, 0, 255), anchor="ls")

    # etiket bandı (üst sol)
    if tag:
        tfont = load_font(40, font_path)
        tag = tag.upper()
        tw = draw.textlength(tag, font=tfont)
        draw.rectangle([44, 38, 44 + tw + 40, 102], fill=palette["accent"] + (245,))
        draw.text((64, 70), tag, font=tfont, fill=(255, 255, 255, 255), anchor="lm")
    # Kanal adı kapakta yok: telefonda okunmuyordu, nesnenin alanını işgal ediyordu (YouTube adı zaten gösteriyor).

    final = _grain_and_sharpen(canvas, seed + variant, ai)

    out_path = Path(out_path or (config.THUMB_DIR / f"thumb_v{variant + 1}.jpg"))
    out_path.parent.mkdir(parents=True, exist_ok=True)
    for q in (93, 90, 86, 82, 76, 70):
        final.save(out_path, "JPEG", quality=q, optimize=True, progressive=True)
        if out_path.stat().st_size <= config.THUMB_MAX_BYTES:
            break
    log.info("Thumbnail yazıldı: %s (%d KB, varyant %d)", out_path.name, out_path.stat().st_size // 1024, variant + 1)
    return out_path


def build_thumbnails(
    bg: Image.Image | Path | str,
    headline: str,
    tag: str | None = None,
    out_dir: Path | str | None = None,
    variants: int | None = None,
    seed: int = 0,
    year: str | None = None,
    ai: bool = False,
) -> list[Path]:
    out_dir = Path(out_dir or config.THUMB_DIR)
    n = variants or config.THUMB_VARIANTS
    return [build_thumbnail(bg, headline, v, tag, out_dir / f"thumb_v{v + 1}.jpg", seed, year, ai)
            for v in range(n)]


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description="Thumbnail demo / manuel üretim")
    ap.add_argument("--text", default="VERBOTENE AKTE")
    ap.add_argument("--tag", default=None)
    ap.add_argument("--year", default=None)
    ap.add_argument("--bg", default=None, help="arka plan görseli (yoksa prosedürel demo)")
    ap.add_argument("--out", default=str(config.THUMB_DIR))
    ap.add_argument("--variants", type=int, default=3)
    a = ap.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    background = Image.open(a.bg) if a.bg else procedural_background(7)
    for p in build_thumbnails(background, a.text, a.tag, a.out, a.variants, year=a.year):
        print(p)
