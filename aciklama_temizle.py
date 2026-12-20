"""Geçici (kanal sahibinin onayıyla, 20.12.2026): 3 yayınlanmış videonun açıklamasındaki bağlantılardan izleme
# ikinci geçiş: güncelleme gecikmeli göründüyse yeniden doğrular (temizse dokunmaz)
parametrelerini (utm_*) atar. Europeana bu parametreye API anahtarını koyuyordu. Başlık, etiketler ve diğer alanlar
aynen kalır. Gizli değer yazdırılmaz."""
import sys

import requests

sys.path.insert(0, ".")
from src.archives import strip_tracking_text
from src.youtube_uploader import YouTubeUploader

IDS = ["6BmgdCDcCOM", "dxRiERi67jE", "Cl0zuiE9ALw"]
KEEP = ("title", "description", "categoryId", "tags", "defaultLanguage", "defaultAudioLanguage")

from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials

from src import config
from src.youtube_uploader import TOKEN_URI

creds = Credentials(token=None, refresh_token=config.YT_REFRESH_TOKEN, token_uri=TOKEN_URI,
                    client_id=config.YT_CLIENT_ID, client_secret=config.YT_CLIENT_SECRET)
creds.refresh(Request())
yt = YouTubeUploader()._service()
scopes = set((requests.get("https://oauth2.googleapis.com/tokeninfo", params={"access_token": creds.token},
                           timeout=15).json().get("scope") or "").split())
if not scopes & {"https://www.googleapis.com/auth/youtube", "https://www.googleapis.com/auth/youtube.force-ssl"}:
    print("İZİN YOK: token video düzenleyemez; hiçbir şey değiştirilmedi.", sorted(s.rsplit("/", 1)[-1] for s in scopes))
    sys.exit(1)

for vid in IDS:
    sn = yt.videos().list(part="snippet", id=vid).execute()["items"][0]["snippet"]
    old = sn.get("description", "")
    new = strip_tracking_text(old)
    print(f"VIDEO {vid} | {sn['title'][:70]} | parametre önce {old.count('utm_campaign=')} sonra {new.count('utm_')} "
          f"| uzunluk {len(old)} -> {len(new)}")
    if new == old:
        print("  değişiklik yok")
        continue
    if not (len(new) < len(old) and "utm_" not in new and len(new) <= 5000):
        print("  GÜVENLİK DENETİMİ TUTMADI, dokunulmadı")
        continue
    a, b = old.splitlines(), new.splitlines()
    if len(a) != len(b):
        print("  SATIR SAYISI DEĞİŞTİ, dokunulmadı")
        continue
    for x, y in zip(a, b):
        if x != y:
            print("  yeni satır:", y[:220])
    body = {"id": vid, "snippet": {k: sn[k] for k in KEEP if k in sn}}
    body["snippet"]["description"] = new
    yt.videos().update(part="snippet", body=body).execute()
    chk = yt.videos().list(part="snippet", id=vid).execute()["items"][0]["snippet"]
    print(f"  DOĞRULAMA parametre {chk.get('description', '').count('utm_campaign=')} | başlık aynı "
          f"{chk['title'] == sn['title']} | etiket aynı {chk.get('tags') == sn.get('tags')} | "
          f"açıklama beklenen {chk.get('description') == new}")
