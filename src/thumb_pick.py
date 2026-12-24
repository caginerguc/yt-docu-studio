"""Kapak görseli seçimi: aday havuzu -> telefon boyutunda kod puanı -> görsel model kararı.

Eskiden kapak arka planı videodaki en büyük (piksel alanı) arşiv fotoğrafıydı: harita, belge taraması ya da
insanların minicik göründüğü geniş bir sokak fotoğrafı da seçilebiliyordu. Artık:
  1. Aday havuzu: videonun arşiv fotoğraflarından yatay ve yeterince büyük olanlar (yeni indirme yok).
  2. Kod puanı, öneri listesindeki boyutta (168x94): karşıtlık, netlik, parlaklık; belge/harita gibi kâğıt ağırlıklı
     görsellere ceza; açılış cümlelerine ve başlığın konusuna ait görsellere küçük bir artı.
  3. En iyi THUMB_JUDGE_CANDIDATES aday, gerçek kapak düzeniyle (yazı dahil) telefon boyutunda Gemini Flash'a
     başlıkla birlikte gösterilir: "Hangisi başlığın vaadini bir bakışta anlatıyor?" Seçim ve gerekçe loga yazılır.
  4. Model cevap vermezse kod puanı karar verir. Adaylar ve seçim output/thumbnails/candidates.jpg panelinde durur
     (kayıt paketinde görülebilir).
  5. Güvenlik (14.12.2026): model aynı bakışta yasak sembolleri (gamalı haç, SS rünleri, Nazi bayrağı ve nişanları;
     § 86a StGB) ve ceset, kan, yara, infaz ya da şiddet anını gösteren adayları işaretler; bunlar kapak olmaz.
     Arşiv belgeselinde, anlatım eşliğinde videonun içinde kalabilirler; kapakta dikkat çekmek için kullanılmaz.
     Hepsi uygunsuzsa sıradaki adaylar denenir (SAFETY_ROUNDS); yine yoksa çağıran yedeğe geçer.
  6. Merkezdeki kişi (20.12.2026, src/packaging.py): görselin kendi adı o kişiyi taşıyorsa artı alır; dikey
     portresi de aday olur (kapakta portre düzeni: yüz sağda, yazı solda). Model o yüzü tercih eder. Adı taşıyan
     yer ya da kurum ('Konrad-Adenauer-Brücke') kişi sayılmaz.
  7. Çarpıcı mı (24.12.2026): model aynı cevapta seçilen görselin konuyu bilmeyen birini de durdurup durdurmayacağını
     söyler (ek istek yok). Yapay zekâ kapağı gerçek görsele yalnızca o zaman dayanır (src/ai_cover.py).
"""
from __future__ import annotations

import io
import logging
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw
from pydantic import BaseModel

from src import config, packaging, stilbuch

log = logging.getLogger("makrokontext.thumbpick")

SCORE_W, SCORE_H = 168, 94          # öneri listesindeki kapak boyutu (kod puanı burada ölçülür)
VIEW_W, VIEW_H = 336, 189           # modele gösterilen boyut (telefon ana sayfası; ayrıntı seçilebilsin)
MIN_SIDE = 1280                     # kapak 1280x720: daha küçük görsel büyütülünce bulanıklaşır
FOCUS = (0.64, 0.40)                # thumbnail.LAYOUTS[0] odak noktası (yüklenen kapak düzeni)
JUDGE_DEADLINE_S = 240              # görsel model için toplam süre sınırı (yeniden denemeler dahil)
MIN_SCORE = 0.15                    # bunun altı (belge, simsiyah, dümdüz) modele gösterilmez; hepsi altındaysa en iyisi
SAFETY_ROUNDS = 2                   # gösterilen adayların hepsi uygunsuzsa sıradaki adaylarla bir tur daha


@dataclass
class Candidate:
    path: Path
    origin: dict
    sid: str = ""
    score: float = 0.0
    notes: list[str] = field(default_factory=list)
    striking: bool = False             # görsel model: yazısız da ilgi çekici (model cevap vermediyse False)


class ThumbChoice(BaseModel):
    choice: int                        # 0: adayların hepsi uygunsuz
    reason: str
    unsafe: list[int] = []             # yasak sembol / ceset / kan / şiddet anı gösteren adaylar (1 tabanlı)
    unsafe_reason: str = ""
    striking: bool = False             # seçilen görsel, yazısı olmadan da konuyu bilmeyen birini durdurur mu


# --------------------------------------------------------------------------- #
# 1-2) Aday havuzu ve kod puanı
# --------------------------------------------------------------------------- #
def _cover(img: Image.Image, w: int, h: int) -> Image.Image:
    """Kapaktaki görsel katmanı (aynı kırpma ya da portre düzeni), istenen boyuta küçültülmüş."""
    from src.thumbnail import compose_base
    return compose_base(img, FOCUS)[0].resize((w, h), Image.Resampling.LANCZOS)


def measure(img: Image.Image) -> dict[str, float]:
    """Öneri listesi boyutunda ölçümler (0-1 ölçeği)."""
    small = np.asarray(_cover(img, SCORE_W, SCORE_H).convert("L"), dtype=np.float32) / 255.0
    view = np.asarray(_cover(img, VIEW_W, VIEW_H).convert("L"), dtype=np.float32) / 255.0
    lap = np.abs(4 * view[1:-1, 1:-1] - view[:-2, 1:-1] - view[2:, 1:-1] - view[1:-1, :-2] - view[1:-1, 2:])
    return {"brightness": float(small.mean()), "contrast": float(small.std()), "sharpness": float(lap.mean()),
            "paper": float((small > 0.82).mean())}


def code_score(m: dict[str, float]) -> tuple[float, list[str]]:
    notes = []
    s = min(m["contrast"] / 0.25, 1.0) * 0.5 + min(m["sharpness"] / 0.06, 1.0) * 0.5
    if m["brightness"] < 0.12:
        s -= 0.35
        notes.append("çok karanlık")
    elif m["brightness"] > 0.80:
        s -= 0.25
        notes.append("çok açık")
    if m["paper"] > 0.45:
        s -= 0.4
        notes.append("kâğıt/belge ağırlıklı")
    if m["contrast"] < 0.08:
        notes.append("düz, karşıtlık yok")
    return s, notes


def is_person_image(person: str, title: str) -> bool:
    """Görselin adı merkezdeki kişiyi taşıyor mu ('AlfredHugenberg1933', 'Portret van Albert Einstein'); adını taşıyan
    yer/kurum ve küçük harfli sıradan sözcük ('Hemd, lang') sayılmaz."""
    from src.media_generator import person_name_fits
    return bool(person) and packaging.compact_mentions(person, title) and person_name_fits(person, title, portrait=True)


def collect(scenes_dir: Path, origins: dict, opening: set[str], subject: str, person: str = "") -> list[Candidate]:
    """Videonun arşiv fotoğraflarından kapak adayları (film kareleri, tekrar kullanılanlar ve küçükler hariç).
    Dikey görsel yalnızca merkezdeki kişinin portresiyse (görselin adı onu taşıyor) aday olur."""
    out = []
    words = stilbuch.subject_words(subject)
    for name, o in origins.items():
        p = scenes_dir / name
        if o.get("kind") != "archive" or o.get("media") == "film" or o.get("reused") or o.get("opening") \
                or p.suffix != ".jpg" or name == "thumb_bg.jpg":
            continue
        who = is_person_image(person, o.get("title") or "")
        try:
            with Image.open(p) as im:
                if im.width < im.height:
                    if not (who and config.THUMB_PORTRAIT and im.height >= config.THUMB_PORTRAIT_MIN_H):
                        continue
                elif im.width < MIN_SIDE:
                    continue
                m = measure(im)
                upright = im.height >= im.width * 0.95
        except OSError:
            continue
        sid = name.split("_shot")[0]
        score, notes = code_score(m)
        if who:
            score += 0.15
            notes.append("merkezdeki kişi" + (", portre" if upright else ""))
        if sid in opening:
            score += 0.10
            notes.append("açılış cümlesi")
        title = (o.get("title") or "").lower()
        if words and any(w in title for w in words):
            score += 0.10
            notes.append("başlığın konusu")
        out.append(Candidate(p, o, sid, round(score, 3), notes))
    out.sort(key=lambda c: -c.score)
    return out


# --------------------------------------------------------------------------- #
# 3) Görsel model
# --------------------------------------------------------------------------- #
def preview(c: Candidate, headline: str, tag: str | None, work: Path, k: int, year: str | None = None) -> Path:
    """Adayın gerçek kapak düzeniyle (yazı ve yıl dahil) telefon boyutundaki hali."""
    from src.thumbnail import build_thumbnail
    full = build_thumbnail(c.path, headline, 0, tag, work / f"cand{k}_full.jpg", year=year)
    small = work / f"cand{k}.jpg"
    with Image.open(full) as im:
        im.convert("RGB").resize((VIEW_W, VIEW_H), Image.Resampling.LANCZOS).save(small, quality=88)
    full.unlink(missing_ok=True)
    return small


def judge_prompt(n: int, title: str, headline: str, person: str = "") -> str:
    who = (f"""CENTRAL FIGURE: {person}. A clear, recognizable face of this person wins over objects, places and
other people: viewers in this niche click on a face they know, set against the title's contradiction.
""" if person else "")
    return f"""You choose the thumbnail of a German history documentary on YouTube (channel 'Vor der Realität',
sober archive style). The {n} images above are the candidate thumbnails, shown at the size of a phone's home feed,
with the text that will be printed on them.
VIDEO TITLE: {title}
THUMBNAIL TEXT: {headline}
{who}
Pick the ONE thumbnail that makes a viewer understand the title's promise at a glance and want to click:
- one clear, recognizable subject that fits the title (the person's face if the title is about a person, the
  object or the place the title names), large enough to read at this size and not hidden by the text;
- strong contrast and a sharp image;
- avoid documents, maps, text-heavy scans, crowds of tiny figures, empty landscapes and images that do not fit
  the title.

SAFETY CHECK (do this first, look at every candidate closely, including small details on flags, armbands,
uniforms, banners, buildings and vehicles). List in unsafe every candidate that shows:
- a swastika, SS runes, a Nazi flag, the Nazi eagle with swastika or any other Nazi or anti-constitutional symbol
  (German law § 86a StGB: such symbols must never be used to attract attention on a thumbnail), even if small;
- a dead body, corpses, blood, wounds, an execution or the moment of violence.
The chosen thumbnail must NOT be one of them. If every candidate is unsafe, return choice 0.

STRIKING: judge the chosen picture alone, WITHOUT its printed text. striking = true only if BOTH hold:
- it shows the title's own subject itself: the event, its place, its object or the central figure;
- it makes a stranger who knows nothing about the topic stop scrolling: a dramatic event visible in it (fire, wreck,
  flood, a crowd in motion), an imposing place in a dramatic light, the expressive face of the central figure, or an
  unusual object that raises a question.
striking = false for ordinary people who merely had to do with the topic (a film about a power plant, a photo of two
men), and for plain views of buildings, aerial views, streets, machine halls, offices, stiff group photos, documents,
maps and coins. Being authentic or fitting the title is not enough. When in doubt: false.
Return choice (1-{n}, or 0), striking, reason: one short sentence in Turkish naming what the chosen image shows and why
it wins, unsafe: the candidate numbers that failed the safety check (empty list if none) and unsafe_reason: one short
Turkish sentence saying what you saw on them (empty if none)."""


def ask_model(images: list[Path], title: str, headline: str, llm=None, person: str = "") -> ThumbChoice | None:
    """Gemini Flash (görsel girdi) ile seçim. Hata, kota ya da süre aşımında None: kod puanı karar verir."""
    from src.llm import LLM, call_with_deadline
    n = len(images)

    def validate(o: ThumbChoice) -> None:
        o.unsafe = sorted({u for u in o.unsafe})
        if any(not 1 <= u <= n for u in o.unsafe):
            raise ValueError(f"unsafe may only list candidate numbers 1-{n}")
        if o.choice == 0:
            if len(o.unsafe) != n:
                raise ValueError("choice 0 is only allowed when every candidate is listed in unsafe")
        elif not 1 <= o.choice <= n:
            raise ValueError(f"choice must be 1-{n}")
        elif o.choice in o.unsafe:
            raise ValueError("the chosen candidate is listed in unsafe: choose a safe one or return 0")

    try:
        llm = llm or LLM(timeout_s=90)
        data = [p.read_bytes() for p in images]
        return call_with_deadline(
            lambda: llm.generate_json(judge_prompt(n, title, headline, person), ThumbChoice, temperature=0.2,
                                      validate=validate, images=data, label="thumb-pick"),
            JUDGE_DEADLINE_S, name="thumb-pick")
    except Exception as e:  # noqa: BLE001 - LLMError, süre aşımı, SDK hatası: kapak seçimi üretimi durdurmaz
        log.warning("Kapak görsel değerlendirmesi yapılamadı, kod puanı kullanılacak: %s", " ".join(str(e).split())[:200])
        return None


def contact_sheet(previews: list[Path], cands: list[Candidate], chosen: int, out: Path) -> Path | None:
    """Adaylar yan yana; seçilen kırmızı çerçeveli (kayıt paketinde gözle kontrol için)."""
    try:
        pad, lab = 12, 26
        sheet = Image.new("RGB", (len(previews) * (VIEW_W + pad) + pad, VIEW_H + lab + 2 * pad), (24, 22, 20))
        d = ImageDraw.Draw(sheet)
        for i, (p, c) in enumerate(zip(previews, cands)):
            x = pad + i * (VIEW_W + pad)
            with Image.open(p) as im:
                sheet.paste(im.convert("RGB"), (x, pad))
            if i == chosen:
                d.rectangle((x - 4, pad - 4, x + VIEW_W + 3, pad + VIEW_H + 3), outline=(196, 18, 28), width=4)
            d.text((x, pad + VIEW_H + 6), f"{i + 1}. {c.path.name}  {c.score:.2f}", fill=(226, 212, 186))
        out.parent.mkdir(parents=True, exist_ok=True)
        sheet.save(out, quality=85)
        return out
    except OSError as e:
        log.warning("Kapak aday paneli yazılamadı: %s", e)
        return None


# --------------------------------------------------------------------------- #
def pick(scenes_dir: Path, origins: dict, *, title: str, headline: str, tag: str | None = None,
         opening: set[str] = frozenset(), subject: str = "", llm=None,
         rejected: set[str] | None = None, person: str = "", year: str | None = None) -> Candidate | None:
    """Kapak arka planı için en iyi arşiv görseli (yoksa ya da hepsi uygunsuzsa None: çağıran AI/stok/Wikimedia
    yedeğine geçer). Güvenlik denetimine takılan görsellerin adları rejected kümesine eklenir. person: filmin
    merkezindeki kişi (portresi öne çıkar); year: kapak yazısının altındaki yıl (önizlemede de görünür)."""
    cands = collect(scenes_dir, origins, opening, subject or f"{title} {headline}", person)
    if not cands:
        return None
    pool = [c for c in cands if c.score >= MIN_SCORE] or cands[:1]
    size = max(1, config.THUMB_JUDGE_CANDIDATES)
    top = pool[:size]
    log.info("Kapak adayları (%d arşiv görseli, en iyi %d): %s", len(cands), len(top),
             "; ".join(f"{c.path.name} {c.score:.2f}" + (f" ({', '.join(c.notes)})" if c.notes else "") for c in top))
    if not config.THUMB_JUDGE:
        return top[0]
    work = config.THUMB_DIR / "candidates"
    work.mkdir(parents=True, exist_ok=True)
    for rnd in range(SAFETY_ROUNDS):
        top = pool[rnd * size:(rnd + 1) * size]
        if not top:
            break
        try:
            previews = [preview(c, headline, tag, work, rnd * size + k, year) for k, c in enumerate(top, 1)]
        except Exception as e:  # noqa: BLE001
            log.warning("Kapak önizlemeleri üretilemedi, kod puanı kullanılacak: %s", e)
            return top[0]
        choice = ask_model(previews, title, headline, llm, person)
        if choice is None:
            log.info("Kapak seçimi (kod puanı, güvenlik denetimi yapılamadı): %s", top[0].path.name)
            contact_sheet(previews, top, 0, config.THUMB_DIR / "candidates.jpg")
            return top[0]
        if choice.unsafe:
            if rejected is not None:
                rejected.update(top[u - 1].path.name for u in choice.unsafe)
            log.info("Kapak güvenlik denetimi: %s uygunsuz (%s)",
                     ", ".join(top[u - 1].path.name for u in choice.unsafe),
                     " ".join(choice.unsafe_reason.split())[:200] or "-")
        if choice.choice == 0:
            contact_sheet(previews, top, -1, config.THUMB_DIR / "candidates.jpg")
            log.warning("Kapak adaylarının hepsi güvenlik denetimine takıldı (tur %d).", rnd + 1)
            continue
        idx = choice.choice - 1
        top[idx].striking = bool(choice.striking)
        log.info("Kapak seçimi (görsel model): %d. aday %s (%s). Gerekçe: %s", choice.choice, top[idx].path.name,
                 "ilgi çekici" if choice.striking else "sıradan", " ".join(choice.reason.split())[:300])
        contact_sheet(previews, top, idx, config.THUMB_DIR / "candidates.jpg")
        return top[idx]
    log.warning("Güvenli arşiv kapağı bulunamadı; yedek kapak kaynağına geçiliyor.")
    return None
