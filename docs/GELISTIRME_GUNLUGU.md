# Geliştirme günlüğü ve keşif oturumu

Bu dosya botun büyük güncellemelerini yöneten kuralları ve kanal sahibinin kararlarını tutar. Bu depoda
değişiklik önerecek her Claude oturumu (elle açılan ya da zamanlanmış) önce bu dosyayı okur. Kanal sahibinin
reddettiği bir öneri, aşağıda yazan koşul oluşmadıkça yeniden önerilmez.

Yaklaşım (16.12.2026): Bot bir program gibi düşünülür. Haftalık küçük iyileştirmeler yapılmaz. Yalnızca
piyasada işi bambaşka bir seviyeye taşıyan bir gelişme çıkarsa ya da çok önemli bir bulgu olursa güncellenir.
Bunu **keşif oturumu** arar. Arada ortaya çıkan sessiz bozulmaları **sağlık alarmı** yakalar.

## Keşif oturumu

- **Ne zaman:** 2 ayda bir, Şubat, Nisan, Haziran, Ağustos, Ekim ve Aralık ayının 16'sında, Berlin saatiyle
  sabah. İlk oturum 16.02.2027.
- **Nasıl:** Claude Code'da zamanlanmış görev olarak çalışır. Görevin ayarı kanal sahibinin Claude hesabındadır,
  bu depoda değil. Her oturum bu depoyla sıfırdan açılır; hafızası bu dosya ve önceki keşif raporlarıdır.
- **Yetki:** Araştırır, karar verir, kodu yazar, test eder ve PR açar. PR'ı **asla birleştirmez**; kanal
  sahibi birleştirir.

### Adımlar

1. **Hazırlık:** `CLAUDE.md`, `docs/KURALLAR.md`, `docs/KANAL_BIBEL.md` ve bu dosyayı oku. Önceki keşif raporlarını da oku:
   "Keşif raporu" başlıklı GitHub issue'ları ve bunlara bağlı, birleştirilmeden kapatılmış PR'lar
   (reddedilmiş öneriler).
2. **Üretim günü kontrolü:** Çarşamba ve Pazar üretim, Salı ve Cumartesi senaryo günüdür (Berlin). Bu günlerde
   deneme üretimi başlatma, çünkü aynı kuyruğu ve aynı Gemini günlük kotasını kullanır. Diğer adımlar yapılabilir.
3. **Sağlık özeti (son 2 ay):**
   - Kaynaklar:
     - `data/health.json`;
     - `data/history.json` (süre `total_s`, durum);
     - `run_bot.yml` çalışmalarının sonuçları;
     - açık ya da kapalı "Sağlık alarmı" issue'ları;
     - `data/analytics.md` ve `data/learned.json`.
   - Kalıcı bir bozulma varsa ayrı, küçük bir **bakım PR'ı** önerilebilir. Örnek: kapanmış bir model ya da
     kaldırılmış bir API yüzünden bir adım hiç çalışmıyorsa. Aşağıdaki kararlar ve dokunulmazlar geçerlidir.
4. **Araştırma (son 2 ay):**
   - Ücretsiz metin modelleri (Gemini ücretsiz katmanı ve başka sağlayıcılar): özellikle Almanca anlatı kalitesi
     ve günlük kota.
   - Ücretsiz Almanca seslendirme (TTS).
   - Lisansı temiz, API'si olan arşiv ve görsel kaynakları.
   - Görsel ve video araçları: tarihsel görüntüyü yasal ve dürüst biçimde iyileştiren ya da canlandıran
     araçlar.
   - YouTube kuralları:
     - yapay zekâ içerik beyanı;
     - seri ya da kalıp içerik ("inauthentic / mass-produced") politikası;
     - telif.
   - YouTube'un yeni özellikleri: otomatik dublaj, çok dilli ses, Shorts bağlantıları vb.
   - Belgesel ve anlatım üzerine güçlü kanıtı olan bulgular.
   - Kendi verimiz: analitik raporu ve öğrenen ayarlar.
5. **Eşik testi:** Her aday için aşağıdaki "Eşik" bölümüne bak. Şüphede kalırsan geçmemiş say.
6. **Sonuç:**
   - **Eşiği geçen yoksa** (beklenen durum budur):
     - "Keşif raporu: AAAA-AA" başlıklı bir issue aç ve kayıt olarak kapat.
     - İçeriği:
       - taranan alanlar;
       - en güçlü 3–5 aday ve neden eşiği geçmedikleri;
       - sağlık özeti.
     - Kod değişmez, PR açılmaz.
   - **Eşiği geçen varsa** (en fazla bir gelişme):
     1. **Kanıt:** Mümkünse küçük bir örnek hazırla: ses örneği, tek sahnelik deneme ya da ölçüm.
     2. **Uygulama:** Kodu ayrı bir dalda yaz. Mevcut ve yeni kontrolleri çalıştır (`python tests/run.py`),
        Kanal-Bibel'i güncelle.
     3. **Deneme üretimi:** Üretim günü değilse `run_bot.yml`'i o dalda `dry_run=true` ile başlat
        (YouTube'a yükleme yapmaz). Sonucu PR'a yaz.
     4. **PR:** Türkçe yaz. İçinde şunlar olsun:
        - ne değişiyor;
        - neden eşiği geçiyor;
        - kanıt;
        - risk;
        - nasıl geri alınır.

        Dokunulmazlardan biri değişiyorsa PR'da açıkça **kanal sahibinin kararı** diye işaretle.
     5. Keşif raporu issue'sunu PR bağlantısıyla açık bırak.
7. Oturumun son mesajında kısa bir Türkçe özet yaz; kanal sahibinin telefonuna bildirim olarak gider.

### Eşik: neyin "devrim" sayılacağı

**Sayılır (en az biri):**
- Kanalın çıktısını bir üst seviyeye taşıyan yeni ve ücretsiz bir imkân. Örnekler:
  - gerçek bir anlatıcıdan ayırt edilemeyen Almanca ses;
  - lisansı temiz, büyük, yeni bir arşiv;
  - senaryoyu ölçülebilir biçimde çok daha iyi yazan bir model (yan yana deneme ile);
  - tarihsel görüntüyü yasal ve inandırıcı biçimde canlandıran bir araç.
- YouTube'da erişimi ya da geliri ciddi etkileyen bir değişiklik. Örnek: videoyu kendiliğinden başka dillere
  taşıyan bir özellik.
- Kendi verimizden güçlü bir bulgu. Koşulları:
  - en az 30 belgeselle;
  - gürültünün belirgin üstünde;
  - öğrenen ayarların kendi sınırları içinde çözemeyeceği kadar büyük.

**Sayılmaz:**
- bir modelin biraz daha yeni sürümü;
- küçük prompt ayarları;
- görsel rötuşlar;
- "piyasada herkes zaten yapıyor" türünden olağan iyileştirmeler;
- yalnızca tanıtım metnine dayanan iddialar.

**Zorunlu koşullar (hepsi):**
- **Ücretsiz:** Ücretli bir yol yalnızca raporda seçenek olarak yazılır, uygulanmaz.
- **Lisans:** Temiz olmalı ve kaynak gösterme kurallarına uymalı.
- **Kanal-Bibel'e uyum:** Videonun içinde gerçek arşiv önce gelir; yapay zekâ görseli son çaredir ve etiketlenir.
  Kapak dosyalarında 24.12.2026 kararı geçerli (olayın kendisi, yapay zekâyla; gerçek görsel yalnızca ilgi çekiciyse).
- **Elle iş yok:** Kanal sahibine her videoda elle iş çıkarmamalı (Paket 2 dersi, aşağıda).
- **Geri alınabilir:** Tek bir ayarla kapatılabilmeli ya da PR geri alınınca eski hale dönmeli.
- **Kanıt:** Bağımsız bir kaynakla ya da bizim denememizle doğrulanmış olmalı.

### Dokunulmazlar

**Keşif oturumu asla:**
- gizli anahtarlara, GitHub secrets/variables değerlerine ya da depo ayarlarına dokunmaz;
- yayın günlerini, saatlerini, gizlilik varsayılanını ya da MacroDroid/token düzenini değiştirmez;
- ücretli bir servis eklemez;
- YouTube'daki videoları silmez ya da düzenlemez; yükleme yapan üretim başlatmaz (yalnızca `dry_run`);
- PR birleştirmez ve `main`'e doğrudan yazmaz;
- `data/` altındaki bot dosyalarını elle değiştirmez.

**Yalnızca kanal sahibinin açık kararıyla değişir** (PR'da ayrıca işaretlenir):
- yazar zinciri;
- anlatıcı sesi;
- kanal kimliği (ad, outro, görsel dil);
- kalite kapısı ve bekletme eşikleri;
- hakem listesi.

## Sağlık alarmı (16.12.2026)

`src/health.py` her üretim çalışmasından sonra çalışır. Atlanan, bekletilen ve deneme çalışmaları sayılmaz.

- **Kayıt:** Yüklenen video ya da başarısız üretim `data/health.json`'a yazılır.
- **Sorun sayılanlar:**
  - üretim hatası (hangi aşamada olduğuyla);
  - süre alt sınırın (8:30) altında;
  - senaryonun en az yarısını son çare yazar yazmış;
  - kalite kapısı videoyu gizli yüklemiş;
  - yükleme sonrası adımlardan biri hata vermiş.
- **Alarm:** Üst üste iki kayıtta sorun varsa depoda "Sağlık alarmı" başlıklı bir issue açılır ve kanal
  sahibi etiketlenir. Alarm açıkken en çok 12 saatte bir yorum eklenir. Sorunsuz ilk üretimde issue bir notla
  kendiliğinden kapanır.
- **Gizlilik:** Depo herkese açık olduğu için hata metinleri issue'ya yazılmaz; yalnızca sorun adı ve çalışma
  kaydının bağlantısı yazılır.

## Kanal sahibinin kararları

En yeni karar en üstte. Bir karar yalnızca kanal sahibi isterse değişir.

| Tarih | Karar | Not |
|---|---|---|
| 02.01.2027 | **Belgeselin açılışı: olay, çatışma, soru, imza.** Çatışma ilk 10 saniyede başlar; başlıktaki ad boş bir tanım cümlesiyle değil, olayın içinde açıklanır. 03.01. filminin girişi bir kereye mahsus elle yeniden yazıldı. „Öffnen wir die Akte.“ kalır. | YouTube'un Canossa belgeseli için analizi: 16. saniyede izleyicinin %43'ü kalmış, öneri „girişi doğrudan çatışmayla açın“. Kendi verimiz: önceki 14 filmin ortancası yaklaşık %65, aynı imzayı aynı saniyede kullanan Gundremmingen %84. Devam videosu önerisi şimdilik alınmadı (181 izlenme az). Kanal sahibi: "Olur ekleyelim". |
| 02.01.2027 | **Short hızlı başlar: çatışma ilk 10 saniyede, geçmiş ve açıklama en çok iki kısa cümle.** İlk cümle en çok 10 kelime. Bir kez geri gönderilir, Short durmaz. 04.01. Short'unun metni (Schattendorf) bir kereye mahsus elle yeniden yazıldı. | YouTube'un Canossa Short'u için analizi: ortalama izlenme %41 (kanalın olağanı %47-51), kalan izleyici 4-11. saniyede %98'den %37'ye iniyor. Talimat "ilk cümleden sonra buraya nasıl gelindiğini anlat" diyordu. Tarihçiler bilgisini başa alma önerisi alınmadı (sonu ele verir). Kanal sahibi: "Evet". |
| 02.01.2027 | **Başlık, kapak yazısı ve açıklamanın ilk cümleleri anlatıma karşı denetlenir.** Uymuyorsa paket bir kez yeniden yazılır; başlık yine yanlışsa çalışma başlığı kullanılır, üretim durmaz. 02.01. senaryosu (Schattendorf) bir kereye mahsus elle düzeltildi. | Bot „Warum Josef Tscharmann nach dem Freispruch die Wiener Justiz anzündete“ yazmıştı; o kişi beraat eden sanıktı, binayı protestocular yaktı. Güçlü modellerin cevapları biçim kurallarına (kapak yazısının uzunluğu dahil) takılmış, başlığı yedek model yazmıştı; anlatıma uyup uymadığına kimse bakmıyordu. Kanal sahibi, yedi düzeltme ve başlık kontrolü için: "Olur hazırla". |
| 30.12.2026 | **Her belgeselin ilk iki dakikasının metni saniyeleriyle hafızada saklanır.** | İzlenme grafiği kalıcı, metin değildi: çalışmanın ekleri 7 gün sonra siliniyor, geriye yalnızca YouTube'daki altyazı kalıyor. Kanal sahibi: "Evet, ilk iki dakikanın metnini de pakete ekle". |
| 30.12.2026 | **İlk dakika olayın içinde kalır:** aynı bilgi iki kez söylenmez, teknik bilgi ve ön tarih 2. bölüme kalır, cevabın ilk parçası 1. dakikadan önce gelir. İzlenme grafiği 20 yerine 100 noktayla saklanır. | İki belgeselin izlenme grafiği metinleriyle karşılaştırıldı (Gundremmingen ~34, Paganini ~47 izleme): 1. dakikada %36 ve %35 kalmıştı, sorunun cevabı 2:41 ve 3:17'de başlıyordu. Neden: ilk bölümün talimatı "ne kadar büyüktü" bilgisini istiyor, denetim ilk 10 saniyede bitiyordu. Öneriye kanal sahibi: "Evet önerilerini yapabilirsin". |
| 30.12.2026 | **Tek seferlik: Canossa kapağında ana kişi Kral Heinrich,** karlı kale kapısının önünde; başlık, yazı ve metin aynı. Bot, senaryoda yer yazılıysa kişiyi o yerde çizer; yer yalnızca elle yazılır, öbür videolar değişmez. | Durdurulan üretimin kapağında Papa vardı: yalvaran kişi değildi, kale ve kar görünmüyordu. Öneriye kanal sahibi: "Evet, Kral Heinrich'li kapak paketini hazırla". |
| 29.12.2026 | **Short en çarpıcı anla açılır, son cümle gerçek bir kapıdır.** Hikâyenin sıradaki olayı son cümle olamaz. Bir kez geri gönderilir, Short durmaz. | PR 84 ile yazılan ilk Short (Canossa) sonu sakladı ama kralın üç gün yalvarmasını sona bırakıp sıradan bir cümleyle bitti. Öneriye kanal sahibi: "Evet önerdiğin düzeltmeleri yapabilirsin". |
| 29.12.2026 | **Tek seferlik: 30.12. senaryosu elle düzeltildi** (Canossa): Short'un metni, 4. ve 5. bölümdeki tekrarlar, iki bölüm adı. 27.12.'deki gibi bir istisnadır, kural değildir. | Puan 5'ti; komünyon ve yemek iki bölümde ayrı ayrı anlatılıyordu, iki bölüm adı içeriğe uymuyordu. Aynı onay. |
| 28.12.2026 | **Short belgeselin finalini söylemez, açık bir kapıyla biter.** Konu ve ilk sürpriz tam anlatılır; başlıktaki sorunun cevabı, büyük kırılma ve son belgesele kalır. „Devamı kanalda“ çağrısı ve abartı yok. | Kanal sahibi sonu da anlatan örneğe: "Ama bunu izleyince asıl videoda anlatacağın herşeyi anlattın"; öneriye: "Evet, böyle bitsin". 22.12.2026'ya kadar 12 Short 3.069 kez izlendi, belgesellere 8 kişi geçti. Geçiş artmazsa yeniden konuşulur. |
| 28.12.2026 | **Short tek ana noktaya odaklanır, cümleleri kısadır.** Süre ve cümle sayısı sınırları değişmedi. | YouTube'un Tokyo Rose Short'u için önerisi (36 saniyenin 18'i izlenmiş, "cümleleri daha kısa tutmayı ve tek bir ana noktaya odaklanmayı deneyebilirsin"). Kanal sahibi: "Bu eleştriyi dikkate al". |
| 28.12.2026 | **Short kendi kısa hikâyesini anlatır.** Belgeselden seçilen hazır cümleler yalnızca yedek. Konuyu bilmeyen bir okur ve olgu denetimi yayından önce bakar. | Bir izleyici Tokyo Rose Short'una "Sinnloses Zeug! Niemand blickt durch!" yazdı; haklıydı: beş cümle kopuktu, kadının kim olduğu ve sonu yoktu. Öneriye kanal sahibi: "Tamam yapalım". |
| 27.12.2026 | **Ağır konularda finalden sonra aforizma.** Kararı konu verir; kabaca 3-4 videoda bir, sınır değil. | Kanal sahibinin fikri: "insanlığın bazı can sıkıcı gerçekleri karşısında elden birşey gelmez ya güçlü final kısmından sonra bir aforizma olsun mu". Arka arkaya iki videoda olmasın önerisini reddetti: "2 arka arka videoda gerekiyorsa kullanabilir ama hiç kullanılmayacak videoda aforizmaya gerek yok konusu belirlesin". Sonra ekledi: "klişe olmayacak şekilde 3- 4 videoda bir yapabilir ya da konuya göre yapmayada bilir ama yapay durmayacaksa yapılsın". |
| 27.12.2026 | **Güçlü final, ara dönüm noktaları, müziğin susması ve kapanışta sesli köprü.** Film en çarpıcı belgeli olguyla biter; giriş şablonu yapılmaz. | Kanal sahibi YouTube'un önerisini verdi ("iyi olan tarafları alalım"; izleyiciyi "hiç değilse ilk 5 dk sürüklemek istiyorum") ve üç değişikliğin yanına ekledi: "ayrıca güçlü final ekleyelim video bitişi çok çarpıcı olsun". Alınmayan: izleyiciye hitap eden köprü ("şimdi şu videoya geç"), her 60-90 saniyede bir soru (sahte merak). |
| 27.12.2026 | **Bitiş ekranı arşiv odası oldu:** eski televizyon, bant kayıt cihazı, damgalanan dosya, arkada arşiv çekmeceleri. Çerçeveler Studio'daki gerçek yerleşime uyar, etiketler videonun altında kalmaz. | Kanal sahibi: "eski televizyonu bizde ekleyebiliriz ve böyle arşiv ile ilgili başka bir araçlarda olabilir eski bant ses kayıt cihazı"; örneği görünce: "çok güzel böyle kalsın". |
| 27.12.2026 | **50 parçalık klasik müzik arşivi**, dört havaya ayrılmış. Hakkı belirsiz üç eski kayıt (Rachmaninow/Fricsay, Casals'ın Bach'ı, Pathétique) kalır; çıkarma önerisi reddedildi. Telif bildirimi gelirse yeniden konuşulur. | Kanal sahibi: "belgesellerimin temasına uyumlu ve artık anonim olmuş klasik müzik arşivi yapmak istiyorum"; üç kayıt için: "bunları şimdilik çıkarma youtube telif istemedi bunlardan". |
| 27.12.2026 | **Beş anlatım kuralı:** başlıktaki ad ilk 30 saniyede açıklanır; bir daha dönmeyen kişi görevle anılır; tekrar kullanılan görüntü de cümlesiyle karşılaştırılır; müzik konunun havasına göre; Short kendi sorusunu yanıtlar. Pearl Harbor'ın şu anki kapağı kalır. | Iva Toguri belgeselinin analizinden (YouTube Studio'nun ad yoğunluğu uyarısı ve kendi kare incelememiz). Kanal sahibi onayladı: "Pearl Harbor kapağı kalsın, beş değişikliği de hazırla". |
| 27.12.2026 | **Kapakta olayın ana kişisi ve ana nesnesi birlikte yer alır**, yapay zekâyla ve gerçek fotoğraftan esinlenerek çizilir. Bot bunu yalnızca yaşamadığı bilinen kişide yapar; 24.12.2026'daki "önce yer ya da nesne" sırası kişisi olmayan hikâyelerde sürer. | Kanal sahibi Iva Toguri belgeseline kendi seçtiği kapağı koydu: "kuralı biraz esnetebiliriz gerçek fotoğraftan esinlenebiliriz olayın asıl karakteri kapakta yer almalı konun esas olayı neyse mesela bir obje onada yer verebiliriz … yapay zeka ile üretilmiş olması konuyu iyi özetlediği gerçeğini değiştirmez". Tasarım notlarını da istedi (`docs/KANAL_BIBEL.md`), Paganini ve Pearl Harbor kapaklarını da örnek gösterdi ve notların genel çizgide kalmasını istedi: "Aşırı sınırlandırma genel hatlarıyla kural belirliyoruz". Yalnızca gerçek fotoğrafla kapak önerisi reddedildi. |
| 25.12.2026 | **Senaryo ve video sakin saatlerde üretilir:** senaryo Salı ve Cumartesi 00:30, video Çarşamba ve Pazar 00:30, 11:10, 18:10 (önceden 09:30 ve 09:10, 13:10, 18:10). | Kanal sahibi istedi ("video saatlerinin de yoğunluğuna göre uygun saatlere alalım"). Reddedilen istek: 09-10 %56, 13-16 %50; gece 23-02 %0 (iki gece, 23 istek) ve 11-12 %0 (18 istek), ikisi de eski modelle. Video gece yarısı açılmasın diye 10:00'da yayına girer; 10:00 Claude'un önerisidir, Short'la aynı saat. 23.12.2026'daki erteleme kapandı. |
| 25.12.2026 | **Değişmez kurallar tek sayfada:** `docs/KURALLAR.md` ve `docs/DEVIR_NOTU.md` her oturumda kendiliğinden yüklenir; her büyük iş için yeni konuşma açılır. | Kanal sahibi, uzayan konuşmada önceki işlerin unutulduğunu gördü: "belli başlı kuralları hiç unutmaman için". Arşivlerin gerçek durumu da karta istendi. Skill'ler yalnızca adım adım işler için kalır. |
| 25.12.2026 | **Short, belgeselden bir gün sonra saat 10:00'da yayınlanır** (Berlin; önceden 18:00). | Kanal sahibi istedi ("Hayır shortu saat 10.00 a çekelim"). 18:00'in kayıtlı bir gerekçesi yoktu. 18:00'de çıkan Short'lar 6 ile 689 arasında izlendi; veri belirli bir saati öne çıkarmıyor. |
| 27.12.2026 | **Kurmaca görüntü gerçek belge diye gösterilmez:** sinema filmi fotoğrafı ve afişi, çizgi film, canlandırma filmi hiç alınmaz; konusu film olan belgesel dışında. Kanıt kartlarının yazımı da denetlenir. | Kanal sahibi onayladı ("Evet, düzeltme paketini hazırla"). Iva Toguri belgeselinde (#99) 8 kesitte 1946 yapımı filmin oyuncuları, 1 kesitte eğitim çizgi filmi BEWEISSTÜCK kartıyla çıktı; bir kartta "aliierten" yazıyordu. Yüklenmiş belgesel değiştirilmedi. |
| 26.12.2026 | **Dışarıdan başlatılan üretim yalnızca Çarşamba ve Pazar video üretir** (`zamanli=true`); başka gün için `takvim_disi=true` gerekir. Panel ile botun veri düzeni `docs/PANEL.md`'de. | Kanal sahibi panelin YouTube bölümünün düzenlenmesini istedi ("tüm yetki sende"). Panelde yanlış bağlanan bir akış Cumartesi 09:51'de üretim başlatmıştı (#96); bot günü denetlemiyordu. |
| 26.12.2026 | **Tek seferlik: 27.12. senaryosu elle düzeltildi** (Iva Toguri). `data/held_plan.json` normalde yalnızca bot tarafından yazılır; bu istisna kural değildir. Claude'un sürekli editörlük yapması ayrıca kararlaştırılacak. | Kanal sahibi editörlük denemesini gördükten sonra onayladı ("Evet, PR'ı hazırla"). Metin puan 6 almıştı ve olgu denetiminden geçmişti, ama kaynağa uymayan yerler vardı: anlamsız "Sendefrequenzen", yanlış karar günü, kaynakta olmayan yıllar; mahkûmiyetin ne için olduğu hiç söylenmiyordu. |
| 25.12.2026 | **Yapay zekâ hakları sayılır** ve kanal sahibinin panelinde bar olarak gösterilir. Yalnızca sayar, hiçbir ayarı değiştirmez. | Kanal sahibi istedi: "yapay zeka modellerimin … limiti kalmış bir bar olarak görmek istiyorum, özellikle youtube video üretiminde kullandığım modeller için … ne zaman sıfırlanacaklarını da". Google ücretsiz anahtarın kalan hakkını dışarıya vermiyor, bu yüzden bot kendi isteklerini sayar. |
| 25.12.2026 | **Kalıcı onay:** üretim ve senaryo günleri dışında, ücretsiz hak içinde kapak önizlemesi ve bulunan hatalar için düzeltme PR'ı **sormadan** yapılır. | Kanal sahibi onayladı ("Evet yapabilirsin"). YouTube'a yükleme, kapak değiştirme, video üretimi başlatma ve kanalın tarzını ya da kurallarını değiştirme için yine sorulur; PR'ları kanal sahibi birleştirir. |
| 24.12.2026 | **Kapak gerçekçi ama canlı olmalı:** parlak konu, güçlü ışık, canlı renk. Özel tarihî cihaz yalnızca gerçek fotoğrafı örnek alınarak çizilir, fotoğraf yoksa kapakta olayın yeri. Aşağıdaki "hafif işleme"nin yerine geçer; yazı ve uydurma cihaz kuralları sürer. | Kanal sahibi ikinci denemeyi görünce istedi ("ondan önceki kapak daha ilgi çekici, renkler daha canlı … karşı tarafa tıklamayı teşvik ediyor. Ama … son görsel gerçekçi ama sönük kalmış") ve onayladı ("Evet, canlı tarzı PR olarak hazırla"). Kumlu doku, sarı ton ve sert keskinleştirme geri gelmedi. |
| 24.12.2026 | **Yapay zekâ kapakları hafif işlenir (yukarıda değişti), yazı konuyu kapatmaz, tarihî cihaz ve araçlar gerçeğine uyar.** Uydurma cihaz kapağa girmez: ikinci deneme de uydurmaysa gerçek arşiv görseli kullanılır. | Üç kapaklık denemeden sonra (Rubikon, Pearl Harbor, Bleiazid) kanal sahibi onayladı ("Evet, üç düzeltmeyi PR olarak hazırla"). Ham çizimler gerçekçiydi; sert kontrast, sarı ton ve keskinleştirme onları yapay gösteriyordu. Pearl Harbor'da yazı gemiyi kapatıyordu, Rubikon'daki şifre makinesi uydurmaydı. |
| 24.12.2026 | **Kapak her anlamıyla ilgi çekici ve konunun kendisi olmalı** (uzun video ve Short): önce olayın kendi yeri ya da nesnesi (yöntem 3), gerçek fotoğraf gibi; gerçek görsel yalnızca konuyu gösteriyor ve ilgi çekiciyse yapay zekâyla yeniden çizilir (yöntem 2). Gerçek görseldeki insanlar da çizilebilir, tanınır yüz olmadan. 21.12.2026'daki "2, olmazsa 3" sırasının yerine geçer. | Kanal sahibi istedi ("Gerçek görsele dayalı kapak kullanmayalım. Ama gerçek görseli … ilgi çekiciyse onu yine de yapay zeka ile tekrar modelleyip o şekilde paylaşalım"; "nükleer santralle ilgili konuşuluyor ama … sadece iki tane normal insanın fotoğrafını bulduysa ben onu yapay zeka ile görselleştirsin istemiyorum … Bu kapak fotoğrafı ilgi çekici olmalı her anlamıyla"). Tanınır yüz sınırı kaldı: kim olduğu ya da yaşayıp yaşamadığı bilinmeyen birinin sahte fotoğrafı olurdu. |
| 24.12.2026 | **Uzun video başlığında üç kalıp:** Neden/Nasıl sorusu, kayıp ya da gizli şey, iki aşama ("– was wurde aus …?"). Başta iki noktalı konu etiketi yok. AD + ÇELİŞKİ ve doğruluk kuralları aynen sürer. | Kanal sahibi YouTube Studio'nun analizini verdi ("Youtube un bu analizini dikkate alalım"). Yayındaki 16 belgeselin 16'sı etiketle başlıyordu, YouTube'un 9 örneğinden 1'i. Analiz yalnızca başarılı videoları sayıyor ve örneklerin çoğu İngilizce; etkisi birkaç videonun tıklama oranında görülecek. Ayrıntı: `docs/KANAL_BIBEL.md` "Ambalaj". |
| 24.12.2026 | Kontroller her PR'da **GitHub'da kendiliğinden çalışır** (`kontroller.yml`). Yalnızca bilgi verir, birleştirmeyi engellemez. | Kanal sahibi onayladı ("Evet, otomatik çalışsın"). Kodu okumadan, birleştirmeden önce yeşil ya da kırmızı işareti telefonda görür. Herkese açık depoda ücretsiz; gizli anahtar kullanmaz. |
| 24.12.2026 | Kontroller (`tests/`) ve projeye özel iki skill (`.claude/skills/`: sonucu gösterme, PR paketi) **depoda tutulur**. | Kanal sahibi onayladı ("Evet, PR hazırla"). Kontroller o güne kadar yalnızca oturumun geçici alanındaydı ve oturumla birlikte silinirdi; iş adımlarının bir kısmını yalnızca uzun sohbet biliyordu. Botun çalışması değişmedi. |
| 23.12.2026 | Videoda **yapay zekâ görseli en çok %10** (`AI_IMAGE_MAX_SHARE`); önce konunun bütün gerçek fotoğrafları toplanır. Short kapağının yazısı ve yılı Short'un kendi olayından. | Kanal sahibi onayladı ("Olur"). Gundremmingen belgeselinde (#91) 98 kesitin 37'si yapay zekâydı, önceki videolarda %0-3. Kalite kapısının eşikleri değişmedi; gerçek görüntü hiç yetmezse sınır aşılabilir ve logda uyarı çıkar. |
| 23.12.2026 | Senaryo yazımını **modellerin sakin olduğu saatlere alma ertelendi**, reddedilmedi. | Kanal sahibi: "ileride bizde çalışma saatlerimizi yoğun olmayan saatlere çekebiliriz ama önce bir elimizdeki işleri bitirelim". Ölçüm (güçlü modeller, Berlin saati, 13.-23.12.2026; yoğunluktan reddedilen istek payı): 09-10 %56 (62 istek; kotalar 09:00'da sıfırlanıyor), 10-11 %41 (32), 13-16 %35 (26), 00-02 %0 (12, tek gece). Fikir: senaryo gece, önceki günün kalan hakkıyla yazılır; yayın saati değişmez. |
| 23.12.2026 | Olayın kendi filmi yoksa **aynı konunun gerçek dönem filmi**, ekranda filmin adı, yeri ve yılıyla (VERGLEICHSFILM). Sıra: olayın kendi filmi, dönem filmi, sonra fotoğraf, kart, stok, yapay zekâ. | Kanal sahibi onayladı ("Evet, bu sırayla PR'ı hazırla"); şartı: "ben bulabilirse ilgili gerçek video kayıtlarına da yer versin isterim". Gundremmingen belgeselinde (#91) hiç film kesiti yoktu, oysa 1957-58 tarihli kamu malı santral filmleri var. Olayın kendi filmlerinin kotası ayrı tutulur. |
| 23.12.2026 | **Kapak tarzı:** olaydan çarpıcı bir sayı ve olayın kendi nesnesi; Short kapağında merak uyandıran bir cümle. Kanal sahibinin kendi kapakları (Paganini, Gundremmingen) hiçbir araçla değiştirilmez. | Kanal sahibi Gundremmingen kapaklarını YouTube Studio'da kendisi yaptı ve botun da bu tarza geçmesini onayladı ("Evet, PR olarak hazırla"). Gerçek fotoğrafın yalnızca makine bölümünden yapılan Short kapağını "hiç çarpıcı değil" diye reddetti: gerçek olması kapak için tek başına yetmez. Yöntem sırası (2, olmazsa 3) değişmedi; yalnızca başka yılın olayını anlatan Short'ta önce kendi nesnesi. |
| 22.12.2026 | **Bekletme kuralı genişledi:** bölüm 1-4'te 3'ten çok dayanaksız "bilinmiyor" cümlesi olan senaryo zayıf sayılır ve onarılır. Ana kaynak tamamen okunur, bu cümleler önce kaynakla karşılaştırılır, olguları zayıf modelin çıkardığı senaryo üretim günü **aynı konuda** tam kaynakla baştan yazılır. | Kanal sahibi onayladı ("Evet, paketi hazırla"). Gundremmingen senaryosu 6 puan almıştı ama 80 cümlenin 16'sı "bilinmiyor" diyordu, birkaçı yanlıştı. Puan eşiği (5), 8:30 alt sınırı, yayın günleri ve yazar zinciri değişmedi. Ayrıntı: `docs/KANAL_BIBEL.md` "Senaryo". |
| 21.12.2026 | **Yazar zinciri ve hakem listesi değişti (kota paketi):** Gemini 4 Helium yazar, 4 Hydrogen yedek yazar; 3.8 Flash eleştirmen; 3.6 Flash olgu denetimi, görsel seçimi ve başlık. Flash-Lite yalnızca küçük işlerde son çare, senaryo yazmaz. NVIDIA modelleri kaldırıldı. | Kanal sahibi onayladı ("İki paketi hazırla"). Ölçüm: güçlü modellerin her birinde günde 20 istek, 503 de haktan düşüyor. Helium aynı Paganini metninde 43 sn'de daha canlı yazdı, o günkü yazar 170–187 sn'de tekdüze. Ayrıntı: `docs/KANAL_BIBEL.md` "Senaryo". |
| 21.12.2026 | Senaryo üretimden **bir gün önce** (Salı, Cumartesi) yazılır; zayıf senaryoda yeni konuya geçilmez, **aynı metnin zayıf cümleleri onarılır**. | Kanal sahibi onayladı. Bekletme eşiği (puan 5), yayın günleri, 8:30 alt sınırı ve ses değişmedi. 20.12.2026 "günün en iyi senaryosu" kuralının yerine geçti. |
| 21.12.2026 | **Görsel denetimi:** arşiv ve stok görüntüsü videoya girmeden önce Gemini Decision 2 ile cümleye göre puanlanır; uymayan kullanılmaz, uygun görsel yoksa kanıt kartı gösterilir. Kendi grafiklerimiz denetlenmez. | Kanal sahibi onayladı ("İki paketi hazırla"). Paganini denemesinde karelerin yaklaşık yarısı metinle bağlantısızdı. Görsel sırası (gerçek arşiv önce, yapay zekâ son çare) ve kart sınırı (%30) değişmedi. |
| 21.12.2026 | Anlatıcı sesi **değişmez** (Google Chirp 3 HD Algenib, 1,2 yarım ton kalın); Gemini 3.8 Flash TTS / Lite TTS'e geçiş **şimdilik reddedildi**. | Üç dinleme örneği sunuldu (şimdiki, 3.8 TTS, 3.8 Lite TTS). Kanal sahibi: şimdiki ses tok ve iyi, risk almaya değmez. Koşul: ücretsiz günlük sınır belirgin biçimde artarsa (kullanıcı bildirimlerine göre ~10 istek/gün) yeniden değerlendirilir. |
| 21.12.2026 | Belgesel süre alt sınırı **8:30 kalır**; 5 dakikaya indirme önerisi **reddedildi**. | Öneri, az malzemenin uzatıldığı tespitinden (Paganini metni) çıkmıştı. Kanal sahibi: "dk yı değiştirmiycem". Yeniden önerilmez; tekrar sorunu süreyi değiştirmeden çözülür. |
| 21.12.2026 | Kapak yöntemi: **gerçek görsele dayalı yapay zekâ (yöntem 2), olmazsa tamamen yapay zekâ (yöntem 3)** (sıra 24.12.2026'da değişti, yukarıda). Yalnızca uzun belgeselin ve Short'un kapak dosyaları. Video içeriğinde stok ve yapay zekâ kuralı **değişmedi**: gerçek arşiv önce, yapay zekâ son çare; açılış kesiti gerçek arşiv. Eski uzun belgesellerin kapakları aynı yöntemle, önizlemeyi kanal sahibi onayladıktan sonra yenilenir; Short'lara dokunulmaz. | Kanal sahibi istedi ("Yapabiliyorsa 2 yapamıyorsa 3"). Deneme (Paganini, Flick, Pearl Harbor; her biri 3 tür; Cloudflare FLUX.2 dev, ücretsiz kota): yöntem 2 Paganini'de litografideki yüze sadık kaldı; yöntem 3 Paganini'yi karikatürleştirdi, Flick için ilgisiz bir yüz çizdi. Bu yüzden yöntem 3'te gerçek kişinin yüzü yok (planın kapak istemi: nesne, yer, silüet) ve yaşayan kişinin yüzü hiç üretilmez. Her görsel görsel modelle denetlenir (§ 86a, kan, yazı, bozukluk, referansa benzerlik); denetim yapılamazsa eski arşiv kapağı kalır. Cloudflare'in ücretsiz günlük kotası ~7 görsel: eski kapak yenilemesi birkaç güne yayılır, üretim günlerinde çalışmaz; referans yalnızca kamu malı/CC0 (yenilenen kapakta atıf verilemez). Paganini belgeselinin kapağını kanal sahibi YouTube'da yaptı: yenileme aracı ona dokunmaz. Ayrıntı: `docs/KANAL_BIBEL.md` "Yapay zekâ kapağı". |
| 21.12.2026 | Short paketi: Short belgeselin kapak görseli ve kanca sorusuyla açılır; Short cümlelerinde stok/KI kesitleri yerine aynı bölümün arşiv görseli; Short'a dikey kapak yüklenmeye çalışılır. | Kanal sahibi istedi: Paganini Short'unun otomatik kapağında yalnızca bir sinek görünüyordu, kanal sahibi Short'u Paganini portresiyle elle yeniden yükledi (IWF4iwaVBfI; bot Short'u nv_KSO9gM-E silindi, kayıt yeni Short'a bağlandı). Uzun belgesel değişmez. Shorts kapağının API ile her yüzeyde gösterildiği doğrulanamadı. Elle kare seçimi önerilmez. |
| 20.12.2026 | Depo **herkese açık kalır** (şimdilik). | Gizli depoda ücretsiz plan ayda 2.000 Actions dakikası veriyor. Ölçüm (22.11–20.12.2026): son 30 günde ~2.670 dk (geliştirme dahil), yalnızca üretim ~1.000 dk/ay, takılan bir çalışma 145 dk'ya kadar uzayabiliyor. Sınır aşılırsa bot ay sonuna kadar durur. Gizli değerler açık depoda da görünmez (loglarda ***). Koşul: kanal sahibi stratejinin görünmesini sorun ederse, dakikayı düşüren önlemlerle birlikte yeniden konuşulur. |
| 20.12.2026 | Kanalı bir döneme daraltma (ör. "Deutschland nach 1945" ya da "Kalter Krieg 1945–1967") **ertelendi**, reddedilmedi. | Rakip kanal incelemesinden (Wendepunkt Weltgeschichte) çıkan öneri. Kanal sahibi: "zaman gösterecek". Keşif oturumu kendiliğinden yeniden önermez; analitik (en az 30 belgeselden sonra öğrenen ayarların konu tercihi) bir dönemin belirgin biçimde öne çıktığını gösterirse kanıtla birlikte sorulabilir. |
| 20.12.2026 | Ambalaj paketi: başlık AD + ÇELİŞKİ, kapakta merkezdeki kişinin gerçek portresi ve olay yılı, açıklamada en çok 2 ilgili belgesel ve seri listesi. | Kanal sahibi istedi (YouTube Creators SSS videosuna göre). „Warst du dabei?“ gibi izleyiciye soru, hitapsız anlatımla çeliştiği için **eklenmedi**. Seslendirmede abone çağrısı da aynı nedenle yok; abone öğesi bitiş ekranında. Short'un "İlgili video" alanı API ile ayarlanamıyor, Studio'da elle seçilir. Ayrıntı: `docs/KANAL_BIBEL.md` "Ambalaj". |
| 20.12.2026 | Videolarda konunun gerçek dönem görüntüsü (dönem filmi paketi). | Kanal sahibi istedi. Taramada 4 videoda yalnızca 1 film kesiti vardı; film zincirin sonundaydı. Kaynak yalnızca Internet Archive'ın belgesel koleksiyonları. Wikimedia Commons, Europeana ve Library of Congress videoları denendi, **eklenmedi**: Commons çoğunlukla aynı kayıtların düşük çözünürlüklü kopyası, Europeana'da çoğu 1909–1917 Bundesarchiv kaydı ve sayıca az, LoC'de konferans kayıtları. Koşul: Europeana ya da Commons'ta Almanya'nın savaş arası ve sonrası için açık lisanslı film koleksiyonu açılırsa yeniden bakılır. Ayrıntı: `docs/KANAL_BIBEL.md` "Dönem filmi". |
| 20.12.2026 | Kalite bekletmesi günün en iyi senaryosunu saklar; son saatte o yayınlanır (`src/held.py`). **21.12.2026'da değişti:** yeni konu yazılmaz, aynı senaryo onarılır. | Kanal sahibi istedi. Sabahki iyi senaryonun, kota bitince yazılan daha zayıf senaryolar yüzünden kaybolması bir bozulma olarak düzeltildi. |
| 16.12.2026 | Geliştirme haftalık değil. 2 ayda bir keşif yapılır, yalnızca devrim niteliğinde değişiklik uygulanır. | Keşif oturumunun deneme üretimi (yüklemesiz, üretim günü dışında) onaylı. PR'ı kanal sahibi birleştirir. |
| 16.12.2026 | Sağlık alarmı kuruldu. | Yalnızca haber verir, hiçbir ayarı değiştirmez. |
| 16.12.2026 | Hakemlerin yedeğini Gemini 3.5 Flash yerine Flash-Lite yapma önerisi **reddedildi**. Mistral Large 4 hakem listesinde **kalır**. **21.12.2026'da geçersiz:** NVIDIA modelleri kaldırıldı (kota paketi). | Gerekçe: MacroDroid ile sabah zamanında tetikleme yeterli olabilir. NVIDIA Mistral Large 4'ü 15.12.2026'da kapattı; bot onu 0 sn'de atladığı için zararsız. Yeniden önerilmez. Ancak sağlık alarmı sabah çalışmalarında da aynı zinciri (NIM yanıt vermez → hakem Gemini'ye düşer → kota biter → kısa video) tekrar tekrar gösterirse kanıtla birlikte kanal sahibine sorulabilir. Kanıt kaydı: 20.12.2026 09:10'da da görüldü (nemotron "DEGRADED", GLM boş yanıt; 3.5 Flash kotası 09:44'te bitti, senaryo bekletildi). |
| 16.12.2026 | MacroDroid asıl tetikleyici: Çarşamba ve Pazar 09:10, 13:10, 18:10 (Berlin). | GitHub cron yedek olarak kalır. Fine-grained token: yalnızca bu depo, yalnızca Actions okuma-yazma (16.12.2026'da yenilendi). Kurulum: `run_bot.yml` başındaki not. |
| 12.2026 | Paket 2 (her videoda 3 kapak ve 3 başlık; Studio'da elle "Test ve karşılaştır") **istenmedi**. | Kanal sahibine her videoda elle iş çıkaran öneriler yapılmaz. |
| kalıcı | Yazar zinciri kanal sahibinin onayı olmadan değişmez. | Son değişiklik 21.12.2026 (kota paketi). |
| kalıcı | Ücretsiz çözümler tercih edilir. | Örnek: Gemini faturalandırması yalnızca seçenek olarak anlatıldı, açılmadı. |
| kalıcı | Pexels API anahtarı vermiyor; anahtar istenmez. Pollinations kullanılmaz. | Ayrıntı `CLAUDE.md`'de. Videonun içinde yapay zekâ görseli yalnızca son çare olarak Cloudflare FLUX ile; kapak dosyalarında 24.12.2026 kararı (yöntem 3, ilgi çekici gerçek görselde 2). |
| kalıcı | Her paket ayrı bir PR'dır, PR'ları kanal sahibi birleştirir. Yükleme yapan test ya da canlı üretim onaysız başlatılmaz. | |
| kalıcı | Gizli değerler (token, anahtar, client secret) koda, sohbete ya da commit'e yazılmaz. | |

## Yapılanlar (özet)

| PR | Birleşme | İçerik |
|---|---|---|
| #39 | 14.12.2026 | Süre alt sınırı 8:30, kapak güvenlik denetimi, ambalajda reklam uygunluğu, yeni konu yasakları |
| #40 | 14.12.2026 | Konu puanlama ve içerikten anlatım yapısı seçimi |
| #41 | 14.12.2026 | Birincil kaynaklar: Wikisource, Internet Archive metni, Zeitungsportal sayfası |
| #42 | 14.12.2026 | Kanal analitiği: YouTube verisini otomatik çeken ayrı workflow |
| #43 | 14.12.2026 | Analitik: Türkçe trafik etiketleri, silinen videolar |
| #44 | 14.12.2026 | Öğrenen ayarlar: analitikten konu, seri ve yapı tercihi (30 belgeselden sonra) |
| #45 | 17.12.2026 | Sağlık alarmı ve bu günlük |
| #46 | 20.12.2026 | Kalite bekletmesi: günün en iyi senaryosu saklanır, son saatte o yayınlanır |
| #47 | 20.12.2026 | Dönem filmi: belgesel koleksiyonları + olay yılı, film dönemindeki konularda film öne alınır, stok kesitlerin yarısında önce dönem filmi |
| #48 | 20.12.2026 | Ambalaj: ad + çelişki başlığı, gerçek portreli kapak ve yıl, açıklamada ilgili belgeseller |
| #49 | 20.12.2026 | Ambalaj düzeltmeleri (Metropolis denemesi #84): merkezdeki kişi yalnızca kişi adı, kapakta başlığın yılı, ilgili videolarda tam sözcük, Europeana bağlantısında API anahtarı yok |
| #50 | 21.12.2026 | Short paketi: kapak görseli ve kanca sorusuyla açılış, Short cümlelerinde stok/KI yerine arşiv görseli, dikey Short kapağı; Paganini kaydı yeni Short'a bağlandı |
| #51 | 21.12.2026 | Yapay zekâ kapağı: gerçek görsele dayalı (yöntem 2), olmazsa tamamen yapay zekâ (yöntem 3); uzun video ve Short kapağı, video içeriği değişmedi. Eski uzun belgesellerin kapaklarını önizle / onaydan sonra yükle / geri al aracı |
| #52 | 21.12.2026 | Kota paketi: işler modellere bölündü (Helium yazar), senaryo bir gün önceden yazılır, zayıf senaryo onarılır, NVIDIA kaldırıldı |
| #53 | 21.12.2026 | Görsel denetimi: videoya girecek her arşiv ve stok görüntüsü cümleyle karşılaştırılır, uymayan kullanılmaz; kanıt kartları videoya eşit yayılır |
| #54 | 22.12.2026 | Yedek kapak: yapay zekâ kapağı üretilemezse kullanılan gerçek portrelerde (gravür, kalem çizimi) yüz artık beyazlamıyor |
| #55 | 22.12.2026 | Senaryo: ana kaynağın tamamı okunur, "bilinmiyor" cümleleri kaynakla karşılaştırılır ve sınırlanır, olguları denetlenmemiş senaryo üretim günü aynı konuda baştan yazılır, hikâyeyle ilgisiz olgular ayıklanır |
| #56 | 23.12.2026 | Senaryo: biten her adım saklanır, yarıda kalan çalışma sonraki saatte oradan devam eder; yazar modelleri yoğunken 1 ve 3 yerine 5 ve 15 dakika beklenir |
| #57 | 23.12.2026 | Görsel: konunun bütün serbest Commons fotoğrafları, yapay zekâ sınırı %10, stok fotoğrafına ayrı deneme hakkı. Short kapağı kendi olayının yazısı ve yılıyla; yer adı artık kişi sanılmıyor. Onarım yan olgu eklemez, son bölümün adı içeriğine uyar |
| #58 | 23.12.2026 | Görsel: olayın kendi filmi yoksa aynı konunun kamu malı dönem filmi, kesit boyunca VERGLEICHSFILM kartıyla (ad, yer, yıl) |
| #59 | 23.12.2026 | Kapak tarzı: ana olayın sayısı, olayın kendi nesnesi (kod metinde geçtiğini denetler), Short kapağında cümle ve kendi görüntüsü; Gundremmingen'in elle yapılan kapağı yenileme aracından korunur |
| #60 | 24.12.2026 | Kontroller depoya alındı (`python tests/run.py`), iki proje skill'i: üretim sonucunu gösterme ve PR paketi hazırlama; botun kodu değişmedi |
| #61 | 24.12.2026 | Kontroller her PR'da GitHub'da kendiliğinden çalışır, sonuç PR sayfasında yeşil ya da kırmızı işaret; botun kodu değişmedi |
| #62 | 24.12.2026 | Uzun video başlığında üç kalıp; konu etiketi ve anlatımda karşılığı olmayan "kayıp/gizli" sözü bir kez geri gönderilir |
| #63 | 24.12.2026 | Kapak: olayın kendi yeri ya da nesnesi, gerçek fotoğraf gibi; gerçek görsel yalnızca ilgi çekiciyse yeniden çizilir (insanlar olabilir, yüzleri tanınmaz); sönük görsel bir kez daha denenir |
| #64 | 24.12.2026 | Kapak gerçekçiliği: yapay zekâ kapağında hafif işleme, konu sağ yarıda ve yazıdan uzak, uydurma cihaz elenir |
| #65 | 24.12.2026 | Canlı kapak: güçlü ışık ve renk, soluk çizim yeniden denenir; özel cihaz yalnızca gerçek fotoğrafından, yoksa olayın yeri |
| #66 | 25.12.2026 | Short'un yayın saati 18:00 yerine 10:00 (ertesi gün, Berlin) |
| #67 | 25.12.2026 | Kapak çizimi: Cloudflare'ın geçici dolu sunucusu artık "kota bitti" sayılmaz, kısa bekleyip yeniden denenir; eski kapakta eksik yer tarifi bir kez geri sorulur |
| #68 | 25.12.2026 | Kural kartı, devir notu ve kartı ayarlarla karşılaştıran kontrol; botun davranışı değişmedi |
| #69 | 25.12.2026 | Gece üretimi: 00:30 günün ilk saati sayılır, gece biten belgesel 10:00'da yayına girer, tartışma yorumu yayından sonra yazılır |
| #70 | 25.12.2026 | Hak sayacı: üretim ve kapak önizlemesi harcadığı yapay zekâ haklarını `data/usage.json`'a yazar, kanal sahibinin paneli kalan hakkı oradan gösterir; botun davranışı değişmedi |
| #71 | 26.12.2026 | 27.12. senaryosu kaynağa göre düzeltildi (metin, başlık, kapak). Başlığın kişisi artık evlilik soyadı yüzünden kaçırılmıyor; kapak nesnesinde bileşik sözcük (Radiomikrofon ~ Mikrofon) kabul ediliyor |
| #72 | 26.12.2026 | #71'in senaryosu geri kondu: birleşme sırasında süren #96 numaralı çalışma durdurulunca eski senaryoyu üstüne yazmıştı. Çalışma artık yalnızca kendi değiştirdiği kayıt dosyalarını kaydeder |
| #73 | 26.12.2026 | Panel paketi: yanlış günde dışarıdan başlatılan çalışma video üretmez; her çalışmanın sonucu `data/runs.json`'da; deneme son videodan sonra da çalışır; videonun içindeki yapay zekâ çizimleri de sayılır |
| #74 | 26.12.2026 | Hak sayacı eksiksiz: yanıtı zaman aşımına uğrayan görsel denetimi de sayılır, her istek hemen dosyaya yazılır (iptal edilen çalışmada son 20 saniye kayboluyordu). Google'ın 25.12. sayımıyla fark, sayaç kurulmadan önceki iki kapak denemesiydi. |
| #75 | 27.12.2026 | Kurmaca görüntü gerçek belge diye gösterilmez: sinema filmi fotoğrafı, afişi, çizgi film ve canlandırma filmi alınmaz. Kanıt kartlarına yazılan olgu metinlerinin yazımı lektorat isteğinde birlikte denetlenir (ek istek yok). |
| #76 | 27.12.2026 | Kişi hikâyesinde kapak: ana kişi (yüzü gerçek fotoğrafından) ve olayın nesnesi birlikte, tasarım notlarına göre. Kalabalık fotoğrafta doğru kişi seçilir, canlı işleme yüzü yakmaz. Iva Toguri belgeselinin kapağı korunan kapaklara eklendi. |
| #77 | 27.12.2026 | Beş anlatım kuralı: ilk 30 saniyede ad, görevle anılan kişiler, cümlesine uyan tekrar görüntü, havaya göre müzik, Short'un yanıtlanan sorusu. Güçlü modellerden düzenli ek istek yok; Flash-Lite 1-2, görsel denetimi en çok ~150 istek. Pearl Harbor'ın kapağı korunan kapaklara eklendi. |
| #78 | 27.12.2026 | 50 parçalık müzik arşivi (Musopen, Kimiko Ishizaka), ses düzeyleri eşitlendi; eski 12 parçayla birlikte havaya göre çalar. Yapay zekâ isteği yok. |
| #79 | 27.12.2026 | Yeni bitiş ekranı: eski televizyon, bant kayıt cihazı ve dosya; video artık "VERWANDTE AKTE" yazısını kapatmaz. Hepsi kodla çizilir, yapay zekâ isteği yok. |
| #80 | 27.12.2026 | Düzeltme: PR 77'deki bir yazım hatası 1. bölümün yazılmasını engelliyordu, üretimden önce bulundu. Senaryo hattının tamamını sahte modelle çalıştıran kontrol eklendi (`tests/test_full_script.py`). |
| #81 | 27.12.2026 | Güçlü final, 2.-4. bölümde dönüm noktası, kırılmada ve son cümlede susan müzik, kapanışta anlatıcının tek cümlesi. Ek istek: yalnızca son zayıfsa yazara bir kez. |
| #82 | 27.12.2026 | Konu taşıyorsa finalden sonra anlatıcının tek düşüncesi. Yalnızca o videolarda iki ek istek (yazar ve eleştirmen); öbürlerinde istek yok. |
| #83 | 28.12.2026 | Short kendi kısa hikâyesini anlatır, konuyu bilmeyen bir okur ve olgu denetimiyle. Ek istek: senaryo gecesi 3-6 (yazar 1-2, olgu 1-2, Flash-Lite 1-2); Short seçimi isteği kalkar. |
| #84 | 28.12.2026 | Short'ta önce tek ana nokta yazılır, konuşulan cümleler kısalır (hedef 5-11 kelime); belgeselin kırılması ve finali saklanır, son cümle kapıyı açık bırakır. Düzenli ek istek yok. |
| #85 | 30.12.2026 | 30.12. senaryosu (Canossa) elle düzeltildi. Short en çarpıcı anla açılır, sıradan bir olayla bitmez; kral ve papa sayıları söylendiği gibi yazılır. Ek istek yok. |
| #86 | 30.12.2026 | Canossa kapağı: ana kişi Kral Heinrich, arkasında karlı kale kapısı. Kapaktaki kişi, senaryoda yazılıysa olayın gerçek yerinde çizilir. Ek istek yok. |
| #87 | 30.12.2026 | İlk dakika kuralı: yazar talimatı, kod denetimi (tekrar, ön tarih, cevabın ilk parçası), eleştirmen ve onarım. Kurala uymayan 1. bölüm en çok bir kez geri gider (güçlü modelden en çok 1 ek istek). İzlenme grafiği 100 noktalı. |
| #88 | 30.12.2026 | Yüklenen belgeselin ilk iki dakikasının metni konu hafızasında (`opening`). Ek istek yok; metin hazırlanamazsa yükleme sürer. |
| #89 | 31.12.2026 | Hata düzeltmesi: kapağı denetleyen ilk iki model yanıt vermeyince sıradakilere de sorulur (toplam süre 180-240 yerine 480 sn). |
| #90 | 02.01.2027 | 02.01. senaryosu (Schattendorf) elle düzeltildi. Başlık anlatıma karşı denetlenir; uzun kapak yazısı iyi başlığı düşürmez. Ek istek: senaryo gecesi 1, başlık yanlışsa en az 2 daha. Rubikon kapağı korunanlar listesinde. |
| #91 | – | Short hızlı başlar (çatışma ilk 10 saniyede); 04.01. Short'unun metni elle yeniden yazıldı. Belgeselde çatışma sorudan ve imzadan önce, ilk 10 saniyede; 03.01. filminin girişi elle yeniden yazıldı. Yeni istek türü yok; kurala uymayan Short en çok bir kez yeniden yazılır. |

Daha önceki işler için git geçmişine bakılır: outro, arşiv kaynakları, kanıt kartı, Stilbuch, kalite kapısı vb.

## Keşif raporları

Raporlar GitHub issue'larında tutulur ("Keşif raporu: AAAA-AA").
