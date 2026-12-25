---
name: pr-paketi
description: Bu depoda onaylanmış bir değişikliği baştan sona PR paketi olarak hazırlar (karar günlüğü, kod, kontroller, belgeler, Türkçe PR metni). Kanal sahibi "PR hazırla", "paketi hazırla", "düzeltmeyi yap", "evet, uygula" dediğinde ya da "PR 59 birleştirdim" diye haber verdiğinde kullan. Yalnızca soru sorulduğunda ya da fikir istendiğinde kod yazmak için kullanma.
---

# PR paketi hazırla

Kanal sahibi kodu okumaz; PR metnine ve kontrollere güvenir. Bu yüzden neyin denendiği ve neyin denenmediği açıkça
yazılır.

## 1. Başlamadan

- `docs/GELISTIRME_GUNLUGU.md`: kararlar tablosunu ve "Dokunulmazlar"ı oku. Yazar zinciri, anlatıcı sesi, kanal kimliği,
  kalite ve bekletme eşikleri, yayın günleri yalnızca kanal sahibinin açık kararıyla değişir.
- Onayın kapsamını belirle. Onaylanmamış bir şey gerekiyorsa pakete ekleme, sor.
- Güncel `main`'den başla ve oturuma verilen dalda çalış. Bir paket, bir PR.
- Birleştirme üretimden önce yetişmeli mi? Senaryo Salı ve Cumartesi 09:30'da, üretim Çarşamba ve Pazar 09:10'da başlar
  (Berlin).

## 2. Uygula

- Ücretsiz çözüm seç. Kanal sahibine her videoda elle iş çıkarma.
- Yeni bir kural üretimi durdurmamalı: model kurala uymazsa bir kez geri gönder, sonra eski davranışa dön.
- `data/` altındaki dosyaları bot yazar, elle değiştirme. Depo herkese açıktır: anahtar, e-posta, hesap numarası ve
  kişisel bilgi koda, kontrollere, commit'e ya da PR'a girmez.
- Deneme üretimi (`dry_run` dahil), YouTube'a yükleme ve kapak değiştirme için ayrıca onay iste; günlük yapay zekâ
  hakkını harcar ya da yayındaki kanalı etkiler.

## 3. Kontrol et

```bash
python tests/run.py
```

- Yeni davranış için `tests/test_<konu>.py` ekle ya da var olanı genişlet; `tests/common.py` interneti kapatır ve sahte
  modeli verir. Kural bilerek değiştiyse eski kontrolü yeni kurala uyarla ve bunu PR'da söyle. Geçsin diye kontrol silme.
- Görünen bir şey değiştiyse (kapak, kart, Short) örneğini çiz, kendin bak ve kanal sahibine gönder.

## 4. Belgeler

- `docs/KANAL_BIBEL.md`: davranış değiştiyse ilgili bölüm.
- `docs/KURALLAR.md`: bir sayı, sınır, saat ya da hata davranışı değiştiyse. `docs/DEVIR_NOTU.md`: biten işi sil, açık kalanı
  ekle.
- `docs/GELISTIRME_GUNLUGU.md`: yeni karar varsa kararlar tablosunun en üstüne tarih, karar ve kanal sahibinin kendi
  sözü. "Yapılanlar" tablosunda bir önceki PR'ın birleşme tarihini yaz, yeni PR'ı `–` ile ekle.

## 5. PR aç

Commit et, dalı gönder. `gh pr` komutları burada çalışmaz, REST kullan:

```bash
gh api repos/caginerguc/yt-docu-studio/pulls -f title="…" -f head=<dal> -f base=main -F body=@<metin dosyası>
```

Türkçe ve sade metin; başlıklar: **Değişenler**, **Değişmeyenler**, **Denenenler** ve **Denenmeyenler**. Gerçek
modellerle ya da gerçek üretimle denenmediyse bunu yaz.

PR açılınca GitHub aynı kontrolleri kendisi çalıştırır ("Kontroller" işareti, `.github/workflows/kontroller.yml`). Sonucu
`gh api repos/caginerguc/yt-docu-studio/commits/<commit>/check-runs` ile oku ve kanal sahibine söyle. Kırmızıysa nedenini
bul ve düzelt; henüz bitmediyse geçti deme.

**PR'ı birleştirme;** bunu kanal sahibi yapar. Sohbette tam bağlantıyı ver, ne değiştiğini kod terimi olmadan anlat ve
birleştirmenin son saatini söyle.

## 6. "Birleştirdim" dediğinde

PR'ın gerçekten birleştiğini GitHub'dan doğrula, dalı `main`'e getir, `python tests/run.py`'yi birleşmiş kodda yeniden
çalıştır. Sonra ilk gerçek sonucun ne zaman görüleceğini söyle.
