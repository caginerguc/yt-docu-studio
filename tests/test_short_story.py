"""Short'un kendi kısa hikâyesi: yazım, olgu denetimi, konuyu bilmeyen okur, aynı ses, belgeselin görüntüleri (PR #83).

28.12.2026: Tokyo Rose Short'u belgeselin beş kopuk cümlesinden kurulmuştu; bir izleyici "Niemand blickt durch!" yazdı.
"""

import copy
import json
import re
import subprocess
import wave
from types import SimpleNamespace as NS

import numpy as np
from common import TMP, done, load_json, ok

from src import agent_researcher as AR, agents_editorial as E, config, media_generator as M, short_renderer as R, video_renderer as V
from src.llm import LLMError
from src.plan import PlanAct, PlanGraphic, PlanSentence, ProductionPlan, ShortLine, ShortPlan

config.LLM_ROUND_WAITS_S = ()
raw = load_json("held_plan.json")
plan = ProductionPlan.model_validate(raw["plan"])
d = AR.Dossier.from_dict(copy.deepcopy(raw["dossier"]))
told = {f for s in plan.sentences() for f in s.fact_ids} - set(d.side)
facts = [f for f in d.facts if f.id in told and f.status == "belegt"]
F, G = facts[0].id, facts[1].id
seen = [s for s in plan.sentences() if s.graphic is None]
TEXT = [
    "Im Kernkraftwerk Gundremmingen sterben 2 Arbeiter bei einer Reparatur.",
    "Es ist der erste tödliche Unfall in einem deutschen Atomkraftwerk. Lange spricht kaum jemand darüber.",
    "Die beiden Schlosser sollen an diesem Tag nur ein undichtes Ventil öffnen.",
    "Doch hinter dem Ventildeckel steht noch heißes Wasser unter hohem Druck.",
    "„Drucklos“ hatte ihnen die Schichtleitung zuvor gemeldet. Niemand prüft die Angabe noch einmal nach.",
    "Ein Gericht klärt später die Schuld, und das Kraftwerk läuft weiter.",
]


def line(i, text=None, **kw):
    return {"text": text or TEXT[i], "evidence": "belegt", "fact_ids": [F if i % 2 else G], "picture_id": seen[3 * i].id, **kw}


def story(lines=None, **kw):
    return {
        "main_point": "Ein Ventil galt als drucklos und stand unter Druck.",
        "opening_fact": G,
        "conflict_fact": G,
        "door": "Wer hat das Ventil freigegeben?",
        "lines": lines or [line(i) for i in range(len(TEXT))],
        "hook_text": "Was stand noch hinter dem Ventildeckel?",
        "title": "Der erste tödliche Unfall in einem deutschen Atomkraftwerk",
        "cover_text": "Der erste tödliche AKW-Unfall",
        "cover_object": "Ventildeckel",
        "cover_prompt_en": "A rusted steel valve in a boiler room",
        **kw,
    }


GOOD, BAD = {"problems": [], "gives_away": []}, {"problems": [{"line": "2", "problem": "The fact names another place."}], "gives_away": []}
LEAK = {"problems": [], "gives_away": [TEXT[5]]}
CLEAR = {"who": "w", "what_happened": "h", "conflict": "c", "background": [], "still_open": "o", "just_stops": False, "unclear": [], "understood": True}
FOGGY = {**CLEAR, "unclear": ["'Schichtleitung' is never explained"], "understood": False}
LOST = {**CLEAR, "understood": False}
PICK = {
    **{k: v for k, v in story().items() if k not in ("lines", "main_point", "opening_fact", "conflict_fact", "door")},
    "sentence_ids": plan.short.sentence_ids,
    "answer_id": plan.short.sentence_ids[0],
    "cover_object": plan.sentences()[0].text.split()[-1],
}


class Judge:
    """Adıma göre sıradaki cevap; doğrulamadan dönenler `asks`, istekler `prompts` içinde."""

    last_model = "sahte"

    def __init__(self, **outs):
        self.outs, self.asks, self.prompts, self.kwargs = {k: list(v) for k, v in outs.items()}, [], {}, {}

    def generate_json(self, prompt, schema, validate=None, label="", **kw):
        self.prompts.setdefault(label, []).append(prompt)
        self.kwargs[label] = kw
        while queue := self.outs.get(label.replace("-", "_")):
            out = schema(**queue.pop(0))
            try:
                if validate:
                    validate(out)
                return out
            except ValueError as e:
                self.asks.append(str(e))
        raise LLMError("sahte modelin cevabı yok")


def make(twist="", finale="", **outs):
    crew = E.EditorialCrew(None, "de", Judge(**outs))
    crew.set_story(twist, {}, finale)
    return crew.make_short(plan.acts, plan.seo, d), crew.judge


# --- 1. Hikâye yazılır, denetlenir, görüntüsünü belgeselden alır
s, j = make(short_story=[story()], short_facts=[GOOD], short_reader=[CLEAR])
ok([x.text for x in s.lines] == TEXT, "Short'un kendi cümleleri, baştaki „ kesilmeden")
ok(s.sentence_ids == [x.picture for x in s.lines] == [seen[3 * i].id for i in range(6)], "her cümlenin görüntüsü belgeselden")
ok(s.hook_text.startswith("Was stand") and s.cover_text and s.cover_prompt_en and "short" not in j.prompts, "ekran yazısı ve kapak aynı cevaptan")
ask = j.prompts["short-story"][0]
ok("never heard of this topic" in ask and "explained in plain words" in ask and "hook_text:" in ask and "Never ask" in ask, "istek: konuyu bilmeyen izleyici, açıklanan adlar")
ok(ask.index("ONE POINT (main_point), written first") < ask.index("THE STORY (lines)") and "Leave out every fact" in ask and "5-11 words" in ask, "istek: önce tek ana nokta, kısa cümleler")
ok(next(iter(E.ShortStoryOut.model_fields)) == "main_point" and "side topic" in j.prompts["short-reader"][0], "ana nokta cümlelerden önce yazılır, okur dağıtan yan konuyu da söyler")
ok(not E.stilbuch.is_open_claim(E.SHORT_EXAMPLE.split("\n")[-1]) and "begnadigt" not in E.SHORT_EXAMPLE, "örnek sonu söylemez")
ok(all(len(t.split()) <= E.SHORT_SENTENCE[2] for t in E.stilbuch.split_sentences(E.SHORT_EXAMPLE)), "örnek metin kendi kuralına uyar")
ok(facts[0].claim in ask and f"{seen[0].id}" in ask and not any(f"\n{x} | " in ask for x in {f.id for f in d.facts} - told), "yalnızca belgeselde anlatılan olgular")
ok(j.kwargs["short-story"]["main"] == config.WRITER_MODELS[: config.WRITER_MAIN_COUNT], "senaryoyu yazan güçlü model yazar")
check, reader = j.prompts["short-facts"][0], j.prompts["short-reader"][0]
ok(TEXT[2] in check and facts[0].evidence_quote in check, "olgu denetimi cümleyi kaynağıyla görür")
ok(TEXT[2] in reader and facts[0].claim not in reader and "Gundremmingen" not in reader.replace(TEXT[0], ""), "okur yalnızca Short'u görür")
ok(config._TASK_LABELS["short-facts"] == "facts", "olgu denetimi ikinci modelde")
old = ShortPlan.model_validate({"sentence_ids": ["A1-00"], "hook_text": "h", "title": "t"})
ok(old.lines == [] and old.audio_ids() == [], "eski planlar yüklenir")

# --- 2. Kurallar: her biri geri gönderilir
rules = {
    "write 5-9 lines": story([line(i) for i in range(4)]),
    "spoken length": story([line(i, "Zwei Arbeiter sterben im Kraftwerk.") for i in range(6)]),
    "needs fact_ids": story([line(0, fact_ids=["F999"]), *[line(i) for i in range(1, 6)]]),
    "more than 18 words": story([line(0, " ".join(["Wasser"] * 19) + "."), *[line(i) for i in range(1, 6)]]),
    "which no FACT says": story([line(0, "Im Kernkraftwerk Gundremmingen sterben 777 Arbeiter bei einer Reparatur."), *[line(i) for i in range(1, 6)]]),
    "is a question": story([*[line(i) for i in range(5)], line(5, "Ein Gericht klärt später die Schuld, doch wer hat das Ventil freigegeben?")]),
    "something is unknown": story([*[line(i) for i in range(5)], line(5, "Bis heute ist nicht bekannt, wer das Ventil an diesem Tag freigegeben hat.")]),
    "speaks to the viewer": story([*[line(i) for i in range(5)], line(5, "Wussten Sie das? Das Kraftwerk läuft nach dem Unfall weiter.")]),
    "file-opening phrase": story([line(0), line(1), line(2, "Öffnen wir die Akte. Zwei Schlosser sollen ein undichtes Ventil öffnen."), *[line(i) for i in range(3, 6)]]),
    "time-bound wording": story([*[line(i) for i in range(5)], line(5, "Ein Gericht klärt später die Schuld, und das Kraftwerk ist jetzt abgeschaltet.")]),
    "cover_text": story(cover_text="KURZ"),
    "cover_object": story(cover_object="Zeppelin"),
    "cover_place_en": story(cover_device="CX-52"),
    "hook_text must be": story(hook_text="Kurz?"),
    "title must be": story(title="Kurz"),
    "is not allowed": story(cover_text="Der unglaubliche Unfall im Kraftwerk"),
    "its number": story(cover_text="777 Grad heißes Wasser: Der erste Unfall"),
    "leave the year out": story([line(0, "1975 sterben im Kernkraftwerk Gundremmingen 2 Arbeiter bei einer Reparatur."), *[line(i) for i in range(1, 6)]],
                                cover_text="Der erste tödliche AKW-Unfall 1975"),
}
for want, bad in rules.items():
    s, j = make(short_story=[bad, story()], short_facts=[GOOD], short_reader=[CLEAR])
    ok(s.lines and len(j.asks) == 1 and want in j.asks[0], f"geri gönderilir: {want}")
s, j = make(short_story=[story(cover_object="Zeppelin"), story(cover_object="Zeppelin")], short_facts=[GOOD], short_reader=[CLEAR])
ok(s.lines and not s.cover_prompt_en, "kapak kuralı bir kez sorulur, Short'u durdurmaz")
long = story([line(0), line(1, "Es ist der erste tödliche Unfall in einem deutschen Atomkraftwerk, und lange spricht kaum jemand darüber."), *[line(i) for i in range(2, 6)]])
s, j = make(short_story=[long, story()], short_facts=[GOOD], short_reader=[CLEAR])
ok(s.lines[1].text == TEXT[1] and len(j.asks) == 1 and "line 2: 'Es ist" in j.asks[0] and "two short sentences" in j.asks[0], "uzun cümle bir kez bölünmek üzere geri gönderilir")
s, j = make(short_story=[long, long], short_facts=[GOOD], short_reader=[CLEAR])
ok(s.lines and len(j.asks) == 1, "yine uzunsa Short durmaz")
s, _ = make(short_story=[story(title="Was geschah hinter dem Ventildeckel?")], short_facts=[GOOD], short_reader=[CLEAR],
            short_question=[{"answered": True, "sentence_id": "L4"}, {"answered": False, "better_question": "Wer starb im Kernkraftwerk Gundremmingen?"}])
ok(s.hook_text.startswith("Was stand") and s.title == "Wer starb im Kernkraftwerk Gundremmingen?", "ekrandaki soru ve soru biçimindeki başlık Short'ta yanıtlanır")
s, _ = make(short_story=[story([line(i, picture_id="A9-99" if i == 1 else seen[0].id) for i in range(6)])], short_facts=[GOOD], short_reader=[CLEAR])
ok(len(set(s.sentence_ids)) == 6 and set(s.sentence_ids) <= {x.id for x in seen}, f"bilinmeyen ya da yinelenen görüntü yerine boş olan: {s.sentence_ids}")

# --- 3. İkinci göz ve konuyu bilmeyen okur
second = story([line(i, t.replace("Schichtleitung", "Leitung der Schicht")) for i, t in enumerate(TEXT)])
s, j = make(short_story=[story(), second], short_facts=[BAD, GOOD], short_reader=[CLEAR, CLEAR])
again = j.prompts["short-story"][1]
ok("Leitung der Schicht" in s.lines[4].text and "line 2: The fact names another place." in again and f"5. {TEXT[4]}" in again, "olgu hatası bir kez düzelttirilir")
s, j = make(short_story=[story(), second], short_facts=[GOOD, GOOD], short_reader=[FOGGY, CLEAR])
ok("Leitung der Schicht" in s.lines[4].text and "never explained" in j.prompts["short-story"][1], "anlaşılmayan yer bir kez düzelttirilir")
s, _ = make(short_story=[story(), second], short_facts=[GOOD, GOOD], short_reader=[FOGGY, {**FOGGY, "unclear": ["a", "b"]}])
ok(s.lines[4].text == TEXT[4], "ikisi de bulanıksa daha az sorunlu olan")
s, _ = make(short_story=[story(), second], short_facts=[GOOD, BAD], short_reader=[LOST, CLEAR])
ok(s.lines[4].text == TEXT[4], "olgu hatası olan sürüm hiç kullanılmaz")
s, j = make(short_story=[story(), second], short_facts=[GOOD, GOOD], short_reader=[LOST, CLEAR])
ok("could not tell what happened" in j.prompts["short-story"][1], "anlatamıyorsa da yeniden yazılır")

# Belgeselin cevabı ve sonu Short'ta söylenmez (kanal sahibi, 28.12.2026)
s, j = make(short_story=[story(), second], short_facts=[LEAK, GOOD], short_reader=[CLEAR, CLEAR])
ok("Leitung der Schicht" in s.lines[4].text and f"only the documentary should tell: {TEXT[5]}" in j.prompts["short-story"][1], "cevabı ya da sonu ele veren metin bir kez düzelttirilir")
s, _ = make(short_story=[story(), second], short_facts=[LEAK, LEAK], short_reader=[CLEAR, CLEAR])
ok(s.lines[4].text == TEXT[4], "yine de ele veriyorsa Short durmaz")
s, j = make(short_story=[story(), second], short_facts=[GOOD, GOOD], short_reader=[{**CLEAR, "still_open": " "}, CLEAR])
ok("Leitung der Schicht" in s.lines[4].text and "leaves nothing open" in j.prompts["short-story"][1], "merak bırakmayan son cümle bir kez düzelttirilir")
T, Z = facts[2].id, facts[3].id
door = [*[line(i) for i in range(5)], line(5, fact_ids=[Z])]
s, j = make(T, Z, short_story=[story([*door[:2], line(2, fact_ids=[T]), *door[3:]]), story(door)], short_facts=[GOOD], short_reader=[CLEAR])
ok(len(j.asks) == 1 and "line 3 tells a HELD BACK fact" in j.asks[0] and s.lines[5].fact_ids == [Z], "kırılmayı ve finali hikâye anlatamaz, yalnızca son cümle kapısını aralar")
told_twist = story([*door[:2], line(2, fact_ids=[T]), *door[3:]])
# Güçlü açılış ve gerçek bir kapı (29.12.2026: Canossa Short'u en çarpıcı anı sona bırakmış, sıradan bir olayla bitmişti)
s, j = make(short_story=[story(opening_fact=F), story()], short_facts=[GOOD], short_reader=[CLEAR])
ok(len(j.asks) == 1 and f"line 1 must open with your opening_fact {F}" in j.asks[0], "en çarpıcı an ilk cümlede değilse bir kez geri gider")
s, j = make(short_story=[story(opening_fact=F), story(opening_fact=F)], short_facts=[GOOD], short_reader=[CLEAR])
ok(s.lines and len(j.asks) == 1, "yine değilse Short durmaz")
for x in ("F999", T):
    s, j = make(T, Z, short_story=[story(door, opening_fact=x)], short_facts=[GOOD], short_reader=[CLEAR])
    ok(s.lines and not j.asks, "bilinmeyen ya da belgesele saklanan olgu açılışa zorlanmaz")
s, j = make(T, Z, short_story=[story(), story(door)], short_facts=[GOOD], short_reader=[CLEAR])
ok(len(j.asks) == 1 and "only the next event of the story" in j.asks[0] and s.lines[5].fact_ids == [Z], "son cümle saklanan olguya işaret etmiyorsa bir kez geri gider")
s, j = make(short_story=[story([line(0, "Heinrich IV. steht 1975 vor dem Kernkraftwerk Gundremmingen."), *[line(i) for i in range(1, 6)]]), story()], short_facts=[GOOD], short_reader=[CLEAR])
ok(len(j.asks) == 1 and "royal numeral" in j.asks[0], "kral ve papa sayıları söylendiği gibi yazılır")
ok(not any(E._ROYAL.search(x) for x in (*TEXT, "Er wohnt im Haus.", "A. B. Müller")) and all(E._ROYAL.search(f"Papst {x}. geht") for x in ("I", "II", "IV", "VII", "IX", "XIII", "XVI")), "yalnızca Roma rakamları")
STOPS = {**CLEAR, "just_stops": True}
s, j = make(short_story=[story(), second], short_facts=[GOOD, GOOD], short_reader=[STOPS, CLEAR])
ok("Leitung der Schicht" in s.lines[4].text and f"'{TEXT[5]}' is only one more event" in j.prompts["short-story"][1], "yalnızca sıradaki olayı söyleyen son bir kez düzelttirilir")
s, _ = make(short_story=[story(), second], short_facts=[GOOD, GOOD], short_reader=[STOPS, {**FOGGY, "unclear": ["a", "b", "c"]}])
ok("Leitung der Schicht" in s.lines[4].text, "zayıf son, birkaç küçük takılmadan ağırdır")
s, _ = make(short_story=[story(), second], short_facts=[LEAK, GOOD], short_reader=[CLEAR, {**FOGGY, "unclear": ["a", "b", "c"]}])
ok("Leitung der Schicht" in s.lines[4].text, "cevabı ele vermek de")
fields = list(E.ShortStoryOut.model_fields)
ok(fields[:5] == ["main_point", "opening_fact", "conflict_fact", "door", "lines"], "açılış, çatışma ve kapı cümlelerden önce seçilir")
# Hızlı başlangıç (02.01.2027, YouTube'un Canossa Short'u için analizi: 4-11. saniyede %98'den %37'ye düşüş)
slow = story([line(0, "Im Kernkraftwerk Gundremmingen sterben an einem Tag im November 2 Arbeiter bei einer Reparatur."), *[line(i) for i in range(1, 6)]])
s, j = make(short_story=[slow, story()], short_facts=[GOOD], short_reader=[CLEAR])
ok(len(j.asks) == 1 and "is too slow" in j.asks[0] and "at most 10 words" in j.asks[0] and s.lines[0].text == TEXT[0], "uzun ilk cümle bir kez geri gider")
s, j = make(short_story=[slow, slow], short_facts=[GOOD], short_reader=[CLEAR])
ok(s.lines and len(j.asks) == 1, "yine uzunsa Short durmaz")
Q = facts[4].id
late = [line(i, fact_ids=[Q if i == 3 else G]) for i in range(6)]
s, j = make(short_story=[story(late, conflict_fact=Q), story()], short_facts=[GOOD], short_reader=[CLEAR])
at = sum(len(t.split()) for t in TEXT[:4])
ok(len(j.asks) == 1 and f"(conflict_fact {Q}) must be told within the first 22 words, now it ends at word {at}" in j.asks[0], "geç gelen çatışma bir kez geri gider")
s, j = make(short_story=[story(conflict_fact=Q), story(conflict_fact=Q)], short_facts=[GOOD], short_reader=[CLEAR])
ok(s.lines and len(j.asks) == 1 and "never comes" in j.asks[0], "hiç gelmeyen de; yine gelmezse Short durmaz")
s, j = make(T, Z, short_story=[story(door, conflict_fact=T)], short_facts=[GOOD], short_reader=[CLEAR])
ok(s.lines and not j.asks, "belgesele saklanan olgu çatışma diye zorlanmaz")
ok(f'only these words: "{" ".join(" ".join(TEXT).split()[:22])}"' in j.prompts["short-reader"][0], "okura ilk 10 saniyenin sözleri ayrıca sorulur")
s, j = make(short_story=[story(), second], short_facts=[GOOD, GOOD], short_reader=[{**CLEAR, "conflict": " "}, CLEAR])
ok("Leitung der Schicht" in s.lines[4].text and "knows no conflict, only the setting" in j.prompts["short-story"][1], "ilk 10 saniyede çatışma yoksa bir kez düzelttirilir")
s, j = make(short_story=[story(), second], short_facts=[GOOD, GOOD], short_reader=[{**CLEAR, "background": TEXT[1:4]}, CLEAR])
ok("Leitung der Schicht" in s.lines[4].text and "3 sentences merely explain" in j.prompts["short-story"][1], "ikiden çok açıklayan cümle bir kez düzelttirilir")
s, j = make(short_story=[story()], short_facts=[GOOD], short_reader=[{**CLEAR, "background": TEXT[1:3]}])
ok(len(j.prompts["short-story"]) == 1, "iki açıklayan cümle serbest")
ask = j.prompts["short-story"][0]
ok("never the background" in ask and "say how it came to this" not in ask and "between second 4 and 20" in ask, "istek: önce çatışma, sonra geçmiş")
example = E.SHORT_EXAMPLE.split("\n")
ok(len(example[0].split()) <= E.SHORT_OPENING[0] and len(" ".join(example[:3]).split()) <= E.SHORT_OPENING[1], "örnek metin hızlı başlar")
s, j = make(T, Z, short_story=[told_twist, told_twist], short_facts=[GOOD], short_reader=[CLEAR])
ok(s.lines and len(j.asks) == 1, "bir kez sorulur; içeriği söylemiyorsa Short durmaz")
ask = j.prompts["short-story"][0]
ok(f"\n{T} HELD BACK | " in ask and f"\n{Z} HELD BACK | " in ask and ask.count(" HELD BACK | ") == 2 and "exactly one door open" in ask, "saklanan olgular istekte işaretli")
hidden = [x for x in plan.sentences() if {T, Z} & set(x.fact_ids)]
ok(hidden and not any(f"\n{x.id}: " in ask or f"\n{x.id} [" in ask for x in hidden), "onları anlatan belgesel cümleleri yazara verilmez")
ok(plan.seo.title in j.prompts["short-facts"][0] and f"({', '.join(sorted({T, Z}))})" in j.prompts["short-facts"][0] and s.hook_text in j.prompts["short-facts"][0], "denetçi filmin sorusunu ve ekran yazısını da görür")
for reply in ({}, {"short": [PICK, PICK]}):
    s, j = make(T, Z, **reply)
    ok(not any(f"{x.id} (~" in j.prompts["short"][0] for x in hidden) and s.sentence_ids, "yedek yolda da seçilemezler")

s, _ = make(short_story=[story()], short_facts=[GOOD], short_reader=[FOGGY])
ok(s.lines[4].text == TEXT[4], "ikinci sürüm alınamazsa ilki")
s, _ = make(short_story=[story()], short_facts=[GOOD])
ok(len(s.lines) == 6, "okur denetimi yapılamazsa Short yine kendi hikâyesiyle")

# --- 4. Olmazsa eski yol
for why, outs in {
    "iki sürümde de olgu hatası": dict(short_story=[story(), second], short_facts=[BAD, BAD], short_reader=[CLEAR, CLEAR]),
    "olgu denetimi yapılamadı": dict(short_story=[story()]),
    "yazar yok": {},
}.items():
    s, j = make(short=[PICK, PICK], **outs)
    ok(not s.lines and s.sentence_ids == plan.short.sentence_ids, f"{why}: belgeselden seçilen cümleler")
config.SHORT_STORY = False
s, j = make(short=[PICK, PICK], short_story=[story()], short_facts=[GOOD], short_reader=[CLEAR])
ok(not s.lines and "short-story" not in j.prompts, "tek ayarla kapanır")
config.SHORT_STORY = True

# --- 5. Son okuma ve onarım
s, _ = make(short_story=[story()], short_facts=[GOOD], short_reader=[CLEAR])
crew = E.EditorialCrew(None, "de", Judge(proofread_packaging=[{"corrections": [
    {"sentence_id": "short_line_2", "corrected_text": TEXT[2].replace("undichtes", "undichte")},
    {"sentence_id": "short_line_0", "corrected_text": TEXT[0].replace("2 Arbeiter", "3 Arbeiter")}]}]))
crew.proofread_packaging(plan.seo, s)
ok("undichte " in s.lines[2].text and s.lines[0].text == TEXT[0], "yazım düzelir, sayı değişmez")
ok(R.short_cover_text(plan, s)[0] == s.cover_text, "kapak yazısı Short'un kendisinden")
ok(R.short_cover_text(plan, s.model_copy(update={"lines": [ShortLine(text="1975 sterben 2 Arbeiter.")]}))[1] == "1975", "kapak yılı Short'un metninden")

# --- 6. Aynı ses
config.AUDIO_DIR = TMP / "audio"
config.AUDIO_DIR.mkdir()
g = M.MediaGenerator.__new__(M.MediaGenerator)
g.lang = config.get_lang("de")
for google in (True, False):
    config.GOOGLE_TTS_API_KEY, calls = "x" if google else "", []
    g.plan = NS(case_no=0, short=s, sentences=lambda: [NS(id="A1-00", text="Eins.")])
    g._google_tts_one = lambda sid, text, cfg, calls=calls: calls.append(("google", sid, text))

    async def edge(sem, sid, text, calls=calls):
        calls.append(("edge", sid, text))

    g._tts_one = edge
    g.generate_narration()
    ok([c[1] for c in calls[-6:]] == s.audio_ids() and len({c[0] for c in calls}) == 1, f"Short'u belgeselin sesi okur ({calls[0][0]})")
ok(s.audio_ids()[0] != s.model_copy(update={"lines": [ShortLine(text="Anders.")]}).audio_ids()[0], "metin değişirse eski ses kullanılmaz")
(config.AUDIO_DIR / f"{s.audio_ids()[0]}.mp3").write_bytes(b"x")


def broken(*_):
    raise M.GoogleTTSError("503")


g._google_tts_one = broken
g._short_lines(google=True)
ok(not list(config.AUDIO_DIR.glob("short_line_*")), "bir cümle bile okunamazsa yarım ses kalmaz")
(config.AUDIO_DIR / f"{s.audio_ids()[0]}.mp3").write_bytes(b"x")
g._clear_audio()
ok(not list(config.AUDIO_DIR.glob("short_line_*")), "ses değişirse Short'un sesleri de silinir")
calls = []
g.plan = NS(case_no=0, short=old)
g._google_tts_one = lambda *a: calls.append(a)
g._short_lines(google=True)
ok(not calls, "hikâyesi olmayan Short'ta ek ses yok")


# --- 7. Gerçek FFmpeg: ses, görüntü ve altyazı
def ff(*args):
    subprocess.run(["ffmpeg", "-v", "error", "-y", *args], check=True)


COLORS = ["red", "lime", "blue", "yellow", "magenta", "cyan", "white", "orange"]
RGB = {"red": (255, 0, 0), "lime": (0, 255, 0), "blue": (0, 0, 255), "yellow": (255, 255, 0), "magenta": (255, 0, 255), "cyan": (0, 255, 255)}
work = TMP / "render"
work.mkdir()
film = [PlanSentence(id=f"A1-0{i}", act_id=1, text=f"Satz {i}.", evidence="belegt", fact_ids=["F1"]) for i in range(8)]
film[4].graphic = PlanGraphic(kind="number")
own = ShortPlan(
    sentence_ids=["A1-00", "A1-03", "A1-05"],
    lines=[ShortLine(text="Eine Frau wird verurteilt.", picture="A1-00"), ShortLine(text="„Tokyo Rose“ gab es nie.", picture="A1-03"), ShortLine(text="Sie wird begnadigt.", picture="A1-05")],
    hook_text="Wer war Tokyo Rose?",
    title="Die Frau, die es nie gab",
)
small = ProductionPlan.model_validate({**plan.model_dump(), "acts": [PlanAct(act_id=1, name="a", sentences=film).model_dump()], "short": own.model_dump()})
film = small.sentences()
r = V.VideoRenderer(small)
r.work_dir = work
r.timings = [V.SentenceTiming(x, 3.0 * i, 3.0 * i + 0.5, 3.0 * i + 3.0) for i, x in enumerate(film)]
r.duration = 24.0
clips = "".join(f"color=c={c}:s=640x360:r={V.FPS}:d=3[v{i}];" for i, c in enumerate(COLORS))
ff("-filter_complex", clips + "".join(f"[v{i}]" for i in range(8)) + "concat=n=8:v=1[v]", "-map", "[v]", "-pix_fmt", "yuv420p", str(work / "video_only.mp4"))
ff("-f", "lavfi", "-i", "sine=f=200:d=24:r=48000", str(work / "narration.wav"))
config.AUDIO_DIR = TMP / "voice"
config.AUDIO_DIR.mkdir()
TONES, LENGTHS = (400, 700, 1000), (1.5, 3.4, 1.5)
for sid, hz, sec in zip(own.audio_ids(), TONES, LENGTHS):
    ff("-f", "lavfi", "-i", f"sine=f={hz}:d={sec}", str(config.AUDIO_DIR / f"{sid}.mp3"))

segs = R.ShortRenderer(small, own, r).segments()
ok([x.text for x in segs] == [x.text for x in own.lines] and abs(segs[1].start - segs[0].start) > 1, "her cümle kendi görüntüsünde")
ok(segs[1].end <= 12.0 + 1e-6 and segs[1].end - segs[1].start > 3.4, f"uzun cümlenin görüntüsü grafikten önce biter: {segs[1].start:.2f}-{segs[1].end:.2f}")
follow = own.model_copy(update={"lines": [own.lines[1].model_copy(update={"picture": "A1-00"}), own.lines[0].model_copy(update={"picture": "A1-01"})]})
for sid, sec in zip(follow.audio_ids(), (3.4, 1.0)):
    ff("-f", "lavfi", "-i", f"sine=f=300:d={sec}", str(config.AUDIO_DIR / f"{sid}.mp3"))
two = R.ShortRenderer(small, follow, r).segments()
ok(abs(two[1].start - two[0].end) < 1e-6, "ardışık görüntü baştan başlamaz, sürer")

jobs = [V.ShotJob(f"{x.id}_1", TMP / f"{x.id}.jpg", False, 72, "zoom_in", 0.0, 0.0, TMP / f"{x.id}.mp4", x.graphic, k) for k, x in enumerate(film)]
pics = {f"{x.id}.jpg": {"kind": "stock" if k in (2, 7) else "archive"} for k, x in enumerate(film)}
(TMP / "yedek.jpg").write_bytes(b"x")
r._origins = lambda: pics
r._swap_pool = lambda o: [(7, 1, TMP / "yedek.jpg")]
ok(set(r._clean_twins(jobs)) == {2}, "Short'ta gerçekten görünen stok kesit arşiv görseliyle değişir, öbürleri kalır")
good_ids, R.ShortRenderer.segments = R.ShortRenderer.segments, broken
r._clean_twins(jobs)
R.ShortRenderer.segments = good_ids
ok(True, "aralıklar bulunamazsa belgesel durmaz")

path, used = R.render_short(small, r)
meta = json.loads((config.OUTPUT_DIR / "short.json").read_text(encoding="utf-8"))
ok(path.exists() and used.lines and meta["own_story"] and meta["text"] == [x.text for x in own.lines], f"Short kendi hikâyesiyle çıktı ({meta['duration_s']} sn)")
subs = (work / "short.ass").read_text(encoding="utf-8")
ok("„Tokyo Rose“" in subs and "Satz" not in subs, "altyazı Short'un kendi metni")
with wave.open(str(work / "short_narr.wav")) as w:
    voice = np.frombuffer(w.readframes(w.getnframes()), np.int16).astype(np.float32)
for x, hz, color in zip(segs, TONES, ("red", "yellow", "cyan")):
    mid = (x.speech_from + x.speech_to) / 2
    part = voice[int((mid - 0.2) * V.SR) : int((mid + 0.2) * V.SR)]
    peak = np.fft.rfftfreq(len(part), 1 / V.SR)[np.abs(np.fft.rfft(part)).argmax()]
    px = subprocess.run(["ffmpeg", "-v", "error", "-ss", f"{x.speech_to - 0.1:.2f}", "-i", str(path), "-frames:v", "1", "-vf", "crop=40:40:520:500,scale=1:1", "-f", "rawvideo", "-pix_fmt", "rgb24", "-"], capture_output=True, check=True).stdout
    near = min(RGB, key=lambda c, px=px: sum((a - b) ** 2 for a, b in zip(RGB[c], px)))
    ok(abs(peak - hz) < 15 and near == color, f"cümlenin kendi sesi ({peak:.0f} Hz) ve görüntüsü ({near}, beklenen {color})")

# --- 8. Kurulamazsa Short yine çıkar
(config.AUDIO_DIR / f"{own.audio_ids()[1]}.mp3").rename(TMP / "sakla.mp3")
path, used = R.render_short(small, r)
subs = (work / "short.ass").read_text(encoding="utf-8")
ok(path.exists() and not used.lines and "Satz 0" in subs and "Tokyo" not in subs.split("[Events]")[1], "bir cümlenin sesi yoksa belgeselin kendi cümleleri ve sesiyle")
(TMP / "sakla.mp3").rename(config.AUDIO_DIR / f"{own.audio_ids()[1]}.mp3")
config.SHORTS_MAX_SECONDS, limit = 8, config.SHORTS_MAX_SECONDS
ok(R.ShortRenderer(small, own, r).segments() == [], "sınırı aşan hikâye kullanılmaz")
config.SHORTS_MAX_SECONDS = limit
tried = []


def fake_render(self):
    tried.append(bool(self.short.lines))
    if self.short.lines and tried[0] is True and len(tried) == 1 and MODE == "hata":
        raise V.RenderError("bozuk ses")
    return TMP / "short.mp4" if not self.short.lines else None


R.ShortRenderer.render = fake_render
for MODE in ("hata", "boş"):
    tried.clear()
    path, used = R.render_short(small, r)
    ok(path and tried == [True, False] and not used.lines and used.sentence_ids, f"hikâye kurulamazsa ({MODE}) belgeselin cümleleriyle")
ok(re.search(r"short_line_0_[0-9a-f]{8}$", own.audio_ids()[0]), "ses dosyası adı")
done()
