"""Chat wording for the fixed fallback phrases, for live text channels.

``shared.orchestration.phrases`` words its fallbacks for a phone call
("this call", "please hold on", "say that again"). A person chatting on
WhatsApp reads them, so the phrases a text turn can send that mention the
call have chat counterparts here; every other phrase is used as it is.
This is a channel-owned table resolved with the shared locale rules
(``resolve_phrase``): English is the fallback for a language without a row.
"""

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
}


def chat_phrase(key: str, locale: str | None = None) -> str:
    """The fallback phrase ``key`` worded for a text chat."""
    if key in _CHAT_PHRASES:
        return resolve_phrase(_CHAT_PHRASES, key, locale)
    return canned(key, locale)
