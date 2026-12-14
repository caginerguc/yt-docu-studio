"""Kanal analitiği: python analytics_report.py  (GitHub Actions: 'Kanal Analitiği' workflow'u)

Veriyi YouTube'dan çeker, data/analytics.json ve data/analytics.md dosyalarını yazar; raporu Actions özet sayfasına
da koyar. Hiçbir ayarı değiştirmez (src/analytics.py).
"""
import os
import sys

from src import analytics, config


def main() -> int:
    config.setup_logging()
    ok, md = analytics.run()
    print("\n" + md)
    summary = os.environ.get("GITHUB_STEP_SUMMARY")
    if summary:   # Actions çalıştırma sayfasında tablo olarak görünür
        with open(summary, "a", encoding="utf-8") as f:
            f.write(md + "\n")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
