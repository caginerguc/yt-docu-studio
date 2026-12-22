"""Geçici: saklanan senaryonun onarım denemesi (yalnızca metin; video, yükleme ve kayıt yok)."""
import json, sys, logging
from src import config, held, stilbuch
config.ensure_dirs(); config.setup_logging()
from src.agent_researcher import Dossier
from src.agents_editorial import EditorialCrew
from src.llm import LLM, usage_summary
from src.llm_writer import WriterChain
from src.plan import ProductionPlan
import main as M
raw = json.load(open("data/held_plan.json"))
plan, d = ProductionPlan.model_validate(raw["plan"]), Dossier.from_dict(raw["dossier"])
n0, old = len(d.facts), {f.id: f.claim for f in d.facts}
crew = EditorialCrew(WriterChain(), "de", judge=LLM())
crew.direct_act = lambda a, d: None                # kesit planı için kota harcanmaz
crew.finalize_shots = lambda a: {}
try:
    new = crew.repair(plan, d)
finally:
    print("KOTA", usage_summary())
    print("KAYNAK", [(s.title, len(s.text)) for s in d.sources], "denetlendi:", d.audited)
    for f in d.facts:
        if f.id not in old: print("YENI OLGU", f.id, f.status, f.claim, "||", f.evidence_quote)
        elif old[f.id] != f.claim: print("DUZELTILEN", f.id, old[f.id], "=>", f.claim)
    print("CEVAPLAR", json.dumps(crew._answers, ensure_ascii=False, indent=1))
for name, p in (("ESKI", plan), ("YENI", new)):
    print(f"=== {name}", held.describe(p), "| boş cümle:", held.open_claims(p), "| zayıf:", M.hold_reasons(p), "|", {k: v for k, v in p.critique.items() if k.endswith("_score")})
print("KAZANAN", "yeni" if held.better(plan, new) is new else "eski")
before = {s.text for s in plan.sentences()}
for a in new.acts:
    print(f"## {a.act_id} {a.name}")
    for s in a.sentences: print(("  " if s.text in before else "* ") + f"{s.id} [{s.evidence}|{','.join(s.fact_ids) or '-'}] {s.text}")
