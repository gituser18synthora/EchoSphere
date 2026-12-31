"""Day and clock words of a caller that the visit reader lacked.

Two kinds of words live here:

* English words as a recognizer writes them in the script of the call. A
  Hindi call that says "next Monday" or "seven AM" arrives as "नेक्स्ट मंडे"
  or "सेवन एएम", a Telugu one as "నెక్స్ట్ మండే", a Tamil one as "நெக்ஸ்ட்
  மண்டே". The reader already reads the Latin spelling, so :func:`latin_view`
  rewrites these words to it and remembers where each one came from; every
  other word stays as it is. Gujarati, Telugu, Kannada, Malayalam and Tamil
  are read through the Devanagari twin of each letter, so one word list
  serves them all (see "the other scripts" below).
* Other Hindi names and spellings (इतवार, वीरवार, तरसों, पहली तारीख) and the
  small words around a day ("दो दिन बाद", "सोमवार के बाद").
"""
import re

from .scripts import VIRAMAS, devanagari

# ── English written in Devanagari ────────────────────────────────────────────

_ENGLISH = {
    "monday": "मंडे मनडे",
    "tuesday": "ट्यूसडे ट्यूजडे टूसडे टूजडे ट्यूस्डे ट्यूज्डे च्यूसडे",
    "wednesday": "वेडनेसडे वेन्सडे वेनसडे वेडनसडे वेडनेस्डे वेन्जडे वेनजडे",
    "thursday": "थर्सडे थर्स्डे थर्जडे थस्डे",
    "friday": "फ्राइडे फ्रायडे",
    "saturday": "सैटरडे सैटर्डे सटरडे सैटडे",
    "sunday": "संडे सनडे",
    "today": "टुडे",
    "tomorrow": "टुमॉरो टुमारो टुमोरो टमारो टुमौरो टुमॉरौ",
    "day": "डे",
    "days": "डेज डेस",
    "after": "आफ्टर ऑफ्टर अफ्टर",
    "before": "बिफोर बिफॉर",
    "next": "नेक्स्ट नेक्सट",
    "last": "लास्ट",
    "this": "दिस",
    "coming": "कमिंग",
    "week": "वीक",
    "weeks": "वीक्स",
    "weekend": "वीकेंड वीकएंड",
    "month": "मंथ",
    "later": "लेटर",
    "january": "जैनुअरी जैनवरी जनुअरी जेन्युअरी",
    "february": "फेब्रुअरी फेबुअरी फेब्रुवरी फेब्रअरी",
    "april": "एप्रिल",
    "august": "ऑगस्ट आगस्ट अगस्ट",
    "september": "सेप्टेंबर सेप्टंबर",
    "october": "ऑक्टोबर अक्टोबर आक्टोबर ऑक्टूबर",
    "november": "नवेंबर नोवेंबर नॉवेंबर",
    "december": "डिसेंबर डिसंबर दिसेंबर",
    "one": "वन",
    "two": "टू",
    "three": "थ्री",
    "four": "फोर",
    "five": "फाइव फाइब",
    "six": "सिक्स",
    "seven": "सेवन सेवेन",
    "eight": "एट",
    "nine": "नाइन",
    "ten": "टेन",
    "eleven": "इलेवन एलेवन इलेवेन",
    "twelve": "ट्वेल्व ट्वेल ट्वेल्भ",
    "thirteen": "थर्टीन",
    "fourteen": "फोर्टीन",
    "fifteen": "फिफ्टीन",
    "sixteen": "सिक्सटीन सिक्स्टीन",
    "seventeen": "सेवनटीन सेवेंटीन",
    "eighteen": "एटीन",
    "nineteen": "नाइनटीन नाइंटीन",
    "twenty": "ट्वेंटी टवेंटी ट्वंटी",
    "thirty": "थर्टी",
    "forty": "फोर्टी फॉर्टी",
    "fifty": "फिफ्टी",
    "first": "फर्स्ट फस्ट",
    "second": "सेकंड सेकेंड",
    "third": "थर्ड",
    "fourth": "फोर्थ",
    "fifth": "फिफ्थ फिफ्त",
    "sixth": "सिक्स्थ सिक्सथ",
    "seventh": "सेवंथ सेवेंथ",
    "eighth": "एट्थ एथ",
    "ninth": "नाइंथ",
    "tenth": "टेंथ",
    "eleventh": "इलेवंथ",
    "twelfth": "ट्वेल्फ्थ ट्वेल्थ",
    "thirteenth": "थर्टींथ",
    "fourteenth": "फोर्टींथ",
    "fifteenth": "फिफ्टींथ",
    "sixteenth": "सिक्सटींथ",
    "seventeenth": "सेवनटींथ",
    "eighteenth": "एटींथ",
    "nineteenth": "नाइनटींथ",
    "twentieth": "ट्वेंटिएथ ट्वेंटीथ",
    "thirtieth": "थर्टिएथ थर्टीथ",
    "morning": "मॉर्निंग मोर्निंग मार्निंग",
    "afternoon": "आफ्टरनून ऑफ्टरनून अफ्टरनून",
    "evening": "इवनिंग इवेनिंग",
    "night": "नाइट",
    "am": "एएम",
    "pm": "पीएम",
    "o'clock": "क्लॉक क्लोक क्लाक ओक्लॉक ओक्लोक",
    "half": "हाफ",
    "past": "पास्ट",
    "quarter": "क्वार्टर",
}

_NUKTA = "\u093c"
_JOINERS = "\u200c\u200d"
# One spelling for the vowel lengths and nasal signs a recognizer varies.
_VOWELS = str.maketrans("ूीईऊैऐौऔँ", "ुिइउेएोओं")
_CONSONANT = "क-ह"
_NASAL = re.compile(rf"[नणमङञ]्(?=[{_CONSONANT}])")
_DEV = "\u0900-\u0963\u0966-\u097f"
_TOKEN = re.compile(
    rf"\d+|[{_DEV}{_JOINERS}]+|" + "|".join(
        rf"[{chr(block)}-{chr(block + 0x65)}{chr(block + 0x70)}-{chr(block + 0x7F)}{_JOINERS}]+"
        for block in (0x0A80, 0x0B80, 0x0C00, 0x0C80, 0x0D00)))


def _key(word: str) -> str:
    word = "".join(ch for ch in word if ch != _NUKTA and ch not in _JOINERS)
    return _NASAL.sub("ं", word).translate(_VOWELS)


_WORDS = {_key(spelling): latin for latin, spellings in _ENGLISH.items() for spelling in spellings.split()}
_COUNTS = frozenset(
    "one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen "
    "seventeen eighteen nineteen twenty thirty forty fifty".split())
# The letters of "ए एम" / "पी एम" / "ओ क्लॉक" said apart: read only together.
_LETTERS = {"A": "ए", "P": "पी पि", "M": "एम", "O": "ओ"}
_WORDS_AND_LETTERS = {**{_key(s): name for name, spellings in _LETTERS.items() for s in spellings.split()}, **_WORDS}
# "एक सेकंड", "दो सेकंड": a moment of time, never the second of the month.
_BEFORE_A_SECOND = frozenset(_key(w) for w in "एक दो तीन कुछ बस".split())

# ── the other scripts ────────────────────────────────────────────────────────
#
# Gujarati, Telugu, Kannada, Malayalam and Tamil hold each letter at the place
# of its Devanagari twin, so a word of theirs is read through that twin and
# looked up in the list above. What differs is how a script spells: Gujarati
# leaves a final consonant bare as Hindi does; the four southern scripts mark
# it ("మండే" but "వీక్"), write a final "m" as the nasal sign ("ఏఎం"), double
# a consonant ("വീക്ക്") and have no "ऑ"; Tamil has one letter for "t" and
# "d", for "p" and "b", for "k" and "g". A southern word must end the way
# the English one does: "వన్" is "one", "వన" is not. Spellings that are not
# the Hindi one letter for letter are listed here in their own script.

_ELSEWHERE = {
    "monday": "மன்டே മണ്ടേ",
    "tuesday": "ట్యూస్డే టూస్డే ಟ್ಯೂಸ್ಡೇ ട്യൂസ്ഡേ டியூஸ்டே ட்யூஸ்டே ટ્યુઝડે ટ્યૂઝડે",
    "wednesday": "వెడ్నెస్డే వెన్స్డే ವೆಡ್ನೆಸ್ಡೇ ವೆನ್ಸ್ಡೇ വെനസ്ഡേ വെഡ്നെസ്ഡേ വെൻസ്ഡേ வெட்னஸ்டே வென்ஸ்டே வெட்னெஸ்டே વેનસડે",
    "thursday": "తర్స్డే ತರ್ಸ್ಡೇ തേഴ്സ്ഡേ തർസ്ഡേ தர்ஸ்டே",
    "friday": "ஃப்ரைடே ப்ரைடே பிரைடே",
    "saturday": "శాటర్డే సాటర్డే శాటర్‌డే ಸ್ಯಾಟರ್ಡೇ ಸಾಟರ್ಡೇ സാറ്റർഡേ சாட்டர்டே સેટરડે",
    "sunday": "சண்டே சன்டே സണ്ടേ",
    "next": "నెక్స్టు ನೆಕ್ಸ್ಟು",
    "last": "ലാസ്റ്റ്",
    "week": "వీకు ವೀಕು வீக்கு",
    "weeks": "వీక్స్",
    "month": "మంత్ ಮಂತ್ മന്ത് மந்த் மன்த்",
    "morning": "മോണിംഗ് മോണിങ് മോർണിങ് மார்னிங் மார்னிங்கு",
    "afternoon": "ఆఫ్టర్నూన్ ಆಫ್ಟರ್ನೂನ್ ആഫ്റ്റർനൂൺ ஆஃப்டர்நூன் ஆப்டர்நூன்",
    "evening": "ఈవినింగ్ ఈవెనింగ్ ಈವ್ನಿಂಗ್ ഈവനിംഗ് ഈവനിങ് ഇവനിംഗ് ஈவினிங் ஈவ்னிங் ஈவனிங்",
    "night": "நைட்டு",
    "am": "ఏఎం ಎಎಂ ಏಎಂ എഎം ஏஎம் எஎம்",
    "pm": "పీఎం పిఎం ಪಿಎಂ പിഎം பிஎம் பீஎம்",
    "o'clock": "கிளாக் ஓகிளாக் ഓക്ലോക്ക് ക്ലോക്ക്",
    "one": "ஒன் ಒನ್ വൺ",
    "three": "త్రీ ತ್ರೀ ത്രീ த்ரீ திரீ",
    "five": "ஃபைவ் பைவ்",
    "four": "ஃபோர்",
    "eight": "ఎయిట్ ಎಯ್ಟ್ ಏಟ್ എയ്റ്റ് എയ്ട്ട് எய்ட் எயிட் એઇટ એઈટ",
    "eleven": "ఎలెవెన్ లెవెన్ ಎಲೆವೆನ್ ಲೆವೆನ್ ഇലവൻ ലെവൻ லெவன் லெவென்",
    "twelve": "ட்வெல்வ் டுவெல்வ் ട്വൽവ്",
    "days": "ഡേയ്സ്",
    "thirty": "థర్టీ ತರ್ಟಿ തേർട്ടി தர்ட்டி",
    "first": "ఫస్ట్ ಫಸ್ಟ್ ഫസ്റ്റ് ஃபர்ஸ்ட் பர்ஸ்ட் ஃபஸ்ட்",
    "third": "తర్డ్ ತರ್ಡ್ തേർഡ് தர்ட்",
    "half": "ஹாஃப் ஆஃப்",
}
# "ఒక సెకండ్", "ஒரு செகண்ட்": a moment of time; the rule that tells it from
# the second of the month knows the Hindi count words only. "లెటర్" is a
# letter far more often than "later".
_ONLY_DEVANAGARI = frozenset({"second", "later"})
# Words of these languages that sound like one of the English words.
_NOT_ENGLISH = frozenset("വൻ ഏത് ഓൺ வன் ஏன்".split())
_BLOCKS = {0x0A80: "gu", 0x0B80: "ta", 0x0C00: "south", 0x0C80: "south", 0x0D00: "south"}
_VIRAMA = "\u094d"
# The short e and o of the southern scripts.
_SOUTH_LETTERS = str.maketrans({"\u090e": "ए", "\u0912": "ओ", "\u0946": "े", "\u094a": "ो"})
_TAMIL_LETTERS = str.maketrans("गखघडढठदधथबभछझचशष", "कककटटटतततपपससससस")
_GUJARATI_LETTERS = str.maketrans({"झ": "ज"})
# Vowel length only: "నైట్" (night) and "నెట్" (net) stay apart.
_WIDE_VOWELS = str.maketrans("ूीईऊँ", "ुिइउं")
_DOUBLED = re.compile(rf"([{_CONSONANT}]){_VIRAMA}\1")
_WIDE_NASAL = re.compile(rf"[नणमङञ]{_VIRAMA}(?=[{_CONSONANT}])")
_AI = re.compile(rf"ा[इईय](?=$|[{_CONSONANT}])")
_OPEN_O = {"ॉ": ("ा", "ो"), "ऑ": ("आ", "ओ")}
# Malayalam writes the English "t" as "റ്റ" ("നെക്സ്റ്റ്") and "nt" as "ന്റ".
_PLAIN = (("റ്റ", "ട"), ("ൻ്റ", "ന്ട"), ("ൻറ", "ന്ട"), ("ന്റ", "ന്ട"), ("ஃப", "ఫ"))
# Endings a southern or Gujarati word takes ("మండేకి", "மண்டேக்கு"): the
# word is read without it. An ending that sets a limit is not among them.
_ENDINGS = {
    0x0A80: "એ ે ના ની માં ને",
    0x0B80: "க்கு க்கே யில் ில் ல லே அன்று யன்று அன்னைக்கு",
    0x0C00: "కి కు లో న నాడు నే కే",
    0x0C80: "ಗೆ ಕ್ಕೆ ದಲ್ಲಿ ಯಲ್ಲಿ ನಲ್ಲಿ ದಂದು ಯಂದು ಗೇ",
    0x0D00: "ക്ക് യ്ക്ക് യിൽ ിൽ ന് നു",
}
_ENDINGS = {block: sorted(words.split(), key=len, reverse=True) for block, words in _ENDINGS.items()}
ENDINGS = tuple(ending for endings in _ENDINGS.values() for ending in endings)


def _wide_key(word: str, kind: str, bare_final: bool = False) -> str:
    """One spelling for a word of another script, read as Devanagari.
    ``bare_final``: a Hindi spelling, whose last consonant is said bare."""
    for old, new in _PLAIN:
        word = word.replace(old, new)
    word = "".join(ch for ch in devanagari(word) if ch != _NUKTA and ch not in _JOINERS)
    if kind == "gu":
        return _NASAL.sub("ं", _AI.sub("ै", word.translate(_GUJARATI_LETTERS))).translate(_WIDE_VOWELS)
    word = word.translate(_SOUTH_LETTERS)
    word = _DOUBLED.sub(rf"\1{_VIRAMA}", _DOUBLED.sub(rf"\1{_VIRAMA}", word))
    word = re.sub(rf"ङ{_VIRAMA}?$", f"ंग{_VIRAMA}", word)     # "மார்னிங்", "മോണിങ്"
    if kind == "ta":
        word = word.translate(_TAMIL_LETTERS)
    word = _WIDE_NASAL.sub("ं", word)
    word = _AI.sub("ै", word).translate(_WIDE_VOWELS)
    if word.endswith("ं"):
        word = word[:-1] + "म" + _VIRAMA                # "ఏఎం" ends in "m"
    closed = word.endswith(_VIRAMA) or (bare_final and bool(re.search(rf"[{_CONSONANT}]$", word)))
    return word.replace(_VIRAMA, "") + (_VIRAMA if closed else "")


def _spellings(spelling: str):
    yield spelling
    for sign, others in _OPEN_O.items():
        if sign in spelling:
            for other in others:
                yield spelling.replace(sign, other)


def _wide_words(block: int) -> dict:
    """The Hindi spellings and the block's own, by their wide key."""
    kind = _BLOCKS[block]
    words = {}
    for name, spellings in {**_LETTERS, **_ENGLISH}.items():
        for spelling in spellings.split():
            for form in _spellings(spelling):
                words.setdefault(_wide_key(form, kind, bare_final=True), name)
    for name, spellings in _ELSEWHERE.items():
        for spelling in spellings.split():
            if ord(spelling[0]) & ~0x7F == block:
                words[_wide_key(spelling, kind)] = name
    return {key: name for key, name in words.items() if name not in _ONLY_DEVANAGARI}


_WIDE = {block: _wide_words(block) for block in _BLOCKS}
_VOWEL_SIGN = re.compile("[\u093e-\u094c]")


def _word(token: str):
    """``(Latin word or letter name, ending)`` for one token, or ``(None, "")``."""
    if token.isdigit():
        return None, ""
    block = ord(token[0]) & ~0x7F
    if block == 0x0900:
        return _WORDS_AND_LETTERS.get(_key(token)), ""
    kind = _BLOCKS.get(block)
    if not kind or token in _NOT_ENGLISH:
        return None, ""
    table = _WIDE[block]
    found = table.get(_wide_key(token, kind))
    if found:
        return found, ""
    for ending in _ENDINGS[block]:
        stem = token[:-len(ending)].rstrip("\u200c\u200d")
        if not token.endswith(ending) or len(stem) < 2:
            continue
        if kind != "gu" and _VOWEL_SIGN.match(devanagari(ending[0])) and stem[-1] not in VIRAMAS:
            stem += chr(block + 0x4D)                    # "മോർണിംഗിൽ": the sign replaced the virama
        found = table.get(_wide_key(stem, kind))
        if found and len(found) > 1:
            return found, ending
    return None, ""


def _reading(tokens, words, i):
    """(first token, Latin word) for token ``i``, or None when it stays."""
    word = words[i]
    before = words[i - 1] if i else None
    counted = lambda j: 0 <= j < len(tokens) and (tokens[j].isdigit() or words[j] in _COUNTS)
    if word == "M" and before in ("A", "P") and counted(i - 2):
        return i - 1, "am" if before == "A" else "pm"       # "7 ए एम"
    if word is None or len(word) == 1:
        return None
    if word == "second" and (counted(i - 1) or _key(tokens[i - 1] if i else "") in _BEFORE_A_SECOND):
        return None
    if word == "eight" and counted(i + 1):
        return i, "at"                                      # "ऐट फाइव"
    if word == "two" and before == "quarter":
        return i, "to"
    if word == "o'clock" and before == "O":
        return i - 1, word                                  # "ओ क्लॉक"
    return i, word


def latin_view(text: str, keep=frozenset()):
    """``(rewritten, said)``: the text with the English day and clock words
    written in its script in Latin, and ``said(start, end)`` giving the
    caller's own words for a span of the rewritten text. A word in ``keep``
    (the calendar words of the call's own language: "എട്ട്" is eight in
    Malayalam) stays. A text without such a word is returned unchanged."""
    tokens = list(_TOKEN.finditer(text))
    said_as = [m.group(0) for m in tokens]
    read = [(None, "") if token in keep else _word(token) for token in said_as]
    words = [word for word, _ in read]
    changes = {}
    for i in range(len(tokens)):
        reading = _reading(said_as, words, i)
        if reading:
            first, latin = reading
            if first != i:
                changes.pop(first, None)
            changes[first] = (tokens[i].end(), latin)       # an ending ("మండేకి") goes with its word
    if not changes:
        return text, lambda start, end: text[start:end]
    out, starts, ends = [], [], []
    at = 0
    for first in sorted(changes):
        a = tokens[first].start()
        if a < at:
            continue
        b, latin = changes[first]
        out.append(text[at:a])
        starts.extend(range(at, a))
        ends.extend(range(at + 1, a + 1))
        out.append(latin)
        starts.extend([a] * len(latin))
        ends.extend([b] * len(latin))
        at = b
    out.append(text[at:])
    starts.extend(range(at, len(text)))
    ends.extend(range(at + 1, len(text) + 1))

    def said(start, end):
        if start >= end or start >= len(starts):
            return ""
        return text[starts[start]:ends[min(end, len(ends)) - 1]]

    return "".join(out), said


def latin(text: str, keep=frozenset()) -> str:
    return latin_view(text, keep)[0]


# ── more Hindi names and spellings ───────────────────────────────────────────

RELATIVE = {
    2: ("परसो", "parson"),
    3: ("तरसों", "तरसो", "नरसों", "नरसो", "tarso", "tarson", "narso", "narson"),
}
WEEKDAYS = {
    0: ("सोमबार", "somwaar", "sombar"),
    1: ("मंगलबार", "mangalwaar", "mangalbar"),
    2: ("बुद्धवार", "बुधबार", "budhwaar", "budhbar"),
    3: ("वीरवार", "गुरूवार", "बृहस्पतवार", "ब्रहस्पतिवार", "veervar", "veerwar", "virvar", "virwar",
        "guruvaar", "guruwaar", "brihaspativar", "brihaspatiwar"),
    4: ("शुक्रबार", "shukrvar", "shukrwar", "shukravaar"),
    5: ("शनिचर", "शनिश्चर", "शनीवार", "शनिश्चरवार", "shanichar", "sanichar", "shaniwaar", "shanivaar"),
    6: ("इतवार", "एतवार", "रवीवार", "itwar", "itvar", "itvaar", "itwaar", "aitwar", "etwar", "raviwaar"),
}
# A weekday said without "वार" is a day only next to "को" / "के दिन" or
# after "अगले" / "इस". गुरु and रवि are also a teacher and a man's name, so
# they need the word before them. No Latin spellings: "this is Ravi" is a
# name, and a Hindi call is written in Devanagari.
SHORT_WEEKDAYS = {
    0: ("सोम",), 1: ("मंगल",), 2: ("बुध",), 3: ("गुरु",), 4: ("शुक्र",), 5: ("शनि",), 6: ("रवि",),
}
SHORT_NEEDS_LEAD = frozenset({3, 6})
ON_DAY = ("को", "ko", "के दिन", "ke din")

# Feminine ordinals, as a date is said ("पहली तारीख", "दूसरी को").
ORDINALS = {
    "पहली": 1, "pehli": 1, "pahli": 1, "दूसरी": 2, "dusri": 2, "doosri": 2,
    "तीसरी": 3, "teesri": 3, "tisri": 3, "चौथी": 4, "chauthi": 4,
    "पाँचवीं": 5, "पांचवीं": 5, "पाँचवी": 5, "पांचवी": 5, "paanchvi": 5, "panchvi": 5,
    "छठी": 6, "छठवीं": 6, "chhathi": 6,
}
ORDINAL_ENDINGS = ("वीं", "वी")          # सातवीं, दसवी … from the number words

DAY_UNIT = ("दिन", "din", "day", "days")
WEEK_UNIT = ("हफ्ते", "हफ्ता", "हफ्तों", "सप्ताह", "hafte", "hafta", "week", "weeks")
LATER = ("बाद", "baad", "bad", "later")
OF = ("के", "ke")
A_FEW = ("कुछ", "kuch", "kuchh", "few", "some")
# "सोमवार के बाद", "5 तारीख से पहले", "रविवार को छोड़कर": a limit or an
# exclusion, not the day itself. Spelled without the nukta, as the reader
# folds its input.
LIMIT_AFTER = ("के बाद", "ke baad", "ke bad", "से पहले", "se pehle", "se pahle", "के पहले", "ke pehle",
               "ke pahle", "को छोडकर", "को छोड कर", "को छोड के", "छोडकर", "छोड कर", "छोड के",
               "के अलावा", "के सिवा", "के सिवाय", "ko chhodkar", "ko chhod kar", "ko chhod ke",
               "chhodkar", "chhod kar", "chhod ke", "ke alawa", "ke alava", "ke siva", "ke sivay")
# "पिछले सोमवार", "last week Monday": a day that is over, never the coming one.
PAST_LEAD = ("पिछले", "पिछला", "पिछली", "बीते", "गए", "last", "previous", "pichle", "pichhle", "pichla",
             "pichhla", "beete")
LIMIT_BEFORE = ("after", "before", "except", "excluding", "other than", "apart from")
WEEKEND = ("weekend",)
MONTH_END = ("महीने के आखिर", "महीने के अंत", "mahine ke aakhir", "mahine ke end", "month end",
             "end of the month", "end of month")
# "कर दो", "बता दो": the "दो" is part of the verb, not the number two.
VERB_BEFORE_NUMBER = ("कर", "करा", "करवा", "दे", "बता", "रख", "भेज", "बोल", "लगा", "डाल",
                      "kar", "kara", "karwa", "de", "bata", "rakh", "bhej", "bol", "laga", "daal")
