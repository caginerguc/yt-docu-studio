# Proje notları (Vor der Realität / yt-docu-studio)

Bu dosya, bu depoda çalışan Claude oturumları için kalıcı notlardır.

## Her oturumda geçerli
- **Kural kartı** (aşağıda kendiliğinden yüklenir; yüklenmediyse önce oku): süreler, görüntü payları, arşivlerin durumu,
  yapay zekâ hakları ve yenilenme saatleri, yoğun saatler, zaman aşımları, hata kodları, yazı tipleri. Bu sayıları
  hafızadan söyleme, karttan al. Bir ayar değişirse kartı da değiştir; `tests/test_kurallar.py` farkı yakalar.
- **Devir notu** (o da yüklenir): kanal sahibiyle çalışma biçimi, verilmiş onaylar, korunan videolar, yarım işler. Bir iş
  bitince ya da yeni bir iş açık kalınca güncelle.
- Uzun konuşmada özetlemeden sonra emin olmadığın bir şey varsa bu iki dosyayı yeniden oku.

@docs/KURALLAR.md
@docs/DEVIR_NOTU.md

## Dış servisler: kesinleşmiş durum
- **Pexels API anahtarı vermiyor.** Kullanıcıdan Pexels anahtarı yenilemesini ya da yeni anahtar almasını isteme.
  Pexels kodda varsayılan kapalı (`PEXELS_ENABLED=0`); stok görüntü Pixabay'den gelir.
- **Pollinations kullanılmıyor** (görselleri kanal için zayıf bulundu). Yerine gerçek arşiv görselleri
  (Europeana, Library of Congress, Wikimedia Commons, Smithsonian, Met, Internet Archive); videonun içinde yapay
  zekâ görseli yalnızca son çare olarak Cloudflare Workers AI (FLUX).
- **Kapak istisnası (24.12.2026):** uzun video ve Short KAPAK dosyaları yapay zekâyla, gerçek fotoğraf gibi: olayın kendi
  yeri ya da nesnesi (yöntem 3); gerçek görsel yalnızca konunun kendisini gösteriyor ve ilgi çekiciyse yeniden çizilir
  (yöntem 2). `src/ai_cover.py`. Video içeriği kuralı değişmedi. **27.12.2026:** kişi hikâyesinde ana kişi (yaşamıyorsa, yüzü
  gerçek fotoğrafından) ve olayın nesnesi birlikte; tasarım notları `docs/KANAL_BIBEL.md`'de.

## Kanal-Bibel
- Kanal kimliği, outro akışı, YouTube Studio bitiş ekranı yerleşimi ve ses kaynaklarının lisans durumu:
  `docs/KANAL_BIBEL.md`. Koddaki değerler `src/config.py` kanal ayarlarından okunur.

## Kontroller ve proje skill'leri
- Kod değişikliğinden sonra `python tests/run.py` (yaklaşık yarım dakika; internet ve anahtar gerekmez, yapay zekâ hakkı
  harcamaz). Yeni davranışa kontrol ekle. Aynı kontroller her PR'da GitHub'da kendiliğinden çalışır
  (`.github/workflows/kontroller.yml`).
- `.claude/skills/uretim-sonucu`: son üretimin ya da senaryonun sonucunu gösterme. `.claude/skills/pr-paketi`: onaylanan
  değişikliği PR olarak hazırlama. Bir adım değişirse skill metnini de güncelle.

## Karar günlüğü, keşif oturumu ve sağlık alarmı
- **Değişiklik önermeden önce `docs/GELISTIRME_GUNLUGU.md`'yi oku.** Kanal sahibinin kararları (reddedilen
  öneriler dahil), büyük güncellemelerin eşiği ve dokunulmazlar orada. Reddedilen bir öneri, orada yazan koşul
  oluşmadıkça yeniden önerilmez; yeni bir karar alınınca tabloya eklenir.
- Geliştirme haftalık değil: 2 ayda bir zamanlanmış keşif oturumu yalnızca devrim niteliğindeki gelişmeleri
  uygular (PR açar, birleştirmez).
- Sessiz bozulmalar için `src/health.py`: üst üste iki sorunlu üretimde depoda "Sağlık alarmı" issue'su açar.
  Kanal sahibi böyle bir issue'yu gösterirse önce `data/health.json` ve ilgili çalışma kayıtlarına bak.
