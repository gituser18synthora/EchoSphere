"""Hindi and Hinglish surface forms. Roman Hinglish shares the Latin alphabet with English, so
mixed phrases ("paise nahi hain", "call kat mat karo") live here as one Hinglish family.
Python's \\b misfires after Devanagari matra-final words — Devanagari alternates use the
``(?<![\\wऀ-ॿ])`` / ``(?![\\wऀ-ॿ])`` guards instead (``{L}`` = every registered script's letters)."""
from shared.orchestration.lang.base import LanguagePack

REACTION_WORDS = {"namaste": "namaste", "yes": "haan"}
# Postpositions that may follow a day or time in a short answer.
DATETIME_PARTICLES = frozenset({"ko", "को"})

# ── the speaker's own gender, at the end of a clause ────────────────────────
# The speaker's own completed action, closing its clause: "मैं आपकी बात समझ
# नहीं पाया।" / "… नहीं पाई।" A form inside the clause agrees with its noun and
# is left alone. Read by shared.orchestration.voice_identity with the bot
# voice's gender: (pattern, the form that gender says).
_CLAUSE_END = r"(?=\s*(?:[।.!?,]|$))"
CLAUSE_FINAL_GENDER_FORMS = {
    "male": (
        (rf"(?<!\w)(?:पाई|पायी){_CLAUSE_END}", "पाया"),
        (rf"(?<!\w)सकी{_CLAUSE_END}", "सका"),
    ),
    "female": (
        (rf"(?<!\w)पाया{_CLAUSE_END}", "पाई"),
        (rf"(?<!\w)सका{_CLAUSE_END}", "सकी"),
    ),
}

# ── "do not call me again" ──────────────────────────────────────────────────
# A request to STOP CALLING: the phone/call as the direct object of a negative
# imperative of "to call" ("कॉल मत करो", "दोबारा फ़ोन ना करें", "मत करना कॉल",
# "कॉल करना बंद करो", "आपका कॉल नहीं चाहिए"). Only particles, adverbs and
# pronouns may stand between the object and the prohibition: "फोन कट मत करो"
# and "कॉल मत काटो" (do not hang up), "call transfer मत करो", "फोन पर मत
# करो" and a statement about the past ("कॉल नहीं आया") are not this request.
# "Stop bothering me" without the word call is left to each bot's own flow.
# A word character of either script. The Devanagari range leaves out the danda
# (U+0964 / U+0965): "करो।" ends a word, it does not continue one.
_W = r"[\wऀ-ॣ०-ॿ']"
# "फ़ोन" is written with a combining nukta or as the single letter U+095E.
_DNC_OBJ = r"(?:calls?|phone|phon|fone|kaal|कॉल(?:्स)?|काल|कौल|फ(?:\u093c)?ोन|\u095eोन)"
_DNC_AGAIN = (
    r"(?:dobara|dubara|doobara|(?:ph|f)ir(?:\s*se)?|aage(?:\s*se)?|kabhi(?:\s+bhi)?|"
    r"दोबारा|दुबारा|दूबारा|फ(?:\u093c)?िर(?:\s*से)?|आगे(?:\s*से)?|कभी(?:\s+भी)?)"
)
_DNC_GAP = (
    r"(?:hi|bhi|to|toh|ab|dobara|dubara|doobara|phir(?:\s*se)?|fir(?:\s*se)?|firse|kabhi(?:\s+bhi)?|"
    r"aage(?:\s*se)?|wapas|vapas|mujhe|mujhko|mere\s*ko|hume|humein|hamein|humko|aap(?:\s*log)?|yahan|yaha|"
    r"idhar|baar\s*baar|bar\s*bar|please|plz|"
    r"ही|भी|तो|अब|दोबारा|दुबारा|फिर(?:\s*से)?|कभी(?:\s+भी)?|आगे(?:\s*से)?|वापस|मुझे|मुझको|मेरे\s*को|हमें|"
    r"हमको|आप(?:\s*लोग)?|यहाँ|यहां|इधर|बार[\s-]*बार|प्लीज़|प्लीज|कृपया)"
)
# "मत" only ever forbids. "ना / न" also negates a statement ("कॉल ना करे तो…",
# "कॉल ना करना पड़े"), so it gets a narrower set of verb forms below.
_DNC_NOT = r"(?:mat|मत)"
_DNC_NA = r"(?:na|naa|ना|न)"
_DNC_NAHI = r"(?:nahi|nahin|nhi|नहीं|नही)"
# After "mat / na" the infinitive is an imperative too ("मत करना"); after
# "nahi" only an unmistakable imperative counts ("कॉल नहीं करना है" is not one).
_DNC_DO = (
    r"(?:kar(?:o|na|ein|en|e|iye|ie|iyega|iyo)|kijiye(?:ga)?|kijie|keejiye|lagan?a|lagao|lagaiye|milan?a|milao|"
    r"kiya\W+karo|करो|करना|करें|करे|करिए(?:गा)?|करिये(?:गा)?|करियो|कीजिए(?:गा)?|कीजिये(?:गा)?|लगाना|लगाओ|"
    r"लगाइए|मिलाना|मिलाओ|किया\W+करो)"
)
_DNC_DO_STRICT = (
    r"(?:karo|kariye(?:ga)?|karie|kijiye(?:ga)?|kijie|keejiye|karein|karen|kariyo|"
    r"करो|करिए(?:गा)?|करिये(?:गा)?|कीजिए(?:गा)?|कीजिये(?:गा)?|करें|करियो)"
)
_DNC_FORBID = rf"(?:{_DNC_NOT}\W*{_DNC_DO}|{_DNC_NAHI}\W*{_DNC_DO_STRICT})"
# After "ना / न": an unmistakable request form, or the infinitive. Not "करे"
# (third person: "वो कॉल ना करे तो…"; DEMO-like production text 2026-11-26).
_DNC_FORBID_WEAK = rf"{_DNC_NA}\W*(?:{_DNC_DO_STRICT}|karna|करना)"
# An infinitive followed by an auxiliary states something ("कॉल ना करना पड़े"),
# and a verb followed by "तो" is the condition of another clause.
_DNC_NOT_AUX = (
    # "पड़" is written with a combining nukta or as the single letter U+095C.
    r"(?!\W+(?:pad\w*|hai|tha|thi|hoga|chahiye|chaiye|प(?:ड\u093c?|\u095c)[\wऀ-ॿ]*|है|था|थी|होगा|चाहिए|चाहिये)"
    rf"(?!{_W}))"
)
_DNC_NOT_CONDITION = rf"(?!\W+(?:to|toh|तो)(?!{_W}))"
# "phone mat kar" uses the bare imperative. In "kar diya tha" the auxiliary
# follows "diya", so the guard immediately after "kar" cannot see it.
_DNC_MAT_DO = (
    rf"{_DNC_NOT}\s*(?:{_DNC_DO}|(?:kar|कर)(?!\W+(?:diya|दिया)(?!{_W})))"
    rf"(?!{_W}){_DNC_NOT_AUX}{_DNC_NOT_CONDITION}"
)
# What makes the object part of another phrase: "phone cut", "call transfer",
# "phone par", "call aaya", "phone number".
_DNC_COMPOUND = (
    r"(?:कट|काट[\wऀ-ॿ]*|cut|kat+|kaat\w*|ट्रांसफर|transfer|होल्ड|hold|बैक|back|रिसीव|receive|रिकॉर्ड[\wऀ-ॿ]*|"
    r"record\w*|डिस्कनेक्ट|disconnect|बंद|band|bandh|रख[\wऀ-ॿ]*|rakh\w*|पर|पे|par|pe|में|me|mein|से|se|का|की|के|"
    r"ka|ki|ke|नंबर|number|आया|आई|आए|aaya|aayi|aaye|उठा[\wऀ-ॿ]*|utha\w*|पिक|pick)"
)
_DNC_STOP = (
    r"(?:kar(?:o|iye|ie|ein|en|wa\w*)|kar\W+(?:do|de|dijiye|dijie)|kijiye|kijie|"
    r"कर(?:ो|िए|िये|ें|वा[\wऀ-ॿ]*)|कर\W+(?:दो|दे|दीजिए|दीजिये)|कीजिए|कीजिये|"
    r"ho(?:na|ne)?\W+(?:chahiye|chaiye)|हो(?:ना|ने)?\W+(?:चाहिए|चाहिये))"
)
_DNC_EXTRA = (
    # object (+ particles) + prohibition: "कॉल ही मत करो", "दोबारा फ़ोन मत करना"
    rf"(?<!{_W}){_DNC_OBJ}(?:\W+{_DNC_GAP}){{0,3}}\W+{_DNC_FORBID}(?!{_W}){_DNC_NOT_AUX}{_DNC_NOT_CONDITION}",
    # prohibition + object in the same clause: "मत करना कॉल"
    rf"(?<!{_W}){_DNC_FORBID}[\s,]+(?:{_DNC_GAP}[\s,]+){{0,2}}{_DNC_OBJ}(?!{_W})(?![\s,]+{_DNC_COMPOUND}(?!{_W}))",
    # "कॉल करना बंद करो", "कॉल आना बंद होना चाहिए", "कॉलिंग बंद कीजिए", "ये कॉल्स बंद करवाइए"
    rf"(?<!{_W})(?:{_DNC_OBJ}\W+(?:karna|aana|lagana|करना|आना|लगाना)|calling|कॉलिंग|calls|कॉल्स)\W+"
    rf"(?:band|bandh|बंद)\W*{_DNC_STOP}(?!{_W})",
    # "आपका कॉल नहीं चाहिए", "कोई कॉल नहीं आना चाहिए"
    rf"(?<!{_W}){_DNC_OBJ}(?:\W+(?:hi|bhi|ab|ही|भी|अब))?\W+(?:{_DNC_NAHI}|mat|मत)\W*"
    rf"(?:(?:aan[aie]|आन[ाीे])\W+)?(?:chahiye|chaiye|चाहिए|चाहिये)(?!{_W})",
)
# The same two shapes with "ना / न": "दोबारा फ़ोन ना करें", "ना करें फोन". They
# count only in a short utterance or beside one of _DNC_WEAK_SUPPORT (the
# router applies that), because the words also occur inside longer statements.
_DNC_WEAK = (
    rf"(?<!{_W}){_DNC_OBJ}(?:\W+{_DNC_GAP}){{0,3}}\W+{_DNC_FORBID_WEAK}(?!{_W}){_DNC_NOT_AUX}{_DNC_NOT_CONDITION}",
    rf"(?<!{_W}){_DNC_FORBID_WEAK}[\s,]+(?:{_DNC_GAP}[\s,]+){{0,2}}{_DNC_OBJ}(?!{_W})(?![\s,]+{_DNC_COMPOUND}(?!{_W}))",
)
# What makes such a sentence a request to the caller of THIS call: "again /
# ever / from now on", "me / us", "please".
_DNC_WEAK_SUPPORT = (
    rf"(?<!{_W})(?:dobara|dubara|doobara|phir\s*se|fir\s*se|firse|kabhi|aage\s*se|aaj\s+ke\s+baad|hamesha|ab|"
    r"baar\s*baar|bar\s*bar|mujhe|mujhko|mere\s*ko|hume|humein|hamein|humko|please|plz|request|"
    r"दोबारा|दुबारा|फिर\s*से|कभी|आगे\s*से|आज\s+के\s+बाद|हमेशा|अब|बार[\s-]*बार|मुझे|मुझको|मेरे\s*को|हमें|हमको|"
    rf"प्लीज़|प्लीज|कृपया|रिक्वेस्ट)(?!{_W})",
)
# "Don't call me NOW" asks for another time; it revokes nothing — unless the
# caller also says never / again ("अभी के बाद दोबारा कॉल मत करना").
_DNC_NOT_NOW = (
    rf"(?<!{_W})(?:abhi|filhal|is\s+(?:time|samay|waqt|wakt)|thodi\s+der|baad\s+(?:me|mein|main)|shaam|subah|dopahar|"
    r"raat\s+(?:ko|me|mein)|kal|ghante|minute|aaj(?!\s+ke\s+baad)|later|busy|meeting|"
    r"अभी|फिलहाल|इस\s+(?:टाइम|समय|वक्त|वक़्त)|थोड़ी\s+देर|बाद\s+में|शाम|सुबह|दोपहर|रात\s+(?:को|में)|कल|घंटे|मिनट|"
    rf"आज(?!\s+के\s+बाद)|बिज़ी|बिजी|व्यस्त|मीटिंग)(?!{_W})",
)
_DNC_PERMANENT = (
    # "never / again", and "from now / today / tomorrow ON" ("अभी से", "कल से")
    rf"(?<!{_W})(?:dobara|dubara|doobara|kabhi|aage\s*se|aaj\s+ke\s+baad|hamesha|(?:abhi|aaj|kal|ab)\s*se|"
    rf"दोबारा|दुबारा|कभी|आगे\s*से|आज\s+के\s+बाद|हमेशा|(?:अभी|आज|कल|अब)\s*से)(?!{_W})",
)

# Hang-up requests. Match the NFC spelling of फ़ोन at the transcript boundary.
# "line", "number" and "connection" can refer to a service the caller owns.
_HU_OBJECT = r"(?:phone|phon|fone|call|kaal|फ(?:\u093c)?ोन|कॉल|काल)"
_HU_YOU = r"(?:aap|tum|आप|तुम)"
_HU_GAP = rf"(?:[\s,]+(?:ko|ab|abhi|neeche|niche|को|अब|अभी|नीचे|{_HU_YOU})){{0,3}}[\s,]+"
_HU_PHONE = rf"{_HU_OBJECT}{_HU_GAP}"
# Only conversational lead-ins and tags can surround a clipped request.
_HU_BEGIN = (
    r"^(?:(?:haan?|han|ji|jee|achha|accha|theek\s+hai|thik\s+hai|chalo?|chaliye|bas|are|aur|"
    r"ab|abhi|ok|okay|please|nahin?|हाँ|हां|जी|अच्छा|ठीक\s+है|चलो?|चलिए|बस|अरे|और|अब|अभी|ओके|प्लीज़?|नहीं)[\s,]+)*"
)
_HU_FINISH = (
    r"(?:[\s,]+(?:ab|naa?|please|ji|jee|bhai(?:ya)?|yaar|sir|guru|boss|madam|ma['’]am|bro|dost|"
    r"अब|ना|न|प्लीज़?|जी|भाई|यार|सर|भैया|मैडम|बॉस|दोस्त))*[.!?।…]*$"
)
# "phone kaat dena" can be a command. "phone kaat dena sahi nahi hai" is a statement.
_HU_CLAUSE_END = rf"(?={_HU_FINISH}|[.,!?।])"

_HU_CUT = r"(?:kaat|katt?|cut|काट|कट)"
_HU_KEEP = r"(?:rakh|रख)"
_HU_CLOSE = r"(?:bandh?|khat[ae]?m|बंद|बन्द|ख(?:\u093c)?त्?म)"
_HU_DISCONNECT = r"(?:disconnect|डिस्?कनेक्ट)"
_HU_KAR = r"(?:kar|kr|कर)"
# "kaat lo" can authorise a deduction and "phone rakh lo" can mean keep the handset.
_HU_LIGHT = (
    r"(?:do|de|dein|den|dijiye(?:ga)?|dijie|deejiye|दो|दे|दें|दीजिए(?:गा)?|दीजिये(?:गा)?|"
    rf"(?:dena|देना){_HU_CLAUSE_END})"
)
_HU_DO = (
    rf"(?:{_HU_KAR}\s*{_HU_LIGHT}|ka?ro|kar(?:ein|en|iye(?:ga)?|ie)|kijiye(?:ga)?|kijie|keejiye|"
    rf"करो|करें|करिए(?:गा)?|करिये(?:गा)?|कीजिए(?:गा)?|कीजिये(?:गा)?|(?:karna|करना){_HU_CLAUSE_END})"
)
_HU_CUT_COMMAND = (
    rf"(?:{_HU_CUT}\s*(?:{_HU_DO}|{_HU_LIGHT})|(?:kaat|katt?)(?:o|iye|ie|ein|en)|काटो|काटिए|काटिये|काटें)"
)
_HU_KEEP_COMMAND = (
    rf"(?:{_HU_KEEP}\s*{_HU_LIGHT}|rakh(?:o|iye(?:ga)?|ie|ein|en)|रखो|रखिए(?:गा)?|रखिये(?:गा)?|रखें)"
)
_HU_CUT_KEEP = rf"(?:{_HU_CUT_COMMAND}|{_HU_KEEP_COMMAND})"
_HU_COMMAND = rf"(?:{_HU_CUT_KEEP}|(?:{_HU_CLOSE}|{_HU_DISCONNECT})\s*{_HU_DO})"
# "फोन काट देना चाहिए था" and "call cut kar do to..." continue the thought.
_HU_END = (
    rf"(?!{_W})(?![\s,]+(?:toh?|hai|hain|tha|thi|the|hoga|chahiye|chaiye|pad\w*|"
    rf"तो|है|हैं|था|थी|थे|होगा|चाहिए|चाहिये|पड़?{_W}*)(?!{_W}))"
)

_HU_BARE = rf"(?:{_HU_CUT}|{_HU_KEEP}|{_HU_DISCONNECT})"
_HU_CLIPPED = rf"(?:{_HU_BARE}|(?:{_HU_CUT}|{_HU_CLOSE}|{_HU_DISCONNECT})\s*{_HU_KAR})"
_HU_I = r"(?:main|mai|mein|मैं)"
_HU_AM = r"(?:hoon|hun|hu|हूँ|हूं|हु)"
_HU_PRESENT = rf"(?:rah[ai]|det[ai]|रह[ाी]|देत[ाी])\s+{_HU_AM}"
_HU_CUT_ACT = rf"(?:kaat|काट|{_HU_CUT}\s*{_HU_KAR})\s+{_HU_PRESENT}"
_HU_KEEP_ACT = rf"{_HU_KEEP}(?:\s+{_HU_PRESENT}|(?:ta|ti|ता|ती)\s+{_HU_AM})"
_HU_ACT = rf"(?:{_HU_CUT_ACT}|{_HU_KEEP_ACT})"
_HU_CUT_ASK = rf"{_HU_CUT}\s*(?:karu|karun|karoon|करूँ|करूं)"
_HU_KEEP_ASK = rf"{_HU_KEEP}(?:un?|oon|ू[ँं]|\s+(?:dun?|doon|दू[ँं]))"
_HU_CAN = r"(?:sakt[ei]|सकत[ेी])\s+(?:hain|hai|ho|हैं|है|हो)"
_HU_LEAVE = rf"(?:{_HU_KEEP}|{_HU_CUT}(?:\s*{_HU_KAR})?)\s+{_HU_CAN}"
_HU_SPEECH = r"(?:(?:bol|keh|kah)(?:t?[aei])?|(?:बोल|कह)(?:त?[ाीे])?)"

# Attach the negation to the verb. An answer before the object ("नहीं, फोन
# काट दो") and a tag after a complete command ("रखो ना") are both allowed.
_HU_NAHI = r"(?:nahin?|nhi|नहीं|नही)"
_HU_NA = r"(?:naa?|ना|न)"
_HU_VERB = rf"(?:{_HU_COMMAND}|{_HU_BARE}|{_HU_CLOSE}|kaatna|katna|rakhna|काटना|रखना)"
_HU_NEGATION = (
    # "फोन मत काटो", "na phone rakho"
    rf"(?<!{_W})(?:mat|मत|{_HU_NA})\s+(?:{_HU_PHONE})?{_HU_VERB}(?!{_W})",
    # "फोन नहीं काटो" and "nahi cut karo". A comma separates the answer in "नहीं, कट करो".
    rf"(?<!{_W}){_HU_NAHI}\s+{_HU_VERB}(?!{_W})",
    # "काटना मत", "cut nahi karna", "phone rakho mat"
    rf"(?<!{_W}){_HU_VERB}\s+(?:mat|मत|{_HU_NAHI})(?!{_W})",
    # "phone cut na karo"
    rf"(?<!{_W})(?:{_HU_BARE}|{_HU_CLOSE})\s+{_HU_NA}\s+{_HU_DO}(?!{_W})",
)
_HU_PATTERNS = (
    # "कॉल को कट कर दो", "phone rakhiye", "फोन बंद कर दीजिए"
    rf"(?<!{_W}){_HU_PHONE}{_HU_COMMAND}{_HU_END}",
    # "काट दो ना फोन", "rakh do phone". The object must not begin "phone ke paas".
    rf"(?<!{_W}){_HU_CUT_KEEP}(?:\s+{_HU_NA})?\s+{_HU_OBJECT}{_HU_END}{_HU_CLAUSE_END}",
    # "कट करो भाई", "disconnect karo"
    rf"{_HU_BEGIN}(?:{_HU_CUT_COMMAND}|{_HU_DISCONNECT}\s*{_HU_DO}){_HU_FINISH}",
    # "bas ab band karo"
    rf"{_HU_BEGIN}(?:bas|बस){_HU_GAP}{_HU_CLOSE}\s*{_HU_DO}{_HU_FINISH}",
    # "चल फोन रख", "phone band kar", "call cut" (never a prefix of "call cut cheyyalle")
    rf"{_HU_BEGIN}{_HU_PHONE}{_HU_CLIPPED}{_HU_FINISH}",
    # "फोन रख देता हूँ", "main call cut kar raha hoon"
    rf"(?<!{_W}){_HU_PHONE}{_HU_ACT}{_HU_END}",
    # "काट रही हूँ", "main cut kar raha hoon"
    rf"{_HU_BEGIN}(?:{_HU_I}\s+)?{_HU_CUT_ACT}{_HU_FINISH}",
    # "cut karu", "फोन कट करूँ?" (the entire reply)
    rf"{_HU_BEGIN}(?:{_HU_I}\s+)?(?:{_HU_PHONE})?{_HU_CUT_ASK}{_HU_FINISH}",
    # "फोन रख दूँ?", "phone rakhu?" require the phone object.
    rf"{_HU_BEGIN}(?:{_HU_I}\s+)?{_HU_PHONE}{_HU_KEEP_ASK}{_HU_FINISH}",
    # "ठीक है, रखता हूँ" / "चलो रखती हूँ" as the whole turn or its last words.
    r"(?:^|[।.,!]|\b(?:theek\s+hai|accha|achha|chalo|chaliye|ok|okay|bas|phir)\b|ठीक\s+है|अच्छा|चलो|चलिए|ओके|बस|फिर)"
    r"\W*(?:(?:main|mai|mein|मैं|अब|ab)\W+)?(?:rakh(?:ta|ti|te)\W+(?:hoon|hun|hu|hain)|रख(?:ता|ती|ते)\W+(?:हूँ|हूं|हु|हैं))\W*$",
    # "आप फोन रख सकते हैं", "tum phone kaat sakti ho"
    rf"(?<!{_W})(?:{_HU_YOU}\s+{_HU_PHONE}|{_HU_PHONE}{_HU_YOU}\s+){_HU_LEAVE}{_HU_END}",
    # "फोन रख सकते हो" as the whole reply, without a third-party subject.
    rf"{_HU_BEGIN}{_HU_PHONE}{_HU_LEAVE}{_HU_FINISH}",
)

_EMERGENCY_WEAK = (
    rf"(?<!{_W})(?:pulis|pulees|पुलिस)(?!{_W})",
    rf"(?<!{_W})(?:mar|मर)\s+(?:raha|rahi|rahe|रहा|रही|रहे)(?!{_W})",
)
# Shared request endings in "bula do", "bhej dijiye", "phone laga dein".
_EMERGENCY_REQUEST_END = (
    r"(?:do|de|den|dein|dena|dijiye|dijie|deejiye|lo|lein|lijiye|"
    r"दो|दे|दें|देना|दीजिए|दीजिये|लो|लें|लीजिए|लीजिये)"
)
_EMERGENCY_WEAK_SUPPORT = (
    rf"(?<!{_W})(?:bulaao|bulao|bulaiye|bulaaiye|bulaie|bulaein|bulaen|bulayen|bulayein|"
    r"bhejo|bhejiye|bhejie|bhejein|bhejen|बुलाओ|बुलाइए|बुलाइये|बुलाएँ|बुलाएं|बुलायें|"
    r"भेजो|भेजिए|भेजिये|भेजें|"
    rf"(?:bula|bulaa|bhej|बुला|भेज)\s*{_EMERGENCY_REQUEST_END})(?!{_W})",
    rf"(?<!{_W})(?:chahiye|chahie|chaiye|madad|madat|bachao|bachaao|jaldi|turant|"
    rf"चाहिए|चाहिये|मदद|बचाओ|जल्दी|तुरंत|तुरन्त|हेल्प)(?!{_W})",
    rf"(?<!{_W}){_DNC_OBJ}\s+(?:karo|karna|karen|karein|kariye|karie|kijiye|kijie|keejiye|"
    r"lagao|lagaao|lagana|lagaiye|lagaie|lagaein|lagaen|lagayen|lagayein|"
    r"करो|करना|करें|करिए|करिये|कीजिए|कीजिये|लगाओ|लगाना|लगाइए|लगाइये|लगाएं|लगाएँ|लगायें|"
    rf"(?:kar|laga|कर|लगा)(?:\s*{_EMERGENCY_REQUEST_END})?)(?!{_W})",
)

PACK = LanguagePack(
    code='hi',
    negative_number_words=frozenset({"माइनस", "मायनस", "ऋण", "ऋणात्मक", "minus", "negative"}),
    negation_words=frozenset({"नहीं", "नही", "मत", "न", "ना", "बिना", "nahi", "nahin", "nhi", "nai", "mat", "na", "bina", "मना", "मनाही", "वर्जित", "निषेध", "mana", "manaa", "manahi", "varjit", "nishedh"}),
    unsure_phrases=(r"(?:mujhe\s+|hame\s+)?(?:pata|maloom|malum|maalum)\s+(?:hi\s+)?(?:nahi|nahin|nhi)(?:\s+hai)?", r"(?:nahi|nahin|nhi)\s+(?:pata|maloom|malum)", r"(?:मुझे\s+|हमें\s+)?(?:पता|मालूम)\s+(?:ही\s+)?(?:नहीं|नही)(?:\s+है)?", r"(?:नहीं|नही)\s+(?:पता|मालूम)", r"kya\s+pata", r"क्या\s+पता", r"yaad\s+(?:nahi|nahin)", r"याद\s+नहीं"),
    contrast_words=frozenset({"लेकिन", "मगर", "परंतु", "परन्तु", "किंतु", "किन्तु", "बट", "पर", "क्योंकि", "lekin", "magar", "parantu", "kintu", "par", "kyunki", "kyonki", "but"}),
    clause_opening_words=frozenset({"मुझे", "मैं", "मेरा", "मेरी", "मेरे", "मैंने", "हम", "हमें", "हमारा", "हमारी", "वो", "वह", "ये", "यह", "आप", "आपने", "अभी", "एक्चुअली", "अगर", "mujhe", "main", "mera", "meri", "mere", "maine", "hum", "hame", "humein", "hamara", "wo", "woh", "ye", "yeh", "aap", "aapne", "abhi", "agar"}),
    list_conjunctions=frozenset({"या", "और", "अथवा", "ya", "aur", "athva"}),
    alternative_words=frozenset({"या", "अथवा", "ya", "athva"}),
    label='Hindi / Hinglish (Devanagari + Roman, with the English glue words callers mix in)',
    letters='ऀ-ॿ',
    value_readback_request=(r"(?<![\wऀ-ॿ])(?:batao|bataye|bataiye|bata\s+(?:do|phir|sakt[ei])|(?:kya|kaunsa|kaun\s*sa)\b.{0,60}\b(?:note|likha|likhe)|dobara|phir\s+se|दोबारा|फिर\s+से|बताओ|बताइए|बता\s+(?:दो|सकते|सकती)|(?:क्या|कौन\s*सा).{0,60}(?:नोट|लिखा)|पुष्टि|कन्फर्म|रिपीट)(?![\wऀ-ॿ])",),
    value_readback_negation=(r"(?<![\wऀ-ॿ])(?:mat|मत)(?![\wऀ-ॿ])",),
    caller_value_reference=(r"(?<![\wऀ-ॿ])(?:mera|meri|mere|maine|aapne\b.{0,60}\b(?:note|likha|likhe)|मेरा|मेरी|मेरे|मैंने|आपने.{0,60}(?:नोट|लिखा))(?![\wऀ-ॿ])",),
    bare_yes=frozenset({
        "bilkul", "haan", "haanji", "han", "hanji", "jarur", "ji", "sahi", "theek", "thik", "zaroor",
        "जरूर", "ज़रूर", "जी", "ठीक", "पक्का", "बिलकुल", "बिल्कुल", "सही", "हा", "हाँ", "हाँजी", "हां", "हांजी",
        # the same yes in its other spellings and speech-to-text renderings
        "haa", "haaan", "hnji", "bilkool", "zarur", "jaroor", "jaroor", "avashya", "chalega",
        "ठिक", "जरुर", "ज़रुर", "अवश्य", "चलेगा", "हाँँ", "हांँ",
        # English yes words as Hindi speech-to-text writes them
        "यस", "येस", "यप", "ओके", "ओक", "श्योर", "शुअर", "करेक्ट", "राइट", "ऑलराइट", "डन",
    }),
    bare_no=frozenset({"nahi", "nahin", "नही", "नहीं", "ना", "नो", "nahee", "nahiin", "naa", "नहि", "नहीँ", "नोप"}),
    courtesy_words=frozenset({
        "sir", "sar", "saab", "sahab", "saheb", "sahib", "madam", "medam", "maidam", "mam", "maam", "ma'am",
        "mem", "maim", "didi", "bhaiya", "bhaiyya", "bhaisaab", "behen", "behenji", "uncle", "aunty",
        "please", "plz", "pls", "kripya",
        "सर", "साहब", "साब", "साहेब", "मैडम", "मेडम", "मैडेम", "मैम", "मेम", "मैंम", "मॅम", "दीदी", "भैया",
        "भइया", "भाईसाहब", "बहन", "बहनजी", "अंकल", "आंटी", "प्लीज़", "प्लीज", "कृपया",
    }),
    filler_words=frozenset({
        "ye", "yeh", "yah", "yahi", "yehi", "wahi", "vahi", "wohi",
        "ये", "यह", "यही", "येही", "वही", "वोही",
        "to", "toh", "hi", "तो", "ही",
    }),
    attention_words=frozenset({
        "hello", "helo", "hallo", "hullo", "halo", "hlo", "hey", "hi",
        "हेलो", "हैलो", "हलो", "हॅलो", "हल्लो", "हेल्लो", "हैल्लो", "हालो", "एलो", "अलो", "हाय",
        "namaste", "namaskar", "namashkar", "pranam", "नमस्ते", "नमस्कार", "प्रणाम",
        "suniye", "sunie", "suno", "sunna", "सुनिए", "सुनिये", "सुनो",
        "boliye", "bolie", "bolo", "bol", "बोलिए", "बोलिये", "बोलो", "बोल",
        "bataiye", "bataie", "batao", "बताइए", "बताइये", "बताओ",
        "kahiye", "kahie", "kaho", "कहिए", "कहिये", "कहो",
        "hmm", "hm", "hmmm", "hmmmm", "mm", "mhm", "हम्म", "हम्", "हम्म्म", "हम्मम", "हमम", "हूँ", "हूं", "हुं", "हुँ", "ऊँ", "उम्म",
    }),
    hello_words=frozenset({"हेलो", "हैलो", "हलो"}),
    greeting_words=frozenset({"नमस्ते", "नमस्कार"}),
    presence_words=frozenset({
        "sunai", "sunayi", "sun", "raha", "rahi", "rahe", "de", "deta", "deti", "aawaz", "awaz",
        "awaaz", "aa", "aata", "aati", "sunta", "sunti", "pa", "sakta", "sakti", "hoon", "hun", "hu",
        "boliye", "bolie", "bol", "bolo", "सुन", "सुनाई", "दे", "रहा", "रही", "रहे", "हूँ", "हूं",
        "आवाज़", "आवाज", "आ", "बोलिए", "बोलिये", "सकता", "सकती", "न", "ab", "abhi", "mujhe", "aapki",
        "aap", "main", "आपकी", "आप", "मुझे", "अब", "अभी",
        "theek", "thik", "ठीक", "ठिक", "ओके", "ओक",
    }),
    contact_words=frozenset({
        "hello", "helo", "hallo", "hullo", "halo", "hlo", "hey", "hi",
        "हेलो", "हैलो", "हलो", "हॅलो", "हल्लो", "हेल्लो", "हैल्लो", "हालो", "एलो", "अलो", "हाय",
        "suniye", "sunie", "suno", "sunna", "सुनिए", "सुनिये", "सुनो",
    }),
    directed_stop_words=frozenset({
        "ruko", "rukiye", "rukie", "रुको", "रुकिए", "रुकिये", "बस",
        "ruk", "bas", "रुक", "रुकें", "वेट", "स्टॉप", "स्टाप",
    }),
    directed_stop_companions=frozenset({
        "karo", "kijiye", "kariye", "jao", "jaiye", "ja", "na", "zara", "jara", "ek", "minute", "second",
        "करो", "कीजिए", "करिए", "करिये", "जाओ", "जाइए", "जाइये", "जा", "ना", "ज़रा", "जरा", "एक", "मिनट", "सेकंड",
    }),
    thanks_words=frozenset({
        "dhanyavaad", "dhanyawad", "dhanyavad", "dhanyabad", "shukriya", "shukria", "meherbani",
        "धन्यवाद", "धन्यवाद्", "शुक्रिया", "मेहरबानी",
        "थैंक्स", "थैंक्यू", "थैंकयू", "थैंक्यु", "थैंकू", "वेलकम",
    }),
    farewell_words=frozenset({
        "alvida", "tata", "अलविदा", "टाटा", "बाय", "बाई", "गुडबाय",
    }),
    copula_words=frozenset({"hai", "hain", "है", "हैं"}),
    polite_words=frozenset({"ji", "jee", "जी"}),
    closing_extra_words=frozenset({
        "accha", "acha", "achha", "achcha", "अच्छा", "ओके", "bas", "बस",
        "theek", "thik", "ठीक", "hai", "है", "phir", "फिर", "milte", "मिलते", "hain", "हैं",
        "aapka", "आपका", "aapko", "आपको", "bhi", "भी", "din", "दिन", "shubh", "शुभ", "rahe", "रहे",
        "aap", "आप", "namaste", "नमस्ते", "नमस्कार", "namaskar",
        "jai", "जय", "hind", "हिंद", "ram", "राम", "shri", "श्री", "krishna", "कृष्ण", "radhe", "राधे",
    }),
    reaction_phrases=(
        (r"गुड\s*(?:मॉर्निंग|मार्निंग|इवनिंग|ईवनिंग|आफ्टरनून)", "namaste"),
        (r"थैंक\s*(?:यू|यु|ऊ)(?:\s+(?:सो|वेरी)\s+मच)?|बहुत[\s-]*बहुत\s+(?=धन्यवाद|शुक्रिया)|बहुत\s+(?=धन्यवाद|शुक्रिया)", "thanks"),
        (r"गुड\s*(?:नाइट|डे|बाय)|बाय[\s-]*बाय|शुभ\s+रात्रि|फिर\s+मिलते\s+हैं|फिर\s+मिलेंगे", "bye"),
    ),
    intensifier_words=frozenset({"bilkul", "bilkool", "ekdam", "बिलकुल", "बिल्कुल", "एकदम"}),
    agreement_words=frozenset({
        "theek", "thik", "sahi", "chalega", "ठीक", "ठिक", "सही", "पक्का", "चलेगा",
        "ओके", "ओक", "करेक्ट", "राइट", "ऑलराइट", "डन",
    }),
    # "hmm" stays a FILLER here: it becomes a yes only as the whole reply to a
    # pending yes/no question (shared.orchestration.router.is_bare_hmm, used
    # by the router, the brain's fallback signal and yes/no ask resolution).
    fillers=frozenset({"ab", "are", "arre", "bas", "bhai", "bhi", "hai", "hi", "hmm", "tha", "tho", "to", "toh", "wo", "woh", "ye", "yeh", "अब", "अरे", "जी", "तो", "था", "बस", "भाई", "भी", "ये", "वो", "ही", "है"}),
    # "चलो ठीक है" is a yes: the lead-in adds nothing to the answer beside it.
    # Not a filler: "चलिए।" on its own is an answer the decision reads ("go
    # ahead"), never a hum to drop.
    lead_in_words=frozenset({"chalo", "chaliye", "chalie", "चलो", "चलिए", "चलिये"}),
    strip_fillers=frozenset({"are", "arre", "bhai", "tho", "to", "toh", "अरे", "जी", "तो", "भाई"}),
    generic_answer_tokens=frozenset({"accha", "acha", "achha", "han", "hmm", "ok ji", "okay ji", "sahi", "theek", "thik", "अच्छा", "ओके", "ठीक", "सही", "हम्म"}),
    canonical_yes=frozenset({"haan", "ji haan", "जी हाँ", "हाँ"}),
    canonical_no=frozenset({"nahi", "नहीं"}),
    stop_tokens=frozenset({"hai", "kar", "ko", "kya", "raha", "rahi", "se", "tha", "wo", "woh", "ye", "yeh", "कटती", "कटेगा", "कब", "काटी", "किस", "कैसे", "क्या", "क्यों", "गई", "गया", "जाता", "जाती", "दे", "मेरा", "मेरी", "मेरे", "रहा", "रही", "लिए", "सकता", "सकती", "सकते", "सभी", "है", "हैं", "होता", "होती", "होते"}),
    affirm_tokens=(
        r"""haan(?: ji)?""",
        r"""han ?ji""",
        r"""haanji""",
        r"""ji haan""",
        r"""ji""",
        r"""ok(?:ay)?(?: ji)?""",
        r"""theek(?: hai)?""",
        r"""thik(?: hai)?""",
        r"""bilkul""",
        r"""zaroor""",
        r"""jarur""",
        r"""sahi(?: hai)?""",
        # Roman spellings of अच्छा / पक्का / ज़रूर: heard as bare agreement on
        # live calls, previously signal-less and routed to a canned clarify.
        r"""accha""",
        r"""acha""",
        r"""achha""",
        r"""achcha""",
        r"""pakka""",
        r"""jaroor""",
        r"""हाँजी""",
        r"""हांजी""",
        r"""हाँ""",
        r"""हां""",
        r"""हा""",
        r"""हनां""",
        r"""जी(?: हाँ| हां)?""",
        r"""ठीक(?: है)?""",
        r"""बिल्कुल""",
        r"""ज़रूर""",
        r"""जरूर""",
        r"""सही(?: है)?""",
        r"""ओके(?: जी)?""",
        r"""अच्छा""",
    ),
    leading_affirm_tokens=(
        r"""haan""",
        r"""han""",
        r"""haanji""",
        r"""hanji""",
        r"""ji""",
        r"""theek""",
        r"""thik""",
        r"""bilkul""",
        r"""zaroor""",
        r"""jarur""",
        r"""हाँजी""",
        r"""हांजी""",
        r"""हाँ""",
        r"""हां""",
        r"""हा""",
        r"""हनां""",
        r"""जी""",
        r"""ठीक""",
        r"""बिल्कुल""",
        r"""ज़रूर""",
        r"""जरूर""",
        r"""सही""",
        r"""ओके""",
        r"""अच्छा""",
    ),
    # Devanagari listening hums; a filler, read as yes only as the whole
    # reply to a pending yes/no question (router.is_bare_hmm).
    hmm_forms=(
        r"""हम्म+""",
        r"""हम्+""",
    ),
    filler_only_tokens=frozenset({
        "aur", "matlab", "mtlb", "ok", "okay", "tho", "to", "toh",
        "ओके", "और", "तो", "मतलब",
    }),
    filler_only_openers=frozenset({
        "acha", "achha", "accha", "haa", "haan", "han", "अच्छा", "हा", "हाँ", "हां",
    }),
    function_words=frozenset({
        "aap", "aapka", "aapke", "aapki", "aapne", "aaya", "aayi", "apna", "apne", "aur", "baat", "bhi", "diya",
        "diye", "gaya", "gayi", "hain", "hota", "hua", "hui", "hum", "humne", "inka", "iska", "jo", "ka", "kab",
        "kahan", "kar", "karo", "kaun", "ke", "ki", "kiya", "ko", "koi", "kuch", "kya", "liya", "mai", "main",
        "maine", "mein", "mera", "mere", "meri", "mujhe", "na", "ne", "par", "pe", "raha", "rahe", "rahi", "sab",
        "se", "tha", "thi", "the", "unka", "unhone", "usko", "uska", "use", "wala", "wali", "wale", "ya",
        "अपना", "अपने", "आप", "आपका", "आपके", "आपकी", "आपने", "आया", "आयी", "आई", "इसका", "उनका", "उन्होंने",
        "उसका", "उसको", "उसे", "और", "कर", "करो", "का", "किया", "की", "कुछ", "के", "को", "कोई", "कौन", "क्या",
        "गया", "गई", "जो", "तो", "था", "थी", "थे", "दिया", "दिए", "ना", "ने", "पर", "पे", "बात", "भी", "मुझे",
        "में", "मेरा", "मेरी", "मेरे", "मैं", "मैंने", "या", "रहा", "रही", "रहे", "लिया", "वाला", "वाली", "वाले",
        "सब", "से", "हम", "हमने", "हुआ", "हुई", "है", "हैं", "हो", "हूँ", "हूं", "hoon", "hun", "hu",
        "bol", "bolo", "boliye", "bataiye", "बोल", "बोलो", "बोलिए", "बताइए",
    }),
    no_tokens=(
        r"""nahi""",
        r"""nahin""",
        r"""नहीं""",
        r"""नही""",
    ),
    courtesy_tails=(
        r"""dhanyavaad""",
        r"""dhanyawad""",
        r"""shukriya""",
        r"""धन्यवाद""",
        r"""शुक्रिया""",
    ),
    contradiction=(
        r"""\b(?:no|nope|not|nahi|nahin|nai|mat|never|don't|dont|can't|cannot|wrong|galat|bye|goodbye|alvida|rakhta|rakhti|rakho|baad mein|later)\b""",
        r"""(?<![\wऀ-ॿ])(?:नहीं|नही|मत|गलत|बाय|अलविदा|रखता|रखती|रखो|बाद में)""",
    ),
    question_markers=(
        r"""kya""",
        r"""kyu""",
        r"""kyun""",
        r"""kyon""",
        r"""kaise""",
        r"""kab""",
        r"""kitn[aei]""",
        r"""kaun""",
        r"""kahan""",
        r"""kis""",
        r"""batao""",
        r"""bataiye""",
        r"""क्या""",
        r"""क्यों""",
        r"""क्यूँ""",
        r"""क्यूं""",
        r"""कैसे""",
        r"""कब""",
        r"""कितन[ाीे]""",
        r"""कौन""",
        r"""कहाँ""",
        r"""कहां""",
        r"""किस""",
        r"""बताओ""",
        r"""बताइए""",
        r"""समझाओ""",
    ),
    clause_connectors=(
        r"""waise""",
        r"""vaise""",
        r"""aur""",
        r"""lekin""",
        r"""magar""",
        r"""phir""",
        r"""वैसे""",
        r"""और""",
        r"""लेकिन""",
        r"""मगर""",
        r"""फिर""",
    ),
    sentence_terminators=r"""।""",
    token_strip_extra=r"""।॥॰""",
    digits_restart=(
        r"""\b(start (again|over|afresh)|restart|from the (top|beginning)|that('s| was| is)? wrong|i said it wrong|wrong number|galat|galti|dobara|dubara|phir se|firse|fir se|clear (the )?(number|digits?|id|it)|scratch that)\b""",
        r"""फिर से""",
        r"""दोबारा""",
        r"""दुबारा""",
        r"""ग़लत""",
        r"""गलत""",
        r"""शुरू से""",
    ),
    digits_readback=(
        r"""\b(what ((did|have) you|do you have) (note|noted|got|written|captured|taken)( down| so far)?|read (it|that|the number) back|how many (digits?|numbers?)|kya note (kiya|kia)|kitne (ank|digits?|number))\b""",
        r"""क्या नोट किया""",
        r"""क्या लिखा""",
        r"""अब तक क्या""",
        r"""कितने अंक""",
    ),
    hangup_negation=_HU_NEGATION,
    hangup_report=(
        # "टेक्नीशियन ने फोन काट दिया"
        r"""(?:\bne\b|ने)\W+(?:[\wऀ-ॿ']+\W+){0,4}?(?:kaat|kat+|rakh|काट|कट|रख)\W*(?:diya|diye|di|dee|दिया|दिये|दिए|दी)(?![\wऀ-ॣ०-ॿ])""",
        # "phone rakh diya tha"
        r"""(?:kaat|kat+|rakh|काट|कट|रख)\W*(?:diya|diye|di|दिया|दिये|दिए|दी)\W+(?:tha|thi|the|था|थी|थे)(?![\wऀ-ॣ०-ॿ])""",
        # "कॉल कट गया था"
        r"""(?:kat+|कट)\W*(?:gaya|gayi|gaye|jata|jati|jate|गया|गई|गयी|गए|जाता|जाती|जाते)(?![\wऀ-ॣ०-ॿ])""",
        # "कॉल कट रहे हैं", "आवाज़ कट रही है", "फोन कट जा रहा था": the line keeps
        # dropping. ("मैं काट रहा हूँ" — I am hanging up — has the transitive
        # verb and is no report.)
        r"""(?:kat+|कट)\W*(?:(?:ja|जा)\W*)?(?:rah[aie]|रह[ाीे])\W+(?:hai|hain|he|tha|thi|the|है|हैं|था|थी|थे)(?![\wऀ-ॣ०-ॿ])""",
        # "वो बोल रहा था फोन रख दो", "agar aap phone kaat do" in the same sentence.
        rf"(?<!{_W})(?:agar|yadi|अगर|यदि|{_HU_SPEECH})(?!{_W})"
        rf"[^.!?।\n]*?(?<!{_W})(?:{_HU_COMMAND}|{_HU_LEAVE}|{_HU_ACT})(?!{_W})",
    ),
    hangup_patterns=_HU_PATTERNS,
    dnc_patterns=(
        # "aage se phone nahi karna" needs the call object for "nahi karna".
        rf"(?<!{_W}){_DNC_AGAIN}(?:\W+(?:se|से))?\W+{_DNC_OBJ}\W+"
        rf"(?:{_DNC_FORBID}|{_DNC_FORBID_WEAK}|{_DNC_NAHI}\W*(?:karna|करना))(?!{_W}){_DNC_NOT_AUX}{_DNC_NOT_CONDITION}",
        # "दोबारा मत कीजिए" is a prohibition even without a call object.
        rf"(?<!{_W}){_DNC_AGAIN}\W+(?:{_DNC_FORBID}|{_DNC_FORBID_WEAK})(?!{_W}){_DNC_NOT_AUX}{_DNC_NOT_CONDITION}",
        # "callमत करना" can arrive without a space. Also accept "मत करना कॉल".
        rf"(?<!{_W})(?:{_DNC_OBJ}\s*{_DNC_MAT_DO}|"
        rf"{_DNC_MAT_DO}\s+{_DNC_OBJ}(?!{_W})(?![\s,]+{_DNC_COMPOUND}(?!{_W})))",
    ),
    # The whole "stop calling me" category (built above, see _DNC_*).
    dnc_patterns_extra=_DNC_EXTRA,
    dnc_patterns_weak=_DNC_WEAK,
    dnc_weak_support=_DNC_WEAK_SUPPORT,
    dnc_not_now=_DNC_NOT_NOW,
    dnc_permanent=_DNC_PERMANENT,
    # Somebody else's words: "usne kaha dobara call mat karna". "maine kaha"
    # is the caller's own request and still counts.
    dnc_reported=(
        rf"(?<!{_W})(?:usne|usney|unhone|unhonne|wo|woh|vo|voh|kisi\s+ne|"
        rf"उसने|उन्होंने|वो|वह|किसी\s+ने)\W+(?:\w+\W+){{0,2}}?{_HU_SPEECH}(?!{_W})",
    ),
    emergency=(
        r"""accident (?:ho|हो)""",
        r"""khudkushi""",
        r"""आत्महत्या""",
        r"""एम्बुलेंस""",
        r"""इमरजेंसी""",
        r"""एक्सीडेंट""",
    ),
    emergency_weak=_EMERGENCY_WEAK,
    emergency_weak_support=_EMERGENCY_WEAK_SUPPORT,
    consent_refusal=(
        r"""record(?:ing)?\s*(?:mat|मत|band|बंद)\s*(?:kar|कर)?""",
        r"""रिकॉर्ड(?:िंग)?\s*(?:मत|बंद)""",
        r"""consent\s+(?:nahi|नहीं|withdraw)""",
    ),
    short_token_floor=2,
    language_names=frozenset({
        "hindi", "हिंदी", "हिन्दी", "హిందీ", "ಹಿಂದಿ", "ഹിന്ദി", "இந்தி", "ஹிந்தி", "હિન્દી", "હિંદી",
    }),
)
