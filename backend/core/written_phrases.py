"""Chat wording for the fixed fallback phrases, for live text channels.

``shared.orchestration.phrases`` words its fallbacks for a phone call
("this call", "please hold on", "say that again"). A person chatting on
WhatsApp reads them, so the phrases a text turn can send that mention the
call have chat counterparts here; every other phrase is used as it is.
This is a channel-owned table resolved with the shared locale rules
(``resolve_phrase``): English is the fallback for a language without a row.
"""

import re

from shared.orchestration.phrases import canned, resolve_phrase

_CHAT_PHRASES: dict[str, dict[str, str]] = {
    "hangup_ack": {
        "en": "Thank you for messaging us. Goodbye!",
        "hi": "मैसेज करने के लिए धन्यवाद। नमस्ते!",
        "ml": "ഞങ്ങൾക്ക് സന്ദേശം അയച്ചതിന് നന്ദി. വിട!",
        "ta": "எங்களுக்குச் செய்தி அனுப்பியதற்கு நன்றி. வணக்கம்!",
    },
    "dnc_ack": {
        "en": "Understood — we will not contact you again on this number.",
        "hi": "ठीक है — इस नंबर पर आपसे दोबारा संपर्क नहीं किया जाएगा।",
        "ml": "മനസ്സിലായി — ഈ നമ്പറിൽ ഞങ്ങൾ ഇനി നിങ്ങളെ ബന്ധപ്പെടില്ല.",
        "ta": "புரிந்தது — இந்த எண்ணில் நாங்கள் உங்களை மீண்டும் தொடர்பு கொள்ள மாட்டோம்.",
    },
    "safety": {
        "en": ("For your security, please never share card numbers, OTPs or "
               "passwords in this chat. How else can I help you?"),
        "hi": ("आपकी सुरक्षा के लिए, कृपया कार्ड नंबर, OTP या पासवर्ड इस चैट में "
               "कभी न भेजें। बताइए, और क्या मदद करूँ?"),
        "ml": ("നിങ്ങളുടെ സുരക്ഷയ്ക്കായി, ഈ ചാറ്റിൽ കാർഡ് നമ്പർ, OTP അല്ലെങ്കിൽ പാസ്‌വേഡ് "
               "ഒരിക്കലും അയയ്ക്കരുത്. മറ്റെന്തെങ്കിലും സഹായം വേണോ?"),
        "ta": ("உங்கள் பாதுகாப்பிற்காக, இந்த அரட்டையில் கார்டு எண், OTP அல்லது கடவுச்சொல்லை "
               "ஒருபோதும் அனுப்ப வேண்டாம். வேறு என்ன உதவி வேண்டும்?"),
    },
    "error": {
        "en": "Sorry, something went wrong on my end. Could you send that again?",
        "hi": "माफ़ कीजिए, कुछ गड़बड़ हो गई। कृपया दोबारा मैसेज भेजिए।",
        "ml": "ക്ഷമിക്കണം, എന്റെ ഭാഗത്ത് ഒരു പിശക് സംഭവിച്ചു. ദയവായി അത് വീണ്ടും അയയ്ക്കാമോ?",
        "ta": "மன்னிக்கவும், என் பக்கத்தில் ஏதோ தவறு நடந்தது. தயவுசெய்து மீண்டும் அனுப்ப முடியுமா?",
    },
    "handoff": {
        "en": "Understood — I have passed your request to our team.",
        "hi": "ठीक है — आपकी बात हमारी टीम तक पहुँचा दी गई है।",
        "ml": "മനസ്സിലായി — നിങ്ങളുടെ അഭ്യർത്ഥന ഞങ്ങളുടെ ടീമിന് കൈമാറിയിട്ടുണ്ട്.",
        "ta": "புரிந்தது — உங்கள் கோரிக்கையை எங்கள் குழுவிடம் தெரிவித்துவிட்டேன்.",
    },
    # A voice note, photo or sticker: the chat reads typed text only.
    "text_only": {
        "en": "Sorry, I can only read text messages right now. Please type your message.",
        "hi": ("माफ़ कीजिए, अभी सिर्फ़ टेक्स्ट मैसेज पढ़े जा सकते हैं। "
               "कृपया अपना मैसेज टाइप करके भेजिए।"),
        "ml": ("ക്ഷമിക്കണം, ഇപ്പോൾ ടെക്സ്റ്റ് സന്ദേശങ്ങൾ മാത്രമേ വായിക്കാൻ കഴിയൂ. "
               "ദയവായി നിങ്ങളുടെ സന്ദേശം ടൈപ്പ് ചെയ്ത് അയയ്ക്കുക."),
        "ta": ("மன்னிக்கவும், இப்போது உரைச் செய்திகளை மட்டுமே படிக்க முடியும். "
               "தயவுசெய்து உங்கள் செய்தியைத் தட்டச்சு செய்து அனுப்பவும்."),
    },
    # The person has not answered the bot's last message for a while: one
    # reminder, which points back to that message so a "yes" is not read as
    # the answer to a question the person has not seen again.
    "no_reply_reminder": {
        "en": "Are you still there? Whenever you are ready, just reply to my last message.",
        "hi": "क्या आप अभी भी चैट पर हैं? जब आप तैयार हों, मेरे पिछले मैसेज का जवाब भेज दीजिए।",
        "ml": ("നിങ്ങൾ ഇപ്പോഴും ചാറ്റിൽ ഉണ്ടോ? തയ്യാറാകുമ്പോൾ എന്റെ അവസാന "
               "സന്ദേശത്തിന് മറുപടി അയയ്ക്കുക."),
        "ta": ("நீங்கள் இன்னும் அரட்டையில் இருக்கிறீர்களா? தயாரானதும் என் கடைசி "
               "செய்திக்கு பதில் அனுப்புங்கள்."),
    },
    # Still no answer after the reminder: the chat is closed.
    "no_reply_close": {
        "en": ("We have not heard back from you, so I am closing this chat for now. "
               "You can message us here anytime to start again. Thank you!"),
        "hi": ("आपका जवाब नहीं मिला, इसलिए यह चैट अभी बंद की जा रही है। आप कभी भी "
               "यहाँ दोबारा मैसेज करके शुरू कर सकते हैं। धन्यवाद!"),
        "ml": ("നിങ്ങളിൽ നിന്ന് മറുപടി ലഭിക്കാത്തതിനാൽ ഈ ചാറ്റ് ഇപ്പോൾ അവസാനിപ്പിക്കുന്നു. "
               "വീണ്ടും തുടങ്ങാൻ എപ്പോൾ വേണമെങ്കിലും ഇവിടെ സന്ദേശം അയയ്ക്കാം. നന്ദി!"),
        "ta": ("உங்களிடமிருந்து பதில் வராததால் இந்த அரட்டையை இப்போது முடிக்கிறோம். "
               "மீண்டும் தொடங்க எப்போது வேண்டுமானாலும் இங்கே செய்தி அனுப்பலாம். நன்றி!"),
    },
}

# Hindi in Latin letters, for a person who types Hinglish: most people in
# India write Hindi on WhatsApp this way and should not get Devanagari back.
_ROMAN_HINDI: dict[str, str] = {
    "hangup_ack": "Message karne ke liye dhanyavaad. Namaste!",
    "dnc_ack": "Theek hai, is number par aapse dobara sampark nahi kiya jayega.",
    "safety": ("Aapki suraksha ke liye, card number, OTP ya password is chat mein "
               "kabhi na bhejiye. Bataiye, aur kya madad chahiye?"),
    "error": "Maaf kijiye, kuch gadbad ho gayi. Kripya dobara message bhejiye.",
    "handoff": "Theek hai, aapki baat hamari team tak pahuncha di gayi hai.",
    "text_only": "Maaf kijiye, abhi sirf text message padhe ja sakte hain. Kripya apna message type karke bhejiye.",
    "clarify": "Maaf kijiye, thoda aur bataiye ki aapko kya chahiye?",
    "kb_miss": "Maaf kijiye, iski jaankari abhi mere paas nahi hai.",
    "no_reply_reminder": ("Kya aap abhi bhi chat par hain? Jab aap ready hon, mere pichhle "
                          "message ka jawab bhej dijiye."),
    "no_reply_close": ("Aapka jawab nahi mila, isliye yeh chat abhi band ki ja rahi hai. "
                       "Aap kabhi bhi yahan dobara message karke shuru kar sakte hain. Dhanyavaad!"),
}

_DEVANAGARI_RE = re.compile(r"[\u0900-\u097F]")
_LATIN_RE = re.compile(r"[A-Za-z]")


def writes_in_latin(text: str | None) -> bool:
    """Whether a message is typed in Latin letters (no Devanagari)."""
    return bool(text) and bool(_LATIN_RE.search(text)) and not _DEVANAGARI_RE.search(text)


def chat_phrase(key: str, locale: str | None = None, *, latin: bool = False) -> str:
    """The fallback phrase ``key`` worded for a text chat.

    ``latin``: the person types in Latin letters, so a Hindi phrase is sent
    in Roman Hinglish when one exists.
    """
    if latin and (locale or "").split("-")[0].lower() == "hi" and key in _ROMAN_HINDI:
        return _ROMAN_HINDI[key]
    if key in _CHAT_PHRASES:
        return resolve_phrase(_CHAT_PHRASES, key, locale)
    return canned(key, locale)
