"""Candidate configuration for the cloned LOCAL Pristyn bot (bot_d207e4421a55).

Pure data + one builder. Nothing here talks to a database or an API.
"""
from __future__ import annotations
import copy
import json
import sys
from pathlib import Path

# The opening line as the owner saved it on 2026-12-24 (greeting v18): it no
# longer asks "Kaise hain aap?". The English variant is the owner's, untouched.
GREETING = {
    "hi-IN": "Hello, main Pristyn Care se bol raha hoon.",
    "en-IN": "Hello, I'm calling from Pristyn Care. How are you?",
}

# The owner's wording of 2026-12-24 ("nearest" in place of "शहर के"): the line
# no longer promises a clinic in the patient's own city, which the bot cannot
# know. One node speaks it, so every way into the transfer uses it.
TRANSFER_HI = "आपको आपके nearest क्लिनिक से अभी जोड़ रहा हूँ, कृपया लाइन पर बने रहिए।"
TRANSFER_EN = "I'm connecting you to your nearest clinic now, please stay on the line."
INTEREST_HI = "तो क्या आप डॉक्टर से फ्री कंसल्टेशन के लिए बात करना चाहेंगे?"
INTEREST_EN = "So, would you like to speak to the doctor for a free consultation?"
# The reason for the call the first time it is spoken: a light "ji" and the
# dialer's own sentence, with no generated line before it.
CONTEXT_HI = "जी, [contextLine]"
CONTEXT_EN = "[contextLine]"
WHO_HI = "जी, मैं Pristyn Care से बोल रहा हूँ। [contextLine]"
WHO_EN = "I'm calling from Pristyn Care. [contextLine]"
# After a question about the clinic, the doctor or the place: the offer to
# connect, as a statement that waits for the patient's okay.
CONNECT_HI = "मैं आपको क्लिनिक टीम से कनेक्ट कर देता हूँ, ठीक है?"
CONNECT_EN = "I'll connect you to the clinic team, is that okay?"
# The one short question before a transfer the patient has not clearly agreed
# to (see ``consent`` on the handover step). Neutral in gender, so that it is
# right for either voice.
CONFIRM_HI = "जी, तो क्या मैं आपकी डॉक्टर से बात करवा दूँ?"
CONFIRM_EN = "So, shall I connect you to the doctor now?"
# Spoken only when the opening itself has to be asked again (after a hold).
OPENING_AGAIN_HI = "जी, आप सुन पा रहे हैं?"
OPENING_AGAIN_EN = "Can you hear me?"

# What the assistant does when the patient's first words are a question about
# the call. The runtime answers such a question outside the flow, and nothing
# follows that answer. "same_turn": the answer and the reason for the call in
# one reply. "bridge": the answer and a few words on what the call is about;
# the flow speaks the reason for the call after the patient's next word.
BEFORE_FLOW = {
    "same_turn": (
        "Answer it in one short sentence and, in the same reply, say the reason for the call yourself: the "
        "`contextLine` from the caller context, word for word and in full, as the last thing you say. Example: "
        "\"Ji, main Pristyn Care se bol raha hoon. \" followed by the `contextLine`. When they ask why you "
        "called, the `contextLine` is the answer: \"Ji, \" followed by the `contextLine`. Say it once and add "
        "nothing after it. This is the only situation in which you speak the `contextLine`."
    ),
    "bridge": (
        "In that situation every reply of yours, whatever was asked, ENDS with the purpose of this call, in these "
        "words: \"aapki enquiry ke baare mein baat karni thi.\" It is a fact you state, not a question. It tells "
        "the patient that you have more to say, and their next word starts the flow. A reply that stops before it "
        "is wrong, because then the patient waits in silence.\n"
        "- They ask who is calling, from where, or why: \"Ji, main Pristyn Care se bol raha hoon, aapki enquiry "
        "ke baare mein baat karni thi.\"\n"
        "- They ask your name or whether you are a robot: \"Ji, main Pristyn Care ka AI assistant hoon, aapki "
        "enquiry ke baare mein baat karni thi.\"\n"
        "- They ask something else first (the clinic, the cost): the short answer from the sections below, then "
        "\"Aapki enquiry ke baare mein hi baat karni thi.\"\n"
        "Stop right after those words. Do not name the treatment and never ask whether they want the "
        "consultation or to talk to the doctor: the flow says and asks that right after the patient's next word, "
        "and if you ask it first the patient hears it twice. Never ask what they want to talk about.\n"
        "If their next words show that they did not follow you (\"kya?\", \"kya ho gaya?\", \"kya matlab?\", "
        "\"kaunsi enquiry?\", \"samjha nahi\"), they are asking what this call is about. Do not ask them which "
        "thing they mean. Name the treatment from the `contextLine` in a few words and stop: \"Ji, aapne "
        "proctology treatment ke liye enquiry ki thi, usi ke baare mein baat karni thi.\""
    ),
}
# "same_turn" was tried on 2026-12-24 as the owner had asked for it: the reason
# for the call was then spoken a second time on the patient's next "haan",
# because the flow starts with that word and cannot know what was said before
# it (storage/tmp/.../calls_1224b/run_same_turn.json). "bridge" never repeats.
BEFORE_FLOW_MODE = "bridge"


def system_prompt(mode: str | None = None) -> str:
    text = (Path(__file__).parent / "system_prompt.txt").read_text(encoding="utf-8").strip()
    return text.replace("{{BEFORE_FLOW}}", BEFORE_FLOW[mode or BEFORE_FLOW_MODE])


SYSTEM_PROMPT = system_prompt()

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
    "treatment nahi chahiye", "zarurat nahi", "jarurat nahi", "rehne do", "rehne dijiye", "rehne dein",
    "रहने दो", "रहने दीजिए", "रहने दें",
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
    # Already treated, in the forms the 25 Dec production calls used. Only
    # completed forms: "करा", "करवा" alone are also how a wish begins.
    "करा लियो", "करवा लियो", "करा लिए", "करवा लिए", "करा चुका", "करा चुकी", "करा चुके", "करवा चुका",
    "करवा चुकी", "करवा चुके", "दिखा लिया", "दिखा चुके", "अब ठीक हूँ", "अब ठीक हूं",
    "आराम हो गया", "kara chuka", "kara chuke", "karwa chuka", "karwa chuke",
    "dikha liya", "ab theek hoon", "aaram ho gaya",
    # "Do not": the refusal of the go-ahead ("करो") that answers the
    # confirming question. Longer than "करो", so it wins over it.
    "मत करो", "मत करिए", "मत करिये", "मत कीजिए", "मत कीजिये", "मत करवाओ", "मत कराओ", "मत जोड़",
    "mat karo", "mat kariye", "mat kijiye", "mat karwao", "mat jodo",
    # Not "दिक्कत नहीं है" / "problem nahi hai": "कोई दिक्कत नहीं है, कर लेंगे" agrees.
])

CALLBACK_WORDS = "/".join([
    "call back", "call me later", "baad mein call karo", "baad mein", "busy", "meeting", "kal call karna",
    "shaam ko call karna", "time chahiye", "बाद में", "व्यस्त", "मीटिंग", "कल कॉल करना", "शाम को कॉल करना",
    "समय चाहिए", "अभी फ्री नहीं", "अभी टाइम नहीं", "अभी समय नहीं", "अभी बात नहीं कर सकता",
    "अभी बात नहीं कर सकती", "अभी बात नहीं हो सकती", "abhi free nahi", "abhi time nahi",
    "abhi baat nahi kar sakta", "abhi baat nahi kar sakti", "abhi baat nahi ho sakti",
    # Busy or not now, in the forms the 25 Dec production calls used.
    "थोड़ी देर में", "थोड़ी देर बाद", "कुछ देर बाद", "कुछ देर में", "बाद में बात", "फ्री होकर", "फ्री होके",
    "गाड़ी चला", "ड्राइव कर", "ड्राइविंग", "थोड़ा टाइम दीजिए", "थोड़ा समय दीजिए", "अभी नहीं है", "घर पर नहीं",
    "घर पे नहीं", "ऑफिस में हूँ", "ऑफिस में हूं", "काम पर हूँ", "काम पे हूँ", "5 मिनट", "पाँच मिनट", "10 मिनट",
    "दस मिनट", "thodi der mein", "thodi der baad", "kuch der baad", "baad mein baat", "free hokar",
    "gaadi chala", "drive kar", "driving", "thoda time dijiye", "office mein hoon", "kaam par hoon",
    "5 minute", "10 minute", "five minutes", "ten minutes", "in a meeting", "call later",
])

AGENT_WORDS = "/".join([
    "agent", "customer care", "supervisor", "manager", "human", "representative", "insaan se", "aadmi se",
    "एजेंट", "कस्टमर केयर", "इंसान से", "आदमी से", "सुपरवाइज़र", "मैनेजर",
])

# Closing lines, short on purpose (2026-12-26): one acknowledgement, then the
# call ends behind it. The earlier lines took seven to eight seconds; on the
# 25 Dec production calls 49 of the 87 calls that were reopened after a
# goodbye were reopened by words said over such a line.
POLITE_HI = "जी, कोई बात नहीं। आपके समय के लिए धन्यवाद!"
POLITE_EN = "No problem at all. Thank you for your time!"
CALLBACK_HI = "जी, ठीक है। हम आपको बाद में कॉल कर लेंगे, धन्यवाद!"
CALLBACK_EN = "Sure. We will call you back later, thank you!"
LATER_HI = "जी बिल्कुल, आप आराम से सोच लीजिए। धन्यवाद!"
LATER_EN = "Of course, please take your time. Thank you!"

END_POLITE = {
    "x": 300,
    "y": 170,
    "id": "n_end_polite",
    "kind": "end",
    "label": "End (not interested)",
    "config": {
        "text": POLITE_HI,
        "responseMode": "fixed",
        "textByLanguage": {"en": POLITE_EN, "hi": POLITE_HI}
    }
}

END_CALLBACK = {
    "x": 820,
    "y": 170,
    "id": "n_end_callback",
    "kind": "end",
    "label": "End (patient asked for a callback)",
    "config": {
        "text": CALLBACK_HI,
        "responseMode": "fixed",
        "textByLanguage": {"en": CALLBACK_EN, "hi": CALLBACK_HI}
    }
}

# First replies to the opening line that only say "I am listening": a hello, a
# yes, "boliye", "bataiye", or "what did you say?". The reason for the call
# follows at once, as a fixed line: no generated sentence stands before it, so
# the patient does not wait for one. A reply nobody can read (a clipped word,
# a wrong transcript) takes the same way through the else connection: at the
# start of an outbound call the caller says why he is calling, he does not ask
# the patient what the patient wants.
LISTEN = "/".join([
    "haan", "haan ji", "ji haan", "ji", "hanji", "yes", "hello", "helo", "namaste", "namaskar",
    "boliye", "bataiye", "bolo", "batao", "kahiye", "haan bolo", "haan boliye", "haan batao", "haan bataiye",
    "haan ji boliye", "haan ji bataiye", "ji boliye", "ji bataiye", "theek hai", "ok", "okay", "achha", "accha",
    "theek hoon", "badhiya", "fine", "sun raha hoon", "sun rahi hoon",
    "हाँ", "हां", "जी", "हाँ जी", "जी हाँ", "हेलो", "हैलो", "नमस्ते", "नमस्कार", "बोलिए", "बताइए", "बोलो", "बताओ",
    "हाँ बोलो", "हाँ बोलिए", "हाँ बताओ", "हाँ बताइए", "हाँ जी बोलिए", "हाँ जी बताइए", "जी बोलिए", "जी बताइए",
    "ठीक है", "अच्छा", "ठीक हूँ", "बढ़िया", "सुन रहा हूँ", "सुन रही हूँ",
    # did not catch the opening: the reason for the call is the answer
    "samajh nahi aaya", "समझ नहीं आया", "kya bola", "क्या बोला", "kya kaha", "क्या कहा",
])

# Replies that only show the patient is on the line, with no yes word among them.
LISTENING_ONLY = "/".join([
    "hmm", "hm", "achha", "accha", "haan bolo", "haan boliye", "haan batao", "haan bataiye", "boliye", "bataiye",
    "bolo", "batao", "ji boliye", "ji bataiye", "kya bola", "kya kaha", "samajh nahi aaya", "hello",
    "हम्म", "अच्छा", "हाँ बोलो", "हाँ बोलिए", "हाँ बताओ", "हाँ बताइए", "बोलिए", "बताइए", "बोलो", "बताओ", "जी बोलिए",
    "जी बताइए", "क्या बोला", "क्या कहा", "समझ नहीं आया", "हेलो", "हैलो",
])

# First words that ask who is calling, from where or why. Each is longer than
# the question words of TALK, so that it wins when both stand in the reply.
WHO = "/".join([
    "kaun bol raha", "kaun bol rahe", "kaun bol rahi", "kaun hai", "aap kaun", "kaun sahab", "ji kaun", "kaun?",
    "kahan se bol", "kahan se call", "kahan se phone", "kahan se baat", "kisliye", "kis liye", "kya kaam hai",
    "kyun call", "kyun phone", "kis baare mein", "kahan se ho", "kahan se hain", "kahan se aaya", "kahan se aa raha",
    "kaun si company", "kaunsi company", "kis company", "kiska call", "kiska phone", "kaun baat kar",
    "kis cheez ka", "kis cheez ke", "kaisa call", "kis silsile", "kya baat hai", "kyun kiya",
    "कौन बोल रहा", "कौन बोल रहे", "कौन बोल रही", "कौन है", "आप कौन", "जी कौन", "कौन?", "कहाँ से बोल", "कहाँ से कॉल",
    "कहाँ से फोन", "कहाँ से बात", "किसलिए", "किस लिए", "क्या काम है", "क्यों कॉल", "क्यों फोन", "किस बारे में",
    "कहाँ से हो", "कहाँ से हैं", "कहाँ से आया", "कहाँ से आ रहा", "कौन सी कंपनी", "कौनसी कंपनी", "किस कंपनी",
    "किसका कॉल", "किसका फोन", "कौन बात कर",
    "किस चीज़ का", "किस चीज का", "किस चीज़ के", "किस चीज के", "कैसा कॉल", "किस सिलसिले", "क्या बात है", "क्यों किया",
    "who is this", "who is calling", "who's calling", "where are you calling from", "why are you calling",
    "who are you", "which company", "where are you from", "where from", "what is this about", "what is this call",
])

# First replies that deserve a sentence of their own before the reason for the
# call: an irritated remark, someone who is unwell or has a money worry, "how
# are you", and the few questions the reason line does not answer (robot, name,
# where the number came from, where the clinic is). The assistant words that
# sentence; the reason follows it. This edge stands before the emergency edge:
# both answer the hardship label, the one whose words were said wins, and when
# neither was said this one does.
#
# The bare question words ("kya", "kyun", "kahan") are NOT here any more
# (cv_3f7b07a1af43, 2026-12-24): "to main kya karun?" went to the assistant,
# which answered with the reason, and the flow then read the reason again. A
# question that names none of the things below is answered by the reason line
# itself: the who-is-calling line for a question, the plain line otherwise.
TALK = "/".join([
    "aap kaise", "aap kaise hain", "aap kaise ho", "aap batao", "aap bataiye", "aap sunao", "aap sunaiye",
    # longer than any plain "I am fine" word, so that a reply which also asks
    # back is answered before the reason for the call
    "आप कैसे", "आप कैसे हैं", "आप कैसे हो", "आप बताइए", "आप सुनाइए",
    "baar baar call kyun", "baar baar", "बार बार कॉल", "बार बार", "pareshan", "परेशान",
    # questions of their own; "robot ho?" and "naam kya hai?" also keep this
    # edge among those that answer the question label
    "robot", "robot ho?", "रोबोट", "रोबोट हो?", "machine", "मशीन", "naam kya hai?", "aapka naam", "आपका नाम",
    "नाम क्या", "number kahan se", "number kaise mila", "नंबर कहाँ से", "नंबर कैसे मिला",
    "clinic", "hospital", "क्लिनिक", "हॉस्पिटल", "अस्पताल",
    # "theek nahi" has to stand here: it is longer than the bare "nahi" of the
    # refusal edge, which would otherwise end the call of someone unwell.
    "theek nahi", "thik nahi", "accha nahi", "tabiyat", "tabiyat kharab", "not well", "ठीक नहीं", "अच्छा नहीं",
    "तबीयत", "bimar", "beemar", "बीमार", "paise nahi hain", "paise ki dikkat", "abhi paise nahi", "afford nahi",
    "पैसे नहीं हैं",
])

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
    # The wish in the polite and future forms patients used on the 25 Dec
    # production calls ("जी कराइए", "हाँ, बात करेंगे", "करना चाहूँगा"). Whole
    # forms only: a bare "करवा" or "करा" is not among them.
    "कराइए", "करवाइए", "कराइये", "करवाइये", "बात कराइए", "बात करवाइए", "करना चाहेंगे", "करना चाहूँगा",
    "करना चाहूंगा", "करना चाहूँगी", "करना चाहूंगी", "बात करना चाहेंगे", "बात करेंगे", "कराएँगे", "कराएंगे", "करवाएँगे", "करवाएंगे", "लेना चाहेंगे", "लेना चाहूँगा",
    "लेना चाहूंगा", "karaiye", "karwaiye", "baat karaiye", "baat karwaiye", "karna chahenge",
    "karna chahunga", "baat karna chahenge", "baat karenge", "karayenge",
    "karwayenge", "lena chahenge",
    # ... with the particle that only presses the request ("करो ना"), which
    # is not a no, and the idiom "yes, why not".
    "करो ना", "करिए ना", "करिये ना", "करेंगे ना", "करूँगा ना", "कर दो ना", "करा दो ना",
    "करवा दो ना", "हाँ क्यों नहीं", "हाँ, क्यों नहीं", "जी क्यों नहीं", "जी, क्यों नहीं", "haan kyon nahi",
    "ji kyon nahi", "yes why not", "कराओ बात", "बात कराओ", "संपर्क करना है", "बात करना है", "बात कर लेंगे",
    "हाँ करेंगे", "जी करेंगे", "बात करिए", "बात करिये", "कनेक्ट करिए", "कनेक्ट कीजिए", "कनेक्ट कर दो",
    # Spellings and forms of the same wish that patients used on the 25 and
    # 26 Dec production calls and that no label above covered: "Okay, karva
    # do", "बात कराएँ", "बात करो", "हाँ, ठीक है, चाहेंगे", "लेना चाह रहे हैं",
    # "जोड़िए" (the verb of the transfer line itself).
    # "चाहेंगे" only beside its yes word, as "haan chahiye" above: alone it is
    # also "नहीं चाहेंगे" and "क्या चाहेंगे".
    "karva do", "karva dijiye", "karva dena", "बात कराएँ", "बात कराएं", "बात करवाएँ", "बात करवाएं", "बात करो",
    "बात करें", "हाँ चाहेंगे", "हाँ, चाहेंगे", "जी चाहेंगे", "जी, चाहेंगे", "ठीक है चाहेंगे", "ठीक है, चाहेंगे",
    "haan chahenge", "ji chahenge", "कराएँगे", "कराएंगे", "कराएँगी", "कराएंगी", "करवाएँगे", "करवाएंगे", "करवाएँगी", "करवाएंगी",
    "करा लेंगे", "करवा लेंगे", "karayenge", "karwayenge", "karaenge", "karwaenge",
    "लेना चाह रहे", "करना चाह रहे", "कराना चाह रहे", "करवाना चाह रहे",
    "जोड़िए", "जोड़िये", "जोड़ दीजिए", "जोड़ दो", "जोड़ दें", "jod dijiye", "jod do", "baat karo", "baat karein",
])

# Said in reply to "shall I put you through?": the go-ahead in one word. Only
# the confirming question has these: anywhere else "करो" can be about anything.
GO_AHEAD_WORDS = "/".join([
    "करो", "कर दो", "करिए", "करिये", "कीजिए", "कीजिये", "कर दें", "करवा दें", "करा दें", "बोल दो", "बोल दीजिए",
    "karo", "kar do", "kariye", "kijiye", "bol do", "go ahead", "please do",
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
    # longer than the words for feeling unwell, so that a reply which holds
    # both ("theek nahi hoon, behosh ho raha hoon") is the emergency
    "behosh ho raha", "behosh ho rahi", "behosh ho rahe", "behosh ho gaya", "behosh ho gayi",
    "chest pain ho raha", "chest mein dard ho raha", "बेहोश हो रहा", "बेहोश हो रही", "बेहोश हो रहे", "बेहोश हो गया",
    "seene mein dard", "seene me dard", "chest pain", "chhati mein dard", "saans nahi aa", "saans nahi le",
    "saans lene mein", "behosh", "khoon nahi ruk", "bahut khoon", "heart attack", "lakwa", "paralysis attack",
    "सीने में दर्द", "छाती में दर्द", "सांस नहीं आ", "साँस नहीं आ", "सांस लेने में", "साँस लेने में", "बेहोश",
    "खून नहीं रुक", "बहुत खून", "हार्ट अटैक", "लकवा", "can't breathe", "cannot breathe", "unconscious",
    "heavy bleeding",
])


# A question about the clinic, the hospital, the doctor or the place, or the
# patient naming where they are. The clinic team holds those answers, so the
# reply is one true sentence and the offer to connect, never an invented
# address or name. "hospital" is a hardship in the runtime's own reading:
# with these words the edge answers that label only when one of them was said.
CLINIC_WORDS = "/".join([
    "clinic kahan", "kahan hai clinic", "kahan pe hai clinic", "clinic ka address", "clinic ki location",
    "hospital kahan", "kahan hai hospital", "centre kahan", "center kahan", "nazdeeki clinic", "paas mein clinic",
    "address kya hai", "location kya hai", "kaun sa doctor", "kaunsa doctor", "kaun se doctor", "doctor kaun",
    "doctor ka naam", "kaun doctor", "clinic ka time", "kitne baje",
    "क्लिनिक कहाँ", "कहाँ है क्लिनिक", "कहाँ पे है क्लिनिक", "कहाँ पर है क्लिनिक", "क्लिनिक का एड्रेस",
    "हॉस्पिटल कहाँ", "कहाँ है हॉस्पिटल", "सेंटर कहाँ", "नज़दीकी क्लिनिक", "पास में क्लिनिक", "एड्रेस क्या है",
    "लोकेशन क्या है", "कौन सा डॉक्टर", "कौन से डॉक्टर", "डॉक्टर कौन", "डॉक्टर का नाम", "कौन डॉक्टर",
    "se bol raha hoon", "se bol rahi hoon", "mein rehta hoon", "mein rehti hoon", "से बोल रहा हूँ",
    "से बोल रही हूँ", "में रहता हूँ", "में रहती हूँ",
    "where is the clinic", "where is the hospital", "clinic address", "which doctor", "doctor's name",
    "nearest clinic", "i am in", "i live in",
])


def options(yes_to: str, *, ask_to: str | None, undecided_to: str | None = None,
            clinic_to: str | None = "n_msg_clinic", listening_to: str | None = None) -> list[dict]:
    items = [
        {"id": "interested", "signal": "affirm", "to": yes_to,
         "meaning": "a clear yes to the question ('haan', 'ji', 'theek hai', 'kar do'), or asks to talk to the "
                    "doctor or be connected. NOT 'haan bolo', 'haan kya hai', 'achha', a stray 'करवा', "
                    "'already done' or 'later'"},
        {"id": "not_interested", "signal": "refusal", "to": "n_end_polite",
         "meaning": "does not want it: no, not interested, never enquired, already treated or cured ('kara "
                    "liya', 'ho gaya'), wrong number, asks not to be called; or someone else answered and the "
                    "patient is not there"},
        {"id": "call_later", "to": "n_end_callback",
         "meaning": "cannot talk now: busy, driving, at work, in a meeting, 'baad mein', 'thodi der mein', "
                    "asks to be called later or another day, or will talk to the doctor some other time"},
        {"id": "human", "to": yes_to,
         "meaning": "asks to speak to a person: an agent, a senior, customer care, the clinic or the doctor directly"},
        {"id": "emergency", "to": "n_end_emergency",
         "meaning": "describes a medical emergency happening right now: severe chest pain, cannot breathe, "
                    "heavy bleeding, fainting or unconscious, signs of a stroke"},
    ]
    if clinic_to:
        items.append({"id": "asks_clinic", "to": clinic_to,
                      "meaning": "without clearly agreeing, asks where the clinic or hospital is, its address, "
                                 "timing or distance, which doctor or the doctor's name; or only says which place "
                                 "they are in or call from"})
    if ask_to:
        items.append({"id": "asks_or_unsure", "to": ask_to,
                      "meaning": "has not decided: asks something else (cost, medicine, who is calling, what this is "
                                 "about), wants details first, is hesitant, or the words are unclear or cut off"})
    if listening_to:
        items.append({"id": "listening", "to": listening_to,
                      "meaning": "only shows they are on the line or did not catch it: 'hmm', 'achha', 'haan bolo', "
                                 "'boliye', 'kya?'. No yes, no no, no question of their own"})
    if undecided_to:
        items.append({"id": "undecided", "to": undecided_to,
                      "meaning": "still cannot decide after the explanation: will think about it, cannot say now, "
                                 "maybe later, will call back themselves if needed"})
    return items


def workflow() -> dict:
    lab = {"not_interested": NOT_INTERESTED_WORDS, "callback": CALLBACK_WORDS, "agent": AGENT_WORDS}

    def decision_hub(node_id: str, label: str, x: int, y: int, prompt_hi: str, prompt_en: str, *,
                     resume: bool = False, proposes: bool = False, **opts) -> dict:
        """A question the patient decides at. ``resume``: the first time the
        hub speaks its whole line; asked again (after a question, after speech
        nobody could read) it only asks the short question, so the reason for
        the call is never read out twice."""
        config = {"prompt": prompt_hi, "responseMode": "fixed",
                  "textByLanguage": {"hi": prompt_hi, "en": prompt_en},
                  "answerOptions": options("n_handover_bd", **opts), "answerMaxMisses": 2}
        if proposes:
            # The line proposes something: "theek hai" / "ok" agree to it.
            config["answerAgreementWords"] = True
        if resume:
            config["resumePrompt"] = INTEREST_HI
            config["resumePromptByLanguage"] = {"hi": INTEREST_HI, "en": INTEREST_EN}
        return {"id": node_id, "kind": "intent", "label": label, "x": x, "y": y, "config": config}

    def worded(node_id: str, label: str, x: int, y: int) -> dict:
        return {"id": node_id, "kind": "message", "label": label, "x": x, "y": y,
                "config": {"respondFromContext": True}}

    nodes = [
        # ``finalClose``: a closing line of this flow ends the call. Words said
        # over or after it are written down and not answered; only a request
        # for the transfer in the patient's own words brings the call back,
        # once, and the flow then confirms before it transfers.
        {"id": "n_start", "kind": "start", "label": "Outbound call answered", "x": 40, "y": 40,
         "config": {"finalClose": True}},
        {"id": "n_hub_greeting", "kind": "intent", "label": "First reply to the opening line", "x": 300, "y": 40,
         # ``answersOpeningQuestions``: "who is this?" / "where are you calling
         # from?" as the FIRST reply enters the flow and is read by this hub's
         # edges, so the flow's own line answers it with the reason for the
         # call in the same turn, and the flow knows the reason has been said.
         "config": {"prompt": OPENING_AGAIN_HI, "responseMode": "fixed", "answersOpening": True,
                    "answersOpeningQuestions": True, "elseIsAnswer": True,
                    "textByLanguage": {"hi": OPENING_AGAIN_HI, "en": OPENING_AGAIN_EN}}},
        decision_hub("n_hub_context", "Reason for the call ({contextLine})", 820, 40, CONTEXT_HI, CONTEXT_EN,
                     resume=True, ask_to="n_msg_answer"),
        worded("n_msg_ack", "React to what the patient said first (worded by the assistant)", 560, 170),
        # After a worded step the runtime speaks a hub's short question when it
        # has one, so this hub has only the whole line, and an unclear reply
        # here hears the reason for the call again. Letting the assistant say
        # the reason in its own sentence was tried instead: in 8 of 9 runs it
        # left the reason out or read the whole line with its question.
        decision_hub("n_hub_context_ack", "Reason for the call, after the reaction", 820, 170,
                     "[contextLine]", "[contextLine]", ask_to="n_msg_answer", listening_to="n_hub_interest"),
        # "Who is this?" as the first words: the answer and the reason in one
        # fixed line, no model call, and a short question when asked again.
        # The flow gets such a reply only sometimes: the runtime mostly answers
        # a question about the call outside a flow that has not started (an
        # intent written to bring it here made no difference in 57 runs), and
        # then the assistant's own short reply applies (BEFORE_FLOW).
        decision_hub("n_hub_context_who", "Who is calling + the reason for the call", 820, 300,
                     WHO_HI, WHO_EN, resume=True, ask_to="n_msg_answer"),
        worded("n_msg_answer", "Answer the question / reassure (worded by the assistant)", 1080, 170),
        decision_hub("n_hub_interest", "Interest - short question", 1340, 170, INTEREST_HI, INTEREST_EN,
                     ask_to=None, undecided_to="n_end_later"),
        worded("n_msg_clinic", "Clinic, doctor or place: one true sentence (worded by the assistant)", 1080, 300),
        decision_hub("n_hub_connect", "Offer to connect to the clinic team", 1340, 300, CONNECT_HI, CONNECT_EN,
                     ask_to="n_msg_answer", undecided_to="n_end_later"),
        # ``consent``: the transfer is carried out only on the patient's clear
        # consent (a plain yes after the offer was heard, or their own request
        # read the same way by the decision). Anything less clear gets the one
        # short question of ``n_hub_confirm``; a question is answered first;
        # an unclear reply to the confirmation closes without pressure.
        {"id": "n_handover_bd", "kind": "handover", "label": "Patch to answering BD", "x": 1600, "y": 40,
         "config": {"text": TRANSFER_HI, "queue": "pristyn_bd", "contextArgs": {"transfer_no": "bdList"},
                    "consent": {"confirm": "n_hub_confirm", "question": "n_msg_answer",
                                "unconfirmed": "n_end_later"},
                    "responseMode": "fixed", "textByLanguage": {"hi": TRANSFER_HI, "en": TRANSFER_EN}}},
        # Asked once. No option leads back into the conversation from here: a
        # question is answered by the assistant while this hub keeps waiting,
        # and a second reply that decides nothing takes the else connection.
        decision_hub("n_hub_confirm", "Confirm before the transfer", 1600, 300, CONFIRM_HI, CONFIRM_EN,
                     proposes=True, ask_to=None, clinic_to=None, undecided_to="n_end_later"),
    ]
    polite, callback = copy.deepcopy(END_POLITE), copy.deepcopy(END_CALLBACK)
    polite.update(x=560, y=430); callback.update(x=820, y=430)
    later_hi, later_en = LATER_HI, LATER_EN
    emergency_hi = ("यह इमरजेंसी हो सकती है। कृपया अभी नज़दीकी अस्पताल जाइए या एम्बुलेंस बुलाइए, इसमें देर मत कीजिए। "
                    "अपना ख़याल रखिए।")
    emergency_en = ("This could be an emergency. Please go to the nearest hospital or call an ambulance right now, "
                    "do not wait. Take care.")
    nodes += [polite, callback, {
        "id": "n_end_emergency", "kind": "end", "label": "End (possible emergency)", "x": 300, "y": 430,
        "config": {"text": emergency_hi, "responseMode": "fixed",
                   "textByLanguage": {"hi": emergency_hi, "en": emergency_en}}}, {
        "id": "n_end_later", "kind": "end", "label": "End (undecided after clarifying)", "x": 1340, "y": 430,
        "config": {"text": later_hi, "responseMode": "fixed", "textByLanguage": {"hi": later_hi, "en": later_en}}}]

    def hub_edges(hub: str, yes_words: bool, before_emergency: list[dict], clinic: bool = True,
                  person_to: str = "n_handover_bd", more_yes: str = "") -> list[dict]:
        """``before_emergency`` holds the connections that also answer the
        hardship label (a money worry, "hospital"): they stand before the
        emergency edge, the one whose words were said wins, and when none was
        said the earliest one does."""
        rows = []
        if yes_words:
            # Only phrases that state the wish in full. A bare yes word is
            # left out on purpose: a plain "haan"/"ji" is read by the answer
            # options (first option with the affirm signal), and a label made
            # of yes words would also take "achha" for a yes whenever the
            # decision model is not available.
            rows.append({"id": f"e_{hub}__yes", "from": hub, "to": "n_handover_bd",
                         "label": INTEREST_EXPLICIT + ("/" + more_yes if more_yes else "")})
        rows += [{"from": hub, **edge} for edge in before_emergency]
        if clinic:
            rows.append({"id": f"e_{hub}__clinic", "from": hub, "to": "n_msg_clinic", "label": CLINIC_WORDS})
        rows += [
            {"id": f"e_{hub}__not_interested", "from": hub, "to": "n_end_polite",
             "label": lab["not_interested"] + ("/" + REFUSAL_WORDS)},
            {"id": f"e_{hub}__callback", "from": hub, "to": "n_end_callback", "label": lab["callback"]},
            {"id": f"e_{hub}__agent", "from": hub, "to": person_to, "label": lab["agent"]},
            {"id": f"e_{hub}__emergency", "from": hub, "to": "n_end_emergency", "label": EMERGENCY_PHRASES + "/" + EMERGENCY_LABEL},
        ]
        return rows

    unsure = "/".join([UNDECIDED_WORDS, DETAILS_FIRST_WORDS, MONEY_WORRY_WORDS])
    undecided = "/".join([UNDECIDED_WORDS, MONEY_WORRY_WORDS])
    edges = [{"id": "e_n_start__n_hub_greeting", "from": "n_start", "to": "n_hub_greeting"}]
    edges += [
        {"id": "e_n_hub_greeting__listen", "from": "n_hub_greeting", "to": "n_hub_context", "label": LISTEN},
        # A wish stated in reply to the opening line hears the reason for the
        # call and its question first (2026-12-26): nothing has been offered
        # yet, and on the 25 Dec production calls 34 of the 49 transfers
        # straight from the first reply were wrong, 1 was right.
        {"id": "e_n_hub_greeting__interested", "from": "n_hub_greeting", "to": "n_hub_context",
         "label": INTEREST_PHRASES},
    ]
    # Who-is-calling stands first: a question that names nothing of either
    # list ("to main kya karun?", "kyun?") takes the earliest connection that
    # answers the question label, and the fixed line "who + the reason" is
    # that answer. Said once, by the flow, with nothing generated before it.
    edges += hub_edges("n_hub_greeting", yes_words=False, clinic=False, person_to="n_hub_context", before_emergency=[
        {"id": "e_n_hub_greeting__who", "to": "n_hub_context_who", "label": WHO},
        {"id": "e_n_hub_greeting__talk", "to": "n_msg_ack", "label": TALK}])
    edges += [
        {"id": "e_n_hub_greeting__else", "from": "n_hub_greeting", "to": "n_hub_context", "label": "else"},
        {"id": "e_n_msg_ack__n_hub_context_ack", "from": "n_msg_ack", "to": "n_hub_context_ack"},
    ]
    for hub in ("n_hub_context", "n_hub_context_ack", "n_hub_context_who"):
        extra = [{"id": f"e_{hub}__unsure", "to": "n_msg_answer", "label": unsure}]
        if hub == "n_hub_context_ack":
            # This hub can only ask with its whole line (see the node). A reply
            # that only shows the patient is there goes on to the short
            # question, so that the reason is not read out a second time.
            extra.insert(0, {"id": f"e_{hub}__listening", "to": "n_hub_interest", "label": LISTENING_ONLY})
        edges += hub_edges(hub, yes_words=True, before_emergency=extra)
        edges += [{"id": f"e_{hub}__else", "from": hub, "to": "n_end_later", "label": "else"}]
    edges += [{"id": "e_n_msg_answer__n_hub_interest", "from": "n_msg_answer", "to": "n_hub_interest"}]
    edges += hub_edges("n_hub_interest", yes_words=True, before_emergency=[
        {"id": "e_n_hub_interest__undecided", "to": "n_end_later", "label": undecided}])
    edges += [
        {"id": "e_n_hub_interest__else", "from": "n_hub_interest", "to": "n_end_later", "label": "else"},
        {"id": "e_n_msg_clinic__n_hub_connect", "from": "n_msg_clinic", "to": "n_hub_connect"},
    ]
    edges += hub_edges("n_hub_connect", yes_words=True, before_emergency=[
        {"id": "e_n_hub_connect__unsure", "to": "n_msg_answer", "label": DETAILS_FIRST_WORDS},
        {"id": "e_n_hub_connect__undecided", "to": "n_end_later", "label": undecided}])
    edges += [{"id": "e_n_hub_connect__else", "from": "n_hub_connect", "to": "n_end_later", "label": "else"}]
    edges += hub_edges("n_hub_confirm", yes_words=True, clinic=False, more_yes=GO_AHEAD_WORDS, before_emergency=[
        {"id": "e_n_hub_confirm__undecided", "to": "n_end_later", "label": undecided}])
    edges += [{"id": "e_n_hub_confirm__else", "from": "n_hub_confirm", "to": "n_end_later", "label": "else"}]
    return {"nodes": nodes, "edges": edges}


WORKFLOW_ID = "wf_5686468c8884"
WF_ROUTE = f"workflow:{WORKFLOW_ID}"
INTENTS = [
    {"code": "greeting_reply", "name": "Greeting reply", "category": "lead_qualification", "priority": 0,
     # "llm", not "clarify": with "clarify" a first reply the runtime could not
     # read was met with its own fixed line ("... thoda aur bataiye ki aapko
     # kya chahiye?"), which is no way to open a call the bot itself placed.
     # The low threshold lets an unclear first word start the flow as well.
     "fallback_behavior": "llm", "route": WF_ROUTE, "confidence_threshold": 0.2,
     "description": "The patient's FIRST reply to the opening line \"Hello, main Pristyn Care se bol raha hoon.\", "
                    "whatever it is: a hello, yes/ji, \"boliye\", \"bataiye\", small talk, or an unclear, cut-off or "
                    "wrongly transcribed word or fragment. It only shows they are on the line and starts the call "
                    "flow, which then says why Pristyn Care is calling. Never ask them to clarify such a reply.",
     "samples": ["haan boliye", "hello", "ji bataiye", "haan", "haan ji", "ji", "ji haan", "haan bolo", "ji boliye",
                 "boliye", "bataiye", "haan ji bataiye", "theek hai", "theek hoon", "badhiya", "namaste",
                 "aap kaise hain", "tabiyat theek nahi hai",
                 "हाँ बोलिए", "हेलो", "जी बताइए", "हाँ", "हाँ जी", "जी", "हाँ बोलो", "जी बोलिए", "बोलिए", "बताइए",
                 "हाँ जी बताइए", "ठीक है", "नमस्ते", "yes", "yes tell me", "go ahead",
                 # one-word replies the runtime's own word lists do not start a flow on
                 "achha", "accha", "अच्छा", "ok", "okay", "hmm", "bolo", "batao", "kahiye", "haan to"]},
    # Not named "Interested" for the same reason: an archived intent holds it.
    {"code": "lead_confirm", "name": "Wants the consultation", "category": "lead_qualification", "priority": 10,
     "fallback_behavior": None, "route": WF_ROUTE,
     # 2026-12-26: says what it is NOT. On the 25 Dec production calls the
     # model named this intent for "already done", "later" and bare questions.
     "description": "Patient wants the consultation or treatment, wants to talk to the doctor or be connected, or "
                    "talks about the treatment or symptom they still need help with. NOT this: treatment already "
                    "done, 'later' or busy, a question about the call, or words not spoken to the assistant.",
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
                 "i did not make any enquiry", "kara liya", "karwa chuke hain", "ab theek hoon", "dikha liya",
                 "करा लिया", "करवा चुके हैं", "अब ठीक हूँ", "दिखा लिया", "ज़रूरत नहीं है",
                 # a bare no, so that it reaches the flow's polite closing also when it is
                 # the first word the flow hears (after a question asked before the flow)
                 "nahi", "nahi nahi", "नहीं", "no"]},
    {"code": "callback_request", "name": "Call me later", "category": "lead_qualification", "priority": 10,
     "fallback_behavior": None, "route": WF_ROUTE,
     "description": "Patient cannot talk right now (busy, driving, at work) or wants to talk later, also when "
                    "they say they will talk to the doctor later. The flow closes with a callback line.",
     "samples": ["abhi busy hoon", "baad mein call karna", "baad mein baat karte hain", "abhi time nahi hai",
                 "gaadi chala raha hoon", "meeting mein hoon", "kal call karna", "shaam ko call karna",
                 "अभी बिज़ी हूँ", "बाद में कॉल करना", "अभी टाइम नहीं है", "मीटिंग में हूँ", "कल कॉल करना",
                 "call me later", "i am busy right now", "thodi der mein call karna", "abhi nahi, baad mein",
                 "baad mein baat karenge", "थोड़ी देर में कॉल करना", "अभी नहीं, बाद में", "बाद में बात करेंगे",
                 "गाड़ी चला रहा हूँ"]},
    # Without it the model named no intent for an emergency said as the very
    # first words: the assistant then gave the right advice, but outside the
    # flow, and the call stayed open instead of ending on the emergency line.
    {"code": "medical_emergency", "name": "Medical emergency now", "category": "lead_qualification",
     "priority": 5, "fallback_behavior": None, "route": WF_ROUTE,
     "description": "The patient describes a medical emergency happening right now: severe chest pain, cannot "
                    "breathe, heavy bleeding that does not stop, fainting or unconscious, signs of a stroke. The "
                    "flow tells them to get emergency care and ends the call. Being unwell, tired or having a "
                    "bad day ('tabiyat theek nahi hai') is NOT this.",
     "samples": ["seene mein bahut dard ho raha hai", "saans nahi aa rahi hai", "behosh ho raha hoon",
                 "khoon nahi ruk raha", "सीने में बहुत दर्द हो रहा है", "साँस नहीं आ रही है", "बेहोश हो रहा हूँ",
                 "खून नहीं रुक रहा", "i cannot breathe", "severe chest pain"]},
    # The runtime treats a short question it cannot place as unclear and makes
    # the assistant ask "which thing are you asking about?", which then also
    # swallows the patient's next "haan". Its own rule excepts "a clear request
    # to repeat": this intent says that these words are one.
    {"code": "say_again", "name": "Asks to say it again", "category": "lead_qualification", "priority": 15,
     "fallback_behavior": None, "route": WF_ROUTE,
     "description": "The patient did not hear or follow what was just said and wants it again: 'kya?', 'kya bola?', "
                    "'kya ho gaya?', 'kya matlab?', 'phir se boliye', 'samjha nahi'. This is a clear request to "
                    "repeat the last thing said, never an unclear question: it needs no clarification.",
     "samples": ["kya?", "kya bola aapne", "kya ho gaya", "kya matlab", "phir se boliye", "samajh nahi aaya",
                 "dobara boliye", "क्या?", "क्या बोला आपने", "क्या हो गया", "क्या मतलब", "फिर से बोलिए",
                 "समझ नहीं आया", "दोबारा बोलिए", "sorry what", "say that again"]},
    {"code": "call_question", "name": "Question about the call", "category": "lead_qualification", "priority": 20,
     "fallback_behavior": None, "route": WF_ROUTE,
     "description": "Patient asks about the consultation, the cost, the doctor, the clinic or hospital and where it "
                    "is, or where their number came from; or says which city or area they are in.",
     "samples": ["consultation free hai kya", "kitna kharcha hoga", "fees kitni hai", "doctor kaun hai",
                 "clinic kahan hai", "hospital kahan hai", "kaun se doctor hain", "aapka clinic kahan pe hai",
                 "mera number kahan se mila", "insurance chalega kya",
                 "कंसल्टेशन फ्री है क्या", "कितना खर्चा होगा", "फीस कितनी है", "डॉक्टर कौन है", "क्लिनिक कहाँ है",
                 "हॉस्पिटल कहाँ है", "कौन से डॉक्टर हैं", "मेरा नंबर कहाँ से मिला", "is the consultation free",
                 "how much does it cost", "where is the clinic", "which doctor"]},
]


INTENT_KEYS = ("api_connection_id", "confidence_threshold", "description", "entities", "fallback_behavior",
               "name", "optional_entities", "route", "samples", "workflow_id")


# Every intent leads into the one flow, and the flow's own steps read the
# reply by its words and its label. A match the decision model is not sure of
# must therefore still enter the flow: below the threshold the runtime asks
# its own "थोड़ा और बताइए कि आपको क्या चाहिए?" instead ("अभी तबीयत ठीक नहीं है" as
# the first reply, read as a doubtful "Medical emergency now", 2 of 4 runs).
INTENT_THRESHOLD = 0.2


def runtime_intents(threshold: float = INTENT_THRESHOLD) -> list[dict]:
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
    over = overlay()
    if len(sys.argv) > 2:   # a second argument: the other way of answering before the flow has started
        over["system_prompt"] = system_prompt(sys.argv[2])
    Path(sys.argv[1]).write_text(json.dumps(over, ensure_ascii=False, indent=1), encoding="utf-8")
    built = workflow()
    print("nodes", len(built["nodes"]), "edges", len(built["edges"]), "->", sys.argv[1])
