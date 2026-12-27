# Devir notu

Yalnızca sohbette kalan bilgiler: çalışma biçimi, onaylar, korunan videolar ve yarım işler. Yeni konuşma buradan devam
eder. Bitince silinir, açık kalan eklenir. Durum: 27.12.2026.

## Çalışma biçimi

- Kanal sahibi programcı değildir, telefondan bağlanır. Türkçe, kısa ve sade yaz; önce sonuç. Dosya adı yerine ne işe
  yaradığını söyle.
- Kapak ve görseller sohbette gösterilir (`SendUserFile`); indirme bağlantısı verme.
- **Soru sorulduğunda yalnızca cevap ver, kod yazma.** "Komut verene kadar bir şey yapma" denirse yalnızca oku.
- Her paket bir PR. Birleştirmeyi kanal sahibi yapar.
- Ücretsiz çözüm seçilir. Her videoda elle iş çıkaran öneri reddedildi.
- Uzun süren üretim sorun değildir, kanal sahibinin acelesi yok.
- Her büyük iş için yeni konuşma açılır.

## Onaylar

**Sormadan yapılabilir** (25.12.2026, kalıcı):
- Pazartesi, Perşembe ve Cuma ücretsiz hak içinde kapak önizlemesi;
- bulunan hatalar için düzeltme PR'ı hazırlamak.

**Her seferinde sorulur:**
- YouTube'a yükleme ve kapak değiştirme;
- video üretimi, deneme üretimi dahil;
- kanalın tarzı, kuralları, yazar zinciri, anlatıcı sesi, eşikler ve yayın günleri;
- botun ihtiyacı olan Gemini hakkını harcayan her iş.

## Korunan videolar

| Video | Kural |
|---|---|
| Paganini Short `IWF4iwaVBfI` | Kanal sahibi kendisi yükledi. Silme, değiştirme |
| Paganini belgeseli `6BmgdCDcCOM` | Kapağına dokunma |
| Iva Toguri belgeseli `PTdRGRxyYyw` | Kapağına dokunma, kanal sahibi kendi seçti (27.12.2026) |
| Gundremmingen belgeseli `sDbIgdeEjpM` ve Short `8tZxNisVswU` | Kapaklarına dokunma, kanal sahibinin kendi kapakları |

Eski kapak yenileme yalnızca **uzun videolar** içindir, Short'lara yapılmaz.

## Yarım işler

1. **Üç eski kapak, canlı tarzla:** Rubikon `UEX6ecWnXU8`, Pearl Harbor `Cl0zuiE9ALw`, Bleiazid `J0nXem5FNjs`.
   - 25.12. sabahı iki deneme de kapak üretemedi: Cloudflare hakkı henüz açılmamıştı. Akşamki deneme durduruldu.
   - Sıradaki uygun gün: Perşembe 31.12., 09:00'dan sonra (Pazartesi olmaz: aynı Gemini hakkıyla o gece senaryo yazılır). "Eski kapakları yenile" akışı (`cover_refresh.yml`),
     `islem=onizleme`, `videolar=` üç video.
   - Kanal sahibi 27.12.'de Pearl Harbor'ın şu anki kapağını (yanan gemiler, tıklama %1,0) beğenilen örnek olarak gösterdi:
     yenilemeden önce sor.
   - Sonucu önce kanal sahibine göster. Yükleme yalnızca açık onayla.
2. **Claude'un editörlüğü:** kanal sahibi Claude aboneliğini üretime katmayı düşünüyor. İlk deneme 27.12. senaryosunda
   yapıldı (PR 71, 72). Otomatik hale getirilip getirilmeyeceğine video çıktıktan sonra kanal sahibi karar verir.
3. **27.12. belgeseli çıktı (#99):** `PTdRGRxyYyw`, Short `q7LlZMKm-Ik`. Düzeltilmiş senaryo ve mikrofonlu kapak kullanıldı.
   Pazar 11:12 kontrolü ("Devir notu ve 11:12 kontrolleri" konuşması) kalanlara bakar: 10:00'da açıldı mı, yorum yazıldı mı.
   Bilinen kusurlar: film oyuncuları ve çizgi film (PR 75 sonraki videolar için düzeltir); 4:40'ta Ruth Hayakawa anlatılırken
   Iva Toguri'nin fotoğrafı (düzeltilmedi: bot fotoğraftaki kişinin kim olduğunu cümleyle karşılaştırmıyor).
4. **Kalan eski kapaklar:** ilk üçü beğenilirse öbür uzun videolar, korunanlar hariç.
5. **Gerçek üretimde henüz görülmeyenler:** kişili kapak (PR 76: ana kişi ve nesne birlikte; ilk kişi hikâyesinde kapağa bak: yüz
   benziyor mu, doğru kişi mi), Short'un yapay zekâ dikey kapağı (#99'da iki çizim de yazı yüzünden reddedildi,
   gerçek fotoğraf kullanıldı), Short'un Pazartesi 28.12. 10:00 yayını, Cloudflare doluyken bekleme; PR 75'in süzgeci ve kart
   yazımı (Salı 29.12. senaryosu, Çarşamba 30.12. videosu).
6. **Panel:** kanal sahibinin özel paneli botu izler ve onayla başlatabilir; kodu bu depoda değil, ayrı oturum yönetir. Veri
   düzeni ve alan adları `docs/PANEL.md`'de. 26.12. 09:51'deki #96'yı panelde yanlış bağlanan bir akış başlatmıştı; panel
   oturumu aynı gün düzelttiğini bildirdi (sahte yanıtlarla 16 test). Üretimi MacroDroid başlatır. #99'da
   `run_id`, `outcome`, `publish_at` ve `cloudflare-flux` kayıtlara doğru yazıldı; panel oturumuna yanıt Pazar 11:12'de verilir.

7. **Yanıt bekleyen öneri (27.12. belgeselinin analizi):** ana ad ilk 30 saniyede açıklansın; bir daha dönmeyen kişilerin adı
   anılmasın; tekrar kullanılan görsel de cümlesiyle karşılaştırılsın; müzik konunun havasına göre seçilsin; Short kendi
   sorusunu yanıtlasın. Kanal sahibi henüz onaylamadı.

## Fikir aşamasında, onaylanmadı

Arşiv ölçümünden çıkanlar (`docs/KURALLAR.md`, bölüm 3). Kanal sahibi istemeden başlama:
- **Library of Congress:** çoğu üretimde yanıt vermiyor. Kapatmak ya da bekleme süresini kısaltmak.
- **Smithsonian:** bazı aramalarda yanıtı okuma hatası var (`'list' object has no attribute 'get'`, #66 ve #71).
- **Europeana:** müzenin sunucusu dosyayı vermeyince Europeana'nın kendi önizleme görselini denemek.
- **Konuya göre kaynak seçimi:** Met ve Smithsonian'a yalnızca sanat, alet ya da ABD konularında sormak.
- **Konu seçimi:** arşivde yeterli gerçek görseli olan konulara öncelik vermek.
- **3.6 Flash'ın yükü:** en sık dolan hak. Senaryo gecesi 17 isteğin 6'sı kesit seçimi ve grafik (26.12.). Gerekirse bu iki
  işte 3 Flash'ı başa almak (o gün 20 hakkın 6'sını kullandı). Flash-Lite'a kaydırmak önerilmedi: kesit seçimi arşiv
  aramalarını belirler. Hak bittiğinde yedek devreye giriyor (#88 ve #91'de görüldü), acil değil.

## Oturum için teknik notlar

- GitHub'a yalnızca `gh api` (REST) ile erişilir, `gh pr` gibi komutlar çalışmaz. Çalışma günlüğü:
  `actions/jobs/<iş no>/logs`. Ekler: `actions/artifacts/<no>/zip`.
- `.github/workflows/show_plan.yml` dosyasını değiştirme: değişiklik dala gönderilince çalışma başlatır.
- Cloudflare'ın belge sayfaları buradan açılmıyor, web araması kullanılabilir.
- Anahtar ve token değerleri sohbete, koda ya da kayda yazılmaz; günlükte görünürse tekrarlanmaz.
