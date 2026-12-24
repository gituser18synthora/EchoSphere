"""A refusal or a statement about calls is not a request to stop calling."""

import pytest
from pipecat.frames.frames import UserStartedSpeakingFrame

from shared.orchestration.phrases import canned
from shared.orchestration.router import detect_do_not_call
from tests.closing_playback import finish_playback
from tests.unit.test_closing_lifecycle import call, events, finish_turn, spoken
from tests.unit.test_workflow_closing import DOWN, cleanup, endings, short_close_grace  # noqa: F401


REFUSAL = "मैं यह भुगतान कभी नहीं करूँगा।"
REQUEST = "कृपया आगे से फ़ोन नहीं करना।"


@pytest.mark.parametrize("text", [
    REFUSAL,
    "Main yeh payment kabhi bhi nahi karungi.",
    "Meri galti thi, main dobara nahi karunga.",
    "माफ़ कीजिए, मैं दुबारा नहीं करूँगी।",
    "Main woh transfer phir se nahi kar sakta.",
    "गलती मेरी थी, फिर से नहीं करूंगा।",
    "Maaf kijiye, aage se nahi karungi.",
    "मैं आगे से नहीं करता, आप भरोसा रखें।",
    "Main kabhi phone nahi karta.",
    "रसीद के लिए मैं दोबारा कॉल नहीं करूँगा।",
    "मुझे वही भुगतान दोबारा नहीं करना।",
    "Mujhe dubara phone na karna pade, raseed bhej dena.",
    "मुझे फिर से कॉल ना करना पड़े इसलिए पता लिख लीजिए।",
    "Mujhe aage se phone nahi karna hai.",
    "मुझे दोबारा फोन नहीं करना था।",
    "Unko dobara call mat karna tha.",
    "वहाँ फिर से फोन मत करना था।",
    "phone mat kar diya tha",
    "call mat kar to…",
    "Agar ve phir se phone nahi karein to main daftar jaunga.",
    "अगर वे फिर से फोन नहीं करें तो हम दफ़्तर जाएँगे।",
    "Agar aap call nahi karein to main khud pooch lunga.",
    "Aapne kaha call mat karna to maine phone nahin lagaya.",
    "अगर वे दुबारा न करें तो मुझे बता देना।",
    "Agar woh phir se nahi karein to main khud kar lunga.",
    "Mujhe phir se na karna pade, form sambhal ke rakhna.",
    "मैं चाहता हूँ कि वह दोबारा फोन ना करे।",
    "उसे बता दें कि वह फिर से नहीं करे।",
])
def test_statements_are_not_contact_revocations(text):
    assert not detect_do_not_call(text)


@pytest.mark.parametrize("text", [
    REQUEST,
    "कॉल मत करो", "phone mat karna", "मत करना कॉल",
    "phone mat kar", "मुझे कॉल मत कर", "दोबारा फोन मत कर",
    "mat karo phone", "फोन मत करना", "call mat kariye",
    "callमत करना", "फोनमत करो",
    "dobara se call nahi karna", "dubara mat karo", "doobara mat kijiye",
    "phir mat karna", "phir se na karein", "fir mat kariye", "fir se mat karo",
    "firse mat karna", "aage mat karo", "aage se nahi kijiye",
    "kabhi mat karna", "kabhi bhi na kariye", "kabhi bhi phone nahi karna",
    "दोबारा मत कीजिए।", "दुबारा मत करना।", "दूबारा मत करो।",
    "फिर मत करिए।", "फिर से ना करें।", "फिरसे मत करना।", "फ़िर मत कीजिए।",
    "आगे मत करना।", "आगे से मत कीजिएगा।", "कभी मत करो।", "कभी भी न करिए।",
    "आप दुबारा कॉल नहीं करें।", "दोबारा फ़ोन ना कीजिए।", "दोबारा \u095eोन नहीं करना।",
    "Doobara phone na karna.", "Aage se call nahi karein.", "phir se phone mat kijiye",
    "Is number par phir phone na karein.",
])
def test_requests_to_stop_calling(text):
    assert detect_do_not_call(text)


@pytest.mark.parametrize("text", [
    "Please take me off the weekend roster.",
    "Can you take me off hold?",
    "They promised to take me off kitchen duty.",
    "I cannot find the unsubscribe button.",
    "I want to unsubscribe from the recipe digest.",
    "Please take me off, please.",
])
def test_english_opt_out_needs_a_target_or_a_whole_request(text):
    assert not detect_do_not_call(text)


@pytest.mark.parametrize("text", [
    "take me off your list", "take me off the calling list",
    "Could you take me off your contact list?", "Take me off these calls.",
    "Please take me off of your list.",
    "Take me off.", "Please, take me off.", "Take me off, please!",
    "Unsubscribe", "Please unsubscribe me.", "Unsubscribe, please.",
    "Unsubscribe me from your call list.", "Please unsubscribe me from these calls.",
    "Please unsubscribe my number.", "Please unsubscribe me from your marketing calls.",
    "Please remove this number.", "Stop these calls.", "Do not phone me.",
])
def test_english_contact_requests(text):
    assert detect_do_not_call(text)


async def test_payment_refusal_reaches_the_active_workflow():
    brain, workflow, _ = call()
    brain._recorder.disposition = None
    try:
        await brain.process_frame(UserStartedSpeakingFrame(), DOWN)
        await finish_turn(brain, REFUSAL)
        assert [turn["user_text"] for turn in workflow.calls] == [REFUSAL]
        assert not events(brain, "call_control") and not events(brain, "closing_started")
        assert brain._recorder.disposition is None
        assert not brain._recorder.call_state.get("last_disposition")
        assert not brain._dnc and not brain._closing and not endings(brain)
        assert brain._close_intent is None and brain._pending_workflow_close is None
    finally:
        await cleanup(brain)


async def test_stop_calling_request_ends_the_call_after_playback():
    brain, workflow, _ = call()
    try:
        await brain.process_frame(UserStartedSpeakingFrame(), DOWN)
        await finish_turn(brain, REQUEST)
        assert not workflow.calls
        assert events(brain, "call_control") == [{"action": "do_not_call"}]
        assert brain._recorder.disposition == brain._recorder.call_state["last_disposition"] == "do_not_call"
        assert spoken(brain) == [canned("dnc_ack", brain._conversation_language)]
        await finish_playback(brain)
        assert [frame.reason for frame in endings(brain)] == ["do_not_call_request"]
    finally:
        await cleanup(brain)


# ── somebody else's words, quoted ────────────────────────────────────────────


@pytest.mark.parametrize("text", [
    "he said do not call me again and put the phone down",
    "She told me never call again.",
    "the agent said stop calling me and hung up",
    "someone was saying don't call again",
    "usne kaha dobara call mat karna",
    "wo bol raha tha dobara phone mat karna",
    "उसने कहा दोबारा कॉल मत करना",
    "उन्होंने बोला कि दोबारा कॉल मत कीजिए",
])
def test_a_quoted_request_is_not_the_callers_own(text):
    assert not detect_do_not_call(text)


@pytest.mark.parametrize("text", [
    "I told you do not call me again",
    "maine kaha tha dobara call mat karna",
    "मैंने बोला था दोबारा कॉल मत करना",
    # A quote in one sentence and the caller's own request in the next.
    "He said you called. Do not call me again.",
    "wo ghar pe nahi hai. dobara call mat karna",
    "she said you keep ringing, so stop calling me. Do not call again.",
])
def test_the_callers_own_request_still_counts_beside_a_quote(text):
    assert detect_do_not_call(text)
