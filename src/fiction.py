"""Kurmaca görüntüyü gerçek belgeden ayırır: sinema filmi fotoğrafı, film afişi, çizgi film (27.12.2026).

Neden: Iva Toguri belgeselinde 8 kesitte 1946 yapımı "Tokyo Rose" filminin oyuncuları, 1 kesitte ABD donanmasının eğitim
çizgi filmi "BEWEISSTÜCK" kartıyla, gerçek belge gibi göründü. Görsel denetimi resmin konuya uyup uymadığına bakar; film
fotoğrafının adı konunun adını taşıdığı için geçiyordu.

Karar kaydın kendi bilgisinden verilir (dosya adı, açıklama, Commons kategorileri, Internet Archive konu başlıkları); yapay
zekâ hakkı harcamaz. Kendisi bir filmi ya da oyuncuyu anlatan belgeselde (Metropolis) süzgeç kapalıdır: orada film
fotoğrafı konunun belgesidir. Gazete karikatürü gerçek belge sayılır, yalnızca hareketli görüntüde çizgi film elenir.
"""
from __future__ import annotations

import re
from typing import Any

# Haber ve belgesel filmi gerçek görüntüdür: kaydında bu sözcükler geçen elenmez
_REAL = re.compile(r"\bnewsreels?\b|\bdocumentar(?:y|ies)\b|\bwochenschau\w*|\bdokumentarfilm\w*|\banimated weekly\b", re.I)
_STILL = re.compile(
    r"\b(?:feature films?|photoplay|lobby cards?|(?:film|movie|motion picture) (?:stills?|posters?|scenes?)|"
    r"(?:scene|still) from the (?:film|movie|motion picture)|(?:for|from) the (?:18|19|20)\d\d (?:\w+ ){0,2}(?:film|movie)|"
    r"spielfilm\w*|filmplakate?|filmszenen?|szenenfotos?|standfotos?)\b"
    # 'Tokyo Rose (1946) Press Photo of Richard Loo': eserin adı, yılı ve tanıtım fotoğrafı. 'Press photo of … (1974)' değil
    r"|\((?:18|19|20)\d\d\)\s*[-–,:]?\s*(?:press|publicity|promo(?:tional)?|lobby|still|film|movie|poster)\b", re.I)
_CATEGORY = re.compile(r"\b(?:18|19|20)\d\d (?:[\w-]+ ){0,3}films\b|\((?:(?:18|19|20)\d\d )?(?:silent )?(?:film|movie)\)", re.I)
_LOCATION = re.compile(r"\b(?:filming|film|movie|shooting) locations?\b|\bdrehort", re.I)      # gerçek yerin fotoğrafı
# Filmin tamamı kurmaca ise: 'Animated diagrams trace …' ya da 'A computer animation shows …' geçen gerçek film elenmez
_STAGED = re.compile(r"\bcartoons?\b|\banimated (?:\w+ ){0,2}(?:films?|shorts?|features?|series)\b|\bzeichentrick\w*|"
                     r"\b(?:movie|film) trailers?\b|\bstarring\b|\bdramati[sz](?:ed|ation)\b", re.I)
_STAGED_SUBJECT = re.compile(r"\bcartoons?\b|\banimation\b|\bmotion pictures: trailers\b", re.I)

_FILM_TITLE = re.compile(r"\((?:[^()]*\s)?(?:film|stummfilm|spielfilm|movie)(?:\s[^()]*)?\)", re.I)
_FILM_WORDS = re.compile(r"\b(?:spielfilm|stummfilm|kinofilm|filmstudio|filmpremiere|regisseur|drehbuch|dreharbeiten|"
                         r"schauspieler|filmschauspieler|kino|feature film|movie|film director|screenplay|actor|actress)"
                         r"(?:s|e|n|en|in|innen)?\b", re.I)
FILM_STORY_SENTENCES = 3


def is_fiction(text: str, categories: str = "", moving: bool = False) -> bool:
    """text: kaydın adı ve açıklaması; categories: '|' ile ayrılmış Commons kategorileri ya da Internet Archive konu
    başlıkları; moving: hareketli görüntü."""
    if _REAL.search(f"{text} {categories}"):
        return False
    return bool(_STILL.search(f"{text} {categories}")
                or any(_CATEGORY.search(c) and not _LOCATION.search(c) for c in categories.split("|"))
                or moving and (_STAGED.search(text) or _STAGED_SUBJECT.search(categories)))


def film_story(plan: Any) -> bool:
    """Belgeselin konusu bir film ya da oyuncu mu? Ana kaynağın adı ('Metropolis (Film)') ya da anlatımın kendisi söyler."""
    first = next(iter(getattr(plan, "sources", None) or []), None)
    if first is not None and _FILM_TITLE.search(first.title or ""):
        return True
    return sum(bool(_FILM_WORDS.search(getattr(s, "text", "") or "")) for s in plan.sentences()) >= FILM_STORY_SENTENCES
