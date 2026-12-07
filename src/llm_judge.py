"""NIM ekibi: Eleştirmen, Doğrulayıcı, Sinematograf ve SEO ajanları Gemini'den FARKLI model ailesinde (NVIDIA NIM,
ücretsiz) çalışır. Gemini'nin kısıtlı günlük kotası araştırma ve senaryo yazımına kalır.

Neden: metni yazan model kendi metnini puanlarsa kendine kayırma olur ve kendi hatalarını görmez. Hakem başka bir
aileden olunca eleştiri ve olgu denetimi gerçekten bağımsız olur.

Güvenlik ağı (hat asla hakem yüzünden durmaz):
  * NVIDIA_API_KEY yoksa veya JUDGE_ENABLED=0 ise her çağrı doğrudan Gemini'ye (fallback LLM) gider.
  * NIM modellerinin hepsi başarısız olursa ilgili çağrı Gemini'ye düşer.
  * Anahtar reddedilirse (401) hakem kapatılır, kalan çağrılar Gemini'ye gider.

Ortam değişkenleri (hepsi isteğe bağlı):
  NVIDIA_API_KEY   NIM anahtarı (nvapi-...)
  JUDGE_MODELS     virgülle ayrılmış model listesi, ilk model tercih edilir
  JUDGE_ENABLED    "0" ise hakem kapalı
  JUDGE_STALL_S    modelden bu kadar saniye HİÇ veri gelmezse çağrı takılmış sayılır (varsayılan 120)
  JUDGE_TIMEOUT_S  ilk modelin toplam süre tavanı (varsayılan 900); model hâlâ yazıyorsa bu süreye kadar beklenir
  JUDGE_FALLBACK_TIMEOUT_S sıradaki (ilk olmayan) modellerin toplam süre tavanı (varsayılan 600)
  JUDGE_CALL_BUDGET_S      tek çağrının tüm NIM modellerinde harcayabileceği süre (varsayılan 1500); dolunca Gemini'ye düşülür
  JUDGE_BUDGET_S   tüm çalışma boyunca NIM'de harcanabilecek toplam süre (varsayılan 7200); dolunca Gemini'ye geçilir
  JUDGE_COOLDOWN_S         takılan modelin bekletilme süresi (varsayılan 900); o sürede çağrılar o modeli atlar,
                           hepsi bekletmedeyse doğrudan Gemini'ye gider
  NIM_BASE_URL     varsayılan https://integrate.api.nvidia.com/v1

Süre sınırı neden "sessizlik"e bağlı (04.12.2026 ölçümü, nim_latency_probe.py): Nemotron AKIŞ modunda ilk saniyeden
itibaren düşünme parçaları yayınlıyor ve parçalar arası en uzun sessizlik 1-2 sn. Üretimdeki 4 gerçek istem 113-195 sn'de
bitti (belirteç hızı ~58/sn; yanıtın büyük kısmı düşünme belirteci). Eskiden akışsız istekte 300 sn'lik okuma sınırı
vardı: model hâlâ çalışırken ama yük altında yavaşken kesiliyordu (günlüklerde 9 olay, hepsinde üç NIM modeli de aynı
çağrıda sınıra takıldı). Artık yalnızca gerçekten sessizleşen (takılan) çağrı kesilir.
"""
from __future__ import annotations

import json
import logging
import os
import random
import re
import time
from collections.abc import Callable
from typing import Any, TypeVar

import requests
from pydantic import BaseModel

from src.llm import LLM, LLMError

log = logging.getLogger("makrokontext.judge")
T = TypeVar("T", bound=BaseModel)

# Sıra gerçek çalışmaya göre: nemotron yanıt veriyor (ama uzun yanıtta kesilebiliyor -> yüksek belirteç sınırı),
# Mistral Large büyük isteklerde sık sık zaman aşımına düşüyor -> sona alındı.
DEFAULT_JUDGE_MODELS = [
    "nvidia/nemotron-3-ultra-550b-a55b",
    "z-ai/glm-5.3-flash",
    "mistralai/mistral-large-4-1t-a52b",
]

_THINK = re.compile(r"<think>.*?</think>", re.S | re.I)
_FENCE = re.compile(r"```(?:json)?\s*(.*?)```", re.S | re.I)


class _Transient(Exception):
    """Geçici hata: bekle ve tekrar dene."""


class _Slow(Exception):
    """Zaman aşımı / boş yanıt: aynı modeli tekrar deneme, sıradaki modele geç."""


class _Timeout(_Slow):
    """Gerçek zaman aşımı/bağlantı kopması (boş yanıt değil): model bekletmeye alınır."""


class _DeadModel(Exception):
    """Bu model bu çalışmada kullanılamaz (404, 400, 403 ...)."""


class _TooManyTokens(_DeadModel):
    """400/422: istenen max_tokens bu model için fazla. Model kapatılmaz; sınır SAFE_MAX_TOKENS'a indirilip tekrar
    denenir (sınır zaten oradaysa ya da altındaysa model eskisi gibi kapanır)."""


SAFE_MAX_TOKENS = 16000      # 07.12.2026'ya kadar bütün NIM çağrılarının sınırı: tüm modellerde kabul edildiği biliniyor
_TOKEN_LIMIT_PAT = re.compile(r"max_?(?:completion_)?tokens|max_new_tokens|context(?:[ _]window|[ _]length)|"
                              r"maximum (?:context|number of tokens|output)|too many tokens|token limit", re.I)


class _Auth(Exception):
    """Anahtar reddedildi: hakemi tamamen kapat."""


class _Unavailable(Exception):
    """NIM yolu tükendi: çağrı Gemini'ye düşer."""


def extract_json(text: str) -> str:
    """Model yanıtından ilk tam JSON nesnesini çıkarır (düşünme blokları, kod çitleri, ön/son metin temizlenir)."""
    t = _THINK.sub("", text or "").strip()
    fence = _FENCE.search(t)
    if fence:
        t = fence.group(1).strip()
    start = t.find("{")
    if start < 0:
        raise ValueError("no JSON object found in the answer")
    depth, in_str, esc = 0, False, False
    for i in range(start, len(t)):
        c = t[i]
        if in_str:
            if esc:
                esc = False
            elif c == "\\":
                esc = True
            elif c == '"':
                in_str = False
            continue
        if c == '"':
            in_str = True
        elif c == "{":
            depth += 1
        elif c == "}":
            depth -= 1
            if depth == 0:
                return t[start:i + 1]
    raise ValueError("JSON object is not closed (answer was cut off?)")


class JudgeLLM:
    """LLM ile aynı generate_json / generate_text imzası; önce NIM, olmazsa Gemini."""

    def __init__(self, fallback: LLM, api_key: str | None = None, models: list[str] | None = None,
                 session: Any = None, sleep: Callable[[float], None] = time.sleep,
                 max_attempts: int = 3, min_interval_s: float = 2.5):
        self.fallback = fallback
        self.api_key = api_key if api_key is not None else os.environ.get("NVIDIA_API_KEY", "").strip()
        raw = models if models is not None else [m.strip() for m in os.environ.get("JUDGE_MODELS", "").split(",")]
        self.models = list(dict.fromkeys(m for m in raw if m)) or list(DEFAULT_JUDGE_MODELS)
        self.url = os.environ.get("NIM_BASE_URL", "https://integrate.api.nvidia.com/v1").rstrip("/") + "/chat/completions"
        self.stall_s = float(os.environ.get("JUDGE_STALL_S", "120"))
        self.timeout = float(os.environ.get("JUDGE_TIMEOUT_S", "900"))
        self.budget_s = float(os.environ.get("JUDGE_BUDGET_S", "7200"))
        # 04.12.2026 (çalışma #59): NIM üç modeli art arda 300'er sn zaman aşımına uğrayıp bir çağrıda 15 dk yaktı.
        # Artık bir çağrı en çok call_budget_s harcar, ilk olmayan modeller kısa süre bekler, yanıt vermeyen model
        # cooldown_s boyunca atlanır (tek modelli yazar sağlayıcısında cooldown yok: onu WriterChain yönetir).
        self.call_budget_s = float(os.environ.get("JUDGE_CALL_BUDGET_S", "1500"))
        self.fallback_timeout_s = float(os.environ.get("JUDGE_FALLBACK_TIMEOUT_S", "600"))
        self.cooldown_s = float(os.environ.get("JUDGE_COOLDOWN_S", "900"))
        self.cool: dict[str, float] = {}
        self.spent_s = 0.0
        self.session = session or requests.Session()
        self._sleep = sleep
        self.max_attempts = max_attempts
        self.min_interval_s = min_interval_s
        self.dead: set[str] = set()
        self.active = bool(self.api_key) and os.environ.get("JUDGE_ENABLED", "1") != "0"
        self.calls = 0
        self.fallback_calls = 0
        self.last_model = ""
        self.last_stats: dict[str, Any] = {}
        self._last_call = 0.0
        # Alt sınır: çağıran daha küçüğünü istese de max_tokens en az bu olur. Yazar sağlayıcısı bunu
        # WRITER_NIM_MAX_TOKENS'a çeker (07.12.2026: Nemotron'un tek bölüm için düşünmesi 16000'i doldurup boş yanıt
        # verdi). Model büyük sınırı reddederse token_cap[model] = SAFE_MAX_TOKENS olur ve o modelde kalıcı kullanılır.
        self.min_tokens = 0
        self.token_cap: dict[str, int] = {}

    # ------------------------------------------------------------------ #
    def describe(self) -> str:
        if self.active:
            return f"NVIDIA NIM (eleştirmen, doğrulayıcı, sinematograf, SEO): {', '.join(self.models)}"
        return "Gemini (NVIDIA_API_KEY yok veya NIM kapalı: tüm roller aynı model ailesinde ve aynı kotada)"

    def _throttle(self) -> None:
        wait = self.min_interval_s - (time.monotonic() - self._last_call)
        if wait > 0:
            self._sleep(wait)
        self._last_call = time.monotonic()

    @staticmethod
    def _backoff(attempt: int) -> float:
        return min(5 * 2 ** (attempt - 1), 40) + random.uniform(0, 2)

    def _chat(self, model: str, system: str, user: str, temperature: float, max_tokens: int,
              timeout: float | None = None) -> str:
        """AKIŞ modunda çağırır. `timeout`: toplam süre tavanı (model hâlâ yazıyorsa o süreye kadar beklenir);
        `self.stall_s`: bu kadar süre hiç veri gelmezse çağrı takılmış sayılır."""
        messages = []
        if system:
            messages.append({"role": "system", "content": system})
        messages.append({"role": "user", "content": user})
        cap = timeout or self.timeout
        t0 = time.monotonic()
        try:
            r = self.session.post(
                self.url,
                headers={"Authorization": f"Bearer {self.api_key}", "Accept": "text/event-stream"},
                json={"model": model, "messages": messages, "temperature": temperature,
                      "max_tokens": max_tokens, "stream": True, "stream_options": {"include_usage": True}},
                timeout=(15, self.stall_s), stream=True,
            )
        except (requests.exceptions.Timeout, requests.exceptions.ConnectionError) as e:
            raise _Timeout(f"zaman aşımı/bağlantı: {str(e)[:100]}") from e
        except requests.exceptions.RequestException as e:
            raise _Transient(f"ağ hatası: {str(e)[:120]}") from e
        try:
            code = r.status_code
            if code == 200:
                return self._read_answer(r, model, t0, cap)
            body = (getattr(r, "text", "") or "")[:200]
        finally:
            close = getattr(r, "close", None)
            if close:
                close()
        if code == 401:
            raise _Auth(body)
        if code in (400, 422) and max_tokens > SAFE_MAX_TOKENS and _TOKEN_LIMIT_PAT.search(body):
            raise _TooManyTokens(f"HTTP {code}: {body}")
        if code in (400, 403, 404, 410, 422):
            raise _DeadModel(f"HTTP {code}: {body}")
        raise _Transient(f"HTTP {code}: {body}")

    def _read_answer(self, r: Any, model: str, t0: float, cap: float) -> str:
        ctype = str((getattr(r, "headers", None) or {}).get("Content-Type", "")).lower()
        if "event-stream" not in ctype and "json" in ctype:
            return self._from_json(r.json(), t0)          # sunucu akışı yok saydıysa (eski biçim)
        parts: list[str] = []
        usage: dict[str, Any] = {}
        reasoning = 0
        buf = b""
        try:
            for chunk in r.iter_content(chunk_size=None):
                if time.monotonic() - t0 > cap:
                    raise _Timeout(f"toplam süre tavanı ({cap:.0f}s) aşıldı; model hâlâ yazıyordu "
                                   f"(~{sum(map(len, parts))} karakter cevap, {reasoning} karakter düşünme)")
                buf += chunk
                while b"\n" in buf:
                    line, buf = buf.split(b"\n", 1)
                    text = line.decode("utf-8", "replace").strip()
                    if not text.startswith("data:"):
                        continue
                    data = text[5:].strip()
                    if data == "[DONE]":
                        buf = b""
                        break
                    try:
                        obj = json.loads(data)
                    except ValueError:
                        continue
                    if obj.get("error"):
                        raise _Transient(f"akış hatası: {str(obj['error'])[:120]}")
                    usage = obj.get("usage") or usage
                    for ch in obj.get("choices") or []:
                        delta = ch.get("delta") or {}
                        reasoning += len(delta.get("reasoning_content") or delta.get("reasoning") or "")
                        if delta.get("content"):
                            parts.append(delta["content"])
        except (requests.exceptions.Timeout, requests.exceptions.ConnectionError) as e:
            raise _Timeout(f"takıldı: {self.stall_s:.0f}s veri gelmedi ({str(e)[:80]})") from e
        except requests.exceptions.RequestException as e:      # akış ortasında kopma
            raise _Transient(f"akış koptu: {str(e)[:120]}") from e
        out = "".join(parts)
        self.last_stats = {"seconds": time.monotonic() - t0, "completion": usage.get("completion_tokens"),
                           "reasoning": (usage.get("completion_tokens_details") or {}).get("reasoning_tokens")}
        if not out.strip():
            raise _Slow("boş yanıt (düşünme belirteçleri bütçeyi yemiş olabilir)")
        return out

    def _from_json(self, body: Any, t0: float) -> str:
        try:
            text = body["choices"][0]["message"].get("content") or ""
        except (ValueError, KeyError, IndexError, TypeError, AttributeError) as e:
            raise _Transient(f"beklenmeyen yanıt biçimi: {e}") from e
        if not text.strip():
            raise _Slow("boş yanıt (düşünme belirteçleri bütçeyi yemiş olabilir)")
        self.last_stats = {"seconds": time.monotonic() - t0}
        return text

    def _run(self, system: str, prompt: str, temperature: float, max_tokens: int,
             parse: Callable[[str], Any], label: str) -> Any:
        alive = [m for m in self.models if m not in self.dead]
        if not alive:
            self.active = False
            raise _Unavailable("kullanılabilir NIM modeli kalmadı")
        multi = len(self.models) > 1
        now = time.monotonic()
        models = [m for m in alive if not multi or self.cool.get(m, 0.0) <= now]
        if not models:
            raise _Unavailable("tüm NIM modelleri yanıt vermedi, bekletmede (doğrudan Gemini)")
        last: BaseException | None = None
        t_call = time.monotonic()
        max_tokens = max(max_tokens, self.min_tokens)
        for model in models:
            feedback = ""
            attempt = 0
            while attempt < self.max_attempts:
                attempt += 1
                if self.spent_s >= self.budget_s:
                    self.active = False
                    raise _Unavailable(f"NIM zaman bütçesi doldu ({self.spent_s:.0f}s)")
                used = time.monotonic() - t_call
                if used >= self.call_budget_s:
                    raise _Unavailable(f"bu çağrı NIM'de {used:.0f}s harcadı, Gemini'ye düşülüyor. Son hata: {last}")
                # yapılandırmadaki ilk model (Nemotron: yavaş ama güvenilir) tam tavanı alır, diğerleri daha kısasını
                tmo = self.timeout if model == self.models[0] else max(
                    60.0, min(self.fallback_timeout_s, self.call_budget_s - used))
                self._throttle()
                t0 = time.monotonic()
                try:
                    self.calls += 1
                    text = self._chat(model, system, prompt + feedback, temperature,
                                      min(max_tokens, self.token_cap.get(model, max_tokens)), timeout=tmo)
                except _TooManyTokens as e:
                    # deneme sayılmaz: aynı istek bilinen güvenli sınırla hemen tekrarlanır
                    self.token_cap[model] = SAFE_MAX_TOKENS
                    attempt -= 1
                    log.warning("[%s] %s %d belirteç sınırını kabul etmedi, %d ile devam: %s", label, model,
                                max_tokens, SAFE_MAX_TOKENS, e)
                    continue
                except _Slow as e:
                    last = e
                    if multi and isinstance(e, _Timeout):
                        self.cool[model] = time.monotonic() + self.cooldown_s
                    log.warning("[%s] %s yanıt vermedi (%.0fs), sıradaki modele geçiliyor: %s", label, model,
                                time.monotonic() - t0, e)
                    break
                except _Auth as e:
                    self.active = False
                    raise _Unavailable(f"NVIDIA anahtarı reddedildi: {e}") from e
                except _DeadModel as e:
                    self.dead.add(model)
                    last = e
                    log.warning("[%s] %s devre dışı: %s", label, model, e)
                    break
                except _Transient as e:
                    last = e
                    wait = self._backoff(attempt)
                    log.warning("[%s] %s geçici hata (deneme %d/%d), %.0fs bekleniyor: %s",
                                label, model, attempt, self.max_attempts, wait, e)
                    self._sleep(wait)
                    continue
                finally:
                    self.spent_s += time.monotonic() - t0
                try:
                    out = parse(text)
                    self.last_model = model
                    st = self.last_stats
                    log.info("[%s] %s: %.0f sn, %s belirteç (düşünme %s)", label, model, st.get("seconds", 0.0),
                             st.get("completion", "?"), st.get("reasoning", "?"))
                    return out
                except (ValueError, TypeError) as e:
                    last = e
                    feedback = ("\n\n[SYSTEM NOTE: your previous answer was rejected: "
                                f"{str(e)[:600]} Return ONLY the corrected JSON object.]")
                    log.warning("[%s] %s doğrulama reddi (deneme %d): %s", label, model, attempt, str(e)[:140])
        raise _Unavailable(f"tüm NIM modelleri başarısız. Son hata: {last}")

    # ------------------------------------------------------------------ #
    def generate_json(self, prompt: str, schema: type[T], *, system: str | None = None,
                      temperature: float = 0.3, validate: Callable[[T], None] | None = None,
                      max_output_tokens: int | None = None, label: str = "json", allow_fallback: bool = True) -> T:
        if self.active:
            sys_txt = (system + "\n\n" if system else "") + (
                "OUTPUT FORMAT: reply with ONE JSON object and nothing else (no markdown, no commentary). "
                "It must validate against this JSON Schema:\n" + json.dumps(schema.model_json_schema(), ensure_ascii=False))

            def parse(text: str) -> T:
                obj = schema.model_validate_json(extract_json(text))
                if validate:
                    validate(obj)
                return obj

            try:
                return self._run(sys_txt, prompt, temperature, max_output_tokens or SAFE_MAX_TOKENS, parse, label)
            except _Unavailable as e:
                if not allow_fallback:
                    raise LLMError(f"[{label}] NIM kullanılamadı: {e}") from e
                log.warning("[%s] hakem NIM yolu kullanılamadı, Gemini'ye düşülüyor: %s", label, e)
        if not allow_fallback:
            raise LLMError(f"[{label}] NIM kapalı (NVIDIA_API_KEY yok veya JUDGE_ENABLED=0)")
        self.fallback_calls += 1
        return self.fallback.generate_json(prompt, schema, system=system, temperature=temperature,
                                           validate=validate, max_output_tokens=max_output_tokens, label=label,
                                           use_secondary=False)

    def generate_text(self, prompt: str, *, system: str | None = None, temperature: float = 0.3,
                      max_output_tokens: int | None = None, label: str = "text", allow_fallback: bool = True) -> str:
        if self.active:
            try:
                return self._run(system or "", prompt, temperature, max_output_tokens or SAFE_MAX_TOKENS,
                                 lambda t: _THINK.sub("", t).strip(), label)
            except _Unavailable as e:
                if not allow_fallback:
                    raise LLMError(f"[{label}] NIM kullanılamadı: {e}") from e
                log.warning("[%s] hakem NIM yolu kullanılamadı, Gemini'ye düşülüyor: %s", label, e)
        if not allow_fallback:
            raise LLMError(f"[{label}] NIM kapalı (NVIDIA_API_KEY yok veya JUDGE_ENABLED=0)")
        self.fallback_calls += 1
        return self.fallback.generate_text(prompt, system=system, temperature=temperature,
                                           max_output_tokens=max_output_tokens, label=label, use_secondary=False)
