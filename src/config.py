"""Vor der Realität — merkezi konfigürasyon (Evergreen Gizem & Arşiv Serisi).

Kurallar:
  * Sırlar (API anahtarları) koda yazılmaz, yalnızca ortam değişkeninden okunur.
  * Varsayılanlar ücretsiz katmanlara göre seçilmiştir.
  * Her şey .env (yerel) veya GitHub Secrets/Variables (bulut) ile override edilebilir.
"""
from __future__ import annotations

import logging
import os
import sys
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import quote_plus
from zoneinfo import ZoneInfo

try:  # yerel geliştirmede .env oku; CI'da gerekmez
    from dotenv import load_dotenv

    load_dotenv()
except ImportError:
    pass


# --------------------------------------------------------------------------- #
# Ortam değişkeni yardımcıları
# --------------------------------------------------------------------------- #
def _env(name: str, default: str = "") -> str:
    return os.environ.get(name, default).strip()


def _env_list(name: str, default: list[str]) -> list[str]:
    raw = _env(name)
    return [x.strip() for x in raw.split(",") if x.strip()] if raw else list(default)


def _env_bool(name: str, default: bool = False) -> bool:
    raw = _env(name).lower()
    if not raw:
        return default
    return raw in {"1", "true", "yes", "on"}


def _env_int(name: str, default: int) -> int:
    try:
        return int(_env(name, str(default)))
    except ValueError:
        return default


# --------------------------------------------------------------------------- #
# Dizinler
# --------------------------------------------------------------------------- #
ROOT = Path(__file__).resolve().parent.parent
ASSETS_DIR = ROOT / "assets"
MUSIC_DIR = ASSETS_DIR / "music"
FONTS_DIR = ASSETS_DIR / "fonts"
DATA_DIR = ROOT / "data"
HISTORY_FILE = DATA_DIR / "history.json"
# Kanal analitiği (src/analytics.py, 'Kanal Analitiği' workflow'u): ham veri ve okunur rapor, depoya kaydedilir.
# Ayarlar ancak ANALYTICS_REVIEW_AT belgeselden sonra ve yalnızca öğrenen ayarlar kurallarıyla değişir (aşağıda).
ANALYTICS_FILE = DATA_DIR / "analytics.json"
ANALYTICS_REPORT = DATA_DIR / "analytics.md"
ANALYTICS_LAG_DAYS = _env_int("ANALYTICS_LAG_DAYS", 3)      # YouTube verisi ~2-3 gün gecikmeli (Pasifik günü)
ANALYTICS_LIVE_DAYS = _env_int("ANALYTICS_LIVE_DAYS", 90)   # "bugüne kadar" toplamı bu yaşa kadar güncellenir
ANALYTICS_REVIEW_AT = 30
ANALYTICS_REACH_FALLBACK = _env_bool("ANALYTICS_REACH_FALLBACK", True)   # gösterim/TO için toplu rapor yedeği
# Öğrenen ayarlar (src/learning.py, 14.12.2026): analitik çalışması konu puanı ağırlıklarını, seri ve yapı
# çarpanlarını küçük adımlarla günceller (data/learned.json); üretim bunları kullanır. LEARNING_ENABLED=0 (GitHub
# değişkeni): bot anında başlangıç ayarlarına döner.
LEARNED_FILE = DATA_DIR / "learned.json"
LEARNING_ENABLED = _env_bool("LEARNING_ENABLED", True)
LEARNING_MIN_VIDEOS = ANALYTICS_REVIEW_AT     # 7 günü dolmuş bu kadar belgesel birikmeden hiçbir ayar değişmez
LEARNING_REVIEW_EVERY = 6                     # değerlendirme her bu kadar yeni belgeselde bir
LEARNING_MIN_SCORED = 20                      # konu ağırlıkları için konu puanı kayıtlı en az bu kadar belgesel
LEARNING_EXPLORE = 0.2                        # üretim çalışmalarının bu kadarı bilerek başlangıç ayarlarıyla (deneme)

OUTPUT_DIR = ROOT / "output"
SCENES_DIR = OUTPUT_DIR / "scenes"
AUDIO_DIR = OUTPUT_DIR / "audio"
CLIPS_DIR = OUTPUT_DIR / "clips"
CACHE_DIR = OUTPUT_DIR / "cache"          # checkpoint/resume için önbellek
THUMB_DIR = OUTPUT_DIR / "thumbnails"
LOG_DIR = OUTPUT_DIR / "logs"
METADATA_FILE = OUTPUT_DIR / "metadata.json"

ALL_OUTPUT_DIRS = (SCENES_DIR, AUDIO_DIR, CLIPS_DIR, CACHE_DIR, THUMB_DIR, LOG_DIR)


def ensure_dirs() -> None:
    for d in (DATA_DIR, MUSIC_DIR, FONTS_DIR, *ALL_OUTPUT_DIRS):
        d.mkdir(parents=True, exist_ok=True)


# --------------------------------------------------------------------------- #
# Sırlar (hepsi ortam değişkeni)
# --------------------------------------------------------------------------- #
GEMINI_API_KEY = _env("GEMINI_API_KEY") or _env("GOOGLE_API_KEY")

PEXELS_API_KEY = _env("PEXELS_API_KEY")
# Pexels artık API anahtarı vermiyor (06.12.2026): varsayılan KAPALI, stok görüntü Pixabay'den. Kullanıcıdan anahtar
# yenilemesi istenmez. Ileride geçerli bir anahtar olursa PEXELS_ENABLED=1 ile açılır.
PEXELS_ENABLED = _env_bool("PEXELS_ENABLED", False)
CF_ACCOUNT_ID = _env("CF_ACCOUNT_ID") or _env("CLOUDFLARE_ACCOUNT_ID")   # Cloudflare Workers AI (FLUX)
CF_API_TOKEN = _env("CF_API_TOKEN") or _env("CLOUDFLARE_API_TOKEN")
# Anlatıcı: Google Cloud Text-to-Speech, Chirp 3 HD sesleri. Anahtar yoksa ya da servis hata verirse
# anlatımın tamamı ücretsiz Edge sesiyle (LangConfig.voices) üretilir.
GOOGLE_TTS_API_KEY = _env("GOOGLE_TTS_API_KEY")
GOOGLE_TTS_VOICE = _env("GOOGLE_TTS_VOICE", "Algenib")            # tam ad: <dil>-Chirp3-HD-<ses>
GOOGLE_TTS_RATE = float(_env("GOOGLE_TTS_RATE", "0.94"))           # 1.0 = normal hız
# Sesi biraz kalınlaştırma (yarım ton; 0 = kapalı). Süre değişmez; -1.5'ten fazlası yapay duyulabilir.
GOOGLE_TTS_PITCH = float(_env("GOOGLE_TTS_PITCH", "-1.2"))
POLLINATIONS_API_KEY = _env("POLLINATIONS_API_KEY")     # opsiyonel (sk_...)
# Pollinations varsayılan KAPALI (06.12.2026): görselleri kanal için fazla zayıf bulundu. Yerine gerçek arşiv görseli;
# yapay zekâ yalnızca son çare (Cloudflare FLUX).
POLLINATIONS_ENABLED = _env_bool("POLLINATIONS_ENABLED", False)
WIKI_CONTACT = _env("WIKI_CONTACT")                     # Wikimedia User-Agent için e-posta/URL

YT_CLIENT_ID = _env("YT_CLIENT_ID")
YT_CLIENT_SECRET = _env("YT_CLIENT_SECRET")
YT_REFRESH_TOKEN = _env("YT_REFRESH_TOKEN")

TELEGRAM_BOT_TOKEN = _env("TELEGRAM_BOT_TOKEN")         # opsiyonel hata bildirimi
TELEGRAM_CHAT_ID = _env("TELEGRAM_CHAT_ID")


# --------------------------------------------------------------------------- #
# LLM (metin) — model adları .env'den değiştirilebilir
# --------------------------------------------------------------------------- #
# Gemini'nin ücretsiz katmanında kota MODEL BAŞINA günlüktür ve 09:00 Berlin'de (kışın 08:00 UTC) yenilenir. Güçlü
# modellerin her birinde günde 20, Flash-Lite'larda 500 istek var; 503 ile dönen istek de haktan düşüyor
# (ölçüm 21.12.2026). Bu yüzden işler modellere bölünür: metni bir model yazar, başka biri puanlar, üçüncüsü olguları
# denetler ve görselleri planlar; hiçbiri öbürünün hakkını yemez (21.12.2026, kota paketi; ayrıntı KANAL_BIBEL).
HELIUM, HYDROGEN = "gemini-4-helium", "gemini-4-hydrogen"
FLASH_38, FLASH_36, FLASH_3 = "gemini-3.8-flash", "gemini-3.6-flash", "gemini-3-flash-preview"
# Son çare: yalnızca küçük işler (senaryoyu asla yazmaz)
LITE_MODELS = _env_list("LITE_MODELS", ["gemini-3.5-flash-lite", "gemini-3.1-flash-lite"])
# Aynı kotayı paylaşan adlar: eski ad yeni modele yönleniyor (yanıttaki modelVersion ile doğrulandı)
_QUOTA_POOLS = {"gemini-3.5-flash": FLASH_36, "gemini-3.7-flash": FLASH_38, "gemini-helium": HELIUM}
# Yazar dışındaki işlerin model sırası (src/llm.py etikete göre seçer); hepsi dolarsa LITE_MODELS
TASK_MODELS = {
    "critic": _env_list("CRITIC_MODELS", [FLASH_38, FLASH_36, FLASH_3]),          # senaryoyu puanlar
    "editor": _env_list("EDITOR_MODELS", [FLASH_38, FLASH_36, FLASH_3]),          # üslup ve yazım düzeltmesi
    "facts": _env_list("FACT_MODELS", [FLASH_36, FLASH_38, FLASH_3]),             # konu, olgu, olgu denetimi, başlık
    "default": _env_list("TASK_MODELS_DEFAULT", [FLASH_36, FLASH_38, FLASH_3]),   # kesitler, grafik, Short, kapak
}
# Önemli işler: modellerin hepsi yoğunsa (503) beklenip bir tur daha denenir, ancak sonra Flash-Lite'a düşülür
TASK_ROUNDS = {"critic": 2, "editor": 1, "facts": 2, "default": 1}
_TASK_LABELS = {"critique": "critic", "style": "editor", "aphorism-pick": "critic", "packaging-truth": "critic",
                "proofread": "editor", "proofread-packaging": "editor",
                "shortlist": "facts", "facts": "facts", "facts-more": "facts", "factcheck": "facts", "factcheck-final": "facts",
                "open-claims": "facts", "short-facts": "facts", "seo": "facts", "seo-free": "facts"}
LLM_ROUND_WAITS_S = (45, 120)                             # turlar arası bekleme
# Olgu çıkarma senaryonun temeli: güçlü modeller yoğunsa (503) Flash-Lite'a düşmeden önce daha uzun beklenir
FACTS_WAITS_S = (45, 120, 240)
LLM_MAX_REJECTS = _env_int("LLM_MAX_REJECTS", 4)          # tek işte güçlü modellerden reddedilen yanıt üst sınırı
LLM_BACKOFF_BASE_S = _env_int("LLM_BACKOFF_BASE_S", 6)
LLM_BACKOFF_MAX_S = 60
# Dakikalık sınır: güçlü modellerde 5, Flash-Lite'ta 15 istek/dk. Aralık model başına, bütün iş için ortak sayılır.
LLM_MIN_INTERVAL_S = float(_env("LLM_MIN_INTERVAL_S", "12.5"))
LLM_LITE_INTERVAL_S = float(_env("LLM_LITE_INTERVAL_S", "4.2"))
# Gemini isteği bu sürede yanıt vermezse hata sayılır ve sıradaki modele geçilir (yoksa bağlantı saatlerce askıda kalabiliyor)
LLM_REQUEST_TIMEOUT_S = _env_int("LLM_REQUEST_TIMEOUT_S", 240)
# Kütüphanenin kendi zaman aşımı işlemezse de Gemini çağrısı bu sürede kesilir (29.11: bir istek 2 sa 20 dk takıldı)
LLM_HARD_TIMEOUT_S = _env_int("LLM_HARD_TIMEOUT_S", 300)
# Kapağa bakan işler (aday seçimi, çizimin denetimi, eski kapağın okunması): tek model COVER_ASK_S bekler, toplam süre sıradaki
# bütün modellere yeter. 31.12.2026'da toplam 180 sn iken ilk iki model takılınca üçüncüye hiç sorulmadı, iki çizim çöpe gitti
COVER_ASK_S = 90
COVER_CHECK_S = _env_int("COVER_CHECK_S", 480)
# Bu kadar süre hiç log yazılmazsa tüm iş parçacıklarının yığını loga basılır (nerede takıldığı görünsün)
HANG_DUMP_S = _env_int("HANG_DUMP_S", 1200)
# Senaryo yazarı (anlatı planı + bölümler); ayrıntı src/llm_writer.py. İlk WRITER_MAIN_COUNT model asıl yazarlar:
# ikisi de yoğunsa beklenip yeniden denenir. Sonrakiler yalnızca asıl yazarlar o çağrıda hiç yanıt vermezse yazar.
# Flash-Lite listede yok: zayıf metin yazdırmaktansa senaryo sonraki saate kalır.
WRITER_MODELS = _env_list("WRITER_MODELS", [HELIUM, HYDROGEN, FLASH_36, FLASH_38])
WRITER_MAIN_COUNT = _env_int("WRITER_MAIN_COUNT", 2)
# Asıl yazarların turları arası bekleme (3 tur). 503 de haktan düştüğü için tur sayısı değil, aralık uzun: 23.12.2026
# sabahı (60, 180) ile 3. bölümün bütün turları birkaç dakikada, aynı yoğunluğun içinde tükendi.
WRITER_ROUND_WAITS_S = (300, 900)
WRITER_WAIT_TOTAL_S = _env_int("WRITER_WAIT_TOTAL_S", 3600)   # bir çalışmada toplam; aşılırsa yalnızca ilk bekleme
WRITER_TIMEOUT_S = _env_int("WRITER_TIMEOUT_S", 300)
WRITER_REST_S = _env_int("WRITER_REST_S", 600)            # 3 tur boşa çıktıysa bu süre boyunca yalnızca 1 tur denenir


def quota_pool(model: str) -> str:
    """Modelin günlük kotasının adı (aynı kotayı paylaşan adlar tek havuz sayılır)."""
    model = model.removeprefix("models/")
    return _QUOTA_POOLS.get(model, model)


def min_interval_s(model: str) -> float:
    return LLM_LITE_INTERVAL_S if "flash-lite" in model else LLM_MIN_INTERVAL_S


def task_of(label: str) -> str:
    return _TASK_LABELS.get(label, "default")


# --------------------------------------------------------------------------- #
# İçerik mimarisi: koleksiyonlar, hedef süre, perde planı
# --------------------------------------------------------------------------- #
COLLECTIONS = (
    {"id": "schatten_genies", "name": "Schattengenies",
     "brief": "Bilim insanlarının az bilinen, belgelenmiş yönleri ve el konulan/unutulan çalışmaları.",
     "playlist": "Schattengenies – vergessene Forscher & Erfinder",
     "playlist_desc": "Wissenschaftler, Erfinder und Ingenieure, deren Arbeit beschlagnahmt, verdrängt oder vergessen "
                      "wurde – erzählt anhand belegter Quellen."},
    {"id": "dunkle_korridore", "name": "Dunkle Korridore der Macht",
     "brief": "Siyaset ve istihbaratın belgelenmiş gizli operasyonları (Gladio, Crypto AG gibi).",
     "playlist": "Dunkle Korridore der Macht – Politik, Geld & Geheimdienste",
     "playlist_desc": "Dokumentierte Skandale, verdeckte Zahlungen und Geheimoperationen aus Politik, Wirtschaft "
                      "und Nachrichtendiensten."},
    {"id": "geheimnis_der_steine", "name": "Das Geheimnis der Steine",
     "brief": "Tarihi eserler ve yapılar: çözülmüş ve hâlâ tartışmalı sırlar.",
     "playlist": "Das Geheimnis der Steine – Rätsel der Geschichte",
     "playlist_desc": "Monumente, Gräber und Artefakte: gelöste und bis heute umstrittene Rätsel der Geschichte."},
    {"id": "intrigen_und_zusammenbrueche", "name": "Intrigen & Zusammenbrüche",
     "brief": "Belgelenmiş finansal çöküşler ve entrikalar (1929, Doğu Hindistan Şirketi vb.).",
     "playlist": "Intrigen & Zusammenbrüche – Betrug, Affären, Crashs",
     "playlist_desc": "Betrugsfälle, Finanzkrisen und Intrigen, die Märkte, Höfe und Staaten erschütterten."},
)

# Konu havuzundan otomatik elenir: komplo efsaneleri / nefret söylemiyle bağlantılı anlatılar.
TOPIC_BLOCKLIST = (
    "rothschild", "weisen von zion", "protocols of the elders", "illuminati", "new world order",
    "neue weltordnung", "great reset", "chemtrail", "reptilian", "reptiloid", "flat earth",
    "flache erde", "qanon", "holocaust-leugn", "holocaust denial", "great replacement",
)

# Süre (14.12.2026): video ortası reklam yalnızca 8 dakika ve üzeri videolarda açılabiliyor. Son 5 videonun üçü
# 8:30'un altındaydı (6:22, 7:34, 8:04). Bitmiş video kapanış dahil en az MIN_TOTAL_S, hedef TARGET_TOTAL_S.
MIN_TOTAL_S = _env_int("MIN_TOTAL_S", 510)              # 8:30
TARGET_TOTAL_S = _env_int("TARGET_TOTAL_S", 600)        # 10:00
TARGET_MINUTES = (8, 10)                                 # araştırmacının konu önerisindeki süre aralığı
OUTRO_LEN_S = 20.0                                       # kapanış animasyonu (src/outro.py)
WORDS_PER_MINUTE = 135                                   # konuşma hızı (cümle süresi tahmini; duraklamalar ayrı)
# Bitmiş ana videoda dakikada kelime, duraklamalar dahil. Ölçülen (Aralık 2026): 113,6 / 114,1 / 117,2 / 123,0 /
# 125,4. Her yüklemede history'ye yazılır; son 5 videonun ortancası kullanılır (history.video_wpm).
VIDEO_WPM = 117.0
# Bitmiş senaryonun kelimesi / yazara verilen bütçe. Yazar bütçenin altında yazar, olgu denetimi ve tekrar temizliği
# biraz daha kısaltır. Ölçülen: 0,69 / 0,71 / 0,79 / 0,79 / 0,85 (history.writer_yield ile güncellenir).
WRITER_YIELD = 0.79
LENGTH_MARGIN = 1.06        # olgu denetiminden önceki uzunluk denetimi: sonradan silinecek cümleler için pay
# Bütçe olgu sayısıyla orantılı: az olguyla uzun metin dolgu demek. Ölçülen (9 belgesel, 06.-20.12.2026): olgu başına
# 57-62 kelimede eleştirmen puanı 4, 4; 35-46 kelimede 4, 5, 5, 6, 6, 6, 6.
WORDS_PER_FACT = 40


def length_words(wpm: float = VIDEO_WPM, writer_yield: float = WRITER_YIELD) -> tuple[int, int, int]:
    """(bitmiş senaryoda en az kelime, yazar bütçesi alt sınırı, yazar bütçesi üst sınırı)."""
    outro = OUTRO_LEN_S if _env_bool("OUTRO_ENABLED", True) else 0.0
    floor = (MIN_TOTAL_S - outro) / 60 * wpm
    goal = (TARGET_TOTAL_S - outro) / 60 * wpm
    return round(floor), round(floor / writer_yield), round(goal / writer_yield)

# 5 perdelik yapı: hedef kelime payı yaklaşık oransaldır.
ACTS = (
    {"id": 1, "name": "Der Haken",          "goal": "En esrarengiz anın ortasından başla; ilk 30 sn'de soru kur.", "share": 0.12},
    {"id": 2, "name": "Die bekannte Version", "goal": "Resmi/yaygın anlatı; izleyicinin bildiğini sandığı hikâye.", "share": 0.20},
    {"id": 3, "name": "Der Bruch",          "goal": "Belgelenmiş çelişki ve kırılma; kaynaklı detay.",           "share": 0.28},
    {"id": 4, "name": "Das tiefere Geheimnis", "goal": "Arkadaki motivasyon ve aktörler; belgelenmiş vs. iddia ayrımı.", "share": 0.25},
    {"id": 5, "name": "Das ungelöste Erbe", "goal": "Önce çözülmemiş sorular ve bugüne yansıma; en sonda filmin en çarpıcı belgeli olgusu.",     "share": 0.15},
)

# Anlatım yapıları (beş bölüm sabit; yapı bölümlerin nasıl anlatılacağını belirler). Araştırmacı her aday için
# içeriğe uyan yapıyı önerir (bu kısa açıklamalarla); yazarın gördüğü ayrıntılı talimat agents_editorial
# STRUCTURE_VARIANTS'ta. "legende" burada yok: efsane alanından seçilir (efsane olgularda geçiyorsa).
STRUCTURES = {
    "ermittlung": "investigation: a trail of documents and evidence; each act answers one question and opens a "
                  "bigger one (cases, cover-ups, frauds, unexplained events)",
    "zeitsprung": "two timelines: the historical moment and its later rediscovery (a find, an archive opening, a "
                  "re-examination decades later)",
    "gegenspieler": "rival viewpoints: two documented opponents (people, institutions, nations) whose conflict "
                    "drives the story",
    "rueckwaerts": "reverse reveal: open with the well-known consequence, then step back through the causes",
    "countdown": "countdown: the record dates the days or hours before one decisive moment (a launch, a deadline, "
                 "an attack, a collapse); only if the facts contain such time markers",
    "objekt": "the object: one artifact, document or find carries the film (what it is, who made it, what happened "
              "to it, what it proves and what it cannot prove)",
}
GENERAL_STRUCTURES = ("ermittlung", "zeitsprung", "gegenspieler", "rueckwaerts")   # araştırmacı önermezse (karma)
STRUCTURE_REPEAT_WINDOW = 2       # aynı yapı son bu kadar videoda kullanıldıysa yeniden seçilmez

# Hikâye anlatımı kuralı: anlatıcı belgelenmiş olanı, iddia edileni ve spekülasyonu açıkça ayırır.
EVIDENCE_LABELS = ("belegt", "behauptet", "spekulativ")
MIN_SOURCES_PER_VIDEO = 3                                # yazıdan önce toplanması gereken kaynak sayısı


# --------------------------------------------------------------------------- #
# Kesit (shot) planı — sese göre dinamik hesaplanır
# --------------------------------------------------------------------------- #
SHOT_TARGET_S = 5.0                                      # ortalama kesit süresi
SHOT_MIN_S, SHOT_MAX_S = 3.5, 7.5
# Hedef görsel kaynak karışımı (toplam kesit içindeki pay)
# Arşiv önce (05.12.2026): kanal kimliği gerçek kayıt; stok video yalnızca yüzsüz atmosfer. #62'de eski karışımla
# (stok %45) kesitlerin yalnızca %7'si gerçek arşivdi, %73'ü stok. "archive_photo" = fotoğraf, belge, harita ve
# kamu malı arşiv filmi (Wikimedia Commons, Internet Archive).
# 06.12.2026: müze/kütüphane arşivleri eklendi, yapay zekâ yalnızca son çare.
SOURCE_MIX = {"archive_photo": 0.65, "stock_video": 0.30, "ai_image": 0.05}
CROSSFADE_S = 0.5                                        # yalnızca "yumuşak" geçişlerde; varsayılan sert kesme
FINALE_MAX_WORDS = 15                                    # filmin son cümlesi (final) en çok bu kadar kelime
APHORISM = _env_bool("APHORISM", True)                   # ağır konularda finalden sonra anlatıcının tek düşüncesi
APHORISM_MAX_WORDS = 12
APHORISM_PACE = 3                                        # son bu kadar videoda aforizma varsa yalnızca çok güçlüsü (sınır değil)
NAME_WITHIN_S = 30                                       # başlıktaki ana adın ne olduğu en geç bu saniyede söylenir
CONFLICT_WITHIN_S = 10                                   # çatışma (haksızlık, tehlike) en geç bu saniyede başlar, imzadan önce
FIRST_MINUTE_S = 60                                      # bu süre olayın içinde kalır: tekrar, teknik bilgi ve ön tarih yok
OPENING_TEXT_S = 120                                     # yüklenen videonun bu kadar saniyesinin metni hafızada saklanır
SENTENCE_GAP_S = 0.35                                    # cümleler arası sessizlik
TWIST_GAP_S = 0.90                                       # kırılma cümlelerinden önceki sessizlik


# --------------------------------------------------------------------------- #
# Görsel üretim zinciri (soldan sağa denenir)
# --------------------------------------------------------------------------- #
IMAGE_PROVIDERS = _env_list("IMAGE_PROVIDERS", ["cloudflare", "pollinations", "gemini"])
STOCK_ENABLED = _env_bool("STOCK_ENABLED", True)

CF_FLUX_MODEL = _env("CF_FLUX_MODEL", "@cf/black-forest-labs/flux-1-schnell")
CF_FLUX_STEPS = _env_int("CF_FLUX_STEPS", 6)             # schnell için 1-8
AI_IMAGE_W, AI_IMAGE_H = 1344, 768                       # üretim boyutu; render'da 1080p'ye ölçeklenir

# Pollinations: önce yeni API (gen.pollinations.ai, sk_ anahtar ister), sorun olursa eski "Classic" API.
POLLINATIONS_BASE_URL = _env("POLLINATIONS_BASE_URL", "https://gen.pollinations.ai/image")
POLLINATIONS_MODELS = _env_list("POLLINATIONS_MODELS", ["flux"])
POLLINATIONS_CLASSIC_URL = _env("POLLINATIONS_CLASSIC_URL", "https://image.pollinations.ai/prompt")
POLLINATIONS_CLASSIC_MODELS = _env_list("POLLINATIONS_CLASSIC_MODELS", ["flux", "turbo"])


def pollinations_routes() -> list[tuple[str, str, bool]]:
    """(adres, model, klasik_mi) sırası. Yeni API anahtarsız çalışmadığı için anahtar yoksa yalnızca Classic API."""
    new = [(POLLINATIONS_BASE_URL, m, False) for m in POLLINATIONS_MODELS] if POLLINATIONS_API_KEY else []
    return new + [(POLLINATIONS_CLASSIC_URL, m, True) for m in POLLINATIONS_CLASSIC_MODELS]

GEMINI_IMAGE_MODEL = _env("GEMINI_IMAGE_MODEL", "gemini-3.1-flash-image")

MIN_IMAGE_BYTES = 5000                                   # altı = bozuk görsel
# Tek bir sanatsal dil: tüm AI görseller aynı "art direction" ekini alır.
# Kapak arka planı: sahnelerden farklı olarak sis/karanlık değil, telefonda tanınacak net ve parlak bir nesne
THUMB_ART_DIRECTION = (
    "cinematic photograph, dramatic rim lighting, crisp sharp detail, high contrast, rich warm highlights, "
    "dark background, shallow depth of field, no text, no watermark, no logos"
)
# Yapay zekâ kesitleri bilerek FOTOĞRAF GİBİ DEĞİL, çizim gibi görünür: izleyici uydurma bir sahneyi gerçek arşiv
# fotoğrafı sanmasın (kanalın "Legende vs. Akte" dürüstlüğü; ekranda ayrıca KI-ILLUSTRATION etiketi basılır).
ART_DIRECTION = os.environ.get("ART_DIRECTION") or (
    "documentary illustration, ink drawing with muted watercolor wash, visible paper grain and brush strokes, "
    "limited palette of sepia, charcoal grey and faded red, dramatic chiaroscuro light, painterly, "
    "clearly not a photograph, no text, no watermark, no logos"
)

# Wikimedia Commons: atıf gerektirmeyen lisanslar her zaman kullanılır.
WIKIMEDIA_ALLOWED_LICENSES = ("public domain", "pd", "cc0")
# CC BY (yalnızca atıf ister; SA/NC/ND değil) görseller de alınır (Wikimedia, Europeana): yazar, lisans ve bağlantı
# video açıklamasına "Bildnachweise" olarak yazılır. Commons'taki modern fotoğrafların çoğu CC BY / CC BY-SA;
# yalnızca kamu malıyla #64-#67'de arşiv kesitlerinin %5-13'ü bulunabildi (06.12.2026). CC BY-SA bilerek alınmaz:
# "aynı lisansla paylaş" koşulu videonun kendisini kapsayabilir. Atıf listesi açıklamaya sığsın diye video başına sınır.
CC_BY_IMAGES = _env_bool("CC_BY_IMAGES", True)
CC_BY_MAX_PER_VIDEO = _env_int("CC_BY_MAX_PER_VIDEO", 12)
# Arşiv kaydı bulunamayan arşiv kesitinde stok fotoğraf yerine kanıt kartı: olgunun metni, Beleglage damgası ve
# kaynağı kanalın "Aktennotiz" tasarımıyla (src/graphics.py). Ardışık iki cümlede kart olmaz; toplam kesitlerin en
# çok bu kadarı kart olabilir.
EVIDENCE_CARDS = _env_bool("EVIDENCE_CARDS", True)
EVIDENCE_CARD_MAX_SHARE = float(_env("EVIDENCE_CARD_MAX_SHARE", "0.3"))
# Görsel denetimi (src/image_check.py): arşiv ve stok görüntüsü videoya girmeden önce cümleyle karşılaştırılır.
# Puan 0-1; STRICT ve üstü hemen kullanılır, LOOSE'un altı hiç kullanılmaz.
IMAGE_CHECK = _env_bool("IMAGE_CHECK", True)
IMAGE_CHECK_MODEL = _env("IMAGE_CHECK_MODEL", "gemini-decision-2")
IMAGE_FIT_STRICT = float(_env("IMAGE_FIT_STRICT", "0.5"))
IMAGE_FIT_LOOSE = float(_env("IMAGE_FIT_LOOSE", "0.3"))
IMAGE_CHECK_TRIES = _env_int("IMAGE_CHECK_TRIES", 4)      # kesit başına bakılan aday sınırı (arşiv ve stok ayrı)
IMAGE_REUSE_MAX_SHARE = 0.15                               # boş kalan kesitte önce komşu görüntü
# Videodaki yapay zekâ görsellerinin sınırı (23.12.2026: Gundremmingen belgeselinde 98 kesitin 37'si yapay zekâydı,
# önceki videolarda %0-3). Sınırdan sonra boş kesitlerde videodaki gerçek görüntüler sürer (toplam tekrar payı en çok
# IMAGE_REUSE_LIMIT; kalite kapısının sınırı PUBLIC_MAX_WEAK_VISUALS), sonra o kesit için bakılan en iyi stok görüntü
# (en az IMAGE_FIT_FILL puan) girer. O da yoksa belgesel gizli kalmasın diye yine yapay zekâ; logda uyarı çıkar.
AI_IMAGE_MAX_SHARE = float(_env("AI_IMAGE_MAX_SHARE", "0.10"))
IMAGE_REUSE_LIMIT = 0.23
IMAGE_FIT_FILL = 0.22
# Tekrar kullanılan görüntü de yeni cümlesiyle karşılaştırılır (27.12.2026); kesit başına en çok bu kadar aday sorulur.
IMAGE_REUSE_TRIES = _env_int("IMAGE_REUSE_TRIES", 8)
# Konunun Wikimedia Commons'taki bütün serbest fotoğrafları, kesitler aranmadan önce tek seferde toplanır
TOPIC_POOL_MAX = _env_int("TOPIC_POOL_MAX", 60)
# Olayın kendi filmi yoksa aynı konunun gerçek dönem filmi, VERGLEICHSFILM kartıyla (src/context_film.py). Videoda en çok
# bu kadar kesit, bölüm başına en çok CONTEXT_FILM_PER_ACT; açılışta, kişi kesitlerinde ve Short cümlelerinde kullanılmaz.
CONTEXT_FILM = _env_bool("CONTEXT_FILM", True)
CONTEXT_FILM_CLIPS_MAX = _env_int("CONTEXT_FILM_CLIPS_MAX", 10)
CONTEXT_FILM_PER_ACT = 3
# Birincil kaynaklar (src/primary_sources.py): Wikipedia'nın yanında belgelerin kendisi. Bonus: bulunamazsa konu
# yalnızca Wikipedia ile üretilir. Gazete sayfası yalnızca görüntü (Fraktur OCR'ından alıntı yok).
PRIMARY_SOURCES = _env_bool("PRIMARY_SOURCES", True)
WIKISOURCE_ENABLED = _env_bool("WIKISOURCE_ENABLED", True)
WIKISOURCE_MAX = _env_int("WIKISOURCE_MAX", 2)
ARCHIVE_TEXTS_ENABLED = _env_bool("ARCHIVE_TEXTS_ENABLED", True)
ARCHIVE_TEXTS_MAX = _env_int("ARCHIVE_TEXTS_MAX", 1)
NEWSPAPER_ENABLED = _env_bool("NEWSPAPER_ENABLED", True)
NEWSPAPER_MAX = _env_int("NEWSPAPER_MAX", 1)
# OCR okunabilirlik süzgeci: sözcük gibi görünen belirteçlerin ve sık işlev sözcüklerinin (der/die/the/of) en az payı
PRIMARY_MIN_WORDLIKE = 0.75
PRIMARY_MIN_STOPWORDS = 0.15
PRIMARY_MAX_ANOMALY = 0.07        # bozuk görünen sözcüklerin en çok payı (OCR: garip simge, ortada büyük harf ...)
# Videoda belgenin kendisi: belge olgusu kullanan cümlenin ilk kesiti alıntı kartı ya da gazete sayfası olur
DOC_SHOTS_MAX = _env_int("DOC_SHOTS_MAX", 3)
WIKI_PAGEVIEW_PROJECTS = ("de.wikipedia", "en.wikipedia")


# --------------------------------------------------------------------------- #
# Video / Shorts
# --------------------------------------------------------------------------- #
VIDEO_W, VIDEO_H, FPS = 1920, 1080, 30
KB_SUPERSAMPLE_W, KB_SUPERSAMPLE_H = 3840, 2160          # titremesiz zoompan için
SHORTS_W, SHORTS_H = 1080, 1920
SHORTS_MAX_SECONDS = 58
# Short = belgeselin dikey fragmanı (seçilen cümlelerin ses+görüntüsü). Belgeselle aynı çalıştırmada yüklenir,
# SHORTS_DELAY_DAYS gün sonra PUBLISH_LOCAL_TIME'da (PUBLISH_TZ) kendiliğinden yayına girer.
SHORTS_ENABLED = _env_bool("SHORTS_ENABLED", True)
# Yüklemeden sonra kanal adına tartışma sorusu yorumu (sabitleme elle: API izin vermiyor)
POST_DISCUSSION_COMMENT = _env_bool("POST_DISCUSSION_COMMENT", True)
# Açıklamada kanalın ilgili 1-2 belgeseli ve serinin oynatma listesi (src/packaging.py; 20.12.2026)
RELATED_VIDEOS = _env_bool("RELATED_VIDEOS", True)
# Kanalın grafik bölümleri ("Akte" şablonu: zaman çizelgesi, kilit sayı, akte notu, karşılaştırma)
GRAPHICS_ENABLED = _env_bool("GRAPHICS_ENABLED", True)
# Ekran imzaları (src/overlays.py): Beleglage damgası, BEWEISSTÜCK kartı, KI-ILLUSTRATION/SYMBOLBILD etiketi,
# zaman şeridi ve açılış kartı "AKTE 062 · YER · YIL". Kapatmak için OVERLAYS_ENABLED=0.
OVERLAYS_ENABLED = _env_bool("OVERLAYS_ENABLED", True)
# Belgeselin ilk kesiti kapak görselidir (kapağın arka plan resmi): tıklayan izleyici ilk saniyede vaat edilen
# görüntüyü görür. Kapatmak için THUMB_FIRST_SHOT=0.
THUMB_FIRST_SHOT = _env_bool("THUMB_FIRST_SHOT", True)
# Short'un son saniyelerinde seslendirmesiz ekran yazısı: belgeselin kendisine yönlendirir ("İlgili video" bağlantısı
# Studio'da elle eklenir; API ile ayarlanamaz). Kapatmak için SHORT_END_TEXT=0.
SHORT_END_TEXT = _env_bool("SHORT_END_TEXT", True)
# Short paketi (21.12.2026; Studio: Short'ların otomatik kapağında çoğu zaman ilgisiz stok karesi vardı):
# SHORT_COVER_OPEN: Short, belgeselin kapak görseliyle (yalnızca gerçek arşiv kaydıysa) ve kanca sorusuyla açılır.
# SHORT_ARCHIVE_SWAP: Short'a giren cümlelerdeki stok/KI/boş kesitler yerine aynı bölümün arşiv görseli (uzun video
#   değişmez). SHORT_THUMB: Short'a dikey kapak (kapak görseli + kapak yazısı) yüklenmeye çalışılır; YouTube kabul
#   etmezse yalnızca uyarı yazılır.
SHORT_COVER_OPEN = _env_bool("SHORT_COVER_OPEN", True)
SHORT_ARCHIVE_SWAP = _env_bool("SHORT_ARCHIVE_SWAP", True)
SHORT_THUMB = _env_bool("SHORT_THUMB", True)
# Yapay zekâ kapağı (21.12.2026, kanal sahibinin kararı; sıra 24.12.2026'da değişti: COVER_OWN_FIRST; src/ai_cover.py).
# Yalnızca uzun belgeselin ve Short'un KAPAK dosyaları: 2 = kapak seçicinin gerçek arşiv görseline dayalı yapay
# zekâ (yüz/nesne referanstan), 3 = tamamen yapay zekâ (planın kapak istemi, gerçek kişinin yüzü yok). Videonun içi
# değişmez (açılış kesiti dahil gerçek arşiv; stok ve yapay zekâ kuralı aynen). Denetimden geçmezse eski kapak kalır.
COVER_AI = _env_bool("COVER_AI", True)
# Bu yönelimlerde (h = uzun video, v = Short) kapak önce olayın kendi yeri ya da nesnesi (yöntem 3); gerçek görsel
# yalnızca konunun kendisini gösteriyor ve ilgi çekiciyse yapay zekâyla yeniden çizilir (yöntem 2). 24.12.2026.
COVER_OWN_FIRST = _env_list("COVER_OWN_FIRST", ["h", "v"])
# Kişi hikâyesinde (27.12.2026, kanal sahibinin Iva Toguri kapağı): merkezdeki kişi yaşamıyorsa ve gerçek fotoğrafı varsa
# kapakta önce o kişi ile olayın nesnesi birlikte çizilir (yüz fotoğraftan). 0 = yalnızca fotoğraf ilgi çekiciyse.
COVER_PERSON_FIRST = _env_bool("COVER_PERSON_FIRST", True)
# Yapay zekâ kapağının canlı işlemesi (24.12.2026, src/thumbnail.py): parlak konu ve canlı renk, sarı ton ve sert
# keskinleştirme olmadan. 0 = arşiv görselleriyle aynı işleme.
COVER_VIVID = _env_bool("COVER_VIVID", True)
COVER_MIN_COLOR = _env_int("COVER_MIN_COLOR", 12)        # çizimin renk canlılığı bundan azsa sönük sayılır (0: kapalı)
COVER_AI_MODELS = _env_list("COVER_AI_MODELS", ["@cf/black-forest-labs/flux-2-dev",
                                                "@cf/black-forest-labs/flux-2-klein-9b"])
COVER_AI_STEPS = _env_int("COVER_AI_STEPS", 20)          # FLUX.2 dev adım sayısı (21.12 denemesinde 20 adım ~9 sn)
GRAPHICS_MAX = _env_int("GRAPHICS_MAX", 3)               # video başına en fazla grafik (perde başına en fazla 1)
SHORTS_DELAY_DAYS = _env_int("SHORTS_DELAY_DAYS", 1)
# Short kendi kısa hikâyesini anlatır (aynı anlatıcı, belgeselin görüntüleri); 0: belgeselden seçilmiş hazır cümleler
SHORT_STORY = _env_bool("SHORT_STORY", True)
SHORTS_TARGET_S = (28, 50)                               # anlatım süresi; + ~2.6 sn kapanış kartı

MUSIC_VOLUME = 0.125                                     # ~ -18 dB
DUCK_VOLUME = 0.06                                       # konuşma sırasında müzik
TARGET_LUFS = -14
# Müzik konunun havasına göre (27.12.2026: ihanet davasının altında "Çiçeklerin Valsi" çalmıştı). Dosya adında geçen parça ->
# uyduğu havalar. Listede olmayan dosya (ör. kanal sahibinin yeni ekledikleri) her havaya uygun sayılır; boş liste: yalnızca
# başka parça yetmezse. assets/music/<hava>/ klasöründeki dosyalar listeye yazılmaz: havaları klasörleridir.
MUSIC_FOLDERS = ("tension", "grave", "quiet", "bright")
MUSIC_MOODS: dict[str, tuple[str, ...]] = {
    "pathetique": ("tension", "grave"),
    "hall-of-the-mountain-king": ("tension",),
    "rhapsodie": ("tension", "bright"),
    "bwv.1007": ("tension", "grave", "quiet"),
    "gymnopedie": ("grave", "quiet"),
    "jesus bleibet": ("grave", "quiet"),
    "goldberg": ("grave", "quiet", "bright"),
    "nocturne": ("grave", "quiet", "bright"),
    "moonlight": ("quiet", "bright"),
    "morning mood": ("bright",),
    "waltz of the flowers": ("bright",),
    "1812": (),                                          # top atışları anlatımla çatışıyor (assets/music/classical/README.md)
}
MUSIC_OLD_MOODS = {"cinematic_tension": "tension", "serious_news": "grave", "ambient_tech": "quiet"}   # eski senaryolar
# Dönüm noktasında müzik susar, cümle sessizlikte söylenir, ardından başka bir parça başlar; son cümle de müziksizdir.
MUSIC_TURN = _env_bool("MUSIC_TURN", True)
# Güvenli sentez filtresi (karmaşık chorus filtresi exit 234 üretiyordu)
MUSIC_SYNTH_FILTER = "lowpass=f=800,tremolo=f=0.25:d=0.5,volume=0.20"

CAMERA_EFFECTS = ("zoom_in", "zoom_out", "pan_left_to_right", "pan_right_to_left")


# --------------------------------------------------------------------------- #
# Ses (edge-tts)
# --------------------------------------------------------------------------- #
TTS_RETRIES = _env_int("TTS_RETRIES", 4)
TTS_SCENE_PAUSE_S = 1.5
# NoAudioReceived'ı önlemek için SSML rate/pitch KULLANMA — doğal hız.
# Duraklamalar metinde değil, cümle başına TTS + FFmpeg sessizlik ile yapılır.


# --------------------------------------------------------------------------- #
# Diller / trend sinyalleri
# --------------------------------------------------------------------------- #
@dataclass(frozen=True)
class LangConfig:
    code: str
    name: str
    hl: str
    gl: str
    ceid: str
    voices: tuple[str, ...]
    yt_language: str
    news_queries: tuple[str, ...]
    trends_rss: str = ""


LANGS: dict[str, LangConfig] = {
    "de": LangConfig(
        code="de", name="Deutsch", hl="de", gl="DE", ceid="DE:de",
        voices=("de-DE-KillianNeural", "de-DE-ConradNeural", "de-DE-FlorianMultilingualNeural"),
        yt_language="de",
        news_queries=(
            "Akten freigegeben when:7d",
            "Archiv entdeckt Dokumente when:7d",
            "Nachlass Forscher entschlüsseln when:7d",
            "Geheimdienst Dokumente veröffentlicht when:7d",
            "Archäologen Fund Entdeckung when:7d",
        ),
        trends_rss="https://trends.google.com/trending/rss?geo=DE",
    ),
    "en": LangConfig(
        code="en", name="English", hl="en", gl="US", ceid="US:en",
        voices=("en-US-AndrewNeural", "en-GB-RyanNeural"),
        yt_language="en",
        news_queries=(
            "declassified files when:7d",
            "archive discovered documents when:7d",
            "researchers decipher manuscript when:7d",
            "archaeologists discovery when:7d",
        ),
        trends_rss="https://trends.google.com/trending/rss?geo=US",
    ),
    "tr": LangConfig(
        code="tr", name="Türkçe", hl="tr", gl="TR", ceid="TR:tr",
        voices=("tr-TR-AhmetNeural",),
        yt_language="tr",
        news_queries=("gizli belgeler açıklandı when:7d", "arkeologlar keşif when:7d"),
        trends_rss="https://trends.google.com/trending/rss?geo=TR",
    ),
}
DEFAULT_LANG = "de"


def get_lang(code: str | None) -> LangConfig:
    return LANGS.get((code or DEFAULT_LANG).lower(), LANGS[DEFAULT_LANG])


def google_news_url(query: str, lang: LangConfig) -> str:
    return (
        f"https://news.google.com/rss/search?q={quote_plus(query)}"
        f"&hl={lang.hl}&gl={lang.gl}&ceid={lang.ceid}"
    )


# Konu hafızası (tekrar önleyici) — evergreen içerikte pencere uzun tutulur
HISTORY_DAYS = 365
TOPIC_SIMILARITY_THRESHOLD = 0.55                        # token Jaccard eşiği


# --------------------------------------------------------------------------- #
# Thumbnail (Pillow ile kompozit — metni Flux'a bırakma, kendimiz çiziyoruz)
# --------------------------------------------------------------------------- #
THUMB_W, THUMB_H = 1280, 720
THUMB_MAX_BYTES = 2_000_000                              # YouTube sınırı 2 MB
THUMB_VARIANTS = _env_int("THUMB_VARIANTS", 3)
# Kapak arka planı seçimi (src/thumb_pick.py): arşiv adayları telefon boyutunda kodla puanlanır, en iyi
# THUMB_JUDGE_CANDIDATES aday kapak düzeniyle Gemini Flash'a (görsel girdi) başlıkla gösterilir; model seçer,
# gerekçe loga yazılır. THUMB_JUDGE=0: yalnızca kod puanı.
THUMB_JUDGE = _env_bool("THUMB_JUDGE", True)
THUMB_JUDGE_CANDIDATES = _env_int("THUMB_JUDGE_CANDIDATES", 4)
# Merkezdeki kişinin dikey arşiv portresi de kapak adayı olur (yüz sağda, yazı solda) ve kapak yazısının altına
# açılış kartının yılı yazılır (src/packaging.py, 20.12.2026). THUMB_PORTRAIT=0: eski düzen.
THUMB_PORTRAIT = _env_bool("THUMB_PORTRAIT", True)
THUMB_PORTRAIT_MIN_H = _env_int("THUMB_PORTRAIT_MIN_H", 900)     # dikey portre en az bu yükseklikte (keskin yüz)
THUMB_FONT_CANDIDATES = (
    FONTS_DIR / "Anton-Regular.ttf",
    FONTS_DIR / "BebasNeue-Regular.ttf",
    Path("/usr/share/fonts/truetype/dejavu/DejaVuSansCondensed-Bold.ttf"),
    Path("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"),
    Path("C:/Windows/Fonts/impact.ttf"),
)
# Short kapağındaki cümle (dar, kalın yazı tipi; SIL OFL, assets/fonts/short/OFL.txt). Uzun kapağın yazı tipi değişmez.
SHORT_COVER_FONT = FONTS_DIR / "short" / "Anton-Regular.ttf"
CHANNEL_NAME = "Vor der Realität"
CHANNEL_HANDLE = "@VorDerRealitaet"
CHANNEL_COUNTRY = "DE"
CHANNEL_KEYWORDS = ('Dokumentation Doku Geschichte "Deutsche Geschichte" Zeitgeschichte Skandal Affäre Geheimakten '
                    'Geheimdienst Spionage "ungelöste Rätsel" Mysterien Wirtschaftsgeschichte Betrug Archiv '
                    '"Vor der Realität"')
# Hitapsız (05.12.2026): kanal izleyiciye ne "du" ne "Sie" der; arşivci sesi. channel_setup.py çalıştırılınca uygulanır.
CHANNEL_DESCRIPTION = (
    "Vor der Realität öffnet die Akten, die lieber verschlossen geblieben wären.\n\n"
    "Wahre Geschichten über politische Skandale, Geheimoperationen, verschwundene Vermögen und ungelöste Rätsel "
    "– von der Antike bis in die jüngere Vergangenheit. Jede Folge stützt sich auf belegte Quellen: Was gesichert "
    "ist, heißt gesichert. Was offen ist, bleibt offen. Spekulation wird als Spekulation gekennzeichnet.\n\n"
    "Neue Akten jeden Mittwoch und Sonntag.\n\n"
    "Transparenz: Recherche, Sprecherstimme und ein Teil der Bilder entstehen mit KI-gestützten Werkzeugen. "
    "KI-Bilder tragen im Video den Hinweis „KI-Illustration“. Die Quellen jeder Folge stehen in der Videobeschreibung."
)
CHANNEL_WATERMARK = CHANNEL_NAME.upper()
CHANNEL_LABEL = "AKTENARCHIV"          # kanalın üst etiketi (outro); kanal kimliği: docs/KANAL_BIBEL.md
# Kapanış animasyonu (YouTube bitiş ekranı, 20 sn): her uzun belgeselin sonuna eklenir, Short'a eklenmez
# (src/outro.py). Son video = ana video + 20 sn tutmazsa video yüklenmez. Kapatmak için OUTRO_ENABLED=0.
OUTRO_ENABLED = _env_bool("OUTRO_ENABLED", True)
# Kapanışta anlatıcının tek cümlesi (27.12.2026): sonraki videoya sesli köprü. Hitap ve çağrı yok; Akte numarasına göre
# sırayla. Ses üretilemezse kapanış eskisi gibi konuşmasız kalır.
OUTRO_VOICE = _env_bool("OUTRO_VOICE", True)
OUTRO_LINES = {"de": ("Die nächste Akte liegt schon bereit.",
                      "Im Archiv wartet schon die nächste Akte.",
                      "Diese Akte ist geschlossen. Die nächste liegt schon auf dem Tisch.",
                      "Eine Akte schließt sich. Die nächste liegt schon bereit.")}


# --------------------------------------------------------------------------- #
# YouTube
# --------------------------------------------------------------------------- #
UPLOAD_ENABLED = _env_bool("UPLOAD_ENABLED", True)
# DİKKAT: API denetiminden (audit) geçmemiş projelerde YouTube her videoyu private'a kilitler.
UPLOAD_PRIVACY = _env("UPLOAD_PRIVACY", "public").lower()   # varsayılan: doğrudan yayında
# Kalite kapısı (varsayılan AÇIK, 05.12.2026): public istenen video aşağıdaki eşiklerden birini geçemezse PRIVATE
# yüklenir ve Short'u yayın tarihi almadan private kalır; elle inceleyip yayına alınır. Nedenler: eleştirmen puanı,
# çalışmayan olgu denetimi, Stilbuch hatası (izleyiciye "du" hitabı, uydurma "freigegebene Akten" çerçevesi,
# olgusuz kesin hüküm), yapay zekâ görseli payı, tekrar/boş kesit payı. Kapatmak için QUALITY_GATE=false.
QUALITY_GATE = _env_bool("QUALITY_GATE", True)
PUBLIC_MIN_SCORE = int(_env("PUBLIC_MIN_SCORE", "4"))            # eleştirmen genel puanı (0-10); zayıf 5 bekletmede
PUBLIC_MAX_AI_SHARE = float(_env("PUBLIC_MAX_AI_SHARE", "0.40"))  # hedef %20; iki katı = sağlayıcılar çökmüş
# Kalite bekletmesi: zamanlanmış çalışmada senaryo zayıfsa (eleştirmen puanı HOLD_MIN_SCORE altında ya da bir kısmını
# son çare model yazdıysa) yeni konuya geçilmez, AYNI senaryonun zayıf cümleleri düzeltilir (src/held.py). Senaryo Salı
# ve Cumartesi önceden yazılır (run_bot.yml, --script-only); üretim günü taze kotayla en çok HELD_MAX_REPAIRS onarım
# yapılır, her saatte bir. Günün son saatinde (LAST_SLOT_UTC_HOUR, run_bot.yml'deki son cron saati) ya da onarım hakkı
# bitince senaryo olduğu gibi yayınlanır: o gün videosuz geçmez.
HOLD_ENABLED = _env_bool("HOLD_ENABLED", True)
HOLD_MIN_SCORE = _env_int("HOLD_MIN_SCORE", 5)   # eleştirmen sert: "ortalama 5"; geçmiş puanlar 4-6
# "… ist nicht überliefert", "… bleibt offen": olgusu olmayan "bilinmiyor" cümlesi. Bölüm 1-4'te bundan fazlası varsa
# senaryo zayıf sayılır ve onarılır (kanal sahibinin kararı, 22.12.2026). 5. bölüm ("Was wir nicht wissen") sayılmaz.
OPEN_CLAIMS_MAX = _env_int("OPEN_CLAIMS_MAX", 3)
HELD_MAX_REPAIRS = _env_int("HELD_MAX_REPAIRS", 2)
HELD_MAX_AGE_DAYS = _env_int("HELD_MAX_AGE_DAYS", 5)      # kullanılmayan senaryo sonraki üretim gününe de kalır
DRAFT_MAX_TRIES = _env_int("DRAFT_MAX_TRIES", 6)          # yarım senaryo hiç ilerlemeden bu kadar açılırsa atılır
HELD_MAX_FAILURES = _env_int("HELD_MAX_FAILURES", 3)      # aynı senaryoyla üretim bu kadar hata verirse senaryo atılır
WEAK_WRITERS = _env_list("WEAK_WRITERS", LITE_MODELS)
LAST_SLOT_UTC_HOUR = _env_int("LAST_SLOT_UTC_HOUR", 16)
# Gece saati (00:30): üretim gününün İLK saatidir, son saat sayılmaz (UTC'ye göre önceki günün 22:30/23:30'u). Başka
# bir günün gecesinde başlayan zamanlanmış çalışma ise önceki üretim gününün gecikmiş son saatidir.
PRODUCTION_WEEKDAYS = (2, 6)                             # Çarşamba, Pazar (Pazartesi=0; run_bot.yml ve MacroDroid)
NIGHT_END_HOUR = 8                                       # yerel saat; bundan önce başlayan çalışma gece çalışmasıdır
PUBLIC_MAX_WEAK_VISUALS = float(_env("PUBLIC_MAX_WEAK_VISUALS", "0.25"))  # tekrar/boş kesit payı üst sınırı
YT_CATEGORY_ID = _env("YT_CATEGORY_ID", "27")            # 27 = Education
YT_MADE_FOR_KIDS = False
YT_CONTAINS_SYNTHETIC_MEDIA = True                       # sentetik medya beyanı (zorunlu)
PUBLISH_TZ = _env("PUBLISH_TZ", "Europe/Berlin")
PUBLISH_LOCAL_TIME = _env("PUBLISH_LOCAL_TIME", "10:00")  # Short'un yerel yayın saati (25.12.2026'ya kadar 18:00)
# Zamanlanmış üretim bu yerel saatten önce biterse belgesel gizli yüklenir ve bu saatte kendiliğinden yayına girer; sonra
# biterse hemen yayınlanır. Kalan süre LONG_PUBLISH_LEAD_MIN dakikadan azsa beklenmez.
LONG_PUBLISH_TIME = _env("LONG_PUBLISH_TIME", "10:00")
LONG_PUBLISH_LEAD_MIN = 15
VIDEOS_PER_WEEK = 2                                      # bilgi amaçlı; cron workflow'da


def now_local() -> datetime:
    return datetime.now(ZoneInfo(PUBLISH_TZ))


def shorts_publish_at() -> tuple[str, str]:
    """Short'un yayın anı: (YouTube için UTC ISO 'Z', log için yerel saat)."""
    hh, mm = (int(x) for x in PUBLISH_LOCAL_TIME.split(":"))
    local = (now_local() + timedelta(days=SHORTS_DELAY_DAYS)).replace(hour=hh, minute=mm, second=0, microsecond=0)
    return local.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"), local.strftime("%d.%m.%Y %H:%M")


def long_publish_at() -> tuple[str, str] | None:
    """Belgeselin yayın anı (UTC ISO 'Z', yerel saat); LONG_PUBLISH_TIME geçtiyse ya da çok yakınsa None (hemen)."""
    hh, mm = (int(x) for x in LONG_PUBLISH_TIME.split(":"))
    now = now_local()
    local = now.replace(hour=hh, minute=mm, second=0, microsecond=0)
    if local - now < timedelta(minutes=LONG_PUBLISH_LEAD_MIN):
        return None
    return local.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"), local.strftime("%d.%m.%Y %H:%M")


def today_local_str() -> str:
    return now_local().strftime("%Y-%m-%d")


# --------------------------------------------------------------------------- #
# Doğrulama & durum
# --------------------------------------------------------------------------- #
def provider_status() -> dict[str, bool]:
    return {
        "gemini_text": bool(GEMINI_API_KEY),
        "pexels_stock": PEXELS_ENABLED and bool(PEXELS_API_KEY) and STOCK_ENABLED,
        "cloudflare_flux": bool(CF_ACCOUNT_ID and CF_API_TOKEN),
        "pollinations": POLLINATIONS_ENABLED,
        "gemini_image": bool(GEMINI_API_KEY),
        "wikimedia": bool(WIKI_CONTACT),
        "youtube_upload": bool(YT_CLIENT_ID and YT_CLIENT_SECRET and YT_REFRESH_TOKEN),
        "telegram_notify": bool(TELEGRAM_BOT_TOKEN and TELEGRAM_CHAT_ID),
    }


def validate(upload: bool = True) -> tuple[list[str], list[str]]:
    """(hatalar, uyarılar) döndürür. Hata varsa pipeline başlamamalı."""
    errors: list[str] = []
    warnings: list[str] = []
    st = provider_status()

    if not st["gemini_text"]:
        errors.append("GEMINI_API_KEY eksik (zorunlu).")
    if upload and UPLOAD_ENABLED and not st["youtube_upload"]:
        errors.append("YT_CLIENT_ID / YT_CLIENT_SECRET / YT_REFRESH_TOKEN eksik (yükleme açık).")
    if UPLOAD_PRIVACY not in {"private", "unlisted", "public"}:
        errors.append(f"UPLOAD_PRIVACY geçersiz: {UPLOAD_PRIVACY!r}")

    if not st["cloudflare_flux"]:
        warnings.append("Cloudflare Workers AI anahtarı yok: FLUX yedeği kapalı.")
    if not st["wikimedia"]:
        warnings.append("WIKI_CONTACT yok: Wikimedia arşiv görselleri ve Wikipedia araştırması için User-Agent'ta iletişim bilgisi gerekir.")
    if UPLOAD_PRIVACY == "public":
        warnings.append(
            "UPLOAD_PRIVACY=public: YouTube API denetiminden geçmemiş projede video private'a kilitlenir."
        )
    return errors, warnings


def setup_logging(level: int = logging.INFO) -> logging.Logger:
    LOG_DIR.mkdir(parents=True, exist_ok=True)
    fmt = "%(asctime)s | %(levelname)-7s | %(name)s | %(message)s"
    handlers: list[logging.Handler] = [
        logging.StreamHandler(sys.stdout),
        logging.FileHandler(LOG_DIR / "run.log", encoding="utf-8"),
    ]
    logging.basicConfig(level=level, format=fmt, handlers=handlers, force=True)
    return logging.getLogger("makrokontext")

MAX_SENTENCE_WORDS = 25
MAX_CANDIDATES_TRIED = 4
# Zamanlanmış çalışma (--skip-if-done): son bu kadar saatte video yüklendiyse yenisi üretilmez. Aynı günün
# yedek saatleri GitHub gecikmesiyle gece yarısını geçse de çift video olmaz (Çarşamba-Pazar arası 3-4 gün).
SKIP_WINDOW_H = 30
# Kalıcı içerik: ana olaylar en az bu kadar yıl önce bitmiş olmalı (konu seçme talimatı)
STORY_MIN_AGE_YEARS = 10
# Konu puanlama (src/topic_score.py): kısa liste ölçülebilir verilerle sıralanır. Kapalıysa eski sıra
# (kanıt riski, sonra modelin merak puanı). Ağırlıklar toplamı 1 olmak zorunda değil (ağırlıklı ortalama).
TOPIC_SCORING = _env_bool("TOPIC_SCORING", True)
TOPIC_WEIGHTS = {"interest": 0.25, "persistence": 0.20, "images": 0.20, "gap": 0.15, "anniversary": 0.10,
                 "curiosity": 0.10}
TOPIC_RISK_FACTOR = {"low": 1.0, "medium": 0.9, "high": 0.75}
# YouTube rekabet ölçümü: yalnızca öbür puanlara göre en iyi bu kadar aday (arama başına 100 kota birimi)
TOPIC_GAP_ENABLED = _env_bool("TOPIC_GAP_ENABLED", True)
TOPIC_GAP_CANDIDATES = _env_int("TOPIC_GAP_CANDIDATES", 3)
# Yıldönümü sinyali: bugünden bu kadar gün sonrası (video hazırlanıp yayımlandığında yıldönümü hâlâ önde olsun)
ANNIV_WINDOW_DAYS = (14, 45)
ANNIV_PROMPT_LINES = 40
# Kod denetimi: son RECENT_FACT_YEARS yıla ait olgular tarihli olguların en az RECENT_SHARE_MAX'i ise
# ya da yakın tarihli bir olgu süren suçlama/soruşturmadan söz ediyorsa aday elenir
RECENT_FACT_YEARS = 5
RECENT_SHARE_MAX = 0.3
MIN_FACTS_PER_VIDEO = 12
# Daha azsa aynı kaynaklardan bir istekle ek olgu istenir, eldekiler kaynakla karşılaştırılıp düzeltilir (0: kapalı).
# 22.12.2026: 33 olguyla 999 kelime yazılınca 16 cümle "bilinmiyor" dolgusu oldu; hedef 30'dan 42'ye çıktı.
FACTS_WANTED = _env_int("FACTS_WANTED", 42)
# Uzun bir maddeden çıkan olguların bir kısmı aynı yerin başka hikâyeleridir. Hikâyenin kendi olguları hep kalır;
# yan olgular yalnızca toplam bu sayıya varana kadar alınır (8:30 için gereken: ~1245 kelimelik bütçe / 40).
FACTS_ENOUGH = _env_int("FACTS_ENOUGH", 31)
FACTS_OUTPUT_TOKENS = _env_int("FACTS_OUTPUT_TOKENS", 32768)   # olgu listesi yarıda kesilmesin (22.12.2026: iki kez kesildi)
PAGEVIEW_TOP_N = 100
MAX_SOURCE_CHARS = 15000                       # yan maddeler
MAIN_SOURCE_CHARS = _env_int("MAIN_SOURCE_CHARS", 60000)   # konunun ana maddesi: 15.000'de kesilince en iyi ayrıntılar kayboluyordu
MAX_REVISIONS = _env_int("MAX_REVISIONS", 1)   # eleştirmenin yazara geri gönderme turu (1: yazar yorulmaz)

WORD_COUNT_TOLERANCE = 0.4

WORD_COUNT_TOLERANCE = 0.5

MIN_WORD_RATIO = 0.5
