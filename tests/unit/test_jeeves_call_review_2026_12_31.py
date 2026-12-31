"""Jeeves (bot_44a50e8c4146): the workflow stage of the call review of
2026-12-31 (jeeves/setup/06_call_review_2026_12_31.py).

PRODUCTION cv_040c214f1414: the final read-back hub had no question of its
own per language, so each time it was asked again the Hindi caller heard its
English authoring prompt. cv_9c571f81b5f5: an answer said as a question was
answered and the same question asked again.
"""

import copy
import runpy

import pytest

import shared.orchestration.workflow_engine as wfe

SETUP = runpy.run_path("jeeves/setup/06_call_review_2026_12_31.py", run_name="jeeves_setup_06")
PROMPT = ("Confirm the pickup location, preferred day and any time preference for router uninstall and pickup. "
          "The engineer confirms the actual time. Does that work for you?")
QUESTIONS = {"hi": "क्या ये details सही हैं?", "en": "Does that work for you?", "ta": "இது உங்களுக்கு ஓகேவா?"}


def _readback_hub(node_id):
    return {"id": node_id, "kind": "intent", "config": {
        "prompt": PROMPT, "responseMode": "llm_grounded",
        "readback": {lang: {"intro": "…", "groups": [], "question": q} for lang, q in QUESTIONS.items()},
        "answerOptions": [{"id": "affirm", "to": "n_mark_booked", "meaning": "agrees"}],
    }}


def _flow():
    nodes = [
        {"id": "n_start", "kind": "start", "config": {}},
        {"id": "n_confirm_address", "kind": "intent", "config": {"prompt": "address?", "answerOptions": [
            {"id": "affirm", "to": "n_mark_booked", "signal": "affirm", "meaning": "Confirms this location."},
            {"id": "refusal", "to": "n_mark_booked", "signal": "refusal",
             "meaning": "Wrong pickup location or a plain no to the address question."}]}},
        {"id": "n_select_visit", "kind": "intent", "config": {"prompt": "day?", "answerOptions": [
            {"id": "visit_preference", "to": "n_mark_booked", "meaning": "Gives a preferred day for this visit."},
            {"id": "not_today", "to": "n_mark_booked", "meaning": "Today will not work, no alternative proposed."}]}},
        _readback_hub("n_final_confirm"), _readback_hub("n_final_confirm_2"),
        {"id": "n_mark_booked", "kind": "message", "config": {"silent": True}},
    ]
    edges = [{"id": "e1", "from": "n_final_confirm", "to": "n_mark_booked", "label": "yes/haan"}]
    return nodes, edges


def test_the_read_back_hubs_get_their_own_question_in_every_language_they_read_back_in():
    nodes, edges, changes = SETUP["patch_definition"](*_flow())
    by_id = {n["id"]: n for n in nodes}
    for hub in ("n_final_confirm", "n_final_confirm_2"):
        assert by_id[hub]["config"]["resumePromptByLanguage"] == QUESTIONS
        # what the engine now hands the runtime as the question to ask again
        assert wfe._localized_resume_prompt(by_id[hub], "hi-IN", PROMPT) == "क्या ये details सही हैं?"
        assert wfe._localized_resume_prompt(by_id[hub], "ta-IN", PROMPT) == "இது உங்களுக்கு ஓகேவா?"
        assert wfe._localized_resume_prompt(by_id[hub], "en-IN", PROMPT) == "Does that work for you?"
        assert by_id[hub]["config"]["prompt"] == PROMPT and by_id[hub]["config"]["readback"]     # untouched
    assert sum("resumePromptByLanguage" in line for line in changes) == 2


def test_before_the_patch_the_hindi_caller_was_asked_again_in_english():
    hub = _readback_hub("n_final_confirm")
    assert wfe._localized_resume_prompt(hub, "hi-IN", PROMPT) == PROMPT


def test_the_two_options_say_that_a_question_can_be_the_answer():
    nodes, _, changes = SETUP["patch_definition"](*_flow())
    by_id = {n["id"]: n for n in nodes}
    options = {hub: {o["id"]: o for o in by_id[hub]["config"]["answerOptions"]}
               for hub in ("n_confirm_address", "n_select_visit")}
    changed = options["n_confirm_address"]["refusal"]
    assert "question" in changed["meaning"] and changed["meaning"].endswith("Or a plain no.")
    assert changed["to"] == "n_mark_booked" and changed["signal"] == "refusal"         # only the meaning changed
    assert "even if the reply also complains or asks" in options["n_select_visit"]["visit_preference"]["meaning"]
    before = {o["id"]: o for n in _flow()[0] if n["id"] in options for o in n["config"]["answerOptions"]}
    assert options["n_confirm_address"]["affirm"] == before["affirm"]
    assert options["n_select_visit"]["not_today"] == before["not_today"]
    assert len(changes) == 4
    # the engine reads at most this much of a meaning: nothing of these may be cut off
    assert SETUP["MAX_MEANING_CHARS"] == wfe._MAX_OPTION_MEANING_CHARS
    read = wfe._answer_options(by_id["n_confirm_address"], {"n_mark_booked"})["refusal"]["meaning"]
    assert read == changed["meaning"]                                                   # reaches the model whole


def test_the_patch_is_idempotent_and_leaves_everything_else_alone():
    nodes, edges = _flow()
    once_nodes, once_edges, _ = SETUP["patch_definition"](nodes, edges)
    twice_nodes, twice_edges, changes = SETUP["patch_definition"](once_nodes, once_edges)
    assert changes == [] and twice_nodes == once_nodes and twice_edges == once_edges == edges
    touched = {"n_final_confirm", "n_final_confirm_2", "n_confirm_address", "n_select_visit"}
    assert [n for n in once_nodes if n["id"] not in touched] == [n for n in nodes if n["id"] not in touched]
    assert nodes == _flow()[0]                                                          # the input is not mutated


@pytest.mark.parametrize("damage", ["no_hub", "no_readback", "no_option"])
def test_a_flow_without_the_expected_hubs_is_refused(damage):
    nodes, edges = copy.deepcopy(_flow())
    if damage == "no_hub":
        nodes = [n for n in nodes if n["id"] != "n_final_confirm_2"]
    elif damage == "no_readback":
        next(n for n in nodes if n["id"] == "n_final_confirm")["config"].pop("readback")
    else:
        next(n for n in nodes if n["id"] == "n_select_visit")["config"]["answerOptions"].pop(0)
    with pytest.raises(ValueError):
        SETUP["patch_definition"](nodes, edges)
