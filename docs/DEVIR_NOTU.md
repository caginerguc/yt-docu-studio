# Devir notu

Yalnızca sohbette kalan bilgiler: çalışma biçimi, onaylar, korunan videolar ve yarım işler. Yeni konuşma buradan devam
eder. Bitince silinir, açık kalan eklenir. Durum: 30.12.2026.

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
| Pearl Harbor belgeseli `Cl0zuiE9ALw` | Şu anki kapağı kalsın (kanal sahibi, 27.12.2026) |
| Gundremmingen belgeseli `sDbIgdeEjpM` ve Short `8tZxNisVswU` | Kapaklarına dokunma, kanal sahibinin kendi kapakları |

Eski kapak yenileme yalnızca **uzun videolar** içindir, Short'lara yapılmaz.

## Yarım işler

1. **İki eski kapak, canlı tarzla:** Rubikon `UEX6ecWnXU8`, Bleiazid `J0nXem5FNjs`.
   - 25.12. sabahı iki deneme de kapak üretemedi: Cloudflare hakkı henüz açılmamıştı. Akşamki deneme durduruldu.
   - Sıradaki uygun gün: Perşembe 31.12., 09:00'dan sonra (Pazartesi olmaz: aynı Gemini hakkıyla o gece senaryo yazılır). "Eski kapakları yenile" akışı (`cover_refresh.yml`),
     `islem=onizleme`, `videolar=` iki video.
   - Sonucu önce kanal sahibine göster. Yükleme yalnızca açık onayla.
2. **Claude'un editörlüğü:** kanal sahibi Claude aboneliğini üretime katmayı düşünüyor. İlk deneme 27.12. senaryosunda
   yapıldı (PR 71, 72), ikincisi 30.12. senaryosunda (Canossa, PR 85). Otomatik hale getirilip getirilmeyeceğine video çıktıktan sonra kanal sahibi karar verir.
3. **27.12. belgeseli (#99)** `PTdRGRxyYyw` yayında, yorumu yazıldı; Short `q7LlZMKm-Ik` (28.12.: bir izleyici
   anlaşılmadığını yazdı, PR 83 bunun için; yanıt metni kanal sahibine verildi). Düzeltilmeyen kusur: 4:40'ta Ruth
   Hayakawa anlatılırken Iva Toguri'nin fotoğrafı (bot fotoğraftaki kişinin kim olduğunu cümleyle karşılaştırmıyor).
4. **Kalan eski kapaklar:** ilk ikisi beğenilirse öbür uzun videolar, korunanlar hariç.
5. **Gerçek üretimde henüz görülmeyenler:** PR 88 (yüklenen videonun hafıza kaydında `opening` var mı); PR 87 (Cumartesi 02.01. senaryosu: günlükte "İlk dakika:" satırı ve ilk bölümün metni; olayın
   içinde mi, cevabın ilk parçası var mı; 1. dakikada kalan izleyici %36'yı aşıyor mu); PR 86 (Çarşamba 30.12. kapağı: Kral Heinrich mi, karlı kale kapısı görünüyor mu, yüz eski
   çizime benziyor mu); PR 85 (Short en çarpıcı anla açılıyor, son cümle gerçek bir kapı mı:
   Cumartesi 02.01. günlüğünde "Short hikâyesi" ve "Short metni:" satırları); PR 83 ve 84 (Short'un kendi hikâyesi: 29.12.
   metni sonu sakladı ama zayıf açılıp zayıf bitti, elle düzeltildi; ortalama izlenme Tokyo Rose'daki %51'i, belgesele geçiş
   12 Short'ta 8 tıklamayı aşıyor mu; Çarşamba 30.12. videosunda ses ve görüntü cümleye uyuyor mu); PR 82 (günlükteki "Aforizma:" satırı: konu kararı doğru mu, ağır konuda cümle
   gerçekten güçlü mü); PR 81 (günlükte "Final:", "Ara dönüm noktaları:", "Müzik aralıkları:" ve "Kapanış
   cümlesi:" satırları; son cümle çarpıcı mı, sessizlik doğal mı, köprü cümlesi nasıl duyuluyor); yeni bitiş ekranı (PR 79: Çarşamba 30.12. videosunun son 20 saniyesi; Studio'daki
   öğeler çerçevelere oturuyor mu, ses nasıl); PR 78'in müzik arşivi (Çarşamba 30.12. videosu: günlükteki "Müzik" satırı, telif
   bildirimi var mı); PR 77'nin beş kuralı (ilk 30 saniyede ad, görevle anılan kişiler, cümlesine uyan
   tekrar görüntü, havaya göre müzik, Short'un yanıtlanan sorusu; Salı 29.12. senaryosunda ve Çarşamba 30.12. videosunda bak),
   kişili kapak (PR 76: ana kişi ve nesne birlikte; ilk kişi hikâyesinde kapağa bak: yüz
   benziyor mu, doğru kişi mi), Short'un yapay zekâ dikey kapağı (#99'da iki çizim de yazı yüzünden reddedildi,
   gerçek fotoğraf kullanıldı), Cloudflare doluyken bekleme; PR 75'in süzgeci ve kart
   yazımı (Salı 29.12. senaryosu, Çarşamba 30.12. videosu).
6. **Panel:** kanal sahibinin özel paneli botu izler ve onayla başlatabilir; kodu bu depoda değil, ayrı oturum yönetir. Veri
   düzeni ve alan adları `docs/PANEL.md`'de. 26.12. 09:51'deki #96'yı panelde yanlış bağlanan bir akış başlatmıştı; panel
   oturumu aynı gün düzelttiğini bildirdi (sahte yanıtlarla 16 test). Üretimi MacroDroid başlatır. #99'da
   `run_id`, `outcome`, `publish_at` ve `cloudflare-flux` kayıtlara doğru yazıldı; panel oturumuna yanıt verildi.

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

- **Hükümdar adları kapakta:** ana kişinin adı "König" ya da "Kaiser" ile başlıyorsa bot adı önce nesne sanıp Vikipedi'ye bakar; madde bir
  listeyse kişi kapaktan düşebilir. Canossa'da ad bu yüzden yalnızca "Heinrich" yazıldı. Kodda düzeltilmedi.

## Oturum için teknik notlar

- **İzlenme grafiğini metinle karşılaştırma:** grafik `data/analytics.json` (`retention.curve`), ilk iki dakikanın metni
  `data/history.json`'da (`opening`, PR 88'den sonra yüklenen videolar). Metnin tamamı üretimin ekindeki altyazıda (`subtitles.srt`,
  7 gün) ve YouTube'daki altyazıda (buradan açılmıyor). Iva Toguri'nin ilk 45 saniyesi `tests/test_first_minute.py`'de.
- GitHub'a yalnızca `gh api` (REST) ile erişilir, `gh pr` gibi komutlar çalışmaz. Çalışma günlüğü:
  `actions/jobs/<iş no>/logs`. Ekler: `actions/artifacts/<no>/zip`.
- `.github/workflows/show_plan.yml` dosyasını değiştirme: değişiklik dala gönderilince çalışma başlatır.
- Cloudflare'ın belge sayfaları buradan açılmıyor, web araması kullanılabilir.
- Anahtar ve token değerleri sohbete, koda ya da kayda yazılmaz; günlükte görünürse tekrarlanmaz.
