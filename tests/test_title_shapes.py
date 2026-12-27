"""Başlık kalıpları: konu etiketi ve karşılıksız 'kayıp/gizli' sözü bir kez geri gönderilir (PR #62)."""

from types import SimpleNamespace as NS

from common import FakeJudge, done, load_plan, ok

from src import agents_editorial as E, packaging as P, stilbuch as S

# --- konu etiketi: yayındaki başlıklar (hepsi etiketliydi) ve üç yeni kalıp
labelled = {
    "Kernkraftwerk Gundremmingen: Warum beendete ein Kurzschluss die Zukunft von Block A?": "Kernkraftwerk Gundremmingen",
    "825 Millionen Pfund: Wie ein einzelner Händler die Barings Bank zum Zusammenbruch brachte": "825 Millionen Pfund",
    "Himmelsscheibe von Nebra: Bronzezeit oder Eisenzeit?": "Himmelsscheibe von Nebra",
    "Metropolis 1927: Wie ein Film-Flop den Medienkonzern UFA in den Ruin trieb": "Metropolis 1927",
}
ok(all(S.title_label(t) == want for t, want in labelled.items()), "yayındaki etiketli başlıklar tanınır")
free = (
    "Warum ein Kurzschluss das Kernkraftwerk Gundremmingen für immer stilllegte",
    "Stauffenberg wollte Hitler töten – was wurde aus seiner Familie?",
    "Was der KGB im Tunnel unter Berlin wirklich hörte",
    "Warum fiel um 10:35 Uhr der Strom aus?",
    "Wer log hier? Die Antwort: ein Protokoll",
)
ok(not any(S.title_label(t) for t in free), "tek cümlelik başlık, saat ve sonradan gelen iki nokta serbest")
# --- kayıp/gizli sözcükleri
ok(S.hidden_unbacked("Das verschollene Protokoll", "Das Protokoll liegt im Archiv.") == "verschollene", "karşılıksız")
ok(S.hidden_unbacked("Das verschollene Protokoll", "1945 verschwand das Protokoll.") is None, "aynı anlam yeter")
ok(S.hidden_unbacked("Der geheime Tunnel", "Sie versteckten den Eingang.") is None, "gizli ~ saklı")
ok(S.hidden_unbacked("Warum fiel der Strom aus?", "") is None, "sıradan başlık")
ok(S.hidden_unbacked("The hidden tunnel", "", "en") is None, "yalnızca Almanca")
# --- paketleme akışı
plan = load_plan()
crew = E.EditorialCrew.__new__(E.EditorialCrew)
crew.system, crew.lang = "", NS(code="de", name="German")
seo = plan.seo.model_dump()
keys = "description_intro tags hashtags thumbnail_tag thumbnail_prompt_en music_mood shorts_hook discussion_question"
base = {k: seo[k] for k in keys.split()}
base |= {"chapter_titles": [a.chapter_title for a in plan.acts], "thumbnail_object": "Ventil", "music_mood": "tension"}
base["thumbnail_text"] = "3 METER WASSER"
arc, d, name = NS(working_title=plan.working_title, twist_fact_id=""), NS(facts=[]), "Kernkraftwerk Gundremmingen"


def build(*titles, **extra):
    crew.judge = FakeJudge([{**base, "title": t, **extra} for t in titles])
    return crew.build_seo(plan.acts, d, arc, plan.structure_variant, name).title, crew.judge.asks


old, good = plan.seo.title, free[0]
title, asks = build(old, good)
ok(title == good and len(asks) == 1 and f"'{name}:'" in asks[0], "etiketli başlık geri gönderilir")
title, asks = build(old, old)
ok(title == old and len(asks) == 1, "ikinci kez de etiketliyse üretim durmaz, yalnızca bir kez sorulur")
title, asks = build(good)
ok(title == good and not asks, "yeni kalıptaki başlık ek istek harcamaz")
title, asks = build("Das vergessene Kernkraftwerk Gundremmingen und sein Ende", good)
ok(title == good and "never does" in asks[0], "anlatımda olmayan 'vergessen' geri gönderilir")
title, asks = build(old, good, thumbnail_object="Isolator")
ok(title == good and len(asks) == 1 and "thumbnail_object" in asks[0], "başlık ve nesne aynı istekte sorulur")
title, asks = build("Warum ein Kurzschluss diesen Reaktor für immer stilllegte", good)
ok(title == good and "central figure" in asks[0], "merkezdeki ad kuralı sürer")
title, asks = build(good, good, thumbnail_device="CX-52")
ok(title == good and len(asks) == 1 and "thumbnail_place_en" in asks[0], "cihazın yedek yeri bir kez sorulur, durdurmaz")
p = crew.judge.prompt
ok("TITLE SHAPES" in p and "Open with the name" not in p, "istemde üç kalıp var, 'adla başla' yok")
ok("{" not in p.split("TITLE SHAPES")[1].split("FIGURES IN")[0], "istemde doldurulmamış alan yok")
# --- merkezdeki ad: tam ad evlilik soyadıyla bitse de anlatımdaki ad sayılır (26.12.2026, Iva Toguri)
iva = "Iva Ikuko Toguri D’Aquino"
told = [
    ["Mit 750.000 Dollar war Iva Toguris Prozess teuer.", "Wie wurde Iva Toguri verurteilt?"],
    ["Toguri lehnte die Staatsbürgerschaft ab.", "Major Charles Cousens schlägt Iva Toguri vor.", "Cousens war Major."],
    ["Cousens will ihre Stimme.", "Toguri tritt am Mikrofon auf.", "Der Präsident begnadigte Toguri."],
]
acts = [NS(sentences=[NS(text=t) for t in a]) for a in told]
flat = [t for a in told for t in a]
ok(P.spoken_name(iva, flat) == "Iva Toguri", "anlatımdaki kısa ad bulunur")
ok(E.central_name(acts, NS(key_figures=["Charles Cousens", iva], sources=[])) == "Iva Toguri", "başlık yan kişiye kaymaz")
ok(P.spoken_name("Johann Wolfgang von Goethe", ["Goethe reist.", "Johann Wolfgang Goethe schreibt."])
   == "Johann Wolfgang von Goethe", "soyadıyla anılan kişinin adı değişmez")
ok(P.spoken_name("Wayne M. Collins", ["Wayne Collins half ihr."]) == "Wayne M. Collins", "ortadaki harf ad sayılmaz")
ok(P.spoken_name(iva, ["Toguri kam an Bord."]) == iva, "kısa ad aynen geçmiyorsa uydurulmaz")
done()
