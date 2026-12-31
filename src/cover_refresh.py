"""Eski uzun belgesellerin kapaklarını yenileme (21.12.2026; kanal sahibi: "Evet eski videolar için yapalım ama
shots videolarını kastetmedim" ve "Yapabiliyorsa 2 yapamıyorsa 3").

YALNIZCA herkese açık UZUN belgeseller; Short'lara dokunulmaz. Kanal sahibinin kendi yaptığı kapaklar (KEEP) ve daha
önce yenilenenler atlanır. Video içeriği değişmez; yalnızca kapak.

  onizleme  Hiçbir şey yüklenmez. Her video için: şu anki kapak (i.ytimg) okunur, kapak yazısı / etiket / yıl /
            merkezdeki kişi görsel modelle çıkarılır; Vikipedi'den gerçek görsel (yalnızca kamu malı ya da CC0) bulunur;
            src/ai_cover ile yöntem 2, olmazsa 3; aynı kapak düzeniyle (src/thumbnail) yeni kapak basılır.
            Çıktı: output/cover_refresh/ (eski | yeni panelleri, plan.json). En düşük tıklama oranından başlar;
            Cloudflare'in ücretsiz günlük kotası (~7 FLUX.2 görseli) biterse durur, kalanlar sonraki gün. Üretim
            günlerinde (Salı/Çarşamba, Cumartesi/Pazar, Berlin) çalışmaz (--force hariç): kotalar belgesele kalır.
  yukle     Önizlemedeki DOSYALARIN AYNISI yüklenir (kanal sahibi panelleri gördükten sonra; --videos ile seçilenler).
            Önce şu anki kapak data/kapak_yedek/<id>.jpg'ye yedeklenir (ilk yedek korunur), kayıt
            data/cover_refresh.json'a yazılır.
  geri_al   Yedekteki eski kapak geri yüklenir.
"""
from __future__ import annotations

import argparse
import io
import json
import logging
import re
import sys
import textwrap
from datetime import datetime, timezone
from pathlib import Path

import requests
from PIL import Image, ImageDraw, ImageFont
from pydantic import BaseModel

from src import ai_cover, config, history, packaging

log = logging.getLogger("makrokontext.coverrefresh")

OUT_DIR = config.OUTPUT_DIR / "cover_refresh"
BACKUP_DIR = config.DATA_DIR / "kapak_yedek"          # yenilenen kapakların özgün hali (geri almak için)
RECORD = config.DATA_DIR / "cover_refresh.json"
ANALYTICS = config.DATA_DIR / "analytics.json"
KEEP = {"6BmgdCDcCOM": "Paganini: kapağı kanal sahibi YouTube'da yaptı",
        "sDbIgdeEjpM": "Gundremmingen: kapağı kanal sahibi YouTube'da yaptı",
        "PTdRGRxyYyw": "Iva Toguri: kapağı kanal sahibi seçti (27.12.2026)",
        "Cl0zuiE9ALw": "Pearl Harbor: kanal sahibi şu anki kapağı beğendi, kalsın dedi (27.12.2026)",
        "UEX6ecWnXU8": "Rubikon: yeni kapağı kanal sahibi yükledi (31.12.2026)"}
REF_MIN_SIDE = 400                  # referans için yeterli (FLUX.2 referansı en çok 512 px)
DEFAULT_TAG = "HISTORISCHE AKTE"
ROWS_PER_SHEET = 5
CELL_W, CELL_H = 640, 360


# --------------------------------------------------------------------------- #
# Videolar
# --------------------------------------------------------------------------- #
def ctr_by_video() -> dict[str, float]:
    try:
        reach = json.loads(ANALYTICS.read_text(encoding="utf-8")).get("reach", {})
    except (OSError, ValueError):
        return {}
    out = {}
    for vid, days in reach.items():
        imp = sum(v[0] for v in days.values() if isinstance(v, list) and len(v) == 2)
        clk = sum(v[1] for v in days.values() if isinstance(v, list) and len(v) == 2)
        if imp >= 20:
            out[vid] = clk / imp
    return out


def history_by_video() -> dict[str, dict]:
    try:
        recs = json.loads(config.HISTORY_FILE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return {r["video_id"]: r for r in recs if isinstance(r, dict) and r.get("video_id")}


def load_record() -> dict:
    try:
        return json.loads(RECORD.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def save_record(rec: dict) -> None:
    RECORD.parent.mkdir(parents=True, exist_ok=True)
    RECORD.write_text(json.dumps(rec, ensure_ascii=False, indent=1), encoding="utf-8")


def pick_videos(channel: list[dict] | None, wanted: list[str], limit: int) -> list[dict]:
    """Herkese açık uzun belgeseller (channel_videos Short'ları zaten dışarıda bırakır), en düşük tıklama oranı
    önce. Kanal okunamazsa hafızadaki herkese açık yüklemeler."""
    hist = history_by_video()
    if channel is None:
        channel = [{"id": vid, "title": r.get("title") or r.get("headline", ""), "published": r.get("date", "")}
                   for vid, r in hist.items() if r.get("status") == "uploaded" and history.is_public(r)]
    done = {vid for vid, r in load_record().items() if r.get("status") == "yuklendi"}
    ctr = ctr_by_video()
    out = []
    for v in channel:
        vid = v["id"]
        if wanted and vid not in wanted:
            continue
        if not wanted and (vid in KEEP or vid in done):
            continue
        r = hist.get(vid, {})
        out.append({**v, "wiki_main": r.get("wiki_main", ""), "case_no": r.get("case_no", 0) or 0,
                    "ctr": ctr.get(vid)})
    out.sort(key=lambda v: (v["ctr"] is None, v["ctr"] if v["ctr"] is not None else 0))
    return out[:limit]


def current_cover(vid: str) -> Image.Image | None:
    for size in ("maxresdefault", "sddefault", "hqdefault"):
        try:
            r = requests.get(f"https://i.ytimg.com/vi/{vid}/{size}.jpg", timeout=30)
        except requests.RequestException:
            continue
        if r.status_code == 200 and len(r.content) > 5000:
            try:
                img = Image.open(io.BytesIO(r.content))
                img.load()
                return img.convert("RGB")
            except OSError:
                continue
    return None


# --------------------------------------------------------------------------- #
# Şu anki kapağı okuma (görsel model)
# --------------------------------------------------------------------------- #
class OldCover(BaseModel):
    headline: str          # kapaktaki büyük yazı (en çok 3 sözcük, 20 karakter)
    tag: str = ""          # köşe etiketi
    year: str = ""         # yazının altındaki ya da etiketteki yıl
    person: str = ""       # kapakta olması gereken tarihsel kişi (de.wikipedia madde adı) ya da boş
    prompt_en: str         # yöntem 3 için tek güçlü görsel (nesne/yer/silüet; gerçek kişinin yüzü yok; yazı yok)
    device: str = ""       # kapaktaki özel tarihî cihaz (yalnızca gerçek fotoğrafından çizilir) ve yedeği: yer
    place_en: str = ""


def read_prompt(title: str, wiki_main: str) -> str:
    return f"""The image is the CURRENT YouTube thumbnail of a German history documentary ('Vor der Realität').
VIDEO TITLE: {title}
MAIN WIKIPEDIA ARTICLE OF THE VIDEO: {wiki_main or '-'}
Return:
- headline: the big words printed on the thumbnail, in German, uppercase. If they are longer than 3 words or 20
  characters, a shorter version with the same meaning (max 3 words, max 20 characters, may end with '?' or '!').
  If the thumbnail has no words, write a short question in the same style that fits the title (no year).
- tag: the small corner label (e.g. 'AKTE 1941'), or empty.
- year: a year printed on the thumbnail (also inside the tag), or empty.
- person: the ONE historical person the video is about, if the title is about a person, as the exact title of the
  German Wikipedia article (e.g. 'Friedrich Flick'); prefer the historical founder or main actor over living
  relatives; empty if the video is about an event, place or object.
- prompt_en: English image prompt for a new thumbnail background, 1-3 sentences, first sentence = the subject and its
  surroundings: {ai_cover.COVER_IMAGE_RULES}
  There is no narration here: instead of it, what is historically documented about this event counts.
  No symbols of extremist groups.
{ai_cover.device_rules("device", "place_en")}"""


def read_cover(img: Image.Image, title: str, wiki_main: str, llm=None) -> OldCover | None:
    from src.llm import LLM, call_with_deadline
    asked_place = False

    def validate(o: OldCover) -> None:
        nonlocal asked_place
        o.headline = " ".join(o.headline.upper().split())
        if not o.headline or len(o.headline) > 20 or len(o.headline.split()) > 3:
            raise ValueError("headline must be 1-3 words and at most 20 characters")
        if o.year and not re.fullmatch(r"\d{3,4}", o.year.strip()):
            raise ValueError("year must be a 3-4 digit year or empty")
        if not o.prompt_en.strip():
            raise ValueError("prompt_en is required")
        if not asked_place and o.device.strip() and not o.place_en.strip():
            asked_place = True                    # bir kez sorulur: yer yoksa fotoğrafsız cihazda kapak çizilemez
            raise ValueError("place_en is missing: with a device, describe the place of the story too")

    buf = io.BytesIO()
    small = img.copy()
    small.thumbnail((960, 540))
    small.save(buf, "JPEG", quality=88)
    try:
        llm = llm or LLM(timeout_s=config.COVER_ASK_S)
        return call_with_deadline(
            lambda: llm.generate_json(read_prompt(title, wiki_main), OldCover, temperature=0.2, validate=validate,
                                      images=[buf.getvalue()], label="cover-read"),
            config.COVER_CHECK_S, name="cover-read")
    except Exception as e:  # noqa: BLE001
        log.warning("Şu anki kapak okunamadı: %s", " ".join(str(e).split())[:200])
        return None


# --------------------------------------------------------------------------- #
# Gerçek görsel (Vikipedi maddesi -> Commons)
# --------------------------------------------------------------------------- #
WIKI = requests.Session()
WIKI.headers["User-Agent"] = ai_cover.WIKI_UA


def license_ok(meta: dict) -> tuple[bool, str]:
    """Yalnızca kamu malı ya da CC0: yenilenen kapak için videonun açıklamasına atıf eklenmez (CC BY atıf ister)."""
    short = str(meta.get("LicenseShortName", {}).get("value", "")).lower()
    lic = str(meta.get("License", {}).get("value", "")).lower()
    ok = ("public domain" in short or "cc0" in short or "cc0" in lic or lic.startswith("pd")
          or any(a == short or a == lic for a in config.WIKIMEDIA_ALLOWED_LICENSES))
    return ok, short or lic


def article_images(title: str, lang: str = "de") -> tuple[str, list[str]]:
    r = WIKI.get(f"https://{lang}.wikipedia.org/w/api.php", timeout=30, params={
        "action": "query", "format": "json", "titles": title, "redirects": 1,
        "prop": "pageimages|images", "piprop": "name", "imlimit": 100})
    r.raise_for_status()
    page = next(iter(r.json().get("query", {}).get("pages", {}).values()), {})
    return page.get("pageimage", ""), [i["title"].split(":", 1)[1] for i in page.get("images", [])]


# Kişi portresi sayılmayanlar: anıt, heykel, mezar, plaket, pul, imza, bina, para (Zuse denemesinde anıt seçilmişti)
_NOT_PORTRAIT = re.compile(r"denkmal|statue|skulptur|sculpture|b[üu]ste|bust\b|grab|grave|tomb|memorial|gedenk|"
                           r"plakette|plaque|tafel|briefmarke|stamp|signatur|signature|unterschrift|haus\b|house|"
                           r"museum|m[üu]nze|coin|medal|logo|wappen|karte|map", re.I)


def commons_info(name: str) -> dict | None:
    r = WIKI.get("https://commons.wikimedia.org/w/api.php", timeout=30, params={
        "action": "query", "format": "json", "titles": f"File:{name}", "prop": "imageinfo",
        "iiprop": "url|size|mime|extmetadata", "iiurlwidth": 1600})
    r.raise_for_status()
    page = next(iter(r.json().get("query", {}).get("pages", {}).values()), {})
    return (page.get("imageinfo") or [None])[0]


def find_image(article: str, keys: list[str], person: str = "",
               device: str = "") -> tuple[Image.Image | None, dict]:
    """Kamu malı / CC0 ve en az REF_MIN_SIDE. Aday sırası: de ve en ana görseli, sonra de maddesinde adında anahtar
    sözcük geçenler. person verilirse (kişi modu) yalnızca dikey ya da kareye yakın, anıt/plaket/pul olmayan görsel;
    ana görsel dışındakilerin adı da o kişiyi taşımalı (Zuse: anıt, Flick: mahkeme salonu seçilmişti). device verilirse
    yalnızca adında o cihaz geçen fotoğraf."""
    from src import thumb_pick
    names: list[str] = []
    leads: set[str] = set()
    imgs: list[str] = []
    for lang in ("de", "en"):
        try:
            lead, found = article_images(article, lang)
        except (requests.RequestException, ValueError) as e:
            log.info("%swiki okunamadı (%s): %s", lang, article, type(e).__name__)
            continue
        if lead:
            names.append(lead)
            leads.add(lead.replace("_", " "))
        if lang == "de":
            imgs = found
    names += [n for n in imgs if device or any(k.lower() in n.lower() for k in keys if k)]
    tried = []
    for name in dict.fromkeys(n.replace("_", " ") for n in names):
        if len(tried) >= 10:
            break
        if not name.lower().endswith((".jpg", ".jpeg", ".png", ".tif", ".tiff")):
            continue
        if device and not ai_cover.names_device(device, name):
            continue
        if person and (_NOT_PORTRAIT.search(name)
                       or (name not in leads and not thumb_pick.is_person_image(person, name))):
            continue
        tried.append(name)
        try:
            ii = commons_info(name)
        except (requests.RequestException, ValueError):
            continue
        if not ii:
            continue
        ok, lic = license_ok(ii.get("extmetadata", {}))
        w, h = ii.get("width", 0), ii.get("height", 0)
        if not ok or max(w, h) < REF_MIN_SIDE or (person and h < 0.9 * w):
            continue
        try:
            r = WIKI.get(ii.get("thumburl") or ii["url"], timeout=60)
            r.raise_for_status()
            img = Image.open(io.BytesIO(r.content))
            img.load()
        except (requests.RequestException, OSError, KeyError):
            continue
        return img.convert("RGB"), {"file": name, "license": lic, "url": ii.get("descriptionurl", "")}
    return None, {"error": "uygun görsel yok (kamu malı/CC0" + (", portre" if person else "") + ")", "tried": tried}


def subject_for(v: dict, read: OldCover) -> tuple[ai_cover.Subject, dict]:
    """Kişi yaşamıyorsa onun portresi (yöntem 2, yüz referanstan); değilse kişi olmayan ana maddenin görseli (sahne);
    o da yoksa yalnızca yöntem 3."""
    year, _ = packaging.thumb_year_tag(read.tag, read.year, 0, v["title"])
    s = ai_cover.Subject(title=v["title"], plan_prompt=read.prompt_en, year=year)
    info: dict = {}
    person = read.person.strip()
    if person:
        cats = ai_cover.wiki_categories(person)
        state = ai_cover.person_status(person, "", cats) if cats is not None else "unknown"
        if state == "dead" or (state == "unknown" and year.isdigit() and int(year) <= ai_cover.OLD_YEAR):
            img, info = find_image(person, [person.split()[-1]], person=person)
            if img is not None:
                s.ref, s.ref_is_person, s.person, s.person_state = img, True, person, "dead"
                s.striking = True                 # kişi videosunda merkezdeki kişinin portresi (önizleme zaten onaylanır)
                return s, {**info, "mode": "kişi", "person": person}
        info = {"person": person, "person_state": state}
    main = v.get("wiki_main", "")
    if device := read.device.strip():
        for article in dict.fromkeys(a for a in (main, device) if a):
            img, got = find_image(article, [], device=device)
            if img is not None:
                info = {**info, "device": device, "device_photo": got["file"]}
                break
        ai_cover.set_device(s, "h", device, read.place_en, img)
    if main and main != person:
        state = ai_cover.person_status(main, "")
        if state == "none":                       # kişi maddesi değil: sahne/nesne referansı
            img, got = find_image(main, [w for w in re.split(r"\W+", main) if len(w) > 3][:3])
            if img is not None:
                s.ref = img
                return s, {**info, **got, "mode": "sahne", "article": main}
            info = {**info, **got}
        else:
            info = {**info, "wiki_main_state": state}
    return s, info


# --------------------------------------------------------------------------- #
# Panel
# --------------------------------------------------------------------------- #
def _font(size: int) -> ImageFont.FreeTypeFont:
    for p in ("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf", *map(str, config.THUMB_FONT_CANDIDATES)):
        if Path(p).is_file():
            return ImageFont.truetype(p, size)
    return ImageFont.load_default()


def _blank(text: str) -> Image.Image:
    img = Image.new("RGB", (CELL_W, CELL_H), (38, 38, 42))
    d = ImageDraw.Draw(img)
    for i, line in enumerate(textwrap.wrap(text, 40)[:7]):
        d.text((24, 24 + i * 40), line, font=_font(26), fill=(210, 210, 210))
    return img


def sheets(entries: list[dict], out_dir: Path) -> list[Path]:
    paths = []
    gap, head, band = 12, 50, 44
    for k in range(0, len(entries), ROWS_PER_SHEET):
        chunk = entries[k:k + ROWS_PER_SHEET]
        w = 2 * CELL_W + 3 * gap
        h = head + len(chunk) * (band + CELL_H + gap) + gap
        canvas = Image.new("RGB", (w, h), (16, 16, 18))
        d = ImageDraw.Draw(canvas)
        d.text((gap + 8, 12), "Şu anki kapak", font=_font(26), fill=(255, 214, 0))
        d.text((2 * gap + CELL_W + 8, 12), "Yeni kapak (önizleme)", font=_font(26), fill=(255, 214, 0))
        y = head
        for e in chunk:
            ctr = f" · tıklama %{e['ctr'] * 100:.1f}" if e.get("ctr") is not None else ""
            label = f"{e['video_id']} · {e['title'][:60]}{ctr}"
            d.text((gap + 8, y + 10), label, font=_font(22), fill=(255, 255, 255))
            y += band
            old = out_dir / f"{e['video_id']}_old.jpg"
            new = out_dir / e["file"] if e.get("file") else None
            canvas.paste(Image.open(old).resize((CELL_W, CELL_H)) if old.exists() else _blank("alınamadı"), (gap, y))
            cell = (Image.open(new).resize((CELL_W, CELL_H)) if new and new.exists()
                    else _blank("Değişiklik yok: " + "; ".join(e.get("notes", []))[:260]))
            canvas.paste(cell, (2 * gap + CELL_W, y))
            if e.get("method"):                       # sağ üst köşe: kapak yazısını ve yılı örtmez
                x1 = 2 * gap + 2 * CELL_W
                d.rectangle([x1 - 150, y, x1, y + 38], fill=(0, 0, 0))
                d.text((x1 - 140, y + 6), f"yöntem {e['method']}", font=_font(24), fill=(255, 214, 0))
            y += CELL_H + gap
        p = out_dir / f"onizleme_{k // ROWS_PER_SHEET + 1}.jpg"
        canvas.save(p, "JPEG", quality=86, optimize=True)
        paths.append(p)
    return paths


# --------------------------------------------------------------------------- #
# İşlemler
# --------------------------------------------------------------------------- #
def preview(wanted: list[str], limit: int, yt=None, llm=None) -> list[dict]:
    from src.thumbnail import build_thumbnail
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    channel = packaging.channel_videos(yt) if yt is not False else None
    videos = pick_videos(channel, wanted, limit)
    log.info("Kapak önizlemesi: %d uzun belgesel (Short'lar ve kanal sahibinin kapakları hariç).", len(videos))
    entries = []
    for v in videos:
        if ai_cover._quota_out:
            log.warning("Cloudflare günlük ücretsiz kotası doldu; kalan videolar sonraki önizlemede (görsel model "
                        "kotası boşa harcanmasın diye durdu).")
            break
        vid = v["id"]
        e = {"video_id": vid, "title": v["title"], "ctr": v.get("ctr"), "notes": []}
        entries.append(e)
        log.info("== %s %s", vid, v["title"])
        old = current_cover(vid)
        if old is None:
            e["notes"].append("şu anki kapak alınamadı")
            continue
        old.save(OUT_DIR / f"{vid}_old.jpg", "JPEG", quality=88)
        read = read_cover(old, v["title"], v.get("wiki_main", ""), llm=llm)
        if read is None:
            e["notes"].append("şu anki kapak okunamadı (görsel model)")
            continue
        s, info = subject_for(v, read)
        s.record = f"{info.get('file', '')} (portrait of {s.person})" if s.ref_is_person else ""
        ai_cover.settle_person(s, llm)
        e["source"] = info
        res = ai_cover.make(s, ("h",), out_dir=OUT_DIR / vid, llm=llm)
        e["notes"] += res.notes
        if res.h is None:
            continue
        year, tag = packaging.thumb_year_tag(read.tag, read.year, v.get("case_no", 0), v["title"])
        tag = tag or DEFAULT_TAG
        out = OUT_DIR / f"{vid}_new.jpg"
        build_thumbnail(res.h, read.headline, 0, tag, out, seed=7, year=year or None, ai=True)
        e.update({"file": out.name, "method": res.method["h"], "headline": read.headline, "tag": tag,
                  "year": year, "person": s.person})
        log.info("Yeni kapak: yöntem %s, '%s' %s", res.method["h"], read.headline, year)
    (OUT_DIR / "plan.json").write_text(json.dumps(entries, ensure_ascii=False, indent=1), encoding="utf-8")
    for p in sheets(entries, OUT_DIR):
        log.info("Panel: %s", p.name)
    ok = sum(1 for e in entries if e.get("file"))
    log.info("Önizleme bitti: %d/%d videoda yeni kapak; hiçbir şey yüklenmedi.", ok, len(entries))
    return entries


def production_day(now: datetime | None = None) -> bool:
    """Çarşamba ve Pazar üretim, bir gün öncesi (Salı, Cumartesi) senaryo günüdür (Berlin): kotalar bota kalır."""
    from zoneinfo import ZoneInfo
    now = now or datetime.now(timezone.utc)
    return now.astimezone(ZoneInfo("Europe/Berlin")).weekday() in (1, 2, 5, 6)


def _valid_jpeg(p: Path) -> bool:
    try:
        with Image.open(p) as im:
            im.verify()
        return p.stat().st_size <= config.THUMB_MAX_BYTES and p.suffix == ".jpg"
    except (OSError, ValueError):
        return False


def upload(src_dir: Path, wanted: list[str], preview_run: str = "", up=None) -> dict:
    """Önizlemedeki dosyaların aynısı. wanted boşsa planda yeni kapağı olan hepsi."""
    entries = json.loads((src_dir / "plan.json").read_text(encoding="utf-8"))
    from src.youtube_uploader import YouTubeUploader
    up = up or YouTubeUploader()
    rec = load_record()
    BACKUP_DIR.mkdir(parents=True, exist_ok=True)
    done = {}
    for e in entries:
        vid = e["video_id"]
        if wanted and vid not in wanted:
            continue
        if not e.get("file") or (not wanted and vid in KEEP):
            continue
        new = src_dir / e["file"]
        if not _valid_jpeg(new):
            log.warning("%s: önizleme dosyası geçersiz, atlandı.", vid)
            continue
        backup = BACKUP_DIR / f"{vid}.jpg"
        if not backup.exists():                            # ilk (özgün) yedek korunur
            old = current_cover(vid)
            if old is None:
                log.warning("%s: şu anki kapak yedeklenemedi, yüklenmedi.", vid)
                continue
            old.save(backup, "JPEG", quality=92)
        if up.set_thumbnail(vid, new):
            rec[vid] = {"status": "yuklendi", "date": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%MZ"),
                        "method": e.get("method"), "headline": e.get("headline"), "preview_run": preview_run,
                        "title": e.get("title", ""), "source": e.get("source", {})}
            done[vid] = True
            log.info("%s: yeni kapak yüklendi (yöntem %s).", vid, e.get("method"))
        else:
            done[vid] = False
    save_record(rec)
    log.info("Yükleme bitti: %d başarılı, %d başarısız.", sum(done.values()), sum(1 for x in done.values() if not x))
    return done


def revert(wanted: list[str], up=None) -> dict:
    from src.youtube_uploader import YouTubeUploader
    up = up or YouTubeUploader()
    rec = load_record()
    done = {}
    for vid in wanted:
        backup = BACKUP_DIR / f"{vid}.jpg"
        if not backup.exists():
            log.warning("%s: yedek yok.", vid)
            continue
        done[vid] = up.set_thumbnail(vid, backup)
        if done[vid]:
            rec.setdefault(vid, {})["status"] = "geri_alindi"
            rec[vid]["reverted"] = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%MZ")
    save_record(rec)
    return done


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Eski uzun belgesellerin kapaklarını yenileme")
    ap.add_argument("islem", choices=["onizleme", "yukle", "geri_al"])
    ap.add_argument("--videos", default="", help="virgülle video kimlikleri (boş: hepsi)")
    ap.add_argument("--dir", default=str(OUT_DIR), help="yukle: önizleme çıktısının klasörü")
    ap.add_argument("--preview-run", default="")
    ap.add_argument("--max", type=int, default=20)
    ap.add_argument("--force", action="store_true", help="senaryo ve üretim günlerinde de önizle")
    a = ap.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    wanted = [x.strip() for x in re.split(r"[,\s]+", a.videos) if x.strip()]
    if a.islem == "onizleme" and production_day() and not a.force:
        log.error("Bugün senaryo ya da üretim günü (Salı/Çarşamba, Cumartesi/Pazar): önizleme Cloudflare ve Gemini "
                  "kotasını belgeselden alır. Pazartesi, Perşembe ya da Cuma çalıştır (ya da --force).")
        return 3
    if a.islem == "onizleme":
        entries = preview(wanted, a.max)
        return 0 if entries else 1
    if a.islem == "yukle":
        done = upload(Path(a.dir), wanted, a.preview_run)
        return 0 if done and all(done.values()) else 1
    if not wanted:
        log.error("geri_al için --videos gerekli.")
        return 2
    done = revert(wanted)
    return 0 if done and all(done.values()) else 1


if __name__ == "__main__":
    sys.exit(main())
