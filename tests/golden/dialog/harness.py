"""Replay whole calls through the real frame processor and its transport boundaries."""
import asyncio
import json
import random
from copy import deepcopy
from dataclasses import replace
from unittest.mock import patch

from tests.golden.assembly.harness import FRAME_TYPES, FrameDirection, VirtualLoop, runtime
from tests.golden.reply.harness import Providers, Scene, environment
from tests.unit.test_agentic_orchestration import make_agentic_brain
from tests.unit.test_brain_collection_policy import snapshot
from tests.unit.test_turn_endpointing import _GateStub as EvidenceGate, transcript
from tests.unit.test_identifier_capture_runtime import _GateStub
from voice_runtime.caller_level import CallerLevelBaseline
from voice_runtime.speaker_consistency import SpeakerConsistency
from shared import runtime_context
from shared.guardrails import EffectiveGuardrails, GuardrailEngine, GuardrailRule, MANDATORY_FLOOR
from shared.orchestration import visit_datetime
from shared.orchestration.goal_engine import _WARMUP_MAX_TOKENS
from shared.orchestration.naturalness import SpeechNaturalnessPlanner
from shared.orchestration.tool_executor import ToolResult
from shared.orchestration.workflow_engine import PreparedExtraction
from shared.providers.base import ProviderError


def serializable(value):
    if isinstance(value, (set, frozenset)):
        return sorted(map(serializable, value))
    if isinstance(value, (list, tuple)):
        return list(map(serializable, value))
    if isinstance(value, dict):
        return {key: serializable(item) for key, item in value.items()}
    return value


class DialogPeers(Providers):
    def __init__(self, scene):
        super().__init__(scene)
        self.systems = {}
        self.missing = []
        self.scripts = self.script("stream", scene.case.streams, [])
        self.responses = self.script("generate", scene.case.setup.get("responses", ()), (0, "{}"))
        self.services = {
            method: self.script(method, scene.case.setup.get(method, ()), (0, fallback))
            for method, fallback in [
                ("handle_turn_detailed", {"reply": "", "done": False}), ("rollback_last_turn", False),
                ("call_control_target", None), ("start_extraction", None), ("execute", {"ok": False, "status": "error"}),
                ("search", {"used_knowledge_base": False, "answerable": False, "confidence": 0, "kb_ids": []}),
            ]
        }

    def script(self, name, entries, fallback):
        yield from entries
        while True:
            self.missing.append((name, deepcopy(self.scene.rows[-1])))
            yield fallback

    def request(self, kind, messages, system=None, temperature=None, max_tokens=None, **options):
        self.ordinal += 1
        if kind == "generate" and max_tokens == _WARMUP_MAX_TOKENS:
            kind = "warmup"
        prompt = {"same_as": self.systems[system]} if system in self.systems else system
        self.systems.setdefault(system, self.ordinal)
        self.scene.note("llm.request", self.ordinal, kind, messages, prompt,
                        temperature, max_tokens, sorted(options))
        return self.ordinal

    def completion(self, max_tokens):
        if max_tokens == _WARMUP_MAX_TOKENS:
            delay, answer = self.scene.case.setup.get("warmup", (0, {}))
        else:
            delay, answer = super().completion(max_tokens)
        return delay, json.dumps(answer, ensure_ascii=False) if isinstance(answer, dict) else answer

    async def result(self, method, kind, **kwargs):
        self.scene.note(kind, kwargs)
        delay, result = next(self.services[method])
        await asyncio.sleep(delay / 1000)
        self.scene.note("input", method, result)
        if isinstance(result, dict) and "raise" in result:
            raise RuntimeError(result["raise"])
        return delay, deepcopy(result)

    async def handle_turn_detailed(self, *, llm, **kwargs):
        return (await self.result("handle_turn_detailed", "workflow.handle_turn_detailed", **kwargs))[1]

    async def rollback_last_turn(self, **kwargs):
        return (await self.result("rollback_last_turn", "workflow.rollback_last_turn", **kwargs))[1]

    async def call_control_target(self, **kwargs):
        return (await self.result("call_control_target", "workflow.call_control_target", **kwargs))[1]

    async def execute(self, *, guardrails, **kwargs):
        delay, data = await self.result("execute", "tool.request", **kwargs)
        return ToolResult(tool=kwargs["tool"], latency_ms=delay, **data)

    async def search(self, request):
        from shared.knowledge.schemas import RetrievalResult
        delay, data = await self.result("search", "kb.request", **request.model_dump())
        return RetrievalResult(query=request.query, duration_ms=delay, **data)


class ExtractionPeers(DialogPeers):
    async def start_extraction(self, *, llm, **kwargs):
        _, key = await self.result("start_extraction", "workflow.start_extraction", **kwargs)
        if key is None:
            return None
        return PreparedExtraction(key=key, task=asyncio.create_task(asyncio.sleep(0)))

    async def handle_turn_detailed(self, *, llm, extraction_ahead=None, **kwargs):
        if extraction_ahead is not None:
            # The brain passes a task only on a matching workflow/text pair.
            # Identify the corresponding request without copying a task object.
            kwargs["extraction_ahead"] = [kwargs["workflow_name"], kwargs["user_text"]]
        return await super().handle_turn_detailed(llm=llm, **kwargs)


class LatencyFiller:
    def __init__(self, scene):
        self.scene = scene
        self.arms = 0

    async def arm(self, **options):
        self.scene.note("latency_filler.arm", options)
        self.arms += 1
        delay = self.scene.case.setup.get("filler_arm", {}).get(self.arms)
        if delay:
            await asyncio.sleep(delay / 1000)

    async def cancel(self, reason):
        self.scene.note("latency_filler.cancel", reason)
        delay = self.scene.case.setup["filler_cancel"].get(reason, 0)
        if delay:
            await asyncio.sleep(delay / 1000)


class ListeningGate(EvidenceGate):
    """Speech evidence and backchannel windows, without audio retention."""
    begin_backchannel_window = _GateStub.begin_backchannel_window
    end_backchannel_window = _GateStub.end_backchannel_window


class AudioGate:
    def __init__(self, scene):
        self.scene = scene
        self.gate = ListeningGate() if scene.case.setup.get("audio_gate") == "evidence_only" else _GateStub()
        if scene.case.setup.get("caller_level"):
            self.gate.live_speech_ms = 650.
            self.gate._snapshot.update(speech_dbfs=-23., segment_ms=650., live=True)

    def __getattr__(self, name):
        value = getattr(self.gate, name)
        if not callable(value):
            return value

        def observed(*args, **kwargs):
            self.scene.note("audio_gate." + name, args, kwargs)
            return value(*args, **kwargs)
        return observed


class Dialog(Scene):
    def __init__(self, loop, case):
        self.loop, self.case, self.rows = loop, case, []
        self.notices = self.finals = 0
        self.providers = ExtractionPeers(self) if "start_extraction" in case.setup else DialogPeers(self)
        opts = case.setup
        rules = tuple(GuardrailRule(**rule) for rule in opts.get("guard_rules", ()))
        guard = GuardrailEngine(EffectiveGuardrails(rules=MANDATORY_FLOOR + rules, profile_id="dialog"),
                                on_hit=self.guardrail_hit)

        def configured(config, recorder, **fixture):
            recorder.workflow_slots = {}
            recorder.llm_service_tiers = {}
            recorder.usage.setdefault("llm_input_tokens", 0)
            recorder.add_event = recorder.flush_event_soon = self.event
            recorder.flush_event = self.flush
            return runtime.ConversationBrain(
                config=replace(config, **opts.get("config", {})), recorder=recorder,
                knowledge_service=self.providers if "search" in opts else None,
                naturalness=SpeechNaturalnessPlanner(opts.get("naturalness"), rng=random.Random(7)),
                audio_gate=AudioGate(self) if opts.get("audio_gate") else None,
                latency_filler=LatencyFiller(self) if "filler_cancel" in opts else None,
                caller_level=CallerLevelBaseline() if opts.get("caller_level") else None,
                speaker_consistency=SpeakerConsistency(backend=None) if opts.get("speaker") else None,
                guardrails=guard, **opts.get("constructor", {}), **fixture)

        ctx = runtime_context.build_runtime_context(tenant_id="tn-x", bot_id="bot-x",
            payload=opts.get("context", {}), payload_source="test",
            identity_confirmation_mode=opts.get("identity_mode"))
        collections = case.bot == "collections"
        with patch.object(runtime, "get_tool_executor", return_value=self.providers), \
                patch("tests.unit.test_agentic_orchestration.ConversationBrain", configured):
            self.brain = make_agentic_brain(
                context=snapshot(**opts.get("customer", {})) if collections else None,
                runtime_context=None if collections or opts.get("no_context") else ctx, llm=self.providers,
                workflows=self.providers if case.bot == "workflow" or opts.get("workflows") else None,
                intents=opts.get("intents"), goal_policy=opts.get("goal_policy", {"enabled": True}))
        self.brain.push_frame, self.brain._notify_client = self.push, self.notify
        if opts.get("pending_without_reference"):
            # A defensive policy branch requires a partial verification result
            # that the real reference-check entry can never create (see README).
            self.brain._policy.verification_outcome = "pending"

    async def notify(self, payload):
        await super().notify(payload)
        error = self.case.setup.get("notice_errors", {}).get(self.notices)
        if error:
            self.note("input", "client_error", error)
            raise RuntimeError(error)

    async def input(self, op, data):
        self.note("input", op, data)
        if op == "speak_greeting":
            await self.brain.speak_greeting()
        elif op == "playback_pause":
            self.brain._note_reply_playback_pause(data["active"])
        else:
            if op == "final":
                self.finals += 1
                frame = transcript(timestamp=f"stt-{self.finals}", metrics={
                    "audio_duration": 1 + self.finals / 1000, "processing_latency": .1}, **data)
            else:
                frame = FRAME_TYPES[op](**data)
            await self.brain.process_frame(frame, FrameDirection.DOWNSTREAM)

    def snapshot(self):
        brain = self.brain
        recorder = brain._recorder
        policy = brain._policy
        fields = (
            "turn_counter conversation_language closing transfer_requested active_workflow "
            "completed_workflow completed_workflow_id workflow_ever_routed pending_workflow_question "
            "pending_ask_shape pending_identifier_confirmation pending_hub_signals pending_hub_edges "
            "pending_hub_options pending_hub_plain_yes pending_exact_ahead pending_context_clarification "
            "terminal_turn closing_followups workflow_farewell_active open_turn_text open_turn_workflow "
            "open_turn_semantic_snapshot open_turn_completed_at open_turn_audio_start open_turn_audio "
            "open_turn_level_samples open_turn_vad_episode open_turn_workflow_side_effects "
            "open_turn_pending_question open_turn_pending_ask_shape open_turn_pending_identifier_confirmation "
            "open_turn_pending_hub_signals open_turn_pending_hub_edges open_turn_pending_hub_options "
            "open_turn_pending_hub_plain_yes open_turn_pending_exact_ahead "
            "open_turn_workflow_committed turn_reply_queued last_bot_reply reply_nodes heard_nodes "
            "unheard_reply reply_marker history"
        ).split()
        state = {name: getattr(brain, "_" + name) for name in fields}
        turn_fields = ("role", "text", "route", "kb_used", "kb_sources", "latency_ms")
        state.update(
            turn_critical_reason=brain._naturalness._turn_critical_reason,
            hold_active=brain._hold_active(),
            open_turn_record_index=next((i for i, turn in enumerate(recorder.turns)
                                         if turn is brain._open_turn_record), None),
            turns=[{k: getattr(turn, k) for k in turn_fields} for turn in recorder.turns],
            usage=recorder.usage, llm_service_tiers=recorder.llm_service_tiers,
            workflow_slots=recorder.workflow_slots, disposition=recorder.disposition,
            identity={k: getattr(brain._identity, k) for k in ("confirmed", "denied", "reasks")},
            recording_notice_given=policy.recording_notice_given if policy else None,
            policy=None if policy is None else {
                "phase": policy.phase, "state": policy.conversation_state(),
                "disposition": policy.disposition(), "blockers": policy.blockers(),
                "verified": policy.verified},
            goal_identity=brain._goal_session.identity_state if brain._goal_session else None,
        )
        return serializable(state)

    def run(self):
        loop, brain = self.loop, self.brain
        actors = []
        for at, op, data in self.case.events:
            loop.advance(at)
            actors.append(loop.create_task(self.input(op, data)))
            loop.drain()
        loop.advance(self.case.end)
        loop.drain()
        for actor in actors:
            actor.result()
        task = brain._generation
        outcome = "none"
        if task is not None:
            if task.cancelled():
                outcome = "cancelled"
            elif task.done():
                task.result()
                outcome = "done"
            else:
                outcome = "pending"
        self.note("end", outcome, self.snapshot())
        recorded = list(self.rows)
        loop.run_until_complete(brain.cleanup())
        loop.run_until_complete(loop.shutdown_asyncgens())
        if self.providers.missing:
            raise AssertionError(f"{self.case.name} exhausted scripts: {self.providers.missing!r}")
        for finished in loop.tasks:
            if finished.done() and not finished.cancelled():
                error = finished.exception()
                if error and not isinstance(error, (StopAsyncIteration, ProviderError)):
                    finished.result()
        if loop.pending() or loop.deadline() != float("inf") or loop.errors:
            raise AssertionError(f"{self.case.name} left work: {loop.pending()}, {loop.errors}")
        return recorded


def replay(case, entered=None):
    loop = VirtualLoop()
    try:
        with environment(loop, entered) as clock, patch.object(visit_datetime, "datetime", clock), \
                patch.object(runtime_context, "datetime", clock):
            return Dialog(loop, case).run()
    finally:
        try:
            if loop.pending():
                loop.finish()
        finally:
            loop.close()
