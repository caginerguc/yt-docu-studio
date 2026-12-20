"""Geçici: #83 deneme kayıtlarından film kesitleri, plan sorguları ve videonun kare dökümü. Hiçbir şey yazmaz."""
import base64
import json
import subprocess
import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, ".")
from src import media_generator as M  # noqa: E402

rec, vid = Path(sys.argv[1]), Path(sys.argv[2])
shots = json.loads(next(rec.rglob("shots.json")).read_text(encoding="utf-8"))
print("FİLM:", {k: (v.get("title"), v.get("year"), v.get("url")) for k, v in shots.items() if v.get("media") == "film"})
plan = json.loads(next(rec.rglob("plan.json")).read_text(encoding="utf-8"))
print("case_year", plan.get("case_year"), "| olgu yılları", Counter(f.get("year") for f in plan.get("facts", [])).most_common(8))
qs = Counter()
for a in plan["acts"]:
    for s in a["sentences"]:
        for sh in s["shots"]:
            if sh["source"] == "archive_photo":
                qs[(sh.get("archive_subject") or "", sh.get("archive_query_en") or "")] += 1
print("ARŞİV SORGULARI:")
for (subj, q), n in qs.most_common(40):
    print(f"  {n}x konu={subj!r} sorgu={q!r} yıl={M.query_year(q)}")
g = M.MediaGenerator(type("P", (), {"language": "de", "topic_id": "t", "case_year": "1933", "sentences": lambda s: []})())
for term in dict.fromkeys(x for pair in qs for x in pair if x):
    for y in dict.fromkeys([M.query_year(term) or 1933, 1927]):
        res = g._ia_search(term, y)
        if res:
            print(f"  IA {term!r} {y}: {[(c['title'][:45], c['year'], c['in_title']) for c in res[:4]]}")
mp4 = next(vid.rglob("final_documentary.mp4"))
tmp = Path("/tmp/frames")
tmp.mkdir()
subprocess.run(["ffmpeg", "-v", "error", "-i", str(mp4), "-vf", "fps=1/10,scale=240:-2,tile=6x8", "-frames:v", "1",
                "-q:v", "5", str(tmp / "sheet.jpg")], check=True)
print("SHEET " + base64.b64encode((tmp / "sheet.jpg").read_bytes()).decode())
