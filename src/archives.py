"""Müze ve kütüphane arşivleri: kanıt değeri olan gerçek görseller (fotoğraf, belge, harita, gazete, eser).

Sıra kanalın kaynak kademelerini izler (05.12.2026):
  1. kademe  Europeana (Avrupa arşivleri; Deutsche Digitale Bibliothek'in açık lisanslı kayıtları da Europeana'ya
             aktarılır), Library of Congress (fotoğraf, harita, Chronicling America gazeteleri)
  2. kademe  Smithsonian Open Access ve Metropolitan Museum (eser/nesne fotoğrafları, CC0)
Wikimedia Commons ve Internet Archive filmleri media_generator.py içinde.

Lisans kuralı her kaynakta aynı: kamu malı (Public Domain Mark), CC0, kurumun "bilinen kısıtlama yok" beyanı ya da
(CC_BY_IMAGES açıksa) yalnızca atıf isteyen CC BY. CC BY kayıtlarının yazarı ve lisansı video açıklamasına yazılır.
CC BY-SA / NC / ND ve lisansı belirsiz kayıt hiç alınmaz.

Bu modül yalnızca arar ve aday döndürür; indirme, başlık eşleştirme ve kayıt media_generator.py'de.
"""
from __future__ import annotations

import os
import re
import threading
import time
from dataclasses import dataclass, field
from typing import Callable

import html
import logging
from collections import Counter

from src import config

log = logging.getLogger("makrokontext.archives")

EUROPEANA_API_KEY = os.environ.get("EUROPEANA_API_KEY", "").strip()
SMITHSONIAN_API_KEY = os.environ.get("SMITHSONIAN_API_KEY", "").strip()
ARCHIVES_ENABLED = os.environ.get("ARCHIVES_ENABLED", "1") != "0"
MET_MAX_OBJECTS = 8                  # Met araması yalnızca kimlik döndürür; her kayıt ayrı istek
# LoC (loc.gov/apis, 06.12.2026): anahtar gerekmez ama JSON API dakikada 20 istek; aşılırsa 1 saat engel ve engel
# sırasında gelen her istek süreyi sıfırlar. Yoğunlukta 429 ya da HTML doğrulama sayfası (CAPTCHA) gelebilir.
LOC_MIN_INTERVAL_S = 3.3             # ~18 istek/dk (arama + kayıt sayfaları birlikte)
LOC_MAX_ITEMS = 3                    # sorgu başına en çok bu kadar kayıt sayfası (lisans beyanı) açılır
SOURCE_MAX_CHARS = 44                # karttaki "Quelle:" satırı

_PD = re.compile(r"publicdomain|/zero/|\bcc0\b|public domain|no known restrictions|no known copyright", re.I)
_YEAR = re.compile(r"\b(1[5-9]\d{2}|20\d{2})\b")
# CC BY (yalnızca atıf): lisans adresi ya da kısa adı. 'by-sa', 'by-nc', 'by-nd' bu kalıplara uymaz.
_CC_BY_URL = re.compile(r"creativecommons\.org/licenses/by/(\d(?:\.\d)?)(?:/([a-z]{2})\b)?", re.I)
_CC_BY_NAME = re.compile(r"cc[ -]?by[ -](\d(?:\.\d)?)(?:[ -]([a-z]{2,3}))?", re.I)

# GET isteği yapan, JSON (veya None) döndüren fonksiyon: (url, sağlayıcı adı, params) -> dict | None
GetJson = Callable[[str, str, dict], "dict | list | None"]


@dataclass
class Item:
    url: str                 # tam boy görsel
    title: str
    page: str                # kaydın sayfası
    license: str
    year: str = ""
    source: str = ""         # kartta gösterilen kurum
    provider: str = ""       # europeana | loc | smithsonian | met
    about: str = ""          # başlık eşleştirmesi için ek metin (konu, açıklama)
    extra: dict = field(default_factory=dict)
    author: str = ""         # CC BY atfı: eserin sahibi
    license_url: str = ""    # CC BY atfı: lisans adresi

    @property
    def cc_by(self) -> bool:
        return self.license.startswith("CC BY")


def cc_by(text: str) -> tuple[str, str]:
    """'CC BY 4.0', 'cc-by-3.0-de' ya da creativecommons.org/licenses/by/4.0/ -> ('CC BY 4.0', lisans adresi).
    CC BY-SA / NC / ND ya da başka bir lisans -> ('', '')."""
    t = " ".join(str(text or "").split())
    m = _CC_BY_URL.search(t) or _CC_BY_NAME.fullmatch(t)
    if not m:
        return "", ""
    ver, port = m.group(1), (m.group(2) or "").lower()
    ver = ver if "." in ver else f"{ver}.0"
    label = f"CC BY {ver}" + (f" {port.upper()}" if port else "")
    return label, f"https://creativecommons.org/licenses/by/{ver}/" + (f"{port}/" if port else "")


def plain(text: str, limit: int = 60) -> str:
    """HTML'siz, tek satır, kısaltılmış metin (Wikimedia 'Artist' alanı HTML bağlantı içerir). '<' ve '>' YouTube
    açıklamasında yasak olduğu için atılır."""
    t = " ".join(html.unescape(re.sub(r"<[^>]+>", " ", str(text or ""))).split()).replace("<", "").replace(">", "")
    return t if len(t) <= limit else t[:limit - 1].rsplit(" ", 1)[0] + "…"


def first(v) -> str:
    if isinstance(v, list):
        v = v[0] if v else ""
    if isinstance(v, dict):
        v = v.get("def") or next(iter(v.values()), "")
        return first(v)
    return str(v or "").strip()


def _obj(v) -> dict:
    """Nesne beklenen alan: nesneyse kendisi, listeyse içindeki ilk nesne, aksi halde boş."""
    if isinstance(v, dict):
        return v
    if isinstance(v, list):
        return next((x for x in v if isinstance(x, dict)), {})
    return {}


def _objs(v) -> list[dict]:
    """Nesne listesi beklenen alan: tek nesne de liste sayılır, nesne olmayan öğeler atlanır."""
    if isinstance(v, dict):
        return [v]
    if isinstance(v, list):
        return [x for x in v if isinstance(x, dict)]
    return []


def _strs(v) -> list[str]:
    """Metin listesi beklenen alan: tek metin de liste sayılır (map(str, "1941") karakterlere bölerdi)."""
    if isinstance(v, list):
        return [first(x) for x in v if first(x)]
    return [first(v)] if first(v) else []


def strip_tracking(url: str) -> str:
    """Bağlantıdan izleme parametrelerini (utm_*) atar; diğer parametreler kalır."""
    from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

    if not url or "utm_" not in url:
        return url
    parts = urlsplit(url)
    query = [(k, v) for k, v in parse_qsl(parts.query, keep_blank_values=True) if not k.lower().startswith("utm_")]
    return urlunsplit(parts._replace(query=urlencode(query)))


def strip_tracking_text(text: str) -> str:
    """Metindeki tüm bağlantılardan izleme parametrelerini atar (açıklama yazılmadan önce son güvence)."""
    return re.sub(r"https?://[^\s<>\"]+", lambda m: strip_tracking(m.group(0)), text or "")


def single_year(*texts: str) -> str:
    """Metinde tek bir yıl varsa o yıl; aralık, onyıl ('1960s') veya birden çok yıl varsa boş."""
    txt = " ".join(t for t in texts if t)
    if re.search(r"\d{4}\s*s\b|\d{4}er\b|circa|\bca\.|\bum\b", txt, re.I):
        return ""
    ys = set(_YEAR.findall(txt))
    return ys.pop() if len(ys) == 1 else ""


def short_source(name: str) -> str:
    name = " ".join((name or "").split())
    return name if len(name) <= SOURCE_MAX_CHARS else name[:SOURCE_MAX_CHARS - 1].rsplit(" ", 1)[0] + "…"


class Archives:
    """Kaynak başına en az aralıkla (LoC sıkı hız sınırı uygular) sıralı arama; sonuçlar sorgu başına önbellekte."""

    MIN_INTERVAL = {"europeana": 0.3, "loc": LOC_MIN_INTERVAL_S, "smithsonian": 0.3, "met": 0.15}

    def __init__(self, get_json: GetJson):
        self.get_json = get_json
        self._locks = {p: threading.Lock() for p in self.MIN_INTERVAL}
        self._last = {p: 0.0 for p in self.MIN_INTERVAL}
        self._cache: dict[tuple[str, str], list[Item]] = {}
        self._cache_lock = threading.Lock()
        self.dead: set[str] = set()           # anahtarı reddedilen / erişilemeyen kaynaklar (bu çalışmada)
        # Eleme dökümü: (kaynak, aşama) -> sayı. sorgu: API'ye giden arama, sonuç: dönen kayıt, lisans: lisansı
        # uymadığı için elenen. Başlık/indirme/kabul aşamaları media_generator.py'de sayılır.
        self.stats: Counter = Counter()
        self._stats_lock = threading.Lock()
        self._warned: set[str] = set()

    def count(self, provider: str, stage: str, n: int = 1) -> None:
        if n:
            with self._stats_lock:
                self.stats[(provider, stage)] += n

    def providers(self) -> list[str]:
        if not ARCHIVES_ENABLED:
            return []
        out = []
        if EUROPEANA_API_KEY:
            out.append("europeana")
        out.append("loc")
        if SMITHSONIAN_API_KEY:
            out.append("smithsonian")
        out.append("met")
        return [p for p in out if p not in self.dead]

    def _get(self, provider: str, url: str, params: dict):
        with self._locks[provider]:
            wait = self.MIN_INTERVAL[provider] - (time.monotonic() - self._last[provider])
            if wait > 0:
                time.sleep(wait)
            try:
                return self.get_json(url, provider, params)
            finally:
                self._last[provider] = time.monotonic()

    def search(self, provider: str, query: str) -> list[Item]:
        key = (provider, query.lower())
        with self._cache_lock:
            if key in self._cache:
                return self._cache[key]
        self.count(provider, "sorgu")
        try:
            items = getattr(self, f"_{provider}")(query)
        except Exception as e:                 # beklenmeyen yanıt biçimi: bu sorguda o kaynak yok sayılır
            log.warning("[%s] yanıt okunamadı (%s: %s), sorgu atlandı: %s", provider, type(e).__name__, e, query)
            items = []
        with self._cache_lock:
            self._cache[key] = items
        return items

    # ------------------------------------------------------------------ #
    def _europeana(self, query: str) -> list[Item]:
        js = self._get("europeana", "https://api.europeana.eu/record/v2/search.json",
                       {"wskey": EUROPEANA_API_KEY, "query": query, "qf": "TYPE:IMAGE", "media": "true",
                        "reusability": "open", "rows": 30, "profile": "standard"})
        out = []
        if isinstance(js, dict) and js.get("success") is False and "europeana" not in self._warned:
            # Europeana hata durumunu da JSON ile bildirir; sessiz '0 sonuç' ile karışmasın (#69: 134 sorguda 0)
            self._warned.add("europeana")
            log.warning("[europeana] arama hatası: %s", " ".join(str(js.get("error") or js)[:300].split()))
        rows = (js or {}).get("items", []) if isinstance(js, dict) else []
        self.count("europeana", "sonuç", len(rows))
        for it in rows:
            rights = " ".join(it.get("rights") or [])
            url = first(it.get("edmIsShownBy"))
            if not url.startswith("http"):
                continue
            license, license_url, author = rights, "", ""
            if not _PD.search(rights):
                label, license_url = cc_by(rights) if config.CC_BY_IMAGES else ("", "")
                if not label:                  # CC BY-SA / NC / ND ya da belirsiz
                    self.count("europeana", "lisans")
                    continue
                license = label
                author = plain(first(it.get("dcCreator")) or first(it.get("dataProvider")), 60)
            title = first(it.get("title")) or first(it.get("dcTitleLangAware"))
            # Europeana 'guid' bağlantısına istekteki API anahtarını utm_campaign olarak ekler: açıklamaya ve
            # credits.json'a anahtar girmesin diye izleme parametreleri atılır
            page = strip_tracking(it.get("guid") or f"https://www.europeana.eu/item{it.get('id', '')}")
            out.append(Item(url=url, title=title, page=page, license=license, provider="europeana",
                            year=single_year(first(it.get("year"))),
                            source=short_source(first(it.get("dataProvider")) or "Europeana"),
                            about=first(it.get("dcDescription"))[:300], author=author, license_url=license_url))
        return out

    def _loc(self, query: str) -> list[Item]:
        js = self._get("loc", "https://www.loc.gov/search/",
                       {"q": query, "fo": "json", "c": 25, "at": "results",
                        "fa": "online-format:image|access-restricted:false"})
        out = []
        rows = (js or {}).get("results", []) if isinstance(js, dict) else []
        self.count("loc", "sonuç", len(rows))
        for r in rows:
            imgs = [u for u in (r.get("image_url") or []) if isinstance(u, str)]
            if not imgs or not r.get("id"):
                continue
            title = first(r.get("title"))
            out.append(Item(url=imgs[-1].split("#")[0], title=title, page=str(r.get("url") or r.get("id")),
                            license="", provider="loc", source="Library of Congress",
                            year=single_year(first(r.get("date"))),
                            about=" ".join(map(str, (r.get("subject") or [])[:8])),
                            extra={"item": str(r.get("id"))}))
        return out

    def loc_rights_ok(self, item: Item) -> bool:
        """LoC arama sonucunda lisans yok: kayıt sayfasındaki hak beyanı 'no known restrictions' / kamu malı olmalı."""
        if item.license:
            return bool(_PD.search(item.license))
        js = self._get("loc", item.extra.get("item", item.page), {"fo": "json", "at": "item"})
        it = (js or {}).get("item", {}) if isinstance(js, dict) else {}
        rights = " ".join(str(x) for k in ("rights_advisory", "rights", "rights_information")
                          for x in (it.get(k) if isinstance(it.get(k), list) else [it.get(k) or ""]))
        item.license = rights[:200]
        return bool(_PD.search(rights))

    def _smithsonian(self, query: str) -> list[Item]:
        js = self._get("smithsonian", "https://api.si.edu/openaccess/api/v1.0/search",
                       {"q": f"{query} AND online_media_type:Images", "rows": 25, "api_key": SMITHSONIAN_API_KEY})
        rows = _objs(_obj(_obj(js).get("response")).get("rows"))
        self.count("smithsonian", "sonuç", len(rows))
        out = []
        for row in rows:
            try:
                item = self._smithsonian_item(row)
            except Exception as e:             # tek bir alışılmadık kayıt sorgunun tamamını düşürmesin
                self.count("smithsonian", "biçim")
                self._smithsonian_shape(row, e)
                continue
            if item is not None:
                out.append(item)
        return out

    def _smithsonian_item(self, row: dict) -> Item | None:
        """EDAN kaydı. Aynı alan kayıttan kayda nesne ya da nesne listesi gelebiliyor (09.12.2026, 'Roberts
        Commission' sorgusu: "'list' object has no attribute 'get'"); bu yüzden her alan _obj/_objs ile okunur."""
        c = _obj(row.get("content"))
        dnr = _obj(c.get("descriptiveNonRepeating"))
        if not any(str(u.get("access", "")).upper() == "CC0" for u in _objs(dnr.get("metadata_usage"))):
            self.count("smithsonian", "lisans")
            return None
        # online_media: {"media": [...]} ya da bunun listesi ya da doğrudan medya listesi
        raw = [m for o in _objs(dnr.get("online_media")) for m in (_objs(o.get("media")) if "media" in o else [o])]
        media = [m for m in raw if m.get("type") == "Images"
                 and str(_obj(m.get("usage")).get("access", "CC0")).upper() == "CC0"]
        if not media:
            self.count("smithsonian", "lisans")
            return None
        m = media[0]
        url = first(m.get("content"))
        for res in _objs(m.get("resources")):
            lab = first(res.get("label")).lower()
            if "jpeg" in lab and ("high" in lab or "screen" in lab) and first(res.get("url")):
                url = first(res.get("url"))
                if "high" in lab:
                    break
        if "deliveryService" in url and "max=" not in url:
            url += "&max=2400"
        if not url.startswith("http"):
            return None
        ist = _obj(c.get("indexedStructured"))
        title = first(row.get("title")) or first(_obj(dnr.get("title")).get("content"))
        return Item(url=url, title=title, page=first(dnr.get("record_link")) or first(dnr.get("guid")),
                    license="CC0", provider="smithsonian",
                    source=short_source(first(dnr.get("data_source")) or "Smithsonian Institution"),
                    year=single_year(" ".join(_strs(ist.get("date")))),
                    about=" ".join(_strs(ist.get("topic"))[:8]))

    def _smithsonian_shape(self, row, err: Exception) -> None:
        """Okunamayan ilk kaydın alan tipleri kayda bir kez yazılır: yanıt biçimi değişirse nerede olduğu görünsün."""
        if getattr(self, "_si_logged", False):
            return
        self._si_logged = True
        c = _obj(row.get("content")) if isinstance(row, dict) else {}
        dnr = _obj(c.get("descriptiveNonRepeating"))
        shape = lambda d: {k: type(v).__name__ for k, v in d.items()}   # noqa: E731
        log.info("[smithsonian] kayıt okunamadı (%s: %s), atlandı. Alan tipleri: content=%s, "
                 "descriptiveNonRepeating=%s", type(err).__name__, err, shape(c), shape(dnr))

    @staticmethod
    def _met_hits(js) -> list:
        """v1.1 araması: biçimi belgelenene kadar savunmacı okunur (kimlik listesi ya da nesne listesi)."""
        if not isinstance(js, dict):
            return []
        if isinstance(js.get("objectIDs"), list):
            return js["objectIDs"]
        for k in ("objects", "data", "results", "items", "records"):
            v = js.get(k)
            if isinstance(v, list):
                return v
        return []

    def _met(self, query: str) -> list[Item]:
        # 2026-10-01: /v1/search kapatıldı (HTTP 410), yerine /v1.1/search (sayfalı)
        root = "https://collectionapi.metmuseum.org/public/collection"
        js = self._get("met", f"{root}/v1.1/search", {"hasImages": "true", "q": query})
        hits = self._met_hits(js)
        if isinstance(js, dict) and not hits and "objectIDs" not in js and not getattr(self, "_met_logged", False):
            self._met_logged = True           # yeni yanıt biçimi tanınmadıysa kayıtta görünsün (bir kez)
            log.info("[met] v1.1 aramasında sonuç listesi bulunamadı; yanıt anahtarları: %s", list(js)[:12])
        out = []
        self.count("met", "sonuç", len(hits[:MET_MAX_OBJECTS]))
        for h in hits[:MET_MAX_OBJECTS]:
            o = h if isinstance(h, dict) and h.get("primaryImage") else None
            oid = (h.get("objectID") if isinstance(h, dict) else h) if o is None else None
            if o is None and oid:
                o = self._get("met", f"{root}/v1/objects/{oid}", {})
            if not isinstance(o, dict) or not o.get("isPublicDomain") or not o.get("primaryImage"):
                self.count("met", "lisans")       # kamu malı değil ya da görseli yok
                continue
            b, e = o.get("objectBeginDate"), o.get("objectEndDate")
            year = str(b) if b and b == e and 1500 <= int(b) <= 2100 else ""
            out.append(Item(url=str(o["primaryImage"]), title=str(o.get("title") or ""),
                            page=str(o.get("objectURL") or ""), license="Public Domain (CC0)", provider="met",
                            source="The Metropolitan Museum of Art", year=year,
                            about=" ".join(str(o.get(k) or "") for k in ("objectName", "culture", "period",
                                                                          "artistDisplayName"))))
        return out
