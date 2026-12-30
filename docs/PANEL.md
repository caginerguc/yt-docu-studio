# Panel sözleşmesi

Kanal sahibinin özel paneli botun `data/` dosyalarını okur ve `run_bot.yml`'i başlatabilir. Panel bu depoda değildir, ayrı
bir oturum yönetir. **Buradaki alan adları değiştirilmez;** gerekirse yanına yeni alan eklenir. Karşılaştırma: 26.12.2026.

## 1. Üretimi başlatma (`run_bot.yml`, `ref: main`)

| Görev | Girdiler |
|---|---|
| Video | `language=de`, `privacy=public`, `zamanli=true` |
| Üretim günü dışında video | aynısı ve `takvim_disi=true` (yalnızca kanal sahibi o an açıkça onayladıysa) |
| Yalnızca senaryo | `language=de`, `senaryo=true` |
| Deneme (yükleme yok) | `language=de`, `dry_run=true` |

- `zamanli=true`: son 30 saatte bu dilde video yüklendiyse üretmez (yalnızca bekleyen yorumu yazar), hazır senaryoyu kullanır,
  zayıfsa onarır ya da sonraki saate bırakır. Çarşamba ve Pazar dışında (ertesi sabah 08:00'e kadar pay var) video üretmez.
- `zamanli` olmadan başlatılan gerçek çalışma hiçbirini denetlemez: her zaman yeni senaryo yazar ve yükler. Panel kullanmaz.
- Deneme hazır senaryoyu kullanmaz, yenisini yazar: güçlü modellerin yaklaşık 30 isteğini harcar ve konusu bir yıl
  seçilmez. Salı, Çarşamba, Cumartesi ve Pazar yapılmaz.
- Üretim ve kapak yenileme aynı kuyruktadır: biri çalışır, en çok biri bekler; yeni gelen, bekleyenin yerini alır.
  Bekleyen çalışma başlarken güncel hafızayı okur, bu yüzden aynı günün ikinci videosu üretilmez.
- 11:10 çalışması video hazır olsa da gereklidir: gece yüklenen videonun ilk yorumunu o yazar.

## 2. Dosyalar

| Dosya | Alanlar | Dikkat |
|---|---|---|
| `runs.json` | `run`, `run_id`, `url`, `date`, `outcome`, `reason`, `topic_id`, `video_id`, `problems` | Biten her çalışma, son 40, eskiden yeniye. Kuyruktayken iptal edilen çalışma yazılmaz |
| `health.json` | `date`, `run`, `url`, `kind`, `topic_id`, `video_id`, `problems` | Yalnızca `uploaded` ve `failed`, son 40, eskiden yeniye |
| `history.json` | `status`, `video_id`, `title`, `date`, `privacy`, `publish_at`, `short_video_id`, `short_publish_at`, `case_no`, `pending_comment`; 27.12.2026'dan beri `aphorism` (finalden sonraki cümle, yoksa boş); 30.12.2026'dan beri `opening` (belgeselin ilk iki dakikası, metin listesi: "0:26 cümle"; eski kayıtlarda yok) | Sıra konunun **seçildiği** andır, yükleme sırası değil |
| `held_plan.json` | `date`, `reason`, `repairs`, `failures`, `used`, `plan.seo.title`, `plan.seo.thumbnail_text`, `plan.critique.overall`, `plan.word_count`, `draft` | `used: true` ya da `plan` yoksa hazır senaryo yok; `date`'ten sonra 5 gün geçerli |
| `usage.json` | `days`, `utc_days`, `months`; modelde `n`, `fail`, `tok`, `out` | `n` toplamdır, `fail` onun içindedir |
| `analytics.json` | `videos[id]`, `updated`, `data_until`, `gone` | Salı ve Cuma yenilenir; YouTube verisi ~3 gün geriden gelir |

`outcome`: `uploaded` (yüklendi), `held` (zayıf senaryo, sonraki saate kaldı), `scripted` (yalnızca senaryo), `script_failed`,
`produced` (deneme), `skipped` (`reason`: video zaten yüklendi ya da üretim günü değil), `cancelled` (durduruldu ya da süre
doldu), `failed`. Sorun olanlar yalnızca `failed`, `script_failed`, `cancelled` ve `problems` dolu olan `uploaded`.

## 3. Yanlış okunması kolay olanlar

- **Yayında mı?** `privacy == "public"` ya da `publish_at` geçmiş. Gece yüklenen videoda `privacy` hep `private` kalır, YouTube
  10:00'da kendisi açar. Yalnızca `privacy`'ye bakan panel bu videoları hiç göstermez.
- **Son video:** `status == "uploaded"` kayıtlardan yayında olanların `date`'i en yeni olanı. `date` yükleme anıdır.
- **Hazır senaryo** `held_plan.json`'dan okunur. `history.json`'daki eski `held` kayıtları ve `hold_reason` yayından sonra da kalır.
- **Hak günleri:** `days` ve `months` Pasifik saatiyle (`America/Los_Angeles`), `utc_days` UTC ile. Berlin'de 09:00'dan önce
  Gemini'nin günü hâlâ dündür. `cloudflare-flux` yalnızca `utc_days` içindedir.
- **Google'ın sayısı `usage.json`'dan büyükse** hata olmayabilir: dosya yalnızca üretim ve kapak çalışmalarını sayar (sayaç
  25.12.2026 23:14'ten beri var, Berlin), Yazar Karşılaştırması'nı saymaz; iptal edilen çalışmada o anda yolda olan istekler eksik kalır.
- **Tarih biçimleri:** `history`, `health`, `runs` ISO ve saat farkıyla; `publish_at`, `short_publish_at`, `usage.updated` UTC;
  `analytics.updated` ise `25.12.2026 13:34` (Berlin).
