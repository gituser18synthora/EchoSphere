"""Day and clock words of a Hindi/English caller that the visit reader lacked.

Two kinds of words live here:

* English words as a recognizer writes them in Devanagari. A Hindi call that
  says "next Monday" or "seven AM" arrives as "नेक्स्ट मंडे" or "सेवन एएम".
  The reader already reads the Latin spelling, so :func:`latin_view` rewrites
  these words to it and remembers where each one came from; every other word
  stays as it is.
* Other Hindi names and spellings (इतवार, वीरवार, तरसों, पहली तारीख) and the
  small words around a day ("दो दिन बाद", "सोमवार के बाद").
"""
import re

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
_TOKEN = re.compile(rf"[{_DEV}{_JOINERS}]+|\d+")


def _key(word: str) -> str:
    word = "".join(ch for ch in word if ch != _NUKTA and ch not in _JOINERS)
    return _NASAL.sub("ं", word).translate(_VOWELS)


_WORDS = {_key(spelling): latin for latin, spellings in _ENGLISH.items() for spelling in spellings.split()}
_COUNTS = frozenset(
    "one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen "
    "seventeen eighteen nineteen twenty thirty forty fifty".split())
_A, _P, _M, _O = _key("ए"), _key("पी"), _key("एम"), _key("ओ")
# "एक सेकंड", "दो सेकंड": a moment of time, never the second of the month.
_BEFORE_A_SECOND = frozenset(_key(w) for w in "एक दो तीन कुछ बस".split())


def _reading(keys, i):
    """(first token, Latin word) for token ``i``, or None when it stays."""
    key = keys[i]
    prev = keys[i - 1] if i else ""
    after = keys[i + 1] if i + 1 < len(keys) else ""
    if key == _M and prev in (_A, _P) and i >= 2 and (keys[i - 2].isdigit() or _WORDS.get(keys[i - 2]) in _COUNTS):
        return i - 1, "am" if prev == _A else "pm"          # "7 ए एम"
    latin = _WORDS.get(key)
    if latin is None:
        return None
    if latin == "second" and (prev in _BEFORE_A_SECOND or prev.isdigit() or _WORDS.get(prev) in _COUNTS):
        return None
    if latin == "eight" and (after.isdigit() or _WORDS.get(after) in _COUNTS):
        return i, "at"                                      # "ऐट फाइव"
    if latin == "two" and _WORDS.get(prev) == "quarter":
        return i, "to"
    if latin == "o'clock" and prev == _O:
        return i - 1, latin                                 # "ओ क्लॉक"
    return i, latin


def latin_view(text: str):
    """``(rewritten, said)``: the text with its Devanagari-written English day
    and clock words in Latin, and ``said(start, end)`` giving the caller's own
    words for a span of the rewritten text. A text without such a word is
    returned unchanged."""
    tokens = list(_TOKEN.finditer(text))
    keys = [_key(m.group(0)) for m in tokens]
    changes = {}
    for i in range(len(tokens)):
        reading = _reading(keys, i)
        if reading:
            first, latin = reading
            if first != i:
                changes.pop(first, None)
            changes[first] = (tokens[i].end(), latin)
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


def latin(text: str) -> str:
    return latin_view(text)[0]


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
