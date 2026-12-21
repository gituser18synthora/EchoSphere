"""Per-script conventions shared by readers that work across scripts.

Brahmic scripts (Devanagari to Malayalam) share one layout: each letter sits
at the same offset of its Unicode block as its Devanagari twin, so a letter
of any of them maps to Devanagari ("ಭ" to "भ"). Scripts from Bengali to
Malayalam write words that take endings ("ನಾಳೆಗೆ" is "ನಾಳೆ" with "ಗೆ",
"டிசம்பரில்" is "டிசம்பர்" read on into "இல்"): a vocabulary word of theirs is
read from the start of a word, and its stem without a final virama, or with
a Malayalam chillu written as its letter, takes the ending.
"""
from __future__ import annotations

import unicodedata

DEVANAGARI_BLOCK = 0x0900
# Bengali, Gurmukhi, Gujarati, Odia, Tamil, Telugu, Kannada, Malayalam.
BRAHMIC_BLOCKS = (0x0980, 0x0A00, 0x0A80, 0x0B00, 0x0B80, 0x0C00, 0x0C80, 0x0D00)
# Regex character-class bodies.
INDIC_LETTERS = "ऀ-෿"
SUFFIXING_LETTERS = "ঀ-෿"
VIRAMAS = frozenset("्্੍્୍்్್്")
# A Malayalam chillu (a consonant with no vowel, written as one sign) and
# the letters it is written as before an ending (r: either of two).
CHILLU_LETTERS = {
    "ൺ": "ണ", "ൻ": "ന", "ർ": "രറ",
    "ൽ": "ല", "ൾ": "ള", "ൿ": "ക",
}
# Devanagari twins that need more than the block offset: a chillu is its
# consonant with a virama; the Dravidian n, r and l letters map to the nukta
# letters of Devanagari, read as their plain letters.
_TWINS = {
    "ൺ": "ण्", "ൻ": "न्", "ർ": "र्",
    "ൽ": "ल्", "ൾ": "ळ्", "ൿ": "क्",
    "ऩ": "न", "ऱ": "र", "ऴ": "ळ",
}


def suffixing(word: str) -> bool:
    """Whether ``word`` is written in a script whose words take endings."""
    return any("ঀ" <= ch <= "෿" for ch in word)


def word_stems(word: str) -> list[str]:
    """``word`` and the forms an ending attaches to (see the module text)."""
    forms = [word]
    if len(word) > 3 and word[-1] in VIRAMAS:
        forms.append(word[:-1])
    if len(word) > 3 and word[-1] in CHILLU_LETTERS:
        forms.extend(word[:-1] + letter for letter in CHILLU_LETTERS[word[-1]])
    return forms


def devanagari(text: str) -> str:
    """``text`` with every Brahmic letter written as its Devanagari twin."""
    out = []
    for ch in unicodedata.normalize("NFC", text):
        if ch in CHILLU_LETTERS:
            out.append(_TWINS[ch])
            continue
        point = ord(ch)
        block = point & ~0x7F
        if block in BRAHMIC_BLOCKS:
            candidate = chr(DEVANAGARI_BLOCK + point - block)
            if unicodedata.name(candidate, ""):
                ch = candidate
        out.append(_TWINS.get(ch, ch))
    result = "".join(out).replace("ळ", "ल")
    for pair, key in {"ड़": "r", "ढ़": "rh", "फ़": "f", "ज़": "z", "क़": "q"}.items():
        result = result.replace(pair, key)
    return result


# Surface forms specific to language requests, including changed final vowels.
NAME_VARIANTS = "ஆங்கிலம் तेलुगू ఆంగ్లం ಇಂಗ್ಲೀಷ್ ತೆಲುಗಿನಲ್ಲಿ മലയാളത്തിൽ மலையாளத்தில் கன்னடம்".split()
NAME_ENDINGS = ("లో", "లోనే", "ನಲ್ಲಿ", "ದಲ್ಲಿ", "ಯಲ್ಲಿ", "ಲ್ಲಿ", "இல்", "ில்",
                "യിൽ", "ിൽ", "ത്തിൽ", "માં", "થી", "માંજ", "ல", "லே")
