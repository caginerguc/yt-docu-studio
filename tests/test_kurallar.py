"""Kural kartı (docs/KURALLAR.md) kodla aynı mı: ayarlar, süre sınırları, saatler ve CLAUDE.md bağlantıları (PR #68)."""

import importlib
import re

from common import ROOT, done, ok

from src import config

CARD = (ROOT / "docs/KURALLAR.md").read_text(encoding="utf-8")
RUN_BOT = (ROOT / ".github/workflows/run_bot.yml").read_text(encoding="utf-8")


def differences(card: str) -> list[str]:
    """`AD=değer` ya da `modül.AD=değer` biçimindeki ayarlardan kodla uyuşmayanlar."""
    out = []
    for module, name, written in SETTING.findall(card):
        mod = importlib.import_module(f"src.{module[:-1]}") if module else config
        if not hasattr(mod, name):
            out.append(f"{module}{name}: kodda yok")
            continue
        value = getattr(mod, name)
        try:
            same = float(written) == float(value)
        except (TypeError, ValueError):
            same = re.sub(r"(\.\d*?)0+\b", r"\1", written) == re.sub(r"(\.\d*?)0+\b", r"\1", str(value))
        if not same:
            out.append(f"{module}{name}: kartta {written}, kodda {value}")
    return out


SETTING = re.compile(r"`([a-z_]+\.)?([A-Z][A-Z0-9_]+)=([^`]+)`")
found = SETTING.findall(CARD)
ok(len(found) >= 35, f"kartta en az 35 ayar var ({len(found)})")
diff = differences(CARD)
ok(not diff, "karttaki ayarlar kodla aynı" + (f": {'; '.join(diff)}" if diff else ""))
ok(differences("`MIN_TOTAL_S=480`") == [f"MIN_TOTAL_S: kartta 480, kodda {config.MIN_TOTAL_S}"], "değişen sayı yakalanır")
ok(differences("`YOK_BOYLE_AYAR=1`") == ["YOK_BOYLE_AYAR: kodda yok"], "silinen ayar yakalanır")

job, first, pause, second = (
    int(re.search(p, RUN_BOT)[1])
    for p in (r"timeout-minutes: (\d+)", r"timeout -k 2m (\d+)m python main\.py \$ARGS\n", r"sleep (\d{3,})",
              r"timeout -k 2m (\d+)m python main\.py \$ARGS --skip-if-done")
)
ok(f"en çok {job} dk" in CARD, "GitHub işinin süre sınırı")
ok(f"{first} dk / {pause // 60} dk ara / {second} dk" in CARD, "ilk ve ikinci denemenin süresi")
for minute, hours, _days in re.findall(r"- cron: '(\d+) ([\d,]+) \* \* ([\d,]+)'", RUN_BOT):
    ok(all(f"{int(h):02d}:{int(minute):02d}" in CARD for h in hours.split(",")), f"yedek saatler: {hours} ({minute}. dk)")

claude = (ROOT / "CLAUDE.md").read_text(encoding="utf-8")
for name in ("docs/KURALLAR.md", "docs/DEVIR_NOTU.md"):
    ok(re.search(rf"^@{re.escape(name)}$", claude, re.M) and (ROOT / name).is_file(), f"CLAUDE.md her oturumda yükler: {name}")

from src.cover_refresh import KEEP  # noqa: E402

note = (ROOT / "docs/DEVIR_NOTU.md").read_text(encoding="utf-8")
ok(all(v in note for v in KEEP), "kapağı korunan videolar devir notunda")
done()
