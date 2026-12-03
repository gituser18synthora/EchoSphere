"""Scriptable peers for waits owned by a different task or subsystem."""
import asyncio
from dataclasses import asdict
from types import SimpleNamespace

from tests.unit.test_opening_affirm_and_language_rescue import _GateStub
from voice_runtime.identifier_capture import IdentifierCapture
from voice_runtime.transcript_gate import resolve_allowed_languages


class Actors:
    def __init__(self, scene):
        self.scene = scene
        self.b = b = scene.brain
        self.loop = scene.loop
        self.last_speech = None
        scene.gate.last_speech_at = lambda: self.last_speech
        initial = scene.case.initial
        if initial.get("collections"):
            from voice_runtime.call_policy import CollectionCallPolicy
            b._policy = CollectionCallPolicy(language=b._config.language)
            b._recorder.call_state = {}
        if initial.get("hold_filler_cancel"):
            b._latency_filler = SimpleNamespace(cancel=self.wait_for_filler_cancel)
        if initial.get("backchannel"):
            b._naturalness = type(b._naturalness)({"enabled": True, "backchannels": True})
        if initial.get("identifier"):
            b._identifier_capture = IdentifierCapture("booking", "id", "code",
                {"type": "regex", "pattern": r"^\d{6}$"}, started_at=self.loop.now)
        if "languages" in initial:
            b._config.languages = list(initial["languages"])
            b._allowed_stt_languages = resolve_allowed_languages({}, b._config.languages)
        if initial.get("batch"):
            gate = _GateStub()
            gate.retained = (bytes(32000), 16000)
            b._audio_gate = gate
            b._batch_transcriber = self.batch
            if initial["batch"] == "mislabel":
                b._config.language = b._conversation_language = "ml-IN"
                b._config.languages = ["ml-IN", "en-IN", "hi-IN"]
                b._allowed_stt_languages = resolve_allowed_languages({}, b._config.languages)
        if initial.get("generation") == "workflow":
            b._workflows = SimpleNamespace(rollback_last_turn=self.rollback)
        if initial.get("finish_during_cancel"):
            b._cancel_latency_filler = self.cancel_filler

    async def wait_for_filler_cancel(self, reason):
        if reason == "barge_in":
            await self.scene.barrier("filler")

    async def rollback(self, **request):
        self.loop.note("workflow.request", request, self.scene.snapshot())
        result = await self.scene.barrier("rollback")
        self.loop.note("workflow.result", result, self.scene.snapshot())
        if result == "error":
            raise RuntimeError("scripted workflow failure")
        return result

    async def batch(self, pcm, rate, language):
        self.loop.note("provider.request", len(pcm), rate, language)
        result = await self.scene.barrier("batch")
        self.loop.note("provider.result", result)
        if result == "error":
            raise RuntimeError("scripted batch failure")
        return result

    async def cancel_filler(self, reason):
        if reason == "late_transcript_merge":
            release = self.scene.barrier("generation")
            if not release.done():
                self.loop.note("filler.cancel", self.scene.snapshot())
                release.set_result(True)
                # The cancelling task yields here, exactly as it does to filler I/O.
                await asyncio.sleep(0)

    async def gate(self, during_bot=False, level=-30, new_burst=False, segment_ms=1500):
        gate = self.scene.gate
        if new_burst:
            gate.segments_started += 1
            self.last_speech = self.loop.now
        gate.snapshot = {"snr_db": 30.0, "speech_dbfs": level, "during_bot_audio": during_bot,
                         "segment_ms": segment_ms, "live": False}

    async def verdict(self, probability=.985):
        self.b._latency.note_smart_turn(probability=probability, is_complete=True, inference_ms=68)
        self.b._latency.mark_endpoint_by("smart_turn")

    async def claim(self, text, onset):
        b = self.b
        b._open_turn.text = text
        b._open_turn.audio_start = onset
        claim = b._claim_open_turn()
        self.scene.claims.append(claim)
        self.loop.note("claim", len(self.scene.claims), claim[0], b._open_turn.text,
                       id(claim) in b._claimed_audio_starts, b._open_turn.audio_start)

    async def rewind_unclaimed(self):
        await self.b._rollback_open_turn()

    async def rewind(self, index):
        await self.b._rollback_open_turn(self.scene.claims[index])
        self.loop.note("restored.onset", self.b._transcript_timing.take_start())
        self.b._pending_segments.clear()

    async def preload_tasks(self):
        # Simulate provider work already in flight when the transport disconnects.
        async def pending():
            await self.loop.create_future()
        for slot in ("_decision_prefetch", "_classify_prefetch", "_kb_prefetch"):
            setattr(self.b, slot, ("first", self.loop.create_task(pending())))
        self.b._extraction_ahead = ("booking", "first", self.loop.create_task(pending()))
        self.b._decision_warmup_task = self.loop.create_task(pending())

    async def speculate(self):
        from voice_runtime.speculative_reply import SpeculativeReply

        async def stream(messages, **options):
            yield "Speculative booking reply"
            await self.loop.create_future()
        self.b._speculation = SpeculativeReply(
            SimpleNamespace(stream=stream), messages=[], system="booking", temperature=0,
            max_tokens=16, assumed_route="chat", create_task=self.loop.create_task,
        )

    async def inspect(self):
        self.loop.note("observe", self.scene.snapshot())

    def make_strategy(self, settings):
        from pipecat.frames.frames import UserStartedSpeakingFrame
        from pipecat.processors.frame_processor import FrameDirection
        from tests.unit.test_barge_in_background import verdict
        from voice_runtime.barge_in import WordConfirmedBargeInStrategy

        settings = dict(settings)
        label = settings.pop("classifier", None)
        context = settings.pop("short_context", None)
        strategy = WordConfirmedBargeInStrategy(
            **settings, speech_classifier=lambda: verdict(label) if label else None,
            short_final_context=lambda text: context or self.b._short_barge_in_context(text),
            on_confirmed=lambda why, age: self.loop.note("barge.confirm", why, age),
            on_provisional_change=lambda *args: self.loop.note("barge.provisional", *args),
            on_suppressed=lambda arbiter, age, level, enforced: self.loop.note(
                "barge.suppress", arbiter, age, asdict(level), enforced),
        )

        async def confirmed():
            await self.b.process_frame(UserStartedSpeakingFrame(), FrameDirection.DOWNSTREAM)
        strategy.trigger_user_turn_started = confirmed
        return strategy
