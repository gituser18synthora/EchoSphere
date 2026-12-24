"""English surface forms (Latin script, ``\\b`` word boundaries are reliable)."""
from shared.orchestration.lang.base import LanguagePack

REACTION_WORDS = {"thanks": "thanks", "bye": "bye"}

# Start a command at a sentence boundary. A mention after "why did you",
# "he will" or "I didn't" cannot start one.
_HU_START = (
    r"(?:^|[.!?;।])\s*"
    r"(?:(?:ok(?:ay)?|alright|yes|no|so|now|then|just|please|thanks|thank\s+you|bye)[\s,]+)*"
)
_HU_CALL = r"(?:(?:the|this)\s+)?call"
_HU_OBJECT = r"(?:(?:the|this)\s+)?(?:call|phone)"
# With no call object, avoid requests such as "disconnect my broadband".
_HU_END = r"(?=$|[.,!?;।…]|\s+(?:now|right\s+now|please|thanks|thank\s+you|bye|sir|immediately|because)\b)"
_HU_COMMAND = (
    rf"(?:hang\s*up(?:\s+{_HU_OBJECT})?|disconnect(?:\s+(?:me|{_HU_OBJECT}))?|"
    rf"(?:end|cut|stop|drop)\s+{_HU_CALL}|"
    # "cut the phone" is a request. "stop the phone" and "drop the phone" are not.
    r"cut\s+the\s+phone|keep\s+the\s+phone(?:\s+down)?|put\s+the\s+phone\s+down)\b"
)
_HU_SUBJECT = r"(?:(?:can|could|will|would)\s+you|you\s+can|let\s+me|i['’]ll|i\s+will|i\s+want\s+to)"
_HU_READBACK = (
    r"(?:repeat|read\s+back)\s+(?:it|(?:my|the|this|that)\s+(?:\w+\s+){0,2}\w+)"
    r"\s+and\s+(?:then\s+)?"
)

# A bare opt-out can stand alone. In a longer sentence the object matters:
# "take me off hold" and "the unsubscribe button" do not revoke consent.
_DNC_SHORT = r"(?:take\s+me\s+off|unsubscribe(?:\s+me)?)"
_DNC_TARGET = (
    r"(?:(?:the|your|this|that|these|those)\s+)?"
    r"(?:(?:(?:call|calling|contact|phone|mailing|marketing)\s+)?lists?|"
    r"(?:(?:phone|marketing)\s+)?calls)"
)

PACK = LanguagePack(
    code='en',
    negative_number_words=frozenset({"minus", "negative"}),
    negation_words=frozenset({"not", "no", "never", "nor", "neither", "none", "nobody", "nothing", "nowhere", "without", "cannot", "don't", "doesn't", "didn't", "won't", "wouldn't", "can't", "couldn't", "shouldn't", "mustn't", "isn't", "aren't", "wasn't", "weren't", "haven't", "hasn't", "hadn't", "ain't", "hardly", "barely", "scarcely", "seldom", "rarely"}),
    unsure_phrases=(r"i\s+(?:really\s+|honestly\s+)?(?:do\s*n[o']?t|dont|do\s+not)\s+know", r"(?:i'?m|i\s+am)?\s*not\s+sure", r"no\s+idea", r"can'?t\s+say", r"i\s+have\s+no\s+idea"),
    contrast_words=frozenset({"but", "however", "though", "although", "except", "because"}),
    clause_opening_words=frozenset({"i", "i'm", "my", "me", "we", "our", "actually", "you", "your", "they", "he", "she", "if"}),
    list_conjunctions=frozenset({"or", "and"}),
    alternative_words=frozenset({"or"}),
    label='English',
    letters='',
    value_readback_request=(r"\b(?:repeat|confirm|read\s+back|tell\s+me|say\b.{0,50}\bagain|what\b.{0,60}\b(?:note|noted|record|recorded|write|wrote|take|took))\b",),
    value_readback_negation=(r"\b(?:don't|do\s+not|never|stop)\b.{0,35}\b(?:repeat|confirm|read|say|tell)\b",),
    caller_value_reference=(r"\bmy\s+\w+|\bthe\s+(?!(?:question|last|previous|sentence|message|answer|response|greeting|same)\b)\w+|\byou\s+(?:have\s+)?(?:noted|recorded|wrote|took)\b|\b(?:i\s+(?:just\s+)?(?:said|gave|told)|i\s+had\s+(?:just\s+)?(?:said|given|told))\b",),
    bare_yes=frozenset({"correct", "ha", "haa", "jaroor", "jee", "ok", "okay", "pakka", "right", "sure", "yeah", "yep", "yes",
                        "yup", "okey", "okk", "alright", "allright", "absolutely", "definitely", "certainly",
                        "done", "fine", "agreed"}),
    bare_no=frozenset({"na", "nhi", "no", "nope", "nah", "naah"}),
    courtesy_words=frozenset({"sir", "madam", "mam", "maam", "ma'am", "miss", "mister", "please", "plz", "pls", "dear"}),
    filler_words=frozenset({"it", "that", "thats", "so", "well", "indeed"}),
    attention_words=frozenset({"hello", "helo", "hallo", "hullo", "hi", "hey", "hmm", "hm", "hmmm", "mm", "mhm"}),
    hello_words=frozenset({"hello", "helo", "hallo", "hi", "hey"}),
    presence_words=frozenset({
        "hear", "hearing", "can", "you", "i", "me", "am", "able", "to", "here", "there", "on",
        "line", "speak", "speaking", "listening", "not", "cannot", "now", "your", "voice", "clearly",
        "clear", "audible",
        "ok", "okay", "okey", "okk",
    }),
    contact_words=frozenset({"hello", "helo", "hallo", "hullo", "hi", "hey"}),
    directed_stop_words=frozenset({"stop", "wait"}),
    directed_stop_companions=frozenset({"a", "just", "minute", "moment", "second", "sec"}),
    thanks_words=frozenset({"thanks", "thankyou", "thanku", "thankx", "thnx", "thx", "welcome"}),
    farewell_words=frozenset({"bye", "goodbye", "byebye", "tata", "cheers"}),
    closing_extra_words=frozenset({"ok", "okay", "same", "to", "too", "you"}),
    reaction_phrases=(
        (r"\bgood\s*(?:morning|afternoon|evening)\b", "namaste"),
        (r"\bthank\s*(?:you|u)\b(?:\s+(?:so|very)\s+much)?|\bthanks\s+a\s+lot\b", "thanks"),
        (r"\bgood\s*(?:night|day|bye)\b|\bbye[\s-]*bye\b|\bsee\s+you(?:\s+(?:later|soon|again))?\b"
         r"|\btake\s+care\b", "bye"),
    ),
    intensifier_words=frozenset({"absolutely", "definitely"}),
    agreement_words=frozenset({"ok", "okay", "okey", "okk", "fine", "right", "correct", "alright", "allright",
                               "done", "pakka", "agreed"}),
    fillers=frozenset({"hm", "sir", "umm"}),
    strip_fillers=frozenset({"hm", "hmm", "sir", "umm"}),
    generic_answer_tokens=frozenset({"correct", "fine", "right", "yep", "yup"}),
    canonical_yes=frozenset({"yes"}),
    canonical_no=frozenset({"no"}),
    stop_tokens=frozenset({"aap", "aapko", "and", "been", "cut", "every", "for", "from", "gaya", "gaye", "gayi", "had", "hain", "has", "have", "hoga", "hogi", "hoon", "hota", "hote", "hoti", "hu", "ka", "kab", "kaise", "karta", "karte", "karti", "kata", "kate", "kati", "ke", "ki", "kyu", "kyun", "liye", "main", "me", "mein", "mera", "mere", "meri", "mujhe", "not", "one", "our", "par", "pe", "rahe", "sakta", "sakte", "sakti", "same", "that", "the", "these", "thi", "this", "those", "was", "were", "will", "with", "you", "your"}),
    hmm_forms=(
        r"""h+m+""",
        r"""m+h+m+""",
    ),
    filler_only_tokens=frozenset({"ok", "okay"}),
    function_words=frozenset({
        "about", "after", "all", "any", "are", "but", "came", "can", "come", "did", "didn", "does", "don", "get",
        "got", "had", "has", "have", "her", "him", "his", "how", "into", "its", "just", "let", "may", "more", "nothing",
        "now", "off", "out", "please", "she", "some", "than", "them", "then", "there", "they", "too", "want", "was",
        "what", "when", "where", "which", "who", "why", "would", "yes", "you",
    }),
    affirm_tokens=(
        r"""yes""",
        r"""yeah""",
        r"""sure""",
    ),
    leading_affirm_tokens=(
        r"""yes""",
        r"""yeah""",
        r"""yep""",
        r"""ok""",
        r"""okay""",
        r"""sure""",
        r"""correct""",
        r"""right""",
    ),
    no_tokens=(
        r"""no""",
        r"""nope""",
    ),
    courtesy_tails=(
        r"""please""",
        r"""pls""",
        r"""thanks""",
        r"""thank you""",
    ),
    contradiction=(
    ),
    question_markers=(
        r"""what""",
        r"""why""",
        r"""how""",
        r"""when""",
        r"""which""",
        r"""where""",
        r"""explain""",
        r"""tell""",
    ),
    question_aux=(
        r"""is""",
        r"""are""",
        r"""can""",
        r"""could""",
        r"""do""",
        r"""does""",
        r"""will""",
        r"""would""",
        r"""should""",
    ),
    question_subjects=(
        r"""you""",
        r"""u""",
        r"""i""",
        r"""we""",
        r"""they""",
        r"""he""",
        r"""she""",
        r"""it""",
        r"""this""",
        r"""that""",
        r"""these""",
        r"""those""",
        r"""there""",
        r"""the""",
        r"""my""",
        r"""your""",
        r"""our""",
        r"""his""",
        r"""her""",
        r"""their""",
        r"""any""",
        r"""anyone""",
        r"""anybody""",
        r"""someone""",
        r"""somebody""",
        r"""me""",
    ),
    clause_connectors=(
        r"""and""",
        r"""but""",
        r"""also""",
    ),
    sentence_terminators=r""".?!""",
    token_strip_extra=r"""…‘’“”«»؟""",
    digits_restart=(
    ),
    digits_readback=(
    ),
    hangup_negation=(
        # "Don't hang up", "please do not disconnect"
        rf"\b(?:don['’]?t|do\s+not|never|didn['’]?t|did\s+not)\s+(?:please\s+)?{_HU_COMMAND}",
    ),
    hangup_patterns=(
        # "Okay thanks, cut the call"
        rf"{_HU_START}{_HU_COMMAND}{_HU_END}",
        # A coordinated imperative starts with a readback request, as in
        # "repeat the reference and then hang up".
        rf"{_HU_START}{_HU_READBACK}{_HU_COMMAND}{_HU_END}",
        # "Can you hang up?", "I'll end the call"
        rf"{_HU_START}{_HU_SUBJECT}\s+(?:please\s+)?{_HU_COMMAND}{_HU_END}",
        # Voicemail permission can follow a longer announcement: "you may hang up".
        rf"\byou\s+may\s+{_HU_COMMAND}(?:{_HU_END}|(?=\s+(?:or|and|at)\b))",
        # "I'm hanging up", "I am ending the call"
        rf"{_HU_START}i(?:['’]m|\s+am)\s+(?:hanging\s+up|ending\s+{_HU_CALL})\b{_HU_END}",
    ),
    dnc_patterns=(
        # "Never call me", "remove my number", "stop these calls".
        r"\b(?:do ?n[o']t|never|stop) call(?:ing)?( me| again| back)?\b|"
        r"\b(?:remove|unsubscribe)\s+(?:my|this)\s+number\b|\bstop (?:these|the) calls\b",
        # "Take me off your list", "unsubscribe me from the calling list".
        rf"\b(?:take\s+me\s+off(?:\s+of)?|unsubscribe(?:\s+me)?\s+from)\s+{_DNC_TARGET}\b",
        # "Take me off, please" or "please unsubscribe".
        rf"^(?:please[\s,]+{_DNC_SHORT}|{_DNC_SHORT}(?:[\s,]+please)?)[\s.,!?…।]*$",
    ),
    # The rest of the explicit "stop contacting me" category. "Stop bothering
    # me" without a contact verb is left to each bot's own flow.
    dnc_patterns_extra=(
        r"""\b(?:do ?n[o']t|do not|never|stop|quit)\s+(?:ever\s+)?(?:phon(?:e|ing)|ring(?:ing)?|contact(?:ing)?)(?:\s+me)?\b""",
        r"""\bno\s+more\s+calls?\b|\bstop\s+calling\b|\bdo\s+not\s+contact\b""",
    ),
    # "Don't call me now / today" asks for another time; "again / ever" revokes.
    dnc_not_now=(
        r"""\b(?:right\s+now|now|at\s+the\s+moment|today|tonight|later|tomorrow|this\s+(?:morning|afternoon|evening|week)|busy|in\s+a\s+meeting|driving)\b""",
    ),
    dnc_permanent=(
        r"""\b(?:again|ever|never|anymore|any\s+more|from\s+now\s+on|stop|quit|no\s+more)\b""",
    ),
    # Somebody else's words: "he said do not call me again". The caller's own
    # earlier request ("I told you not to call") is still theirs.
    dnc_reported=(
        r"""\b(?:he|she|they|someone|somebody|(?:the|an?|your|that|last|other)\s+(?:agent|person|man|woman|lady|guy|executive|caller))\s+"""
        r"""(?:just\s+|had\s+|has\s+|even\s+)?(?:said|says|told\s+\w+|was\s+saying|asked\s+\w+|shouted|replied)\b""",
    ),
    emergency=(
        r"""\bemergency\b""",
        r"""\bambulance\b""",
        r"""heart attack""",
        r"""suicide""",
    ),
    emergency_weak=(r"\bpolice\b",),
    emergency_weak_support=(
        r"\b(?:call|send|get|need|want|help|urgent(?:ly)?|quick(?:ly)?|hurry|right\s+now|immediately)\b",
    ),
    consent_refusal=(
        r"""(?:do ?n[o']t|stop|no)\s+record(?:ing)?""",
        r"""consent\s+withdraw""",
    ),
    smalltalk=r"""^\s*(hi|hii+|hello|hey|good (morning|afternoon|evening)|namaste|thanks?( you)?( so much)?|thank you|ok(ay)?|yes|yeah|no|nope|sure|great|bye|goodbye|see you|talk (to you )?later)( there| everyone| all)?\s*[.!?]*\s*$""",
    call_control_patterns=(
        (r"""\b(transfer|connect) (me )?(to )?(a |an )?(human|agent|person|representative|someone)\b""", "transfer"),
        (r"""\b(speak|talk) (to|with) (a |an )?(human|agent|person|representative)\b""", "transfer"),
        (r"""\b(repeat|say (that|it) again|pardon|come again)\b""", "repeat"),
        (r"""\b(speak|talk|go) (more )?slow(ly|er)?\b""", "slower"),
    ),
    handoff_words=r"""\b(human|agent|supervisor|manager|representative)\b""",
    kb_question_words=(
        r"""what""",
        r"""how""",
        r"""when""",
        r"""where""",
        r"""which""",
        r"""why""",
        r"""can i""",
        r"""do you""",
        r"""is there""",
        r"""are there""",
    ),
    language_names=frozenset({
        "english", "इंग्लिश", "अंग्रेजी", "अंग्रेज़ी", "ఇంగ్లీష్", "ఇంగ్లిష్", "ಇಂಗ್ಲಿಷ್", "ಇಂಗ್ಲೀಷ್",
        "ഇംഗ്ലീഷ്", "இங்கிலீஷ்", "ஆங்கில", "ઇંગ્લિશ", "અંગ્રેજી",
    }),
)
