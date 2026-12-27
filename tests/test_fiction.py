"""Kurmaca görüntü gerçek belge diye gösterilmez, kanıt kartlarının yazımı denetlenir (27.12.2026, çalışma #99)."""

from types import SimpleNamespace as NS

from common import config, done, load_plan, ok

from src import agents_editorial as E, context_film, fiction, media_generator as M
from src.archives import Item

# --- 1. Süzgeç: #99'daki gerçek kayıt adları
for name in ("Richard Loo", "Byron Barr and Lotus Long", "Richard Loo and Osa Massen"):
    ok(fiction.is_fiction(f"Tokyo Rose (1946) Press Photo of {name}.jpg"), f"film oyuncusu elenir: {name}")
CARTOON = "Private McGillicuddy - Commandments For Health: Personal Cleanliness"
ok(fiction.is_fiction(f"{CARTOON} . U.S. Navy animated training film by Hugh Harman Productions.", moving=True),
   "çizgi film açıklamasından tanınır")
ok(fiction.is_fiction(CARTOON, "Training Film|World War, 1939-1945 -- United States -- Caricatures and cartoons", True),
   "çizgi film konu başlığından tanınır")
ok(fiction.is_fiction("December 7th . Shows, mostly by dramatization, life in Hawaii", moving=True), "canlandırma filmi elenir")
ok(fiction.is_fiction("a.jpg . Press photo of Richard Loo for the 1946 film Tokyo Rose"), "film fotoğrafı açıklamasından tanınır")
ok(fiction.is_fiction("Szene.jpg", "Black and white photographs|1946 American films"), "Commons'ın film kategorisi yeterlidir")
ok(fiction.is_fiction("Foto.jpg", "Tokyo Rose (film)"), "filmin kendi kategorisi yeterlidir")
REAL = ('Correspondents interview "Tokyo Rose." Iva Toguri, American-born Japanese. - NARA - 520994.tif',
        "1942 Radio Tokyo (Extracts from Japanese newsreels)", "Released U.S. Prisoners Of War 8/31/45 Japan",
        "Adm. Kimmel Testifies On Pearl Harbor, 1946/01/14", "WWII Armed Forces Radio Station VU2ZN, Ledo, India",
        '"Tokyo Rose," Tokyo, Japan, 9/20/1945 . Film of Iva Toguri and announcer recreating propaganda broadcasts.',
        "Apollo 13 Facts: Recovery . Shows the water landing. A computer animation shows the reentry of the Command Module.",
        "Expansion to Air Power . Animated diagrams trace increases in personnel, planes, appropriations",
        "Press photo of President Nixon leaving the White House (1974).jpg", "Kernkraftwerk Gundremmingen (1966).jpg")
for t in REAL:
    ok(not fiction.is_fiction(t, moving=True), f"gerçek kayıt kalır: {t[:60]}")
ok(not fiction.is_fiction("Glienicker Brücke.jpg", "Bridges in Potsdam|Filming locations of Bridge of Spies (film)"),
   "film çekilen gerçek yerin fotoğrafı kalır")
ok(not fiction.is_fiction("Political cartoon on the Tokyo trials, 1948"), "gazete karikatürü gerçek belgedir")
ok(not fiction.is_fiction("The Ford Animated Weekly . National Archives", moving=True), "eski haber filmi dizisi kalır")

# --- 2. Konusu film olan belgeselde süzgeç kapalı
plan = load_plan()
ok(not fiction.film_story(plan), "Gundremmingen film konusu değildir")
sents = lambda *t: (lambda: [NS(text=x) for x in t])
ok(fiction.film_story(NS(sources=[NS(title="Metropolis (Film)")], sentences=sents("Satz."))), "Metropolis (Film): süzgeç kapalı")
ok(fiction.film_story(NS(sources=[NS(title="Fritz Lang")], sentences=sents(
    "Der Regisseur dreht in Babelsberg.", "Das Drehbuch schreibt Thea von Harbou.", "Die Schauspieler frieren."))),
   "anlatımı film dünyasında geçen konu: süzgeç kapalı")
ok(not fiction.film_story(NS(sources=[NS(title="Tokyo Rose")], sentences=sents("Ein Film entstand.", "Er war Schauspieler."))),
   "tek tük film sözcüğü konuyu film yapmaz")


# --- 3. Medya adımı: Commons, müze arşivi ve Internet Archive aynı süzgeçten geçer
def gen(story=False):
    g = M.MediaGenerator(plan)
    g.film_story = story
    return g


def page(title, desc="", cats=""):
    v = lambda x: {"value": x}
    return {"title": f"File:{title}", "pageid": 1, "imageinfo": [{
        "mime": "image/jpeg", "width": 3000, "url": f"https://x/{title}", "descriptionurl": "https://x/p",
        "extmetadata": {"LicenseShortName": v("Public domain"), "License": v("pd"), "ImageDescription": v(desc), "Categories": v(cats)}}]}


pages = [page("Tokyo Rose (1946) Press Photo of Richard Loo.jpg"), page("IMG_1.jpg", "Szenenfoto aus dem Spielfilm"),
         page("Iva Toguri 1945.jpg", "Iva Toguri with correspondents", "Tokyo Rose|NARA images")]
g = gen()
ok([c["title"] for c in g._wiki_pages(pages, "wikimedia")] == ["File:Iva Toguri 1945.jpg"], "Commons: yalnızca gerçek fotoğraf kalır")
ok(len(g.fiction_rejects) == 2 and len(g.report()["fiction_rejects"]) == 2, "elenenler rapora yazılır")
ok(len(gen(True)._wiki_pages(pages, "wikimedia")) == 3, "film konusunda hepsi kalır")

docs = [{"identifier": "a", "title": "Tokyo Rose Cleanliness", "subject": ["Private Snafu", "Caricatures and cartoons"],
         "description": "Animated training film", "licenseurl": "http://creativecommons.org/publicdomain/mark/1.0/", "year": "1945"},
        {"identifier": "b", "title": '"Tokyo Rose," Tokyo, Japan', "subject": "World War II", "description": "Iva Toguri",
         "licenseurl": "http://creativecommons.org/publicdomain/mark/1.0/", "year": "1945"}]
g._get = lambda *a, **k: NS(json=lambda: {"response": {"docs": docs}})
ok([f["id"] for f in g._ia_search("Tokyo Rose", 1945)] == ["b"], "Internet Archive: çizgi film alınmaz")

g = gen()
taken = []
items = [Item(url="u1", title="Tokyo Rose, Filmplakat 1946", page="p", license="Public Domain", about=""),
         Item(url="u2", title="Tokyo Rose, Radiostudio", page="p", license="Public Domain", about="")]
g.archives.providers = lambda: ["europeana"]
g.archives.search = lambda provider, q: items
g._get = lambda url, *a, **k: taken.append(url)
g._archive_items("Tokyo Rose", "", config.SCENES_DIR / "x.jpg")
ok(taken and set(taken) == {"u2"}, "müze arşivi: film afişi indirilmez")

found = [{"id": "c", "title": "Radio station cartoon", "year": "1944", "url": "", "about": "animated"},
         {"id": "d", "title": "Radio station", "year": "1944", "url": "", "about": "filmed in Ledo, India"}]
seen = []
context_film.topics, topics = (lambda plan, llm=None: ["radio station"]), context_film.topics
context_film.choose, choose = (lambda plan, cands, llm=None: seen.extend(c["id"] for c in cands) or []), context_film.choose
context_film.find(plan, 1944, lambda params: found, ("prelinger",))
context_film.topics, context_film.choose = topics, choose
ok(seen == ["d"], "aynı konunun dönem filmi: çizgi film aday olmaz")

# --- 4. Kart yazımı: tek istekte, yalnızca yazım düzeltmesi
OLD = "Die als Sprecher gezwungenen aliierten Kriegsgefangenen Major Charles Cousens und Foumy Saisho, sieben von acht, 1943."
SRC = "Major Charles Cousens und Foumy Saisho waren aliierte Kriegsgefangene."
fix = lambda a, b: E.card_fix_ok(OLD, OLD.replace(a, b), SRC)
ok(fix("aliierten", "alliierten"), "yazım hatası düzeltilir")
ok(not fix("Foumy", "Fumy"), "kaynaktaki ad değiştirilemez")
ok(not fix("1943", "1944") and not fix("sieben", "7"), "sayı değiştirilemez")
ok(not fix("Sprecher gezwungenen", "Moderatoren verpflichteten") and not fix("aliierten ", ""), "yeniden yazma reddedilir")

crew = E.EditorialCrew.__new__(E.EditorialCrew)
crew.system, crew.lang = "", NS(code="de", name="German")
fact, unused = NS(id="F7", claim=OLD, year="1943"), NS(id="F8", claim="Unbenutzt aliierten.", year="")
d = NS(facts=[fact, unused], corpus=lambda: SRC)
s = NS(id="A1-00", text="Das ist ein Satz.", fact_ids=["F7"], evidence="belegt", pause_before=0)
calls = []


def answer(*fixes):
    def review(prompt, schema, **kw):
        calls.append(prompt)
        return schema(corrections=[{"sentence_id": i, "corrected_text": t} for i, t in fixes])
    return review


acts = [NS(act_id=1, name="Akt", sentences=[s])]
crew.review_json = answer(("F7", OLD.replace("aliierten", "alliierten")), ("F8", "Unbenutzt alliierten."))
ok(crew.proofread(acts, d) == 1 and "alliierten" in fact.claim, "lektorat kart metnini düzeltir")
ok(len(calls) == 1 and f"F7: {OLD}" in calls[0] and "F8:" not in calls[0], "ek istek yok, yalnızca kullanılan olgular gider")
ok(unused.claim == "Unbenutzt aliierten.", "kullanılmayan olguya dokunulmaz")
crew.review_json = answer(("F7", "Ganz anderer Text."))
ok(crew.proofread(acts, d) == 0 and "alliierten" in fact.claim, "uygunsuz öneri kartı bozmaz")
done()
