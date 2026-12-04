"""NIM gecikme ölçümü: "model çok düşünüyor, biz süre sınırına takılıp iptal ediyoruz" şüphesini ölçer.

Bir önceki çalışmanın planından (plan.json) üretimdeki eleştirmen, doğrulayıcı, lektör ve sinematograf isteminin
AYNISINI kurar, her birini seçilen NIM modeline AKIŞ (stream) modunda ve uzun bir tavanla gönderir. Her çağrı için:
  * ilk veri, ilk "düşünme" parçası ve ilk cevap parçasına kadar geçen süre
  * parçalar arası en uzun sessizlik (zaman aşımı bu sessizliğe göre ayarlanmalı)
  * toplam süre, çıktı uzunluğu, bitiş nedeni, cevabın şemaya uyup uymadığı
Sonunda üretimde kullanılan JudgeLLM istemcisi de aynı istemlerden biriyle gerçek NIM'e karşı denenir (PROBE_CLIENT=0 kapatır).
Hiçbir şey üretmez ve yüklemez; Gemini kullanmaz.

  python nim_latency_probe.py output/plan.json
  PROBE_MODELS="a,b" PROBE_CAP_S=1500 python nim_latency_probe.py plan.json
"""
from __future__ import annotations

import copy
import json
import logging
import os
import sys
import time
import types
from pathlib import Path

import requests

from src import agents_editorial as E
from src.agent_researcher import Candidate, Dossier, FactOut
from src.llm_judge import extract_json
from src.plan import ProductionPlan

log = logging.getLogger("makrokontext.probe")

URL = os.environ.get("NIM_BASE_URL", "https://integrate.api.nvidia.com/v1").rstrip("/") + "/chat/completions"
# push tetiklemesinde inputs.models boş metin gelir: "tanımsız" ile "boş" aynı sayılmalı
MODELS = [m.strip() for m in (os.environ.get("PROBE_MODELS") or "nvidia/nemotron-3-ultra-550b-a55b").split(",") if m.strip()]
CAP_S = float(os.environ.get("PROBE_CAP_S", "1500"))      # tek çağrıda en çok bu kadar beklenir
IDLE_S = float(os.environ.get("PROBE_IDLE_S", "900"))     # bu kadar hiç veri gelmezse çağrı bırakılır


def dossier_from_plan(plan: ProductionPlan) -> Dossier:
    """Olgu metinleri plan.json'da yok; her olgu için onu anlatan ilk cümle olgu ve alıntı yerine geçer
    (istem boyutu ve biçimi üretimdekine yakın kalır)."""
    first: dict[str, tuple[str, str]] = {}
    for s in plan.sentences():
        for fid in s.fact_ids:
            first.setdefault(fid, (s.text, s.evidence))
    facts = [FactOut(id=fid, claim=t, source_id="S1", evidence_quote=t,
                     status="behauptet" if ev == "behauptet" else "belegt", year="")
             for fid, (t, ev) in sorted(first.items(), key=lambda kv: int(kv[0][1:]))]
    corpus = types.SimpleNamespace(id="S1", text=" ".join(s.text for s in plan.sentences()), lang="de",
                                   title="plan", url="")
    cand = Candidate(topic_id=plan.topic_id, working_title=plan.working_title, collection_id=plan.collection_id,
                     trend_link="", evergreen_reason="", wiki_refs=[], search_queries=[], evidence_risk="low",
                     viral_score=5)
    return Dossier(cand, [corpus], facts)  # type: ignore[arg-type]


def capture_prompts(plan: ProductionPlan, d: Dossier) -> list[tuple[str, str, str, type]]:
    """Üretim kodunu sahte bir hakemle çalıştırıp gerçekte gönderilecek istemleri toplar."""
    crew = E.EditorialCrew.__new__(E.EditorialCrew)
    crew.lang = E.config.get_lang(plan.language)
    crew.system = (f"You are the writing room of {E.config.CHANNEL_NAME}, a documentary channel in the tradition of Arte, "
                   f"Lemmino and Fern. Output language: {crew.lang.name}. Accuracy beats drama.")
    crew.review_model = crew.critic_model = ""
    out: list[tuple[str, str, str, type]] = []

    def dummy(schema: type):
        if schema is E.Critique:
            return E.Critique(hook_score=5, pacing_score=5, clarity_score=5, originality_score=5, overall=5,
                              acts_to_rewrite=[], issues=[])
        if schema is E.FactCheckResult:
            return E.FactCheckResult(flags=[])
        if schema is E.ProofreadResult:
            return E.ProofreadResult(corrections=[])
        return schema(sentences=[])  # ActShots

    def review(prompt: str, schema: type, **kw):
        out.append((kw.get("label", "?"), crew.system, prompt, schema))
        return dummy(schema)

    class Judge:
        def generate_json(self, prompt: str, schema: type, *, system: str | None = None, **kw):
            out.append((kw.get("label", "?"), system or "", prompt, schema))
            return dummy(schema)

    crew.review_json = review          # type: ignore[method-assign]
    crew.judge = Judge()               # type: ignore[assignment]
    acts = copy.deepcopy(plan.acts)
    crew.critique(acts, d)
    crew.fact_check(acts, d)
    crew.proofread(acts, d)
    biggest = max(acts, key=lambda a: len(a.sentences))      # çalışma #59'da zaman aşımına düşen: shots-act3
    crew.direct_act(biggest, d)
    return out


def _sse_lines(r):
    """Satırları GELDİKLERİ ANDA verir. (requests.iter_lines varsayılan 512 bayt dolmadan vermez: akış tek
    seferde gelmiş gibi görünür ve zamanlama ölçümü yanlış çıkar.)"""
    buf = b""
    for chunk in r.iter_content(chunk_size=None):
        buf += chunk
        while b"\n" in buf:
            line, buf = buf.split(b"\n", 1)
            yield line.decode("utf-8", "replace").rstrip("\r")
    if buf.strip():
        yield buf.decode("utf-8", "replace").strip()


def probe(model: str, label: str, system: str, prompt: str, schema: type) -> dict:
    sys_txt = (system + "\n\n" if system else "") + (
        "OUTPUT FORMAT: reply with ONE JSON object and nothing else (no markdown, no commentary). "
        "It must validate against this JSON Schema:\n" + json.dumps(schema.model_json_schema(), ensure_ascii=False))
    body = {"model": model, "messages": [{"role": "system", "content": sys_txt}, {"role": "user", "content": prompt}],
            "temperature": 0.3, "max_tokens": 16000, "stream": True, "stream_options": {"include_usage": True}}
    res: dict = {"label": label, "model": model, "in_chars": len(sys_txt) + len(prompt)}
    t0 = time.monotonic()
    content: list[str] = []
    keys: set[str] = set()
    t_first = t_reason = t_content = None
    last = t0
    max_gap = 0.0
    events = reason_chars = 0
    usage = finish = None
    try:
        r = requests.post(URL, headers={"Authorization": f"Bearer {os.environ['NVIDIA_API_KEY']}",
                                        "Accept": "text/event-stream"},
                          json=body, stream=True, timeout=(15, IDLE_S))
        res["http"] = r.status_code
        if r.status_code != 200:
            res["error"] = (r.text or "")[:300]
            res["total"] = round(time.monotonic() - t0, 1)
            return res
        for raw in _sse_lines(r):
            now = time.monotonic()
            if now - t0 > CAP_S:
                res["error"] = f"CAP: {CAP_S:.0f}s doldu, cevap bitmedi"
                break
            if not raw.startswith("data:"):
                continue
            data = raw[5:].strip()
            if data == "[DONE]":
                break
            try:
                obj = json.loads(data)
            except ValueError:
                continue
            events += 1
            if t_first is None:
                t_first = now - t0
            else:
                max_gap = max(max_gap, now - last)
            last = now
            if obj.get("usage"):
                usage = obj["usage"]
            for ch in obj.get("choices") or []:
                delta = ch.get("delta") or {}
                keys.update(k for k, v in delta.items() if v)
                rc = delta.get("reasoning_content") or delta.get("reasoning") or ""
                if rc:
                    reason_chars += len(rc)
                    t_reason = t_reason if t_reason is not None else now - t0
                c = delta.get("content") or ""
                if c:
                    content.append(c)
                    t_content = t_content if t_content is not None else now - t0
                finish = ch.get("finish_reason") or finish
    except requests.exceptions.RequestException as e:
        res["error"] = f"{type(e).__name__}: {str(e)[:160]}"
    res.update(total=round(time.monotonic() - t0, 1), first_event=_r(t_first), first_reasoning=_r(t_reason),
               first_content=_r(t_content), max_gap=round(max_gap, 1), events=events, reasoning_chars=reason_chars,
               content_chars=sum(map(len, content)), finish=finish, delta_keys=sorted(keys), usage=usage)
    text = "".join(content)
    try:
        schema.model_validate_json(extract_json(text))
        res["schema_ok"] = True
    except Exception as e:  # noqa: BLE001 - yalnızca ölçüm
        res["schema_ok"] = False
        res.setdefault("error", f"şema: {str(e)[:120]}")
    return res


def _r(x: float | None) -> float | None:
    return None if x is None else round(x, 1)


def main() -> int:
    logging.basicConfig(level=logging.WARNING)
    if not os.environ.get("NVIDIA_API_KEY"):
        print("NVIDIA_API_KEY yok.")
        return 1
    if not MODELS:
        print("Ölçülecek model yok.")
        return 1
    plan = ProductionPlan.model_validate_json(Path(sys.argv[1]).read_text(encoding="utf-8"))
    d = dossier_from_plan(plan)
    prompts = capture_prompts(plan, d)
    print(f"Plan: {plan.working_title} | {len(plan.sentences())} cümle | {len(d.facts)} olgu | "
          f"istemler: {[(p[0], len(p[1]) + len(p[2])) for p in prompts]}", flush=True)
    rows = []
    for model in MODELS:
        for label, system, prompt, schema in prompts:
            row = probe(model, label, system, prompt, schema)
            rows.append(row)
            print("ÖLÇÜM " + json.dumps(row, ensure_ascii=False), flush=True)
    print("\nÖZET (sn): çağrı | model | ilk veri | ilk düşünme | ilk cevap | en uzun sessizlik | toplam | şema")
    for r in rows:
        print(f"  {r['label']:<14} {r['model'].split('/')[-1]:<28} {r.get('first_event')} | {r.get('first_reasoning')} | "
              f"{r.get('first_content')} | {r.get('max_gap')} | {r.get('total')} | {r.get('schema_ok')} "
              f"{r.get('error', '')}")
    if os.environ.get("PROBE_CLIENT", "1") == "1":
        client_check(prompts)
    return 0


def client_check(prompts: list[tuple[str, str, str, type]]) -> None:
    """Üretimde kullanılan JudgeLLM istemcisini (akış okuması, süre sınırları) gerçek NIM'e karşı dener."""
    from src.llm_judge import JudgeLLM
    label, system, prompt, schema = next(p for p in prompts if p[0].startswith("shots"))
    j = JudgeLLM(None, models=[MODELS[0]])      # type: ignore[arg-type]
    t0 = time.monotonic()
    try:
        out = j.generate_json(prompt, schema, system=system, label="istemci-denemesi", allow_fallback=False,
                              max_output_tokens=16000)
        print(f"ÜRETİM İSTEMCİSİ: tamam | {time.monotonic() - t0:.0f} sn | model {j.last_model} | "
              f"cümle {len(out.sentences)} | istatistik {j.last_stats}", flush=True)
    except Exception as e:  # noqa: BLE001 - yalnızca ölçüm
        print(f"ÜRETİM İSTEMCİSİ: HATA | {time.monotonic() - t0:.0f} sn | {type(e).__name__}: {str(e)[:300]}", flush=True)


if __name__ == "__main__":
    sys.exit(main())
