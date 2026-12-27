"""Kapanış sahnesi (27.12.2026): yerleşim, videonun etiketi kapatmaması ve ana videoya eklenmesi."""

import subprocess

import numpy as np
from common import TMP, config, done, ok

from src import outro as O, outro_scene as S

# Kanal sahibinin ekran görüntüsünden ölçülen gerçek video öğeleri (1920x1080 kareye göre)
REAL = ((1175, 139, 1799, 491), (1175, 567, 1799, 920))
for box, real, name in zip((O.V1, O.V2), REAL, (O.LABEL1, O.LABEL2)):
    ok(box[0] <= real[0] and box[1] <= real[1] + 2 and box[2] >= real[2] and box[3] >= real[3], f"{name}: video çerçevenin içinde")
    ok(box[1] - O.LABEL_UP + 34 < real[1] - 15, f"{name}: video yazıyı kapatmaz")
ok(O.V2[1] - O.LABEL_UP > O.V1[3] + 8, "alt etiket üst çerçeveye değmez")
ok(S.TV[2] < S.FOLDER[0] < S.FOLDER[2] < S.TAPE[0] and S.TAPE[2] - 10 < O.V1[0], "eşyalar birbirine ve kutulara binmez")

O._prepare("019", 25)
frames = {t: O.frame(int(t * 25)).astype(np.float32) for t in (1.0, 9.0, 9.4, 19.96)}
ok(all(f.shape == (1080, 1920, 3) for f in frames.values()), "kare ölçüsü")


def part(t, box):
    return frames[t][box[1] : box[3], box[0] : box[2]]


screen = tuple(v - (40 if i % 2 == 0 else 20) for i, v in enumerate(S.SCREEN))
ok(part(9.0, screen).mean() > 2 * part(1.0, screen).mean(), "televizyon ışıkla birlikte açılır")
reels = (S.TAPE[0], S.TAPE[1] + 10, S.TAPE[2] - 60, S.TAPE[1] + 130)
ok(np.abs(part(9.0, reels) - part(9.4, reels)).mean() > 2, "makaralar döner")
ok(frames[19.96].mean() < 1, "sonda kararır")

O.DUR, dur = 3.0, O.DUR
main = TMP / "ana.mp4"
subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "testsrc=s=1920x1080:r=25:d=2", "-f", "lavfi", "-i", "sine=d=2:r=48000",
                "-c:v", "libx264", "-preset", "veryfast", "-crf", "20", "-pix_fmt", "yuv420p", "-c:a", "aac", "-ac", "2", str(main)], check=True)
config.OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
_, problem = O.attach_outro(main, 19)
ok(problem == "" and abs(O.probe(main)["duration"] - 5) < 0.2, f"ana videonun sonuna eklenir {problem}")
O.DUR = dur
ok(O.DUR == 20.0, "kapanış 20 saniye")
done()
