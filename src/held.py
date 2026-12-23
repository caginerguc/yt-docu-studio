"""Hazır senaryo dosyası: önceden yazılan ve zayıf olduğu için bekletilen senaryo (20.12.2026, kota paketi 21.12.2026).

Sorun: Güçlü modellerin ücretsiz günlük hakkı 20 istek. Zayıf bulunan senaryonun yerine aynı gün yeni bir konu
yazılınca hak bitiyor, sonraki senaryoyu daha zayıf model yazıyordu (20.12.2026: sabah 1191 kelime, puan 4;
13:10'da Flash-Lite 931 kelime, puan 4).

Kural:
  * Senaryo üretim gününden bir gün önce (Salı, Cumartesi) yazılıp data/held_plan.json'a konur (main.py --script-only).
    Üretim günü o senaryoyla başlanır; dosya yoksa ya da eskiyse senaryo eskisi gibi o çalışmada yazılır.
  * Senaryo zayıfsa yeni konu yazılmaz: araştırma dosyası da saklandığı için AYNI senaryonun zayıf cümleleri taze
    kotayla onarılır (EditorialCrew.repair), en çok HELD_MAX_REPAIRS kez, her saatte bir. Onarım ancak daha iyiyse
    kullanılır (quality_key); hak bitince ya da günün son saatinde senaryo olduğu gibi yayınlanır. Olgularını güçlü bir
    model kaynağın tamamından çıkarmadıysa (Dossier.audited) AYNI konu önce baştan yazılır (main.rebuild_script).
  * Yazılan her senaryo hemen saklanır: üretim yarıda kalırsa yeniden deneme senaryoyu baştan yazmaz. Aynı senaryoyla
    HELD_MAX_FAILURES hata olursa senaryo atılır (hata metinden kaynaklanıyor olabilir).
  * Yarım senaryo ("draft", 23.12.2026): yazım sırasında araştırma dosyası, anlatı planı ve biten her bölüm hemen
    kaydedilir. Modeller yoğun olduğu için çalışma yarıda kalırsa sonraki saat kaldığı yerden devam eder; o sabah
    olgular ve iki bölüm yazılmış, 3. bölüm yazılamayınca hepsi atılmıştı. Hiç ilerlemeden DRAFT_MAX_TRIES kez açılan
    kayıt atılır. Yarım senaryo hiçbir zaman yayınlanmaz.
  * Karşılaştırma sırası (quality_key):
      1. senaryonun yarısından azını son çare model mi yazdı (evetse iyi);
      2. tahmini süre alt sınıra (8:30) ulaşıyor mu;
      3. dayanaksız "bilinmiyor" cümleleri sınırı (OPEN_CLAIMS_MAX) ne kadar aşıyor;
      4. eleştirmen puanı;
      5. kelime sayısı.
  * Video yüklenince kayıt "kullanıldı" işaretine çevrilir (metinler dosyadan silinir). HELD_MAX_AGE_DAYS'ten eski ya
    da başka dildeki kayıt yok sayılır. Elle başlatılan çalışma bu dosyayı ne okur ne değiştirir.
"""
from __future__ import annotations

import json
import logging
from dataclasses import dataclass
from datetime import date
from typing import Any

from src import config, history, stilbuch

log = logging.getLogger("makrokontext.held")

HELD_FILE = config.DATA_DIR / "held_plan.json"
WEAK_SHARE = 0.5          # sağlık alarmıyla aynı eşik: son çare modelin payı bu orana ulaşırsa senaryo zayıf


@dataclass
class Held:
    """Saklanan senaryo, araştırma dosyası (onarım için; eski kayıtlarda yok) ve sayaçlar."""
    plan: Any
    dossier: Any = None
    repairs: int = 0
    failures: int = 0
    day: str = ""                  # saklandığı gün (Berlin)


def weak_share(plan) -> float:
    counts = {str(m): n for m, n in (plan.critique.get("writer") or {}).items() if isinstance(n, (int, float))}
    total = sum(counts.values())
    return sum(n for m, n in counts.items() if m in config.WEAK_WRITERS) / total if total else 0.0


def predicted_s(plan) -> float:
    """Bitmiş videonun tahmini süresi (kapanış dahil), ölçülen konuşma hızıyla."""
    wpm = history.video_wpm(plan.language) or config.VIDEO_WPM
    return plan.word_count / wpm * 60 + (config.OUTRO_LEN_S if config.OUTRO_ENABLED else 0.0)


def _score(plan) -> float:
    overall = plan.critique.get("overall")
    return float(overall) if isinstance(overall, (int, float)) else 0.0


def open_claims(plan) -> int:
    """Bölüm 1-4'te bir olguya dayanmadan yalnızca "bilinmiyor" diyen cümle sayısı."""
    return len(stilbuch.open_claims(plan.acts, plan.facts, plan.language))


def quality_key(plan) -> tuple:
    return (weak_share(plan) < WEAK_SHARE, predicted_s(plan) >= config.MIN_TOTAL_S,
            -max(0, open_claims(plan) - config.OPEN_CLAIMS_MAX), _score(plan), plan.word_count)


def describe(plan) -> str:
    m, s = divmod(round(predicted_s(plan)), 60)
    counts = plan.critique.get("writer") or {}
    return (f"'{plan.topic_id}': puan {plan.critique.get('overall', '?')}, {plan.word_count} kelime (~{m}:{s:02d}), "
            f"yazan: {', '.join(f'{k} ({n})' for k, n in counts.items()) or '?'}")


def _read() -> dict[str, Any]:
    try:
        data = json.loads(HELD_FILE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def _write(data: dict[str, Any]) -> None:
    config.DATA_DIR.mkdir(parents=True, exist_ok=True)
    tmp = HELD_FILE.with_suffix(".tmp")         # yazarken kesilen çalışma saklanan senaryoyu bozmasın
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
    tmp.replace(HELD_FILE)


def _draft_of(topic_id: str) -> dict[str, Any]:
    draft = _read().get("draft")
    return {"draft": draft} if isinstance(draft, dict) and draft.get("topic_id") == topic_id else {}


def save_draft(lang: str, dossier, state: dict[str, Any] | None = None) -> None:
    """Yazılmakta olan senaryonun ara durumu: araştırma dosyası ve (varsa) plan, biten bölümler. Saklanan senaryoya
    dokunmaz. Hata yükseltmez."""
    try:
        _write({**_read(), "draft": {"date": config.today_local_str(), "lang": lang, "tries": 0,
                                     "topic_id": dossier.candidate.topic_id, "dossier": dossier.to_dict(),
                                     **(state or {})}})
        log.info("Yarım senaryo kaydedildi: araştırma%s.",
                 f", plan ve {len(state.get('acts') or [])} bölüm" if state else "")
    except Exception as e:  # noqa: BLE001
        log.warning("Yarım senaryo kaydedilemedi: %s", e)


def load_draft(lang: str, topic_id: str = "") -> tuple[Any, dict[str, Any]] | None:
    """(araştırma dosyası, ara durum) ya da None. topic_id verilirse yalnızca o konunun kaydı."""
    data = _read()
    draft = data.get("draft")
    if not isinstance(draft, dict) or draft.get("lang") != lang or (topic_id and draft.get("topic_id") != topic_id):
        return None
    try:
        age = (date.fromisoformat(config.today_local_str()) - date.fromisoformat(str(draft.get("date")))).days
        tries = int(draft.get("tries", 0))
        if not 0 <= age <= config.HELD_MAX_AGE_DAYS or tries >= config.DRAFT_MAX_TRIES:
            log.info("Yarım senaryo kullanılmıyor (%d günlük, ilerlemeden %d deneme).", age, tries)
            return None
        if any(it.get("topic_id") == draft.get("topic_id") and it.get("status") == "uploaded" for it in history.load()):
            return None
        from src.agent_researcher import Dossier
        dossier = Dossier.from_dict(draft["dossier"])
        _write({**data, "draft": {**draft, "tries": tries + 1}})
        return dossier, draft
    except Exception as e:  # noqa: BLE001 - bozuk kayıt üretimi durdurmaz
        log.warning("Yarım senaryo okunamadı, baştan yazılacak: %s", e)
        return None


def drop_draft() -> None:
    """Senaryo tamamlandı: ara kayıt silinir."""
    data = _read()
    if "draft" in data:
        try:
            _write({k: v for k, v in data.items() if k != "draft"})
        except OSError as e:
            log.warning("Yarım senaryo kaydı silinemedi: %s", e)


def save(plan, dossier=None, *, repairs: int = 0, failures: int = 0, reason: str = "") -> None:
    """Senaryoyu (ve onarım için araştırma dosyasını) saklar. Hata yükseltmez."""
    try:
        _write({"date": config.today_local_str(), "lang": plan.language, "topic_id": plan.topic_id, "reason": reason,
                "repairs": repairs, "failures": failures,
                "saved_at": config.now_local().isoformat(timespec="minutes"),
                "plan": json.loads(plan.model_dump_json()),
                **({"dossier": dossier.to_dict()} if dossier is not None else {}),
                **_draft_of(plan.topic_id)})
        log.info("Senaryo saklandı (%s): %s", reason or "yayına uygun", describe(plan))
    except Exception as e:  # noqa: BLE001
        log.warning("Senaryo saklanamadı: %s", e)


def load(lang: str) -> Held | None:
    """Bu dilde saklanmış, kullanılmamış ve süresi geçmemiş senaryo (yoksa None)."""
    data = _read()
    if not data.get("plan") or data.get("used") or data.get("lang") != lang:
        return None
    try:
        age = (date.fromisoformat(config.today_local_str()) - date.fromisoformat(str(data.get("date")))).days
        if not 0 <= age <= config.HELD_MAX_AGE_DAYS:
            log.info("Saklanan senaryo %d günlük, kullanılmıyor.", age)
            return None
        if int(data.get("failures", 0)) >= config.HELD_MAX_FAILURES:
            log.warning("Saklanan senaryoyla üretim %s kez hata verdi, yeni senaryo yazılacak.", data["failures"])
            return None
        from src.agent_researcher import Dossier
        from src.plan import ProductionPlan
        plan = ProductionPlan.model_validate(data["plan"])
        if any(it.get("topic_id") == plan.topic_id and it.get("status") == "uploaded" for it in history.load()):
            log.info("Saklanan senaryonun konusu zaten yayınlanmış, kullanılmıyor: %s", plan.topic_id)
            return None
        dossier = None
        try:
            dossier = Dossier.from_dict(data["dossier"]) if data.get("dossier") else None
        except Exception as e:  # noqa: BLE001 - dosya bozuksa senaryo onarılmadan kullanılır
            log.warning("Saklanan araştırma dosyası okunamadı, onarım yapılamayacak: %s", e)
        return Held(plan, dossier, int(data.get("repairs", 0)), int(data.get("failures", 0)), str(data["date"]))
    except Exception as e:  # noqa: BLE001 - bozuk kayıt üretimi durdurmaz
        log.warning("Saklanan senaryo okunamadı, yok sayılıyor: %s", e)
        return None


def better(old, new):
    """İkisinden iyisi (eşitse yenisi)."""
    out = old if quality_key(old) > quality_key(new) else new
    log.info("Saklanan %s | onarılan %s -> %s kullanılıyor.", describe(old), describe(new),
             "ESKİSİ" if out is old else "onarılan")
    return out


def note_failure(topic_id: str) -> None:
    """Saklanan senaryoyla başlayan üretim hata verdi (HELD_MAX_FAILURES'ta senaryo bir daha kullanılmaz)."""
    data = _read()
    if data.get("plan") and data.get("topic_id") == topic_id:
        try:
            _write({**data, "failures": int(data.get("failures", 0)) + 1})
        except OSError as e:
            log.warning("Saklanan senaryo kaydı güncellenemedi: %s", e)


def release(topic_id: str) -> None:
    """Video yüklendi: bu konunun kaydı kullanılmış sayılır, metinler dosyadan silinir. Başka konunun (ör. elle
    başlatılan çalışma sırasında bekleyen önceden yazılmış senaryonun) kaydına dokunulmaz."""
    data = _read()
    if data.get("plan") and data.get("topic_id") == topic_id:
        try:
            gone = {"plan", "dossier"} | ({"draft"} if _draft_of(topic_id) else set())
            _write({k: v for k, v in data.items() if k not in gone} | {"used": True})
        except OSError as e:
            log.warning("Saklanan senaryo kaydı güncellenemedi: %s", e)
