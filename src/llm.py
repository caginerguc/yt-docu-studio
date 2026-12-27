"""Gemini sarmalayıcı: işe göre model seçimi, kota dostu yeniden deneme, hız sınırı, şema doğrulama.

Ücretsiz katmanda her güçlü modelin günde yalnızca 20 isteği var ve 503 ile dönen istek de haktan düşüyor. Kurallar:
  * İşin etiketi ("critique", "factcheck", "shots-act2" ...) model sırasını belirler (config.TASK_MODELS); böylece
    eleştirmen yazarın, küçük işler eleştirmenin hakkını tüketmez.
  * 503 / zaman aşımı -> aynı model ısrarla denenmez, hemen sıradaki modele geçilir. Hepsi yoğunsa önemli işlerde
    beklenip bir tur daha denenir; ancak ondan sonra son çare modellere (Flash-Lite) düşülür.
  * Dakikalık sınır (429) -> Google'ın söylediği süre beklenir, aynı model yeniden denenir.
  * Günlük kota bitti / model yok (404) -> model bu çalışma boyunca bir daha denenmez (bütün istemciler için ortak).
  * Şema veya doğrulama hatası -> hata modele geri bildirilir; aynı model en çok 2, bir iş en çok LLM_MAX_REJECTS kez.
  * Kimlik doğrulama gibi kalıcı hatalar -> döngüye girmeden hemen yükseltilir.
Kullanılan istekler havuz başına sayılır; usage_summary() çalışmanın sonunda loga yazılır.
"""
from __future__ import annotations

import logging
import random
import re
import threading
import time
from collections.abc import Iterable, Sequence
from typing import Any, Callable, TypeVar

from pydantic import BaseModel

from src import config, usage

log = logging.getLogger("makrokontext.llm")
T = TypeVar("T", bound=BaseModel)

# Çalışma boyunca ortak durum: aynı kotayı kullanan bütün istemciler (yazar, eleştirmen, kapak ...) birlikte sayılır
EXHAUSTED: set[str] = set()                    # günlük hakkı biten ya da erişilemeyen kota havuzları
USAGE: dict[str, dict[str, int]] = {}          # havuz -> {"ok": yanıtlanan, "fail": 503/zaman aşımı/hata}
_next_ok: dict[str, float] = {}                # havuz -> bir sonraki isteğin en erken anı (monotonic)
_lock = threading.Lock()


def reset_state() -> None:
    """Ortak durumu sıfırlar (testler ve uzun süren araçlar için)."""
    EXHAUSTED.clear()
    USAGE.clear()
    _next_ok.clear()


def usage_summary() -> str:
    """'gemini-4-helium 11 (2 hatalı), gemini-3.8-flash 6': bu çalışmada harcanan günlük haklar."""
    return ", ".join(f"{pool} {u['ok'] + u['fail']}" + (f" ({u['fail']} hatalı)" if u["fail"] else "")
                     for pool, u in sorted(USAGE.items(), key=lambda kv: -sum(kv[1].values()))) or "-"


class LLMError(RuntimeError):
    """Tüm modeller/denemeler tükendi veya kalıcı hata alındı."""


class _EmptyResponse(Exception):
    pass


class _Hung(Exception):
    pass


class _GiveUp(Exception):
    """Bu model bu çağrıda bırakıldı; busy: yoğunluk yüzünden (sonraki turda yine denenebilir)."""

    def __init__(self, cause: BaseException, busy: bool):
        super().__init__(str(cause))
        self.cause, self.busy = cause, busy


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


LITE_DEADLINE_S = 150


def ask_lite(llm: Any, prompt: str, schema: type[BaseModel], validate: Callable[[Any], None] | None, label: str,
             **more: Any) -> Any:
    """Küçük iş, yalnızca Flash-Lite: senaryo ve kapak modellerinin günlük hakkına dokunmaz."""
    llm = llm or LLM(timeout_s=60)
    return call_with_deadline(lambda: llm.generate_json(prompt, schema, temperature=0.2, validate=validate, label=label,
                                                        main=config.LITE_MODELS, waits=config.LLM_ROUND_WAITS_S[:1], **more),
                              LITE_DEADLINE_S, name=label)


_DEAD_PAT = re.compile(
    r"not found|is not supported|no longer available|deprecated|does not exist|unsupported model|"
    r"shut ?down|retired",
    re.I,
)
_BUSY_PAT = re.compile(r"unavailable|overloaded|high demand|deadline|timed? ?out", re.I)
_RETRY_PAT = re.compile(r"resource_exhausted|temporarily|internal|disconnected|connection|protocol|reset|eof", re.I)
_DAILY_PAT = re.compile(r"per ?day|daily|requests_per_day", re.I)
_ZERO_QUOTA_PAT = re.compile(r"limit: ?0\b")      # ücretsiz katmanda bu modele hiç kota yok
_RETRY_IN = re.compile(r"retry(?:Delay)?\W{1,6}(?:in )?(\d+(?:\.\d+)?)\s*s", re.I)
_BUSY_CODES = {408, 500, 502, 503, 504}


def _code_of(exc: BaseException) -> int | None:
    code = getattr(exc, "code", None)
    if isinstance(code, int):
        return code
    m = re.search(r"\b([45]\d\d)\b", str(exc))
    return int(m.group(1)) if m else None


def classify_error(exc: BaseException) -> str:
    """'busy' (yoğun: sıradaki model) | 'minute' (dakikalık sınır: bekle) | 'retry' (ağ: bir kez daha) |
    'dead' (günlük kota bitti ya da model yok) | 'fatal'"""
    code, msg = _code_of(exc), str(exc)
    if code == 404:
        return "dead"
    if code == 429:
        return "dead" if _DAILY_PAT.search(msg) or _ZERO_QUOTA_PAT.search(msg) else "minute"
    if code in (400, 403) and _DEAD_PAT.search(msg):
        return "dead"
    if code in _BUSY_CODES or _BUSY_PAT.search(msg):
        return "busy"
    if _RETRY_PAT.search(msg):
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
    """models verilirse her iş bu sırayla o modellerde çalışır; verilmezse sıra işin etiketinden gelir."""

    def __init__(self, client: Any = None, models: list[str] | None = None,
                 config_builder: Callable[..., Any] | None = None, sleep: Callable[[float], None] = time.sleep,
                 timeout_s: float | None = None):
        # timeout_s: tek çağrının zaman aşımı; yoksa LLM_REQUEST_TIMEOUT_S
        self.request_timeout_s = float(timeout_s or config.LLM_REQUEST_TIMEOUT_S)
        self.hard_timeout_s = max(float(config.LLM_HARD_TIMEOUT_S), self.request_timeout_s + 60)
        if client is None:
            from google import genai  # tembel import
            from google.genai import types

            if not config.GEMINI_API_KEY:
                raise LLMError("GEMINI_API_KEY eksik.")
            # Zaman aşımı (ms): yanıt gelmezse 'timed out' hatası -> sıradaki model
            client = genai.Client(api_key=config.GEMINI_API_KEY,
                                  http_options=types.HttpOptions(timeout=int(self.request_timeout_s * 1000)))
        self.client = client
        self.models = list(dict.fromkeys(m for m in models or [] if m))
        self._build = config_builder or _default_config_builder
        self._sleep = sleep
        self.calls = 0
        self.waited_s = 0.0              # modeller yoğunken turlar arasında beklenen toplam süre
        self.last_model = ""
        self.last_finish = ""            # son yanıtın bitiş nedeni (STOP dışındaysa loga yazılır)

    # ------------------------------------------------------------------ #
    def chain(self, label: str, avoid: Iterable[str] = ()) -> tuple[list[str], list[str], int]:
        """(asıl modeller, son çare modeller, tur sayısı). avoid: aynı işi kendi metninde yapmasın diye sona alınır
        (ör. senaryoyu yazan model onu puanlamasın)."""
        task = config.task_of(label)
        models = self.models or [*config.TASK_MODELS[task], *config.LITE_MODELS]
        bad = {config.quota_pool(m) for m in avoid}
        strong = [m for m in models if m not in config.LITE_MODELS]
        strong.sort(key=lambda m: config.quota_pool(m) in bad)            # kararlı sıralama: yalnızca bad sona gider
        lite = [m for m in models if m in config.LITE_MODELS]
        return strong, lite, config.TASK_ROUNDS[task]

    def _throttle(self, model: str) -> None:
        """İstekler arası en az süre, kota havuzu başına ve bütün istemciler için ortak."""
        pool = config.quota_pool(model)
        with _lock:
            now = time.monotonic()
            start = max(now, _next_ok.get(pool, 0.0))
            _next_ok[pool] = start + config.min_interval_s(model)
        if start > now:
            self._sleep(start - now)

    @staticmethod
    def _count(model: str, ok: bool, resp: Any = None) -> None:
        with _lock:
            USAGE.setdefault(config.quota_pool(model), {"ok": 0, "fail": 0})["ok" if ok else "fail"] += 1
        usage.count(config.quota_pool(model), ok=ok,
                    tokens=getattr(getattr(resp, "usage_metadata", None), "total_token_count", 0) or 0)

    @staticmethod
    def _backoff(attempt: int) -> float:
        return min(config.LLM_BACKOFF_BASE_S * 2 ** (attempt - 1), config.LLM_BACKOFF_MAX_S) + random.uniform(0, 2)

    def _try_model(self, model: str, prompt: str, cfg_kw: dict[str, Any], parse: Callable[[str], Any], label: str,
                   images: list[bytes] | None, state: dict[str, Any], max_rejects: int) -> Any:
        """Tek modelde dener; yanıt geçerliyse döndürür, model bırakılacaksa _GiveUp yükseltir."""
        rejects = waits = net = 0
        while True:
            self._throttle(model)
            self.calls += 1
            try:
                # önizleme modelleri yalnızca v1beta'da var (v1: 404, 21.12.2026'da ölçüldü)
                beta = {"http_options": {"api_version": "v1beta"}} if "preview" in model else {}
                contents, gen_cfg = prompt + state["feedback"], self._build(**cfg_kw, **beta)
                if images:
                    contents = [*image_parts(images), contents]
                resp = call_with_deadline(
                    lambda c=contents, g=gen_cfg: self.client.models.generate_content(model=model, contents=c, config=g),
                    self.hard_timeout_s, name=f"gemini-{label}")
                text = (getattr(resp, "text", None) or "").strip()
                cand = (getattr(resp, "candidates", None) or [None])[0]
                self.last_finish = str(getattr(cand, "finish_reason", "") or "").rsplit(".", 1)[-1]
                if not text:
                    raise _EmptyResponse("boş yanıt")
            except (_Hung, _EmptyResponse) as e:
                self._count(model, False)
                log.warning("[%s] %s: %s; sıradaki modele geçiliyor.", label, model, e)
                raise _GiveUp(e, busy=True) from e
            except Exception as e:  # SDK hataları
                kind, short = classify_error(e), " ".join(str(e).split())
                if kind not in ("minute", "dead"):       # 429 ve 404 haktan düşmüyor
                    self._count(model, False)
                if kind == "dead":
                    EXHAUSTED.add(config.quota_pool(model))
                    if _DAILY_PAT.search(short):              # hak bitti (model kapatılmış değil)
                        usage.count(config.quota_pool(model), 0, out=True)
                    log.warning("[%s] %s bu çalışmada bir daha denenmeyecek (günlük kota bitti ya da model yok): %s",
                                label, model, short[:300])
                    raise _GiveUp(e, busy=False) from e
                if kind == "busy":
                    log.warning("[%s] %s yoğun, hemen sıradaki modele geçiliyor: %s", label, model, short[:140])
                    raise _GiveUp(e, busy=True) from e
                if kind == "minute" and waits < 2:
                    waits += 1
                    m = _RETRY_IN.search(short)
                    wait = min(float(m.group(1)) if m else 30.0, 70.0) + 1
                    log.warning("[%s] %s dakikalık sınırda, %.0f sn bekleniyor.", label, model, wait)
                    self._sleep(wait)
                    continue
                if kind == "retry" and net < 1:
                    net += 1
                    wait = self._backoff(net)
                    log.warning("[%s] %s ağ hatası, %.0f sn sonra bir kez daha: %s", label, model, wait, short[:140])
                    self._sleep(wait)
                    continue
                if kind in ("minute", "retry"):
                    raise _GiveUp(e, busy=True) from e
                raise LLMError(f"[{label}] kalıcı hata ({model}): {e}") from e
            self._count(model, True, resp)
            try:
                out = parse(text)
            except (ValueError, TypeError) as e:  # pydantic.ValidationError ve JSONDecodeError ValueError alt sınıfıdır
                rejects += 1
                state["rejects"] += 1
                state["feedback"] = (
                    "\n\n[SYSTEM NOTE: a previous answer was rejected: "
                    f"{str(e)[:700]} Fix every point and return the complete answer again.]"
                )
                log.warning("[%s] %s doğrulama reddi (%d.%s): %s", label, model, rejects,
                            f", bitiş {self.last_finish}" if self.last_finish not in ("", "STOP") else "", str(e)[:160])
                if rejects >= max_rejects:
                    raise _GiveUp(e, busy=False) from e
                continue
            self.last_model = model
            return out

    def _run(self, prompt: str, cfg_kw: dict[str, Any], parse: Callable[[str], Any], label: str,
             images: list[bytes] | None, main: Sequence[str], last_resort: Sequence[str],
             waits: Sequence[float]) -> Any:
        """main: len(waits)+1 tur (her turda her model bir kez, turlar arasında bekleme); sonra last_resort birer kez."""
        def ready(models: Sequence[str]) -> list[str]:
            return [m for m in dict.fromkeys(models) if config.quota_pool(m) not in EXHAUSTED]

        if not ready([*main, *last_resort]):
            raise LLMError(f"[{label}] kullanılabilir model kalmadı (günlük kotalar bitti).")
        state: dict[str, Any] = {"feedback": "", "rejects": 0}
        last_err: BaseException | None = None
        done: set[str] = set()                    # yanıtı reddedilen model sonraki turda yeniden denenmez
        for rnd in range(len(waits) + 1):
            busy = False
            for model in ready(main):
                if model in done or state["rejects"] >= config.LLM_MAX_REJECTS:
                    continue
                try:
                    return self._try_model(model, prompt, cfg_kw, parse, label, images, state, 2)
                except _GiveUp as e:
                    last_err = e.cause
                    busy |= e.busy
                    if not e.busy:
                        done.add(model)
            if not busy or rnd == len(waits):
                break
            log.warning("[%s] asıl modellerin hepsi yoğun; %.0f sn beklenip yeniden denenecek (tur %d/%d).", label,
                        waits[rnd], rnd + 2, len(waits) + 1)
            self._sleep(waits[rnd])
            self.waited_s += waits[rnd]
        for model in ready(last_resort):
            log.warning("[%s] yedek modele düşüldü: %s", label, model)
            try:
                return self._try_model(model, prompt, cfg_kw, parse, label, images, state, 3)
            except _GiveUp as e:
                last_err = e.cause
        raise LLMError(f"[{label}] tüm modeller/denemeler başarısız. Son hata: {last_err}")

    # ------------------------------------------------------------------ #
    def generate_json(self, prompt: str, schema: type[T], *, system: str | None = None,
                      temperature: float = 0.5, validate: Callable[[T], None] | None = None,
                      max_output_tokens: int | None = None, label: str = "json",
                      images: list[bytes] | None = None, avoid: Iterable[str] = (),
                      main: Sequence[str] | None = None, last_resort: Sequence[str] = (),
                      waits: Sequence[float] | None = None,
                      salvage: Callable[[str], T | None] | None = None) -> T:
        """images: JPEG baytları (görsel girdi). avoid: bu modeller yalnızca başka seçenek kalmazsa kullanılır.
        main/last_resort/waits: model sırasını çağıran belirler (yazar zinciri); verilmezse işin etiketinden gelir.
        salvage: yarıda kesilmiş (geçersiz) JSON'dan kullanılabilir kısmı çıkarır; None dönerse yanıt reddedilir."""
        if main is None:
            main, last_resort, rounds = self.chain(label, avoid)
            waits = config.LLM_ROUND_WAITS_S[:max(0, rounds - 1)]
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
            try:
                obj = schema.model_validate_json(_strip_fences(text))
            except ValueError:
                obj = salvage(_strip_fences(text)) if salvage else None
                if obj is None:
                    raise
                log.warning("[%s] yanıt yarıda kesilmiş (%d karakter, bitiş %s); tamamlanan kısmı kullanılıyor.", label,
                            len(text), self.last_finish or "?")
            if validate:
                validate(obj)  # ValueError fırlatırsa modele geri bildirim gider
            return obj

        return self._run(prompt, kw, parse, label, images, main, last_resort, tuple(waits or ()))
