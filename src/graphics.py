"""Kanalın kendi grafik bölümleri ("Akte" şablonu): zaman çizelgesi, kilit sayı, akte notu, karşılaştırma.

Kanal kimliği: arşiv/dosya estetiği. Koyu kâğıt dokulu zemin, kâğıt beji yazı, kanal kırmızısı vurgu, sol üstte
"VOR DER REALITÄT · AKTE n" etiketi, altta kaynak satırı. Her grafik kısa bir giriş animasyonuyla açılır, sonra
yavaşça (fark edilmeyecek kadar az) yakınlaşarak anlatım bitene kadar ekranda kalır.

İçerik yalnızca plan aşamasında doğrulanmış verilerden gelir (yıllar ve sayılar olgu listesinde geçmek zorunda,
akte notu metni olgunun kendisidir); burada hiçbir metin üretilmez, yalnızca çizilir.

Kare kare Pillow ile çizilir ve ham görüntü olarak FFmpeg'e aktarılır (çerçeve sayısı, anlatım süresine tam eşit).
"""
from __future__ import annotations

import math
import subprocess
from functools import lru_cache
from itertools import pairwise
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFilter, ImageFont

from src import config, stilbuch
from src.plan import PlanGraphic

W, H, FPS = config.VIDEO_W, config.VIDEO_H, config.FPS

BG = (17, 17, 19)
PAPER = (232, 220, 194)
PAPER_DIM = (168, 160, 142)
INK = (34, 30, 26)
RED = (179, 20, 27)
RED_BRIGHT = (214, 40, 40)
GREY = (120, 116, 108)

STAMP = stilbuch.STAMP_TEXT["de"]       # BELEGT / BEHAUPTET / UNGEKLÄRT / WIDERLEGT (videodaki damgalarla aynı)

_FONT_DIRS = (config.FONTS_DIR, Path("/usr/share/fonts/truetype/dejavu"), Path("/usr/share/fonts/truetype/liberation"))
_FONTS = {
    "head": ("Anton-Regular.ttf", "DejaVuSansCondensed-Bold.ttf", "LiberationSans-Bold.ttf", "DejaVuSans-Bold.ttf"),
    "bold": ("DejaVuSansCondensed-Bold.ttf", "LiberationSans-Bold.ttf", "DejaVuSans-Bold.ttf"),
    "body": ("DejaVuSansCondensed.ttf", "LiberationSans-Regular.ttf", "DejaVuSans.ttf"),
    "mono": ("LiberationMono-Regular.ttf", "DejaVuSansMono.ttf"),
    "mono_bold": ("LiberationMono-Bold.ttf", "DejaVuSansMono-Bold.ttf"),
}


@lru_cache(maxsize=64)
def font(kind: str, size: int) -> ImageFont.FreeTypeFont:
    for name in _FONTS[kind]:
        for d in _FONT_DIRS:
            p = d / name
            if p.exists():
                return ImageFont.truetype(str(p), size)
    return ImageFont.load_default(size)


# ----------------------------- yardımcılar ---------------------------------- #
def ease(t: float) -> float:
    """0..1 -> 0..1, yumuşak çıkış (easeOutCubic)."""
    t = min(1.0, max(0.0, t))
    return 1 - (1 - t) ** 3


def phase(t: float, start: float, dur: float) -> float:
    return ease((t - start) / dur) if dur > 0 else float(t >= start)


def wrap(draw: ImageDraw.ImageDraw, text: str, fnt, max_w: int, max_lines: int = 4) -> list[str]:
    words, lines, cur = text.split(), [], ""
    for w in words:
        trial = f"{cur} {w}".strip()
        if draw.textlength(trial, font=fnt) <= max_w or not cur:
            cur = trial
        else:
            lines.append(cur)
            cur = w
    if cur:
        lines.append(cur)
    if len(lines) > max_lines:
        lines = lines[:max_lines]
        lines[-1] = lines[-1].rstrip(".,;:") + " …"
    return lines


def fit_font(draw, text: str, kind: str, max_w: int, start: int, minimum: int, max_lines: int = 1):
    size = start
    while size > minimum:
        f = font(kind, size)
        if len(wrap(draw, text, f, max_w, 99)) <= max_lines:
            return f
        size -= 4
    return font(kind, minimum)


def spaced_text(draw, xy, text, fnt, fill, spacing=4):
    x, y = xy
    for ch in text:
        draw.text((x, y), ch, font=fnt, fill=fill)
        x += draw.textlength(ch, font=fnt) + spacing
    return x


def fmt_number(digits: str) -> str:
    """'50000' -> '50.000' (Almanca binlik ayırıcı)."""
    if not digits.isdigit() or len(digits) < 5:
        return digits
    return f"{int(digits):,}".replace(",", ".")


@lru_cache(maxsize=4)
def background(seed: int = 7) -> Image.Image:
    """Koyu, hafif kâğıt dokulu, vinyetli zemin (bir kez hesaplanır)."""
    rng = np.random.default_rng(seed)
    base = np.full((H, W, 3), BG, dtype=np.float32)
    fiber = rng.normal(0, 1, (H // 4, W // 4)).astype(np.float32)
    fiber = np.array(Image.fromarray(((fiber + 3) * 40).clip(0, 255).astype(np.uint8)).resize((W, H), Image.BICUBIC)
                     .filter(ImageFilter.GaussianBlur(2)), dtype=np.float32) / 255 - 0.47
    base += fiber[..., None] * 18
    yy, xx = np.mgrid[0:H, 0:W]
    d = np.sqrt(((xx - W * 0.45) / (W * 0.75)) ** 2 + ((yy - H * 0.45) / (H * 0.8)) ** 2)
    base *= (1.12 - 0.55 * np.clip(d, 0, 1))[..., None]
    return Image.fromarray(base.clip(0, 255).astype(np.uint8))


def paper_texture(w: int, h: int, seed: int = 3) -> Image.Image:
    rng = np.random.default_rng(seed)
    a = np.full((h, w, 3), PAPER, dtype=np.float32)
    a += rng.normal(0, 5, (h, w, 1))
    yy, xx = np.mgrid[0:h, 0:w]
    edge = np.minimum.reduce([xx, yy, w - 1 - xx, h - 1 - yy]).astype(np.float32)
    a *= (0.86 + 0.14 * np.clip(edge / 60, 0, 1))[..., None]
    return Image.fromarray(a.clip(0, 255).astype(np.uint8))


def chrome(draw: ImageDraw.ImageDraw, g: PlanGraphic, alpha: float) -> None:
    """Her grafikte aynı kanal çerçevesi: sol üst etiket + başlık, alt kaynak satırı."""
    a = int(255 * alpha)
    draw.rectangle((120, 96, 128, 150), fill=RED + (a,))
    tag = f"AKTE {g.case_no:03d}  ·  ANLAGE {g.index}" if g.case_no else f"AKTE {g.index:02d}"
    spaced_text(draw, (150, 92), f"VOR DER REALITÄT  ·  {tag}", font("bold", 26), PAPER_DIM + (a,), 3)
    if g.title:
        f = fit_font(draw, g.title.upper(), "head", W - 300, 64, 40)
        draw.text((150, 124), g.title.upper(), font=f, fill=PAPER + (a,))
    if g.source:
        draw.text((150, H - 92), f"Quelle: {g.source}", font=font("body", 24), fill=GREY + (a,))
    if g.kind != "dossier" and g.status in ("behauptet", "spekulativ", "widerlegt"):   # kesin olmayan bilgi kesin görünmesin
        label = STAMP[g.status]
        f = font("bold", 30)
        tw = int(draw.textlength(label, font=f))
        x1, y0 = W - 120, 100
        draw.rounded_rectangle((x1 - tw - 44, y0, x1, y0 + 56), radius=8, outline=RED + (a,), width=4)
        draw.text((x1 - 22 - tw, y0 + 28), label, font=f, fill=RED_BRIGHT + (a,), anchor="lm")


# ----------------------------- şablonlar ------------------------------------ #
def draw_timeline(img: Image.Image, g: PlanGraphic, t: float) -> None:
    draw = ImageDraw.Draw(img, "RGBA")
    chrome(draw, g, phase(t, 0, 0.5))
    items = g.items[:6]
    n = len(items)
    x0, x1, y = 200, W - 200, H // 2 + 40
    line_p = phase(t, 0.2, 1.2)
    draw.line((x0, y, x0 + (x1 - x0) * line_p, y), fill=PAPER_DIM, width=4)
    xs = [x0 + (x1 - x0) * (i + 0.5) / n for i in range(n)]
    slot = (x1 - x0) / n
    for i, (it, x) in enumerate(zip(items, xs)):
        p = phase(t, 0.5 + i * 0.45, 0.5)
        if p <= 0:
            continue
        last = i == n - 1
        col = RED_BRIGHT if last else PAPER
        r = 14 * p + (6 if last else 0) * p
        draw.ellipse((x - r, y - r, x + r, y + r), fill=col + (int(255 * p),), outline=BG, width=3)
        above = i % 2 == 0 or n <= 4
        yf = font("head", 72 if n <= 4 else 60)
        lf = font("body", 34 if n <= 4 else 30)
        a = int(255 * p)
        lines = wrap(draw, it.text, lf, int(slot * (0.92 if n <= 4 else 1.7)), 3)
        dy = (1 - p) * 20
        if above:
            draw.text((x, y - 44 - dy), it.key, font=yf, fill=col + (a,), anchor="ms")
            ty = y + 52 + dy
            for ln in lines:
                draw.text((x, ty), ln, font=lf, fill=PAPER_DIM + (a,), anchor="ma")
                ty += lf.size + 8
        else:
            draw.text((x, y + 108 + dy), it.key, font=yf, fill=col + (a,), anchor="ms")
            ty = y - 52 - dy - (len(lines) - 1) * (lf.size + 8)
            for ln in lines:
                draw.text((x, ty), ln, font=lf, fill=PAPER_DIM + (a,), anchor="md")
                ty += lf.size + 8


def draw_number(img: Image.Image, g: PlanGraphic, t: float) -> None:
    draw = ImageDraw.Draw(img, "RGBA")
    chrome(draw, g, phase(t, 0, 0.5))
    it = g.items[0]
    digits = it.key
    p = phase(t, 0.3, 1.6)
    if digits.isdigit() and len(digits) < 5 and not (len(digits) == 4 and digits.startswith(("1", "2"))):
        shown = str(round(int(digits) * p))          # küçük sayılar sayarak gelir (yıllar sayılmaz)
    elif digits.isdigit():
        shown = fmt_number(str(round(int(digits) * p))) if len(digits) >= 5 else digits
    else:
        shown = digits
    a = int(255 * phase(t, 0.2, 0.5))
    nf = font("head", 300)
    cx, cy = W // 2, H // 2 + 60
    draw.text((cx, cy), shown, font=nf, fill=PAPER + (a,), anchor="ms")
    unit, _, caption = it.text.partition("|")
    uf = font("bold", 56)
    ul = phase(t, 0.9, 0.8)
    if unit.strip():
        draw.text((cx, cy + 90), unit.strip().upper(), font=uf, fill=RED_BRIGHT + (int(255 * ul),), anchor="ms")
    w = 520 * ul
    draw.line((cx - w / 2, cy + 120, cx + w / 2, cy + 120), fill=RED + (int(255 * ul),), width=4)
    if caption.strip():
        cf = font("body", 38)
        cp = phase(t, 1.3, 0.7)
        ty = cy + 170
        for ln in wrap(draw, caption.strip(), cf, 1300, 2):
            draw.text((cx, ty), ln, font=cf, fill=PAPER_DIM + (int(255 * cp),), anchor="ma")
            ty += 50


def draw_dossier(img: Image.Image, g: PlanGraphic, t: float) -> None:
    draw = ImageDraw.Draw(img, "RGBA")
    chrome(draw, g, phase(t, 0, 0.5))
    it = g.items[0]
    cw, ch = 1180, 560
    p = phase(t, 0.1, 0.7)
    cx, cy = W // 2, H // 2 + 50
    card = paper_texture(cw, ch).convert("RGBA")
    cd = ImageDraw.Draw(card)
    spaced_text(cd, (60, 44), (g.label or "AKTENNOTIZ").upper(), font("mono_bold", 30), INK, 6)
    cd.line((60, 92, cw - 60, 92), fill=INK, width=2)
    tf = font("mono", 40)
    lines = wrap(cd, it.text, tf, cw - 140, 6)
    total = sum(len(ln) for ln in lines)
    shown = int(total * phase(t, 0.6, max(1.2, total / 45)))
    ty = 130
    for ln in lines:
        if shown <= 0:
            break
        cd.text((70, ty), ln[:shown], font=tf, fill=INK)
        shown -= len(ln)
        ty += 58
    ref = (f"Az. VdR-{g.case_no:03d}/{g.index}" if g.case_no else f"Az. VdR-{g.index:02d}") + (f" / {', '.join(g.fact_ids[:3])}" if g.fact_ids else "")
    cd.text((60, ch - 56), ref, font=font("mono", 24), fill=(90, 82, 70))
    card = card.rotate(-1.2 + 1.2 * p, resample=Image.BICUBIC, expand=True)
    card.putalpha(card.getchannel("A").point(lambda v: int(v * p)))
    img.paste(card, (cx - card.width // 2, int(cy - card.height // 2 + (1 - p) * 40)), card)
    # damga: metin yazıldıktan sonra "basılır"
    sp = phase(t, 0.6 + max(1.2, total / 45) + 0.2, 0.25)
    if sp > 0:
        label = STAMP.get(g.status, "BELEGT")
        sf = font("head", 78)
        tw = int(draw.textlength(label, font=sf)) + 80
        st = Image.new("RGBA", (tw, 126), (0, 0, 0, 0))
        sd = ImageDraw.Draw(st)
        sd.rounded_rectangle((6, 6, tw - 6, 120), radius=12, outline=RED + (225,), width=7)
        sd.text((tw // 2, 66), label, font=sf, fill=RED + (225,), anchor="mm")
        scale = 1.5 - 0.5 * sp           # büyükten küçülerek "basılır"
        st = st.resize((int(st.width * scale), int(st.height * scale)), Image.BICUBIC).rotate(-9, expand=True,
                                                                                            resample=Image.BICUBIC)
        st.putalpha(st.getchannel("A").point(lambda v: int(v * min(1.0, sp * 1.4))))
        sx = cx + cw // 2 - st.width - 50          # kartın sağ alt köşesine, kenardan taşmadan
        sy = cy + ch // 2 - st.height - 70
        img.paste(st, (sx, sy), st)


def draw_versus(img: Image.Image, g: PlanGraphic, t: float) -> None:
    draw = ImageDraw.Draw(img, "RGBA")
    chrome(draw, g, phase(t, 0, 0.5))
    left, right = g.items[0], g.items[1]
    mid = W // 2
    draw.line((mid, 300, mid, 300 + 560 * phase(t, 0.2, 0.8)), fill=PAPER_DIM + (160,), width=3)
    for col, it, p, color in ((0, left, phase(t, 0.4, 0.6), PAPER_DIM), (1, right, phase(t, 1.6, 0.6), RED_BRIGHT)):
        if p <= 0:
            continue
        x = 190 if col == 0 else mid + 110
        a = int(255 * p)
        hf = font("bold", 46)
        draw.text((x, 330 - (1 - p) * 16), it.key.upper(), font=hf, fill=color + (a,))
        draw.line((x, 396, x + 160 * p, 396), fill=color + (a,), width=5)
        bf = font("body", 44)
        ty = 440
        for ln in wrap(draw, it.text, bf, mid - 300, 6):
            draw.text((x, ty + (1 - p) * 16), ln, font=bf, fill=PAPER + (a,))
            ty += 60


# ----------------------------- harita --------------------------------------- #
MAP_ZOOM_FROM = 1.8        # harita bu kadar uzaktan başlar ve hedef görünüme yaklaşır
LAND = (44, 41, 37)
LAND_HI = (78, 38, 35)     # anlatılan yerlerin bulunduğu ülke(ler)
BORDER = (104, 98, 86)
GRID = (36, 35, 34)


def _places(g: PlanGraphic) -> list[tuple[str, float, float]]:
    out = []
    for it in g.items:
        try:
            lat, lon = (float(v) for v in it.text.split(","))
        except ValueError:
            continue
        out.append((it.key, lat, lon))
    return out


def map_view(g: PlanGraphic):
    from src.geo import fit_view
    return fit_view([(lat, lon) for _, lat, lon in _places(g)])


@lru_cache(maxsize=4)
def _map_base(view, highlight: tuple[str, ...]) -> Image.Image:
    """Başlangıç (uzak) görünümünün tamamını kapsayan, son görünümde tam çözünürlük veren harita zemini."""
    from src.geo import countries
    big = view.scaled(MAP_ZOOM_FROM)
    bw, bh = int(W * MAP_ZOOM_FROM), int(H * MAP_ZOOM_FROM)
    img = background().resize((bw, bh), Image.BICUBIC)
    draw = ImageDraw.Draw(img)
    cos = max(0.2, math.cos(math.radians(view.lat)))
    half_lon = big.span / cos / 2 + 2
    half_lat = big.span * bh / bw / 2 + 2
    lo0, lo1, la0, la1 = view.lon - half_lon, view.lon + half_lon, view.lat - half_lat, view.lat + half_lat
    step = next((s for s in (0.5, 1, 2, 5, 10, 15, 30) if s >= big.span / 9), 30)
    k = math.floor(lo0 / step) * step
    while k <= lo1:
        x, _ = big.project(k, view.lat, bw, bh)
        draw.line((x, 0, x, bh), fill=GRID, width=2)
        k += step
    k = math.floor(la0 / step) * step
    while k <= la1:
        _, y = big.project(view.lon, k, bw, bh)
        draw.line((0, y, bw, y), fill=GRID, width=2)
        k += step
    width = 3 if big.span < 40 else 2
    for c in countries():
        x0, y0, x1, y1 = c.bbox
        if y1 < la0 or y0 > la1:
            continue
        for shift in (0, 360, -360):        # görünüm 180. boylama yakınsa ülkenin kaydırılmış kopyası da çizilir
            if x1 + shift < lo0 or x0 + shift > lo1:
                continue
            fill = LAND_HI if c.name in highlight else LAND
            rings = [[big.project(lon + shift, lat, bw, bh) for lon, lat in ring] for ring in c.rings]
            for pts in rings:
                if len(pts) > 2:
                    draw.polygon(pts, fill=fill)
            for pts in rings:
                if len(pts) > 2:
                    draw.line(pts + [pts[0]], fill=BORDER, width=width, joint="curve")
    return img


@lru_cache(maxsize=1)
def _legibility() -> Image.Image:
    """Başlık ve kaynak satırı harita üzerinde okunsun diye üstte ve altta koyu geçiş."""
    a = np.zeros((H, 1), dtype=np.float32)
    y = np.arange(H, dtype=np.float32)[:, None]
    a = np.maximum(np.clip(1 - y / 300, 0, 1) * 0.85, np.clip((y - (H - 170)) / 170, 0, 1) * 0.8)
    alpha = (a * 255).astype(np.uint8).repeat(W, axis=1)
    over = Image.new("RGBA", (W, H), BG + (0,))
    over.putalpha(Image.fromarray(alpha))
    return over


def _coord_label(lat: float, lon: float) -> str:
    return f"{abs(lat):.2f}° {'N' if lat >= 0 else 'S'}  ·  {abs(lon):.2f}° {'O' if lon >= 0 else 'W'}"


def _label_boxes(draw, places, pts, lf, cf, connect: bool = False) -> list[tuple[float, float, float, float]]:
    """Etiket kutuları: noktanın sağı/solu/üstü/altı denenir; ekrandan taşmayan, başka bir kutuyla veya noktayla
    çakışmayan ilk konum seçilir (hiçbiri uymazsa en az çakışan)."""
    placed: list[tuple[float, float, float, float]] = []
    safe = (90, 200, W - 90, H - 120)        # başlık ve kaynak satırının altında kalan alan

    def overlap(a, b) -> float:
        return max(0.0, min(a[2], b[2]) - max(a[0], b[0])) * max(0.0, min(a[3], b[3]) - max(a[1], b[1]))

    route = []                                  # rota çizgisi de kapatılmasın: üzerinden örnek noktalar
    if connect:
        for (x0, y0), (x1, y1) in pairwise(pts):
            n = max(1, int(math.hypot(x1 - x0, y1 - y0) / 30))
            route += [(x0 + (x1 - x0) * k / n, y0 + (y1 - y0) * k / n) for k in range(n + 1)]
    for (label, lat, lon), (x, y) in zip(places, pts):
        tw = max(draw.textlength(label, font=lf), draw.textlength(_coord_label(lat, lon), font=cf)) + 40
        th = 96
        cands = [(x + 30, y - th / 2), (x - 30 - tw, y - th / 2), (x - tw / 2, y - 40 - th), (x - tw / 2, y + 40),
                 (x + 30, y - th - 30), (x + 30, y + 30), (x - 30 - tw, y - th - 30), (x - 30 - tw, y + 30)]
        best, best_cost = None, None
        for bx, by in cands:
            box = (bx, by, bx + tw, by + th)
            cost = sum(overlap(box, b) for b in placed)
            cost += sum(overlap(box, (px - 16, py - 16, px + 16, py + 16)) * 50 for px, py in pts)
            cost += sum(overlap(box, (px - 6, py - 6, px + 6, py + 6)) * 20 for px, py in route)
            out = max(0, safe[0] - box[0]) + max(0, box[2] - safe[2]) + max(0, safe[1] - box[1]) + max(0, box[3] - safe[3])
            cost += out * 400
            if best_cost is None or cost < best_cost:
                best, best_cost = box, cost
            if cost == 0:
                break
        placed.append(best)
    return placed


def draw_map(img: Image.Image, g: PlanGraphic, t: float) -> None:
    from src.geo import country_at
    places = _places(g)
    view = map_view(g)
    hi = tuple(sorted({c for _, lat, lon in places if (c := country_at(lon, lat))}))
    base = _map_base(view, hi)
    zin = ease(t / 2.6)
    z = MAP_ZOOM_FROM - (MAP_ZOOM_FROM - 1) * zin
    bw, bh = base.size
    cw, ch = bw * z / MAP_ZOOM_FROM, bh * z / MAP_ZOOM_FROM
    frame_img = base.resize((W, H), Image.BICUBIC, box=((bw - cw) / 2, (bh - ch) / 2, (bw + cw) / 2, (bh + ch) / 2))
    img.paste(frame_img.convert("RGBA"))
    img.alpha_composite(_legibility())
    draw = ImageDraw.Draw(img, "RGBA")
    cur = view.scaled(z)
    pts = [cur.project(lon, lat, W, H) for _, lat, lon in places]
    n = len(places)
    # bağlantı çizgisi (rota): noktalar belirdikten sonra sırayla, kesikli
    if g.connect and n > 1:
        t0 = 1.6 + n * 0.45
        for i in range(n - 1):
            p = phase(t, t0 + i * 0.9, 0.9)
            if p <= 0:
                break
            (x0, y0), (x1, y1) = pts[i], pts[i + 1]
            length = math.hypot(x1 - x0, y1 - y0) * p
            if length < 1:
                continue
            ux, uy = (x1 - x0) / math.hypot(x1 - x0, y1 - y0), (y1 - y0) / math.hypot(x1 - x0, y1 - y0)
            d = 0.0
            while d < length:
                e = min(d + 22, length)
                draw.line((x0 + ux * d, y0 + uy * d, x0 + ux * e, y0 + uy * e), fill=RED_BRIGHT + (235,), width=6)
                d += 36
    lf, cf = font("bold", 40), font("mono", 24)
    boxes = _label_boxes(draw, places, pts, lf, cf, g.connect and n > 1)
    for i, ((label, lat, lon), (x, y)) in enumerate(zip(places, pts)):
        p = phase(t, 1.4 + i * 0.45, 0.45)
        if p <= 0:
            continue
        a = int(255 * p)
        pulse = ((t - 1.4 - i * 0.45) % 1.8) / 1.8
        if t < 7:
            r = 12 + 34 * pulse
            draw.ellipse((x - r, y - r, x + r, y + r), outline=RED_BRIGHT + (int(160 * (1 - pulse) * p),), width=4)
        r = 12 * p
        draw.ellipse((x - r, y - r, x + r, y + r), fill=RED_BRIGHT + (a,), outline=PAPER + (a,), width=3)
        bx, by, bx1, by1 = boxes[i]
        cx_, cy_ = min(max(x, bx), bx1), min(max(y, by), by1)       # kutudan noktaya ince bağlantı çizgisi
        draw.line((x, y, cx_, cy_), fill=PAPER_DIM + (int(140 * p),), width=2)
        draw.rounded_rectangle((bx, by, bx1, by1), radius=8, fill=BG + (int(215 * p),),
                               outline=PAPER_DIM + (int(120 * p),), width=2)
        draw.text((bx + 20, by + 12), label, font=lf, fill=PAPER + (a,))
        draw.text((bx + 20, by + 62), _coord_label(lat, lon), font=cf, fill=PAPER_DIM + (a,))
    chrome(draw, g, phase(t, 0, 0.5))
    note = "Heutige Grenzen  ·  Kartendaten: Natural Earth"
    nf = font("body", 22)
    draw.text((W - 120 - draw.textlength(note, font=nf), H - 90), note, font=nf, fill=GREY + (200,))


DRAWERS = {"timeline": draw_timeline, "number": draw_number, "dossier": draw_dossier, "versus": draw_versus,
           "map": draw_map}
INTRO_S = 3.0      # giriş animasyonunun uzunluğu (sonrası yavaş yakınlaşmayla bekler)


def frame(g: PlanGraphic, t: float, total_s: float) -> Image.Image:
    img = background().copy().convert("RGBA")
    DRAWERS[g.kind](img, g, t)
    img = img.convert("RGB")
    # Bekleme sırasında çok hafif yakınlaşma: grafik "donmuş" görünmesin
    z = 1 + 0.025 * max(0.0, t - INTRO_S) / max(1.0, total_s - INTRO_S)
    if z > 1.0005:
        cw, chh = W / z, H / z
        img = img.resize((W, H), Image.BICUBIC, box=((W - cw) / 2, (H - chh) / 2, (W + cw) / 2, (H + chh) / 2))
    return img


def render(g: PlanGraphic, frames: int, out: Path, fade_in: float = 0.0, fade_out: float = 0.0,
           timeout: float = 600) -> Path:
    """Grafik klibini tam `frames` kare olarak üretir (H.264, video hattıyla aynı ayarlar)."""
    dur = frames / FPS
    vf = ["noise=alls=4:allf=t"]
    if fade_in > 0:
        vf.append(f"fade=t=in:st=0:d={min(fade_in, dur / 2):.3f}")
    if fade_out > 0:
        d = min(fade_out, dur / 2)
        vf.append(f"fade=t=out:st={dur - d:.3f}:d={d:.3f}")
    vf.append("format=yuv420p")
    tmp = out.with_suffix(".part.mp4")
    cmd = ["ffmpeg", "-y", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{W}x{H}", "-r", str(FPS), "-i", "-",
           "-vf", ",".join(vf), "-frames:v", str(frames), "-an", "-c:v", "libx264", "-preset", "veryfast",
           "-crf", "20", "-pix_fmt", "yuv420p", "-r", str(FPS), "-g", str(FPS * 2),
           "-video_track_timescale", str(FPS * 1000), "-threads", "2", str(tmp)]
    proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
    try:
        last: bytes | None = None
        settle = int(INTRO_S * FPS) + 1
        for i in range(frames):
            t = i / FPS
            # giriş bitince kare ancak yakınlaşma için değişir: her 2 karede bir çizmek yeterli
            if last is None or i < settle or i % 2 == 0:
                last = frame(g, t, dur).tobytes()
            proc.stdin.write(last)
        proc.stdin.close()
        err = proc.stderr.read().decode(errors="ignore")
        if proc.wait(timeout=timeout) != 0:
            raise RuntimeError(f"grafik kodlanamadı: {err.strip().splitlines()[-3:]}")
    except Exception:
        proc.kill()
        tmp.unlink(missing_ok=True)
        raise
    tmp.replace(out)
    return out


def preview(g: PlanGraphic, path: Path, t: float = 6.0) -> Path:
    frame(g, t, max(t, 8.0)).save(path, quality=90)
    return path

