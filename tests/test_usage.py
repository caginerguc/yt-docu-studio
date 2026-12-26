"""Hak sayacı (src/usage.py): doğru güne sayar, kapalıyken dokunmaz, üretimi asla durdurmaz."""

import json
import os
from datetime import datetime, timezone
from types import SimpleNamespace

from common import done, ok

import requests

from src import ai_cover, config, image_check, llm, usage

FILE = config.DATA_DIR / "usage.json"


def read():
    usage.flush()
    return json.loads(FILE.read_text(encoding="utf-8"))


# Kapalıyken (kontroller, yerel denemeler) dosya oluşmaz
os.environ.pop("USAGE_LOG", None)
usage.count("gemini-4-helium")
usage.flush()
ok(not FILE.exists(), "USAGE_LOG yokken dosya yazılmaz")
os.environ["USAGE_LOG"] = "1"

# Gün sınırları: hak servisin kendi saatinde yenilenir
t = datetime(2026, 12, 26, 7, 59, tzinfo=timezone.utc)
ok(usage._period("gemini-4-helium", t) == ("days", "2026-12-25"), "Berlin 08:59: Gemini hâlâ dünkü hak")
ok(usage._period("gemini-4-helium", t.replace(hour=8, minute=0)) == ("days", "2026-12-26"), "Berlin 09:00: Gemini yeni hak")
ok(usage._period(usage.CLOUDFLARE, t) == ("utc_days", "2026-12-26"), "Cloudflare UTC gününe sayılır")
ok(usage._period(usage.TTS, datetime(2027, 1, 1, 7, 0, tzinfo=timezone.utc)) == ("months", "2026-12"), "Ses Pasifik ayına sayılır")

# Model çağrısı: yanıt, yoğunluk (503 de haktan düşer) ve günlük hak bitti (429 düşmez, işaretlenir)
class Err(Exception):
    def __init__(self, code, msg):
        super().__init__(msg)
        self.code = code


replies = [SimpleNamespace(text='{"a":1}', candidates=None, usage_metadata=SimpleNamespace(total_token_count=1200)),
           Err(503, "503 UNAVAILABLE high demand"),
           Err(429, "429 RESOURCE_EXHAUSTED quota GenerateRequestsPerDayPerProjectPerModel limit: 20")]


def fake(**kw):
    r = replies.pop(0)
    if isinstance(r, Exception):
        raise r
    return r


m = llm.LLM.__new__(llm.LLM)
m.client = SimpleNamespace(models=SimpleNamespace(generate_content=fake))
m.calls, m.last_finish, m.last_model, m.hard_timeout_s, m._sleep = 0, "", "", 5, lambda s: None
m._build = lambda **kw: None
for want in ("yanıt", "yoğun", "bitti"):
    try:
        m._try_model("gemini-3.5-flash", "p", {}, json.loads, "facts", None, {"feedback": "", "rejects": 0}, 2)
    except llm._GiveUp:
        pass
day = usage._period("x", datetime.now(timezone.utc))[1]
row = read()["days"][day]["gemini-3.6-flash"]
ok(row["n"] == 2 and row["fail"] == 1 and row["tok"] == 1200, "yanıt ve 503 sayılır, 429 sayılmaz; aynı hakkı kullanan ad birleşir")
ok(bool(row.get("out")), "günlük hak bitince işaretlenir")
llm.reset_state()

# Görsel denetimi: yanıt, 503 ve zaman aşımı bir kez sayılır, 429 sayılmaz; bozuk yanıt iki kez sayılmaz
class Reply:
    def __init__(self, code, data=None):
        self.status_code, self.data, self.text = code, data, "retry in 1s"

    def json(self):
        if self.data is None:
            raise requests.exceptions.JSONDecodeError("bozuk", "", 0)
        return self.data


good = {"answers": {"passt": {"noul": 1}, "stufe": {"score": 4}}}
config.IMAGE_CHECK, config.GEMINI_API_KEY = True, "x"
plan = SimpleNamespace(sentences=lambda: [SimpleNamespace(id="A1-01", text="Satz.")])


def checks(*rs):
    rs = list(rs)

    def post(*a, **k):
        r = rs.pop(0)
        if isinstance(r, Exception):
            raise r
        return r

    before = read()["days"][day].get(config.IMAGE_CHECK_MODEL, {})
    score = image_check.ImageCheck(plan, post=post, sleep=lambda s: None)._ask("A1-01", b"x", "")
    after = json.loads(FILE.read_text(encoding="utf-8"))["days"][day][config.IMAGE_CHECK_MODEL]     # flush() olmadan
    return score, after["n"] - before.get("n", 0), after.get("fail", 0) - before.get("fail", 0)


ok(checks(Reply(200, good)) == (1.0, 1, 0), "görsel denetimi: yanıt sayılır ve hemen dosyaya yazılır (iptalde kaybolmaz)")
ok(checks(requests.ReadTimeout(), Reply(503), Reply(200, good)) == (1.0, 3, 2), "görsel denetimi: zaman aşımı ve 503 sayılır")
ok(checks(Reply(429), Reply(200), Reply(200, good)) == (1.0, 2, 0), "görsel denetimi: 429 sayılmaz, bozuk yanıt bir kez sayılır")

# Kapak çizimi
ai_cover.requests = SimpleNamespace(post=lambda *a, **k: SimpleNamespace(status_code=429, text='{"errors":[{"code":4006,"message":"daily free allocation"}]}', json=lambda: {"errors": [{"code": 4006, "message": "daily free allocation"}]}), RequestException=OSError)
ai_cover.run_model("flux-2-dev", "p", None, (64, 64))
ok(bool(read()["utc_days"][usage._period(usage.CLOUDFLARE, datetime.now(timezone.utc))[1]][usage.CLOUDFLARE].get("out")), "Cloudflare hakkı bitince işaretlenir")

# Önceki çalışmanın sayısının üstüne ekler, eski günleri siler, bozuk dosyada baştan başlar
FILE.write_text(json.dumps({"days": {f"2026-11-{d:02d}": {"x": {"n": 1}} for d in range(1, 29)} | {day: {"gemini-4-helium": {"n": 5}}}}), encoding="utf-8")
usage.count("gemini-4-helium", ok=False)
data = read()
ok(data["days"][day]["gemini-4-helium"] == {"n": 6, "fail": 1}, "önceki çalışmanın sayısına eklenir")
ok(len(data["days"]) == usage.KEEP["days"] and "2026-11-01" not in data["days"], "yalnızca son günler saklanır")
FILE.write_text("bozuk", encoding="utf-8")
usage.count("gemini-4-helium")
ok(read()["days"][day]["gemini-4-helium"]["n"] == 1, "bozuk dosya sayacı durdurmaz")
config.DATA_DIR = config.DATA_DIR / "yok" / "boyle"
usage.count("gemini-4-helium")
usage.flush()
ok(True, "yazılamayan klasör üretimi durdurmaz")
done()
