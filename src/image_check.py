"""Görsel denetimi: arşiv ya da stok görüntüsü, videoya girmeden önce o anda söylenen cümleye uyuyor mu?

Neden (21.12.2026): kaynaklar yalnızca başlık ve etiketle eşleştiriliyordu, resme kimse bakmıyordu. Paganini
belgeselinin denemesinde 143 karenin yaklaşık yarısı metinle bağlantısızdı (bilgisayar faresi, civcivler, ofis
çalışanları, New York silüeti).

Nasıl: Gemini Decision 2 (yalnızca puan veren küçük model; ücretsiz günde 10.000 istek, dakikada 50.000 belirteç)
iki soruyu yanıtlar: resim konuyla açıkça bağlantılı mı (0-1) ve cümleye ne kadar uyuyor (0-4). İkisinin ortalaması
tek puandır (0-1):
  * IMAGE_FIT_STRICT ve üstü: "uygun", hemen kullanılır.
  * IMAGE_FIT_LOOSE ve üstü: "idare eder": stok görüntüde yeterli (Symbolbild zaten yalnızca hava verir); arşiv
    görselinde yedek kalır, önce daha iyi aday ve kanıt kartı denenir.
  * altı: kullanılmaz, sıradaki adaya geçilir.
Kendi çizdiğimiz grafikler, kartlar, belge sayfaları ve yapay zekâ görselleri denetlenmez.

Denetim üretimi hiçbir zaman durdurmaz: servis yanıt vermezse görsel eskisi gibi kabul edilir, art arda
FAILS_MAX hatada denetim o çalışma için kapanır. Tamamen kapatmak için IMAGE_CHECK=0.
"""
from __future__ import annotations

import base64
import logging
import re
import subprocess
import threading
import time
from collections import Counter
from io import BytesIO
from pathlib import Path
from typing import Any, Callable

import requests
from PIL import Image

from src import config, usage

log = logging.getLogger("makrokontext.imagecheck")

URL = "https://generativelanguage.googleapis.com/v1beta/decisions"
EDGE = 512                 # gönderilen resmin uzun kenarı (~900 belirteç)
TIMEOUT_S = 40
MIN_INTERVAL_S = 1.25      # 50.000 belirteç/dk sınırı: dakikada ~48 resim, bütün iş parçacıkları için ortak
FAILS_MAX = 5
FIT, OK, NO, SKIP = "uygun", "idare eder", "uymuyor", "denetlenmedi"

QUESTIONS = {
    "passt": {"type": "noul", "instructions": (
        "Judge only the picture itself; ignore labels, stamps and captions printed on it. Is the picture clearly "
        "connected to this story: a person, place, object, document or historical setting that belongs to it? "
        "Answer no for pictures that merely share a word with the narration, for modern offices, computers, skylines, "
        "animals or people that have nothing to do with the story, and for blank or unreadable pictures.")},
    "stufe": {"type": "score", "instructions": "How well does the picture fit the sentence spoken over it?",
              "criteria": ["unrelated or misleading", "generic filler", "loosely fitting mood picture",
                           "shows the topic", "shows exactly what the sentence talks about"]},
}


def picture_bytes(path: Path) -> bytes | None:
    """Denetime gönderilecek küçük JPEG; videoda ortadaki kare."""
    try:
        if path.suffix.lower() == ".mp4":
            dur = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0",
                                  str(path)], capture_output=True, text=True, timeout=30).stdout.strip()
            raw = subprocess.run(["ffmpeg", "-v", "error", "-ss", f"{min(float(dur or 0) / 2, 8):.2f}", "-i", str(path),
                                  "-frames:v", "1", "-f", "image2pipe", "-c:v", "mjpeg", "-"],
                                 capture_output=True, timeout=60).stdout
        else:
            raw = path.read_bytes()
        with Image.open(BytesIO(raw)) as im:
            im = im.convert("RGB")
            im.thumbnail((EDGE, EDGE), Image.LANCZOS)
            buf = BytesIO()
            im.save(buf, "JPEG", quality=82)
            return buf.getvalue()
    except (OSError, ValueError, subprocess.SubprocessError) as e:
        log.debug("Denetim karesi alınamadı (%s): %s", path.name, e)
        return None


class ImageCheck:
    def __init__(self, plan: Any, post: Callable[..., Any] | None = None, sleep: Callable[[float], None] = time.sleep):
        self.ok = config.IMAGE_CHECK and bool(config.GEMINI_API_KEY)
        self._post = post or requests.post
        self._sleep = sleep
        self._lock = threading.Lock()
        self._next = 0.0
        self._fails = 0
        self.stats: Counter = Counter()
        self.log: list[dict] = []                    # her denetimin kaydı (media_report.json; eşik ayarı için)
        sents = plan.sentences()
        self._text = {s.id: (sents[i - 1].text if i else "", s.text) for i, s in enumerate(sents)
                      if getattr(s, "text", "")}
        who = str(getattr(plan, "central_figure", "") or "")
        where = " ".join(x for x in (str(getattr(plan, "case_place", "") or ""), str(getattr(plan, "case_year", "") or ""))
                         if x)
        self._story = (f"One shot of a German history documentary: '{getattr(plan, 'working_title', '')}'."
                       + (f" Central figure: {who}." if who else "") + (f" Setting: {where}." if where else ""))

    # ------------------------------------------------------------------ #
    def _wait_turn(self) -> None:
        with self._lock:
            now = time.monotonic()
            start = max(now, self._next)
            self._next = start + MIN_INTERVAL_S
        if start > now:
            self._sleep(start - now)

    def _ask(self, sentence_id: str, jpeg: bytes, title: str) -> float | None:
        prev, text = self._text[sentence_id]
        prompt = (f"{self._story}\n" + (f"Sentence before: {prev}\n" if prev else "") +
                  f"Narration spoken over this shot: {text}\n" +
                  (f"Archive title of the picture (may be imprecise): {title[:200]}" if title else ""))
        body = {"model": config.IMAGE_CHECK_MODEL, "questions": QUESTIONS, "input": [
            {"type": "text", "text": prompt},
            {"type": "image", "mime_type": "image/jpeg", "data": base64.b64encode(jpeg).decode()}]}
        err = ""
        for attempt in range(3):
            self._wait_turn()
            try:
                try:
                    r = self._post(URL, headers={"x-goog-api-key": config.GEMINI_API_KEY}, json=body, timeout=TIMEOUT_S)
                except requests.RequestException:             # istek gitti, yanıt gelmedi: Google yine de sayar
                    usage.count(config.IMAGE_CHECK_MODEL, ok=False)
                    raise
                if r.status_code != 429:                      # 429 haktan düşmez
                    usage.count(config.IMAGE_CHECK_MODEL, ok=r.status_code == 200)
                if r.status_code == 200:
                    a = r.json()["answers"]
                    return round((float(a["passt"]["noul"]) + float(a["stufe"]["score"]) / 4) / 2, 3)
                err = f"HTTP {r.status_code} {' '.join(r.text.split())[:160]}"
                if r.status_code == 429:
                    m = re.search(r"retry(?:Delay)?\W{1,6}(?:in )?(\d+(?:\.\d+)?)\s*s", r.text, re.I)
                    with self._lock:                                   # sınır herkes için: bütün iş parçacıkları bekler
                        self._next = max(self._next, time.monotonic() + min(float(m.group(1)) if m else 20.0, 60.0) + 1)
                    continue
                if r.status_code < 500:
                    break
            except (requests.RequestException, KeyError, TypeError, ValueError) as e:
                err = f"{type(e).__name__}"
            self._sleep(3 * (attempt + 1))
        with self._lock:
            self._fails += 1
            self.stats["hata"] += 1
            off = self._fails >= FAILS_MAX and self.ok
            if off:
                self.ok = False
        log.warning("Görsel denetimi yanıt vermedi, görsel denetlenmeden kabul edildi: %s", err)
        if off:
            log.warning("Görsel denetimi %d kez art arda yanıt vermedi, bu çalışmada kapatıldı.", FAILS_MAX)
        return None

    def verdict(self, sentence_id: str, path: Path, title: str = "", provider: str = "") -> tuple[str, float]:
        """(karar, puan). Cümlesi olmayan görsel (kapak arka planı) ve denetlenemeyen görsel: SKIP."""
        if not self.ok or sentence_id not in self._text:
            return SKIP, 1.0
        jpeg = picture_bytes(path)
        if jpeg is None:
            return SKIP, 1.0
        score = self._ask(sentence_id, jpeg, title)
        if score is None:
            return SKIP, 1.0
        v = FIT if score >= config.IMAGE_FIT_STRICT else OK if score >= config.IMAGE_FIT_LOOSE else NO
        with self._lock:
            self._fails = 0
            self.stats[v] += 1
            self.log.append({"shot": path.stem, "provider": provider, "title": " ".join(title.split())[:120],
                             "score": score, "verdict": v})
        return v, score

    def summary(self) -> str:
        n = sum(self.stats[v] for v in (FIT, OK, NO))
        return (f"{n} görüntüye bakıldı: {self.stats[FIT]} uygun, {self.stats[OK]} idare eder, {self.stats[NO]} uymuyor"
                + (f"; {self.stats['hata']} kez yanıt alınamadı" if self.stats["hata"] else ""))
