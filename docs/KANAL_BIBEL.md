# Kanal-Bibel: Vor der Realität

Kanalın sabit kimliği. Koddaki değerler `src/config.py` içindeki kanal ayarlarından okunur. Bu dosya değiştiğinde
oradaki değerler de güncellenmeli.

## Kimlik

| Öğe | Değer | Kodda |
|---|---|---|
| Kanal adı | Vor der Realität (ekranda: **VOR DER REALITÄT**) | `config.CHANNEL_NAME` |
| Üst etiket | **AKTENARCHIV** | `config.CHANNEL_LABEL` |
| Yayın düzeni | Neue Akten jeden Mittwoch und Sonntag. | `config.CHANNEL_DESCRIPTION` |
| Akte numarası | Kanala yüklenen videoların sırası (AKTE 010 = onuncu video) | `history.next_case_no()` |
| Renkler | kâğıt `#1C1814`, bej `#E2D4BA`, soluk bej `#968A76`, kırmızı `#B2261E` | `src/outro.py` |

## Açılış (ilk 10 saniye)

YouTube Studio kitle tutma verisi (Aralık 2026): izleyicinin üçte ikisi ilk 20–40 saniyede çıkıyordu. Sonrasında
eğri düz gidiyordu. Bu yüzden belgeselin açılışı başlığın vaadini hemen verir.

**Belgeselin 1. perdesi, cümle sırası:**

| Sıra | Ne | Örnek |
|---|---|---|
| 1 | Başlığın vaat ettiği en çarpıcı belgeli olgu (sahne, atmosfer, geçiş yok) | „Albert Einsteins Maturitätszeugnis zeigt in Algebra und Geometrie die Bestnote.“ |
| 2 | Arkasındaki çatışma: haksızlık, tehlike, kim kime karşı (02.01.2027) | „Am Tag zuvor hat ein Gericht drei Männer freigesprochen, deren Schüsse einen sechsjährigen Jungen töteten.“ (Schattendorf) |
| 3 | Filmin asıl sorusu (film bu soruyu cevaplar) | „Warum gilt er trotzdem bis heute als schlechter Schüler?“ |
| 4 | Kanalın imzası, tek başına bir cümle | „Öffnen wir die Akte.“ |
| 5 | Yer ve tarihle sahne (tarihî şimdiki zaman), biri bir şey yapar | „Aarau, Oktober 1896. Ein Siebzehnjähriger erhält sein Zeugnis.“ |

- „Öffnen wir die Akte.“ hiçbir zaman filmin ilk cümlesi değildir; en geç 5. cümlede gelir.
- **Çatışma sorudan önce (02.01.2027, `CONFLICT_WITHIN_S`, YouTube'un önerisi):** anlatı planı açılıştaki olayın ardındaki çatışmanın
  olgusunu seçer (`conflict_fact_id`; kırılma ya da final değil), kod onu 1. bölüme alır ve imzadan önce, ilk 10 saniyede başladığını
  denetler. Başlıktaki adı yalnızca tanımlayan cümle („Canossa ist eine italienische Burg …“) de bulunur: açıklama, bir şeyin olduğu
  cümlenin içinde verilir. Öbür ilk dakika kurallarıyla birlikte en çok bir kez geri gider, kalan onarıma yazılır. Sebep: Canossa
  filminde kralın tahtını kaybetmek üzere olduğu ilk dakikada söylenmemişti; 16. saniyede izleyicinin %43'ü kaldı (önceki 14 filmin
  ortancası yaklaşık %65, Gundremmingen %84). İmza cümlesi kalır: son üç filmde (Gundremmingen, Tokyo Rose,
  Canossa) aynı yerde, 11-13. saniyedeydi, izleyici yine çok farklı tutundu.
- **Başlıktaki ad ilk 30 saniyede açıklanır (27.12.2026, `NAME_WITHIN_S`):** başlıkta izleyicinin bilmediği bir ad varsa kim
  ya da ne olduğu sade bir cümleyle söylenir. Iva Toguri belgeselinde "Tokyo Rose"un ne olduğu ancak 3:08'de söylenmişti.
  Anlatı planı adı ve onu açıklayan olguyu yazar (`title_name`, `title_name_fact_id`), kod olguyu 1. bölüme alır. Eksikse
  1. perde bir kez geri gönderilir, sonra eleştirmen ve onarım aynı sorunu görür. Filmin dönüm noktası olan olgu öne
  alınmaz. Üretim bu yüzden durmaz.
- **İlk dakika olayın içinde kalır (30.12.2026, `FIRST_MINUTE_S`):** sahneden sonra ne olduğu, kimin ne yaptığı ve neye mal olduğu
  anlatılır. Aynı bilgi başka sözlerle yinelenmez; teknik bilgi, kuruluş tarihi, izinler ve ön tarih 2. bölümden başlar. Cevabın ilk
  parçası (`first_answer_fact_id`; büyük kırılma ya da final değil) 1. bölümde söylenir. Gundremmingen ve Paganini'de izleyicinin üçte
  ikisi ilk dakikada çıkmış, cevap 2:41 ve 3:17'de başlamıştı. Kod tekrarları, sahneden en az iki yıl eskiye dönüşü ve ön tarihin haber
  verilmesini bulur (`minute_findings`); teknik bilgiye eleştirmen bakar, genel puan bundan düşmez. 1. bölüm öbür açılış kurallarıyla
  birlikte en çok bir kez geri gider, kalan sorun onarıma yazılır, üretim durmaz. Günlükte: "İlk dakika:".
- **Denetim (kod):** `stilbuch.opening_problems` sırayı denetler. `stilbuch.shares_subject` de ilk iki cümlenin
  çalışma başlığının konusunu taşıyıp taşımadığına bakar. Kurala uymayan 1. perde bir kez geri bildirimle yeniden
  yazdırılır. Hâlâ uymuyorsa ya da sonraki adımlar (olgu denetimi, lektorat) sırayı bozduysa imza cümlesi kodla
  yerine konur (`agents_editorial.repair_opening`). Olgu ve soru cümlelerinin yeri kodla değiştirilmez.
- **Eleştirmen:** kanca puanı (`hook_score`) yalnızca ilk üç cümleye (~15 sn) göre verilir: olay, çatışma, soru. İmza, atmosfer ya da
  sahneyle başlayan açılış en çok 5 alır.
- **Başlık uyumu:** SEO başlığı açılışın (ilk iki cümle) konusunu taşımak zorunda. Tıklayan izleyici vaadi ilk
  saniyelerde tanımalı.
- **İlk kesit = kapak görseli** (`THUMB_FIRST_SHOT=1`). İlk cümlenin ilk kesiti kapağın arka plan resmidir. Kaynağı
  kapak görselinin kaynağıdır: arşivse BEWEISSTÜCK kartı, yapay zekâysa KI-ILLUSTRATION etiketi. Kapak yedekten
  geldiyse (başka bir kesitin kopyası ya da boş tuval) ya da ilk cümle grafikse ilk kesite dokunulmaz.
- **Açılış kartı** „AKTE 062 · YER · YIL“ imza cümlesinde görünür (eskiden ilk cümlede). İmza yoksa eski kural
  geçerli: ilk üç cümleden grafik olmayan ilki. İmza cümlesi ve ardından gelen sahne cümlesi kanıt kartı almaz.

**Kişi adları (27.12.2026):** bir daha dönmeyen kişi adıyla değil göreviyle anılır ("eine weitere Sprecherin"). Aynı
belgeselde 35 saniyede altı ad ve üç takma ad geçmişti. Adı kalanlar: geri dönen kişiler, herkesin tanıdığı kişiler, kendi
sözü ya da tanıklığı aktarılanlar. Yazar kuralı baştan bilir; eleştirmen kalan adları yazar (`passing_names`), kod gerçekten
en çok iki komşu cümlede geçtiklerini sayar, onarım ve üslup adımı adı görevle değiştirir. Ek istek yok.

## Dönüm noktaları ve final (27.12.2026)

YouTube'un önerisinden alınanlar: giriş şablonu yok, doğrudan kanca; bölüm ortasında yeni bir gerilim; güçlü son.

- **Ara dönüm noktası:** 2., 3. ve 4. bölümler 2-3 dakika sürer. Anlatı planı her biri için o ana kadar duyulanı değiştiren bir
  olgu seçer (`turn_fact_id`), yazar onu bölümün ortasında anlatır. „Doch dann“ gibi duyurular yok, çelişkinin kendisi söylenir.
  Olgularda böyle bir şey yoksa boş kalır.
- **Final:** plan en çarpıcı olguyu filmin son cümlesine saklar (`finale_fact_id`); başka bölüm onu anlatmaz. Önce bilinmeyenler,
  sonra kısa bir dönüşle açılış sahnesi, en sonda bu olgu: en çok 15 kelime, ardından yorum, özet, ders ya da soru yok. Örnek
  (Gundremmingen'de son bölümün ortasında kaybolmuştu): „Es ist auf den Tag genau der 49. Jahrestag des Störfalls.“
- **Denetim (kod):** `ending_problems` zayıf sonu yakalar; 5. bölüm bir kez geri gönderilir, sonra eleştirmen (`ending_score`,
  yalnızca son üç cümle) ve onarım aynı sorunu görür. Düzelmezse üretim eldeki metinle sürer. Eşikler değişmedi.
- **Müzik (`MUSIC_TURN`):** büyük kırılmadan önce müzik susar, cümle sessizlikte söylenir, ardından aynı havadan başka bir parça
  başlar. Son cümle de müziksizdir; filmle kapanış arasındaki boşluk 4 yerine 2,5 saniyedir. Zayıf sonda eski yavaş sönüş.
- **Aforizma (`APHORISM`):** yalnızca konu taşıyorsa. Anlatı planı karar verir (`aphorism_fits`): suçsuz yere cezalandırılan
  insanlar, kaybedilen hayatlar, geç kalan ya da hiç gelmeyen itiraf. Nesne, sanat, teknik ve bilmece konularında yok. Kabaca
  3-4 videoda bir, ama sınır değil: gerekiyorsa arka arkaya iki videoda olur, gerekmiyorsa hiç olmaz. Bot eski aforizmaları
  hatırlar: aynı düşünceyi ve kalıbı tekrarlamaz, son 3 videoda kullandıysa yalnızca çok güçlü cümleyi alır. Güçlü finalden ve kısa bir sessizlikten sonra
  anlatıcının kendi cümlesi, en çok 12 kelime, müziksiz: „Eine Strafe lässt sich erlassen. Verlorene Jahre nicht.“ Öğüt,
  siyasi yargı, klişe, slogan, bilinen söz ve ünlü alıntısı yok. Yazar beş öneri yazar, eleştirmen birini seçer ya da hepsini eler; elenirse ya
  da final zayıfsa film olguyla biter. Metin denetimlerinden sonra eklenir, Short'a ve grafiklere girmez.

## Kapak

Kapak tıklamayı belirler: ilk tık gelmezse içerik ne kadar iyi olursa olsun izlenmez. Kapak arka planı artık en
büyük arşiv fotoğrafı değil, başlığa en uygun ve telefonda en okunaklı olanı (`src/thumb_pick.py`):

1. **Adaylar:** videonun arşiv fotoğraflarından yatay ve en az 1280 px olanlar. Film kareleri ve tekrar kullanılan
   görseller alınmaz. Dikey görsel yalnızca merkezdeki kişinin portresiyse ve en az 900 px yüksekse
   (`THUMB_PORTRAIT_MIN_H`) alınır (bkz. "Ambalaj"). Yeni indirme yapılmaz.
2. **Kod puanı:** her aday öneri listesindeki boyutta (168x94) ölçülür: karşıtlık, netlik, parlaklık. Belge ve
   harita gibi kâğıt ağırlıklı, çok karanlık ya da çok açık görseller puan kaybeder ve modele gösterilmez.
   Açılış cümlelerinin ve başlığın konusunun görselleri küçük bir artı alır; merkezdeki kişinin görseli daha büyük
   bir artı alır (logda "merkezdeki kişi").
3. **Görsel model** (`THUMB_JUDGE=1`): en iyi 4 aday (`THUMB_JUDGE_CANDIDATES`) gerçek kapak düzeniyle, yani
   yazı ve AKTE etiketi üzerindeyken, telefon boyutunda Gemini Flash'a gösterilir. Başlık ve kapak yazısı da
   verilir. Soru: "Hangisi başlığın vaadini bir bakışta anlatıyor?" Seçim ve Türkçe gerekçe loga yazılır
   ("Kapak seçimi (görsel model): …").
4. **Güvenlik:** model aynı bakışta her adayı denetler. Gamalı haç, SS rünleri, Nazi bayrağı ve nişanları
   (§ 86a StGB) ya da ceset, kan, yara, infaz veya şiddet anı gösteren aday kapak olmaz; küçük bir kol bandı ya da
   bayrak da sayılır. Bu görseller videonun içinde, anlatım eşliğinde kalabilir; kapakta dikkat çekmek için asla.
   Gösterilen adayların hepsi takılırsa sıradaki 4 aday denenir. Yine güvenli aday yoksa arşiv kapağı yapılmaz ve
   yedeğe geçilir; takılan görseller yedekte de kullanılmaz. Log: "Kapak güvenlik denetimi: … uygunsuz (…)".
5. **Yedek:** model cevap vermezse kod puanı karar verir (bu durumda güvenlik denetimi de yapılamaz, logda yazar).
   Uygun arşiv görseli yoksa eskisi gibi yapay zekâ (FLUX), stok ya da Wikimedia.
6. **Kontrol:** adaylar ve seçilen (kırmızı çerçeve) `output/thumbnails/candidates.jpg` panelinde; GitHub Actions
   kayıt paketinde (`kayitlar-<n>`) görülebilir.

Seçilen görsel aynı zamanda belgeselin ilk kesitidir (bkz. Açılış). Kapak dosyası artık bu görsele dayalı
yapay zekâ görseliyle basılır (aşağıda "Yapay zekâ kapağı"); videonun ilk kesiti gerçek arşiv görseli kalır.

**Düzen** (`src/thumbnail.py`):
- **Dikey portre** (`THUMB_PORTRAIT=1`): eskiden 16:9'a kırpılınca yüz kesiliyordu (Hugenberg portresinde yalnızca
  bıyık kalıyordu). Şimdi portrenin üst kısmı, yani baş ve omuzlar (`PORTRAIT_TOP`, `PORTRAIT_BAND`), kapağın tam
  yüksekliğinde sağda durur; genişliğin en çok %52'si (`PORTRAIT_MAX_W`), fazlası yanlardan kırpılır. Arkasında aynı
  görselin bulanık ve karartılmış hali. Portreye otomatik kontrast uygulanır (soluk kalem çizimleri okunur).
  Gravür ve kalem çizimlerinde yüz bembeyaz çıkmasın diye önce ölçülür: yüz çevresinde çok parlak alan (`GLARE_LEVEL`)
  ne kadar büyükse (`GLARE_FROM`–`GLARE_FULL`) kontrast ve ışık o kadar azalır, orta tonlar o kadar koyulur
  (22.12.2026: Paganini'de patlamış yüz alanı %53'ten %8'e indi; koyu tablolar ve yatay görseller değişmez). Yazı
  solda; portrenin zemine karışan sol kenarına biraz taşabilir (`PORTRAIT_TEXT_OVER`), yüze değmez. Yüz tespiti
  yok: portrelerde baş üst yarıdadır.
- **Yıl satırı:** kapak yazısının altında, beyaz ve siyah konturlu. Başlıkta yıl varsa o yıl (başlık ve kapak aynı
  yılı söyler); yoksa olayın yılı (`case_year`), o da yoksa etiketteki yıl. Yazının kendisi asla yıl taşımaz.
- **Etiket:** etiketteki yıl çıkarılır; geriye bir şey kalmazsa „AKTE 016“ (seri numarası) yazılır.
- `THUMB_PORTRAIT=0` eski düzene döner: yatay kırpma, yıl etikette.

### Yapay zekâ kapağı (21.12.2026)

Kanal sahibinin kararı, **yalnızca uzun belgeselin ve Short'un kapak dosyaları** için; sıra 24.12.2026'da değişti
(`src/ai_cover.py`, `COVER_AI=1`). Videonun içi değişmez: görüntüde gerçek arşiv önce, stok ve yapay zekâ kuralı
aynen; açılış kesiti ve Short'un açılış karesi gerçek arşiv görseli.

- **Sıra (24.12.2026, `COVER_OWN_FIRST=h,v`):** kapak konunun kendisini gösterir ve her anlamıyla ilgi çekicidir.
  Nükleer santral filminde yalnızca iki sıradan insanın fotoğrafı bulunduysa o fotoğraf çizilmez, santralin kendisi
  çizilir.
  - Kapak seçici (`src/thumb_pick.py`) seçtiği gerçek görsel için aynı cevapta "ilgi çekici mi" der (`striking`): hem
    başlığın konusunu göstermeli (olay, yer, nesne ya da merkezdeki kişi) hem yazısız da durdurmalı. Konuyla ilgisi
    olan sıradan insanlar, düz bina, hava fotoğrafı, makine salonu, belge ve harita değildir; kararsızsa hayır.
  - Merkezdeki kişi yaşamıyorsa ve gerçek fotoğrafı varsa önce o (27.12.2026, aşağıda "Kapak tasarım notları").
  - İlgi çekiciyse yöntem 2, olmazsa yöntem 3. Değilse yöntem 3; geçmezse ya da sönük kalırsa (`dull`) bir kez daha,
    başka açıdan. Sönük olan yedekte bekler, daha iyisi çıkmazsa kullanılır.
  - Soluk çizim (`colorfulness`, `COVER_MIN_COLOR=12`: gri 0, canlı çizimler 20-50) da sönük sayılır; bunu kod ölçer.
  - Konunun en önemli kısmı yazının altında kalıyorsa (`covered`) da bir kez daha, daha uzaktan çizilir; ikisinden az
    kusurlu olan kullanılır.
  - Hiçbiri geçmezse, Cloudflare kotası bittiyse ya da denetim yapılamazsa kapak gerçek arşiv görselinden basılır.
- **Gerçekçilik:** istem gerçek bir basın fotoğrafı tarif eder (`REALISM`: doğru oranlar, aşınmış malzeme, inandırıcı
  ışık; 3B çizim, illüstrasyon ve plastik yüzey yok). İlk bakışta yapay duran görsel denetimden geçmez.
- **Gerçeğine uyan cihaz ve araçlar (24.12.2026, `REAL_THINGS`):** anlatımdaki cihaz, araç, gemi ya da yapı gerçek
  türüyle tarif edilir (marka, model, sınıf, yıl). Neye benzediği bilinmiyorsa uydurulmaz, olayın yeri ya da görünüşü
  bilinen başka bir nesnesi seçilir. Uydurma ya da döneme uymayan cihaz (`invented`) kullanılmaz; ikinci deneme yeri
  gösterir, cihaz uzakta ve sade kalır.
- **Özel cihaz yalnızca gerçek fotoğrafından (24.12.2026):** şifre makinesi, ilk bilgisayar, ölçü aleti gibi kendine
  özgü bir cihazda senaryo cihazın adını (`thumbnail_device`, Short'ta `cover_device`) ve yedek olarak olayın yerini
  (`thumbnail_place_en`, `cover_place_en`) yazar. Videonun arşiv fotoğraflarından birinin adında cihaz geçiyorsa o
  fotoğraf referans verilir (yöntem 2) ve denetim ikisini karşılaştırır. Fotoğraf yoksa ya da çizim cihaza benzemezse
  kapakta yer görünür. Eski kapak yenilemede fotoğraf maddeden aranır (kamu malı ya da CC0). Örnek: Rubikon
  denemelerinde Crypto AG'nin cihazı yerine iki kez uydurma bir makine çizildi, denetim ikincisini yakalayamadı.
- **Canlılık (24.12.2026, `VIVID_LIGHT`, `COVER_VIVID=1`):** kapak gerçekçi ama sönük olmaz. İstem güçlü ışık ve sahnede
  gerçekten olan bir renk karşıtlığı ister; yangın, duman ya da fırtına anlatımda varsa o an çizilir. Kapak düzeni
  konuyu aydınlatır, kontrastı ve rengi güçlendirir, yalnızca yazının arkasını karartır; Short kapağında aynı işleme.
  Yakınlaştırma yok; uzun kapakta yazı en çok genişliğin %54'ü, konu sağ yarıda. Sarı ton ve sert keskinleştirme
  yalnızca gerçek arşiv görselinden basılan kapakta: çizimi yapay gösteriyordu.
- **Yöntem 2, gerçek görsele dayalı:** kapak seçicinin seçtiği gerçek arşiv görseli (`thumb_bg.jpg`) Cloudflare
  Workers AI FLUX.2'ye (`COVER_AI_MODELS`: flux-2-dev, yedek flux-2-klein-9b) referans olarak verilir. Ücretsiz
  günlük kota yalnızca **~7 flux-2-dev görseli** (21.12.2026 denemesinde doldu; ücretsiz planda istek reddedilir,
  ücret yazılmaz; 00:00 UTC'de yenilenir). Bir üretim en çok 4 görsel kullanır (yatay + dikey, en çok iki tur).
  HTTP 429 iki ayrı şeydir (25.12.2026): 3036/4006 = günlük hak bitti, o çalışmada bir daha denenmez; 3040 = sunucu
  geçici dolu, 15 ve 45 sn sonra yeniden denenir (çalışma başına en çok 3 dakika bekleme). Kayıtta kod ve ileti yazar.
  Belgede yenilenme 00:00 UTC, gözlem başka: 21.12. 13:33 UTC'de biten hak 22.12. 08:29'da, 24.12. 20:03'te biten hak
  25.12. 09:45'te hâlâ kapalıydı. Hak bittikten sonraki yaklaşık bir gün çizim bekleme.
  - Görsel merkezdeki kişinin fotoğrafı ya da portresiyse ve kişi yaşamıyorsa: yüz referanstan, ışık, renk ve ortam yeni,
    hikâyenin nesnesi (ör. keman) onunla birlikte ("Kapak tasarım notları").
  - Portre değilse: aynı sahne ya da nesne fotogerçekçi ve renkli. Görseldeki insanlar da çizilir (24.12.2026, kanal
    sahibinin izni): aynı sayıda, aynı yer, duruş ve giysiyle, aynı işi yaparken; yüzleri tanınmaz (arkası dönük,
    gölgede ya da bulanık). Kim oldukları ve yaşayıp yaşamadıkları bilinmediği için tanınır yüz üretilmez. Tanınır
    yüz, eklenen kişi ya da değişen eylem denetimden geçmez.
- **Yöntem 3, tamamen yapay zekâ:** planın kapak istemi (`thumbnail_prompt_en`: olayın kendi yeri ya da nesnesi).
  Gerçek kişinin yüzü çizilmez: denemede referanssız model Paganini'yi karikatürleştirdi, Flick için ilgisiz bir yüz
  çizdi.
- **Yaşayan kişi:** yaşayan (ya da yaşayıp yaşamadığı Vikipedi'den anlaşılamayan) kişinin yüzü üretilmez; portre
  modu yerine yöntem 3. Olay 1900'den eskiyse sorgu yapılmaz; değilse de.wikipedia kategorileri (Gestorben …).
  Ad Vikipedi'de o biçimde yoksa ("Iva Toguri") senaryonun kaynak maddesinin adı kullanılır.
- **Denetim:** her üretim görsel modele (Gemini, referansla birlikte) gösterilir: § 86a sembolleri, kan, ceset,
  şiddet anı, görselde yazı ya da sayı, bariz yapay zekâ hatası (eriyen yüz, fazla parmak) ve yöntem 2'de referanstaki
  kişi ya da nesneyle aynı mı. Geçmeyen kullanılmaz. Denetim yapılamazsa (kota, hata) yapay zekâ kapağı da
  kullanılmaz; kapak eskisi gibi gerçek arşiv görselinden.
- **Düzen aynı:** yazı, etiket, yıl, renkler `src/thumbnail.py` ile basılır (yapay zekâ görselde yazı yazmaz).
  Yatay görsel 1024x576, dikey 576x1024 üretilip büyütülür.
- **Short kapağı:** dikey yapay zekâ görseli denetimden geçtiyse ondan; yoksa açılış karesinden (gerçek arşiv).
- **Merkezdeki ad bir yer ya da kurumsa** ("Kernkraftwerk Gundremmingen") görsel portre değil sahnedir; ilgi
  çekiciyse yöntem 2 denenir (23.12.2026; Vikipedi maddesi kişi değilse). Önceden santral, yaşayıp yaşamadığı bilinmeyen bir kişi sanıldı,
  gerçek fotoğrafa dayalı yöntem atlandı ve Short kapağında ilgisiz izolatörler çıktı. Madde okunamazsa ad kişi
  sayılmaya devam eder: yaşayan birinin yüzü üretilmez.
- **Kayıt:** log "Kapak görseli: uzun: yöntem 2, Short: yöntem 2"; `history.json` içinde `cover` (`yz2`, `yz3`,
  `arşiv`); görseller `output/thumbnails/ai_cover.jpg` ve `ai_cover_v.jpg` (kayıt paketinde).
- **Beyan:** yükleme zaten sentetik medya işaretiyle (`containsSyntheticMedia`) ve açıklamadaki yapay zekâ notuyla
  gider.
- `COVER_AI=0` eski kapağa döner.

### Kapak tasarım notları (27.12.2026)

Kanal sahibinin örnekleri: Iva Toguri (kişi ve mikrofon), Paganini (kişi ve keman), Pearl Harbor (yanan gemiler). **Genel
çizgidir, katı kalıp değil** ("Aşırı sınırlandırma, genel hatlarıyla kural belirliyoruz").

1. **Tek bakışta hikâye:** kişi hikâyesinde ana kişi ve olayın nesnesi birlikte; olay hikâyesinde olayın en çarpıcı anı ya da
   yeri.
2. **Konu sağda, büyük ve aydınlık;** zemin koyu ve sade, solda yazıya yer.
3. **Güçlü ışık ve renk,** hikâyeye göre sıcak ya da soğuk.
4. **Yazı kısa:** 2-3 sözcük, solda altta; sarı, son sözcük kırmızı kutuda. Solda üstte küçük kırmızı etiket. Yıl olabilir.
5. **Gerçek fotoğraf gibi:** kişinin yüzü gerçek fotoğrafından ya da portresinden.

Duruş, giysi, mekân, renk ve nesnenin yeri (elde, önde, yanda) serbesttir.

Botun yaptığı (`COVER_PERSON_FIRST=1`):
- Merkezdeki kişi yaşamıyorsa ve kapak seçici onun gerçek fotoğrafını seçtiyse önce kişi ve nesne çizilir; fotoğrafın ilgi
  çekici olması gerekmez. Bot 27.12. belgeselinde Iva'nın fotoğrafını "sıradan" bulup yalnızca mikrofonu çizmişti.
- Kalabalık fotoğrafta doğru kişiyi Flash-Lite kaydın adından bulur, yalnızca onun kesiti örnek olur (`focus_person`, üretim
  başına bir istek); aynı yanıt nesneyi kapak isteminden seçer. Kişi kesin değilse kapakta yalnızca nesne olur.
- Yüz tuttuysa ama düzen kusurluysa ikinci çizim de kişiyle, yüz tutmadıysa yalnızca nesneyle. Short'ta aynı; Short başka bir
  olayı anlatıyorsa önce kendi nesnesi.
- **Kişinin yeri (30.12.2026):** kişi normalde döneme uyan sıradan bir odada çizilir. Senaryoda kişinin olaydaki gerçek yeri
  yazılıysa (`thumbnail_place_en`, cihaz yokken; yalnızca elle) orada durur ve ayrıca nesne istenmez: Kral Heinrich, Canossa'nın
  karlı kapısında. Denetim o yeri kusur saymaz, yer tanınmıyorsa çizimi sönük sayar.
- Canlı işleme kişili kapakta %30 uygulanır (`FACE_VIVID`): tamamı yüzü bembeyaz yapıyordu.
- Kalan sınırlar: yaşayan ya da yaşayıp yaşamadığı bilinmeyen kişinin yüzü çizilmez; kişi hiç yaşamadığı bir olayın içine,
  başka tanınan insanların yanına ya da silahla konmaz; Hitler'in yüzü kapağa çizilmez (portresi § 86a StGB kapsamında
  sembol sayılabilir).

### Kapak tarzı: sayı ve olayın kendi nesnesi (23.12.2026)

Örnek, kanal sahibinin YouTube Studio'da yaptığı Gundremmingen kapakları: uzun videoda "280 °C GEFLUTET" ve paslı
vanalar, Short'ta "265 Grad heißes Wasser: Der vergessene AKW-Unfall von 1975" ve basınç göstergesi. Bot aynı videoya
"BLOCK A ENDE" ve ilgisiz izolatörler koymuştu.

- **Uzun kapağın yazısı** yine 2-3 sözcük. Ana olayın çarpıcı bir sayısı varsa sayı + birim + anahtar sözcük
  ("280 °C GEFLUTET", "3 METER WASSER"). Anlatımdaki sayılar cümleleriyle isteme eklenir. Yan ayrıntının sayısı
  kullanılmaz; kişi hikâyesinde kişiyle ilgili sözcükler daha güçlüdür. Kapaktaki her sayı (tek haneli de) anlatımda
  rakamla geçmeli. Sayı ve birimi aynı satırda kalır.
- **Görüntüdeki konu** olayın kendisinden (`COVER_IMAGE_RULES`), hangisi daha ilgi çekiciyse: filmin yeri (nükleer
  santral: alacakaranlıkta reaktör binası) ya da belirleyici andaki nesne (sıcak su kazasında vana, banka soygununda
  kasa kapısı). Anlatımın söylemediği yangın, patlama ya da yıkım çizilmez. Genel simge (kablo, izolatör, dişli, kum saati) yok. Model nesnenin adını anlatımdan yazar
  (`thumbnail_object`, `cover_object`), kod metinde geçtiğini denetler; geçmiyorsa bir kez geri gönderir. Bileşik
  sözcüğün son parçası yeter: metindeki „Mikrofon“ „Radiomikrofon“u karşılar. Yazı ya da
  ölçek gerektiren nesneler (gazete, saat, basınç göstergesi) istenmez: yapay zekâ rakamları bozuyor.
- **Short kapağı** merak uyandıran bir cümle taşır (`cover_text`, 4-10 sözcük, en çok 62 karakter): dar kalın yazı
  tipi (Anton, SIL OFL, `assets/fonts/short/`), sayı sarı, gerisi beyaz, yıl altta kırmızı kutuda. Yazım denetiminden
  geçer. Cümle kurallara uymazsa Short'un başlığı aynı düzende basılır.
- **Short'un görüntüsü** kendi isteminden (`cover_prompt_en`). Short belgeselinkinden başka yılda bir olayı
  anlatıyorsa önce kendi nesnesi çizilir, çünkü belgeselin gerçek görseli yanlış olayı gösterir. Aynı olaysa sıra
  uzun kapağınkiyle aynı.
- **Denetim:** yöntem 3 görselinde istenen nesne ilk bakışta tanınmalı; kana benzeyen kırmızı leke ve sıçrama elenir.
  Üretim sınırı aynı: bir çalışmada en çok 4 görsel. Denetim çağrısı en çok 4.

**Eski kapakları yenileme** (`src/cover_refresh.py`, Actions > "Eski kapakları yenile"): yalnızca herkese açık uzun
belgeseller, Short'lar hariç. Kanal sahibinin kendi kapakları (Paganini, Gundremmingen, Iva Toguri) ve beğenip bıraktığı Pearl Harbor kapağı (`KEEP`) ve daha önce yenilenenler atlanır.
1. `onizleme`: hiçbir şey yüklenmez. Şu anki kapağın yazısı, etiketi ve yılı görsel modelle okunur; kişi videosunda
   yaşamayan kişinin Vikipedi portresi, olay videosunda kişi olmayan ana maddenin görseli referans olur; aynı
   yöntem 2/3 ve denetim. En düşük tıklama oranından başlar. Kayıt paketinde (`kapak-onizleme-<no>`) eski | yeni
   panelleri ve `plan.json`.
   - Referans yalnızca **kamu malı ya da CC0**: yenilenen kapak açıklamaya atıf eklemez, CC BY atıf ister.
   - Kişi portresi: de ve en Vikipedi ana görseli, sonra adında kişinin adı geçenler; dikey ya da kareye yakın
     olmalı, anıt, heykel, büst, mezar, plaket, pul, imza, bina, para atlanır (ilk denemede Zuse'ye anıt, Flick'e
     yatay mahkeme salonu seçilmişti).
   - Kapakta özel cihaz varsa olayın yeri de istenir; eksikse bir kez geri sorulur (25.12.2026: Rubikon'da yer
     tarifi boş gelince kapak hiç çizilmedi).
   - Cloudflare kotası (~7 görsel/gün) dolunca durur, kalanlar sonraki önizlemede: yenileme birkaç güne yayılır.
   - Üretim günlerinde (Çarşamba, Pazar; Berlin) çalışmaz: kotalar belgesele kalır. En iyi saat UTC 08-10 (öğleden
     sonra Gemini sık sık 503 veriyor).
2. `yukle` (kanal sahibi panelleri gördükten sonra; `onizleme_run` = önizleme çalışmasının kimliği, `videolar` ile
   seçim): önizlemedeki dosyaların aynısı yüklenir. Önce şu anki kapak `data/kapak_yedek/<id>.jpg`'ye yedeklenir
   (ilk yedek korunur), kayıt `data/cover_refresh.json`.
3. `geri_al`: yedekteki eski kapak geri yüklenir.

**Ambalajda reklam uygunluğu:** başlık, kapak yazısı, kapak etiketi, Short kancası ve açıklama girişi şiddeti ya
da ölümü ayrıntısıyla öne çıkaran sözcük taşımaz (Leiche, Blutbad, blutig, Folter, Hinrichtung, grausam …;
liste `stilbuch._GRAPHIC_DE`). Olay adıyla ve belgelerin söylediğiyle, ölçülü anılır. Anlatım şiddetten açıklayıcı
biçimde söz edebilir. Tıklama tuzağı sözcükleri ayrıca yasak (`stilbuch.TITLE_BANNED_DE`).

## Ambalaj: başlık ve ilgili belgeseller (20.12.2026)

Kaynak: YouTube Creators'ın resmî SSS videosu ("The Algorithm and Performance FAQs") ve yardım sayfaları.
Öneri sistemi izleyicinin tepkisine bakar: sunulduğunda seçilmek (tıklama), izlenme süresi ve oranı, beğeni,
anketler; ayrıca kişiselleştirme (bu kanaldan ya da konudan ne kadar izlendiği, birlikte izlenen videolar).
Etiketler "önemli değil"; yükleme sıklığı ve saati uzun vadeli başarıyla ilişkili değil; seriler eski bölümlerin
izlenmesini sağlar. Kanal analitiğinde (22.11–19.12.2026) gösterim başına tıklama %2,55'ti.

- **Merkezdeki ad** (`src/packaging.py`): anlatımda en çok cümlede geçen kişi (önce kilit kişiler, yoksa aranabilir
  adlar; en az 3 cümle). Kaynaktaki tam ad anlatımda geçmiyorsa anlatımın kullandığı kısa ad sayılır (`spoken_name`:
  „Iva Ikuko Toguri D’Aquino“ → „Iva Toguri“; 26.12.2026'da başlık bu yüzden yan kişiye kurulmuştu). Plan'a
  `central_figure` olarak yazılır. Log: "Merkezdeki ad (başlık ve kapak): …".
  Alanı olmayan eski planlarda (plan_run) kesitlerin konu adlarından yalnızca kişi adı gibi olanlar sayılır
  (`looks_like_person`): Metropolis denemesinde (#84) yedek yol filmin adını merkezdeki kişi sanmıştı.
- **Başlık formülü: AD + ÇELİŞKİ.** Merkezdeki ad 1. bölümde geçiyorsa başlık o adı taşımak zorunda (kod denetimi).
  Kalıplar: „Warum [Ad] [beklenmeyeni yaptı]?“, „[Ad] [A yaptı] – warum dann [B]?“, „Der wahre Grund, warum [Ad] …“.
  Çelişki uydurulmaz, belgelerden gelir. Tıklama tuzağı sözcükleri (`stilbuch.TITLE_BANNED_DE`) ve tamamı büyük
  harfli başlık yasağı sürer.
- **Başlık kalıpları (24.12.2026).** Kaynak: YouTube Studio'nun kanala verdiği analiz (son 30 gün, bu nişte kendi
  kanalının ortalamasını en az ikiye katlayan 89 video). Başlık, adı içinde taşıyan TEK cümledir; filmin ana hattına
  uyan kalıp seçilir:
  1. **Neden / Nasıl** (varsayılan): en beklenmedik somut ayrıntı tek soruda.
  2. **Kayıp ya da gizli şey:** yalnızca film gerçekten kayıp, saklı ya da bulunmuş bir şeyi anlatıyorsa; şey ve yer
     adıyla, belirsiz gizem sözü olmadan.
  3. **İki aşama:** çarpıcı olgu, tire, sonra ne olduğu („[Ad] [A yaptı] – was wurde aus [B]?“). Yalnızca en az bir
     bölüm bu sonrasını anlatıyorsa.

  Kod denetimi: başta iki noktalı konu etiketi (`stilbuch.title_label`) ve anlatımda karşılığı olmayan
  „verschollen / geheim / vergessen“ sözü (`stilbuch.hidden_unbacked`) **bir kez** geri gönderilir; ikinci cevapta
  hâlâ varsa üretim durmaz, log'da „konu etiketi kaldı“ yazar. Neden: 24.12.2026'da analitikteki 16 belgeselin
  16'sı da etiketle başlıyordu („Iran-Contra: Warum …“), YouTube'un 9 örneğinden 1'i. Etiket yasağı 20.12.2026'dan
  beri istemdeydi ama aynı istem „adla başla“ diyordu ve kod bakmıyordu. Short başlıkları değişmedi.
- **Başlık doğru mu (02.01.2027).** Başlığı yazandan başka bir model (`_packaging_wrong`, iş adı `packaging-truth`) başlığı, kapak
  yazısını ve açıklamanın ilk cümlelerini anlatımın tamamıyla karşılaştırır: kim, kime, ne yaptı; neden ve sonuç doğru mu. Sorun
  varsa paket, bulunan yanlışlar yazılarak **bir kez** yeniden istenir ve yeniden denetlenir. Hâlâ yanlışsa: başlık → etiketi atılmış
  çalışma başlığı, kapak yazısı → „WAS GESCHAH?“, açıklama → filmin ilk üç belgeli cümlesi. Denetim yapılamazsa paket olduğu gibi
  kalır. Log: "Başlık denetimi: …". Neden: 02.01.2027'de başlık, beraat eden sanığın adliyeyi yaktığını söylüyordu.
- **Kapak yazısı:** başlığı tekrar etmez, yıl taşımaz; ER/SIE/IHN kullanabilir („ALLE WARNTEN IHN“). En çok 3 sözcük ve 20 karakter:
  uzunsa bir kez geri gönderilir, sonra kod kısaltır; iyi bir başlık yalnızca bu yüzden atılmaz. Geri gönderilen her başlık log'a
  yazılır ("Geri gönderilen başlık: …").
- **Kapak portresi:** merkezdeki kişinin gerçek arşiv portresi. Görselin başlığı kişiyi adlandırmalı; yalnızca
  aranan sorgu olması yetmez. Kapak denemelerinde (20.12.2026) arşiv araması „Fritz Lang“ için iki giysi („Hemd,
  lang …“, „Lang mouwloos vest“), „Rosa Luxemburg“ için bir gül („Rosa arduennensis“), „Konrad Adenauer“ için bir
  köprü getirdi. Kural (`media_generator.person_name_fits`): kişi adı gibi bir sorguda (2–4 büyük harfli sözcük)
  4 harfli ya da daha kısa soyad tek başına yetmez, ad bütün olarak geçmeli („Fritz Lang“, „Lang, Fritz“); bu
  soyadlar Almanca ve Felemenkçede sıradan sözcüktür (Lang, Kohl, Mann, Bach). Video içi eşleşmede yer ve nesne
  sorguları bu kuraldan muaf („Berlin Wall“ → „Berliner Mauer“). Kapakta daha sıkı: adın kendisi başlıkta geçmeli
  ve adı taşıyan yer ya da kurum („Konrad-Adenauer-Brücke“) kişi sayılmaz. Görsel model de merkezdeki kişiyi bilir:
  tanınır yüz öne geçer. Bilinen sınır: adı taşıyan nesne tiresizse („Rover, Marie Curie“) koddan geçer, onu
  görsel model eler.
- **Açıklamada ilgili belgeseller** (`RELATED_VIDEOS=1`): bölümlerden sonra, kaynaklardan önce.

  ```
  Weitere Akten aus dem Archiv:
  ▸ <başlık>: https://youtu.be/<id>
  ▸ <başlık>: https://youtu.be/<id>
  Die ganze Reihe „<seri>“: <oynatma listesi>
  ```

  Kanalın herkese açık uzun videoları okunur (Short'lar ve işlenmemiş videolar hariç). Puan: ortak konu sözcüğü
  (kısaltmalar dahil, UFA gibi), aynı seri, yakın yıl (±15) ve izlenme. Sözcükler tam karşılaştırılır (en az 6
  harflik ön ek de sayılır: Hugenberg ~ Hugenbergs); 5 harflik kök kullanılmaz, çünkü denemede „Harbou“ ile
  „Harbor“ aynı köke düşüp Metropolis'i Pearl Harbor'a bağladı. Berlin, Deutschland gibi kanalın hemen her
  konusunda geçen sözcükler tek başına ilgi kurmaz. En çok 2 video; hiçbiri yeterince yakın
  değilse en çok izlenen tek video. YouTube okunamazsa üretim kayıtlarından seçilir. Seri oynatma listesi yalnızca
  okunur, yoksa satır yazılmaz. Videoların kendi bölümleri ve sabit yorum sorusu yerinde kalır.
- **Abone olma çağrısı:** seslendirmede yok (hitapsız anlatım, 05.12.2026). Abone öğesi outro'nun bitiş ekranında.

## Süre

Video ortası reklam yalnızca 8 dakika ve üzeri videolarda açılabiliyor (para kazanma açılınca Studio'da yükleme
varsayılanlarında bir kez açılmalı). Aralık 2026'daki 5 videonun üçü 8:30'un altındaydı (6:22, 7:34, 8:04).

- **Alt sınır** `MIN_TOTAL_S=510` (8:30, kapanış dahil), **hedef** `TARGET_TOTAL_S=600` (10:00).
- **Kelime hedefi ölçümden:** her yüklemede kelime sayısı, yazar bütçesi ve ana video süresi konu hafızasına
  yazılır (`words`, `word_budget`, `main_s`, `total_s`). Son 5 videonun ortancasıyla dakikadaki kelime
  (`history.video_wpm`, başlangıç 117) ve yazarın bütçeye göre verimi (`history.writer_yield`, başlangıç 0,79)
  hesaplanır. Bütçe olgu başına 40 kelime (`WORDS_PER_FACT`; 21.12.2026 öncesi 55), 8:30 ile 10:00 arasında kalacak şekilde sınırlanır.
- **Uzatma:** senaryo alt sınıra yetmiyorsa gövde bölümleri (2–4) uzatılır, en fazla iki tur. Kanca (1. bölüm)
  sıkı kalır. Olgu denetiminden önce %6 payla denetlenir. Olgu denetimi, tekrar temizliği, üslup onarımı ve son
  olgu denetimi cümle sildiyse metin bunlardan sonra paysız yeniden denetlenir; uzatma olursa olgu denetimi
  yeniden çalışır. Uzatma yalnızca olgulardan yapılır, dolgu istenmez.
- **Güvenlik ağı (render):** video birkaç saniye kısa kalırsa perde geçişlerine (müzikli nefes) perde başına en
  çok 4 sn ve sona en çok 4 sn eklenir (toplam en çok 20 sn). Açık daha büyükse hiç eklenmez, tempo boşuna
  yavaşlamaz. Alt sınırın altında kalan video yine yüklenir; logda ve Actions özetinde "Video kısa" uyarısı çıkar.

## Konu seçimi: yasaklar

Komplo efsaneleri, nefret anlatıları, süren soruşturma ya da yaşayan bir kişi hakkında suçlama zaten yasak. Ek
olarak (14.12.2026): çekiciliği vahşet ayrıntısı (işkence, sakatlama, ceset, istismar) olan konu; sağlık, finans ya
da hukuk tavsiyesi niteliğindeki konu; güncel siyasi tartışması süren konu. Şiddet bir hikâyenin parçası olabilir,
çekiciliği olamaz.

## Konu seçimi: puan (14.12.2026)

Araştırmacının önerdiği adaylar (engel listesi ve geçmiş benzerliğinden sonra) ölçülebilir verilerle sıralanır,
en iyi 4 aday sırayla denenir (`src/topic_score.py`). Her ölçüt 0-10; veri gelmezse o ölçüt nötr (5) sayılır ve
konu seçimi durmaz.

| Ölçüt | Ağırlık | Nasıl |
|---|---|---|
| İlgi | 0,25 | Ana Wikipedia maddesinin son 12 aylık günlük ortalama okunması (100/gün = 5, 1.000/gün = 7,5). Almanca madde yoksa İngilizce okunmanın beşte biri. |
| Kalıcılık | 0,20 | En zayıf ayın 12 ay ortalamasına oranı. Tek seferlik haber patlaması düşük puan alır. |
| Görsel | 0,20 | Wikimedia Commons'ta konu adıyla bulunan dosya sayısı (10 = 3,5; 100 = 6,7; 1.000+ = 10). |
| Boşluk | 0,15 | YouTube'da son 3 yılda 100 binden fazla izlenmiş Almanca video sayısı: 0 = 10, 1-2 = 7, 3-5 = 4, fazlası = 1. Kota için yalnızca öbür puanlara göre en iyi 3 aday (~300 birim). |
| Yıldönümü | 0,10 | Konu 14-45 gün sonraki bir yıldönümüne bağlıysa 8, yuvarlaksa (25'in katı) 10, değilse 5. |
| Merak | 0,10 | Araştırmacı modelin merak puanı. |

Toplam, kanıt riskiyle çarpılır: düşük 1,0, orta 0,9, yüksek 0,75. Logda her aday için bir satır: „Konu puanı:
…“; seçilen konunun puanı `data/history.json`'a (`topic_score`) yazılır.

- **Yıldönümleri:** Wikipedia „Bu gün“ akışından 14-45 gün sonrası okunur ve araştırmacıya sinyal olarak verilir
  (önce yuvarlak yıldönümleri; doğum/ölüm yalnızca yuvarlaksa). Yıldönümü güçlü bir hikâyeye bonus, zayıf bir konuyu
  seçtirmez. Araştırmacının yazdığı tarih akışta yoksa sayılmaz.
- **Ağırlıklar elle:** otomatik öğrenme yok. YouTube Analytics verisi ~30 videoya ulaşınca ağırlıklar
  elle gözden geçirilir.
- Kapatma: `TOPIC_SCORING=0` (eski sıra: kanıt riski, sonra merak), yalnızca YouTube ölçümü: `TOPIC_GAP_ENABLED=0`.

## Anlatım yapısı (14.12.2026)

Beş bölüm her videoda aynı; yapı bölümlerin nasıl anlatılacağını belirler. Araştırmacı her aday için içeriğe uyan
yapıyı önerir:

| Yapı | Ne zaman |
|---|---|
| `ermittlung` | İz süren soruşturma: her bölüm bir soruyu cevaplar, daha büyüğünü açar (örtbas, dolandırıcılık, açıklanamayan olay). |
| `zeitsprung` | İki zaman: tarihî an ve yıllar sonraki yeniden keşfi (buluntu, arşiv açılışı). |
| `gegenspieler` | Belgelenmiş iki karşı taraf (kişi, kurum, devlet). |
| `rueckwaerts` | Bilinen sonuçla açılır, nedenlere geri gider. |
| `countdown` | Kayıtlar belirleyici bir andan önceki günleri/saatleri tarihliyorsa geri sayım. Yalnızca olgulardaki zaman işaretleri; saat uydurulmaz. |
| `objekt` | Tek bir nesne, belge ya da buluntu filmi taşır: ne olduğu, kimin yaptığı, başına ne geldiği, neyi kanıtlayıp neyi kanıtlayamadığı. |
| `legende` | Kanalın imza formatı „Legende vs. Akte“: araştırmacı yaygın bir efsane bulduysa ve olgular onu anlatıyorsa. |

Seçim sırası: efsane olgularda geçiyorsa `legende`; yoksa araştırmacının önerisi; öneri yoksa ilk dört genel yapıdan
biri (konu kimliğine göre sabit). **Tekrar sınırı:** son 2 videoda kullanılan yapı seçilmez (`legende` dahil);
yerine sıradaki seçenek gelir. Açılış ritüeli bundan bağımsızdır, her videoda aynıdır. Kullanılan yapı
`data/history.json`'a (`structure`) yazılır; logda „yapı=… (gerekçe)“.

## Birincil kaynaklar (14.12.2026)

Kanalın vaadi „belgeler ne diyor“. Araştırmacı Wikipedia kaynaklarını bulduktan sonra belgelerin kendisini de arar
(`src/primary_sources.py`). **Bonus, kural değil:** belge bulunamazsa konu yalnızca Wikipedia ile üretilir; „belge
yoksa konuyu at“ kuralı bazı günleri videosuz bırakırdı.

| Kaynak | Ne | Senaryoda | Videoda |
|---|---|---|---|
| Wikisource | Wikipedia maddesinin kendi Wikisource bağlantıları: yasa, mektup, konuşma, telgraf. Elle yazıya geçirilmiş metin; „unkorrigiert“ sayfalar alınmaz. En çok `WIKISOURCE_MAX` (2). | Belgeden 1-4 olgu, belgenin sözü olarak ve tarihiyle („In der Depesche vom 13. Juli 1870 heißt es, …“). | ORIGINALZITAT kartı: belgenin özgün cümlesi, damga, belge adı ve yılı. |
| Internet Archive | Telifsiz kitap ve resmî raporlar (NOT_IN_COPYRIGHT ya da kamu malı lisansı), olay yılının 30 yıl öncesi ile 60 yıl sonrası arası. Yalnızca konunun geçtiği pasajlar (en çok 12.000 karakter). `ARCHIVE_TEXTS_MAX` (1). | Aynı. | ORIGINALZITAT kartı; alıntıda OCR hatası varsa kart yok. |
| Deutsches Zeitungsportal | Olay günü ve sonraki 3 günün gazete sayfaları (1671-1950, ilk 4 sayfa). Yalnızca kamu malı (PDM) ya da CC0; telifli, lisansı bilinmeyen, CC BY-SA sayfa alınmaz. `NEWSPAPER_MAX` (1). | Tek olgu sayfanın künyesi: „Am 19. Oktober 1906 erwähnte die Zeitung „Großenhainer Tageblatt“ aus Großenhain auf Seite 1: „Hauptmann“.“ | Sayfanın kendisi (BEWEISSTÜCK · ZEITUNG): iki kesitli cümlede önce gazetenin adı ve tarihi, sonra adın geçtiği makale. |

Kurallar:
- **Fraktur OCR'ından alıntı yok.** Eski gazetelerin OCR metni okunamaz (bozuk sözcük oranı %8,5, sütunlar karışık);
  modele hiç verilmez, sayfa yalnızca görüntü olarak gösterilir. Internet Archive metni de okunabilirlik süzgecinden
  geçer (bozuk sözcük en çok %7; İngilizce raporlar ~%1, Almanca kitaplar %3-5).
- **Aynı alıntı denetimi:** belge olgusunun alıntısı belgede birebir geçmeli (Wikipedia olgularıyla aynı kural).
  Doğrulanmış olgusu kalmayan belge kaynak listesine girmez.
- **Gazete araması için tarih:** araştırmacı olayın gününü (`key_date`, GG.AA.YYYY) yazar; tarih Wikipedia
  kaynaklarında geçmiyorsa gazete aranmaz.
- **Ekranda:** belge olgusu kullanan ilk cümlenin ilk kesiti belgenin kendisi olur, en çok `DOC_SHOTS_MAX` (3) kesit.
  Açılış cümleleri ve grafik cümleleri hariç. Bu olgu ayrıca Aktennotiz kartı olmaz. Gazete sayfası kapak görseli
  olmaz (Fraktur sütunları telefonda okunmaz).
- **Açıklamada:** belgeler kaynak listesinin başında, yayın yeriyle („de.wikisource.org“, „Internet Archive“,
  „Deutsches Zeitungsportal“).
- Logda: „Birincil kaynaklar (…)“ (ne bulundu), „belge olguları“ (kaç olgu doğrulandı), „Belge kesitleri“ (ekranda
  ne gösterildi). Seçilen konunun belgeleri `data/history.json`'a (`documents`) yazılır.
- Kapatma: `PRIMARY_SOURCES=0` (hepsi), tek tek `WIKISOURCE_ENABLED=0`, `ARCHIVE_TEXTS_ENABLED=0`,
  `NEWSPAPER_ENABLED=0`; ekranda gösterme `DOC_SHOTS_MAX=0`.

## Analitik (14.12.2026)

YouTube Studio'dan ekran görüntüsü taşıma işini kaldırır. „Kanal Analitiği“ workflow'u Salı ve Cuma (ve elle
„Run workflow“ ile) videoların verisini çeker (`src/analytics.py`). Rapor: depoda `data/analytics.md` (GitHub
uygulamasında telefondan da açılır) ve çalışmanın özet sayfası. Ham veri: `data/analytics.json`.

| Ne | Nasıl |
|---|---|
| Sabit pencereler | Her video için yayından sonraki ilk 7 ve ilk 28 gün: videolar aynı yaşta karşılaştırılır. Ayrıca bugüne kadarki toplam (yayından 90 gün sonrasına kadar güncellenir) ve anlık izlenme sayacı. |
| Ölçüler | İzlenme, izlenme süresi, ortalama izlenme süresi ve yüzdesi, beğeni, yorum, paylaşım, abone +/-. |
| İzleyici tutma | Belgesellerde 30. ve 60. saniyede ve videonun yarısında izlemeye devam edenlerin payı (açılışın işe yarayıp yaramadığı burada görünür). 30.12.2026'dan beri eğri 100 noktayla saklanır (`retention.curve`; 10 dakikalık videoda 6 saniyede bir), 90 günden eski videolarda 20 nokta kalır. Karşılaştırmak için ilk iki dakikanın metni de saklanır: `data/history.json`, `opening` (`OPENING_TEXT_S`; "0:26 cümle"). |
| Trafik kaynakları | Arama, önerilen videolar, göz atma, Shorts ... (son 5 belgesel). |
| Gösterim ve TO | Önce YouTube Analytics API'den; API vermezse toplu rapordan (Reporting API). Toplu rapor yalnızca kurulduğu günden sonrasını verir. Bu kanalda Analytics API bu ölçüleri vermiyor (14.12.2026 ilk çalışma: „query not supported“), yani gösterim/TO toplu rapordan gelir. |
| Karşılaştırma | Yapıya, seriye ve birincil kaynak olup olmamasına göre: 7 gün izlenme ortancası, TO, ortalama izlenme yüzdesi, 30. saniye. |

Kurallar:
- **Ayarlar ancak 30 belgeselden sonra değişir**, yalnızca aşağıdaki „Öğrenen ayarlar“ kurallarıyla. Haftada 2 videoyla
  8-10 video gürültüdür; o zamana kadar tablolar yalnızca gözlemdir.
- **Gecikme:** YouTube verisi ~2-3 gün gecikmeli ve Pasifik saatine göre günlük. 7 günlük pencere yayından ~10 gün
  sonra dolar; o zamana kadar tabloda bugüne kadarki sayı (*) görünür.
- **Yetki:** izlenme, süre, tutma ve trafik için mevcut token yeterli (`youtube` izni). Google Cloud projesinde
  „YouTube Analytics API“ açık olmalı. Gösterim/TO Analytics API'den gelmezse toplu rapor için „YouTube Reporting
  API“ açık olmalı ve token'da `yt-analytics.readonly` izni olmalı (güncel `get_yt_token.py` ile bir kez yeni token).
  Rapor eksik olanı en üstte yazar; „YouTube API Kontrol“ workflow'u da ikisini denetler.
- **Silinen videolar:** YouTube'da bulunamayan video yalnızca ilk görüldüğü çalışmada bir kez not edilir, sonra
  raporun sonunda tek satırda sayılır (`data/analytics.json` > `gone`). Verisi toplanmış bir video sonradan silinirse
  tabloda „(silindi)“ diye işaretli kalır. Video geri gelirse (ör. yanlışlıkla gizlenmişse) yeniden izlenir.
- Video üretimini etkilemez: ayrı workflow, yalnızca `data/analytics.json` ve `data/analytics.md` kaydedilir.

## Öğrenen ayarlar (14.12.2026)

Bot, analitiğe göre kendi seçimlerini küçük adımlarla ayarlar (`src/learning.py`). Değerlendirmeyi „Kanal
Analitiği“ çalışması yapar ve `data/learned.json`'a yazar; üretim çalışması bunu okur. Raporda iki bölüm var:
„Botun öğrendikleri“ (ne değişti, neden) ve „Öneriler (insan kararı)“.

| Ayar | Neye göre | Nerede kullanılır |
|---|---|---|
| Konu puanı ağırlıkları (ilgi, kalıcılık, görsel, boşluk, yıldönümü, merak) | İzlenme (+ yeterli videoda tıklama oranı): ölçütün puanı ile başarı arasındaki sıra korelasyonu | Konu puanının ağırlıklı ortalaması |
| Seri çarpanı | İzlenme (+ tıklama oranı) | Kısa listede konunun sırası (puan x çarpan) |
| Yapı çarpanı | 30. saniyede kalanlar ve ortalama izlenme yüzdesi | Kısa listede konunun önerdiği yapı; araştırmacı yapı önermezse yedek yapının seçimi. İçeriğe uyan önerilen yapı değiştirilmez. |

İzlenme ham sayı değildir: kanalın büyüme eğilimi çıkarılır ve her video yayın sırasındaki komşularıyla
karşılaştırılır (kanal büyüdükçe her yeni video „daha iyi“ görünmesin).

Emniyet kuralları:
- **Başlangıç:** 7 günü dolmuş 30 belgesel (silinenler sayılmaz). Konu ağırlıkları için ayrıca konu puanı kayıtlı en
  az 20 belgesel.
- **Gürültü payı:** rastlantıyla beklenen fark (grup için 1/kök(n), korelasyon için 1/kök(n-1) standart sapma) etki
  sayılmaz; az videolu grup ortalamaya çekilir, 4'ten az videolu seri/yapı nötre (1,00) döner.
- **Küçük adım, sınır:** değerlendirme her 6 yeni belgeselde bir. Ağırlık her seferinde en fazla %20 değişir ve
  başlangıç değerinin yarısı ile iki katı arasında kalır. Seri ve yapı çarpanı en fazla 0,10 değişir, 0,80 ile 1,25
  arasında kalır: hiçbir seri ya da yapı kapanmaz.
- **Deneme:** üretim çalışmalarının ~%20'si bilerek başlangıç ayarlarıyla yapılır (gün başına sabit). Hafızada her
  videonun `learning` alanı (`on:N`, `explore:N`, `waiting`, `off`) ileride ikisini karşılaştırmaya yarar.
- **Kapatma düğmesi:** GitHub > Settings > Secrets and variables > Actions > **Variables** > `LEARNING_ENABLED` = `0`.
  Bot bir sonraki çalışmada başlangıç ayarlarına döner; öğrenilen değerler silinmez, değişken kaldırılınca geri gelir.
  Sıfırdan başlatmak için `data/learned.json` silinir.
- **Yapamadıkları:** kod, yazım zinciri, açılış formülü, kapak, yayın günleri ve Studio ayarları. Bunlar için rapordaki
  „Öneriler“ (açılışta 30. saniye, tıklama oranı, Short'tan uzun videoya geçiş, aramadan gelen pay) insan kararıdır.

## Dönem filmi (20.12.2026)

Konu film dönemindeyse (olay 1898 ya da sonrası) videoda olayın kendi döneminde çekilmiş gerçek görüntüsü kullanılır.
Kaynak Internet Archive; ekranda BEWEISSTÜCK kartı (filmin adı, yılı, "Internet Archive", FILM), açıklamada kaynak
listesi.

- **Konunun yılı:** açılış kartının yılı, yoksa olgularda en sık geçen yıl. Kesitin sorgusunda yıl varsa
  ("USS Arizona 1941") o kullanılır. Yıl yoksa ya da 1898'den önceyse film aranmaz (Paganini, Nebra).
- **Nerede aranır:** yalnızca belgesel koleksiyonları: Universal Newsreel (1929–1967), ABD hükümet filmleri
  (FedFlix / usgovfilms: Ulusal Arşiv), II. Dünya Savaşı arşivi, Prelinger, kamu malı stok görüntü, NASA. Yıl penceresi:
  olaydan 2 yıl önce ile 5 yıl sonrası. Lisans adresi kamu malı olmayan film alınmaz.
  Uzun metrajlı filmler ve kullanıcı yüklemeleri aranmaz. Bunlarda Content ID ve AB telif riski var. Örneğin
  Metropolis (1927) ABD'de kamu malı, Almanya'da 2046'ya kadar korunuyor. Eski aramada Metropolis videosunun (#74)
  tek film kesiti, 2023'te yüklenmiş bir derlemeden geldi ("The End of Copyright for works from 1927"). Yeni
  kurallarda böyle bir kayıt alınmaz.
- **Konuya uyum:** filmin başlığı kesitin konusunu içermeli. Yalnızca açıklamasıyla eşleşen film ancak kısa (en çok
  6 dk) ve tek haberlik bir kayıtsa alınır. Birkaç haberi bir arada içeren makaradan ("Universal Newsreel Volume 35,
  Release 2", "News of the Day") rastgele kesilen bölüm başka bir haberi gösterebilir.
- **Sıra:** film dönemindeki konularda her iki arşiv kesitinden birinde film fotoğraflardan önce denenir (fotoğrafla
  dönüşümlü). Portre istenen kişi kesitinde fotoğraf önce gelir.
- **Stok yerine film:** her iki stok kesitinden birinde önce konunun dönem filmi denenir (konu: aynı cümlenin, yoksa
  perdedeki en yakın arşiv kesitinin konu adı). Bulunursa SYMBOLBILD yerine gerçek görüntü gösterilir. Bulunmazsa
  stok kalır.
- **Sınırlar:** videoda en çok 20 film kesiti (`ARCHIVE_FILM_CLIPS_MAX`) ve 10 farklı film (`ARCHIVE_FILM_MAX`).
  Bir filmden her tam dakikası için bir kesit alınır, en çok 6. Kesitler filmin farklı bölümlerinden gelir; baştaki
  jenerik ve sondaki bitiş kartı atlanır.
- **Log:** "Dönem filmi: konunun yılı …" ve "Dönem filmi: N filmden M kesit (K tanesi stok görüntünün yerine)".
- **Bilinen sınırlar:**
  - Ulusal Arşiv kopyalarının bir kısmında görüntüye basılı zaman kodu var.
  - Kamu malı haber filmine de üçüncü kişilerden Content ID talebi gelebilir. Böyle bir talep çoğunlukla gelir
    talebidir, uyarı (strike) değildir. Studio'da "kamu malı" gerekçesiyle itiraz edilir; kaynak bağlantısı
    açıklamada.
- **Neden başka kaynak yok (20.12.2026 taraması):**
  - Wikimedia Commons'taki dönem videoları büyük ölçüde aynı Ulusal Arşiv ve haber filmi kayıtlarının düşük
    çözünürlüklü kopyaları. Kalanlar modern videolar.
  - Europeana'daki açık lisanslı videolar az. Çoğu 1909–1917 Bundesarchiv ve Avusturya kayıtları.
  - Library of Congress'in video sonuçları çoğunlukla konferans kaydı.
  - Almanya'nın savaşlar arası ve savaş sonrası olaylarının (1923 enflasyonu, Reichstag yangını, 17 Haziran 1953,
    Mauerfall) açık lisanslı filmi hiçbir kaynakta bulunamadı. Bu konular fotoğraf ve belgeyle anlatılır.

### Aynı konunun dönem filmi: VERGLEICHSFILM (23.12.2026)

Olayın kendi filmi yoksa aynı tür yerin, makinenin ya da mesleğin gerçek filmi gösterilir. Örnek: Gundremmingen 1977'nin
serbest filmi yok, ama Shippingport santralinin 1958 tarihli kamu malı filmi var (`src/context_film.py`).

- **Sıra (kanal sahibinin kararı):** 1. olayın kendi filmi, 2. aynı konunun dönem filmi, 3. fotoğraf, kanıt kartı, stok,
  yapay zekâ. Birincisi her kesitte önce aranır ve kotası (20 kesit, 10 film) ayrıdır: dönem filmi onun yerini alamaz.
  Fotoğrafla dönüşüm sürer: film sırası olmayan kesitte önce fotoğraflara bakılır.
- **Etiket:** kesit boyunca duran kart: "VERGLEICHSFILM · yıl / „filmin adı“ · yer / Zeigt nicht den Fall selbst ·
  Quelle: Internet Archive". BEWEISSTÜCK numarası almaz. Yer yalnızca filmin arşiv kaydında geçiyorsa yazılır.
- **Seçim:** Flash-Lite önce 3-6 arama terimi verir ("atomic power"), sonra bulunan filmlerden uygun olanları seçer (video
  başına 2 istek; yazar ve eleştirmen modellerinin hakkına dokunmaz). Kaynaklar ve lisans şartı yukarıdakiyle aynı, yıl
  penceresi olaydan 20 yıl önce - 10 yıl sonra. Patlama, savaş, yaralı, oyunculu film ve çok haberlik makara alınmaz.
  Olayın kendisini gösteren film bu etiketle kullanılmaz (etiket yanlış olurdu).
- **Kesit denetimi:** Decision 2 her kesiti cümleyle karşılaştırır; uymayan ya da denetlenemeyen kesit kullanılmaz.
- **Nerede yok:** açılış, kişi kesitleri (başkasının yüzü anlatılan kişi sanılır), Short cümleleri (Short etiketsiz
  görüntüden kesilir), kapak ve başka kesitlere kopyalama.
- **Sınırlar:** en çok 10 kesit (`CONTEXT_FILM_CLIPS_MAX`), bölüm başına 3, bir filmden 4; kendi filmiyle birlikte en çok 20.
  Kapatma: `CONTEXT_FILM=0`.
- **Beklenti:** her konuda film çıkmaz. 23.12.2026 taramasında nükleer santral, zeplin ve casusluk için uygun film var;
  maden kazası, banka soygunu, çiçek salgını, sahtecilik ve hızlı tren için yok ya da çok az.
- **Log:** "Aynı konunun dönem filmi: N aday, M uygun …"; `media_report.json`: `context_film_clips`, `context_films`.

## Senaryo: modeller, kota ve zamanlama (21.12.2026)

Ücretsiz Gemini katmanında her güçlü modelin günde yalnızca 20 isteği var; 503 ("yoğun") ile dönen istek de haktan
düşer. Haklar her gün 09:00'da (Berlin) yenilenir. Eskiden bütün işler aynı modele gidiyordu: metin zayıf bulununca
hak yeniden yazmaya harcanıyor, sonraki senaryoyu Flash-Lite yazıyordu (20.12.2026).

**Her işin kendi modeli var** (`src/config.py`, `TASK_MODELS` ve `WRITER_MODELS`):

| İş | Model | Yoğunsa ya da hakkı bittiyse |
|---|---|---|
| Senaryoyu yazmak ve onarmak | Gemini 4 Helium | 4 Hydrogen, en son 3.6 Flash, 3.8 Flash |
| Eleştirmen, üslup ve yazım denetimi | 3.8 Flash | 3.6 Flash, 3 Flash |
| Konu, olgular, olgu denetimi, başlık | 3.6 Flash | 3.8 Flash, 3 Flash |
| Kesitler, grafikler, Short seçimi, kapak denetimi | 3.6 Flash | 3.8 Flash, 3 Flash |
| Küçük işlerde son çare | Flash-Lite (günde 500) | iş atlanır |

- Helium ve Hydrogen başka hiçbir işte kullanılmaz: bütün hakları senaryonundur.
- Flash-Lite **hiçbir zaman senaryo yazmaz**. Güçlü modellerin hiçbiri yanıt vermezse çalışma sonraki saatte
  kaldığı yerden devam eder.
- **Kayıt dosyaları (26.12.2026):** çalışma bitince yalnızca kendi değiştirdiği dosyaları `main`'e yazar. Üretim
  sürerken birleştirilen bir senaryo düzeltmesi böylece silinmez; süren üretim yine de eski metni kullanır.
- **Yarım senaryo saklanır (23.12.2026):** olgular, anlatı planı ve biten her bölüm hemen `data/held_plan.json`'a
  yazılır. Çalışma yarıda kalırsa sonraki saat yalnızca eksik bölümleri yazar. O sabah olgular ve iki bölüm hazırdı,
  3. bölümde bütün modeller yoğun olunca hepsi atılmıştı. Yarım senaryo hiçbir zaman yayınlanmaz; konu yayınlanınca,
  5 gün geçince ya da 6 denemede hiç ilerlemeyince atılır.
- İki yazar da yoğunsa 5, sonra 15 dakika beklenir (en çok 3 tur, bir çalışmada toplam yaklaşık 1 saat). Eskiden 1 ve
  3 dakikaydı: haklar aynı yoğunluğun içinde tükeniyordu.
- Bir metni yazan model onu puanlamaz.
- 503'te aynı modelde ısrar edilmez, hemen sıradakine geçilir. Aynı modele iki istek arasında en az 12,5 sn.
- Her çalışmanın sonunda log: "Harcanan günlük haklar (model başına istek)".
- NVIDIA modelleri kaldırıldı: hakemler sık sık yanıt vermiyor ya da kapatılıyordu.

**Zamanlama:**

| Gün | Ne olur |
|---|---|
| Salı, Cumartesi (00:30, yedek ~09:47 ve 14:47) | Yalnızca senaryo yazılır; araştırma dosyasıyla `data/held_plan.json`'a konur. Video yok. |
| Çarşamba, Pazar (00:30, 11:10, 18:10) | Hazır senaryoyla video üretilir. Hazır senaryo yoksa o çalışmada yazılır. |

**Gece üretimi (25.12.2026):** modeller gece sakin olduğu için ilk saat 00:30'dur (`is_last_slot`: gece son saat sayılmaz,
zayıf senaryo 11:10'a bekletilir). 10:00'dan önce biten belgesel gizli yüklenir ve **10:00**'da kendiliğinden yayına girer
(`LONG_PUBLISH_TIME`). Gizli videoya yorum yazılamadığı için tartışma sorusunu günün sonraki çalışması (11:10) yazar.

Böylece senaryo bir günün, onarım ve görsel işler öbür günün hakkını kullanır.

**Kaynak ve olgular (22.12.2026):**
- Konunun ana maddesi **tamamen** okunur (`MAIN_SOURCE_CHARS=60000`; yan maddeler 15.000 karakter). Eskiden ana madde de
  15.000'de kesiliyordu: Gundremmingen maddesinde metin tam kazanın nedenine gelirken bitiyordu.
- Yarıda kesilen model yanıtı atılmaz; tamamlanmış olgular kullanılır.
- Olguları son çare model (Flash-Lite) çıkardıysa güçlü bir model onları kaynağın tamamıyla karşılaştırır, sapanları
  düzeltir ve yeni olgu ekler. O anda güçlü model yoksa dosya "denetlenmedi" kalır (`Dossier.audited`).
- Denetlenmemiş dosyayla yazılmış senaryo üretim günü taze kotayla **aynı konuda baştan yazılır**
  (`main.rebuild_script`, ~30 istek): olgular tam kaynaktan yeniden çıkarılır, metin ve başlık yenilenir. Yeni metin
  ancak daha iyiyse kullanılır. Bu tek başına videoyu bekletmez.
- Olgu çıkarma güçlü modeller yoğunsa (503) 45, 120 ve 240 sn bekleyip yeniden dener. Yine olmazsa yeniden yazım o gün
  sonraki saatte bir daha denenir ve onarım hakkından düşmez; günün son saatinde eldeki senaryo yayınlanır.
- Neden cümle onarımı yetmiyor (22.12.2026, gerçek modellerle deneme): Gundremmingen metninde boş cümlelerin yerine yeni
  olgular kondu; "bilinmiyor" sayısı 13'ten 0'a indi ama metin koptu, puan 6'dan 4'e, uzunluk 999'dan 971 kelimeye düştü.

**Hikâyenin olgusu ve yan olgu** (`ResearchAgent.focus`, `FACTS_ENOUGH=31`, 22.12.2026):
- Uzun bir madde aynı yerin başka hikâyelerini de anlatır. Baştan yazım denemesinde 1977 kazasını anlatan filmin 4.
  bölümü 1993-2017 olaylarının (izin başvuruları, küçük arızalar) dökümüne döndü ve film 14 dakikaya çıktı.
- Flash-Lite olguları ikiye ayırır (tek istek). Hikâyenin kendi olguları hep kalır; yan olgulardan yalnızca toplam 31'e
  tamamlayacak kadarı kalır. Yazar yan olguyu ancak olaydan sonrasını anlatırken, çoğunlukla 5. bölümde kullanır.
- Onarım ve uzatma adımı da yan olguyu ancak metin kısaysa ve hikâyenin kalan olguları yetmiyorsa kullanır
  (`unused_facts`, 23.12.2026); eleştirmen yan olgunun eksikliğini hata saymaz. Önceden onarım, uzunluğu yeten
  Gundremmingen metnine 2013 ve 2017'nin başka tartışmalarını eklemişti.
- **Son bölümün adı** "Was wir nicht wissen" yalnızca bölüm açık bir nokta anlatıyorsa (`last_chapter_title`,
  23.12.2026); yoksa editörün verdiği ad, o da soru gibiyse "Was danach geschah".
- Ayrım yapılamazsa ya da hikâyenin olgusu 12'den azsa bütün olgular kalır.
- Tekrar temizliği, bölümde anlatılan günü değiştiren tarih cümlesini silmez ("Es ist der 13. Januar 1977"); yoksa "an
  diesem Tag" yanlış güne bağlanır.
- Başlık ve kapaktaki ad en az iki bölümde anılmış olmalı (`central_name`): denemede yalnızca 1975 kazasında ölen iki
  işçinin adı 1977 filminin başlığına çıktı.
- Sonuç (aynı gün, son deneme, metni Helium ve Hydrogen yazdı): 1194 kelime (~10:14), konu dışı bölüm yok, dayanaksız
  "bilinmiyor" 0. Puan 6, ama Flash-Lite'tan: güçlü eleştirmenlerin o günkü hakkı bitmişti.

**"Bilinmiyor" cümleleri** (`OPEN_CLAIMS_MAX=3`, kanal sahibinin kararı, 22.12.2026):
- Sorun: Gundremmingen senaryosunda 80 cümlenin 16'sı yalnızca "… ist nicht überliefert" diyordu. Yazar olgu listesinde
  bulamadığını bilinmiyor sanıyordu; birkaçının cevabı kaynakta yazıyordu, yani cümle yanlıştı.
- `stilbuch.open_claims` bölüm 1-4'te bir olguya dayanmadan yalnızca bilinmezlik bildiren cümleleri bulur. Soru cümlesi
  ve bilinmezliği kaynağın kendisi söyleyen olguya dayanan cümle sayılmaz. 5. bölüm ("Was wir nicht wissen") sınır dışı;
  oradaki açık nokta ancak kaynakta **kesin** bir cevap varsa silinir (aralık, çelişen sayı ya da plan yetmez).
- Beş bölümdeki bütün bu cümleler **kaynağın tamamıyla karşılaştırılır** (tek istek). Cevap kaynaktaysa olgu olarak
  eklenir ve cümlenin yerine o bilgi gelir; yazar değiştirmezse kod değiştirir.
- Kalanların yerine kullanılmamış olgu gelir ya da cümle çıkar. Metin 8:30'un altına inmesin diye onarım, metin
  kısalınca yeni olgularla uzatılır.
- Bölüm 1-4'te 3'ten fazlası kalırsa senaryo **zayıf** sayılır; puanı yüksek olsa da.

**Olgu sayısı** (`FACTS_WANTED=42`, `WORDS_PER_FACT=40`): araştırma 42'den az doğrulanmış olgu bulursa aynı
kaynaklardan **bir istekle** yeni olgular istenir; hepsi aynı alıntı denetiminden geçer. Neden: 8:30 için ~1000 kelime
gerekiyor, 15-24 olgu buna yetmeyince yazar her olguyu iki üç cümleye yayıyordu. Son 9 belgeselde olgu başına 57-62
kelimede eleştirmen 4 verdi, 35-46 kelimede çoğunlukla 5-6.

**Zayıf senaryo** (eleştirmen puanı 5'in altında, bir kısmını son çare model yazmış ya da 3'ten çok "bilinmiyor"
cümlesi var):
- Yeni konuya geçilmez. Aynı senaryonun zayıf cümleleri **tek istekte** düzeltilir: yeniden yaz, tekrar edeni çıkar,
  kullanılmamış bir olguyla yeni cümle ekle. Kaynaksız sayı ya da olgudan güçlü iddia taşıyan öneri uygulanmaz.
- Onarım metni 8:30'un altına indiremez: çıkarılanın yerine kullanılmamış olgular gelir. (İlk denemede yazar 24 cümle
  çıkarıp hiç eklememişti: 1077 → 808 kelime.)
- Metin yeniden puanlanır; onarım kötüleştirdiyse eski metin kalır. Değişen metin aynı olgu denetiminden geçer.
- Kod üç alışkanlığı kendisi bulup onarım istemine yazar: filmde ikiden çok cümleyi açan aynı kalıp ("Unklar
  bleibt …") ve kaynağın "die Quelle / die Primärquelle" diye anılması (konuşan, onu yazan ya da gören kişidir).
  Üçüncüsü (22.12.2026): sıradaki konuyu haber veren boş geçiş ("Sehen wir uns als Nächstes … an").
- Tekrar temizliği, sonraki cümle ona dayanıyorsa ("Dort mussten …") cümleyi silmez; yoksa olay yanlış kente bağlanır.
- Kanıt (21.12.2026, Paganini): eski ve yeni tam metin üç modele sırası değiştirilerek, hangisinin yeni olduğu
  söylenmeden okutuldu. 15 oyun 15'i yeni metne gitti; ortalama puan 4,7'ye karşı 8,5. Hakemler de Gemini
  ailesindendir ve tek konu denendi. Yazar metin başına 7 istek harcadı.
- Üretim gününde her saatte bir onarım, en çok 2. Hâlâ zayıfsa sonraki saate bekletilir; onarım hakkı bitince ya da
  günün son saatinde (18:10) olduğu gibi yayınlanır: o gün videosuz geçmez.
- Neden bölümleri baştan yazdırmıyoruz: 4 çalışmada puan 5→6, 5→3, 4→4, 4→4 oldu ve her tur 4–8 istek harcadı.

**Kurallar:** `src/held.py`. Senaryo en çok 5 gün geçerlidir; aynı senaryoyla üretim 3 kez hata verirse atılır; video
yüklenince metin dosyadan silinir. Elle başlatılan çalışma hazır senaryoya dokunmaz. Depo herkese açık olduğu için
hazır senaryo yayından bir gün önce depoda görülebilir.

Elle: `run_bot.yml` → `senaryo` kutusu yalnızca senaryo yazar.

## Sağlık alarmı ve büyük güncellemeler (16.12.2026)
- Her üretimden sonra `src/health.py` sonucu `data/health.json`'a yazar. Sorun sayılanlar: üretim hatası,
  8:30'un altında süre, senaryonun en az yarısını son çare yazarın yazması, kalite kapısının videoyu gizli
  yüklemesi, yükleme sonrası adım hatası. Üst üste iki sorunda depoda "Sağlık alarmı" issue'su açılır; ilk
  sorunsuz üretimde kapanır. Atlanan, bekletilen ve deneme çalışmaları sayılmaz.
- Büyük güncellemeler 2 ayda bir keşif oturumuyla ve yalnızca eşiği geçen gelişmeler için yapılır; kurallar ve
  kanal sahibinin kararları `docs/GELISTIRME_GUNLUGU.md`'de.

## Short

- **Yayın saati (25.12.2026, kanal sahibinin kararı):** belgeselle birlikte gizli yüklenir, ertesi gün saat **10:00**'da
  (Berlin) kendiliğinden yayına girer (`PUBLISH_LOCAL_TIME`, `SHORTS_DELAY_DAYS=1`): Perşembe ve Pazartesi.
- **Kendi kısa hikâyesi (28.12.2026, `SHORT_STORY=1`):** Short belgeselden kesilmiş cümleler değil, konuyu hiç bilmeyen biri
  için yazılmış ayrı bir metindir. Aynı anlatıcı okur, altında belgeselin görüntüleri döner. Sebep: Tokyo Rose Short'u beş
  kopuk cümleydi; kadının kim olduğu, neyle suçlandığı ve sonu söylenmiyordu, bir izleyici „Niemand blickt durch!“ yazdı.
  - **Akış:** en çarpıcı an (kim, adı ya da görevi, ne oldu, ne zaman); hemen ardından çatışma; sonra kısa geçmiş; ilk sürpriz;
    açık kapı. Tek kişi ya da tek nesne, en çok iki ad.
  - **Hızlı başlangıç (02.01.2027, YouTube'un önerisi):** ilk cümle en çok 10 kelime. Çatışma (kim kime karşı, hangi haksızlık, ne
    tehlikede) ilk 22 kelimede, yani yaklaşık 10. saniyeye kadar söylenir; yazar bunun olgusunu cümlelerden önce seçer
    (`conflict_fact`), kod kelimeyi sayar. Yalnızca açıklayan cümle (tanım, üyelik, önceki adım) bütün Short'ta en çok iki. Konuyu bilmeyen
    okura ilk 22 kelime ayrıca sorulur: çatışma anlaşılıyor mu? Uymazsa bir kez geri gider, Short durmaz; ek istek türü yok.
    Sebep: Canossa Short'unda kalan izleyici 4-11. saniyede %98'den %37'ye, 20. saniyede %20'ye indi; o sırada yalnızca geçmiş
    anlatılıyordu (ilk cümle 14 kelime, Papa 32. kelimede). İzleyicinin yarısı zaten kaydırıp geçtiği için düşüşün hepsi metinden
    değil. YouTube'un öbür önerisi (sondaki „tarihçiler başka yorumluyor“ bilgisini başa almak) alınmadı: sondaki kapıyı kapatır.
  - **Güçlü açılış ve gerçek kapı (29.12.2026):** yazar cümlelerden önce en çarpıcı anın olgusunu ve akılda kalacak soruyu
    seçer. İlk cümle o anı anlatır; son cümle saklanan olguya işaret eder, hikâyenin sıradaki olayı değildir. Uymazsa bir kez
    geri gider. İki sürümden biri seçilirken zayıf son ve ele verilen cevap, küçük takılmalardan ağır sayılır. Sebep: Canossa
    Short'unda kralın üç gün yalvarması sona kalmış, metin „Sie ist mit Heinrich verwandt.“ diye bitmişti.
  - Kral ve papa sayıları söylendiği gibi yazılır („Heinrich der Vierte“), ses Roma rakamını yanlış okumasın.
  - **Belgeselin cevabı Short'ta söylenmez** (28.12.2026, kanal sahibi: „asıl videoda anlatacağın herşeyi anlattın“). Saklanan:
    başlıktaki sorunun cevabı, büyük kırılma, final. Ekrandaki soru ve ilk sürpriz ise Short'ta tam yanıtlanır. Son cümle
    doğru ve somut bir olgudur ama bir kapıyı açık bırakır („Warum, kommt erst 27 Jahre später heraus.“): soru, ders, abartı ya
    da „devamı kanalda“ çağrısı değil. O sırada ekranda belgesele yönlendirme yazısı durur. İkinci model metnin ve ekran
    yazılarının cevabı ele verip vermediğine, okur merak edip etmediğine bakar; sorun varsa bir kez yeniden yazılır.
  - **Tek ana nokta, kısa cümleler (28.12.2026, YouTube'un önerisi):** yazar önce izleyicinin aklında kalacak tek şeyi yazar;
    ona hizmet etmeyen sayı, ad ve yan olay ne kadar ilginç olsa da girmez. Konuşulan cümle 5-11 kelime. 14'ü aşan cümle bir
    kez bölünmek üzere geri gönderilir. Metin 60-80 kelime, yaklaşık 30-38 saniye. Sebep: Tokyo Rose Short'unda ortalama
    izlenme 36 saniyenin 18'iydi.
  - **Yalnızca belgeselde anlatılan olgular.** Senaryoyu yazan güçlü model yazar; ikinci bir model her cümleyi kaynağıyla
    karşılaştırır. Olgu hatası olan metin hiç kullanılmaz.
  - **Konuyu bilmeyen okur:** Flash-Lite yalnızca Short'un metnini görür, kimin, neyin anlatıldığını ve neyi merak ettiğini
    söyler, anlamadığı yerleri yazar. Sorun varsa metin bir kez yeniden yazılır; ikisi de tam değilse daha az sorunlu olan kalır.
  - **Görüntü:** her cümle belgeselin ona uyan cümlesinin görüntüsünü kullanır; grafik yarım kalmaz.
  - **Yedek:** hikâye yazılamaz, denetlenemez ya da seslendirilemezse eski yol. Belgesel hiçbir zaman beklemez.
- **Yedek yol, seçilmiş cümleler:** ilk cümle en çarpıcı belgeli sonuçtur (sayı, belge, çelişki). Sonra kurulum (yer, yıl, ne
  sanılıyordu), sonra tek cümleyle anlamı. Kod denetimi: ilk cümle `belegt` ve olgu kimlikli olmalı, soru olamaz.
  „Öffnen wir die Akte.“ Short'ta hiç kullanılmaz.
- **Kanca yazısı** (ilk 3 sn, en çok 70 karakter): Short'un cevapladığı somut soru. Flash-Lite yalnızca Short'un cümlelerine bakıp sorunun gerçekten yanıtlandığını denetler,
  yanıtsızsa cümlelerin yanıtladığı bir soru koyar (27.12.2026: „Warum kostete dieser Prozess 750.000 Dollar?“ yanıtsız
  kalmıştı). Başlık soruysa o da. Denetim yapılamazsa soru değişmez.
- **Sonda yönlendirme** (`SHORT_END_TEXT=1`), seslendirmesiz:
  - Son cümle boyunca üstte: „Die ganze Akte: ▶ verlinktes Video“.
  - Anlatımdan sonra 2,6 sn kapanış kartı: „Die ganze Akte ▶ verlinktes Video“ + belgeselin adı.
  - `SHORT_END_TEXT=0` ise eski kapanış kartı: „Die ganze Doku ▶ auf dem Kanal“, üstte yazı yok.
- **İlgili video bağlantısı:** API ile ayarlanamıyor. YouTube Studio'da Short'un ayrıntılarından "İlgili video"
  olarak belgesel elle seçilmeli. Yazı bu bağlantıyı gösterir; bağlantı yoksa yanıltıcı olur. Belgesel ve Short
  herkese açık olmalı (gizli videoya bağlantı izleyiciye görünmez).

### Short görüntüsü ve kapağı (21.12.2026)

Sebep: kanaldaki 12 Short'un YouTube'un seçtiği kapaklarında çoğu zaman ilgisiz stok karesi vardı (peluş kurbağa,
iş insanları, laboratuvar önlükleri). Paganini Short'unda yalnızca bir sinek görünüyordu; kanal sahibi Short'u
Paganini portresiyle yeniden yükledi.

- **Kapakla açılış** (`SHORT_COVER_OPEN=1`): ilk 3,2 sn belgeselin kapak görseli ekranı kaplar, kanca sorusu
  üstündedir; sonra 0,4 sn'de belgeselin görüntüsüne geçer.
  - Görsel kırpılmaz. Yatay görsel görüntü bandına ortalanır. Dikey portre bandın altına uzar: yüz üstte, Shorts
    yazıları altta kalır. Arkada aynı görselin bulanık, karartılmış hali.
  - Yalnızca kapak seçicinin seçtiği gerçek arşiv kaydı açar (`shots.json` içinde `thumb_bg.jpg`, `thumb: true`).
    KI görseli, stok, kanıt kartı, gazete sayfası, film karesi ya da yedek kopya açmaz; o zaman Short eskisi gibi
    başlar.
  - Açılış karesi bozuksa ya da kurgu hata verirse Short açılışsız yeniden kurgulanır; Short hiçbir zaman bu yüzden
    düşmez.
- **Short'ta stok yerine arşiv** (`SHORT_ARCHIVE_SWAP=1`): Short'a giren cümlelerde (ve kuyruk payı için sonraki
  cümlede) stok, KI ve boş kesitlerin yerine aynı bölümün en yakın arşiv görseli gelir. Uzun belgesel değişmez.
  - Aynı bölümde yoksa en yakın başka bölümden alınır. Her arşiv görseli Short'ta bir kez görünür.
  - Short'ta zaten görünen görseller, kapak kopyası, gazete sayfası ve film kesitleri yerine konmaz. Arşiv kalmazsa
    kesit olduğu gibi kalır.
  - Sayılar `render.json` içinde: `short_swaps: {archive, kept}`.
- **Dikey Short kapağı** (`SHORT_THUMB=1`): dikey yapay zekâ kapağı (21.12.2026, "Yapay zekâ kapağı") ya da o yoksa
  açılış karesi + üstte kapak yazısı (belgesel kapağıyla aynı yazı tipi ve sarı/kırmızı) ve yıl. Dosya
  `output/short_thumb.jpg`, en çok 2 MB. Açılış karesi her durumda gerçek arşiv görselidir.
  - Yazı ve yıl **Short'un kendi olayından** gelir (`short_cover_text`, 23.12.2026): yazıyı Short'u yazan model verir
    (`cover_text`, bir cümle; "Kapak tarzı"), yıl Short'un cümlelerinden okunur. Önceden belgeselinki basılıyordu: 1975 kazasını anlatan
    Short'un kapağında "BLOCK A ENDE 1977" yazdı.
  - Bot onu Short'a `thumbnails.set` ile yüklemeye çalışır. Sonuç `history.json` içinde `short_thumb` olarak
    tutulur.
  - YouTube'un Shorts kapağını API ile kabul edip her yüzeyde (Shorts akışı, kanal sayfası, arama) gösterip
    göstermediği yardım sayfasından doğrulanamadı; ilk üretimin logu gösterecek. Reddedilirse yalnızca uyarı yazılır
    ve YouTube kendi karesini seçer. Kapakla açılış bu durumda da ilk kareyi doğru yapar.
  - Kanal sahibinden her Short için uygulamada elle kare seçmesi beklenmez.

## Outro

Kanalın kapanış animasyonu, aynı zamanda YouTube bitiş ekranının zemini.
- **Kod:** `src/outro.py`, sahne `src/outro_scene.py`
- **Sahne (27.12.2026):** duvarda arşiv çekmeceleri; masada eski ahşap televizyon (karlanma, sonra kanalın anahtar deliği ve
  dosya numarası), dosya ve makaraları dönen bant kayıt cihazı. Hepsi kodla çizilir, dış görsel yok.
- **Ölçü:** 20 sn, 1920x1080.
- **Nerede kullanılıyor:** Her uzun belgeselin sonuna otomatik ekleniyor. Short'lara eklenmiyor.

**Akış** (outro içindeki saniye):

| An | Olay |
|---|---|
| 0,26 / 0,60 / 0,97 | Flor lamba üç kez tıklıyor |
| ~1,7 | Işık oturuyor |
| 1,7–2,5 | Kırmızı ip mühürden iki dosyaya uzanıyor |
| ~1,8 | Bant cihazı dönmeye başlıyor, televizyon açılıyor |
| 2,2 | "AKTE GESCHLOSSEN" damgası dosyanın üstüne basılıyor |
| 2,6 | "NÄCHSTE AKTE" etiketi yazılmaya başlıyor |
| ~2,7 | Anlatıcı tek cümle söylüyor: „Die nächste Akte liegt schon bereit.“ (dört cümle sırayla) |
| 3,6 | "VERWANDTE AKTE" etiketi yazılmaya başlıyor |
| son 0,6 sn | Görüntü kararıyor |
| son 1,5 sn | Lamba uğultusu sönüyor |

**Her videoya göre değişenler:**
- Dosya ve televizyon ekranı videonun kendi Akte numarasını taşıyor (`AKTE 012` gibi).
- Outro, ana videonun ayarlarıyla birebir eşleşiyor: fps, çözünürlük, piksel biçimi, ses örnekleme hızı ve kanal sayısı ana videodan `ffprobe` ile okunuyor. Sonra ffmpeg concat ile sona ekleniyor.
- Ana videonun müziği son 1 saniyede tamamen susuyor; outro'ya taşmıyor.

**Kalite kapısı.** Aşağıdakilerden biri tutmazsa ya da outro eklenemezse video **yüklenmiyor**:
- Son video süresi = ana video + 20 sn (±0,2 sn). Bu, kap için ve görüntü ile ses akışları için ayrı ayrı denetleniyor.
- Kare sayısı doğru olmalı.
- Birleşme noktası hatasız çözülmeli.

**Kontrol kareleri.** Her üretimde outro'nun 2. ve 5. saniyesinden birer kare çıkarılıyor:
- `output/outro_frames/outro_2s.jpg` ve `outro_5s.jpg`
- GitHub Actions'ta `kayitlar-<n>` artifact'inde duruyor.

**Kapatmak için:** `OUTRO_ENABLED=0`; yalnızca konuşma için `OUTRO_VOICE=0`. Cümle anlatımla aynı sesle üretilir, abone çağrısı
ya da hitap içermez; ses üretilemezse kapanış konuşmasız kalır.

### YouTube Studio bitiş ekranı yerleşimi

YouTube bitiş ekranı en çok 20 sn sürebiliyor. Öğeleri **videonun son 20 saniyesine**, yani outro'nun başından
sonuna kadar yerleştir. Koordinatlar 1920x1080 kareye göre; parantez içinde genişlik ve yüksekliğe oranı var.

| Öğe | Yerleşim | Outro'daki karşılığı |
|---|---|---|
| **Abone ol** | merkez (520, 490), yarıçap 150, yani kutu (370, 340)–(670, 640) (x %19,3–%34,9, y %31,5–%59,3) | soldaki mühür halkası |
| **Video 1** | (1168, 134)–(1808, 494), 640x360 (x %60,8–%94,2, y %12,4–%45,7) | "NÄCHSTE AKTE" çerçevesi |
| **Video 2** | (1168, 568)–(1808, 928), 640x360 (x %60,8–%94,2, y %52,6–%85,9) | "VERWANDTE AKTE" çerçevesi |

Çerçeveler 27.12.2026'da kanal sahibinin Studio'daki gerçek yerleşimine göre kaydırıldı ve etiketler yukarı alındı: alttaki
video "VERWANDTE AKTE" yazısını kapatıyordu. Studio'daki yerleşimin değişmesi gerekmez.

Öneri:
- **Video 1:** "En son yüklenen" ya da "İzleyiciye en uygun".
- **Video 2:** Konuyla ilgili belirli bir video.

Etiketler de buna göre yazılmış: "Nächste Akte" ve "Verwandte Akte".

## Ses kaynakları

| Dosya | Kullanım | Lisans |
|---|---|---|
| `assets/sfx/flor_lampe.wav` (orijinal kaydın 7,0–11,5. saniyeleri, mono, 48 kHz) | Outro: flor lamba açılışı ve uğultu | **flor_lampe: lisansı kontrol edilecek** |
| Damga darbesi, daktilo tuşları | Outro | Kodda üretiliyor (`src/outro.py`), dış kaynak yok |
| `assets/music/` | Belgesel müziği | Yeni 50 parça: `assets/music/KAYNAKLAR.md`; eskiler: `assets/music/classical/README.md` |

**Müzik konunun havasına göre (27.12.2026, `MUSIC_MOODS`):** eskiden parça rastgele seçiliyordu; bir ihanet davasının
altında "Çiçeklerin Valsi" çaldı. Başlık adımı hikâyenin havasını seçer (`music_mood`), o havaya uyan parçalar kendi içinde
karışık sırayla çalar; Short aynı müziği kullanır.

| Hava | Ne zaman | Parçalar |
|---|---|---|
| `tension` | suç, casusluk, savaş, felaket, dava | Pathétique, Dağ Kralının Salonunda, Paganini Rapsodisi, Bach çello süiti |
| `grave` | kayıp, haksızlık, ölüm | Pathétique, Bach çello süiti, Gymnopédie, Jesus bleibet, Goldberg aryası, Nocturne |
| `quiet` | araştırma, buluş, arkeoloji | Bach çello süiti, Gymnopédie, Jesus bleibet, Goldberg aryası, Nocturne, Ay Işığı 2. bölüm |
| `bright` | sanat, müzik, iyi biten keşif | Sabah Havası, Çiçeklerin Valsi, Ay Işığı 2. bölüm, Paganini Rapsodisi, Goldberg aryası, Nocturne |

**50 parçalık arşiv (27.12.2026):** yukarıdaki eski 12 parçaya ek olarak `assets/music/` altında hava başına bir klasör var:
`tension` 17, `grave` 14, `quiet` 12, `bright` 7 parça. Eski ve yeni parçalar birlikte, karışık sırayla çalar. Kayıtlar
yalnızca yapan kurumun ya da sanatçının serbest bıraktıklarıdır (Musopen, Kimiko Ishizaka); eser, kaynak, lisans ve özgün
dosya `assets/music/KAYNAKLAR.md`'de. Hepsi aynı ses düzeyine (-20 LUFS) getirildi, iniş çıkışı büyük 15 kayıt yumuşatıldı.
Internet Archive'da yükleyenin yazdığı "kamu malı" etiketi tek başına yetmez. Rachmaninow (Fricsay), Casals'ın Bach'ı ve
Pathétique kayıtlarının hakkı belirsiz; YouTube bugüne kadar telif istemediği için kanal sahibi kalmalarını istedi.

1812 Uvertürü yalnızca başka parça yetmezse. Listeye yazılmamış yeni dosya her havada çalabilir. Eşleştirme eserlerin bilinen
karakterine göre yapıldı, kayıtlar tek tek dinlenmedi; yanlış bulunan parça listeden bir satırla değişir.

## Görseller: lisans ve kanıt kartı

Arşiv kesitlerinde kullanılan görsellerin lisansları ve atıf kuralı:

| Lisans | Durum | Atıf |
|---|---|---|
| Kamu malı, CC0, kurumun "bilinen kısıtlama yok" beyanı | Alınır | Gerekmez; BEWEISSTÜCK kartında kurum adı |
| CC BY (yalnızca atıf) | Alınır (`CC_BY_IMAGES=1`), videoda en çok `CC_BY_MAX_PER_VIDEO` (12) görsel | Belgesel açıklamasının sonunda "Bildnachweise": eser, yazar, lisans, bağlantı ve lisans metinlerinin adresi. Short açıklaması belgeselin açıklamasına yönlendirir. Bağlantılardan izleme parametreleri (`utm_*`) atılır: Europeana öğe bağlantısına isteği yapan API anahtarını `utm_campaign` olarak ekliyordu (20.12.2026'da bulundu, `archives.strip_tracking`). |
| CC BY-SA, NC, ND, lisansı belirsiz | Alınmaz | — |

Arşiv kesitinde arama sırası:
1. Konunun kaynak Wikipedia makalelerindeki görseller. Adı ya da açıklaması kesitin konusuyla eşleşmeli.
2. Müze ve kütüphane arşivleri (Europeana, Library of Congress, Smithsonian, Met).
3. Wikimedia Commons.
4. Internet Archive dönem filmi (film dönemindeki konularda her iki kesitten birinde 1'den önce denenir; aşağıda
   "Dönem filmi").
5. Kanıt kartı.
6. Makalenin kalan görselleri (kişi kesitlerinde kullanılmaz).
7. Stok görüntü.

Arşivler önce kesitin konu adıyla aranır (`archive_subject`: kişi, yer, kurum ya da olay adı, ör. "Konrad Kujau"), sonra
tarif sorgusuyla. Konu adını sinematograf araştırmanın ana kişileri ve kaynak makale adları listesinden seçer. Betimleme
yazarsa ("television news studio") kod bunu atar ve cümlede geçen adı kullanır.

Kanıt kartı (`EVIDENCE_CARDS=1`): arşiv kaydı, Wikimedia görseli ve arşiv filmi bulunamayan arşiv kesitinde stok
fotoğraf yerine cümlenin olgusu "Aktennotiz" kartı olarak gösterilir (olgu metni, Beleglage damgası, kaynak).
Kurallar:
- Açılış cümleleri (1. perdenin ilk üç cümlesi; imza cümlesi daha sonra geliyorsa ondan sonraki sahne cümlesine
  kadar), grafik bölümü olan cümleler ve geçiş cümleleri kart almaz.
- Ardışık iki cümlede kart olmaz ve her olgu bir kez gösterilir.
- Kartlar toplam kesitlerin en çok `EVIDENCE_CARD_MAX_SHARE` (%30) kadarı olabilir.
- Kart metninin yazımı senaryonun lektorat isteğinde birlikte denetlenir (ek istek yok). Yalnızca yazım düzeltmesi kabul
  edilir: sözcük sayısı, sayılar ve kaynakta geçen adlar değişmez (`card_fix_ok`). Belge alıntısı kartı aynen kalır.

### Kurmaca görüntü alınmaz (27.12.2026)

Iva Toguri belgeselinde (#99) 8 kesitte 1946 yapımı "Tokyo Rose" filminin oyuncuları, 1 kesitte ABD donanmasının eğitim
çizgi filmi BEWEISSTÜCK kartıyla çıktı. Görsel denetimi bunları yakalamaz: resim konuya uyar, adı da konunun adını taşır.
`src/fiction.py` kaydın adına, açıklamasına, Commons kategorilerine ve Internet Archive konu başlıklarına bakar; yapay zekâ
hakkı harcamaz.
- **Alınmaz:** sinema filminin fotoğrafı, afişi, sahnesi; çizgi film, canlandırma filmi, fragman.
- **Alınır:** haber filmi, belgesel, içinde kısa animasyon geçen gerçek film, gazete karikatürü, film çekilen gerçek yerin
  fotoğrafı.
- **Süzgeç kapalı:** belgeselin konusu bir film ya da oyuncuysa (ana kaynak "Metropolis (Film)" ya da anlatımda en az 3
  cümlede film sözcüğü). Orada film fotoğrafı konunun belgesidir.
- Boş kalan kesit zincirin devamıyla dolar (kanıt kartı, stok, tekrar, en son yapay zekâ). Elenenler günlükte "Kurmaca görüntü
  alınmadı" satırında ve `media_report.json`'da `fiction_rejects` altındadır.
- Ölçüm (27.12.2026): 13 konuda 437 arşiv filminden 8'i elendi, sekizi de çizgi film, canlandırma, fragman ya da animasyon.

### Görsel denetimi (21.12.2026)

Eskiden görseller yalnızca başlık ve etiketle eşleştiriliyordu, resmin kendisine kimse bakmıyordu: Paganini
denemesinde bilgisayar faresi, civciv ve ofis fotoğrafları çıktı. Artık her arşiv, film ve stok görüntüsü videoya
girmeden önce, üstünde söylenen cümleyle birlikte Gemini Decision 2'ye gösterilir (`src/image_check.py`,
`IMAGE_CHECK=1`). Model yalnızca puan verir; ücretsiz hakkı günde 10.000 istektir ve senaryo modellerinin hakkına
dokunmaz.

| Puan (0-1) | Karar | Arşiv kesitinde | Stok kesitinde |
|---|---|---|---|
| `IMAGE_FIT_STRICT` (0,5) ve üstü | uygun | Kullanılır | Kullanılır |
| `IMAGE_FIT_LOOSE` (0,3) ve üstü | idare eder | Yedekte kalır: önce daha iyi aday, sonra kanıt kartı denenir | Kullanılır |
| altı | uymuyor | Kullanılmaz, sıradaki aday denenir | Kullanılmaz, sıradaki aday denenir |

- Kesit başına en çok `IMAGE_CHECK_TRIES` (4) arşiv, 4 konu fotoğrafı, 4 stok videosu ve 4 stok fotoğrafı adayına
  bakılır. (23.12.2026'ya kadar stok videosu ve fotoğrafı aynı hakkı paylaşıyordu: dört video uymayınca fotoğraflara
  hiç bakılmıyordu.)
- **Konunun bütün fotoğrafları (23.12.2026):** kesitler aranmadan önce konunun adıyla (ana kaynak makalenin başlığı ve
  kesitlerde tekrar geçen en çok iki ad) Wikimedia Commons'ta tek arama yapılır; serbest lisanslı en çok
  `TOPIC_POOL_MAX` (60) dosya makale görsellerinin yanına eklenir. Eskiden yalnızca makalenin içindeki görseller vardı.
  Beş cümleye uymayan görsel o videoda artık denenmez.
- Arşiv kesitinde hiçbiri uymazsa: kanıt kartı, "idare eder" bulunan arşiv görseli, stok fotoğraf.
- Stok kesitinde hiçbiri uymazsa: o sırada anlatılan konunun kendi arşiv görseli, sonra kanıt kartı.
- **Tekrar kullanılan görüntü de cümlesine uymalı (27.12.2026):** eskiden en yakın kesitin görüntüsü bakılmadan
  kopyalanıyordu; basın toplantısı cümlesinde yanan gemiler çıkmıştı. Artık en çok `IMAGE_REUSE_TRIES` (8) aday aynı
  denetimden geçer: önce kaydının adı cümleyle ortak sözcük taşıyanlar, sonra yakın kesitler. İlk "uygun" olan alınır, yoksa
  en yüksek puanlı. Hiçbiri "idare eder" değilse o cümle için bulunmuş stok görüntü, daha yakınsa. Kesit boş kalmaz.
- Yine boş kalan kesitte komşu kesitin gerçek görüntüsü başka kamera hareketiyle sürer (görüntü başına bir kez,
  kesitlerin en çok %15'i: `IMAGE_REUSE_MAX_SHARE`). Yapay zekâ görseli ancak bundan sonra, kalan boşluklara girer.
- **Yapay zekâ sınırı (23.12.2026):** kesitlerin en çok %10'u (`AI_IMAGE_MAX_SHARE`). Sınırdan sonra sırayla: videodaki
  gerçek görüntüler (toplam tekrar en çok %23, konunun arşiv fotoğrafı stoktan önce), o kesit için bakılan en iyi stok
  görüntü (en az `IMAGE_FIT_FILL`, 0,22). Hiçbiri yoksa yine yapay zekâ, çünkü çok tekrarlı belgesel kalite kapısından
  geçmez ve gizli kalır; o zaman logda "Yapay zekâ sınırı aşılıyor" uyarısı çıkar. Neden: Gundremmingen belgeselinde
  98 kesitin 37'si yapay zekâydı. O videonun kesitleriyle hesap: Commons'tan ~14 yeni fotoğraf gelirse en çok %10, hiç
  gelmezse %20.
- Denetlenmeyenler: kendi grafiklerimiz, kanıt ve belge kartları, gazete sayfaları, yapay zekâ görselleri, kapaklar.
- Kartların %30 sınırı ve "ardışık iki cümlede kart olmaz" kuralı aynıdır. Kartlar artık videoya eşit yayılır;
  eskiden ilk boş kesitler bütün kartları alıyordu.
- Reddedilen görsel başka bir cümlede yeniden denenebilir.
- Servis yanıt vermezse üretim durmaz: görsel eskisi gibi denetlenmeden alınır.
- Ölçüm (21.12.2026, Paganini, 89 kesit): 261 görüntüye bakıldı, 190'ı uymadı. Videoya giren: arşiv %37, kanıt ve
  belge kartı %12, komşu görüntü %18 (kalite kapısının sınırı %25), gerisi stok. Cloudflare'ın günlük hakkı o gün
  bittiği için yapay zekâ payı ölçülemedi; aynı boşluklarla 3 kesit (%3) olurdu. Süre 18 dakika (eskiden 17-20).
- Logda "Görsel denetimi: … görüntüye bakıldı" satırı; her görselin puanı `media_report.json` içinde.

Her çalışmanın logunda "Arşiv eleme dökümü" satırı, kaynak başına kaç kaydın hangi aşamada elendiğini gösterir.
"Arşiv kesitleri … neyle doldu" satırı da arşiv kesitlerinin nereye gittiğini gösterir.
