"""Ambalaj (20.12.2026): başlık/kapak formülünün yardımcıları ve açıklamadaki ilgili videolar.

Kanal sahibinin kararı; gerekçe rakip kanal analizi ve YouTube'un resmî "algoritma SSS"i (YouTube Creators,
"YouTube Search & Discovery: 'The Algorithm' and Performance FAQs"):
  * Sistem bir video önerildiğinde seçiliyor mu, ne kadar izleniyor diye bakar. Başlık ve kapak bu seçimi belirler.
  * Kişiselleştirme izleyicinin bir kanalı ya da konuyu ne kadar izlediğine ve hangi videoların birlikte
    izlendiğine bakar. Serinin yeni bölümü eskilerini de izletir.

1. Başlık: merkezdeki ad + çelişki ('Warum [Name] …?'), başta iki noktalı konu etiketi olmadan. Merkezdeki ad (central_figure) anlatımda en çok cümlede
   geçen ana kişidir; kişi yoksa nesne, yer ya da kurum.
2. Kapak: o adın gerçek arşiv portresi (dikey de olsa; yüz sağda, yazı solda), 2-3 kelime ve yıl
   (thumb_year_tag: açılış kartının yılı, kapak yazısının altında).
3. Açıklama: kanalın ilgili 1-2 belgeseli ve serinin oynatma listesi (related_block).
"""
from __future__ import annotations

import json
import logging
import math
import re

from src import config, history, stilbuch

log = logging.getLogger("makrokontext.packaging")

CENTRAL_MIN_MENTIONS = 3        # merkezdeki ad en az bu kadar cümlede geçmeli
RELATED_MAX = 2                 # açıklamadaki ilgili belgesel sayısı
RELATED_MIN_SCORE = 2.0         # bunun altı "ilgili" sayılmaz (aynı seri ya da ortak ad gerekir)
SHORT_MAX_S = 70                # bundan kısa videolar Short sayılır (açıklamaya bağlanmaz)

_LABELS = {
    "de": ("Weitere Akten aus dem Archiv", "Die ganze Reihe"),
    "en": ("More case files from the archive", "The whole series"),
    "tr": ("Arşivden diğer dosyalar", "Serinin tamamı"),
}


# --------------------------------------------------------------------------- #
# 1) Merkezdeki ad
# --------------------------------------------------------------------------- #
def name_core(name: str) -> str:
    """'Konrad Kujau (Fälscher)' -> 'Konrad Kujau'."""
    return " ".join(re.sub(r"\s*\(.*?\)", "", name or "").split()).strip(" ,;:-–")


def mentions(name: str, text: str) -> bool:
    """Ad metinde geçiyor mu: tam adı ya da soyadı; Almanca iyelik ekiyle ('Hugenbergs'). 4 harfli soyad yalnızca
    büyük harfle yazılmışsa sayılır ('Kohl' evet, 'dauerte lang' hayır)."""
    core = name_core(name)
    text = text or ""
    if not core or not text:
        return False
    if len(core) >= 4 and re.search(rf"(?<!\w){re.escape(core.casefold())}(?:e?s)?(?!\w)", text.casefold()):
        return True
    parts = core.split()
    if len(parts) < 2 or len(parts[-1]) < 4:
        return False
    last = parts[-1]
    if len(last) >= 5:
        return re.search(rf"(?<!\w){re.escape(last.casefold())}(?:e?s)?(?!\w)", text.casefold()) is not None
    return re.search(rf"(?<!\w){re.escape(last[0].upper() + last[1:])}(?:e?s)?(?!\w)", text) is not None


def spoken_name(name: str, texts: list[str]) -> str:
    """Kişinin anlatımda kullanılan adı. Kaynaktaki tam ad evlilik soyadıyla bitebilir: 'Iva Ikuko Toguri D’Aquino'
    anlatımda 'Iva Toguri'dir. Soyad hiç geçmediği için film boyunca anlatılan kişi sıfır sayılmış, başlık yan kişiye
    (Charles Cousens) kurulmuştu (26.12.2026). Kısa ad ancak anlatımda aynen geçiyorsa ve tam addan daha çok cümlede
    anılıyorsa kullanılır; yoksa ad değişmez."""
    parts = name_core(name).split()
    best, most = name, sum(mentions(name, t) for t in texts)
    for p in parts[1:-1]:
        short = f"{parts[0]} {p}"
        if len(p) < 4 or not any(re.search(rf"(?<!\w){re.escape(short)}(?:e?s)?(?!\w)", t) for t in texts):
            continue
        hits = sum(mentions(short, t) for t in texts)
        if hits > most:
            best, most = short, hits
    return best


def compact_mentions(name: str, text: str) -> bool:
    """Dosya adlarında boşluksuz yazım da sayılır ('AlfredHugenberg1933', 'Datei:Hugenberg_1933.jpg')."""
    if mentions(name, text) or mentions(name, re.sub(r"[_\-.]+", " ", text or "")):
        return True
    flat = re.sub(r"[\W_\d]+", "", (text or "").casefold())
    parts = name_core(name).casefold().split()
    return bool(parts) and len(parts[-1]) >= 5 and re.sub(r"\W+", "", parts[-1]) in flat


def central_figure(names: list[str], texts: list[str], min_mentions: int = CENTRAL_MIN_MENTIONS) -> str:
    """Filmin merkezindeki ad: anlatımda en çok cümlede geçen (en az min_mentions). Eşitlikte önce anılan."""
    best, best_key = "", None
    for n in dict.fromkeys(name_core(x) for x in names if name_core(x)):
        hits = [i for i, t in enumerate(texts) if mentions(n, t)]
        if len(hits) < min_mentions:
            continue
        key = (-len(hits), hits[0])
        if best_key is None or key < best_key:
            best, best_key = n, key
    return best


_PARTICLES = frozenset({"von", "van", "de", "der", "den", "zu", "di", "da", "du", "la", "le", "del", "y"})


_THING = re.compile(r"(?:werke?|affäre|brücke|bahnhof|bunker|schacht|flughafen|gesellschaft|gesetz|prozess|skandal|"
                    r"unglück|katastrophe|attentat|putsch|aufstand|vertrag|ministerium|institut|universität)$", re.I)


def names_a_thing(name: str) -> bool:
    """Ad bir yer, kurum, yapı ya da olay mı ('Kernkraftwerk Gundremmingen', 'Glienicker Brücke', 'Barschel-Affäre')?"""
    from src.media_generator import _EQUIV, _norm      # geç içe aktarma: packaging düzenleme aşamasında da yüklenir

    return any(_norm(w) in _EQUIV or _THING.search(w) for w in re.findall(r"[^\W\d_]+", name_core(name)))


def looks_like_person(name: str) -> bool:
    """Kesit konusu kişi adı gibi mi: 2-4 büyük harfli sözcük (von/van/de serbest), kısaltma ya da yer/nesne sözcüğü
    yok. 'Metropolis', 'UFA', 'Berliner Mauer', 'Deutsche Bank' kişi değildir (20.12.2026 Metropolis denemesi:
    eski planda merkezdeki kişi film adı çıkmıştı)."""
    words = re.findall(r"[^\W\d_]+", name_core(name))
    core = [w for w in words if w.lower() not in _PARTICLES]
    if not 2 <= len(core) <= 4 or len(words) > 5:
        return False
    if not all(w[0].isupper() and not (len(w) > 1 and w.isupper()) for w in core):
        return False
    return not names_a_thing(name)


def plan_central_figure(plan) -> str:
    """Plandaki merkez ad; eski planlarda (alan yoksa) kesitlerin kişi adı gibi konu adlarından hesaplanır."""
    got = getattr(plan, "central_figure", "") or ""
    if got:
        return got
    sents = plan.sentences()
    subjects = [sh.archive_subject for s in sents for sh in s.shots
                if getattr(sh, "archive_subject", "") and looks_like_person(sh.archive_subject)]
    return central_figure(list(dict.fromkeys(subjects)), [s.text for s in sents])


# --------------------------------------------------------------------------- #
# 2) Kapaktaki yıl ve etiket
# --------------------------------------------------------------------------- #
def thumb_year_tag(tag: str, case_year: str = "", case_no: int = 0, title: str = "") -> tuple[str, str]:
    """Kapak yazısının altındaki yıl ve köşe etiketi. Başlıkta yıl varsa o (başlık ve kapak aynı yılı söyler:
    Metropolis denemesinde başlık 1927, kapak 1933 diyordu); yoksa açılış kartının yılı ("AKTE 016 · BERLIN ·
    1933"); o da yoksa etiketteki yıl. Yıl yazının altına taşınınca etiketten çıkar; etikette yalnızca 'AKTE'
    kalırsa açılış kartındaki dosya numarası yazılır ('AKTE 016')."""
    tag = " ".join((tag or "").split())
    in_title = re.search(r"(?<!\d)(1\d{3}|20\d{2})(?!\d)", title or "")
    year = in_title.group(1) if in_title else ""
    if not year and re.fullmatch(r"\d{3,4}", (case_year or "").strip()):
        year = case_year.strip()
    in_tag = re.search(r"(?<!\d)(1\d{3}|20\d{2})(?!\d)", tag)
    if not year and in_tag:
        year = in_tag.group(1)
    if not year:
        return "", tag
    tag = re.sub(rf"(?<!\d)({re.escape(year)}|1\d{{3}}|20\d{{2}})(?!\d)", " ", tag)
    tag = " ".join(tag.split()).strip(" ·-–:,/")
    if tag.upper() in ("", "AKTE", "FALL"):
        tag = f"AKTE {case_no:03d}" if case_no else ""
    return year, tag


# --------------------------------------------------------------------------- #
# 3) Açıklamada ilgili videolar
# --------------------------------------------------------------------------- #
def iso_seconds(d: str) -> int:
    m = re.fullmatch(r"P(?:\d+D)?T?(?:(\d+)H)?(?:(\d+)M)?(?:(\d+)S)?", d or "")
    return (int(m.group(1) or 0) * 3600 + int(m.group(2) or 0) * 60 + int(m.group(3) or 0)) if m else 0


def _service():
    from src.youtube_uploader import YouTubeUploader
    up = YouTubeUploader()
    return up._service() if up.is_configured() else None


def channel_videos(yt=None) -> list[dict] | None:
    """Kanalın herkese açık belgeselleri (Short'lar hariç), YouTube'dan: [{id, title, published, views}].
    Yalnızca okur (birkaç kota birimi). Bağlantı ya da yetki yoksa None."""
    try:
        yt = yt or _service()
        if yt is None:
            return None
        ch = yt.channels().list(part="contentDetails", mine=True).execute()["items"][0]
        uploads = ch["contentDetails"]["relatedPlaylists"]["uploads"]
        ids, token = [], None
        while len(ids) < 150:
            r = yt.playlistItems().list(part="contentDetails", playlistId=uploads, maxResults=50,
                                        pageToken=token).execute()
            ids += [i["contentDetails"]["videoId"] for i in r.get("items", [])]
            token = r.get("nextPageToken")
            if not token:
                break
        out = []
        for i in range(0, len(ids), 50):
            res = yt.videos().list(part="snippet,status,contentDetails,statistics",
                                   id=",".join(ids[i:i + 50])).execute()
            for v in res.get("items", []):
                st, sn = v.get("status", {}), v.get("snippet", {})
                title = sn.get("title", "")
                if st.get("privacyStatus") != "public" or st.get("uploadStatus") not in (None, "processed"):
                    continue
                if iso_seconds(v.get("contentDetails", {}).get("duration", "")) < SHORT_MAX_S \
                        or "#shorts" in title.lower():
                    continue
                out.append({"id": v["id"], "title": title, "published": sn.get("publishedAt", ""),
                            "views": int(v.get("statistics", {}).get("viewCount", 0) or 0)})
        return out
    except Exception as e:  # noqa: BLE001 - ilgili videolar üretimi durdurmaz
        log.warning("Kanal videoları okunamadı (ilgili videolar kayıtlardan seçilecek): %s",
                    " ".join(str(e).split())[:200])
        return None


def recorded_videos() -> list[dict]:
    """YouTube'a ulaşılamazsa: hafızadaki public belgeseller; başlık ve izlenme analitik dosyasından,
    silinenler (analitikte 'gone') hariç."""
    try:
        data = json.loads(config.ANALYTICS_FILE.read_text(encoding="utf-8"))
    except (OSError, ValueError, AttributeError):
        data = {}
    known, gone = data.get("videos", {}) or {}, data.get("gone", {}) or {}
    out = []
    for it in history.load():
        vid = it.get("video_id")
        if not vid or it.get("status") != "uploaded" or not history.is_public(it) or vid in gone:
            continue
        a = known.get(vid, {})
        title = it.get("title") or (a.get("title") if a.get("kind", "doc") == "doc" else "")
        if title:
            out.append({"id": vid, "title": title, "published": it.get("date", ""),
                        "views": int(a.get("views_now", 0) or 0)})
    return out


_ACRONYM_STOP = frozenset({"AKTE", "DER", "DIE", "DAS", "UND", "WIE", "WER", "WAS", "II", "III", "IV", "VI"})
# Kanalın hemen her konusunda geçen yer ve genel sözcükler: tek başına ilgi kurmaz (Metropolis denemesinde
# 'Berlin' bir film belgeselini CIA tüneline bağladı)
_GENERIC_WORDS = frozenset("""berlin berliner deutschland deutsche deutschen deutscher deutsches germany german
europa europas europe european geschichte history archiv archive dokumentation documentary""".split())


def _words(text: str) -> set[str]:
    """Konu sözcükleri (en az 5 harf, tam sözcük) ve kısaltmalar ('UFA', 'CIA', 'BND', 'DDR'): kısa adlar da eşleşsin.
    Kök kesilmez: 'Harbou' ile 'Harbor' aynı köke düşüyordu (Metropolis denemesi)."""
    words = {w for w in re.findall(r"[^\W\d_]+", (text or "").lower())
             if len(w) >= 5 and w not in stilbuch._SUBJECT_STOP and w not in _GENERIC_WORDS}
    words |= {a.lower() for a in re.findall(r"(?<![\w-])[A-ZÄÖÜ]{2,5}(?![a-zäöüß])", text or "")
              if a not in _ACRONYM_STOP}
    return words


def _shared(mine: set[str], theirs: set[str]) -> set[str]:
    """Ortak konu sözcükleri: aynı sözcük ya da en az 6 harflik ön ek ('Hugenberg' ~ 'Hugenbergs',
    'Babelsberg' ~ 'Babelsberger'); kısaltmalar yalnızca birebir."""
    out = set()
    for a in mine:
        for b in theirs:
            if a == b or (min(len(a), len(b)) >= 6 and (a.startswith(b) or b.startswith(a))):
                out.add(min(a, b, key=len))
    return out


def _years(text: str) -> set[int]:
    return {int(y) for y in re.findall(r"(?<!\d)(1\d{3}|20\d{2}|[1-9]\d{2})(?!\d)", text or "")}


def pick_related(plan, videos: list[dict], records: list[dict] | None = None, n: int = RELATED_MAX) -> list[dict]:
    """Bu belgesele en yakın n belgesel. Puan: ortak konu sözcükleri (ad, yer, olay), aynı seri, yakın dönem,
    biraz da izlenme (izleyiciyi tutmuş video). İlgili yoksa en çok izlenen belgesel tek bağlantı olarak verilir."""
    records = records if records is not None else history.load()
    by_id = {r.get("video_id"): r for r in records if r.get("video_id")}
    sources = " ".join(s.title for s in getattr(plan, "sources", []) if getattr(s, "kind", "wikipedia") == "wikipedia")
    # videonun gösterdiği adlar (kesitlerin konuları: kişi, yer, kurum) da konuyu anlatır
    shown = " ".join(dict.fromkeys(sh.archive_subject for s in plan.sentences() for sh in s.shots
                                   if getattr(sh, "archive_subject", "")))
    mine = _words(" ".join([plan.seo.title, plan.working_title, plan_central_figure(plan),
                            getattr(plan, "case_place", "") or "", sources, shown]))
    year = int(plan.case_year) if re.fullmatch(r"\d{3,4}", getattr(plan, "case_year", "") or "") else None
    scored = []
    for v in videos:
        rec = by_id.get(v["id"], {})
        if rec.get("topic_id") == plan.topic_id:
            continue
        text = " ".join([v.get("title", ""), rec.get("headline", ""), rec.get("wiki_main", "")])
        shared = _shared(mine, _words(text))
        score = 2.0 * min(len(shared), 3)
        if rec.get("collection_id") and rec.get("collection_id") == plan.collection_id:
            score += 2.0
        if year and any(abs(year - y) <= 15 for y in _years(text)):
            score += 1.0
        score += min(1.0, math.log10(1 + v.get("views", 0)) / 3)
        scored.append((score, v.get("published", ""), v, sorted(shared)))
    scored.sort(key=lambda x: (x[0], x[1]), reverse=True)        # puan, eşitlikte yeni olan
    picked = [x for x in scored if x[0] >= RELATED_MIN_SCORE][:n]
    if not picked and scored:
        picked = [max(scored, key=lambda x: x[2].get("views", 0))]
    for s, _, v, shared in picked:
        log.info("İlgili belgesel: %s (puan %.1f%s)", v.get("title", "")[:70], s,
                 f"; ortak: {', '.join(shared)}" if shared else "")
    return [v for _, _, v, _ in picked]


def series_playlist(collection_id: str, yt=None) -> tuple[str, str] | None:
    """Serinin oynatma listesi (başlık, bağlantı); yalnızca okur, liste yoksa oluşturmaz."""
    col = next((c for c in config.COLLECTIONS if c["id"] == collection_id), None)
    if not col or not col.get("playlist"):
        return None
    try:
        yt = yt or _service()
        if yt is None:
            return None
        token = None
        while True:
            res = yt.playlists().list(part="snippet,status", mine=True, maxResults=50, pageToken=token).execute()
            for p in res.get("items", []):
                if p["snippet"]["title"].strip() == col["playlist"].strip() \
                        and p.get("status", {}).get("privacyStatus", "public") == "public":
                    return col["playlist"], f"https://www.youtube.com/playlist?list={p['id']}"
            token = res.get("nextPageToken")
            if not token:
                return None
    except Exception as e:  # noqa: BLE001
        log.warning("Serinin oynatma listesi okunamadı: %s", " ".join(str(e).split())[:200])
        return None


def related_block(plan, yt=None) -> str:
    """Açıklamaya giren bölüm: ilgili belgeseller ve serinin oynatma listesi. Hiçbiri yoksa boş."""
    if not config.RELATED_VIDEOS:
        return ""
    yt = yt if yt is not None else _service_or_none()
    videos = channel_videos(yt) if yt is not None else None
    if videos is None:
        videos = recorded_videos()
    picked = pick_related(plan, videos)
    series = series_playlist(plan.collection_id, yt) if yt is not None else None
    if not picked and not series:
        return ""
    head, series_label = _LABELS.get(plan.language, _LABELS["en"])
    lines = []
    if picked:
        lines.append(f"{head}:")
        lines += [f"▸ {v['title']}: https://youtu.be/{v['id']}" for v in picked]
    if series:
        lines.append(f"{series_label} „{series[0]}“: {series[1]}")
    return "\n".join(lines)


def _service_or_none():
    try:
        return _service()
    except Exception as e:  # noqa: BLE001
        log.warning("YouTube bağlantısı kurulamadı (ilgili videolar kayıtlardan): %s", " ".join(str(e).split())[:200])
        return None
