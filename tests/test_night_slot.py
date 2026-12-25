"""Gece üretimi (00:30 Berlin): ilk saat sayılır, belgesel 10:00'da yayına girer, yorum sonradan yazılır (PR #69)."""

import importlib
import sys
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from common import done, ok

import main as M
from src import config, history, packaging, youtube_uploader

BERLIN = ZoneInfo("Europe/Berlin")


def berlin(*t):
    return datetime(*t, tzinfo=BERLIN)


# --- Günün son saati mi? Son saatte zayıf senaryo da yayınlanır; gece 00:30'da yayınlanmamalı
for when, last, what in (
    (berlin(2026, 12, 27, 0, 30), False, "Pazar 00:30 ilk saat"),
    (berlin(2026, 12, 30, 0, 30), False, "Çarşamba 00:30 ilk saat"),
    (berlin(2027, 7, 7, 0, 30), False, "yazın Çarşamba 00:30 ilk saat"),
    (berlin(2026, 12, 27, 11, 10), False, "Pazar 11:10 son saat değil"),
    (berlin(2026, 12, 27, 18, 10), True, "Pazar 18:10 son saat"),
    (berlin(2027, 7, 7, 18, 10), True, "yazın 18:10 son saat"),
    (berlin(2026, 12, 27, 22, 19), True, "Pazar 22:19 (GitHub gecikmesi) son saat"),
    (berlin(2026, 12, 28, 0, 47), True, "Pazartesi 00:47: Pazar'ın gecikmiş son saati"),
    (berlin(2026, 12, 28, 1, 30), True, "Pazartesi 01:30: UTC'de de gün değişmiş, yine son saat"),
):
    ok(M.is_last_slot(when.astimezone(timezone.utc)) is last, what)

# --- Yayın anı: 10:00'dan önce biterse 10:00, yoksa hemen
real_now = config.now_local
for now, want in (
    ((2026, 12, 27, 1, 40), ("2026-12-27T09:00:00Z", "27.12.2026 10:00")),
    ((2027, 7, 7, 2, 5), ("2027-07-07T08:00:00Z", "07.07.2027 10:00")),
    ((2026, 12, 27, 9, 50), None),
    ((2026, 12, 27, 12, 30), None),
):
    config.now_local = lambda now=now: berlin(*now)
    ok(config.long_publish_at() == want, f"belgesel {now[3]:02d}:{now[4]:02d}'da biterse: {want[1] if want else 'hemen'}")
config.now_local = lambda: berlin(2026, 12, 27, 1, 40)
ok(config.shorts_publish_at()[1] == "28.12.2026 10:00", "gece üretilen Short yine ertesi gün 10:00'da")
config.now_local = real_now

# --- Herkese açık mı? Kayıtta gizli yazsa da yayın anı geçince açık sayılır
at = "2026-12-27T09:00:00Z"
night = {"privacy": "private", "publish_at": at}
before, after = (datetime(2026, 12, 27, h, 5, tzinfo=timezone.utc) for h in (8, 9))
ok(not history.is_public(night, before) and history.is_public(night, after), "10:00'dan önce gizli, sonra açık")
ok(history.is_public({"privacy": "public"}) and not history.is_public({"privacy": "private"}), "eski kayıtlar aynı")

# --- Bekleyen yorum: yayından sonraki ilk çalışmada, bir kez
posted = []


class Uploader:
    def post_comment(self, vid, text):
        posted.append((vid, text))
        return "c1"


youtube_uploader.YouTubeUploader = Uploader
now = datetime.now(timezone.utc)


def record(hours_to_publish, age_days=0):
    history.save([{
        "topic_id": "t", "status": "uploaded", "video_id": "v", "language": "de", "title": "Titel", "privacy": "private",
        "date": (now.astimezone(BERLIN) - timedelta(days=age_days)).isoformat(timespec="seconds"),
        "publish_at": (now + timedelta(hours=hours_to_publish)).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "pending_comment": "Frage?"}])


def scheduled_run():
    config.validate = lambda upload=True: ([], [])
    sys.argv = ["main.py", "--skip-if-done", "--scheduled"]
    return M.main()


record(+3)
ok(scheduled_run() == 0 and not posted, "video henüz gizliyken yorum denenmez")
ok(not packaging.recorded_videos(), "gizli video ilgili videolara girmez")
record(-1)
ok(scheduled_run() == 0 and posted == [("v", "Frage?")], "yayından sonraki çalışma yorumu yazar, video üretmez")
it = history.load()[0]
ok(it["comment_id"] == "c1" and not it["pending_comment"], "yorum kaydedildi")
ok(scheduled_run() == 0 and len(posted) == 1, "ikinci kez yazılmaz")
ok([v["id"] for v in packaging.recorded_videos()] == ["v"], "yayına giren video ilgili videolarda görünür")
record(-90, age_days=4)
M.post_pending_comments("de")
ok(len(posted) == 1, "eski videoda denenmez")

# --- Gizli yükleme isteği YouTube'a doğru gider
body = {}


class Videos:
    def insert(self, part, body, media_body):
        globals()["body"] = body
        return self

    def next_chunk(self):
        return None, {"id": "x", "status": {"privacyStatus": "private"}}


yu = importlib.reload(youtube_uploader)
up = yu.YouTubeUploader()
up._yt = type("Y", (), {"videos": lambda self: Videos()})()
clip = config.OUTPUT_DIR / "v.mp4"
clip.write_bytes(b"x")
up.upload_video(clip, yu.VideoMeta("T", "D", [], "de", "private", publish_at=at))
ok(body["status"]["privacyStatus"] == "private" and body["status"]["publishAt"] == at, "gizli + yayın anı")
done()
