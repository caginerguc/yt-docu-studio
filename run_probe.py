"""Geçici: #83 deneme videosunun kare dökümü. Hiçbir şey yazmaz."""
import base64
import json
import subprocess
import sys
from pathlib import Path

rec, vid = Path(sys.argv[1]), Path(sys.argv[2])
for f in sorted(rec.rglob("*")):
    print("DOSYA", f.relative_to(rec))
shots = json.loads(next(rec.rglob("shots.json")).read_text(encoding="utf-8"))
print("İLK KESİTLER:", [(k, v.get("kind"), v.get("media", ""), (v.get("title") or "")[:40]) for k, v in sorted(shots.items())[:8]])
mp4 = next(vid.rglob("final_documentary.mp4"))
tmp = Path("/tmp/frames")
tmp.mkdir()
for name, vf in (("open", "trim=0:48,fps=1/2,scale=240:-2,tile=6x4"), ("all", "fps=1/10,scale=240:-2,tile=6x8")):
    subprocess.run(["ffmpeg", "-v", "error", "-i", str(mp4), "-vf", vf, "-frames:v", "1", "-q:v", "5",
                    str(tmp / f"{name}.jpg")], check=True)
    print(f"SHEET_{name} " + base64.b64encode((tmp / f"{name}.jpg").read_bytes()).decode())
