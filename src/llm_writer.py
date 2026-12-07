"""Yazar zinciri: senaryoyu (anlatı planı + bölümler) yazan modeller, öncelik sırasıyla.

Eskiden Gemini 3.5 Flash 503/kota verdiğinde Gemini zincirinin içindeki zayıf modele (Flash-Lite) düşülüyor,
NVIDIA NIM ancak bütün Gemini modelleri tükenince devreye giriyordu; zayıf senaryo yine de yayına çıkıyordu.

Yazar karşılaştırması (03.12.2026, Operation Gold, aynı araştırma dosyası, yazarlar sırayla):
  * Gemini 3.5 Flash: en iyi metin (somut açılış, olgular bir kez anlatılıyor, akış net), 3,5 dk; ama 503/kota riski.
  * Nemotron 3 Ultra: iki çalışmada da bütün çağrılar hatasız (10-16 dk); metin olgu sıralıyor, aynı dolgu
    cümlelerini bölümler arasında tekrarlıyor, kaynakta olmayan ayrıntı ekliyor. Güvenilir yedek.
  * Mistral Large 4 ve Kimi K3.1 Pro: iki çalışmada da ilk çağrıda 300 sn sınırına takıldı (kullanılmıyor).
Varsayılan sıra (WRITER_MODELS):

    Gemini Pro -> Gemini 3.5 Flash -> Nemotron 3 Ultra -> Gemini Flash-Lite (son çare; kalite bekletmesini tetikler)

'gemini-pro' takma adı çalışma başında anahtarın model listesindeki Gemini Pro adaylarına çevrilir, en yeniden
eskiye (06.12.2026: haftada 2 videoda Pro'nun günlük kotası senaryoya yetiyor). Listede olup erişilemeyen aday
(404 'no longer available to new users', 429 'limit: 0' / 'per day') 0 sn'de elenir ve çalışma boyunca atlanır;
hiçbir Pro çalışmazsa senaryoyu Flash yazar.

Bir model başarısız olursa LLM_PRIMARY_COOLDOWN_S boyunca atlanır, sonra yeniden denenir. Her çağrıyı hangi
modelin yazdığı kaydedilir (plan.critique["writer"]); eleştirmen ve doğrulayıcı bu modelleri sona alır.
"""
from __future__ import annotations

import logging
import re
import time
from collections.abc import Callable, Iterable
from typing import Any, TypeVar

from pydantic import BaseModel

from src import config
from src.llm import LLM, LLMError
from src.llm_judge import JudgeLLM

log = logging.getLogger("makrokontext.writer")

T = TypeVar("T", bound=BaseModel)


def is_gemini(model: str) -> bool:
    return model.startswith("gemini")


PRO_ALIAS = "gemini-pro"
PRO_LATEST = "gemini-pro-latest"          # Google'ın 'en yeni Pro' takma adı; adı kalıba uymayan sürümler için son aday
PRO_MAX_CANDIDATES = 3
# 'gemini-3.5-pro', 'gemini-3-pro-preview', 'gemini-2.5-pro-preview-06-05'; görsel/ses/deneme sürümleri değil
_PRO_RE = re.compile(r"^gemini-(\d+(?:\.\d+)*)-pro(-preview(?:-[0-9-]+)?)?$")


def is_pro(model: str) -> bool:
    model = model.removeprefix("models/")
    return model == PRO_LATEST or bool(_PRO_RE.match(model))


def pro_candidates(names: Iterable[str]) -> list[str]:
    """Listedeki Gemini Pro modelleri, en yeniden eskiye (aynı sürümde kararlı sürüm önizlemeden önce).

    Listede olmak çalışmak demek değil: 07.12.2026'da listedeki 'gemini-2.5-pro' 'no longer available to new users'
    (404) döndü. Bu yüzden tek model değil sıralı adaylar döner; 404 veren aday 0 sn'de elenip sıradakine geçilir."""
    found: dict[str, tuple] = {}
    latest = False
    for n in names:
        n = str(n).removeprefix("models/")
        if n == PRO_LATEST:
            latest = True
        elif m := _PRO_RE.match(n):
            found[n] = (tuple(int(x) for x in m.group(1).split(".")), 0 if m.group(2) else 1)
    out = sorted(found, key=found.__getitem__, reverse=True)[:PRO_MAX_CANDIDATES]
    return out + [PRO_LATEST] if latest else out


def best_pro_model(names: Iterable[str]) -> str:
    """Listedeki en yeni Gemini Pro (aynı sürümde kararlı sürüm önizlemeden önce)."""
    return next(iter(pro_candidates(names)), "")


def _list_gemini_models() -> list[str]:
    from google import genai
    from google.genai import types

    if not config.GEMINI_API_KEY:
        raise LLMError("GEMINI_API_KEY eksik")
    client = genai.Client(api_key=config.GEMINI_API_KEY, http_options=types.HttpOptions(timeout=30_000))
    out = []
    for m in client.models.list():
        actions = getattr(m, "supported_actions", None) or []
        if actions and "generateContent" not in actions:
            continue
        out.append(str(getattr(m, "name", "")))
    return out


def resolve_models(models: list[str], lister: Callable[[], Iterable[str]] | None = None) -> list[str]:
    """'gemini-pro' takma adını anahtarın listesindeki Pro adaylarına (en yeniden eskiye) çevirir; yoksa çıkarır."""
    if PRO_ALIAS not in models:
        return models
    try:
        pros = pro_candidates((lister or _list_gemini_models)())
    except Exception as e:                 # liste alınamadı: Pro atlanır, zincirin geri kalanı çalışır
        log.warning("Gemini model listesi alınamadı (%s); senaryo Pro olmadan yazılacak.", str(e)[:160])
        pros = []
    rest = [m for m in models if m != PRO_ALIAS]
    if pros:
        log.info("Senaryo yazarı: Gemini Pro, adaylar sırayla: %s (erişimi olmayan 0 sn'de elenir); yedekler: %s",
                 ", ".join(pros), ", ".join(rest))
    else:
        log.warning("Erişilebilir Gemini Pro modeli yok; senaryoyu %s yazacak.", rest[0] if rest else "-")
    out: list[str] = []
    for m in models:
        out += pros if m == PRO_ALIAS else [m]
    return list(dict.fromkeys(out))


def _provider(model: str) -> Any:
    """Tek modelli, kendi içinde başka sağlayıcıya düşmeyen istemci (düşüşü zincir yönetir)."""
    if is_gemini(model):
        return LLM(models=[model], timeout_s=config.WRITER_PRO_TIMEOUT_S if is_pro(model) else None)
    p = JudgeLLM(None, models=[model])  # type: ignore[arg-type]
    if not p.active:
        raise LLMError("NVIDIA_API_KEY yok veya NIM kapalı")
    p.timeout = float(config.WRITER_TIMEOUT_S)
    p.budget_s = float(config.WRITER_NIM_BUDGET_S)
    p.min_tokens = config.WRITER_NIM_MAX_TOKENS       # düşünen modeller 16000'de boş yanıt veriyordu
    return p


class WriterChain:
    def __init__(self, models: list[str] | None = None, factory: Callable[[str], Any] | None = None,
                 cooldown_s: float | None = None):
        self.models = resolve_models(list(dict.fromkeys(models or config.WRITER_MODELS)))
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

    def primary(self) -> str:
        """Kalıcı olarak elenmemiş ilk yazar (erişimi olmayan Pro adayları sayılmaz)."""
        return next((m for m in self.models if self._down_until.get(m, 0.0) != float("inf")), self.models[0])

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
                errors.append(f"{model}: {str(e)[:160]}")
                if model in (getattr(client, "dead", None) or ()):
                    # 404 / model kaldırıldı / günlük kota bitti: bu çalıştırmada bir daha denenmez
                    self._down_until[model] = float("inf")
                    log.warning("[%s] yazar %s kullanılamıyor, bu çalıştırmada atlanacak: %s", label, model,
                                str(e)[:300])
                    continue
                self._down_until[model] = time.monotonic() + self.cooldown_s
                log.warning("[%s] yazar %s başarısız (%.0f sn), %d dk sıradaki yazar kullanılacak: %s", label, model,
                            time.monotonic() - t0, self.cooldown_s // 60, str(e)[:200])
                continue
            self.last_model = model
            self.used.setdefault(model, []).append(label)
            primary = self.primary()
            if model != primary:
                log.warning("[%s] bu bölümü yedek yazar %s yazdı (birinci yazar: %s).", label, model, primary)
            else:
                log.info("[%s] yazar: %s (%.0f sn)", label, model, time.monotonic() - t0)
            return out
        raise LLMError(f"[{label}] hiçbir yazar modeli çalışmadı: " + " | ".join(errors))
