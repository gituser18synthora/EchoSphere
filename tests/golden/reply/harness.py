"""Drive one real reply through virtual provider and transport boundaries."""
import asyncio
from contextlib import nullcontext
from copy import deepcopy
from functools import partial
from datetime import datetime, timezone
import random
import time
from types import SimpleNamespace
from unittest.mock import patch

from tests.golden.assembly.clock import VirtualLoop
from tests.golden.assembly.harness import FRAME_TYPES, FrameDirection, config, isolated, make_brain, method_calls, runtime
from shared.guardrails import EffectiveGuardrails, GuardrailEngine, GuardrailRule, MANDATORY_FLOOR
from shared.knowledge.schemas import RetrievalRequest, RetrievalResult
from shared.orchestration.naturalness import SpeechNaturalnessPlanner, TurnSpeechPlan
from shared.orchestration.router import RouteDecision, RouteKind
from shared.orchestration.time_context import time_context_section
from shared.providers.base import ProviderError
from shared.runtime_context import RuntimeContext
from voice_runtime import provider_health


class Providers:
    def __init__(self, scene):
        self.scene = scene
        self.scripts = iter(scene.case.streams)
        self.responses = iter(scene.case.setup.get("responses", ()))
        self.ordinal = 0
        self.last_stream_usage = None
        self.last_response_meta = scene.case.setup.get("response_meta")

    def request(self, messages, system, temperature, max_tokens):
        self.ordinal += 1
        self.scene.note("llm.request", self.ordinal, messages, system, temperature, max_tokens)
        return self.ordinal

    def stream(self, messages, **options):
        number = self.request(messages, **options)
        script = next(self.scripts)
        self.last_stream_usage = None

        async def tokens():
            outcome = "closed"
            try:
                for delay, token in script:
                    if delay:
                        await asyncio.sleep(delay / 1000)
                    self.scene.note("input", "stream_error" if token is None else "token", number, token)
                    if token is None:
                        raise ProviderError("llm", "timeout", "scripted stream error")
                    yield token
                usage = self.scene.case.setup.get("usage")
                if usage is not None:
                    self.last_stream_usage = SimpleNamespace(**usage)
                outcome = "exhausted"
            except asyncio.CancelledError:
                outcome = "cancelled"
                raise
            finally:
                self.scene.note("llm.end", number, outcome)
        return tokens()

    async def generate(self, messages, **options):
        number = self.request(messages, **options)
        delay, answer = next(self.responses)
        await asyncio.sleep(delay / 1000)
        self.scene.note("input", "completion", number, answer)
        if answer is None:
            raise ProviderError("llm", "timeout", "scripted completion error")
        return SimpleNamespace(text=answer, input_tokens=7, output_tokens=3, cached_tokens=2,
                               reasoning_tokens=1, service_tier="standard")

    async def search(self, request):
        self.scene.note("kb.request", request.model_dump())
        kb = self.scene.case.setup["kb"]
        await asyncio.sleep(kb.get("delay", 50) / 1000)
        self.scene.note("input", "search_result", request.query, kb["result"])
        return RetrievalResult(query=request.query, used_knowledge_base=True, kb_ids=["hours"],
                               duration_ms=kb.get("delay", 50), **kb["result"])


class Scene:
    def __init__(self, loop, case):
        self.loop, self.case = loop, case
        self.rows = []
        opts = case.setup
        constructor = {}
        if "context" in opts:
            ctx = RuntimeContext("tn-x", "bot-x")
            for key, value in opts["context"].items():
                ctx.set_workflow_value(key, value)
            constructor.update(runtime_context=ctx, call_context=ctx.prompt_values())
        if "guard_rules" in opts:
            rules = tuple(GuardrailRule(**r) for r in opts["guard_rules"])
            constructor["guardrails"] = GuardrailEngine(
                EffectiveGuardrails(rules=MANDATORY_FLOOR + rules, profile_id="replay"))
        with patch("tests.unit.test_held_segment_guard.ConversationBrain",
                   partial(runtime.ConversationBrain, **constructor)):
            self.brain, _, _ = make_brain()
        b = self.brain
        self.providers = Providers(self)
        b._llm = self.providers
        b._knowledge = self.providers if "kb" in opts else None
        if "naturalness" in opts:
            b._naturalness = SpeechNaturalnessPlanner(opts["naturalness"], rng=random.Random(7))
        else:
            b._naturalness._rng = random.Random(7)
        if "plan" in opts:
            b._turn_speech_plan = TurnSpeechPlan(**opts["plan"])
        b._recorder.llm_service_tiers = {}
        b._recorder.usage.setdefault("llm_input_tokens", 0)
        b._history.append({"role": "user", "content": case.text})
        for key, value in opts.get("state", {}).items():
            if not hasattr(b, key):
                raise ValueError(key)
            setattr(b, key, deepcopy(value))
        b.push_frame, b._notify_client = self.push, self.notify
        b._recorder.add_event = b._recorder.flush_event_soon = self.event
        b._recorder.flush_event = self.flush
        self.notices = 0

    def note(self, kind, *values):
        self.rows.append([round((self.loop.time() - self.loop.origin) * 1000, 6),
                          kind, *deepcopy(values)])

    def event(self, kind, **fields):
        self.note("event", kind, fields)

    async def flush(self, kind, **fields):
        self.event(kind, **fields)

    async def push(self, frame, direction=FrameDirection.DOWNSTREAM):
        marker = [frame.marker] if isinstance(frame, runtime.ReplyMarkerFrame) else []
        self.note("push", type(frame).__name__, getattr(frame, "text", None), direction.name, *marker)

    async def notify(self, payload):
        self.note("notify", payload)
        self.notices += 1
        delay = self.case.setup.get("notice_delay", {}).get(self.notices, 0)
        if delay:
            await asyncio.sleep(delay / 1000)

    async def entry(self):
        b, c = self.brain, self.case
        args = deepcopy(c.args)
        self.note("input", c.entry, c.text, args)
        if c.entry == "_say":
            return await b._say(c.text, **args)
        decision = RouteDecision(kind=RouteKind(c.setup.get("route", "chat")),
                                 **c.setup.get("decision", {}))
        if "prefetch" in c.setup:
            query = c.setup["prefetch"]
            b._kb_prefetch = (query, b.create_task(self.providers.search(
                RetrievalRequest(query=query, tenant_id=b._config.tenant_id, bot_id=b._config.bot_id))))
        if c.entry == "_deliver_grounded_workflow_reply":
            return await b._deliver_grounded_workflow_reply(decision=decision, text=c.text,
                started=time.perf_counter(), workflow_name="booking", **args)
        if c.entry == "_generate_reply":
            return await b._generate_reply(c.text, decision, time.perf_counter(), **args)
        raise ValueError(c.entry)

    async def input(self, op, data):
        self.note("input", op, data)
        if op == "playback_pause":
            self.brain._note_reply_playback_pause(data["active"])
        elif op == "cancel":
            await self.brain._cancel_generation("barge_in")
        else:
            await self.brain.process_frame(FRAME_TYPES[op](**data), FrameDirection.DOWNSTREAM)

    def run(self):
        b, loop = self.brain, self.loop
        def start_generation():
            b._generation = b.create_task(self.entry())

        loop.call_soon(start_generation)
        loop.drain()
        task = b._generation
        for at, op, data in self.case.events:
            loop.advance(at)
            actor = loop.create_task(self.input(op, data))
            loop.drain()
            if actor.done():
                actor.result()
        loop.advance(self.case.end)
        loop.drain()
        if not task.done():
            raise AssertionError(f"entry still running in {self.case.name}")
        outcome = "cancelled" if task.cancelled() else type(task.exception()).__name__ if task.exception() else "done"
        for actor in loop.tasks:
            if actor is not task and actor.done() and not actor.cancelled():
                # A failed provider read is delivered to the entry by anext.
                if isinstance(actor.exception(), (StopAsyncIteration, ProviderError)):
                    continue
                actor.result()
        loop.run_until_complete(loop.shutdown_asyncgens())
        fields = ("role", "text", "route", "kb_used", "kb_sources", "latency_ms")
        returned = task.result() if outcome == "done" else None
        returned_index = next((i for i, turn in enumerate(b._recorder.turns) if turn is returned), None)
        self.note("end", outcome, {
            "returned_transcript_index": returned_index,
            "turn_reply_queued": b._turn_reply_queued,
            "llm_service_tiers": b._recorder.llm_service_tiers,
            "recording_notice_given": b._policy.recording_notice_given if b._policy is not None else None,
            "history": b._history,
            "turns": [{k: getattr(t, k) for k in fields} for t in b._recorder.turns],
            "usage": b._recorder.usage, "last_bot_reply": b._last_bot_reply,
            "reply_nodes": b._reply_nodes, "heard_nodes": b._heard_nodes,
            "unheard_reply": b._unheard_reply, "reply_marker": b._reply_marker,
        })
        recorded = list(self.rows)
        loop.run_until_complete(b.cleanup())
        loop.finish()
        return recorded


def replay(case, entered=None):
    loop = VirtualLoop()

    def virtual_time(zone):
        return time_context_section(zone, now=datetime.fromtimestamp(loop.wall(), timezone.utc))

    class ClockDateTime(datetime):
        @classmethod
        def now(cls, tz=None):
            return datetime.fromtimestamp(loop.wall(), tz)

    try:
        # Monitor construction as well as generation. Some prompt sections are
        # assembled only once at call setup. Monitoring never writes golden rows.
        monitor = (method_calls(object.__new__(runtime.ConversationBrain),
                                lambda _, name: entered.add(name)) if entered is not None else nullcontext())
        with isolated(loop), patch.object(config, "get_settings", return_value=SimpleNamespace(retrieval_min_score=.45)), \
                patch.object(runtime, "time_context_section", virtual_time), \
                patch.object(runtime, "provider_health", provider_health.ProviderHealth()), \
                patch.object(provider_health, "datetime", ClockDateTime), monitor:
            scene = Scene(loop, case)
            return scene.run()
    finally:
        try:
            if loop.pending():
                loop.finish()
        finally:
            loop.close()
