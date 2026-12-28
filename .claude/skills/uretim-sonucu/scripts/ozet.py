"""Bir üretim ya da senaryo çalışmasının özeti (saatler Berlin). Yalnızca okur, hiçbir şey başlatmaz, değiştirmez.

    python .claude/skills/uretim-sonucu/scripts/ozet.py            son gerçek çalışma
    python .claude/skills/uretim-sonucu/scripts/ozet.py 91         çalışma #91
    python .claude/skills/uretim-sonucu/scripts/ozet.py --liste    yalnızca son çalışmaların listesi
"""

import json
import re
import subprocess
import sys
from collections import Counter
from datetime import datetime
from zoneinfo import ZoneInfo

REPO = "caginerguc/yt-docu-studio"
BERLIN = ZoneInfo("Europe/Berlin")
DAYS = ("Pzt", "Sal", "Çar", "Per", "Cum", "Cmt", "Paz")
SKIPPED_MAX_S = 180  # "video zaten yüklü" ya da "senaryo zaten hazır" diyen çalışmalar 1-2 dakikada kapanır

LINE = re.compile(r"(\d{4}-\d\d-\d\d \d\d:\d\d):\d\d,\d+ \| (\w+)\s*\| makrokontext\.(\w+) \| (.*)")
SECRET = re.compile(r"(?i)\b(wskey|api_?key|key|token|access_token|refresh_token|client_secret)=[^&\s\"']+")

SECTIONS = (
    ("SENARYO", r"Hazır senaryo|Aynı senaryo onarılıyor|baştan araştırılıyor|Üretim: |olgu doğrulandı|Eleştirmen turu|"
                r"Kullanılan senaryo sürümü|Senaryoyu yazan|Harcanan günlük|Plan hazır|Senaryo saklandı|"
                r"Senaryo zayıf|Yeniden yazım yapılamadı|Merkezdeki ad|Short: \d+ cümle|Short hikâyesi|Short metni|Final: |Aforizma: "),
    ("KAPAK", r"^\[(seo|short)\] .*doğrulama reddi|Short kapağı|Kapak görseli:|Yapay zekâ kapağı|Kapak seçimi|"
              r"Kapak arka planı|Kapak ayarlandı"),
    ("GÖRÜNTÜ", r"[Dd]önem film|uygun görüntü bulunamadı|Görsel tedariki bitti|Arşiv kesitleri|Görsel denetimi|"
                r"Tüm medya hazır|Ekran imzaları|Short görüntüsü"),
    ("YAYIN", r"Video süresi|Kalite|Yüklendi: |Short hazır|Short yüklendi|Short yüklenemedi|=== Tamamlandı|çıkılıyor|"
              r"Sağlık"),
)


def redact(text: str) -> str:
    return SECRET.sub(r"\1=***", text)


def summarize(log: str) -> dict:
    """İş günlüğü -> bölümlere ayrılmış satırlar. Tanınmayan her uyarı UYARILAR'da kalır, sessizce atlanmaz."""
    out = {name: [] for name, _ in SECTIONS} | {"UYARILAR": []}
    busy, quota, fallback = Counter(), set(), []
    for raw in log.splitlines():
        if "##[error]" in raw:
            out["UYARILAR"].append(redact(raw.split("##[error]", 1)[1]))
            continue
        m = LINE.search(raw)
        if not m:
            continue
        stamp, level, module, text = m.groups()
        clock = f"{berlin(stamp + '+00:00'):%H:%M}"  # GitHub makinesinin saati UTC
        text = redact(" ".join(text.split()))
        if module == "llm" and (b := re.match(r"\[[\w-]+\] (\S+) (yoğun|bu çalışmada bir daha denenmeyecek)", text)):
            if b[2] == "yoğun":
                busy[b[1]] += 1
            else:
                quota.add(b[1])
        elif module == "llm" and (b := re.match(r"\[([\w-]+)\] yedek modele düşüldü: (\S+)", text)):
            fallback.append(f"{b[1]}: {b[2]}")
        elif module == "llm" and "asıl modellerin hepsi yoğun" in text:
            continue
        else:
            section = next((name for name, pattern in SECTIONS if re.search(pattern, text)), "")
            if section or level in ("WARNING", "ERROR", "CRITICAL"):
                out[section or "UYARILAR"].append(f"{clock} {text}")
    out["MODELLER"] = [
        f"yoğunluktan reddedilen istek: {', '.join(f'{m} {n}' for m, n in busy.most_common()) or 'yok'}",
        f"günlük hakkı biten: {', '.join(sorted(quota)) or 'yok'}",
        f"yedek modele düşen adımlar: {', '.join(fallback) or 'yok'}",
    ]
    return out


def gh(path: str, raw: bool = False) -> str:
    cmd = ["gh", "api", f"repos/{REPO}/{path}"] + (["-H", "Accept: application/vnd.github.raw"] if raw else [])
    r = subprocess.run(cmd, capture_output=True, text=True)
    if r.returncode:
        raise SystemExit(f"GitHub okunamadı ({path}): {redact(r.stderr.strip())[:300]}")
    return r.stdout


def berlin(iso: str) -> datetime:
    return datetime.fromisoformat(iso.replace("Z", "+00:00")).astimezone(BERLIN)


def seconds(run: dict) -> float:
    return (berlin(run["updated_at"]) - berlin(run["run_started_at"])).total_seconds()


def describe(run: dict) -> str:
    state = run["conclusion"] or "SÜRÜYOR"
    start = berlin(run["run_started_at"])
    return (f"#{run['run_number']} {DAYS[start.weekday()]} {start:%d.%m. %H:%M}, {seconds(run) / 60:.0f} dk, "
            f"{run['event']}, {state}")


def show(title: str, lines: list[str]) -> None:
    print(f"\n{title}")
    for line in lines or ["-"]:
        print("  " + line[:420])


def main(args: list[str]) -> None:
    runs = json.loads(gh("actions/workflows/run_bot.yml/runs?per_page=40"))["workflow_runs"]
    show("SON ÇALIŞMALAR (success = hata yok; video çıktığı anlamına gelmez)", [describe(r) for r in runs[:10]])
    if "--liste" in args:
        return
    wanted = next((int(a.lstrip("#")) for a in args if a.lstrip("#").isdigit()), None)
    run = next((r for r in runs if (r["run_number"] == wanted if wanted else
                                    r["status"] != "completed" or seconds(r) > SKIPPED_MAX_S)), None)
    if run is None:
        raise SystemExit("Uygun çalışma bulunamadı.")
    show("SEÇİLEN", [describe(run), run["html_url"]])
    if run["status"] != "completed":
        print("\nÇalışma sürüyor; günlük bitince okunur.")
        return
    for job in json.loads(gh(f"actions/runs/{run['id']}/jobs"))["jobs"]:
        for title, lines in summarize(gh(f"actions/jobs/{job['id']}/logs")).items():
            show(title, lines)

    last = json.loads(gh("contents/data/history.json?ref=main", raw=True))[-1]
    keys = ("date", "status", "title", "url", "total_s", "words", "structure", "cover", "privacy", "hold_reason",
            "short_video_id", "short_thumb")
    lines = [f"{k}: {last[k]}" for k in keys if last.get(k) not in (None, "")]
    if last.get("publish_at"):
        lines.append(f"Belgeselin yayını: {berlin(last['publish_at']):%d.%m.%Y %H:%M} Berlin (o ana kadar gizli)")
    if last.get("short_publish_at"):
        lines.append(f"Short yayını: {berlin(last['short_publish_at']):%d.%m.%Y %H:%M} Berlin")
    show("KONU HAFIZASINDAKİ SON KAYIT", lines)

    held = json.loads(gh("contents/data/held_plan.json?ref=main", raw=True))
    if plan := held.get("plan"):
        seo, short = plan["seo"], plan.get("short") or {}
        show("BEKLEYEN HAZIR SENARYO", [
            f"tarih: {held['date']}, konu: {held['topic_id']}, zayıf nedeni: {held.get('reason') or 'yok'}",
            f"başlık: {seo['title']}", f"kelime: {plan['word_count']}, puan: {plan['critique'].get('overall')}",
            f"uzun kapak: {seo['thumbnail_text']} | {seo['thumbnail_prompt_en']}",
            f"Short: {short.get('title', '-')} | kapak: {short.get('cover_text') or '-'} | "
            f"{short.get('cover_prompt_en') or '-'}",
            f"Short'un sorusu: {short.get('hook_text') or '-'} | metni: "
            f"{' '.join(x['text'] for x in short.get('lines') or []) or 'belgeselden seçilen cümleler'}"])


if __name__ == "__main__":
    main(sys.argv[1:])
