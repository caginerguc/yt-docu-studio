"""GEÇİCİ: iki tam metni kör karşılaştırma (sıra değiştirilerek)."""
import json, logging
from collections import Counter
from typing import Literal
from pydantic import BaseModel
from src import config
from src.llm import LLM, usage_summary
config.setup_logging()
W = Literal["A", "B", "equal"]
class R(BaseModel):
    reason: str
    hook: W
    new_information_per_sentence: W
    less_repetition: W
    sounds_human: W
    would_watch_to_the_end: W
    better_overall: W
    score_a: int
    score_b: int
T = json.load(open("tmp_ab.json", encoding="utf-8"))
txt = {k: "\n\n".join(f"[Akt {i}] {x}" for i, x in enumerate(v, 1)) for k, v in T.items()}
llm = LLM(); tot = {}; sc = {}
for model, n in (("gemini-3-flash-preview", 3), ("gemini-3.1-flash-lite", 3), ("gemini-3.5-flash-lite", 3)):
    for i in range(n):
        for order in (("alt", "neu"), ("neu", "alt")):
            p = f"""You are an experienced editor of German history documentaries. Two voice-over scripts (German) about the same
topic follow. Judge only the texts. Which is better on each criterion? 'equal' if there is no clear difference.
score_a / score_b: overall quality 1-10. reason: two short sentences.

=== SCRIPT A ===
{txt[order[0]]}

=== SCRIPT B ===
{txt[order[1]]}"""
            try:
                r = llm.generate_json(p, R, temperature=0.4, label="ab", main=[model], waits=())
            except Exception as e:
                print("AB", model, "hata", str(e)[:160], flush=True); continue
            m = {"A": order[0], "B": order[1], "equal": "="}
            for k in R.model_fields:
                if k.startswith(("score", "reason")): continue
                tot.setdefault(model, {}).setdefault(k, Counter())[m[getattr(r, k)]] += 1
            sc.setdefault(model, []).append({order[0]: r.score_a, order[1]: r.score_b})
            print("AB", model, order, "->", m[r.better_overall], sc[model][-1], "|", r.reason[:400], flush=True)
for k, v in tot.items(): print("ABTOPLAM", k, json.dumps({a: dict(b) for a, b in v.items()}), json.dumps(sc[k]), flush=True)
print("ISTEK", usage_summary())
