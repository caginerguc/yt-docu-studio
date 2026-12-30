"""İlk iki dakikanın metni, saniyeleriyle birlikte konu hafızasında kalır (30.12.2026): izlenme grafiğinin düştüğü yerde ne
söylendiği, çalışmanın ekleri 7 gün sonra silinse de görülebilsin."""

import sys
from types import SimpleNamespace as NS

from common import config, done, load_plan, ok

import main as M
from src import health, history, thumbnail, video_renderer, youtube_check, youtube_uploader
from src import media_generator as MG

plan = load_plan()
sents = plan.sentences()


def timings(step=6.5):
    return [NS(sentence=s, start=i * step, speech_start=i * step + 0.8, end=(i + 1) * step) for i, s in enumerate(sents)]


# --- 1. Biçim: videodaki an ve cümle, yalnızca ilk iki dakika
got = M.opening_text(NS(timings=timings()))
ok(got[0] == "0:00 " + sents[0].text and got[4] == "0:26 " + sents[4].text and got[10].startswith("1:05 "), f"saniyesiyle yazılır: {got[1]}")
ok(len(got) == 19 and got[-1].startswith("1:57 ") and config.OPENING_TEXT_S == 120, "iki dakikadan sonra başlayan cümle alınmaz")
ok(sum(len(x) for x in got) < 4000, "hafıza dosyası şişmez")
ok(M.opening_text(NS()) == [] and M.opening_text(NS(timings=[NS()])) == [], "hazırlanamazsa boş kalır, hata vermez")

# --- 2. Yükleme yolu baştan sona, sahte görüntü ve sahte YouTube ile
config.METADATA_FILE = config.OUTPUT_DIR / "metadata.json"
health.RESULT_FILE = config.OUTPUT_DIR / "run_result.json"
health.RUNS_FILE, health.HEALTH_FILE = config.DATA_DIR / "runs.json", config.DATA_DIR / "health.json"
config.validate = lambda upload=True: ([], [])
config.UPLOAD_ENABLED, config.OUTRO_ENABLED, config.COVER_AI = True, False, False
youtube_check.preflight = lambda: ""
MG.MediaGenerator = lambda p: NS(run=lambda: None, report=lambda: {}, origins={})
thumbnail.build_thumbnails = lambda *a, **k: []
M.packaging.related_block = lambda p: ""
M.produce_short = lambda *a, **k: None
M.quality_gate = lambda *a: []
M.video_length = lambda *a: {"words": 1, "word_budget": 1, "main_s": 600.0, "total_s": 620.0}
uploads = []


class Tube:
    last_privacy = "public"

    def upload_video(self, video, meta):
        uploads.append(meta.title)
        return "VID"

    def __getattr__(self, name):
        return lambda *a, **k: None


youtube_uploader.YouTubeUploader = Tube


def run(times, *flags):
    chapters = config.OUTPUT_DIR / "chapters.txt"
    chapters.write_text("", encoding="utf-8")
    video_renderer.VideoRenderer = lambda p: NS(render=lambda: "v.mp4", chapters=[(0, "a")], chapters_path=chapters, music_paths=[],
                                                srt_path="s.srt", duration=600.0, timings=times)
    history.save([{"topic_id": plan.topic_id, "status": "selected", "date": "2026-12-30T00:30:00", "language": "de"}])
    uploads.clear()
    sys.argv = ["main.py", "--plan", str(PLAN), "--privacy", "public", *flags]
    return M.main(), history.load()[0]


PLAN = config.OUTPUT_DIR / "plan_kontrol.json"
PLAN.write_text(plan.model_dump_json(), encoding="utf-8")
code, rec = run(timings())
ok(code == 0 and uploads and rec["status"] == "uploaded" and rec["video_id"] == "VID" and rec["total_s"] == 620.0, "video yüklenir, kaydı tam")
ok(rec["opening"] == got, "ilk iki dakikanın metni videonun kaydında")
code, rec = run([NS()])
ok(code == 0 and uploads and rec["status"] == "uploaded" and "opening" not in rec, "metin hazırlanamasa da video yüklenir")
code, rec = run(timings(), "--dry-run")
ok(code == 0 and not uploads and "opening" not in rec, "deneme üretiminde metin saklanmaz")

# --- 3. Hafızayı okuyanlar yeni alandan etkilenmez
history.save([{**rec, "status": "uploaded", "video_id": "VID", "title": "t", "opening": got, "words": 1200, "main_s": 600.0}])
ok(history.video_wpm("de") == 120 and history.recent()[0]["opening"] == got and history.is_public({"privacy": "public", "opening": got}), "hafıza okunur")
done()
