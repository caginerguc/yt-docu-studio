"""Kanal analitiği (14.12.2026): YouTube Studio'dan ekran görüntüsü taşıma işini kaldırır.

Yalnızca veri toplar ve rapor yazar: konu puanı ağırlıkları ya da başka bir ayar kendiliğinden değişmez. Haftada
2 videoyla 8-10 video gürültüdür; en az config.ANALYTICS_REVIEW_AT (30) belgesel birikince tablolar elle
değerlendirilir.

  python analytics_report.py      (GitHub Actions: 'Kanal Analitiği' workflow'u, Salı ve Cuma + elle)

Veri (YouTube Analytics API, reports.query; mevcut token'ın 'youtube' izni yeterli, yeniden yetki gerekmez):
  - Her video için yayından sonraki ilk 7 ve 28 günün SABİT penceresi (videolar birbiriyle karşılaştırılabilsin) ve
    bugüne kadarki toplam: izlenme, izlenme süresi, ortalama izlenme süresi ve yüzdesi, beğeni, yorum, paylaşım,
    kazanılan/kaybedilen abone.
  - Belgesellerde izleyici tutma eğrisi (30. ve 60. saniyede ve videonun yarısında izlemeye devam eden pay) ve
    trafik kaynakları (arama, önerilen videolar, Shorts ...).
  - Gösterim ve tıklama oranı (TO): önce aynı API'den. API bu ölçüleri kabul etmezse toplu rapordan (YouTube
    Reporting API, 'channel_reach_basic_a1'). Toplu rapor 'yt-analytics.readonly' izni ister; token'da yoksa rapor
    bunu yazar (get_yt_token.py ile bir kez yeniden yetki). Toplu rapor yalnızca iş kurulduktan sonraki günleri verir.
YouTube günleri Pasifik saatine göredir; veri ~2-3 gün gecikmeli gelir (config.ANALYTICS_LAG_DAYS).

Çıktı: data/analytics.json (ham veri) ve data/analytics.md (okunur rapor; GitHub'da telefondan da açılır).
"""
from __future__ import annotations

import csv
import io
import json
import logging
import re
import statistics
from datetime import date, datetime, timedelta, timezone
from typing import Any
from zoneinfo import ZoneInfo

from src import config, history, learning

log = logging.getLogger("makrokontext.analytics")

PT = ZoneInfo("America/Los_Angeles")          # YouTube Analytics günleri
S_ANALYTICS = "https://www.googleapis.com/auth/yt-analytics.readonly"
CORE = ("views", "estimatedMinutesWatched", "averageViewDuration", "averageViewPercentage", "likes", "comments",
        "shares", "subscribersGained", "subscribersLost")
REACH = ("videoThumbnailImpressions", "videoThumbnailImpressionsClickRate")
WINDOWS = (("d7", 7), ("d28", 28))
REACH_TYPE = "channel_reach_basic_a1"
RETENTION_POINTS = 100                      # kaydedilen eğri: YouTube'un verdiği her nokta (%1, 10 dakikalık videoda 6 sn)
SOURCES_TR = {"YT_SEARCH": "YouTube araması", "RELATED_VIDEO": "Önerilen videolar", "SUBSCRIBER": "Göz atma (ana sayfa, abonelikler)",
              "YT_CHANNEL": "Kanal sayfası", "SHORTS": "Shorts akışı", "EXT_URL": "Dış bağlantı", "PLAYLIST": "Oynatma listesi",
              "YT_PLAYLIST_PAGE": "Oynatma listesi sayfası", "NOTIFICATION": "Bildirim", "END_SCREEN": "Bitiş ekranı",
              "NO_LINK_OTHER": "Doğrudan/bilinmiyor", "YT_OTHER_PAGE": "Diğer YouTube sayfaları", "HASHTAGS": "Hashtag",
              "SHORTS_CONTENT_LINKS": "Short'taki bağlantı (ilgili video)", "NO_LINK_EMBEDDED": "Yerleştirilmiş oynatıcı",
              "ANNOTATION": "Kartlar", "CAMPAIGN_CARD": "Kampanya kartı", "ADVERTISING": "Reklam",
              "PROMOTED": "YouTube tanıtımı", "SOUND_PAGE": "Ses sayfası", "VIDEO_REMIXES": "Remix",
              "PRODUCT_PAGE": "Ürün sayfası", "LIVE_REDIRECT": "Canlı yayın yönlendirmesi"}
KIND_TR = {"doc": "belgesel", "short": "Short"}


class ApiError(Exception):
    def __init__(self, status: int, reason: str, message: str):
        super().__init__(f"HTTP {status} {reason}: {message}")
        self.status, self.reason, self.message = status, reason, message


def explain(e: ApiError, api_name: str) -> str:
    """Hata için yapılacak iş (Türkçe, Actions özetinde gösterilir)."""
    text = f"{e.reason} {e.message}"
    if re.search(r"accessNotConfigured|has not been used|is disabled|SERVICE_DISABLED", text):
        return (f"{api_name} Google Cloud projesinde kapalı: Google Cloud Console > APIs & Services > Library > "
                f"'{api_name}' > Enable. Açtıktan birkaç dakika sonra workflow'u yeniden çalıştır.")
    if re.search(r"quota|rateLimit", text, re.I):           # kota hatası da HTTP 403 döner: izinden önce
        return f"{api_name} günlük kotası doldu; yarın yeniden denenir."
    if re.search(r"insufficient|ACCESS_TOKEN_SCOPE|forbidden", text, re.I) or e.status in (401, 403):
        return (f"Token'ın izni {api_name} için yetmiyor. Bilgisayarda güncel get_yt_token.py ile yeni token al, "
                "GitHub'da YT_REFRESH_TOKEN secret'ını güncelle.")
    return f"{api_name} hatası: {e}"[:300]


# --------------------------------------------------------------------------- #
# Gerçek istemciler (testlerde aynı yöntemleri taşıyan sahte nesne kullanılır)
# --------------------------------------------------------------------------- #
class YouTubeApis:
    def __init__(self, creds):
        from googleapiclient.discovery import build

        self.creds = creds
        self._analytics = build("youtubeAnalytics", "v2", credentials=creds, cache_discovery=False)
        self._data = build("youtube", "v3", credentials=creds, cache_discovery=False)
        self._reporting = None

    @staticmethod
    def _run(req) -> dict:
        from googleapiclient.errors import HttpError

        try:
            return req.execute(num_retries=2)
        except HttpError as e:
            reason = ""
            try:
                err = json.loads(e.content.decode("utf-8", "replace")).get("error", {})
                reason = ((err.get("errors") or [{}])[0].get("reason") or err.get("status") or "")
                msg = err.get("message") or str(e)
            except (ValueError, AttributeError):
                msg = str(e)
            raise ApiError(int(getattr(e.resp, "status", 0) or 0), str(reason), " ".join(str(msg).split())[:400]) from e

    def query(self, **params) -> dict:
        params = {k: (",".join(v) if isinstance(v, (list, tuple)) else v) for k, v in params.items()}
        return self._run(self._analytics.reports().query(ids="channel==MINE", **params))

    def videos(self, ids: list[str]) -> list[dict]:
        out: list[dict] = []
        for i in range(0, len(ids), 50):
            res = self._run(self._data.videos().list(part="snippet,status,contentDetails,statistics",
                                                     id=",".join(ids[i:i + 50])))
            out += res.get("items") or []
        return out

    def scopes(self) -> set[str]:
        import requests

        try:
            r = requests.get("https://oauth2.googleapis.com/tokeninfo", params={"access_token": self.creds.token},
                             timeout=15)
            return set((r.json().get("scope") or "").split()) if r.status_code == 200 else set()
        except (requests.RequestException, ValueError):
            return set()

    def _rep(self):
        if self._reporting is None:
            from googleapiclient.discovery import build

            self._reporting = build("youtubereporting", "v1", credentials=self.creds, cache_discovery=False)
        return self._reporting

    def report_types(self) -> list[str]:
        res = self._run(self._rep().reportTypes().list(pageSize=200))
        return [t.get("id", "") for t in res.get("reportTypes") or []]

    def jobs(self) -> list[dict]:
        return self._run(self._rep().jobs().list(pageSize=200)).get("jobs") or []

    def create_job(self, type_id: str) -> dict:
        return self._run(self._rep().jobs().create(body={"reportTypeId": type_id, "name": "vdr-reach"}))

    def reports(self, job_id: str) -> list[dict]:
        out, token = [], None
        for _ in range(10):
            res = self._run(self._rep().jobs().reports().list(jobId=job_id, pageSize=100,
                                                               **({"pageToken": token} if token else {})))
            out += res.get("reports") or []
            token = res.get("nextPageToken")
            if not token:
                break
        return out

    def download(self, url: str) -> str:
        import requests
        from google.auth.transport.requests import Request

        if not self.creds.valid:
            self.creds.refresh(Request())
        r = requests.get(url, headers={"Authorization": f"Bearer {self.creds.token}"}, timeout=120)
        if r.status_code != 200:
            raise ApiError(r.status_code, "download", r.text[:200])
        return r.content.decode("utf-8-sig", "replace")


# --------------------------------------------------------------------------- #
# Yardımcılar
# --------------------------------------------------------------------------- #
def iso_duration(s: str) -> int:
    """'PT10M5S' -> 605."""
    m = re.fullmatch(r"P(?:(\d+)D)?T?(?:(\d+)H)?(?:(\d+)M)?(?:(\d+)S)?", s or "")
    if not m:
        return 0
    d, h, mi, se = (int(x or 0) for x in m.groups())
    return d * 86400 + h * 3600 + mi * 60 + se


def pt_day(ts: str) -> date | None:
    try:
        dt = datetime.fromisoformat(str(ts).replace("Z", "+00:00"))
    except ValueError:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(PT).date()


def rows_of(resp: dict) -> list[dict]:
    heads = [h.get("name") for h in resp.get("columnHeaders") or []]
    return [dict(zip(heads, r)) for r in resp.get("rows") or []]


def ctr_pct(v: Any) -> float | None:
    """Tıklama oranı yüzde olarak. API'nin birimi belgelenmiş değil: 1'den büyükse yüzde, değilse oran sayılır
    (yeni bir kanalda %1'in altında TO nadir; böyle bir değer rapor tablosunda göze batar)."""
    try:
        x = float(v)
    except (TypeError, ValueError):
        return None
    return round(x if x > 1 else x * 100, 2)


def interp(curve: list[tuple[float, float]], x: float) -> float | None:
    if not curve or x <= 0:
        return None
    pts = sorted(curve)
    if x <= pts[0][0]:
        return pts[0][1]
    for (x0, y0), (x1, y1) in zip(pts, pts[1:]):
        if x0 <= x <= x1:
            return y0 + (y1 - y0) * (x - x0) / max(1e-9, x1 - x0)
    return pts[-1][1] if x <= 1.0 else None


def _entries() -> list[dict]:
    """Yüklenmiş belgeseller ve Short'lar (hafızadan)."""
    out = []
    for e in history.load():
        if e.get("video_id"):
            out.append({"vid": e["video_id"], "kind": "doc", "entry": e})
        if e.get("short_video_id"):
            out.append({"vid": e["short_video_id"], "kind": "short", "entry": e})
    return out


# --------------------------------------------------------------------------- #
class Collector:
    def __init__(self, api, store: dict, today: date | None = None):
        self.api = api
        self.store = store
        self.today = today or datetime.now(PT).date()
        self.last = self.today - timedelta(days=config.ANALYTICS_LAG_DAYS)   # son güvenilir gün
        self.reach_api: bool | None = None
        self.notes: list[str] = []
        self.errors: list[str] = []
        self.calls = 0

    # ----------------------------- sorgular ------------------------------ #
    def _q(self, **params) -> list[dict]:
        self.calls += 1
        return rows_of(self.api.query(**params))

    def _window(self, vid: str, start: date, end: date) -> dict:
        row = (self._q(metrics=CORE, filters=f"video=={vid}", startDate=start.isoformat(),
                       endDate=end.isoformat()) or [{}])[0]
        out: dict[str, Any] = {k: row.get(k, 0) for k in CORE}
        out.update(start=start.isoformat(), end=end.isoformat())
        if self.reach_api:
            r = (self._q(metrics=REACH, filters=f"video=={vid}", startDate=start.isoformat(),
                         endDate=end.isoformat()) or [{}])[0]
            out["impressions"] = int(r.get(REACH[0]) or 0)
            out["ctr"] = ctr_pct(r.get(REACH[1])) if out["impressions"] else None
            out["reach_src"] = "analytics"
        return out

    def _retention(self, vid: str, start: date, end: date, duration_s: int) -> dict:
        rows = self._q(metrics=("audienceWatchRatio", "relativeRetentionPerformance"),
                       dimensions="elapsedVideoTimeRatio", filters=f"video=={vid}",
                       startDate=start.isoformat(), endDate=end.isoformat())
        curve = [(float(r["elapsedVideoTimeRatio"]), float(r["audienceWatchRatio"])) for r in rows
                 if r.get("elapsedVideoTimeRatio") is not None and r.get("audienceWatchRatio") is not None]
        if not curve:
            return {}
        out: dict[str, Any] = {"end": end.isoformat()}
        if duration_s:
            for sec in (30, 60):
                v = interp(curve, sec / duration_s)
                out[f"r{sec}"] = round(100 * v, 1) if v is not None else None
        mid = interp(curve, 0.5)
        out["r_half"] = round(100 * mid, 1) if mid is not None else None
        step = 1 / RETENTION_POINTS
        out["curve"] = [[round(k * step, 2), round(interp(curve, k * step) or 0, 3)]
                        for k in range(1, RETENTION_POINTS + 1)]
        rel = [float(r["relativeRetentionPerformance"]) for r in rows if r.get("relativeRetentionPerformance") is not None]
        if rel:
            out["relative"] = round(statistics.mean(rel), 3)      # 0,5 = benzer uzunluktaki videoların ortası
        return out

    def _traffic(self, vid: str, start: date, end: date) -> dict:
        rows = self._q(metrics=("views", "estimatedMinutesWatched"), dimensions="insightTrafficSourceType",
                       filters=f"video=={vid}", startDate=start.isoformat(), endDate=end.isoformat())
        return {str(r.get("insightTrafficSourceType")): int(r.get("views") or 0) for r in rows if r.get("views")}

    def probe_reach(self, items: list[dict]) -> bool | None:
        """Analytics API gösterim ölçülerini kabul ediyor mu? (Belgelenmemiş olabilir: bir sorguyla denenir.)"""
        ready = [it for it in items if it["published"] <= self.last]
        if not ready:
            return None
        it = max(ready, key=lambda x: x["published"])
        try:
            self._q(metrics=REACH, filters=f"video=={it['vid']}", startDate=it["published"].isoformat(),
                    endDate=self.last.isoformat())
            log.info("Gösterim ve tıklama oranı YouTube Analytics API'den okunuyor.")
            return True
        except ApiError as e:
            log.info("YouTube Analytics API gösterim ölçülerini kabul etmedi (%s); toplu rapor denenecek.",
                     str(e)[:200])
            return False

    # ----------------------------- videolar ------------------------------ #
    def items(self) -> list[dict]:
        found = _entries()
        if not found:
            return []
        info = {v["id"]: v for v in self.api.videos([f["vid"] for f in found])}
        gone = self.store.setdefault("gone", {})
        out = []
        for f in found:
            v = info.get(f["vid"])
            if v is None:
                # Silinmiş video: yalnızca ilk görüldüğü çalışmada not düşülür. Kimlik her çalışmada yine sorulur
                # (50 videoda 1 kota birimi); video geri gelirse listeden çıkar ve normal izlenir.
                if f["vid"] not in gone:
                    gone[f["vid"]] = {"kind": f["kind"], "topic_id": f["entry"].get("topic_id", ""),
                                      "since": self.today.isoformat()}
                    self.notes.append(f"Video bulunamadı, silinmiş sayıldı ({KIND_TR.get(f['kind'], f['kind'])}, "
                                      f"{f['entry'].get('topic_id') or '-'}): {f['vid']}. Bundan sonra not düşülmez.")
                continue
            gone.pop(f["vid"], None)
            privacy = (v.get("status") or {}).get("privacyStatus")
            pub = pt_day((v.get("snippet") or {}).get("publishedAt", ""))
            if privacy != "public" or pub is None:
                continue                      # private/zamanlanmış Short: henüz izleyici yok
            e = f["entry"]
            out.append({**f, "published": pub, "title": (v.get("snippet") or {}).get("title", ""),
                        "duration_s": iso_duration((v.get("contentDetails") or {}).get("duration", "")),
                        "views_now": int((v.get("statistics") or {}).get("viewCount") or 0),
                        "topic_id": e.get("topic_id", ""), "collection": e.get("collection_id") or e.get("collection", ""),
                        "structure": e.get("structure", ""), "documents": len(e.get("documents") or []),
                        "topic_score": (e.get("topic_score") or {}).get("total"), "case_no": e.get("case_no"),
                        "parent": e.get("video_id") if f["kind"] == "short" else ""})
        return out

    def collect(self) -> None:
        items = self.items()
        videos = self.store.setdefault("videos", {})
        if not items:
            self.notes.append("Henüz yayında video yok.")
            return
        self.reach_api = self.probe_reach(items)
        for it in items:
            rec = videos.setdefault(it["vid"], {})
            rec.update({k: it[k] for k in ("kind", "title", "duration_s", "views_now", "topic_id", "collection",
                                           "structure", "documents", "topic_score", "case_no", "parent")},
                       published=it["published"].isoformat(), views_now_at=self.today.isoformat())
            try:
                self._update(it, rec)
            except ApiError as e:
                if e.reason in ("accessNotConfigured", "SERVICE_DISABLED") or e.status in (401, 403):
                    raise                      # tüm videolar için aynı (kapalı API, izin, kota): rapora yazılır
                self.errors.append(f"{it['vid']}: {e}"[:300])
                log.warning("Analitik okunamadı (%s): %s", it["vid"], e)
        if self.reach_api is False and config.ANALYTICS_REACH_FALLBACK:
            self.reporting_reach()
        self.apply_reach()

    def _update(self, it: dict, rec: dict) -> None:
        pub = it["published"]
        for name, days in WINDOWS:
            end = pub + timedelta(days=days - 1)
            if end <= self.last and not (rec.get(name) or {}).get("final"):
                rec[name] = {**self._window(it["vid"], pub, end), "final": True}
        age = (self.today - pub).days
        if pub <= self.last and age <= config.ANALYTICS_LIVE_DAYS:
            rec["so_far"] = self._window(it["vid"], pub, self.last)
            if it["kind"] == "doc":
                ret = self._retention(it["vid"], pub, self.last, it["duration_s"])
                if ret:
                    rec["retention"] = ret
                rec["traffic"] = self._traffic(it["vid"], pub, self.last)

    # ------------------ gösterim/TO: toplu rapor (yedek) ------------------ #
    def reporting_reach(self) -> None:
        st = self.store.setdefault("reporting", {})
        scopes = self.api.scopes()
        if scopes and S_ANALYTICS not in scopes:
            self.notes.append("Gösterim ve tıklama oranı yok: YouTube Analytics API bu ölçüleri vermiyor, toplu rapor "
                              "(Reporting API) için token'da 'yt-analytics.readonly' izni yok. Bilgisayarda güncel "
                              "get_yt_token.py ile bir kez yeni token al ve YT_REFRESH_TOKEN secret'ını güncelle.")
            return
        try:
            job = st.get("job_id")
            if not job:
                job = self._ensure_job(st)
                if not job:
                    return
            known = set(st.get("done") or [])
            reports = [r for r in self.api.reports(job) if r.get("id") and r.get("id") not in known]
            n = 0
            for r in sorted(reports, key=lambda x: (x.get("startTime", ""), x.get("createTime", ""))):
                n += self.ingest_reach_csv(self.api.download(r["downloadUrl"]))
                known.add(r["id"])
            st["done"] = sorted(known)[-500:]
            if reports:
                log.info("Toplu gösterim raporu: %d yeni rapor, %d satır.", len(reports), n)
            elif not self.store.get("reach"):
                self.notes.append(f"Toplu gösterim raporu kuruldu ({st.get('since', '-')}); ilk rapor YouTube'dan "
                                  "henüz gelmedi (kurulumdan ~2 gün sonra).")
        except ApiError as e:
            self.notes.append("Toplu gösterim raporu okunamadı: " + explain(e, "YouTube Reporting API"))
            log.warning("Toplu gösterim raporu okunamadı: %s", e)

    def _ensure_job(self, st: dict) -> str | None:
        jobs = [j for j in self.api.jobs() if str(j.get("reportTypeId", "")).startswith("channel_reach")]
        if jobs:
            job = jobs[0]
        else:
            types = self.api.report_types()
            pick = REACH_TYPE if REACH_TYPE in types else next((t for t in types if t.startswith("channel_reach")), "")
            if not pick:
                self.notes.append("Toplu raporlarda gösterim raporu türü yok (mevcut: "
                                  + ", ".join(t for t in types if t.startswith("channel_"))[:200] + ").")
                return None
            job = self.api.create_job(pick)
            self.notes.append(f"Toplu gösterim raporu ({pick}) kuruldu; YouTube ilk raporu ~2 gün içinde üretir. "
                              "Gösterim verisi kurulum gününden itibaren gelir.")
        st.update(job_id=job.get("id"), type=job.get("reportTypeId"),
                  since=st.get("since") or self.today.isoformat())
        return st["job_id"]

    def ingest_reach_csv(self, text: str) -> int:
        """Günlük satırlar (ülke, abone durumu ... kırılımlı) video ve gün başına toplanır. Aynı gün için sonradan gelen
        düzeltilmiş rapor öncekinin yerine geçer."""
        reader = csv.DictReader(io.StringIO(text))
        heads = reader.fieldnames or []
        imp_col = next((h for h in heads if "impressions" in h and "ctr" not in h), None)
        ctr_col = next((h for h in heads if "ctr" in h), None)
        if not (imp_col and ctr_col and "video_id" in heads and "date" in heads):
            log.warning("Toplu gösterim raporunun sütunları beklenenden farklı: %s", ", ".join(heads)[:300])
            return 0
        agg: dict[tuple[str, str], list[float]] = {}
        n = 0
        for row in reader:
            try:
                imp = float(row[imp_col] or 0)
                ctr = float(row[ctr_col] or 0)
            except ValueError:
                continue
            d = str(row["date"])
            d = f"{d[:4]}-{d[4:6]}-{d[6:8]}" if re.fullmatch(r"\d{8}", d) else d[:10]
            a = agg.setdefault((row["video_id"], d), [0.0, 0.0])
            a[0] += imp
            a[1] += imp * (ctr if ctr <= 1 else ctr / 100)
            n += 1
        reach = self.store.setdefault("reach", {})
        for (vid, d), (imp, clicks) in agg.items():
            reach.setdefault(vid, {})[d] = [int(imp), round(clicks, 1)]
        return n

    def apply_reach(self) -> None:
        """Toplu rapordaki günlük gösterimleri pencerelere yazar (yalnızca pencerede veri olan günler sayılır)."""
        reach = self.store.get("reach") or {}
        for vid, rec in (self.store.get("videos") or {}).items():
            days = reach.get(vid)
            if not days:
                continue
            for name in ("d7", "d28", "so_far"):
                w = rec.get(name)
                if not w or w.get("reach_src") == "analytics":
                    continue
                sel = [v for d, v in days.items() if w["start"] <= d <= w["end"]]
                if not sel:
                    continue
                imp = sum(v[0] for v in sel)
                w.update(impressions=imp, ctr=round(100 * sum(v[1] for v in sel) / imp, 2) if imp else None,
                         reach_days=len(sel), reach_src="reporting")


# --------------------------------------------------------------------------- #
# Rapor
# --------------------------------------------------------------------------- #
def _n(v: Any) -> str:
    return "–" if v in (None, "") else f"{int(v):,}".replace(",", ".")


def _pct(v: Any, digits: int = 0) -> str:
    return "–" if v in (None, "") else (f"{float(v):.{digits}f}".replace(".", ",") + " %")


def _mmss(v: Any) -> str:
    if v in (None, ""):
        return "–"
    m, s = divmod(int(round(float(v))), 60)
    return f"{m}:{s:02d}"


def _ctr(w: dict | None, days: int | None = None) -> tuple[str, str]:
    """(gösterim, TO). Toplu rapor pencerenin tüm günlerini kapsamıyorsa '–' (eksik veri yanıltır)."""
    if not w or w.get("impressions") is None:
        return "–", "–"
    if days and w.get("reach_src") == "reporting" and w.get("reach_days", 0) < days:
        return "–", "–"
    return _n(w["impressions"]), _pct(w.get("ctr"), 1)


def _short_title(t: str, n: int = 48) -> str:
    t = " ".join((t or "").split()).replace("|", "/")
    return t if len(t) <= n else t[:n - 1].rsplit(" ", 1)[0].rstrip(" ,;:–-") + "…"


def _collection_name(cid: str) -> str:
    return next((c["name"] for c in config.COLLECTIONS if c["id"] == cid), cid or "–")


def _group_rows(docs: list[dict], key, label: str) -> list[str]:
    groups: dict[str, list[dict]] = {}
    for r in docs:
        groups.setdefault(key(r), []).append(r)
    out = [f"| {label} | Video | 7 gün izlenme (ortanca) | TO | Ort. izlenme % | 30. sn'de izleyen |",
           "|---|---|---|---|---|---|"]
    for g, rs in sorted(groups.items(), key=lambda kv: -len(kv[1])):
        views = [r["d7"].get("views", 0) for r in rs]
        imp = sum((r["d7"].get("impressions") or 0) for r in rs if r["d7"].get("ctr") is not None)
        clicks = sum((r["d7"].get("impressions") or 0) * (r["d7"].get("ctr") or 0) / 100 for r in rs
                     if r["d7"].get("ctr") is not None)
        avg = [r["d7"].get("averageViewPercentage") for r in rs if r["d7"].get("averageViewPercentage") is not None]
        r30 = [r["retention"]["r30"] for r in rs if (r.get("retention") or {}).get("r30") is not None]
        out.append(f"| {g} | {len(rs)} | {_n(statistics.median(views))} | "
                   f"{_pct(100 * clicks / imp, 1) if imp else '–'} | {_pct(statistics.mean(avg)) if avg else '–'} | "
                   f"{_pct(statistics.mean(r30)) if r30 else '–'} |")
    return out


def report_md(store: dict, notes: list[str], last: date, updated: str, advice_lines: list[str] | None = None,
              learn_lines: list[str] | None = None) -> str:
    vids = store.get("videos") or {}
    gone = store.get("gone") or {}
    docs = sorted((dict(v, id=k) for k, v in vids.items() if v.get("kind") == "doc"),
                  key=lambda r: r.get("published", ""), reverse=True)
    shorts = sorted((dict(v, id=k) for k, v in vids.items() if v.get("kind") == "short"),
                    key=lambda r: r.get("published", ""), reverse=True)
    src = {"analytics": "YouTube Analytics API", "reporting": "toplu rapor (Reporting API)"}
    reach_srcs = {w.get("reach_src") for r in docs + shorts for w in (r.get("d7"), r.get("so_far")) if w}
    lines = ["# Kanal analitiği", "",
             f"Güncellendi: {updated}. YouTube verisi {last.strftime('%d.%m.%Y')} tarihine kadar (Pasifik günü; "
             "YouTube ~2-3 gün gecikmeli verir). \"Şu an\" sütunu yayındaki anlık sayaçtır.",
             f"Gösterim/TO kaynağı: {', '.join(src[s] for s in sorted(reach_srcs - {None})) or 'yok'}.", ""]
    for n in notes:
        lines.append(f"> {n}")
    if notes:
        lines.append("")
    lines += list(advice_lines or [])
    lines += ["## Belgeseller", "",
              "| Yayın | Başlık | Süre | Yapı | 7 gün izlenme | Gösterim (7 g) | TO (7 g) | Ort. izlenme % (7 g) | "
              "Ort. süre (7 g) | 30. sn'de izleyen | Yarıda izleyen | 28 gün izlenme | Şu an | Abone +/- |",
              "|---|---|---|---|---|---|---|---|---|---|---|---|---|---|"]
    for r in docs:
        d7, d28, sf, ret = r.get("d7") or {}, r.get("d28") or {}, r.get("so_far") or {}, r.get("retention") or {}
        imp, ctr = _ctr(d7, 7) if d7 else _ctr(sf)
        views = _n(d7.get("views")) if d7 else (_n(sf.get("views")) + " *" if sf else "–")
        w = d7 or sf
        lines.append(
            f"| {r['published'][8:10]}.{r['published'][5:7]}. | [{_short_title(r.get('title', ''))}](https://youtu.be/{r['id']})"
            f"{' (silindi)' if r['id'] in gone else ''} | {_mmss(r.get('duration_s'))} | "
            f"{r.get('structure') or '–'} | {views} | "
            f"{imp} | {ctr} | {_pct(w.get('averageViewPercentage'))} | {_mmss(w.get('averageViewDuration'))} | "
            f"{_pct(ret.get('r30'))} | {_pct(ret.get('r_half'))} | {_n(d28.get('views')) if d28 else '–'} | "
            f"{_n(r.get('views_now'))} | +{_n(sf.get('subscribersGained') or 0)}/-{_n(sf.get('subscribersLost') or 0)} |")
    if any(not r.get("d7") for r in docs + shorts):
        lines.append("")
        lines.append("\\* 7 gün dolmadı: yayından bugüne kadarki sayı. TO ve izlenme yüzdesi de bugüne kadar.")
    if shorts:
        lines += ["", "## Shorts", "", "| Yayın | Başlık | 7 gün izlenme | Ort. izlenme % (7 g) | 28 gün izlenme | Şu an |",
                  "|---|---|---|---|---|---|"]
        for r in shorts:
            d7, d28, sf = r.get("d7") or {}, r.get("d28") or {}, r.get("so_far") or {}
            lines.append(f"| {r['published'][8:10]}.{r['published'][5:7]}. | [{_short_title(r.get('title', ''))}]"
                         f"(https://youtu.be/{r['id']}){' (silindi)' if r['id'] in gone else ''} | "
                         f"{_n(d7.get('views')) if d7 else (_n(sf.get('views')) + ' *' if sf else '–')} | "
                         f"{_pct((d7 or sf).get('averageViewPercentage'))} | {_n(d28.get('views')) if d28 else '–'} | "
                         f"{_n(r.get('views_now'))} |")
    final = [r for r in docs if (r.get("d7") or {}).get("final")]
    lines += ["", "## Karşılaştırma (yalnızca gözlem)", "",
              f"7 günü dolmuş belgesel: {len(final)}. Bu tablolar gözlemdir; bot kendi ayarlarını yalnızca "
              "\"Botun öğrendikleri\" bölümündeki kurallarla ve en erken "
              f"{config.LEARNING_MIN_VIDEOS} belgeselden sonra değiştirir. "
              "Az videoyla tek bir şanslı video ortalamayı belirler: aradaki farklar şimdilik ipucu, sonuç değil.", ""]
    if final:
        lines += _group_rows(final, lambda r: r.get("structure") or "–", "Yapı") + [""]
        lines += _group_rows(final, lambda r: _collection_name(r.get("collection", "")), "Seri") + [""]
        lines += _group_rows(final, lambda r: "belgeli" if r.get("documents") else "yalnızca Wikipedia",
                             "Birincil kaynak") + [""]
    recent = [r for r in docs if r.get("traffic")][:5]
    if recent:
        lines += ["## Trafik kaynakları (bugüne kadar, son 5 belgesel)", "", "| Başlık | İlk 3 kaynak |", "|---|---|"]
        for r in recent:
            tot = sum(r["traffic"].values()) or 1
            top = sorted(r["traffic"].items(), key=lambda kv: -kv[1])[:3]
            lines.append(f"| {_short_title(r.get('title', ''), 40)} | " +
                         ", ".join(f"{SOURCES_TR.get(k, k)} {round(100 * v / tot)} %" for k, v in top) + " |")
        lines.append("")
    lines += list(learn_lines or [])
    if gone:
        lines += [f"_Silinmiş sayılan {len(gone)} video takip edilmiyor: " +
                  ", ".join(f"{KIND_TR.get(g.get('kind'), g.get('kind') or '?')} {vid}"
                            for vid, g in sorted(gone.items())) + "._", ""]
    return "\n".join(lines).rstrip() + "\n"


# --------------------------------------------------------------------------- #
def load_store() -> dict:
    try:
        data = json.loads(config.ANALYTICS_FILE.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def save_store(store: dict) -> None:
    config.DATA_DIR.mkdir(parents=True, exist_ok=True)
    config.ANALYTICS_FILE.write_text(json.dumps(store, ensure_ascii=False, indent=1), encoding="utf-8")


def credentials():
    """Token, yükleyicideki gibi kapsam belirtmeden yenilenir: hangi izinlerle alındıysa onlarla."""
    from google.auth.transport.requests import Request

    from src.youtube_check import _credentials

    creds = _credentials()
    creds.refresh(Request())
    return creds


def run(api=None, today: date | None = None) -> tuple[bool, str]:
    """(başarılı mı, rapor). Veri dosyası ve rapor data/ altına yazılır."""
    store = load_store()
    if api is None:
        if not (config.YT_CLIENT_ID and config.YT_CLIENT_SECRET and config.YT_REFRESH_TOKEN):
            return False, "YT_CLIENT_ID / YT_CLIENT_SECRET / YT_REFRESH_TOKEN eksik.\n"
        try:
            api = YouTubeApis(credentials())
        except Exception as e:  # noqa: BLE001 - token sorunu: rapor yerine okunur hata
            return False, f"YouTube token yenilenemedi: {str(e)[:300]}\n"
    col = Collector(api, store, today)
    ok = True
    try:
        col.collect()
    except ApiError as e:
        ok = False
        col.notes.insert(0, explain(e, "YouTube Analytics API"))
        log.error("Analitik okunamadı: %s", e)
    if col.errors:
        col.notes.append(f"{len(col.errors)} video okunamadı: " + "; ".join(col.errors[:3]))
    updated = datetime.now(ZoneInfo(config.PUBLISH_TZ)).strftime("%d.%m.%Y %H:%M")
    store["updated"] = updated
    store["data_until"] = col.last.isoformat()
    try:   # öğrenen ayarlar (src/learning.py): analitik raporunu asla durdurmaz
        learned = learning.review(store, today=col.today)
        learning.save(learned)
        learn_lines, advice_lines = learning.report_lines(learned), learning.advice(store)
    except Exception as e:  # noqa: BLE001
        log.warning("Öğrenen ayarlar güncellenemedi: %s", str(e)[:300])
        learn_lines, advice_lines = ["## Botun öğrendikleri", "", f"Güncellenemedi: {str(e)[:200]}", ""], []
    md = report_md(store, col.notes, col.last, updated, advice_lines, learn_lines)
    save_store(store)
    config.ANALYTICS_REPORT.write_text(md, encoding="utf-8")
    for r in sorted((store.get("videos") or {}).items(), key=lambda kv: kv[1].get("published", ""))[-6:]:
        v = r[1]
        w = v.get("d7") or v.get("so_far") or {}
        log.info("Analitik: %s %s | %s izlenme%s | TO %s | ort. izlenme %s", v.get("published"), v.get("kind"),
                 w.get("views", "-"), "" if v.get("d7") else " (bugüne kadar)", w.get("ctr", "-"),
                 w.get("averageViewPercentage", "-"))
    log.info("Analitik bitti: %d video, %d sorgu.", len(store.get("videos") or {}), col.calls)
    return ok, md
