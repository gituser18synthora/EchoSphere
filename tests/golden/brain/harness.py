"""Replay one completed caller turn using real understanding and fake boundaries.

No endpoint/frame timing is involved: unlike the existing ``turn`` helper,
this calls ``_handle_turn`` directly. Module-local clocks are frozen without
changing asyncio's clock. Timers owned by the brain remain pending until
cleanup; no case waits for a real timeout. Every patch is scoped to a replay.
"""
from __future__ import annotations

import asyncio
from contextlib import ExitStack, contextmanager
from copy import deepcopy
from dataclasses import fields, is_dataclass, replace
from datetime import datetime, timezone
from enum import Enum
from functools import wraps
import inspect
import json
from pathlib import Path
import socket
from types import SimpleNamespace
from unittest.mock import patch

from pydantic import BaseModel
from shared.knowledge.schemas import RetrievalResult
import shared.orchestration.goal_engine as goal_engine
import shared.orchestration.intent_classifier as intent_classifier
import shared.orchestration.naturalness as naturalness
import shared.orchestration.time_context as time_context
import shared.orchestration.tool_executor as tool_executor
import shared.orchestration.visit_datetime as visit_datetime
from shared.guardrails import MANDATORY_FLOOR, EffectiveGuardrails, GuardrailEngine, GuardrailRule
from shared.orchestration.router import TurnRouter
from shared.runtime_context import RuntimeContext
import voice_runtime.brain as brain_module
import voice_runtime.turn_metrics as turn_metrics
from tests.golden.harness import FakeExecutor
from tests.unit.test_agentic_orchestration import _AgenticLLMStub, events, make_agentic_brain
from tests.unit.test_brain_collection_policy import _WorkflowStub, bot_replies, snapshot

HERE = Path(__file__).resolve().parent
RECORDING = HERE / "understanding.json"
REASK_RECORDING = HERE / "reask_before_entry.json"
UNHEARD_RECORDING = HERE / "opening_unheard.json"
EVENTS = frozenset((
    "turn_understanding",
    "deterministic_fast_path", "decision_skipped_deterministic", "identity_rule",
    "intent_classified", "hold_label_corroborated", "hold_label_rejected",
    "context_clarification_return_to_business", "workflow_answer_needs_clarification",
    "guardrail_blocked_turn",
))
FROZEN_NOW = datetime(2026, 12, 1, 6, 30, tzinfo=timezone.utc)
RECORDED_ZONE = "UTC"      # the zone the recordings were made in (see replay_case)


class _FrozenDateTime(datetime):
    @classmethod
    def now(cls, tz=None):
        return FROZEN_NOW.astimezone(tz) if tz else FROZEN_NOW.replace(tzinfo=None)


class _AsyncioBoundary:
    """Keep background deadlines dormant; allow only scheduler yields."""
    def __getattr__(self, name):
        return getattr(asyncio, name)

    async def sleep(self, delay, result=None):
        if delay > 0:
            await asyncio.get_running_loop().create_future()
        return await asyncio.sleep(0, result)


def _no_network(*args, **kwargs):
    raise AssertionError("Brain golden harness attempted network access")


@contextmanager
def hermetic_boundaries():
    """Reuse the golden executor; fail closed on accidental network access."""
    executor = FakeExecutor([])
    network_attempts = []
    def reject_network(*args, **kwargs):
        network_attempts.append(True)
        _no_network()
    def unexpected_turn_error(*args, **kwargs):
        raise AssertionError("Unexpected brain error; refuse to record its canned fallback")
    clock = SimpleNamespace(time=lambda: FROZEN_NOW.timestamp(),
                            monotonic=lambda: 1000.0, perf_counter=lambda: 1000.0)
    with ExitStack() as stack:
        for module in (brain_module, goal_engine, intent_classifier, turn_metrics, naturalness):
            stack.enter_context(patch.object(module, "time", clock))
        for module in (time_context, visit_datetime):
            stack.enter_context(patch.object(module, "datetime", _FrozenDateTime))
        stack.enter_context(patch.object(brain_module, "asyncio", _AsyncioBoundary()))
        stack.enter_context(patch.object(brain_module.logger, "exception", unexpected_turn_error))
        stack.enter_context(patch.object(brain_module, "get_tool_executor", lambda: executor))
        stack.enter_context(patch.object(tool_executor, "get_tool_executor", lambda: executor))
        stack.enter_context(patch.object(tool_executor, "_load_connection_sync", reject_network))
        for name in ("connect", "connect_ex"):
            stack.enter_context(patch.object(socket.socket, name, reject_network))
        stack.enter_context(patch.object(socket, "create_connection", reject_network))
        stack.enter_context(patch.object(socket, "getaddrinfo", reject_network))
        yield executor
        assert not network_attempts, "Network failure was swallowed by runtime fallback"


def normalized(value):
    """Keep semantic fields; discard measured times at every nesting level."""
    if isinstance(value, GuardrailEngine):
        return {"type": "guardrails", "turn_blocked": value.turn_blocked,
                "rules": [rule.code for rule in value.effective.rules]}
    if isinstance(value, _AgenticLLMStub):
        return {"type": "scripted_llm"}
    if isinstance(value, BaseModel):
        return normalized(value.model_dump(mode="json"))
    if is_dataclass(value) and not isinstance(value, type):
        return normalized({field.name: getattr(value, field.name) for field in fields(value)})
    if isinstance(value, Enum):
        return value.value
    if isinstance(value, dict):
        return {key: normalized(item) for key, item in value.items()
                if key not in ("timestamp", "duration", "at", "started")
                and not key.endswith(("_ms", "_at", "_timestamp", "_seconds"))}
    if isinstance(value, (list, tuple)):
        return [normalized(item) for item in value]
    if isinstance(value, (set, frozenset)):
        return sorted(normalized(item) for item in value)
    if value is None or isinstance(value, (str, int, float, bool)):
        return value
    raise TypeError(f"No stable golden representation for {type(value).__name__}")


def observe_calls(owner, name, label, calls):
    """Snapshot inputs at entry; invoke the original method with its real objects.

    Binding a public method signature canonicalizes positional/keyword calls.
    No execution frames or `_handle_turn` local names are inspected.
    """
    original = getattr(owner, name)
    signature = inspect.signature(original)

    def capture(args, kwargs):
        arguments = signature.bind(*args, **kwargs)
        arguments.apply_defaults()
        calls.append({"method": label, "arguments": normalized(dict(arguments.arguments))})

    if inspect.iscoroutinefunction(original):
        @wraps(original)
        async def observed(*args, **kwargs):
            capture(args, kwargs)
            return await original(*args, **kwargs)
    else:
        @wraps(original)
        def observed(*args, **kwargs):
            capture(args, kwargs)
            return original(*args, **kwargs)
    setattr(owner, name, observed)


_PENDING = {
    "none": ("", None),
    "yes_no": ("Would you like to continue?", {"kind": "yes_no", "options": []}),
    "choice": ("Morning or evening?", {"kind": "choice", "options": ["morning", "evening"]}),
    "number": ("Please tell me your identifier?", {"kind": "number", "options": []}),
    "date": ("Which date would you prefer?", {"kind": "date", "options": []}),
    "time": ("Which time would you prefer?", {"kind": "time", "options": []}),
    "free_text": ("Who received the order?", {"kind": "free_text", "options": []}),
    "workflow_hub": ("Continue or cancel?", {"kind": "hub", "options": ["continue", "cancel"]}),
}


class _KnowledgeStub:
    async def search(self, request):
        return RetrievalResult(used_knowledge_base=False, answerable=False,
                               confidence=0, query=request.query, kb_ids=[],
                               sources=[], duration_ms=0)


async def replay_case(case):
    case = deepcopy(case)
    tasks = []
    with hermetic_boundaries() as executor:
        payload = case.get("decision") or {"scope": "in_scope", "confidence": .95,
                                            "next_action": "continue_workflow"}
        llm = _AgenticLLMStub([case.get("classifier", payload)])
        if case["engine"] != "disabled":
            llm._decisions = [payload]
        if case["engine"] == "failed":
            async def failed_generate(*args, **kwargs):
                llm.generate_calls.append({"failure": "scripted"})
                raise RuntimeError("scripted decision provider failure")
            llm.generate = failed_generate
        context = RuntimeContext(tenant_id="tn-x", bot_id="bot-x")
        context.set_workflow_value("check_in_date", "2026-12-04")
        workflow = _WorkflowStub()
        intents = case.get("intents", [])
        brain = make_agentic_brain(
            context=snapshot() if case["policy"] else None,
            runtime_context=None if case["policy"] else context,
            llm=llm, workflows=workflow,
            goal_policy={"enabled": True}, verified=True, intents=intents,
        )
        # Track every task created by this brain, including knowledge prefetch,
        # so no timer or prefetch can escape into the following case.
        def create_task(coro, name=None):
            task = asyncio.create_task(coro, name=name)
            tasks.append(task)
            return task
        brain.create_task = create_task
        brain._guardrails = GuardrailEngine(EffectiveGuardrails(rules=MANDATORY_FLOOR + (
            GuardrailRule("payment_collection_restriction", "Payment collection restriction",
                          "block", category="Compliance"),
        )))
        brain._goal_engine._enabled = case["engine"] != "disabled"
        brain._intent_pipeline._enabled = True
        brain._conversation_language = case["language"]
        brain._last_turn_detected_language = case["language"]
        brain._router = TurnRouter(intents=intents, has_knowledge_bases=True)
        brain._knowledge = _KnowledgeStub()
        brain._time_context_enabled = True
        # The recordings were made when a configuration that names no zone
        # meant UTC. The zone is named here so they replay the same clock;
        # what a configuration without a zone means now (India time) is
        # covered by tests/unit/test_time_context.py and test_ist_time.py.
        brain._config = replace(brain._config, timezone=RECORDED_ZONE)
        brain._active_workflow = "wf-x" if case["active"] else None
        brain._workflow_ever_routed = case["active"]
        question, shape = _PENDING[case["pending"]]
        brain._pending_workflow_question = question if case["active"] else ""
        brain._pending_ask_shape = shape if case["active"] else None
        brain._last_bot_reply = question
        for key, value in case.get("state", {}).items():
            if key == "identity_mode":
                brain._identity.mode = value
            elif key in {"reask_before_entry", "entry_reask_used", "opening_unheard", "opening_reasked",
                         "opening_spoken"}:
                setattr(brain._identity, key, value)
            else:
                setattr(brain, "_" + key, value)
        for key, value in case.get("policy_state", {}).items():
            assert brain._policy is not None, "policy_state requires a collections policy"
            setattr(brain._policy, key, value)
        if capture := case.get("identifier_capture"):
            awaiting = capture["awaiting"]
            brain._identifier_capture = brain_module.IdentifierCapture(
                workflow=capture["workflow"], node=str(awaiting.get("node") or ""),
                variable=str(awaiting.get("variable") or ""),
                entity=dict(awaiting.get("entity") or {}),
                held_digits=str(awaiting.get("held_digits") or ""),
                pause_window=brain._identifier_pause_window,
                started_at=1000.0,
            )
        called = {"decision_llm": False, "fallback_classifier": False}
        original_decide = brain._goal_engine.decide
        original_classify = brain._classify_turn
        async def decide(*args, **kwargs):
            before = len(llm.generate_calls)
            result = await original_decide(*args, **kwargs)
            called["decision_llm"] = len(llm.generate_calls) > before
            for attribute, value in case.get("decision_wait_state", {}).items():
                setattr(brain, attribute, value)
            return result
        async def classify(*args, **kwargs):
            called["fallback_classifier"] = True
            result = await original_classify(*args, **kwargs)
            for attribute, value in case.get("classifier_wait_state", {}).items():
                setattr(brain, attribute, value)
            return result
        brain._goal_engine.decide = decide
        brain._classify_turn = classify
        seam = None
        original_fallback = brain._router.apply_entry_fallback
        def entry_fallback(*args, **kwargs):
            nonlocal seam
            decision = original_fallback(*args, **kwargs)
            seam = {"route": decision.kind.value, "reason": decision.reason,
                    "signal": decision.signal, "action": decision.action}
            return decision
        brain._router.apply_entry_fallback = entry_fallback
        calls = []
        say_entries = []
        if case.get("record_say_entry"):
            original_say = brain._say
            @wraps(original_say)
            async def say(*args, **kwargs):
                say_entries.append(normalized({
                    "open_turn_text": brain._open_turn.text,
                    "open_turn_record_is_none": brain._open_turn.record is None,
                    "history_tail": brain._history[-brain_module._HISTORY_MAX_TURNS:],
                }))
                return await original_say(*args, **kwargs)
            brain._say = say
        for name in ("_start_kb_prefetch", "_start_extraction_ahead",
                     "_start_speculative_reply", "_discard_decision_prefetch",
                     "_say", "_snapshot_context_clarification",
                     "_run_intent_tool", "_handle_workflow", "_answer_context_clarification"):
            observe_calls(brain, name, "brain." + name, calls)
        for name in ("begin_turn", "check_user_input", "redact_for_persistence"):
            observe_calls(brain._guardrails, name, "guardrails." + name, calls)
        observe_calls(brain._naturalness, "set_turn_criticality",
                      "naturalness.set_turn_criticality", calls)
        observe_calls(brain._intent_pipeline, "from_decision", "intent_pipeline.from_decision", calls)
        if brain._goal_session is not None:
            observe_calls(brain._goal_session, "apply", "goal_session.apply", calls)
        if brain._policy is not None:
            observe_calls(brain._policy, "observe_user", "policy.observe_user", calls)
        workflow_calls, reply_calls, tool_calls = [], [], []
        observe_calls(workflow, "handle_turn_detailed", "workflow.handle_turn_detailed", workflow_calls)
        observe_calls(llm, "stream", "llm.stream", reply_calls)
        observe_calls(executor, "execute", "tools.execute", tool_calls)
        try:
            observed_turns = []
            for text in case.get("turns", [case["text"]]):
                # Match dispatch: a blocked early return must clear its live
                # merge marker just as a normally answered turn does.
                brain._open_turn.text = text
                brain._open_turn.record = None
                called.update(decision_llm=False, fallback_classifier=False)
                seam = None
                pending = brain._pending_ask()
                event_start = len(brain._recorder.events)
                route_start = len(events(brain, "route_decision"))
                user_start = len([turn for turn in brain._recorder.turns if turn.role == "user"])
                reply_start = len(bot_replies(brain))
                say_start = len(say_entries)
                starts = [len(items) for items in (calls, workflow_calls, reply_calls, tool_calls)]
                await brain._handle_turn(text)
                user_turns = [turn for turn in brain._recorder.turns if turn.role == "user"][user_start:]
                assert len(user_turns) == 1, (case["name"], user_turns)
                turn_events = brain._recorder.events[event_start:]
                routes = events(brain, "route_decision")[route_start:]
                observed_turns.append(normalized({
                    "pending_kind": pending.kind,
                    "events": [{"event": kind, **normalized(data)}
                               for kind, data in turn_events
                               if kind in EVENTS or kind in case.get("extra_events", [])],
                    **called,
                    "understanding": seam,
                    "caller_route": user_turns[0].route,
                    "caller_signal": routes[-1].get("signal") if routes else None,
                    "bot_text": bot_replies(brain)[reply_start:],
                    "tool_calls": len(tool_calls) - starts[3],
                    "calls": calls[starts[0]:],
                    **({"say_entries": say_entries[say_start:]}
                       if case.get("record_say_entry") else {}),
                    "downstream": {
                        "workflow": workflow_calls[starts[1]:],
                        "reply_llm": reply_calls[starts[2]:],
                        "tools": tool_calls[starts[3]:],
                    },
                    "state": {
                        **({"entry_reask_used": brain._identity.entry_reask_used}
                           if "reask_before_entry" in case.get("state", {}) else {}),
                        **({"opening_unheard": brain._identity.opening_unheard,
                            "opening_reasked": brain._identity.opening_reasked}
                           if "opening_unheard" in case.get("state", {}) else {}),
                        "caller_turn": normalized(user_turns[0]),
                        "history_tail": brain._history[-brain_module._HISTORY_MAX_TURNS:],
                        "open_turn_text": brain._open_turn.text,
                        "open_turn_record_is_none": brain._open_turn.record is None,
                        "pending_context_clarification": brain._pending_context_clarification,
                        "guardrail_turn_blocked": brain._guardrails.turn_blocked,
                    },
                }))
            return {"turns": observed_turns} if "turns" in case else observed_turns[0]
        finally:
            for task in tasks:
                if not task.done():
                    task.cancel()
            if tasks:
                results = await asyncio.gather(*tasks, return_exceptions=True)
                assert not [result for result in results
                            if isinstance(result, Exception)], "Background boundary failed"


def replay_case_sync(case):
    return asyncio.run(replay_case(case))


def load_recordings(path=RECORDING):
    return json.loads(path.read_text(encoding="utf-8"))
