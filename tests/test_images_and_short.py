"""Konu fotoğrafları, yapay zekâ sınırı, yan olgular, son bölümün adı, Short kapağının olayı (PR #57)."""

import os
from collections import Counter
from datetime import datetime
from types import SimpleNamespace as NS
from zoneinfo import ZoneInfo

from common import TMP as tmp, FakeJudge, config, done, load_json, load_plan, ok
from PIL import Image

from src import agents_editorial as E, ai_cover, media_generator as M, short_renderer as R

plan = load_plan()
# --- 1. Short kapağı
ok(plan.short.cover_text == "", "eski plan (cover_text alanı yok) yüklenir")
t, y = R.short_cover_text(plan, plan.short)
ok(y == "1975" and "BLOCK A" not in t, f"eski planda yıl ve yazı Short'un olayından: {t!r} {y}")
ok(
    R.short_cover_text(plan, plan.short.model_copy(update={"cover_text": "ERSTER AKW-UNFALL"}))
    == ("ERSTER AKW-UNFALL", "1975"),
    "yeni planda kapak yazısı",
)
same = plan.short.model_copy(update={"sentence_ids": ["A3-00", "A3-01", "A3-02"]})
ok(R.short_cover_text(plan, same) == ("BLOCK A ENDE", "1977"), "olay belgeselinkiyle aynıysa belgeselin yazısı")
Image.new("RGB", (R.SW, R.SH), (70, 80, 90)).save(tmp / "f.jpg")
for i, (a, b) in enumerate([("ERSTER AKW-UNFALL", "1975"), (t, y), ("WER WAR ER?", "")]):
    p = R.short_thumbnail(tmp / "f.jpg", a, tmp / f"th{i}.jpg", b)
    ok(Image.open(p).size == (R.SW, R.SH), f"kapak çizildi: {a[:30]}")

# --- pick_short doğrulaması
crew = E.EditorialCrew.__new__(E.EditorialCrew)
crew.system = ""
crew.lang = NS(code="de", name="German")
base = dict(
    sentence_ids=plan.short.sentence_ids,
    answer_id=plan.short.sentence_ids[0],
    hook_text=plan.short.hook_text,
    title=plan.short.title,
    cover_object="Ventildeckel",
    cover_prompt_en="Valve",
)
crew.judge = FakeJudge(
    [{**base, "cover_text": "Der erste AKW-Unfall von 1975"}, {**base, "cover_text": "Der erste tödliche AKW-Unfall"}]
)
s = crew.pick_short(plan.acts, plan.seo)
ok(
    s.cover_text == "Der erste tödliche AKW-Unfall" and "year out" in crew.judge.asks[0],
    f"yıl yazan kapak geri gönderilir: {crew.judge.asks}",
)
crew.judge = FakeJudge([{**base, "cover_text": "VIEL ZU KURZ"}] * 2)
s = crew.pick_short(plan.acts, plan.seo)
ok(
    s.cover_text == "" and s.sentence_ids == base["sentence_ids"] and len(crew.judge.asks) == 1,
    "kapak yazısı ikinci kez de kötüyse Short durmaz",
)
ok("cover_text" in crew.judge.prompt, "istemde cover_text")

# --- 2. kapakta kişi / yer
bg = config.SCENES_DIR / "thumb_bg.jpg"
Image.effect_noise((1200, 800), 90).convert("RGB").save(bg, quality=95)
org = {
    "thumb_bg.jpg": {
        "kind": "archive",
        "thumb": True,
        "title": "Luftbild KKW Gundremmingen Kernkraftwerk Gundremmingen",
    }
}


def sub(cats, name="Kernkraftwerk Gundremmingen", year="1977", title=None):
    ai_cover.wiki_categories = lambda t: cats
    pl = plan.model_copy(update={"central_figure": name, "case_year": year})
    pl.seo = plan.seo.model_copy(update={"title": f"{name}: Test", "thumbnail_tag": "AKTE"})
    o = {"thumb_bg.jpg": {**org["thumb_bg.jpg"], "striking": True, "title": title or org["thumb_bg.jpg"]["title"]}}
    return ai_cover.subject_from_plan(pl, o)


s1 = sub(["Kategorie:Kernkraftwerk in Bayern"])
ok(ai_cover.methods(s1)[0] == ("2", "scene"), f"santral: gerçek fotoğrafa dayalı sahne: {ai_cover.methods(s1)}")
s2 = sub(["Kategorie:Mann", "Kategorie:Geboren 1950"], "Peter Berg", title="Peter Berg 1980 portrait")
ok(set(ai_cover.methods(s2)) == {("3", "text")}, "yaşayan 'Peter Berg': yüz üretilmez")
s3 = sub(None, "Peter Berg", title="Peter Berg 1980 portrait")
ok(("2", "scene") not in ai_cover.methods(s3), "madde okunamadı: yüz üretilmez")
s4 = sub(["Kategorie:Schloss in Bayern"], "Schloss Neuschwanstein", "1886", "Schloss Neuschwanstein 1886")
ok(ai_cover.methods(s4)[0] == ("2", "scene"), "1900 öncesi yer: sahne")
s5 = sub(["Kategorie:Gestorben 1840", "Kategorie:Mann"], "Niccolò Paganini", "1840", "Niccolò Paganini portrait")
ok(ai_cover.methods(s5)[0] == ("2", "person"), "Paganini: portre")


# --- 3. son bölümün adı
def act(ev="belegt", text="Der Block wurde 2005 abgebaut."):
    x = plan.acts[4].model_copy(deep=True)
    x.sentences = x.sentences[:2]
    x.sentences[1].text = text
    x.sentences[1].evidence = ev
    return x


ok(
    E.last_chapter_title(plan.acts[4], "Rückbau und neue Pläne", "de") == "Rückbau und neue Pläne",
    "açık nokta yok: editörün adı",
)
ok(E.last_chapter_title(plan.acts[4], "Offene Fragen", "de") == "Was danach geschah", "açık nokta yok, ad soru diyor")
ok(E.last_chapter_title(act("spekulativ"), "Rückbau", "de") == "Was wir nicht wissen", "açık nokta var")
ok(
    E.last_chapter_title(act(text="Warum das Ventil versagte, ist bis heute nicht geklärt."), "Rückbau", "de")
    == "Was wir nicht wissen",
    "bilinmeyen cümlesi",
)

# --- 4. yan olgular
F = lambda i: NS(id=i, status="belegt", claim=f"Fakt {i}", year="", source_id="S1", quote="")
d = NS(facts=[F(f"F{i}") for i in range(1, 11)], side=["F8", "F9", "F10"])
ok([f.id for f in E.unused_facts(d, {"F1"})] == ["F2", "F3", "F4", "F5", "F6", "F7"], "uzunluk yeterli: yan olgu yok")
ok(len(E.unused_facts(d, {f"F{i}" for i in range(1, 7)}, 40)) == 4, "metin kısa: yan olgu da verilir")
ok(E.unused_facts(d, {f"F{i}" for i in range(1, 8)}, 0) == [], "ana olgu bitti, metin yeterli: boş")

# repair_sentences: model yine de yan olgu eklemeye kalkarsa
acts = [a.model_copy(deep=True) for a in plan.acts]
facts = [
    NS(id=f.id, claim=f.claim, status=f.status, year=f.year, source_id=f.source_id, quote=f.claim) for f in plan.facts
]
for a in acts:
    for x in a.sentences:
        x.fact_ids = [i for i in x.fact_ids if i != "F18"]


class D(NS):
    def corpus(self):
        return " ".join(f.claim for f in self.facts)


dd = D(facts=facts, side=["F16", "F17", "F18"], sources=plan.sources, open_questions=[])
crew.open_issues = lambda a, b: {"A1-01": "x"}
crew._checked_fix = lambda x, act_id, d, nums: (x.text, x.fact_ids)
fields = E.RepairResult.model_fields
Fix = fields["fixes"].annotation.__args__[0]


class LLM:
    def generate_json(self, prompt, schema, **k):
        self.prompt = prompt
        return E.RepairResult(
            fixes=[
                Fix(
                    sentence_id="A5-05",
                    action="insert_after",
                    text="Ein Gutachten von 2017 sah Mängel.",
                    fact_ids=["F18"],
                    evidence="belegt",
                ),
                Fix(
                    sentence_id="A5-05",
                    action="rewrite",
                    text="Beim Rückbau fielen rund 10.000 Tonnen Schrott an.",
                    fact_ids=["F12"],
                    evidence="belegt",
                ),
            ]
        )


crew.llm = LLM()
crit = NS(
    overall=6, hook_score=6, pacing_score=6, clarity_score=6, originality_score=6,
    issues=[], passing_names=[], acts_to_rewrite=[5],
)
k = crew.repair_sentences(acts, dd, crit, 984)
ok(
    k == 1 and not any("Gutachten von 2017" in s.text for a in acts for s in a.sentences),
    f"yan olgu eklenmedi, düzeltme uygulandı ({k})",
)
ok(
    "LEAVE OUT" in crew.llm.prompt and "F18" in crew.llm.prompt.split("LEAVE OUT")[1][:120],
    "istem yan olguyu dışarıda bırakır",
)
for a in acts:
    a.sentences = a.sentences[:6]
k = crew.repair_sentences(acts, dd, crit, 984)
ok("F18" in crew.llm.prompt.split("NOT USED YET")[1][:200], "metin kısa: yan olgu malzeme olur")

# --- 5. konu havuzu
g = M.MediaGenerator(plan)
names = g._topic_names()
ok(names[0] == plan.sources[0].title and len(names) <= 3, f"konu adları: {names}")
calls = []


def fake(q, limit=20):
    calls.append((q, limit))
    return [
        {"url": f"u{i}", "title": t, "page": "p", "license": "public domain", "desc": d}
        for i, (t, d) in enumerate(
            [
                ("File:IMG_1.jpg", "Kernkraftwerk Gundremmingen Reaktorgebäude 1970"),
                ("File:Logo KKW Gundremmingen.png", "Kernkraftwerk Gundremmingen"),
                ("File:Kirche.jpg", "Kirche in Offingen"),
                ("File:Alt.jpg", "Kernkraftwerk Gundremmingen"),
            ]
        )
    ]


g._wiki_candidates = fake
pool = g._topic_pool({"Alt.jpg"})
ok(
    [c["title"] for c in pool] == ["File:IMG_1.jpg"],
    "havuz: konu adı açıklamada aranır; logo, ilgisiz ve zaten alınmış dosya çıkar",
)
ok(calls[0] == (f'"{names[0]}"', config.TOPIC_POOL_MAX), f"tek arama, tırnaklı ad: {calls[0]}")
g._topic_names = lambda: ["Metropolis (Film)"]
calls.clear()
g._topic_pool(set())
ok(calls[0][0] == '"Metropolis" Film', "ayraç aramayı daraltır")
g._articles = [
    {"url": "a", "title": "File:Fukushima.jpg", "desc": "Fukushima", "license": "pd"},
    {"url": "b", "title": "File:KRB.jpg", "desc": "Kernkraftwerk Gundremmingen", "license": "pd", "topic": True},
    {
        "url": "c",
        "title": "File:KRB2.jpg",
        "desc": "Kernkraftwerk Gundremmingen Leitwarte 1970",
        "license": "pd",
        "topic": True,
    },
]
seen = []
g._take_wiki = lambda c, p, prov, kind="archive": seen.append((c["url"], prov, kind)) or False
g._article_image(("Kernkraftwerk Gundremmingen", "Kernkraftwerk Gundremmingen Leitwarte"), tmp / "A1-00_shot1.jpg")
ok(seen == [("c", "wikimedia", "topic"), ("b", "wikimedia", "topic")], f"en uygun önce: {seen}")
g._refused["c"] = M.REFUSED_MAX
seen.clear()
g._article_image(("Kernkraftwerk Gundremmingen",), tmp / "A1-00_shot1.jpg")
ok([x[0] for x in seen] == ["b"], "beş cümleye uymayan görsel artık denenmez")

g = M.MediaGenerator(plan)
got = []


def acc(name, score, kind):
    v = M.FIT if score >= 0.5 else M.OK if score >= 0.3 else M.NO
    g.check = NS(verdict=lambda *a: (v, score), ok=True)
    p = config.SCENES_DIR / name
    p.write_bytes(b"x" * 6000)
    return g._accept(f"{name}{score}", p, kind, "pixabay", "t", lambda q: got.append((q.name, score)))


ok(
    not acc("A2-01_shot1.jpg", 0.24, "stock")
    and not acc("A2-01_shot1.jpg", 0.27, "stock")
    and not acc("A2-01_shot1.jpg", 0.1, "stock"),
    "uymayan stok kullanılmaz",
)
ok(g._weak["A2-01_shot1"]["score"] == 0.27 and not g._spare, "en iyisi yedekte (arşiv yedeğinden ayrı)")
ok(
    acc("A2-02_shot1.jpg", 0.35, "stock") and not acc("A2-03_shot1.jpg", 0.35, "topic") and "A2-03_shot1" in g._spare,
    "stok 0,35 yeterli; konu fotoğrafı 0,35 yedekte",
)
ok(
    not acc("A2-04_shot1.jpg", 0.27, "archive") and "A2-04_shot1" not in g._spare and "A2-04_shot1" not in g._weak,
    "uymayan arşiv görseli saklanmaz",
)
ok(acc("A2-05_shot1.jpg", 0.6, "topic"), "konu fotoğrafı 0,6 hemen kullanılır")
# --- 6. yapay zekâ sınırı: #91'in kesitleri
shots91 = load_json("shots.json")
org, best = shots91["kinds"], shots91["stock_scores"]
tasks, status, kinds = [], [], []
for s_ in plan.sentences():
    for i, sh in enumerate(s_.shots, 1):
        tasks.append((s_.id, i, sh, 1, len(tasks)))
        kinds.append(org.get(f"{s_.id}_shot{i}.jpg") or org.get(f"{s_.id}_shot{i}.mp4"))


def run(kinds, extra=0):
    g = M.MediaGenerator(plan)
    g.stats = Counter()
    g.origins = {}
    for f in config.SCENES_DIR.glob("A*"):
        f.unlink()
    kinds = list(kinds)
    miss = [i for i, k in enumerate(kinds) if k == "missing"]
    for i in miss[:: max(1, len(miss) // extra)][:extra] if extra else []:
        kinds[i] = "archive"  # havuzdan gelen yeni fotoğraflar
    status = ["missing" if k == "missing" else "ok" for k in kinds]
    for (sid, idx, *_), k in zip(tasks, kinds):
        if k != "missing":
            p = M.MediaGenerator.shot_paths(sid, idx)[1]
            p.write_bytes(os.urandom(6000))
            g.origins[p.name] = {"kind": k, "title": sid}

    def ai(sid, idx):
        def f():
            p = M.MediaGenerator.shot_paths(sid, idx)[1]
            p.write_bytes(b"a" * 6000)
            g.origins[p.name] = {"kind": "ai"}
            g._count("ai_image")
            return True

        return f

    for (sid, idx, *_), k in zip(tasks, kinds):
        if k == "missing":
            g._ai_wait[(sid, idx)] = ai(sid, idx)
        p = M.MediaGenerator.shot_paths(sid, idx)[1]
        if k == "missing" and best.get(p.stem, 0) >= config.IMAGE_FIT_FILL:  # gerçek #91 puanları
            f = config.SCENES_DIR / f"_weak_{p.name}"
            f.write_bytes(b"s" * 6000)
            g._weak[p.stem] = {
                "score": best[p.stem],
                "file": f,
                "key": p.stem,
                "cc_by": False,
                "commit": lambda q, g=g: (
                    g.origins.__setitem__(q.name, {"kind": "stock", "title": "w"}),
                    g._count("stock_photo"),
                ),
            }
    g._fill_missing(tasks, status)
    src = Counter(v["title"] for v in g.origins.values() if v.get("reused"))
    return g.stats["ai_image"], g.stats["reused"], max(src.values(), default=0), g.stats["fallback_canvas"]


N = len(tasks)
for extra in (0, 10, 20, 30):
    a, r, m, b = run(kinds, extra)
    ok(
        r / N < config.PUBLIC_MAX_WEAK_VISUALS and b == 0 and m <= M.MAX_REUSE_PER_SOURCE,
        f"+{extra} konu fotoğrafı: yapay zekâ %{100 * a / N:.0f}, tekrar %{100 * r / N:.0f} (kalite sınırının altında)",
    )
a, r, m, b = run(kinds, 14)
ok(a <= 0.10 * N, "14 yeni fotoğrafla yapay zekâ en çok %10")
few = ["missing" if i % 12 == 0 else (k if k != "missing" else "stock") for i, k in enumerate(kinds)]
a, r, m, b = run(few)
ok(a + r == few.count("missing"), f"az boşluk: önceki davranış ({a} yapay zekâ, {r} tekrar)")
g = M.MediaGenerator(plan)
vid, img = M.MediaGenerator.shot_paths("A3-05", 1)
for i in range(4):
    g._tries[(vid.name, "stock")] += 1
ok(
    not g._candidate("v5", vid, "stock") and g._candidate("p1", img, "stock"),
    "dört video uymadıysa fotoğraflara yine bakılır",
)
# --- Short'un yayın anı: ertesi gün 10:00 (Berlin), kışın ve yazın; son üretim saatinden sonra da gelecekte
real_now = config.now_local
for now, utc, local in (
    ((2026, 12, 27, 11, 5), "2026-12-28T09:00:00Z", "28.12.2026 10:00"),
    ((2026, 12, 30, 21, 40), "2026-12-31T09:00:00Z", "31.12.2026 10:00"),
    ((2027, 7, 7, 11, 5), "2027-07-08T08:00:00Z", "08.07.2027 10:00"),
):
    config.now_local = lambda now=now: datetime(*now, tzinfo=ZoneInfo("Europe/Berlin"))
    ok(config.shorts_publish_at() == (utc, local), f"Short yayını: {local}")
config.now_local = real_now
done()
