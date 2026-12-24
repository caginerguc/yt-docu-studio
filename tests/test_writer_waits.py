"""Yazar modelleri yoğunken beklemeler: 5 ve 15 dakika, toplam 60 dakika sınırı (PR #56).

Gerçek LLM ve WriterChain, sahte istemci; beklemeler gerçekten uyumaz.
"""

import types

from common import config, done, ok
from pydantic import BaseModel
from src import llm as LL, llm_writer as LW


class Out(BaseModel):
    x: int


class E503(Exception):
    code = 503


script, seen = [], []


def gen(model, contents, config):
    seen.append(model)
    if script and script.pop(0) == "ok":
        return types.SimpleNamespace(text='{"x": 1}', candidates=[])
    raise E503("503 UNAVAILABLE. high demand")


def chain():
    LL.EXHAUSTED.clear()
    LL._next_ok.clear()
    seen.clear()
    slept.clear()
    l = LL.LLM(
        client=types.SimpleNamespace(models=types.SimpleNamespace(generate_content=gen)),
        sleep=lambda s: slept.append(s),
        config_builder=lambda **k: None,
    )
    return LW.WriterChain(llm=l)


def rounds():
    return [s for s in slept if s in (300, 900)]


slept = []
c = chain()
script[:] = ["no"] * 4 + ["ok"]
c.generate_json("p", Out, label="act3")
ok(rounds() == [300, 900], f"iki yoğun turdan sonra 5 ve 15 dakika: {rounds()}")
ok(seen == [config.HELIUM, config.HYDROGEN] * 2 + [config.HELIUM], "her turda önce Helium, sonra Hydrogen")
ok(c.used == {config.HELIUM: ["act3"]}, "yazan model kaydedildi")

c = chain()
script[:] = ["no", "no", "ok"]
c.generate_json("p", Out)
ok(rounds() == [300], "bir yoğun turdan sonra yalnızca 5 dakika")

c = chain()
script[:] = []
failed = False
try:
    c.generate_json("p", Out)
except LL.LLMError:
    failed = True
ok(failed and rounds() == [300, 900], "hepsi yoğunsa üç turdan sonra hata")
ok(len(seen) == 8 and seen[-2:] == [config.FLASH_36, config.FLASH_38], f"son çare iki yedek model: {seen[-2:]}")

c = chain()
waited = []
for _ in range(6):
    script[:] = ["no"] * 4 + ["ok"]
    try:
        c.generate_json("p", Out)
    except LL.LLMError:
        pass
    c._rest_until = 0
    waited.append(c.llm.waited_s)
ok(waited[:3] == [1200, 2400, 3600], f"beklemeler toplanıyor: {waited}")
ok(waited[-1] <= config.WRITER_WAIT_TOTAL_S + 6 * 300 and c._waits() == (300,), "60 dakikadan sonra uzun bekleme yok")
done()
