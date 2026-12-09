"""Trace contracts at the real recorder boundary, independent of trace helpers."""

import ast
from copy import deepcopy
from functools import wraps
import hashlib
import json
from pathlib import Path

import pytest

from tests.golden.brain import harness
from tests.golden.brain.cases import CASES


_STEP5_SHA256 = "32f0cdfa3b30775e1e1f50fb6b3f436ff9846cbabef5845c08135f5ecb782d17"
_EVENT = "turn_understanding"
_STAGES = (
    "route", "guardrail", "identifier_capture", "deterministic_fast_path",
    "deterministic_answer", "identity_rule", "decision_engine", "fallback_classifier",
    "regex_signal_fallback", "hold_reconciliation", "wording_only_wait",
    "context_clarification_return", "context_clarification_followup",
    "ambiguous_workflow_answer", "identity_reask_before_entry", "entry_fallback",
)
_UNDERSTANDING_STAGES = {
    "identifier_capture", "deterministic_fast_path", "deterministic_answer",
    "identity_rule", "decision_engine", "fallback_classifier",
    "regex_signal_fallback", "wording_only_wait",
}


def _case(name):
    return deepcopy(next(case for case in CASES if case["name"] == name))


def _capture_trace(monkeypatch, *, configure=None, say_entries=None):
    """Observe the recorder without changing the harness's normalization."""
    captured = []
    original_builder = harness.make_agentic_brain

    def build(**kwargs):
        brain = original_builder(**kwargs)
        original_add_event = brain._recorder.add_event

        @wraps(original_add_event)
        def add_event(kind, **data):
            if kind == _EVENT:
                captured.append(deepcopy(data))
            return original_add_event(kind, **data)

        brain._recorder.add_event = add_event
        if say_entries is not None:
            original_say = brain._say

            @wraps(original_say)
            async def say(*args, **kwargs):
                say_entries.append(deepcopy(captured))
                return await original_say(*args, **kwargs)

            brain._say = say
        if configure is not None:
            configure(brain)
        return brain

    monkeypatch.setattr(harness, "make_agentic_brain", build)
    return captured


def _assert_schema(event):
    assert set(event) == {
        "route_decided_by", "understood_by", "stages", "overruled", "decision_latency_ms",
        "classifier_latency_ms",
    }
    assert event["route_decided_by"] in _STAGES
    assert isinstance(event["stages"], list) and event["stages"]
    positions = []
    for entry in event["stages"]:
        assert set(entry) == {"stage", "outcome", "source", "reason"}
        assert all(isinstance(value, str) and value for value in entry.values())
        assert entry["outcome"] in {"decided", "passed"}
        positions.append(_STAGES.index(entry["stage"]))
    assert positions == sorted(positions), "Trace order must follow execution precedence"
    decided = [entry["stage"] for entry in event["stages"] if entry["outcome"] == "decided"]
    understood = [stage for stage in decided if stage in _UNDERSTANDING_STAGES]
    assert event["understood_by"] == (understood[-1] if understood else None)
    assert isinstance(event["overruled"], list)
    for entry in event["overruled"]:
        assert set(entry) == {"stage", "by", "what"}
        assert all(isinstance(value, str) and value for value in entry.values())
        assert entry["stage"] in _STAGES and entry["by"] in _STAGES
        assert entry["what"] in {"route", "signal", "block"}
    for field in ("decision_latency_ms", "classifier_latency_ms"):
        assert event[field] is None or (
            isinstance(event[field], (int, float)) and not isinstance(event[field], bool)
        )


def test_removing_trace_restores_the_exact_step5_recording():
    document = harness.load_recordings()
    assert len(document["cases"]) >= 297
    document["cases"] = document["cases"][:297]
    removed = 0
    for row in document["cases"]:
        expected = row["expected"]
        turns = expected["turns"] if "turns" in expected else [expected]
        for turn in turns:
            trace_events = [entry for entry in turn["events"] if entry["event"] == _EVENT]
            assert len(trace_events) == 1, row["input"]["name"]
            removed += len(trace_events)
            turn["events"] = [entry for entry in turn["events"] if entry["event"] != _EVENT]
    assert removed >= 297
    encoded = json.dumps(document, ensure_ascii=False, indent=2) + "\n"
    assert hashlib.sha256(encoded.encode("utf-8")).hexdigest() == _STEP5_SHA256


@pytest.mark.parametrize("name", [
    "comment_quoted_not_understood",
    "matrix_hangup_english_decision",
    "matrix_guardrail_english_decision",
    "review_guardrail_block_then_configured_tool",
])
async def test_real_turn_emits_exactly_one_trace(monkeypatch, name):
    captured = _capture_trace(monkeypatch)
    observed = await harness.replay_case(_case(name))
    turns = observed["turns"] if "turns" in observed else [observed]
    assert len(captured) == len(turns)
    for turn in turns:
        assert len([event for event in turn["events"] if event["event"] == _EVENT]) == 1
    for event in captured:
        _assert_schema(event)


async def test_blocked_trace_is_recorded_before_the_safe_reply(monkeypatch):
    say_entries = []
    captured = _capture_trace(monkeypatch, say_entries=say_entries)
    observed = await harness.replay_case(_case("matrix_guardrail_english_decision"))
    assert observed["caller_route"] == "guardrail"
    assert len(captured) == 1
    assert say_entries == [captured]
    assert captured[0]["route_decided_by"] == "guardrail"
    assert captured[0]["understood_by"] is None
    assert captured[0]["decision_latency_ms"] is None
    assert captured[0]["classifier_latency_ms"] is None


def _measured_results(brain):
    original_decide = brain._goal_engine.decide
    original_classify = brain._classify_turn

    @wraps(original_decide)
    async def decide(*args, **kwargs):
        result = await original_decide(*args, **kwargs)
        if result is not None:
            result.latency_ms = 37.25
        return result

    @wraps(original_classify)
    async def classify(*args, **kwargs):
        result = await original_classify(*args, **kwargs)
        result.latency_ms = 18.75
        return result

    brain._goal_engine.decide = decide
    brain._classify_turn = classify


@pytest.mark.parametrize("name, decision_ms, classifier_ms", [
    ("comment_quoted_not_understood", 37.2, None),
    ("clause_followup_presence_answer_to_context_question", 37.2, None),
    ("clause_followup_disabled_engine", None, 18.8),
    ("focused_deterministic_answer_yes_no", None, None),
    ("matrix_guardrail_english_decision", None, None),
    ("matrix_hangup_english_decision", None, None),
])
async def test_trace_retains_only_the_latencies_of_stages_that_ran(
    monkeypatch, name, decision_ms, classifier_ms,
):
    captured = _capture_trace(monkeypatch, configure=_measured_results)
    observed = await harness.replay_case(_case(name))
    assert len(captured) == 1
    assert captured[0]["decision_latency_ms"] == decision_ms
    assert captured[0]["classifier_latency_ms"] == classifier_ms
    assert observed["decision_llm"] is (decision_ms is not None)
    assert observed["fallback_classifier"] is (classifier_ms is not None)


async def test_failed_engine_has_no_invented_latency_or_classifier_measurement(monkeypatch):
    captured = _capture_trace(monkeypatch, configure=_measured_results)
    observed = await harness.replay_case(_case("focused_failed_engine_wording_hold_recovery"))
    assert observed["decision_llm"] and not observed["fallback_classifier"]
    assert len(captured) == 1
    assert captured[0]["decision_latency_ms"] is None
    assert captured[0]["classifier_latency_ms"] is None


async def test_rejected_model_hold_identifies_the_overruling_stage(monkeypatch):
    captured = _capture_trace(monkeypatch)
    observed = await harness.replay_case(_case("comment_hold_false_positive_no_person"))
    assert observed["decision_llm"] and observed["caller_signal"] != "hold"
    assert len(captured) == 1
    assert {
        "stage": "decision_engine", "by": "hold_reconciliation", "what": "signal",
    } in captured[0]["overruled"]
    assert captured[0]["route_decided_by"] == "route"
    assert captured[0]["understood_by"] == "decision_engine"


@pytest.mark.parametrize("engine", ["decision", "disabled"])
async def test_trace_excludes_caller_and_model_values(monkeypatch, engine):
    secrets = {
        "caller": "private caller phrase silver meadow",
        "reason": "PRIVATE_MODEL_REASON",
        "slot": "PRIVATE_SLOT_VALUE",
        "option": "PRIVATE_OPTION_VALUE",
        "intent": "PRIVATE_INTENT_NAME",
        "tool": "PRIVATE_TOOL_NAME",
        "source": "PRIVATE_MODEL_SOURCE",
        "workflow": "PRIVATE_WORKFLOW_NAME",
    }
    case = _case("comment_quoted_not_understood")
    case.update(text=secrets["caller"], active=True, pending="free_text", engine=engine)
    case["state"] = {"active_workflow": secrets["workflow"]}
    case["intents"] = [{
        "name": secrets["intent"], "samples": ["Review a configured request"],
        "confidence_threshold": .7,
    }]
    case["decision"].update(
        reason=secrets["reason"], intent=secrets["intent"],
        tool_request=secrets["tool"], option=secrets["option"],
        slots={"private_field": {"status": "provided", "value": secrets["slot"]}},
    )
    case["classifier"] = {
        "intent": secrets["intent"], "signal": None, "confidence": .95,
        "reason": secrets["reason"], "entities": {"private_field": secrets["slot"]},
    }

    def private_result_sources(brain):
        original_decide = brain._goal_engine.decide
        original_classify = brain._classify_turn

        @wraps(original_decide)
        async def decide(*args, **kwargs):
            result = await original_decide(*args, **kwargs)
            if result is not None:
                result.source = secrets["source"]
            return result

        @wraps(original_classify)
        async def classify(*args, **kwargs):
            result = await original_classify(*args, **kwargs)
            result.source = secrets["source"]
            result.tool_name = secrets["tool"]
            return result

        brain._goal_engine.decide = decide
        brain._classify_turn = classify

    captured = _capture_trace(monkeypatch, configure=private_result_sources)
    observed = await harness.replay_case(case)
    assert observed["decision_llm"] is (engine == "decision")
    assert observed["fallback_classifier"] is (engine == "disabled")
    assert len(captured) == 1
    _assert_schema(captured[0])
    encoded = json.dumps(captured, ensure_ascii=False)
    for secret in secrets.values():
        assert secret not in encoded


# All 300 cases frozen at dd9bb7fe, serialized after removing the trace event.
_R1_WITHOUT_TRACE_SHA256 = "0409e889a8081eec1a187b6679bbf8885c0cae206e0f504b8f89d177186180ce"


def _recorded_understanding_turns():
    rows = harness.load_recordings()["cases"] + harness.load_recordings(harness.REASK_RECORDING)["cases"]
    rows += harness.load_recordings(harness.UNHEARD_RECORDING)["cases"]
    for row in rows:
        expected = row["expected"]
        turns = expected["turns"] if "turns" in expected else [expected]
        for index, turn in enumerate(turns):
            yield f"{row['input']['name']}[{index}]", turn


def _recorded_trace(name, turn):
    events = [event for event in turn["events"] if event["event"] == _EVENT]
    assert len(events) == 1, name
    return events[0]


def test_recorded_route_owner_agrees_with_every_final_route_reason():
    fixed_reasons = {
        "context_clarification_followup": "context_clarification_followup",
        "context_clarification_return_to_business": "context_clarification_return",
        "workflow_answer_ambiguous": "ambiguous_workflow_answer",
        "entry_reprompt": "entry_fallback",
        "entry_resume": "entry_fallback",
        "identity_reask_before_entry": "identity_reask_before_entry",
        "identity_explicit_reask": "identity_rule",
    }
    classification_suppliers = {
        "decision_engine", "fallback_classifier", "deterministic_answer", "identity_rule",
    }
    for name, turn in _recorded_understanding_turns():
        event = _recorded_trace(name, turn)
        understanding = turn["understanding"]
        if understanding is None:
            assert turn["caller_route"] == "guardrail", name
            owners = {"guardrail"}
            reason = None
        else:
            reason = understanding["reason"]
            if reason in fixed_reasons:
                owners = {fixed_reasons[reason]}
            elif reason in {"context_question", "context_question_in_workflow"} or reason.startswith(
                ("llm_", "low_confidence_intent:")
            ):
                owners = classification_suppliers
            else:
                owners = {"route"}
        assert event["route_decided_by"] in owners, (name, reason, event["route_decided_by"])


def test_every_authored_trace_reason_occurs_in_the_recording():
    source = Path(__file__).resolve().parents[3] / "voice_runtime" / "turn_understanding.py"
    tree = ast.parse(source.read_text(encoding="utf-8"))

    def literals(expression):
        if isinstance(expression, ast.Constant) and isinstance(expression.value, str):
            return {expression.value}
        assert isinstance(expression, ast.IfExp), ast.dump(expression)
        return literals(expression.body) | literals(expression.orelse)

    authored = set()
    for node in ast.walk(tree):
        if (
            isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
            and isinstance(node.func.value, ast.Name) and node.func.value.id == "trace"
            and node.func.attr == "add"
        ):
            assert len(node.args) == 4 and not node.keywords, ast.dump(node)
            authored.update(literals(node.args[3]))
    assert authored, "No trace.add reason literals were found"
    recorded = {
        stage["reason"]
        for name, turn in _recorded_understanding_turns()
        for stage in _recorded_trace(name, turn)["stages"]
    }
    assert authored == recorded, {
        "missing_from_recording": sorted(authored - recorded),
        "not_authored": sorted(recorded - authored),
    }


@pytest.mark.parametrize("name, route_owner, understanding_owner, overruled", [
    ("matrix_yes_english_decision", "route", "decision_engine", []),
    ("matrix_agent_english_decision", "route", "regex_signal_fallback", []),
    ("focused_guardrail_hangup_priority", "route", "regex_signal_fallback", [
        {"stage": "guardrail", "by": "route", "what": "block"},
    ]),
    ("comment_hold_false_positive_no_person", "route", "decision_engine", [
        {"stage": "decision_engine", "by": "hold_reconciliation", "what": "signal"},
    ]),
    ("matrix_own_facts_english_decision", "decision_engine", "decision_engine", [
        {"stage": "route", "by": "route", "what": "route"},
        {"stage": "route", "by": "decision_engine", "what": "route"},
    ]),
    ("focused_context_clarification_resolved_referent", "context_clarification_followup", "decision_engine", [
        {"stage": "route", "by": "decision_engine", "what": "route"},
        {"stage": "decision_engine", "by": "context_clarification_followup", "what": "route"},
    ]),
    ("focused_identity_strict_explicit_reask", "identity_rule", "identity_rule", [
        {"stage": "route", "by": "identity_rule", "what": "route"},
    ]),
    ("matrix_guardrail_english_decision", "guardrail", None, [
        {"stage": "route", "by": "guardrail", "what": "route"},
    ]),
    ("matrix_yes_english_failed", "route", None, []),
    ("focused_failed_engine_wording_hold_recovery", "route", "wording_only_wait", []),
    ("clause_misc_fallback_classifier_routes_configured_workflow", "fallback_classifier", "fallback_classifier", [
        {"stage": "route", "by": "fallback_classifier", "what": "route"},
    ]),
    ("focused_workflow_answer_needs_clarification", "ambiguous_workflow_answer", "decision_engine", [
        {"stage": "route", "by": "ambiguous_workflow_answer", "what": "route"},
    ]),
])
async def test_trace_reports_the_reviewed_precedence_results(
    monkeypatch, name, route_owner, understanding_owner, overruled,
):
    captured = _capture_trace(monkeypatch)
    await harness.replay_case(_case(name))
    assert len(captured) == 1
    event = captured[0]
    _assert_schema(event)
    assert event["route_decided_by"] == route_owner
    assert event["understood_by"] == understanding_owner
    assert event["overruled"] == overruled


def test_removing_trace_restores_all_300_cases_frozen_before_rework():
    document = harness.load_recordings()
    assert len(document["cases"]) == 300
    for row in document["cases"]:
        expected = row["expected"]
        turns = expected["turns"] if "turns" in expected else [expected]
        for turn in turns:
            trace_events = [entry for entry in turn["events"] if entry["event"] == _EVENT]
            assert len(trace_events) == 1, row["input"]["name"]
            turn["events"] = [entry for entry in turn["events"] if entry["event"] != _EVENT]
    encoded = json.dumps(document, ensure_ascii=False, indent=2) + "\n"
    assert hashlib.sha256(encoded.encode("utf-8")).hexdigest() == _R1_WITHOUT_TRACE_SHA256


@pytest.mark.parametrize("engine", ["decision", "failed", "disabled"])
async def test_unclear_opening_reply_records_the_entry_reprompt_outcome(monkeypatch, engine):
    captured = _capture_trace(monkeypatch)
    observed = await harness.replay_case(_case(f"review_entry_reprompt_{engine}"))
    assert observed["understanding"]["reason"] == "entry_reprompt"
    assert len(captured) == 1
    event = captured[0]
    _assert_schema(event)
    assert event["route_decided_by"] == "entry_fallback"
    assert [stage for stage in event["stages"] if stage["stage"] == "entry_fallback"] == [{
        "stage": "entry_fallback", "outcome": "decided", "source": "router", "reason": "entry_reprompt",
    }]


async def test_rejected_router_hold_uses_the_route_as_its_previous_owner(monkeypatch):
    def route_supplies_hold(brain):
        # The harness replaces the router after building the brain; patch its class.
        router_type = type(brain._router)
        original_decide = router_type.decide

        @wraps(original_decide)
        def decide(*args, **kwargs):
            decision = original_decide(*args, **kwargs)
            decision.signal = "hold"
            return decision

        monkeypatch.setattr(router_type, "decide", decide)

    captured = _capture_trace(monkeypatch, configure=route_supplies_hold)
    observed = await harness.replay_case(_case("matrix_yes_english_failed"))
    assert observed["decision_llm"] and not observed["fallback_classifier"]
    assert observed["caller_signal"] is None
    assert len(captured) == 1
    event = captured[0]
    _assert_schema(event)
    assert event["route_decided_by"] == "route"
    assert event["understood_by"] is None
    assert event["overruled"] == [{
        "stage": "route", "by": "hold_reconciliation", "what": "signal",
    }]
