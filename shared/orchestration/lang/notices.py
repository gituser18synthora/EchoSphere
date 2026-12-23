"""Automated notices on a caller's line, in the words they are spoken in.

Voicemail greetings, call-screening assistants, carrier "not reachable"
announcements and network hold notices, as recognizers write them (English,
Hindi in both scripts, and the loan words a Hindi recognizer keeps of a
regional-language notice). Pure text: what is done about a notice is in
``voice_runtime.automated_line``.
"""

from __future__ import annotations

import re

VOICEMAIL = "voicemail"
CALL_SCREENING = "call_screening"
UNREACHABLE = "unreachable"
HOLD = "hold"
REPEATED = "repeated"

#: Kinds after which nobody is on the line to talk to.
ENDING_KINDS = frozenset({VOICEMAIL, CALL_SCREENING, UNREACHABLE})

# The caller is telling us about a notice, not playing one.
_REPORTED = re.compile(
    r"\b(?:my phone|your phone|he said|she said|they said|it said|it says|i heard|"
    r"voicemail says|was saying|bol raha tha|bol rahi thi|bata raha tha|aa raha tha|"
    r"chala gaya tha|chali gayi thi)\b"
    r"|बोल रहा था|बोल रही थी|बता रहा था|आ रहा था|चला गया था|चली गई थी",
    re.IGNORECASE,
)

_PERSON = r"(?:person|party|subscriber|customer|user|number|one)"
_REACH = r"(?:you(?:'re| are| have)?\s+(?:trying to reach|calling|called|dial(?:l)?ed|trying to call))"

_VOICEMAIL = re.compile(
    # "your call has been forwarded (to voicemail)", "forwarded to voice mail"
    r"\bcall\s+(?:has\s+been|is\s+being|was)\s+forwarded\b"
    r"|\bforwarded\s+to\s+(?:an?\s+)?(?:automated\s+)?voice\s?mail\b"
    # "please record your message", "record your message after the tone"
    r"|\brecord\s+your\s+message\b"
    # "leave a/your message at/after the tone/beep"
    r"|\bleave\s+(?:me\s+|us\s+)?(?:an?\s+|your\s+)?(?:additional\s+|voice\s?)?message\b[^.?!।]{0,40}\b(?:tone|beep)\b"
    r"|\b(?:after|at)\s+the\s+(?:tone|beep)\b[^.?!।]{0,40}\b(?:record|leave|message|reply)\b"
    # "when you have finished recording, you may hang up"
    r"|\bfinished\s+recording\b"
    # "this is my Truecaller voicemail", "it's a voicemail", "voice mailbox"
    r"|\b(?:this\s+is|it'?s|reached)\s+(?:my\s+|the\s+|an?\s+)?(?:[a-z]+\s+){0,2}voice\s?mail(?:box)?\b"
    r"|\bvoice\s?mail\s?box\b"
    # "(we're) recording this call for the person you're trying to reach"
    r"|\brecording\s+this\s+call\s+for\s+the\s+" + _PERSON + r"\b"
    # Hindi / Hinglish mailbox prompts
    r"|\b(?:beep|tone)\s+ke\s+baad\s+(?:apna\s+)?(?:sandesh|message)\b"
    r"|(?:बीप|टोन)\s+के\s+बाद\s+(?:अपना\s+)?(?:संदेश|मैसेज)"
    r"|(?:अपना\s+)?(?:संदेश|मैसेज)\s+रिकॉर्ड\s+(?:करें|कीजिए|करे)"
    r"|वॉइस\s?मेल\s+(?:पर|में)\s+(?:भेज|फॉरवर्ड)",
    re.IGNORECASE,
)

_SCREENING = re.compile(
    # "if you record your name and reason for calling, I'll see if this person is available"
    r"\b(?:record|state|say|enter)\s+(?:your|the\s+caller'?s)\s+name\b[^?!।]{0,60}\breason\s+for\s+(?:the\s+)?call(?:ing)?\b"
    r"|\breason\s+for\s+(?:the\s+)?call(?:ing)?\b[^?!।]{0,30}\bsee\s+if\s+(?:this|the)\s+" + _PERSON + r"\s+is\s+available\b"
    r"|\bi(?:'ll|\s+will)\s+see\s+if\s+(?:this|the)\s+" + _PERSON + r"\s+is\s+available\b"
    # the opening words of the same prompt, split off by the recognizer
    r"|\bif\s+you(?:'re)?\s+record(?:ed)?\s+your\s+name\b"
    # the assistant reporting back: "I will pass on what you said", "I'll let them know you called"
    r"|\bi(?:'ll|\s+will)\s+pass\s+(?:on|along)\s+(?:what\s+you\s+said|your\s+message|the\s+message)\b"
    r"|\bi(?:'ll|\s+will)\s+let\s+them\s+know\s+(?:that\s+)?you\s+called\b"
    r"|\b(?:call|caller)\s+screening\s+(?:service|assistant)\b"
    r"|\b(?:virtual|digital|ai|automated)\s+assistant\s+(?:of|for)\b[^.?!।]{0,40}\b(?:take|leave)\s+a\s+message\b",
    re.IGNORECASE,
)

_UNREACHABLE = re.compile(
    # "the person you're trying to reach/calling is not available / isn't available / is busy now / is not answering"
    r"\b(?:the\s+)?" + _PERSON + r"\s+" + _REACH + r"\b[^.?!।]{0,25}\b"
    r"(?:is\s+not|isn'?t|is\s+currently|is\s+now|is|cannot|can'?t|does\s+not|doesn'?t)\b[^.?!।]{0,25}\b"
    r"(?:available|reachable|reached|answer(?:ing)?|busy|switched\s+off|out\s+of\s+(?:coverage|network|reach)|"
    r"not\s+in\s+service|respond(?:ing)?|unavailable|unreachable|engaged)\b"
    # "the number you have dialed is currently busy / switched off / not reachable / does not exist"
    r"|\bnumber\s+you\s+(?:have\s+|are\s+)?(?:dial(?:l)?ed|called|calling|trying\s+to\s+reach)\b"
    # an assistant: "<name>'s phone is unreachable right now"
    r"|\bphone\s+is\s+(?:currently\s+)?(?:unreachable|switched\s+off|not\s+reachable|out\s+of\s+(?:coverage|network))\b"
    r"|\bi'?m\s+sorry,?\s+this\s+" + _PERSON + r"\s+is\s+not\s+available\b"
    # Hindi carrier notices
    r"|(?:आपके\s+द्वारा\s+)?डायल\s+किया\s+(?:गया|हुआ)\s+नंबर"
    r"|(?:जिस|जिन)\s+(?:व्यक्ति|उपभोक्ता|ग्राहक|नंबर)\s+(?:को|से|पर)\s+आप(?:ने)?\s+(?:कॉल|संपर्क|डायल|फ़ोन|फोन)"
    r"\s+(?:कर\s+रहे|करना\s+चाह|करने\s+(?:का\s+प्रयास|की\s+कोशिश)|किया)"
    r"|(?:उपभोक्ता|ग्राहक|नंबर)\s+(?:अभी\s+|इस\s+समय\s+)?(?:व्यस्त|पहुँच\s+से\s+बाहर|पहुंच\s+से\s+बाहर|स्विच\s?(?:्ड)?\s+ऑफ|कवरेज\s+क्षेत्र\s+से\s+बाहर|उत्तर\s+नहीं)"
    r"|कृपया\s+(?:कुछ|थोड़ी)\s+(?:समय|देर)\s+(?:पश्चात|बाद)\s+(?:प्रयास|कोशिश|डायल|कॉल)\s+(?:करें|कीजिए)"
    # Hinglish carrier notices
    r"|\b(?:aapke\s+dwara\s+)?dial\s+kiya\s+(?:gaya|hua)\s+number\b"
    r"|\b(?:upbhokta|number)\s+(?:abhi\s+|is\s+samay\s+)?(?:vyast|pahunch\s+se\s+bahar|switch(?:ed)?\s+off|coverage\s+(?:area|kshetra)\s+se\s+bahar)\b"
    r"|\bkripya\s+(?:kuch|thodi)\s+(?:samay|der)\s+(?:pashchat|baad)\s+(?:prayas|koshish|dial|call)\s+kare(?:in|n)?\b",
    re.IGNORECASE,
)

_HOLD = re.compile(
    # "the person you are speaking with has put your call on hold"
    r"\b(?:the\s+)?" + _PERSON + r"\s+you(?:'re|\s+are)\s+(?:speaking|talking)\s+(?:with|to)\s+has\s+(?:put|placed)\s+(?:your|the|this)\s+call\s+on\s+hold\b"
    r"|\b(?:has|have)\s+(?:put|placed)\s+(?:your|the|this)\s+call\s+on\s+hold\b"
    r"|\byour\s+call\s+(?:has\s+been|is(?:\s+being)?)\s+(?:put|placed|kept)\s+on\s+hold\b"
    r"|\byour\s+(?:approximate|estimated|expected)\s+(?:hold|wait(?:ing)?)\s+time\b"
    r"|\byou\s+are\s+(?:currently\s+)?(?:on\s+hold|in\s+(?:the\s+)?queue)\b"
    # Hindi: "आप जिस व्यक्ति से बात कर रहे हैं, उसने आपकी कॉल को होल्ड पर रखा है"
    r"|(?:आपकी|आपका|आपके)\s+कॉल\s+(?:को\s+)?होल्ड\s+(?:पर|पे|में)\s+(?:रखा|रखी|रख\s+दिया|है)"
    r"|कॉल\s+(?:को\s+)?होल्ड\s+(?:पर\s+|पे\s+)?(?:की\s+गई|किया\s+गया|कर\s+(?:रखा|दिया)|रखा)"
    r"|\b(?:aapki|aapka|aapke)\s+call\s+(?:ko\s+)?hold\s+(?:par|pe|mein|me)\s+(?:rakha|rakhi|rakh\s+diya|hai)\b"
    # The same notice in a regional language, written by a Hindi recognizer:
    # it keeps the loan words. "…कॉल होल्ड …। … लाइन… "
    r"|कॉल\s+होल्ड\b[^?!]{0,80}(?:लाइन|लैन|लइन)"
    r"|കോൾ\s+ഹോൾഡ്|ಕರೆಯನ್ನು\s+ಹೋಲ್ಡ್|కాల్‌?ను?\s+హోల్డ్|அழைப்பை\s+ஹோல்ட்|কল(?:টি)?\s+হোল্ড",
    re.IGNORECASE,
)

# Pieces a recognizer splits off a notice. They are ordinary words on their
# own and count only after a full notice of that kind in the same call.
_FRAGMENTS: tuple[tuple[str, re.Pattern], ...] = (
    (VOICEMAIL, re.compile(
        r"^(?:(?:at|add|after)\s+)?the\s+(?:tone|beep)\W*$"
        r"|^(?:(?:now|it|order|call|been\s+forwarded)\s+)?to\s+voice\s?mail\W*$"
        r"|^(?:your\s+|the\s+|a\s+)?call\s+has\s+been\s+forwarded(?:\s+to)?\W*$"
        r"|^you\s+may\s+hang\s+up\W*$",
        re.IGNORECASE,
    )),
    (CALL_SCREENING, re.compile(
        r"^(?:hi,?\s+)?if\s+you(?:'re)?\s+(?:record|require|enter)\b.{0,40}$"
        r"|^(?:(?:and|your|but\s+your|with\s+your)\s+)?(?:name\s+and\s+)?reason\s+for\s+call(?:ing)?\W*$"
        r"|^(?:stay\s+on\s+the\s+line|thank\s+you\s+for\s+waiting)\W*$",
        re.IGNORECASE,
    )),
    (UNREACHABLE, re.compile(
        r"^(?:(?:it|he|she|which|this\s+person|to\s+reach)\s+)?(?:is\s+not|isn'?t)\s+available(?:\s+(?:right\s+)?now)?\W*$"
        r"|^(?:busy|unreachable)\s+(?:right\s+)?now\W*$"
        r"|^please\s+try\s+(?:again\s+)?later\W*$",
        re.IGNORECASE,
    )),
    (HOLD, re.compile(
        r"^(?:please\s+)?(?:stay|remain|hold)\s+on\s+the\s+line\W*$"
        r"|^(?:कृपया\s+)?लाइन\s+(?:पर|पे)\s+बने\s+रह(?:ें|िए|े)\W*$"
        r"|^होल्ड\s+(?:पर|पे)\s+रखा\s+है\W*$"
        r"|^kripya\s+line\s+par\s+bane\s+rah(?:e|en|ein|iye)\W*$",
        re.IGNORECASE,
    )),
)

_KINDS: tuple[tuple[str, re.Pattern], ...] = (
    (HOLD, _HOLD),
    (CALL_SCREENING, _SCREENING),
    (VOICEMAIL, _VOICEMAIL),
    (UNREACHABLE, _UNREACHABLE),
)

# Words are what stands between spaces: ``\w`` does not match the vowel signs
# of Indic scripts, so a pattern of word characters reads one Hindi word as
# several.
_EDGE_PUNCTUATION = " \t\n.,;:!?।॥…\"'“”‘’()[]-–—"


def _norm(text: str) -> str:
    return " ".join((text or "").casefold().replace("’", "'").split())


def classify(text: str) -> str | None:
    """The kind of automated notice ``text`` is, or None for speech."""
    lowered = _norm(text)
    if not lowered or _REPORTED.search(lowered):
        return None
    for kind, pattern in _KINDS:
        if pattern.search(lowered):
            return kind
    return None


def fragment_of(text: str) -> str | None:
    """The kind whose notice ``text`` is a split-off piece of, or None."""
    lowered = _norm(text)
    if not lowered:
        return None
    for kind, pattern in _FRAGMENTS:
        if pattern.match(lowered):
            return kind
    return None


def sentence_key(text: str) -> tuple[str, ...]:
    words = (word.strip(_EDGE_PUNCTUATION) for word in _norm(text).split())
    return tuple(word for word in words if word)


_SENTENCE_BREAKS = re.compile(r"[.?!।,;:]+")


def without_sentence_breaks(text: str) -> str:
    """``text`` with the breaks a recognizer puts between split-off pieces
    taken out."""
    return _SENTENCE_BREAKS.sub(" ", text or "")
