"""Reading a reply to "which city / town are you in?".

An else-is-answer hub that asks for a place used to take any unrecognised
reply as the place ("I am busy" was recorded as the city and the call was
transferred, production 2026-12-23). This module answers two questions about
such a reply, without a list of places:

* :func:`non_answer` -- is it one of the things callers say INSTEAD of an
  answer: a request to be called another time, "I am busy", "I cannot hear
  you", a refusal to say. Used by every guarded hub, whatever it asks for.
* :func:`read_place` -- which place, if any, does it name. A place is read
  from where it stands in the sentence ("from X", "X se", "X mein") or from a
  reply that is nothing but a name; words every caller uses for other things
  ("busy", "call", "karwana") are never a place.

Word lists cover English, Hindi and Hinglish (Roman and Devanagari). A reply
in another script is read only as a bare name: one to three words, no
sentence reading. That limit is stated in the workflow documentation.
"""
from __future__ import annotations

import re
from typing import NamedTuple

# ── what callers say instead of an answer ───────────────────────────────────

CANNOT_HEAR = "cannot_hear"
CALLBACK = "callback"
BUSY = "busy"
REFUSAL = "refusal"

_NO = r"(?:nahi|nahin|nai|nhi|नहीं|नही|नहि)"
_VOICE = r"(?:awaa?z|aawaa?z|awaj|avaj|voice|आवाज़|आवाज)"

_NON_ANSWERS: tuple[tuple[str, re.Pattern[str]], ...] = (
    (CANNOT_HEAR, re.compile(
        r"\b(?:can'?t|can\s?not|couldn'?t|could\s+not|not\s+able\s+to|unable\s+to)\s+hear\b"
        r"|\b(?:not|barely|hardly)\s+audible\b"
        r"|\b(?:voice|line|audio|sound)\s+(?:is\s+|was\s+)?(?:not\s+(?:clear|coming)|breaking|cutting|cracking|unclear)\b"
        r"|\b(?:no|without)\s+(?:voice|sound|audio)\b"
        rf"|{_VOICE}.{{0,24}}?{_NO}.{{0,24}}?(?:\baa\b|\baati\b|\bsuna[iy]i?\b|\bsunayi\b|आ(?:\s|$|ती)|सुनाई)"
        rf"|{_VOICE}.{{0,16}}?(?:\bkat\b|\bcut\b|\btoot\b|कट|टूट)"
        rf"|(?:\bsuna[iy]i?\b|\bsunayi\b|सुनाई)\s+{_NO}"
        rf"|(?:\bkuch\b|कुछ)\s+(?:\bsuna[iy]i?\b|\bsunayi\b|सुनाई)"
        rf"|(?:\bsun\b|सुन)\s+{_NO}\s+(?:pa\b|paa\b|पा)",
        re.IGNORECASE,
    )),
    (CALLBACK, re.compile(
        r"\b(?:call|ring|phone|contact|try)\s+(?:me\s+|us\s+)?(?:back|later|tomorrow|tonight|again\s+(?:later|tomorrow)"
        r"|after\b|in\s+(?:the\s+)?(?:morning|evening|afternoon|an?\s+hour|\w+\s+(?:minutes?|hours?))|some\s+other\s+time|another\s+time|next\s+week)"
        r"|\b(?:talk|speak)\s+(?:to\s+you\s+)?(?:later|tomorrow|another\s+time|some\s+other\s+time)\b"
        r"|\bi(?:'ll|\s+will)\s+call\s+(?:you\s+)?(?:back|later)\b"
        r"|\bnot\s+(?:a\s+)?(?:good|right)\s+time\b"
        r"|\b(?:baad\s+(?:mein|me|main)|kal|parso|shaam\s+ko|subah|raat\s+ko|thodi\s+der\s+(?:mein|me|baad))\b.{0,24}?\b(?:call|phone|fone|baat)\b"
        r"|\b(?:call|phone|fone|baat)\b.{0,24}?\b(?:baad\s+(?:mein|me|main)|kal|parso|shaam\s+ko|subah|raat\s+ko|thodi\s+der\s+(?:mein|me|baad))\b"
        r"|^\W*(?:ji\s+|haan\s+|abhi\s+nahi\s+)?baad\s+(?:mein|me|main)\W*$"
        r"|(?:बाद\s+में|कल|परसों|शाम\s+को|सुबह|रात\s+को|थोड़ी\s+देर).{0,24}?(?:कॉल|काल|फोन|फ़ोन|बात)"
        r"|(?:कॉल|काल|फोन|फ़ोन|बात).{0,24}?(?:बाद\s+में|कल|परसों|शाम\s+को|सुबह|रात\s+को|थोड़ी\s+देर)"
        r"|^\W*(?:जी\s+|हाँ\s+|हां\s+)?बाद\s+में\W*$",
        re.IGNORECASE,
    )),
    (BUSY, re.compile(
        r"\b(?:busy|bizi|occupied|vyast|driving)\b"
        r"|\b(?:in|at)\s+(?:a\s+|the\s+|my\s+)?(?:meeting|work|office|class)\b"
        r"|\bmeeting\s+(?:mein|me|main)\b"
        rf"|\b(?:free|time|samay|fursat)\s+{_NO}\b|\bno\s+time\b|\bnot\s+free\b"
        r"|\b(?:gaadi|gadi|car|bike)\s+chala\b|\bdrive\s+kar\b"
        rf"|व्यस्त|बिज़ी|बिजी|मीटिंग\s+में|(?:फ्री|फ़्री|टाइम|समय|फुर्सत)\s+{_NO}|(?:गाड़ी|गाडी)\s+चला",
        re.IGNORECASE,
    )),
    (REFUSAL, re.compile(
        r"\bwhy\s+(?:should|would|do|must)\s+i\b|\bnone\s+of\s+your\b|\bnot\s+(?:telling|sharing|saying)\b"
        r"|\b(?:won'?t|will\s+not|do\s?n'?t\s+want\s+to|do\s+not\s+want\s+to|can'?t|can\s?not|would\s+rather\s+not)\s+(?:tell|say|share|disclose)\b"
        rf"|\b{_NO}\s+bata(?:unga|ungi|una|na|ni|\s+sakt[aie])\b|\bkyu[nm]?\s+bata[uo]n?\b|\bkyon\s+bata[uo]n?\b"
        rf"|\bbatana\s+{_NO}\b|\bbatana\s+zaroori\b"
        rf"|{_NO}\s+बता|क्यों\s+बता|क्यूँ\s+बता|बताना\s+{_NO}|बताना\s+(?:ज़रूरी|जरूरी)",
        re.IGNORECASE,
    )),
)

NON_ANSWER_REASONS = frozenset(reason for reason, _ in _NON_ANSWERS)


def non_answer(text: str) -> str | None:
    """Which of the things said instead of an answer ``text`` is, or None."""
    for reason, pattern in _NON_ANSWERS:
        if pattern.search(text or ""):
            return reason
    return None


# ── reading a place ─────────────────────────────────────────────────────────

# A place follows these ("from X").
_BEFORE_PLACE = frozenset({"from", "in", "at", "near", "around", "outside"})
# A place stands before these ("X se", "X mein").
_AFTER_PLACE = frozenset({
    "se", "mein", "me", "mai", "mei", "pe", "par", "ka", "ki", "ke", "wala", "wale", "wali", "side",
    "से", "में", "मे", "पे", "पर", "का", "की", "के", "वाला", "वाले", "वाली", "साइड",
})
_ARTICLES = frozenset({"the", "a", "an"})
# Turns the place it stands before around ("not Delhi", "isn't Delhi").
_NOT_BEFORE = frozenset({"not", "never", "isn't", "isnt", "ain't", "aren't", "wasn't"})
# Turns the place it stands after around ("Delhi se nahi").
_NOT_AFTER = frozenset({"nahi", "nahin", "nai", "nhi", "mat", "नहीं", "नही", "नहि", "मत"})
# A yes or no that opens the reply answers the question; it negates nothing.
_ANSWER_OPENERS = frozenset({
    "no", "nope", "nah", "yes", "yeah", "yep", "ya", "ok", "okay", "nahi", "nahin", "nai", "haan",
    "han", "ha", "ji", "जी", "हाँ", "हां", "हा", "नहीं", "नही", "अच्छा", "achha", "accha", "acha",
})

# Words a place answer is built with that are not part of the place.
_CARRIERS = frozenset({
    # English
    "i", "i'm", "im", "am", "is", "are", "was", "were", "we", "we're", "my", "our", "me", "it",
    "it's", "its", "this", "that", "here", "there", "the", "a", "an", "calling", "speaking",
    "talking", "living", "live", "lives", "stay", "staying", "based", "located", "residing",
    "reside", "belong", "belongs", "home", "house", "place", "city", "town", "village", "native",
    "hometown", "name", "of", "called", "right", "now", "currently", "actually", "basically",
    "presently", "sir", "madam", "mam", "ma'am", "maam", "please", "well", "so", "and", "but",
    "also", "only", "just", "area", "district", "state", "originally", "these", "days",
    # Hinglish
    "main", "hum", "ham", "mera", "meri", "mere", "hamara", "hamari", "hamare", "apna", "apni",
    "ghar", "makaan", "gaon", "gaanv", "gaun", "shahar", "sheher", "shehar", "jagah", "ilaka",
    "hoon", "hun", "hu", "hai", "hain", "tha", "thi", "the", "bol", "bolta", "bolti", "raha",
    "rahi", "rahe", "rehta", "rehti", "rehte", "rahta", "rahti", "rahte", "baat", "kar", "karta",
    "karti", "abhi", "filhal", "filhaal", "yahan", "yahin", "wahan", "wahin", "toh", "to", "ji",
    "ko", "aur", "bhi", "hi", "waise", "ab", "aajkal", "mool", "rehne", "wala", "naam",
    # Devanagari
    "मैं", "मै", "हम", "मेरा", "मेरी", "मेरे", "हमारा", "हमारी", "हमारे", "अपना", "अपनी", "घर",
    "मकान", "गाँव", "गांव", "शहर", "जगह", "इलाका", "हूँ", "हूं", "हुँ", "है", "हैं", "था", "थी", "थे",
    "बोल", "बोलता", "बोलती", "रहा", "रही", "रहे", "रहता", "रहती", "रहते", "बात", "कर", "करता",
    "करती", "अभी", "फिलहाल", "यहाँ", "यहां", "यहीं", "वहाँ", "वहां", "वहीं", "तो", "जी", "को", "और",
    "भी", "ही", "वैसे", "अब", "आजकल", "नाम", "सर", "मैडम", "मैम",
    # Sounds made while thinking
    "hmm", "hm", "hmmm", "umm", "um", "uh", "er", "ah", "oh", "mm", "arey", "haanji",
    "हम्म", "हम्", "अरे", "ओह", "उम्म",
})

# Words callers use for everything except naming a place. A reply made of
# these names no place, and a place never contains one.
_COMMON = frozenset({
    # English: what people do, ask and talk about on a call
    "busy", "call", "calls", "called", "calling", "tomorrow", "later", "today", "tonight",
    "yesterday", "morning", "evening", "afternoon", "night", "hear", "heard", "listen", "know",
    "tell", "told", "say", "said", "want", "wanted", "need", "like", "think", "talk", "speak",
    "ask", "asked", "asking", "give", "take", "get", "got", "go", "going", "come", "coming", "do",
    "doing", "did", "done", "does", "have", "has", "had", "will", "would", "can", "could",
    "should", "shall", "may", "might", "must", "cannot", "can't", "cant", "don't", "dont",
    "didn't", "won't", "doesn't", "not", "never", "what", "why", "who", "when", "where", "which",
    "how", "whose", "hello", "hi", "hey", "thanks", "thank", "sorry", "wait", "hold", "minute",
    "minutes", "moment", "second", "hour", "hours", "time", "number", "phone", "mobile", "line",
    "voice", "sound", "audio", "network", "signal", "meeting", "office", "work", "working", "car",
    "bus", "train", "road", "way", "traffic", "market", "hospital", "clinic", "doctor",
    "treatment", "appointment", "consultation", "surgery", "operation", "problem", "issue",
    "help", "information", "details", "price", "cost", "money", "interested", "interest",
    "enquiry", "inquiry", "wrong", "correct", "sure", "maybe", "nothing", "something", "anything",
    "everything", "someone", "anyone", "nobody", "people", "person", "family", "wife", "husband",
    "mother", "father", "brother", "sister", "son", "daughter", "friend", "you", "your", "yours",
    "he", "she", "they", "them", "his", "her", "their", "us", "good", "bad", "fine", "great",
    "nice", "same", "other", "another", "again", "already", "still", "yet", "very", "much",
    "many", "more", "less", "too", "about", "for", "with", "without", "because", "if", "then",
    "than", "while", "after", "before", "up", "down", "out", "off", "on", "over", "under",
    "yes", "no", "okay", "ok", "book", "booking", "booked", "cancel", "stop", "remove",
    "understand", "understood", "repeat", "again", "clear", "idea", "bit", "little", "lot",
    "really", "all", "any", "some", "one", "two", "three", "first", "last", "next", "week",
    "month", "year", "day", "days", "free", "available", "look", "looking", "see", "check",
    "send", "sent", "message", "whatsapp", "email", "address", "location", "pin", "code",
    "who's", "what's", "that's", "there's", "let", "let's", "be", "been", "being", "to", "or",
    "agent", "customer", "care", "supervisor", "manager", "human", "representative", "executive",
    "senior", "team", "company", "insaan", "aadmi", "banda", "एजेंट", "कस्टमर", "केयर", "इंसान",
    "आदमी", "सुपरवाइज़र", "मैनेजर",
    # Hinglish
    "karna", "karni", "karne", "karwana", "karvana", "karana", "karwani", "karo", "kariye",
    "kiya", "kiye", "karenge", "karunga", "karungi", "chahiye", "chahta", "chahti", "chahte",
    "batana", "batao", "bataiye", "bataie", "bataunga", "bataungi", "bolo", "boliye", "bolie",
    "bolna", "suno", "suniye", "sunai", "sunayi", "sunna", "awaaz", "aawaz", "awaz", "awaj",
    "kya", "kyun", "kyon", "kyu", "kaun", "kon", "kab", "kahan", "kaha", "kaise", "kaisa",
    "kaisi", "kitna", "kitni", "kitne", "kal", "aaj", "parso", "baad", "pehle", "pahle", "phir",
    "fir", "thoda", "thodi", "bahut", "bohot", "zyada", "jyada", "kam", "theek", "thik", "sahi",
    "galat", "accha", "achha", "acha", "pata", "malum", "maloom", "samajh", "samjha", "samjhi",
    "dekh", "dekhna", "dekho", "dekhiye", "lena", "leni", "dena", "deni", "jana", "jaana", "aana",
    "aa", "aaya", "aayi", "ja", "ho", "hoga", "hogi", "honge", "gaya", "gayi", "gaye", "kuch",
    "kuchh", "koi", "sab", "kaam", "time", "samay", "der", "paisa", "paise", "ilaj", "ilaaj",
    "dawai", "dawa", "dard", "takleef", "pareshani", "dikkat", "bhai", "behen", "bahan", "beta",
    "beti", "papa", "mummy", "pati", "patni", "aap", "aapka", "aapki", "aapko", "aapke", "tum",
    "tumhara", "tumhari", "wo", "woh", "ye", "yeh", "unka", "unki", "unko", "iska", "uska",
    "mujhe", "mujhko", "hume", "humko", "hamein", "zarurat", "jarurat", "zaroorat", "nahi",
    "nahin", "nai", "nhi", "mat", "haan", "han", "sakta", "sakti", "sakte", "paa", "pa", "raha",
    "lagta", "lag", "liye", "ke", "wala", "wali", "wale", "sirf", "bas", "matlab", "yaani",
    "lekin", "magar", "par", "kyunki", "agar", "jab", "tab", "kabhi", "hamesha", "dobara",
    "wapas", "rakho", "rakhiye", "rakh", "band", "chalo", "chaliye", "thik", "ruko", "rukiye",
    "ek", "do", "teen", "din", "hafta", "mahina", "saal", "number", "phone", "fone",
    # ... and the nouns that stand before "se / mein / par" without being a
    # place ("ke baare mein", "ki wajah se", "aaram se", "sach mein")
    "baare", "bare", "wajah", "vajah", "taraf", "tarah", "dhang", "aaram", "dhyan", "jaldi",
    "kahin", "beech", "saath", "sath", "sach", "asal", "itne", "zariye", "hisaab", "hisab",
    "khud", "apne", "andar", "bahar", "upar", "neeche", "paas", "pass", "door", "raste", "rasta",
    "safar", "duty", "shift", "class", "school", "college", "dukaan", "dukan", "shop", "bazaar",
    "mandir", "gaadi", "gadi", "bike", "metro", "flight", "gym", "khet", "sasural", "maayka",
    "mayka", "kaam", "naukri", "job", "leave", "chhutti", "chutti", "tension", "mood", "dimaag",
    # Devanagari
    "करना", "करनी", "करने", "करवाना", "कराना", "करवानी", "करो", "करिए", "कीजिए", "किया", "किए",
    "करेंगे", "करूँगा", "करूंगा", "करूँगी", "चाहिए", "चाहता", "चाहती", "चाहते", "बताना", "बताओ",
    "बताइए", "बताइये", "बताऊँगा", "बताऊंगा", "बोलो", "बोलिए", "बोलिये", "बोलना", "सुनो", "सुनिए",
    "सुनाई", "सुनना", "आवाज़", "आवाज", "क्या", "क्यों", "क्यूँ", "कौन", "कब", "कहाँ", "कहां", "कैसे",
    "कैसा", "कैसी", "कितना", "कितनी", "कितने", "कल", "आज", "परसों", "बाद", "पहले", "फिर", "थोड़ा",
    "थोड़ी", "बहुत", "ज़्यादा", "ज्यादा", "कम", "ठीक", "सही", "गलत", "ग़लत", "अच्छा", "पता", "मालूम",
    "समझ", "समझा", "समझी", "देख", "देखना", "देखो", "देखिए", "लेना", "लेनी", "देना", "देनी", "जाना",
    "आना", "आ", "आया", "आई", "जा", "हो", "होगा", "होगी", "होंगे", "गया", "गई", "गए", "कुछ", "कोई",
    "सब", "काम", "टाइम", "समय", "देर", "पैसा", "पैसे", "इलाज", "दवाई", "दवा", "दर्द", "तकलीफ़",
    "तकलीफ", "परेशानी", "दिक्कत", "भाई", "बहन", "बेटा", "बेटी", "पापा", "मम्मी", "पति", "पत्नी",
    "आप", "आपका", "आपकी", "आपको", "आपके", "तुम", "तुम्हारा", "वो", "वह", "ये", "यह", "उनका",
    "उनकी", "उनको", "इसका", "उसका", "मुझे", "मुझको", "हमें", "हमको", "ज़रूरत", "जरूरत", "नहीं",
    "नही", "मत", "हाँ", "हां", "सकता", "सकती", "सकते", "पा", "लगता", "लग", "लिए", "सिर्फ़",
    "सिर्फ", "बस", "मतलब", "यानी", "लेकिन", "मगर", "क्योंकि", "अगर", "जब", "तब", "कभी", "हमेशा",
    "दोबारा", "वापस", "रखो", "रखिए", "रख", "बंद", "चलो", "चलिए", "रुको", "रुकिए", "एक", "दो",
    "तीन", "दिन", "हफ्ता", "महीना", "साल", "नंबर", "फोन", "फ़ोन", "कॉल", "काल", "व्यस्त", "बिज़ी",
    "बिजी", "मीटिंग", "ऑफिस", "डॉक्टर", "ट्रीटमेंट", "अपॉइंटमेंट", "हेलो", "हैलो", "हलो",
    "बारे", "वजह", "तरफ", "तरफ़", "तरह", "आराम", "ध्यान", "जल्दी", "कहीं", "बीच", "साथ", "सच", "असल",
    "खुद", "अपने", "अंदर", "बाहर", "ऊपर", "नीचे", "पास", "दूर", "रास्ते", "रास्ता", "सफर", "ड्यूटी",
    "स्कूल", "कॉलेज", "दुकान", "बाज़ार", "बाजार", "मंदिर", "गाड़ी", "गाडी", "खेत", "ससुराल", "मायके",
    "नौकरी", "छुट्टी",
})

# Two places with one of these between them are two claims ("Delhi se hoon
# lekin abhi Jaipur mein", "Delhi ya Noida"); without, they are one place
# said in parts ("Jaipur, Rajasthan", "Mumbai. Andheri mein.").
_TWO_CLAIMS = frozenset({
    "but", "or", "though", "although", "however", "lekin", "magar", "par", "ya", "parantu",
    "लेकिन", "मगर", "पर", "या", "परंतु",
})

_STOP = _CARRIERS | _COMMON | _BEFORE_PLACE | _AFTER_PLACE | _NOT_BEFORE | _NOT_AFTER | _TWO_CLAIMS
_CLAUSE = re.compile(r"[,.;:!?।॥…\n]+")
_WORD = re.compile(r"[^\s,.;:!?।॥…\"()\[\]{}<>|/\\]+")
_LISTED_SCRIPTS = re.compile(r"[A-Za-zऀ-ॿ]")
_BARE_MAX_WORDS_OTHER_SCRIPT = 3

NO_PLACE = "no_place"
AMBIGUOUS = "ambiguous"
DEFAULT_MAX_PLACE_WORDS = 3


class PlaceReading(NamedTuple):
    value: str          # the place as said, or "" when none was read
    reason: str         # "" with a value; otherwise why there is none
    declined: tuple[str, ...] = ()   # places the caller said they are NOT in


def _fold(word: str) -> str:
    return word.casefold().replace("’", "'").strip("'-")


def _name_like(words: list[str]) -> bool:
    """One word at least is a name, and none is a word of everyday talk."""
    folded = [_fold(word) for word in words]
    if not folded or any(word in _STOP for word in folded):
        return False
    return any(len(word) > 1 and not word.isdigit() for word in folded)


def _clause_places(raw: list[str], limit: int) -> tuple[list[tuple[str, bool]], bool]:
    """``(places, sentence)`` of one clause: each place with whether the
    caller turned it down, and whether the clause carried words of a sentence
    (so that a clause with none of them can be read as a bare name)."""
    words = [_fold(word) for word in raw]
    found: list[tuple[int, int, bool]] = []      # start, end (exclusive), declined

    def claimed(index: int) -> bool:
        return any(start <= index < end for start, end, _ in found)

    for index, word in enumerate(words):
        if word in _BEFORE_PLACE:
            start = index + 1
            while start < len(words) and words[start] in _ARTICLES:
                start += 1
            end = start
            while end < len(words) and end - start < limit and words[end] not in _STOP:
                end += 1
            if end > start and _name_like(raw[start:end]):
                declined = any(w in _NOT_BEFORE or w.endswith("n't") for w in words[max(0, index - 3):index])
                # "from Delhi nahi" is the Hinglish order with an English word.
                declined = declined or (end < len(words) and words[end] in _NOT_AFTER)
                found.append((start, end, declined))
    for index, word in enumerate(words):
        if word in _AFTER_PLACE and index > 0 and not claimed(index - 1):
            start = index
            while start > 0 and index - start < limit and words[start - 1] not in _STOP:
                start -= 1
            if start < index and _name_like(raw[start:index]):
                declined = False
                for later in words[index + 1:index + 4]:
                    if later in _NOT_AFTER:
                        declined = True
                        break
                    if later not in _STOP:
                        break            # the next place begins: its own reading
                found.append((start, index, declined))
    if found:
        found.sort()
        return [(" ".join(raw[start:end]), declined) for start, end, declined in found], True

    # No "from / se / mein": a clause that is nothing but a name, or names
    # with a "not" between them ("Delhi nahi Jaipur", "not Delhi").
    opener = bool(words) and words[0] in _ANSWER_OPENERS
    body = list(zip(raw, words))[1 if opener and len(words) > 1 else 0:]
    places: list[tuple[str, bool]] = []
    run: list[str] = []
    declined_next = False
    sentence = False

    def close(declined: bool) -> None:
        nonlocal run
        if run:
            if len(run) <= limit and _name_like(run):
                places.append((" ".join(run), declined))
            else:
                places.append(("", False))     # words that are no name: a sentence
            run = []

    for original, word in body:
        if word in _NOT_BEFORE:
            close(declined_next)
            declined_next = True
        elif word in _NOT_AFTER:
            if run:
                close(True)
            declined_next = False
        elif word in _CARRIERS or word in _TWO_CLAIMS:
            close(declined_next)
            declined_next = False
        elif word in _STOP:
            sentence = True
            close(declined_next)
            declined_next = False
        else:
            run.append(original)
    close(declined_next)
    if sentence or any(not place for place, _ in places):
        return [], True
    return places, False


def read_place(text: str, *, max_words: int = DEFAULT_MAX_PLACE_WORDS) -> PlaceReading:
    """The place ``text`` names as the caller's own, if it names exactly one.

    "I am from New Delhi" -> New Delhi; "Nahi, Delhi se nahi Jaipur se" ->
    Jaipur (Delhi declined); "Karwana hai", "I am busy" -> no place; two
    places claimed at once -> ambiguous. Nothing is ever made up: the value
    is words of the reply, as said."""
    limit = max(1, min(int(max_words or DEFAULT_MAX_PLACE_WORDS), 6))
    said = (text or "").replace("’", "'")
    if not _LISTED_SCRIPTS.search(said):
        # A script without word lists here: only a bare short reply is read.
        words = _WORD.findall(said)
        if 0 < len(words) <= min(limit, _BARE_MAX_WORDS_OTHER_SCRIPT):
            return PlaceReading(" ".join(words), "")
        return PlaceReading("", NO_PLACE)
    places: list[tuple[str, bool]] = []
    for clause in _CLAUSE.split(said):
        raw = [word.strip("'-") for word in _WORD.findall(clause)]
        raw = [word for word in raw if word]
        if raw:
            places.extend(_clause_places(raw, limit)[0])
    declined = tuple(dict.fromkeys(place for place, no in places if no))
    turned_down = {_fold(place) for place in declined}
    claimed = list(dict.fromkeys(
        place for place, no in places if not no and _fold(place) not in turned_down
    ))
    distinct = {_fold(place) for place in claimed}
    if len(distinct) == 1:
        return PlaceReading(claimed[-1], "", declined)
    if len(distinct) > 1:
        words = {_fold(word) for word in _WORD.findall(said)}
        # "par" is also "on": between two places it only counts with a verb
        # of being after the first, which the other words already require.
        if words & _TWO_CLAIMS or sum(len(place.split()) for place in claimed) > limit + 2:
            return PlaceReading("", AMBIGUOUS, declined)
        return PlaceReading(", ".join(claimed), "", declined)
    return PlaceReading("", NO_PLACE, declined)


__all__ = [
    "AMBIGUOUS", "BUSY", "CALLBACK", "CANNOT_HEAR", "DEFAULT_MAX_PLACE_WORDS", "NON_ANSWER_REASONS",
    "NO_PLACE", "PlaceReading", "REFUSAL", "non_answer", "read_place",
]
