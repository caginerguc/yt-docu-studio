"""Geçici: aynı konunun baştan yazılması denemesi (yalnızca metin; video, yükleme ve kayıt yok)."""
import json
from src import config, held
config.ensure_dirs(); config.setup_logging()
# bugün 3.6/3.8/3 Flash hakları bitti: denemede onların işini Hydrogen yapar, küçük işleri Flash-Lite
for k in ("facts", "critic"): config.TASK_MODELS[k] = [config.HYDROGEN]
for k in ("editor", "default"): config.TASK_MODELS[k] = []
config.GRAPHICS_ENABLED = False
from src.agent_researcher import Dossier
from src.agents_editorial import EditorialCrew
from src.llm import usage_summary
from src.plan import ProductionPlan
import main as M
EditorialCrew.direct_act = lambda self, a, d: None       # kesit planı için kota harcanmaz
EditorialCrew.finalize_shots = lambda self, a: {}
raw = json.load(open("data/held_plan.json"))
h = held.Held(ProductionPlan.model_validate(raw["plan"]), Dossier.from_dict(raw["dossier"]), 0, 0, raw["date"])
old = h.plan
try:
    fresh = M.rebuild_script(h, "de")
finally:
    print("KOTA", usage_summary())
if fresh is None:
    raise SystemExit("yeniden yazılamadı")
new, d = fresh
print("KAYNAK", [(s.kind, s.title, len(s.text)) for s in d.sources], "denetlendi:", d.audited, "acik sorular:", d.open_questions)
for f in d.facts: print("OLGU", f.id, f.status, f.year, f.claim)
for name, p in (("ESKI", old), ("YENI", new)):
    print(f"=== {name}", held.describe(p), "| boş cümle:", held.open_claims(p), "| zayıf:", M.hold_reasons(p), "|", {k: v for k, v in p.critique.items() if k.endswith("_score")})
print("KAZANAN", "yeni" if held.better(old, new) is new else "eski")
print("BASLIK", new.seo.title, "| KAPAK", new.seo.thumbnail_text, "| YAPI", new.structure_variant, "| CALISMA BASLIGI", new.working_title)
for a in new.acts:
    print(f"## {a.act_id} {a.name}")
    for s in a.sentences: print(f"{s.id} [{s.evidence}|{','.join(s.fact_ids) or '-'}] {s.text}")
