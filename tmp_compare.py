"""GEÇİCİ: #78'in olgularıyla yeni yazar zinciri; mevcut yazarın metniyle aynı eleştirmene puanlatma. Yükleme yok."""
import copy, json, logging, re, statistics, sys
from collections import Counter
from pathlib import Path
from src import config, stilbuch, primary_sources as P
from src.agent_researcher import Candidate, Dossier, FactOut, ResearchAgent, WikiRef
from src.agents_editorial import EditorialCrew, length_targets, word_budget
from src.grounding import numbers_in, numbers_missing
from src.llm import LLM, usage_summary
from src.llm_writer import WriterChain
from src.plan import ProductionPlan
from src.sources import Source, get_json, wiki_fetch
config.ensure_dirs(); config.setup_logging()
log = logging.getLogger("makrokontext.compare")
plan = ProductionPlan.load(Path(sys.argv[1]))
srcs = []
for s in plan.sources:
    text = ""
    try:
        if s.kind == "wikipedia":
            w = wiki_fetch(s.lang, s.title); text = w.text if w else ""
        elif s.kind == "wikisource":
            w = P.wikisource_doc(get_json, s.lang, s.title, ["paganini"]); text = w.text if w else ""
    except Exception as e:
        log.warning("kaynak %s: %s", s.title, e)
    text += "\n" + "\n".join(f"{f.claim} {f.quote}" for f in plan.facts if f.source_id == s.id)
    srcs.append(Source(id=s.id, lang=s.lang, title=s.title, url=s.url, text=text, kind=s.kind, meta=s.meta))
    log.info("KAYNAK %s %s %s: %d karakter", s.id, s.kind, s.title, len(text))
facts = [FactOut(id=f.id, claim=f.claim, source_id=f.source_id, evidence_quote=f.quote or f.claim, status=f.status, year=f.year) for f in plan.facts]
cand = Candidate(topic_id="vergleich-paganini", working_title=plan.working_title, collection_id=plan.collection_id, trend_link="",
                 evergreen_reason="", wiki_refs=[WikiRef(lang=s.lang, title=s.title) for s in plan.sources if s.kind == "wikipedia"],
                 search_queries=[], evidence_risk="low", viral_score=7)
d = Dossier(cand, srcs, facts, key_figures=["Niccolò Paganini", "Giuseppe Guarneri del Gesù"], hook=plan.seo.shorts_hook)

class Main(WriterChain):
    def __init__(self): super().__init__([config.HELIUM, config.HYDROGEN])

def stats(acts, name):
    sents = [s for a in acts for s in a.sentences]
    corpus = numbers_in(d.corpus(), min_digits=1)
    st = stilbuch.check(acts, "de", d.corpus()).as_dict()
    first = Counter(s.text.split()[0] for s in sents)
    name_start = sum(1 for s in sents if re.match(r"(Niccolò |Paganini|Der Geiger|Der Virtuose)", s.text))
    pag = sum(len(re.findall("Paganini", s.text)) for s in sents)
    lens = [s.words for s in sents]
    print(f"OLCUM {name}: {sum(lens)} kelime, {len(sents)} cümle, cümle boyu ort {statistics.mean(lens):.1f} sapma {statistics.pstdev(lens):.1f}, "
          f"'Paganini' {pag} kez, adla başlayan {name_start}, en sık ilk sözcük {first.most_common(3)}, kaynaksız sayı "
          f"{sum(1 for s in sents if numbers_missing(s.text, corpus))}, üslup {st}", flush=True)

def show(acts, name):
    for a in acts:
        print(f"METIN {name} | {a.act_id} {a.name} | " + " ".join(s.text for s in a.sentences), flush=True)

judge = LLM()
crew = EditorialCrew(Main(), "de", judge=judge)
scores = {}
def score(acts, name, n=2):
    last = None
    for _ in range(n):
        try:
            c = crew.critique(copy.deepcopy(acts), d); last = last or c
            scores.setdefault(name, []).append((crew.critic_model, c.overall, c.hook_score, c.pacing_score, c.clarity_score, c.originality_score))
            print("PUAN", name, scores[name][-1], flush=True)
        except Exception as e:
            print("PUAN", name, "hata", str(e)[:200], flush=True)
    return last

old = copy.deepcopy(plan.acts)
stats(old, "MEVCUT"); show(old, "MEVCUT")
ag = ResearchAgent.__new__(ResearchAgent); ag.llm = judge; ag.lang = config.LANGS["de"]
extra = ag._more_facts(cand, srcs, facts)
for i, f in enumerate(extra): f.id = f"F{100 + i}"; print("EKOLGU", f.id, f.status, f.year, f.source_id, "|", f.claim, flush=True)
facts += extra
floor = length_targets("de")[0]; target = word_budget(len(facts), "de")
print(f"OLGU {len(facts)}, hedef {target}, en az {floor}", flush=True)
variant = plan.structure_variant
arc = crew.plan_arc(d, variant, target)
by = {a.act_id: a for a in arc.acts}
acts = crew.write_draft(d, by, variant, target)
print("ISTEK taslak:", usage_summary(), "| yazan:", {m: v for m, v in crew.llm.used.items()}, flush=True)
stats(acts, "YENI-TASLAK"); show(acts, "YENI-TASLAK")
c = score(acts, "YENI-TASLAK", 1)
if c:
    n = crew.repair_sentences(acts, d, c, floor)
    print("ONARIM değişiklik:", n, flush=True)
    stats(acts, "YENI-ONARILMIS"); show(acts, "YENI-ONARILMIS")
print("UZATMA gerekli mi:", sum(s.words for a in acts for s in a.sentences) < round(floor * config.LENGTH_MARGIN), flush=True)
checks = crew.verify(acts, d, None, target, variant, 0)
print("DENETIM", json.dumps({k: v for k, v in checks.items() if k != "style"}, ensure_ascii=False, default=str)[:900], flush=True)
stats(acts, "YENI-SON"); show(acts, "YENI-SON"); score(acts, "YENI-SON", 2)
print("PUANLAR", json.dumps(scores), flush=True)
print("ISTEK toplam:", usage_summary(), "| yazan:", {m: v for m, v in crew.llm.used.items()}, flush=True)
