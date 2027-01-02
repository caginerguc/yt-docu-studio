"""Stilbuch: kanalın anlatım dili ve token harcamayan kod denetimi.

Anlatıcı bir arşivci gibi konuşur: sakin, kesin ve biraz kuru. Bu dosyanın üç işi var:
  1. STYLE_RULES ve örnek paragraflar yazar istemine girer (src/agents_editorial.py).
  2. check() senaryoyu kodla denetler (cümle uzunluğu, yasaklı kelimeler, "du" hitabı, kesinlik ifadeleri,
     uydurma "freigegebene Akten" çerçevesi, olgusu olmayan "belgeli" cümleler). Sonuç eleştirmene, doğrulayıcıya,
     plan kayıtlarına ve kalite kapısına gider. Hiç yapay zekâ çağrısı yapmaz.
  3. normalize() kısaltmaları açar (TTS "z. B."yi harf harf okumasın), tts_text() yalnızca sese giden metinde
     yabancı adların okunuşunu düzeltir (data/aussprache.json; altyazı ve plan değişmez).

Kesinlik dili kanalın imzasıdır: her cümle bir kanıt etiketi taşır (belegt / behauptet / spekulativ / widerlegt /
ueberleitung). Etiket ekranda damga olarak da görünür (src/overlays.py), bu yüzden yanlış etiket izleyiciye yanlış
bilgi verir: kod, olgusu olmayan "belegt" cümleye damga basmaz ve bunu denetimde raporlar.
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass, field

from src import config

# --------------------------------------------------------------------------- #
# Yazar istemine giren kurallar
# --------------------------------------------------------------------------- #
SENTENCE_TARGET = (8, 15)        # kelime: hedef aralık (TTS ile dinleyici ipi kaybetmesin)
SENTENCE_MAX = 18                # bunun üstü hata sayılır (eskiden 25)
LONG_SHARE_MAX = 0.2             # 15 kelimeyi aşan cümle payı en fazla %20

STYLE_RULES = f"""HOUSE STYLE (Stilbuch) — the narrator speaks like an archivist: calm, precise, slightly dry.
- Point of view: neutral. Use 'wir' only at the moments the file is opened or a document is examined
  ('Öffnen wir die Akte.', 'Sehen wir uns das Zeugnis genauer an.'). The film never STARTS with 'Öffnen wir die
  Akte': the first sentence delivers what the title promises (the most striking documented fact), the second the
  conflict behind it, the third poses the central question, then the file is opened ('Öffnen wir die Akte.' + the scene with place and date).
  A document means a document: never announce the next subject with it ('Sehen wir uns als Nächstes die Bauweise an.',
  'Wenden wir uns … zu.', 'Betrachten wir nun …'). Go straight to the fact.
  Never address the viewer with 'du', 'dich', 'dir', 'dein'. Never open with 'Stell dir vor' /
  'Stellen Sie sich vor' or similar worn-out openers.
- Certainty language is the channel's signature. Every claim says how sure it is:
  belegt sentences state the fact plainly (use 'Belegt ist …' at most once per act, for emphasis);
  behauptet sentences MUST name who claims it or carry a hedge ('Laut …', '… soll …', 'Behauptet wird …',
  'Nach eigener Aussage …'); spekulativ sentences MUST sound like a hypothesis ('Vermutlich …', 'Möglicherweise …')
  or be a question. Never open more than two sentences of the film with the same formula ('Belegt ist').
- Unknowns: NEVER write that something is unknown, open, unclear, 'nicht überliefert', 'nicht bekannt' or 'nicht
  belegt' only because the FACTS list does not mention it. The list is a selection, not the whole record: such a
  sentence is usually false, and it is the emptiest filler there is. In acts 1-4 say it only when a FACT itself says
  so (cite that fact). The record's real gaps belong in the last act.
- Tense: scenes in the historical present ('Aarau, Oktober 1896. Ein Siebzehnjähriger erhält sein Zeugnis.'),
  analysis, background and later consequences in the past tense. The contrast gives the scene life and the analysis
  distance.
- Written for text-to-speech: ONE piece of information per sentence, {SENTENCE_TARGET[0]}-{SENTENCE_TARGET[1]} words,
  never more than {SENTENCE_MAX}. Put the main verb early; no nested subordinate clauses that push the verb to the
  end, no long noun chains, no parentheses. No abbreviations (write 'zum Beispiel', 'Jahrhundert', 'Millionen').
- Detail instead of adjectives: never 'mysteriös', 'unglaublich', 'schockierend', 'dramatisch', 'brisant',
  'spektakulär', 'geheimnisvoll', 'unfassbar'. Use the date, the place, the object, the number instead.
  Dry irony is welcome when the facts carry it ('Für einen angeblich schlechten Schüler eine bemerkenswerte Note.').
- Archive honesty: our sources are the cited articles and books. Never claim that files, documents or protocols
  were released, declassified, found or that they 'show', 'prove' or 'reveal' something, unless a FACT says exactly
  that. 'Öffnen wir die Akte' is the channel's ritual phrase for our own case file, never a claim about real files.
- No fake cliffhangers: an act may end on ONE real question, and the next act must answer it in its first
  sentences. The final act first says soberly what we do not know ('Was wir nicht wissen: …') and then ends on one
  strong documented fact, told plainly: no rhetorical flourish, no moral, no summary, nothing after it."""

STYLE_EXAMPLES_DE = """TONE EXAMPLES (copy the voice and rhythm, NEVER the facts; they belong to other topics):
[Opening: the promise first, the question second, then the file is opened with the scene]
Albert Einsteins Maturitätszeugnis zeigt in Algebra und Geometrie die Bestnote. Warum gilt er trotzdem bis heute
als schlechter Schüler? Öffnen wir die Akte. Aarau, Oktober 1896. Ein Siebzehnjähriger erhält sein Zeugnis.
Auf der Schweizer Skala ist 6 die beste Note. Für einen angeblich schlechten Schüler eine bemerkenswerte Note.
[Legend against record, certainty language]
Behauptet wird bis heute, Albert Einstein sei in Mathematik durchgefallen. Belegt ist das Gegenteil. Unklar bleibt,
wann genau die Legende entstand.
[Act ending on a real question, the next act answers it]
… Das FBI kann die Zahlen auf dem Mikrofilm nicht entschlüsseln. Wer hat die Münze in Umlauf gebracht?
Die Antwort liefert 1957 ein Überläufer in Paris.
[Finale: the late fact that sends the viewer back to the beginning, in short plain sentences, nothing after it]
Bayern kündigt ein neues Fusionskraftwerk an. Der Standort: Gundremmingen. Es ist auf den Tag genau der 49. Jahrestag
des Störfalls."""

# --------------------------------------------------------------------------- #
# Kod denetimi: sözlükler (Almanca; diğer dillerde yalnızca dilden bağımsız denetimler çalışır)
# --------------------------------------------------------------------------- #
# Anlatımda kaçınılacak sıfatlar/klişeler (kök eşleşmesi, küçük harf). Uyarı sayılır, eleştirmene gider.
AVOID_WORDS_DE = (
    "mysteriös", "geheimnisvoll", "unglaublich", "unfassbar", "schockierend", "sensationell", "spektakulär",
    "dramatisch", "brisant", "atemberaubend", "legendär", "verhängnisvoll", "gigantisch", "krass", "wahnsinn",
    "dunkles geheimnis", "dunkle geheimnis", "niemand spricht", "was niemand weiß", "die ganze wahrheit",
    "in diesem video", "lasst uns", "lass uns",
)
# Başlık/kapak/Short başlığında yasak (kod reddeder)
TITLE_BANNED_DE = (
    "schock", "schockierend", "unglaublich", "dunkles geheimnis", "dunkle geheimnis", "niemand spricht",
    "die wahrheit über", "die schockierende wahrheit", "was sie dir", "was man dir", "wird dich", "du wirst",
    "geheimnis gelüftet", "endlich enthüllt", "mysteriös", "unfassbar", "krass", "wahnsinn",
)
# Reklam uygunluğu (14.12.2026): YouTube başlığı, kapağı ve açıklamayı da değerlendiriyor. Şiddeti, ölümü ya da
# vahşeti ayrıntısıyla öne çıkaran sözcükler ambalajda yok; anlatım şiddetten ölçülü, açıklayıcı biçimde söz edebilir.
# Kelime başından eşleşir: "Blutige" yakalanır, "Blutgeld" yakalanmaz.
_GRAPHIC_DE = re.compile(r"\b(leiche|blutbad|blutig|gemetzel|abgeschlacht|abschlacht|zerstückel|enthaupt|verstümmel|"
                         r"folter|ausgeweidet|massengrab|hinricht|kopfschuss|bestialisch|grausam)\w*", re.I)
_ADDRESS_DE = re.compile(r"\b(du|dich|dir|dein|deine|deinen|deinem|deiner|deines)\b|stell(?:t)? (?:dir|euch) vor|"
                         r"stellen sie sich vor|wusstest du|hast du", re.I)
# Kanalın yazılı sesi de hitapsız (05.12.2026): ne "du" ne "Sie". Büyük harfli Sie/Ihnen/Ihr ancak cümle başında
# değilse hitaptır ("Hätten Sie…"); cümle başındaki "Sie wusste…" üçüncü kişidir.
_FORMAL_DE = re.compile(r"(?<![.!?:]\s)(?<!^)\b(Sie|Ihnen|Ihr|Ihre|Ihren|Ihrem|Ihrer|Ihres)\b|^Ihrer Meinung|\b(euch|euer|eure)\b")
_ADDRESS_EN = re.compile(r"\b(you|your|yours|yourself)\b", re.I)
# Tartışma sorusu üretilemezse ya da izleyiciye hitap ederse sabit yorumda bu soru kullanılır
DEFAULT_QUESTION = {"de": "Welche Quelle fehlt in dieser Akte?", "en": "Which source is missing from this file?",
                    "tr": "Bu dosyada hangi kaynak eksik?"}


# Finalden sonraki aforizma (yalnızca ağır konularda): öğüt veren ya da çok kullanılmış söz olmasın
_PREACHY_DE = re.compile(r"\b(sollten?|nie wieder|lehren?|mahnung\w*|lernen|gelernt|wir|uns|unser\w*)\b", re.I)
_WORN_DE = re.compile(r"zeit heilt|sieger\w* (?:schreib|geschrieben)|von (?:den )?siegern|wahrheit stirbt|erste opfer|wer die "
                      r"(?:geschichte|vergangenheit)|geschichte wiederholt|ironie des schicksals|ende gut|mühlen|gras (?:darüber|drüber)", re.I)


def aphorism_problems(text: str, lang: str = "de") -> list[str]:
    """Aforizma neden kullanılamaz (boş: kullanılabilir). Yalnızca kaba sınırlar; iyi olup olmadığına eleştirmen bakar."""
    t = " ".join((text or "").split())
    n = len(t.split())
    checks = [("Uzunluk", not 3 <= n <= config.APHORISM_MAX_WORDS), ("soru", "?" in t), ("rakam", any(c.isdigit() for c in t)),
              ("alıntı", bool(re.search(r"[\"„“”«»:]", t))), ("hitap", addresses_viewer(t, lang)),
              ("bilinmiyor cümlesi", is_open_claim(t, lang))]
    if lang == "de":
        checks += [("öğüt", bool(_PREACHY_DE.search(t))), ("bilinen söz", bool(_WORN_DE.search(t))),
                   ("klişe", any(w in t.lower() for w in AVOID_WORDS_DE))]
    return [name for name, bad in checks if bad]


def addresses_viewer(text: str, lang: str = "de") -> bool:
    """Metin izleyiciye doğrudan hitap ediyor mu (du/Sie; en: you)."""
    t = " ".join((text or "").split())
    if lang == "en":
        return bool(_ADDRESS_EN.search(t))
    if lang == "de":
        return bool(_ADDRESS_DE.search(t) or _FORMAL_DE.search(t))
    return False


# Uydurma arşiv çerçevesi: kaynakta "freigegeben/deklassifiziert" geçmiyorsa "freigegebene Akten belegen" denemez
_ARCHIVE_DE = re.compile(
    r"\b(?:freigegeben\w*|deklassifiziert\w*|entsperrt\w*|geheim\w*)\s+(?:[\w-]+\s+){0,2}(?:\w+-)?"
    r"(?:akten?|dokument\w*|protokoll\w*|unterlagen|bericht\w*|papiere|militärprotokoll\w*|geheimdienstakten)\b"
    r"|\b(?:akten|dokumente|protokolle|unterlagen|militärprotokolle|geheimdienstakten|aktenfunde?)\s+"
    r"(?:belegen|belegten|zeigen|zeigten|enthüllen|enthüllten|offenbaren|offenbarten|beweisen|bewiesen|verraten|"
    r"verrieten|bestätigen|bestätigten|lenken|lenkten|geben)\b"
    r"|\baktenfund\w*|\b(?:auswertung|rekonstruktion)\w*\s+(?:der|seiner|ihrer)\s+(?:\w+\s+)?(?:akten|"
    r"verhandlungsprotokolle|reiseakten|protokolle)", re.I)
# Kaynak metinde belge açılmasından söz eden kalıp ("freigegeben" tek başına yetmez: "für den Verkehr freigegeben")
_ARCHIVE_SOURCE = re.compile(
    r"(?:akten|dokument\w*|unterlagen|protokoll\w*|files|documents|records)\W+(?:\w+\W+){0,3}"
    r"(?:freigegeben|deklassifiziert|declassified|released|veröffentlicht)"
    r"|(?:freigegeben\w*|deklassifiziert\w*|declassified|newly released)\W+(?:\w+\W+){0,2}"
    r"(?:akten|dokument\w*|unterlagen|protokoll\w*|files|documents|records)|akteneinsicht|stasi-unterlagen", re.I)
# Kesinlik ifadeleri (küçük harf alt dize; başında/sonunda boşluk olanlar kelime sınırı için)
_MARK_CLAIM_DE = (" laut ", "nach angaben", "zufolge", "behaupt", " soll ", " sollen ", " sollte ", "angeblich",
                  "berichte", "erklärt", "schrieb", "schreibt", " sagt", " sagte", "gab an", "gibt an", "heißt es",
                  "hieß es", " gilt ", " galt ", "eigener aussage", "eigenen aussagen", "aussage", "darstellung",
                  "version", "überliefert", "erinnert", "vermut", " meinte", " meint ", "nach ansicht", "zitiert",
                  "erzählt", "will ", "wollen ")
_MARK_OPEN_DE = ("unklar", "ungeklärt", " offen", "nicht belegt", "nicht bekannt", "unbekannt", "ungewiss",
                 "vermutlich", "möglicherweise", "vielleicht", "könnte", "könnten", "dürfte", "wahrscheinlich",
                 " wohl ", "lässt sich nicht", " ob ", "spricht dafür", "deutet", "hypothese", "spekul", "rätsel",
                 "weiß niemand", "wissen wir nicht", "was wir nicht wissen", "keine quelle", "kein beleg",
                 "nicht gesichert", "umstritten", "strittig", "nicht hervor", "nicht ablesen", "nicht überliefert",
                 "nicht geklärt", "nicht verzeichnet", "schweigen")
_MARK_LEGEND_DE = ("heißt es", " gilt ", " galt ", "lange ", "legende", "mythos", "behaupt", " soll ", "angeblich",
                   "erzählt", "verbreitet", "hält sich", "glaub", "populär", "weit verbreitet", "es hieß", "sagt man",
                   "man sagt", "bekannte version", "schulbuch", "überliefert")

# TTS: kısaltmaları aç (plan metninde; altyazı da açık yazılır). Sıra önemli: uzun olanlar önce.
_ABBREV_DE = (
    (r"\bz\.\s?B\.", "zum Beispiel"), (r"\bu\.\s?a\.", "unter anderem"), (r"\bd\.\s?h\.", "das heißt"),
    (r"\bv\.\s?Chr\.", "vor Christus"), (r"\bn\.\s?Chr\.", "nach Christus"), (r"\bbzw\.", "beziehungsweise"),
    (r"\busw\.", "und so weiter"), (r"\bca\.", "circa"), (r"\bJh\.", "Jahrhundert"), (r"\bJhd\.", "Jahrhundert"),
    (r"\bMio\.", "Millionen"), (r"\bMrd\.", "Milliarden"), (r"\bNr\.\s?(?=\d)", "Nummer "),
    (r"\bProf\.\s", "Professor "), (r"\bDr\.\s", "Doktor "), (r"\bSt\.\s(?=[A-ZÄÖÜ])", "Sankt "),
    (r"(?<=\d)\s?%", " Prozent"), (r"(?<=\d)\s?km\b", " Kilometer"), (r"(?<=\d)\s?kg\b", " Kilogramm"),
    (r"\s&\s", " und "),
)

STAMP_TEXT = {
    "de": {"belegt": "BELEGT", "behauptet": "BEHAUPTET", "spekulativ": "UNGEKLÄRT", "widerlegt": "WIDERLEGT"},
    "en": {"belegt": "DOCUMENTED", "behauptet": "CLAIMED", "spekulativ": "UNRESOLVED", "widerlegt": "DEBUNKED"},
    "tr": {"belegt": "BELGELİ", "behauptet": "İDDİA", "spekulativ": "BELİRSİZ", "widerlegt": "ÇÜRÜTÜLDÜ"},
}


def rules(lang: str) -> str:
    """Yazar istemine giren Stilbuch metni (örnekler yalnızca Almanca kanal için)."""
    return STYLE_RULES + ("\n" + STYLE_EXAMPLES_DE if lang == "de" else "")


# --------------------------------------------------------------------------- #
# Yardımcılar
# --------------------------------------------------------------------------- #
# Cümle sınırı: "10. Februar" (sıra sayısı) ve "James B. Donovan" (baş harf) bölünmez
_SENT_SPLIT = re.compile(r"(?<=[.!?…])(?<!\d\.)(?<![\s(][A-ZÄÖÜ]\.)\s+(?=[A-ZÄÖÜ\"„«(0-9])")


# --------------------------------------------------------------------------- #
# Açılış (08.12.2026, Studio kitle tutma: izleyicinin üçte ikisi ilk 20-40 sn'de çıkıyordu; açılış kalıp cümle ve
# sahneyle başlıyor, başlığın vaadi ve asıl soru ancak 15-20. saniyede geliyordu). Yeni sıra: 1. cümle vaat (en
# çarpıcı belgeli olgu), 2. cümle çatışma (02.01.2027), 3. cümle asıl soru, sonra kanalın imzası 'Öffnen wir die Akte.'
# ve yer/tarih sahnesi.
# --------------------------------------------------------------------------- #
RITUAL = {"de": "Öffnen wir die Akte."}
OPENING_RITUAL_MAX = 4           # imza cümlesi en geç bu sıradaki cümlede (0'dan sayılır) gelir
OPENING_QUESTION_BY = 3          # asıl soru ilk bu kadar cümlenin içinde


def is_ritual(text: str, lang: str = "de") -> bool:
    r = RITUAL.get(lang)
    return bool(r) and text.strip().lower().startswith(r.rstrip(".").lower())


def ritual_index(texts: list[str], lang: str = "de", limit: int = OPENING_RITUAL_MAX + 2) -> int:
    """İmza cümlesinin ilk perdedeki sırası (yoksa -1)."""
    return next((i for i, t in enumerate(texts[:limit]) if is_ritual(t, lang)), -1)


def opening_problems(sentences: list, lang: str = "de") -> list[str]:
    """İlk perdenin açılış sırası denetimi. sentences: text, evidence, fact_ids alanları olan nesneler.
    Dönüş: modele geri bildirim olarak gidecek sorunlar (boşsa açılış kurala uygun)."""
    if not sentences:
        return []
    texts = [s.text for s in sentences]
    first = sentences[0]
    errs = []
    if is_ritual(first.text, lang):
        errs.append(f"sentence 0 must NOT be '{RITUAL[lang]}': open with the single most striking documented fact "
                    "that the title promises, then the conflict and the central question, THEN open the file")
    elif first.evidence not in ("belegt", "behauptet", "widerlegt") or not first.fact_ids:
        errs.append("sentence 0 must state a documented fact (evidence belegt/behauptet with fact_ids): the most "
                    "striking fact the film delivers, not a bridge, a mood or a question")
    if not any(t.rstrip().endswith("?") for t in texts[:OPENING_QUESTION_BY]):
        errs.append(f"pose the film's central question within the first {OPENING_QUESTION_BY} sentences "
                    "(ideally sentence 2, right after the opening fact and the conflict)")
    if RITUAL.get(lang):
        k = ritual_index(texts, lang)
        if k < 0 or k > OPENING_RITUAL_MAX:
            errs.append(f"'{RITUAL[lang]}' (the channel's signature) must follow the opening fact and the question, "
                        f"at the latest as sentence {OPENING_RITUAL_MAX}, as its own short sentence, followed by the "
                        "scene with place and date")
    return errs


_SUBJECT_STOP = frozenset("""warum wieso weshalb welche welcher welches wurde wurden waren wäre würde worden werden
haben hatte hatten nicht keine keiner durch gegen unter zwischen wirklich wieder immer heute damals geschah
passierte wahrheit geheimnis hinter steckt wollte sollte konnte diese dieser dieses einer eines einem einen seine
seiner seinen ihren ihrer akte akten sagt sagen zeigt zeigen etwas anderes ganze alles niemand jemand mehr which what
where there their about would could should after before""".split())


def subject_words(text: str) -> set[str]:
    """Başlıktaki konu sözcüklerinin 5 harflik kökleri ve yıllar (birleşik Almanca sözcükleri yakalamak için kısa)."""
    out = set()
    for w in re.findall(r"[^\W_]+", (text or "").lower()):
        if w.isdigit():
            if len(w) >= 3:
                out.add(w)
        elif len(w) >= 5 and w not in _SUBJECT_STOP:
            out.add(w[:5])
    return out


def shares_subject(title: str, text: str) -> bool:
    """Başlığın konu sözcüklerinden biri metinde geçiyor mu (açılış başlığın vaadini taşıyor mu)."""
    words = subject_words(title)
    low = (text or "").lower()
    return not words or any(w in low for w in words)


def split_sentences(text: str) -> list[str]:
    """Bir plan cümlesindeki asıl cümleler ('1.113 Gefangene' gibi sayılarda bölmez)."""
    return [p for p in _SENT_SPLIT.split(" ".join(text.split())) if p.strip()]


def word_counts(text: str) -> list[int]:
    return [len(p.split()) for p in split_sentences(text)]


def _has(text: str, marks: tuple[str, ...]) -> bool:
    t = f" {' '.join(text.lower().split())} "
    t = re.sub(r"[,.;:!?„“”\"()–—-]", " ", t)
    t = f" {' '.join(t.split())} "
    return any(m in t for m in marks)


def avoid_hits(text: str, lang: str = "de") -> list[str]:
    if lang != "de":
        return []
    t = text.lower()
    return [w for w in AVOID_WORDS_DE if w in t]


def title_banned(text: str, lang: str = "de") -> str | None:
    if lang != "de":
        return None
    t = " ".join(text.lower().split())
    return next((w for w in TITLE_BANNED_DE if w in t), None)


# Başlık kalıpları (24.12.2026): 'Metropolis 1927: Wie …' gibi konu etiketi ilk sözcükleri harcar
_TITLE_LABEL = re.compile(r"^\s*([^:?!]{2,60}):\s+\S")
# Kayıp/gizli/unutulmuş diyen başlık: anlatım da aynı şeyi söylemeli (bir gruptan herhangi bir kök yeter)
_HIDDEN_DE = (
    ("verscholl", "verschwand", "verschwund", "verschwind", "verlor"),
    ("verborg", "versteck", "geheim", "verheimlich", "vertusch", "verschwieg", "verschweig"),
    ("vergess", "vergaß"),
)


def title_label(title: str) -> str:
    """Başlığın başındaki konu etiketi ('Iran-Contra' <- 'Iran-Contra: Warum …?'); yoksa boş."""
    m = _TITLE_LABEL.match(title or "")
    return m.group(1).strip() if m else ""


def hidden_unbacked(title: str, narration: str, lang: str = "de") -> str | None:
    """Başlıktaki kayıp/gizli/unutulmuş sözcüğü, anlatımda karşılığı yoksa (ilk bulunan)."""
    if lang != "de":
        return None
    low = (narration or "").lower()
    for word in re.findall(r"[^\W\d_]+", title or ""):
        group = next((g for g in _HIDDEN_DE if any(k in word.lower() for k in g)), None)
        if group and not any(k in low for k in group):
            return word
    return None


def packaging_graphic(text: str, lang: str = "de") -> str | None:
    """Başlık, kapak yazısı ve açıklamada reklam uygunluğunu bozan şiddet/vahşet sözcüğü (ilk bulunan)."""
    if lang != "de":
        return None
    m = _GRAPHIC_DE.search(text or "")
    return m.group(0) if m else None


# "Bilinmiyor" cümlesi: dolaylı soru ("Wie hoch …", ", ob …") + bilinmezlik sözü ya da bilinmezlikle açılan cümle
_ASKS_DE = re.compile(r"(?:^|[,:]\s*|\b(?:und|oder|bleibt|bleiben|ist|sind)\s+)(?:\w+\s+)?(?:wer|wem|wen|wessen|wie|was|"
                      r"warum|wann|wo|welche[mnrs]?|ob|wodurch|woher|wohin|weshalb|wieso|wozu|womit|worauf|wofür|woran|"
                      r"worin|inwieweit|inwiefern)\b", re.I)
_UNKNOWN_DE = re.compile(
    r"\b(?:unklar|ungeklärt|ungewiss|unbekannt|umstritten)\b|"
    r"\b(?:bleib\w*|blieb\w*|ist|sind|war|waren|steht|lässt)\b[^,]*\boffen\b|\boffen\s+(?:bleib|blieb|ist|sind|war)\w*|"
    r"\bnicht\s+(?:\w+\s+){0,4}?(?:überliefert|bekannt|belegt|dokumentiert|verzeichnet|geklärt|gesichert|hervor|fest|"
    r"vermerkt|festgehalten|erwähnt|genannt|(?:be|er|fest|auf|nach)?\w*(?:klären|stellen|sagen|legen|ziffern|stimmen|"
    r"rekonstruieren|weisen|antworten|ermitteln|lesen))\b|"
    r"\bohne\s+antwort\b|\bkeine?\w*\s+(?:\w+\s+)?(?:quellen?|belege?|angaben?|auskunft|hinweise?|antwort)\b|"
    r"\bweiß\s+(?:heute\s+)?niemand\b|\bwissen\s+wir\s+nicht\b|\bschweigen\b", re.I)
_UNKNOWN_FIRST_DE = re.compile(
    r"^(?:(?:ebenso|ebenfalls|weiterhin|auch|bis\s+heute|völlig|gänzlich)\s+)*(?:unklar|ungeklärt|ungewiss|unbekannt|offen|"
    r"nicht\s+(?:belegt|überliefert|bekannt|dokumentiert|geklärt|gesichert))\s+(?:\w+\s+)?(?:bleibt|bleiben|ist|sind|blieb|"
    r"war)\b", re.I)


def is_open_claim(text: str, lang: str = "de") -> bool:
    """Cümle yalnızca bir şeyin bilinmediğini mi söylüyor? (soru cümlesi sayılmaz; yalnızca Almanca)"""
    t = " ".join((text or "").split())
    if lang != "de" or not t or t.endswith("?"):
        return False
    return bool(_UNKNOWN_FIRST_DE.match(t) or (_UNKNOWN_DE.search(t) and _ASKS_DE.search(t)))


def gap_facts(facts) -> set[str]:
    """Bilinmezliği kaynağın kendisi söyleyen olgular ("… ist bis heute ungeklärt") ya da kaynaktaki tahminler."""
    return {f.id for f in facts if f.status == "spekulativ" or _UNKNOWN_DE.search(f.claim)}


def open_claims(acts, facts, lang: str = "de") -> list[str]:
    """Bölüm 1-4'te böyle bir olguya (gap_facts) dayanmadan "bilinmiyor" diyen cümlelerin kimlikleri."""
    gaps = gap_facts(facts)
    return [s.id for a in acts if a.act_id < 5 for s in a.sentences
            if is_open_claim(s.text, lang) and not gaps.intersection(s.fact_ids)]


def archive_allowed(corpus: str) -> bool:
    """Kaynaklar gerçekten belge açılmasından/serbest bırakılmasından söz ediyor mu?"""
    return bool(_ARCHIVE_SOURCE.search(corpus))


def needs_marker(evidence: str) -> tuple[str, ...] | None:
    return {"behauptet": _MARK_CLAIM_DE + _MARK_OPEN_DE, "spekulativ": _MARK_OPEN_DE + _MARK_CLAIM_DE,
            "widerlegt": _MARK_LEGEND_DE + _MARK_CLAIM_DE}.get(evidence)


def normalize(text: str, lang: str = "de") -> str:
    """Kısaltmaları açar (TTS harf harf okumasın). Anlam değişmez; yalnızca Almanca."""
    if lang != "de":
        return text
    out = text
    for pat, rep in _ABBREV_DE:
        out = re.sub(pat, rep, out)
    return " ".join(out.split())


_PRON_CACHE: dict[str, str] | None = None


def pronunciations() -> dict[str, str]:
    """data/aussprache.json: {"Yazılış": "Okunuş"}; '_' ile başlayan anahtarlar açıklamadır."""
    global _PRON_CACHE
    if _PRON_CACHE is None:
        path = config.DATA_DIR / "aussprache.json"
        try:
            raw = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
        except ValueError:
            raw = {}
        _PRON_CACHE = {k: v for k, v in raw.items() if isinstance(v, str) and k and not k.startswith("_")}
    return _PRON_CACHE


def tts_text(text: str, lang: str = "de") -> str:
    """Yalnızca sese giden metin: okunuş sözlüğü uygulanır (altyazı ve plan değişmez)."""
    out = text
    for written, spoken in sorted(pronunciations().items(), key=lambda kv: -len(kv[0])):
        out = re.sub(rf"(?<!\w){re.escape(written)}(?!\w)", spoken, out)
    return out


# --------------------------------------------------------------------------- #
# Denetim
# --------------------------------------------------------------------------- #
@dataclass
class StyleReport:
    sentences: int = 0
    long_ids: list[str] = field(default_factory=list)      # 15 kelimeyi aşan (uyarı)
    too_long: list[str] = field(default_factory=list)      # SENTENCE_MAX'ı aşan
    avoid: dict[str, list[str]] = field(default_factory=dict)
    address: list[str] = field(default_factory=list)       # du / Stell dir vor
    no_marker: list[str] = field(default_factory=list)     # behauptet/spekulativ/widerlegt ama kesinlik ifadesi yok
    no_facts: list[str] = field(default_factory=list)      # belegt/behauptet/widerlegt ama olgu kimliği yok
    archive: list[str] = field(default_factory=list)       # uydurma "freigegebene Akten" çerçevesi

    @property
    def long_share(self) -> float:
        return len(self.long_ids) / self.sentences if self.sentences else 0.0

    def errors(self) -> list[str]:
        """Kalite kapısını kapatan ihlaller (yayından önce düzeltilmesi gerekenler)."""
        out = []
        if self.address:
            out.append(f"izleyiciye 'du' hitabı / 'Stell dir vor': {', '.join(self.address[:5])}")
        if self.archive:
            out.append(f"kaynakta olmayan 'freigegebene Akten' çerçevesi: {', '.join(self.archive[:5])}")
        if len(self.no_facts) > 3:
            out.append(f"olgu kimliği olmayan {len(self.no_facts)} 'belgeli' cümle: {', '.join(self.no_facts[:5])}")
        return out

    def as_dict(self) -> dict:
        return {"sentences": self.sentences, "long_share": round(self.long_share, 2), "too_long": len(self.too_long),
                "avoid_words": sum(len(v) for v in self.avoid.values()), "address": len(self.address),
                "no_marker": len(self.no_marker), "no_facts": len(self.no_facts), "archive_framing": len(self.archive)}

    def summary(self) -> str:
        d = self.as_dict()
        return (f"{d['sentences']} sentences; longer than {SENTENCE_TARGET[1]} words: {round(self.long_share * 100)}% "
                f"(target at most {round(LONG_SHARE_MAX * 100)}%); longer than {SENTENCE_MAX}: {d['too_long']}; "
                f"avoided adjectives/cliches: {d['avoid_words']}; viewer addressed with du: {d['address']}; "
                f"claims without spoken certainty marker: {d['no_marker']}; labelled as documented but citing no "
                f"fact: {d['no_facts']}; invented archive framing: {d['archive_framing']}")

    def findings(self) -> dict[str, list[str]]:
        """Cümle kimliği -> İngilizce sorun açıklamaları (eleştirmen ve doğrulayıcı istemi için)."""
        out: dict[str, list[str]] = {}

        def add(sid: str, msg: str) -> None:
            out.setdefault(sid, []).append(msg)

        for sid in self.too_long:
            add(sid, f"longer than {SENTENCE_MAX} words: split into two sentences, one fact each")
        for sid, words in self.avoid.items():
            add(sid, f"replace the adjective(s) {', '.join(words)} by a concrete detail or cut them")
        for sid in self.address:
            add(sid, "addresses the viewer with du / 'Stell dir vor': rewrite neutrally")
        for sid in self.no_marker:
            add(sid, "uncertain claim stated as fact: add who claims it ('Laut …', '… soll …') or hedge "
                     "it ('vermutlich', 'möglicherweise'); do not turn it into 'ist nicht bekannt'")
        for sid in self.no_facts:
            add(sid, "labelled as documented but cites no fact: back it with a FACT or rewrite as a hedged bridge")
        for sid in self.archive:
            add(sid, "invented archive framing (released/declassified files 'show'): no FACT says so; state "
                     "what is known and name the actual source")
        return out


def check(acts, lang: str = "de", corpus: str = "") -> StyleReport:
    """Senaryoyu kodla denetler. acts: PlanAct listesi (id, text, evidence, fact_ids taşıyan cümleler)."""
    rep = StyleReport()
    allow_archive = archive_allowed(corpus) if corpus else False
    for a in acts:
        for s in a.sentences:
            counts = word_counts(s.text) or [0]
            rep.sentences += len(counts)
            if max(counts) > SENTENCE_TARGET[1]:
                rep.long_ids.append(s.id)
            if max(counts) > SENTENCE_MAX:
                rep.too_long.append(s.id)
            hits = avoid_hits(s.text, lang)
            if hits:
                rep.avoid[s.id] = hits
            if s.evidence in ("belegt", "behauptet", "widerlegt") and not s.fact_ids:
                rep.no_facts.append(s.id)
            if lang != "de":
                continue
            if _ADDRESS_DE.search(s.text):
                rep.address.append(s.id)
            if not allow_archive and _ARCHIVE_DE.search(s.text):
                rep.archive.append(s.id)
            marks = needs_marker(s.evidence)
            if marks and not s.text.rstrip().endswith("?") and not _has(s.text, marks):
                rep.no_marker.append(s.id)
    return rep


def stamp_label(evidence: str, lang: str = "de") -> str:
    return STAMP_TEXT.get(lang, STAMP_TEXT["de"]).get(evidence, "")
