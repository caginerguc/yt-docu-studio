"""Yazar zinciri: senaryoyu (anlatı planı + bölümler) yazan modeller, öncelik sırasıyla.

Eskiden Gemini 3.5 Flash 503/kota verdiğinde Gemini zincirinin içindeki zayıf modele (Flash-Lite) düşülüyor,
NVIDIA NIM ancak bütün Gemini modelleri tükenince devreye giriyordu; zayıf senaryo yine de yayına çıkıyordu.

Yazar karşılaştırması (03.12.2026, Operation Gold, aynı araştırma dosyası, yazarlar sırayla):
  * Gemini 3.5 Flash: en iyi metin (somut açılış, olgular bir kez anlatılıyor, akış net), 3,5 dk; ama 503/kota riski.
  * Nemotron 3 Ultra: iki çalışmada da bütün çağrılar hatasız (10-16 dk); metin olgu sıralıyor, aynı dolgu
    cümlelerini bölümler arasında tekrarlıyor, kaynakta olmayan ayrıntı ekliyor. Güvenilir yedek.
  * Mistral Large 4 ve Kimi K3.1 Pro: iki çalışmada da ilk çağrıda 300 sn sınırına takıldı (kullanılmıyor).
Varsayılan sıra (WRITER_MODELS):

    Gemini 3.5 Flash -> Nemotron 3 Ultra -> Gemini Flash-Lite (son çare; kalite bekletmesini tetikler)

Bir model başarısız olursa LLM_PRIMARY_COOLDOWN_S boyunca atlanır, sonra yeniden denenir. Her çağrıyı hangi
modelin yazdığı kaydedilir (plan.critique["writer"]); eleştirmen ve doğrulayıcı bu modelleri sona alır.
"""
from __future__ import annotations

import logging
import time
from collections.abc import Callable
from typing import Any, TypeVar

from pydantic import BaseModel

from src import config
from src.llm import LLM, LLMError
from src.llm_judge import JudgeLLM

log = logging.getLogger("makrokontext.writer")

T = TypeVar("T", bound=BaseModel)


def is_gemini(model: str) -> bool:
    return model.startswith("gemini")


def _provider(model: str) -> Any:
    """Tek modelli, kendi içinde başka sağlayıcıya düşmeyen istemci (düşüşü zincir yönetir)."""
    if is_gemini(model):
        return LLM(models=[model])
    p = JudgeLLM(None, models=[model])  # type: ignore[arg-type]
    if not p.active:
        raise LLMError("NVIDIA_API_KEY yok veya NIM kapalı")
    p.timeout = float(config.WRITER_TIMEOUT_S)
    p.budget_s = float(config.WRITER_NIM_BUDGET_S)
    return p


class WriterChain:
    def __init__(self, models: list[str] | None = None, factory: Callable[[str], Any] | None = None,
                 cooldown_s: float | None = None):
        self.models = list(dict.fromkeys(models or config.WRITER_MODELS))
        if not self.models:
            raise LLMError("WRITER_MODELS boş")
        self._factory = factory or _provider
        self._clients: dict[str, Any] = {}
        self._down_until: dict[str, float] = {}
        self.cooldown_s = config.LLM_PRIMARY_COOLDOWN_S if cooldown_s is None else cooldown_s
        self.used: dict[str, list[str]] = {}       # model -> yazdığı çağrıların etiketleri (arc, act1, ...)
        self.calls = 0
        self.last_model = ""

    def describe(self) -> str:
        return " -> ".join(self.models)

    def main_model(self) -> str:
        """Senaryonun çoğunu yazan model (en çok çağrı)."""
        return max(self.used, key=lambda m: len(self.used[m]), default="")

    def _client(self, model: str) -> Any:
        if model not in self._clients:
            self._clients[model] = self._factory(model)
        return self._clients[model]

    def generate_json(self, prompt: str, schema: type[T], *, label: str = "json", **kw: Any) -> T:
        kw.pop("use_secondary", None)
        kw.pop("allow_fallback", None)
        now = time.monotonic()
        ready = [m for m in self.models if self._down_until.get(m, 0.0) <= now]
        # hepsi beklemedeyse en kısa süre önce düşen değil, sıradaki ilk model yine de denenir
        order = ready or [m for m in self.models if self._down_until.get(m, 0.0) != float("inf")]
        errors: list[str] = []
        for model in order:
            try:
                client = self._client(model)
            except LLMError as e:          # anahtar yok: bu çalıştırmada bir daha denenmez
                self._down_until[model] = float("inf")
                errors.append(f"{model}: {e}")
                continue
            extra = {"use_secondary": False} if is_gemini(model) else {"allow_fallback": False}
            t0 = time.monotonic()
            self.calls += 1
            try:
                out = client.generate_json(prompt, schema, label=label, **kw, **extra)
            except LLMError as e:
                self._down_until[model] = time.monotonic() + self.cooldown_s
                errors.append(f"{model}: {str(e)[:160]}")
                log.warning("[%s] yazar %s başarısız (%.0f sn), %d dk sıradaki yazar kullanılacak: %s", label, model,
                            time.monotonic() - t0, self.cooldown_s // 60, str(e)[:200])
                continue
            self.last_model = model
            self.used.setdefault(model, []).append(label)
            if model != self.models[0]:
                log.warning("[%s] bu bölümü yedek yazar %s yazdı (birinci yazar: %s).", label, model, self.models[0])
            else:
                log.info("[%s] yazar: %s (%.0f sn)", label, model, time.monotonic() - t0)
            return out
        raise LLMError(f"[{label}] hiçbir yazar modeli çalışmadı: " + " | ".join(errors))
