"""``keyterms_auto_scope: names``: an automatic key-term list made only of
names and values, never of the words of ordinary answers.

A flow whose option labels are full of everyday answers gets a list of
exactly those words (48 of 50 for one production flow on 2026-12-23, with 2 of
its 40 place names), leaning recognition toward the words that decide its
branches. The default scope is unchanged; a bot opts in. Flow content here is
synthetic."""

from __future__ import annotations

from tests.unit.test_stt_auto_keyterms import BOT, _Session
from shared.bot_config import _derived_stt_keyterms
from shared.providers.stt.sarvam_keyterms import MAX_KEYTERMS, derive_keyterms

EVERYDAY = ("nahi chahiye/mujhe nahi chahiye/abhi nahi/call back/baad mein call karo/"
            "dekh raha hoon/dekh rahi hoon/abhi chahiye/call karna/नहीं चाहिए/अभी नहीं/कॉल करना")
PLACES = "haan/ji haan/sahi hai/Ravenholm/New Ravenholm/Eastmere/Port Halden/Westbrook"
WORKFLOW = {
    "nodes": [
        {"id": "hub", "kind": "intent", "config": {"options": [{"label": "Northgate"}, {"label": "maybe later"}]}},
        {"id": "ask", "kind": "ask", "config": {"entity": {"synonyms": {
            "gold plan": ["Gold", "गोल्ड प्लान"], "silver plan": ["Silver"],
        }}}},
    ],
    "edges": [
        {"from": "hub", "to": "a", "label": PLACES},
        {"from": "hub", "to": "b", "label": EVERYDAY},
        {"from": "hub", "to": "c", "label": "else"},
    ],
}
INTENTS = [{"samples": ["Mujhe Zentro app ka issue hai", "Where is my order"]}]


def test_the_default_list_is_what_it_was():
    terms = derive_keyterms(workflows=[WORKFLOW], intents=INTENTS, languages=["hi-IN", "en-IN"])
    assert terms == derive_keyterms(
        workflows=[WORKFLOW], intents=INTENTS, languages=["hi-IN", "en-IN"], scope="vocabulary",
    )
    # Everyday answer words recur across labels and lead the default list.
    assert {"chahiye", "call", "dekh"} <= set(terms[:6])


def test_names_scope_holds_names_and_values_only():
    terms = derive_keyterms(
        workflows=[WORKFLOW], intents=INTENTS, languages=["hi-IN", "en-IN"], scope="names",
    )
    assert terms == [
        "Ravenholm", "New Ravenholm", "Eastmere", "Port Halden", "Westbrook",
        "Northgate", "gold plan", "Gold", "गोल्ड प्लान", "silver plan", "Silver", "Zentro",
    ]
    everyday = {"chahiye", "call", "dekh", "abhi", "nahi", "haan", "baad", "karna", "चाहिए", "कॉल"}
    assert not everyday & {word.lower() for term in terms for word in term.split()}


def test_names_scope_keeps_the_limits_and_drops_repeats():
    labels = "/".join(f"Town{chr(65 + i // 26)}{chr(97 + i % 26)}" for i in range(80)) + "/Towna/TownAa"
    terms = derive_keyterms(workflows=[{"edges": [{"label": labels}]}], scope="names")
    assert len(terms) == MAX_KEYTERMS and len(set(terms)) == MAX_KEYTERMS


def test_names_scope_with_nothing_marked_as_a_name_sends_nothing():
    assert derive_keyterms(workflows=[{"edges": [{"label": EVERYDAY}]}], scope="names") == []


def test_the_bot_setting_selects_the_scope():
    session = _Session([(WORKFLOW["nodes"], WORKFLOW["edges"])])
    kwargs = dict(stt_model="saaras:v4", intents=INTENTS, goal_policy={}, languages=["hi-IN", "en-IN"])
    names = _derived_stt_keyterms(session, BOT, stt_settings={"keyterms_auto_scope": "names"}, **kwargs)
    default = _derived_stt_keyterms(session, BOT, stt_settings={}, **kwargs)
    unknown = _derived_stt_keyterms(session, BOT, stt_settings={"keyterms_auto_scope": "everything"}, **kwargs)
    assert names[0] == "Ravenholm" and "chahiye" not in names
    assert "chahiye" in default and default == unknown
    # An operator list still wins, and the switch still turns derivation off.
    assert _derived_stt_keyterms(
        session, BOT, stt_settings={"keyterms": ["Zentro"], "keyterms_auto_scope": "names"}, **kwargs,
    ) == []
    assert _derived_stt_keyterms(
        session, BOT, stt_settings={"keyterms_auto": False, "keyterms_auto_scope": "names"}, **kwargs,
    ) == []
