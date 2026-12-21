"""GEÇİCİ: #78 planının görselleri gerçek denetimle; ses, kurgu, yapay zekâ görseli ve yükleme yok."""
import json, logging, subprocess, sys, time
from pathlib import Path
from PIL import Image, ImageDraw, ImageFont
from src import config, image_check as IC
from src.plan import ProductionPlan
config.ensure_dirs(); config.setup_logging()
from src.media_generator import MediaGenerator
plan = ProductionPlan.load(Path(sys.argv[1]))
Path("seen").mkdir(exist_ok=True)
g = MediaGenerator(plan)
g.cf_ok = False
Image.new("RGB", (1280, 720)).save(config.SCENES_DIR / "thumb_bg.jpg")
seen = []
orig = g.check.verdict
def verdict(sid, path, title="", provider=""):
    jpeg = IC.picture_bytes(path)
    v, s = orig(sid, path, title, provider)
    if v != IC.SKIP and jpeg:
        f = Path("seen") / f"{len(seen):04d}.jpg"; f.write_bytes(jpeg)
        seen.append((s, v, sid, provider, title, f))
    return v, s
g.check.verdict = verdict
t0 = time.monotonic(); g.prepare_all_visuals(); g.write_origins()
print(f"SURE {time.monotonic() - t0:.0f} sn", flush=True)
rep = g.report(); rep["image_check"].pop("items")
print("RAPOR", json.dumps({k: rep[k] for k in ("distribution", "real_footage_share", "archive_share", "reused_or_blank_share", "evidence_card_share", "image_check", "archive_shot_outcomes")}, ensure_ascii=False), flush=True)
text = {s.id: s.text for s in plan.sentences()}
seen.sort(key=lambda x: x[0])
for i, (s, v, sid, p, t, f) in enumerate(seen): print(f"BAK {i:03d} {s:.2f} {v} | {sid} {p} | {' '.join(t.split())[:60]} | {text[sid][:110]}")
font = ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf", 13)
def sheet(items, name, cols=7, w=230, h=150):
    rows = (len(items) + cols - 1) // cols
    im = Image.new("RGB", (cols * w, rows * (h + 34)), "white"); d = ImageDraw.Draw(im)
    for k, (f, lab, lab2) in enumerate(items):
        x, y = k % cols * w, k // cols * (h + 34)
        with Image.open(f) as p:
            p = p.convert("RGB"); p.thumbnail((w - 6, h)); im.paste(p, (x + 3, y + 2))
        d.text((x + 4, y + h + 2), lab[:32], fill="black", font=font); d.text((x + 4, y + h + 17), lab2[:32], fill="#444", font=font)
    im.save(name, "JPEG", quality=72)
mid = [(f, f"{i:03d} {s:.2f} {v}", f"{sid} {text[sid]}") for i, (s, v, sid, p, t, f) in enumerate(seen)]
for n in range(0, len(mid), 49): sheet(mid[n:n + 49], f"bak{n // 49}.jpg")
final = []
for s in plan.sentences():
    for k in range(1, len(s.shots) + 1):
        p = g._existing(s.id, k)
        if not p: continue
        o = g.origins.get(p.name, {}); f = p
        if p.suffix == ".mp4":
            f = Path("seen") / (p.stem + ".jpg"); b = IC.picture_bytes(p); f.write_bytes(b) if b else None
        final.append((f, f"{s.id}/{k} {o.get('kind', '?')}{' tekrar' if o.get('reused') else ''}", text[s.id]))
sheet(final, "son.jpg")
