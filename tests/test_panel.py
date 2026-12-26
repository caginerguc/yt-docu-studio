"""Panel ve dış zamanlayıcı: yanlış günde video üretilmez, her çalışmanın sonucu yazılır (26.12.2026, #96)."""
import json
import re
import subprocess
import sys
from datetime import datetime, timedelta
from types import SimpleNamespace
from zoneinfo import ZoneInfo

from common import ROOT, TMP, done, ok

import main as M
from src import config, health, history, usage, youtube_check
from src import media_generator as MG

BERLIN = ZoneInfo("Europe/Berlin")

# --- Üretim günü mü? Çarşamba ve Pazar; ertesi sabah 08:00'e kadar o günün gecikmiş saati
for t, want, what in (
    ((2026, 12, 27, 0, 30), True, "Pazar 00:30"),
    ((2026, 12, 30, 18, 10), True, "Çarşamba 18:10"),
    ((2027, 7, 7, 0, 30), True, "yazın Çarşamba 00:30"),
    ((2026, 12, 28, 3, 17), True, "Pazartesi 03:17 (Pazar'ın gecikmiş saati)"),
    ((2026, 12, 26, 9, 51), False, "Cumartesi 09:51 (#96)"),
    ((2026, 12, 26, 23, 59), False, "Cumartesi 23:59"),
    ((2026, 12, 28, 8, 0), False, "Pazartesi 08:00"),
    ((2026, 12, 29, 0, 30), False, "Salı 00:30 (senaryo gecesi)"),
):
    ok(M.is_production_time(datetime(*t, tzinfo=BERLIN)) is want, f"{what}: {'üretir' if want else 'üretmez'}")

# --- main.py: yanlış günde hiçbir şeye dokunmadan çıkar, sonucu yazar
reached = []
config.validate = lambda upload=True: ([], [])
youtube_check.preflight = lambda: reached.append("preflight") or "kontrol burada durdurur"


def run_main(*args, production: bool) -> dict:
    M.is_production_time = lambda now=None: production
    health.RESULT_FILE.unlink(missing_ok=True)
    reached.clear()
    sys.argv = ["main.py", *args]
    code = M.main()
    return {"code": code, **json.loads(health.RESULT_FILE.read_text(encoding="utf-8"))}


health.RESULT_FILE = config.OUTPUT_DIR / "run_result.json"
health.RUNS_FILE, health.HEALTH_FILE = config.DATA_DIR / "runs.json", config.DATA_DIR / "health.json"
flags = ("--skip-if-done", "--scheduled", "--production-days-only")
r = run_main(*flags, production=False)
ok((r["code"], r["outcome"], r["reason"]) == (0, "skipped", "üretim günü değil") and not reached, "yanlış gün: üretmeden çıkar")
run_main(*flags, production=True)
ok(reached == ["preflight"], "üretim günü: üretim başlar")
run_main("--skip-if-done", "--scheduled", production=False)
ok(reached == ["preflight"], "GitHub'ın kendi saati ve takvim_disi=true: gün denetlenmez")

# --- Deneme: dün video yayınlansa da çalışır
history.save([{"topic_id": "t", "status": "uploaded", "video_id": "v", "language": "de", "privacy": "public",
               "date": (datetime.now(BERLIN) - timedelta(hours=3)).isoformat(timespec="seconds")}])
wrote = []


def stop(*a, **k):
    wrote.append(1)
    raise RuntimeError("kontrol burada durdurur")


M.write_script = stop
run_main("--dry-run", *flags, production=False)
ok(wrote == [1], "deneme çalışması atlanmaz")
r = run_main(*flags, production=True)
ok(r["reason"] == "video zaten yüklendi" and not reached, "gerçek çalışma aynı gün ikinci videoyu üretmez")

# --- İş akışı: girdiler doğru seçeneklere dönüşür
YML = (ROOT / ".github/workflows/run_bot.yml").read_text(encoding="utf-8")
step = YML.split("      - name: Belgeseli üret ve yükle\n", 1)[1].split("        run: |\n", 1)[1].split("          set +e", 1)[0]
step = "\n".join(line[10:] for line in step.splitlines())
CRON = re.search(r"SCRIPT_CRON: '(.+)'", YML).group(1)


def args(event="workflow_dispatch", schedule="", **inputs) -> set[str]:
    vals = {"github.event_name": event, "github.event.schedule": schedule,
            **{f"inputs.{k}": v for k, v in inputs.items()}}
    text = re.sub(r"\$\{\{\s*([\w.]+)[^}]*\}\}", lambda m: vals.get(m.group(1), ""), step)
    out = subprocess.run(["bash", "-e", "-c", text + '\necho "$ARGS"'], capture_output=True, text=True, timeout=30,
                         env={"PATH": "/usr/bin:/bin", "SCRIPT_CRON": CRON})
    assert out.returncode == 0, out.stderr
    return {a for a in out.stdout.split() if a.startswith("--") and a not in ("--lang", "--privacy")}


ok(args(zamanli="true") == set(flags), "MacroDroid ve panel: takvim denetlenir")
ok(args(zamanli="true", takvim_disi="true") == set(flags[:2]), "takvim_disi: başka günde de üretir")
ok(args("schedule", "17 8,12,16 * * 3,0") == set(flags[:2]), "GitHub'ın üretim saati eskisi gibi")
ok(args("schedule", CRON) == {"--script-only"} == args(senaryo="true"), "senaryo gecesi eskisi gibi")
ok(args(dry_run="true") == {"--dry-run"} and not args(), "deneme ve elle başlatma eskisi gibi")

# --- data/runs.json: video çıkmayan çalışmalar da yazılır, sağlık kaydı değişmez
env = {"RUN_NO": "97", "RUN_URL": "https://github.com/o/r/actions/runs/123", "PRODUCE_OUTCOME": "success"}


def finish(outcome="", step_outcome="success", dry="false", **fields) -> dict:
    health.RESULT_FILE.unlink(missing_ok=True)
    if outcome:
        health.record_run(outcome, **fields)
    health.run({**env, "PRODUCE_OUTCOME": step_outcome, "DRY_RUN": dry})
    return json.loads(health.RUNS_FILE.read_text(encoding="utf-8"))[-1]


r = finish("held", topic_id="t", reason="eleştirmen puanı 4 < 5")
ok((r["run"], r["run_id"], r["outcome"], r["reason"]) == ("97", "123", "held", "eleştirmen puanı 4 < 5"), "bekletilen")
ok(finish("scripted")["outcome"] == "scripted" and finish("produced", dry="true")["outcome"] == "produced", "senaryo ve deneme")
ok(not health.HEALTH_FILE.exists(), "bunlar sağlık alarmına sayılmaz")
ok(finish(step_outcome="cancelled")["outcome"] == "cancelled" and finish(step_outcome="failure")["outcome"] == "failed",
   "durdurulan ve hata veren ayrılır")
ok(finish("uploaded", video_id="abc", problems=[])["video_id"] == "abc", "yüklenen video")
ok([x["kind"] for x in json.loads(health.HEALTH_FILE.read_text(encoding="utf-8"))] == ["failed", "failed", "uploaded"],
   "sağlık kaydı eskisi gibi")
for _ in range(health.KEEP):
    finish("scripted")
ok(len(json.loads(health.RUNS_FILE.read_text(encoding="utf-8"))) == health.KEEP, "yalnızca son kayıtlar saklanır")
ok("runs.json" in YML.split("Konu hafızasını kaydet\n", 1)[1], "dosya main'e kaydedilir")

# --- Videonun içindeki yapay zekâ çizimi de Cloudflare hakkına sayılır
counted = []
usage.count = lambda name, n=1, **k: counted.append((name, n, k.get("out", False)))
config.CF_ACCOUNT_ID = config.CF_API_TOKEN = "x"
reply = SimpleNamespace(status_code=200, content=b"img", headers={}, text="")
m = MG.MediaGenerator.__new__(MG.MediaGenerator)
m.cf_ok, m.ai_spent, m.http = True, 0.0, SimpleNamespace(post=lambda *a, **k: reply)
m._ai_lock = __import__("threading").Lock()
m._save_image = lambda data, path: True
m._credit = m._origin = m._count = m._fail = lambda *a, **k: None
m._body = lambda r: ""
ok(m._cloudflare("a", TMP / "a.jpg") and counted == [("cloudflare-flux", 1, False)], "çizim sayılır")
reply = SimpleNamespace(status_code=429, content=b"", headers={}, text="daily free allocation of neurons")
counted.clear()
ok(not m._cloudflare("a", TMP / "a.jpg") and counted == [("cloudflare-flux", 0, True)] and not m.cf_ok, "hak bitince işaretlenir")
done()
