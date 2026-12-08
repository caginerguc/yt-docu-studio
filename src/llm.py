"""Gemini sarmalayıcı: hız sınırlama, retry/backoff, model yedekleme, şema doğrulama.

Davranış özeti
  * 503/429/5xx  -> üstel bekleme ile aynı modelde tekrar dene, tükenirse sıradaki modele geç.
  * 404 / "model yok" / günlük kota bitti -> modeli çalışma boyunca devre dışı bırak, zinciri kır(ma).
  * Şema veya doğrulama hatası -> hatayı modele geri bildirerek yeniden iste (aynı model).
  * Kimlik doğrulama gibi kalıcı hatalar -> döngüye girmeden hemen yükselt.
  * Tüm Gemini modelleri başarısızsa ve `secondary` (NVIDIA NIM) tanımlıysa istek oraya gider; ardından
    LLM_PRIMARY_COOLDOWN_S boyunca çağrılar doğrudan NIM'e yönlenir (Gemini kesintisinde dakikalarca beklenmez).
"""
from __future__ import annotations

import json
import logging
import random
import re
import threading
import time
from typing import Any, Callable, TypeVar

from pydantic import BaseModel

from src import config

log = logging.getLogger("makrokontext.llm")
T = TypeVar("T", bound=BaseModel)


class LLMError(RuntimeError):
    """Tüm modeller/denemeler tükendi veya kalıcı hata alındı."""


class _EmptyResponse(Exception):
    pass


class _Hung(Exception):
    pass


def call_with_deadline(fn: Callable[[], Any], seconds: float, name: str = "llm-call") -> Any:
    """fn'i en fazla `seconds` bekler. Kütüphanenin kendi zaman aşımı işlemediğinde de akış sürer: takılan
    iş parçacığı arka planda (daemon) kalır, çağıran _Hung alır ve sıradaki modele geçer."""
    box: dict[str, Any] = {}

    def run() -> None:
        try:
            box["value"] = fn()
        except BaseException as e:  # noqa: BLE001 - çağırana aynen iletilir
            box["error"] = e

    t = threading.Thread(target=run, name=name, daemon=True)
    t.start()
    t.join(seconds)
    if t.is_alive():
        raise _Hung(f"{seconds:.0f} sn içinde yanıt gelmedi (istek takıldı)")
    if "error" in box:
        raise box["error"]
    return box["value"]


_DEAD_PAT = re.compile(
    r"not found|is not supported|no longer available|deprecated|does not exist|unsupported model|"
    r"shut ?down|retired",
    re.I,
)
_RETRY_PAT = re.compile(
    r"unavailable|overloaded|high demand|resource_exhausted|deadline|timed? ?out|temporarily|internal|disconnected|connection|protocol|reset|eof",
    re.I,
)
_OVERLOAD_PAT = re.compile(r"high demand|overloaded|503|unavailable", re.I)
_DAILY_PAT = re.compile(r"per ?day|daily|requests_per_day", re.I)
_ZERO_QUOTA_PAT = re.compile(r"limit: ?0\b")      # ücretsiz katmanda bu modele hiç kota yok
_RETRY_CODES = {408, 429, 500, 502, 503, 504}


def _code_of(exc: BaseException) -> int | None:
    code = getattr(exc, "code", None)
    if isinstance(code, int):
        return code
    m = re.search(r"\b([45]\d\d)\b", str(exc))
    return int(m.group(1)) if m else None


def classify_error(exc: BaseException) -> str:
    """'retry' | 'dead' | 'fatal'"""
    code, msg = _code_of(exc), str(exc)
    if code == 404:
        return "dead"
    if code == 429:
        return "dead" if _DAILY_PAT.search(msg) or _ZERO_QUOTA_PAT.search(msg) else "retry"
    if code in (400, 403) and _DEAD_PAT.search(msg):
        return "dead"
    if code in _RETRY_CODES or _RETRY_PAT.search(msg):
        return "retry"
    return "fatal"


def image_parts(images: list[bytes]) -> list[Any]:
    """Görsel girdi (JPEG baytları) -> Gemini içerik parçaları; her görselin önünde 'Image k:' etiketi."""
    from google.genai import types  # tembel import

    out: list[Any] = []
    for k, data in enumerate(images, 1):
        out += [f"Image {k}:", types.Part.from_bytes(data=data, mime_type="image/jpeg")]
    return out


def _strip_fences(text: str) -> str:
    t = text.strip()
    if t.startswith("```"):
        t = re.sub(r"^```[a-zA-Z]*\s*", "", t)
        t = re.sub(r"\s*```$", "", t)
    return t.strip()


def _default_config_builder(**kw: Any) -> Any:
    from google.genai import types  # tembel import: test ortamında SDK şart değil

    safety = None
    try:
        cats = ("HARM_CATEGORY_HARASSMENT", "HARM_CATEGORY_HATE_SPEECH",
                "HARM_CATEGORY_SEXUALLY_EXPLICIT", "HARM_CATEGORY_DANGEROUS_CONTENT")
        # Savaş/istihbarat/soykırım gibi tarihsel konular için eşik gevşetilir (Gemini politikaları içinde).
        safety = [types.SafetySetting(category=c, threshold="BLOCK_ONLY_HIGH") for c in cats]
    except Exception:  # eski SDK
        safety = None
    if safety:
        kw["safety_settings"] = safety
    return types.GenerateContentConfig(**kw)


class LLM:
    def __init__(self, client: Any = None, models: list[str] | None = None,
                 config_builder: Callable[..., Any] | None = None, sleep: Callable[[float], None] = time.sleep,
                 timeout_s: float | None = None):
        # timeout_s: tek çağrının zaman aşımı (Pro yazar uzun düşünür); yoksa LLM_REQUEST_TIMEOUT_S
        self.request_timeout_s = float(timeout_s or config.LLM_REQUEST_TIMEOUT_S)
        self.hard_timeout_s = max(float(config.LLM_HARD_TIMEOUT_S), self.request_timeout_s + 60)
        if client is None:
            from google import genai  # tembel import
            from google.genai import types

            if not config.GEMINI_API_KEY:
                raise LLMError("GEMINI_API_KEY eksik.")
            # Zaman aşımı (ms): yanıt gelmezse 'timed out' hatası -> yeniden deneme / sıradaki model / NIM
            client = genai.Client(api_key=config.GEMINI_API_KEY,
                                  http_options=types.HttpOptions(timeout=int(self.request_timeout_s * 1000)))
        self.client = client
        chain = models or [config.TEXT_MODEL, *config.TEXT_FALLBACK_MODELS]
        self.models = list(dict.fromkeys(m for m in chain if m))
        self.dead: set[str] = set()
        self._build = config_builder or _default_config_builder
        self._sleep = sleep
        self._last_call = 0.0
        self.calls = 0
        # Yedek sağlayıcı: generate_json/generate_text(..., allow_fallback=False) sunan nesne (JudgeLLM)
        self.secondary: Any = None
        self.secondary_calls = 0
        self._primary_down_until = 0.0

    # ------------------------------------------------------------------ #
    def _throttle(self) -> None:
        wait = config.LLM_MIN_INTERVAL_S - (time.monotonic() - self._last_call)
        if wait > 0:
            self._sleep(wait)
        self._last_call = time.monotonic()

    def _backoff(self, attempt: int) -> float:
        return min(config.LLM_BACKOFF_BASE_S * 2 ** (attempt - 1), config.LLM_BACKOFF_MAX_S) + random.uniform(0, 2)

    def _run(self, prompt: str, cfg_kw: dict[str, Any], parse: Callable[[str], Any], label: str,
             images: list[bytes] | None = None) -> Any:
        models = [m for m in self.models if m not in self.dead]
        if not models:
            raise LLMError("Kullanılabilir model kalmadı (hepsi devre dışı).")
        last_err: BaseException | None = None

        for model in models:
            feedback = ""
            for attempt in range(1, config.LLM_MAX_RETRIES + 1):
                self._throttle()
                try:
                    self.calls += 1
                    contents, gen_cfg = prompt + feedback, self._build(**cfg_kw)
                    if images:
                        contents = [*image_parts(images), contents]
                    resp = call_with_deadline(
                        lambda m=model, c=contents, g=gen_cfg: self.client.models.generate_content(
                            model=m, contents=c, config=g),
                        self.hard_timeout_s, name=f"gemini-{label}")
                    text = (getattr(resp, "text", None) or "").strip()
                    if not text:
                        raise _EmptyResponse("boş yanıt")
                except _Hung as e:
                    last_err = e
                    log.warning("[%s] %s: %s; sıradaki modele geçiliyor.", label, model, e)
                    break
                except _EmptyResponse as e:
                    last_err = e
                    log.warning("[%s] %s boş yanıt (deneme %d)", label, model, attempt)
                    self._sleep(self._backoff(attempt))
                    continue
                except Exception as e:  # SDK hataları
                    last_err = e
                    kind = classify_error(e)
                    if kind == "dead":
                        self.dead.add(model)
                        log.warning("[%s] %s devre dışı bırakıldı: %s", label, model, " ".join(str(e).split())[:400])
                        break
                    if kind == "retry":
                        if _OVERLOAD_PAT.search(str(e)) and attempt >= config.LLM_OVERLOAD_RETRIES:
                            log.warning("[%s] %s aşırı yoğun (%d deneme), sıradaki modele geçiliyor.",
                                        label, model, attempt)
                            break
                        wait = self._backoff(attempt)
                        log.warning("[%s] %s geçici hata (deneme %d/%d), %.0fs bekleniyor: %s",
                                    label, model, attempt, config.LLM_MAX_RETRIES, wait, str(e)[:120])
                        self._sleep(wait)
                        continue
                    raise LLMError(f"[{label}] kalıcı hata ({model}): {e}") from e

                try:
                    return parse(text)
                except (ValueError, TypeError) as e:  # pydantic.ValidationError ve JSONDecodeError ValueError alt sınıfıdır
                    last_err = e
                    feedback = (
                        "\n\n[SYSTEM NOTE: your previous answer was rejected: "
                        f"{str(e)[:700]} Fix every point and return the complete answer again.]"
                    )
                    log.warning("[%s] %s doğrulama reddi (deneme %d): %s", label, model, attempt, str(e)[:160])
            else:
                log.warning("[%s] %s denemeleri tükendi, sıradaki modele geçiliyor.", label, model)

        raise LLMError(f"[{label}] tüm modeller/denemeler başarısız. Son hata: {last_err}")

    # ------------------------------------------------------------------ #
    def _dispatch(self, label: str, primary: Callable[[], Any], secondary: Callable[[Any], Any],
                  use_secondary: bool) -> Any:
        sec = self.secondary if use_secondary else None
        if sec is not None and time.monotonic() < self._primary_down_until:
            log.info("[%s] Gemini az önce yanıt vermedi; doğrudan yedek sağlayıcı (NVIDIA NIM) kullanılıyor.", label)
            try:
                self.secondary_calls += 1
                return secondary(sec)
            except LLMError as e:
                log.warning("[%s] yedek sağlayıcı başarısız, Gemini yeniden deneniyor: %s", label, str(e)[:200])
        try:
            return primary()
        except LLMError as e:
            if sec is None:
                raise
            self._primary_down_until = time.monotonic() + config.LLM_PRIMARY_COOLDOWN_S
            log.warning("[%s] Gemini kullanılamadı, yedek sağlayıcıya (NVIDIA NIM) geçiliyor: %s", label, str(e)[:200])
            self.secondary_calls += 1
            try:
                return secondary(sec)
            except LLMError as e2:
                raise LLMError(f"[{label}] Gemini ve yedek sağlayıcı başarısız. Gemini: {e} | NIM: {e2}") from e2

    def generate_text(self, prompt: str, *, system: str | None = None, temperature: float = 0.7,
                      max_output_tokens: int | None = None, label: str = "text", use_secondary: bool = True) -> str:
        kw: dict[str, Any] = {"temperature": temperature}
        if system:
            kw["system_instruction"] = system
        if max_output_tokens:
            kw["max_output_tokens"] = max_output_tokens
        return self._dispatch(
            label, lambda: self._run(prompt, kw, lambda t: t, label),
            lambda sec: sec.generate_text(prompt, system=system, temperature=temperature,
                                          max_output_tokens=max_output_tokens, label=label, allow_fallback=False),
            use_secondary)

    def generate_json(self, prompt: str, schema: type[T], *, system: str | None = None,
                      temperature: float = 0.5, validate: Callable[[T], None] | None = None,
                      max_output_tokens: int | None = None, label: str = "json", use_secondary: bool = True,
                      images: list[bytes] | None = None) -> T:
        """images: JPEG baytları (görsel girdi). Yedek sağlayıcı (NIM) yalnızca metin aldığı için o zaman kullanılmaz."""
        kw: dict[str, Any] = {
            "temperature": temperature,
            "response_mime_type": "application/json",
            "response_schema": schema,
        }
        if system:
            kw["system_instruction"] = system
        if max_output_tokens:
            kw["max_output_tokens"] = max_output_tokens

        def parse(text: str) -> T:
            obj = schema.model_validate_json(_strip_fences(text))
            if validate:
                validate(obj)  # ValueError fırlatırsa modele geri bildirim gider
            return obj

        return self._dispatch(
            label, lambda: self._run(prompt, kw, parse, label, images),
            lambda sec: sec.generate_json(prompt, schema, system=system, temperature=temperature, validate=validate,
                                          max_output_tokens=max_output_tokens, label=label, allow_fallback=False),
            use_secondary and not images)

