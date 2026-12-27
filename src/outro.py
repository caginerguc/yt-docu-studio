"""Kanal kapanış animasyonu (YouTube bitiş ekranı, 20 sn, 1920x1080) ve uzun belgeselin sonuna eklenmesi.

Duzen YouTube bitis ekrani ogelerine gore ayarlidir (Studio yerleşimi: docs/KANAL_BIBEL.md, "Outro"):
  - sol daire  -> "Abone ol" ogesi (Studio'da bu dairenin ustune yerlestir)
  - sag iki kutu -> iki video ogesi (her biri 640x360)

Hat (main.py) iki fonksiyon kullanır:
  render_outro(akte_nr, out_path, fps) -> outro'yu tek başına çizer (H.264 + AAC mp4) ve yolu döndürür
  attach_outro(video, case_no)          -> ana videonun ayarlarını ffprobe ile okur, outro'yu o fps ile çizer,
                                           gerekirse aynı çözünürlük / fps / piksel biçimi / ses örnekleme hızı /
                                           kanal sayısına dönüştürür, ffmpeg concat ile sona ekler ve süreyi
                                           denetler. Sorun varsa video yüklenmez. Short'a eklenmez.
Elle: python -m src.outro [cikis.mp4] [--akte 010] [--fps 25] [--music muzik.wav]
"""
from __future__ import annotations

import json
import logging
import math
import subprocess
import sys
import tempfile
import time
import wave
from fractions import Fraction
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFilter, ImageFont

from src import config, outro_scene as scene

log = logging.getLogger("makrokontext.outro")

W, H, FPS, DUR = 1920, 1080, 25, config.OUTRO_LEN_S   # FPS: render_outro() ana videonun fps'ine ayarlar
N = int(FPS * DUR)

# Kanal kimligi: kanal ayarlarından (src/config.py, docs/KANAL_BIBEL.md)
CHANNEL = config.CHANNEL_NAME.upper()  # "VOR DER REALITÄT"
LABEL_TOP = config.CHANNEL_LABEL       # "AKTENARCHIV"
AKTE_NR = "010"                        # render_outro() her videonun kendi Akte numarasıyla değiştirir
BEIGE = (226, 212, 186)
BEIGE_DIM = (184, 170, 146)
RED = (178, 38, 30)

# Yazı tipleri: önce repodaki kanal fontları (assets/fonts), yoksa sistemdeki DejaVu (fonts-dejavu-core).
# Aynı dosya adıyla aranır; render_outro() bulunan yolları buraya yazar.
FONT_DIRS = (config.FONTS_DIR, Path("/usr/share/fonts/truetype/dejavu"))
SERIF = "/usr/share/fonts/truetype/dejavu/DejaVuSerif-Bold.ttf"
SERIF_REG = "/usr/share/fonts/truetype/dejavu/DejaVuSerif.ttf"
MONO = "/usr/share/fonts/truetype/dejavu/DejaVuSansMono.ttf"
SANS_B = "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"

# Bitis ekrani alanlari
SUB_C, SUB_R = (520, 490), 150
# 27.12.2026: kutular kanal sahibinin Studio'daki gerçek yerleşimine göre; etiketler kutudan uzak ki video kapatmasın
V1 = (1168, 134, 1808, 494)
V2 = (1168, 568, 1808, 928)
LABEL_UP = 55                          # etiketin kutunun üst kenarına uzaklığı

rng = np.random.default_rng(7)         # render_outro() her çağrıda aynı tohumla yeniden başlatır


class OutroError(RuntimeError):
    pass


def ease(x):
    x = min(max(x, 0.0), 1.0)
    return 1 - (1 - x) ** 3


def prog(t, a, b):
    return ease((t - a) / (b - a))


# ---------- statik arka plan: arşiv odası (src/outro_scene.py) ----------
def make_background():
    return scene.build(Image.new("RGB", (W + 80, H + 45)), rng, AKTE_NR, MONO)


def make_stamp():
    """Dosyanın üstüne vurulan damga (iki satır)."""
    lines = (("AKTE", 40), ("GESCHLOSSEN", 28))
    st = Image.new("RGBA", (252, 104), (0, 0, 0, 0))
    d = ImageDraw.Draw(st)
    d.rounded_rectangle([3, 3, 248, 100], radius=9, outline=RED + (255,), width=5)
    for (txt, size), y in zip(lines, (31, 71)):
        d.text((126, y), txt, font=ImageFont.truetype(SANS_B, size), fill=RED + (255,), anchor="mm")
    a = np.asarray(st).copy()
    wear = rng.random(a.shape[:2]) > 0.12  # yipranmis murekkep
    a[..., 3] = (a[..., 3] * wear * 0.94).astype(np.uint8)
    return Image.fromarray(a).rotate(8, expand=True, resample=Image.BICUBIC)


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


def spaced(d, xy, text, font, fill, sp):
    x, y = xy
    for ch in text:
        d.text((x, y), ch, font=font, fill=fill)
        x += font.getlength(ch) + sp
    return x - xy[0] - sp


# Çizim durumu: render_outro() -> _prepare() doldurur (Akte numarası ve fps her videoda değişir)
BG = STAMP = None
F_TITLE = F_LABEL = F_LINE = F_MONO = F_SMALL = None
LIGHT = None
DUST = None
REELS = SCREEN_ART = SCREEN_MASK = GLOW = None
_tv_rng = np.random.default_rng(11)

LABEL1, LABEL2 = "NÄCHSTE AKTE", "VERWANDTE AKTE"
# flor sesi: ses dosyasinin kullanilan bolumu ve tik anlari (dosyadaki saniye)
# assets/sfx/flor_lampe.wav = orijinal kaydın (flor_lampe.mp3) 7,0-11,5. saniyeleri, mono 48 kHz
FLOR_WAV = str(config.ASSETS_DIR / "sfx" / "flor_lampe.wav")
FLOR_FROM, FLOR_TO = 0.0, 4.5          # 1. yanma kaydi
FLOR_AT = 0.2                          # outro icinde sesin basladigi an
HUM_FROM, HUM_TO = 1.6, 4.2            # dongulenen sabit ugultu bolumu
CLICKS = [0.06, 0.40, 0.77]            # dosyadaki tik anlari
CLICK_T = [FLOR_AT + c - FLOR_FROM for c in CLICKS]
FLASH = [0.45, 0.30, 0.60]             # her tikta parlama gucu
STRUGGLE = 0.6                         # son tikten sonra zorlanarak yanma suresi
T0 = CLICK_T[-1] + STRUGGLE + 0.1      # isik oturdugu an
T_L1, T_L2, CPS = 0.9 + T0, 1.9 + T0, 1 / 0.07
STAMP_T = 0.5 + T0
VOICE_T = T_L1 + 0.1                   # kapanış cümlesi: damgadan sonra, "NÄCHSTE AKTE" yazılırken
VOICE_RMS = 0.13                       # belgeselin anlatımıyla (-14 LUFS) aynı düzeyde
TV_T, TAPE_T = 0.25 + T0, 0.1 + T0      # televizyon ve bant cihazı açılır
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
    desk = np.exp(-(((xx - W * 0.31) / (W * 0.36)) ** 2 + ((yy - H * 0.86) / (H * 0.22)) ** 2))   # masadaki eşyalar seçilsin
    return np.clip(0.30 + 0.66 * pool + 0.34 * desk, 0, 1)[..., None]


WARM = np.array([1.0, 0.84, 0.60], np.float32)  # sicak, cilik ampul tonu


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
    scene.draw_tape(img, t, TAPE_T, REELS, (ox, oy))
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

    # abone dairesi: muhur halkasi (arkası koyu: çekmeceler araya karışmasın)
    d.ellipse([SUB_C[0] - SUB_R - 50, SUB_C[1] - SUB_R - 50, SUB_C[0] + SUB_R + 50, SUB_C[1] + SUB_R + 50], fill=(14, 11, 9, 205))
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
    d.text((cx - tw / 2, cy + SUB_R + 57), txt, font=F_SMALL, fill=BEIGE_DIM + (int(255 * sub),))

    # kirmizi ip: muhurden dosyalara
    s = prog(ta, 0.0, 0.8)
    for target in ((V1[0], (V1[1] + V1[3]) / 2), (V2[0], (V2[1] + V2[3]) / 2)):
        pts = string_points((cx + SUB_R + 30, cy), target, s, sag=60 if target[1] < cy else 24)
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
        d.rectangle(box, fill=(12, 10, 8, 215))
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
            d.text((box[0], box[1] - LABEL_UP), lab[:n], font=F_MONO, fill=BEIGE)
        if n < len(lab) and t >= t0 and int(t * 3) % 2 == 0:
            x = box[0] + F_MONO.getlength(lab[:n])
            d.rectangle([x + 2, box[1] - LABEL_UP + 2, x + 16, box[1] - LABEL_UP + 34], fill=BEIGE)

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
        img.alpha_composite(st, (int(635 - ox - st.width / 2), int(964 - oy - st.height / 2)))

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
    # televizyon kendi ışığını verir: ekran lambadan bağımsız parlar, çevresine mavimsi ışık düşer
    x0, y0 = scene.SCREEN[0] - ox, scene.SCREEN[1] - oy
    pic = scene.tv_picture(t_real, TV_T, SCREEN_ART, SCREEN_MASK, _tv_rng)
    if t_real >= TV_T:
        gx, gy = x0 - 150, y0 - 150
        sy, sx = max(0, -gy), max(0, -gx)
        part = lit[gy + sy:gy + GLOW.shape[0], gx + sx:gx + GLOW.shape[1]]
        part += GLOW[sy:sy + part.shape[0], sx:sx + part.shape[1]] * (0.8 + 0.2 * float(pic.mean()) / 90)
    m = SCREEN_MASK[..., None]
    h, w = SCREEN_MASK.shape
    lit[y0:y0 + h, x0:x0 + w] = lit[y0:y0 + h, x0:x0 + w] * (1 - m) + pic * m
    if t_real >= TAPE_T:                   # kayıt ışığı
        rx, ry = scene.REC[0] - ox, scene.REC[1] - 13 - oy
        yy, xx = np.mgrid[-30:30, -30:30].astype(np.float32)
        r = np.hypot(xx, yy)
        lit[ry - 30:ry + 30, rx - 30:rx + 30] += (np.where(r < 6, 190, 0) + 60 * np.exp(-(r / 13) ** 2))[..., None] * np.array([1, .16, .1], np.float32)
    return (lit * fade * hum).clip(0, 255).astype(np.uint8)


# ---------- ses ----------
def read_voice(path, sr=48000) -> np.ndarray | None:
    """Kapanış cümlesinin sesi (mono, baştaki sessizlik atılmış, düzeyi ayarlı); dosya yoksa ya da okunamıyorsa None."""
    if path is None or not Path(path).is_file():
        return None
    try:
        r = subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-i", str(path), "-af",
                            "silenceremove=start_periods=1:start_threshold=-50dB", "-ac", "1", "-ar", str(sr), "-f", "f32le",
                            "-"], capture_output=True, timeout=60)
    except (OSError, subprocess.SubprocessError) as e:      # tek cümle yüzünden video durmaz
        log.warning("Kapanış cümlesinin sesi okunamadı: %s", e)
        return None
    v = np.frombuffer(r.stdout[:len(r.stdout) // 4 * 4], np.float32)
    if r.returncode != 0 or not 0.5 * sr < len(v) < 8 * sr:
        log.warning("Kapanış cümlesinin sesi kullanılamadı (%.1f sn): konuşmasız.", len(v) / sr)
        return None
    loud = v[np.abs(v) > 0.02 * np.abs(v).max()]
    return v * min(VOICE_RMS / (np.sqrt(np.mean(loud ** 2)) + 1e-9), 0.85 / (np.abs(v).max() + 1e-9))


def make_audio(path, music=None, sr=48000, voice=None):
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
    # televizyon düğmesi
    ln = int(0.06 * sr)
    tt = np.arange(ln) / sr
    add(TV_T, 0.22 * (np.sin(2 * np.pi * 900 * tt) + 0.6 * np.random.default_rng(5).normal(0, 1, ln)) * np.exp(-tt * 110))
    # daktilo tuslari ve kapanis cumlesi
    said = read_voice(voice, sr)
    for lab, t0 in ((LABEL1, T_L1), (LABEL2, T_L2)):
        for k, ch in enumerate(lab):
            if ch == " ":
                continue
            ln = int(0.035 * sr)
            tt = np.arange(ln) / sr
            key = rng.normal(0, 1, ln) * np.exp(-tt * 180) + 0.5 * np.sin(2 * np.pi * 1800 * tt) * np.exp(-tt * 250)
            add(t0 + k / CPS, (0.18 if said is None else 0.07) * key)      # cümle söylenirken tuşlar geride kalır
    if said is not None:
        add(VOICE_T, said)
    out = np.clip(out, -1, 1)
    with wave.open(path, "w") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(sr)
        w.writeframes((out * 32767).astype(np.int16).tobytes())


# ================================================================== #
# Hat için: çizim durumunu hazırla, outro'yu çiz
# ================================================================== #
def resolve_fonts() -> list[str]:
    """Dört yazı tipini FONT_DIRS içinde dosya adıyla arar; bulunamazsa OutroError."""
    global SERIF, SERIF_REG, MONO, SANS_B
    found = []
    for path in (SERIF, SERIF_REG, MONO, SANS_B):
        name = Path(path).name
        hit = next((d / name for d in FONT_DIRS if (d / name).is_file()), None)
        if hit is None:
            raise OutroError(f"yazı tipi bulunamadı: {name} (aranan: {', '.join(str(d) for d in FONT_DIRS)}); "
                             "Ubuntu'da 'apt-get install fonts-dejavu-core' ya da dosyayı assets/fonts/ altına koy")
        found.append(str(hit))
    SERIF, SERIF_REG, MONO, SANS_B = found
    return found


def _prepare(akte_nr: str, fps: int) -> None:
    """Modül düzeyindeki çizim durumunu kurar. Rastgele sayı sırası tek başına çalışan betikle aynıdır
    (arka plan, damga, toz; sonra ses, sonra kareler): aynı Akte numarası ve fps ile aynı görüntü çıkar."""
    global FPS, N, AKTE_NR, rng, BG, STAMP, F_TITLE, F_LABEL, F_LINE, F_MONO, F_SMALL, LIGHT, DUST
    global REELS, SCREEN_ART, SCREEN_MASK, GLOW, _tv_rng
    resolve_fonts()
    FPS, N, AKTE_NR = fps, int(fps * DUR), akte_nr
    rng = np.random.default_rng(7)
    BG = make_background()
    STAMP = make_stamp()
    F_TITLE = ImageFont.truetype(SERIF, 58)
    F_LABEL = ImageFont.truetype(MONO, 20)
    F_LINE = ImageFont.truetype(SERIF_REG, 34)
    F_MONO = ImageFont.truetype(MONO, 30)
    F_SMALL = ImageFont.truetype(MONO, 26)
    _tv_rng = np.random.default_rng(11)
    REELS = scene.reel_frames()
    SCREEN_ART, SCREEN_MASK = scene.make_screen(AKTE_NR, MONO), scene.screen_mask()
    g = Image.new("L", (SCREEN_MASK.shape[1] + 300, SCREEN_MASK.shape[0] + 300), 0)
    ImageDraw.Draw(g).rounded_rectangle([150, 150, g.width - 150, g.height - 150], 30, fill=255)
    GLOW = np.asarray(g.filter(ImageFilter.GaussianBlur(48)), np.float32)[..., None] / 255 * np.array([26, 38, 46], np.float32)
    if LIGHT is None:
        LIGHT = make_light_mask()
    DUST = np.column_stack([rng.uniform(0, W, 40), rng.uniform(0, H, 40), rng.uniform(3, 12, 40),
                            rng.uniform(2, 8, 40), rng.uniform(2, 4, 40)])


def render_outro(akte_nr: str, out_path: str, fps: int, *, music: str | None = None,
                 voice: Path | str | None = None) -> str:
    """Outro'yu çizer: akte_nr filigranda ("AKTE 010"), fps ana videonunki. out_path'e H.264 + AAC mp4 yazar
    (20 sn, 1920x1080, yuv420p, mono 48 kHz ses) ve yolu döndürür. music: isteğe bağlı WAV (hatta kullanılmaz)."""
    fps = int(fps)
    if fps <= 0:
        raise OutroError(f"geçersiz fps: {fps}")
    _prepare(str(akte_nr), fps)
    dst = str(out_path)
    Path(dst).parent.mkdir(parents=True, exist_ok=True)
    wav = dst.rsplit(".", 1)[0] + "_audio.wav"
    make_audio(wav, music, voice=voice)
    with tempfile.TemporaryFile() as err:
        p = subprocess.Popen(["ffmpeg", "-y", "-nostdin", "-loglevel", "error", "-f", "rawvideo", "-pix_fmt", "rgb24",
                              "-s", f"{W}x{H}", "-r", str(FPS), "-i", "-", "-i", wav,
                              "-c:v", "libx264", "-preset", "veryfast", "-crf", "20", "-pix_fmt", "yuv420p",
                              "-c:a", "aac", "-b:a", "192k", "-shortest", dst], stdin=subprocess.PIPE, stderr=err)
        try:
            for i in range(N):
                p.stdin.write(frame(i).tobytes())
            p.stdin.close()
        except BrokenPipeError:
            pass
        code = p.wait()
        err.seek(0)
        msg = err.read().decode("utf-8", "replace").strip()
    Path(wav).unlink(missing_ok=True)
    if code != 0 or not Path(dst).is_file():
        raise OutroError(f"outro kodlanamadı (ffmpeg {code}): {msg[-400:]}")
    return dst


# ================================================================== #
# Hat için: ana videoya uyarla, sona ekle, denetle
# ================================================================== #
TOLERANCE_S = 0.2                      # son video = ana + 20 sn; bundan fazla sapma yüklemeyi durdurur
FRAME_TIMES = (2.0, 5.0)               # kontrol kareleri (outro içindeki saniye): output/outro_frames/
_V_KEYS = ("codec_name", "profile", "width", "height", "pix_fmt", "r_frame_rate", "time_base",
           "sample_aspect_ratio", "color_range", "color_space", "color_transfer", "color_primaries",
           "chroma_location")
_A_KEYS = ("codec_name", "profile", "sample_rate", "channels", "channel_layout")
_COLOR_OPTS = (("color_range", "-color_range"), ("color_space", "-colorspace"), ("color_transfer", "-color_trc"),
               ("color_primaries", "-color_primaries"), ("chroma_location", "-chroma_sample_location"))
_X264_PROFILES = {"High": "high", "Main": "main", "Baseline": "baseline", "Constrained Baseline": "baseline"}


def _ffmpeg(args: list[str], what: str, timeout: float = 1800) -> None:
    r = subprocess.run(["ffmpeg", "-y", "-nostdin", "-v", "error", *args], capture_output=True, text=True,
                       timeout=timeout)
    if r.returncode != 0:
        raise OutroError(f"{what} başarısız: {r.stderr.strip()[-400:]}")


def probe(path: Path | str) -> dict:
    """ffprobe: ilk görüntü ve ses akışı (yoksa None), kap süresi; extradata_hash da gelir (SPS/PPS eşitliği)."""
    r = subprocess.run(["ffprobe", "-v", "error", "-show_streams", "-show_format", "-show_data_hash", "SHA256",
                        "-of", "json", str(path)], capture_output=True, text=True, timeout=120)
    if r.returncode != 0:
        raise OutroError(f"ffprobe okuyamadı ({Path(path).name}): {r.stderr.strip()[:300]}")
    js = json.loads(r.stdout or "{}")
    streams = js.get("streams", [])
    v = next((s for s in streams if s.get("codec_type") == "video"), None)
    a = next((s for s in streams if s.get("codec_type") == "audio"), None)
    return {"v": v, "a": a, "duration": float((js.get("format") or {}).get("duration") or 0.0)}


def _usable(val) -> bool:
    return val not in (None, "", "unknown", "unspecified", "reserved", "N/A", "0:1")


def mismatches(main: dict, other: dict, extradata: bool = True) -> list[str]:
    """Concat için eşleşmesi gereken alanlarda farklar ("alan: outro≠ana")."""
    out = []
    for kind, keys in (("v", _V_KEYS), ("a", _A_KEYS)):
        m, o = main.get(kind) or {}, other.get(kind) or {}
        for k in keys:
            mv, ov = m.get(k), o.get(k)
            if k == "sample_aspect_ratio":                      # belirtilmemiş = kare piksel
                mv, ov = (x if _usable(x) else "1:1" for x in (mv, ov))
            elif k in dict(_COLOR_OPTS) or k == "profile":
                if not _usable(mv):                              # ana videoda yoksa karşılaştırılmaz
                    continue
            if str(mv) != str(ov):
                out.append(f"{kind}.{k}: {ov}≠{mv}")
    if extradata and (main.get("v") or {}).get("extradata_hash") != (other.get("v") or {}).get("extradata_hash"):
        out.append("v.extradata (SPS/PPS)")
    return out


def _video_args(v: dict) -> list[str]:
    """Ana videonun kodlayıcı ayarları (src/video_renderer.py X264 ile aynı) + ffprobe'dan okunan değerler."""
    rate = v["r_frame_rate"]
    fps = Fraction(rate)
    args = ["-c:v", "libx264", "-preset", "veryfast", "-crf", "20", "-pix_fmt", v["pix_fmt"], "-r", rate,
            "-g", str(max(1, round(fps * 2))), "-video_track_timescale", str(Fraction(v["time_base"]).denominator)]
    if v.get("profile") in _X264_PROFILES:
        args += ["-profile:v", _X264_PROFILES[v["profile"]]]
    for key, opt in _COLOR_OPTS:
        if _usable(v.get(key)):
            args += [opt, str(v[key])]
    return args


def _audio_args(a: dict) -> list[str]:
    kbps = int(a.get("bit_rate") or 192000) / 1000
    br = min((96, 128, 160, 192, 256, 320), key=lambda x: abs(x - kbps))
    return ["-c:a", "aac", "-b:a", f"{br}k", "-ar", str(a["sample_rate"]), "-ac", str(a["channels"])]


def _vf(v: dict) -> str:
    sar = v.get("sample_aspect_ratio")
    sar = sar.replace(":", "/") if _usable(sar) else "1"
    return f"scale={v['width']}:{v['height']}:flags=lanczos,setsar={sar},fps={v['r_frame_rate']},format={v['pix_fmt']}"


def _af(a: dict, src_channels: int) -> str:
    sr, ch = a["sample_rate"], int(a["channels"])
    if src_channels == 1 and ch == 2:                 # mono outro iki kanala aynen (kısılmadan) kopyalanır
        return f"pan=stereo|c0=c0|c1=c0,aresample={sr}"
    layout = a.get("channel_layout") or ("stereo" if ch == 2 else "mono" if ch == 1 else f"{ch}c")
    return f"aresample={sr},aformat=channel_layouts={layout}"


def conform(src: Path, dst: Path, main: dict, src_info: dict) -> Path:
    """Outro'yu ana videonun çözünürlük, fps, piksel biçimi, zaman tabanı, renk etiketleri, ses örnekleme hızı ve
    kanal sayısına dönüştürür (aynı x264 ayarlarıyla: stream copy concat için SPS/PPS de aynı olsun)."""
    v, a = main["v"], main["a"]
    src_ch = int((src_info.get("a") or {}).get("channels") or 1)
    _ffmpeg(["-i", str(src), "-vf", _vf(v), "-af", _af(a, src_ch), *_video_args(v), *_audio_args(a),
             "-movflags", "+faststart", str(dst)], "outro dönüştürme", timeout=900)
    return dst


def _concat_copy(main_path: Path, outro: Path, dst: Path) -> None:
    """ffmpeg concat demuxer, yeniden kodlamadan (ana video olduğu gibi kalır)."""
    lst = dst.with_suffix(".txt")
    q = lambda p: p.resolve().as_posix().replace("'", "'\\''")
    lst.write_text(f"file '{q(main_path)}'\nfile '{q(outro)}'\n", encoding="utf-8")
    try:
        _ffmpeg(["-f", "concat", "-safe", "0", "-i", str(lst), "-map", "0:v:0", "-map", "0:a:0", "-c", "copy",
                 "-movflags", "+faststart", str(dst)], "outro birleştirme (concat)")
    finally:
        lst.unlink(missing_ok=True)


def _concat_reencode(main_path: Path, outro: Path, dst: Path, main: dict) -> None:
    """Yedek yol: kodlayıcı başlıkları (SPS/PPS) tutmazsa ffmpeg concat filtresiyle tümü yeniden kodlanır."""
    _ffmpeg(["-i", str(main_path), "-i", str(outro), "-filter_complex",
             "[0:v:0][0:a:0][1:v:0][1:a:0]concat=n=2:v=1:a=1[v][a]", "-map", "[v]", "-map", "[a]",
             *_video_args(main["v"]), *_audio_args(main["a"]), "-movflags", "+faststart", str(dst)],
            "outro birleştirme (yeniden kodlama)", timeout=3600)


def check_final(main: dict, final: dict, outro: dict) -> list[str]:
    """Kalite kapısı: son video = ana video + 20 sn (kap, görüntü ve ses ayrı ayrı), kare sayısı ve ayarlar."""
    problems = []
    exp = main["duration"] + DUR
    if abs(final["duration"] - exp) > TOLERANCE_S:
        problems.append(f"süre {final['duration']:.2f} sn, beklenen {exp:.2f} sn "
                        f"(ana {main['duration']:.2f} + outro {DUR:.0f})")
    for kind, name in (("v", "görüntü"), ("a", "ses")):
        m, f = main.get(kind) or {}, final.get(kind) or {}
        md, fd = float(m.get("duration") or 0), float(f.get("duration") or 0)
        if not f:
            problems.append(f"son videoda {name} akışı yok")
        elif md and abs(fd - (md + DUR)) > TOLERANCE_S:
            problems.append(f"{name} akışı {fd:.2f} sn, beklenen {md + DUR:.2f} sn")
    mf, of, ff = (int((x.get("v") or {}).get("nb_frames") or 0) for x in (main, outro, final))
    if mf and of and ff and abs(ff - (mf + of)) > 1:
        problems.append(f"kare sayısı {ff}, beklenen {mf + of} (ana {mf} + outro {of})")
    for kind, keys in (("v", ("width", "height", "pix_fmt", "r_frame_rate")), ("a", ("sample_rate", "channels"))):
        for k in keys:
            if str((main.get(kind) or {}).get(k)) != str((final.get(kind) or {}).get(k)):
                problems.append(f"{kind}.{k} değişti: {(final.get(kind) or {}).get(k)}≠{(main.get(kind) or {}).get(k)}")
    return problems


def decode_check(path: Path, start_s: float) -> str:
    """Birleşme noktasından sona kadar görüntü ve sesi çözer; hata varsa metni döner."""
    r = subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-ss", f"{max(0.0, start_s - 1.0):.3f}", "-i", str(path),
                        "-map", "0:v:0", "-map", "0:a:0", "-f", "null", "-"], capture_output=True, text=True,
                       timeout=600)
    msg = r.stderr.strip()
    return f"outro bölümü hatalı çözülüyor: {msg[:300]}" if (r.returncode or msg) else ""


def _fingerprint(p: Path) -> str:
    """Kare parmak izi (loglarda karşılaştırmak için): ortalama renk ve 8x8 ortalama karma."""
    with Image.open(p) as im:
        rgb = np.asarray(im.convert("RGB"), np.float32)
        g = np.asarray(im.convert("L").resize((8, 8), Image.BILINEAR), np.float32)
    bits = "".join("1" if x > g.mean() else "0" for x in g.flatten())
    mean = rgb.reshape(-1, 3).mean(0)
    return f"ort. RGB ({mean[0]:.0f}, {mean[1]:.0f}, {mean[2]:.0f}), aHash {int(bits, 2):016x}"


def extract_frames(video: Path, outro_start_s: float, out_dir: Path) -> list[Path]:
    """Outro'nun FRAME_TIMES saniyelerinden birer kare (JPEG) çıkarır."""
    out_dir.mkdir(parents=True, exist_ok=True)
    paths = []
    for t in FRAME_TIMES:
        p = out_dir / f"outro_{t:g}s.jpg"
        _ffmpeg(["-ss", f"{outro_start_s + t:.3f}", "-i", str(video), "-frames:v", "1", "-q:v", "2", str(p)],
                f"outro karesi {t:g} sn", timeout=120)
        log.info("Outro karesi %g sn: %s (%s)", t, p.name, _fingerprint(p))
        paths.append(p)
    return paths


def _note(data: dict) -> None:
    """render.json'a outro bilgisi (kayıtlar artifact'inde görünür)."""
    p = config.OUTPUT_DIR / "render.json"
    try:
        js = json.loads(p.read_text(encoding="utf-8")) if p.exists() else {}
        js["outro"] = data
        p.write_text(json.dumps(js, ensure_ascii=False, indent=2), encoding="utf-8")
    except (OSError, ValueError) as e:
        log.warning("render.json'a outro bilgisi yazılamadı: %s", e)


def attach_outro(video: Path | str, case_no: int, voice: Path | None = None) -> tuple[Path, str]:
    """Outro'yu uzun belgeselin sonuna ekler. Döner: (video yolu, sorun).
    Sorun boşsa dosya artık ana video + 20 sn outro'dur. Sorun varsa dosya değişmemiş ana videodur ve sorun metni
    main.py'de yüklemeyi durdurur (kalite kapısı: son video = ana video + 20 sn)."""
    t0 = time.monotonic()
    video = Path(video)
    work = config.OUTPUT_DIR / "outro"
    work.mkdir(parents=True, exist_ok=True)
    part = video.with_name(video.stem + ".outro.part.mp4")
    akte = f"{int(case_no or 0):03d}"
    try:
        main = probe(video)
        if not main["v"] or not main["a"]:
            raise OutroError("ana videoda görüntü ya da ses akışı yok")
        if main["v"].get("codec_name") != "h264" or main["a"].get("codec_name") != "aac":
            raise OutroError(f"desteklenmeyen ana video kodlaması: {main['v'].get('codec_name')} / "
                             f"{main['a'].get('codec_name')} (beklenen h264 / aac)")
        fps = Fraction(main["v"]["r_frame_rate"])
        log.info("Outro: AKTE %s, ana video %sx%s %s fps %s, ses %s Hz %s kanal, %.2f sn; yazı tipleri: %s",
                 akte, main["v"]["width"], main["v"]["height"], main["v"]["r_frame_rate"], main["v"]["pix_fmt"],
                 main["a"]["sample_rate"], main["a"]["channels"], main["duration"],
                 ", ".join(Path(f).name for f in resolve_fonts()))
        raw = Path(render_outro(akte, str(work / "outro_raw.mp4"), max(1, round(fps)), voice=voice))
        raw_info = probe(raw)
        diff = mismatches(main, raw_info)
        if diff:
            log.info("Outro ana videoya uyarlanıyor (%s).", "; ".join(diff))
            outro = conform(raw, work / "outro.mp4", main, raw_info)
            info = probe(outro)
            left = mismatches(main, info, extradata=False)
            if left:
                raise OutroError("dönüştürülen outro ana videoyla eşleşmiyor: " + "; ".join(left))
        else:
            outro, info = raw, raw_info
        if mismatches(main, info) == []:
            _concat_copy(video, outro, part)
            how = "concat, yeniden kodlamadan"
        else:
            log.warning("Outro'nun kodlayıcı başlıkları (SPS/PPS) ana videodan farklı: tüm video yeniden kodlanıyor.")
            _concat_reencode(video, outro, part, main)
            how = "concat filtresi, yeniden kodlanarak"
        final = probe(part)
        problems = check_final(main, final, info)
        bad = decode_check(part, main["duration"])
        if bad:
            problems.append(bad)
        if problems:
            part.unlink(missing_ok=True)
            _note({"ok": False, "akte": akte, "problems": problems})
            return video, "; ".join(problems)
        part.replace(video)
    except (OutroError, OSError, ValueError, KeyError, ZeroDivisionError, subprocess.SubprocessError) as e:
        part.unlink(missing_ok=True)
        _note({"ok": False, "akte": akte, "problems": [str(e)]})
        return video, f"outro eklenemedi: {e}"

    frames = []
    try:
        frames = [p.name for p in extract_frames(video, main["duration"], config.OUTPUT_DIR / "outro_frames")]
    except (OutroError, OSError, subprocess.SubprocessError) as e:
        log.warning("Outro kontrol kareleri çıkarılamadı (video etkilenmedi): %s", e)
    _note({"ok": True, "akte": akte, "main_s": round(main["duration"], 3), "final_s": round(final["duration"], 3),
           "outro_s": round(info["duration"], 3), "fps": main["v"]["r_frame_rate"], "method": how, "frames": frames,
           "minutes": round((time.monotonic() - t0) / 60, 1)})
    log.info("Outro eklendi (%s): ana %.2f sn + outro = %.2f sn, %.1f dk.", how, main["duration"], final["duration"],
             (time.monotonic() - t0) / 60)
    return video, ""


def main():
    args = sys.argv[1:]

    def opt(name, default):
        nonlocal args
        if name in args:
            i = args.index(name)
            val = args[i + 1]
            args = args[:i] + args[i + 2:]
            return val
        return default

    music = opt("--music", None)
    akte = opt("--akte", AKTE_NR)
    fps = int(opt("--fps", FPS))
    dst = args[0] if args else "outro.mp4"
    print("yazildi:", render_outro(akte, dst, fps, music=music))


if __name__ == "__main__":
    main()
