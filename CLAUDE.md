# Proje notları (Vor der Realität / yt-docu-studio)

Bu dosya, bu depoda çalışan Claude oturumları için kalıcı notlardır.

## Dış servisler: kesinleşmiş durum
- **Pexels API anahtarı vermiyor.** Kullanıcıdan Pexels anahtarı yenilemesini ya da yeni anahtar almasını isteme.
  Pexels kodda varsayılan kapalı (`PEXELS_ENABLED=0`); stok görüntü Pixabay'den gelir.
- **Pollinations kullanılmıyor** (görselleri kanal için zayıf bulundu). Yerine gerçek arşiv görselleri
  (Europeana, Library of Congress, Wikimedia Commons, Smithsonian, Met, Internet Archive); yapay zekâ görseli
  yalnızca son çare olarak Cloudflare Workers AI (FLUX).

## Kanal-Bibel
- Kanal kimliği, outro akışı, YouTube Studio bitiş ekranı yerleşimi ve ses kaynaklarının lisans durumu:
  `docs/KANAL_BIBEL.md`. Koddaki değerler `src/config.py` kanal ayarlarından okunur.
