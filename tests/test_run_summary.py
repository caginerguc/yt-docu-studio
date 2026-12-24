"""Çalışma özeti (uretim-sonucu skill'i): satırlar doğru bölümde, uyarılar kaybolmaz, gizli değer yazılmaz (PR #60)."""

import importlib.util

from common import ROOT, done, ok

spec = importlib.util.spec_from_file_location("ozet", ROOT / ".claude/skills/uretim-sonucu/scripts/ozet.py")
ozet = importlib.util.module_from_spec(spec)
spec.loader.exec_module(ozet)


def line(module, text, level="INFO   "):
    return f"2026-12-23T12:11:20.80Z 2026-12-23 12:11:20,806 | {level} | makrokontext.{module} | {text}"


LOG = "\n".join(
    [
        "2026-12-23T12:10:00.00Z ##[group]Run pip install",
        line("editorial", "Kullanılan senaryo sürümü: genel puan 5"),
        line("llm", "[seo] m1 doğrulama reddi (1.): thumbnail_text: 1-3 words", "WARNING"),
        line("llm", "[arc] helium yoğun, hemen sıradaki modele geçiliyor: 503 UNAVAILABLE", "WARNING"),
        line("llm", "[act1] helium yoğun, hemen sıradaki modele geçiliyor: 503 UNAVAILABLE", "WARNING"),
        line("llm", "[seo] flash bu çalışmada bir daha denenmeyecek (günlük kota bitti)", "WARNING"),
        line("llm", "[factcheck] yedek modele düşüldü: lite", "WARNING"),
        line("media", "Tüm medya hazır. Gerçek görüntü payı: %27 (arşiv %6), yapay zekâ: %37"),
        line("media", "[yeni] istek başarısız: https://x.example/a?wskey=GEHEIM1&rows=5", "WARNING"),
        line("youtube", "Yüklendi: https://youtu.be/abc (gizlilik: public)"),
        line("youtube", "Yükleme: %52"),
        "2026-12-23T12:59:00.00Z ##[error]Process completed with exit code 1. token=GEHEIM2",
    ]
)
s = ozet.summarize(LOG)
ok(s["SENARYO"] == ["13:11 Kullanılan senaryo sürümü: genel puan 5"], "senaryo satırı, saat Berlin")
ok(len(s["KAPAK"]) == 1 and "thumbnail_text" in s["KAPAK"][0], "geri gönderilen kapak yazısı KAPAK'ta")
ok(len(s["GÖRÜNTÜ"]) == 1 and "%37" in s["GÖRÜNTÜ"][0], "görüntü payları")
ok(len(s["YAYIN"]) == 1 and "youtu.be/abc" in s["YAYIN"][0], "yükleme bağlantısı, ilerleme satırı yok")
ok("helium 2" in s["MODELLER"][0] and "flash" in s["MODELLER"][1] and "factcheck: lite" in s["MODELLER"][2], "modeller")
ok(len(s["UYARILAR"]) == 2 and "exit code 1" in s["UYARILAR"][1], "tanınmayan uyarı ve hata görünür")
ok("GEHEIM" not in str(s) and "wskey=***&rows=5" in s["UYARILAR"][0], "gizli değer maskelenir")
done()
