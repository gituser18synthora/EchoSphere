"""Automated notices on a caller's line, in the words they are spoken in.

Voicemail greetings, call-screening assistants, carrier "not reachable"
announcements and network hold notices, as recognizers write them (English,
Hindi in both scripts, and the loan words a Hindi recognizer keeps of a
regional-language notice). Pure text: what is done about a notice is in
``voice_runtime.automated_line``.

Two strengths of wording are kept apart, because ending a call on a person is
far worse than answering a machine once more:

* :func:`classify` knows the wording only a recording or an assistant uses
  ("the number you have dialed", "record your message after the tone", "if
  you record your name ... I'll see if this person is available"). One such
  sentence is enough.
* :func:`hints` knows wording a person says too ("I'll pass on your message",
  "your call was forwarded", "state your name and reason for calling", "his
  phone is switched off"). A hint alone is speech. It only counts together
  with other evidence from the same call, and never in a sentence that shows a
  person talking to us (:func:`person_speaking`).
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
    r"\b(?:my phone|your phone|he said|she said|they said|it said|it says|it keeps saying|i heard|"
    r"i (?:get|got|keep getting|am getting)|when(?:ever)? i (?:call|called|dial|dialed|dialled)|"
    r"voicemail says|was saying|(?:it|he|she|someone) (?:tells|told) me|"
    r"bol raha tha|bol rahi thi|bata raha tha|aa raha tha|chala gaya tha|chali gayi thi|"
    r"bol(?:ta|ti|te) hai|bol raha hai|bol rahi hai|bata raha hai|aa raha hai|aa(?:ta|ti) hai|"
    r"sunai (?:de|deta|deti|diya)|jab (?:bhi )?(?:main |mai |hum )?(?:call|phone) kar)\b"
    r"|बोल रहा था|बोल रही थी|बता रहा था|आ रहा था|चला गया था|चली गई थी"
    r"|बोलता है|बोलती है|बोल रहा है|बोल रही है|बता रहा है|आ रहा है|आता है|आती है|सुनाई",
    re.IGNORECASE,
)

_PERSON = r"(?:person|party|subscriber|customer|user|number|one)"
_REACH = r"(?:you(?:'re| are| have)?\s+(?:trying to reach|calling|called|dial(?:l)?ed|trying to call))"

_VOICEMAIL = re.compile(
    # "your call has been forwarded to voicemail / an automated voice messaging system"
    r"\bforwarded\s+to\s+(?:an?\s+|the\s+)?(?:automated\s+|automatic\s+)?voice\s?(?:mail|messag\w*)\b"
    # "please record your message", "record your message after the tone"
    r"|\brecord\s+your\s+message\b"
    # "leave a/your message at/after the tone/beep"
    r"|\bleave\s+(?:me\s+|us\s+)?(?:an?\s+|your\s+)?(?:additional\s+|voice\s?)?message\b[^.?!।]{0,40}\b(?:tone|beep)\b"
    r"|\b(?:after|at)\s+the\s+(?:tone|beep)\b[^.?!।]{0,40}\b(?:record|leave|message|reply)\b"
    # "when you have finished recording, you may hang up"
    r"|\b(?:when|once|after)\s+you(?:'ve|\s+have|\s+are)?\s+(?:finished|done)\s+recording\b"
    r"|\bfinished\s+recording\b[^.?!।]{0,20}\bhang\s+up\b"
    # "this is my Truecaller voicemail", "you have reached the voicemail of", "voice mailbox"
    r"|\b(?:this\s+is|reached)\s+(?:my\s+|the\s+|an?\s+)?(?:[a-z]+\s+){0,2}voice\s?mail(?:box)?\b"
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
    r"\brecord\s+(?:your|the\s+caller'?s)\s+name\b"
    # the same offer with another verb: "enter your name and reason for calling, I'll see if ..."
    r"|\b(?:state|say|enter)\s+(?:your|the\s+caller'?s)\s+name\b[^?!।]{0,60}\breason\s+for\s+(?:the\s+)?call(?:ing)?\b"
    r"[^?!।]{0,10}\bi(?:'ll|\s+will)\s+see\s+if\b"
    r"|\breason\s+for\s+(?:the\s+)?call(?:ing)?\b[^?!।]{0,30}\bsee\s+if\s+(?:this|the)\s+" + _PERSON + r"\s+is\s+available\b"
    r"|\bi(?:'ll|\s+will)\s+see\s+if\s+(?:this|the)\s+" + _PERSON + r"\s+is\s+available\b"
    # the opening words of the same prompt, split off by the recognizer
    r"|\bif\s+you(?:'re)?\s+record(?:ed)?\s+your\s+name\b"
    # the service naming itself
    r"|\b(?:call|caller)\s+screening\s+(?:service|assistant)\b"
    r"|\busing\s+a\s+screening\s+service\b"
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
    r"|\bi'?m\s+sorry,?\s+this\s+" + _PERSON + r"\s+is\s+not\s+available\b"
    # Hindi carrier notices
    r"|(?:आपके\s+द्वारा\s+)?डायल\s+किया\s+(?:गया|हुआ)\s+नंबर"
    r"|(?:जिस|जिन)\s+(?:व्यक्ति|उपभोक्ता|ग्राहक|नंबर)\s+(?:को|से|पर)\s+आप(?:ने)?\s+(?:कॉल|संपर्क|डायल|फ़ोन|फोन)"
    r"\s+(?:कर\s+रहे|करना\s+चाह|करने\s+(?:का\s+प्रयास|की\s+कोशिश)|किया)"
    r"|(?:उपभोक्ता|ग्राहक|नंबर)\s+(?:अभी\s+|इस\s+समय\s+)?(?:व्यस्त|पहुँच\s+से\s+बाहर|पहुंच\s+से\s+बाहर|स्विच\s?(?:्ड)?\s+ऑफ|कवरेज\s+क्षेत्र\s+से\s+बाहर|उत्तर\s+नहीं)"
    # the carrier's formal "try after some time": "पश्चात", "प्रयास"
    r"|कृपया\s+(?:कुछ|थोड़ी)\s+(?:समय|देर)\s+पश्चात\s+(?:प्रयास|कोशिश|डायल|कॉल)\s+(?:करें|कीजिए)"
    r"|कृपया\s+(?:कुछ|थोड़ी)\s+(?:समय|देर)\s+बाद\s+(?:पुनः\s+)?(?:प्रयास|डायल)\s+(?:करें|कीजिए)"
    # Hinglish carrier notices
    r"|\b(?:aapke\s+dwara\s+)?dial\s+kiya\s+(?:gaya|hua)\s+number\b"
    r"|\b(?:upbhokta|number)\s+(?:abhi\s+|is\s+samay\s+)?(?:vyast|pahunch\s+se\s+bahar|switch(?:ed)?\s+off|coverage\s+(?:area|kshetra)\s+se\s+bahar)\b"
    r"|\bkripya\s+(?:kuch|thodi)\s+(?:samay|der)\s+pashchat\s+(?:prayas|koshish|dial|call)\s+kare(?:in|n)?\b"
    r"|\bkripya\s+(?:kuch|thodi)\s+(?:samay|der)\s+baad\s+(?:punah\s+)?(?:prayas|dial)\s+kare(?:in|n)?\b",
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

# Wording a person says as well as a machine. Each is (kind, name, pattern);
# the name tells two different pieces of evidence from the same one twice.
_HINTS: tuple[tuple[str, str, re.Pattern], ...] = (
    (VOICEMAIL, "forwarded", re.compile(
        r"\bcall\s+(?:has\s+been|is\s+being|was)\s+forwarded\b", re.IGNORECASE)),
    (VOICEMAIL, "is_voicemail", re.compile(
        r"\bit'?s\s+(?:my\s+|the\s+|an?\s+)?voice\s?mail\b|\bfinished\s+recording\b", re.IGNORECASE)),
    (CALL_SCREENING, "name_and_reason", re.compile(
        r"\b(?:state|say|tell\s+me|enter|give)\s+(?:me\s+)?(?:your|the\s+caller'?s)\s+name\b"
        r"[^?!।]{0,60}\b(?:reason\s+for\s+(?:the\s+)?call(?:ing)?|why\s+you(?:'re|\s+are)\s+calling)\b",
        re.IGNORECASE)),
    (CALL_SCREENING, "pass_on", re.compile(
        r"\bi(?:'ll|\s+will)\s+pass\s+(?:on|along)\s+(?:what\s+you\s+said|your\s+message|the\s+message)\b",
        re.IGNORECASE)),
    (CALL_SCREENING, "let_them_know", re.compile(
        r"\bi(?:'ll|\s+will)\s+let\s+(?:them|him|her)\s+know\s+(?:that\s+)?you\s+called\b", re.IGNORECASE)),
    (UNREACHABLE, "phone_off", re.compile(
        r"\bphone\s+is\s+(?:currently\s+)?(?:unreachable|switched\s+off|not\s+reachable|out\s+of\s+(?:coverage|network))\b",
        re.IGNORECASE)),
    (UNREACHABLE, "try_later", re.compile(
        r"कृपया\s+(?:कुछ|थोड़ी)\s+(?:समय|देर)\s+बाद\s+(?:कोशिश|कॉल)\s+(?:करें|कीजिए)"
        r"|\bkripya\s+(?:kuch|thodi)\s+(?:samay|der)\s+baad\s+(?:koshish|call)\s+kare(?:in|n)?\b",
        re.IGNORECASE)),
)

# A person talking to us: a question put to the caller of this line, who they
# are, what they want done. No recording says these about itself.
_PERSON_SPEAKING = re.compile(
    # a question or request addressed to us
    r"\b(?:can|could|would|will|may|shall)\s+(?:you|i)\b"
    r"|\bhow\s+(?:can|may|do)\s+i\s+help\b|\bwhat\s+(?:do|did)\s+you\s+(?:want|need)\b"
    r"|\bwho(?:'s|\s+is|\s+are)\s+(?:this|you|calling|speaking)\b|\bwhy\s+(?:are|did)\s+you\s+call"
    r"|\bwhere\s+are\s+you\s+calling\s+from\b|\btell\s+me\b"
    # who they are
    r"|\bi(?:'m|\s+am)\s+(?:her|his|their|the|a|an|not)\b|\bthis\s+is\s+(?:her|his|their)\s+\w+"
    r"|\b(?:he|she)\s+is\s+my\b|\bspeaking\b"
    # what they want: a callback, later, to them
    r"|\b(?:call|ring|phone)\s+(?:me\s+|us\s+|him\s+|her\s+)?(?:back\s+|again\s+)?"
    r"(?:tomorrow|later|tonight|today|after|in\s+the|at\s+\d|on\s+\w+day|back|next)\b"
    r"|\bforwarded\s+to\s+(?:me|us|my|our|him|her)\b"
    r"|\b(?:for|to|with)\s+me\b|\bi\s+(?:want|need|would\s+like|don'?t|do\s+not|cannot|can'?t|am\s+not)\b"
    # Hinglish
    r"|\bkaun\s+(?:bol|hai|ho|hain)|\bkya\s+(?:kaam|chahiye|baat)\b|\b(?:boliye|bolo|bataiye|batao)\b"
    r"|\b(?:main|mai|mein)\s+(?:unka|unki|uska|uski|inka|inki)\b|\bbol\s+rah[aie]\s+h(?:oon|un|u|ai)\b"
    r"|\b(?:kal|baad\s+(?:mein|me)|shaam\s+ko|thodi\s+der\s+(?:mein|me|baad))\b[^.?!।]{0,25}\b(?:call|phone|baat)\b"
    r"|\b(?:mujhe|mera|meri|mere|humein|hame)\b"
    # Hindi
    r"|कौन\s+(?:बोल|है|हो|हैं)|क्या\s+(?:काम|चाहिए|बात)|बोलिए|बोलो|बताइए|बताओ"
    r"|मैं\s+(?:उनका|उनकी|उसका|उसकी|इनका|इनकी)|बोल\s+रह[ाी]\s+(?:हूँ|हूं|हु)"
    r"|(?:कल|बाद\s+में|शाम\s+को|थोड़ी\s+देर\s+(?:में|बाद))[^.?!।]{0,25}(?:कॉल|फोन|फ़ोन|बात)"
    r"|मुझे|मेरा|मेरी|मेरे|हमें",
    re.IGNORECASE,
)

# What an assistant says of itself ("Hi, I am an AI assistant", "recording
# this call for the person you are trying to reach"): never a person talking
# to us, whatever else the sentence holds.
_MACHINE_SELF = re.compile(
    r"\b(?:ai|a\.i\.|automated|virtual|digital|voice|call)\s+(?:assistant|attendant|agent|service|system)\b"
    r"|\bassistant\s+(?:for|of)\b|\bscreening\b|\brecording\s+this\s+call\b"
    r"|\bthis\s+call\s+(?:is|may\s+be|will\s+be)\s+(?:being\s+)?recorded\b"
    r"|\bthe\s+person\s+you(?:'re|\s+are)\s+(?:calling|trying\s+to\s+reach)\b",
    re.IGNORECASE,
)

# Pieces a recognizer splits off a notice. They are ordinary words on their
# own and count only after a full notice of that kind in the same call.
_FRAGMENTS: tuple[tuple[str, re.Pattern], ...] = (
    (VOICEMAIL, re.compile(
        r"^(?:(?:at|add|after)\s+)?the\s+(?:tone|beep)\W*$"
        r"|^(?:(?:been\s+forwarded|[a-z]+)\s+)?to\s+voice\s?mail\W*$"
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
    """The kind of automated notice ``text`` is, when its wording is one only
    a machine uses; None for speech (and for wording a person says too: see
    :func:`hints`)."""
    lowered = _norm(text)
    if not lowered or _REPORTED.search(lowered):
        return None
    for kind, pattern in _KINDS:
        if pattern.search(lowered):
            return kind
    return None


def hints(text: str) -> tuple[tuple[str, str], ...]:
    """``(kind, name)`` of every piece of notice wording in ``text`` that a
    person could have said as well. Not evidence enough alone."""
    lowered = _norm(text)
    if not lowered or _REPORTED.search(lowered):
        return ()
    return tuple((kind, name) for kind, name, pattern in _HINTS if pattern.search(lowered))


def person_speaking(text: str) -> bool:
    """``text`` shows a person talking to us: asking who is calling, saying
    who they are, asking to be called later."""
    lowered = _norm(text)
    if not lowered or _MACHINE_SELF.search(lowered):
        return False
    return bool(_PERSON_SPEAKING.search(lowered))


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
