"""Vor der Realität — uçtan uca otonom belgesel hattı.

  1 Araştırma (kaynak doğrulamalı dossier)
  2 Senaryo + kesit planı + SEO
  3 Medya (anlatım sesi + arşiv/stok/AI görüntü)
  4 Kapak
  5 Render (FFmpeg)
  6 YouTube yükleme (video + kapak + altyazı) ve konu hafızası

Örnekler:
  python main.py --lang de                       # tam çalıştırma, gizlilik UPLOAD_PRIVACY (varsayılan public)
  python main.py --lang de --privacy unlisted
  python main.py --dry-run                       # her şeyi üret, YouTube'a yükleme
  python main.py --plan output/plan.json         # araştırma+senaryoyu atla, var olan planla devam et
  python main.py --script-only                   # yalnızca senaryoyu yaz ve sonraki üretim günü için sakla
"""
from __future__ import annotations

import argparse
import json
import logging
import re
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

from src import config, health, held, history, packaging
from src.archives import strip_tracking_text

log = logging.getLogger("makrokontext.main")

_MUSIC_LABEL = {"de": "Musik", "en": "Music", "tr": "Müzik"}


def music_credits(paths: list[Path], lang: str) -> str:
    """assets/music/classical_by/Eser__Sanatçı.mp3 -> atıf satırı (CC BY zorunluluğu)."""
    lines = []
    for p in dict.fromkeys(paths):          # aynı parça birden çok kez çalınabilir
        if p.parent.name != "classical_by":
            continue
        work, _, artist = p.stem.partition("__")
        work = work.replace("_", " ").replace("-", " ").strip()
        artist = artist.replace("_", " ").strip() or "unbekannt"
        lines.append(f"- {work} – {artist} (CC BY)")
    return f"{_MUSIC_LABEL.get(lang, 'Music')}:\n" + "\n".join(lines) if lines else ""


_IMAGE_LABEL = {"de": "Bildnachweise (CC BY, für das Video zugeschnitten und farblich bearbeitet)",
                "en": "Image credits (CC BY, cropped and colour-graded for this video)",
                "tr": "Görsel kaynakları (CC BY, video için kırpıldı ve renk ayarı yapıldı)"}
_LICENSE_LABEL = {"de": "Lizenztexte", "en": "License texts", "tr": "Lisans metinleri"}
_SHORT_IMAGE_NOTE = {"de": "Bildnachweise (CC BY): in der Beschreibung der Dokumentation.",
                     "en": "Image credits (CC BY): see the description of the documentary.",
                     "tr": "Görsel kaynakları (CC BY): belgeselin açıklamasında."}
DESCRIPTION_MAX = 4900                 # youtube_uploader açıklamayı bu uzunlukta keser


def cc_by_credits() -> list[dict]:
    """Medya adımının kullandığı CC BY görseller (output/credits.json)."""
    try:
        items = json.loads((config.OUTPUT_DIR / "credits.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    return [c for c in items if isinstance(c, dict) and str(c.get("license", "")).startswith("CC BY")]


def image_credits(lang: str, budget: int) -> str:
    """CC BY görsellerin atfı: eser, yazar, lisans, bağlantı; lisans metinlerinin adresi bir kez. Bütçeye sığmazsa
    eser adları çıkarılır (yazar, lisans ve bağlantı CC BY için yeterli)."""
    from src.archives import cc_by, plain

    cc = cc_by_credits()
    if not cc:
        return ""
    # lisans başına tek adres (Wikimedia adresi '/' olmadan da yazabiliyor): adından kurulan resmî adres
    licenses = dict(sorted({(c["license"], cc_by(c["license"])[1] or c.get("license_url", "")) for c in cc}))
    licenses = {k: v for k, v in licenses.items() if v}
    tail = (f"\n{_LICENSE_LABEL.get(lang, 'License texts')}: " + " · ".join(f"{k} {v}" for k, v in licenses.items())
            if licenses else "")
    text = ""
    for with_title in (True, False):
        lines = []
        for c in cc:
            title = c.get("title", "")
            if c.get("kind") == "wikimedia":               # 'File:Glienicker Brücke 1962.jpg' -> eser adı
                title = re.sub(r"^(File|Datei):", "", title).rsplit(".", 1)[0]
            title = plain(title.replace("_", " "), 50)
            head = f"„{title}“ – " if with_title and title else ""
            lines.append(f"- {head}{plain(c.get('author', ''), 50) or 'unbekannt'}, {c['license']}: {c.get('url', '')}")
        text = f"{_IMAGE_LABEL.get(lang, _IMAGE_LABEL['en'])}:\n" + "\n".join(lines) + tail
        if len(text) <= budget:
            return text
    log.warning("Görsel atıfları açıklamaya sığmıyor (%d > %d karakter); açıklama sonunda kesilebilir.", len(text),
                budget)
    return text


_SHORT_LINK = {"de": "Die ganze Dokumentation", "en": "Full documentary", "tr": "Belgeselin tamamı"}


def produce_short(plan, renderer, long_video_id: str | None, schedule: bool = True) -> None:
    """Dikey fragmanı üretir; belgesel yüklendiyse Short'u zamanlanmış olarak (ertesi gün) yükler.
    schedule=False (belgesel kalite kapısına takıldı): Short yayın tarihi almadan private kalır.
    Buradaki hiçbir hata belgeseli etkilemez: yalnızca uyarı yazılır."""
    if not config.SHORTS_ENABLED:
        return
    try:
        from src.short_renderer import render_short
        path, short = render_short(plan, renderer)
        if path is None:
            return
        if not long_video_id:
            log.info("Short hazır, yüklenmedi (dry-run): %s", path)
            return
        from src.agents_editorial import _DISCLOSURE
        from src.youtube_uploader import VideoMeta, YouTubeUploader
        publish_at, local = config.shorts_publish_at() if schedule else (None, "")
        lang = plan.language.lower()
        hashtags = " ".join(["#Shorts", *plan.seo.hashtags[:2]])
        # Short belgeselin görüntüsünden kesilir: CC BY görseller onda da olabilir, atıf belgeselin açıklamasında
        credit_note = f"\n{_SHORT_IMAGE_NOTE.get(lang, _SHORT_IMAGE_NOTE['en'])}" if cc_by_credits() else ""
        description = (f"{short.hook_text}\n\n{_SHORT_LINK.get(lang, _SHORT_LINK['en'])}: „{plan.seo.title}“\n"
                       f"https://youtu.be/{long_video_id}{credit_note}\n\n{_DISCLOSURE.get(lang, _DISCLOSURE['en'])}"
                       f"\n\n{hashtags}")
        up = YouTubeUploader()
        sid = up.upload_video(path, VideoMeta(f"{short.title} #Shorts"[:100], description,
                                              [*plan.seo.tags[:10], "Shorts"], plan.language, "private",
                                              publish_at=publish_at))
        short_thumb = config.OUTPUT_DIR / "short_thumb.jpg"
        thumb_ok = None
        if config.SHORT_THUMB and short_thumb.exists():
            # Shorts'ta API ile kapak her yüzeyde gösterilmeyebilir; reddedilirse YouTube kendi karesini kullanır
            thumb_ok = up.set_thumbnail(sid, short_thumb)
            if not thumb_ok:
                log.warning("Short kapağı yüklenemedi; YouTube kendi seçtiği kareyi gösterir (Short açılışı yine kapak "
                            "görseliyle).")
        history.set_status(plan.topic_id, "uploaded", short_video_id=sid, short_publish_at=publish_at,
                           **({"short_thumb": thumb_ok} if thumb_ok is not None else {}))
        if not schedule:
            log.warning("Short yüklendi ama PRIVATE ve yayın tarihsiz (belgesel public değil): https://youtu.be/%s",
                        sid)
            return
        log.info("Short yüklendi: https://youtu.be/%s, %s (%s) itibarıyla yayında olacak. YouTube Studio'da "
                 "Short'un 'İlgili video' alanına belgeseli seçmeyi unutma%s.", sid, local, config.PUBLISH_TZ,
                 " (Short'un sonundaki 'verlinktes Video' yazısı bu bağlantıyı gösteriyor)" if config.SHORT_END_TEXT
                 else "")
    except Exception as e:
        log.warning("Short üretilemedi veya yüklenemedi (belgesel etkilenmedi): %s", e)


def quality_gate(plan, media_report: dict) -> list[str]:
    """Herkese açık yayını engelleyen nedenler (boşsa video yayına hazır)."""
    reasons = []
    overall = plan.critique.get("overall")
    if isinstance(overall, (int, float)) and overall < config.PUBLIC_MIN_SCORE:
        reasons.append(f"eleştirmen puanı {overall} < {config.PUBLIC_MIN_SCORE}")
    fc = plan.critique.get("factcheck") or {}
    if fc.get("llm_check") not in (None, "ok"):
        reasons.append(f"LLM olgu denetimi çalışmadı ({fc.get('llm_check')})")
    weak = media_report.get("reused_or_blank_share", 0)
    if weak > config.PUBLIC_MAX_WEAK_VISUALS:
        reasons.append(f"tekrar/boş kesit payı %{round(weak * 100)} > %{round(config.PUBLIC_MAX_WEAK_VISUALS * 100)}")
    ai = media_report.get("ai_share", 0)
    if ai > config.PUBLIC_MAX_AI_SHARE:
        reasons.append(f"yapay zekâ görseli payı %{round(ai * 100)} > %{round(config.PUBLIC_MAX_AI_SHARE * 100)} "
                       f"(stok/arşiv sağlayıcıları: Pexels {media_report.get('pexels', '?')})")
    style = plan.critique.get("style_errors") or []
    if style:
        reasons.append("Stilbuch: " + "; ".join(str(x) for x in style)[:300])
    return reasons


def video_length(plan, renderer, video: Path) -> dict:
    """Bitmiş videonun süresi loga yazılır; ölçüm konu hafızasına girer (kelime hedefi bundan kalibre edilir:
    history.video_wpm, history.writer_yield). Alt sınırın altındaysa Actions özetinde uyarı."""
    from src.video_renderer import probe_duration
    try:
        total = probe_duration(video)
    except Exception as e:  # noqa: BLE001 - ölçüm yüklemeyi durdurmaz
        log.warning("Video süresi ölçülemedi: %s", e)
        total = renderer.duration + (config.OUTRO_LEN_S if config.OUTRO_ENABLED else 0.0)
    main_s = max(0.0, renderer.duration - getattr(renderer, "pad_s", 0.0))
    m, s = divmod(round(total), 60)
    lm, ls = divmod(config.MIN_TOTAL_S, 60)
    if total < config.MIN_TOTAL_S:
        log.warning("Video süresi %d:%02d, alt sınır %d:%02d (kapanış dahil).", m, s, lm, ls)
        print(f"::warning title=Video kısa::{m}:{s:02d} < {lm}:{ls:02d} ({plan.word_count} kelime)", flush=True)
    else:
        log.info("Video süresi %d:%02d (kapanış dahil; alt sınır %d:%02d, %d kelime).", m, s, lm, ls,
                 plan.word_count)
    return {"words": plan.word_count, "word_budget": plan.target_words, "main_s": round(main_s, 1),
            "total_s": round(total, 1)}


def opening_text(renderer) -> list[str]:
    """Belgeselin ilk OPENING_TEXT_S saniyesinin metni ("0:26 Doch eine einzelne ..."; dakika:saniye cümlenin videoda
    başladığı an). Konu hafızasında kalır: izlenme grafiğinin düştüğü yerde ne söylendiği görülebilsin (çalışmanın ekleri
    7 gün sonra silinir). Hazırlanamazsa boş liste, yükleme sürer."""
    try:
        return [f"{int(tm.speech_start) // 60}:{int(tm.speech_start) % 60:02d} {' '.join(tm.sentence.text.split())}"
                for tm in renderer.timings if tm.speech_start < config.OPENING_TEXT_S and tm.sentence.text.strip()]
    except Exception as e:  # noqa: BLE001 - yalnızca kayıt, yüklemeyi durdurmaz
        log.warning("Açılış metni hafızaya hazırlanamadı: %s", e)
        return []


def hold_reasons(plan) -> list[str]:
    """Senaryo zayıf mı? (boşsa yayına uygun) Zamanlanmış çalışmada, günün son saati değilse video üretilmez."""
    reasons = []
    overall = plan.critique.get("overall")
    if isinstance(overall, (int, float)) and overall < config.HOLD_MIN_SCORE:
        reasons.append(f"eleştirmen puanı {overall} < {config.HOLD_MIN_SCORE}")
    weak = [m for m in (plan.critique.get("writer") or {}) if m in config.WEAK_WRITERS]
    if weak:
        reasons.append(f"senaryonun bir kısmını son çare yazar yazdı ({', '.join(weak)})")
    empty = held.open_claims(plan)
    if empty > config.OPEN_CLAIMS_MAX:
        reasons.append(f"'bilinmiyor' diyen dayanaksız cümle {empty} > {config.OPEN_CLAIMS_MAX}")
    return reasons


def is_last_slot(now: datetime | None = None) -> bool:
    """Günün son zamanlanmış saati mi? (GitHub gecikmesiyle son saatten sonra başlayan her çalışma da sayılır)"""
    now = now or datetime.now(timezone.utc)
    local = now.astimezone(ZoneInfo(config.PUBLISH_TZ))
    if local.hour < config.NIGHT_END_HOUR:       # 00:30: üretim gününün ilk saati; başka gecede gecikmiş son saat
        return local.weekday() not in config.PRODUCTION_WEEKDAYS
    return now.hour >= config.LAST_SLOT_UTC_HOUR


def is_production_time(now: datetime | None = None) -> bool:
    """Üretim günü mü (Berlin)? Ertesi sabaha kadar (NIGHT_END_HOUR) başlayan çalışma o günün gecikmiş saatidir."""
    local = (now or datetime.now(timezone.utc)).astimezone(ZoneInfo(config.PUBLISH_TZ))
    late = local.hour < config.NIGHT_END_HOUR and (local.weekday() - 1) % 7 in config.PRODUCTION_WEEKDAYS
    return local.weekday() in config.PRODUCTION_WEEKDAYS or late


def write_or_resume(llm, writer, lang: str, research, topic_id: str = ""):
    """Senaryoyu yazar ve her biten adımı (araştırma, plan, bölüm) saklar; yarım kalmış kayıt varsa oradan sürer.
    research: araştırma dosyasını hazırlayan işlev (yarım kayıt yoksa çağrılır). Döner: (plan, araştırma dosyası)."""
    from src.agents_editorial import EditorialCrew

    got = held.load_draft(lang, topic_id)
    if got:
        dossier, state = got
        log.info("Yarım kalan senaryo bulundu, araştırma yeniden yapılmıyor: %s (%d olgu).",
                 dossier.candidate.topic_id, len(dossier.facts))
    else:
        dossier, state = research(), None
        held.save_draft(lang, dossier)
    plan = EditorialCrew(writer, lang, judge=llm).produce(dossier, draft=state,
                                                          save=lambda s: held.save_draft(lang, dossier, s))
    held.drop_draft()
    return plan, dossier


def write_script(lang: str, resume: bool = False):
    """Araştırma + senaryo (yaklaşık 30 istek). Döner: (plan, araştırma dosyası). resume: zamanlanmış çalışma; biten
    adımlar saklanır, yarım kalan senaryodan devam edilir. Elle başlatılan çalışma o kayda dokunmaz."""
    from src.agent_researcher import ResearchAgent
    from src.agents_editorial import EditorialCrew
    from src.llm import LLM
    from src.llm_writer import WriterChain

    llm = LLM()                            # araştırma, eleştirmen ve yardımcı işler: model işin etiketinden seçilir
    writer = WriterChain()                 # senaryo: kendi kotası olan yazar modelleri
    log.info("Yazar: %s", writer.describe())
    agent = ResearchAgent(llm, lang)
    if resume:
        plan, dossier = write_or_resume(llm, writer, lang, agent.run)
    else:
        dossier = agent.run()
        plan = EditorialCrew(writer, lang, judge=llm).produce(dossier)
    plan.save()
    log.info("Plan: '%s' — %d kelime, ~%.1f dk, %d kesit", plan.seo.title, plan.word_count, plan.est_minutes,
             plan.shot_count())
    return plan, dossier


def can_repair(h: held.Held) -> bool:
    return h.dossier is not None and h.repairs < config.HELD_MAX_REPAIRS


def needs_repair(h: held.Held) -> bool:
    """Senaryo zayıf ya da olgularını güçlü bir model kaynağın tamamından çıkarmamış (Dossier.audited). İkincisi
    yalnızca yeniden yazma nedenidir: tek başına videoyu bekletmez."""
    return bool(hold_reasons(h.plan)) or (h.dossier is not None and not h.dossier.audited)


def rebuild_script(h: held.Held, lang: str):
    """Olgularını güçlü bir modelin kaynağın tamamından çıkarmadığı senaryo: AYNI konu baştan araştırılır ve yazılır
    (~30 istek). Cümle onarımı böyle bir metni düzeltmiyor: temeli eksik (22.12.2026 denemesi, puan 6 -> 4).
    Döner: (plan, araştırma dosyası). Güçlü model yine yanıt vermezse hata yükselir."""
    from src.agent_researcher import ResearchAgent
    from src.llm import LLM
    from src.llm_writer import WriterChain

    llm = LLM()

    def research():
        log.info("Olgular hiç denetlenmemiş: aynı konu tam kaynakla baştan araştırılıyor: %s", h.plan.topic_id)
        dossier = ResearchAgent(llm, lang).build_dossier(h.dossier.candidate, strong_only=True)
        if dossier is None:
            raise RuntimeError("aynı konu için yeterli kaynak ya da olgu alınamadı")
        dossier.save()
        return dossier

    return write_or_resume(llm, WriterChain(), lang, research, h.plan.topic_id)


def repair_script(h: held.Held, lang: str) -> None:
    """Saklanan senaryoyu düzeltir, iyisini saklar: olguları denetlenmemişse aynı konu baştan yazılır, yoksa zayıf
    cümleleri onarılır. Çalışmazsa eski metin kalır (üretim durmaz). Yapılamayan yeniden yazım onarım hakkından
    düşmez: güçlü modeller yoğunsa günün sonraki saatinde biten bölümlerden devam edilir."""
    from src.agents_editorial import EditorialCrew
    from src.llm import LLM
    from src.llm_writer import WriterChain

    log.info("Aynı senaryo onarılıyor (%d/%d): %s", h.repairs + 1, config.HELD_MAX_REPAIRS, held.describe(h.plan))
    rebuild = not h.dossier.audited
    try:
        if rebuild:
            plan, dossier = rebuild_script(h, lang)
            if held.better(h.plan, plan) is plan:
                h.plan, h.dossier = plan, dossier
        else:
            h.plan = held.better(h.plan, EditorialCrew(WriterChain(), lang, judge=LLM()).repair(h.plan, h.dossier))
        h.repairs += 1
    except Exception as e:  # noqa: BLE001 - onarım isteğe bağlı: eldeki senaryo kullanılabilir
        log.warning("%s yapılamadı, eldeki senaryo kalıyor: %s", "Yeniden yazım" if rebuild else "Onarım", e)
        h.repairs += not rebuild
    held.save(h.plan, h.dossier, repairs=h.repairs, failures=h.failures, reason="; ".join(hold_reasons(h.plan)))


def post_pending_comments(lang: str) -> None:
    """Gece yüklenen belgeselin tartışma sorusu: gizli videoya yorum yazılamadığı için, video yayına girdikten sonraki
    ilk zamanlanmış çalışmada yazılır. Hata üretimi etkilemez; 3 günden eski videoda denenmez."""
    try:
        oldest = (config.now_local() - timedelta(days=3)).isoformat()
        for it in history.load():
            text = it.get("pending_comment")
            if (not text or not it.get("video_id") or it.get("language", lang) != lang or not history.is_public(it)
                    or str(it.get("date", "")) < oldest):
                continue
            from src.youtube_uploader import YouTubeUploader
            comment_id = YouTubeUploader().post_comment(it["video_id"], text)
            if comment_id:
                history.set_status(it["topic_id"], it["status"], comment_id=comment_id, pending_comment=None)
    except Exception as e:  # noqa: BLE001 - yorum isteğe bağlı
        log.warning("Bekleyen yorum yazılamadı: %s", e)


def prewrite(lang: str) -> int:
    """Üretimden bir gün önce (Salı, Cumartesi): senaryoyu yazar ve saklar. Hazır senaryo varsa yenisi yazılmaz."""
    h = held.load(lang)
    if h is None:
        plan, dossier = write_script(lang, resume=True)
        held.save(plan, dossier, reason="; ".join(hold_reasons(plan)))
        history.set_status(plan.topic_id, "held", hold_reason="önceden yazıldı, üretim gününü bekliyor")
    elif needs_repair(h) and can_repair(h) and h.day != config.today_local_str():
        repair_script(h, lang)             # önceki üretim gününden kalan zayıf senaryo: bugünün kotasıyla onarılır
    else:
        log.info("Hazır senaryo var, yenisi yazılmadı: %s", held.describe(h.plan))
    health.record_run("scripted")
    return 0


def scheduled_script(lang: str):
    """Zamanlanmış çalışmanın senaryosu: hazır olan, yoksa yeni yazılan. Zayıfsa AYNI senaryo onarılır; hâlâ zayıfsa,
    onarım hakkı varsa ve günün son saati değilse sonraki saate bekletilir (None döner)."""
    h = held.load(lang)
    if h is None:
        plan, dossier = write_script(lang, resume=True)
        h = held.Held(plan, dossier)
        # hemen saklanır: üretim yarıda kalırsa yeniden deneme senaryoyu baştan yazmaz
        held.save(plan, dossier, reason="; ".join(hold_reasons(plan)))
    else:
        log.info("Hazır senaryo kullanılıyor (%s): %s", h.day, held.describe(h.plan))
        if needs_repair(h) and can_repair(h):
            repair_script(h, lang)
        h.plan.save()                      # output/plan.json = kullanılan plan (kayıtlar ve plan_run için)
    weak = "; ".join(hold_reasons(h.plan))
    if weak and can_repair(h) and not is_last_slot():
        history.set_status(h.plan.topic_id, "held", hold_reason=weak)
        log.warning("Senaryo zayıf, video üretilmedi; günün sonraki saatinde aynı senaryo onarılacak: %s", weak)
        health.record_run("held", topic_id=h.plan.topic_id, reason=weak)
        return None
    if weak:
        log.warning("Senaryo zayıf ama %s: yayınlanıyor (%s).",
                    "günün son saati" if can_repair(h) else "onarım hakkı kalmadı", weak)
    return h.plan


def main() -> int:
    ap = argparse.ArgumentParser(description="Vor der Realität otonom belgesel stüdyosu")
    ap.add_argument("--lang", default=config.DEFAULT_LANG, type=str.lower, choices=sorted(config.LANGS))
    ap.add_argument("--privacy", default=config.UPLOAD_PRIVACY, type=str.lower,
                    choices=["private", "unlisted", "public"])
    ap.add_argument("--dry-run", action="store_true", help="YouTube'a yükleme yapma")
    ap.add_argument("--skip-if-done", action="store_true",
                    help=f"bugün veya son {config.SKIP_WINDOW_H} saatte bu dilde video yüklendiyse çık")
    ap.add_argument("--plan", default=None, help="var olan plan.json ile devam et (1-2. aşamayı atla)")
    ap.add_argument("--scheduled", action="store_true",
                    help="zamanlanmış üretim: hazır senaryoyu kullan, zayıfsa onar ya da sonraki saate beklet")
    ap.add_argument("--production-days-only", action="store_true",
                    help="üretim günü değilse video üretmeden çık (dış zamanlayıcının yanlış günde başlattığı çalışma)")
    ap.add_argument("--script-only", action="store_true",
                    help="yalnızca araştırma + senaryo; sonraki üretim günü için saklanır, video üretilmez")
    args = ap.parse_args()

    config.ensure_dirs()
    config.setup_logging()
    from src import watchdog
    watchdog.start(config.HANG_DUMP_S)
    upload = config.UPLOAD_ENABLED and not args.dry_run and not args.script_only

    errors, warnings = config.validate(upload=upload)
    for w in warnings:
        log.warning("Uyarı: %s", w)
    if errors:
        for e in errors:
            log.error("Kritik: %s", e)
        health.record_run("failed", reason="yapılandırma hatası (eksik anahtar ya da ayar)")
        return 2
    if args.script_only:
        try:
            return prewrite(args.lang)
        except Exception as e:
            log.exception("Senaryo önceden yazılamadı: %s", e)
            health.record_run("script_failed")      # üretim günü senaryo o çalışmada yazılır: alarm sayılmaz
            return 1
    # deneme (dry-run) hiçbir şey yüklemez: yeni yayınlanan video onu engellemez
    if upload and args.skip_if_done and (history.is_done_today(args.lang)
                                         or history.is_done_recently(config.SKIP_WINDOW_H, args.lang)):
        log.info("Bugün / son %d saatte %s dilinde zaten video yüklendi; çıkılıyor.", config.SKIP_WINDOW_H, args.lang)
        if config.POST_DISCUSSION_COMMENT:
            post_pending_comments(args.lang)
        health.record_run("skipped", reason="video zaten yüklendi")
        return 0
    if upload and args.production_days_only and not is_production_time():
        log.warning("Bugün üretim günü değil; video üretilmedi. Bilerek başlatmak için: takvim_disi=true.")
        print("::notice title=Üretim günü değil::Video üretilmedi. Bilerek başlatmak için takvim_disi=true.", flush=True)
        health.record_run("skipped", reason="üretim günü değil")
        return 0
    if upload:   # token/kanal sorunu 30 dk üretimden sonra değil, en başta yakalansın
        from src.youtube_check import preflight
        problem = preflight()
        if problem:
            log.error("Kritik: YouTube yüklemesi yapılamaz, üretim başlatılmadı: %s", problem)
            health.record_run("failed", reason="YouTube ön kontrolü başarısız (token ya da kanal)")
            return 2
        log.info("YouTube ön kontrolü tamam (token ve kanal).")

    t0 = time.monotonic()
    plan = None
    uploaded = False
    try:
        from src.agents_editorial import build_description
        from src.plan import ProductionPlan

        # 1-2) Araştırma + senaryo
        if args.plan:
            plan = ProductionPlan.load(Path(args.plan))
            log.info("Var olan plan kullanılıyor: %s", plan.working_title)
        else:
            log.info("=== Vor der Realität başladı (dil: %s, gizlilik: %s) ===", args.lang, args.privacy)
            # Hazır senaryo ve kalite bekletmesi yalnızca zamanlanmış çalışmada (src/held.py); elle başlatılan
            # çalışma her zaman yeni senaryo yazar ve yayınlar.
            if upload and args.scheduled and config.HOLD_ENABLED:
                plan = scheduled_script(args.lang)
                if plan is None:
                    return 0
            else:
                plan, _ = write_script(args.lang)

        if not plan.case_no:                 # açılış kartı "AKTE 010": kanalın kaçıncı videosu
            plan.case_no = history.next_case_no(plan.topic_id)
            plan.save()

        # 3) Medya
        from src.media_generator import MediaGenerator
        media = MediaGenerator(plan)
        media.run()
        media_report = media.report()

        # 4) Kapak
        from src.thumbnail import build_thumbnails
        thumb: Path | None = None
        bg = config.SCENES_DIR / "thumb_bg.jpg"
        # Yapay zekâ kapağı (src/ai_cover.py): olayın kendi yeri ya da nesnesi (yöntem 3); gerçek görsel yalnızca ilgi
        # çekiciyse yeniden çizilir (yöntem 2, COVER_OWN_FIRST). Yalnızca kapak dosyaları.
        # thumb_bg.jpg videonun açılış kesitinde gerçek arşiv olarak kalır. Olmazsa kapak eskisi gibi thumb_bg'den.
        cover_method = "arşiv" if bg.exists() else ""
        if config.COVER_AI:
            try:
                from src import ai_cover
                ai = ai_cover.make_for_plan(plan, media.origins,
                                            vertical=config.SHORTS_ENABLED and config.SHORT_THUMB)
                if ai.h is not None:
                    bg, cover_method = ai.h, f"yz{ai.method['h']}"
            except Exception as e:  # noqa: BLE001 - yapay zekâ kapağı üretimi hiçbir zaman durdurmaz
                log.warning("Yapay zekâ kapağı hazırlanamadı, kapak arşiv görselinden: %s", e)
        if bg.exists():
            # kapak yazısının altında açılış kartının yılı; etikette dosya numarası (src/packaging.py)
            year, tag = packaging.thumb_year_tag(plan.seo.thumbnail_tag, plan.case_year, plan.case_no,
                                                plan.seo.title)
            if not config.THUMB_PORTRAIT:
                year, tag = "", plan.seo.thumbnail_tag
            thumbs = build_thumbnails(bg, plan.seo.thumbnail_text, tag or None, year=year or None,
                                      ai=cover_method.startswith("yz"))
            thumb = thumbs[0] if thumbs else None

        # 5) Render
        from src.video_renderer import VideoRenderer
        renderer = VideoRenderer(plan)
        video = renderer.render()

        # 5b) Kapanış animasyonu (YouTube bitiş ekranı, 20 sn): yalnızca uzun belgeselin sonuna; Short ayrı
        # kesitten (video_only.mp4) üretildiği için ona eklenmez. Süre tutmazsa aşağıda yükleme yapılmaz.
        outro_problem = ""
        if config.OUTRO_ENABLED:
            from src.outro import attach_outro
            video, outro_problem = attach_outro(video, plan.case_no, config.AUDIO_DIR / "outro_line.mp3")
        length = video_length(plan, renderer, video)
        opening = opening_text(renderer)

        # Açıklama: giriş + bölümler + ilgili belgeseller + kaynaklar + (CC BY müzik atfı) + yapay zekâ beyanı +
        # hashtag. İlgili belgeseller YouTube'dan okunur (yalnızca okuma), olmazsa hafıza ve analitik dosyasından.
        starts = [t for t, _ in renderer.chapters]
        try:
            related = packaging.related_block(plan)
        except Exception as e:  # noqa: BLE001 - ilgili videolar yüklemeyi durdurmaz
            log.warning("İlgili belgeseller eklenemedi: %s", e)
            related = ""
        if related:
            log.info("Açıklamaya ilgili belgeseller eklendi:\n%s", related)
        description = build_description(plan, starts if renderer.chapters_path.read_text().strip() else None,
                                        related)
        credits = music_credits(renderer.music_paths, plan.language)
        if credits:
            description = description + "\n\n" + credits
        images = image_credits(plan.language, DESCRIPTION_MAX - len(description) - 2)
        if images:
            description = description + "\n\n" + images
            log.info("Açıklamaya %d CC BY görsel atfı yazıldı (%d karakter).", len(cc_by_credits()), len(images))
        description = strip_tracking_text(description)       # bağlantılarda API anahtarı (utm_campaign) kalmasın
        meta = {"title": plan.seo.title, "description": description, "tags": plan.seo.tags,
                "video": str(video), "thumbnail": str(thumb) if thumb else None,
                "subtitles": str(renderer.srt_path), "privacy": args.privacy, "topic_id": plan.topic_id}
        config.METADATA_FILE.write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")

        # Outro kalite kapısı: son video = ana video + 20 sn tutmazsa (ya da outro eklenemediyse) yükleme yok
        if outro_problem:
            print(f"::error title=Outro kontrolü: video yüklenmedi::{outro_problem[:900]}", flush=True)
            if upload:
                log.error("Outro kontrolü geçmedi, video YÜKLENMEDİ: %s", outro_problem)
                history.set_status(plan.topic_id, "failed", error=f"outro: {outro_problem}"[:300])
                health.record_run("failed", topic_id=plan.topic_id,
                                  reason="kapanış (outro) kontrolü geçmedi, video yüklenmedi")
                return 2
            log.warning("Outro kontrolü geçmedi (dry-run, yükleme zaten yok): %s", outro_problem)

        # 6) Yükleme
        if not upload:
            # plan_run denemesi: yayınlanmış videonun kaydı (durum, süre ölçümü) deneme sonucuyla değişmez
            if not any(it.get("topic_id") == plan.topic_id and it.get("status") == "uploaded"
                       for it in history.load()):
                history.set_status(plan.topic_id, "produced", structure=plan.structure_variant, aphorism=plan.aphorism(),
                                   **length)
            health.record_run("produced", topic_id=plan.topic_id)
            log.info("Yükleme kapalı (dry-run). Video: %s", video)
            produce_short(plan, renderer, None)
        else:
            from src.youtube_uploader import VideoMeta, YouTubeUploader
            privacy = args.privacy
            gated = False
            if privacy == "public":
                reasons = quality_gate(plan, media_report)
                if reasons and not config.QUALITY_GATE:
                    log.warning("Kalite uyarısı (kapı kapalı, yine de public yükleniyor): %s", "; ".join(reasons))
                elif reasons:
                    privacy, gated = "private", True
                    log.warning("Kalite kapısı: video PRIVATE yükleniyor, elle inceleyip yayına alın. Nedenler: %s",
                                "; ".join(reasons))
                    # GitHub Actions özet sayfasında sarı uyarı kutusu olarak görünür
                    print(f"::warning title=Kalite kapısı: video private::{' | '.join(reasons)[:900]}", flush=True)
            # Gece biten zamanlanmış üretim gizli yüklenir, sabah kendiliğinden yayına girer (config.LONG_PUBLISH_TIME)
            publish_at, publish_local = ((config.long_publish_at() if args.scheduled and privacy == "public" else None)
                                         or (None, ""))
            up = YouTubeUploader()
            vid = up.upload_video(video, VideoMeta(plan.seo.title, description, plan.seo.tags, plan.language,
                                                   "private" if publish_at else privacy, publish_at=publish_at))
            if publish_at:
                log.info("Belgesel gizli yüklendi, %s (%s) itibarıyla kendiliğinden yayında olacak.", publish_local,
                         config.PUBLISH_TZ)
            actual_privacy = getattr(up, "last_privacy", privacy)
            # Yükleme hemen hafızaya yazılır: sonraki adımlardan biri takılır ya da hata verirse işin yeniden
            # denemesi (--skip-if-done) aynı konuyu ikinci kez yüklemesin (27.11'de video yüklendikten sonra takıldı)
            # date = yükleme anı: senaryo bir gün önce yazılmış olabilir, "bugün yüklendi mi" denetimi buna bakar
            history.set_status(plan.topic_id, "uploaded", video_id=vid, url=f"https://youtu.be/{vid}",
                               date=config.now_local().isoformat(timespec="seconds"),
                               title=plan.seo.title,
                               privacy=actual_privacy, requested_privacy=privacy, collection_id=plan.collection_id,
                               case_no=plan.case_no, structure=plan.structure_variant, aphorism=plan.aphorism(), **length,
                               **({"cover": cover_method} if cover_method and thumb else {}),
                               **({"publish_at": publish_at} if publish_at else {}),
                               **({"opening": opening} if opening else {}),
                               **({"gate_reasons": reasons} if gated else {}))
            uploaded = True
            held.release(plan.topic_id)      # saklanan senaryo kullanıldı
            # Sağlık alarmı (src/health.py): süre, son çare yazar payı, kalite kapısı
            health.record_run("uploaded", topic_id=plan.topic_id, video_id=vid,
                              problems=health.video_problems(length.get("total_s"), plan.critique.get("writer"),
                                                             gated))
            up.set_thumbnail(vid, thumb)
            up.add_captions(vid, renderer.srt_path, plan.language)
            up.add_to_collection_playlist(vid, plan.collection_id)
            if config.POST_DISCUSSION_COMMENT and plan.seo.discussion_question:
                if publish_at:         # gizli videoya yorum yazılamaz: günün sonraki çalışması yazar
                    history.set_status(plan.topic_id, "uploaded", pending_comment=plan.seo.discussion_question)
                elif actual_privacy == "public":
                    comment_id = up.post_comment(vid, plan.seo.discussion_question)
                    if comment_id:
                        history.set_status(plan.topic_id, "uploaded", comment_id=comment_id)
            meta["video_id"] = vid
            meta["privacy"] = actual_privacy
            config.METADATA_FILE.write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")
            # Belgesel public değilse (kalite kapısı ya da elle private/unlisted) Short da yayın tarihi almaz
            produce_short(plan, renderer, vid, schedule=not gated and (actual_privacy == "public" or bool(publish_at)))

        log.info("=== Tamamlandı: %.1f dk ===", (time.monotonic() - t0) / 60)
        return 0

    except Exception as e:
        log.exception("Üretim başarısız: %s", e)
        if plan is not None and uploaded:     # video yayında: "failed" yazılırsa yeniden deneme ikinci kez yükler
            history.set_status(plan.topic_id, "uploaded", post_upload_error=str(e)[:300])
            health.add_problem("yükleme sonrası adımlardan biri hata verdi (kapak, altyazı, liste ya da Short)")
        else:
            if plan is not None:
                history.set_status(plan.topic_id, "failed", error=str(e)[:300])
                held.note_failure(plan.topic_id)
            health.record_run("failed", topic_id=getattr(plan, "topic_id", ""), reason="üretim hatası")
        return 1


if __name__ == "__main__":
    sys.exit(main())
