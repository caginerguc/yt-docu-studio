# Devir notu

Yalnızca sohbette kalan bilgiler: çalışma biçimi, onaylar, korunan videolar ve yarım işler. Yeni konuşma buradan devam
eder. Bitince silinir, açık kalan eklenir. Durum: 02.01.2027.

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
| Rubikon belgeseli `UEX6ecWnXU8` | Yeni kapağı kanal sahibi yükledi (31.12.2026). Yeniden çizme |
| Gundremmingen belgeseli `sDbIgdeEjpM` ve Short `8tZxNisVswU` | Kapaklarına dokunma, kanal sahibinin kendi kapakları |

Eski kapak yenileme yalnızca **uzun videolar** içindir, Short'lara yapılmaz.

## Yarım işler

1. **Eski kapaklar, canlı tarzla:**
   - Rubikon `UEX6ecWnXU8` bitti: yeni kapağı (bantlı dinleme odası) kanal sahibi 31.12. akşamı yükledi. İşe yaradı mı: eski kapakla
     425 gösterim, %0,71 tıklama (26.12. verisi); Ocak ortasındaki analitikle karşılaştır.
   - Bleiazid `J0nXem5FNjs`: iki çizim de "bozuk" diye reddedildi (paslı mühimmat yığını). Başka bir sahneyle Perşembe 07.01., 09:00'dan
     sonra. "Eski kapakları yenile" akışı (`cover_refresh.yml`), `islem=onizleme`, `videolar=J0nXem5FNjs`.
   - Sonucu önce kanal sahibine göster. Yükleme yalnızca açık onayla.
2. **Claude'un editörlüğü:** kanal sahibi Claude aboneliğini üretime katmayı düşünüyor. İlk deneme 27.12. senaryosunda
   yapıldı (PR 71, 72), ikincisi 30.12. senaryosunda (Canossa, PR 85). Otomatik hale getirilip getirilmeyeceğine video çıktıktan sonra kanal sahibi karar verir.
3. **27.12. belgeseli (#99)** `PTdRGRxyYyw` yayında, yorumu yazıldı; Short `q7LlZMKm-Ik` (28.12.: bir izleyici
   anlaşılmadığını yazdı, PR 83 bunun için; yanıt metni kanal sahibine verildi). Düzeltilmeyen kusur: 4:40'ta Ruth
   Hayakawa anlatılırken Iva Toguri'nin fotoğrafı (bot fotoğraftaki kişinin kim olduğunu cümleyle karşılaştırmıyor).
4. **Kalan eski kapaklar:** Rubikon beğenildi; Bleiazid'den sonra öbür uzun videolar, korunanlar hariç.
5. **30.12. belgeseli (#107, Canossa)** `sKrXKByKHfM` yayında (8:54), Short `SVku0XOohnY` 31.12. 10:00. Kanal sahibi "İlgili video"yu
   seçti, yeni müzik arşivinde telif bildirimi yok. Gerçek üretimde görüldü: kale kapılı kişi kapağı (yüzlü yatay çizim bozuk çıktı,
   sırtı dönük olan basıldı), yapay zekâ Short kapağı, kırılmada ve finalde susan müzik, köprü cümlesi, `opening` kaydı. Kusur: aynı el
   yazması resmi 7 kesitte (dosyası ya da kırpması farklı olunca tekrar sayılmıyor); gerçek arşiv payı %24. İlk 72 saat:
   181 izlenme, 864 gösterim, %1,74 tıklama, ortalama izlenme %21,9. Başlık önerisi kanal sahibine verildi („War die Demütigung des Königs in
   Canossa abgesprochen?“); değiştirirse kendisi Studio'dan yapar, kapak kalsın.
6. **Gerçek üretimde henüz görülmeyenler:** PR 90 (Salı 05.01. senaryosu: günlükte "Başlık denetimi:" satırı, doğru başlığı boşuna geri
   gönderiyor mu); PR 87 ve 91 (1. dakikada kalan izleyici %36'yı, 16. saniyede kalan Canossa'daki
   %43'ü aşıyor mu: ilk deneme 03.01. filmi, girişi elle; botun kendi yazdığı ilk giriş Salı 05.01.); PR 91 (Short hızlı başlıyor mu: Schattendorf Short'u 04.01. 10:00, izlenme grafiğinde 4-20. saniye ve
   ortalama izlenme Canossa'daki %41'i aşıyor mu; aynı düzenle yazılan ilk bot metni Salı 05.01.); PR 89
   (Pazar 03.01. kapağı); PR 83-85 (Canossa Short'u ilk 49 saatte 629 izlenme, %51 kaydırmadan kalan, ortalama izlenme %41:
   Tokyo Rose'daki %51'in altında; belgesele geçiş 12 Short'ta 8 tıklamayı aşıyor mu, henüz bilinmiyor); PR 82 ("Aforizma:" satırı: ağır konuda karar doğru mu, cümle güçlü mü); kanal sahibinin kulağıyla: sessizlikler ve köprü
   cümlesi doğal mı, bitiş ekranı öğeleri çerçevelere oturuyor mu; PR 77 (görevle anılan kişiler, Short'un yanıtlanan sorusu);
   Cloudflare doluyken bekleme.
7. **03.01. belgeseli (Schattendorf):** senaryo #112 yazdı (puan 6), PR 90'da elle düzeltildi. Kaynakta karşılığı olmayan iki bilgi
   çıkarıldı (Burgenland anlaşması için "1926"; TV belgeselinin ne yaptığı). Short'un metni ve filmin girişi PR 91'de yeniden yazıldı. Video çıkınca bakılacak: kapakta yanan adliye ve "EINE
   STIMME FEHLTE", başlıkta kişi adı yok, finalde aforizma yok.
8. **Panel:** kanal sahibinin özel paneli botu izler ve onayla başlatabilir; kodu bu depoda değil, ayrı oturum yönetir. Veri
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

- **Abone:** 29.12.2026'ya kadar 32 videoda 5.089 izlenme, analitikte 0 yeni abone. Kanal logosu (YouTube'un kendi filigranı) sağ alt
  köşede zaten var, kanal sahibi Studio'dan ekledi (01.01.2027): yeniden önerme. Açıklamaya abone satırı da istenmedi
  ("gerek yok şimdi", 02.01.2027).

## Oturum için teknik notlar

- **İzlenme grafiğini metinle karşılaştırma:** grafik `data/analytics.json` (`retention.curve`), ilk iki dakikanın metni
  `data/history.json`'da (`opening`, PR 88'den sonra yüklenen videolar). Metnin tamamı üretimin ekindeki altyazıda (`subtitles.srt`,
  7 gün) ve YouTube'daki altyazıda (buradan açılmıyor). Iva Toguri'nin ilk 45 saniyesi `tests/test_first_minute.py`'de.
- GitHub'a yalnızca `gh api` (REST) ile erişilir, `gh pr` gibi komutlar çalışmaz. Çalışma günlüğü:
  `actions/jobs/<iş no>/logs`. Ekler: `actions/artifacts/<no>/zip`.
- `.github/workflows/show_plan.yml` dosyasını değiştirme: değişiklik dala gönderilince çalışma başlatır.
- Cloudflare'ın belge sayfaları buradan açılmıyor, web araması kullanılabilir.
- Anahtar ve token değerleri sohbete, koda ya da kayda yazılmaz; günlükte görünürse tekrarlanmaz.
