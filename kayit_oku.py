"""Geçici: Paganini Short'unun ilk kesitlerini ve kanaldaki Short kapaklarını okur. Yalnızca okur."""
import base64
import io
import json
import pathlib
import sys

import requests
from PIL import Image

sys.path.insert(0, ".")
root = pathlib.Path(sys.argv[1])
SHORT = ["A3-01", "A3-02", "A3-03", "A3-04", "A3-05", "A3-08", "A3-10"]
shots = json.loads((root / "shots.json").read_text(encoding="utf-8"))
print("SHOTS_TIP", type(shots).__name__, (list(shots)[:5] if isinstance(shots, dict) else (list(shots[0]) if shots else [])))
items = shots if isinstance(shots, list) else shots.get("shots", list(shots.values()))
for it in items:
    txt = json.dumps(it, ensure_ascii=False)
    if any(s in txt for s in SHORT):
        print("KESIT", txt[:600])
sj = root / "short.json"
if sj.exists():
    print("SHORT_JSON", sj.read_text(encoding="utf-8")[:1500])

from src import packaging
yt = packaging._service()
up = yt.channels().list(part="contentDetails", mine=True).execute()["items"][0]["contentDetails"]["relatedPlaylists"]["uploads"]
r = yt.playlistItems().list(part="contentDetails", playlistId=up, maxResults=25).execute()
ids = [i["contentDetails"]["videoId"] for i in r.get("items", [])]
vs = yt.videos().list(part="snippet,status,contentDetails", id=",".join(ids)).execute()["items"]
k = 0
for v in vs:
    dur = v["contentDetails"]["duration"]
    if "M" in dur and not dur.startswith("PT1M") and "H" not in dur:
        continue
    if "H" in dur or (dur.startswith("PT") and "M" in dur and int(dur[2:dur.index("M")]) >= 2):
        continue
    th = v["snippet"]["thumbnails"]
    url = (th.get("maxres") or th.get("high") or th.get("medium") or th.get("default"))["url"]
    print(f"SHORT {v['id']} {v['status']['privacyStatus']} {dur} {v['snippet']['publishedAt'][:16]} | {v['snippet']['title'][:70]}")
    try:
        im = Image.open(io.BytesIO(requests.get(url, timeout=20).content)).convert("RGB")
        im.thumbnail((360, 640))
        b = io.BytesIO(); im.save(b, "JPEG", quality=80)
        print(f"IMG{k} {v['id']} " + base64.b64encode(b.getvalue()).decode()); k += 1
    except Exception as e:  # noqa: BLE001
        print("kapak alınamadı", v["id"], e)
for vid in ("nv_KSO9gM-E",):
    got = yt.videos().list(part="status,snippet", id=vid).execute().get("items", [])
    print("BOT_SHORT", vid, got[0]["status"]["privacyStatus"] if got else "YOK (silinmiş)")
