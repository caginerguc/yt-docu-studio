"""Öğrenen ayarlar (Paket 6, 14.12.2026): bot analitikten kendi seçimlerini küçük adımlarla ayarlar.

Ne ayarlanır, neye göre (her ayar yalnızca etkileyebildiği ölçüye göre):
  konu puanı ağırlıkları  ilgi, kalıcılık, görsel, boşluk, yıldönümü, merak. Ölçüt: izlenme (+ varsa tıklama
                          oranı). Puanı yüksek konular gerçekten daha çok izlendiyse o ölçütün ağırlığı artar
                          (sıra korelasyonu).
  seri tercihi            Ölçüt: izlenme (+ tıklama oranı). Kısa listede konunun puanı serinin çarpanıyla çarpılır.
  yapı tercihi            Ölçüt: 30. saniyede kalanlar ve ortalama izlenme yüzdesi (yapı tıklamayı değil izlemeye
                          devam etmeyi etkiler). Kısa listede konunun önerdiği yapının çarpanı; araştırmacı yapı
                          önermezse yedek yapı bu çarpanlarla seçilir. İçeriğe uyan önerilen yapı değiştirilmez.

İzlenme ham sayı değil: 7 günlük izlenmeden (log ölçek) kanalın büyüme eğilimi (yayın sırasına göre dayanıklı
doğru, Theil-Sen) çıkarılır, kalan da komşu videoların (önceki ve sonraki NEIGHBORS) ortancasıyla karşılaştırılır.
Kanal büyüdükçe her yeni video "daha iyi" görünmesin.

Emniyet kuralları:
  - 7 günü dolmuş en az LEARNING_MIN_VIDEOS belgesel birikmeden hiçbir şey değişmez.
  - Önce gürültü payı düşülür: rastlantıyla beklenen fark (grup için 1/kök(n) standart sapma, korelasyon için
    1/kök(n-1)) etki sayılmaz. Sonra az örnekli grup ortalamaya çekilir (SHRINK_K): 3 videoluk bir seri tek şanslı
    videoyla öne geçemez.
  - Değerlendirme her LEARNING_REVIEW_EVERY yeni videoda bir; her seferinde küçük adım:
      ağırlık en fazla %20 değişir, başlangıç değerinin yarısı ile iki katı arasında kalır;
      seri ve yapı çarpanı en fazla 0,10 değişir, 0,80 ile 1,25 arasında kalır (hiçbir şey kapanmaz).
  - Üretim çalışmalarının ~LEARNING_EXPLORE kadarı bilerek başlangıç ayarlarıyla yapılır (deneme): bot bir kez
    kötü giden bir şeyi sonsuza kadar dışlamasın. Hangi çalışmanın deneme olduğu hafızaya yazılır ("learning").
  - LEARNING_ENABLED=0 (GitHub değişkeni): bot anında başlangıç ayarlarına döner.

Bot kodunu, yazım zincirini, açılış formülünü, kapağı ve yayın günlerini değiştirmez: bunlar için rapordaki
"Öneriler" bölümü (insan kararı).
"""
from __future__ import annotations

import json
import logging
import math
import statistics
import zlib
from dataclasses import dataclass, field
from datetime import date
from typing import Any

from src import config, history

log = logging.getLogger("makrokontext.learning")

NEIGHBORS = 5                   # göreli izlenme: önceki ve sonraki en fazla 5 videonun ortancası
SHRINK_K = 6                    # grup ortalaması n / (n + K) ile ortalamaya çekilir
MIN_GROUP = 4                   # bundan az videolu seri/yapı nötre (1,0) doğru çekilir
MIN_CTR = 10                    # tıklama oranı en az bu kadar videoda varsa izlenmeyle birlikte kullanılır
GROUP_GAIN = 0.25               # hedef çarpan = 1 + 0,25 x (küçültülmüş grup etkisi, standart sapma)
GROUP_RANGE = (0.80, 1.25)
GROUP_STEP = 0.10
WEIGHT_GAIN = 1.0               # hedef ağırlık oranı = 1 + 1,0 x (küçültülmüş sıra korelasyonu)
WEIGHT_RANGE = (0.5, 2.0)       # başlangıç ağırlığına oran
WEIGHT_STEP = 0.20              # değerlendirme başına en fazla %20
WEIGHT_SHRINK_K = 10
MIN_DISTINCT = 4                # bir puan ölçütü en az bu kadar farklı değer almadıysa ondan öğrenilmez
LOG_KEEP = 12

COMPONENT_TR = {"interest": "ilgi", "persistence": "kalıcılık", "images": "görsel", "gap": "boşluk",
                "anniversary": "yıldönümü", "curiosity": "merak"}
MODE_TR = {"on": "açık", "explore": "deneme (başlangıç ayarları)", "waiting": "henüz kapalı", "off": "kapatıldı"}


# --------------------------------------------------------------------------- #
# Kayıt
# --------------------------------------------------------------------------- #
def load() -> dict:
    try:
        data = json.loads(config.LEARNED_FILE.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def save(learned: dict) -> None:
    config.LEARNED_FILE.parent.mkdir(parents=True, exist_ok=True)
    config.LEARNED_FILE.write_text(json.dumps(learned, ensure_ascii=False, indent=1), encoding="utf-8")


# --------------------------------------------------------------------------- #
# Veri
# --------------------------------------------------------------------------- #
def _valid_ctr(w: dict) -> float | None:
    """7 günlük pencerenin tıklama oranı; toplu rapor pencerenin tüm günlerini kapsamıyorsa yok sayılır."""
    if not w.get("impressions") or w.get("ctr") is None:
        return None
    if w.get("reach_src") != "analytics" and int(w.get("reach_days") or 0) < 7:
        return None
    return float(w["ctr"])


def docs_of(store: dict, hist: list[dict] | None = None) -> list[dict]:
    """Değerlendirmeye giren belgeseller: 7 günü dolmuş, silinmemiş; yayın tarihine göre sıralı."""
    hist = history.load() if hist is None else hist
    comps = {e["video_id"]: e.get("topic_score") for e in hist if e.get("video_id")}
    gone = store.get("gone") or {}
    out = []
    for vid, v in (store.get("videos") or {}).items():
        d7 = v.get("d7") or {}
        if v.get("kind") != "doc" or vid in gone or not d7.get("final") or d7.get("views") is None:
            continue
        c = comps.get(vid)
        out.append({"id": vid, "published": v.get("published", ""), "views": int(d7["views"]), "ctr": _valid_ctr(d7),
                    "avp": d7.get("averageViewPercentage"), "r30": (v.get("retention") or {}).get("r30"),
                    "series": v.get("collection") or "", "structure": v.get("structure") or "",
                    "components": c if isinstance(c, dict) else None})
    out.sort(key=lambda r: (r["published"], r["id"]))
    return out


def _z(vals: dict[str, float], min_sd: float) -> dict[str, float]:
    """Standart sapma birimine çevirir. Değerler pratikte aynıysa (sd < min_sd) sinyal yok: hepsi 0 (yoksa
    yuvarlama gürültüsü büyütülüp "etki" sanılır)."""
    if len(vals) < 3:
        return {}
    m, sd = statistics.mean(vals.values()), statistics.pstdev(vals.values())
    return {k: (0.0 if sd < min_sd else (x - m) / sd) for k, x in vals.items()}


def _theil_sen(xs: list[float], ys: list[float]) -> tuple[float, float]:
    """Dayanıklı doğru (eğim: ikili eğimlerin ortancası): tek bir uç video eğilimi bozmaz."""
    slopes = [(ys[j] - ys[i]) / (xs[j] - xs[i]) for i in range(len(xs)) for j in range(i + 1, len(xs))
              if xs[j] != xs[i]]
    slope = statistics.median(slopes) if slopes else 0.0
    return slope, statistics.median(y - slope * x for x, y in zip(xs, ys))


def relative_views(docs: list[dict]) -> dict[str, float]:
    """Göreli izlenme (log): kanalın büyüme eğilimi çıkarılmış, komşu videoların ortancasına göre."""
    logs = [math.log1p(max(0, d["views"])) for d in docs]
    if len(logs) < 4:
        return {}
    slope, icpt = _theil_sen(list(range(len(logs))), logs)
    res = [y - (icpt + slope * i) for i, y in enumerate(logs)]
    rel = {}
    for i, d in enumerate(docs):
        nb = res[max(0, i - NEIGHBORS):i] + res[i + 1:i + 1 + NEIGHBORS]
        if len(nb) >= 3:
            rel[d["id"]] = res[i] - statistics.median(nb)
    return rel


def click_scores(docs: list[dict]) -> dict[str, float]:
    """İzlenme başarısı (standart sapma biriminde): göreli izlenme; tıklama oranı yeterince videoda varsa onunla
    ortalanır."""
    zr = _z(relative_views(docs), 0.05)                  # log farkı 0,05 ~ %5
    ctr = {d["id"]: d["ctr"] for d in docs if d["ctr"] is not None}
    zc = _z(ctr, 0.1) if len(ctr) >= MIN_CTR else {}
    return {k: ((v + zc[k]) / 2 if k in zc else v) for k, v in zr.items()}


def watch_scores(docs: list[dict]) -> dict[str, float]:
    """İzleme başarısı: 30. saniyede kalanlar ve ortalama izlenme yüzdesi (ikisinin ortalaması, standart sapma)."""
    zr = _z({d["id"]: float(d["r30"]) for d in docs if d["r30"] is not None}, 1.0)
    za = _z({d["id"]: float(d["avp"]) for d in docs if d["avp"] is not None}, 1.0)
    out = {}
    for d in docs:
        parts = [s[d["id"]] for s in (zr, za) if d["id"] in s]
        if parts:
            out[d["id"]] = sum(parts) / len(parts)
    return out


def _ranks(xs: list[float]) -> list[float]:
    order = sorted(range(len(xs)), key=lambda i: xs[i])
    r = [0.0] * len(xs)
    i = 0
    while i < len(order):
        j = i
        while j + 1 < len(order) and xs[order[j + 1]] == xs[order[i]]:
            j += 1
        for k in range(i, j + 1):
            r[order[k]] = (i + j) / 2 + 1
        i = j + 1
    return r


def spearman(xs: list[float], ys: list[float]) -> float | None:
    if len(xs) < 3 or len(set(xs)) < 2 or len(set(ys)) < 2:
        return None
    rx, ry = _ranks(xs), _ranks(ys)
    mx, my = statistics.mean(rx), statistics.mean(ry)
    sx = math.sqrt(sum((a - mx) ** 2 for a in rx))
    sy = math.sqrt(sum((b - my) ** 2 for b in ry))
    return sum((a - mx) * (b - my) for a, b in zip(rx, ry)) / (sx * sy) if sx and sy else None


def _beyond_noise(x: float, noise: float) -> float:
    """Rastlantıyla beklenen kadarı düşülmüş etki (işaret korunur)."""
    return math.copysign(max(0.0, abs(x) - noise), x)


def group_effects(docs: list[dict], scores: dict[str, float], key: str) -> dict[str, dict]:
    """Grup başına ortalama başarı (sd), gürültü payı düşülmüş ve az örnekte ortalamaya çekilmiş hali."""
    groups: dict[str, list[float]] = {}
    for d in docs:
        if d[key] and d["id"] in scores:
            groups.setdefault(d[key], []).append(scores[d["id"]])
    out = {}
    for g, v in groups.items():
        m, n = statistics.mean(v), len(v)
        out[g] = {"n": n, "mean": round(m, 3),
                  "shrunk": round(n / (n + SHRINK_K) * _beyond_noise(m, 1 / math.sqrt(n)), 3)}
    return out


# --------------------------------------------------------------------------- #
# Değerlendirme (analitik çalışmasında)
# --------------------------------------------------------------------------- #
def _clamp(x: float, lo: float, hi: float) -> float:
    return max(lo, min(hi, x))


def _move_group(cur: float, eff: dict | None) -> float:
    target = 1.0
    if eff and eff["n"] >= MIN_GROUP:
        target = _clamp(1 + GROUP_GAIN * eff["shrunk"], *GROUP_RANGE)
    return round(_clamp(_clamp(target, cur - GROUP_STEP, cur + GROUP_STEP), *GROUP_RANGE), 3)


def _move_weight(cur: float, target: float) -> float:
    return round(_clamp(_clamp(target, cur * (1 - WEIGHT_STEP), cur * (1 + WEIGHT_STEP)), *WEIGHT_RANGE), 3)


def _fresh() -> dict:
    return {"status": "waiting", "final_docs": 0, "reviews": 0, "reviewed_n": 0, "reviewed_at": "",
            "weights_rel": {k: 1.0 for k in config.TOPIC_WEIGHTS}, "weights_info": {},
            "series": {}, "structures": {}, "log": []}


def review(store: dict, hist: list[dict] | None = None, learned: dict | None = None,
           today: date | None = None) -> dict:
    """Analitik verisinden ayarları günceller (gerekiyorsa). Durumu her çalışmada yazar; ayarlar yalnızca
    eşik aşıldıysa ve son değerlendirmeden bu yana LEARNING_REVIEW_EVERY yeni video geldiyse değişir."""
    today = today or date.today()
    learned = {**_fresh(), **(learned if learned is not None else load())}
    docs = docs_of(store, hist)
    n = len(docs)
    learned["final_docs"] = n
    if not config.LEARNING_ENABLED:
        learned["status"] = "off"
        return learned
    if n < config.LEARNING_MIN_VIDEOS:
        learned["status"] = "waiting" if not learned["reviews"] else "active"
        return learned
    learned["status"] = "active"
    if learned["reviews"] and n - int(learned.get("reviewed_n") or 0) < config.LEARNING_REVIEW_EVERY:
        return learned

    clicks, watch = click_scores(docs), watch_scores(docs)
    changes: list[str] = []

    # seri ve yapı çarpanları
    for key, scores, slot, label in (("series", clicks, "series", "Seri"), ("structure", watch, "structures", "Yapı")):
        eff = group_effects(docs, scores, key)
        old = learned.get(slot) or {}
        new = {}
        for g in sorted(set(eff) | set(old)):
            cur = float((old.get(g) or {}).get("factor", 1.0))
            f = _move_group(cur, eff.get(g))
            new[g] = {"factor": f, **(eff.get(g) or {"n": 0, "mean": None, "shrunk": None})}
            if abs(f - cur) >= 0.005:
                changes.append(f"{label} {group_name(key, g)}: {_num(cur)} → {_num(f)}")
        learned[slot] = new

    # konu puanı ağırlıkları
    scored = [d for d in docs if d["components"] and d["id"] in clicks]
    info = {}
    for k in config.TOPIC_WEIGHTS:
        cur = float(learned["weights_rel"].get(k, 1.0))
        xs = [float(d["components"][k]) for d in scored if isinstance(d["components"].get(k), (int, float))]
        ys = [clicks[d["id"]] for d in scored if isinstance(d["components"].get(k), (int, float))]
        rho = spearman(xs, ys) if len(xs) >= config.LEARNING_MIN_SCORED and len(set(xs)) >= MIN_DISTINCT else None
        if rho is None:
            target = cur
        else:
            eff = _beyond_noise(rho, 1 / math.sqrt(len(xs) - 1)) * len(xs) / (len(xs) + WEIGHT_SHRINK_K)
            target = _clamp(1 + WEIGHT_GAIN * eff, *WEIGHT_RANGE)
        new = _move_weight(cur, target)
        info[k] = {"n": len(xs), "rho": None if rho is None else round(rho, 3)}
        if abs(new - cur) >= 0.005:
            base = config.TOPIC_WEIGHTS[k]
            changes.append(f"Konu ağırlığı {COMPONENT_TR.get(k, k)}: {_num(base * cur)} → {_num(base * new)}")
        learned["weights_rel"][k] = new
    learned["weights_info"] = info

    learned["reviews"] = int(learned["reviews"]) + 1
    learned["reviewed_n"] = n
    learned["reviewed_at"] = today.isoformat()
    learned["log"] = (learned.get("log") or [])[-(LOG_KEEP - 1):] + [
        {"review": learned["reviews"], "date": today.isoformat(), "videos": n, "changes": changes}]
    log.info("Öğrenen ayarlar: %d. değerlendirme (%d belgesel): %s", learned["reviews"], n,
             "; ".join(changes) or "değişiklik yok")
    return learned


# --------------------------------------------------------------------------- #
# Üretimde kullanım
# --------------------------------------------------------------------------- #
@dataclass
class Settings:
    mode: str                                       # on | explore | waiting | off
    reviews: int = 0
    weights_rel: dict[str, float] = field(default_factory=dict)
    series: dict[str, float] = field(default_factory=dict)
    structures: dict[str, float] = field(default_factory=dict)

    @property
    def tag(self) -> str:
        return f"{self.mode}:{self.reviews}" if self.reviews else self.mode

    def weights(self) -> dict[str, float]:
        base = config.TOPIC_WEIGHTS
        if self.mode != "on":
            return dict(base)
        return {k: v * float(self.weights_rel.get(k, 1.0)) for k, v in base.items()}


_CACHE: dict[str, Settings] = {}


def reset_cache() -> None:
    _CACHE.clear()


def is_explore(day: date) -> bool:
    """Deneme çalışması mı (gün başına sabit: aynı günün yeniden denemeleri aynı ayarla çalışır)."""
    return zlib.crc32(f"explore:{day.isoformat()}".encode()) % 100 < round(config.LEARNING_EXPLORE * 100)


def settings(today: date | None = None) -> Settings:
    """Bu üretim çalışmasının ayarları (süreç başına bir kez okunur)."""
    day = today or config.now_local().date()
    key = day.isoformat()
    if key in _CACHE:
        return _CACHE[key]
    data = load()
    reviews = int(data.get("reviews") or 0)
    if not config.LEARNING_ENABLED:
        s = Settings("off", reviews)
    elif not reviews:
        s = Settings("waiting")
    elif is_explore(day):
        s = Settings("explore", reviews)
    else:
        s = Settings("on", reviews, {k: float(v) for k, v in (data.get("weights_rel") or {}).items()},
                     {g: float((v or {}).get("factor", 1.0)) for g, v in (data.get("series") or {}).items()},
                     {g: float((v or {}).get("factor", 1.0)) for g, v in (data.get("structures") or {}).items()})
    _CACHE[key] = s
    log.info("Öğrenen ayarlar: %s%s", MODE_TR.get(s.mode, s.mode),
             f" ({s.reviews}. değerlendirme)" if s.reviews else
             f" ({int(data.get('final_docs') or 0)}/{config.LEARNING_MIN_VIDEOS} belgesel)" if s.mode == "waiting" else "")
    return s


def candidate_structure(cand: Any) -> str:
    """Adayın büyük ihtimalle alacağı yapı: efsanesi varsa 'legende', yoksa araştırmacının önerisi."""
    if (getattr(cand, "legend", "") or "").strip():
        return "legende"
    return (getattr(cand, "structure", "") or "").strip()


def rank_factor(cand: Any) -> tuple[float, str]:
    """Kısa liste sıralaması için seri x yapı çarpanı ve not (öğrenme kapalıysa 1)."""
    s = settings()
    if s.mode != "on":
        return 1.0, ""
    cid = getattr(cand, "collection_id", "") or ""
    st = candidate_structure(cand)
    sf, tf = s.series.get(cid, 1.0), (s.structures.get(st, 1.0) if st else 1.0)
    parts = ([f"seri x{_num(sf)}"] if abs(sf - 1) >= 0.005 else []) + \
            ([f"yapı {st} x{_num(tf)}"] if abs(tf - 1) >= 0.005 else [])
    return round(sf * tf, 3), ("öğrenilen: " + ", ".join(parts)) if parts else ""


def structure_weights(keys: list[str]) -> list[float] | None:
    """Yedek yapı seçiminde ağırlıklar (öğrenme kapalıysa None: eski eşit seçim)."""
    s = settings()
    if s.mode != "on":
        return None
    return [s.structures.get(k, 1.0) for k in keys]


# --------------------------------------------------------------------------- #
# Rapor
# --------------------------------------------------------------------------- #
def _num(x: float | None, d: int = 2) -> str:
    return "–" if x is None else f"{x:.{d}f}".replace(".", ",")


def _sd(x: float | None) -> str:
    return "–" if x is None else f"{x:+.1f}".replace(".", ",").replace("-", "−") + " sd"


def group_name(key: str, g: str) -> str:
    if key == "series":
        return next((c["name"] for c in config.COLLECTIONS if c["id"] == g), g)
    return g


def report_lines(learned: dict) -> list[str]:
    st = learned.get("status") or "waiting"
    n, need, every = int(learned.get("final_docs") or 0), config.LEARNING_MIN_VIDEOS, config.LEARNING_REVIEW_EVERY
    out = ["## Botun öğrendikleri", ""]
    if st == "off":
        return out + ["Öğrenme kapatıldı (GitHub değişkeni `LEARNING_ENABLED=0`): bot başlangıç ayarlarıyla çalışıyor.",
                      ""]
    if not learned.get("reviews"):
        return out + [f"Öğrenme henüz kapalı: 7 günü dolmuş belgesel {n}/{need}. {need} belgesele ulaşınca bot konu "
                      f"puanı ağırlıklarını, seri ve yapı tercihini kendisi ayarlamaya başlar (her {every} yeni "
                      "videoda bir, küçük adımlarla).", ""]
    nxt = int(learned.get("reviewed_n") or 0) + every
    out += [f"Öğrenme açık: {learned['reviews']}. değerlendirme "
            f"{date.fromisoformat(learned['reviewed_at']).strftime('%d.%m.%Y')}, {learned['reviewed_n']} belgeselle. "
            f"Sonraki değerlendirme {nxt}. belgeselde. Üretim çalışmalarında yaklaşık "
            f"%{round(config.LEARNING_EXPLORE * 100)} oranında bilerek başlangıç ayarları kullanılır (deneme).", "",
            "| Ayar | Başlangıç | Şimdi | Dayanak |", "|---|---|---|---|"]
    info = learned.get("weights_info") or {}
    for k, base in config.TOPIC_WEIGHTS.items():
        rel = float((learned.get("weights_rel") or {}).get(k, 1.0))
        i = info.get(k) or {}
        why = (f"sıra korelasyonu {_num(i['rho'])} ({i['n']} video)" if i.get("rho") is not None
               else f"veri yetersiz ({i.get('n', 0)} video)")
        out.append(f"| Konu ağırlığı: {COMPONENT_TR.get(k, k)} | {_num(base)} | {_num(base * rel)} | {why} |")
    for key, slot, label, what in (("series", "series", "Seri", "izlenme"),
                                   ("structure", "structures", "Yapı", "30. sn ve izlenme yüzdesi")):
        for g, v in sorted((learned.get(slot) or {}).items(), key=lambda kv: -kv[1].get("factor", 1.0)):
            why = (f"{what} {_sd(v.get('mean'))} ({v.get('n', 0)} video)" if v.get("n", 0) >= MIN_GROUP
                   else f"az video ({v.get('n', 0)}): nötre çekilir")
            out.append(f"| {label}: {group_name(key, g)} | 1,00 | {_num(v.get('factor', 1.0))} | {why} |")
    out.append("")
    recent = [e for e in (learned.get("log") or [])[-3:]]
    if recent:
        out.append("Son değerlendirmeler:")
        for e in reversed(recent):
            out.append(f"- {date.fromisoformat(e['date']).strftime('%d.%m.%Y')} ({e['videos']} belgesel): "
                       + ("; ".join(e["changes"]) or "değişiklik yok"))
        out.append("")
    return out


# --------------------------------------------------------------------------- #
# Öneriler: botun kendi değiştiremeyeceği şeyler (insan kararı)
# --------------------------------------------------------------------------- #
ADVICE_R30 = 50.0               # 30. saniyede kalanların ortancası bunun altındaysa
ADVICE_R30_DROP = 5.0           # son 6 video önceki 6'dan bu kadar puan düşükse
ADVICE_CTR = 3.0                # tıklama oranı ortancası bunun altındaysa
ADVICE_SHORT_LINK = 0.01        # Short izlenmelerinin bu kadarından azı uzun videoya gidiyorsa
ADVICE_SEARCH = 0.05            # aramadan gelen izlenme payı bunun altındaysa


def _any_ctr(r: dict) -> float | None:
    """Önerilerde kaba tıklama oranı: 7 günlük pencere, yoksa bugüne kadarki (eksik günlerle de oran anlamlı)."""
    for name in ("d7", "so_far"):
        w = r.get(name) or {}
        if w.get("impressions") and w.get("ctr") is not None:
            return float(w["ctr"])
    return None


def advice(store: dict) -> list[str]:
    vids = store.get("videos") or {}
    gone = store.get("gone") or {}
    docs = sorted((dict(v, id=k) for k, v in vids.items() if v.get("kind") == "doc" and k not in gone),
                  key=lambda r: r.get("published", ""), reverse=True)
    out: list[str] = []

    r30 = [float(r["retention"]["r30"]) for r in docs if (r.get("retention") or {}).get("r30") is not None]
    last, prev = r30[:6], r30[6:12]
    if len(last) >= 3:
        m = statistics.median(last)
        if len(prev) >= 3 and m <= statistics.median(prev) - ADVICE_R30_DROP:
            out.append(f"**Açılış:** 30. saniyede kalanlar düştü: son {len(last)} belgeselde ortanca %{m:.0f}, "
                       f"önceki {len(prev)} belgeselde %{statistics.median(prev):.0f}.")
        elif m < ADVICE_R30:
            out.append(f"**Açılış:** izleyicinin yarısından fazlası ilk 30 saniyede çıkıyor (son {len(last)} "
                       f"belgeselde 30. saniyede kalanların ortancası %{m:.0f}).")

    ctr = [c for c in (_any_ctr(r) for r in docs[:6]) if c is not None]
    if len(ctr) >= 3 and statistics.median(ctr) < ADVICE_CTR:
        out.append(f"**Kapak ve başlık:** tıklama oranı düşük (son {len(ctr)} belgeselde ortanca "
                   f"%{_num(statistics.median(ctr), 1)}).")

    shorts = sorted((dict(v, id=k) for k, v in vids.items() if v.get("kind") == "short" and v.get("parent")
                     and v.get("parent") in vids and k not in gone),
                    key=lambda r: r.get("published", ""), reverse=True)[:5]
    s_views = sum(int((s.get("so_far") or {}).get("views") or 0) for s in shorts)
    linked = sum(int((vids[s["parent"]].get("traffic") or {}).get("SHORTS_CONTENT_LINKS") or 0) for s in shorts)
    if len(shorts) >= 3 and s_views >= 300 and linked < ADVICE_SHORT_LINK * s_views:
        out.append(f"**Short → uzun video:** son {len(shorts)} Short {s_views:,} izlenme aldı ama Short'lardan uzun "
                   f"videoya yalnızca {linked} izlenme gitti. Studio'da her Short'un \"İlgili video\" alanına kendi "
                   "belgeselini seç.".replace(",", "."))

    tr = [r["traffic"] for r in docs if r.get("traffic")][:5]
    tot = sum(sum(t.values()) for t in tr)
    if len(tr) >= 3 and tot >= 50:
        share = sum(int(t.get("YT_SEARCH") or 0) for t in tr) / tot
        if share < ADVICE_SEARCH:
            out.append(f"**Arama:** son {len(tr)} belgeselde YouTube aramasından gelen izlenme payı yalnızca "
                       f"%{share * 100:.0f}: başlık ve açıklamada insanların aradığı kelimeler zayıf olabilir.")
    if not out:
        return []
    return ["## Öneriler (insan kararı)", "",
            "Bot bunları kendisi değiştiremez (kod, yazım, açılış, kapak, Studio ayarları). Karar için "
            "\"analitiğe bak\" demen yeterli.", ""] + [f"- {a}" for a in out] + [""]
