"""Aşama 5 — Sinematik kurgu (FFmpeg).

Girdi : ProductionPlan + output/audio/<sentence_id>.mp3 + output/scenes/<sentence_id>_shot<N>.(mp4|jpg)
Çıktı : output/final_documentary.mp4, output/subtitles.srt, output/chapters.txt

Akış
  1. Her cümle için anlatım segmenti = [duraklama sessizliği + cümle sesi]  (WAV, 48 kHz)
     -> gerçek süreler ölçülür; görüntü bu sürelere kare hassasiyetinde bağlanır (kayma yok).
  2. Her kesit ayrı klip olarak üretilir (paralel, önbellekli):
       * stok video  : 1080p'ye ölçek/kırp, gerekirse döngü
       * durağan     : dikey/kare arşiv fotoğrafı bulanık arka plan üzerine oturtulur (kafa kesilmez),
                       4K supersample üzerinden titremesiz Ken Burns (zoom / pan)
       * ortak görünüm: hafif kontrast, düşük doygunluk, film greni, vinyet
       * perde başları: siyahtan açılış; perde sonları: siyaha kararma
  3. Klipler yeniden kodlamadan birleştirilir (concat demuxer).
  4. Ses: anlatım + klasik müzik (kısık, konuşmada otomatik "ducking", fade in/out) -> -14 LUFS.
  5. Altyazı (SRT) ve YouTube bölüm zaman damgaları üretilir.
"""
from __future__ import annotations

import hashlib
import json
import logging
import os
import random
import shutil
import subprocess
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from pathlib import Path

from PIL import Image, ImageFilter

from src import config, stilbuch
from src.overlays import Overlay, OverlayArt, timeline_range, timeline_x
from src.plan import PlanGraphic, PlanSentence, ProductionPlan

log = logging.getLogger("makrokontext.renderer")

FPS = config.FPS
W, H = config.VIDEO_W, config.VIDEO_H
SR = 48000
INTRO_S = 0.8                    # ilk cümleden önce
OUTRO_S = 4.0                    # son cümleden sonra (müzik + kararma)
FINALE_TAIL_S = 2.5              # güçlü finalden sonra: son söz ile kapanış arasında uzun boşluk kalmasın
TURN_FADE_S = 1.2                # dönüm noktasından ve finalden önce müzik bu sürede susar
TURN_BACK_S = 0.4                # dönüm cümlesinden bu kadar sonra yeni parça başlar
ACT_BREAK_S = 0.9                # yeni perde başında ek nefes
# Süre alt sınırı güvenlik ağı: anlatım kapanış dahil config.MIN_TOTAL_S'e birkaç saniye yetmiyorsa perde
# geçişlerine (müzikli nefes) ve son cümleden sonraki kararmaya süre eklenir. Büyük açık metinle kapatılır
# (agents_editorial.ensure_length); burada en fazla 4 x 4 + 4 = 20 sn.
MAX_ACT_PAD_S = 4.0
MAX_TAIL_PAD_S = 4.0
SHORT_PAUSE_S = 0.35             # pause_before == "short" için ek
FADE_S = config.CROSSFADE_S      # perde geçişlerinde siyaha kararma/açılma
KB_ZOOM = 0.12                   # Ken Burns yakınlaşma miktarı
MUSIC_EXTS = (".mp3", ".mpga", ".ogg", ".oga", ".flac", ".wav", ".m4a", ".opus")
LOOK = "eq=contrast=1.06:brightness=-0.02:saturation=0.86,noise=alls=5:allf=t,vignette=PI/5"
X264 = ["-c:v", "libx264", "-preset", "veryfast", "-crf", "20", "-pix_fmt", "yuv420p",
        "-r", str(FPS), "-g", str(FPS * 2), "-video_track_timescale", str(FPS * 1000)]
SUB_MAX_WORDS = 12
# Müzik yatağı kaydın kendi seviyesinden bağımsız olarak bu yüksekliğe getirilir; anlatım ~-14 LUFS.
# -30 = konuşmanın ~14 dB altı (aralarda duyulur, konuşmada ayrıca kısılır). Daha kısık için -32.
MUSIC_LUFS = float(os.environ.get("MUSIC_LUFS", "-30"))
MUSIC_SILENT_TAIL_S = 1.0        # outro varken müzik videonun son 1 saniyesinde tamamen sessiz (src/outro.py)


class RenderError(RuntimeError):
    pass


@dataclass
class ShotJob:
    key: str
    src: Path
    is_video: bool
    frames: int
    camera: str
    fade_in: float
    fade_out: float
    out: Path
    graphic: PlanGraphic | None = None     # kanal grafiği: kesit görüntüsünün yerine çizilir (hata olursa görüntü)
    k: int = -1                            # cümle sırası (timings dizini)
    t_abs: float = 0.0                     # klibin videodaki başlangıç anı (sn)
    overlays: list[Overlay] = field(default_factory=list)   # ekran imzaları (src/overlays.py)
    card: bool = False                     # kanıt kartı (arşiv yerine olgu kartı): kendi damgası ve kaynak satırı var

    @property
    def dur(self) -> float:
        return self.frames / FPS


@dataclass
class SentenceTiming:
    sentence: PlanSentence
    start: float          # segment başlangıcı (duraklama dahil), saniye
    speech_start: float   # konuşmanın başladığı an
    end: float


def _run(cmd: list[str], what: str, cwd: Path | None = None, timeout: float | None = None) -> None:
    try:
        res = subprocess.run(cmd, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE,
                             text=True, cwd=cwd, timeout=timeout)
    except subprocess.TimeoutExpired as e:
        raise RenderError(f"FFmpeg {timeout:.0f} sn içinde bitmedi ({what}); işlem durduruldu.") from e
    if res.returncode != 0:
        tail = "\n".join(res.stderr.strip().splitlines()[-12:])
        raise RenderError(f"FFmpeg hatası ({what}), kod {res.returncode}:\n{tail}")


def probe_duration(path: Path) -> float:
    res = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration",
                          "-of", "default=noprint_wrappers=1:nokey=1", str(path)],
                         stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    try:
        return float(res.stdout.strip())
    except ValueError as e:
        raise RenderError(f"Süre okunamadı: {path.name} ({res.stderr.strip()[:200]})") from e


def _fmt_srt(t: float) -> str:
    ms = int(round(t * 1000))
    h, ms = divmod(ms, 3_600_000)
    m, ms = divmod(ms, 60_000)
    s, ms = divmod(ms, 1000)
    return f"{h:02d}:{m:02d}:{s:02d},{ms:03d}"


# Altyazı satırı bu sözcüklerle bitmemeli (artikel/edat/bağlaç sonraki sözcüğe aittir)
_SUB_WEAK_END = frozenset("""der die das den dem des ein eine einer eines einem einen und oder als an am auf aus bei bis
für im in mit nach von vom vor zu zum zur über unter durch gegen ohne um wie dass ob sowie sich seit
the a an of to in on at for with and or from by as that into ve ile bir bu için gibi""".split())


def _break_score(words: list[str], i: int) -> float:
    """words[i] öncesinde bölmenin puanı: noktalama sonrası iyi; artikel/edat sonrası veya ad içinde kötü."""
    prev, nxt = words[i - 1], words[i]
    score = 0.0
    if prev[-1] in ",;:–—)":
        score += 3
    if prev.lower().strip(",;:") in _SUB_WEAK_END:
        score -= 3
    if i - 1 > 0 and prev[:1].isupper() and nxt[:1].isupper():     # olası özel ad: 'Franz | Josef Strauß'
        score -= 1.5
    if nxt[:1].isdigit() or prev[:1].isdigit():                    # '25 | Millionen', '1984 | ebenfalls' değil
        score -= 1
    return score


def split_words(words: list[str], parts: int, slack: int = 2) -> list[list[str]]:
    """Sözcükleri dengeli parçalara böler; ideal kırılımın ±slack çevresinde en doğal noktayı seçer."""
    n = len(words)
    if parts <= 1 or n < 2:
        return [words]
    cuts, start = [], 0
    for k in range(1, parts):
        ideal = round(n * k / parts)
        lo, hi = max(start + 1, ideal - slack), min(n - (parts - k), ideal + slack)
        best = max(range(lo, hi + 1), key=lambda i: _break_score(words, i) - 0.6 * abs(i - ideal)) \
            if lo <= hi else min(max(ideal, start + 1), n - 1)
        cuts.append(best)
        start = best
    bounds = [0, *cuts, n]
    return [words[a:b] for a, b in zip(bounds, bounds[1:]) if b > a]


def _fmt_chapter(t: float) -> str:
    t = int(t)
    h, rem = divmod(t, 3600)
    m, s = divmod(rem, 60)
    return f"{h}:{m:02d}:{s:02d}" if h else f"{m}:{s:02d}"


class VideoRenderer:
    def __init__(self, plan: ProductionPlan):
        self.plan = plan
        self.clips_dir = config.CLIPS_DIR
        self.work_dir = config.CACHE_DIR / "render"
        for d in (self.clips_dir, self.work_dir):
            d.mkdir(parents=True, exist_ok=True)
        self.final_video = config.OUTPUT_DIR / "final_documentary.mp4"
        self.srt_path = config.OUTPUT_DIR / "subtitles.srt"
        self.chapters_path = config.OUTPUT_DIR / "chapters.txt"
        self.chapters: list[tuple[float, str]] = []
        self.timings: list[SentenceTiming] = []
        self.duration = 0.0
        self.tail_s = OUTRO_S
        self.pad_s = 0.0
        self._segs: dict[tuple[str, int], Path] = {}
        self.music_used: list[str] = []
        self.music_paths: list[Path] = []
        self._rng = random.Random(int(hashlib.sha1(plan.topic_id.encode()).hexdigest()[:8], 16))

    # ================================================================== #
    # 1) Anlatım segmentleri
    # ================================================================== #
    def _gap_before(self, s: PlanSentence, first_in_act: bool, first_overall: bool, act_pad: float = 0.0) -> float:
        if first_overall:
            return INTRO_S
        gap = config.SENTENCE_GAP_S
        if s.pause_before == "short":
            gap += SHORT_PAUSE_S
        elif s.pause_before == "long":
            gap += config.TWIST_GAP_S
        if first_in_act:
            gap += ACT_BREAK_S + act_pad
        return gap

    def _segment(self, s: PlanSentence, gap: float) -> Path:
        """Cümle sesi + önündeki sessizlik; bu anlatım kurulumunda aynı boşlukla üretildiyse yeniden kullanılır."""
        src = config.AUDIO_DIR / f"{s.id}.mp3"
        if not src.exists():
            raise RenderError(f"Anlatım sesi eksik: {src.name} (media_generator çalıştı mı?)")
        key = (s.id, round(gap * 1000))
        seg = self.work_dir / f"seg_{s.id}_{key[1]}.wav"
        if key not in self._segs:
            _run(["ffmpeg", "-y", "-f", "lavfi", "-t", f"{gap:.3f}", "-i", f"anullsrc=r={SR}:cl=mono",
                  "-i", str(src), "-filter_complex",
                  f"[1:a]aresample={SR},aformat=channel_layouts=mono,"
                  "silenceremove=start_periods=1:start_threshold=-50dB,areverse,"
                  "silenceremove=start_periods=1:start_threshold=-50dB,areverse[v];"
                  "[0:a][v]concat=n=2:v=0:a=1[a]",
                  "-map", "[a]", "-c:a", "pcm_s16le", str(seg)], f"segment {s.id}")
            self._segs[key] = seg
        return seg

    def _assemble(self, act_pad: float) -> tuple[list[Path], float]:
        """Cümle segmentleri ve zamanlamaları; dönen süre son cümlenin bitişi."""
        self.timings, self.chapters = [], []
        segs: list[Path] = []
        t = 0.0
        first_overall = True
        for act in self.plan.acts:
            for i, s in enumerate(act.sentences):
                gap = self._gap_before(s, i == 0, first_overall, act_pad)
                seg = self._segment(s, gap)
                d = probe_duration(seg)
                if i == 0:
                    self.chapters.append((t, act.chapter_title or act.name))
                self.timings.append(SentenceTiming(s, t, t + gap, t + d))
                t += d
                segs.append(seg)
                first_overall = False
        return segs, t

    @staticmethod
    def length_padding(speech_end: float, breaks: int, outro_s: float) -> tuple[float, float]:
        """Kapanış dahil süre config.MIN_TOTAL_S'in altındaysa (perde başına ek, kuyruğa ek) saniye. Yalnızca açık
        bu eklerle (MAX_ACT_PAD_S, MAX_TAIL_PAD_S) kapanabiliyorsa; daha büyük açıkta tempo boşuna yavaşlatılmaz."""
        short = config.MIN_TOTAL_S - (speech_end + OUTRO_S + outro_s)
        if short <= 0 or short > MAX_ACT_PAD_S * breaks + MAX_TAIL_PAD_S:
            return 0.0, 0.0
        act_pad = min(MAX_ACT_PAD_S, short / breaks) if breaks else 0.0
        tail_pad = min(MAX_TAIL_PAD_S, max(0.0, short - act_pad * breaks))
        return round(act_pad, 2), round(tail_pad, 2)

    def _twist(self) -> SentenceTiming | None:
        """Büyük kırılmanın cümlesi: planın olgusu, yoksa 3. bölümün ilk uzun duraksaması. Müziğin değişmesi için önünde ve
        ardında en az bir dakika olmalı."""
        act = [t for t in self.timings if t.sentence.act_id == 3][1:]
        fact = getattr(self.plan, "twist_fact", "")
        hit = next((t for t in act if fact and fact in t.sentence.fact_ids), None) or \
            next((t for t in act if t.sentence.pause_before == "long"), None)
        return hit if hit is not None and hit.speech_start >= 60 and self.duration - hit.end >= 60 else None

    def _finale(self) -> SentenceTiming | None:
        """Filmin son cümlesi güçlü bir finalse (senaryo önüne uzun duraksama koymuştur). Ardından bir aforizma gelebilir:
        müzik finalle susar, onun boyunca da çalmaz."""
        last = next((t for t in reversed(self.timings) if not t.sentence.aphorism), None)
        return last if last is not None and last.sentence.act_id == 5 and last.sentence.pause_before == "long" else None

    def build_narration(self) -> Path:
        self._segs = {}
        segs, t = self._assemble(0.0)
        outro_s = config.OUTRO_LEN_S if config.OUTRO_ENABLED else 0.0
        breaks = sum(1 for a in self.plan.acts[1:] if a.sentences)
        end_s = FINALE_TAIL_S if config.OUTRO_ENABLED and config.MUSIC_TURN and self._finale() else OUTRO_S
        act_pad, tail_pad = self.length_padding(t, breaks, outro_s - (OUTRO_S - end_s))
        if act_pad:
            segs, t = self._assemble(act_pad)
        if act_pad or tail_pad:
            log.info("Süre alt sınırı: video %.1f sn kısa kalıyordu; %d perde geçişine +%.1f sn ve sona +%.1f sn nefes "
                     "eklendi.", act_pad * breaks + tail_pad, breaks, act_pad, tail_pad)
        self.tail_s = end_s + tail_pad
        self.pad_s = act_pad * breaks + tail_pad      # süre kalibrasyonu bunu saymaz (history.video_wpm)
        total = t + self.tail_s + outro_s
        if total < config.MIN_TOTAL_S:
            log.warning("Video alt sınırın altında kalacak: %d:%02d (kapanış dahil; alt sınır %d:%02d).",
                        *divmod(round(total), 60), *divmod(config.MIN_TOTAL_S, 60))
        tail = self.work_dir / "tail.wav"
        _run(["ffmpeg", "-y", "-f", "lavfi", "-t", f"{self.tail_s:.3f}", "-i", f"anullsrc=r={SR}:cl=mono",
              "-c:a", "pcm_s16le", str(tail)], "tail")
        segs.append(tail)
        self.duration = t + self.tail_s

        lst = self.work_dir / "narration.txt"
        lst.write_text("".join(f"file '{p.resolve().as_posix()}'\n" for p in segs), encoding="utf-8")
        out = self.work_dir / "narration.wav"
        _run(["ffmpeg", "-y", "-f", "concat", "-safe", "0", "-i", str(lst), "-c:a", "pcm_s16le", str(out)],
             "narration concat")
        log.info("Anlatım hazır: %d cümle, %.1f dk", len(self.timings), self.duration / 60)
        return out

    # ================================================================== #
    # 2) Kesit klipleri
    # ================================================================== #
    def _shot_source(self, sid: str, idx: int) -> tuple[Path, bool]:
        vid = config.SCENES_DIR / f"{sid}_shot{idx}.mp4"
        img = config.SCENES_DIR / f"{sid}_shot{idx}.jpg"
        if vid.exists() and vid.stat().st_size > 100_000:
            return vid, True
        if img.exists() and img.stat().st_size > config.MIN_IMAGE_BYTES:
            return img, False
        fallback = self.work_dir / "black.jpg"
        if not fallback.exists():
            Image.new("RGB", (W, H), (12, 14, 18)).save(fallback, "JPEG", quality=90)
        log.warning("Kesit görseli eksik, siyah kare: %s_shot%d", sid, idx)
        return fallback, False

    def _plan_jobs(self) -> list[ShotJob]:
        jobs: list[ShotJob] = []
        n_t = len(self.timings)
        act_last = {}
        for k, tm in enumerate(self.timings):
            act_last[tm.sentence.act_id] = k
        skip: set[int] = set()
        origins = self._origins()
        for k, tm in enumerate(self.timings):
            if k in skip:
                continue
            s = tm.sentence
            g = s.graphic
            span_last = k
            if g is not None and g.span == 2 and k + 1 < n_t and self.timings[k + 1].sentence.act_id == s.act_id:
                span_last = k + 1               # grafik sonraki cümlenin süresini de kaplar
                skip.add(k + 1)
            end = self.duration if span_last == n_t - 1 else self.timings[span_last].end   # son cümle outro'yu kapsar
            f0, f1 = round(tm.start * FPS), round(end * FPS)
            first_of_act = k == 0 or self.timings[k - 1].sentence.act_id != s.act_id
            last_of_act = act_last[s.act_id] == span_last
            if g is not None:
                g.case_no = self.plan.case_no
                src, is_vid = self._shot_source(s.id, 1)             # grafik çizilemezse kullanılacak görüntü
                frames = max(1, f1 - f0)
                fi = (1.2 if k == 0 else FADE_S) if first_of_act else 0.0
                fo = (2.5 if span_last == n_t - 1 else FADE_S) if last_of_act else 0.0
                h = hashlib.sha1(f"{g.model_dump_json()}|{frames}|{fi}|{fo}|g1".encode()).hexdigest()[:10]
                jobs.append(ShotJob(f"{s.id}_g", src, is_vid, frames, "zoom_in", fi, fo,
                                    self.clips_dir / f"{s.id}_graphic_{h}.mp4", graphic=g, k=k, t_abs=f0 / FPS))
                continue
            shots = s.shots or []
            n = max(1, len(shots))
            bounds = [f0 + round((f1 - f0) * j / n) for j in range(n + 1)]
            for j in range(n):
                cam = shots[j].camera if j < len(shots) else "zoom_in"
                src, is_vid = self._shot_source(s.id, j + 1)
                card = (origins.get(src.name) or {}).get("kind") == "card"
                if card:
                    cam = "zoom_in"       # kaydırmalı hareket kartın kenarındaki yazıyı kesebilir
                frames = max(1, bounds[j + 1] - bounds[j])
                fi = (1.2 if k == 0 else FADE_S) if (first_of_act and j == 0) else 0.0
                fo = (2.5 if k == n_t - 1 else FADE_S) if (last_of_act and j == n - 1) else 0.0
                h = hashlib.sha1(f"{src.name}|{src.stat().st_size}|{frames}|{cam}|{fi}|{fo}|v2".encode()).hexdigest()[:10]
                jobs.append(ShotJob(f"{s.id}_{j + 1}", src, is_vid, frames, cam, fi, fo,
                                    self.clips_dir / f"{s.id}_shot{j + 1}_{h}.mp4", k=k, t_abs=bounds[j] / FPS,
                                    card=card))
        if config.OVERLAYS_ENABLED:
            try:
                self._attach_overlays(jobs)
            except Exception as e:          # imzalar hiçbir zaman videoyu durdurmaz
                log.warning("Ekran imzaları hazırlanamadı, video imzasız üretilecek: %s", e)
                for j in jobs:
                    j.overlays = []
        for j in jobs:
            if j.overlays:
                h = hashlib.sha1("#".join(o.key() for o in j.overlays).encode()).hexdigest()[:8]
                j.out = j.out.with_name(f"{j.out.stem}_ov{h}.mp4")
        return jobs

    # ================================================================== #
    # 2b) Ekran imzaları
    # ================================================================== #
    def _origins(self) -> dict:
        p = config.OUTPUT_DIR / "shots.json"
        try:
            return json.loads(p.read_text(encoding="utf-8")) if p.exists() else {}
        except (OSError, ValueError):
            return {}

    @staticmethod
    def _span(jobs: list[ShotJob], a: float, b: float, png: Path, x: str, y: int,
              fade_in: float = 0.25, fade_out: float = 0.35) -> float:
        """[a, b) mutlak zaman aralığını ardışık kliplere böler (bir kesme anında katman kesintisiz sürer).
        Grafik ya da kanıt kartı klibine gelince durur. Gerçekte gösterilen bitiş anını döner (hiç gösterilmediyse a)."""
        pieces = [j for j in jobs if j.t_abs < b and j.t_abs + j.dur > a]
        pieces.sort(key=lambda j: j.t_abs)
        shown: list[tuple[ShotJob, float, float]] = []
        for j in pieces:
            if j.graphic is not None or j.card:
                break
            t0, t1 = max(0.0, a - j.t_abs), min(j.dur, b - j.t_abs)
            if t1 - t0 > 0.05:
                shown.append((j, t0, t1))
        for i, (j, t0, t1) in enumerate(shown):
            j.overlays.append(Overlay(png, x, y, t0, t1, fade_in if i == 0 else 0.0,
                                      fade_out if i == len(shown) - 1 else 0.0))
        return shown[-1][0].t_abs + shown[-1][2] if shown else a

    def _attach_overlays(self, jobs: list[ShotJob]) -> None:
        art = OverlayArt(self.work_dir, self.plan.language)
        origins = self._origins()
        by_k: dict[int, list[ShotJob]] = {}
        for j in jobs:
            by_k.setdefault(j.k, []).append(j)
        counts = {"case": 0, "stamp": 0, "exhibit": 0, "context": 0, "ai": 0, "stock": 0, "timeline": 0}

        # 1) Açılış kartı: kanalın imza cümlesinde ('Öffnen wir die Akte.'; açılış vaadi ve sorudan sonra gelir);
        #    imza yoksa eski kural: ilk perdenin ilk üç cümlesinden grafik olmayan ilkinde, konuşma başlarken
        quiet_until = 0.0
        card = art.case_card(self.plan.case_no, self.plan.case_place, self.plan.case_year)
        if card:
            act1 = self.plan.acts[0].act_id
            head = [tm for tm in self.timings[:stilbuch.OPENING_RITUAL_MAX + 1] if tm.sentence.act_id == act1]
            r = stilbuch.ritual_index([tm.sentence.text for tm in head], self.plan.language, limit=len(head))
            order = [r] if r >= 0 and r in by_k and by_k[r][0].graphic is None else range(min(3, len(self.timings)))
            for k in order:
                tm = self.timings[k]
                if tm.sentence.act_id != act1:
                    break
                if k in by_k and by_k[k][0].graphic is None:
                    a = max(tm.start + 0.6, tm.speech_start)
                    quiet_until = self._span(jobs, a, a + 4.2, card[0], str(card[1]), card[2], 0.35, 0.5) + 1.5
                    counts["case"] = 1
                    break

        # 2) Beleglage damgaları: kanıt etiketi değişince hemen, aynı etiket tekrarında seyrek
        last_any, last_label, last_same = quiet_until, "", {}
        for k, tm in enumerate(self.timings):
            s = tm.sentence
            jk = by_k.get(k)
            if not jk or jk[0].graphic is not None or jk[0].card or s.text.rstrip().endswith("?"):
                continue            # kanıt kartının kendi damgası var
            ev = s.evidence
            if not ((ev in ("belegt", "behauptet", "widerlegt") and s.fact_ids) or ev == "spekulativ"):
                continue
            t = tm.speech_start + 0.35
            if tm.end - t < 1.6 or t - last_any < 8.0:
                continue
            if ev == last_label and t - last_same.get(ev, -1e9) < (60.0 if ev == "belegt" else 30.0):
                continue
            st = art.stamp(ev)
            if not st:
                continue
            end = self._span(jobs, t, min(t + 2.8, tm.end + 0.4), st[0], str(st[1]), st[2], 0.12, 0.35)
            if end - t < 1.2:
                continue
            last_any, last_label, last_same[ev] = end, ev, t
            counts["stamp"] += 1

        # 3) Görüntünün kaynağı: arşiv -> numaralı BEWEISSTÜCK kartı; AI -> KI-ILLUSTRATION; stok -> SYMBOLBILD
        exhibit_no: dict[str, int] = {}
        prev_kind = ""
        for j in jobs:
            if j.graphic is not None or j.card:
                prev_kind = "graphic"
                continue
            o = origins.get(j.src.name) or {}
            kind = o.get("kind", "")
            if kind == "archive" and o.get("context"):     # aynı konunun dönem filmi: kart kesit boyunca durur
                p, x, y = art.context_card(o.get("title", ""), o.get("year", ""), o["context"], o.get("source", ""))
                j.overlays.append(Overlay(p, str(x), y, 0.0, j.dur))
                counts["context"] += 1
            elif kind == "archive":
                ref = o.get("url") or o.get("title") or j.src.name
                t0 = max(0.4, j.fade_in * 0.7)
                t1 = min(t0 + 4.5, j.dur - 0.3)
                if t1 - t0 >= 1.5:              # numara yalnızca ekranda gösterilen kartlara verilir
                    exhibit_no.setdefault(ref, len(exhibit_no) + 1)
                    p, x, y = art.exhibit_card(exhibit_no[ref], o.get("title", ""), o.get("year", ""),
                                               o.get("source", ""), o.get("media", ""))
                    j.overlays.append(Overlay(p, str(x), y, t0, t1, 0.25, 0.3))
                    counts["exhibit"] += 1
            elif kind == "ai":
                tag = art.source_tag("ai")
                if tag:
                    j.overlays.append(Overlay(tag[0], str(tag[1]), tag[2], 0.0, j.dur))
                    counts["ai"] += 1
            elif kind == "stock" and prev_kind != "stock":
                tag = art.source_tag("stock")
                if tag and j.dur > 1.5:
                    j.overlays.append(Overlay(tag[0], str(tag[1]), tag[2], 0.3, min(3.3, j.dur - 0.2), 0.2, 0.3))
                    counts["stock"] += 1
            prev_kind = kind

        # 4) Zaman şeridi: cümle bir yıl anlatıyorsa; işaret önceki yıldan bu yıla kayar
        years = {k: int(tm.sentence.year) for k, tm in enumerate(self.timings)
                 if (tm.sentence.year or "").isdigit() and k in by_k and by_k[k][0].graphic is None
                 and not by_k[k][0].card}
        rng = timeline_range(list(years.values()))
        if rng:
            y0, y1 = rng
            years = {k: y for k, y in years.items() if y0 <= y <= y1}     # aykırı yıllı cümlede şerit yok
            bar = art.timeline_bar(y0, y1)
            prev_year: int | None = None
            for k in sorted(years):
                yr = years[k]
                jk = by_k[k]
                cont_in = (k - 1) in years
                cont_out = (k + 1) in years
                mk = art.timeline_marker(str(yr))
                xc = timeline_x(yr, y0, y1)
                for i, j in enumerate(jk):
                    fi = 0.3 if (i == 0 and not cont_in) else 0.0
                    fo = 0.3 if (i == len(jk) - 1 and not cont_out) else 0.0
                    j.overlays.append(Overlay(bar[0], "0", bar[2], 0.0, j.dur, fi, fo))
                    if i == 0 and cont_in and prev_year is not None and prev_year != yr:
                        xp = timeline_x(prev_year, y0, y1)
                        x = f"{xp - 100}+({xc - xp})*(1-pow(1-min(1,max(0,(t-0.2)/0.8)),3))"
                    else:
                        x = str(xc - 100)
                    j.overlays.append(Overlay(mk[0], x, mk[2], 0.0, j.dur, fi, fo))
                counts["timeline"] += 1
                prev_year = yr
        log.info("Ekran imzaları: açılış kartı %d, damga %d, Beweisstück %d, Vergleichsfilm %d, KI-etiketi %d, "
                 "Symbolbild %d, zaman şeridi %d cümle%s", counts["case"], counts["stamp"], counts["exhibit"],
                 counts["context"], counts["ai"],
                 counts["stock"], counts["timeline"], f" ({rng[0]}–{rng[1]})" if rng else "")

    def _prepare_still(self, src: Path) -> Path:
        """Her durağanı 3840x2160'a getirir; en-boy oranı farklıysa bulanık arka plan + ortalanmış ön plan."""
        out = self.work_dir / f"still_{src.stem}_{src.stat().st_size}.jpg"
        if out.exists():
            return out
        tw, th = config.KB_SUPERSAMPLE_W, config.KB_SUPERSAMPLE_H
        with Image.open(src) as im:
            im = im.convert("RGB")
            ratio = im.width / im.height
            if abs(ratio - tw / th) / (tw / th) < 0.18:            # neredeyse 16:9 -> kırparak doldur
                scale = max(tw / im.width, th / im.height)
                im = im.resize((round(im.width * scale), round(im.height * scale)), Image.LANCZOS)
                l, t = (im.width - tw) // 2, (im.height - th) // 2
                canvas = im.crop((l, t, l + tw, t + th))
            else:                                                   # portre/kare -> kafa kesilmesin
                bg_scale = max(tw / im.width, th / im.height)
                bg = im.resize((round(im.width * bg_scale), round(im.height * bg_scale)), Image.BILINEAR)
                l, t = (bg.width - tw) // 2, (bg.height - th) // 2
                bg = bg.crop((l, t, l + tw, t + th)).filter(ImageFilter.GaussianBlur(60))
                bg = Image.eval(bg, lambda v: int(v * 0.45))
                fg_scale = min(tw * 0.92 / im.width, th * 0.92 / im.height)
                fg = im.resize((round(im.width * fg_scale), round(im.height * fg_scale)), Image.LANCZOS)
                bg.paste(fg, ((tw - fg.width) // 2, (th - fg.height) // 2))
                canvas = bg
            canvas.save(out, "JPEG", quality=93)
        return out

    def _kenburns(self, cam: str, frames: int) -> str:
        n = max(frames - 1, 1)
        p = f"(on/{n})"
        if cam == "zoom_out":
            z, x, y = f"{1 + KB_ZOOM}-{KB_ZOOM}*{p}", "iw/2-(iw/zoom/2)", "ih/2-(ih/zoom/2)"
        elif cam == "pan_left_to_right":
            z, x, y = f"{1 + KB_ZOOM * 0.8}", f"(iw-iw/zoom)*{p}", "ih/2-(ih/zoom/2)"
        elif cam == "pan_right_to_left":
            z, x, y = f"{1 + KB_ZOOM * 0.8}", f"(iw-iw/zoom)*(1-{p})", "ih/2-(ih/zoom/2)"
        else:  # zoom_in
            z, x, y = f"1+{KB_ZOOM}*{p}", "iw/2-(iw/zoom/2)", "ih/2-(ih/zoom/2)"
        return f"zoompan=z='{z}':x='{x}':y='{y}':d={frames}:s={W}x{H}:fps={FPS}"

    def _fades(self, job: ShotJob) -> str:
        dur = job.frames / FPS
        parts = []
        if job.fade_in > 0:
            parts.append(f"fade=t=in:st=0:d={min(job.fade_in, dur / 2):.3f}")
        if job.fade_out > 0:
            d = min(job.fade_out, dur / 2)
            parts.append(f"fade=t=out:st={dur - d:.3f}:d={d:.3f}")
        return ("," + ",".join(parts)) if parts else ""

    def _render_job(self, job: ShotJob) -> Path:
        if job.out.exists() and job.out.stat().st_size > 1000:
            return job.out
        if job.graphic is not None:
            try:
                from src.graphics import render as render_graphic
                return render_graphic(job.graphic, job.frames, job.out, job.fade_in, job.fade_out)
            except Exception as e:      # grafik hiçbir zaman videoyu durdurmaz: cümlenin kendi görüntüsü kullanılır
                log.warning("Grafik çizilemedi (%s), yerine görüntü kullanılıyor: %s", job.key, e)
                job.out = job.out.with_name(job.out.name.replace("_graphic_", "_gfxfallback_"))
                if job.out.exists() and job.out.stat().st_size > 1000:
                    return job.out
        if job.overlays:
            try:
                return self._encode(job, job.overlays)
            except RenderError as e:    # imza katmanı sorun çıkarırsa klip imzasız üretilir
                log.warning("Ekran imzası basılamadı (%s), klip imzasız: %s", job.key, str(e).splitlines()[0])
                job.out = job.out.with_name(job.out.stem.rsplit("_ov", 1)[0] + "_nosig.mp4")
                job.overlays = []
                if job.out.exists() and job.out.stat().st_size > 1000:
                    return job.out
        return self._encode(job, [])

    def _encode(self, job: ShotJob, overlays: list[Overlay]) -> Path:
        tmp = job.out.with_suffix(".part.mp4")
        dur = job.dur
        if job.is_video:
            src_d = probe_duration(job.src)
            start = 0.0
            if src_d > dur + 1.0:      # uzun klipte her seferinde baştan başlama: rastgele ama tekrarlanabilir kesit
                start = random.Random(job.key).uniform(0, min(src_d - dur - 0.5, src_d * 0.5))
            inputs = ["-ss", f"{start:.2f}", "-stream_loop", "-1", "-i", str(job.src)]
            chain = f"scale={W}:{H}:force_original_aspect_ratio=increase,crop={W}:{H},setsar=1,fps={FPS},{LOOK}"
        else:
            still = self._prepare_still(job.src)
            inputs = ["-i", str(still)]
            chain = f"{self._kenburns(job.camera, job.frames)},setsar=1,{LOOK}"
        if not overlays:
            cmd = ["ffmpeg", "-y", *inputs, "-vf", f"{chain}{self._fades(job)},format=yuv420p"]
        else:
            # Katmanlar görünümden (gren/vinyet) sonra, kararmadan önce: yazı keskin kalır, perde geçişinde birlikte kararır
            fc = [f"[0:v]{chain}[b0]"]
            for i, ov in enumerate(overlays, 1):
                inputs += ["-loop", "1", "-framerate", str(FPS), "-t", f"{dur + 1:.3f}", "-i", str(ov.png)]
                ch = "format=rgba"
                if ov.fade_in > 0:
                    ch += f",fade=t=in:st={ov.t0:.3f}:d={ov.fade_in:.3f}:alpha=1"
                if ov.fade_out > 0:
                    ch += f",fade=t=out:st={max(ov.t0, ov.t1 - ov.fade_out):.3f}:d={ov.fade_out:.3f}:alpha=1"
                fc.append(f"[{i}:v]{ch}[o{i}]")
                fc.append(f"[b{i - 1}][o{i}]overlay=x='{ov.x}':y={ov.y}:format=auto:"
                          f"enable='between(t,{ov.t0:.3f},{ov.t1:.3f})'[b{i}]")
            fc.append(f"[b{len(overlays)}]{self._fades(job).lstrip(',') or 'null'},format=yuv420p[v]")
            cmd = ["ffmpeg", "-y", *inputs, "-filter_complex", ";".join(fc), "-map", "[v]"]
        cmd += ["-frames:v", str(job.frames), "-an", *X264, "-threads", "2", str(tmp)]
        _run(cmd, f"klip {job.key} ({dur:.1f} sn{', imzalı' if overlays else ''})", timeout=900)
        tmp.replace(job.out)
        return job.out

    def _swap_pool(self, origins: dict) -> list[tuple[int, int, Path]]:
        """Short'ta stok/KI kesitinin yerine konabilecek arşiv durağanları: (cümle sırası, bölüm, dosya). Film karesi,
        gazete sayfası, başka kesitin kopyası ve kapak kopyası (Short zaten kapakla açılır) dışarıda kalır."""
        k_of = {tm.sentence.id: k for k, tm in enumerate(self.timings)}
        cover_url = (origins.get("thumb_bg.jpg") or {}).get("url")
        pool = []
        for name, o in sorted(origins.items()):
            if o.get("kind") != "archive" or o.get("media") in ("film", "paper") or o.get("reused") \
                    or o.get("opening") or o.get("thumb") or not name.endswith(".jpg"):
                continue
            if cover_url and o.get("url") == cover_url:
                continue
            k = k_of.get(name.rsplit("_shot", 1)[0])
            p = config.SCENES_DIR / name
            if k is None or not p.exists() or p.stat().st_size <= config.MIN_IMAGE_BYTES:
                continue
            pool.append((k, self.timings[k].sentence.act_id, p))
        return pool

    def _clean_twins(self, jobs: list[ShotJob]) -> dict[int, ShotJob]:
        """Short belgeselin görüntüsünden 9:16 kırpılır. Short'a giren cümlelerin (ve kuyruk payı için sonraki cümlenin)
        klipleri için Short'a özel ikizler üretilir; uzun video değişmez:
          * imzalı klip -> imzasız ikiz (kenardaki imzalar 9:16'da yarım kalırdı)
          * stok/KI/boş kesit -> aynı bölümün en yakın arşiv görseli (SHORT_ARCHIVE_SWAP; Studio 21.12.2026: Short'un
            otomatik kapağında ilgisiz stok karesi çıkıyordu). Yerine konacak arşiv yoksa kesit olduğu gibi kalır."""
        if not (self.plan.short and self.plan.short.sentence_ids):
            return {}
        ids = set(self.plan.short.sentence_ids)
        ks = {k for k, tm in enumerate(self.timings) if tm.sentence.id in ids}
        ks |= {k + 1 for k in ks}
        if self.plan.short.lines:                                # kendi hikâyesi: her cümlenin gerçekten gösterdiği aralık
            try:
                from src.short_renderer import ShortRenderer
                for g in ShortRenderer(self.plan, self.plan.short, self).segments():
                    ks |= {k for k, tm in enumerate(self.timings) if tm.start < g.end and tm.end > g.start}
            except Exception as e:  # noqa: BLE001 - Short yüzünden belgesel durmaz
                log.warning("Short'un görüntü aralıkları bulunamadı: %s", str(e)[:200])
        origins = self._origins() if config.SHORT_ARCHIVE_SWAP else {}
        pool = self._swap_pool(origins) if origins else []
        used = {j.src.name for j in jobs if j.k in ks}           # Short'ta zaten görünen görseller tekrar edilmez
        twins: dict[int, ShotJob] = {}
        swapped = missing = 0
        for i, j in enumerate(jobs):
            if j.k not in ks or j.graphic is not None:
                if j.overlays and j.k in ks:
                    stem = j.out.stem.rsplit("_ov", 1)[0]
                    twins[i] = ShotJob(j.key + "_clean", j.src, j.is_video, j.frames, j.camera, j.fade_in,
                                       j.fade_out, j.out.with_name(f"{stem}.mp4"), j.graphic, j.k, j.t_abs)
                continue
            kind = (origins.get(j.src.name) or {}).get("kind") or ("blank" if j.src.name == "black.jpg" else None)
            if (origins.get(j.src.name) or {}).get("context"):      # dönem filmi etiketsiz gösterilmez
                kind = "stock"
            if origins and kind in ("stock", "ai", "blank"):
                act = self.timings[j.k].sentence.act_id
                free = [c for c in pool if c[2].name not in used]
                free.sort(key=lambda c: (c[1] != act, abs(c[0] - j.k), c[2].name))
                if free:
                    alt = free[0][2]
                    used.add(alt.name)
                    cam = "zoom_in" if j.camera not in ("zoom_in", "zoom_out", "pan_left_to_right",
                                                        "pan_right_to_left") else j.camera
                    h = hashlib.sha1(f"{alt.name}|{alt.stat().st_size}|{j.frames}|{cam}|{j.fade_in}|{j.fade_out}|sw1"
                                     .encode()).hexdigest()[:10]
                    twins[i] = ShotJob(j.key + "_short", alt, False, j.frames, cam, j.fade_in, j.fade_out,
                                       self.clips_dir / f"{j.key}_short_{h}.mp4", None, j.k, j.t_abs)
                    swapped += 1
                    log.info("Short: %s kesiti (%s) yerine arşiv görseli %s", j.key, kind, alt.name)
                    continue
                missing += 1
            if j.overlays:
                stem = j.out.stem.rsplit("_ov", 1)[0]
                twins[i] = ShotJob(j.key + "_clean", j.src, j.is_video, j.frames, j.camera, j.fade_in, j.fade_out,
                                   j.out.with_name(f"{stem}.mp4"), j.graphic, j.k, j.t_abs)
        self.short_swaps = {"archive": swapped, "kept": missing}
        if swapped or missing:
            log.info("Short görüntüsü: %d stok/KI kesiti yerine aynı bölümden arşiv görseli%s.", swapped,
                     f", {missing} kesit için arşiv kalmadı (olduğu gibi)" if missing else "")
        return twins

    def render_clips(self, jobs: list[ShotJob]) -> list[Path]:
        workers = max(1, min(4, (os.cpu_count() or 2) // 2 or 1))
        log.info("%d kesit klibi işleniyor (%d paralel iş)...", len(jobs), workers)
        t0 = time.monotonic()
        with ThreadPoolExecutor(max_workers=workers) as ex:
            outs = list(ex.map(self._render_job, jobs))
        log.info("Klipler hazır (%.1f dk).", (time.monotonic() - t0) / 60)
        return outs

    def concat_video(self, clips: list[Path], name: str = "video_only.mp4") -> Path:
        out = self.work_dir / name
        lst = out.with_suffix(".txt")
        lst.write_text("".join(f"file '{c.resolve().as_posix()}'\n" for c in clips), encoding="utf-8")
        _run(["ffmpeg", "-y", "-f", "concat", "-safe", "0", "-i", str(lst), "-c", "copy", str(out)],
             "video concat")
        return out

    # ================================================================== #
    # 3) Müzik
    # ================================================================== #
    def pick_music(self, need_s: float, avoid: tuple[Path, ...] = ()) -> list[Path]:
        """Havuz: assets/music/<hava>/ klasörleri + classical/ + classical_by/ birlikte; boşsa assets/music/ kökü. Konunun
        havasına uyan parçalar (klasörü o hava ya da config.MUSIC_MOODS) önce çalar; uymayanlar ancak süre dolmazsa.
        avoid: videoda çalmış parçalar, aynı havanın sonuna alınır."""
        mood = getattr(self.plan.seo, "music_mood", "") or ""
        mood = config.MUSIC_OLD_MOODS.get(mood, mood)

        def fits(p: Path) -> int:                        # 0: havaya uyuyor, 1: başka hava, 2: yalnızca zorda
            if p.parent.name in config.MUSIC_FOLDERS:
                return int(bool(mood) and p.parent.name != mood)
            got = next((m for key, m in config.MUSIC_MOODS.items() if key in p.name.lower()), None)
            return 0 if not mood or got is None or mood in got else 1 if got else 2

        def files(*dirs: Path) -> list[Path]:
            return sorted(p for d in dirs if d.is_dir() for p in d.iterdir()
                          if p.is_file() and p.suffix.lower() in MUSIC_EXTS)

        pool: list[Path] = []
        for group in ([config.MUSIC_DIR / d for d in (*config.MUSIC_FOLDERS, "classical", "classical_by")],
                      (config.MUSIC_DIR,)):
            pool = files(*group)
            if pool:
                break
        if not pool:
            return []
        self._rng.shuffle(pool)
        pool.sort(key=lambda p: (fits(p), p in avoid))
        chosen, total = [], 0.0
        while total < need_s and len(chosen) < 12:
            p = pool[len(chosen) % len(pool)]
            d = probe_duration(p)
            if d < 20:
                if len(pool) == 1:
                    break
                pool.remove(p)
                continue
            chosen.append(p)
            total += d - 4.0
        return chosen

    def _music_parts(self) -> list[tuple[float, float]]:
        """Müziğin çaldığı aralıklar (başlangıç, bitiş): büyük kırılmada ve son cümlede müzik susar. Kapalıysa ya da işaret
        yoksa tek aralık, eski davranış."""
        quiet = MUSIC_SILENT_TAIL_S if config.OUTRO_ENABLED else 0.0      # müzik bitiş ekranına taşmaz
        end = max(1.0, self.duration - quiet)
        if not config.MUSIC_TURN:
            return [(0.0, end)]
        finale, twist = self._finale(), self._twist()
        if finale is not None and finale.speech_start > 60:
            end = min(end, finale.speech_start)
        if twist is None or end - twist.end < 30:
            return [(0.0, end)]
        return [(0.0, twist.speech_start), (twist.end + TURN_BACK_S, end)]

    def mix_audio(self, narration: Path) -> Path:
        out = self.work_dir / "mix.m4a"
        T = self.duration
        parts = self._music_parts()
        groups: list[list[Path]] = []
        for a, b in parts:                                # kırılmadan sonra başka bir parça
            groups.append(self.pick_music(b - a, tuple(p for g in groups for p in g)))
        tracks = [p for g in groups for p in g]
        self.music_paths = list(dict.fromkeys(tracks))
        self.music_used = [p.name for p in self.music_paths]
        loud = "loudnorm=I=-14:TP=-1.5:LRA=11"
        if not all(groups):
            log.warning("assets/music içinde müzik yok: yalnızca anlatım kullanılacak.")
            _run(["ffmpeg", "-y", "-i", str(narration), "-af", f"aresample={SR},{loud}",
                  "-ac", "2", "-c:a", "aac", "-b:a", "192k", str(out)], "audio (müziksiz)")
            return out
        log.info("Müzik (%s): %s", getattr(self.plan.seo, "music_mood", "") or "-",
                 " || ".join(", ".join(p.name for p in g) for g in groups))
        log.info("Müzik aralıkları: %s; büyük kırılma: %s, final: %s",
                 " | ".join(f"{_fmt_chapter(a)}-{_fmt_chapter(b)}" for a, b in parts),
                 "sessizlikte, ardından yeni parça" if len(parts) > 1 else "müzik değişmiyor",
                 "sessizlikte" if config.MUSIC_TURN and self._finale() else "müzikli")
        inputs: list[str] = ["-i", str(narration)]
        for p in tracks:
            inputs += ["-i", str(p)]
        norm = f"aresample={SR},aformat=sample_fmts=fltp:channel_layouts=stereo"
        fc = [f"[0:a]{norm},asplit=2[voice][key]"]
        n, beds = 0, []
        for g, ((a, b), group) in enumerate(zip(parts, groups)):
            cur = ""
            for _ in group:                               # parçalar arasında 4 sn yumuşak geçiş
                n += 1
                fc.append(f"[{n}:a]{norm}[m{n}]")
                if cur:
                    fc.append(f"{cur}[m{n}]acrossfade=d=4:c1=tri:c2=tri[x{n}]")
                cur = f"[x{n}]" if cur else f"[m{n}]"
            # son müzik bölümü eskisi gibi yavaşça söner; kırılmadan ve finalden önce kısa sürede susar
            last = g == len(parts) - 1
            fade = 5.0 - (MUSIC_SILENT_TAIL_S if config.OUTRO_ENABLED else 0.0) \
                if last and not (config.MUSIC_TURN and self._finale()) else TURN_FADE_S
            hold = f"apad=whole_dur={parts[g + 1][0]:.3f}," if not last else ""
            fc.append(f"{cur}aloop=loop=-1:size=2147483647,atrim=0:{b - a:.3f},"
                      f"loudnorm=I={MUSIC_LUFS}:TP=-8:LRA=14,aresample={SR},"
                      f"afade=t=in:d=3,afade=t=out:st={max(0.0, b - a - fade):.3f}:d={fade:.3f},"
                      f"{hold}aformat=sample_fmts=fltp:channel_layouts=stereo[bed{g}]")
            beds.append(f"[bed{g}]")
        fc.append(f"{''.join(beds)}concat=n={len(beds)}:v=0:a=1,apad=whole_dur={T:.3f}[bed]")
        # Konuşma varken müzik otomatik kısılır (ducking); cümle aralarında yavaşça geri gelir.
        fc.append("[bed][key]sidechaincompress=threshold=0.015:ratio=6:attack=40:release=900:makeup=1[duck]")
        fc.append(f"[voice][duck]amix=inputs=2:duration=first:normalize=0,{loud}[out]")
        _run(["ffmpeg", "-y", *inputs, "-filter_complex", ";".join(fc), "-map", "[out]",
              "-t", f"{T:.3f}", "-c:a", "aac", "-b:a", "192k", str(out)], "audio mix")
        return out

    # ================================================================== #
    # 4) Altyazı ve bölümler
    # ================================================================== #
    def write_srt(self) -> Path:
        blocks, n = [], 0
        for tm in self.timings:
            words = tm.sentence.text.split()
            if not words:
                continue
            # Dengeli bölme: 13 kelime -> 7+6 (12+1 gibi tek kelimelik kuyruk oluşmaz)
            parts = -(-len(words) // SUB_MAX_WORDS)
            chunks = split_words(words, parts)
            total_chars = sum(len(" ".join(c)) for c in chunks) or 1
            t = tm.speech_start
            span = max(0.5, tm.end - tm.speech_start)
            for c in chunks:
                txt = " ".join(c)
                d = span * len(txt) / total_chars
                n += 1
                if len(txt) > 42 and len(c) > 1:                   # iki satıra böl
                    top, bottom = split_words(c, 2)
                    txt = " ".join(top) + "\n" + " ".join(bottom)
                blocks.append(f"{n}\n{_fmt_srt(t)} --> {_fmt_srt(t + d - 0.05)}\n{txt}\n")
                t += d
        self.srt_path.write_text("\n".join(blocks), encoding="utf-8")
        return self.srt_path

    def write_chapters(self) -> Path:
        lines = [f"{_fmt_chapter(t if i else 0)} {title}" for i, (t, title) in enumerate(self.chapters)]
        valid = len(self.chapters) >= 3 and all(b[0] - a[0] >= 10 for a, b in zip(self.chapters, self.chapters[1:]))
        self.chapters_path.write_text("\n".join(lines) if valid else "", encoding="utf-8")
        return self.chapters_path

    # ================================================================== #
    def render(self) -> Path:
        if not shutil.which("ffmpeg") or not shutil.which("ffprobe"):
            raise RenderError("ffmpeg/ffprobe bulunamadı.")
        t0 = time.monotonic()
        log.info("Render başlıyor: %s", self.plan.working_title)
        narration = self.build_narration()
        jobs = self._plan_jobs()
        twins = self._clean_twins(jobs)
        outs = self.render_clips(jobs + list(twins.values()))
        clips = outs[:len(jobs)]
        if twins:
            video = self.concat_video(clips, "video_signed.mp4")
            clean = list(clips)                     # Short'un kestiği kopya: Short cümlelerinde Short'a özel ikizler
            for n, i in enumerate(twins):
                clean[i] = outs[len(jobs) + n]
            self.concat_video(clean, "video_only.mp4")
        else:                                       # ikiz yok: Short'un kestiği bölgelerde iki kopya aynı olurdu
            video = self.concat_video(clips)
        audio = self.mix_audio(narration)
        tmp = self.final_video.with_suffix(".part.mp4")
        _run(["ffmpeg", "-y", "-i", str(video), "-i", str(audio), "-map", "0:v", "-map", "1:a",
              "-c:v", "copy", "-c:a", "copy", "-t", f"{self.duration:.3f}", "-movflags", "+faststart", str(tmp)],
             "final mux")
        tmp.replace(self.final_video)
        self.write_srt()
        self.write_chapters()
        real = probe_duration(self.final_video)
        stills = sum(1 for j in jobs if not j.is_video and j.graphic is None)
        graphics = sum(1 for j in jobs if j.graphic is not None)
        meta = {"duration_s": round(real, 2), "shots": len(jobs), "video_shots": len(jobs) - stills - graphics,
                "still_shots": stills, "graphics": graphics, "music": self.music_used,
                "signed_clips": sum(1 for j in jobs if j.overlays),
                "short_swaps": getattr(self, "short_swaps", {}),
                "render_minutes": round((time.monotonic() - t0) / 60, 1)}
        (config.OUTPUT_DIR / "render.json").write_text(json.dumps(meta, ensure_ascii=False, indent=2),
                                                       encoding="utf-8")
        log.info("Render tamam: %s (%.1f dk video, %.1f dk işlem)", self.final_video.name, real / 60,
                 meta["render_minutes"])
        return self.final_video
