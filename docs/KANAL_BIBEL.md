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
- Açılış cümleleri, grafik bölümü olan cümleler ve geçiş cümleleri kart almaz.
- Ardışık iki cümlede kart olmaz ve her olgu bir kez gösterilir.
- Kartlar toplam kesitlerin en çok `EVIDENCE_CARD_MAX_SHARE` (%30) kadarı olabilir.

Her çalışmanın logunda "Arşiv eleme dökümü" satırı, kaynak başına kaç kaydın hangi aşamada elendiğini gösterir.
"Arşiv kesitleri … neyle doldu" satırı da arşiv kesitlerinin nereye gittiğini gösterir.
