"""Candidate configuration for the cloned LOCAL Pristyn bot (bot_d207e4421a55).

Pure data + one builder. Nothing here talks to a database or an API.
"""
from __future__ import annotations
import copy
import json
import sys
from pathlib import Path

GREETING = {
    "hi-IN": "Hello, main Pristyn Care se bol raha hoon. Kaise hain aap?",
    "en-IN": "Hello, I'm calling from Pristyn Care. How are you?",
}

TRANSFER_HI = "आपको आपके शहर के क्लिनिक से अभी जोड़ रहा हूँ, कृपया लाइन पर बने रहिए।"
TRANSFER_EN = "I'm connecting you to the clinic in your city now, please stay on the line."
INTEREST_HI = "तो क्या आप डॉक्टर से फ्री कंसल्टेशन के लिए बात करना चाहेंगे?"
INTEREST_EN = "So, would you like to speak to the doctor for a free consultation?"

SYSTEM_PROMPT = (Path(__file__).parent / "system_prompt.txt").read_text(encoding="utf-8").strip()

# From workflow v21 of this bot (the edges of the old city hub): what a
# refusal, a call-back request and a request for a person sound like. They are
# read when the decision model gives no answer, and they decide which label of
# the decision model an edge answers to. Left out on purpose: every wording
# with "ilaaj"/"इलाज". The runtime reads that word as a hardship, so a yes edge
# holding "ilaaj karwana" answered the hardship label too, and a money worry
# with no other word in it would have been transferred.
NOT_INTERESTED_WORDS = "/".join([
    "maine enquiry nahi ki", "mujhe interest nahi hai", "interest nahi", "nahi chahiye",
    "mujhe nahi chahiye", "galat number", "kisi aur ka number", "abhi nahi", "call na karein",
    "remove my number", "not interested", "wrong number", "मैंने एन्क्वायरी नहीं की",
    "मुझे इंटरेस्ट नहीं है", "नहीं चाहिए", "गलत नंबर", "कॉल न करें", "nahi dekh raha", "nahi dekh rahi",
    "nahi dekh rahe", "dekh nahi raha", "dekh nahi rahi", "dekh nahi rahe", "nahi le raha", "nahi le rahi",
    "nahi le rahe", "le nahi raha", "le nahi rahi", "nahi lena", "nahi karwana", "nahi karana",
    "treatment nahi chahiye", "zarurat nahi", "jarurat nahi",
    "koi zarurat nahi", "kuch nahi chahiye", "नहीं देख रहा", "नहीं देख रही", "नहीं देख रहे",
    "देख नहीं रहा", "देख नहीं रही", "देख नहीं रहे", "नहीं ले रहा", "नहीं ले रही", "नहीं ले रहे",
    "ले नहीं रहा", "ले नहीं रही", "नहीं लेना", "नहीं करवाना", "नहीं कराना", "ट्रीटमेंट नहीं चाहिए",
    "ज़रूरत नहीं", "जरूरत नहीं", "कोई ज़रूरत नहीं", "कुछ नहीं चाहिए", "अभी नहीं",
    "बात नहीं करनी", "बात नहीं करना", "नहीं करनी", "नहीं करना", "baat nahi karni", "baat nahi karna",
    "nahi karni", "nahi karna", "not looking", "don't want", "do not want", "no need", "no thanks",
    "इंटरेस्ट नहीं", "इंटरेस्टेड नहीं", "interested nahi", "एन्क्वायरी नहीं की", "इन्क्वायरी नहीं",
    "इंक्वायरी नहीं", "enquiry nahi", "inquiry nahi", "काम हो गया", "हो गया अपना काम", "हो गया मेरा काम",
    "ट्रीटमेंट हो गया", "ऑपरेशन हो गया", "करवा लिया", "करा लिया", "ठीक हो गया",
    "सही हो गया", "kaam ho gaya", "treatment ho gaya",
    "operation ho gaya", "karwa liya", "kara liya", "theek ho gaya", "thik ho gaya", "सॉर्ट आउट हो गया",
    "सॉल्व हो गया", "सॉर्ट हो गया", "प्रॉब्लम खत्म", "sort out ho gaya", "solve ho gaya", "sorted out",
    "got treated", "already treated", "नंबर हटा", "नाम हटा", "नाम निकाल", "नंबर निकाल", "number hata",
    "naam hata", "फोन मत कर", "फ़ोन मत कर", "कॉल मत कर", "phone mat kar", "call mat kar",
])

CALLBACK_WORDS = "/".join([
    "call back", "call me later", "baad mein call karo", "baad mein", "busy", "meeting", "kal call karna",
    "shaam ko call karna", "time chahiye", "बाद में", "व्यस्त", "मीटिंग", "कल कॉल करना", "शाम को कॉल करना",
    "समय चाहिए", "अभी फ्री नहीं", "अभी टाइम नहीं", "अभी समय नहीं", "अभी बात नहीं कर सकता",
    "अभी बात नहीं कर सकती", "अभी बात नहीं हो सकती", "abhi free nahi", "abhi time nahi",
    "abhi baat nahi kar sakta", "abhi baat nahi kar sakti", "abhi baat nahi ho sakti",
])

AGENT_WORDS = "/".join([
    "agent", "customer care", "supervisor", "manager", "human", "representative", "insaan se", "aadmi se",
    "एजेंट", "कस्टमर केयर", "इंसान से", "आदमी से", "सुपरवाइज़र", "मैनेजर",
])

# The two closings of workflow v21 that stay as they were.
END_POLITE = {
    "x": 300,
    "y": 170,
    "id": "n_end_polite",
    "kind": "end",
    "label": "End (not interested)",
    "config": {
        "text": "जी, कोई बात नहीं। अपना समय देने के लिए धन्यवाद। जब भी ज़रूरत हो, आप हमें कॉल कर सकते हैं। अपना ख़याल रखिए!",
        "responseMode": "fixed",
        "textByLanguage": {
            "en": "No problem at all. Thank you for your time. Whenever you need us, you can call us. Take care!",
            "hi": "जी, कोई बात नहीं। अपना समय देने के लिए धन्यवाद। जब भी ज़रूरत हो, आप हमें कॉल कर सकते हैं। अपना ख़याल रखिए!"
        }
    }
}

END_CALLBACK = {
    "x": 820,
    "y": 170,
    "id": "n_end_callback",
    "kind": "end",
    "label": "End (patient asked for a callback)",
    "config": {
        "text": "जी, कोई बात नहीं। हम आपको बाद में कॉल कर लेंगे। अपना समय देने के लिए धन्यवाद!",
        "responseMode": "fixed",
        "textByLanguage": {
            "en": "No problem. We will call you back later. Thank you for your time!",
            "hi": "जी, कोई बात नहीं। हम आपको बाद में कॉल कर लेंगे। अपना समय देने के लिए धन्यवाद!"
        }
    }
}

# Replies to "Kaise hain aap?" that simply let the call go on. One token of
# each conversational signal is listed so that a reply the decision model
# labels that way (a question, "who is this?", a complaint) also goes on to
# the acknowledgement step instead of waiting at the greeting.
CONTINUE = "/".join([
    "haan", "haan ji", "ji haan", "ji", "hanji", "yes", "hello", "helo", "namaste", "namaskar",
    "boliye", "bataiye", "bolo", "batao", "kahiye",
    "theek hoon", "theek hun", "thik hoon", "thik hun", "main theek", "mai theek", "badhiya", "accha hoon",
    "acha hoon", "mast", "first class", "sab theek", "sab badhiya", "fine", "good", "i am fine", "i'm fine",
    "theek nahi", "thik nahi", "accha nahi", "acha nahi", "tabiyat", "tabiyat kharab", "not well",
    "aap kaise", "aap batao", "aap bataiye", "aap sunao",
    "हाँ", "हां", "जी", "हाँ जी", "जी हाँ", "हेलो", "हैलो", "नमस्ते", "नमस्कार", "बोलिए", "बताइए", "बोलो", "बताओ",
    "ठीक हूँ", "ठीक हूं", "मैं ठीक", "बढ़िया", "अच्छा हूँ", "अच्छा हूं", "सब ठीक", "ठीक नहीं", "अच्छा नहीं", "तबीयत",
    "आप कैसे", "आप बताइए", "आप सुनाइए",
    # one token per conversational signal (question / clarify / complaint)
    "kya", "kyun", "kahan se", "kaun", "kaun bol raha", "kisliye", "kis liye", "कौन", "क्यों", "किसलिए",
    "samajh nahi aaya", "समझ नहीं आया", "baar baar call kyun",
])

# A reply the decision model labels a hardship ("bimar hoon", a money worry)
# also goes on to the acknowledgement. It is an edge of its own, placed before
# the emergency edge: both support that label, the one whose words were said
# wins, and when neither was said the acknowledgement does. Kept inside
# CONTINUE, a longer everyday word ("theek nahi") outweighed "behosh" and the
# reason for the call was read out to someone describing an emergency.
UNWELL_WORDS = "bimar/beemar/बीमार/paise nahi hain/paise ki dikkat/abhi paise nahi/afford nahi/पैसे नहीं हैं"

REFUSAL_WORDS = "nahi/nahin/no/नहीं"

# Said in reply to the greeting, before the reason for the call was given:
# the patient already asks for the doctor / the consultation. "haan" is listed
# so that a reply the decision model labels a yes can take this edge when it
# also carries one of the phrases; a bare "haan" matches the earlier
# "continue" edge first and never transfers.
INTEREST_PHRASES = "/".join([
    "haan", "हाँ",
    "doctor se baat karni", "doctor se baat karna", "doctor se baat kara", "doctor se baat karwa",
    "doctor se milna", "consultation chahiye", "consultation leni", "consultation lena", "consultation book",
    "appointment chahiye", "appointment book", "appointment leni", "appointment lena",
    "treatment karwana", "treatment karana", "treatment chahiye", "operation karwana", "operation karana",
    "surgery karwani", "surgery karwana", 
    "clinic se baat kara", "clinic se baat karwa", "clinic se connect", "connect kar dijiye", "connect kar do",
    "baat karwa dijiye", "baat kara dijiye", "baat karwa do", "baat kara do",
    "kara do baat", "karwa do baat", "kara dijiye baat", "karwa dijiye baat", "करा दो बात", "करवा दो बात",
    "करा दीजिए बात", "करवा दीजिए बात",
    "डॉक्टर से बात करनी", "डॉक्टर से बात करना", "डॉक्टर से बात करा", "डॉक्टर से बात करवा", "डॉक्टर से मिलना",
    "कंसल्टेशन चाहिए", "कंसल्टेशन लेनी", "कंसल्टेशन लेना", "अपॉइंटमेंट चाहिए", "अपॉइंटमेंट लेनी", "अपॉइंटमेंट लेना",
    "ट्रीटमेंट करवाना", "ट्रीटमेंट कराना", "ट्रीटमेंट चाहिए", "ऑपरेशन करवाना", "ऑपरेशन कराना", "सर्जरी करवानी",
    "क्लिनिक से बात करा", "क्लिनिक से बात करवा", "बात करवा दीजिए",
    "बात करा दीजिए", "कनेक्ट कर दीजिए",
    "talk to the doctor", "talk to a doctor", "speak to the doctor", "speak to a doctor", "want a consultation",
    "want the consultation", "book a consultation", "book an appointment", "want the treatment",
    "connect me to the clinic", "connect me to the doctor",
])

INTEREST_EXPLICIT = "/".join(t for t in INTEREST_PHRASES.split("/") if t not in ("haan", "हाँ")) + "/" + "/".join([
    "kar dijiye", "karwa dijiye", "kara dijiye", "karwa do", "kara do", "karwana hai", "karana hai", "baat karni hai",
    "baat kar lete hain", "baat kar lenge", "baat karna chahta", "baat karna chahti", "baat karna chahunga",
    "कर दीजिए", "करवा दीजिए", "करा दीजिए", "करवा दो", "करा दो", "करवाना है", "कराना है", "बात करनी है",
    "बात कर लेते हैं", "बात करना चाहता", "बात करना चाहती", "बात करना चाहूँगा",
    "haan chahiye", "ji chahiye", "haan ji chahiye", "ji haan chahiye", "हाँ चाहिए", "जी चाहिए", "हाँ जी चाहिए",
    "connect me", "please connect", "i would like to", "i want to talk",
])

# Said by someone who has not decided. None of these carries a yes or a no of
# its own, so the edge that holds them never competes for a reply the decision
# model read as agreement or refusal. At the reason for the call they lead to
# the reassurance step; said again after it, they close the call without
# pressure. The same two paths the answer options name ("asks_or_unsure",
# "undecided"): the edges make them part of the drawn flow, and they are what
# is left when the decision model gives no answer.
UNDECIDED_WORDS = "/".join([
    "sochna padega", "soch ke bataunga", "soch kar bataunga", "sochkar bataunga", "sochta hoon", "sochti hoon",
    "dekhna padega", "dekhte hain", "pata nahi", "pakka nahi", "sure nahi", "ghar par poochh", "ghar par pooch",
    "ghar pe pooch", "family se pooch", "keh nahi sakta", "keh nahi sakti", "bata nahi sakta",
    "सोचना पड़ेगा", "सोच के बताऊंगा", "सोच कर बताऊंगा", "सोचकर बताऊंगा", "देखना पड़ेगा", "देखते हैं", "पता नहीं",
    "पक्का नहीं", "घर पर पूछ", "कह नहीं सकता", "कह नहीं सकती",
    "not sure", "let me think", "need to think", "i will think", "think about it",
])
# A money worry is a hardship in the runtime's own reading. With these words
# the undecided edges answer that label: reassurance first (the consultation
# is free), never a transfer and never the emergency closing.
MONEY_WORRY_WORDS = "paise nahi hain/paise ki dikkat/abhi paise nahi/afford nahi/पैसे नहीं हैं"
# "medical emergency" is the one emergency wording the runtime itself reads as
# a hardship: with it the emergency edges answer that label too, and win it
# whenever one of their words was said.
EMERGENCY_LABEL = "medical emergency"
DETAILS_FIRST_WORDS = "/".join([
    "pehle bataiye", "pehle batao", "details bataiye", "thoda detail", "samajh nahi aa raha", "पहले बताइए",
    "tell me more",
])

EMERGENCY_PHRASES = "/".join([
    "seene mein dard", "seene me dard", "chest pain", "chhati mein dard", "saans nahi aa", "saans nahi le",
    "saans lene mein", "behosh", "khoon nahi ruk", "bahut khoon", "heart attack", "lakwa", "paralysis attack",
    "सीने में दर्द", "छाती में दर्द", "सांस नहीं आ", "साँस नहीं आ", "सांस लेने में", "साँस लेने में", "बेहोश",
    "खून नहीं रुक", "बहुत खून", "हार्ट अटैक", "लकवा", "can't breathe", "cannot breathe", "unconscious",
    "heavy bleeding",
])


def options(yes_to: str, *, ask_to: str | None, undecided_to: str | None = None) -> list[dict]:
    items = [
        {"id": "interested", "signal": "affirm", "to": yes_to,
         "meaning": "wants it: says yes, agrees to talk to the doctor, wants the consultation or treatment, asks "
                    "to be connected or to book. NOT 'haan bolo', 'bataiye', 'kya hai': those only ask the bot to speak"},
        {"id": "not_interested", "signal": "refusal", "to": "n_end_polite",
         "meaning": "does not want it: says no, not interested, never enquired, already treated or treated "
                    "elsewhere, wrong number, or asks not to be called"},
        {"id": "call_later", "to": "n_end_callback",
         "meaning": "cannot talk now: busy, driving, in a meeting, asks to be called later or another day"},
        {"id": "human", "to": yes_to,
         "meaning": "asks to speak to a person: an agent, a senior, customer care, the clinic or the doctor directly"},
    ]
    items.append({"id": "emergency", "to": "n_end_emergency",
                  "meaning": "describes a medical emergency happening right now: severe chest pain, cannot breathe, "
                             "heavy bleeding, fainting or unconscious, signs of a stroke"})
    if ask_to:
        items.append({"id": "asks_or_unsure", "to": ask_to,
                      "meaning": "has not decided: asks a question (cost, medicine, doctor, clinic, who is calling, what "
                                 "this is about, 'haan bolo kya hai'), wants details first, is hesitant or unsure"})
    if undecided_to:
        items.append({"id": "undecided", "to": undecided_to,
                      "meaning": "still cannot decide after the explanation: will think about it, cannot say now, "
                                 "maybe later, will call back themselves if needed"})
    return items


def workflow() -> dict:
    lab = {"not_interested": NOT_INTERESTED_WORDS, "callback": CALLBACK_WORDS, "agent": AGENT_WORDS}
    nodes = [
        {"id": "n_start", "kind": "start", "label": "Outbound call answered", "x": 40, "y": 40,
         "config": {}},
        {"id": "n_hub_greeting", "kind": "intent", "label": "Reply to \"Kaise hain aap?\"", "x": 300, "y": 40,
         "config": {"prompt": "जी, कैसे हैं आप?", "responseMode": "fixed", "answersOpening": True,
                    "elseIsAnswer": True,
                    "textByLanguage": {"hi": "जी, कैसे हैं आप?", "en": "How are you doing today?"}}},
        {"id": "n_msg_ack", "kind": "message", "x": 560, "y": 40,
         "label": "Acknowledge what the patient said (worded by the assistant)",
         "config": {"respondFromContext": True}},
        {"id": "n_hub_context", "kind": "intent", "label": "Reason for the call ({contextLine})", "x": 820, "y": 40,
         "config": {"prompt": "[contextLine]", "responseMode": "fixed",
                    "textByLanguage": {"hi": "[contextLine]", "en": "[contextLine]"},
                    "answerOptions": options("n_handover_bd", ask_to="n_msg_answer"),
                    "answerMaxMisses": 2}},
        {"id": "n_msg_answer", "kind": "message", "x": 820, "y": 170,
         "label": "Answer the question / reassure (worded by the assistant)",
         "config": {"respondFromContext": True}},
        {"id": "n_hub_interest", "kind": "intent", "label": "Interest - short question", "x": 1080, "y": 170,
         "config": {"prompt": INTEREST_HI, "responseMode": "fixed",
                    "textByLanguage": {"hi": INTEREST_HI, "en": INTEREST_EN},
                    "answerOptions": options("n_handover_bd", ask_to=None, undecided_to="n_end_later"),
                    "answerMaxMisses": 2}},
        {"id": "n_handover_bd", "kind": "handover", "label": "Patch to answering BD", "x": 1340, "y": 40,
         "config": {"text": TRANSFER_HI, "queue": "pristyn_bd", "contextArgs": {"transfer_no": "bdList"},
                    "responseMode": "fixed", "textByLanguage": {"hi": TRANSFER_HI, "en": TRANSFER_EN}}},
    ]
    polite, callback = copy.deepcopy(END_POLITE), copy.deepcopy(END_CALLBACK)
    polite.update(x=560, y=300); callback.update(x=820, y=300)
    later_hi = "जी बिल्कुल, आप आराम से सोच लीजिए। जब भी ज़रूरत हो, आप Pristyn Care को कॉल कर सकते हैं। अपना समय देने के लिए धन्यवाद!"
    later_en = "Of course, please take your time. Whenever you need us, you can call Pristyn Care. Thank you for your time!"
    emergency_hi = ("यह इमरजेंसी हो सकती है। कृपया अभी नज़दीकी अस्पताल जाइए या एम्बुलेंस बुलाइए, इसमें देर मत कीजिए। "
                    "अपना ख़याल रखिए।")
    emergency_en = ("This could be an emergency. Please go to the nearest hospital or call an ambulance right now, "
                    "do not wait. Take care.")
    nodes += [polite, callback, {
        "id": "n_end_emergency", "kind": "end", "label": "End (possible emergency)", "x": 300, "y": 300,
        "config": {"text": emergency_hi, "responseMode": "fixed",
                   "textByLanguage": {"hi": emergency_hi, "en": emergency_en}}}, {
        "id": "n_end_later", "kind": "end", "label": "End (undecided after clarifying)", "x": 1080, "y": 300,
        "config": {"text": later_hi, "responseMode": "fixed", "textByLanguage": {"hi": later_hi, "en": later_en}}}]

    def hub_edges(hub: str, yes_words: bool, undecided: dict | None = None) -> list[dict]:
        """``undecided`` sits before the emergency edge: both answer the
        hardship label, the one whose words were said wins, and when neither
        was said the earlier one does."""
        rows = []
        if yes_words:
            # Only phrases that state the wish in full. A bare yes word is
            # left out on purpose: a plain "haan"/"ji" is read by the answer
            # options (first option with the affirm signal), and a label made
            # of yes words would also take "achha" for a yes whenever the
            # decision model is not available.
            rows.append({"id": f"e_{hub}__yes", "from": hub, "to": "n_handover_bd", "label": INTEREST_EXPLICIT})
        if undecided:
            rows.append({"from": hub, **undecided})
        rows += [
            {"id": f"e_{hub}__not_interested", "from": hub, "to": "n_end_polite",
             "label": lab["not_interested"] + ("/" + REFUSAL_WORDS)},
            {"id": f"e_{hub}__callback", "from": hub, "to": "n_end_callback", "label": lab["callback"]},
            {"id": f"e_{hub}__agent", "from": hub, "to": "n_handover_bd", "label": lab["agent"]},
            {"id": f"e_{hub}__emergency", "from": hub, "to": "n_end_emergency", "label": EMERGENCY_PHRASES + "/" + EMERGENCY_LABEL},
        ]
        return rows

    edges = [{"id": "e_n_start__n_hub_greeting", "from": "n_start", "to": "n_hub_greeting"}]
    edges += [
        {"id": "e_n_hub_greeting__continue", "from": "n_hub_greeting", "to": "n_msg_ack", "label": CONTINUE},
        {"id": "e_n_hub_greeting__interested", "from": "n_hub_greeting", "to": "n_handover_bd",
         "label": INTEREST_PHRASES},
    ]
    edges += hub_edges("n_hub_greeting", yes_words=False, undecided={
        "id": "e_n_hub_greeting__unwell", "to": "n_msg_ack", "label": UNWELL_WORDS})
    edges += [
        {"id": "e_n_hub_greeting__else", "from": "n_hub_greeting", "to": "n_msg_ack", "label": "else"},
        {"id": "e_n_msg_ack__n_hub_context", "from": "n_msg_ack", "to": "n_hub_context"},
    ]
    edges += hub_edges("n_hub_context", yes_words=True, undecided={
        "id": "e_n_hub_context__unsure", "to": "n_msg_answer",
        "label": "/".join([UNDECIDED_WORDS, DETAILS_FIRST_WORDS, MONEY_WORRY_WORDS])})
    edges += [
        {"id": "e_n_hub_context__else", "from": "n_hub_context", "to": "n_end_later", "label": "else"},
        {"id": "e_n_msg_answer__n_hub_interest", "from": "n_msg_answer", "to": "n_hub_interest"},
    ]
    edges += hub_edges("n_hub_interest", yes_words=True, undecided={
        "id": "e_n_hub_interest__undecided", "to": "n_end_later",
        "label": "/".join([UNDECIDED_WORDS, MONEY_WORRY_WORDS])})
    edges += [{"id": "e_n_hub_interest__else", "from": "n_hub_interest", "to": "n_end_later", "label": "else"}]
    return {"nodes": nodes, "edges": edges}


WORKFLOW_ID = "wf_5686468c8884"
WF_ROUTE = f"workflow:{WORKFLOW_ID}"
INTENTS = [
    {"code": "greeting_reply", "name": "Greeting reply", "category": "lead_qualification", "priority": 0,
     "fallback_behavior": "clarify", "route": WF_ROUTE,
     "description": "Any reply to the opening \"Kaise hain aap?\": how they are, a hello, a yes/ji, \"boliye\", "
                    "asking how the caller is, or asking who is calling and why. This starts the call flow.",
     "samples": ["haan", "haan ji", "ji", "ji haan", "hello", "haan boliye", "ji boliye", "boliye", "bataiye",
                 "theek hoon", "main theek hoon", "main theek hoon aap kaise hain", "badhiya", "sab badhiya",
                 "theek hai", "accha hoon", "theek nahi hoon", "tabiyat theek nahi hai", "aap kaise hain",
                 "kaun bol raha hai", "aap kaun", "kahan se bol rahe hain", "kisliye call kiya", "kya kaam hai",
                 "हाँ", "हाँ जी", "जी", "हेलो", "हाँ बोलिए", "जी बोलिए", "बोलिए", "बताइए", "ठीक हूँ", "मैं ठीक हूँ",
                 "मैं ठीक हूँ आप कैसे हैं", "बढ़िया", "ठीक नहीं हूँ", "तबीयत ठीक नहीं है", "कौन बोल रहा है",
                 "कहाँ से बोल रहे हैं", "किसलिए कॉल किया", "yes", "i am fine", "i'm good", "who is this",
                 "why are you calling"]},
    # Not named "Interested" for the same reason: an archived intent holds it.
    {"code": "lead_confirm", "name": "Wants the consultation", "category": "lead_qualification", "priority": 10,
     "fallback_behavior": None, "route": WF_ROUTE,
     "description": "Patient wants the consultation or treatment, wants to talk to the doctor, or talks about "
                    "the treatment or symptom they enquired for.",
     "samples": ["consultation chahiye", "doctor se baat karni hai", "doctor se baat karwa dijiye",
                 "treatment karwana hai", "operation karwana hai", "ilaaj karwana hai", "appointment chahiye",
                 "maine enquiry ki thi", "main dekh raha tha", "connect kar dijiye",
                 "डॉक्टर से बात करनी है", "कंसल्टेशन चाहिए", "इलाज करवाना है", "ऑपरेशन करवाना है",
                 "मैंने इंक्वायरी की थी", "i want a consultation", "i want to talk to the doctor"]},
    # Not named "Not interested": the archived intent of the old flow keeps that
    # name, and a bot cannot hold two intents of one name, archived or not.
    {"code": "lead_decline", "name": "No interest", "category": "lead_qualification", "priority": 10,
     "fallback_behavior": None, "route": WF_ROUTE,
     "description": "Patient has no interest, denies the enquiry, already got treated, says it is the wrong "
                    "number or asks not to be called. The flow closes the call politely.",
     "samples": ["nahi chahiye", "mujhe nahi chahiye", "interest nahi hai", "maine enquiry nahi ki",
                 "galat number", "kisi aur ka number", "call na karein", "call mat karna", "treatment ho gaya",
                 "already karwa liya", "नहीं चाहिए", "मुझे नहीं चाहिए", "इंटरेस्ट नहीं है", "मैंने एन्क्वायरी नहीं की",
                 "गलत नंबर", "कॉल न करें", "इलाज हो गया", "not interested", "wrong number", "remove my number",
                 "i did not make any enquiry"]},
    {"code": "callback_request", "name": "Call me later", "category": "lead_qualification", "priority": 10,
     "fallback_behavior": None, "route": WF_ROUTE,
     "description": "Patient cannot talk right now and asks to be called later.",
     "samples": ["abhi busy hoon", "baad mein call karna", "baad mein baat karte hain", "abhi time nahi hai",
                 "gaadi chala raha hoon", "meeting mein hoon", "kal call karna", "shaam ko call karna",
                 "अभी बिज़ी हूँ", "बाद में कॉल करना", "अभी टाइम नहीं है", "मीटिंग में हूँ", "कल कॉल करना",
                 "call me later", "i am busy right now"]},
    {"code": "call_question", "name": "Question about the call", "category": "lead_qualification", "priority": 20,
     "fallback_behavior": None, "route": WF_ROUTE,
     "description": "Patient asks about the consultation, cost, doctor, clinic, or where their number came from.",
     "samples": ["consultation free hai kya", "kitna kharcha hoga", "fees kitni hai", "doctor kaun hai",
                 "clinic kahan hai", "mera number kahan se mila", "insurance chalega kya",
                 "कंसल्टेशन फ्री है क्या", "कितना खर्चा होगा", "फीस कितनी है", "डॉक्टर कौन है", "क्लिनिक कहाँ है",
                 "मेरा नंबर कहाँ से मिला", "is the consultation free", "how much does it cost"]},
]


INTENT_KEYS = ("api_connection_id", "confidence_threshold", "description", "entities", "fallback_behavior",
               "name", "optional_entities", "route", "samples", "workflow_id")


def runtime_intents(threshold: float = 0.5) -> list[dict]:
    """The intents in the shape the voice runtime loads them."""
    rows = []
    for item in INTENTS:
        row = {key: None for key in INTENT_KEYS}
        row.update({key: value for key, value in item.items() if key in INTENT_KEYS})
        row.update({"entities": [], "optional_entities": [], "workflow_id": WORKFLOW_ID,
                    "confidence_threshold": item.get("confidence_threshold", threshold)})
        rows.append(row)
    return rows


def overlay() -> dict:
    """What ``simulate.py --overlay`` lays over an exported snapshot of the bot."""
    return {"greeting": GREETING["hi-IN"], "system_prompt": SYSTEM_PROMPT, "intents": runtime_intents(),
            "workflow": workflow()}


if __name__ == "__main__":
    Path(sys.argv[1]).write_text(json.dumps(overlay(), ensure_ascii=False, indent=1), encoding="utf-8")
    built = workflow()
    print("nodes", len(built["nodes"]), "edges", len(built["edges"]), "->", sys.argv[1])
