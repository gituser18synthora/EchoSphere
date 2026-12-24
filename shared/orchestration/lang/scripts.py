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

import re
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

# Case-bearing stems and emphatic forms used in language requests.
NAME_VARIANTS += "కన్నడం ಇಂಗ್ಲಿಷು ತಮಿಳ ಮಲಯಾಳ தெலுங்க ஆங்கில மலையாள கன்னட".split()
NAME_ENDINGS += (
    "కు", "కి", "ులో", "ులోనే", "నుంచి", "లోనూ", "లోనేనా",
    "ದಲ್ಲೇ", "ದಲ್ಲಿಯೇ", "ಿನಲ್ಲಿ", "ಿನಲ್ಲೇ", "ದಿಂದ",
    "ത്തിലേക്ക്", "ത്തിൽത്തന്നെ", "ത്തിൽനിന്ന്", "ിലേക്ക്", "യിൽത്തന്നെ",
    "ிலே", "ிலேயே", "த்தில்", "த்திலேயே", "ிலிருந்து",
    "ને", "માંથી", "મા", "માંય", "માંજ", "માંયે",
)
STOP_WORDS = frozenset("""
stop cancel halt रोक रोकें रोको रोकिए रुकिए बंद रद्द मत
రద్దు రద్దుచేయండి ఆపు ఆపండి వద్దు వద్దండి
ರದ್ದು ನಿಲ್ಲಿಸಿ ಬೇಡ ಬೇಡಿ
വേണ്ട വേണ്ടാ വേണ്ടെന്ന് നിർത്തുക നിർത്തൂ റദ്ദാക്കുക
வேணாம் வேண்டாம் நிறுத்து நிறுத்துங்கள் ரத்து
રદ બંધ રોકો અટકાવો નહીં
""".split())
PROHIBITIVE_ENDINGS = ("ಬೇಡಿ", "ಬಾರದು", "వద్దు", "కండి", "രുത്", "രുതേ", "ாதீர்கள்", "ாதே")
ENGLISH_ANSWER_ALIASES = {("in law", "ഇല്ല")}

# Equivalent pronunciations on the English-labelled Hindi rescue path.
HINDI_ANSWER_SOUNDS = {
    **dict.fromkeys("ha haa han haan हां हाँ हा".split(), "haan"),
    **dict.fromkeys("nahi nahin nahee naheen नहीं नही".split(), "nahi"),
    **dict.fromkeys("ji jee जी".split(), "ji"),
}

# Whole utterances only. In particular Tamil lacks separate voiced stops.
# Never apply those substitutions to arbitrary words.
_HINDI_READINGS = {
    **dict.fromkeys(("हा जी", "हां जी", "हा जि"), "हाँ जी"),
    "नही": "नहीं",
    "ठीक् है": "ठीक है",
    "पांच् बजे": "पाँच बजे", "पांच् बजॆ": "पाँच बजे",
    "पाञ्च् बजे": "पाँच बजे", "पांच बजे": "पाँच बजे",
    "सोमवार्": "सोमवार",
}
_TAMIL_READINGS = {"तीक् है": "ठीक है", "पाञ्च् पजे": "पाँच बजे", "चोम्वार्": "सोमवार"}
_CALL_BLOCKS = {"hi": 0x900, "gu": 0xA80, "ta": 0xB80, "te": 0xC00,
                "kn": 0xC80, "ml": 0xD00}


def call_script(text: str, current: str, detected: str) -> str | None:
    """Project a single foreign script, declining unassigned target letters."""
    source = _CALL_BLOCKS.get(detected)
    target = _CALL_BLOCKS.get(current)
    if not source or not target or source == target or not any(ch.isalpha() for ch in text):
        return None
    out = []
    for ch in unicodedata.normalize("NFC", text):
        if ch.isspace() or ch.isdecimal():
            out.append(ch)
            continue
        if ord(ch) & ~127 != source or unicodedata.category(ch)[0] not in "LM":
            return None
        for letter in _TWINS[ch] if ch in CHILLU_LETTERS else ch:
            twin = chr(target + ord(letter) % 128)
            if unicodedata.category(twin)[0] not in "LM":
                return None
            out.append(twin)
    value = "".join(out)
    if current == "hi":
        if detected == "ta":
            value = _TAMIL_READINGS.get(value, value)
        return _HINDI_READINGS.get(value, value)
    return value


# A caller's lone "हाँ" (yes) as Sarvam writes it on a phone line, and the yes
# it was (voice_runtime/transcript_gate.py, "a lone haan written as vahan").
MISHEARD_HAAN = ("वहां", "वहाँ")
HAAN = "हाँ"
HONORIFIC_JI = "जी"


# ── words of an utterance ───────────────────────────────────────────────────
# ``\w`` does not match the vowel signs of Indic scripts, so a pattern of
# word characters reads one Hindi word as several: words are what stands
# between these breaks.
WORD_BREAKS = re.compile(r"[\s.,;:!?।॥…\"“”()\[\]-]+")


def spoken_words(text: str) -> list[str]:
    """The words of ``text``, casefolded, without punctuation. Spelling is
    left as written (no Unicode normalisation): callers compare with word
    lists in the form they were authored."""
    folded = (text or "").casefold().replace("’", "'")
    return [word for word in WORD_BREAKS.split(folded) if word]


# A plain yes in front of a contrast word ("haan par"); the packs' negation
# words are the plain no.
PLAIN_YES_WORDS = frozenset({
    "yes", "yeah", "haan", "han", "ha", "ji", "हाँ", "हां", "हा", "जी", "हो", "ho",
})
# "par" / "पर" is also "on" ("ghar par"): it turns a sentence only when the
# utterance ends on it right after a yes or a no.
AMBIGUOUS_CONTRAST_WORDS = frozenset({"par", "पर", "پر", "ਪਰ", "though", "pan", "पण", "પણ"})

# Words that may stand beside a language's name in a turn about languages
# without making the turn anything else ("hello, Kannada", "Tamil mein
# boliye", "I don't speak Kannada", "mujhe Hindi nahi aati").
LANGUAGE_REQUEST_COMPANIONS = frozenset({
    "hello", "helo", "hallo", "halo", "hi", "ji", "please", "plz", "in", "speak", "talk",
    "only", "language", "can", "you", "no", "not", "i", "want", "know", "dont", "don't",
    "do", "cannot", "can't", "cant", "understand", "never", "but", "and", "or", "yes",
    "mein", "me", "main", "bolo", "boliye", "bolie", "baat", "karo", "kariye", "kijiye",
    "nahi", "nahin", "nhi", "sirf", "bhasha", "aati", "aata", "aate", "mujhe", "hume", "samajh",
    "hai", "mat", "bolna", "bol", "sakta", "sakti", "pata", "ko", "se", "ya", "aur", "haan",
    "हेलो", "हैलो", "हलो", "जी", "में", "मे", "बोलो", "बोलिए", "बोलिये", "बात", "करो",
    "करिए", "कीजिए", "नहीं", "नही", "सिर्फ", "भाषा", "आती", "आता", "आते", "मुझे", "हमें", "समझ",
    "है", "प्लीज", "प्लीज़", "ओनली", "स्पीक", "मत", "बोलना", "बोल", "सकता", "सकती", "पता",
    "को", "से", "या", "और", "हाँ", "हां", "na", "naa", "ना",
})
# Clauses of a turn: a negation speaks about the language named in its own.
CLAUSE_BREAKS = re.compile(r"[,.;:!?।॥…]+")
# "Hindi mein bolo na": a tag asking for it, not a refusal.
LANGUAGE_NEGATION_TAGS = frozenset({"na", "naa", "ना", "न"})
# The plain answer word. "No Kannada" turns the language down; "No, Kannada
# mein bolo" and "no Kannada please" ask for it.
LANGUAGE_ANSWER_NO = frozenset({"no"})
# Words that ask for the language named before them.
LANGUAGE_REQUEST_ASKS = frozenset({
    "please", "plz", "bolo", "boliye", "bolie", "karo", "kariye", "kijiye",
    "बोलो", "बोलिए", "बोलिये", "करो", "करिए", "कीजिए", "प्लीज", "प्लीज़",
})
# Spellings of English negations a recognizer writes without the apostrophe.
LANGUAGE_NEGATIONS_BEFORE_EXTRA = frozenset({"dont", "cant", "doesnt", "wont"})
# How many words on either side of a language's name can speak about it.
LANGUAGE_NEGATION_REACH = 4
