"""Günün bekletilen en iyi senaryosu (20.12.2026).

Sorun: Zamanlı çalışmada zayıf senaryo bekletilir ve günün sonraki saatinde yeni bir senaryo yazılır. Ama
Gemini 3.5 Flash'ın ücretsiz günlük hakkı (20 istek) ilk denemede biterse sonraki denemeleri son çare yazar
(Flash-Lite) yazar: sonraki senaryo daha kötü olur ve son saatte bu kötüsü yayınlanırdı. 20.12.2026'da sabah
ana yazarın 1191 kelimelik senaryosu (puan 4) bekletildi; 13:10'da Flash-Lite 931 kelime yazdı (puan 4, 7:53).

Kural:
  * Bekletilen senaryo data/held_plan.json'a yazılır; workflow onu konu hafızasıyla birlikte main'e kaydeder.
  * Aynı gün (Berlin) ve aynı dildeki sonraki zamanlı çalışma yeni senaryosunu yazdıktan sonra ikisini
    karşılaştırır ve iyisiyle devam eder: iyisi hâlâ zayıfsa ve son saat değilse onu saklayıp bekletir; son
    saatte iyisini yayınlar. Böylece günün en iyi senaryosu hiçbir zaman çöpe gitmez.
  * Karşılaştırma sırası (quality_key):
      1. senaryonun yarısından azını son çare yazar mı yazdı (evetse iyi);
      2. tahmini süre alt sınıra (8:30) ulaşıyor mu;
      3. eleştirmen puanı;
      4. kelime sayısı.
    Puan bilerek ikinci planda: kota bitince eleştirmen de zayıf modele düşüyor ve puanı güvenilmez oluyor.
  * Eski günden ya da başka dilden kalan kayıt yok sayılır. Elle başlatılan çalışma bu dosyayı kullanmaz.
    Video yüklenince kayıt "kullanıldı" işaretine çevrilir (senaryo metni dosyadan silinir).
"""
from __future__ import annotations

import json
import logging
from typing import Any

from src import config, history

log = logging.getLogger("makrokontext.held")

HELD_FILE = config.DATA_DIR / "held_plan.json"
WEAK_SHARE = 0.5          # sağlık alarmıyla aynı eşik: son çare yazarın payı bu orana ulaşırsa senaryo zayıf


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


def quality_key(plan) -> tuple:
    return (weak_share(plan) < WEAK_SHARE, predicted_s(plan) >= config.MIN_TOTAL_S, _score(plan), plan.word_count)


def describe(plan) -> str:
    m, s = divmod(round(predicted_s(plan)), 60)
    counts = plan.critique.get("writer") or {}
    total = sum(n for n in counts.values() if isinstance(n, (int, float)))
    weak = sum(n for k, n in counts.items() if k in config.WEAK_WRITERS and isinstance(n, (int, float)))
    return (f"'{plan.topic_id}': puan {plan.critique.get('overall', '?')}, {plan.word_count} kelime (~{m}:{s:02d}), "
            f"son çare yazar {weak}/{total} bölüm")


def _read() -> dict[str, Any]:
    try:
        data = json.loads(HELD_FILE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def save(plan, reason: str = "") -> None:
    """Bekletilen senaryoyu günün kaydı olarak yazar. Hata yükseltmez (bekletme yine çalışır)."""
    try:
        config.DATA_DIR.mkdir(parents=True, exist_ok=True)
        data = {"date": config.today_local_str(), "lang": plan.language, "topic_id": plan.topic_id,
                "reason": reason, "saved_at": config.now_local().isoformat(timespec="minutes"),
                "plan": json.loads(plan.model_dump_json())}
        HELD_FILE.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
        log.info("Bekletilen senaryo saklandı: %s", describe(plan))
    except Exception as e:  # noqa: BLE001
        log.warning("Bekletilen senaryo saklanamadı: %s", e)


def load_today(lang: str):
    """Bugün bu dilde bekletilmiş, henüz kullanılmamış senaryo (yoksa None)."""
    data = _read()
    if not data.get("plan") or data.get("used") or data.get("date") != config.today_local_str() \
            or data.get("lang") != lang:
        return None
    try:
        from src.plan import ProductionPlan
        return ProductionPlan.model_validate(data["plan"])
    except Exception as e:  # noqa: BLE001 - bozuk kayıt üretimi durdurmaz
        log.warning("Bekletilen senaryo okunamadı, yok sayılıyor: %s", e)
        return None


def pick(new):
    """Yeni senaryo ile günün bekletilen senaryosundan iyisini döndürür (yoksa ya da hata olursa yenisi).
    Aynı konu yeniden yazıldıysa da karşılaştırılır: sabahki iyi sürüm zayıf bir yeniden yazımla kaybolmasın."""
    old = load_today(new.language)
    if old is None:
        return new
    try:
        better = old if quality_key(old) > quality_key(new) else new
        log.info("Günün bekletilen senaryosu %s | yeni senaryo %s -> %s kullanılıyor.", describe(old),
                 describe(new), "BEKLETİLEN" if better is old else "yeni")
        if better is old:
            if new.topic_id != old.topic_id:
                history.set_status(new.topic_id, "held", hold_reason="günün bekletilen senaryosu daha iyiydi")
            old.save()                  # output/plan.json = kullanılan plan (kayıtlar ve plan_run için)
        return better
    except Exception as e:  # noqa: BLE001 - karşılaştırma üretimi durdurmaz
        log.warning("Bekletilen senaryoyla karşılaştırılamadı, yeni senaryo kullanılıyor: %s", e)
        return new


def release(lang: str) -> None:
    """Video yüklendi: bugünün kaydı kullanılmış sayılır, senaryo metni dosyadan silinir."""
    data = _read()
    if data.get("plan") and data.get("lang") == lang:
        try:
            HELD_FILE.write_text(json.dumps({k: v for k, v in data.items() if k != "plan"} | {"used": True},
                                            ensure_ascii=False, indent=1), encoding="utf-8")
        except OSError as e:
            log.warning("Bekletilen senaryo kaydı güncellenemedi: %s", e)
