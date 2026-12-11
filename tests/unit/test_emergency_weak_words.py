"""Synthetic utterances for the platform emergency rule and its workflow precedence."""
import pytest

from shared.orchestration import lang
from shared.orchestration.router import RouteKind, TurnRouter, detect_emergency


@pytest.mark.parametrize("text", [
    "There is an emergency upstairs.",
    "There's an ambulance outside.",
    "Yahan accident ho gaya.",
    "The visitor is having a heart attack.",
    "दरवाज़े पर एम्बुलेंस है।",
])
def test_strong_words_work_without_support(text):
    assert detect_emergency(text)


@pytest.mark.parametrize("text", [
    "Could you call the police for us?",
    "Please send the police to our building quickly.",
    "I need the police at the east gate.",
    "Pulis ko andar bulao.",
    "पुलिस को यहाँ बुलाइए।",
    "Idhar pulis bula do.",
    "पुलिस भेज दो।",
    "Pulis ko bhejiye.",
    "पुलिस चाहिए।",
    "Woh mar rahi hai, madad karo.",
    "बचाओ, वे मर रहे हैं।",
    "Turant aao, ve mar rahe hain.",
    "हेल्प, वो मर रहा है।",
    "Pulis ko phone lagao.",
    "पुलिस को फ़ोन कीजिए।",
    "पुलिस को कॉल लगाइए।",
    "Koi pulis bhej do.",
    "पुलिस जल्दी आए।",
    "फोन लगा दें, पुलिस पास ही है।",
])
def test_request_with_weak_words_is_an_emergency(text):
    assert detect_emergency(text)


@pytest.mark.parametrize("text", [
    "police", "pulis", "पुलिस।", "mar raha", "मर रही।",
    "We live in Police Colony near the fountain.",
    "The shop is on Police Road.",
    "The next stop is Police Junction station.",
    "पुलिस चौकी के पास वाला स्टेशन।",
    "Mera phone mar raha hai.",
    "फिर से लाइन मर रही है।",
    "Jaldi dekho, Kumar raha tha is makaan mein.",
    "मदद मिली थी जब कुमार रहा था यहाँ।",
    "My police verification was yesterday.",
    "पुलिस केस का कागज़ मिला था।",
    "Please send the Metropolice brochure.",
    "जल्दी से नवपुलिसा का पता लिखिए।",
    "पुलिस कॉल का समय दिख रहा है।",
    "पुलिस का फ़ोन मेरे पास है।",
    "The police handbook was helpful.",
    "पुलिसवाले मददगार थे।",
    "पुलिस के कर्मचारी मददगार थे।",
    "Can you send the album by पुलिसवाणी?",
])
def test_ordinary_mentions_and_substrings_stay_out_of_emergency_routing(text):
    assert not detect_emergency(text)


def test_only_supported_weak_word_preempts_the_active_workflow():
    router = TurnRouter(intents=[], has_knowledge_bases=False)
    ordinary = router.decide("police", active_workflow="address")
    assert ordinary.kind == RouteKind.WORKFLOW
    assert ordinary.reason == "active_workflow:address"

    request = router.decide("Please get the police.", active_workflow="address")
    assert request.kind == RouteKind.HANDOFF
    assert request.action == "transfer"
    assert request.reason == "emergency"


@pytest.mark.parametrize("noun", ["call", "phone", "कॉल", "फ़ोन"])
def test_hindi_support_requires_a_verb_with_phone_or_call(noun):
    support = lang.compile_alternation("emergency_weak_support", codes=["hi"])
    assert not support.search(noun)
    assert support.search(f"{noun} kar do")


@pytest.mark.parametrize("pack", lang.packs(), ids=lambda pack: pack.code)
def test_each_packs_emergency_lists_compile_and_weak_patterns_are_separate(pack):
    for category in ("emergency", "emergency_weak", "emergency_weak_support"):
        patterns = getattr(pack, category)
        assert len(lang.compile_any(category, codes=[pack.code])) == len(patterns)
        assert (lang.compile_alternation(category, codes=[pack.code]) is not None) == bool(patterns)
    assert set(pack.emergency).isdisjoint(pack.emergency_weak)
