"""Dönem filmi kesitinde VERGLEICHSFILM kartı baştan sona; Short'a düşen kesit gerçek fotoğrafla değişir (PR #58)."""

import json

from common import config, done, load_plan, ok

from src import video_renderer as V

plan = load_plan()
tmp = config.OUTPUT_DIR
ss = plan.sentences()
sid = plan.short.sentence_ids[0]
k0 = [s.id for s in ss].index(sid)
r = V.VideoRenderer.__new__(V.VideoRenderer)
r.plan = plan
r.work_dir = tmp
r.clips_dir = tmp
r.timings = [V.SentenceTiming(s, i * 6.0, i * 6.0 + 0.3, i * 6.0 + 6) for i, s in enumerate(ss)]
org = {}
jobs = []
for i, s in enumerate(ss):
    f = config.SCENES_DIR / f"{s.id}_shot0.{'mp4' if i in (k0, 20) else 'jpg'}"
    f.write_bytes(b"x" * 60000)
    org[f.name] = {"kind": "archive", "title": "Foto", "year": "1977", "url": f"u{i}", "source": "Wikimedia Commons"}
    if f.suffix == ".mp4":
        org[f.name].update(
            title="Atomic Power at Shippingport (Part I)",
            year="1958",
            media="film",
            source="Internet Archive",
            context="Shippingport, USA",
        )
    jobs.append(
        V.ShotJob(f"j{i}", f, f.suffix == ".mp4", 6 * V.FPS, "zoom_in", 0, 0, tmp / f"j{i}.mp4", None, i, i * 6.0)
    )
(tmp / "shots.json").write_text(json.dumps(org))
r._attach_overlays(jobs)
for i in (k0, 20):
    c = [o for o in jobs[i].overlays if o.png.name.startswith("context_")]
    e = [o for o in jobs[i].overlays if o.png.name.startswith("exhibit_")]
    ok(
        len(c) == 1 and c[0].t0 == 0 and c[0].t1 == jobs[i].dur and not e,
        f"kesit {i}: VERGLEICHSFILM kartı baştan sona, BEWEISSTÜCK yok",
    )
ok(any(o.png.name.startswith("exhibit_") for o in jobs[5].overlays), "olağan arşiv kesiti BEWEISSTÜCK kartını korur")
tw = r._clean_twins(jobs)
ok(
    k0 in tw and tw[k0].src.suffix == ".jpg" and not tw[k0].overlays,
    "eski planda Short'a düşen dönem filmi gerçek fotoğrafla değişir",
)
done()
