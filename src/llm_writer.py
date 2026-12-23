"""Yazar zinciri: senaryoyu (anlatı planı, bölümler, cümle onarımı) yazan modeller.

21.12.2026, kota paketi (kanal sahibinin kararı): Gemini 4 Helium yazar, 4 Hydrogen yedek yazardır. Aynı kısa
Paganini metninde Helium 43 sn'de belirgin biçimde daha canlı yazdı; o güne kadarki yazar (3.5 Flash adıyla çağrılan
3.6 Flash) 170-187 sn'de tekdüze yazıyor ve adları tekrarlıyordu.

  * Asıl yazarların (Helium, Hydrogen) kotası yalnızca senaryo içindir: başka hiçbir iş onları kullanmaz.
  * Biri yoğunsa (503) hemen öbürüne geçilir. İkisi de yoğunsa uzun aralıklarla (5 ve 15 dk) en çok 3 tur
    denenir: başarısız istek de günlük haktan düştüğü için beklemek ısrar etmekten ucuzdur. Bir çalışmada toplam
    bekleme WRITER_WAIT_TOTAL_S ile sınırlıdır.
  * Bütün turlar boşa çıkarsa o çağrıyı 3.6 Flash, olmazsa 3.8 Flash yazar.
  * Flash-Lite senaryo yazmaz. Hiçbir güçlü model yazamazsa LLMError yükselir; sonraki saat biten bölümlerden devam
    eder (src/held.py, yarım senaryo).

Her çağrıyı hangi modelin yazdığı kaydedilir (plan.critique["writer"]); eleştirmen bu modelleri sona alır.
"""
from __future__ import annotations

import logging
import time
from typing import Any, TypeVar

from pydantic import BaseModel

from src import config
from src.llm import LLM, LLMError

log = logging.getLogger("makrokontext.writer")

T = TypeVar("T", bound=BaseModel)


class WriterChain:
    def __init__(self, models: list[str] | None = None, llm: LLM | None = None):
        self.models = list(dict.fromkeys(m for m in models or config.WRITER_MODELS if m))
        if not self.models:
            raise LLMError("WRITER_MODELS boş")
        n = max(1, config.WRITER_MAIN_COUNT)
        self.main, self.reserve = self.models[:n], self.models[n:]
        self.llm = llm or LLM(timeout_s=config.WRITER_TIMEOUT_S)
        self.used: dict[str, list[str]] = {}       # model -> yazdığı çağrıların etiketleri (arc, act1, ...)
        self.last_model = ""
        self._rest_until = 0.0                     # asıl yazarlar hiçbir turda yanıt vermediyse: bu ana kadar tek tur

    @property
    def calls(self) -> int:
        return self.llm.calls

    def describe(self) -> str:
        return f"{' / '.join(self.main)}; yedek: {', '.join(self.reserve) or '-'}"

    def main_model(self) -> str:
        """Senaryonun çoğunu yazan model (en çok çağrı)."""
        return max(self.used, key=lambda m: len(self.used[m]), default="")

    def _waits(self) -> tuple[float, ...]:
        """Turlar arası beklemeler: çalışmanın bekleme payına sığan kadarı, en az ilki."""
        left, out = config.WRITER_WAIT_TOTAL_S - getattr(self.llm, "waited_s", 0.0), []
        for w in config.WRITER_ROUND_WAITS_S:
            if out and sum(out) + w > left:
                break
            out.append(w)
        return tuple(out)

    def generate_json(self, prompt: str, schema: type[T], *, label: str = "json", **kw: Any) -> T:
        t0 = time.monotonic()
        waits = () if t0 < self._rest_until else self._waits()
        out = self.llm.generate_json(prompt, schema, label=label, main=self.main, last_resort=self.reserve,
                                     waits=waits, **kw)
        model = self.last_model = self.llm.last_model
        self.used.setdefault(model, []).append(label)
        if model in self.reserve:
            self._rest_until = time.monotonic() + config.WRITER_REST_S
            log.warning("[%s] asıl yazarlar yanıt vermedi, bu bölümü %s yazdı.", label, model)
        else:
            log.info("[%s] yazar: %s (%.0f sn)", label, model, time.monotonic() - t0)
        return out
