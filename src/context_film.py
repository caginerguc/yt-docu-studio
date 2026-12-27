"""Aynı konunun dönem filmi (23.12.2026): olayın kendi filmi bulunamayan kesitlerde, aynı TÜR yer, makine ya da mesleğin
gerçek kamu malı filmi. Örnek: Gundremmingen 1977'nin serbest filmi yok; "Atomic Power at Shippingport" (1958) var.

Kanal sahibinin sırası: önce olayın kendi filmi (media_generator._archive_film), yoksa bu, sonra fotoğraf, kart, stok, yapay
zekâ. Ekranda kesit boyunca VERGLEICHSFILM kartı durur (filmin adı, yeri, yılı): olayın kendi görüntüsü sanılmaz.

Akış (video başına bir kez, ilk ihtiyaçta):
  1. topics():     Flash-Lite, konunun türünü adlandıran 3-6 İngilizce arama terimi verir ("atomic power").
  2. candidates(): Internet Archive'ın belgesel koleksiyonları; kamu malı lisans, olaydan 20 yıl önce - 10 yıl sonra.
  3. choose():     Flash-Lite uygun filmleri ve çekildikleri yeri seçer. Yer, filmin kaydında geçmiyorsa yazılmaz.
Seçim yapılamazsa film kullanılmaz: 23.12.2026 taramasında aynı terimler nükleer patlama denemelerini, bir yanık servisini
ve "Nosferatu"yu da getirdi. Her kesit ayrıca cümleyle karşılaştırılır (src/image_check.py).
"""
from __future__ import annotations

import logging
import re
from typing import Any, Callable

from pydantic import BaseModel

from src import config, fiction

log = logging.getLogger("makrokontext.contextfilm")

YEARS = (-20, 10)                 # olay yılının 20 yıl öncesi - 10 yıl sonrası
FILMS_MAX = 5                     # seçilen film sayısı
CANDIDATES_MAX = 40
DEADLINE_S = 150
# Modele gösterilmeden elenen başlıklar: şiddet, silah denemesi; birkaç haberi bir arada veren makaralar çağıranda elenir
_NO_TITLE = re.compile(r"explosion|exploded|bomb|blast|atrocit|burn ward|wounded|casualt|corpse|bod(?:y|ies)\b|execution|"
                       r"autops|concentration camp|surger|amputat|suicide|cartoon|horror|trailer|nosferatu", re.I)
PART = re.compile(r"\(part [^)]*\)", re.I)


class FilmTopics(BaseModel):
    topics: list[str]


class FilmPick(BaseModel):
    n: int
    own: bool                     # filmin konusu anlatılan olayın, yerin ya da kişinin kendisi
    place: str


class FilmPicks(BaseModel):
    films: list[FilmPick]


def story(plan: Any) -> str:
    seo = getattr(plan, "seo", None)
    where = ", ".join(x for x in (str(getattr(plan, "case_place", "") or ""), str(getattr(plan, "case_year", "") or "")) if x)
    acts = "; ".join(filter(None, (a.chapter_title or a.name for a in getattr(plan, "acts", None) or [])))
    return (f"Title: {getattr(seo, 'title', '') or getattr(plan, 'working_title', '')}\nPlace and year: {where or '-'}\n"
            f"Summary: {getattr(seo, 'description_intro', '') or '-'}\nChapters: {acts or '-'}")


def _ask(llm: Any, prompt: str, schema: type[BaseModel], validate: Callable[[Any], None], label: str, **more: Any) -> Any:
    """Yalnızca Flash-Lite: senaryo ve kapak modellerinin günlük hakkına dokunmaz."""
    from src.llm import LLM, call_with_deadline
    llm = llm or LLM(timeout_s=60)
    return call_with_deadline(lambda: llm.generate_json(prompt, schema, temperature=0.2, validate=validate, label=label,
                                                        main=config.LITE_MODELS, waits=config.LLM_ROUND_WAITS_S[:1], **more),
                              DEADLINE_S, name=label)


def topics(plan: Any, llm: Any = None) -> list[str]:
    def validate(o: FilmTopics) -> None:
        if not 2 <= len(o.topics) <= 6 or any(not 1 <= len(t.split()) <= 3 for t in o.topics):
            raise ValueError("give 3-6 topics of 1-3 words each")

    prompt = f"""A German history documentary looks for real period film in the catalogues of US newsreels and government films.
No film of the event itself exists there. Find films that show the same KIND of thing.

STORY
{story(plan)}

Return topics: 3-6 English search terms, most specific first. Each names the kind of place, machine, vehicle, work or
institution this story is about, in the plain words a film catalogue of that time used, 1-2 words ('atomic power',
'coal mine', 'airship', 'spy trial'). No names of the story's people, towns or companies, no moods, no abstract ideas,
no words so broad that they would find anything ('history', 'germany', 'people')."""
    o = _ask(llm, prompt, FilmTopics, validate, "film-topics")
    clean = [" ".join(re.findall(r"[A-Za-z0-9]+", t)).lower() for t in o.topics]
    return [t for t in dict.fromkeys(clean) if len(t) >= 3]


def search_params(topic: str, year: int, collections: tuple[str, ...]) -> list[tuple[str, str]]:
    words = " AND ".join(topic.split())            # açıklamada tam ifade: ayrı kelimeler ilgisiz savaş filmi getirdi
    q = (f"(title:({words}) OR subject:({words}) OR description:(\"{topic}\")) AND mediatype:(movies) "
         f"AND collection:({' OR '.join(collections)}) AND year:[{year + YEARS[0]} TO {year + YEARS[1]}]")
    return [("q", q), ("rows", "40"), ("output", "json"), ("sort[]", "downloads desc"),
            *(("fl[]", f) for f in ("identifier", "title", "description", "licenseurl", "year", "date"))]


def film_name(title: str) -> str:
    """Karttaki film adı: köşeli ayraç, bölüm numarası, biçim notu ve sondaki tarih olmadan."""
    t = re.sub(r"[\[\]]", "", title or "")
    t = re.sub(r"\((?:part|standard|wide|silent|sound)[^)]*\)|,?\s*(?:ca\.\s*)?\d{1,4}/\d{1,2}/\d{1,4}\s*$", "", t, flags=re.I)
    t = " ".join(t.split()).strip(" ,.-")
    return t if len(t) <= 52 else t[:51].rsplit(" ", 1)[0].rstrip(" ,.-") + "…"


def grounded_place(place: str, record: str) -> str:
    """Modelin verdiği yer yalnızca filmin kaydında (başlık, açıklama) geçiyorsa yazılır: uydurma yer olmasın."""
    place = " ".join((place or "").split()).strip(" .,-")
    head = re.findall(r"[^\W\d_]{3,}", place.split(",")[0])
    return place if head and len(place) <= 40 and all(w.lower() in record.lower() for w in head) else ""


def choose(plan: Any, cands: list[dict], llm: Any = None) -> list[dict]:
    def validate(o: FilmPicks) -> None:
        if any(not 1 <= f.n <= len(cands) for f in o.films):
            raise ValueError(f"n must be 1-{len(cands)}")

    lines = "\n".join(f"{i}. {c['year'] or '?'} | {c['title']} | {c['about'][:320]}" for i, c in enumerate(cands, 1))
    prompt = f"""A German history documentary has no film of its event. It may show real period film of the same KIND of thing instead,
labelled on screen with the film's title, place and year.

STORY
{story(plan)}

FILMS (number | year | title | catalogue text):
{lines}

Return films: at most {FILMS_MAX}, best first; an empty list is a good answer when nothing fits.
- Choose a film only if most of it shows the same kind of place, machine, vehicle, work or institution as the story,
  filmed for real (inside a power station, in a coal mine, on an airship).
- Never choose: weapon tests, explosions, combat, injured or dead people, hospital wards with patients, cartoons,
  acted films, campaign or hate propaganda, films about another subject that only mention the word, reels that join
  several news stories.
- own: true if the film shows this very event, or the very place, object or person the story is about; the label would be
  wrong for it. Otherwise false.
- place: where it was filmed, as 'Town, Country' in German ('Shippingport, USA'), only if the catalogue text or title
  names it; otherwise an empty string."""
    o = _ask(llm, prompt, FilmPicks, validate, "film-choice")
    out, seen = [], set()
    for f in o.films:
        c = cands[f.n - 1]
        if f.n in seen or len(out) >= FILMS_MAX:
            continue
        seen.add(f.n)
        if f.own:                 # VERGLEICHSFILM kartı yanlış olurdu; olayın kendi filmini media_generator adıyla arar
            log.info("Dönem filmi olarak alınmadı, olayın kendisini gösteriyor: %s (%s)", c["title"][:80], c["url"])
            continue
        out.append({**c, "place": grounded_place(f.place, f"{c['title']} {c['about']}")})
    return out


def find(plan: Any, year: int, search: Callable[[list[tuple[str, str]]], list[dict]], collections: tuple[str, ...],
         llm: Any = None) -> list[dict]:
    """Konunun dönem filmleri, en uygunu önce. search: Internet Archive aramasını yapıp uygun lisanslı kayıtları
    ({id, title, year, url, about}) döndürür. Hata ya da kararsızlıkta boş liste."""
    try:
        terms = topics(plan, llm)
        hits: dict[str, dict] = {}
        for t in terms:
            for c in search(search_params(t, year, collections)):
                if not _NO_TITLE.search(c["title"]) and not fiction.is_fiction(f"{c['title']} . {c['about']}", moving=True):
                    in_title = all(w in c["title"].lower() for w in t.split())
                    old = hits.setdefault(c["id"], {**c, "score": 0})
                    old["score"] += 2 if in_title else 1
        cands = sorted(hits.values(), key=lambda c: (-c["score"], abs(int(c["year"] or year) - year)))[:CANDIDATES_MAX]
        films = choose(plan, cands, llm) if cands else []
    except Exception as e:  # noqa: BLE001 - dönem filmi isteğe bağlıdır, üretimi durdurmaz
        log.warning("Aynı konunun dönem filmi aranamadı: %s", " ".join(str(e).split())[:200])
        return []
    log.info("Aynı konunun dönem filmi: %d aday, %d uygun (terimler: %s)%s", len(cands), len(films), ", ".join(terms),
             "".join(f" | {c['title'][:60]} ({c['year']}, {c['place'] or 'yer yazılmaz'})" for c in films))
    return films
