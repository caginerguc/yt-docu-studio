"""Birincil kaynaklar (14.12.2026): Wikipedia maddelerinin yanında belgelerin kendisi. Bonus, zorunlu değil.

Kanalın vaadi "belgeler ne diyor". Yalnızca Wikipedia kullanıldığında anlatı internetteki özetlerin tekrarına
yaklaşıyordu. Araştırmacı artık Wikipedia kaynaklarını bulduktan sonra şu belgeleri arar; hiçbiri bulunmazsa konu
yine Wikipedia kaynaklarıyla üretilir (belge yok diye konu atılmaz):

  Wikisource      Wikipedia maddesinin kendi Wikisource bağlantıları (yasa, mektup, konuşma, telgraf). Elle yazıya
                  geçirilmiş metin: olgu alıntısı yapılabilir. Bağlantıyı Wikipedia yazarları seçtiği için isabetli.
  Internet Archive Telifsiz (NOT_IN_COPYRIGHT ya da kamu malı lisanslı) kitap ve resmi raporlar (ör. ABD Kongresi'nin
                  Pearl Harbor soruşturma tutanakları, 1946). Metin OCR: kalite süzgecinden geçen pasajlar alınır;
                  Fraktur OCR'ı gibi bozuk metin alınmaz.
  Zeitungsportal  Olayın günü ve sonraki 3 günün gazete sayfaları (Deutsches Zeitungsportal, 1671-1950). Eski
                  gazetelerin OCR'ı Fraktur yüzünden okunamaz: metinden alıntı yapılmaz, sayfa yalnızca GÖRÜNTÜ olarak
                  gösterilir. Yalnızca kamu malı (PDM) ya da CC0 sayfalar; telifli, lisansı bilinmeyen ya da CC BY-SA
                  sayfa alınmaz. Senaryoya giden tek bilgi sayfanın künyesidir (gazete, yer, tarih, sayfa, geçen ad).

Belge metinleri Wikipedia kaynaklarıyla aynı alıntı denetiminden geçer (olgunun alıntısı belgede birebir geçmeli).
"""
from __future__ import annotations

import html
import logging
import re
from collections import Counter
from datetime import date, timedelta
from typing import Any, Callable
from urllib.parse import quote

from src import config
from src.sources import SOURCE_LABELS, Source  # noqa: F401 - SOURCE_LABELS medya adımı için burada da

log = logging.getLogger("makrokontext.primary")

GetJson = Callable[..., Any]
GetText = Callable[..., Any]

DDB_API = "https://api.deutsche-digitale-bibliothek.de"
DDB_IIIF = "https://iiif.deutsche-digitale-bibliothek.de/image/2"
# Gazete sayfası yalnızca bu lisanslarla (kamu malı işareti, CC0). CC BY-SA bilerek yok: "aynı lisansla paylaş"
# şartı videonun tamamına yayılabilir (Wikimedia görsellerinde de aynı kural).
FREE_LICENSES = ("creativecommons.org/publicdomain/mark", "creativecommons.org/publicdomain/zero")
NEWSPAPER_YEARS = (1671, 1950)
NEWSPAPER_DAYS = 3                 # olay günü + sonraki günler
NEWSPAPER_MAX_PAGE = 4             # haberin öne çıktığı ilk sayfalar
WIKISOURCE_MIN_CHARS = 600
DOC_CHARS = 12000                  # belge başına senaryo ekibine giden metin (en ilgili pasajlar)
PASSAGE = 1400
_MONTHS_DE = ("Januar", "Februar", "März", "April", "Mai", "Juni", "Juli", "August", "September", "Oktober",
              "November", "Dezember")
_MONTHS_EN = ("January", "February", "March", "April", "May", "June", "July", "August", "September", "October",
              "November", "December")
_STOP = {
    "de": {"der", "die", "das", "und", "in", "den", "von", "zu", "mit", "sich", "des", "auf", "für", "ist", "im",
           "dem", "nicht", "ein", "eine", "als", "auch", "es", "an", "er", "hat", "aus", "bei", "wurde", "nach",
           "wie", "sie", "so", "zum", "zur", "über", "dass", "daß", "werden", "war", "noch", "um", "durch"},
    "en": {"the", "of", "and", "to", "in", "a", "that", "is", "was", "for", "on", "it", "with", "as", "by", "he",
           "at", "be", "this", "from", "his", "had", "not", "are", "or", "which", "have", "were", "an", "they", "you",
           "i", "we", "would", "there", "been", "has", "their", "what", "if", "no", "any", "did"},
}
# Konu adından arama terimi çıkarılırken atılan genel sözcükler
_GENERIC = {"affäre", "affaere", "affair", "angriff", "attack", "auf", "untergang", "sinking", "schlacht", "battle",
            "von", "der", "die", "das", "des", "den", "dem", "und", "the", "of", "and", "on", "in", "im", "am",
            "zum", "zur", "fall", "case", "geschichte", "history", "skandal", "scandal", "krise", "crisis", "film",
            "operation", "prozess", "trial", "mord", "murder", "tod", "death", "anschlag", "katastrophe", "disaster"}
_WS_SKIP = re.compile(r"^(kategorie|category|autor|author|index|seite|page|portal|spezial|special|wikisource|"
                      r"hilfe|help|datei|file|benutzer|user)\s*:", re.I)


# --------------------------------------------------------------------------- #
# Ortak araçlar
# --------------------------------------------------------------------------- #
def _tokens(text: str) -> list[str]:
    return re.findall(r"[^\W\d_]{3,}", (text or "").casefold().replace("ſ", "s"))


def _title_words(title: str) -> list[str]:
    return [w for w in dict.fromkeys(_tokens(re.sub(r"\(.*?\)", " ", title or "")))
            if w not in _GENERIC and w not in _STOP["de"] and w not in _STOP["en"]]


def topic_terms(cand, wiki_sources: list[Source]) -> list[str]:
    """Konunun çekirdek terimleri (belge aramasında): ana Wikipedia maddesinin adındaki genel olmayan sözcükler.
    Çalışma başlığı yalnızca madde adı yetmezse ('Pearl Harbor: Die Warnung, die niemand las' aramayı bozar)."""
    titles = [r.title for r in cand.wiki_refs[:1]] + [s.title for s in wiki_sources[:1]]
    out: list[str] = []
    for t in titles:
        out += [w for w in _title_words(t) if w not in out]
    if len(out) < 1:
        out += [w for w in _title_words(cand.working_title) if w not in out]
    return out[:4]


def detail_terms(cand, core: list[str]) -> list[str]:
    """Uzun belgede en ilgili pasajları seçmek için: çekirdek terimler + öbür maddelerin adları (kişi, yer)."""
    out = list(core)
    for t in [r.title for r in cand.wiki_refs] + list(cand.search_queries):
        out += [w for w in _title_words(t) if w not in out]
    return out[:14]


def display_terms(terms: list[str], titles: list[str]) -> list[str]:
    """Terimlerin madde adındaki yazılışı ('köpenick' -> 'Köpenick')."""
    words = {w.casefold().replace("ſ", "s"): w for t in titles for w in re.findall(r"[^\W\d_]{3,}", t or "")}
    return [words.get(t, t.capitalize()) for t in terms]


def text_quality(text: str, lang: str) -> tuple[float, float]:
    """(sözcük gibi görünen belirteçlerin payı, sık geçen işlev sözcüklerinin payı). Bozuk OCR'da ikisi de düşer:
    'Ikeukirch und Ilmgegend »««s»« Wk«s«-N NndM'."""
    toks = text.split()
    if not toks:
        return 0.0, 0.0
    wordlike = sum(1 for t in toks if re.fullmatch(r"[(\"'„“‚]?[^\W\d_]+(?:-[^\W\d_]+)*[.,;:!?)\"'“”‘’]*", t)
                   and re.search(r"[aeiouyäöüAEIOUYÄÖÜ]", t))
    stop = _STOP.get(lang[:2], _STOP["en"])
    stops = sum(1 for t in toks if t.strip(".,;:!?()\"'„“”").casefold() in stop)
    return wordlike / len(toks), stops / len(toks)


_ODD_CHARS = re.compile(r"[\^»«<>|\\{}~_*#@°§$%&=+]")


def odd_token(t: str) -> bool:
    """OCR bozukluğu işareti: garip simge, harf içinde rakam ('M8K', '1WG'), sözcük ortasında büyük harf
    ('AnzetgeMatt', 'geschichtUche'), ünlüsüz uzun ünsüz dizisi ('Vsrüntwsrtlicher')."""
    t = t.strip(".,;:!?()[]\"'„“”‚‘’-")
    if len(t) < 3:
        return False
    if _ODD_CHARS.search(t):
        return True
    if re.search(r"[^\W\d_]\d|\d[^\W\d_]", t) and not re.fullmatch(r"\d+(?:st|nd|rd|th|er|en|ten|te)", t, re.I):
        return True
    core = t.replace("-", "")
    if not core.isupper() and re.search(r"[a-zäöüß][A-ZÄÖÜ]", core):
        return True
    return bool(re.search(r"[^aeiouyäöü\W\d_]{5,}", t.lower()))


def anomaly_rate(text: str) -> float:
    toks = [t for t in text.split() if len(t.strip(".,;:!?()[]\"'„“”‚‘’-")) >= 3]
    return sum(1 for t in toks if odd_token(t)) / max(1, len(toks))


def readable(text: str, lang: str) -> bool:
    """Gerçek örneklerde (14.12.2026) bozuk sözcük oranı: Internet Archive İngilizce rapor %1, Almanca kitaplar
    %3-5, Zeitungsportal Fraktur gazete sayfası %8,5 (ayrıca sütunlar birbirine karışıyor)."""
    w, s = text_quality(text, lang)
    return (w >= config.PRIMARY_MIN_WORDLIKE and s >= config.PRIMARY_MIN_STOPWORDS
            and anomaly_rate(text) <= config.PRIMARY_MAX_ANOMALY)


def clean_ocr(text: str) -> str:
    """Satır sonu tirelemelerini birleştirir, boşlukları sadeleştirir (alıntı denetimi birebir eşleşsin)."""
    t = html.unescape(text).replace("\r", "")
    t = re.sub(r"(\w)[-¬]\s*\n\s*(\w)", r"\1\2", t)
    t = re.sub(r"[ \t\f\v]+", " ", t)
    t = re.sub(r" *\n *", "\n", t)
    t = re.sub(r"\n{3,}", "\n\n", t)
    return t.strip()


def passages(text: str, terms: list[str], budget: int = DOC_CHARS, size: int = PASSAGE) -> str:
    """Uzun belgeden konu terimlerinin en yoğun geçtiği pasajlar (belgedeki sırayla, '[…]' ile ayrılmış)."""
    if len(text) <= budget:
        return text
    low = text.casefold().replace("ſ", "s")
    step = size // 2
    scored: list[tuple[float, int]] = []
    for start in range(0, max(1, len(text) - size // 2), step):
        win = low[start:start + size]
        counts = [win.count(t) for t in terms]
        distinct = sum(1 for c in counts if c)
        if distinct:
            scored.append((distinct * 3 + min(sum(counts), 12), start))
    if not scored:
        return ""
    scored.sort(key=lambda x: (-x[0], x[1]))
    picked: list[int] = []
    for _, start in scored:
        if len(picked) * (size + 5) + size > budget:     # bütçe aşılmaz
            break
        if all(abs(start - p) >= size for p in picked):
            picked.append(start)
    out = []
    for start in sorted(picked):
        chunk = text[start:start + size]
        a = chunk.find(" ")                         # sözcük ortasından başlama/bitme
        b = chunk.rfind(" ")
        out.append(chunk[a + 1:b] if 0 <= a < b else chunk)
    return "\n[…]\n".join(out)


def _year(v: Any) -> int | None:
    m = re.search(r"\b(1[0-9]{3}|20[0-9]{2})\b", str(v or ""))
    return int(m.group(1)) if m else None


def parse_key_date(text: str) -> date | None:
    """'16.10.1906' -> date. Gün düzeyinde değilse None."""
    m = re.fullmatch(r"\s*(\d{1,2})\.\s*(\d{1,2})\.\s*(\d{3,4})\s*", text or "")
    if not m:
        return None
    try:
        return date(int(m.group(3)), int(m.group(2)), int(m.group(1)))
    except ValueError:
        return None


def date_forms(d: date) -> list[str]:
    """Kaynak metinlerde tarihin geçebileceği biçimler (doğrulama için)."""
    de, en = _MONTHS_DE[d.month - 1], _MONTHS_EN[d.month - 1]
    return [f"{d.day}. {de} {d.year}", f"{d.day}.{d.month}.{d.year}", f"{d.day:02d}.{d.month:02d}.{d.year}",
            f"{en} {d.day}, {d.year}", f"{d.day} {en} {d.year}", f"{d.day}. {de}"]


def date_supported(d: date, texts: list[str]) -> bool:
    blob = " ".join(" ".join(t.split()) for t in texts)
    forms = date_forms(d)
    if any(f in blob for f in forms[:5]):
        return True
    # 'am 16. Oktober' + yıl aynı paragrafta: Almanca maddeler yılı çoğu zaman bir kez yazar
    return forms[5] in blob and str(d.year) in blob


def date_de(d: date) -> str:
    return f"{d.day}. {_MONTHS_DE[d.month - 1]} {d.year}"


# --------------------------------------------------------------------------- #
# Wikisource
# --------------------------------------------------------------------------- #
def _wiki_title(src: Source) -> tuple[str, str] | None:
    m = re.match(r"https?://([a-z][a-z-]{1,11})\.(?:m\.)?wikipedia\.org/wiki/([^?#]+)", src.url or "")
    if m:
        from urllib.parse import unquote
        return m.group(1), unquote(m.group(2)).replace("_", " ")
    return (src.lang, src.title) if src.kind == "wikipedia" else None


def wikisource_links(get_json: GetJson, wiki_sources: list[Source]) -> list[tuple[str, str, str]]:
    """Wikipedia kaynaklarının Wikisource bağlantıları: (dil, başlık, hangi maddeden)."""
    out: list[tuple[str, str, str]] = []
    for src in wiki_sources:
        lt = _wiki_title(src)
        if not lt:
            continue
        lang, title = lt
        js = get_json(f"https://{lang}.wikipedia.org/w/api.php",
                      params={"action": "query", "prop": "iwlinks", "iwlimit": 100, "titles": title, "redirects": 1,
                              "format": "json", "formatversion": 2}, tries=2, timeout=20)
        try:
            pages = js["query"]["pages"]
        except (TypeError, KeyError):
            continue
        for pg in pages:
            for link in pg.get("iwlinks") or []:
                if link.get("prefix") not in ("s", "wikisource"):
                    continue
                t = " ".join(str(link.get("title") or link.get("*") or "").replace("_", " ").split())
                ws_lang = lang
                m = re.match(r"^([a-z]{2,3}):(.+)$", t)
                if m and m.group(1) in ("de", "en", "fr", "la", "it", "es", "nl"):
                    ws_lang, t = m.group(1), m.group(2).strip()
                if not t or _WS_SKIP.match(t) or ws_lang not in ("de", "en"):
                    continue
                if all((ws_lang, t) != (x[0], x[1]) for x in out):
                    out.append((ws_lang, t, src.title))
    return out


def _strip_html(h: str) -> str:
    h = re.sub(r"(?is)<(script|style|sup)[^>]*>.*?</\1>", " ", h)
    h = re.sub(r"(?is)<span[^>]*class=\"[^\"]*(?:pagenum|mw-editsection|reference)[^\"]*\"[^>]*>.*?</span>", " ", h)
    h = re.sub(r"(?i)<br\s*/?>|</p>|</div>|</h\d>|</li>|</tr>", "\n", h)
    h = re.sub(r"<[^>]+>", " ", h)
    return clean_ocr(h)


def wikisource_doc(get_json: GetJson, lang: str, title: str, terms: list[str],
                   detail: list[str] | None = None) -> Source | None:
    js = get_json(f"https://{lang}.wikisource.org/w/api.php",
                  params={"action": "parse", "page": title, "prop": "text|displaytitle|categories", "redirects": 1,
                          "disableeditsection": 1, "format": "json", "formatversion": 2}, tries=2, timeout=30)
    p = (js or {}).get("parse") if isinstance(js, dict) else None
    if not p:
        return None
    cats = " ".join(str(c.get("category", "")) for c in p.get("categories") or [] if isinstance(c, dict)).casefold()
    if any(k in cats for k in ("unkorrigiert", "begriffsklärung", "disambiguation", "not_proofread")):
        return None
    text = _strip_html(str(p.get("text") or ""))
    if len(text) < WIKISOURCE_MIN_CHARS:
        return None
    links = len(re.findall(r"<a ", str(p.get("text") or "")))
    if links > len(text) / 60:          # bölüm/eser listesi sayfası (metnin kendisi alt sayfalarda)
        return None
    low = text.casefold()
    if terms and not any(t in low for t in terms):
        return None
    real_title = re.sub(r"<[^>]+>", "", str(p.get("displaytitle") or p.get("title") or title)).strip()
    dated = re.search(r"(?:Erscheinungs|Entstehungs)(?:datum|jahr)[^\n]{0,40}", text)
    year = _year(dated.group(0)) if dated else _year(real_title)
    return Source(id="", lang=lang, title=real_title,
                  url=f"https://{lang}.wikisource.org/wiki/{quote(real_title.replace(' ', '_'))}",
                  text=passages(text, detail or terms), kind="wikisource",
                  meta={"year": str(year or ""), "short": real_title[:80]})


# --------------------------------------------------------------------------- #
# Internet Archive metinleri
# --------------------------------------------------------------------------- #
def _ia_str(v: Any) -> str:
    return " ".join(map(str, v)) if isinstance(v, list) else str(v or "")


def ia_search(get_json: GetJson, terms: list[str], years: tuple[int, int] | None) -> list[dict]:
    if not terms:
        return []
    main = terms[:3] if len(terms) >= 3 else terms
    q = (f"title:({' AND '.join(main)}) AND mediatype:(texts) AND "
         "(possible-copyright-status:(NOT_IN_COPYRIGHT) OR licenseurl:(*publicdomain*))")
    params = [("q", q), ("rows", "15"), ("output", "json"), ("sort[]", "downloads desc")]
    params += [("fl[]", f) for f in ("identifier", "title", "year", "date", "language", "licenseurl",
                                     "possible-copyright-status", "creator")]
    js = get_json("https://archive.org/advancedsearch.php", params=params, tries=2, timeout=40)
    try:
        docs = js["response"]["docs"]
    except (TypeError, KeyError):
        return []
    out = []
    for d in docs:
        lic = _ia_str(d.get("licenseurl")).lower()
        status = _ia_str(d.get("possible-copyright-status")).upper()
        if "NOT_IN_COPYRIGHT" not in status and "publicdomain" not in lic:
            continue
        lang = _ia_str(d.get("language")).lower()
        if lang and not re.search(r"\b(eng|english|ger|deu|german|deutsch)\b", lang):
            continue
        y = _year(d.get("year")) or _year(d.get("date"))
        if years and y and not years[0] <= y <= years[1]:
            continue
        title = " ".join(_ia_str(d.get("title")).split())
        low = title.casefold()
        if sum(1 for t in main if t in low) < min(2, len(main)):
            continue
        out.append({"id": str(d.get("identifier", "")), "title": title, "year": y,
                    "lang": "de" if re.search(r"ger|deu|german|deutsch", lang) else "en",
                    "creator": " ".join(_ia_str(d.get("creator")).split())[:120]})
    return out


def ia_text(get_text: GetText, ident: str) -> str | None:
    """OCR metni: archive.org'un okuma sayfası (metin <pre> içinde); olmazsa indirme adresi."""
    page = get_text(f"https://archive.org/stream/{quote(ident)}/{quote(ident)}_djvu.txt", timeout=90)
    if page:
        m = re.search(r"(?s)<pre[^>]*>(.*?)</pre>", page)
        if m and len(m.group(1)) > 2000:
            return clean_ocr(m.group(1))
    raw = get_text(f"https://archive.org/download/{quote(ident)}/{quote(ident)}_djvu.txt", timeout=90)
    return clean_ocr(raw) if raw and "<html" not in raw[:500].lower() else None


def archive_docs(get_json: GetJson, get_text: GetText, terms: list[str], years: tuple[int, int] | None,
                 limit: int = 1, detail: list[str] | None = None) -> list[Source]:
    out: list[Source] = []
    for d in ia_search(get_json, terms, years)[:4]:
        text = ia_text(get_text, d["id"])
        if not text:
            continue
        body = passages(text, detail or terms)
        if len(body) < 800:
            log.info("Internet Archive: %s konuyla ilgili pasaj yok, atlandı.", d["id"])
            continue
        if not readable(body, d["lang"]):
            w, s = text_quality(body, d["lang"])
            log.info("Internet Archive: %s OCR metni okunaksız (sözcük %%%d, işlev sözcüğü %%%d, bozuk %%%.1f), "
                     "atlandı.", d["id"], round(w * 100), round(s * 100), anomaly_rate(body) * 100)
            continue
        short = d["title"] if len(d["title"]) <= 90 else d["title"][:88].rsplit(" ", 1)[0] + "…"
        out.append(Source(id="", lang=d["lang"], title=short, url=f"https://archive.org/details/{d['id']}",
                          text=body, kind="archive_text",
                          meta={"year": str(d["year"] or ""), "short": short, "creator": d["creator"],
                                "identifier": d["id"]}))
        if len(out) >= limit:
            break
    return out


# --------------------------------------------------------------------------- #
# Deutsches Zeitungsportal (yalnızca görüntü)
# --------------------------------------------------------------------------- #
def paper_name(title: str) -> str:
    t = re.split(r"\s+[:;]\s+|\s*\(", title or "")[0]
    t = re.sub(r"[.,]?\s*\d{4}\s*-\s*\d{4}.*$", "", t).strip(" .,;:")
    return t[:60]


def newspaper_license(get_json: GetJson, item_id: str) -> tuple[str, str]:
    """(lisans adresi, kurumun görüntüleyici adresi)."""
    js = get_json(f"{DDB_API}/2/items/{item_id}/view", tries=2, timeout=30)
    item = (js or {}).get("item") if isinstance(js, dict) else None
    if not isinstance(item, dict):
        return "", ""
    lic = item.get("license")
    lic = (lic.get("resource") if isinstance(lic, dict) else lic) or ""
    return str(lic), str(item.get("origin") or "")


def newspaper_pages(get_json: GetJson, terms: list[str], day: date, limit: int = 1,
                    titles: list[str] | None = None) -> list[Source]:
    if not terms or not NEWSPAPER_YEARS[0] <= day.year <= NEWSPAPER_YEARS[1]:
        return []
    end = day + timedelta(days=NEWSPAPER_DAYS)
    docs: list[dict] = []
    found: list[str] = []
    for group in ([terms[:2], terms[:1]] if len(terms) > 1 else [terms]):
        q = (f"plainpagefulltext:({' AND '.join(group)}) AND "
             f"publication_date:[{day:%Y-%m-%d}T00:00:00Z TO {end:%Y-%m-%d}T23:59:59Z] AND "
             f"pagenumber:[1 TO {NEWSPAPER_MAX_PAGE}]")
        js = get_json(f"{DDB_API}/2/search/index/newspaper-issues/select",
                      params={"q": q, "rows": 20, "sort": "score desc",
                              "fl": "id,paper_title,publication_date,pagenumber,place_of_distribution,provider,"
                                    "thumbnail,preview_reference"}, tries=2, timeout=40)
        try:
            docs = js["response"]["docs"]
        except (TypeError, KeyError):
            docs = []
        if docs:
            found = group
            break
    if not docs:
        return []
    out: list[Source] = []
    seen_papers: set[str] = set()
    checked = 0
    for d in docs:
        item_id = str(d.get("id") or "")[:32]
        paper = paper_name(str(d.get("paper_title") or ""))
        if not re.fullmatch(r"[A-Z0-9]{32}", item_id) or not d.get("thumbnail") or paper in seen_papers:
            continue
        if checked >= 12:
            break
        checked += 1
        lic, origin = newspaper_license(get_json, item_id)
        if not any(f in lic for f in FREE_LICENSES):
            continue
        seen_papers.add(paper)
        pub = (_parse_iso_day(d.get("publication_date")) or day)
        places = d.get("place_of_distribution") or []
        place = str(places[0] if isinstance(places, list) and places else places or "")
        page = int(d.get("pagenumber") or 1)
        shown = " und ".join(f"„{w}“" for w in display_terms(found, titles or []))
        where = f" ({place})" if place else ""
        text = (f"Zeitungsseite: {paper}{where}, Ausgabe vom {date_de(pub)}, Seite {page}. "
                f"Die Seite nennt: {shown}.")
        out.append(Source(id="", lang="de", title=f"{paper}, {pub:%d.%m.%Y}, Seite {page}",
                          url=origin or f"https://www.deutsche-digitale-bibliothek.de/newspaper/item/{item_id}",
                          text=text, kind="newspaper",
                          meta={"year": str(pub.year), "date": pub.isoformat(), "paper": paper, "place": place,
                                "page": str(page), "terms": " ".join(found), "thumbnail": str(d.get("thumbnail")),
                                "alto": str(d.get("preview_reference") or ""), "license": lic,
                                "provider": str(d.get("provider") or "")[:120], "item": item_id,
                                "short": f"{paper}, {date_de(pub)}"}))
        if len(out) >= limit:
            break
    return out


def _parse_iso_day(v: Any) -> date | None:
    try:
        return date.fromisoformat(str(v or "")[:10])
    except ValueError:
        return None


def newspaper_fact_claim(src: Source, lang: str) -> str:
    m = src.meta
    d = date.fromisoformat(m["date"])
    place = f" aus {m['place']}" if m.get("place") else ""
    shown = src.text.rsplit("Die Seite nennt: ", 1)[-1].rstrip(".")
    if lang == "de":
        return f"Am {date_de(d)} erwähnte die Zeitung „{m['paper']}“{place} auf Seite {m['page']}: {shown}."
    shown = shown.replace("„", "'").replace("“", "'").replace(" und ", " and ")
    return (f"On {_MONTHS_EN[d.month - 1]} {d.day}, {d.year}, the newspaper '{m['paper']}'"
            f"{' from ' + m['place'] if m.get('place') else ''} mentioned on page {m['page']}: {shown}.")


# ----------------------------- ALTO: sayfadaki yer --------------------------- #
def alto_region(xml: str, terms: list[str], aspect: float = 16 / 9) -> tuple[float, float, float, float] | None:
    """ALTO OCR koordinatlarından terimin geçtiği metin bloğunu çevreleyen bölge, sayfanın yüzdesi olarak
    (x, y, w, h). Fraktur OCR'ı bozuk olsa da arama motoru eşleşen sözcüğü bu dosyadan buldu."""
    size = _page_size(xml)
    if not size:
        return None
    pw, ph = size
    norm = [t.casefold() for t in terms]
    hits: list[tuple[float, float, float, float]] = []
    for m in re.finditer(r"<String\b([^>]*)/?>", xml):
        attrs = dict(re.findall(r"(\w+)=\"([^\"]*)\"", m.group(1)))
        word = html.unescape(attrs.get("CONTENT", "")).casefold().replace("ſ", "s")
        if not any(t in word for t in norm):
            continue
        try:
            hits.append((float(attrs["HPOS"]), float(attrs["VPOS"]), float(attrs["WIDTH"]), float(attrs["HEIGHT"])))
        except (KeyError, ValueError):
            continue
    if not hits:
        return None
    # en çok eşleşmenin toplandığı yer: ilk eşleşmelerin ortancası
    xs = sorted(h[0] + h[2] / 2 for h in hits)
    ys = sorted(h[1] + h[3] / 2 for h in hits)
    cx, cy = xs[len(xs) // 2], ys[len(ys) // 2]
    w = min(pw, pw * 0.42)
    h = min(ph, w / aspect)
    x = min(max(0.0, cx - w / 2), pw - w)
    y = min(max(0.0, cy - h / 2), ph - h)
    return (round(100 * x / pw, 2), round(100 * y / ph, 2), round(100 * w / pw, 2), round(100 * h / ph, 2))


def _page_size(xml: str) -> tuple[float, float] | None:
    pm = re.search(r"<Page\b([^>]*)>", xml or "")
    page = dict(re.findall(r"(\w+)=\"([^\"]*)\"", pm.group(1))) if pm else {}
    try:
        pw, ph = float(page["WIDTH"]), float(page["HEIGHT"])
    except (KeyError, ValueError):
        return None
    return (pw, ph) if pw > 0 and ph > 0 else None


def masthead_region(xml: str, aspect: float = 16 / 9, width: float = 0.7) -> tuple[float, float, float, float] | None:
    """Sayfanın üst ortası (gazetenin adı ve tarihi), 16:9 bölge olarak sayfanın yüzdesi."""
    size = _page_size(xml)
    if not size:
        return None
    pw, ph = size
    w = pw * width
    h = min(ph, w / aspect)
    return (round(100 * (pw - w) / 2 / pw, 2), 0.0, round(100 * w / pw, 2), round(100 * h / ph, 2))


def iiif_url(thumb: str, region: tuple[float, float, float, float] | None = None) -> str:
    reg = "full" if region is None else "pct:" + ",".join(f"{v:g}" for v in region)
    size = "!1920,1920" if region is None else "full"
    return f"{DDB_IIIF}/{quote(thumb)}/{reg}/{size}/0/default.jpg"


# --------------------------------------------------------------------------- #
def find(cand, wiki_sources: list[Source], get_json: GetJson, get_text: GetText,
         key_day: date | None = None) -> list[Source]:
    """Konu için birincil belgeler (her biri ayrı ayrı hata verebilir; hiçbiri bulunmazsa boş liste)."""
    terms = topic_terms(cand, wiki_sources)
    detail = detail_terms(cand, terms)
    en = [r.title for r in cand.wiki_refs if r.lang == "en"]
    ia_terms = _title_words(en[0])[:4] if en and _title_words(en[0]) else terms
    found: list[Source] = []
    counts: Counter = Counter()
    if config.WIKISOURCE_ENABLED:
        try:
            for lang, title, _ in wikisource_links(get_json, wiki_sources)[:6]:
                doc = wikisource_doc(get_json, lang, title, terms, detail)
                if doc:
                    found.append(doc)
                    counts["Wikisource"] += 1
                if counts["Wikisource"] >= config.WIKISOURCE_MAX:
                    break
        except Exception as e:  # noqa: BLE001 - belge araması konuyu durdurmaz
            log.warning("Wikisource araması başarısız: %s", " ".join(str(e).split())[:200])
    if config.ARCHIVE_TEXTS_ENABLED:
        anchor = key_day.year if key_day else None
        years = (anchor - 30, anchor + 60) if anchor else None
        try:
            docs = archive_docs(get_json, get_text, ia_terms, years, limit=config.ARCHIVE_TEXTS_MAX,
                                detail=list(dict.fromkeys(ia_terms + detail)))
            found += docs
            counts["Internet Archive"] += len(docs)
        except Exception as e:  # noqa: BLE001
            log.warning("Internet Archive metin araması başarısız: %s", " ".join(str(e).split())[:200])
    if config.NEWSPAPER_ENABLED and key_day:
        try:
            pages = newspaper_pages(get_json, terms, key_day, limit=config.NEWSPAPER_MAX,
                                    titles=[r.title for r in cand.wiki_refs] + [s.title for s in wiki_sources])
            found += pages
            counts["Zeitungsportal"] += len(pages)
        except Exception as e:  # noqa: BLE001
            log.warning("Zeitungsportal araması başarısız: %s", " ".join(str(e).split())[:200])
    log.info("Birincil kaynaklar (%s; terimler: %s; tarih: %s): %s", cand.topic_id, ", ".join(terms) or "-",
             key_day.isoformat() if key_day else "-",
             "; ".join(f"{s.kind}: {s.title}" for s in found) or "bulunamadı (yalnızca Wikipedia)")
    return found
