"""Kontrollerin ortak kurulumu. Her kontrol dosyası önce bunu içe aktarır.

- Gizli anahtar gerekmez, internet kapalıdır: hiçbir kontrol yapay zekâ hakkı harcamaz, YouTube'a dokunmaz.
- Bütün yazma işleri geçici bir klasöre gider; deponun data/ ve output/ klasörleri değişmez.
"""

import atexit
import json
import os
import shutil
import socket
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA = Path(__file__).resolve().parent / "data"
sys.path.insert(0, str(ROOT))
os.environ["GEMINI_API_KEY"] = "x"
os.environ["IMAGE_CHECK"] = "1"


def _no_network(*args, **kwargs):
    raise OSError("Kontrollerde internet kapalı")


socket.socket.connect = _no_network
socket.getaddrinfo = _no_network

TMP = Path(tempfile.mkdtemp(prefix="kontrol_"))
atexit.register(shutil.rmtree, TMP, ignore_errors=True)

from src import config  # noqa: E402  (ortam yukarıda hazırlanır)

config.DATA_DIR = TMP / "data"
config.HISTORY_FILE = config.DATA_DIR / "history.json"
config.OUTPUT_DIR = TMP / "output"
config.SCENES_DIR = config.OUTPUT_DIR / "scenes"
config.CACHE_DIR = config.OUTPUT_DIR / "cache"
config.THUMB_DIR = config.OUTPUT_DIR / "thumbnails"
for _d in (config.DATA_DIR, config.SCENES_DIR, config.CACHE_DIR, config.THUMB_DIR):
    _d.mkdir(parents=True, exist_ok=True)

_count = 0


def ok(passed, what: str) -> None:
    """Bir kontrol: tutmazsa ne beklendiğini yazar ve dosyayı durdurur."""
    global _count
    _count += 1
    print(("ok    " if passed else "HATA  ") + what)
    if not passed:
        sys.exit(1)


def done() -> None:
    print(f"{_count} kontrol geçti")


def load_json(name: str):
    return json.loads((DATA / name).read_text(encoding="utf-8"))


def load_plan():
    """Yayınlanmış Gundremmingen belgeselinin planı (çalışma #91)."""
    from src.plan import ProductionPlan

    return ProductionPlan.model_validate(load_json("plan.json"))


class FakeJudge:
    """Sırayla verilen cevapları şemaya ve doğrulamaya sokan sahte model; geri göndermeler `asks` listesinde."""

    def __init__(self, outs, question=(), truth=()):
        self.outs, self.asks, self.prompt = outs, [], ""
        self.truth, self.checked = truth, []
        self.question = question  # Short'un soru denetimine (Flash-Lite) verilecek cevaplar; boşsa denetim yapılamaz

    def generate_json(self, prompt, schema, validate=None, label="", **kwargs):
        from src.llm import LLMError

        if label == "packaging-truth":      # başlık denetimi: cevap verilmediyse denetim yapılamaz
            self.checked.append(prompt)
            self.avoided = list(kwargs.get("avoid", ()))
            if len(self.checked) > len(self.truth):
                raise LLMError("denetim yok")
            return schema(title_claim="c", problems=self.truth[len(self.checked) - 1])
        small = label == "short-question"
        if not small:
            self.prompt = prompt
        for out in self.question if small else self.outs:
            out = schema(**out)
            try:
                if validate:
                    validate(out)
                return out
            except ValueError as e:
                self.asks.append(str(e))
        raise LLMError("sahte modelin cevapları bitti")
