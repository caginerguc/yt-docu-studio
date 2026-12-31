"""Kapağa bakan işlerin süresi sıradaki bütün modellere yeter (31.12.2026: ilk iki model 90'ar saniye takıldı, toplam sınır 180 saniyeydi;
üçüncü modele hiç sorulmadı, iki çizim denetlenemediği için kullanılmadı)."""

import time
from types import SimpleNamespace as NS

from common import TMP, config, done, ok
from PIL import Image

from src import ai_cover, cover_refresh, llm, thumb_pick

chain = len(config.TASK_MODELS["default"]) + len(config.LITE_MODELS)
ok(config.COVER_CHECK_S >= config.COVER_ASK_S * chain, f"{chain} modelin hepsine süre yeter")

real, seen = llm.call_with_deadline, {}


def spy(fn, seconds, name="llm-call"):
    seen[name] = seconds
    return real(fn, seconds, name)


llm.call_with_deadline = spy
picture = Image.new("RGB", (640, 360), "navy")
path = TMP / "aday.jpg"
picture.save(path)
broken = NS(generate_json=lambda *a, **k: (_ for _ in ()).throw(llm.LLMError("yoğun")))
ok(ai_cover.check([picture], None, "", "Titel", llm=broken) is None, "hiçbir model yanıt vermezse çizim kullanılmaz, hata vermez")
ok(cover_refresh.read_cover(picture, "Titel", "Wiki", llm=broken) is None, "eski kapak okunamazsa hata vermez")
ok(thumb_pick.ask_model([path], "Titel", "TEXT", llm=broken) is None, "aday seçilemezse hata vermez")
ok(seen == {k: config.COVER_CHECK_S for k in ("ai-cover-check", "cover-read", "thumb-pick")}, f"üçü de aynı sınırı kullanır: {seen}")

# Takılan iki modelden sonra üçüncünün yanıtı alınır (süreler 300'de bir küçültülmüş)
ask, config.COVER_CHECK_S = config.COVER_ASK_S / 300, config.COVER_CHECK_S / 300
asked = []


class Slow:
    def generate_json(self, prompt, schema, validate=None, **k):
        for model in ("3.6", "3.8", "3"):
            asked.append(model)
            if model != "3":
                time.sleep(ask)
        out = schema(images=[dict(n=1, unsafe=False, has_text=False, broken=False, invented=False, mismatch=False, dull=False, covered=False, reason="iyi")])
        validate(out)
        return out


got = ai_cover.check([picture], None, "", "Titel", llm=Slow())
ok(got is not None and ai_cover.passed(got[0]) and asked == ["3.6", "3.8", "3"], "ilk ikisi takılsa da üçüncü modelin kararı alınır")
done()
