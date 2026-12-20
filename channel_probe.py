"""Geçici: bir YouTube kanalının herkese açık verileri (YouTube Data API, yalnızca okuma). Hiçbir şey yazmaz/yüklemez."""
import base64
import io
import json
import re
import sys
from datetime import datetime, timezone

import requests
from googleapiclient.discovery import build
from PIL import Image

from src.analytics import credentials

HANDLE = sys.argv[1]
yt = build("youtube", "v3", credentials=credentials(), cache_discovery=False)


def iso_dur(d: str) -> str:
    m = re.fullmatch(r"PT(?:(\d+)H)?(?:(\d+)M)?(?:(\d+)S)?", d or "")
    h, mi, s = (int(x or 0) for x in m.groups()) if m else (0, 0, 0)
    return f"{h * 60 + mi}:{s:02d}"


ch = yt.channels().list(part="snippet,statistics,contentDetails,brandingSettings,topicDetails",
                        forHandle=HANDLE).execute()["items"][0]
sn, st = ch["snippet"], ch["statistics"]
print("KANAL", sn["title"], "| açılış", sn["publishedAt"][:10], "| ülke", sn.get("country"), "| abone",
      st.get("subscriberCount"), "| izlenme", st.get("viewCount"), "| video", st.get("videoCount"))
print("AÇIKLAMA", sn.get("description", "").replace("\n", " ⏎ ")[:1500])
print("ANAHTAR", (ch.get("brandingSettings", {}).get("channel", {}) or {}).get("keywords", "")[:400])
uploads = ch["contentDetails"]["relatedPlaylists"]["uploads"]
ids, tok = [], None
while True:
    r = yt.playlistItems().list(part="contentDetails", playlistId=uploads, maxResults=50, pageToken=tok).execute()
    ids += [x["contentDetails"]["videoId"] for x in r["items"]]
    tok = r.get("nextPageToken")
    if not tok or len(ids) >= 200:
        break
vids = []
for i in range(0, len(ids), 50):
    vids += yt.videos().list(part="snippet,contentDetails,statistics,status", id=",".join(ids[i:i + 50])).execute()["items"]
now = datetime.now(timezone.utc)
print(f"\nVİDEOLAR ({len(vids)})")
for v in sorted(vids, key=lambda v: v["snippet"]["publishedAt"]):
    s, c, x = v["snippet"], v["contentDetails"], v["statistics"]
    age = (now - datetime.fromisoformat(s["publishedAt"].replace("Z", "+00:00"))).days
    print(f"- {s['publishedAt'][:16]} | {iso_dur(c['duration']):>6} | {int(x.get('viewCount', 0)):>7} izl | "
          f"{x.get('likeCount', '?'):>5} bğn | {x.get('commentCount', '?'):>4} yrm | {age:>3} gün | {s['title']}")
print("\nAYRINTI (en çok izlenen 8)")
top = sorted(vids, key=lambda v: -int(v["statistics"].get("viewCount", 0)))[:8]
for v in top:
    s = v["snippet"]
    print(f"\n### {s['title']} ({v['id']})  dil={s.get('defaultAudioLanguage')} kategori={s.get('categoryId')}")
    print("ETİKET", ", ".join(s.get("tags", []))[:500])
    print("AÇIKLAMA", s.get("description", "").replace("\n", " ⏎ ")[:2500])
    try:
        cm = yt.commentThreads().list(part="snippet", videoId=v["id"], maxResults=15, order="relevance",
                                      textFormat="plainText").execute()
        for t in cm.get("items", []):
            c = t["snippet"]["topLevelComment"]["snippet"]
            print(f"  YORUM ({c.get('likeCount', 0)} bğn): {c['textDisplay'][:300]!r}")
    except Exception as e:  # yorumlar kapalı olabilir
        print("  yorum yok:", type(e).__name__)
print("\nKAPAKLAR")
for v in top[:8]:
    th = v["snippet"]["thumbnails"]
    url = (th.get("medium") or th.get("high") or th.get("default"))["url"]
    try:
        im = Image.open(io.BytesIO(requests.get(url, timeout=20).content)).convert("RGB")
        im.thumbnail((320, 180))
        b = io.BytesIO()
        im.save(b, "JPEG", quality=70)
        print(f"THUMB {v['id']} " + base64.b64encode(b.getvalue()).decode())
    except Exception as e:
        print("kapak alınamadı", type(e).__name__)
mine = yt.channels().list(part="statistics", mine=True).execute()["items"][0]["statistics"]
print("\nBİZİM KANAL abone", mine.get("subscriberCount"), "| izlenme", mine.get("viewCount"), "| video",
      mine.get("videoCount"))
