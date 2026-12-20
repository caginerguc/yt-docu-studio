"""Geçici: yeni kapak düzenini gerçek arşiv portreleriyle dener (botun kendi arşiv araması) ve ilgili belgeselleri
YouTube'dan okur. Hiçbir şey yüklemez, yazmaz."""
import base64
import io
import logging
import sys

from PIL import Image, ImageDraw

sys.path.insert(0, ".")
logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
from src import config, packaging, thumb_pick as TP, thumbnail as T
from src.media_generator import MediaGenerator
from src.plan import PlanAct, PlanSentence, PlanShot, ProductionPlan, SeoPlan, SourceRef

PEOPLE = [("Alfred Hugenberg", "ER ZAHLTE TROTZDEM", "1927"), ("Fritz Lang", "ALLE WARNTEN IHN", "1927"),
          ("Niccolò Paganini", "TEUFELSGEIGER?", "1828"), ("Albert Einstein", "DURCHGEFALLEN?", "1896"),
          ("Otto von Bismarck", "ER WOLLTE KEINE KOLONIEN", "1884"), ("Rosa Luxemburg", "SIE WARNTE DAVOR", "1919"),
          ("Willy Brandt", "ER KNIETE NIEDER", "1970"), ("Marie Curie", "ZWEIMAL ABGELEHNT", "1911")]
sents = [PlanSentence(id=f"A1-0{i}", act_id=1, text=f"{n} war hier. {n} tat das. {n} sagte es.", evidence="belegt",
                      shots=[PlanShot(source="archive_photo", archive_query_en=n, archive_subject=n)])
         for i, (n, _, _) in enumerate(PEOPLE)]
plan = ProductionPlan(topic_id="metropolis-1927-der-beinahe-ruin-der-ufa", language="de",
                      collection_id="intrigen_und_zusammenbrueche", working_title="Metropolis 1927",
                      structure_variant="x", trend_link="", target_words=1,
                      sources=[SourceRef(id="S1", title="Metropolis (Film)", url="u", lang="de")],
                      acts=[PlanAct(act_id=1, name="n", sentences=sents)],
                      seo=SeoPlan(title="Warum zahlte Hugenberg den Metropolis-Flop trotzdem?", description_intro="",
                                  tags=[], hashtags=[], thumbnail_text="", thumbnail_tag="", thumbnail_prompt_en="",
                                  music_mood="serious_news", shorts_hook=""),
                      case_year="1927", case_no=16)
g = MediaGenerator(plan)
tiles = []
for i, (name, text, year) in enumerate(PEOPLE):
    p = config.SCENES_DIR / f"P{i}_shot1.jpg"
    got = g._archive_items(name, name, p, subject=name) or g._wikimedia(name, p)
    if not got:
        print("BULUNAMADI", name)
        continue
    o = g.origins.get(p.name, {})
    with Image.open(p) as im:
        size = im.size
    print("PORTRE", name, size, "| kişi:", TP.is_person_image(name, o.get("title") or ""), "|", o.get("source") or o.get("kind"),
          "|", (o.get("title") or "")[:70], "|", o.get("url"))
    new = T.build_thumbnail(p, text, 0, "AKTE 016", config.THUMB_DIR / f"new{i}.jpg", year=year)
    config.THUMB_PORTRAIT = False
    old = T.build_thumbnail(p, text, 0, f"AKTE {year}", config.THUMB_DIR / f"old{i}.jpg")
    config.THUMB_PORTRAIT = True
    tiles.append((name, size, new, old))
    with Image.open(p) as im:                      # yerel ince ayar için küçültülmüş orijinal
        im = im.convert("RGB")
        im.thumbnail((1400, 1400))
        b = io.BytesIO()
        im.save(b, "JPEG", quality=85)
    print(f"ORIG{i} " + base64.b64encode(b.getvalue()).decode())
for k, (name, size, new, old) in enumerate(tiles):
    sheet = Image.new("RGB", (1280, 360 + 30), (20, 20, 20))
    d = ImageDraw.Draw(sheet)
    for j, f in enumerate((new, old)):
        with Image.open(f) as im:
            sheet.paste(im.convert("RGB").resize((640, 360)), (j * 640, 30))
    d.text((8, 8), f"{name} {size[0]}x{size[1]}   |   YENİ (solda)   |   ESKİ düzen (sağda)", fill=(255, 220, 120))
    b = io.BytesIO()
    sheet.save(b, "JPEG", quality=80)
    print(f"SHEET{k} " + base64.b64encode(b.getvalue()).decode())

# ilgili belgeseller: gerçek kanal, Metropolis'e göre
sents2 = [PlanSentence(id="A1-00", act_id=1, text="Hugenberg kaufte die UFA.", evidence="belegt",
                       shots=[PlanShot(source="archive_photo", archive_subject=s) for s in ("Alfred Hugenberg", "UFA", "Babelsberg")])]
plan2 = plan.model_copy(update={"acts": [PlanAct(act_id=1, name="n", sentences=sents2)]})
print("İLGİLİ BLOK:\n" + (packaging.related_block(plan2) or "(boş)"))
