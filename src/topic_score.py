"""Konu puanlama (14.12.2026): araştırmacının önerdiği adaylar ölçülebilir verilerle sıralanır.

Eskiden kısa liste yalnızca modelin kendi tahminine göre sıralanıyordu (kanıt riski, "viral" puanı). Artık her
aday için 0-10 arası puanlar hesaplanır; veri gelmezse o ölçüt nötr (5) sayılır, konu seçimi durmaz:

  ilgi        Wikipedia'da son 12 ayın günlük ortalama okunması: min(10, 2,5 x log10(ortalama)).
              100/gün = 5, 1.000/gün = 7,5. İngilizce madde okunması 1/5 ile Almancaya çevrilir.
  kalıcılık   En zayıf ayın 12 aylık ortalamaya oranı x 10: tek seferlik haber patlaması düşük puan alır.
  görsel      Wikimedia Commons'ta konu adıyla bulunan dosya sayısı, logaritmik: 10 dosya = 3,5, 100 = 6,7,
              1.000+ = 10 (Commons açıklamaları çoğunlukla İngilizce: varsa İngilizce madde adıyla aranır).
  boşluk      YouTube'da son 3 yılda 100 binden fazla izlenmiş Almanca video sayısı: 0 = 10, 1-2 = 7, 3-5 = 4,
              fazlası = 1. Kota için yalnızca öbür puanlara göre en iyi TOPIC_GAP_CANDIDATES aday.
  yıldönümü   Konu 14-45 gün sonraki bir yıldönümüne bağlıysa 8, yuvarlak yıldönümüyse (25'in katı) 10, değilse 5.
  merak       Araştırmacı modelin merak puanı (viral_score / 10).

Toplam = ağırlıklı ortalama (config.TOPIC_WEIGHTS) x kanıt riski çarpanı (config.TOPIC_RISK_FACTOR).
Sıra = toplam x öğrenilen seri/yapı çarpanı (src/learning.py; öğrenme açılana kadar 1). Ağırlıklar da öğrenme
açıkken analitikten öğrenilmiş değerlerdir (başlangıç değerinin yarısı ile iki katı arasında).
Yaklaşan yıldönümleri ayrıca araştırmacıya sinyal olarak verilir (Wikipedia "Bu gün" akışı).
"""
from __future__ import annotations

import logging
import math
import re
from dataclasses import asdict, dataclass, field
from datetime import date, datetime, timedelta, timezone
from typing import Any, Callable
from urllib.parse import quote

from src import config, learning

log = logging.getLogger("makrokontext.topicscore")

NEUTRAL = 5.0
EN_TO_DE_VIEWS = 0.2            # İngilizce Wikipedia ~5 kat daha çok okunuyor: Almanca ilgiye çevirme katsayısı
ROUND_YEARS = 25                # yuvarlak yıldönümü (25, 50, 75, 100 ...)
GAP_MIN_VIEWS = 100_000
GAP_YEARS = 3
ANNIV_FAIL_LIMIT = 2            # akış art arda bu kadar gün cevap vermezse yıldönümleri bu çalışmada atlanır
_GERMAN_HINT = re.compile(r"[äöüß]|\b(der|die|das|und|nicht|wie|warum|geschichte|doku)\b", re.I)

GetJson = Callable[..., Any]


@dataclass
class TopicScore:
    topic_id: str
    interest: float = NEUTRAL
    persistence: float = NEUTRAL
    images: float = NEUTRAL
    gap: float = NEUTRAL
    anniversary: float = NEUTRAL
    curiosity: float = NEUTRAL
    risk: str = "medium"
    total: float = 0.0
    factor: float = 1.0          # öğrenilen seri x yapı çarpanı (src/learning.py)
    rank: float = 0.0            # sıralama: toplam x çarpan
    notes: list[str] = field(default_factory=list)

    def compute(self) -> float:
        w = learning.settings().weights()
        base = sum(getattr(self, k) * v for k, v in w.items()) / max(1e-9, sum(w.values()))
        self.total = round(base * config.TOPIC_RISK_FACTOR.get(self.risk, 0.9), 2)
        self.rank = round(self.total * self.factor, 2)
        return self.total

    def as_dict(self) -> dict:
        d = asdict(self)
        d.pop("topic_id")
        return {k: (round(v, 2) if isinstance(v, float) else v) for k, v in d.items()}

    def line(self) -> str:
        return (f"{self.topic_id}: {self.total:.1f} (ilgi {self.interest:.1f}, kalıcılık {self.persistence:.1f}, "
                f"görsel {self.images:.1f}, boşluk {self.gap:.1f}, yıldönümü {self.anniversary:.1f}, "
                f"merak {self.curiosity:.1f}, risk {self.risk})"
                + (f" x{self.factor:.2f} = {self.rank:.1f}" if abs(self.factor - 1) >= 0.005 else "")
                + (f" [{'; '.join(self.notes)}]" if self.notes else ""))


# --------------------------------------------------------------------------- #
# Yıldönümleri (Wikipedia "Bu gün" akışı)
# --------------------------------------------------------------------------- #
def _page_titles(entry: dict) -> list[str]:
    out = []
    for p in entry.get("pages") or []:
        if not isinstance(p, dict):
            continue
        t = (p.get("titles") or {}).get("normalized") or p.get("normalizedtitle") or p.get("title") or ""
        if t:
            out.append(t.replace("_", " "))
    return out


def anniversaries(get_json: GetJson, lang: str, today: date | None = None,
                  window: tuple[int, int] | None = None) -> list[dict]:
    """Önümüzdeki günlerdeki yıldönümleri: {date, year, years, text, pages, kind}. Akış yoksa boş liste."""
    today = today or config.now_local().date()
    start, end = window or config.ANNIV_WINDOW_DAYS
    max_year = today.year - config.STORY_MIN_AGE_YEARS
    out, seen, fails = [], set(), 0
    for off in range(start, end + 1):
        day = today + timedelta(days=off)
        js = None
        for url in (f"https://api.wikimedia.org/feed/v1/wikipedia/{lang}/onthisday/all/{day:%m}/{day:%d}",
                    f"https://{lang}.wikipedia.org/api/rest_v1/feed/onthisday/all/{day:%m}/{day:%d}"):
            js = get_json(url, tries=1, timeout=20)
            if isinstance(js, dict):
                break
        if not isinstance(js, dict):
            fails += 1
            if fails >= ANNIV_FAIL_LIMIT and not out:
                log.info("Yıldönümü akışı cevap vermedi; bu çalışmada yıldönümü puanı nötr.")
                return []
            continue
        for kind in ("selected", "events", "births", "deaths"):
            for e in js.get(kind) or []:
                if not isinstance(e, dict):
                    continue
                try:
                    year = int(e.get("year"))
                except (TypeError, ValueError):
                    continue
                text = " ".join(str(e.get("text") or "").split())
                if year > max_year or year < 1 or not text or (day, text) in seen:
                    continue
                seen.add((day, text))
                out.append({"date": day.isoformat(), "year": year, "years": day.year - year, "text": text,
                            "pages": _page_titles(e), "kind": kind})
    return out


def _is_round(years: int) -> bool:
    return years > 0 and years % ROUND_YEARS == 0


def anniversary_lines(items: list[dict], limit: int = 40) -> str:
    """Araştırmacıya gösterilen liste: önce yuvarlak yıldönümleri, doğum/ölüm yalnızca yuvarlaksa."""
    pick = [a for a in items if a["kind"] in ("selected", "events") or _is_round(a["years"])]
    pick.sort(key=lambda a: (not _is_round(a["years"]), a["kind"] not in ("selected", "events"), a["date"]))
    lines = []
    for a in pick[:limit]:
        d = date.fromisoformat(a["date"])
        kind = {"births": "geboren: ", "deaths": "gestorben: "}.get(a["kind"], "")
        lines.append(f"- {d:%d.%m.}{a['year']} ({a['years']} Jahre): {kind}{a['text'][:160]}")
    return "\n".join(lines)


def _claimed_date(text: str) -> tuple[int, int, int] | None:
    m = re.search(r"(\d{1,2})\.\s*(\d{1,2})\.\s*(\d{3,4})", text or "")
    return (int(m.group(1)), int(m.group(2)), int(m.group(3))) if m else None


def anniversary_score(cand, items: list[dict]) -> tuple[float, str]:
    """Aday yaklaşan bir yıldönümüne bağlı mı? Araştırmacının yazdığı tarih (GG.AA.YYYY) akışta varsa ya da akıştaki
    olay adayın ana maddesine bağlantı veriyorsa. Akışta olmayan tarih sayılmaz (model uydurmuş olabilir)."""
    if not items:
        return NEUTRAL, ""
    claimed = _claimed_date(getattr(cand, "anniversary", ""))
    ref = main_ref(cand)
    titles = {t.replace("_", " ").casefold() for t in ([cand.wiki_refs[0].title] if cand.wiki_refs else [])
              + ([ref[1]] if ref else [])}
    best = None
    for a in items:
        d = date.fromisoformat(a["date"])
        hit = claimed == (d.day, d.month, a["year"])
        if not hit and not titles & {p.casefold() for p in a["pages"]}:
            continue
        if best is None or (_is_round(a["years"]) and not _is_round(best["years"])):
            best = a
    if best is None:
        return NEUTRAL, ""
    d = date.fromisoformat(best["date"])
    note = f"yıldönümü {d:%d.%m.}{best['year']} ({best['years']} yıl)"
    return (10.0 if _is_round(best["years"]) else 8.0), note


# --------------------------------------------------------------------------- #
# Wikipedia okunması ve Commons görselleri
# --------------------------------------------------------------------------- #
def main_ref(cand) -> tuple[str, str] | None:
    """Okunma ölçümü için ana madde: varsa ilk Almanca madde, yoksa ilk madde."""
    refs = [r for r in cand.wiki_refs if r.title.strip()]
    de = [r for r in refs if r.lang == "de"]
    r = (de or refs or [None])[0]
    return (r.lang, r.title) if r else None


def month_range(today: date, months: int = 12) -> tuple[date, date]:
    """Son `months` tam ay: (ilk ayın ilk günü, geçen ayın son günü)."""
    end = today.replace(day=1) - timedelta(days=1)
    k = end.year * 12 + end.month - 1 - (months - 1)
    return date(k // 12, k % 12 + 1, 1), end


def pageviews(get_json: GetJson, lang: str, title: str, today: date | None = None) -> list[int] | None:
    """Son 12 tam ayın aylık okunması (bot hariç)."""
    start, end = month_range(today or config.now_local().date())
    art = quote(title.strip().replace(" ", "_"), safe="")
    url = (f"https://wikimedia.org/api/rest_v1/metrics/pageviews/per-article/{lang}.wikipedia/all-access/user/"
           f"{art}/monthly/{start:%Y%m%d}00/{end:%Y%m%d}00")
    js = get_json(url, tries=2, timeout=20)
    items = (js or {}).get("items") if isinstance(js, dict) else None
    if not items:
        return None
    return [int(i.get("views") or 0) for i in items if isinstance(i, dict)]


def interest_from(months: list[int], lang: str) -> tuple[float, float, float]:
    """(ilgi, kalıcılık, günlük ortalama)."""
    total = sum(months)
    avg = total / max(1, 30.4 * len(months))
    if lang != "de":
        avg *= EN_TO_DE_VIEWS
    interest = 0.0 if avg < 1 else min(10.0, 2.5 * math.log10(avg))
    mean = total / max(1, len(months))
    persistence = 0.0 if mean <= 0 else min(10.0, 10 * min(months) / mean)
    if len(months) < 6:                    # yeni madde ya da veri eksik: kalıcılık ölçülemez
        persistence = min(persistence, NEUTRAL)
    return round(interest, 2), round(persistence, 2), avg


def images_score(files: int) -> float:
    return round(min(10.0, 10 * math.log10(1 + max(0, files)) / 3), 2)


def commons_files(get_json: GetJson, title: str) -> int | None:
    js = get_json("https://commons.wikimedia.org/w/api.php",
                  params={"action": "query", "list": "search", "srsearch": title, "srnamespace": 6, "srlimit": 1,
                          "srinfo": "totalhits", "format": "json"}, tries=2, timeout=20)
    try:
        return int(js["query"]["searchinfo"]["totalhits"])
    except (TypeError, KeyError, ValueError):
        return None


# --------------------------------------------------------------------------- #
# YouTube rekabeti
# --------------------------------------------------------------------------- #
class GapChecker:
    """YouTube'da konunun Almanca büyük videoları. Kota: arama 100 + video listesi 1 birim. Hata ya da kota
    sorunu olursa bu çalışmada kapanır (yükleme kotası korunur)."""

    def __init__(self, yt=None):
        self.yt = yt
        self.dead = yt is None
        self.calls = 0

    @classmethod
    def from_uploader(cls) -> "GapChecker":
        if not config.TOPIC_GAP_ENABLED:
            return cls(None)
        try:
            from src.youtube_uploader import YouTubeUploader
            up = YouTubeUploader()
            if not up.is_configured():
                return cls(None)
            return cls(up._service())
        except Exception as e:  # noqa: BLE001 - rekabet ölçümü konu seçimini durdurmaz
            log.info("YouTube rekabet ölçümü kapalı: %s", " ".join(str(e).split())[:160])
            return cls(None)

    def big_german_videos(self, query: str, now: datetime | None = None) -> int | None:
        if self.dead or not query.strip():
            return None
        now = now or datetime.now(timezone.utc)
        after = (now - timedelta(days=365 * GAP_YEARS)).strftime("%Y-%m-%dT%H:%M:%SZ")
        try:
            res = self.yt.search().list(part="id", q=query, type="video", maxResults=25, order="relevance",
                                        relevanceLanguage="de", regionCode="DE", publishedAfter=after).execute()
            ids = [i["id"]["videoId"] for i in res.get("items", []) if i.get("id", {}).get("videoId")]
            self.calls += 1
            if not ids:
                return 0
            vids = self.yt.videos().list(part="statistics,snippet", id=",".join(ids)).execute().get("items", [])
        except Exception as e:  # noqa: BLE001 - HttpError (kota), ağ: bu çalışmada kapanır
            self.dead = True
            log.info("YouTube rekabet ölçümü bu çalışmada kapandı: %s", " ".join(str(e).split())[:160])
            return None
        n = 0
        for v in vids:
            try:
                views = int((v.get("statistics") or {}).get("viewCount") or 0)
            except ValueError:
                continue
            sn = v.get("snippet") or {}
            lang = (sn.get("defaultAudioLanguage") or sn.get("defaultLanguage") or "").lower()
            german = lang.startswith("de") or (not lang and bool(_GERMAN_HINT.search(sn.get("title") or "")))
            if views >= GAP_MIN_VIEWS and german:
                n += 1
        return n


def gap_score(n: int | None) -> float:
    if n is None:
        return NEUTRAL
    return 10.0 if n == 0 else 7.0 if n <= 2 else 4.0 if n <= 5 else 1.0


def gap_query(cand) -> str:
    de = [r.title for r in cand.wiki_refs if r.lang == "de" and r.title.strip()]
    return (de[0] if de else (cand.search_queries[0] if cand.search_queries else cand.working_title)).strip()


# --------------------------------------------------------------------------- #
def score_candidates(cands: list, get_json: GetJson, anniv: list[dict], gap: GapChecker | None = None,
                     today: date | None = None) -> list[tuple[Any, TopicScore]]:
    """Adayları puanlar ve büyükten küçüğe sıralar. Her ölçüt ayrı ayrı hata verebilir (nötr kalır)."""
    out: list[tuple[Any, TopicScore]] = []
    for c in cands:
        s = TopicScore(c.topic_id, risk=c.evidence_risk, curiosity=round(max(0, min(100, c.viral_score)) / 10, 2))
        s.factor, fnote = learning.rank_factor(c)
        if fnote:
            s.notes.append(fnote)
        ref = main_ref(c)
        if ref:
            months = pageviews(get_json, ref[0], ref[1], today)
            if months:
                s.interest, s.persistence, avg = interest_from(months, ref[0])
                s.notes.append(f"{ref[0]}:{ref[1]} ~{avg:.0f}/gün" if ref[0] == "de" else
                               f"{ref[0]}:{ref[1]} ~{avg / EN_TO_DE_VIEWS:.0f}/gün (Almanca karşılığı ~{avg:.0f})")
            else:
                s.notes.append(f"okunma verisi yok ({ref[0]}:{ref[1]})")
            en = [r.title for r in c.wiki_refs if r.lang == "en" and r.title.strip()]
            files = commons_files(get_json, en[0] if en else ref[1])
            if files is not None:
                s.images = images_score(files)
                s.notes.append(f"Commons {files} dosya")
        s.anniversary, note = anniversary_score(c, anniv)
        if note:
            s.notes.append(note)
        s.compute()
        out.append((c, s))
    if gap and not gap.dead:
        out.sort(key=lambda cs: -cs[1].rank)
        for c, s in out[:max(0, config.TOPIC_GAP_CANDIDATES)]:
            n = gap.big_german_videos(gap_query(c))
            if n is not None:
                s.gap = gap_score(n)
                s.notes.append(f"YouTube: {n} büyük Almanca video")
                s.compute()
    out.sort(key=lambda cs: -cs[1].rank)
    return out
