"""Olayın kendi filmi yoksa aynı konunun dönem filmi, VERGLEICHSFILM kartıyla (PR #58)."""

import subprocess
from collections import Counter
from types import SimpleNamespace as NS

from common import TMP as tmp, config, done, load_plan, ok
from PIL import Image

from src import context_film as C, media_generator as M, overlays
from src.image_check import FIT, NO

plan = load_plan()
st = C.story(plan)
ok("Gundremmingen" in st and "1977" in st, "hikâye özeti yer ve yılı içerir")

# --- modül
ok(C.film_name("Atomic Power at Shippingport (Part I)") == "Atomic Power at Shippingport", "bölüm numarası atılır")
ok(C.film_name("[First Private Atom Power Plant Opens]") == "First Private Atom Power Plant Opens", "ayraç atılır")
ok(C.film_name("Giant Dirigible Sets Record, 1936/05/11") == "Giant Dirigible Sets Record", "tarih atılır")
ok(len(C.film_name("A" * 20 + " " + "B" * 20 + " " + "C" * 20)) <= 52, "uzun ad kısalır")
ok(C.grounded_place("Pleasanton, USA", "opens at Pleasanton, Calif.") == "Pleasanton, USA", "kayıttaki yer yazılır")
ok(C.grounded_place("Chicago, USA", "opens at Pleasanton, Calif.") == "", "kayıtta olmayan yer yazılmaz")


class L:
    def __init__(s, picks, topics=("atomic power", "nuclear reactor")):
        s.picks, s.topics, s.calls = picks, list(topics), []

    def generate_json(s, prompt, schema, validate=None, main=None, **k):
        s.calls.append((schema.__name__, tuple(main or ())))
        o = C.FilmTopics(topics=s.topics) if schema is C.FilmTopics else C.FilmPicks(films=s.picks)
        validate(o)
        return o


D = lambda i, t, y="1958", a="", **k: {
    "id": i,
    "title": t,
    "year": y,
    "url": "https://archive.org/details/" + i,
    "about": a,
    "era": True,
    **k,
}
pool = [
    D("a", "Atomic Power at Shippingport (Part I)"),
    D("b", "Atomic Power Bomb Test Explosion"),
    D("c", "Gundremmingen atomic power"),
]
llm = L(
    [
        C.FilmPick(n=1, own=False, place="Shippingport, USA"),
        C.FilmPick(n=2, own=True, place=""),
        C.FilmPick(n=1, own=False, place=""),
    ]
)
r = C.find(plan, 1977, lambda p: pool, ("prelinger",), llm)
ok(
    [x["id"] for x in r] == ["a"] and r[0]["place"] == "Shippingport, USA",
    "olayın kendi filmi ve patlama 'karşılaştırma' olmaz, tekrar bir kez",
)
ok(all(set(m) == set(config.LITE_MODELS) for _, m in llm.calls), "yalnızca Flash-Lite kullanılır")
ok(
    C.find(plan, 1977, lambda p: pool, ("prelinger",), L([C.FilmPick(n=99, own=False, place="")])) == [],
    "geçersiz seçim -> film yok",
)


def boom(p):
    raise RuntimeError("ağ")


ok(C.find(plan, 1977, boom, ("prelinger",), L([])) == [], "arama hatası üretimi durdurmaz")

# --- üretici
src = tmp / "f.mp4"
subprocess.run(
    "ffmpeg -y -loglevel error -f lavfi -i testsrc=s=640x480:r=24:d=200 -c:v libx264 -preset ultrafast".split()
    + [str(src)],
    check=True,
)


def gen(verdicts=None, films=2):
    g = M.MediaGenerator(plan)
    g.ia_ok = True
    g.film_year = 1977
    g._context = [D(f"f{i}", f"Film {i}", place="Shippingport, USA") for i in range(films)]
    g._ia_film = lambda c: g._ia_films.setdefault(
        c["id"],
        {
            "path": src,
            "dur": 200.0,
            "aspect": 4 / 3,
            "uses": 0,
            "title": c["title"],
            "year": c["year"],
            "url": c["url"],
            "max_uses": 4,
            "era": True,
        },
    )
    g.check.verdict = lambda sid, p, t, prov: ((verdicts or (lambda s, p: FIT))(sid, p), 0.9)
    g.check.ok = True
    return g


def fast(src, dst, *a):
    dst.write_bytes(b"x" * 50000)
    return True


g = gen()
sid = next(s.id for s in plan.sentences() if g._context_free(s.id))
p = config.SCENES_DIR / f"{sid}_shot0.mp4"
ok(g._context_film(sid, p) and p.exists(), "gerçek kesim: kesit üretildi")
o = g.origins[p.name]
ok(
    o["context"] == "Shippingport, USA" and o["media"] == "film" and g.film_clips == 0 and g.context_clips == 1,
    "köken işaretli, olayın film kotası değişmedi",
)
M.cut_film = fast
short = set(plan.short.sentence_ids)
ids = [s.id for s in plan.sentences()]
ok(all(not g._context_free(s) for s in short), "Short cümlelerinde yok")
ok(not g._context_free(ids[ids.index(plan.short.sentence_ids[-1]) + 1]), "Short'un kuyruk cümlesinde yok")
ok(not g._context_free(ids[0]), "açılışta yok")
free = [s for s in ids if g._context_free(s)]
g = gen(films=9)
got = [s for s in free * 2 if g._context_film(s, config.SCENES_DIR / f"{s}_shot{free.index(s)}.mp4")]
acts = Counter(s.split("-")[0] for s in got)
ok(
    len(got) <= config.CONTEXT_FILM_CLIPS_MAX and max(acts.values()) <= config.CONTEXT_FILM_PER_ACT,
    f"sınırlar: {len(got)} kesit, bölüm başına en çok {max(acts.values())}",
)
g = gen(films=1)
got = sum(g._context_film(s, config.SCENES_DIR / f"{s}_shot1.mp4") for s in free)
ok(got == 4, f"bir filmden en çok 4 ayrı bölüm: {got}")
g = gen(lambda s, p: NO)
res = [g._context_film(s, config.SCENES_DIR / f"{s}_shot2.mp4") for s in free[:6]]
ok(
    not any(res) and g.context_clips == 0 and not g._context_acts.total(),
    "uymayan kesit kullanılmaz, sayaç geri alınır",
)
g = gen(lambda s, p: "skip")
ok(not g._context_film(free[0], config.SCENES_DIR / "x_shot0.mp4"), "denetim cevap vermezse kullanılmaz")
g = gen()
g.film_clips = 20
ok(not g._context_film(free[0], p), "olayın filmi 20 kesiti doldurduysa dönem filmi girmez")
g = gen()
g.film_year = 1850
ok(not g._context_film(free[0], p), "film çağından önce yok")
config.CONTEXT_FILM = False
g = gen()
ok(not g._context_film(free[0], p), "CONTEXT_FILM=0 kapatır")
config.CONTEXT_FILM = True


# --- sıra (fetch_shot)
def order(shot, idx, own=False, sid=None):
    g = gen()
    log = []

    def rec(name, res=False):
        def f(*a, **k):
            if not log or log[-1] != name:
                log.append(name)
            return res

        return f

    g._archive_film = rec("olay filmi", own)
    g._context_film = rec("dönem filmi", False)
    for m, nme in (
        ("_article_image", "foto"),
        ("_archive_items", "foto"),
        ("_wikimedia", "foto"),
        ("_topic_archive", "konu foto"),
        ("_pexels_video", "stok"),
        ("_pixabay_video", "stok"),
        ("_stock_photo", "stok"),
        ("_ai", "yapay zekâ"),
    ):
        if hasattr(g, m):
            setattr(g, m, rec(nme))
    g._film_turn = lambda n: n % 2 == 0
    g._film_anchor = lambda s: "Kernkraftwerk Gundremmingen 1977"
    g.http = NS(
        get=lambda *a, **k: (_ for _ in ()).throw(M.requests.ConnectionError("yok")),
        post=lambda *a, **k: (_ for _ in ()).throw(M.requests.ConnectionError("yok")),
    )
    g.archives.search = lambda *a, **k: []
    try:
        g.fetch_shot(sid or free[3], 7, shot, 1, idx)
    except Exception as e:
        log.append("HATA " + repr(e)[:150])
    return log


shots = [sh for s in plan.sentences() for sh in s.shots]
a = next(s for s in shots if s.source == "archive_photo" and not M.depicts_person(s.archive_query_en or ""))
b = next(s for s in shots if s.source == "stock_video")
x = order(a, 0)
ok(x.index("olay filmi") < x.index("dönem filmi") < x.index("foto"), "olayın filmi > dönem filmi > fotoğraf")
x = order(b, 0)
ok(
    x.index("olay filmi") < x.index("dönem filmi") and ("stok" not in x or x.index("dönem filmi") < x.index("stok")),
    "stok kesitte de önce olayın filmi",
)
x = order(a, 0, own=True)
ok("dönem filmi" not in x, "olayın kendi filmi bulunursa dönem filmine bakılmaz")

# --- ekran
art = overlays.OverlayArt(tmp)
a1 = art.exhibit_card(3, "Foto", "1962", "Wikimedia Commons")
c1 = art.context_card("Atomic Power at Shippingport (Part I)", "1958", "Shippingport, USA", "Internet Archive")
h1, h2 = Image.open(a1[0]).size, Image.open(c1[0]).size
ok(a1[2] + h1[1] == c1[2] + h2[1] and h2[0] < 1100, "kart aynı alt çizgide, ekrana sığar")
long = art.context_card("W" * 80, "1958", "Mm" * 18, "Internet Archive")
ok(Image.open(long[0]).width + long[1] < 1920, "en uzun ad ekrana sığar")
done()
