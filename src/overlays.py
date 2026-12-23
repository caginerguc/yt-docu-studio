"""Kanalın ekran imzaları: videonun üstüne basılan şeffaf PNG katmanları (FFmpeg overlay ile).

  * Beleglage damgası   : BELEGT / BEHAUPTET / UNGEKLÄRT / WIDERLEGT (sağ üst; seyrek, kural tabanlı)
  * Beweisstück kartı   : "BEWEISSTÜCK 3 · FOTO · 1962 / Quelle: Wikimedia Commons" (yalnızca gerçek arşiv görseli)
  * Kaynak etiketi      : KI-ILLUSTRATION (yapay zekâ görseli) / SYMBOLBILD (stok görüntü, tür değişince kısa süre)
  * Zaman şeridi        : altta ince eksen; cümle bir yıl anlatıyorsa kırmızı işaret o yıla kayar
  * Açılış kartı        : "AKTE 062 · GLIENICKER BRÜCKE · 1962" (sol üst, ilk saniyeler)

Hiçbir metin burada üretilmez: damga cümlenin kanıt etiketinden, yıl cümleden/olgudan, kart bilgisi görselin kendi
Wikimedia kaydından gelir. Bir katman çizilemezse video katmansız devam eder (renderer yakalar).
"""
from __future__ import annotations

import hashlib
import random
import re
from dataclasses import dataclass
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFilter

from src import config, stilbuch
from src.graphics import GREY, PAPER, PAPER_DIM, RED, RED_BRIGHT, INK, font, paper_texture, spaced_text

W, H = config.VIDEO_W, config.VIDEO_H
MARGIN_X = 96
TL_X0, TL_X1 = 160, W - 160          # zaman şeridi ekseni
TL_TOP = H - 120                     # şerit PNG'sinin üst kenarı (eksen çizgisi TL_TOP + 56 = H - 64)
TL_LINE = 56

TEXT = {
    "de": {"exhibit": "BEWEISSTÜCK", "source": "Quelle", "ai": "KI-ILLUSTRATION", "stock": "SYMBOLBILD",
           "context": "VERGLEICHSFILM", "not_case": "Zeigt nicht den Fall selbst",
           "case": "AKTE", "channel": "VOR DER REALITÄT",
           "kinds": {"map": "KARTE", "letter": "BRIEF", "doc": "DOKUMENT", "poster": "PLAKAT", "paper": "ZEITUNG",
                     "photo": "FOTO", "film": "FILM"}},
    "en": {"exhibit": "EXHIBIT", "source": "Source", "ai": "AI ILLUSTRATION", "stock": "ILLUSTRATIVE FOOTAGE",
           "context": "COMPARISON FILM", "not_case": "Does not show the case itself",
           "case": "FILE", "channel": "VOR DER REALITÄT",
           "kinds": {"map": "MAP", "letter": "LETTER", "doc": "DOCUMENT", "poster": "POSTER", "paper": "NEWSPAPER",
                     "photo": "PHOTO", "film": "FILM"}},
    "tr": {"exhibit": "BELGE", "source": "Kaynak", "ai": "YAPAY ZEKÂ GÖRSELİ", "stock": "TEMSİLİ GÖRÜNTÜ",
           "context": "KARŞILAŞTIRMA FİLMİ", "not_case": "Olayın kendisini göstermez",
           "case": "DOSYA", "channel": "VOR DER REALITÄT",
           "kinds": {"map": "HARİTA", "letter": "MEKTUP", "doc": "DOKÜMAN", "poster": "AFİŞ", "paper": "GAZETE",
                     "photo": "FOTOĞRAF", "film": "FİLM"}},
}
_KIND_WORDS = (
    ("map", r"\b(map|karte|plan of|stadtplan|lageplan)\b"),
    ("letter", r"\b(letter|brief|telegram|telegramm)\b"),
    ("paper", r"\b(newspaper|zeitung|front page|titelseite|gazette)\b"),
    ("poster", r"\b(poster|plakat|flugblatt|leaflet)\b"),
    ("doc", r"\b(document|dokument|urkunde|certificate|akte|memo|vertrag|treaty|protokoll)\b"),
)


def text(lang: str) -> dict:
    return TEXT.get(lang, TEXT["de"])


def exhibit_kind(title: str, lang: str, media: str = "") -> str:
    if media in text(lang)["kinds"]:            # 'film', 'paper' (Zeitungsportal sayfası) ...
        return text(lang)["kinds"][media]
    t = title.lower()
    for key, pat in _KIND_WORDS:
        if re.search(pat, t):
            return text(lang)["kinds"][key]
    return text(lang)["kinds"]["photo"]


@dataclass
class Overlay:
    png: Path
    x: str              # FFmpeg ifadesi (sabit sayı veya t'ye bağlı kayma)
    y: int
    t0: float           # klip içi saniye
    t1: float
    fade_in: float = 0.0
    fade_out: float = 0.0

    def key(self) -> str:
        return f"{self.png.name}|{self.x}|{self.y}|{self.t0:.2f}|{self.t1:.2f}|{self.fade_in:.2f}|{self.fade_out:.2f}"


class OverlayArt:
    """PNG katmanlarını çizer ve içerik özetine göre önbelleğe alır (aynı damga bir kez çizilir)."""

    def __init__(self, work_dir: Path, lang: str = "de"):
        self.dir = work_dir / "overlays"
        self.dir.mkdir(parents=True, exist_ok=True)
        self.lang = lang
        self.t = text(lang)

    def _save(self, name: str, img: Image.Image) -> Path:
        h = hashlib.sha1(img.tobytes()).hexdigest()[:10]
        p = self.dir / f"{name}_{h}.png"
        if not p.exists():
            img.save(p)
        return p

    # ------------------------------------------------------------------ #
    def stamp(self, evidence: str) -> tuple[Path, int, int] | None:
        """Kauçuk damga: kırmızı çerçeve + harfler, hafif eğik, mürekkep dokusu (kenarda aşınma)."""
        label = stilbuch.stamp_label(evidence, self.lang)
        if not label:
            return None
        f = font("head", 64)
        probe = ImageDraw.Draw(Image.new("L", (1, 1)))
        tw = int(probe.textlength(label, font=f))
        w, h = tw + 76, 108
        mask = Image.new("L", (w, h), 0)
        d = ImageDraw.Draw(mask)
        d.rounded_rectangle((5, 5, w - 6, h - 6), radius=12, outline=235, width=7)
        d.text((w // 2, h // 2 + 3), label, font=f, fill=235, anchor="mm")
        # mürekkep dokusu: rastgele ama tekrarlanabilir aşınma
        rng = random.Random(label)
        noise = Image.effect_noise((w, h), 90).point(lambda v: 255 if v > 70 + rng.random() * 10 else 120)
        mask = Image.composite(mask, Image.new("L", (w, h), 0), noise.filter(ImageFilter.GaussianBlur(0.6)))
        col = RED_BRIGHT if evidence in ("widerlegt", "spekulativ") else RED
        img = Image.new("RGBA", (w, h), col + (0,))
        img.putalpha(mask)
        img = img.rotate(-7, expand=True, resample=Image.BICUBIC)
        # koyu, yumuşak hale: açık renkli görüntülerde de okunur
        halo = Image.new("RGBA", img.size, (0, 0, 0, 0))
        halo.putalpha(img.getchannel("A").filter(ImageFilter.GaussianBlur(10)).point(lambda v: int(v * 0.45)))
        out = Image.alpha_composite(halo, img)
        p = self._save(f"stamp_{evidence}", out)
        return p, W - MARGIN_X - out.width, 70

    def exhibit_card(self, n: int, title: str, year: str, source: str = "", media: str = "") -> tuple[Path, int, int]:
        """Kâğıt dokulu küçük kart: BEWEISSTÜCK 3 · FOTO · 1962 / Quelle: Wikimedia Commons
        (arşiv filminde: BEWEISSTÜCK 4 · FILM · 1961 / Quelle: Internet Archive)."""
        head = f"{self.t['exhibit']} {n}  ·  {exhibit_kind(title, self.lang, media)}" + (f"  ·  {year}" if year else "")
        return self._paper_card("exhibit", head, [f"{self.t['source']}: {source or 'Wikimedia Commons'}"])

    def context_card(self, title: str, year: str, place: str = "", source: str = "") -> tuple[Path, int, int]:
        """Aynı konunun dönem filmi (olayın kendi görüntüsü değil): VERGLEICHSFILM · 1958 / „Atomic Power at
        Shippingport“ · Shippingport, USA / Zeigt nicht den Fall selbst · Quelle: Internet Archive."""
        from src.context_film import film_name
        head = self.t["context"] + (f"  ·  {year}" if year else "")
        name = f"„{film_name(title)}“" + (f" · {place}" if place and place != "-" else "")
        return self._paper_card("context", head, [name, f"{self.t['not_case']} · {self.t['source']}: "
                                                        f"{source or 'Internet Archive'}"])

    def _paper_card(self, name: str, head: str, lines: list[str]) -> tuple[Path, int, int]:
        hf, sf = font("mono_bold", 30), font("mono", 22)
        probe = ImageDraw.Draw(Image.new("L", (1, 1)))
        w = int(max(probe.textlength(head, font=hf) + 2 * len(head), *(probe.textlength(x, font=sf) for x in lines))) + 72
        h = 104 + 32 * (len(lines) - 1)
        card = paper_texture(w, h, seed=11).convert("RGBA")
        d = ImageDraw.Draw(card)
        d.rectangle((0, 0, 9, h), fill=RED + (255,))
        spaced_text(d, (34, 18), head, hf, INK, 2)
        for i, x in enumerate(lines):
            d.text((34, 64 + 32 * i), x, font=sf, fill=(90, 82, 70))
        shadow = Image.new("RGBA", (w + 24, h + 24), (0, 0, 0, 0))
        sm = Image.new("L", (w + 24, h + 24), 0)
        ImageDraw.Draw(sm).rectangle((12, 14, w + 12, h + 14), fill=150)
        shadow.putalpha(sm.filter(ImageFilter.GaussianBlur(8)))
        shadow.alpha_composite(card, (8, 6))
        p = self._save(name, shadow)
        return p, MARGIN_X - 8, TL_TOP - 26 - shadow.height

    def source_tag(self, kind: str) -> tuple[Path, int, int] | None:
        label = self.t.get(kind)
        if kind not in ("ai", "stock") or not label:
            return None
        f = font("bold", 22)
        probe = ImageDraw.Draw(Image.new("L", (1, 1)))
        w = int(probe.textlength(label, font=f) + 3 * len(label)) + 36
        h = 40
        img = Image.new("RGBA", (w, h), (0, 0, 0, 0))
        d = ImageDraw.Draw(img)
        d.rounded_rectangle((0, 0, w - 1, h - 1), radius=6, fill=(12, 12, 14, 150))
        spaced_text(d, (18, 8), label, f, PAPER_DIM + (235,), 3)
        p = self._save(f"tag_{kind}", img)
        return p, W - MARGIN_X - w, TL_TOP - 14 - h

    def case_card(self, case_no: int, place: str, year: str) -> tuple[Path, int, int] | None:
        if not (case_no or place or year):
            return None
        line1 = self.t["case"] + (f" {case_no:03d}" if case_no else "")
        line2 = "  ·  ".join(x for x in (place.upper(), year) if x)
        cf, bf, sf = font("bold", 24), font("head", 92), font("bold", 34)
        probe = ImageDraw.Draw(Image.new("L", (1, 1)))
        w = int(max(probe.textlength(line1, font=bf), probe.textlength(line2, font=sf) + 2.5 * len(line2),
                    probe.textlength(self.t["channel"], font=cf) + 3 * len(self.t["channel"]))) + 260
        h = 250 if line2 else 190
        img = Image.new("RGBA", (w, h), (0, 0, 0, 0))
        # sola yaslı koyu geçiş: solda koyu, sağa ve üst/alt kenara doğru yumuşakça kaybolur
        xs = np.linspace(0, 1, w, dtype=np.float32)
        ys = np.linspace(-1, 1, h, dtype=np.float32)
        a = 165 * (1 - xs[None, :]) ** 1.4 * np.clip((1 - np.abs(ys[:, None])) * 3.2, 0, 1)
        bg = Image.new("RGBA", (w, h), (8, 8, 10, 0))
        bg.putalpha(Image.fromarray(a.astype(np.uint8)))
        img.alpha_composite(bg)
        d = ImageDraw.Draw(img)
        d.rectangle((24, 30, 32, h - 34), fill=RED + (255,))
        spaced_text(d, (58, 26), self.t["channel"], cf, PAPER_DIM + (255,), 3)
        d.text((56, 52), line1, font=bf, fill=PAPER + (255,))
        if line2:
            spaced_text(d, (60, 166), line2, sf, PAPER + (255,), 2)
        p = self._save("case", img)
        return p, MARGIN_X - 24, 60

    # ------------------------------ zaman şeridi -------------------------- #
    def timeline_bar(self, y0: int, y1: int) -> tuple[Path, int, int]:
        img = Image.new("RGBA", (W, 100), (0, 0, 0, 0))
        glow = Image.new("L", (W, 100), 0)
        ImageDraw.Draw(glow).rectangle((TL_X0 - 40, TL_LINE - 26, TL_X1 + 40, TL_LINE + 34), fill=110)
        shade = Image.new("RGBA", (W, 100), (0, 0, 0, 0))
        shade.putalpha(glow.filter(ImageFilter.GaussianBlur(18)))
        img.alpha_composite(shade)
        d = ImageDraw.Draw(img)
        d.line((TL_X0, TL_LINE, TL_X1, TL_LINE), fill=PAPER_DIM + (210,), width=3)
        for x in (TL_X0, TL_X1):
            d.line((x, TL_LINE - 9, x, TL_LINE + 9), fill=PAPER_DIM + (230,), width=3)
        for y in _decades(y0, y1):
            x = timeline_x(y, y0, y1)
            d.line((x, TL_LINE - 5, x, TL_LINE + 5), fill=GREY + (200,), width=2)
        f = font("mono", 22)
        d.text((TL_X0, TL_LINE + 14), str(y0), font=f, fill=PAPER_DIM + (230,), anchor="lt")
        d.text((TL_X1, TL_LINE + 14), str(y1), font=f, fill=PAPER_DIM + (230,), anchor="rt")
        p = self._save("tl_bar", img)
        return p, 0, TL_TOP

    def timeline_marker(self, year: str) -> tuple[Path, int, int]:
        """İşaret PNG'si 200 px geniş; noktanın merkezi x=100. Konum ifadesi renderer'da (kayma)."""
        img = Image.new("RGBA", (200, 76), (0, 0, 0, 0))
        d = ImageDraw.Draw(img)
        d.text((100, 2), year, font=font("bold", 30), fill=PAPER + (255,), anchor="mt",
               stroke_width=3, stroke_fill=(10, 10, 12, 200))
        d.ellipse((100 - 10, TL_LINE - 10, 100 + 10, TL_LINE + 10), fill=RED_BRIGHT + (255,),
                  outline=PAPER + (255,), width=2)
        p = self._save(f"tl_{year}", img)
        return p, -100, TL_TOP


def timeline_x(year: int, y0: int, y1: int) -> int:
    if y1 <= y0:
        return (TL_X0 + TL_X1) // 2
    return round(TL_X0 + (TL_X1 - TL_X0) * (year - y0) / (y1 - y0))


def _decades(y0: int, y1: int) -> list[int]:
    span = y1 - y0
    step = next((s for s in (5, 10, 25, 50, 100, 250, 500) if span / s <= 12), 1000)
    first = (y0 // step + 1) * step
    return list(range(first, y1, step))


def timeline_range(years: list[int]) -> tuple[int, int] | None:
    """Eksen aralığı (cümle başına bir yıl, tekrarlar dahil). Aykırı yıllar atılır: #62'de tek bir 2020 cümlesi
    1926 hikâyesinin eksenini 1914–2020'ye yaymıştı. Çeyrekler arası açıklık (en az 10 yıl sayılır) 1,5 katından
    uzak yıllar eksende yer almaz; en az 3 farklı yıl ve 3 yıllık açıklık kalmazsa şerit gösterilmez."""
    if not years:
        return None
    ys = sorted(years)
    q1, q3 = ys[len(ys) // 4], ys[(3 * len(ys)) // 4 if len(ys) > 3 else -1]
    iqr = max(q3 - q1, 10)
    lo, hi = q1 - 1.5 * iqr, q3 + 1.5 * iqr
    kept = sorted({y for y in ys if lo <= y <= hi})
    if len(kept) < 3 or kept[-1] - kept[0] < 3:
        return None
    return kept[0], kept[-1]
