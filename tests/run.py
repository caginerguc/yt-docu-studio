"""Bütün kontrolleri çalıştırır: python tests/run.py

İnternet, gizli anahtar ve yapay zekâ hakkı gerekmez; ffmpeg ve requirements.txt yeterli.
"""

import compileall
import os
import re
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
TIMEOUT_S = 180


def run(path: Path) -> tuple[Path, bool, str]:
    try:
        r = subprocess.run([sys.executable, str(path)], cwd=ROOT, capture_output=True, text=True, timeout=TIMEOUT_S)
        return path, r.returncode == 0, r.stdout + r.stderr
    except subprocess.TimeoutExpired:
        return path, False, f"{TIMEOUT_S} saniyede bitmedi"


def main() -> int:
    compiled = all(compileall.compile_dir(ROOT / d, quiet=1) for d in ("src", "tests"))
    compiled = all([compileall.compile_file(f, quiet=1) for f in ROOT.glob("*.py")]) and compiled
    print(f"{'ok  ' if compiled else 'HATA'}  kod derleniyor")
    with ThreadPoolExecutor(max_workers=min(4, os.cpu_count() or 1)) as pool:
        results = list(pool.map(run, sorted(HERE.glob("test_*.py"))))
    total, failed = 0, []
    for path, passed, output in results:
        count = re.search(r"^(\d+) kontrol geçti$", output, re.M)
        total += int(count[1]) if count else 0
        if passed and count:
            print(f"ok    {path.name}: {count[0]}")
        else:
            failed.append(path.name)
            print(f"HATA  {path.name}")
            print("\n".join("        " + line for line in output.strip().splitlines()[-15:]))
    print(f"\n{total} kontrol geçti" + (f", sorunlu: {', '.join(failed)}" if failed else ", sorun yok"))
    return 1 if failed or not compiled else 0


if __name__ == "__main__":
    sys.exit(main())
