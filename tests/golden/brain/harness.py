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
from datetime import datetime, timezone
import json
from pathlib import Path
import socket
from types import SimpleNamespace
from unittest.mock import patch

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
EVENTS = frozenset((
    "deterministic_fast_path", "decision_skipped_deterministic", "identity_rule",
    "intent_classified", "hold_label_corroborated", "hold_label_rejected",
    "context_clarification_return_to_business", "workflow_answer_needs_clarification",
    "guardrail_blocked_turn",
))
FROZEN_NOW = datetime(2026, 12, 1, 6, 30, tzinfo=timezone.utc)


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
    if isinstance(value, dict):
        return {key: normalized(item) for key, item in value.items()
                if key not in ("timestamp", "duration", "at")
                and not key.endswith(("_ms", "_at", "_timestamp", "_seconds"))}
    if isinstance(value, (list, tuple)):
        return [normalized(item) for item in value]
    return value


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
        brain = make_agentic_brain(
            context=snapshot() if case["policy"] else None,
            runtime_context=None if case["policy"] else context,
            llm=llm, workflows=workflow,
            goal_policy={"enabled": True}, verified=True,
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
        brain._router = TurnRouter(intents=[], has_knowledge_bases=True)
        brain._knowledge = _KnowledgeStub()
        brain._time_context_enabled = True
        brain._active_workflow = "wf-x" if case["active"] else None
        brain._workflow_ever_routed = case["active"]
        question, shape = _PENDING[case["pending"]]
        brain._pending_workflow_question = question if case["active"] else ""
        brain._pending_ask_shape = shape if case["active"] else None
        brain._last_bot_reply = question
        for key, value in case.get("state", {}).items():
            if key == "identity_mode":
                brain._identity.mode = value
            else:
                setattr(brain, "_" + key, value)
        pending = brain._pending_ask()
        called = {"decision_llm": False, "fallback_classifier": False}
        original_decide = brain._goal_engine.decide
        original_classify = brain._classify_turn
        async def decide(*args, **kwargs):
            before = len(llm.generate_calls)
            result = await original_decide(*args, **kwargs)
            called["decision_llm"] = len(llm.generate_calls) > before
            return result
        async def classify(*args, **kwargs):
            called["fallback_classifier"] = True
            return await original_classify(*args, **kwargs)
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
        try:
            await brain._handle_turn(case["text"])
            user_turns = [turn for turn in brain._recorder.turns if turn.role == "user"]
            assert len(user_turns) == 1, (case["name"], user_turns)
            routes = events(brain, "route_decision")
            result = {
                "pending_kind": pending.kind,
                "events": [{"event": kind, **normalized(data)}
                           for kind, data in brain._recorder.events if kind in EVENTS],
                **called,
                "understanding": seam,
                "caller_route": user_turns[0].route,
                "caller_signal": routes[-1].get("signal") if routes else None,
                "bot_text": bot_replies(brain),
                "tool_calls": len(executor.calls),
            }
            return normalized(result)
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


def load_recordings():
    return json.loads(RECORDING.read_text(encoding="utf-8"))
