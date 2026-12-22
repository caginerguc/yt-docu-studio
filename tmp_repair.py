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
from src import sources
from src.agent_researcher import FactOut
from src.llm import LLM
from src.llm_writer import WriterChain
from src import sources, agents_editorial as E
from src.agent_researcher import FactOut, ResearchAgent
from src.llm import LLM
from src.llm_writer import WriterChain
# güçlü modellerin bugünkü hakkı bitti: metni gerekirse Flash-Lite yazar (yalnızca akış denenir, metin kalitesi değil)
for k in config.TASK_MODELS: config.TASK_MODELS[k] = []
try:
    d = h.dossier
    full = sources.wiki_fetch("de", d.sources[0].title, max_chars=config.MAIN_SOURCE_CHARS)
    if full: d.sources[0].text = full.text
    allf = [FactOut.model_validate(f) for f in json.load(open("tmp_facts.json"))]      # 3. denemede Hydrogen'in olguları
    for n in range(2):
        kept, side = ResearchAgent(LLM(), "de").focus(d.candidate, allf)
        print("AYRIM", n, "yan kalan", [f.id for f in side], "atılan", [f.id for f in allf if f not in kept], flush=True)
    for i, f in enumerate(kept, 1): f.id = f"F{i}"
    d.facts, d.side, d.open_questions, d.audited = kept, [f.id for f in side], [], True
    d.key_figures = ["Otto Huber und Josef Ziegelmüller", "RWE Power AG", "AEG"]
    new = E.EditorialCrew(WriterChain([config.HELIUM, config.HYDROGEN, *config.LITE_MODELS]), "de", judge=LLM()).produce(d)
finally:
    print("KOTA", usage_summary())
print("KAYNAK", [(s.kind, s.title, len(s.text)) for s in d.sources], "denetlendi:", d.audited, "acik sorular:", d.open_questions)
for f in d.facts: print("OLGU", f.id, f.status, f.year, f.claim)
for name, p in (("ESKI", old), ("YENI", new)):
    print(f"=== {name}", held.describe(p), "| boş cümle:", held.open_claims(p), "| zayıf:", M.hold_reasons(p), "|", {k: v for k, v in p.critique.items() if k.endswith("_score")})
print("KAZANAN", "yeni" if held.better(old, new) is new else "eski")
print("MERKEZ", new.central_figure, "| YAN", d.side)
print("BASLIK", new.seo.title, "| KAPAK", new.seo.thumbnail_text, "| YAPI", new.structure_variant, "| CALISMA BASLIGI", new.working_title)
for a in new.acts:
    print(f"## {a.act_id} {a.name}")
    for s in a.sentences: print(f"{s.id} [{s.evidence}|{','.join(s.fact_ids) or '-'}] {s.text}")
