"""Aşama 3 — Medya tedariki: anlatıcı sesi + gerçek görüntü.

Her cümle için:
  * Ses   : edge-tts ile cümle başına MP3  ->  output/audio/<sentence_id>.mp3
Her kesit (shot) için, plan.source'a göre öncelik sırası (gerçek görüntü her zaman AI'den önce):
  * archive_photo : Europeana -> Library of Congress -> Wikimedia (PD/CC0) -> Smithsonian -> Met (src/archives.py)
                    -> Internet Archive kamu malı film -> Pexels/Pixabay foto -> Wikimedia (stok sorgusu) -> AI
  * stock_video   : Pixabay VIDEO -> Pixabay foto -> Wikimedia (stok sorgusu) -> AI
                    (Pexels varsayılan kapalı: API anahtarı vermiyor; PEXELS_ENABLED=1 ile açılır)
  * ai_image      : Pexels/Pixabay foto -> Wikimedia -> AI (son çare)
AI (06.12.2026): gerçek görüntünün yerini tutmaz; yalnızca son çare. Önce Cloudflare Workers AI (FLUX, anahtar varsa),
Pollinations yalnızca POLLINATIONS_ENABLED=1 ise (kalitesi düşük bulundu).
Wikimedia indirmeleri sıraya alınır (aynı anda tek, aralarında bekleme), 429'da Retry-After kadar beklenir.
Hiçbiri bulunamazsa boş tuval yerine en yakın kesitin görüntüsü yeniden kullanılır (renderer farklı kamera
hareketi ve farklı başlangıç noktası uygular); hiç görüntü yoksa son çare koyu tuval.

Teşhis: her sağlayıcının ilk hatası HTTP koduyla WARNING olarak loglanır; Pexels başta tek istekle sınanır,
anahtar reddedilirse çalışma boyunca kapatılır. Özet output/media_report.json dosyasına yazılır.
Pollinations anonim kullanımda aynı anda tek isteğe izin verir: istekler sıraya alınır, 429'da beklenir.
Dosya adları: output/scenes/<sentence_id>_shot<N>.mp4 (video) veya .jpg (durağan).
Kullanılan dış kaynaklar output/credits.json dosyasına yazılır (açıklama metni için).
"""
from __future__ import annotations

import asyncio
import base64
import hashlib
import json
import logging
import os
import re
import shutil
import subprocess
import threading
import time
import unicodedata
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from io import BytesIO
from pathlib import Path
from typing import Callable
from urllib.parse import quote, unquote

import requests
from PIL import Image

from src import config, context_film, fiction, primary_sources, stilbuch, usage
from src.archives import LOC_MAX_ITEMS, Archives, cc_by, plain
from src.image_check import FIT, NO, OK, SKIP, ImageCheck
from src.plan import GraphicItem, PlanFact, PlanGraphic, PlanShot, ProductionPlan

log = logging.getLogger("makrokontext.media")

HTTP_TIMEOUT = 20
AI_TIMEOUT = 90                 # Pollinations üretimi yavaş olabilir
MAX_IMAGE_EDGE = 3840           # renderer 4K supersample kullanır; daha büyüğü gereksiz
MIN_IMAGE_WIDTH = 900           # bundan küçük arşiv görseli 1080p'de bulanık görünür
STOCK_MIN_W, STOCK_MAX_W = 1280, 1920
STOCK_MIN_SECONDS = 4
TTS_CONCURRENCY = 4
GOOGLE_TTS_URL = "https://texttospeech.googleapis.com/v1/text:synthesize"
GOOGLE_LOCALES = {"de": "de-DE", "en": "en-US", "tr": "tr-TR"}
SHOTS_JSON = config.OUTPUT_DIR / "shots.json"


def probe_video(path: Path) -> tuple[int, int, float]:
    """(görüntü genişliği, yükseklik, süre). Genişlik piksel en-boy oranıyla düzeltilmiş (eski DV kopyaları)."""
    try:
        res = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries",
                              "stream=width,height,sample_aspect_ratio:format=duration", "-of", "json", str(path)],
                             capture_output=True, text=True, timeout=60)
        info = json.loads(res.stdout or "{}")
        st = (info.get("streams") or [{}])[0]
        w, h = int(st.get("width") or 0), int(st.get("height") or 0)
        sar = str(st.get("sample_aspect_ratio") or "1:1")
        num, _, den = sar.partition(":")
        if num.isdigit() and den.isdigit() and int(num) and int(den):
            w = round(w * int(num) / int(den))
        return w, h, float((info.get("format") or {}).get("duration") or 0)
    except (OSError, ValueError, subprocess.SubprocessError):
        return 0, 0, 0.0


def film_uses(dur: float) -> int:
    """Bir filmden kaç kesit alınır: her tam dakika bir kesit (en az 1, en fazla ARCHIVE_FILM_USES_MAX); kesitler
    birbirinden ayrı bölümlerden gelir, kısa bir haber filmi tekrar tekrar gösterilmez."""
    return max(1, min(ARCHIVE_FILM_USES_MAX, int(dur // ARCHIVE_FILM_S_PER_USE)))


def clip_start(dur: float, use: int, uses: int) -> float:
    """use. kesitin başlangıcı: baştaki jenerik/başlık kartları (%10) ve sondaki bitiş kartı (%15) atlanır, kalan
    bölüm kesit sayısına eşit dilimlere ayrılır ve her kesit kendi diliminin ortasından başlar."""
    span = max(0.0, dur * 0.85 - ARCHIVE_CLIP_S)
    return min(dur * 0.10 + span * (use + 0.5) / max(1, uses), max(0.0, dur - ARCHIVE_CLIP_S))


def cut_film(src: Path, dst: Path, start: float, length: float, aspect: float) -> bool:
    """Arşiv filminden 1920x1080 sessiz kesit. 4:3 film kırpılmaz: bulanık arka planlı yan boşlukla (pillarbox)
    ortalanır; böylece renderer'ın 16:9 kırpması başları kesmez, Short'un dikey kırpması da filmin içinde kalır."""
    W, H = config.VIDEO_W, config.VIDEO_H
    norm = "yadif=deint=interlaced,scale=trunc(iw*sar/2)*2:ih,setsar=1"
    if aspect < 1.5:
        vf = (f"{norm},split=2[a][b];[a]scale={W}:{H}:force_original_aspect_ratio=increase,crop={W}:{H},"
              f"boxblur=24:2,eq=brightness=-0.10:saturation=0.6[bg];[b]scale=-2:{H}[fg];"
              f"[bg][fg]overlay=(W-w)/2:(H-h)/2,setsar=1,format=yuv420p")
    else:
        vf = f"{norm},scale={W}:{H}:force_original_aspect_ratio=increase,crop={W}:{H},setsar=1,format=yuv420p"
    tmp = dst.with_suffix(".part.mp4")
    try:
        res = subprocess.run(["ffmpeg", "-y", "-v", "error", "-ss", f"{start:.2f}", "-i", str(src), "-t", f"{length:.2f}",
                              "-an", "-filter_complex" if aspect < 1.5 else "-vf", vf, "-c:v", "libx264",
                              "-preset", "veryfast", "-crf", "19", str(tmp)],
                             capture_output=True, text=True, timeout=300)
        if res.returncode != 0 or not tmp.exists() or tmp.stat().st_size < 100_000:
            log.debug("Arşiv filmi kesilemedi (%s): %s", src.name, res.stderr[-300:])
            tmp.unlink(missing_ok=True)
            return False
        tmp.replace(dst)
        return True
    except (OSError, subprocess.SubprocessError) as e:
        log.debug("Arşiv filmi kesilemedi (%s): %s", src.name, e)
        tmp.unlink(missing_ok=True)
        return False


# Wikimedia'daki dosyanın asıl kaynağı (kartta "Quelle: Library of Congress"; Commons yalnızca aracı)
_WIKI_INSTITUTIONS = (
    ("bundesarchiv", "Bundesarchiv"), ("library of congress", "Library of Congress"),
    ("national archives and records", "U.S. National Archives"), ("archives.gov", "U.S. National Archives"),
    ("imperial war museum", "Imperial War Museum"), ("deutsche fotothek", "Deutsche Fotothek"),
    ("rijksmuseum", "Rijksmuseum"), ("nationaal archief", "Nationaal Archief"),
    ("bibliothèque nationale de france", "Bibliothèque nationale de France"), ("gallica", "Bibliothèque nationale de France"),
    ("eth-bibliothek", "ETH-Bibliothek Zürich"), ("smithsonian", "Smithsonian Institution"),
    ("metropolitan museum", "The Metropolitan Museum of Art"), ("österreichische nationalbibliothek",
    "Österreichische Nationalbibliothek"), ("british library", "British Library"), ("wellcome", "Wellcome Collection"),
    ("getty", "J. Paul Getty Museum"), ("nasa", "NASA"), ("u.s. navy", "U.S. Navy"), ("us navy", "U.S. Navy"),
    ("u.s. army", "U.S. Army"), ("us army", "U.S. Army"), ("deutsches museum", "Deutsches Museum"),
    ("national portrait gallery", "National Portrait Gallery"), ("staatsbibliothek zu berlin", "Staatsbibliothek zu Berlin"),
    ("bayerische staatsbibliothek", "Bayerische Staatsbibliothek"), ("europeana", "Europeana"),
)
_WIKI_ARCHIVE_RE = re.compile(r"\b((?:Landes|Stadt|Staats|Haupt|Kreis)archiv(?: [A-ZÄÖÜ][\w-]+){1,2})")


def wiki_source(meta: dict) -> str:
    """extmetadata Credit/Artist/ImageDescription içinden bilinen kurumu bulur; yoksa 'Wikimedia Commons'."""
    raw = " ".join(str((meta.get(k) or {}).get("value", "")) for k in ("Credit", "Artist", "ImageDescription"))
    txt = " ".join(re.sub(r"<[^>]+>", " ", raw).split())
    low = txt.lower()
    for key, name in _WIKI_INSTITUTIONS:
        if (re.search(rf"\b{re.escape(key)}\b", low) if key in ("nasa", "getty", "gallica") else key in low):
            return name
    m = _WIKI_ARCHIVE_RE.search(txt)
    return m.group(1) if m else "Wikimedia Commons"


def photo_year(meta: dict) -> str:
    """Wikimedia extmetadata'dan çekim yılı (DateTimeOriginal, yoksa DateTime değil: o yükleme tarihidir).
    Belirsizse ('circa', aralık, gelecek) boş döner: ekranda yanlış tarih göstermektense hiç göstermemek."""
    raw = str((meta.get("DateTimeOriginal") or {}).get("value", ""))
    txt = re.sub(r"<[^>]+>", " ", raw)
    years = {y for y in re.findall(r"\b(1[6-9]\d{2}|20\d{2})\b", txt) if int(y) <= config.now_local().year}
    if len(years) != 1 or re.search(r"\b(circa|ca\.|um|before|after|vor|nach|between|zwischen)\b", txt, re.I):
        return ""
    return years.pop()


OUTRO_LINE_ID = "outro_line"         # kapanış cümlesinin ses dosyası (src/outro.py okur)


class GoogleTTSError(RuntimeError):
    pass


def pitch_shift(path: Path, semitones: float) -> bool:
    """Sesi süresini değiştirmeden yarım ton kadar kalınlaştırır/inceltir (önce rubberband, olmazsa
    asetrate+atempo). Başarılıysa dosyanın yerine yazar."""
    if not semitones:
        return True
    f = 2 ** (semitones / 12)
    tmp = path.with_suffix(".pitch.mp3")
    for af in (f"rubberband=pitch={f:.5f}", f"asetrate=24000*{f:.5f},aresample=24000,atempo={1 / f:.5f}"):
        try:
            r = subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", str(path), "-af", af, "-ar", "24000",
                                "-b:a", "128k", str(tmp)], stdin=subprocess.DEVNULL, capture_output=True,
                               timeout=60)
        except (OSError, subprocess.TimeoutExpired):
            continue
        if r.returncode == 0 and tmp.exists() and tmp.stat().st_size > 2000:
            tmp.replace(path)
            return True
    tmp.unlink(missing_ok=True)
    return False
FETCH_WORKERS = 4
MAX_REUSE_PER_SOURCE = 3        # eksik kesit doldururken aynı görüntü en fazla bu kadar tekrar
AI_BUDGET_S = float(os.environ.get("AI_BUDGET_S", "1800"))          # AI görsellere toplam en fazla 30 dk
# Anahtarsız Pollinations: IP başına 45 sn'de 1 görsel (daha sık istek HTTP 402 FREE_LIMIT döndürür)
AI_MIN_INTERVAL_S = float(os.environ.get("AI_MIN_INTERVAL_S", "3" if config.POLLINATIONS_API_KEY else "46"))
AI_MAX_CONSEC_FAIL = 8
WIKI_MIN_INTERVAL_S = float(os.environ.get("WIKI_MIN_INTERVAL_S", "1.5"))   # Wikimedia indirmeleri arası bekleme
WIKI_THUMB_W = 1920             # Wikimedia standart küçük resim boyutu (standart dışı boyutlar sıkı kısıtlanır)
WIKI_FILES_MAX = 80             # bellekte tutulan indirilmiş Wikimedia dosyası
REFUSED_MAX = 5                 # bu kadar cümleye uymayan makale/konu görseli artık denenmez (indirme ve denetim hakkı)
ARTICLE_SOURCES_MAX = 8           # kaynak makale sayısı üst sınırı (her biri tek istek)
# Makale görsellerinden içerik olmayanlar (dosya adına göre): logo, simge, bayrak, arma, işaret
_ARTICLE_SKIP = re.compile(r"logo|icon|flag|wappen|coat[ _]of[ _]arms|emblem|symbol|piktogramm|pictogram|"
                           r"disambig|placeholder|commons-|wiki[ _]letter", re.I)
PIXABAY_API_KEY = os.environ.get("PIXABAY_API_KEY", "").strip()
# Internet Archive (archive.org): yalnızca belgesel koleksiyonlarındaki (_IA_COLLECTIONS) ve lisans adresi kamu malı
# olan filmler, olayın yılının çevresinde (ARCHIVE_FILM_YEARS). Bir film uzunluğuna göre en fazla
# ARCHIVE_FILM_USES_MAX kesitte (her seferinde farklı bölümü); bir videoda en fazla ARCHIVE_FILM_MAX farklı film ve
# ARCHIVE_FILM_CLIPS_MAX film kesiti.
ARCHIVE_FILM_ENABLED = os.environ.get("ARCHIVE_FILM_ENABLED", "1") != "0"
ARCHIVE_FILM_MAX = int(os.environ.get("ARCHIVE_FILM_MAX", "10"))
ARCHIVE_FILM_CLIPS_MAX = int(os.environ.get("ARCHIVE_FILM_CLIPS_MAX", "20"))
ARCHIVE_FILM_USES_MAX = 6
ARCHIVE_FILM_S_PER_USE = 60.0     # filmin her tam dakikası bir kesit (en az 1, en fazla ARCHIVE_FILM_USES_MAX)
ARCHIVE_FILM_MAX_MB = 150
ARCHIVE_FILM_MIN_S = 8.0
ARCHIVE_FILM_MIN_H = 360          # 240p arşiv kopyası 1080p'de çamur gibi görünür
ARCHIVE_CLIP_S = 14.0             # kesit başına kesilen bölüm (renderer gerekirse döngüye alır)
_IA_FORMATS = ("h.264", "h.264 ia", "mpeg4", "hires mpeg4")    # '512kb mpeg4' = 320x240: alınmaz
# Dönem filmi (20.12.2026 taraması): sorgu bu koleksiyonlarla ve yılla sınırlanınca konuya uyan gerçek görüntü çıkar
# (Pearl Harbor 18, Nürnberg 51, Berlin Duvarı 6 film); sınırsız aramada ilk sıraları uzun metrajlı filmler ve
# kullanıcı yüklemeleri alır (Content ID ve AB telif riski). Universal Newsreel 1929-67, ABD hükümet filmleri
# (FedFlix/usgovfilms: Ulusal Arşiv), Prelinger (eğitim/endüstri filmleri), II. Dünya Savaşı arşivi, kamu malı stok
# görüntü, NASA.
_IA_COLLECTIONS = ("universal_newsreels", "FedFlix", "usgovfilms", "prelinger", "wwIIarchive", "stock_footage", "nasa")
FILM_ERA_START = 1898             # bu yıldan önceki olayın filmi yoktur: arama yapılmaz
# Başlığı konuyu içermeyen (yalnızca açıklamasıyla eşleşen) film ancak kısa, tek haberlik bir kayıtsa alınır: birkaç
# haberi bir arada içeren makaradan ('Universal Newsreel Volume 35, Release 2', 'News of the Day 1943') ya da uzun
# filmden rastgele kesilen bölüm başka bir konuyu gösterebilir (20.12.2026 denemesi: Berlin Duvarı yerine tören).
ARCHIVE_FILM_DESC_MAX_S = 360.0
_IA_REEL = re.compile(r"\b(?:vol(?:ume)?|release|issue|no|nr|part|reel)\b\.?\s*#?\s*(?:\d+|[ivx]+\b)|#\s*\d+|"
                      r"news of the day|\bnewsreels?\b|\bdigest\b|\bmagazine\b|\bpictorial\b|\bcompilation\b", re.I)
ARCHIVE_FILM_YEARS = (-2, 5)      # olay yılının 2 yıl öncesi - 5 yıl sonrası (haber filmleri ve sonraki derlemeler)
TTS_RATE = os.environ.get("TTS_RATE", "-8%")   # anlatıcı biraz yavaş: belgesel temposu          # arka arkaya bu kadar başarısız AI denemesi -> bu çalışmada AI kapalı

_STOP = {
    "the", "and", "with", "from", "into", "onto", "over", "under", "of", "in", "on", "at", "to", "for", "by",
    "an", "its", "his", "her", "their", "this", "that", "these", "those", "while", "where", "which", "who",
    "is", "are", "was", "were", "be", "being", "very", "some", "lit", "dimly", "softly", "slowly", "scene",
    "shot", "view", "image", "photo", "cinematic", "dramatic", "moody", "dark", "light", "lighting", "shadows",
    "close", "wide", "angle", "background", "foreground", "atmosphere", "atmospheric", "single", "one",
}


def keywords(text: str, n: int = 4) -> str:
    """AI istem metninden stok arama sorgusu çıkarır: 'A dimly lit study with candles...' -> 'study candles ...'."""
    out: list[str] = []
    for w in re.findall(r"[a-zA-Z][a-zA-Z'-]+", (text or "").lower()):
        if len(w) < 3 or w in _STOP or w in out:
            continue
        out.append(w)
        if len(out) == n:
            break
    return " ".join(out)


# --------------------------------------------------------------------------- #
# Görsel uygunluk denetimi
# --------------------------------------------------------------------------- #
# Arşiv araması: başlıkta sayılmayan genel sözcükler
_GENERIC = _STOP | {"portrait", "photograph", "picture", "exterior", "interior", "up", "a", "s", "file",
                    "jpg", "jpeg", "png", "tif", "tiff", "webp", "datei"}
# Stok görselde tanınmış bir kişiyi gösteren etiketler: anlatılan kişi yerine başkasının yüzü görünür
_IDENTITY_TAGS = {
    "president", "presidential", "dictator", "pope", "celebrity", "obama", "trump", "biden", "clinton", "bush",
    "putin", "merkel", "scholz", "kohl", "macron", "erdogan", "ataturk", "hitler", "stalin", "lenin", "mao",
    "kennedy", "lincoln", "churchill", "gandhi", "mandela", "zelensky", "napoleon", "einstein",
}
# Arşiv kesitinin yedek stok sorgusu kişi tarif ediyorsa rastgele bir yüz gelir
_PERSON_WORDS = {
    "portrait", "politician", "businessman", "businesswoman", "man", "woman", "men", "women", "person", "people",
    "face", "leader", "president", "minister", "chancellor", "spy", "chief", "officer", "soldier", "commander",
    "manager", "executive", "industrialist", "accountant", "official", "banker", "lawyer", "judge", "general",
}
NEUTRAL_ARCHIVE_STOCK = "old archive documents"
# Kanıt kartı (arşiv kaydı bulunamayan arşiv kesiti): olgu metni graphics.draw_dossier ile çizilir
CARD = "kanıt kartı"
CARD_MAX_CHARS = 240             # kartın 6 satırına sığan olgu metni
CARD_T = 8.0                     # çizilen an: yazı ve damga animasyonu bitmiş olur
NEUTRAL_PERSON_AI = ("anonymous silhouette of a person standing by a window in a dim room, backlit, "
                     "face not visible")


def _norm(text: str) -> str:
    t = unicodedata.normalize("NFKD", (text or "").casefold().replace("ß", "ss"))
    return "".join(ch for ch in t if not unicodedata.combining(ch))


def _tokens(text: str) -> list[str]:
    return re.findall(r"[a-z0-9]+", _norm(text))


# İngilizce sorgu, Almanca başlıklı arşiv kaydı (Europeana: 'Glienicke Bridge' -> 'Glienicker Brücke'): sık geçen
# yer/nesne sözcükleri ve Almanca yer adları iki yönde eşleşir. Anahtarlar _norm biçiminde (ü -> u, ß -> ss).
_EQUIV_EN_DE = {
    "bridge": ("brucke",), "wall": ("mauer",), "church": ("kirche",), "castle": ("schloss", "burg"),
    "palace": ("schloss", "palast"), "station": ("bahnhof",), "street": ("strasse",), "square": ("platz",),
    "river": ("fluss",), "harbor": ("hafen",), "harbour": ("hafen",), "port": ("hafen",), "tower": ("turm",),
    "gate": ("tor",), "map": ("karte", "plan"), "letter": ("brief",), "newspaper": ("zeitung",), "city": ("stadt",),
    "town": ("stadt",), "house": ("haus",), "cathedral": ("dom", "kathedrale", "munster"), "monastery": ("kloster",),
    "abbey": ("abtei", "kloster"), "mine": ("bergwerk", "zeche", "grube"), "factory": ("fabrik", "werk"),
    "prison": ("gefangnis",), "border": ("grenze",), "island": ("insel",), "lake": ("see",), "mountain": ("berg",),
    "forest": ("wald",), "ship": ("schiff",), "train": ("zug", "eisenbahn"), "railway": ("eisenbahn", "bahn"),
    "airport": ("flughafen",), "airship": ("luftschiff",), "treasure": ("schatz",), "crown": ("krone",),
    "king": ("konig",), "queen": ("konigin",), "emperor": ("kaiser",), "empress": ("kaiserin",),
    "soldier": ("soldat", "soldaten"), "soldiers": ("soldaten",), "police": ("polizei",), "trial": ("prozess",),
    "court": ("gericht",), "murder": ("mord",), "spy": ("spion",), "document": ("dokument", "urkunde"),
    "ruins": ("ruine", "ruinen"), "fortress": ("festung",), "tomb": ("grab",), "grave": ("grab",),
    "cemetery": ("friedhof",), "library": ("bibliothek",), "university": ("universitat",), "school": ("schule",),
    "market": ("markt",), "canal": ("kanal",), "dam": ("damm", "staudamm", "talsperre"), "fire": ("brand",),
    "flood": ("hochwasser", "flut"), "earthquake": ("erdbeben",), "coin": ("munze",), "coins": ("munzen",),
    "stone": ("stein",), "stones": ("steine",), "bank": ("bank",), "bunker": ("bunker",), "embassy": ("botschaft",),
    "agreement": ("abkommen", "vertrag"), "treaty": ("vertrag",), "conference": ("konferenz",),
    "uprising": ("aufstand",), "war": ("krieg",), "airlift": ("luftbrucke",), "exchange": ("austausch",),
    "munich": ("munchen", "munchner"), "cologne": ("koln",), "vienna": ("wien",), "nuremberg": ("nurnberg",),
    "prague": ("prag",), "warsaw": ("warschau",), "moscow": ("moskau",), "rome": ("rom",), "venice": ("venedig",),
    "brunswick": ("braunschweig",), "hanover": ("hannover",), "bavaria": ("bayern",), "saxony": ("sachsen",),
    "prussia": ("preussen",), "austria": ("osterreich",), "switzerland": ("schweiz",), "germany": ("deutschland",),
    "berlin": ("berliner",), "glienicke": ("glienicker",),
}
_EQUIV: dict[str, set[str]] = {}
for _en, _des in _EQUIV_EN_DE.items():
    for _de in _des:
        _EQUIV.setdefault(_en, set()).add(_de)
        _EQUIV.setdefault(_de, set()).add(_en)


def title_matches(query: str, title: str) -> bool:
    """Arşiv sonucunun başlığı sorgunun anlamlı sözcüklerinin en az yarısını (ya da son sözcüğünü) içermeli.
    ('Stasi ID card' -> 'Putin-Stasi-Ausweis' reddedilir, 'Otto Graf Lambsdorff' -> '...Lambsdorff...' kabul).
    Sözcük Almanca/İngilizce karşılığıyla da eşleşir ('Glienicke Bridge' -> 'Glienicker Brücke')."""
    q = [w for w in dict.fromkeys(_tokens(query)) if w not in _GENERIC]
    if not q:
        return True
    if not person_name_fits(query, title):
        return False
    words = set(_tokens(title))
    flat = "".join(_tokens(title))
    def hit(w: str) -> bool:
        return any(v in words or (len(v) >= 4 and v in flat) for v in (w, *_EQUIV.get(w, ())))

    hits = sum(1 for w in q if hit(w))
    # son anlamlı sözcük çoğunlukla soyadı/yer adıdır: 'Otto Graf Lambsdorff' için 'Lambsdorff' yeterli
    surname = q[-1] if len(q[-1]) >= 5 and not q[-1].isdigit() else ""
    return hits >= 1 and (hits / len(q) >= 0.5 or bool(surname and hit(surname)))


def person_name_fits(query: str, title: str, portrait: bool = False) -> bool:
    """Sorgu kişi adı gibiyse ('Fritz Lang', 'Helmut Kohl') başlık o adı gerçekten taşımalı (20.12.2026 kapak denemesi).
    4 harfli ya da daha kısa soyad tek başına yetmez, ad bütün olarak geçmeli ('Fritz Lang', 'Lang, Fritz'): Almanca ve
    Felemenkçede bu soyadlar sıradan sözcüktür ('Hemd, lang …', 'Lang mouwloos vest', 'Stillleben mit Kohl', 'Mann
    mit Hut'). Yer ve nesne sözcüklü sorgular ('Berlin Wall' -> 'Berliner Mauer', 'Deutsche Bank') kişi sayılmaz.
    portrait=True (kapakta merkezdeki kişinin portresi; kişi olduğu bilinir): yer/nesne istisnası yok, adı taşıyan
    yer ya da kurum da kişi sayılmaz ('Konrad-Adenauer-Brücke', 'Willy-Brandt-Haus'). Kişi adı gibi olmayan sorgu
    (küçük harfli sözcük, tek sözcük, tireli ad) her zaman uyar."""
    words = re.findall(r"[^\W\d_]+", query or "")
    if len(words) < 2 or len(words) > 4 or "-" in (query or "") or not all(w[0].isupper() for w in words):
        return True
    names = [_norm(w) for w in words]
    if not portrait and any(n in _EQUIV for n in names):
        return True
    toks = _tokens(title)
    if len(names[-1]) <= 4:
        k = len(names)
        whole = (any(toks[i:i + k] == names for i in range(len(toks))) or "".join(names) in "".join(toks)
                 or any(toks[i:i + 2] == [names[-1], names[0]] for i in range(len(toks))))
        if not whole:
            return False
    return not (portrait and re.search(rf"(?<!\w){re.escape(words[-1])}-[^\W\d_]", title or ""))


def shows_known_person(*texts: str) -> bool:
    return any(w in _IDENTITY_TAGS for t in texts for w in _tokens(t))


def depicts_person(query: str) -> bool:
    return any(w in _PERSON_WORDS for w in _tokens(query))


def query_year(text: str) -> int | None:
    """Sorgudaki ilk yıl ('Berlin Wall 1961' -> 1961); yoksa None."""
    m = re.search(r"(?<!\d)(1[5-9]\d\d|20\d\d)(?!\d)", text or "")
    return int(m.group(1)) if m else None


def era_year(plan) -> int | None:
    """Konunun yılı: açılış kartının yılı, yoksa olgularda en sık geçen yıl (dönem filmi bu yılın çevresinde aranır)."""
    y = query_year(str(getattr(plan, "case_year", "") or ""))
    if y:
        return y
    years = Counter(y for f in getattr(plan, "facts", None) or [] if (y := query_year(str(f.year or ""))))
    return years.most_common(1)[0][0] if years else None


@dataclass
class Credit:
    kind: str       # wikimedia | europeana | loc | ... | pexels_video | pixabay_photo | cloudflare_flux
    title: str
    url: str
    license: str
    author: str = ""        # CC BY atfı (açıklamadaki "Bildnachweise")
    license_url: str = ""


class MediaGenerator:
    def __init__(self, plan: ProductionPlan):
        self.plan = plan
        self.lang = config.get_lang(plan.language)
        self.scenes_dir = config.SCENES_DIR
        self.audio_dir = config.AUDIO_DIR
        self.scenes_dir.mkdir(parents=True, exist_ok=True)
        self.audio_dir.mkdir(parents=True, exist_ok=True)
        # Wikimedia, iletişim bilgisi içeren User-Agent ister; diğer servisler için standart oturum.
        self.wiki = requests.Session()
        self.wiki.headers["User-Agent"] = (
            f"MakroKontextBot/3.2 (https://github.com/caginerguc/yt-docu-studio; "
            f"{config.WIKI_CONTACT or 'contact-not-set'})"
        )
        self.http = requests.Session()
        self._used: set[str] = set()
        self._lock = threading.Lock()
        self._ai_lock = threading.Lock()
        self._cache: dict[tuple[str, str], list] = {}
        self.credits: list[Credit] = []
        self.stats: Counter = Counter()
        self.errors: Counter = Counter()
        self.pexels_ok = config.PEXELS_ENABLED and bool(config.PEXELS_API_KEY) and config.STOCK_ENABLED
        self.pexels_note = "" if self.pexels_ok else "Pexels API anahtarı vermiyor; stok görüntü Pixabay'den"
        self.ai_ok = True
        self.ai_spent = 0.0
        self._ai_last = 0.0
        self._ai_auth_fail = 0
        self._ai_consec_fail = 0
        self._ai_dead: set[str] = set()       # bu çalışmada devre dışı Pollinations adresleri / adres|model
        self._ai_used: set[str] = set()
        self._wiki_lock = threading.Lock()
        self._wiki_last = 0.0
        self.pixabay_ok = bool(PIXABAY_API_KEY)
        self.ia_ok = ARCHIVE_FILM_ENABLED
        self.archives = Archives(self._get_json)
        self.check = ImageCheck(plan)              # görüntü cümleye uyuyor mu (src/image_check.py)
        self._tries: Counter = Counter()           # (kesit, arşiv|stok) -> bakılan aday sayısı
        self._unfit: set[tuple[str, str]] = set()  # (cümle, kaynak): bu cümlede reddedildi, yeniden indirilmez
        self._spare: dict[str, dict] = {}          # kesit -> "idare eder" bulunan en iyi arşiv görseli
        self._weak_use: set[int] = set()           # yapay zekâ yerine bu stok görüntüyü alacak kesitler
        self._reuse_fit: dict[tuple[str, str], tuple[str, float]] = {}     # (cümle, görüntü) -> tekrar denetimi
        self._weak: dict[str, dict] = {}           # kesit -> denetimden geçemeyen stokların en iyisi
        self._ai_wait: dict[tuple[str, int], Callable[[], bool]] = {}      # denetim açıkken ertelenen yapay zekâ adımı
        self.archive_sources: Counter = Counter()  # kurum -> kesit sayısı (rapor)
        self.cc_by_used = 0                        # CC BY görsel sayısı (açıklamadaki atıf listesi sınırı)
        # Arşiv kesitlerinin (archive_photo) sonunda neyle dolduğu ve başlık filtresine takılan örnekler (rapor)
        self.shot_outcomes: Counter = Counter()
        self.title_rejects: dict[str, list[str]] = {}
        self.film_story = fiction.film_story(plan)     # konusu film olan belgeselde kurmaca süzgeci kapalı
        self.fiction_rejects: dict[str, str] = {}      # alınmayan film fotoğrafı ve çizgi filmler: ad -> kaynak (rapor)
        self._card_wait: dict[tuple[str, int], list] = {}   # kanıt kartı kararını bekleyen kesitlerin kalan zinciri
        self.cards = 0
        self.doc_facts: set[str] = set()    # ekranda belgesiyle gösterilen olgular (ayrıca kanıt kartı olmaz)
        self.doc_cards = 0                  # alıntı kartı sayısı (ANLAGE numarası kanıt kartlarından önce)
        self._refused: Counter = Counter()          # görsel -> kaç cümleye uymadı
        self._wiki_files: dict[str, requests.Response] = {}
        self._articles: list[dict] | None = None    # kaynak makalelerin görselleri (bir kez çekilir)
        self._article_lock = threading.Lock()
        self._archive_net_fail: Counter = Counter()
        self.cf_ok = bool(config.CF_ACCOUNT_ID and config.CF_API_TOKEN)
        if not config.POLLINATIONS_ENABLED:
            self.ai_ok = False                     # Pollinations kapalı (varsayılan); AI yalnızca Cloudflare FLUX
        self._ia_lock = threading.Lock()
        self._ia_films: dict[str, dict] = {}      # kimlik -> {"path", "dur", "uses", "title", "year", "url"} | {"bad"}
        self.film_clips = 0                        # bu videodaki dönem filmi kesitleri (ARCHIVE_FILM_CLIPS_MAX)
        self._context: list[dict] | None = None    # aynı konunun dönem filmleri (ilk ihtiyaçta bir kez aranır)
        self._context_lock = threading.Lock()
        self._context_no: set[str] | None = None   # dönem filmi girmeyen cümleler (açılış, Short)
        self._context_seen: set[tuple[str, str, int]] = set()      # (cümle, film, bölüm): denendi
        self._context_acts: Counter = Counter()
        self.context_clips = 0
        self.film_for_stock = 0                    # bunların kaçı stok (Symbolbild) kesitinin yerine geçti
        self.film_year = era_year(plan)            # konunun yılı; FILM_ERA_START'tan önceyse film aranmaz
        self._film_anchors: dict[str, str] | None = None
        # Kesit dosyası -> kaynak türü (archive | stock | ai | blank), başlık, yıl. Renderer ekrandaki etiketleri
        # (BEWEISSTÜCK kartı, KI-ILLUSTRATION, SYMBOLBILD) buradan çizer: output/shots.json
        self.origins: dict[str, dict] = {}
        self.thumb_origin: dict | None = None      # kapak arka planı arşiv kesitindense onun kaynağı (açılış kesiti)
        self.thumb_rejected: set[str] = set()       # kapak güvenlik denetimine takılan görseller (yedekte de kullanılmaz)
        try:
            self.origins = json.loads(SHOTS_JSON.read_text(encoding="utf-8")) if SHOTS_JSON.exists() else {}
        except (OSError, ValueError):
            self.origins = {}

    # ================================================================== #
    # Yardımcılar
    # ================================================================== #
    def _claim(self, key: str) -> bool:
        """Aynı kaynağın aynı videoda tekrar kullanılmasını engeller."""
        with self._lock:
            if key in self._used:
                return False
            self._used.add(key)
            return True

    def _candidate(self, key: str, path: Path, kind: str) -> bool:
        """Aday indirilsin mi: başka kesitte kullanılmadı, bu cümlede reddedilmedi, kesitin deneme hakkı bitmedi."""
        sid = path.name.split("_shot")[0]
        # dosya adıyla sayılır: stok videosu (.mp4) ve fotoğrafı (.jpg) ayrı hak kullanır. 23.12.2026'da dört video
        # uymayınca fotoğraflara hiç bakılmadı ve 37 kesit yapay zekâya kaldı
        if (sid, key) in self._unfit or self._tries[(path.name, kind)] >= config.IMAGE_CHECK_TRIES:
            return False
        return self._claim(key)

    def _accept(self, key: str, path: Path, kind: str, provider: str, title: str, commit: Callable[[Path], None],
                cc_by: bool = False) -> bool:
        """İndirilen görüntüyü denetler; uygunsa commit(path) (atıf, köken, sayaç) çağrılır. Değilse dosya silinir ve
        kaynak başka cümleler için serbest kalır. Arşivde "idare eder" bulunan en iyi aday yedekte tutulur; stokta
        ve kanıt kartından sonra denenen eşleşmesiz makale görselinde "idare eder" yeterlidir."""
        verdict, score = self.check.verdict(path.name.split("_shot")[0], path, title, provider)
        if verdict in (SKIP, FIT) or (verdict == OK and kind not in ("archive", "topic")):
            commit(path)
            return True
        self.archives.count(provider, "uymuyor")
        with self._lock:
            self._tries[(path.name, kind)] += 1
            self._refused[key] += verdict != OK
            self._unfit.add((path.name.split("_shot")[0], key))
            self._used.discard(key)
            # uymayan stokların en iyisi yalnızca yapay zekâ sınırı aşılacaksa kullanılır (_fill_missing)
            store, tag = (self._weak, "_weak_") if kind == "stock" else (self._spare, "_spare_")
            old = store.get(path.stem)
            keep = (verdict == OK or kind == "stock" and score >= config.IMAGE_FIT_FILL) and (
                old is None or score > old["score"])
            if keep:
                file = self.scenes_dir / f"{tag}{path.name}"
                if old:
                    old["file"].unlink(missing_ok=True)
                path.replace(file)
                store[path.stem] = {"score": score, "file": file, "key": key, "commit": commit, "cc_by": cc_by}
        if not keep:
            path.unlink(missing_ok=True)
        return False

    def _use_spare(self, img: Path, store: dict[str, dict] | None = None) -> bool:
        """Kesit için "idare eder" bulunan en iyi arşiv görüntüsü (daha iyisi ve kanıt kartı yoksa); store=self._weak:
        denetimin sınırına yaklaşan en iyi stok görüntü."""
        sp = (self._spare if store is None else store).pop(img.stem, None)
        if not sp:
            return False
        if sp["cc_by"] and not self._reserve_cc_by():
            sp["file"].unlink(missing_ok=True)
            return False
        if not self._claim(sp["key"]):
            sp["file"].unlink(missing_ok=True)
            if sp["cc_by"]:
                self._release_cc_by()
            return False
        path = img.with_suffix(sp["file"].suffix)
        sp["file"].replace(path)
        sp["commit"](path)
        return True

    def _count(self, name: str) -> None:
        with self._lock:
            self.stats[name] += 1

    def _credit(self, c: Credit) -> None:
        with self._lock:
            self.credits.append(c)

    def _origin(self, path: Path, kind: str, title: str = "", year: str = "", url: str = "", **extra: str) -> None:
        """extra: media ('film') ve source ('Internet Archive'); BEWEISSTÜCK kartı bunlarla yazılır."""
        with self._lock:
            self.origins[path.name] = {"kind": kind, "title": title[:160], "year": year, "url": url, **extra}

    def write_origins(self) -> Path:
        with self._lock:
            SHOTS_JSON.write_text(json.dumps(self.origins, ensure_ascii=False, indent=1), encoding="utf-8")
        return SHOTS_JSON

    def _fail(self, provider: str, code: str, detail: str = "") -> None:
        key = f"{provider} {code}"
        with self._lock:
            self.errors[key] += 1
            first = self.errors[key] == 1
        if first:   # her (sağlayıcı, kod) çifti için bir kez: log kirlenmez ama sebep görünür
            log.warning("[%s] istek başarısız: %s %s", provider, code, " ".join(detail.split())[:180])

    @staticmethod
    def _save_image(data: bytes, path: Path, min_width: int = 0) -> bool:
        """Görseli doğrular, RGB JPEG'e çevirir, gereksiz büyükse küçültür."""
        if len(data) < config.MIN_IMAGE_BYTES:
            return False
        try:
            with Image.open(BytesIO(data)) as im:
                im.load()
                if im.width < min_width:
                    return False
                if im.mode != "RGB":
                    im = im.convert("RGB")
                if max(im.size) > MAX_IMAGE_EDGE:
                    im.thumbnail((MAX_IMAGE_EDGE, MAX_IMAGE_EDGE), Image.LANCZOS)
                path.parent.mkdir(parents=True, exist_ok=True)
                im.save(path, "JPEG", quality=92)
            return True
        except Exception as e:  # bozuk/HTML/desteklenmeyen dosya
            log.debug("Görsel reddedildi (%s): %s", path.name, e)
            return False

    @staticmethod
    def _body(r: requests.Response) -> str:
        ctype = r.headers.get("Content-Type", "")
        return r.text[:200] if ("text" in ctype or "json" in ctype) else ""

    def _fetch(self, url: str, provider: str, session: requests.Session | None = None,
               **kw) -> requests.Response | None:
        """Her durum kodunda yanıtı döndürür; ağ hatasında None (hata kaydedilir)."""
        try:
            return (session or self.http).get(url, timeout=kw.pop("timeout", HTTP_TIMEOUT), **kw)
        except requests.RequestException as e:
            self._fail(provider, type(e).__name__, str(e))
            return None

    def _get(self, url: str, provider: str, session: requests.Session | None = None,
             **kw) -> requests.Response | None:
        """Yalnızca 200 yanıtı döndürür; diğerlerini sağlayıcı/kod bazında kaydeder."""
        r = self._fetch(url, provider, session, **kw)
        if r is None:
            return None
        if r.status_code != 200:
            self._fail(provider, f"HTTP {r.status_code}", self._body(r))
            return None
        return r

    # ================================================================== #
    # Ön kontrol
    # ================================================================== #
    @staticmethod
    def _pexels_headers() -> dict:
        return {"Authorization": config.PEXELS_API_KEY}

    def check_providers(self) -> None:
        """Pexels'i tek istekle sınar; anahtar reddedilirse 100'lerce boş istek atmadan kapatır."""
        from src import archives as A
        missing = [n for n, k in (("EUROPEANA_API_KEY", A.EUROPEANA_API_KEY),
                                  ("SMITHSONIAN_API_KEY", A.SMITHSONIAN_API_KEY)) if not k]
        log.info("Arşiv kaynakları: %s%s", ", ".join(self.archives.providers()) or "kapalı",
                 f" (anahtar yok: {', '.join(missing)})" if missing else "")
        if not self.cf_ok:
            log.info("Cloudflare FLUX anahtarı yok (CF_ACCOUNT_ID / CF_API_TOKEN); AI görseli %s.",
                     "Pollinations ile" if self.ai_ok else "kapalı, eksik kesit en yakın gerçek görüntüyle dolar")
        else:
            # FLUX yalnızca son çare: çoğu çalışmada hiç çağrılmaz. Token'ın geçerli olduğu baştan, görsel üretmeden
            # (kota harcamadan) doğrulanır; hesap token'ı ve kullanıcı token'ı için iki adres.
            verified = ""
            for url in (f"https://api.cloudflare.com/client/v4/accounts/{config.CF_ACCOUNT_ID}/tokens/verify",
                        "https://api.cloudflare.com/client/v4/user/tokens/verify"):
                r = self._fetch(url, "cloudflare", headers={"Authorization": f"Bearer {config.CF_API_TOKEN}"},
                                timeout=20)
                try:
                    ok = r is not None and r.status_code == 200 and bool(r.json().get("success"))
                except ValueError:
                    ok = False
                if ok:
                    verified = (r.json().get("result") or {}).get("status", "active")
                    break
            if verified:
                log.info("Cloudflare token geçerli (%s); FLUX son çare olarak hazır.", verified)
            else:
                log.warning("Cloudflare token doğrulanamadı (CF_ACCOUNT_ID / CF_API_TOKEN); FLUX gerekirse yine "
                            "denenecek.")
        if self.pixabay_ok:
            r = self._fetch("https://pixabay.com/api/", "pixabay", params={"key": PIXABAY_API_KEY, "q": "forest",
                                                                           "per_page": 3})
            if r is not None and r.status_code == 200:
                log.info("Pixabay bağlantısı tamam.")
            elif r is not None:
                self.pixabay_ok = False
                log.error("Pixabay anahtarı REDDEDİLDİ (HTTP %d: %s). PIXABAY_API_KEY secret'ını kontrol et.",
                          r.status_code, " ".join(self._body(r)[:120].split()))
        else:
            log.warning("PIXABAY_API_KEY yok: Pixabay kapalı.")
        if not self.pexels_ok:
            log.info("Pexels kapalı (%s).", self.pexels_note)
            return
        r = self._fetch("https://api.pexels.com/v1/search", "pexels", params={"query": "forest", "per_page": 1},
                        headers=self._pexels_headers())
        if r is None:
            log.warning("Pexels ön kontrolü ağ hatası verdi; yine de denenecek.")
            return
        if r.status_code == 200:
            log.info("Pexels bağlantısı tamam (bu saat kalan istek: %s).", r.headers.get("X-Ratelimit-Remaining", "?"))
            return
        body = " ".join(self._body(r)[:160].split())
        if r.status_code in (401, 403):
            self.pexels_ok = False
            self.pexels_note = f"HTTP {r.status_code}: anahtar reddedildi"
            log.error("Pexels anahtarı REDDEDİLDİ (HTTP %d: %s). GitHub > Settings > Secrets > PEXELS_API_KEY "
                      "değerini kontrol et (yalnızca anahtarın kendisi, başında 'Bearer' olmadan).", r.status_code, body)
        elif r.status_code == 429:
            self.pexels_ok = False
            self.pexels_note = "HTTP 429: saatlik istek limiti dolu"
            log.error("Pexels saatlik istek limiti dolu (HTTP 429); bu çalışmada Pexels kapalı.")
        else:
            log.warning("Pexels ön kontrolü HTTP %d döndü (%s); yine de denenecek.", r.status_code, body)

    # ================================================================== #
    # Wikimedia Commons (yalnızca PD / CC0)
    # ================================================================== #
    @staticmethod
    def _license_ok(meta: dict) -> tuple[bool, str]:
        """Kamu malı / CC0 ya da (CC_BY_IMAGES açıksa) CC BY. İkinci değer lisansın adı ('CC BY 4.0' biçiminde)."""
        short = str(meta.get("LicenseShortName", {}).get("value", "")).lower()
        lic = str(meta.get("License", {}).get("value", "")).lower()
        ok = ("public domain" in short or "cc0" in short or "cc0" in lic or lic.startswith("pd")
              or any(a == short or a == lic for a in config.WIKIMEDIA_ALLOWED_LICENSES))
        if not ok and config.CC_BY_IMAGES:
            label = cc_by(short)[0] or cc_by(lic)[0]
            if label:
                return True, label
        return ok, short or lic

    def _wiki_candidates(self, query: str, limit: int = 20) -> list[dict]:
        key = ("wiki", f"{query.lower()}|{limit}")
        with self._lock:
            if key in self._cache:
                return self._cache[key]
        params = {
            "action": "query", "format": "json", "generator": "search",
            "gsrsearch": f"{query} filetype:bitmap", "gsrnamespace": 6, "gsrlimit": limit,
            "prop": "imageinfo", "iiprop": "url|size|mime|extmetadata", "iiurlwidth": WIKI_THUMB_W,
        }
        self.archives.count("wikimedia", "sorgu")
        r = self._get("https://commons.wikimedia.org/w/api.php", "wikimedia", self.wiki, params=params)
        out: list[dict] = []
        if r:
            try:
                pages = sorted(r.json().get("query", {}).get("pages", {}).values(), key=lambda p: p.get("index", 99))
            except ValueError:
                pages = []
            out = self._wiki_pages(pages, "wikimedia")
        with self._lock:
            self._cache[key] = out
        return out

    def _wiki_pages(self, pages: list[dict], provider: str) -> list[dict]:
        """MediaWiki imageinfo sayfaları -> kullanılabilir görsel adayları (biçim, boyut, lisans süzgeci; CC BY atfı).
        provider: wikimedia (Commons araması) | wikipedia (kaynak makalelerdeki görseller)."""
        self.archives.count(provider, "sonuç", len(pages))
        out: list[dict] = []
        for p in pages:
            info = (p.get("imageinfo") or [{}])[0]
            if info.get("mime") not in ("image/jpeg", "image/png", "image/tiff", "image/webp"):
                self.archives.count(provider, "biçim")
                continue
            if int(info.get("width", 0)) < MIN_IMAGE_WIDTH:
                self.archives.count(provider, "boyut")
                continue
            meta = info.get("extmetadata", {})
            ok, lic = self._license_ok(meta)
            url = info.get("thumburl") or info.get("url")
            if not ok:
                self.archives.count(provider, "lisans")
                continue
            if not url:
                continue
            about = " ".join(plain(meta.get(k, {}).get("value", ""), 600) for k in ("ObjectName", "ImageDescription"))
            if self._fiction(provider, p.get("title", ""), about, str(meta.get("Categories", {}).get("value", ""))):
                continue
            # açıklama: makale görselini konuyla eşleştirmek için (dosya adı çoğu zaman 'IMG_1234.jpg')
            desc = " ".join(plain(meta.get(k, {}).get("value", ""), 200) for k in ("ObjectName", "ImageDescription"))
            c = {"url": url, "title": p.get("title", ""), "page": info.get("descriptionurl", url), "license": lic,
                 "year": photo_year(meta), "source": wiki_source(meta), "desc": desc.strip()}
            if lic.startswith("CC BY"):
                # atıf: yazar (HTML'siz), lisans adresi, kısa kalıcı bağlantı (açıklamaya sığsın). Commons dışındaki
                # vikide sayfa kimliği o vikinin kimliğidir: orada dosyanın kendi kısa adresi kullanılır.
                c["author"] = (plain(meta.get("Artist", {}).get("value", ""), 50)
                               or plain(meta.get("Credit", {}).get("value", ""), 50) or "unbekannt")
                c["license_url"] = (str(meta.get("LicenseUrl", {}).get("value", "")).strip() or cc_by(lic)[1])
                if info.get("descriptionshorturl"):
                    c["page"] = info["descriptionshorturl"]
                elif provider == "wikimedia" and p.get("pageid"):
                    c["page"] = f"https://commons.wikimedia.org/?curid={p['pageid']}"
            out.append(c)
        return out

    def _wiki_download(self, url: str) -> requests.Response | None:
        """Wikimedia dosya sunucusu paralel indirmeyi 429 ile keser: sıralı indir, gerekirse bekle ve tekrar dene."""
        with self._wiki_lock:
            if url in self._wiki_files:             # aynı fotoğraf başka cümleler için yeniden indirilmez
                return self._wiki_files[url]
            for attempt in range(4):
                wait = WIKI_MIN_INTERVAL_S - (time.monotonic() - self._wiki_last)
                if wait > 0:
                    time.sleep(wait)
                r = self._fetch(url, "wikimedia-dosya", self.wiki, timeout=30)
                self._wiki_last = time.monotonic()
                if r is None:
                    return None
                if r.status_code == 200:
                    if len(self._wiki_files) < WIKI_FILES_MAX:
                        self._wiki_files[url] = r
                    return r
                self._fail("wikimedia-dosya", f"HTTP {r.status_code}", self._body(r))
                if r.status_code != 429:
                    return None
                ra = r.headers.get("Retry-After", "")
                time.sleep(min(float(ra) if ra.isdigit() else 5 * 2 ** attempt, 60))
        return None

    def _wikimedia(self, query: str, path: Path) -> bool:
        if not query:
            return False
        for c in self._wiki_candidates(query):
            if not title_matches(query, c["title"]):
                log.debug("Wikimedia sonucu konuyla eşleşmiyor, atlandı: %s (sorgu: %s)", c["title"], query)
                self._title_reject("wikimedia", query, c["title"])
                continue
            if self._take_wiki(c, path, "wikimedia"):
                return True
        return False

    def _take_wiki(self, c: dict, path: Path, provider: str, kind: str = "archive") -> bool:
        """Wikimedia/Wikipedia adayını indirir ve kaydeder (CC BY sınırı, tekrar kontrolü, atıf, BEWEISSTÜCK)."""
        cc = "author" in c
        if cc and not self._reserve_cc_by():
            self.archives.count(provider, "cc_by_sınırı")
            return False
        if not self._candidate(c["url"], path, kind):
            self.archives.count(provider, "tekrar")
            if cc:
                self._release_cc_by()
            return False
        img = self._wiki_download(c["url"])
        if img and self._save_image(img.content, path, MIN_IMAGE_WIDTH):
            def commit(p: Path) -> None:
                self._credit(Credit("wikimedia", c["title"], c["page"], c["license"], c.get("author", ""),
                                    c.get("license_url", "")))
                src = c.get("source") or "Wikimedia Commons"
                self._origin(p, "archive", c["title"], c.get("year", ""), c["page"], source=src)
                self._count("archive_photo")
                self.archives.count(provider, "kabul")
                with self._lock:
                    self.archive_sources[f"{provider}: {src}"] += 1

            if self._accept(c["url"], path, kind, provider, f"{c['title']} {c.get('desc', '')}", commit, cc):
                return True
        else:
            self.archives.count(provider, "indirme")
        if cc:
            self._release_cc_by()
        return False

    # ================================================================== #
    # Kaynak Wikipedia makalelerindeki görseller: konuyla ilgili oldukları kesin (makalenin editörleri seçmiş)
    # ================================================================== #
    def _article_pool(self) -> list[dict]:
        """Planın kaynak makalelerindeki görseller (bir kez çekilir). Logo, simge, bayrak, arma atlanır."""
        with self._article_lock:
            if self._articles is not None:
                return self._articles
            out: list[dict] = []
            n = 0
            for src in (getattr(self.plan, "sources", None) or [])[:ARTICLE_SOURCES_MAX]:
                m = re.match(r"https?://([a-z][a-z-]{1,11})\.(?:m\.)?wikipedia\.org/wiki/([^?#]+)", src.url or "")
                if not m:
                    continue
                lang, title = m.group(1), unquote(m.group(2)).replace("_", " ")
                params = {"action": "query", "format": "json", "generator": "images", "titles": title,
                          "gimlimit": 50, "redirects": 1, "prop": "imageinfo", "iiprop": "url|size|mime|extmetadata",
                          "iiurlwidth": WIKI_THUMB_W}
                self.archives.count("wikipedia", "sorgu")
                r = self._get(f"https://{lang}.wikipedia.org/w/api.php", "wikipedia", self.wiki, params=params)
                if not r:
                    continue
                try:
                    pages = list(r.json().get("query", {}).get("pages", {}).values())
                except ValueError:
                    continue
                n += 1
                skip = [p for p in pages if _ARTICLE_SKIP.search(p.get("title", ""))]
                self.archives.count("wikipedia", "biçim", len(skip))
                for c in self._wiki_pages([p for p in pages if p not in skip], "wikipedia"):
                    if all(c["url"] != o["url"] for o in out):
                        c["article"] = src.title
                        out.append(c)
            if n:
                log.info("Kaynak makalelerdeki görseller: %d aday (%d makale).", len(out), n)
            out += self._topic_pool({o["title"].split(":", 1)[-1] for o in out})
            self._articles = out
            return out

    def _topic_names(self) -> list[str]:
        """Konunun adı (ana kaynak makalenin başlığı) ve kesitlerde en az iki kez geçen konu adları (en çok üç ad).
        Başlıktaki ayraç aramayı daraltır ama adın parçası değildir: 'Metropolis (Film)'."""
        first = next((s for s in (getattr(self.plan, "sources", None) or []) if "wikipedia.org/wiki/" in (s.url or "")), None)
        names = [first.title.strip()] if first else []
        seen = Counter(" ".join((getattr(sh, "archive_subject", "") or "").split())
                       for s in self.plan.sentences() for sh in s.shots)
        names += [n for n, k in seen.most_common(4) if n and k >= 2]
        return [n for i, n in enumerate(names) if n and _norm(n) not in {_norm(x) for x in names[:i]}][:3]

    def _topic_pool(self, have: set[str]) -> list[dict]:
        """Konunun Commons'taki serbest fotoğrafları (ad başına tek arama; dosya adı ya da açıklaması konuyu adıyla
        içermeli). Kesit başına arama yalnızca 20 sonuca ve dosya adına bakıyordu: Gundremmingen belgeselinde ~214
        dosyadan 4'ü kullanılabildi (23.12.2026)."""
        out: list[dict] = []
        names = self._topic_names()
        for name in names:
            m = re.fullmatch(r"(.+?)\s*\(([^)]*)\)", name)
            name, extra = m.groups() if m else (name, "")
            for c in self._wiki_candidates(f'"{name}" {extra}'.strip(), config.TOPIC_POOL_MAX):
                file = c["title"].split(":", 1)[-1]
                if file in have or _ARTICLE_SKIP.search(file) or not title_matches(name, f"{file} {c.get('desc', '')}"):
                    continue
                have.add(file)
                out.append({**c, "article": name, "topic": True})
        out = out[:config.TOPIC_POOL_MAX]
        if names:
            log.info("Konunun Commons fotoğrafları: %d serbest aday (%s).", len(out), ", ".join(names))
        return out

    def _article_image(self, queries: tuple[str, ...], path: Path, match: bool = True) -> bool:
        """match=True: görselin adı/açıklaması kesitin konusuyla eşleşmeli. False: kalan herhangi bir makale görseli
        (kanıt kartından sonra, stok fotoğraftan önce; kişi kesitlerinde kullanılmaz)."""
        qs = [q for q in queries if q]
        if match and not qs:
            return False
        pool = self._article_pool()
        if match:                       # sorguyla en çok ortak sözcüğü olan önce ("... Reaktorgebäude 1970")
            words = {w for q in qs for w in _tokens(q) if w not in _GENERIC}
            pool = sorted(pool, key=lambda c: -len(words & set(_tokens(f"{c['title']} {c.get('desc', '')}"))))
        for c in pool:
            if match and not any(title_matches(q, f"{c['title']} {c.get('desc', '')}") for q in qs):
                continue
            if self._refused[c["url"]] >= REFUSED_MAX:
                continue
            # konunun Commons fotoğraflarının deneme hakkı ayrıdır: müze arşivlerinin hakkını bitirmesinler
            kind = "article" if not match else "topic" if c.get("topic") else "archive"
            if self._take_wiki(c, path, "wikimedia" if c.get("topic") else "wikipedia", kind):
                return True
        return False

    def _reserve_cc_by(self) -> bool:
        """CC BY görseli için yer ayırır; açıklamadaki atıf listesi CC_BY_MAX_PER_VIDEO'yu geçmez."""
        with self._lock:
            if self.cc_by_used >= config.CC_BY_MAX_PER_VIDEO:
                return False
            self.cc_by_used += 1
            return True

    def _release_cc_by(self) -> None:
        with self._lock:
            self.cc_by_used = max(0, self.cc_by_used - 1)

    def _fiction(self, provider: str, title: str, about: str = "", categories: str = "", moving: bool = False) -> bool:
        """Sinema filmi fotoğrafı ya da çizgi film mi? Gerçek belge gibi gösterilmesin diye hiç alınmaz (src/fiction.py)."""
        name = title.split(":", 1)[-1] if title.startswith(("File:", "Datei:")) else title
        if self.film_story or not fiction.is_fiction(f"{name} . {about}", categories, moving):
            return False
        with self._lock:
            self.fiction_rejects.setdefault(" ".join(name.split())[:90], provider)
        return True

    def _title_reject(self, provider: str, query: str, title: str) -> None:
        self.archives.count(provider, "başlık")
        with self._lock:
            ex = self.title_rejects.setdefault(provider, [])
            if len(ex) < 3:
                ex.append(f"'{query[:40]}' ≠ '{' '.join(title.split())[:60]}'")

    # ================================================================== #
    # Müze ve kütüphane arşivleri (src/archives.py): Europeana, Library of Congress, Smithsonian, Met
    # ================================================================== #
    def _get_json(self, url: str, provider: str, params: dict):
        r = self._fetch(url, provider, params=params, timeout=40)
        if r is None:
            # ağ hatası/zaman aşımı: LoC #64'te 40 sn'de yanıt vermedi; 4 kez üst üste olursa bu çalışmada kapanır
            with self._lock:
                self._archive_net_fail[provider] += 1
                n = self._archive_net_fail[provider]
            if n >= 4 and provider not in self.archives.dead:
                self.archives.dead.add(provider)
                log.warning("[%s] %d istek üst üste yanıtsız kaldı; bu çalışmada kapalı.", provider, n)
            return None
        with self._lock:
            self._archive_net_fail[provider] = 0
        if r.status_code == 410:              # adres kalıcı olarak kaldırıldı: tam mesaj yeni adresi söyler
            log.error("[%s] HTTP 410 (adres kaldırılmış): %s", provider, " ".join((r.text or "").split())[:600])
        if r.status_code != 200:
            self._fail(provider, f"HTTP {r.status_code}", self._body(r))
            if r.status_code in (401, 403, 410, 429) and provider not in self.archives.dead:
                # anahtar reddi ya da hız sınırı (LoC aşımda bir saat engeller): bu çalışmada o kaynağa istek atılmaz
                self.archives.dead.add(provider)
                secret = {"europeana": "EUROPEANA_API_KEY", "smithsonian": "SMITHSONIAN_API_KEY"}.get(provider)
                log.error("[%s] HTTP %d; bu çalışmada kapalı.%s", provider, r.status_code,
                          f" GitHub secret'ını kontrol et ({secret})." if secret and r.status_code != 429 else "")
            return None
        try:
            return r.json()
        except ValueError:
            self._fail(provider, "JSON değil", self._body(r))
            if provider == "loc" and provider not in self.archives.dead:
                # loc.gov yoğunlukta JSON yerine doğrulama sayfası (CAPTCHA) döndürür: istek atmaya devam etmek
                # engeli uzatır, bu çalışmada bırakılır
                self.archives.dead.add(provider)
                log.warning("[loc] JSON yerine HTML (doğrulama sayfası) döndü; bu çalışmada kapalı.")
            return None

    @staticmethod
    def _query_variants(query: str) -> list[str]:
        """Anlamlı sözcükler; sonuç yoksa yıl olmadan (arşiv başlıklarında yıl çoğu zaman yok)."""
        words = [w for w in query.split() if _norm(w) not in _GENERIC]
        q = " ".join(words).strip()
        no_year = " ".join(w for w in words if not re.fullmatch(r"\d{4}s?", w)).strip()
        return [x for x in dict.fromkeys([q, no_year]) if x]

    def _archive_items(self, query_en: str, query_local: str, path: Path, subject: str = "") -> bool:
        if not (query_en or query_local or subject):
            return False
        for provider in self.archives.providers():
            # Önce konunun adı ('Konrad Kujau'). Europeana çok dilli: sonra videonun dilindeki arşiv adı
            # ('Glienicker Brücke'), sonra İngilizce
            queries = ([subject, query_local, query_en] if provider == "europeana"
                       else [subject, query_en or query_local])
            for base in dict.fromkeys(q for q in queries if q):
                loc_checks = 0
                for q in self._query_variants(base):
                    items = self.archives.search(provider, q)
                    for it in items:
                        if not title_matches(base, f"{it.title} {it.about}" if provider in ("smithsonian", "met")
                                             else it.title):
                            self._title_reject(provider, base, it.title)
                            continue
                        if self._fiction(provider, it.title, it.about):
                            continue
                        if it.cc_by and not self._reserve_cc_by():
                            self.archives.count(provider, "cc_by_sınırı")
                            continue
                        if not self._candidate(it.url, path, "archive"):
                            self.archives.count(provider, "tekrar")
                            if it.cc_by:
                                self._release_cc_by()
                            continue
                        if provider == "loc":
                            loc_checks += 1
                            if loc_checks > LOC_MAX_ITEMS or not self.archives.loc_rights_ok(it):
                                self.archives.count(provider, "lisans")
                                continue
                        r = self._get(it.url, f"{provider}-dosya", timeout=60)
                        if r is None or not self._save_image(r.content, path, MIN_IMAGE_WIDTH):
                            self.archives.count(provider, "indirme")
                            if it.cc_by:
                                self._release_cc_by()
                            continue

                        def commit(p: Path, it=it, provider=provider) -> None:
                            self._credit(Credit(provider, it.title[:120], it.page, it.license[:80] or "Public Domain",
                                                it.author, it.license_url))
                            self._origin(p, "archive", it.title, it.year, it.page, source=it.source)
                            self._count("archive_photo")
                            self.archives.count(provider, "kabul")
                            with self._lock:
                                self.archive_sources[f"{provider}: {it.source}"] += 1

                        if self._accept(it.url, path, "archive", provider, it.title, commit, bool(it.cc_by)):
                            return True
                        if it.cc_by:
                            self._release_cc_by()
                    if items:
                        break           # sonuç vardı ama uymadı: yılsız sorgu aynı sonuçları getirir
        return False

    # ================================================================== #
    # Internet Archive: kamu malı arşiv filmleri
    # ================================================================== #
    @staticmethod
    def _ia_year(doc: dict) -> str:
        for raw in (doc.get("year"), doc.get("date")):
            raw = raw[0] if isinstance(raw, list) and raw else raw
            m = re.match(r"\s*(1[89]\d{2}|20\d{2})", str(raw or ""))
            if m and int(m.group(1)) <= config.now_local().year:
                return m.group(1)
        return ""

    @staticmethod
    def _ia_text(v) -> str:
        return " ".join(map(str, v)) if isinstance(v, list) else str(v or "")

    def _ia_search(self, query: str, year: int) -> list[dict]:
        """Belgesel koleksiyonlarında, olay yılının çevresinde (ARCHIVE_FILM_YEARS) kamu malı filmler."""
        key = ("ia", f"{query.lower()}|{year}")
        with self._lock:
            if key in self._cache:
                return self._cache[key]
        terms = [w for w in dict.fromkeys(_tokens(query)) if w not in _GENERIC and not re.fullmatch(r"\d{4}", w)]
        out: list[dict] = []
        docs: list[dict] = []
        scope = (f"mediatype:(movies) AND collection:({' OR '.join(_IA_COLLECTIONS)}) "
                 f"AND year:[{year + ARCHIVE_FILM_YEARS[0]} TO {year + ARCHIVE_FILM_YEARS[1]}]")
        # önce tüm anlamlı sözcükler; sonuç yoksa ilk ikisi (çoğunlukla ad/yer: 'agatha christie', 'berlin wall')
        for group in ([terms, terms[:2]] if len(terms) > 2 else [terms] if terms else []):
            params = [("q", f"({' AND '.join(group)}) AND {scope}"), ("rows", "40"), ("output", "json"),
                      ("sort[]", "downloads desc")]
            params += [("fl[]", f) for f in ("identifier", "title", "description", "subject", "licenseurl", "year", "date")]
            r = self._get("https://archive.org/advancedsearch.php", "internet-archive", params=params, timeout=30)
            if r is None:
                break
            try:
                docs = r.json().get("response", {}).get("docs", [])
            except ValueError:
                docs = []
            if docs:
                break
        if docs:
            for doc in docs:
                lic = self._ia_text(doc.get("licenseurl")).lower()
                if "publicdomain" not in lic:          # lisansı belirsiz film alınmaz (telif / Content ID riski)
                    continue
                title = self._ia_text(doc.get("title"))
                about = f"{title} {self._ia_text(doc.get('subject'))} {self._ia_text(doc.get('description'))[:300]}"
                in_title = title_matches(query, title)
                if not in_title and (not title_matches(query, about) or shows_known_person(title)
                                     or _IA_REEL.search(title)):
                    continue
                subjects = doc.get("subject") or []
                if self._fiction("internet-archive", title, self._ia_text(doc.get("description")),
                                 "|".join(map(str, subjects)) if isinstance(subjects, list) else str(subjects), moving=True):
                    continue
                out.append({"id": str(doc.get("identifier", "")), "title": title, "year": self._ia_year(doc),
                            "url": f"https://archive.org/details/{doc.get('identifier', '')}", "in_title": in_title})
        with self._lock:
            self._cache[key] = out
        return out

    @staticmethod
    def _ia_length(v) -> float:
        """metadata 'length': '123.45' veya '02:03' / '1:02:03'."""
        try:
            parts = [float(x) for x in str(v or "").split(":")]
        except ValueError:
            return 0.0
        sec = 0.0
        for x in parts:
            sec = sec * 60 + x
        return sec

    def _ia_pick_file(self, ident: str) -> dict | None:
        r = self._get(f"https://archive.org/metadata/{quote(ident)}", "internet-archive", timeout=30)
        try:
            files = (r.json().get("files") or []) if r else []
        except ValueError:
            files = []
        best, rank = None, None
        for f in files:
            name, fmt = str(f.get("name", "")), str(f.get("format", "")).lower()
            if not name.lower().endswith(".mp4") or fmt not in _IA_FORMATS:
                continue
            size = int(f.get("size") or 0)
            h = int(float(f.get("height") or 0))
            if not size or size > ARCHIVE_FILM_MAX_MB * 1_000_000 or (h and h < ARCHIVE_FILM_MIN_H):
                continue
            length = self._ia_length(f.get("length"))
            if length and length < ARCHIVE_FILM_MIN_S:
                continue
            k = (min(h, 1080), -_IA_FORMATS.index(fmt), size)
            if rank is None or k > rank:
                best, rank = {"name": name, "size": size, "length": length}, k
        return best

    def _ia_film(self, cand: dict) -> dict | None:
        """Filmi bir kez indirir (sıralı, boyut sınırlı) ve ölçer; aynı film sonraki kesitlerde yerelden kesilir."""
        ident = cand["id"]
        with self._ia_lock:
            film = self._ia_films.get(ident)
            if film is not None:
                return None if film.get("bad") else film
            era = bool(cand.get("era"))        # dönem filmi olayın kendi filmlerine ayrılan yeri kullanmaz
            if not era and self._own_films() >= ARCHIVE_FILM_MAX:
                return None
            self._ia_films[ident] = {"bad": True}       # başarısızsa tekrar denenmesin
            meta = self._ia_pick_file(ident)
            if not meta or not cand.get("in_title", True) and meta["length"] > ARCHIVE_FILM_DESC_MAX_S:
                return None
            dst = self.scenes_dir / "_films" / f"{re.sub(r'[^A-Za-z0-9_.-]', '_', ident)[:80]}.mp4"
            dst.parent.mkdir(parents=True, exist_ok=True)
            url = f"https://archive.org/download/{quote(ident)}/{quote(meta['name'])}"
            try:
                with self.http.get(url, stream=True, timeout=60) as r:
                    if r.status_code != 200:
                        self._fail("internet-archive-dosya", f"HTTP {r.status_code}", self._body(r))
                        return None
                    got = 0
                    with open(dst, "wb") as fh:
                        for chunk in r.iter_content(1 << 20):
                            got += len(chunk)
                            if got > ARCHIVE_FILM_MAX_MB * 1_000_000:
                                raise ValueError("boyut sınırı aşıldı")
                            fh.write(chunk)
            except (requests.RequestException, ValueError, OSError) as e:
                self._fail("internet-archive-dosya", type(e).__name__, str(e))
                dst.unlink(missing_ok=True)
                return None
            w, h, dur = probe_video(dst)
            if h < ARCHIVE_FILM_MIN_H or dur < ARCHIVE_FILM_MIN_S:
                log.debug("Arşiv filmi reddedildi (%dx%d, %.0f sn): %s", w, h, dur, ident)
                dst.unlink(missing_ok=True)
                return None
            film = {"path": dst, "dur": dur, "aspect": w / h, "uses": 0, "title": cand["title"],
                    "year": cand["year"], "url": cand["url"], "max_uses": film_uses(dur), "era": era}
            self._ia_films[ident] = film
            return film

    def _own_films(self) -> int:
        return sum(1 for f in self._ia_films.values() if not f.get("bad") and not f.get("era"))

    def _film_fits(self, film: dict, use: int, path: Path) -> bool:
        """Film konuya ve yıla göre seçildi; burada yalnızca ilgisiz kesit (jenerik, boş kare) elenir."""
        v, _ = self.check.verdict(path.name.split("_shot")[0], path, film["title"], "archive_org")
        if v == NO:
            path.unlink(missing_ok=True)
            self.archives.count("archive_org", "uymuyor")
        return v != NO

    def _archive_film(self, query: str, path: Path, instead_of_stock: bool = False) -> bool:
        """Konuya uyan dönem filminden bir kesit. Yıl sorgudan ('Berlin Wall 1961'), yoksa konunun yılından; film
        döneminden önceki yıl ya da yılsız konu aranmaz (sınırsız aramada eşleşme gevşek, telif riski yüksek)."""
        year = query_year(query) or self.film_year
        if not (self.ia_ok and query and year and FILM_ERA_START <= year <= config.now_local().year):
            return False
        with self._ia_lock:
            if self.film_clips >= ARCHIVE_FILM_CLIPS_MAX:
                return False
        for cand in self._ia_search(query, year):
            if self.film_clips >= ARCHIVE_FILM_CLIPS_MAX:   # sınır dolduysa yeni film indirilmez
                return False
            film = self._ia_film(cand)
            if film is None:
                continue
            if not cand.get("in_title", True) and film["dur"] > ARCHIVE_FILM_DESC_MAX_S:
                continue        # uzun film yalnızca başlığı konuyu içeriyorsa (kesit başka konuya düşmesin)
            with self._ia_lock:
                if film["uses"] >= film["max_uses"] or self.film_clips >= ARCHIVE_FILM_CLIPS_MAX:
                    continue
                use = film["uses"]
                film["uses"] += 1
                self.film_clips += 1
            dur = film["dur"]
            start = clip_start(dur, use, film["max_uses"])
            if cut_film(film["path"], path, start, min(ARCHIVE_CLIP_S, dur), film["aspect"]) and self._film_fits(
                    film, use, path):
                self._credit(Credit("archive_org", film["title"], film["url"], "Public Domain"))
                self._origin(path, "archive", film["title"], film["year"], film["url"], media="film",
                             source="Internet Archive")
                self._count("archive_film")
                if instead_of_stock:
                    with self._ia_lock:
                        self.film_for_stock += 1
                return True
            with self._ia_lock:
                self.film_clips -= 1
        return False

    # ------------------------------------------------------------------ #
    # Aynı konunun dönem filmi (src/context_film.py): yalnızca olayın kendi filmi bulunamayan kesitte
    # ------------------------------------------------------------------ #
    def _context_search(self, params: list[tuple[str, str]]) -> list[dict]:
        r = self._get("https://archive.org/advancedsearch.php", "internet-archive", params=params, timeout=30)
        try:
            docs = r.json().get("response", {}).get("docs", []) if r is not None else []
        except ValueError:
            docs = []
        out = []
        for doc in docs:
            title, ident = self._ia_text(doc.get("title")), str(doc.get("identifier", ""))
            reel = _IA_REEL.search(context_film.PART.sub("", title))     # iki bölümlük film makara değildir
            if ident and "publicdomain" in self._ia_text(doc.get("licenseurl")).lower() and not reel:
                about = re.sub(r"<[^>]+>", " ", self._ia_text(doc.get("description")))
                out.append({"id": ident, "title": title, "year": self._ia_year(doc), "about": " ".join(about.split())[:900],
                            "era": True,
                            "url": f"https://archive.org/details/{ident}"})
        return out

    def _context_list(self) -> list[dict]:
        with self._context_lock:
            if self._context is None:
                self._context = context_film.find(self.plan, self.film_year, self._context_search, _IA_COLLECTIONS)
            return self._context

    def _context_free(self, sentence_id: str) -> bool:
        """Dönem filmi bu cümlede kullanılabilir mi: açılış ve Short dışında. Short etiketsiz görüntüden kesilir; Short
        cümlesinin ardından gelen cümle de kuyruk payı olarak ona girer."""
        if self._context_no is None:
            ids = [s.id for s in self.plan.sentences()]
            short = getattr(self.plan, "short", None)
            cut = set(short.sentence_ids) if short else set()
            self._context_no = self._opening_ids() | cut | {b for a, b in zip(ids, ids[1:]) if a in cut}
        return sentence_id not in self._context_no

    def _context_film(self, sentence_id: str, path: Path) -> bool:
        """Aynı konunun dönem filminden bir kesit. Filmin bölümleri sırayla denenir; cümleye uymayan bölüm başka cümleye
        kalır, üç cümleye uymayan bölüm bırakılır. Görsel denetimi kapalıysa kullanılmaz."""
        if not (config.CONTEXT_FILM and self.ia_ok and self.check.ok and self.film_year
                and FILM_ERA_START <= self.film_year and self._context_free(sentence_id)):
            return False
        act = sentence_id.split("-")[0]
        tries = 0

        def full() -> bool:
            return (self.context_clips >= config.CONTEXT_FILM_CLIPS_MAX
                    or self.context_clips + self.film_clips >= ARCHIVE_FILM_CLIPS_MAX
                    or self._context_acts[act] >= config.CONTEXT_FILM_PER_ACT)

        if full():
            return False
        for cand in self._context_list():
            if tries >= 3:
                return False
            film = self._ia_film(cand)
            if film is None:
                continue
            slots = max(1, min(12, int(film["dur"] // 25)))
            refused = film.setdefault("refused", Counter())
            taken = film.setdefault("taken", set())
            while tries < 3:
                with self._ia_lock:
                    if full():
                        return False
                    slot = next((s for s in range(slots) if s not in taken and refused[s] < 3
                                 and (sentence_id, film["url"], s) not in self._context_seen), None)
                    if slot is None or len(taken) >= min(4, film["max_uses"]):
                        break
                    taken.add(slot)
                    self._context_seen.add((sentence_id, film["url"], slot))
                    self.context_clips += 1
                    self._context_acts[act] += 1
                tries += 1
                start = clip_start(film["dur"], slot, slots)
                if cut_film(film["path"], path, start, min(ARCHIVE_CLIP_S, film["dur"]), film["aspect"]):
                    v, _ = self.check.verdict(path.name.split("_shot")[0], path, film["title"], "archive_org")
                    if v in (FIT, OK):
                        self._credit(Credit("archive_org", film["title"], film["url"], "Public Domain"))
                        self._origin(path, "archive", film["title"], film["year"], film["url"], media="film",
                                     source="Internet Archive", context=cand.get("place") or "-")
                        self._count("context_film")
                        return True
                    path.unlink(missing_ok=True)
                    self.archives.count("archive_org", "uymuyor")
                with self._ia_lock:
                    taken.discard(slot)
                    refused[slot] += 1
                    self.context_clips -= 1
                    self._context_acts[act] -= 1
        return False

    # ================================================================== #
    # Pexels: video ve foto (arama sonuçları önbelleğe alınır: aynı sorgu = tek istek)
    # ================================================================== #
    def _pexels_search(self, kind: str, query: str) -> list[dict]:
        key = (f"pexels-{kind}", query.lower())
        with self._lock:
            if key in self._cache:
                return self._cache[key]
        if kind == "video":
            url, params, field = ("https://api.pexels.com/videos/search",
                                  {"query": query, "per_page": 15, "orientation": "landscape", "size": "medium"},
                                  "videos")
        else:
            url, params, field = ("https://api.pexels.com/v1/search",
                                  {"query": query, "per_page": 20, "orientation": "landscape"}, "photos")
        r = self._fetch(url, "pexels", params=params, headers=self._pexels_headers())
        items: list[dict] = []
        if r is not None:
            if r.status_code == 200:
                try:
                    items = r.json().get(field, [])
                except ValueError:
                    items = []
            else:
                self._fail("pexels", f"HTTP {r.status_code}", self._body(r))
                if r.status_code in (401, 403, 429):
                    self.pexels_ok = False
                    self.pexels_note = f"çalışma sırasında HTTP {r.status_code}"
                    log.error("Pexels HTTP %d döndü; bu çalışmada Pexels kapatıldı.", r.status_code)
        with self._lock:
            self._cache[key] = items
        return items

    def _pexels_video(self, query: str, path: Path) -> bool:
        if not (self.pexels_ok and query):
            return False
        for v in self._pexels_search("video", query):
            if int(v.get("duration") or 0) < STOCK_MIN_SECONDS or shows_known_person(v.get("url", "")):
                continue
            files = [f for f in v.get("video_files", [])
                     if f.get("file_type") == "video/mp4" and f.get("width") and f.get("link")
                     and STOCK_MIN_W <= int(f["width"]) <= STOCK_MAX_W and int(f["width"]) > int(f.get("height") or 0)]
            if not files:
                continue
            best = max(files, key=lambda f: int(f["width"]))
            if not self._candidate(f"pexels-video-{v.get('id')}", path, "stock"):
                continue
            data = self._get(best["link"], "pexels-dosya", timeout=120)
            if data and len(data.content) > 100_000:
                path.write_bytes(data.content)
                if self._accept_stock(f"pexels-video-{v.get('id')}", path, "stock_video", Credit(
                        "pexels_video", (v.get("user") or {}).get("name", "Pexels"), v.get("url", ""),
                        "Pexels License"), ""):
                    return True
        return False

    def _pexels_photo(self, query: str, path: Path) -> bool:
        if not (self.pexels_ok and query):
            return False
        for ph in self._pexels_search("photo", query):
            if shows_known_person(ph.get("alt", ""), ph.get("url", "")):
                continue
            src = ph.get("src") or {}
            url = src.get("large2x") or src.get("original")
            if not url or not self._candidate(f"pexels-photo-{ph.get('id')}", path, "stock"):
                continue
            img = self._get(url, "pexels-dosya", timeout=30)
            if img and self._save_image(img.content, path, MIN_IMAGE_WIDTH):
                if self._accept_stock(f"pexels-photo-{ph.get('id')}", path, "stock_photo", Credit(
                        "pexels_photo", ph.get("photographer", "Pexels"), ph.get("url", ""), "Pexels License"),
                        ph.get("alt", "")):
                    return True
        return False

    # ================================================================== #
    # Pixabay: video ve foto (Pixabay Content License, ticari kullanım serbest, atıf gerekmez)
    # ================================================================== #
    def _pixabay_search(self, kind: str, query: str) -> list[dict]:
        key = (f"pixabay-{kind}", query.lower())
        with self._lock:
            if key in self._cache:
                return self._cache[key]
        url = "https://pixabay.com/api/videos/" if kind == "video" else "https://pixabay.com/api/"
        params = {"key": PIXABAY_API_KEY, "q": query[:100], "per_page": 20, "safesearch": "true"}
        if kind == "photo":
            params.update({"image_type": "photo", "orientation": "horizontal", "min_width": MIN_IMAGE_WIDTH})
        else:
            params.update({"video_type": "film"})
        r = self._fetch(url, "pixabay", params=params)
        items: list[dict] = []
        if r is not None:
            if r.status_code == 200:
                try:
                    items = r.json().get("hits", [])
                except ValueError:
                    items = []
            else:
                self._fail("pixabay", f"HTTP {r.status_code}", self._body(r))
                if r.status_code in (400, 401, 403) and "key" in r.text.lower():
                    self.pixabay_ok = False
                    log.error("Pixabay anahtarı reddedildi (HTTP %d); bu çalışmada Pixabay kapalı.", r.status_code)
                elif r.status_code == 429:
                    time.sleep(30)
        with self._lock:
            self._cache[key] = items
        return items

    def _pixabay_video(self, query: str, path: Path) -> bool:
        if not (self.pixabay_ok and query):
            return False
        for v in self._pixabay_search("video", query):
            if int(v.get("duration") or 0) < STOCK_MIN_SECONDS or shows_known_person(v.get("tags", "")):
                continue
            files = [f for f in (v.get("videos") or {}).values()
                     if isinstance(f, dict) and f.get("url") and f.get("width")
                     and STOCK_MIN_W <= int(f["width"]) <= STOCK_MAX_W and int(f["width"]) > int(f.get("height") or 0)]
            if not files:
                continue
            best = max(files, key=lambda f: int(f["width"]))
            if not self._candidate(f"pixabay-video-{v.get('id')}", path, "stock"):
                continue
            data = self._get(best["url"], "pixabay-dosya", timeout=120)
            if data and len(data.content) > 100_000:
                path.write_bytes(data.content)
                if self._accept_stock(f"pixabay-video-{v.get('id')}", path, "stock_video", Credit(
                        "pixabay_video", v.get("user", "Pixabay"), v.get("pageURL", ""), "Pixabay Content License"),
                        v.get("tags", "")):
                    return True
        return False

    def _pixabay_photo(self, query: str, path: Path) -> bool:
        if not (self.pixabay_ok and query):
            return False
        for ph in self._pixabay_search("photo", query):
            if shows_known_person(ph.get("tags", ""), ph.get("pageURL", "")):
                continue
            url = ph.get("largeImageURL")
            if not url or not self._candidate(f"pixabay-photo-{ph.get('id')}", path, "stock"):
                continue
            img = self._get(url, "pixabay-dosya", timeout=30)
            if img and self._save_image(img.content, path, MIN_IMAGE_WIDTH):
                if self._accept_stock(f"pixabay-photo-{ph.get('id')}", path, "stock_photo", Credit(
                        "pixabay_photo", ph.get("user", "Pixabay"), ph.get("pageURL", ""), "Pixabay Content License"),
                        ph.get("tags", "")):
                    return True
        return False

    def _accept_stock(self, key: str, path: Path, stat: str, credit: Credit, tags: str) -> bool:
        def commit(p: Path) -> None:
            self._credit(credit)
            self._origin(p, "stock", "Pexels" if credit.kind.startswith("pexels") else "Pixabay", url=credit.url)
            self._count(stat)

        return self._accept(key, path, "stock", credit.kind.split("_")[0], tags, commit)

    def _stock_photo(self, query: str, path: Path) -> bool:
        return self._pexels_photo(query, path) or self._pixabay_photo(query, path)

    # ================================================================== #
    # Yapay zekâ görseli (sıralı, hız sınırına saygılı)
    # ================================================================== #
    def _ai(self, prompt: str, path: Path, seed: int, style: str | None = None) -> bool:
        """Son çare yapay zekâ görseli: Cloudflare FLUX (anahtar varsa), Pollinations yalnızca açıkça açıldıysa."""
        return (self._cloudflare(prompt, path, style)
                or (config.POLLINATIONS_ENABLED and self._pollinations(prompt, path, seed, style)))

    def _cloudflare(self, prompt: str, path: Path, style: str | None = None) -> bool:
        if not (prompt and self.cf_ok):
            return False
        url = (f"https://api.cloudflare.com/client/v4/accounts/{config.CF_ACCOUNT_ID}/ai/run/"
               f"{config.CF_FLUX_MODEL}")
        # flux-1-schnell yalnızca prompt ve steps alır; fazladan alan (ör. seed) olursa istek HTTP 400 ile reddedilir.
        body = {"prompt": f"{prompt}, {style or config.ART_DIRECTION}"[:2000], "steps": config.CF_FLUX_STEPS}
        with self._ai_lock:
            if self.ai_spent >= AI_BUDGET_S:
                return False
            t0 = time.monotonic()
            for attempt in range(3):
                try:
                    r = self.http.post(url, json=body, timeout=AI_TIMEOUT,
                                       headers={"Authorization": f"Bearer {config.CF_API_TOKEN}"})
                except requests.RequestException as e:
                    self._fail("cloudflare", type(e).__name__, str(e))
                    time.sleep(5 * 2 ** attempt)
                    continue
                if r.status_code == 200:
                    usage.count(usage.CLOUDFLARE)
                    data = r.content
                    if "json" in r.headers.get("Content-Type", ""):
                        try:
                            data = base64.b64decode((r.json().get("result") or {}).get("image", ""))
                        except (ValueError, AttributeError):
                            data = b""
                    if self._save_image(data, path):
                        self.ai_spent += time.monotonic() - t0
                        self._credit(Credit("cloudflare_flux", prompt[:80], "https://developers.cloudflare.com/workers-ai/",
                                            "AI generated"))
                        self._origin(path, "ai", prompt[:80])
                        self._count("ai_image")
                        return True
                    self._fail("cloudflare", "görsel okunamadı", self._body(r))
                    break
                self._fail("cloudflare", f"HTTP {r.status_code}", self._body(r))
                if r.status_code in (401, 403):
                    self.cf_ok = False
                    log.error("Cloudflare Workers AI erişimi reddetti (HTTP %d); FLUX bu çalışmada kapalı. "
                              "CF_ACCOUNT_ID / CF_API_TOKEN secret'larını kontrol et.", r.status_code)
                    break
                if r.status_code == 429 or r.status_code >= 500:
                    if "daily" in r.text.lower() or "neurons" in r.text.lower():
                        self.cf_ok = False
                        usage.count(usage.CLOUDFLARE, 0, out=True)
                        log.warning("Cloudflare Workers AI günlük ücretsiz kotası doldu; FLUX bu çalışmada kapalı.")
                        break
                    time.sleep(10 * 2 ** attempt)
                    continue
                break                       # 400: içerik filtresi vb. -> yalnızca bu görsel
            self.ai_spent += time.monotonic() - t0
        return False

    def _pollinations(self, prompt: str, path: Path, seed: int, style: str | None = None) -> bool:
        if not prompt or not self.ai_ok:
            return False
        full = quote(f"{prompt}, {style or config.ART_DIRECTION}")
        headers = {"Authorization": f"Bearer {config.POLLINATIONS_API_KEY}"} if config.POLLINATIONS_API_KEY else {}
        with self._ai_lock:                       # anonim kullanımda aynı anda tek istek
            for base, model, classic in config.pollinations_routes():
                if base in self._ai_dead or f"{base}|{model}" in self._ai_dead:
                    continue
                for attempt in range(3):
                    if not self.ai_ok:
                        return False
                    if self.ai_spent >= AI_BUDGET_S:
                        self.ai_ok = False
                        log.warning("AI görsel zaman bütçesi doldu (%.0f sn); kalan kesitler gerçek görüntü/tekrar "
                                    "kullanımla doldurulacak.", self.ai_spent)
                        return False
                    t0 = time.monotonic()
                    wait = AI_MIN_INTERVAL_S - (t0 - self._ai_last)
                    if wait > 0:
                        time.sleep(wait)
                    url = (f"{base}/{full}?width={config.AI_IMAGE_W}&height={config.AI_IMAGE_H}"
                           f"&seed={seed + attempt * 101}&model={quote(model, safe='')}")
                    if classic:                     # yalnızca Classic API'de belgelenmiş parametreler
                        url += "&nologo=true&enhance=false"
                    r = self._fetch(url, "pollinations", headers=headers, timeout=AI_TIMEOUT)
                    self._ai_last = time.monotonic()
                    code = r.status_code if r is not None else 0
                    if code == 200 and self._save_image(r.content, path):
                        self.ai_spent += time.monotonic() - t0
                        self._ai_auth_fail = self._ai_consec_fail = 0
                        if base not in self._ai_used:
                            self._ai_used.add(base)
                            log.info("Pollinations: %s API kullanılıyor (%s, model %s).",
                                     "Classic" if classic else "yeni", base, model)
                        self._credit(Credit("pollinations", prompt[:80], "https://pollinations.ai", "AI generated"))
                        self._origin(path, "ai", prompt[:80])
                        self._count("ai_image")
                        return True
                    if code and code != 200:
                        self._fail("pollinations", f"HTTP {code}", self._body(r))
                    if not classic and code in (400, 401, 402, 403, 404):
                        # Yeni API reddetti: anahtar/bakiye sorunu (401-403) veya model yok (404) -> bu çalışmada
                        # o adres/model kapatılır; 400 (ör. içerik filtresi) yalnız bu görsel için. Classic API'ye geç.
                        if code in (401, 402, 403):
                            self._ai_dead.add(base)
                            log.warning("Pollinations yeni API HTTP %d döndü (%s); bu çalışmada Classic API "
                                        "kullanılacak. POLLINATIONS_API_KEY ve bakiyeyi kontrol et.",
                                        code, self._body(r)[:160])
                        elif code == 404:
                            self._ai_dead.add(f"{base}|{model}")
                            log.warning("Pollinations yeni API '%s' modelini bulamadı (HTTP 404).", model)
                        self.ai_spent += time.monotonic() - t0
                        break
                    if code == 402 and "free_limit" in r.text.lower():
                        # ücretsiz katman hız sınırı: kapatma, söylenen süre kadar bekleyip aynı modeli yeniden dene
                        m = re.search(r"retry after (\d+)", r.text, re.I)
                        time.sleep(min(int(m.group(1)) + 2, 90) if m else AI_MIN_INTERVAL_S)
                        self.ai_spent += time.monotonic() - t0
                        continue
                    self._ai_consec_fail += 1
                    if self._ai_consec_fail >= AI_MAX_CONSEC_FAIL:
                        self.ai_ok = False
                        self.ai_spent += time.monotonic() - t0
                        log.error("Pollinations arka arkaya %d kez başarısız (son kod: %s); AI görselleri bu çalışmada "
                                  "kapalı.", self._ai_consec_fail, code or "ağ hatası")
                        return False
                    if code in (401, 402, 403):
                        self._ai_auth_fail += 1
                        if self._ai_auth_fail >= 3:
                            self.ai_ok = False
                            log.error("Pollinations erişimi reddediyor (HTTP %d); AI görselleri bu çalışmada kapalı. "
                                      "Ücretsiz anahtar: https://enter.pollinations.ai -> POLLINATIONS_API_KEY", code)
                        self.ai_spent += time.monotonic() - t0
                        break                       # sıradaki model
                    if code in (0, 429, 500, 502, 503, 504):
                        ra = r.headers.get("Retry-After", "") if r is not None else ""
                        back = float(ra) if ra.isdigit() else 10 * 2 ** attempt
                        time.sleep(min(back, 60))
                        self.ai_spent += time.monotonic() - t0
                        continue                    # aynı model, yeni deneme
                    self.ai_spent += time.monotonic() - t0
                    break                           # 400/404 veya bozuk görsel: sıradaki model
        return False

    def _canvas(self, path: Path, index: int) -> None:
        c = (14 + index * 7 % 20, 16 + index * 5 % 20, 22 + index * 11 % 24)
        Image.new("RGB", (config.VIDEO_W, config.VIDEO_H), c).save(path, "JPEG", quality=90)
        self._origin(path, "blank")
        self._count("fallback_canvas")

    # ================================================================== #
    # Kesit başına tedarik
    # ================================================================== #
    @staticmethod
    def shot_paths(sentence_id: str, idx: int) -> tuple[Path, Path]:
        base = config.SCENES_DIR / f"{sentence_id}_shot{idx}"
        return base.with_suffix(".mp4"), base.with_suffix(".jpg")

    @staticmethod
    def _existing(sentence_id: str, idx: int) -> Path | None:
        vid, img = MediaGenerator.shot_paths(sentence_id, idx)
        if vid.exists() and vid.stat().st_size > 100_000:
            return vid
        if img.exists() and img.stat().st_size > config.MIN_IMAGE_BYTES:
            return img
        return None

    def fetch_shot(self, sentence_id: str, idx: int, shot: PlanShot, seed: int, n: int) -> str:
        if self._existing(sentence_id, idx):
            return "cached"
        vid, img = self.shot_paths(sentence_id, idx)
        archive_q = shot.archive_query_en
        local_q = shot.archive_query_local
        subject = " ".join(re.sub(r"[()\[\]\"“”„:]", " ", getattr(shot, "archive_subject", "") or "").split())
        stock_q = shot.stock_query_en or archive_q or keywords(shot.ai_prompt_en)
        ai_prompt = shot.ai_prompt_en or stock_q
        topic = (subject, local_q, archive_q)
        # Zincir soldan sağa denenir; etiketler arşiv kesitlerinin dökümü için. (CARD, None) = kanıt kartı noktası:
        # makale görseli, arşiv, Wikimedia ve arşiv filmi bulunamadıysa kart kararı tüm kesitler bitince sırayla verilir.
        # Önce konunun adı (archive_subject: 'Konrad Kujau'), sonra tarif sorgusu: arşivler adla aranabilir.
        film_qs = [q for q in dict.fromkeys([archive_q, subject]) if q]
        film = ("arşiv filmi", lambda: any(self._archive_film(q, vid) for q in film_qs))
        photos = [("makale görseli", lambda: self._article_image(topic, img)),
                  ("arşiv", lambda: self._archive_items(archive_q, local_q, img, subject)),
                  ("wikimedia", lambda: self._wikimedia(subject, img)
                   or (_norm(archive_q) != _norm(subject) and self._wikimedia(archive_q, img)))]
        # Film döneminde her iki kesitten birinde dönem filmi önce denenir (fotoğraflarla dönüşümlü); kişinin
        # portresi istenen kesitte fotoğraf önce gelir.
        film_turn = self._film_turn(n)
        person = depicts_person(archive_q) or depicts_person(stock_q)
        # Kanal sahibinin sırası (23.12.2026): olayın kendi filmi, yoksa aynı konunun dönem filmi, sonra fotoğraflar.
        # Kişi kesitinde dönem filmi yok: başka insanların yüzü anlatılan kişi sanılır.
        era = [] if person else [("dönem filmi (aynı konu)", lambda: self._context_film(sentence_id, vid))]
        if film_turn and not person:
            real = [film, *era, *photos, (CARD, None)]
        else:
            real = [*photos, film, *era, (CARD, None)]
        # Denetimde "idare eder" bulunan arşiv görseli: kanıt kartı konamıyorsa stok ve yapay zekâdan önce
        spare = ("arşiv (idare eder)", lambda: self._use_spare(img))
        # Stok kesitinde denetimden geçen görüntü yoksa: önce anlatılan konunun gerçek arşiv görseli, sonra kart
        card = [("arşiv (konunun kendisi)", lambda: self._topic_archive(sentence_id, img)), *era,
                (CARD, None)] if self.check.ok else []
        if shot.source == "archive_photo" and depicts_person(stock_q):
            # Adı geçen kişinin arşiv fotoğrafı yoksa rastgele bir stok yüz yanıltıcı olur: kart, siluet veya belge.
            # Eşleşmeyen makale görseli de burada yok (başka bir kişinin fotoğrafı olabilir).
            chain = real + [
                spare, ("yapay zekâ (siluet)", lambda: self._ai(shot.ai_prompt_en or NEUTRAL_PERSON_AI, img, seed)),
                ("stok fotoğraf (nötr)", lambda: self._stock_photo(NEUTRAL_ARCHIVE_STOCK, img))]
        elif shot.source == "archive_photo":
            chain = real + [
                spare, ("makale görseli (eşleşmesiz)", lambda: self._article_image((), img, match=False)),
                ("stok fotoğraf", lambda: self._stock_photo(stock_q, img)),
                ("wikimedia (stok sorgusu)", lambda: stock_q != archive_q and self._wikimedia(stock_q, img)),
                ("yapay zekâ", lambda: self._ai(ai_prompt, img, seed))]
        elif shot.source == "stock_video":
            chain = [("stok video", lambda: self._pexels_video(shot.stock_query_en or stock_q, vid)),
                     ("stok video", lambda: self._pixabay_video(shot.stock_query_en or stock_q, vid)),
                     ("stok fotoğraf", lambda: self._stock_photo(stock_q, img)),
                     ("wikimedia", lambda: self._wikimedia(stock_q, img)), *card, spare,
                     ("yapay zekâ", lambda: self._ai(ai_prompt, img, seed))]
            # Film döneminde her iki stok kesitinden birinde önce konunun dönem filmi (Symbolbild yerine gerçek
            # görüntü, BEWEISSTÜCK kartıyla); konu, cümlenin ya da perdedeki en yakın arşiv kesitinin konusu.
            anchor = self._film_anchor(sentence_id) if film_turn else ""
            if anchor:
                chain[:0] = [("arşiv filmi", lambda: self._archive_film(anchor, vid, instead_of_stock=True)), *era]
        else:
            # AI kesiti bile önce gerçek görüntü dener; yapay zekâ son çare (etiketli)
            chain = [("stok fotoğraf", lambda: self._stock_photo(stock_q, img)),
                     ("wikimedia", lambda: self._wikimedia(stock_q, img)), *card, spare,
                     ("yapay zekâ", lambda: self._ai(ai_prompt, img, seed))]
        return self._run_chain(sentence_id, idx, shot.source, chain)

    def _topic_archive(self, sentence_id: str, img: Path) -> bool:
        """Stok sorgusu ("rain city night") denetimden geçen görüntü bulamadıysa: o sırada anlatılan konunun (en yakın
        arşiv kesitinin konu adı) henüz kullanılmamış gerçek arşiv görseli."""
        a = self._film_anchor(sentence_id)
        return bool(a) and (self._article_image((a,), img) or self._archive_items("", "", img, a)
                            or self._wikimedia(a, img))

    def _film_turn(self, n: int) -> bool:
        """Dönem filmi bu kesitte öne alınır mı: konu film döneminde ve kesit sırası çift (dönüşümlü)."""
        return bool(self.ia_ok and self.film_year and FILM_ERA_START <= self.film_year) and n % 2 == 0

    def _film_anchor(self, sentence_id: str) -> str:
        """Stok kesitinin yerine aranacak dönem filminin konusu: aynı cümlenin arşiv kesitinin konu adı, yoksa aynı
        perdede en yakın önceki (yoksa sonraki) cümleninki ('Pearl Harbor'). Stok sorgusu ('rain city night')
        film bulamaz; konu adı yılla birlikte o olayın haber filmini bulur."""
        with self._lock:
            if self._film_anchors is None:
                anchors: dict[str, str] = {}
                for act in getattr(self.plan, "acts", None) or []:
                    subs = [next((sh.archive_subject or sh.archive_query_en for sh in s.shots
                                  if sh.source == "archive_photo" and (sh.archive_subject or sh.archive_query_en)), "")
                            for s in act.sentences]
                    for i, s in enumerate(act.sentences):
                        prev = next((x for x in reversed(subs[:i]) if x), "")
                        anchors[s.id] = subs[i] or prev or next((x for x in subs[i + 1:] if x), "")
                self._film_anchors = anchors
            return self._film_anchors.get(sentence_id, "")

    def _run_chain(self, sentence_id: str, idx: int, source: str, chain: list) -> str:
        for i, (label, step) in enumerate(chain):
            if step is None:
                if config.EVIDENCE_CARDS and self._card_fact(sentence_id) is not None:
                    with self._lock:
                        self._card_wait[(sentence_id, idx)] = chain[i + 1:]
                    return "card"
                continue
            if self.check.ok and label.startswith("yapay zekâ"):
                with self._lock:                 # komşu kesitin gerçek görüntüsünden de sonra (_fill_missing)
                    self._ai_wait[(sentence_id, idx)] = step
                continue
            if step():
                self._outcome(source, label)
                return "ok"
        self._outcome(source, "eksik")
        return "missing"

    def _outcome(self, source: str, label: str) -> None:
        if source == "archive_photo":
            with self._lock:
                self.shot_outcomes[label] += 1

    # ================================================================== #
    # Kanıt kartı: arşiv kaydı bulunamayan arşiv kesitinde olgunun kendisi (kanalın "Aktennotiz" tasarımı)
    # ================================================================== #
    def _card_fact(self, sentence_id: str, exclude: set[str] = frozenset()) -> PlanFact | None:
        """Cümlenin karta yazılabilecek ilk olgusu. Açılış (ilk perdenin ilk 3 cümlesi: açılış kartı orada) ve grafik
        bölümü olan cümleler kart almaz; grafikte zaten gösterilen ya da karta sığmayan olgu atlanır."""
        if not hasattr(self, "_card_index"):          # ilk çağrıda (iş parçacıkları aynı sonucu üretir)
            sents = self.plan.sentences()
            opening = self._opening_ids()
            shown = {f for s in sents if s.graphic is not None for f in s.graphic.fact_ids}
            facts = {f.id: f for f in getattr(self.plan, "facts", [])}
            self._card_index = ({s.id: s for s in sents}, facts, opening, shown)
        by_id, facts, opening, shown = self._card_index
        s = by_id.get(sentence_id)
        if s is None or s.graphic is not None or sentence_id in opening or s.evidence == "ueberleitung":
            return None
        for fid in s.fact_ids:
            f = facts.get(fid)
            if f and fid not in shown and fid not in exclude and fid not in self.doc_facts \
                    and 0 < len(f.claim) <= CARD_MAX_CHARS:
                return f
        return None

    def _opening_ids(self) -> set[str]:
        """Açılış cümleleri (ilk perdenin ilk 3 cümlesi, ritüel daha sonra geliyorsa ritüelden sonraki cümleye kadar):
        açılış kartı orada, kanıt kartı ve belge kesiti konmaz."""
        sents = self.plan.sentences()
        acts = getattr(self.plan, "acts", [])
        first_act = acts[0].act_id if acts else None
        head = [x for x in sents if x.act_id == first_act]
        r = stilbuch.ritual_index([x.text for x in head], self.plan.language)
        return {s.id for s in head[:max(3, r + 2)]}

    # ================================================================== #
    # Belgeler (src/primary_sources.py): belge olgusu kullanan cümlenin kesiti belgenin kendisi olur
    # ================================================================== #
    def _doc_targets(self) -> list[tuple]:
        """(cümle, olgu, kaynak): her belge için onu kullanan ilk cümle (açılış ve grafik cümleleri hariç)."""
        docs = {s.id: s for s in (getattr(self.plan, "sources", None) or []) if getattr(s, "is_document", False)}
        if not docs:
            return []
        facts = {f.id: f for f in getattr(self.plan, "facts", [])}
        opening = self._opening_ids()
        out, seen = [], set()
        for s in self.plan.sentences():
            if s.graphic is not None or s.id in opening or not s.shots:
                continue
            for fid in s.fact_ids:
                f = facts.get(fid)
                src = docs.get(f.source_id) if f else None
                if src is not None and src.id not in seen:
                    seen.add(src.id)
                    out.append((s, f, src))
                    break
        return out[:max(0, config.DOC_SHOTS_MAX)]

    def _place_documents(self) -> int:
        placed = 0
        index = 1 + sum(1 for s in self.plan.sentences() if s.graphic is not None)
        for s, f, src in self._doc_targets():
            try:
                if src.kind == "newspaper":
                    ok = self._newspaper_shots(s, src)
                else:
                    ok = self._quote_card(s, f, src, index)
                    index += 1 if ok else 0
                    self.doc_cards += 1 if ok else 0
            except Exception as e:  # noqa: BLE001 - belge kesiti üretimi durdurmaz; kesit normal zincirle dolar
                log.warning("Belge kesiti hazırlanamadı (%s, %s): %s", s.id, src.title, e)
                ok = False
            if ok:
                placed += 1
                self.doc_facts.add(f.id)
        if placed:
            log.info("Belge kesitleri: %d (%s)", placed, "; ".join(f"{s.id}: {src.kind}: {src.title}"
                                                                for s, f, src in self._doc_targets()
                                                                if f.id in self.doc_facts))
        return placed

    def _quote_card(self, s, f: PlanFact, src, index: int) -> bool:
        """Belgenin özgün cümlesi, kanalın kart tasarımıyla: ORIGINALZITAT, alıntı, damga, belge adı ve yılı."""
        from src import graphics
        quote_text = " ".join((f.quote or "").split())
        if not quote_text or any(primary_sources.odd_token(t) for t in quote_text.split()):
            return False                    # OCR hatası taşıyan alıntı ekrana yazılmaz (kesit normal zincirle dolar)
        if len(quote_text) > CARD_MAX_CHARS:
            quote_text = quote_text[:CARD_MAX_CHARS - 1].rsplit(" ", 1)[0] + " …"
        meta = getattr(src, "meta", None) or {}
        year = meta.get("year", "")
        short = " ".join((meta.get("short") or src.title).split())
        title = short if not year or year in short else f"{short}, {year}"
        if len(title) > 48:
            title = title[:47].rsplit(" ", 1)[0] + "…"
        g = PlanGraphic(kind="dossier", title=title, items=[GraphicItem(key=f.id, text=f"„{quote_text}“")],
                        fact_ids=[f.id], status=f.status if f.status in graphics.STAMP else "belegt",
                        source=f"{primary_sources.SOURCE_LABELS.get(src.kind, src.kind)} – {short}"[:110],
                        index=index, case_no=self.plan.case_no, label="ORIGINALZITAT")
        vid, img = self.shot_paths(s.id, 1)
        vid.unlink(missing_ok=True)                 # önceki çalışmadan kalan film kesiti kartın önüne geçmesin
        img.parent.mkdir(parents=True, exist_ok=True)
        graphics.frame(g, CARD_T, 1000.0).save(img, "JPEG", quality=92)
        self._origin(img, "card", quote_text[:120], year, src.url, fact_id=f.id, status=g.status, doc=src.kind)
        self._count("document_card")
        return True

    def _newspaper_shots(self, s, src) -> bool:
        """Gazete sayfası (Deutsches Zeitungsportal, yalnızca PDM/CC0): önce başlık ve tarih, sonra adın geçtiği
        makale (ALTO koordinatlarından). Görüntü IIIF'ten bölge olarak istenir; metin kullanılmaz."""
        meta = getattr(src, "meta", None) or {}
        thumb = meta.get("thumbnail", "")
        if not thumb or not any(x in meta.get("license", "") for x in primary_sources.FREE_LICENSES):
            return False
        terms = meta.get("terms", "").split()
        xml = None
        if meta.get("alto"):
            r = self._get(meta["alto"], "zeitungsportal", timeout=60)
            xml = r.text if r is not None else None
        article = primary_sources.alto_region(xml or "", terms)
        masthead = primary_sources.masthead_region(xml or "")
        if article is None:
            regions = [masthead]                     # koordinat da yoksa (None) sayfanın tamamı; renderer 16:9 kırpar
        elif len(s.shots) >= 2 and masthead is not None:
            regions = [masthead, article]            # önce gazetenin adı ve tarihi, sonra adın geçtiği makale
        else:
            regions = [article]
        done = 0
        for idx, region in enumerate(regions, 1):
            url = primary_sources.iiif_url(thumb, region)
            if not self._claim(url):
                continue
            r = self._get(url, "zeitungsportal", timeout=60)
            vid, img = self.shot_paths(s.id, idx)
            if r is None or not self._save_image(r.content, img, MIN_IMAGE_WIDTH):
                continue
            vid.unlink(missing_ok=True)
            provider = meta.get("provider", "")
            self._origin(img, "archive", meta.get("paper", src.title), meta.get("year", ""), src.url,
                         source=f"Deutsches Zeitungsportal · {provider}" if provider else "Deutsches Zeitungsportal",
                         media="paper", doc="newspaper")
            self._credit(Credit("zeitungsportal", src.title, src.url, "Public Domain Mark"))
            with self._lock:
                self.archive_sources[f"zeitungsportal: {provider or '-'}"] += 1
            self._count("newspaper")
            done += 1
        return done > 0

    def _evidence_card(self, sentence_id: str, idx: int, fact: PlanFact, index: int) -> bool:
        from src import graphics
        s = next((x for x in self.plan.sentences() if x.id == sentence_id), None)
        act = next((a for a in self.plan.acts if s is not None and a.act_id == s.act_id), None)
        title = " ".join(((act.chapter_title or act.name) if act else "").split())
        if len(title) > 48:                           # graphics başlığı sığdırmak için yazıyı küçültür (en az 40 px)
            title = title[:47].rsplit(" ", 1)[0] + "…"
        ref = next((x for x in self.plan.sources if x.id == fact.source_id), None)
        label = primary_sources.SOURCE_LABELS.get(getattr(ref, "kind", "wikipedia"), "Wikipedia")
        g = PlanGraphic(kind="dossier", title=title, items=[GraphicItem(key=fact.id, text=fact.claim)],
                        fact_ids=[fact.id], status=fact.status if fact.status in graphics.STAMP else "belegt",
                        source=f"{label} – {ref.title}" if ref else "", index=index, case_no=self.plan.case_no)
        _, img = self.shot_paths(sentence_id, idx)
        try:
            # yazı ve damga animasyonu bitmiş kare; bekleme yakınlaşması yok (renderer Ken Burns uygular)
            graphics.frame(g, CARD_T, 1000.0).save(img, "JPEG", quality=92)
        except Exception as e:
            log.warning("Kanıt kartı çizilemedi (%s_shot%d): %s", sentence_id, idx, e)
            img.unlink(missing_ok=True)
            return False
        self._origin(img, "card", fact.claim[:120], fact.year, "", fact_id=fact.id, status=g.status)
        self._count("evidence_card")
        return True

    def _choose_cards(self, tasks: list[tuple], waiting: list[int], order: dict[str, int], cap: int) -> list[int]:
        """Bekleyen kesitlerden hangileri kart olur: önce arşiv, sonra stok kesitleri; ardışık iki cümlede kart yok,
        olgu başına bir kart. Uygun kesit sınırdan çoksa kartlar video boyunca eşit dağıtılır (başta yığılmaz)."""
        chosen: list[int] = []
        used: set[str] = set()
        places: list[int] = []
        for k in sorted(waiting, key=lambda k: (tasks[k][2].source != "archive_photo", k)):
            si = order.get(tasks[k][0], -10)
            fact = self._card_fact(tasks[k][0], used)
            if fact is not None and all(abs(si - p) >= 2 for p in places):
                chosen.append(k)
                used.add(fact.id)
                places.append(si)
        chosen.sort()
        if cap <= 0:
            return []
        return [chosen[int((i + 0.5) * len(chosen) / cap)] for i in range(cap)] if len(chosen) > cap else chosen

    def _place_cards(self, tasks: list[tuple], status: list[str]) -> None:
        """Uygun görüntüsü bulunamayan kesitler: kanıt kartı ya da zincirin devamı (yedek arşiv görseli, stok, yapay
        zekâ). Kartlar toplam kesitlerin en çok EVIDENCE_CARD_MAX_SHARE'i."""
        waiting = [k for k, st in enumerate(status) if st == "card"]
        if not waiting:
            return
        order = {s.id: i for i, s in enumerate(self.plan.sentences())}
        cap = int(len(tasks) * config.EVIDENCE_CARD_MAX_SHARE)
        # ANLAGE numarası grafiklerden ve belge alıntı kartlarından sonra
        index = 1 + sum(1 for s in self.plan.sentences() if s.graphic is not None) + self.doc_cards
        used: set[str] = set()
        for k in self._choose_cards(tasks, waiting, order, cap):
            fact = self._card_fact(tasks[k][0], used)
            if fact is not None and self._evidence_card(tasks[k][0], tasks[k][1], fact, index):
                used.add(fact.id)
                index += 1
                self.cards += 1
                status[k] = "ok"
                self._outcome(tasks[k][2].source, CARD)
                spare = self._spare.pop(self.shot_paths(tasks[k][0], tasks[k][1])[1].stem, None)
                if spare:
                    spare["file"].unlink(missing_ok=True)
        rest = [k for k in waiting if status[k] == "card"]
        if rest:
            with ThreadPoolExecutor(max_workers=FETCH_WORKERS) as ex:
                futs = {k: ex.submit(self._run_chain, tasks[k][0], tasks[k][1], tasks[k][2].source,
                                     self._card_wait.get((tasks[k][0], tasks[k][1]), [])) for k in rest}
                for k, f in futs.items():
                    try:
                        status[k] = f.result()
                    except Exception as e:
                        log.warning("Kesit tedarik hatası (%s_shot%d): %s", tasks[k][0], tasks[k][1], e)
                        status[k] = "missing"
        log.info("Kanıt kartı: %d kesit (uygun görüntüsü bulunamayan %d kesitten; sınır %d, ardışık cümlede kart yok, "
                 "olgu başına bir kart).", self.cards, len(waiting), cap)

    def _ai_shots(self, tasks: list[tuple], status: list[str], good: list[tuple[int, Path]]) -> set[int]:
        """Görsel denetimi açıkken boş kalan kesitlerden hangileri yapay zekâ görseli alır. Önce komşu kesitin gerçek
        görüntüsü başka kamera hareketiyle sürer (görüntü başına bir kez, toplam kesitlerin en çok
        IMAGE_REUSE_MAX_SHARE'i, videoya eşit yayılır). Geri kalanların en çok AI_IMAGE_MAX_SHARE'i yapay zekâ olur
        (eşit yayılır), sonrakiler yine gerçek görüntü alır; tekrar payı IMAGE_REUSE_LIMIT'i aşacaksa artanlar yapay
        zekâ olur (kalite kapısı çok tekrarlı belgeseli gizli bırakır); ondan önce kesitin en iyi stok görüntüsü."""
        def spread(xs: list[int], n: int) -> list[int]:
            return [xs[int((k + 0.5) * len(xs) / n)] for k in range(n)] if 0 < n < len(xs) else xs[:max(0, n)]

        miss = [i for i, st in enumerate(status) if st == "missing"]
        near, used = [], set()
        for i in miss:
            p = next((p for g, p in sorted(good, key=lambda g: abs(g[0] - i)) if abs(g - i) <= 2 and p not in used), None)
            if p is not None:
                used.add(p)
                near.append(i)
        near = spread(near, int(len(tasks) * config.IMAGE_REUSE_MAX_SHARE))
        want = [i for i in miss if i not in near and (tasks[i][0], tasks[i][1]) in self._ai_wait]
        cap = max(0, int(len(tasks) * config.AI_IMAGE_MAX_SHARE) - self.stats["ai_image"])
        if len(want) <= cap or not good:
            return set(want)
        ai = set(spread(want, cap))
        rest = [i for i in want if i not in ai]
        room = max(0, int(len(tasks) * config.IMAGE_REUSE_LIMIT) - (len(miss) - len(want)))
        if len(rest) > room:
            weak = {i: self._weak.get(self.shot_paths(tasks[i][0], tasks[i][1])[1].stem) for i in rest}
            stock, seen = [], set()
            for i in sorted((i for i in rest if weak[i]), key=lambda i: -weak[i]["score"]):
                if len(stock) < len(rest) - room and weak[i]["key"] not in seen:     # yalnızca gerektiği kadar
                    seen.add(weak[i]["key"])
                    stock.append(i)
            left = [i for i in rest if i not in stock]
            real = set(spread(left, room))
            over = [i for i in left if i not in real]
            self._weak_use = set(stock)
            ai.update(over)
            log.info("Yapay zekâ sınırı (%d kesit) doldu: %d kesitte videonun gerçek görüntüleri, %d kesitte en yakın "
                     "stok görüntü.", cap, len(real), len(stock))
            if over:
                log.warning("Yapay zekâ sınırı aşılıyor: %d kesit için gerçek görüntü kalmadı.", len(over))
        return ai

    def _fitting_reuse(self, sid: str, options: list[Path], text: str) -> tuple[Path | None, float]:
        """Tekrar kullanılacak görüntü yeni cümlesine uyuyor mu (27.12.2026: Iva Toguri belgeselinde konferans cümlesinde
        yanan gemiler, 1979'da Başkan Ford çıkmıştı)? options yakınlık sırasında; aynı cümlenin görüntüsü zaten
        denetlendi. Kaydının adı cümleyle ortak sözcük taşıyanlar öne alınır. İlk "uygun" olan, yoksa en yüksek puanlı
        olan döner; denetim kapalıysa sıradaki ilk görüntü (eski davranış)."""
        if options and options[0].name.split("_shot")[0] == sid:
            return options[0], 1.0
        words = stilbuch.subject_words(text)
        named = [p for p in options if words & stilbuch.subject_words((self.origins.get(p.name) or {}).get("title", ""))]
        best: tuple[Path | None, float] = (None, -1.0)
        near = [p for p in options if p not in named]
        half = config.IMAGE_REUSE_TRIES // 2
        for p in (named[:half] + near)[:config.IMAGE_REUSE_TRIES]:
            if (sid, p.name) not in self._reuse_fit:
                self._reuse_fit[(sid, p.name)] = self.check.verdict(
                    sid, p, (self.origins.get(p.name) or {}).get("title", ""), f"tekrar ({sid})")
            verdict, score = self._reuse_fit[(sid, p.name)]
            if verdict == SKIP:
                return best if best[0] is not None else (options[0], 1.0)
            if score > best[1]:
                best = (p, score)
            if verdict == FIT:
                break
        return best

    def _fill_missing(self, tasks: list[tuple], status: list[str]) -> None:
        """Eksik kesitleri videonun cümleye uyan başka bir görüntüsüyle doldurur (boş tuval son çare)."""
        # kanıt kartı kopyalanmaz: her olgu bir kez gösterilir
        # dönem filmi de kopyalanmaz: başka yerin görüntüsü olayın kendi kayıtlarından çok yer tutmasın
        good = [(i, p) for i, p in ((i, self._existing(t[0], t[1])) for i, t in enumerate(tasks))
                if p is not None and (self.origins.get(p.name) or {}).get("kind") != "card"
                and not (self.origins.get(p.name) or {}).get("context")]
        reuse: Counter = Counter()
        texts = {s.id: s.text for s in self.plan.sentences()} if getattr(self, "plan", None) else {}
        misfits: list[str] = []
        ai = self._ai_shots(tasks, status, good)
        for i, t in enumerate(tasks):
            if status[i] != "missing":
                continue
            vid, img = self.shot_paths(t[0], t[1])
            if i in self._weak_use:
                if self._use_spare(img, self._weak):
                    status[i] = "ok"
                    self._outcome(t[2].source, "stok (sınırın altında)")
                    continue
                ai.add(i)                   # bu arada başka kesitte kullanıldı: tekrar payı sınırı aşmasın
            if i in ai and self._ai_wait[(t[0], t[1])]():
                status[i] = "ok"
                self._outcome(t[2].source, "yapay zekâ")
                continue
            # aday sırası: aynı cümle, sonra en yakın kesit; bir görüntü en fazla MAX_REUSE_PER_SOURCE kez. Daha önce
            # tekrarlanan görüntü ve başka cümlenin stok görüntüsü geriye düşer (konunun arşiv fotoğrafı öne geçer)
            def far(g: tuple[int, Path], i: int = i) -> int:
                stock = (self.origins.get(g[1].name) or {}).get("kind") == "stock"
                return abs(g[0] - i) + 8 * reuse[g[1]] + (4 if stock else 0)

            options = [p for _, p in sorted(good, key=lambda g: (g[1].name.split("_shot")[0] != t[0] or reuse[g[1]] > 0,
                                                                 far(g))) if reuse[p] < MAX_REUSE_PER_SOURCE]
            pick, score = self._fitting_reuse(t[0], options, texts.get(t[0], "")) if options else (None, 0.0)
            if pick is not None and score < config.IMAGE_FIT_LOOSE:
                weak = self._weak.get(img.stem)      # videodaki hiçbir görüntü uymuyor: bu cümle için bulunmuş stok daha yakınsa o
                if weak and weak["score"] >= score and self._use_spare(img, self._weak):
                    status[i] = "ok"
                    self._outcome(t[2].source, "stok (sınırın altında)")
                    continue
                misfits.append(f"{img.stem} ({score:.2f})")
            if pick is None and good:
                pick = min(good, key=lambda g: reuse[g[1]])[1]
            if pick is not None:
                dst = vid if pick.suffix == ".mp4" else img
                shutil.copyfile(pick, dst)
                with self._lock:            # kopya, kaynağının etiketini taşır (aynı BEWEISSTÜCK numarası)
                    if pick.name in self.origins:
                        self.origins[dst.name] = {**self.origins[pick.name], "reused": True}
                reuse[pick] += 1
                self._count("reused")
            else:
                self._canvas(img, t[4])
        if misfits:
            log.info("Tekrar kullanılan %d görüntü cümlesine uymuyor, daha iyisi yok: %s", len(misfits), ", ".join(misfits))

    def prepare_all_visuals(self) -> None:
        self.check_providers()
        self._place_documents()          # belgeler önce: o kesitler dolu olur, zincir onları atlar ("cached")
        seed0 = int(hashlib.sha1(self.plan.topic_id.encode()).hexdigest()[:6], 16) % 100000
        tasks = []
        n = 0
        for s in self.plan.sentences():
            for i, sh in enumerate(s.shots, 1):
                n += 1
                tasks.append((s.id, i, sh, seed0 + n, n))
        log.info("Görseller tedarik ediliyor: %d kesit (kaynak makale görselleri, arşivler: %s, Wikimedia, Internet "
                 "Archive film -> kanıt kartı -> stok -> AI "
                 "son çare: %s)", len(tasks), ", ".join(self.archives.providers()) or "-",
                 "Cloudflare FLUX" if self.cf_ok else ("Pollinations" if self.ai_ok else "kapalı"))
        if self._film_turn(0):
            log.info("Dönem filmi: konunun yılı %d; arşiv ve stok kesitlerinin yarısında önce %d-%d arası belgesel "
                     "filmi denenir (en fazla %d kesit, %d film).", self.film_year,
                     self.film_year + ARCHIVE_FILM_YEARS[0], self.film_year + ARCHIVE_FILM_YEARS[1],
                     ARCHIVE_FILM_CLIPS_MAX, ARCHIVE_FILM_MAX)
        elif self.ia_ok:
            log.info("Dönem filmi aranmıyor: konunun yılı %s (film dönemi %d'den sonra).",
                     self.film_year or "bilinmiyor", FILM_ERA_START)
        t0 = time.monotonic()
        status = ["missing"] * len(tasks)
        with ThreadPoolExecutor(max_workers=FETCH_WORKERS) as ex:
            futs = {ex.submit(self.fetch_shot, *t): k for k, t in enumerate(tasks)}
            for f, k in futs.items():
                try:
                    status[k] = f.result()
                except Exception as e:  # tek kesit tüm üretimi durdurmasın
                    log.warning("Kesit tedarik hatası (%s_shot%d): %s", tasks[k][0], tasks[k][1], e)
        self._place_cards(tasks, status)
        missing = status.count("missing")
        if missing:
            self._fill_missing(tasks, status)
            log.warning("%d/%d kesit için uygun görüntü bulunamadı: %d kesit videodaki başka bir görüntüyle, %d kesit "
                        "yapay zekâ görseliyle ya da sınırdaki stok görüntüyle dolduruldu.", missing, len(tasks), status.count("missing"),
                        missing - status.count("missing"))
        log.info("Görsel tedariki bitti (%.0f sn). Dağılım: %s", time.monotonic() - t0, dict(self.stats))
        if self.film_clips:
            log.info("Dönem filmi: %d filmden %d kesit (%d tanesi stok görüntünün yerine).",
                     self._own_films(), self.film_clips,
                     self.film_for_stock)
        if self.context_clips:
            log.info("Ayrıca %d kesit aynı konunun dönem filminden (olayın kendi filmi değil, ekranda VERGLEICHSFILM).",
                     self.context_clips)
        self.log_funnel()
        shutil.rmtree(self.scenes_dir / "_films", ignore_errors=True)     # kesitler kesildi; tam filmler yer kaplamasın
        for f in self.scenes_dir.glob("_weak_*"):                          # kullanılmayan yedek stoklar
            f.unlink(missing_ok=True)

        thumb_bg = self.scenes_dir / "thumb_bg.jpg"
        if not thumb_bg.exists():
            q = keywords(self.plan.seo.thumbnail_prompt_en) or "dark mysterious archive"
            # kapak da gerçek kayıttan: videodaki en büyük arşiv fotoğrafı; yoksa FLUX, stok, Wikimedia
            if not (self._archive_thumb(thumb_bg)
                    or self._ai(self.plan.seo.thumbnail_prompt_en, thumb_bg, seed0 + 999,
                                style=config.THUMB_ART_DIRECTION)
                    or self._stock_photo(q, thumb_bg) or self._wikimedia(q, thumb_bg)):
                stills = [p for p in (self._existing(t[0], t[1]) for t in tasks)
                          if p is not None and p.suffix == ".jpg" and p.name not in self.thumb_rejected]
                if stills:
                    shutil.copyfile(stills[0], thumb_bg)
                else:
                    self._canvas(thumb_bg, 99)
            elif config.THUMB_FIRST_SHOT:
                self._open_on_thumbnail(thumb_bg, self.thumb_origin or self.origins.get(thumb_bg.name))

    def _open_on_thumbnail(self, thumb_bg: Path, origin: dict | None) -> bool:
        """Belgeselin ilk kesiti kapak görseli olur: tıklayan izleyici vaat edilen resmi ilk saniyede görür
        (Studio kitle tutma, 08.12.2026: izleyicinin çoğu ilk 20-40 sn'de çıkıyordu). İlk cümlenin ilk kesiti
        değiştirilir; kaynağı (arşiv kartı, KI/Symbolbild etiketi) kapak görselinin kaynağından gelir. Kapak
        yedekten (başka bir kesitin kopyası ya da boş tuval) geldiyse ya da ilk cümle grafikse dokunulmaz."""
        if not origin or origin.get("kind") not in ("archive", "ai", "stock") or not thumb_bg.exists():
            return False
        sents = self.plan.sentences()
        if not sents or not sents[0].shots or sents[0].graphic is not None:
            return False
        sid = sents[0].id
        vid, img = self.shot_paths(sid, 1)
        cur = self.origins.get(img.name) or self.origins.get(vid.name) or {}
        if cur.get("opening") or (origin.get("url") and cur.get("url") == origin.get("url") and img.exists()):
            return False            # zaten kapak görseli
        for p in (vid, img):
            p.unlink(missing_ok=True)
            self.origins.pop(p.name, None)
        shutil.copyfile(thumb_bg, img)
        with self._lock:
            self.origins[img.name] = {**origin, "opening": True}
        self.stats["opening_thumb"] += 1
        log.info("Açılış kesiti kapak görseli: %s (%s %s)", img.name, origin.get("kind"),
                 origin.get("source") or origin.get("title", "")[:60])
        return True

    # ================================================================== #
    # Anlatıcı sesi (edge-tts)
    # ================================================================== #
    @staticmethod
    def audio_path(sentence_id: str) -> Path:
        return config.AUDIO_DIR / f"{sentence_id}.mp3"

    async def _tts_one(self, sem: asyncio.Semaphore, sid: str, text: str) -> None:
        import edge_tts  # tembel import: test ortamında şart değil

        out = self.audio_path(sid)
        if out.exists() and out.stat().st_size > 2000:
            return
        voices = list(self.lang.voices)
        last: Exception | None = None
        async with sem:
            for attempt in range(config.TTS_RETRIES):
                voice = voices[0] if attempt < config.TTS_RETRIES - 1 else voices[-1]
                tmp = out.with_suffix(".part.mp3")
                try:
                    await edge_tts.Communicate(text, voice, rate=TTS_RATE).save(str(tmp))
                    if tmp.exists() and tmp.stat().st_size > 2000:
                        tmp.replace(out)
                        return
                    raise RuntimeError("boş ses dosyası")
                except Exception as e:
                    last = e
                    await asyncio.sleep(2 * (attempt + 1))
        raise RuntimeError(f"TTS başarısız ({sid}): {last}")

    async def _tts_all(self) -> None:
        sem = asyncio.Semaphore(TTS_CONCURRENCY)
        await asyncio.gather(*(self._tts_one(sem, s.id, self._spoken(s.text)) for s in self.plan.sentences()))

    # ---- Google Cloud Text-to-Speech (Chirp 3 HD) ------------------------- #
    def google_voice(self) -> str:
        loc = GOOGLE_LOCALES.get(self.lang.code, f"{self.lang.code}-{self.lang.code.upper()}")
        return f"{loc}-Chirp3-HD-{config.GOOGLE_TTS_VOICE}"

    def _google_tts_one(self, sid: str, text: str, audio_cfg: dict) -> None:
        out = self.audio_path(sid)
        if out.exists() and out.stat().st_size > 2000:
            return
        voice = self.google_voice()
        body = {"input": {"text": text}, "voice": {"languageCode": voice.rsplit("-Chirp3", 1)[0], "name": voice},
                "audioConfig": audio_cfg}
        last = ""
        for attempt in range(config.TTS_RETRIES + 1):
            try:
                r = requests.post(GOOGLE_TTS_URL, params={"key": config.GOOGLE_TTS_API_KEY}, json=body, timeout=60)
            except requests.RequestException as e:
                last = f"bağlantı: {e}"
                time.sleep(2 * (attempt + 1))
                continue
            if r.status_code == 200:
                usage.count(usage.TTS, len(text))
                data = base64.b64decode(r.json().get("audioContent", ""))
                if len(data) > 2000:
                    tmp = out.with_suffix(".part.mp3")
                    tmp.write_bytes(data)
                    if self._pitch and not pitch_shift(tmp, self._pitch):
                        tmp.unlink(missing_ok=True)
                        raise GoogleTTSError(f"{sid}: ses tonu ayarlanamadı")
                    tmp.replace(out)
                    return
                last = "boş ses"
                continue
            last = f"HTTP {r.status_code}: {r.text[:300]}"
            if r.status_code == 400 and "speakingRate" in audio_cfg and "rate" in r.text.lower():
                audio_cfg.pop("speakingRate", None)       # ses hız ayarını desteklemiyorsa normal hızla dene
                log.warning("Google TTS hız ayarını kabul etmedi; normal hızla devam ediliyor.")
                continue
            if r.status_code in (429, 500, 502, 503, 504):
                time.sleep(min(30, 3 * 2 ** attempt))
                continue
            break                                          # 400/401/403/404: tekrar denemek işe yaramaz
        raise GoogleTTSError(f"{sid}: {last}")

    def _google_all(self) -> None:
        audio_cfg = {"audioEncoding": "MP3", "sampleRateHertz": 24000, "speakingRate": config.GOOGLE_TTS_RATE}
        sents = self.plan.sentences()
        self._pitch = config.GOOGLE_TTS_PITCH
        try:                                                # ilk cümle: anahtar/ses/hız/ton ayarını sına
            self._google_tts_one(sents[0].id, self._spoken(sents[0].text), audio_cfg)
        except GoogleTTSError as e:
            if not self._pitch or "ton" not in str(e):
                raise
            log.warning("Ses tonu ayarlanamadı (FFmpeg); anlatım tonu değiştirilmeden üretilecek.")
            self._pitch = 0.0                               # tüm cümleler aynı (değiştirilmemiş) tonda olsun
            self._google_tts_one(sents[0].id, self._spoken(sents[0].text), audio_cfg)
        with ThreadPoolExecutor(max_workers=TTS_CONCURRENCY) as ex:
            list(ex.map(lambda s: self._google_tts_one(s.id, self._spoken(s.text), audio_cfg), sents[1:]))

    def _spoken(self, text: str) -> str:
        """Sese giden metin: data/aussprache.json okunuş sözlüğü (yabancı adlar); altyazı yazılışı korur."""
        return stilbuch.tts_text(text, self.lang.code)

    def _clear_audio(self) -> None:
        for s in self.plan.sentences():
            self.audio_path(s.id).unlink(missing_ok=True)
        self.audio_path(OUTRO_LINE_ID).unlink(missing_ok=True)
        for p in config.AUDIO_DIR.glob("short_line_*.mp3"):
            p.unlink(missing_ok=True)

    def _short_lines(self, google: bool) -> None:
        """Short'un kendi hikâyesi (ShortPlan.lines), anlatımla aynı sesle. Bir cümle bile olmazsa hiçbiri kullanılmaz: Short
        belgeselin ilk belgeli cümlelerinden kurulur (short_renderer.render_short)."""
        short = getattr(self.plan, "short", None)
        lines = list(getattr(short, "lines", None) or []) if config.SHORTS_ENABLED else []
        if not lines:
            return
        ids = short.audio_ids()
        try:
            if google:
                for sid, x in zip(ids, lines):
                    self._google_tts_one(sid, self._spoken(x.text), {
                        "audioEncoding": "MP3", "sampleRateHertz": 24000, "speakingRate": config.GOOGLE_TTS_RATE})
            else:
                async def speak() -> None:
                    sem = asyncio.Semaphore(TTS_CONCURRENCY)
                    await asyncio.gather(*(self._tts_one(sem, sid, self._spoken(x.text)) for sid, x in zip(ids, lines)))
                asyncio.run(speak())
            log.info("Short'un kendi anlatımı hazır: %d cümle.", len(lines))
        except Exception as e:  # noqa: BLE001 - Short yüzünden belgesel durmaz
            log.warning("Short'un anlatımı seslendirilemedi, Short belgeselin cümlelerinden kurulacak: %s", str(e)[:200])
            for sid in ids:
                self.audio_path(sid).unlink(missing_ok=True)

    def _outro_line(self, google: bool) -> None:
        """Kapanışta söylenen tek cümle (config.OUTRO_LINES), anlatımla aynı sesle. Olmazsa kapanış konuşmasız kalır."""
        lines = config.OUTRO_LINES.get(self.lang.code, ())
        if not (config.OUTRO_ENABLED and config.OUTRO_VOICE and lines):
            return
        text = lines[int(getattr(self.plan, "case_no", 0) or 0) % len(lines)]
        try:
            if google:
                self._google_tts_one(OUTRO_LINE_ID, self._spoken(text), {
                    "audioEncoding": "MP3", "sampleRateHertz": 24000, "speakingRate": config.GOOGLE_TTS_RATE})
            else:
                asyncio.run(self._tts_one(asyncio.Semaphore(1), OUTRO_LINE_ID, self._spoken(text)))
            log.info("Kapanış cümlesi: %s", text)
        except Exception as e:  # noqa: BLE001 - tek cümle yüzünden üretim durmaz
            log.warning("Kapanış cümlesi seslendirilemedi, kapanış konuşmasız: %s", str(e)[:200])

    def generate_narration(self) -> None:
        """Tek anlatıcı: Google (Chirp 3 HD) ya da Edge. Bir videoda iki ses asla karışmaz."""
        n = len(self.plan.sentences())
        t0 = time.monotonic()
        marker = config.AUDIO_DIR / ".voice"
        want = (f"{self.google_voice()}|hız={config.GOOGLE_TTS_RATE}|ton={config.GOOGLE_TTS_PITCH}"
                if config.GOOGLE_TTS_API_KEY else self.lang.voices[0])
        if not marker.exists() or marker.read_text(encoding="utf-8").strip() != want:
            self._clear_audio()                            # önbellekteki başka bir sesin dosyaları kullanılmasın
        if config.GOOGLE_TTS_API_KEY:
            log.info("Anlatıcı sesi üretiliyor: %d cümle, ses: %s (Google Chirp 3 HD), hız: %s, ton: %+.1f yarım ton",
                     n, self.google_voice(), config.GOOGLE_TTS_RATE, config.GOOGLE_TTS_PITCH)
            try:
                self._google_all()
                want = f"{self.google_voice()}|hız={config.GOOGLE_TTS_RATE}|ton={self._pitch}"
                marker.write_text(want, encoding="utf-8")
                self.voice_used = want
                self._outro_line(google=True)
                self._short_lines(google=True)
                log.info("Anlatım hazır (%.0f sn).", time.monotonic() - t0)
                return
            except Exception as e:
                log.warning("Google TTS kullanılamadı, anlatımın tamamı Edge sesiyle (%s) üretilecek: %s",
                            self.lang.voices[0], str(e)[:300])
                self._clear_audio()
        log.info("Anlatıcı sesi üretiliyor: %d cümle, ses: %s, hız: %s", n, self.lang.voices[0], TTS_RATE)
        asyncio.run(self._tts_all())
        marker.write_text(self.lang.voices[0], encoding="utf-8")
        self.voice_used = self.lang.voices[0]
        self._outro_line(google=False)
        self._short_lines(google=False)
        log.info("Anlatım hazır (%.0f sn).", time.monotonic() - t0)

    def _archive_thumb(self, dst: Path) -> bool:
        """Kapak arka planı: videonun arşiv fotoğraflarından (yatay, en az 1280 px) telefon boyutunda kodla puanlanıp
        görsel modelin başlığa göre seçtiği (src/thumb_pick.py). Eskiden en büyük görsel seçiliyordu."""
        from src import packaging, thumb_pick
        seo = self.plan.seo
        acts = getattr(self.plan, "acts", [])
        opening = {s.id for s in acts[0].sentences[:4]} if acts else set()
        striking = False
        try:
            # gazete sayfası kapak olmaz (Fraktur sütunları telefonda okunmaz)
            pool = {n: o for n, o in self.origins.items() if o.get("media") != "paper"}
            person = packaging.plan_central_figure(self.plan) if hasattr(self.plan, "sentences") else ""
            year, tag = packaging.thumb_year_tag(getattr(seo, "thumbnail_tag", ""),
                                                 getattr(self.plan, "case_year", "") or "",
                                                 getattr(self.plan, "case_no", 0) or 0,
                                                 getattr(seo, "title", "") or "")
            if person:
                log.info("Kapak: merkezdeki kişi %s (portresi öne çıkar).", person)
            got = thumb_pick.pick(self.scenes_dir, pool,
                                  title=getattr(seo, "title", "") or getattr(self.plan, "working_title", ""),
                                  headline=getattr(seo, "thumbnail_text", ""),
                                  tag=tag or None, opening=opening,
                                  rejected=self.thumb_rejected, person=person,
                                  year=year if config.THUMB_PORTRAIT else None)
            best = got.path if got else None
            striking = bool(got and got.striking)
        except Exception as e:  # noqa: BLE001 - kapak seçimi üretimi durdurmaz: eski kural (en büyük görsel)
            log.warning("Kapak seçimi başarısız, en büyük arşiv görseli kullanılacak: %s", e)
            best = self._largest_archive()
        if best is None:
            return False
        shutil.copyfile(best, dst)
        self.thumb_origin = dict(self.origins[best.name])
        # Short'un açılışı kapağın kaynağını buradan okur (yalnızca seçilmiş arşiv kapağı; tedarik iş parçacıkları bitti)
        self.origins[dst.name] = {**self.thumb_origin, "thumb": True, "striking": striking}
        log.info("Kapak arka planı arşiv görselinden: %s (%s)", best.name, self.origins[best.name].get("source", ""))
        return True

    def _largest_archive(self) -> Path | None:
        """Eski kapak kuralı (yalnızca seçici hata verirse): en büyük yatay arşiv fotoğrafı, en az 1280 px."""
        best, area = None, 0
        for name, o in list(self.origins.items()):
            p = self.scenes_dir / name
            if o.get("kind") != "archive" or o.get("media") in ("film", "paper") or o.get("reused") \
                    or p.suffix != ".jpg" or name == "thumb_bg.jpg" or name in getattr(self, "thumb_rejected", ()):
                continue
            try:
                with Image.open(p) as im:
                    w, h = im.size
            except OSError:
                continue
            if w >= 1280 and w >= h and w * h > area:
                best, area = p, w * h
        return best

    # ================================================================== #
    def write_credits(self) -> Path:
        path = config.OUTPUT_DIR / "credits.json"
        uniq = {(c.kind, c.url): c.__dict__ for c in self.credits}
        path.write_text(json.dumps(list(uniq.values()), ensure_ascii=False, indent=2), encoding="utf-8")
        return path

    FUNNEL_STAGES = ("sorgu", "sonuç", "lisans", "biçim", "boyut", "başlık", "tekrar", "cc_by_sınırı", "indirme",
                     "uymuyor", "kabul")

    def funnel(self) -> dict[str, dict[str, int]]:
        """Kaynak başına eleme dökümü: kaç arama, kaç sonuç, hangi aşamada kaçı elendi, kaçı kullanıldı."""
        out: dict[str, dict[str, int]] = {}
        for (provider, stage), n in sorted(self.archives.stats.items()):
            out.setdefault(provider, {})[stage] = n
        return {p: {s: d[s] for s in self.FUNNEL_STAGES if d.get(s)} for p, d in out.items()}

    def log_funnel(self) -> None:
        parts = []
        for p, d in self.funnel().items():
            drops = ", ".join(f"{s} -{d[s]}" for s in self.FUNNEL_STAGES[2:-1] if d.get(s))
            parts.append(f"{p}: {d.get('sorgu', 0)} sorgu, {d.get('sonuç', 0)} sonuç"
                         + (f" | elenen: {drops}" if drops else "") + f" | kabul {d.get('kabul', 0)}")
        log.info("Arşiv eleme dökümü: %s", "; ".join(parts) or "arşiv araması yapılmadı")
        for p, ex in self.title_rejects.items():
            log.info("Başlık eşleşmedi (%s, örnek): %s", p, " | ".join(ex))
        if self.fiction_rejects:
            log.info("Kurmaca görüntü alınmadı (sinema filmi, çizgi film): %d (örnek: %s)", len(self.fiction_rejects),
                     " | ".join(list(self.fiction_rejects)[:5]))
        n = sum(self.shot_outcomes.values())
        if n:
            log.info("Arşiv kesitleri (%d) neyle doldu: %s", n,
                     ", ".join(f"{k} {v}" for k, v in self.shot_outcomes.most_common()))
        if self.check.stats:
            log.info("Görsel denetimi: %s", self.check.summary())
        if self.cc_by_used:
            log.info("CC BY görsel: %d (atıflar açıklamaya yazılacak; sınır %d)", self.cc_by_used,
                     config.CC_BY_MAX_PER_VIDEO)

    def report(self) -> dict:
        total = sum(self.stats.values()) or 1
        real = sum(self.stats.get(k, 0) for k in ("stock_video", "stock_photo", "archive_photo", "archive_film",
                                                  "context_film"))
        archive = self.stats.get("archive_photo", 0) + self.stats.get("archive_film", 0)
        weak = self.stats.get("reused", 0) + self.stats.get("fallback_canvas", 0)
        return {
            "distribution": dict(self.stats),
            "real_footage_share": round(real / total, 2),
            "archive_share": round(archive / total, 2),
            "archive_films": self._own_films(),
            "archive_film_clips": self.film_clips,
            "archive_film_for_stock": self.film_for_stock,
            "context_film_clips": self.context_clips,
            "context_films": [{k: c.get(k, "") for k in ("title", "year", "place", "url")} for c in self._context or []],
            "film_era_year": self.film_year,
            "archive_sources": dict(self.archive_sources.most_common()),
            "archives": self.archives.providers(),
            "cloudflare_flux": "ok" if self.cf_ok else "kapalı",
            "ai_share": round(self.stats.get("ai_image", 0) / total, 2),
            "reused_or_blank_share": round(weak / total, 2),
            "provider_errors": dict(self.errors),
            "pexels": "ok" if self.pexels_ok else f"kapalı ({self.pexels_note})",
            "pixabay": "ok" if self.pixabay_ok else "kapalı",
            "pollinations": "ok" if self.ai_ok else "kapalı",
            "ai_seconds": round(self.ai_spent),
            "evidence_card_share": round(self.stats.get("evidence_card", 0) / total, 2),
            "cc_by_images": self.cc_by_used,
            "archive_funnel": self.funnel(),
            "image_check": {**dict(self.check.stats), "active": self.check.ok, "items": self.check.log},
            "archive_shot_outcomes": dict(self.shot_outcomes.most_common()),
            "title_rejects": self.title_rejects,
            "fiction_rejects": self.fiction_rejects,
        }

    def run(self) -> None:
        log.info("Medya üretimi başlatılıyor...")
        self.generate_narration()
        self.prepare_all_visuals()
        self.write_credits()
        self.write_origins()
        rep = self.report()
        (config.OUTPUT_DIR / "media_report.json").write_text(json.dumps(rep, ensure_ascii=False, indent=2),
                                                             encoding="utf-8")
        log.info("Arşiv görselleri kaynak bazında: %s", ", ".join(f"{k} {v}" for k, v in
                                                            self.archive_sources.most_common()) or "-")
        log.info("Tüm medya hazır. Gerçek görüntü payı: %%%d (arşiv %%%d), kanıt kartı: %%%d, yapay zekâ: %%%d, "
                 "tekrar/boş: %%%d", round(rep["real_footage_share"] * 100), round(rep["archive_share"] * 100),
                 round(rep["evidence_card_share"] * 100), round(rep["ai_share"] * 100),
                 round(rep["reused_or_blank_share"] * 100))
        if rep["reused_or_blank_share"] > 0.25:
            log.warning("Görsel kalitesi zayıf: kesitlerin %%%d'i tekrar kullanım veya boş. Sağlayıcı hataları: %s",
                        round(rep["reused_or_blank_share"] * 100), rep["provider_errors"] or "-")
