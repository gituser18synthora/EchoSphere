"""Reading a reply to "which city are you in?": the place is taken from
where it stands in the sentence, and a reply that names none is not a place.

Production 2026-12-23: "I am busy", "Call me tomorrow" and "I cannot hear
you" were recorded as the caller's city and transferred. Place names here are
real towns or invented ones; no call data."""
from __future__ import annotations

import pytest

from shared.orchestration.lang.place_answers import AMBIGUOUS, NO_PLACE, non_answer, read_place

PLACES = [
    # the sentences of the review, word for word
    ("I am from New Delhi.", "New Delhi"),
    ("Main Greater Noida se bol raha hoon.", "Greater Noida"),
    ("Nahi, Delhi se nahi Jaipur se.", "Jaipur"),
    ("Mera ghar Navi Mumbai mein hai.", "Navi Mumbai"),
    ("Main abhi Bangalore mein hoon.", "Bangalore"),
    ("No, I'm from Jaipur", "Jaipur"),
    # a bare name, with and without the small words around it
    ("Meerut", "Meerut"), ("Old Westbrook", "Old Westbrook"), ("ji Meerut", "Meerut"),
    ("Hmm Meerut", "Meerut"), ("Jaipur hai", "Jaipur"), ("it's Pune", "Pune"),
    ("Pune only", "Pune"), ("sir Aligarh", "Aligarh"), ("Thane side", "Thane"),
    ("Greater Noida West", "Greater Noida West"),
    # sentences in English, Hinglish and Hindi
    ("main Westbrook se", "Westbrook"), ("Patna se", "Patna"),
    ("Indore se bol raha hoon ji", "Indore"),
    ("I'm calling from Navi Mumbai right now", "Navi Mumbai"),
    ("I live in Sector 62 Noida", "Sector 62 Noida"),
    ("मैं जयपुर से बोल रहा हूँ", "जयपुर"), ("जयपुर", "जयपुर"),
    ("मेरा घर नवी मुंबई में है", "नवी मुंबई"),
    # a correction: the place turned down is not the place
    ("Delhi nahi Jaipur", "Jaipur"), ("not Delhi, Jaipur", "Jaipur"),
    ("Nahi, Delhi se nahi Aligarh se.", "Aligarh"),
    ("दिल्ली से नहीं, जयपुर से", "जयपुर"),
    # a place said in parts is one place
    ("Jaipur, Rajasthan", "Jaipur, Rajasthan"), ("Mumbai. Andheri mein.", "Mumbai, Andheri"),
    ("I stay in Whitefield, Bangalore", "Whitefield, Bangalore"),
]


@pytest.mark.parametrize("text,place", PLACES)
def test_the_place_is_read_from_the_sentence(text, place):
    reading = read_place(text)
    assert (reading.value, reading.reason) == (place, "")


NOT_PLACES = [
    "I am busy", "Call me tomorrow", "I cannot hear you", "Call me tomorrow.", "Main abhi busy hoon.",
    "Aapki awaaz nahi aa rahi.", "Karwana hai.", "Mujhe nahi pata.", "करवाना है।", "मुझे नहीं पता",
    "I was only asking what this call is about today", "book it", "an appointment please",
    "Hmm, I really don't know.", "I'm in the car", "I am at home", "what", "kya", "haan", "Hello?",
    "I don't want it", "nahi chahiye", "who is this", "kaun bol raha hai", "tell me",
    "Aap kahan se bol rahe hain", "where are you calling from", "from where", "Hmm",
    "agent se baat karao", "treatment ke baare mein batao", "kitna paisa lagega",
    "aaram se boliye", "sach mein", "main raste mein hoon", "office se bol raha hoon",
    "main gaadi mein hoon", "abhi duty par hoon", "kis wajah se", "aapki taraf se",
]


@pytest.mark.parametrize("text", NOT_PLACES)
def test_a_reply_that_names_no_place_is_not_a_place(text):
    reading = read_place(text)
    assert reading.value == "" and reading.reason == NO_PLACE


@pytest.mark.parametrize("text,declined", [
    ("I'm not from Delhi", "Delhi"), ("Delhi se nahi hoon", "Delhi"), ("main Delhi mein nahi rehta", "Delhi"),
])
def test_a_place_only_turned_down_is_no_answer(text, declined):
    reading = read_place(text)
    assert reading.value == "" and reading.reason == NO_PLACE and reading.declined == (declined,)


@pytest.mark.parametrize("text", [
    "main Delhi se hoon lekin abhi Jaipur mein rehta hoon", "Delhi ya Noida", "Delhi or Gurgaon",
])
def test_two_places_claimed_at_once_are_asked_about_not_guessed(text):
    assert read_place(text) == ("", AMBIGUOUS, ())


def test_nothing_is_made_up():
    for text, _ in PLACES:
        value = read_place(text).value
        for part in value.split(", "):
            assert part in text


def test_the_longest_place_is_bounded():
    assert read_place("Meerut Cantt Sadar Lalkurti East").value == ""
    assert read_place("Meerut Cantt Sadar Lalkurti East", max_words=5).value == "Meerut Cantt Sadar Lalkurti East"


def test_a_script_without_word_lists_is_read_only_as_a_bare_name():
    assert read_place("மதுரை").value == "மதுரை"
    assert read_place("ಬೆಂಗಳೂರು ನಗರ").value == "ಬೆಂಗಳೂರು ನಗರ"
    assert read_place("எனக்கு இப்போது நேரம் இல்லை நாளை அழைக்கவும்").reason == NO_PLACE


NON_ANSWERS = [
    ("Call me tomorrow.", "callback"), ("call me later", "callback"), ("I'll call you back", "callback"),
    ("please call back in the evening", "callback"), ("baad mein call karo", "callback"),
    ("kal call karna", "callback"), ("कल कॉल करना", "callback"), ("बाद में बात करते हैं", "callback"),
    ("baad mein", "callback"), ("not a good time", "callback"),
    ("I am busy", "busy"), ("Main abhi busy hoon.", "busy"), ("I'm in a meeting", "busy"),
    ("abhi time nahi hai", "busy"), ("मैं अभी मीटिंग में हूँ", "busy"), ("अभी व्यस्त हूँ", "busy"),
    ("gaadi chala raha hoon", "busy"), ("I am driving", "busy"),
    ("I cannot hear you", "cannot_hear"), ("can't hear anything", "cannot_hear"),
    ("Aapki awaaz nahi aa rahi.", "cannot_hear"), ("kuch sunai nahi de raha", "cannot_hear"),
    ("आपकी आवाज़ नहीं आ रही", "cannot_hear"), ("आवाज कट रही है", "cannot_hear"),
    ("your voice is breaking", "cannot_hear"), ("sunai nahi de raha", "cannot_hear"),
    ("why should I tell you", "refusal"), ("nahi bataunga", "refusal"), ("main kyun bataun", "refusal"),
    ("नहीं बताऊंगा", "refusal"), ("I don't want to tell", "refusal"),
]


@pytest.mark.parametrize("text,reason", NON_ANSWERS)
def test_what_is_said_instead_of_an_answer_is_named(text, reason):
    assert non_answer(text) == reason


@pytest.mark.parametrize("text", [text for text, _ in PLACES] + [
    "Kalyan", "Kalol", "Busywell", "Callington", "Baadmer se", "haan", "nahi", "yes", "Meerut se hoon",
])
def test_a_place_answer_is_not_taken_for_something_said_instead(text):
    assert non_answer(text) is None
