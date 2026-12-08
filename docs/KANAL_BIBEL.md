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
| 2 | Filmin asıl sorusu (film bu soruyu cevaplar) | „Warum gilt er trotzdem bis heute als schlechter Schüler?“ |
| 3 | Kanalın imzası, tek başına bir cümle | „Öffnen wir die Akte.“ |
| 4 | Yer ve tarihle sahne (tarihî şimdiki zaman) | „Aarau, Oktober 1896. Ein Siebzehnjähriger erhält sein Zeugnis.“ |

- „Öffnen wir die Akte.“ hiçbir zaman filmin ilk cümlesi değildir; en geç 5. cümlede gelir.
- **Denetim (kod):** `stilbuch.opening_problems` sırayı denetler. `stilbuch.shares_subject` de ilk iki cümlenin
  çalışma başlığının konusunu taşıyıp taşımadığına bakar. Kurala uymayan 1. perde bir kez geri bildirimle yeniden
  yazdırılır. Hâlâ uymuyorsa ya da sonraki adımlar (olgu denetimi, lektorat) sırayı bozduysa imza cümlesi kodla
  yerine konur (`agents_editorial.repair_opening`). Olgu ve soru cümlelerinin yeri kodla değiştirilmez.
- **Eleştirmen:** kanca puanı (`hook_score`) yalnızca ilk iki cümleye (~10 sn) göre verilir. İmza, atmosfer ya da
  sahneyle başlayan açılış en çok 5 alır.
- **Başlık uyumu:** SEO başlığı açılışın (ilk iki cümle) konusunu taşımak zorunda. Tıklayan izleyici vaadi ilk
  saniyelerde tanımalı.
- **İlk kesit = kapak görseli** (`THUMB_FIRST_SHOT=1`). İlk cümlenin ilk kesiti kapağın arka plan resmidir. Kaynağı
  kapak görselinin kaynağıdır: arşivse BEWEISSTÜCK kartı, yapay zekâysa KI-ILLUSTRATION etiketi. Kapak yedekten
  geldiyse (başka bir kesitin kopyası ya da boş tuval) ya da ilk cümle grafikse ilk kesite dokunulmaz.
- **Açılış kartı** „AKTE 062 · YER · YIL“ imza cümlesinde görünür (eskiden ilk cümlede). İmza yoksa eski kural
  geçerli: ilk üç cümleden grafik olmayan ilki. İmza cümlesi ve ardından gelen sahne cümlesi kanıt kartı almaz.

## Kapak

Kapak tıklamayı belirler: ilk tık gelmezse içerik ne kadar iyi olursa olsun izlenmez. Kapak arka planı artık en
büyük arşiv fotoğrafı değil, başlığa en uygun ve telefonda en okunaklı olanı (`src/thumb_pick.py`):

1. **Adaylar:** videonun arşiv fotoğraflarından yatay ve en az 1280 px olanlar. Film kareleri, tekrar kullanılan
   görseller ve dikey görseller alınmaz. Yeni indirme yapılmaz.
2. **Kod puanı:** her aday öneri listesindeki boyutta (168x94) ölçülür: karşıtlık, netlik, parlaklık. Belge ve
   harita gibi kâğıt ağırlıklı, çok karanlık ya da çok açık görseller puan kaybeder ve modele gösterilmez.
   Açılış cümlelerinin ve başlığın konusunun görselleri küçük bir artı alır.
3. **Görsel model** (`THUMB_JUDGE=1`): en iyi 4 aday (`THUMB_JUDGE_CANDIDATES`) gerçek kapak düzeniyle, yani
   yazı ve AKTE etiketi üzerindeyken, telefon boyutunda Gemini Flash'a gösterilir. Başlık ve kapak yazısı da
   verilir. Soru: "Hangisi başlığın vaadini bir bakışta anlatıyor?" Seçim ve Türkçe gerekçe loga yazılır
   ("Kapak seçimi (görsel model): …").
4. **Yedek:** model cevap vermezse kod puanı karar verir. Uygun arşiv görseli yoksa eskisi gibi yapay zekâ (FLUX),
   stok ya da Wikimedia.
5. **Kontrol:** adaylar ve seçilen (kırmızı çerçeve) `output/thumbnails/candidates.jpg` panelinde; GitHub Actions
   kayıt paketinde (`kayitlar-<n>`) görülebilir.

Seçilen görsel aynı zamanda belgeselin ilk kesitidir (bkz. Açılış).

## Short

- **Önce bulgu:** Short'un ilk cümlesi en çarpıcı belgeli sonuçtur (sayı, belge, çelişki). Sonra kurulum (yer, yıl,
  ne sanılıyordu), sonra tek cümleyle anlamı. Kod denetimi: ilk cümle `belegt` ve olgu kimlikli olmalı, soru
  olamaz. „Öffnen wir die Akte.“ Short'ta kullanılmaz.
- **Kanca yazısı** (ilk 3 sn, en çok 70 karakter): Short'un cevapladığı somut soru.
- **Sonda yönlendirme** (`SHORT_END_TEXT=1`), seslendirmesiz:
  - Son cümle boyunca üstte: „Die ganze Akte: ▶ verlinktes Video“.
  - Anlatımdan sonra 2,6 sn kapanış kartı: „Die ganze Akte ▶ verlinktes Video“ + belgeselin adı.
  - `SHORT_END_TEXT=0` ise eski kapanış kartı: „Die ganze Doku ▶ auf dem Kanal“, üstte yazı yok.
- **İlgili video bağlantısı:** API ile ayarlanamıyor. YouTube Studio'da Short'un ayrıntılarından "İlgili video"
  olarak belgesel elle seçilmeli. Yazı bu bağlantıyı gösterir; bağlantı yoksa yanıltıcı olur. Belgesel ve Short
  herkese açık olmalı (gizli videoya bağlantı izleyiciye görünmez).

## Outro

Kanalın kapanış animasyonu, aynı zamanda YouTube bitiş ekranının zemini.
- **Kod:** `src/outro.py`
- **Ölçü:** 20 sn, 1920x1080.
- **Nerede kullanılıyor:** Her uzun belgeselin sonuna otomatik ekleniyor. Short'lara eklenmiyor.

**Akış** (outro içindeki saniye):

| An | Olay |
|---|---|
| 0,26 / 0,60 / 0,97 | Flor lamba üç kez tıklıyor |
| ~1,7 | Işık oturuyor |
| 1,7–2,5 | Kırmızı ip mühürden iki dosyaya uzanıyor |
| 2,2 | "AKTE GESCHLOSSEN" damgası basılıyor |
| 2,6 | "NÄCHSTE AKTE" etiketi yazılmaya başlıyor |
| 3,6 | "VERWANDTE AKTE" etiketi yazılmaya başlıyor |
| son 0,6 sn | Görüntü kararıyor |
| son 1,5 sn | Lamba uğultusu sönüyor |

**Her videoya göre değişenler:**
- Arka plandaki filigran videonun kendi Akte numarasını taşıyor (`AKTE 012` gibi).
- Outro, ana videonun ayarlarıyla birebir eşleşiyor: fps, çözünürlük, piksel biçimi, ses örnekleme hızı ve kanal sayısı ana videodan `ffprobe` ile okunuyor. Sonra ffmpeg concat ile sona ekleniyor.
- Ana videonun müziği son 1 saniyede tamamen susuyor; outro'ya taşmıyor.

**Kalite kapısı.** Aşağıdakilerden biri tutmazsa ya da outro eklenemezse video **yüklenmiyor**:
- Son video süresi = ana video + 20 sn (±0,2 sn). Bu, kap için ve görüntü ile ses akışları için ayrı ayrı denetleniyor.
- Kare sayısı doğru olmalı.
- Birleşme noktası hatasız çözülmeli.

**Kontrol kareleri.** Her üretimde outro'nun 2. ve 5. saniyesinden birer kare çıkarılıyor:
- `output/outro_frames/outro_2s.jpg` ve `outro_5s.jpg`
- GitHub Actions'ta `kayitlar-<n>` artifact'inde duruyor.

**Kapatmak için:** `OUTRO_ENABLED=0`

### YouTube Studio bitiş ekranı yerleşimi

YouTube bitiş ekranı en çok 20 sn sürebiliyor. Öğeleri **videonun son 20 saniyesine**, yani outro'nun başından
sonuna kadar yerleştir. Koordinatlar 1920x1080 kareye göre; parantez içinde genişlik ve yüksekliğe oranı var.

| Öğe | Yerleşim | Outro'daki karşılığı |
|---|---|---|
| **Abone ol** | merkez (520, 490), yarıçap 150, yani kutu (370, 340)–(670, 640) (x %19,3–%34,9, y %31,5–%59,3) | soldaki mühür halkası |
| **Video 1** | (1150, 150)–(1790, 510), 640x360 (x %59,9–%93,2, y %13,9–%47,2) | "NÄCHSTE AKTE" çerçevesi |
| **Video 2** | (1150, 600)–(1790, 960), 640x360 (x %59,9–%93,2, y %55,6–%88,9) | "VERWANDTE AKTE" çerçevesi |

Öneri:
- **Video 1:** "En son yüklenen" ya da "İzleyiciye en uygun".
- **Video 2:** Konuyla ilgili belirli bir video.

Etiketler de buna göre yazılmış: "Nächste Akte" ve "Verwandte Akte".

## Ses kaynakları

| Dosya | Kullanım | Lisans |
|---|---|---|
| `assets/sfx/flor_lampe.wav` (orijinal kaydın 7,0–11,5. saniyeleri, mono, 48 kHz) | Outro: flor lamba açılışı ve uğultu | **flor_lampe: lisansı kontrol edilecek** |
| Damga darbesi, daktilo tuşları | Outro | Kodda üretiliyor (`src/outro.py`), dış kaynak yok |
| `assets/music/` | Belgesel müziği | Parça listesi ve lisanslar: `assets/music/classical/README.md` |

## Görseller: lisans ve kanıt kartı

Arşiv kesitlerinde kullanılan görsellerin lisansları ve atıf kuralı:

| Lisans | Durum | Atıf |
|---|---|---|
| Kamu malı, CC0, kurumun "bilinen kısıtlama yok" beyanı | Alınır | Gerekmez; BEWEISSTÜCK kartında kurum adı |
| CC BY (yalnızca atıf) | Alınır (`CC_BY_IMAGES=1`), videoda en çok `CC_BY_MAX_PER_VIDEO` (12) görsel | Belgesel açıklamasının sonunda "Bildnachweise": eser, yazar, lisans, bağlantı ve lisans metinlerinin adresi. Short açıklaması belgeselin açıklamasına yönlendirir. |
| CC BY-SA, NC, ND, lisansı belirsiz | Alınmaz | — |

Arşiv kesitinde arama sırası:
1. Konunun kaynak Wikipedia makalelerindeki görseller. Adı ya da açıklaması kesitin konusuyla eşleşmeli.
2. Müze ve kütüphane arşivleri (Europeana, Library of Congress, Smithsonian, Met).
3. Wikimedia Commons.
4. Internet Archive filmi.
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

Her çalışmanın logunda "Arşiv eleme dökümü" satırı, kaynak başına kaç kaydın hangi aşamada elendiğini gösterir.
"Arşiv kesitleri … neyle doldu" satırı da arşiv kesitlerinin nereye gittiğini gösterir.
