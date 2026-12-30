"""Üretim planı: araştırma + yazar ekibinin çıktısı, medya/ses/render modüllerinin girdisi."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, Field

from src import config


class PlanShot(BaseModel):
    source: Literal["stock_video", "archive_photo", "ai_image"]
    stock_query_en: str = ""
    archive_query_en: str = ""
    archive_query_local: str = ""       # aynı konu videonun dilinde (Europeana/DDB: 'Glienicker Brücke 1962')
    archive_subject: str = ""           # kesitin gösterdiği şeyin adı (kişi, yer, kurum, olay): 'Konrad Kujau'
    ai_prompt_en: str = ""
    camera: str = "zoom_in"
    transition: Literal["cut", "crossfade"] = "cut"


class GraphicItem(BaseModel):
    key: str            # timeline: yıl | number: sayı | dossier: olgu kimliği | versus: sütun başlığı | map: yer adı
    text: str = ""      # timeline: olay | number: "birim|açıklama" | dossier: olgu metni | versus: sütun metni
                        # | map: "enlem,boylam" (Wikipedia koordinatı)


class PlanGraphic(BaseModel):
    """Kanalın grafik bölümü (src/graphics.py çizer). Bu cümlenin (ve span=2 ise sonrakinin) görüntüsünün yerine geçer."""
    kind: Literal["timeline", "number", "dossier", "versus", "map"]
    title: str = ""
    items: list[GraphicItem] = Field(default_factory=list)
    fact_ids: list[str] = Field(default_factory=list)
    status: str = "belegt"         # dossier damgası: belegt | behauptet | spekulativ
    source: str = ""               # alt satırdaki kaynak
    index: int = 1                 # "AKTE 01" numarası
    span: int = 1                  # 2 = sonraki cümlenin süresini de kaplar
    connect: bool = False          # map: yerler sırayla kesikli çizgiyle bağlanır (rota)
    case_no: int = 0               # renderer doldurur: üst etiket "AKTE 062 · ANLAGE 3"
    label: str = ""                # dossier kartının başlığı (boşsa "AKTENNOTIZ"; belge alıntısında "ORIGINALZITAT")


class PlanSentence(BaseModel):
    id: str
    act_id: int
    text: str
    evidence: str
    fact_ids: list[str] = Field(default_factory=list)
    pause_before: str = "none"          # none | short | long
    shots: list[PlanShot] = Field(default_factory=list)
    graphic: PlanGraphic | None = None
    year: str = ""                      # ekrandaki zaman şeridi: cümlenin anlattığı yıl (metinden veya olgusundan)
    aphorism: bool = False              # finalden sonraki düşünce: olgu değildir, onarım ve Short dışında tutulur

    @property
    def words(self) -> int:
        return len(self.text.split())


class PlanAct(BaseModel):
    act_id: int
    name: str
    chapter_title: str = ""
    sentences: list[PlanSentence] = Field(default_factory=list)


class SourceRef(BaseModel):
    id: str
    title: str
    url: str
    lang: str
    kind: str = "wikipedia"             # wikipedia | wikisource | archive_text | newspaper (src/primary_sources.py)
    meta: dict[str, str] = Field(default_factory=dict)   # belge: yıl, kısa ad; gazete: sayfa görüntüsü, ALTO, lisans

    @property
    def is_document(self) -> bool:
        return self.kind in ("wikisource", "archive_text", "newspaper")


class PlanFact(BaseModel):
    """Senaryonun dayandığı olgu (araştırma dosyasından). Arşiv görseli bulunamayan kesitte kanıt kartına yazılır."""
    id: str
    claim: str                          # videonun dilinde olgu metni
    status: str = "belegt"              # belegt | behauptet | spekulativ (kartın damgası)
    year: str = ""
    source_id: str = ""                 # sources[].id
    quote: str = ""                     # belge olgusu: belgedeki özgün alıntı (alıntı kartında gösterilir)


class SeoPlan(BaseModel):
    title: str
    description_intro: str
    tags: list[str]
    hashtags: list[str]
    thumbnail_text: str
    thumbnail_tag: str
    thumbnail_prompt_en: str
    thumbnail_device: str = ""           # kapaktaki özel tarihî cihazın adı ("CX-52"); yalnızca gerçek fotoğrafından çizilir
    thumbnail_place_en: str = ""         # o cihazın gerçek fotoğrafı yoksa çizilecek yer; cihaz yoksa ana
                                         # kişinin olaydaki gerçek yeri (yalnızca elle: Heinrich, Canossa'nın kapısında)
    music_mood: str
    shorts_hook: str
    discussion_question: str = ""        # kanalın ilk yorumu (elle sabitlenir; API sabitlemeye izin vermez)


class ShortLine(BaseModel):
    """Short'un kendi hikâyesinden bir cümle; altında belgeselin `picture` cümlesinin görüntüsü döner."""
    text: str
    evidence: str = "belegt"
    fact_ids: list[str] = Field(default_factory=list)
    picture: str = ""


class ShortPlan(BaseModel):
    """Dikey fragman (YouTube Short): kendi kısa hikâyesi (lines) ya da belgeselden seçilen cümleler."""
    sentence_ids: list[str]        # lines varsa: görüntüsü kullanılan belgesel cümleleri
    lines: list[ShortLine] = Field(default_factory=list)
    hook_text: str          # ilk saniyelerde ekranda
    title: str
    cover_text: str = ""    # Short'un kendi kapak yazısı (belgeselin kapağı başka bir olayı anlatabilir)
    cover_prompt_en: str = ""    # Short kapağının görüntüsü: seçilen cümlelerin kendi nesnesi (src/ai_cover.py)
    cover_device: str = ""       # SeoPlan.thumbnail_device ve thumbnail_place_en'in Short'taki karşılığı
    cover_place_en: str = ""

    def audio_ids(self) -> list[str]:
        """Kendi hikâyesindeki cümlelerin ses dosyası adları; metin değişirse ad da değişir (eski ses kullanılmaz)."""
        return [f"short_line_{i}_{hashlib.sha1(x.text.encode()).hexdigest()[:8]}" for i, x in enumerate(self.lines)]

    @classmethod
    def fallback(cls, acts: list["PlanAct"], seo: "SeoPlan", max_s: float = 46.0) -> "ShortPlan":
        """Model seçim yapamazsa: 1. perdenin ilk belgeli cümleleri, kendi içinde biten bir bulgu olarak
        (soru cümlesiyle bitmez: Short'un kendi sonu olsun)."""
        from src import stilbuch       # döngüsel içe aktarma yok; yalnızca yedek yolda gerekir
        first = [s for s in (acts[0].sentences if acts and acts[0].sentences else [])
                 if not s.text.rstrip().endswith("?") and not stilbuch.is_ritual(s.text)]

        def secs(s: PlanSentence) -> float:
            return s.words * 60 / config.WORDS_PER_MINUTE + config.SENTENCE_GAP_S

        ids: list[str] = []
        budget = max_s
        for s in first:
            if secs(s) > budget:
                break
            ids.append(s.id)
            budget -= secs(s)
        hook = seo.shorts_hook.strip()
        if len(hook) > 70:
            hook = hook[:67].rsplit(" ", 1)[0] + "…"
        return cls(sentence_ids=ids, hook_text=hook, title=seo.title[:80])


class ProductionPlan(BaseModel):
    topic_id: str
    language: str
    collection_id: str
    working_title: str
    structure_variant: str
    trend_link: str
    target_words: int
    word_count: int = 0
    est_minutes: float = 0.0
    sources: list[SourceRef]
    acts: list[PlanAct]
    facts: list[PlanFact] = Field(default_factory=list)     # cümlelerin fact_ids'inin işaret ettiği olgular
    seo: SeoPlan
    short: ShortPlan | None = None
    critique: dict = Field(default_factory=dict)
    # Açılış kartı "AKTE 062 · GLIENICKER BRÜCKE · 1962" (yer ve yıl olgulardan; numara yüklenen video sırası)
    case_place: str = ""
    case_year: str = ""
    case_no: int = 0
    # Filmin merkezindeki ad (src/packaging.py): başlık onunla açılır, kapakta onun portresi öne çıkar
    central_figure: str = ""
    # Anlatının dönüm noktaları (olgu kimlikleri): büyük kırılma, bölüm içi dönüşler ("2": "F7") ve filmin son cümlesi
    twist_fact: str = ""
    turn_facts: dict[str, str] = Field(default_factory=dict)
    finale_fact: str = ""
    aphorism_fits: bool = False         # konu, finalden sonra bir aforizmayı taşıyacak kadar ağır (anlatı planı karar verir)

    def sentences(self) -> list[PlanSentence]:
        return [s for a in self.acts for s in a.sentences]

    def aphorism(self) -> str:
        """Finalden sonraki düşünce; yoksa boş."""
        return next((s.text for s in self.sentences() if s.aphorism), "")

    def full_text(self) -> str:
        return " ".join(s.text for s in self.sentences())

    def shot_count(self) -> int:
        return sum(len(s.shots) for s in self.sentences())

    def recompute(self) -> None:
        sents = self.sentences()
        self.word_count = sum(s.words for s in sents)
        speech = self.word_count * 60 / config.WORDS_PER_MINUTE
        gaps = sum(config.SENTENCE_GAP_S + (config.TWIST_GAP_S if s.pause_before == "long" else 0) for s in sents)
        self.est_minutes = round((speech + gaps) / 60, 1)

    def save(self, path: Path | None = None) -> Path:
        path = Path(path or (config.OUTPUT_DIR / "plan.json"))
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(self.model_dump_json(indent=2), encoding="utf-8")
        return path

    @classmethod
    def load(cls, path: Path | None = None) -> "ProductionPlan":
        path = Path(path or (config.OUTPUT_DIR / "plan.json"))
        return cls.model_validate(json.loads(path.read_text(encoding="utf-8")))
