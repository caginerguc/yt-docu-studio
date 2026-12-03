"""Takılma teşhisi: HANG_DUMP_S boyunca hiç log yazılmazsa bütün iş parçacıklarının yığını loga basılır.

27.11 ve 29.11'deki iki çalışma saatlerce tek satır yazmadan iş süresini doldurdu; nerede beklediği ancak sonradan
tahmin edilebildi. Artık sessizlik başladıktan HANG_DUMP_S sonra yığın dökümü kayıtta görünür (her sessizlikte bir kez).
"""
from __future__ import annotations

import faulthandler
import logging
import sys
import threading
import time


class _Beat(logging.Handler):
    def __init__(self) -> None:
        super().__init__()
        self.last = time.monotonic()

    def emit(self, record: logging.LogRecord) -> None:
        self.last = time.monotonic()


def start(seconds: float, poll_s: float = 30.0) -> threading.Thread | None:
    if seconds <= 0:
        return None
    beat = _Beat()
    logging.getLogger().addHandler(beat)

    def watch() -> None:
        dumped_for = None
        while True:
            time.sleep(poll_s)
            last = beat.last
            idle = time.monotonic() - last
            if idle >= seconds and dumped_for != last:
                dumped_for = last
                sys.stderr.write(f"\n=== {idle / 60:.0f} dakikadır log yok; iş parçacıklarının yığını: ===\n")
                faulthandler.dump_traceback(file=sys.stderr, all_threads=True)
                sys.stderr.flush()

    t = threading.Thread(target=watch, name="hang-watchdog", daemon=True)
    t.start()
    return t
