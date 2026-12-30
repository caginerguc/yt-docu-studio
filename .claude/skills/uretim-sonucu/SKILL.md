---
name: uretim-sonucu
description: Vor der Realität botunun son video üretiminin ya da senaryo çalışmasının sonucunu gösterir (konu, puan, süre, gerçek fotoğraf / dönem filmi / yapay zekâ payları, kapaklar, Short, hatalar). Kanal sahibi "sonucu göster", "video çıktı mı", "senaryo bitti mi", "kapakları göster", "bugün neden video yok", "bot çalıştı mı" dediğinde, bir çalışma numarası (#91) andığında ya da Sağlık alarmı gösterdiğinde kullan.
---

# Üretim sonucunu göster

Yalnızca okuma işidir: üretim, senaryo ya da deneme başlatma, YouTube'a bir şey yükleme, `data/` dosyalarını değiştirme.
Bunlar kanal sahibinin günlük yapay zekâ hakkını harcar ya da yayındaki kanalı etkiler.

## 1. Özeti al

```bash
python .claude/skills/uretim-sonucu/scripts/ozet.py        # son gerçek çalışma; numara verilebilir: ozet.py 91
```

`gh api` ile GitHub'dan okur, saatleri Berlin'e çevirir, gizli değerleri maskeler. Eksik kalan bir şey varsa günlüğün
tamamına bak: `gh api repos/caginerguc/yt-docu-studio/actions/jobs/<iş no>/logs`.

## 2. Doğru yorumla

- **`success` video çıktı demek değildir.** Zayıf senaryoda video üretilmez, aynı gün sonraki saatte onarılır;
  günün son saatinde eldeki metin yine de yayınlanır. Bu, tasarımın parçasıdır. Video çıktıysa "Yüklendi:" satırı vardır.
- **1-2 dakikalık çalışmalar normaldir:** o gün video zaten yüklenmiş, senaryo zaten hazır ya da gün üretim günü değildir.
  Her çalışmanın sonucu ve nedeni `data/runs.json`'da yazar.
- **Takvim (Berlin):** senaryo Salı ve Cumartesi 00:30; üretim Çarşamba ve Pazar 00:30, 11:10, 18:10. GitHub'ın kendi
  saatleri yedektir ve saatlerce gecikebilir.
- **Gece üretilen belgesel** 10:00'da yayına girer; o zamana kadar gizlidir, kapağı dışarıdan görünmeyebilir.
- **Short** ertesi gün 10:00'da yayına girer; o zamana kadar gizlidir, kapağı da dışarıdan görünmez.
- **Eşikler:** puan en az 5, bölüm 1-4'te en çok 3 dayanaksız "bilinmiyor" cümlesi, süre en az 8:30, yapay zekâ görseli
  en çok %10. Gerekçeleri `docs/GELISTIRME_GUNLUGU.md`'de.
- 503 satırları model yoğunluğudur, hata değildir. Önemli olan metni sonunda hangi modelin yazdığı ve hangi adımların
  yedek modele düştüğüdür.
- Çalışma sürüyorsa günlük okunamaz. Bunu söyle; `send_later` aracı varsa bitişten sonrasına bir kontrol kur.

## 3. Kapaklara bak

Uzun videonun kapağını indir, kendin bak ve `SendUserFile` ile gönder (`i.ytimg.com` bu projenin ortamında izinli):

```bash
curl -sS -o kapak.jpg https://i.ytimg.com/vi/<video no>/maxresdefault.jpg
```

Dosyayı deponun içine değil geçici klasöre kaydet. Şunlara bak: yazı okunuyor mu, nesne olayın kendisinden mi, bozuk
çizim ya da kana benzeyen leke var mı.

Belgeselin ilk iki dakikasının metni `data/history.json`'dadır (`opening`). Senaryonun tam metni ve `media_report.json` yalnızca çalışmanın eklerindedir (7 gün saklanır) ve buradan indirilemeyebilir.
Bunun için geçici iş akışı ekleyip gönderme. Metin gerekiyorsa Actions'taki "Planı göster" akışını başlatmak için kanal
sahibinden onay iste.

## 4. Anlat

Kanal sahibi programcı değildir ve çoğu zaman telefondan okur. Türkçe, kısa ve sade yaz: önce sonuç (video çıktı mı,
bağlantılar), sonra puan ve süre, görüntü payları, kapaklar, dikkat çeken sorunlar. Sayıları günlükten al, tahmin etme.
Kayıtta olmayanı "bilinmiyor" diye yaz. Dosya adı, günlük satırı ve kod terimi yerine ne anlama geldiğini söyle.

Bir sorun bulursan nedenini ve önerini yaz, ama kodu kendiliğinden değiştirme. Önce karar günlüğüne bak: reddedilmiş bir
öneriyi yeniden getirme. Kanal sahibi isterse `pr-paketi` skill'iyle devam et.
