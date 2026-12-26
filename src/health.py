"""Sağlık alarmı: hiçbir şey çökmeden kalitenin düştüğü durumları yakalar (16.12.2026).

Örnek: 16.12.2026'da NVIDIA hakemleri yanıt vermedi, hakem işleri Gemini 3.5 Flash'a düştü, ana yazarın
ücretsiz günlük 20 isteği bitti; senaryoyu son çare yazar uzattı ve video 7:49'da kaldı. Çalışma "başarılı"
göründüğü için GitHub e-posta göndermedi. Bu modül böyle durumları sahibine bildirir.

Akış:
  * main.py her denemenin sonucunu output/run_result.json'a yazar (record_run). Aynı iş içindeki ikinci
    deneme "atlandı" diyerek birinci denemenin sonucunu silmez.
  * İş bitince workflow `python -m src.health` çalıştırır (adım her durumda çalışır, işi düşürmez):
      - atlanan (o gün zaten yüklendi), bekletilen (zayıf senaryo), yalnızca senaryo yazan (üretimden bir gün
        önce) ve deneme (dry-run) çalışmaları sayılmaz;
      - yüklenen video ya da başarısız üretim data/health.json'a bir kayıt olarak eklenir;
      - son iki kaydın ikisinde de sorun varsa depoda "Sağlık alarmı" issue'su açılır (sahibi etiketlenir,
        telefona bildirim gelir); alarm zaten açıksa en çok 12 saatte bir yorum eklenir;
      - son kayıt sorunsuzsa açık alarm bir notla kapanır.
  * Sorun sayılanlar: üretim hatası; süre alt sınırın altında; senaryonun en az yarısını son çare yazar
    yazdı; kalite kapısı videoyu gizli yükledi; yükleme sonrası adımlardan biri hata verdi.

Hata metinleri issue'ya yazılmaz (depo herkese açık, hata metninde adres/anahtar parçası olabilir); issue
yalnızca sabit sorun adlarını ve çalışma kaydının bağlantısını içerir. Kayıtlardaki gizli değerler GitHub'da
maskelenir. Bu modül yalnızca standart kütüphaneyi kullanır: kurulum adımı başarısız olsa da çalışır.
"""
from __future__ import annotations

import json
import logging
import os
import sys
import urllib.error
import urllib.request
from datetime import datetime, timedelta, timezone
from typing import Any

from src import config

log = logging.getLogger("makrokontext.health")

RESULT_FILE = config.OUTPUT_DIR / "run_result.json"
HEALTH_FILE = config.DATA_DIR / "health.json"
RUNS_FILE = config.DATA_DIR / "runs.json"
KEEP = 40                         # data/health.json ve data/runs.json'da saklanan son kayıt sayısı
WEAK_SHARE = 0.5                  # son çare yazarın payı bu orana ulaşırsa sorun
COMMENT_EVERY_H = 12              # açık alarma en sık bu aralıkla yorum
ISSUE_TITLE = "Sağlık alarmı: üst üste iki üretimde sorun"
ISSUE_PREFIX = "Sağlık alarmı"
COUNTED = {"uploaded", "failed"}  # alarmda sayılan kayıt türleri


# --------------------------------------------------------------------------- #
# main.py tarafı: çalışmanın sonucu
# --------------------------------------------------------------------------- #
def _read_json(path, default):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return default


def record_run(outcome: str, **fields: Any) -> None:
    """Bu denemenin sonucu: skipped | held | scripted | script_failed | produced | uploaded | failed. Hata yükseltmez.

    "skipped" var olan bir sonucun üzerine yazılmaz: birinci deneme yükleyip sonra hata verirse ikinci deneme
    (--skip-if-done) "o gün zaten yüklendi" diye çıkar; asıl sonuç (yüklendi + sorun) korunmalı."""
    try:
        if outcome == "skipped" and RESULT_FILE.exists():
            return
        RESULT_FILE.parent.mkdir(parents=True, exist_ok=True)
        data = {"outcome": outcome, **fields}
        RESULT_FILE.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    except Exception as e:  # noqa: BLE001 - alarm kaydı üretimi asla durdurmaz
        log.warning("Sağlık kaydı yazılamadı: %s", e)


def add_problem(problem: str) -> None:
    """Var olan sonuca bir sorun ekler (yüklemeden sonra hata verildiğinde)."""
    data = _read_json(RESULT_FILE, None)
    if not isinstance(data, dict):
        return
    probs = list(data.get("problems") or [])
    if problem not in probs:
        probs.append(problem)
    record_run(data.get("outcome", "uploaded"), **{**{k: v for k, v in data.items() if k != "outcome"},
                                                    "problems": probs})


def _mmss(seconds: float) -> str:
    m, s = divmod(round(seconds), 60)
    return f"{m}:{s:02d}"


def video_problems(total_s: float | None, writer: dict | None, gated: bool = False) -> list[str]:
    """Yüklenen videonun sorunları (boşsa sağlıklı)."""
    out = []
    if total_s is not None and total_s < config.MIN_TOTAL_S:
        out.append(f"süre {_mmss(total_s)}, alt sınır {_mmss(config.MIN_TOTAL_S)}")
    counts = {str(m): int(n) for m, n in (writer or {}).items() if isinstance(n, (int, float))}
    total = sum(counts.values())
    weak = sum(n for m, n in counts.items() if m in config.WEAK_WRITERS)
    if total and weak / total >= WEAK_SHARE:
        out.append(f"senaryoyu çoğunlukla son çare yazar yazdı ({weak}/{total} bölüm)")
    if gated:
        out.append("kalite kapısı videoyu gizli yükledi, elle inceleme gerekiyor")
    return out


# --------------------------------------------------------------------------- #
# Workflow tarafı: kayıt ve alarm
# --------------------------------------------------------------------------- #
FAIL_REASON = {
    "skipped": "hazırlık adımı başarısız (kurulum ya da plan indirme)",
    "cancelled": "üretim yarıda kaldı (zaman aşımı ya da iptal)",
}


def build_record(result: dict | None, step_outcome: str, run_no: str = "", run_url: str = "",
                 now: datetime | None = None) -> dict | None:
    """Bu çalışmanın kaydı; sayılmayan çalışmalar (atlandı, bekletildi, yalnızca senaryo, deneme) için None."""
    result = result if isinstance(result, dict) else {}
    outcome = result.get("outcome")
    base = {"date": (now or config.now_local()).isoformat(timespec="minutes"), "run": str(run_no),
            "url": run_url}
    if outcome == "uploaded":
        return {**base, "kind": "uploaded", "topic_id": result.get("topic_id", ""),
                "video_id": result.get("video_id", ""), "problems": list(result.get("problems") or [])}
    # önceden yazma başarısızsa video etkilenmez (üretim günü yazılır); GitHub başarısız çalışmayı zaten bildirir
    if step_outcome == "success" or outcome == "script_failed":
        return None
    reason = result.get("reason") if outcome == "failed" else None
    reason = reason or FAIL_REASON.get(step_outcome) or "üretim hata verdi"
    return {**base, "kind": "failed", "topic_id": result.get("topic_id", ""), "video_id": "",
            "problems": [reason]}


def log_run(result: dict | None, step_outcome: str, env: dict, now: datetime | None = None) -> dict:
    """Her çalışmanın sonucu (data/runs.json), video çıkmayanlar dahil: kanal sahibinin paneli başlattığı çalışmanın
    nasıl bittiğini buradan okur. Alarmı etkilemez. outcome: record_run'daki değerler ya da "cancelled"."""
    result = result if isinstance(result, dict) else {}
    outcome = result.get("outcome") or {"cancelled": "cancelled", "success": "unknown"}.get(step_outcome, "failed")
    url = str(env.get("RUN_URL", ""))
    rec = {"run": str(env.get("RUN_NO", "")), "run_id": url.rsplit("/", 1)[-1], "url": url,
           "date": (now or config.now_local()).isoformat(timespec="minutes"), "outcome": outcome,
           "reason": str(result.get("reason") or ""), "topic_id": result.get("topic_id", ""),
           "video_id": result.get("video_id", ""), "problems": list(result.get("problems") or [])}
    items = _read_json(RUNS_FILE, [])
    config.DATA_DIR.mkdir(parents=True, exist_ok=True)
    RUNS_FILE.write_text(json.dumps(append(rec, items if isinstance(items, list) else []), ensure_ascii=False, indent=1),
                         encoding="utf-8")
    return rec


def append(record: dict, items: list[dict]) -> list[dict]:
    return (items + [record])[-KEEP:]


def decide(items: list[dict]) -> str:
    """'alarm' (son iki kaydın ikisinde de sorun) | 'clear' (son kayıt sorunsuz) | 'none'."""
    counted = [r for r in items if r.get("kind") in COUNTED]
    if not counted:
        return "none"
    if not counted[-1].get("problems"):
        return "clear"
    if len(counted) >= 2 and counted[-2].get("problems"):
        return "alarm"
    return "none"


def _when(rec: dict) -> str:
    try:
        return datetime.fromisoformat(rec["date"]).strftime("%d.%m.%Y %H:%M")
    except (KeyError, ValueError):
        return str(rec.get("date", "?"))


def _row(rec: dict) -> str:
    run = f"[#{rec['run']}]({rec['url']})" if rec.get("run") and rec.get("url") else (rec.get("run") or "–")
    vid = rec.get("video_id") or ""
    video = f"[{vid}](https://youtu.be/{vid})" if vid else "–"
    probs = "; ".join(rec.get("problems") or []) or "sorun yok"
    return f"| {_when(rec)} | {run} | {video} | {probs.replace('|', '/')} |"


def issue_body(items: list[dict], owner: str = "") -> str:
    counted = [r for r in items if r.get("kind") in COUNTED][-2:]
    who = f"@{owner} " if owner else ""
    rows = "\n".join(_row(r) for r in counted)
    return (f"{who}Bot üst üste iki üretimde sorun yaşadı. Videolar yayınlanmaya devam ediyor olabilir ama "
            "kalite düşmüş ya da üretim durmuş olabilir (ör. bir modelin kapanması, kota, token süresi).\n\n"
            "| Tarih (Berlin) | Çalışma | Video | Sorun |\n|---|---|---|---|\n"
            f"{rows}\n\n"
            "**Ne yapmalı:** Claude Code'a bu sayfanın bağlantısını gönderip \"sağlık alarmına bak\" demen "
            "yeterli. Ayrıntılar çalışma kayıtlarında.\n\n"
            "_Sonraki sorunsuz üretimde bu alarm kendiliğinden kapanır. Bu sayfayı bot açtı (src/health.py)._")


def comment_body(rec: dict) -> str:
    return ("Sorun sürüyor:\n\n| Tarih (Berlin) | Çalışma | Video | Sorun |\n|---|---|---|---|\n"
            f"{_row(rec)}")


def clear_body(rec: dict) -> str:
    vid = rec.get("video_id") or ""
    video = f" · [video](https://youtu.be/{vid})" if vid else ""
    run = f"[#{rec['run']}]({rec['url']})" if rec.get("url") else f"#{rec.get('run', '?')}"
    return f"Son üretim sorunsuz ({_when(rec)}, {run}{video}). Alarm kapatıldı."


class GitHub:
    """Yalnızca issue işlemleri; GITHUB_TOKEN ile (workflow izni: issues: write)."""

    def __init__(self, repo: str, token: str, api: str = "https://api.github.com"):
        self.repo, self.token, self.api = repo, token, api.rstrip("/")

    def _call(self, method: str, path: str, data: dict | None = None):
        req = urllib.request.Request(
            f"{self.api}/repos/{self.repo}{path}", method=method,
            data=json.dumps(data).encode() if data is not None else None,
            headers={"Authorization": f"Bearer {self.token}", "Accept": "application/vnd.github+json",
                     "X-GitHub-Api-Version": "2022-11-28", "Content-Type": "application/json",
                     "User-Agent": "vor-der-realitaet-health"})
        with urllib.request.urlopen(req, timeout=30) as resp:
            body = resp.read()
        return json.loads(body) if body else None

    def open_alarm(self) -> dict | None:
        for it in self._call("GET", "/issues?state=open&per_page=100") or []:
            if "pull_request" not in it and str(it.get("title", "")).startswith(ISSUE_PREFIX):
                return it
        return None

    def create(self, title: str, body: str) -> dict:
        return self._call("POST", "/issues", {"title": title, "body": body})

    def comment(self, number: int, body: str) -> None:
        self._call("POST", f"/issues/{number}/comments", {"body": body})

    def close(self, number: int) -> None:
        self._call("PATCH", f"/issues/{number}", {"state": "closed", "state_reason": "completed"})


def notify(items: list[dict], gh: GitHub | None, owner: str = "", now: datetime | None = None) -> str:
    """Karara göre issue aç / yorum ekle / kapat. Yapılan işi döndürür (log ve test için)."""
    verdict = decide(items)
    if verdict == "none":
        return "none"
    if gh is None:
        return f"{verdict} (GitHub bağlantısı yok)"
    last = [r for r in items if r.get("kind") in COUNTED][-1]
    issue = gh.open_alarm()
    if verdict == "clear":
        if not issue:
            return "clear"
        gh.comment(issue["number"], clear_body(last))
        gh.close(issue["number"])
        return f"closed #{issue['number']}"
    if not issue:
        made = gh.create(ISSUE_TITLE, issue_body(items, owner))
        return f"opened #{(made or {}).get('number', '?')}"
    try:
        updated = datetime.fromisoformat(str(issue.get("updated_at", "")).replace("Z", "+00:00"))
    except ValueError:
        updated = None
    now = now or datetime.now(timezone.utc)
    if updated and now - updated < timedelta(hours=COMMENT_EVERY_H):
        return f"open #{issue['number']} (yorum yok: son güncelleme {COMMENT_EVERY_H} saatten yeni)"
    gh.comment(issue["number"], comment_body(last))
    return f"commented #{issue['number']}"


def run(env: dict | None = None) -> int:
    env = os.environ if env is None else env
    result = _read_json(RESULT_FILE, None)
    try:
        log_run(result, env.get("PRODUCE_OUTCOME", "") or "success", env)
    except (OSError, TypeError, ValueError) as e:       # panel bilgisi: alarmı engellemez
        log.warning("Çalışma sonucu yazılamadı: %s", e)
    if str(env.get("DRY_RUN", "")).lower() == "true":
        log.info("Sağlık kontrolü: deneme çalışması (dry-run), sayılmaz.")
        return 0
    rec = build_record(result, env.get("PRODUCE_OUTCOME", "") or "success", env.get("RUN_NO", ""),
                       env.get("RUN_URL", ""))
    if rec is None:
        log.info("Sağlık kontrolü: bu çalışma sayılmaz (%s).", (result or {}).get("outcome", "sonuç yok"))
        return 0
    items = _read_json(HEALTH_FILE, [])
    items = append(rec, items if isinstance(items, list) else [])
    config.DATA_DIR.mkdir(parents=True, exist_ok=True)
    HEALTH_FILE.write_text(json.dumps(items, ensure_ascii=False, indent=2), encoding="utf-8")
    log.info("Sağlık kaydı: %s %s", rec["kind"], "; ".join(rec["problems"]) or "sorun yok")
    token, repo = env.get("GH_TOKEN", ""), env.get("GITHUB_REPOSITORY", "")
    gh = GitHub(repo, token) if token and repo else None
    try:
        done = notify(items, gh, env.get("GITHUB_REPOSITORY_OWNER", ""))
    except (urllib.error.URLError, OSError, ValueError) as e:
        log.warning("Sağlık alarmı GitHub'a yazılamadı: %s", e)
        print(f"::warning title=Sağlık alarmı yazılamadı::{e}", flush=True)
        return 0
    log.info("Sağlık alarmı: %s", done)
    if done.startswith(("opened", "commented")):
        print(f"::warning title=Sağlık alarmı::Üst üste iki üretimde sorun ({done}).", flush=True)
    return 0


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s | %(levelname)-7s | %(name)s | %(message)s",
                        handlers=[logging.StreamHandler(sys.stdout)])
    try:
        sys.exit(run())
    except Exception as e:  # noqa: BLE001 - alarm işi asla düşürmez
        log.warning("Sağlık kontrolü çalışmadı: %s", e)
        sys.exit(0)
