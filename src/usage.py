"""Yapay zekâ haklarının sayacı: hangi modelden bugün kaç istek gitti (25.12.2026).

Google ücretsiz anahtarın kalan hakkını dışarıya vermiyor; bu yüzden bot kendi isteklerini sayar ve data/usage.json'a
yazar. Kanal sahibinin paneli dosyayı okuyup kalan hakkı bar olarak gösterir. Yalnızca sayar: hiçbir kararı, modeli ya
da sırayı değiştirmez, hata verirse sessizce geçer.

Günler servisin kendi saatine göredir, çünkü hak o saatte yenilenir:
  * Gemini: Pasifik saatiyle gün (Berlin 09:00'da değişir)
  * Cloudflare: UTC günü (Berlin'de kışın 01:00)
  * Google ses: Pasifik saatiyle ay (karakter sayısı)

data/usage.json: {"updated": …, "days": {"2026-12-25": {"gemini-4-helium": {"n": 12, "fail": 2, "tok": 34500}}},
"utc_days": {…}, "months": {"2026-12": {"google-tts": {"n": 91000}}}}. "out": o hakkın bittiğini servisin söylediği an.
Depo herkese açık: dosyada yalnızca model adı ve sayılar bulunur.

Yazma yalnızca USAGE_LOG=1 iken açıktır (üretim ve kapak workflow'ları); kontroller ve yerel denemeler dosyaya dokunmaz.
"""
from __future__ import annotations

import atexit
import json
import logging
import os
import threading
import time
from datetime import datetime, timezone
from zoneinfo import ZoneInfo

from src import config

log = logging.getLogger("makrokontext.usage")

PACIFIC = ZoneInfo("America/Los_Angeles")
KEEP = {"days": 21, "utc_days": 21, "months": 4}
WRITE_EVERY_S = 20                # çalışma yarıda kesilse de (timeout) en çok bu kadarlık sayım kaybolur
CLOUDFLARE, TTS = "cloudflare-flux", "google-tts"

_lock = threading.Lock()
_pending: list[tuple[str, str, str, dict]] = []
_last_write = 0.0


def _file():
    return config.DATA_DIR / "usage.json"


def enabled() -> bool:
    return os.environ.get("USAGE_LOG", "") == "1"


def _period(name: str, now: datetime) -> tuple[str, str]:
    if name == CLOUDFLARE:
        return "utc_days", now.astimezone(timezone.utc).strftime("%Y-%m-%d")
    if name == TTS:
        return "months", now.astimezone(PACIFIC).strftime("%Y-%m")
    return "days", now.astimezone(PACIFIC).strftime("%Y-%m-%d")


def count(name: str, n: int = 1, *, ok: bool = True, tokens: int = 0, out: bool = False) -> None:
    """n istek (ses için karakter) ekler. out: servis "günlük hak bitti" dedi. Hata yükseltmez."""
    if not enabled():
        return
    try:
        now = datetime.now(timezone.utc)
        add = {"n": int(n), "fail": 0 if ok else int(n), "tok": int(tokens or 0)}
        if out:
            add["out"] = now.isoformat(timespec="minutes")
        with _lock:
            _pending.append((*_period(name, now), name, add))
            if time.monotonic() - _last_write >= WRITE_EVERY_S:
                _flush()
    except Exception as e:  # noqa: BLE001 - sayaç üretimi asla durdurmaz
        log.warning("Hak sayacı yazılamadı: %s", e)


def flush() -> None:
    try:
        with _lock:
            _flush()
    except Exception as e:  # noqa: BLE001
        log.warning("Hak sayacı yazılamadı: %s", e)


def _flush() -> None:
    global _last_write
    if not _pending:
        return
    path = _file()
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(data, dict):
            data = {}
    except (OSError, ValueError):
        data = {}
    for group, key, name, add in _pending:
        row = data.setdefault(group, {}).setdefault(key, {}).setdefault(name, {})
        for k, v in add.items():
            if k == "out":
                row["out"] = v
            elif v:
                row[k] = row.get(k, 0) + v
    for group, keep in KEEP.items():
        for old in sorted(data.get(group, {}))[:-keep]:
            del data[group][old]
    data["updated"] = datetime.now(timezone.utc).isoformat(timespec="minutes")
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=1, sort_keys=True), encoding="utf-8")
    tmp.replace(path)
    _pending.clear()
    _last_write = time.monotonic()


atexit.register(flush)
