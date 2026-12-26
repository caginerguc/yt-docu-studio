"""Hafıza kaydı (run_bot.yml): çalışma sürerken main'e giren düzeltmenin üstüne eski dosya yazılmaz (26.12.2026, #96)."""
import os
import subprocess

from common import ROOT, TMP, done, ok

YML = (ROOT / ".github/workflows/run_bot.yml").read_text(encoding="utf-8")


def script(step: str) -> str:
    """Adımın kabuk betiği (iş akışındaki metnin kendisi)."""
    body = YML.split(f"      - name: {step}\n", 1)[1].split("        run: |\n", 1)[1].split("\n      - name:", 1)[0]
    return "\n".join(line[10:] for line in body.splitlines())


def scenario(name: str, during: dict[str, str], merged: dict[str, str], snapshot: bool = True) -> dict[str, str]:
    """during: çalışmanın yazdığı dosyalar; merged: bu sırada main'e birleşenler. Döner: main'deki son hal."""
    base = TMP / name
    env = {**os.environ, "RUNNER_TEMP": str(base / "temp"), "GIT_CONFIG_GLOBAL": str(base / "gitconfig"),
           "GIT_CONFIG_NOSYSTEM": "1"}
    (base / "temp").mkdir(parents=True)
    (base / "gitconfig").write_text("[user]\nname = t\nemail = t@example.invalid\n[init]\ndefaultBranch = main\n")

    def sh(cmd: str, cwd) -> str:
        r = subprocess.run(["bash", "-e", "-c", cmd], cwd=cwd, env=env, capture_output=True, text=True, timeout=60)
        assert r.returncode == 0, r.stderr
        return r.stdout

    def write(repo, files: dict[str, str]) -> None:
        for f, text in files.items():
            (repo / "data" / f).write_text(text, encoding="utf-8")

    owner, runner = base / "owner", base / "runner"
    sh("git init -q --bare origin.git && git clone -q origin.git owner 2>/dev/null && mkdir owner/data", base)
    write(owner, {"history.json": "h0", "health.json": "s0", "held_plan.json": "eski", "usage.json": "u0"})
    sh("git add -A && git commit -qm ilk && git push -q origin HEAD:main", owner)
    sh(f"git clone -q 'file://{base}/origin.git' runner", base)
    sh(script("Güncel konu hafızası"), runner)
    if not snapshot:
        sh('rm -rf "$RUNNER_TEMP/baslangic"', runner)
    write(owner, merged)
    sh("git add -A && (git diff --staged --quiet || git commit -qm birlesti) && git push -q origin HEAD:main", owner)
    write(runner, during)
    sh(script("Konu hafızasını kaydet"), runner)
    sh("git fetch -q && git reset -q --hard origin/main", owner)
    return {f.name: f.read_text(encoding="utf-8") for f in (owner / "data").glob("*.json")}


r = scenario("birlesme", {"health.json": "s1", "usage.json": "u1"}, {"held_plan.json": "duzeltilmis"})
ok(r["held_plan.json"] == "duzeltilmis", "çalışma sürerken birleşen senaryo korunur")
ok(r["health.json"] == "s1" and r["usage.json"] == "u1" and r["history.json"] == "h0", "değişen kayıtlar yine yazılır")
r = scenario("kullanildi", {"held_plan.json": "kullanildi", "history.json": "h1"}, {})
ok(r["held_plan.json"] == "kullanildi" and r["history.json"] == "h1", "botun değiştirdiği senaryo kaydedilir")
ok(scenario("degismedi", {}, {})["held_plan.json"] == "eski", "hiçbir şey değişmediyse adım sorunsuz biter")
r = scenario("kopyasiz", {"held_plan.json": "yeni"}, {}, snapshot=False)
ok(r["held_plan.json"] == "yeni", "başlangıç kopyası yoksa eskisi gibi hepsi yazılır")
done()
