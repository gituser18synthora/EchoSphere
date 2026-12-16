"""Only an explicit request can take the fast path out of an active call."""

import pytest
from pipecat.frames.frames import UserStartedSpeakingFrame, UserStoppedSpeakingFrame

from shared.orchestration.phrases import canned
from shared.orchestration.router import detect_hangup
from tests.closing_playback import finish_playback
from tests.unit.test_brain_workflow_routing import transcript
from tests.unit.test_closing_lifecycle import call, events, finish_turn, spoken
from tests.unit.test_workflow_closing import DOWN, cleanup, endings, short_close_grace  # noqa: F401


@pytest.mark.parametrize("request_text,ordinary", [
    ("फोन रखो ना", "फोन ना रखो"),
    ("phone rakho na", "phone na rakho"),
    ("नहीं, फोन काट दो", "फोन नहीं काटना"),
    ("Nahi, phone cut kar do", "phone cut nahi karna"),
    ("कॉल कट कर दो", "कॉल कट कर दो तो"),
    ("call cut kar do", "call cut kar do toh"),
    ("you may hang up", "why did you hang up"),
])
def test_the_position_of_the_words_matters(request_text, ordinary):
    assert detect_hangup(request_text)
    assert not detect_hangup(ordinary)


@pytest.mark.parametrize("command,retraction", [
    ("फोन काट दो", "फोन काट दो। रुको, फोन नहीं काटो"),
    ("phone cut karo", "phone cut karo. ruko, cut na karo"),
    ("hang up", "hang up. no wait, don't hang up"),
])
def test_retraction_cancels_an_otherwise_clear_request(command, retraction):
    assert detect_hangup(command)
    assert not detect_hangup(retraction)


@pytest.mark.parametrize("text", [
    # An explicit object also works inside a longer sentence.
    "फोन काटो", "कॉल काट दीजिए", "call cut karo", "कॉल को कट कर दो",
    "phone kaat dena", "फ़ोन काट दीजिएगा।",
    "kaam ho gaya, phone ko ab kaat do", "बात हो गई, फ़ोन अब काट दीजिये।",
    "Nahi phone cut kar do", "nahi chahiye, phone kat kar do",
    "नहीं फोन काट दो", "नहीं, कट करो", "nahi, cut karo",
    "नहीं फ़ोन अब काट दो", "नहीं चाहिए, कॉल कट कर दीजिए।",
    "phone kaato", "phone tum abhi cut karo", "कॉल आप काटिए।",
    "phone kaat do na", "कॉल काट दो ना।", "call कट कर दो",
    # With no object, cut is the whole reply, including optional address words.
    "कट करो भाई", "cut kar do", "और कट कर दो अब", "are, kaat do yaar",
    "काट दो ना", "nahi, cut kar do", "call ko cut kr do",
    "हाँ जी, काट दो प्लीज।", "accha ji cut kar dijiye sir", "बस काट दीजिए।",
    # Keep requires the phone.
    "फोन रख दो", "phone rakhiye", "फोन नीचे रख दीजिए", "फोन रखिए।",
    "phone rakhiye na",
    "ab phone neeche rakh do", "abhi phone rakh dijiye", "फ़ोन को आप रख दो।",
    # Close, finish and disconnect.
    "कॉल बंद करो", "phone band kar do", "कॉल खत्म करो", "call disconnect kar do",
    "call khatam karo", "कॉल ख़त्म कर दीजिए।", "कॉल डिस्कनेक्ट कीजिए।",
    "फोन डिसकनेक्ट कर दो", "phone bandh kijiye", "disconnect karo",
    "डिस्कनेक्ट कर दीजिए।", "bas ab band karo", "बस अब बंद कर दो।",
    # The verb may precede the object.
    "काट दो फोन", "rakh do phone", "रख दीजिए फ़ोन।", "kaat do call",
    "रखो ना फोन", "काट दो ना फोन", "rakho na phone", "kaat do na phone",
    # A bare verb or a clipped request is the whole reply.
    "चल फोन रख", "phone kaat yaar", "call cut", "call disconnect",
    "chalo phone rakh", "ठीक है, कॉल कट।", "कॉल डिस्कनेक्ट", "जी फोन काट",
    "ab phone band kar", "कॉल कट कर भाई", "call disconnect kar",
    "call disconnect guru", "phone rakh boss", "फोन रखो भैया", "फोन रख भैया",
    "call cut madam", "cut kar do ma'am", "kaat do bhaiya", "call disconnect bro",
    "phone kaat dost", "कॉल कट मैडम", "फोन रख बॉस", "काट दो दोस्त",
    # The caller announces their own action or asks to leave.
    "फोन रख रहा हूँ", "काट रही हूँ", "main call cut kar raha hoon", "फोन रख देता हूँ",
    "ठीक है, रखता हूँ", "फोन कट करूँ?", "cut karu", "cut karoon?",
    "फोन रखूँ?", "फोन रख दूँ?", "phone rakh doon?", "phone rakhu?",
    "main phone rakhun?", "अब मैं फ़ोन रख दूं?",
    "main phone rakh rahi hun", "kaat raha hoon", "phone rakh deta hoon",
    "theek hai, rakhti hoon", "मैं कॉल कट कर रही हूँ।", "ठीक है, काट रहा हूँ।",
    "aap phone rakh sakte hain", "तुम फोन काट सकती हो",
    "आप फोन रख सकते हैं", "tum phone kaat sakti ho", "आप कॉल कट कर सकते हैं।",
    "phone ab aap rakh sakte hain", "फोन तुम काट सकती हो।",
    "phone rakh sakte ho", "कॉल कट कर सकते हो।",
])
def test_hindi_and_hinglish_requests(text):
    assert detect_hangup(text)


@pytest.mark.parametrize("text", [
    # Agreeing to a deduction or keeping the handset.
    "हाँ काट लो", "kaat lijiye", "ठीक है काट लो", "फोन रख लो", "phone rakh lijiye",
    "कॉल काट लीजिए", "फोन रख लीजिए", "फोन रख लीजिये", "phone rakh lo",
    # An unqualified question about keeping something needs context.
    "रख दूँ?", "रखूँ?", "rakh doon?", "rakhu?", "ticket rakh doon?",
    # Negation on either side of the verb or before the light verb.
    "फोन मत काटो", "phone mat kaato", "na kaatein", "काटना मत",
    "cut mat karo", "कट नहीं करना", "cut na karo", "फोन नहीं काटो",
    "नहीं कट करो", "nahi kaato", "nahi cut karo", "नहीं काटो", "nahi kat karo",
    "phone cut na karo", "कॉल कट ना करो", "phone rakho mat", "फोन रखो मत",
    "call cut karna nahi", "फोन रखना नहीं", "phone nahi rakho",
    "mat phone kaat do", "मत फ़ोन काटो", "call band na karo",
    # An auxiliary, a condition, or someone else's instructions.
    "फोन काट देना चाहिए था", "phone kaat dena chahiye tha",
    "फोन काट देना सही नहीं है।", "phone cut karna band karo", "कॉल कट करना मना है।",
    "phone cut kar do to dobara kaise baat hogi", "अगर आप कॉल काट दो तो क्या होगा?",
    "agar aap phone kaat do", "उसने बोला फोन रखो", "usne bola phone rakho",
    "उसने कहा कि कॉल कट कर दो।", "unhone kaha ki phone kaat do",
    "usne kaha ki main phone rakh raha hoon", "अगर मैं फोन रख देता हूँ तो क्या होगा?",
    "वो बोल रहा था फोन रख दो", "vo bol raha tha phone rakh do",
    "woh keh rahi thi phone rakho", "kehta hai ki call cut kar do",
    "woh kah rahi thi phone kaat do", "वह बोलता है फोन रखो", "वे कह रहे थे फोन काट दो",
    # States, dropped calls, other people's actions and complaints.
    "मेरा फोन बंद था", "technician ka phone band aa raha hai", "कॉल कट हो गई थी",
    "फोन रखा हुआ है टेबल पर", "मेरा फ़ोन बंद है।", "call kat gaya",
    "फोन रख के चला गया", "mera phone rakh ke chale gaye", "कॉल कट जाती है",
    "baar baar phone cut kar dete ho", "बार बार फोन कट कर देते हो",
    "aap call kat karne lagti ho", "कॉल कट कर रहे हो", "उसने फोन रख दिया",
    "phone kaat diya tha", "call disconnect ho gaya", "कॉल डिस्कनेक्ट हो गई।",
    "call cut kar ke baad mein baat karte hain", "फोन बंद कर के रखा है।",
    "वह फोन रख रहा है", "vo phone kaat sakte hain", "कॉल कट रही है",
    "वे फोन रखते हैं", "call cut karu naka", "कॉल कट झाला",
    # The same verb can apply to an account, a booking or a device setting.
    "account se kaat do", "खाते से काट दो", "connection band kar do",
    "number band kar dijiye", "line band kar do", "लाइन बंद कर दो",
    "speaker pe rakhiye", "theek hai rakh do", "ठीक है रख दो",
    "मेरा टिकट रख दो", "bas SMS band karo", "फोन स्पीकर पर रख दो",
    "इसे रख दो फोन के पास", "rakh do phone ke paas", "likh kar rakh do phone number",
    "मैं केक काट रही हूँ", "mujhe bill se cut kar do", "discount kar do",
    "bye", "अच्छा चलो", "okay bye",
])
def test_ordinary_speech_with_call_or_action_words(text):
    assert not detect_hangup(text)


def test_a_report_in_a_previous_sentence_does_not_veto_a_new_request():
    assert detect_hangup("वो बोल रहा था। फोन रख दो।")


@pytest.mark.parametrize("language,native,roman,mixed", [
    ("mr", "कॉल कट करू नका", "call cut karu naka", "call cut झाला"),
    ("ml", "കോൾ കട്ട് ചെയ്യല്ലേ", "call cut cheyyalle", "call cut ചെയ്യരുത്"),
    ("ta", "கால் கட் பண்ணாதீங்க", "call cut pannadheenga", "call cut பண்ணாதீங்க"),
    ("te", "కాల్ కట్ చేయకండి", "call cut cheyakandi", "call cut చేయకండి"),
    ("gu", "કોલ કટ ન કરો", "call cut na karo", "call cut ન કરો"),
    ("pa", "ਫੋਨ ਨਾ ਕੱਟੋ", "phone na katto", "call cut ਨਾ ਕਰੋ"),
    ("bn", "কল কাটবেন না", "call cut korben na", "call cut করবেন না"),
    ("kn", "ಕಾಲ್ ಕಟ್ ಮಾಡಬೇಡಿ", "call cut madabedi", "call cut ಮಾಡಬೇಡಿ"),
])
def test_loan_words_do_not_override_another_language(language, native, roman, mixed):
    for text in (native, roman, mixed):
        assert not detect_hangup(text), (language, text)


@pytest.mark.parametrize("text", [
    "please hang up", "okay thanks, cut the call", "drop the call", "disconnect",
    "No, please end this call.", "Thank you, bye, hang up.", "Alright, just disconnect the phone.",
    "I have the address. Please hang up now.", "That's all; now end the call.",
    "can you hang up", "you can hang up", "let me hang up", "I'll end the call",
    "I want to end the call", "Could you please disconnect the call?",
    "When you have finished recording you may hang up.", "After the tone, you may hang up.",
    "Once your message is complete you may hang up or press two.",
    "Once you finish, you may hang up at any time.",
    "I'm hanging up", "I am ending the call", "I’m hanging up now.",
    "I'm ending the call because we're done.", "Please disconnect me.",
    "hang up because I am busy",
    "cut the phone", "keep the phone", "keep the phone down", "put the phone down",
    "okay, keep the phone", "please cut the phone", "you can keep the phone now",
    "Please repeat the reference and then hang up.",
    "Read back my code and hang up.",
])
def test_english_requests_and_voicemail_permission(text):
    assert detect_hangup(text)


@pytest.mark.parametrize("text", [
    "don't hang up", "why did you hang up", "did you cut the call", "he will cut the call",
    "the technician told me to hang up", "I didn't hang up", "if you hang up",
    "before you hang up", "should I hang up or wait", "Please do not disconnect.",
    "I don't want to end the call.", "Don't cut the call, please.", "He said I should hang up.",
    "How can you hang up on me?", "I was hanging up a coat.", "I didn't end the call.",
    "Please disconnect my broadband.", "Hang up the jacket.", "I can repeat it and hang up.",
    "You may hang up your coat here.", "You may disconnect your computer now.",
    "He told me to repeat the reference and hang up.",
    "The phone will disconnect.", "Do you want to end the call?", "Hang up or wait?",
    "I'll end the call when I'm done", "you can hang up after you confirm the address",
    "can you hang up when the technician arrives", "I will hang up after this",
    "keep the phone with you", "keep the phone on charge", "cut the phone bill",
    "stop the phone", "drop the phone", "end the phone", "put the phone on the table",
    "He asked me to cut the phone.", "Don't put the phone down.",
])
def test_english_questions_reports_and_prohibitions(text):
    assert not detect_hangup(text)


@pytest.mark.parametrize("text", ["कल मेरा फोन बंद था।", "कॉल कट करू नका", "कॉल कट झाला"])
async def test_statement_or_prohibition_reaches_the_active_workflow(text):
    brain, workflow, _ = call()
    try:
        await brain.process_frame(UserStartedSpeakingFrame(), DOWN)
        await finish_turn(brain, text)
        assert [turn["user_text"] for turn in workflow.calls] == [text]
        assert not events(brain, "call_control") and not events(brain, "closing_started")
        assert brain._close_intent is None and brain._pending_workflow_close is None
        assert not brain._closing and not endings(brain)
    finally:
        await cleanup(brain)


async def test_explicit_request_starts_goodbye_on_the_final_and_ends_after_playback():
    brain, workflow, _ = call()
    try:
        await brain.process_frame(UserStartedSpeakingFrame(), DOWN)
        await brain.process_frame(transcript("नहीं, फोन काट दो"), DOWN)
        assert events(brain, "closing_started") == [{"close": "hangup"}]
        assert spoken(brain) == [canned("hangup_ack", brain._conversation_language)]
        assert not events(brain, "call_control")
        await brain.process_frame(UserStoppedSpeakingFrame(), DOWN)
        await finish_playback(brain)
        assert not workflow.calls
        assert events(brain, "call_control") == [{"action": "hangup"}]
        assert [frame.reason for frame in endings(brain)] == ["caller_hangup_request"]
    finally:
        await cleanup(brain)
