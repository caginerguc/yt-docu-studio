"""Yarıda kalan senaryo saklanır ve sonraki saatte oradan devam eder (PR #56).

Gerçek saklanan senaryo ve araştırma dosyası, sahte yazar.
"""

import copy
import json
import pathlib
import types
from datetime import timedelta

from common import config, done, load_json, ok

raw, hist = load_json("held_plan.json"), load_json("history.json")
tmp = config.DATA_DIR
from src import held as H, history, health

H.HELD_FILE = tmp / "held_plan.json"
for n in dir(history):
    v = getattr(history, n)
    if isinstance(v, pathlib.Path):
        setattr(history, n, tmp / v.name)
H.history.load = lambda: copy.deepcopy(hist)
history.set_status = lambda *a, **k: None
health.record_run = lambda *a, **k: None
import main as M
from src import agents_editorial as E, agent_researcher as AR, llm as LL, llm_writer as LW
from src.plan import ProductionPlan

PLAN = ProductionPlan.model_validate(raw["plan"])
ProductionPlan.save = lambda self, *a, **k: None
AR.Dossier.save = lambda self, *a, **k: None


def dossier(audited=True):
    d = AR.Dossier.from_dict(copy.deepcopy(raw["dossier"]))
    d.audited = audited
    d.side = ["F30"]
    return d


class Crew(E.EditorialCrew):
    """Gerçek produce/write_draft/restore_draft; model çağıran adımlar sahte. fail: yazılamayan bölüm."""

    def __init__(self, llm, lang, judge=None):
        super().__init__(llm, lang, judge)
        Crew.last = self

    def plan_arc(self, d, variant, target):
        LOG.append("arc")
        self.llm.used.setdefault("helium", []).append("arc")
        ids = [f.id for f in d.facts]
        return E.ArcPlan(
            working_title="Titel",
            twist_fact_id=ids[0],
            opening_place="Gundremmingen",
            opening_year="1977",
            acts=[
                E.ArcAct(act_id=i, beats=["a", "b", "c"], fact_ids=ids[i * 3 : i * 3 + 3], closing_question="Was?")
                for i in range(1, 6)
            ],
        )

    def write_act(
        self,
        cfg,
        arc_act,
        d,
        budget,
        tail,
        used,
        variant,
        feedback="",
        previous=None,
        story="",
        planned=frozenset(),
        question="",
    ):
        i = cfg["id"]
        if i in FAIL:
            LOG.append(f"x{i}")
            raise LL.LLMError("503")
        LOG.append(f"act{i}")
        STORY[i] = story
        self.llm.used.setdefault("helium", []).append(f"act{i}")
        src = next(a for a in PLAN.acts if a.act_id == i)
        return [s.model_copy(deep=True, update={"text": f"{s.text} [{RUN[0]}]", "shots": []}) for s in src.sentences]

    def revise(self, acts, d, floor=0):
        LOG.append("revise")
        return acts, {"overall": 7}

    def ensure_length(self, *a, **k):
        return False

    def verify(self, *a, **k):
        return {}

    def direct_act(self, a, d):
        pass

    def finalize_shots(self, acts):
        return {}

    def plan_graphics(self, acts, d):
        return 0

    def build_seo(self, acts, d, arc, variant, central):
        if "seo" in FAIL:
            raise LL.LLMError("503 seo")
        LOG.append("seo")
        s = PLAN.seo.model_dump()
        return types.SimpleNamespace(**{**s, "chapter_titles": [a.chapter_title for a in PLAN.acts]})

    def make_short(self, acts, seo, d):
        return None

    def proofread_packaging(self, seo, short):
        return 0


class Writer:
    def __init__(self, *a, **k):
        self.used = {}

    def describe(self):
        return "sahte"


class RA:
    def __init__(self, llm, lang):
        pass

    def build_dossier(self, cand, strong_only=False):
        LOG.append("research")
        return dossier()

    def run(self):
        LOG.append("run")
        return dossier()


E.EditorialCrew, LW.WriterChain, LL.LLM, AR.ResearchAgent = Crew, Writer, (lambda *a, **k: None), RA
LOG, FAIL, STORY, RUN = [], set(), {}, ["r1"]


def slot(fail=(), last=False, run="r1"):
    LOG.clear()
    FAIL.clear()
    FAIL.update(fail)
    STORY.clear()
    RUN[0] = run
    M.is_last_slot = lambda now=None: last
    return M.scheduled_script("de")


def fresh(**kw):
    H.HELD_FILE.write_text(json.dumps({**copy.deepcopy(raw), "date": config.today_local_str(), **kw}))


def data():
    return json.loads(H.HELD_FILE.read_text())


raw.pop("draft", None)
old_title = PLAN.seo.title

# 1) Yazarken 3. bölümde 503: video yok, eski senaryo ve biten adımlar saklı, onarım hakkı düşmez
fresh()
ok(slot([3]) is None and LOG == ["research", "arc", "act1", "act2", "x3"], f"503'te durur, video üretilmez: {LOG}")
held = data()
ok(held["repairs"] == 0 and held["plan"]["word_count"] == PLAN.word_count, "eski senaryo ve onarım hakkı duruyor")
ok([a["act_id"] for a in held["draft"]["acts"]] == [1, 2] and held["draft"]["tries"] == 0, "biten iki bölüm saklı")
ok(
    held["draft"]["dossier"]["audited"]
    and held["draft"]["dossier"]["side"] == ["F30"]
    and not held["dossier"].get("audited"),
    "yeni araştırma dosyası yarım kayıtta, eskisi değişmedi",
)

# 2) Sonraki saat yine takılır: araştırma, plan ve ilk bölümler yeniden yazılmaz
ok(slot([4], run="r2") is None and LOG == ["act3", "x4"], f"kaldığı bölümden sürer: {LOG}")
ok(len(data()["draft"]["acts"]) == 3, "üçüncü bölüm de saklandı")
ok("[r1]" in STORY[3] and "[Act 2]" in STORY[3], "önceki bölümleri görerek yazar")

# 3) Son saat: kalan bölümler yazılır, video yeni metinle; yarım kayıt silinir
p = slot(run="r3", last=True)
ok(LOG == ["act4", "act5", "revise", "seo"], f"yalnızca kalan adımlar: {LOG}")
runs = [next(r for r in ("r1", "r2", "r3") if f"[{r}]" in a.sentences[0].text) for a in p.acts]
ok(runs == ["r1", "r1", "r2", "r3", "r3"], f"bölümler üç çalışmadan birleşti: {runs}")
ok(p.critique["writer"] == {"helium": 6}, "yazan modeller üç çalışma boyunca sayılır")
held = data()
ok("draft" not in held and held["repairs"] == 1 and held["dossier"]["audited"], "yarım kayıt silindi")
ok([s.id for s in p.acts[2].sentences][:2] == ["A3-00", "A3-01"], "cümle numaraları sırayla")

# 4) Son saatte de bitmezse eski metin yayınlanır, yarım metin asla
fresh()
p = slot([5], last=True)
ok(p is not None and p.seo.title == old_title and p.word_count == PLAN.word_count, "son saatte eski metin yayınlanır")
ok(len(data()["draft"]["acts"]) == 4, "biten dört bölüm yine de saklı")
H.release(PLAN.topic_id)
ok(not set(data()) & {"plan", "dossier", "draft"} and data()["used"], "yükleme sonrası kayıt boşalır")

# 5) Bölümler bitti, başlıkta 503: yazım yeniden yapılmaz
fresh()
ok(slot(["seo"]) is None and len(data()["draft"]["acts"]) == 5, "başlık adımında durdu, beş bölüm saklı")
ok(slot(last=True) is not None and LOG == ["revise", "seo"], f"yalnızca başlık adımı sürer: {LOG}")

# 6) Araştırma bitti, plan yazılamadı
fresh()
real = Crew.plan_arc


def no_arc(*args):
    raise LL.LLMError("503")


Crew.plan_arc = no_arc
ok(slot() is None and LOG == ["research"], "plan yazılamadı, araştırma saklı")
Crew.plan_arc = real
ok(slot([1]) is None and LOG == ["arc", "x1"], f"araştırma yeniden yapılmaz: {LOG}")


# 7) Bozuk ya da uymayan kayıt: araştırma kullanılır, metin baştan yazılır
def broken(change):
    fresh()
    slot([3])
    held = data()
    change(held["draft"])
    H.HELD_FILE.write_text(json.dumps(held))
    slot()
    return LOG[:]


full = ["arc", "act1", "act2", "act3", "act4", "act5", "revise", "seo"]
six_days_ago = (config.now_local().date() - timedelta(days=6)).isoformat()
ok(broken(lambda d: d["arc"]["acts"].pop()) == full, "planda bölüm eksik")
ok(broken(lambda d: d["acts"][0]["sentences"][0]["fact_ids"].append("F999")) == full, "cümlede olmayan olgu")
ok(broken(lambda d: d["arc"]["acts"][0]["fact_ids"].append("F999")) == full[3:], "planda olmayan olgu engel değil")
ok(broken(lambda d: d["acts"].pop(0)) == full, "ilk bölüm eksik")
ok(broken(lambda d: d.update(variant="yok")) == full, "bilinmeyen anlatım yapısı")
ok(broken(lambda d: d["acts"][1].update(sentences=[])) == full, "boş bölüm")
ok(Crew.last.llm.used == {"helium": full[:6]}, "atılan metnin yazarı sayılmaz")
ok(broken(lambda d: d.update(dossier={"x": 1})) == ["research", *full], "bozuk araştırma dosyası")
ok(broken(lambda d: d.update(date=six_days_ago)) == ["research", *full], "eski kayıt")
ok(broken(lambda d: d.update(topic_id="baska")) == ["research", *full], "başka konunun kaydı")

# 8) Hiç ilerlemeyen kayıt sonunda atılır
fresh()
slot([1])
restarted = []
for _ in range(8):
    slot([1])
    restarted.append("research" in LOG)
ok(restarted.index(True) == config.DRAFT_MAX_TRIES, f"{config.DRAFT_MAX_TRIES} boş denemeden sonra baştan başlar")

# 9) Hazır senaryo yok (yeni konu): araştırma bir kez, yarım kalan konu önceden yazımda (Salı, Cumartesi) sürer
H.HELD_FILE.unlink()
stopped = False
try:
    slot([4])
except LL.LLMError:
    stopped = True
ok(stopped and LOG == ["run", "arc", "act1", "act2", "act3", "x4"], f"yeni konu yarıda kaldı: {LOG}")
ok(H.load("de") is None, "yarım metin hazır senaryo sayılmaz")
LOG.clear()
FAIL.clear()
ok(M.prewrite("de") == 0 and LOG == ["act4", "act5", "revise", "seo"], f"önceden yazım yarım konuyu sürdürür: {LOG}")
ok(H.load("de") is not None and "draft" not in data(), "senaryo hazır, yarım kayıt silindi")

# 10) Elle başlatılan çalışma kayda dokunmaz
fresh()
slot([3])
before = H.HELD_FILE.read_text()
LOG.clear()
FAIL.clear()
M.write_script("de")
ok(LOG[0] == "run" and H.HELD_FILE.read_text() == before, "elle başlatılan çalışma saklanan kaydı değiştirmez")
H.release("baska-konu")
ok("draft" in data(), "başka konunun yüklemesi yarım kaydı silmez")

# 11) Yayınlanmış konunun ve başka dilin yarım kaydı kullanılmaz
H.history.load = lambda: [{"topic_id": PLAN.topic_id, "status": "uploaded"}]
ok(H.load_draft("de") is None, "yayınlanmış konu")
H.history.load = lambda: copy.deepcopy(hist)
ok(H.load_draft("tr") is None, "başka dil")
done()
