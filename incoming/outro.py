"""Kanal kapanis animasyonu (YouTube bitis ekrani, 20 sn, 1920x1080).

Duzen YouTube bitis ekrani ogelerine gore ayarlidir:
  - sol daire  -> "Abone ol" ogesi (Studio'da bu dairenin ustune yerlestir)
  - sag iki kutu -> iki video ogesi (her biri 640x360)
Kullanim: python outro.py [cikis.mp4] [--music muzik.wav]
"""
import math
import subprocess
import sys
import wave

import numpy as np
from PIL import Image, ImageDraw, ImageFilter, ImageFont

W, H, FPS, DUR = 1920, 1080, 25, 20.0
N = int(FPS * DUR)

# Kanal kimligi
CHANNEL = "VOR DER REALITÄT"      # kanal adi
LABEL_TOP = "AKTENARCHIV"
AKTE_NR = "010"                    # her videoda hattan gelir
PAPER = (28, 24, 20)
BEIGE = (226, 212, 186)
BEIGE_DIM = (150, 138, 118)
RED = (178, 38, 30)

SERIF = "/usr/share/fonts/truetype/dejavu/DejaVuSerif-Bold.ttf"
SERIF_REG = "/usr/share/fonts/truetype/dejavu/DejaVuSerif.ttf"
MONO = "/usr/share/fonts/truetype/dejavu/DejaVuSansMono.ttf"
SANS_B = "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"

# Bitis ekrani alanlari
SUB_C, SUB_R = (520, 490), 150
V1 = (1150, 150, 1790, 510)
V2 = (1150, 600, 1790, 960)

rng = np.random.default_rng(7)


def ease(x):
    x = min(max(x, 0.0), 1.0)
    return 1 - (1 - x) ** 3


def prog(t, a, b):
    return ease((t - a) / (b - a))


# ---------- statik arka plan: koyu kagit dokusu ----------
def make_background():
    bw, bh = W + 80, H + 45
    base = np.zeros((bh, bw, 3), np.float32) + np.array(PAPER, np.float32)
    grain = rng.normal(0, 7, (bh, bw, 1)).astype(np.float32)
    fibers = Image.fromarray(rng.integers(0, 255, (bh // 6, bw // 6), dtype=np.uint8))
    fibers = np.asarray(fibers.resize((bw, bh), Image.BICUBIC).filter(ImageFilter.GaussianBlur(3)), np.float32)
    base += grain + (fibers[..., None] - 128) * 0.08
    yy, xx = np.mgrid[0:bh, 0:bw]
    d = np.sqrt(((xx - bw / 2) / (bw / 2)) ** 2 + ((yy - bh / 2) / (bh / 2)) ** 2)
    base *= (1 - 0.55 * np.clip(d - 0.35, 0, 1))[..., None]
    img = Image.fromarray(np.clip(base, 0, 255).astype(np.uint8))
    dr = ImageDraw.Draw(img)
    for y in range(90, bh, 54):  # silik dosya cizgileri
        dr.line([(0, y), (bw, y)], fill=(38, 33, 28), width=1)
    wm = ImageFont.truetype(SERIF, 300)
    dr.text((60, bh - 380), f"AKTE {AKTE_NR}", font=wm, fill=(36, 31, 26))
    return img


def make_stamp():
    font = ImageFont.truetype(SANS_B, 58)
    txt = "AKTE GESCHLOSSEN"
    tw = int(font.getlength(txt))
    st = Image.new("RGBA", (tw + 70, 120), (0, 0, 0, 0))
    d = ImageDraw.Draw(st)
    d.rounded_rectangle([4, 4, tw + 66, 116], radius=10, outline=RED + (255,), width=7)
    d.text((35, 26), txt, font=font, fill=RED + (255,))
    a = np.asarray(st).copy()
    wear = rng.random(a.shape[:2]) > 0.18  # yipranmis murekkep
    a[..., 3] = (a[..., 3] * wear).astype(np.uint8)
    return Image.fromarray(a).rotate(-7, expand=True, resample=Image.BICUBIC)


def perimeter_points(box, frac):
    x0, y0, x1, y1 = box
    pts = [(x0, y0), (x1, y0), (x1, y1), (x0, y1), (x0, y0)]
    total = 2 * ((x1 - x0) + (y1 - y0))
    left = total * frac
    out = [pts[0]]
    for a, b in zip(pts, pts[1:]):
        seg = math.dist(a, b)
        if left >= seg:
            out.append(b)
            left -= seg
        else:
            r = left / seg
            out.append((a[0] + (b[0] - a[0]) * r, a[1] + (b[1] - a[1]) * r))
            break
    return out


def string_points(p0, p1, frac, sag=40):
    n = 40
    pts = []
    for i in range(int(n * frac) + 1):
        u = i / n
        x = p0[0] + (p1[0] - p0[0]) * u
        y = p0[1] + (p1[1] - p0[1]) * u + sag * 4 * u * (1 - u)
        pts.append((x, y))
    return pts


BG = make_background()
STAMP = make_stamp()
F_TITLE = ImageFont.truetype(SERIF, 58)
F_LABEL = ImageFont.truetype(MONO, 20)


def spaced(d, xy, text, font, fill, sp):
    x, y = xy
    for ch in text:
        d.text((x, y), ch, font=font, fill=fill)
        x += font.getlength(ch) + sp
    return x - xy[0] - sp
F_LINE = ImageFont.truetype(SERIF_REG, 34)
F_MONO = ImageFont.truetype(MONO, 30)
F_SMALL = ImageFont.truetype(MONO, 26)

LABEL1, LABEL2 = "NÄCHSTE AKTE", "VERWANDTE AKTE"
# flor sesi: ses dosyasinin kullanilan bolumu ve tik anlari (dosyadaki saniye)
FLOR_WAV = "ses/flor.wav"
FLOR_FROM, FLOR_TO = 7.0, 11.5         # 1. yanma kaydi
FLOR_AT = 0.2                          # outro icinde sesin basladigi an
HUM_FROM, HUM_TO = 8.6, 11.2          # dongulenen sabit ugultu bolumu
CLICKS = [7.06, 7.40, 7.77]            # dosyadaki tik anlari
CLICK_T = [FLOR_AT + c - FLOR_FROM for c in CLICKS]
FLASH = [0.45, 0.30, 0.60]             # her tikta parlama gucu
STRUGGLE = 0.6                         # son tikten sonra zorlanarak yanma suresi
T0 = CLICK_T[-1] + STRUGGLE + 0.1      # isik oturdugu an
T_L1, T_L2, CPS = 0.9 + T0, 1.9 + T0, 1 / 0.07
STAMP_T = 0.5 + T0
_lrng = np.random.default_rng(3)
DROPS = sorted(_lrng.uniform(CLICK_T[-1] + 0.15, CLICK_T[-1] + STRUGGLE, 5))


def light_level(t):
    lv = 0.0
    for ct, fl in zip(CLICK_T, FLASH):
        if t >= ct:
            lv = max(lv, 0.04 + fl * math.exp(-(t - ct) / 0.07))
    last = CLICK_T[-1] + 0.12
    if t >= last:  # zorlanan yanis: titreyerek, duserek yukselir
        u = min(1.0, (t - last) / STRUGGLE)
        base = 0.25 + 0.75 * u ** 1.6
        wob = 0.18 * (1 - u) * math.sin(t * 47) * math.sin(t * 13)
        if any(abs(t - d) < 0.03 for d in DROPS):
            base *= 0.35
        lv = max(lv, base + wob)
    return min(lv, 1.0)


def make_light_mask():
    yy, xx = np.mgrid[0:H, 0:W].astype(np.float32)
    d = np.sqrt(((xx - W * 0.40) / (W * 0.62)) ** 2 + ((yy + H * 0.10) / (H * 1.10)) ** 2)
    pool = np.clip(1.1 - d, 0.0, 1.0) ** 1.6
    return (0.24 + 0.72 * pool)[..., None]


WARM = np.array([1.0, 0.84, 0.60], np.float32)  # sicak, cilik ampul tonu
LIGHT = make_light_mask()


def frame(i):
    t_real = i / FPS
    t = t_real
    ta = t_real - T0  # animasyon saati
    ox = int(40 + 30 * math.sin(t * 0.25))  # yavas kamera kaymasi
    oy = int(20 + 12 * math.sin(t * 0.18))
    if STAMP_T <= t < STAMP_T + 0.12:      # damga sarsintisi
        ox += int(rng.integers(-6, 7))
        oy += int(rng.integers(-6, 7))
    img = BG.crop((ox, oy, ox + W, oy + H)).convert("RGBA")
    ov = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    d = ImageDraw.Draw(ov)

    # baslik + kapanis cumlesi
    a = 1.0
    lw = F_LABEL.getlength(LABEL_TOP) + 24 + 3 * len(LABEL_TOP)
    d.rectangle([120, 62, 120 + lw, 98], fill=RED + (int(255 * a),))
    spaced(d, (132, 67), LABEL_TOP, F_LABEL, (240, 225, 205, int(255 * a)), 3)
    tw = spaced(d, (120, 108), CHANNEL, F_TITLE, BEIGE + (int(255 * a),), 6)
    d.line([(120, 182), (120 + tw * a, 182)], fill=RED, width=3)
    b = 1.0
    d.text((120, 205), "Was wir nicht wissen, bleibt offen.", font=F_LINE, fill=BEIGE_DIM + (int(255 * b),))

    # abone dairesi: muhur halkasi
    c = 1.0
    cx, cy = SUB_C
    for r, wdt, col in ((SUB_R + 14, 6, RED), (SUB_R + 30, 2, BEIGE_DIM)):
        if c > 0:
            d.arc([cx - r, cy - r, cx + r, cy + r], -90, -90 + 360 * c, fill=col, width=wdt)
    ticks = 1.0
    for k in range(int(48 * ticks)):
        ang = math.radians(k * 7.5 - 90)
        r1, r2 = SUB_R + 36, SUB_R + (48 if k % 4 == 0 else 42)
        d.line([(cx + r1 * math.cos(ang), cy + r1 * math.sin(ang)),
                (cx + r2 * math.cos(ang), cy + r2 * math.sin(ang))], fill=BEIGE_DIM, width=2)
    sub = 1.0
    txt = "Neue Akten jeden Mittwoch und Sonntag"
    tw = F_SMALL.getlength(txt)
    d.text((cx - tw / 2, cy + SUB_R + 70), txt, font=F_SMALL, fill=BEIGE_DIM + (int(255 * sub),))

    # kirmizi ip: muhurden dosyalara
    s = prog(ta, 0.0, 0.8)
    for target in ((V1[0], (V1[1] + V1[3]) / 2), (V2[0], (V2[1] + V2[3]) / 2)):
        pts = string_points((cx + SUB_R + 30, cy), target, s, sag=60)
        if len(pts) > 1:
            d.line(pts, fill=RED, width=3)
        if s >= 1:
            d.ellipse([target[0] - 9, target[1] - 9, target[0] + 9, target[1] + 9], fill=RED)
    if s > 0:
        p = (cx + SUB_R + 30, cy)
        d.ellipse([p[0] - 9, p[1] - 9, p[0] + 9, p[1] + 9], fill=RED)

    # video kutulari: cerceve + koseler
    for box, start in ((V1, 2.9), (V2, 3.3)):
        f = 1.0
        pts = perimeter_points(box, f)
        if len(pts) > 1:
            d.line(pts, fill=BEIGE_DIM, width=2)
        if f >= 1:
            x0, y0, x1, y1 = box
            L = 36
            for (px, py, sx, sy) in ((x0, y0, 1, 1), (x1, y0, -1, 1), (x0, y1, 1, -1), (x1, y1, -1, -1)):
                d.line([(px - 8 * sx, py - 8 * sy), (px - 8 * sx + L * sx, py - 8 * sy)], fill=BEIGE, width=5)
                d.line([(px - 8 * sx, py - 8 * sy), (px - 8 * sx, py - 8 * sy + L * sy)], fill=BEIGE, width=5)

    # daktilo etiketleri
    for lab, t0, box in ((LABEL1, T_L1, V1), (LABEL2, T_L2, V2)):
        n = max(0, min(len(lab), int((t - t0) * CPS)))
        if n:
            d.text((box[0], box[1] - 48), lab[:n], font=F_MONO, fill=BEIGE)
        if n < len(lab) and t >= t0 and int(t * 3) % 2 == 0:
            x = box[0] + F_MONO.getlength(lab[:n])
            d.rectangle([x + 2, box[1] - 46, x + 16, box[1] - 14], fill=BEIGE)

    # damga
    if t >= STAMP_T:
        k = (t - STAMP_T) / 0.15
        scale = 1 + 0.6 * max(0.0, 1 - k)
        alpha = min(1.0, 0.3 + k)
        st = STAMP
        if scale > 1.001:
            st = STAMP.resize((int(STAMP.width * scale), int(STAMP.height * scale)), Image.BICUBIC)
        if alpha < 1:
            arr = np.asarray(st).copy()
            arr[..., 3] = (arr[..., 3] * alpha).astype(np.uint8)
            st = Image.fromarray(arr)
        img.alpha_composite(st, (int(cx - st.width / 2), int(900 - st.height / 2)))

    # toz parcaciklari
    pd = d
    for p in range(40):
        px = (DUST[p, 0] + t * DUST[p, 2]) % W
        py = (DUST[p, 1] - t * DUST[p, 3]) % H
        al = int(60 + 50 * math.sin(t * 1.3 + p))
        pd.ellipse([px, py, px + DUST[p, 4], py + DUST[p, 4]], fill=(230, 215, 190, al))

    img.alpha_composite(ov)
    out = img.convert("RGB")
    fade = 1 - prog(t_real, DUR - 0.6, DUR)
    lv = light_level(t_real)
    hum = 1 + 0.02 * math.sin(t_real * 9.0) * math.sin(t_real * 2.3)
    if lv >= 1.0 and int(t_real * 10) in (93, 151):  # arada bir minik titreme
        hum *= 0.82
    lit = np.asarray(out, np.float32) * (0.05 + lv * (LIGHT - 0.05) * WARM)
    return (lit * fade * hum).clip(0, 255).astype(np.uint8)


DUST = np.column_stack([rng.uniform(0, W, 40), rng.uniform(0, H, 40), rng.uniform(3, 12, 40),
                        rng.uniform(2, 8, 40), rng.uniform(2, 4, 40)])


# ---------- ses ----------
def make_audio(path, music=None, sr=48000):
    n = int(sr * DUR)
    t = np.arange(n) / sr
    out = np.zeros(n, np.float32)
    if music is not None:
        with wave.open(music) as w:
            raw = np.frombuffer(w.readframes(w.getnframes()), np.int16).astype(np.float32) / 32768
            if w.getnchannels() == 2:
                raw = raw.reshape(-1, 2).mean(1)
        m = np.zeros(n, np.float32)
        m[:min(n, len(raw))] = raw[:n]
        out += 0.5 * m * np.clip((t - T0) / 1.0, 0, 1) * np.clip((DUR - t) / 1.5, 0, 1)

    def add(at, sig):
        s = int(at * sr)
        e = min(n, s + len(sig))
        out[s:e] += sig[:e - s]

    # flor lamba sesi (dosyadan): acilis kaydi, ardindan ugultu dongusu video sonuna kadar
    with wave.open(FLOR_WAV) as w:
        fsr = w.getframerate()
        f = np.frombuffer(w.readframes(w.getnframes()), np.int16).astype(np.float32) / 32768
    if fsr != sr:
        f = np.interp(np.arange(int(len(f) * sr / fsr)) * fsr / sr, np.arange(len(f)), f)
    take = f[int(FLOR_FROM * sr):int(FLOR_TO * sr)]
    gain = 0.5 / (np.abs(take).max() + 1e-9)          # kayit cok kisik, normalize
    intro = take[:int((HUM_TO - FLOR_FROM) * sr)] * gain
    loop = f[int(HUM_FROM * sr):int(HUM_TO * sr)] * gain
    xf = int(0.3 * sr)
    bed = intro.copy()
    while FLOR_AT + len(bed) / sr < DUR:
        ramp = np.linspace(0, 1, xf)
        bed[-xf:] = bed[-xf:] * (1 - ramp) + loop[:xf] * ramp
        bed = np.concatenate([bed, loop[xf:]])
    bed = bed[:int((DUR - FLOR_AT) * sr)]
    bed[-int(1.5 * sr):] *= np.linspace(1, 0, int(1.5 * sr))
    add(FLOR_AT, bed)
    # damga darbesi
    ln = int(0.5 * sr)
    tt = np.arange(ln) / sr
    thud = np.sin(2 * np.pi * (70 - 30 * tt) * tt) * np.exp(-tt * 12)
    click = rng.normal(0, 1, ln) * np.exp(-tt * 120)
    add(STAMP_T, 0.7 * thud + 0.25 * click)
    # daktilo tuslari
    for lab, t0 in ((LABEL1, T_L1), (LABEL2, T_L2)):
        for k, ch in enumerate(lab):
            if ch == " ":
                continue
            ln = int(0.035 * sr)
            tt = np.arange(ln) / sr
            key = rng.normal(0, 1, ln) * np.exp(-tt * 180) + 0.5 * np.sin(2 * np.pi * 1800 * tt) * np.exp(-tt * 250)
            add(t0 + k / CPS, 0.18 * key)
    out = np.clip(out, -1, 1)
    with wave.open(path, "w") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(sr)
        w.writeframes((out * 32767).astype(np.int16).tobytes())


def main():
    args = sys.argv[1:]
    music = None
    if "--music" in args:
        music = args[args.index("--music") + 1]
        args = [a for a in args if a not in ("--music", music)]
    dst = args[0] if args else "outro.mp4"
    wav = dst.rsplit(".", 1)[0] + "_audio.wav"
    make_audio(wav, music)
    p = subprocess.Popen(["ffmpeg", "-y", "-loglevel", "error", "-f", "rawvideo", "-pix_fmt", "rgb24",
                          "-s", f"{W}x{H}", "-r", str(FPS), "-i", "-", "-i", wav,
                          "-c:v", "libx264", "-preset", "veryfast", "-crf", "20", "-pix_fmt", "yuv420p",
                          "-c:a", "aac", "-b:a", "192k", "-shortest", dst], stdin=subprocess.PIPE)
    for i in range(N):
        p.stdin.write(frame(i).tobytes())
    p.stdin.close()
    p.wait()
    print("yazildi:", dst)


if __name__ == "__main__":
    main()
