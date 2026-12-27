"""Kapanış animasyonunun sahnesi (27.12.2026): arşiv çekmeceleri, ahşap masa, eski televizyon, makaralı bant kayıt
cihazı ve damgalanan dosya. Hepsi kodla çizilir (dış görsel ve lisans yok). src/outro.py kullanır.

Sabit parçalar arka plana bir kez çizilir; ekran, makaralar ve ibreler her karede. Koordinatlar arka planın kendi
kareleridir (kamera kayması outro.frame() içinde düşülür)."""
from __future__ import annotations

import math

import numpy as np
from PIL import Image, ImageChops, ImageDraw, ImageFilter, ImageFont

S = 3                                        # çizim büyütmesi (kenar yumuşatma)
DESK_Y = 1026                                # masanın arka kenarı
TV = (106, 772, 464, 1040)                    # gövde
SCREEN = (130, 798, 358, 978)
FOLDER = (490, 808, 780, 1036)
TAPE = (812, 768, 1142, 1040)
REELS = ((896, 852), (1058, 852))
REEL_R = 66
VU = ((850, 948, 918, 990), (930, 948, 998, 990))
REC = (1100, 969)
CREAM = (222, 204, 170)


def _noise(rng, w, h, sx, sy, amp):
    n = Image.fromarray(rng.integers(0, 255, (max(2, h // sy), max(2, w // sx)), dtype=np.uint8))
    return (np.asarray(n.resize((w, h), Image.BICUBIC), np.float32) - 128) / 128 * amp


def _textured(size, top, bottom, rng, sx, sy, amp):
    """Yukarıdan aşağı renk geçişi + yönlü doku (ahşap: uzun lifler)."""
    w, h = size
    k = np.linspace(0, 1, h, dtype=np.float32)[:, None, None]
    a = np.array(top, np.float32) * (1 - k) + np.array(bottom, np.float32) * k
    a = np.broadcast_to(a, (h, w, 3)) * (1 + _noise(rng, w, h, sx, sy, amp) + _noise(rng, w, h, sx * 4, sy * 3, amp))[..., None]
    return Image.fromarray(a.clip(0, 255).astype(np.uint8))


def _mask(size, box, r):
    m = Image.new("L", size, 0)
    ImageDraw.Draw(m).rounded_rectangle(box, r, fill=255)
    return m


def _panel(img, box, r, tex, light=70, dark=110):
    """Dokulu, kenarı ışık alan yuvarlak köşeli gövde (img ve box büyütülmüş)."""
    x0, y0, x1, y1 = box
    m = _mask(img.size, box, r)
    layer = Image.new("RGB", img.size)
    layer.paste(tex.resize((x1 - x0, y1 - y0)), (x0, y0))
    img.paste(layer, (0, 0), m)
    for dx, dy, col, al in ((S, S * 1.4, (255, 226, 180), light), (-S, -S * 1.6, (0, 0, 0), dark)):
        edge = ImageChops.subtract(m, ImageChops.offset(m, int(dx), int(dy))).filter(ImageFilter.GaussianBlur(S * .5))
        edge = ImageChops.multiply(edge, m).point(lambda v, al=al: v * al // 255)
        img.paste(Image.new("RGB", img.size, col), (0, 0), edge)


def _knob(d, x, y, r, col=(196, 176, 138)):
    for k in range(r, 0, -1):
        f = .45 + .65 * (1 - k / r)
        d.ellipse([x - k - r * .12 * (1 - k / r), y - k - r * .2 * (1 - k / r), x + k, y + k], fill=tuple(int(min(255, c * f)) for c in col))
    d.line([(x, y), (x + r * .5, y - r * .6)], fill=(40, 30, 22), width=max(2, r // 7))


def _shadow(img, box, blur, alpha):
    m = Image.new("L", img.size, 0)
    ImageDraw.Draw(m).rounded_rectangle(box, 20, fill=alpha)
    img.paste((0, 0, 0), (0, 0), m.filter(ImageFilter.GaussianBlur(blur)))


def _wall(img, rng):
    """Karteikarten çekmeceleri: düşük karşıtlık, yazılar okunur kalsın."""
    w, h = img.size
    cw, ch = 212, 114
    tex = _textured((w, h), (47, 36, 26), (35, 27, 20), rng, 60, 3, .16)
    img.paste(tex)
    d = ImageDraw.Draw(img)
    for j, y in enumerate(range(-20, h, ch)):
        for x in range(-30, w, cw):
            d.rectangle([x, y, x + cw, y + ch], outline=(16, 12, 9), width=5)
            d.line([(x + 5, y + ch - 5), (x + 5, y + 5), (x + cw - 5, y + 5)], fill=(62, 48, 35), width=2)
            cx = x + cw // 2
            d.rectangle([cx - 38, y + 27, cx + 38, y + 53], fill=(70, 60, 45), outline=(84, 66, 38), width=3)
            for k in range(2):
                d.line([(cx - 28, y + 35 + 8 * k), (cx + 14 + int(rng.integers(0, 14)), y + 35 + 8 * k)], fill=(38, 31, 24), width=2)
            d.ellipse([cx - 9, y + 70, cx + 9, y + 88], fill=(82, 63, 36), outline=(20, 15, 10), width=2)
            d.ellipse([cx - 5, y + 72, cx + 2, y + 79], fill=(118, 94, 58))


def _tv(img, rng):
    x0, y0, x1, y1 = (v * S for v in TV)
    d = ImageDraw.Draw(img)
    base = ((x0 + x1) // 2 - 40 * S, y0 + 6 * S)                           # kısa çubuk anten
    for tip in ((TV[0] + 28, TV[1] - 62), (TV[0] + 158, TV[1] - 56)):
        d.line([base, (tip[0] * S, tip[1] * S)], fill=(150, 142, 128), width=3 * S)
        d.ellipse([tip[0] * S - 5 * S, tip[1] * S - 5 * S, tip[0] * S + 5 * S, tip[1] * S + 5 * S], fill=(190, 182, 166))
    d.ellipse([base[0] - 22 * S, base[1] - 15 * S, base[0] + 22 * S, base[1] + 12 * S], fill=(34, 29, 25))
    for fx in (x0 + 34 * S, x1 - 52 * S):
        d.rectangle([fx, y1 - 12 * S, fx + 20 * S, y1 + 8 * S], fill=(18, 14, 11))
    _panel(img, (x0, y0, x1, y1 - 6 * S), 22 * S, _textured((360, 262), (142, 86, 46), (88, 49, 25), rng, 50, 3, .2))
    sx0, sy0, sx1, sy1 = (v * S for v in SCREEN)
    _panel(img, (sx0 - 12 * S, sy0 - 12 * S, sx1 + 12 * S, sy1 + 12 * S), 30 * S, Image.new("RGB", (9, 9), (30, 27, 24)))
    px = SCREEN[2] + 22                                                     # sağ kumanda bölümü
    _panel(img, (px * S, sy0 - 10 * S, x1 - 14 * S, sy1 + 10 * S), 8 * S, _textured((80, 200), (62, 54, 44), (44, 37, 30), rng, 9, 9, .05))
    d = ImageDraw.Draw(img)
    mx = (px * S + x1 - 14 * S) // 2
    for k, y in enumerate((SCREEN[1] + 22, SCREEN[1] + 72)):
        for a in range(0, 360, 30):
            r = 25 * S
            d.line([(mx + (r - 4 * S) * math.cos(math.radians(a)), y * S + (r - 4 * S) * math.sin(math.radians(a))),
                    (mx + r * math.cos(math.radians(a)), y * S + r * math.sin(math.radians(a)))], fill=(150, 134, 104), width=S)
        _knob(d, mx, y * S, 18 * S)
    for k in range(7):
        y = (SCREEN[1] + 112 + 10 * k) * S
        d.rounded_rectangle([mx - 25 * S, y, mx + 25 * S, y + 4 * S], 2 * S, fill=(16, 13, 10))


def _tape(img, rng):
    x0, y0, x1, y1 = (v * S for v in TAPE)
    _panel(img, (x0, y0, x1, y1), 14 * S, _textured((330, 272), (112, 68, 38), (74, 42, 22), rng, 50, 3, .2))
    _panel(img, (x0 + 13 * S, y0 + 10 * S, x1 - 13 * S, y1 - 12 * S), 7 * S, _textured((300, 250), (136, 130, 120), (92, 87, 79), rng, 90, 1, .05))
    d = ImageDraw.Draw(img)
    ly = 934 * S
    d.line([(x0 + 16 * S, ly), (x1 - 16 * S, ly)], fill=(54, 50, 45), width=2 * S)
    _panel(img, (944 * S, 902 * S, 1010 * S, 930 * S), 5 * S, _textured((66, 28), (72, 68, 63), (40, 37, 34), rng, 9, 9, .04))   # ses kafası
    d = ImageDraw.Draw(img)
    (ax, ay), (bx, by) = REELS
    for p in (((ax - 52, ay + 40), (952, 926)), ((bx + 52, by + 40), (1002, 926)), ((952, 926), (1002, 926))):      # bant yolu
        d.line([(p[0][0] * S, p[0][1] * S), (p[1][0] * S, p[1][1] * S)], fill=(58, 30, 20), width=3 * S)
    for x, y in ((952, 924), (1002, 924)):
        d.ellipse([(x - 6) * S, (y - 6) * S, (x + 6) * S, (y + 6) * S], fill=(196, 190, 178), outline=(50, 46, 42), width=S)
    for x, y, X, Y in VU:
        _panel(img, tuple(v * S for v in (x - 4, y - 4, X + 4, Y + 4)), 4 * S, Image.new("RGB", (9, 9), (30, 28, 26)))
    d = ImageDraw.Draw(img)
    for k in range(4):
        x = (1012 + 19 * k) * S
        d.rounded_rectangle([x, 974 * S, x + 15 * S, 994 * S], 2 * S, fill=(150, 34, 26) if k == 0 else (214, 204, 184), outline=(40, 36, 32), width=S)
    d.ellipse([(REC[0] - 8) * S, (REC[1] - 21) * S, (REC[0] + 8) * S, (REC[1] - 5) * S], fill=(48, 14, 11), outline=(30, 28, 26), width=2 * S)
    for k in range(3):
        _knob(d, (1026 + 25 * k) * S, 956 * S, 9 * S)
    f = ImageFont.load_default(11 * S)
    d.text((850 * S, 1003 * S), "ARCHIV  4,75 / 9,5 cm/s", font=f, fill=(44, 40, 36))


def _folder(img, rng, akte, font_path):
    """Hafif eğik duran dosya; üstüne damga outro.frame() içinde vurulur."""
    w, h = (FOLDER[2] - FOLDER[0]) * S, (FOLDER[3] - FOLDER[1]) * S
    layer = Image.new("RGB", (w, h))
    m = Image.new("L", (w, h), 0)
    dm = ImageDraw.Draw(m)
    dm.rounded_rectangle([10 * S, 26 * S, w - 10 * S, h - 6 * S], 7 * S, fill=255)
    dm.rounded_rectangle([20 * S, 8 * S, 130 * S, 50 * S], 8 * S, fill=255)
    layer.paste(_textured((w, h), (206, 176, 122), (170, 138, 88), rng, 14, 14, .035))
    d = ImageDraw.Draw(layer)
    d.line([(10 * S, 27 * S), (w - 10 * S, 27 * S)], fill=(232, 208, 160), width=2 * S)
    d.rectangle([w - 74 * S, 14 * S, w - 28 * S, 26 * S], fill=(232, 226, 212))
    d.rounded_rectangle([24 * S, 42 * S, w - 24 * S, 88 * S], 3 * S, fill=(232, 222, 198), outline=(120, 40, 32), width=2 * S)
    f = ImageFont.truetype(font_path, 30 * S)
    d.text((w // 2, 65 * S), f"AKTE {akte}", font=f, fill=(44, 36, 28), anchor="mm")
    for k in range(4):
        y = (196 - 27 * k) * S
        d.line([(28 * S, y), (w - 28 * S, y)], fill=(150, 120, 76), width=S)
    rot = [x.rotate(2.2, expand=False, resample=Image.BICUBIC) for x in (layer, m)]
    img.paste(rot[0], (FOLDER[0] * S, FOLDER[1] * S), rot[1])
    d = ImageDraw.Draw(img)                                               # ataş
    cx, cy = (FOLDER[2] - 44) * S, (FOLDER[1] + 24) * S
    for g in (0, 5):
        d.rounded_rectangle([cx - (9 - g // 2) * S, cy - (20 - g) * S, cx + (9 - g // 2) * S, cy + (24 - g) * S], 8 * S, outline=(176, 172, 164), width=2 * S)


def build(img: Image.Image, rng, akte: str, font_path: str) -> Image.Image:
    """Arka planın tamamı: duvar, masa, eşyalar."""
    w, h = img.size
    _wall(img, rng)
    for b, al in (((130, 60, 960, 290), 205), ((250, 708, 870, 772), 190), ((1190, 80, 1700, 140), 190), ((1190, 526, 1700, 574), 190)):
        _shadow(img, b, 26, al)                                            # yazıların arkası sakin
    _shadow(img, (0, DESK_Y - 60, w, DESK_Y + 20), 34, 150)
    desk = _textured((w, h - DESK_Y), (104, 64, 36), (58, 34, 20), rng, 120, 3, .2)
    img.paste(desk, (0, DESK_Y))
    ImageDraw.Draw(img).line([(0, DESK_Y), (w, DESK_Y)], fill=(150, 100, 60), width=3)
    for b in (TV, FOLDER, TAPE):
        _shadow(img, (b[0] + 14, b[1] + 20, b[2] + 26, b[3] - 10), 20, 190)
        _shadow(img, (b[0] - 4, b[3] - 10, b[2] + 16, b[3] + 10), 7, 220)
    y0 = 690
    big = img.crop((0, y0, 1200, h)).resize((1200 * S, (h - y0) * S), Image.BICUBIC)
    shifted = Image.new("RGB", (1200 * S, h * S))
    shifted.paste(big, (0, y0 * S))
    _tv(shifted, rng)
    _folder(shifted, rng, akte, font_path)
    _tape(shifted, rng)
    img.paste(shifted.crop((0, y0 * S, 1200 * S, h * S)).resize((1200, h - y0), Image.LANCZOS), (0, y0))
    return img


def make_reel() -> Image.Image:
    n = (REEL_R * 2 + 4) * S
    im = Image.new("RGBA", (n, n), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    c = n / 2
    e = lambda r, **k: d.ellipse([c - r * S, c - r * S, c + r * S, c + r * S], **k)
    e(REEL_R, fill=(196, 190, 178, 255), outline=(66, 61, 55, 255), width=2 * S)
    e(REEL_R - 7, fill=(66, 36, 25, 255))
    for r in range(28, REEL_R - 8, 4):
        e(r, outline=(84, 49, 35, 255), width=S)
    for k in range(3):                                                      # üç kollu makara
        a = math.radians(120 * k)
        u, v = (math.cos(a), math.sin(a)), (-math.sin(a), math.cos(a))
        pts = [(c + (u[0] * p + v[0] * q) * S, c + (u[1] * p + v[1] * q) * S) for p, q in ((0, -15), (REEL_R - 5, -9), (REEL_R - 5, 9), (0, 15))]
        d.polygon(pts, fill=(206, 200, 187, 255))
    e(24, fill=(206, 200, 187, 255), outline=(112, 106, 96, 255), width=S)
    e(9, fill=(46, 42, 38, 255))
    for k in range(3):
        a = math.radians(120 * k + 60)
        x, y = c + 15 * S * math.cos(a), c + 15 * S * math.sin(a)
        d.ellipse([x - 3 * S, y - 3 * S, x + 3 * S, y + 3 * S], fill=(46, 42, 38, 255))
    return im


def reel_frames(count: int = 60) -> list[Image.Image]:
    """Üç kol eş: 120 derecelik dönüş döngüyü kapatır."""
    base = make_reel()
    size = REEL_R * 2 + 4
    return [base.rotate(-120 * k / count, resample=Image.BICUBIC).resize((size, size), Image.LANCZOS) for k in range(count)]


def draw_tape(img: Image.Image, t: float, on: float, reels: list, off: tuple[int, int]) -> None:
    """Dönen makaralar, iki ibre ve kayıt ışığı. on: cihazın çalışmaya başladığı an."""
    run = max(0.0, t - on)
    turn = 100 * max(0.0, run - .4 * (1 - math.exp(-run / .4)))              # yumuşak kalkış, derece
    for k, (x, y) in enumerate(REELS):
        im = reels[int((turn + 40 * k) % 120 / 120 * len(reels)) % len(reels)]
        img.alpha_composite(im, (x - im.width // 2 - off[0], y - im.height // 2 - off[1]))
    d = ImageDraw.Draw(img)
    for k, (x0, y0, x1, y1) in enumerate(VU):
        x0, x1, y0, y1 = x0 - off[0], x1 - off[0], y0 - off[1], y1 - off[1]
        d.rectangle([x0, y0, x1, y1], fill=(236, 206, 138, 255) if run else (120, 104, 72, 255))
        d.arc([x0 + 6, y0 + 7, x1 - 6, y1 + 34], 205, 335, fill=(60, 44, 30, 255), width=2)
        d.arc([x0 + 6, y0 + 7, x1 - 6, y1 + 34], 306, 335, fill=(178, 38, 30, 255), width=4)
        lv = 0 if not run else .45 + .25 * math.sin(t * 5.1 + k) * math.sin(t * 2.3 + 2 * k) + .12 * math.sin(t * 11 + k)
        a = math.radians(212 + 112 * lv)
        cx, cy = (x0 + x1) / 2, y1 + 4
        d.line([(cx, y1), (cx + 34 * math.cos(a), cy + 34 * math.sin(a))], fill=(30, 22, 18, 255), width=2)


def make_screen(akte: str, font_path: str) -> Image.Image:
    """Televizyondaki yayın: kanalın anahtar deliği ve dosya numarası, gri tonlu."""
    w, h = SCREEN[2] - SCREEN[0], SCREEN[3] - SCREEN[1]
    im = Image.new("L", (w * 2, h * 2), 46)
    d = ImageDraw.Draw(im)
    cx, cy = w, h - 28
    for r in (104, 84):
        d.ellipse([cx - r, cy - r, cx + r, cy + r], outline=170, width=5)
    d.ellipse([cx - 27, cy - 46, cx + 27, cy + 8], fill=235)
    d.polygon([(cx - 12, cy - 6), (cx + 12, cy - 6), (cx + 27, cy + 54), (cx - 27, cy + 54)], fill=235)
    d.text((cx, h * 2 - 44), f"AKTE {akte}", font=ImageFont.truetype(font_path, 42), fill=225, anchor="mm")
    return im.resize((w, h), Image.LANCZOS)


def screen_mask() -> np.ndarray:
    w, h = SCREEN[2] - SCREEN[0], SCREEN[3] - SCREEN[1]
    yy, xx = np.mgrid[0:h, 0:w].astype(np.float32)
    u, v = np.abs(xx - w / 2 + .5) / (w / 2), np.abs(yy - h / 2 + .5) / (h / 2)
    return np.clip((1 - (u ** 5 + v ** 5)) * 14, 0, 1)


def tv_picture(t: float, on: float, art: Image.Image, mask: np.ndarray, rng) -> np.ndarray:
    """Ekranın ışığı (h, w, 3): açılışta ince çizgi, karlanma, sonra titrek yayın; arada kısa bozulma."""
    h, w = mask.shape
    u = t - on
    out = np.zeros((h, w), np.float32)
    if u >= 0:
        noise = np.asarray(Image.fromarray(rng.integers(0, 255, (h // 2, w // 2), dtype=np.uint8)).resize((w, h)), np.float32)
        clear = min(1.0, max(0.0, (u - .9) / 1.0))
        glitch = 1.0 if (u > 3 and u % 5.7 < .22) else 0.0
        k = max(.14, 1 - clear, .75 * glitch)
        pic = np.roll(np.asarray(art, np.float32), int(26 * glitch + 1.2 * math.sin(t * 7)), axis=0)
        out = pic * (1 - k) + noise * k * .8
        out *= .86 + .14 * np.cos(np.arange(h) * 2.1)[:, None]                 # tarama çizgileri
        band = (np.arange(h) - (t * 46) % (h + 60)) / 26
        out *= (1 + .16 * np.exp(-band ** 2))[:, None]
        if u < .22:                                                          # açılış çizgisi
            half = max(1.5, h / 2 * (u / .22) ** 2)
            out = np.where(np.abs(np.arange(h) - h / 2)[:, None] < half, 235, 0).astype(np.float32) * np.ones((1, w), np.float32)
        yy, xx = np.mgrid[-1:1:h * 1j, -1:1:w * 1j]
        out *= 1 - .34 * (xx ** 2 + yy ** 2)
    glass = np.zeros((h, w), np.float32)
    glass[:] = 13
    glass += 20 * np.exp(-(((np.arange(w)[None] - w * .24) / 34) ** 2 + ((np.arange(h)[:, None] - h * .16) / 14) ** 2))
    return ((out + glass)[..., None] * np.array([.80, .97, 1.0], np.float32)).clip(0, 255)
