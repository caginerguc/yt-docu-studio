# Kural kartı

Projenin sayıları, sınırları ve hata davranışları tek sayfada. CLAUDE.md bu dosyayı her oturumda kendiliğinden yükler.
**Bot bu dosyayı okumaz:** değerleri `src/config.py` ve iş akışları belirler. "Ayar" sütunundaki değerler
`tests/test_kurallar.py` ile kodla karşılaştırılır: ayar değişip kart değişmezse kontroller kırmızı olur. "Ölçüldü"
yazan bilgiler tarihlidir, eskiyebilir.
Ayrıntı ve gerekçe: `docs/KANAL_BIBEL.md`. Kararlar: `docs/GELISTIRME_GUNLUGU.md`.

## 1. Video

| Kural | Ayar |
|---|---|
| En az 8:30, kapanış dahil (reklam için 8 dakika gerekir) | `MIN_TOTAL_S=510` |
| Hedef 10:00 | `TARGET_TOTAL_S=600` |
| Olgu başına en çok 40 kelime (dolgu metin olmasın) | `WORDS_PER_FACT=40` |
| Short en çok 58 sn, anlatım 28-50 sn | `SHORTS_MAX_SECONDS=58`, `SHORTS_TARGET_S=(28, 50)` |
| Short kendi kısa hikâyesini anlatır: 5-9 cümle, aynı anlatıcı, belgeselin görüntüleri; konuyu bilmeyen biri anlamalı | `SHORT_STORY=True` |
| Short'un tek ana noktası olur, cümleleri kısadır: hedef 5-11 kelime, 14'ü aşan bir kez bölünmek üzere geri gider | `agents_editorial.SHORT_SENTENCE=(5, 11, 14)` |
| Short belgeselin kırılmasını, finalini ve başlıktaki sorunun cevabını söylemez; son cümle bir kapıyı açık bırakır | – |
| Short hızlı başlar: ilk cümle en çok 10 kelime, çatışma ilk 22 kelimede (yaklaşık 10 sn); yalnızca açıklayan cümle en çok 2 (bir kez geri gider, Short durmaz) | `agents_editorial.SHORT_OPENING=(10, 22)`, `agents_editorial.SHORT_BACKGROUND=2` |
| Short en çarpıcı anla açılır; son cümle hikâyenin sıradaki olayı değil, saklanan cevaba işarettir (bir kez geri gider) | – |
| Short belgeselden 1 gün sonra 10:00'da (Berlin) | `SHORTS_DELAY_DAYS=1`, `PUBLISH_LOCAL_TIME=10:00` |
| Kapanış animasyonu 20 sn | `OUTRO_LEN_S=20.0` |
| Belgeselin açılışı: olay, çatışma, soru, imza. Çatışma ilk 10 saniyede başlar (bir kez geri gider, üretim durmaz) | `CONFLICT_WITHIN_S=10` |
| Başlıktaki ad ilk 30 saniyede, bir şeyin olduğu cümlenin içinde açıklanır; boş tanım cümlesi yok | `NAME_WITHIN_S=30` |
| Başlık, kapak yazısı ve açıklama girişi anlatıma uymalı: bir kez yeniden yazılır, yine yanlışsa çalışma başlığı (üretim durmaz) | – |
| İlk dakika olayın içinde kalır: tekrar, teknik bilgi ve ön tarih yok, cevabın ilk parçası var (bir kez geri gider, üretim durmaz) | `FIRST_MINUTE_S=60` |
| Bir daha dönmeyen kişi adıyla değil göreviyle anılır | – |
| 2., 3. ve 4. bölümün ortasında gerçek bir dönüm noktası | – |
| Film en çarpıcı belgeli olguyla biter: son cümle kısa, ardından söz yok | `FINALE_MAX_WORDS=15` |
| Finalden sonra aforizma yalnızca konu taşıyorsa: insanın elinden bir şey gelmeyen ağır konular. Yaklaşık 3-4 videoda bir (kılavuz, sınır değil); yapay duruyorsa yok | `APHORISM=True`, `APHORISM_MAX_WORDS=12`, `APHORISM_PACE=3` |
| Büyük kırılmada müzik susar, sonra başka parça; son cümle de müziksiz | `MUSIC_TURN=True` |
| Kapanışta anlatıcıdan tek cümle, sonraki belgesele köprü | `OUTRO_VOICE=True` |
| Müzik konunun havasına göre: gerilim, ağır, sakin, aydınlık | `config.MUSIC_MOODS` (liste `docs/KANAL_BIBEL.md`'de) |

**Yazı tipleri** (hepsi ücretsiz lisanslı):

| Yer | Yazı tipi |
|---|---|
| Uzun kapak, grafik ve kart başlığı | DejaVu Sans Condensed Bold (`assets/fonts/Anton-Regular.ttf` eklenirse Anton) |
| Short kapağı | Anton (`assets/fonts/short/`) |
| Short altyazısı | DejaVu Sans |
| Kanıt kartı ve belge yazıları | Liberation Mono |
| Kapanış | DejaVu Serif ve DejaVu Sans Mono |

**Anlatıcı** değişmez: Google Chirp 3 HD, `GOOGLE_TTS_VOICE=Algenib`, hız `GOOGLE_TTS_RATE=0.94`, kalınlaştırma
`GOOGLE_TTS_PITCH=-1.2`.

## 2. Görüntü payları

Toplam kesit üzerinden. Hedef, sinematografın dağıtımıdır; gerçek pay konunun arşivde ne kadar bulunduğuna bağlıdır.

| Tür | Hedef ya da sınır | Ayar |
|---|---|---|
| Gerçek arşiv: fotoğraf, belge, harita ve film birlikte | hedef %65 | `SOURCE_MIX={'archive_photo': 0.65, 'stock_video': 0.30, 'ai_image': 0.05}` |
| Stok video ve fotoğraf (Pixabay) | hedef %30 | aynı ayar |
| Yapay zekâ görseli | hedef %5, en çok %10 | `AI_IMAGE_MAX_SHARE=0.10` |
| Olayın dönem filmi | ayrı yüzde yok: en çok 20 kesit, 10 film | `media_generator.ARCHIVE_FILM_CLIPS_MAX=20`, `media_generator.ARCHIVE_FILM_MAX=10` |
| Aynı konunun başka filmi (VERGLEICHSFILM) | en çok 10 kesit, bölüm başına 3 | `CONTEXT_FILM_CLIPS_MAX=10`, `CONTEXT_FILM_PER_ACT=3` |
| Kanıt kartı | en çok %30 | `EVIDENCE_CARD_MAX_SHARE=0.3` |
| Belge ve gazete sayfası | en çok 3 kesit | `DOC_SHOTS_MAX=3` |
| Tekrarlanan görüntü | önce %15, zorda %23 | `IMAGE_REUSE_MAX_SHARE=0.15`, `IMAGE_REUSE_LIMIT=0.23` |
| Tekrarlanan görüntü cümlesine uymalı | kesit başına en çok 8 aday sorulur | `IMAGE_REUSE_TRIES=8` |
| CC BY görsel (atıflı) | en çok 12 | `CC_BY_MAX_PER_VIDEO=12` |

Sıra: olayın kendi filmi → aynı konunun dönem filmi → gerçek fotoğraf → kanıt kartı → stok → yapay zekâ (son çare).
**Kurmaca gerçek belge diye gösterilmez** (27.12.2026): sinema filmi fotoğrafı ve afişi, çizgi film, canlandırma filmi hiç
alınmaz (`src/fiction.py`). Konusu film ya da oyuncu olan belgeselde (Metropolis) bu süzgeç kapalıdır.
Kapaklar ayrıdır: yapay zekâyla çizilir, gerçekçi ve canlı; özel cihaz yalnızca gerçek fotoğrafından. Kişi hikâyesinde ana kişi
ve olayın nesnesi birlikte (`COVER_PERSON_FIRST=1`): yüz gerçek fotoğrafından, yalnızca yaşamadığı bilinen kişide.

## 3. Arşivler: hangisi işe yarıyor

Ölçüldü: 06.-23.12.2026, art arda 7 konu (Hitler-Tagebücher, Nebra, Pearl Harbor, Iran-Contra, Metropolis, Paganini,
Gundremmingen; tekrar çalışmaları sayılmadı). "Sorgu" botun yaptığı arama, "videoda" seçilen görüntü sayısıdır.

| Kaynak | Sorgu | Videoda | Durum | Neden |
|---|---|---|---|---|
| Wikipedia (maddenin görselleri) | 20 | 64 | **çok iyi** | Görsel doğrudan konunun maddesinden gelir |
| Wikimedia Commons | 247 | 65 | **çok iyi** | En geniş havuz. Kaybın çoğu CC BY-SA lisansı ve küçük boyut |
| Europeana | 733 | 37 | **iyi** | Alman ve Avrupa müzeleri. 1950 sonrası az; 112 görsel inmedi: müzenin sunucusu reddetti (401, 403, 404) ya da dosya çok küçüktü |
| Met Museum | 345 | 18 | **konuya bağlı** | 18'in 12'si Paganini'nin kemanları. Modern konularda sonuçsuz; bazen 403 |
| Library of Congress | 208 | 7 | **çoğunlukla kapalı** | Sunucusu GitHub'ın makinelerine çoğu zaman yanıt vermiyor. 7 konunun 5'inde üst üste 4 yanıtsız istekten, 1'inde 403'ten sonra kapandı; kalanında 80 sorgu 0 sonuç verdi |
| Smithsonian | 362 | 5 | **zayıf** | ABD müze nesneleri ve doğa örnekleri; Alman konularıyla eşleşmiyor, lisansı uygun olan az |
| Deutsches Zeitungsportal | – | 2 | **yalnızca eski konular** | 1671-1950 arası ve olayın kesin günü gerekir. Yalnızca Metropolis'te (1927) kullanıldı |
| Internet Archive, film | – | 3 | **zayıf** | Belgesel koleksiyonları çoğunlukla Amerikan. Alman savaş sonrası olayları için uygun film bulunamadı. Aynı konunun filmi kuralı (PR 58) ilk kez 27.12. üretiminde (#99) çalıştı: 2 filmden 5 kesit |
| Internet Archive, kitap ve rapor | – | 0 | **zayıf** | Metropolis için New York rehberi buldu; denetim eledi, olgu alınmadı |

- **Gerçek arşiv payı** (hedef %65, hiçbirinde ulaşılmadı): Pearl Harbor %58, Metropolis %56, Nebra %51, Paganini %39,
  Iran-Contra %35, Gundremmingen %6, Hitler-Tagebücher %5. Yani sonucu en çok **konu** belirliyor: iyi belgelenmiş eski
  ya da Amerikan konuları zengin, 1950 sonrası Alman olayları lisans yüzünden fakir.
- Hitler-Tagebücher'de Europeana 134 sorguda 0 sonuç verdi, o çalışma ölçümü aşağı çeker.
- Lisans: kamu malı, CC0 ve CC BY alınır. CC BY-SA, NC, ND ve belirsiz lisans hiç alınmaz.
- Pexels anahtar vermiyor, Pollinations kullanılmıyor.
- Ölçümü yenilemek için: üretim günlüğündeki "Arşiv eleme dökümü" ve "Arşiv görselleri kaynak bazında" satırları.

## 4. Yapay zekâ hakları

| Araç | İş | Günlük hak | Yenilenme (Berlin) |
|---|---|---|---|
| Gemini 4 Helium, 4 Hydrogen | yalnızca senaryo ve Short'un hikâyesi (1-2 istek) | model başına 20 istek | 09:00 (Google hakkı Pasifik saatiyle gece yarısı yeniler) |
| Gemini 3.8, 3.6, 3 Flash | eleştirmen, olgu, kesit, başlık, kapak denetimi | model başına 20 istek | 09:00 |
| Gemini Flash-Lite | küçük işler (film konusu, kapaktaki kişi, Short'un sorusu ve anlaşılırlığı) ve son çare; senaryo yazmaz | 500 istek | 09:00 |
| Gemini Decision 2 | görsel cümleye uyuyor mu | 10.000 istek; dakikada 50.000 token | 09:00 |
| Cloudflare FLUX.2 | kapak çizimi; videoda son çare | ~7 görsel (10.000 neuron) | belgede 01:00; gözlem: 13-19 saat sonra hâlâ kapalı |

- **Sayaç:** üretim ve kapak çalışmaları harcadıkları hakkı `data/usage.json`'a yazar (`src/usage.py`); kanal sahibinin
  paneli Gemini sayısını 26.12.2026'dan beri Google'ın kendi ölçümünden okur; token, Cloudflare ve ses bu dosyadan gelir,
  Google okunamazsa Gemini de. Yazar Karşılaştırması sayılmaz.
- Gemini'de sınır **istek sayısıdır**. Güçlü modellerin günlük token sınırı kayıtlarda yok. Yoğunluktan (503) dönen istek
  de haktan düşer (25.12.2026'da Google'ın sayımıyla birebir doğrulandı: 3.6 Flash 14 yanıt + 6 yoğun = 20). İki istek arası `LLM_MIN_INTERVAL_S=12.5` sn (dakikada 5).
- **Yoğun saatler** (güçlü modeller, reddedilen istek payı; ölçüldü 13.-23.12.2026): 09-10 %56, 10-11 %41, 13-16 %50.
  Gece 00:30-01:15 %32 (26.12.2026, 38 istek: Helium 7'de 1, 3.8 Flash 8'de 6, 3.6 Flash 17'de 5). Eski modelle gece
  23-02 %0 (iki gece, 23 istek), 11-12 %0 (Kasım'da iki gün, 18 istek).
- Bir üretim en çok 4 kapak görseli çizer. Çizim hakkı bittikten sonraki yaklaşık bir gün çizim bekleme.

## 5. Takvim ve süre sınırları

| Gün (Berlin) | Ne olur |
|---|---|
| Salı, Cumartesi 00:30 | Senaryo yazılır (MacroDroid; GitHub yedeği 08:47 ve 13:47 UTC) |
| Çarşamba, Pazar 00:30, 11:10, 18:10 | Video üretilir (MacroDroid; yedek 08:17, 12:17, 16:17 UTC). 00:30 ilk, 18:10 son saattir |
| Çarşamba, Pazar 10:00 | Gece üretilen belgesel yayına girer (`LONG_PUBLISH_TIME=10:00`); daha geç biten hemen yayınlanır |
| Pazartesi, Perşembe, Cuma | Kapak önizlemesi yapılabilir. En uygunu Perşembe 09:00'dan sonra: Pazartesi ve Cuma günü harcanan Gemini hakkı, o gecenin senaryosunun hakkıdır |

| Sınır | Değer |
|---|---|
| GitHub işi | en çok 330 dk (GitHub'ın üst sınırı 360) |
| İlk deneme / ikinci deneme | 200 dk / 10 dk ara / 105 dk |
| Sessizlik | 20 dk hiç kayıt yazılmazsa teşhis dökümü yazılır, **çalışma durmaz** (`HANG_DUMP_S=1200`) |
| Tek Gemini isteği | 5 dk sonra kesilir (`LLM_HARD_TIMEOUT_S=300`) |
| Kapağa bakan işler | model başına 90 sn (`COVER_ASK_S=90`), toplam 8 dk (`COVER_CHECK_S=480`): ilk modeller yoğunsa sıradakilere de sorulur |
| Senaryo yazarı yoğunsa | 5 ve 15 dk beklenir (`WRITER_ROUND_WAITS_S=(300, 900)`), toplam en çok 1 saat (`WRITER_WAIT_TOTAL_S=3600`) |
| Dışarıdan başlatma (MacroDroid, panel) | Çarşamba ve Pazar dışında video üretmez (`PRODUCTION_WEEKDAYS=(2, 6)`, ertesi sabah `NIGHT_END_HOUR=8`'e kadar pay); bilerek için `takvim_disi` |
| Hazır senaryo | 5 gün geçerli, sonraki üretim gününe de kalır (`HELD_MAX_AGE_DAYS=5`) |

Acele yok: üretimin uzun sürmesi sorun değildir. Depo herkese açık olduğu için GitHub süresi ücretsizdir.

## 6. Hata kodlarında bot ne yapar

| Araç | Kod | Anlamı | Botun tepkisi |
|---|---|---|---|
| Gemini | 500, 502, 503, 504, zaman aşımı | yoğun | Hemen sıradaki model; önemli işlerde beklenip bir tur daha |
| Gemini | 429, günlük | hak bitti | Model o çalışmada bir daha denenmez |
| Gemini | 429, dakikalık | çok hızlı | Google'ın dediği süre beklenir (en çok 70 sn), aynı model |
| Gemini | 404 | model kapatılmış | Model o çalışmada bir daha denenmez |
| Gemini | yanıt kurala uymuyor | – | Hata modele yazılır; aynı model en çok 2, iş en çok 4 kez (`LLM_MAX_REJECTS=4`) |
| Cloudflare | 429, kod 3036 ya da 4006 | günlük hak bitti | Çizim durur, kapak gerçek arşiv görselinden basılır |
| Cloudflare | 429, kod 3040; 502-504 | sunucu geçici dolu | 15 ve 45 sn sonra yeniden (`ai_cover.BUSY_WAITS_S=(15, 45)`), sonra öbür model |
| Arşivler | 401, 403, 410, 429 | ret ya da hız sınırı | Kaynak o çalışmada kapanır, öbürleriyle sürer |
| Arşivler | üst üste 4 yanıtsız istek | erişilemiyor | Kaynak o çalışmada kapanır |
| Wikimedia dosyası | 429 | çok hızlı | Bekleyip yeniden dener |
| Decision 2 | 5 kez üst üste hata | erişilemiyor | Görsel denetimi o çalışmada kapanır, görseller denetlenmeden girer |
| Google ses | anahtar yok ya da hata | – | Anlatımın tamamı ücretsiz Edge sesiyle üretilir |
| YouTube | 500, 502, 503, 504, bağlantı | geçici | En çok 8 kez yeniden (`youtube_uploader.MAX_RETRIES=8`) |
| YouTube | diğerleri | kalıcı | Yükleme durur, üretim başarısız sayılır |
| Üretim | hata ile bitti | – | 10 dk sonra bir kez daha; olmazsa aynı günün sonraki saati |
| Üretim | çıkış kodu 2 | anahtar ya da ayar eksik | Yeniden denenmez, elle düzeltilmesi gerekir |

GitHub'daki yeşil işaret "video çıktı" demek değildir. Bakılacak satır "Yüklendi:".

## 7. Kalite eşikleri

| Kural | Ayar |
|---|---|
| Puan 5'in altındaysa senaryo onarılır, günün son saatinde yine de yayınlanır | `HOLD_MIN_SCORE=5` |
| Puan 4'ün altındaysa video gizli yüklenir | `PUBLIC_MIN_SCORE=4` |
| Bölüm 1-4'te en çok 3 dayanaksız "bilinmiyor" cümlesi | `OPEN_CLAIMS_MAX=3` |
| Tekrar ve boş kesit %25'i aşarsa video gizli yüklenir | `PUBLIC_MAX_WEAK_VISUALS=0.25` |
| Görsel puanı 0,5 ve üstü hemen, 0,3'ün altı hiç kullanılmaz | `IMAGE_FIT_STRICT=0.5`, `IMAGE_FIT_LOOSE=0.3` |
