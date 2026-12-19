"""StreamingTTSRouter mid-turn flush finals — unit level, no pipeline.

Regression for the flush-hint bug: a TTSFlushHintFrame flush made Sarvam emit
a completion "final" while the LLM was still streaming the same turn; the
router finalized the generation (TTSStoppedFrame, audio context removed) and
every subsequent audio chunk of the reply was rejected. A mid-turn final must
be ignored; only the end-of-turn final (or a failure) closes the generation.
"""

import asyncio

from pipecat.frames.frames import TTSAudioRawFrame, TTSStoppedFrame
from pipecat.processors.frame_processor import FrameDirection

from shared.providers.tts.streaming import (
    StreamingTTSProvider,
    TTSStreamEvent,
    TTSStreamSettings,
)
from voice_runtime.frames import SwitchVoiceLanguageFrame
from voice_runtime.tts_router import StreamingTTSRouter, _Generation, _Sentence

ENGINE = {"provider": "sarvam", "model": "bulbul:v3", "voice": "shubh"}
KEY = ("sarvam", "bulbul:v3", "shubh")


class FakeProvider(StreamingTTSProvider):
    name = "fake-tts"

    def __init__(self):
        super().__init__(TTSStreamSettings(
            provider="sarvam", model="bulbul:v3", voice="shubh",
            language="hi-IN", sample_rate=16000,
        ))
        self.calls: list[tuple] = []

    async def connect(self):
        self.calls.append(("connect",))

    async def configure(self, settings):
        self.calls.append(("configure",))

    async def synthesize_stream(self, text, *, generation_id):
        self._begin_generation(generation_id)
        self.calls.append(("text", generation_id, text))

    async def flush(self, generation_id):
        self.calls.append(("flush", generation_id))

    async def finish(self, generation_id):
        self.calls.append(("finish", generation_id))

    async def cancel(self, generation_id):
        self.calls.append(("cancel", generation_id))

    async def close(self):
        self.calls.append(("close",))


class FakeRecorder:
    session_id = "vs_unit"

    def __init__(self):
        self.events: list[dict] = []
        self.persisted: list[str] = []

    def add_event(self, kind, **data):
        self.events.append({"kind": kind, **data})

    def add_tts_usage(self, **kwargs):
        pass

    async def flush_event(self, kind, **data):
        self.add_event(kind, **data)
        self.persisted.append(kind)


def make_router(**kwargs):
    router = StreamingTTSRouter(
        tts_config={"provider": "sarvam", "model": "bulbul:v3", "voice": "shubh",
                    "settings": {}, "api_key_reference": "",
                    "language_map": {}, "fallback": None},
        language="hi-IN", sample_rate=16000, **kwargs,
    )
    router._sample_rate = 16000       # normally set by StartFrame
    router._task_manager = object()   # routes create_task to the stub below
    router.appended = []
    router.removed = []
    router.tasks = []

    async def append(context_id, frame):
        router.appended.append((context_id, frame))

    async def remove(context_id):
        router.removed.append(context_id)

    async def noop(*args, **kwargs):
        pass

    def create_task(coro, *args, **kwargs):
        task = asyncio.get_running_loop().create_task(coro)
        router.tasks.append(task)
        return task

    router.append_to_audio_context = append
    router.remove_audio_context = remove
    router.audio_context_available = lambda context_id: context_id not in router.removed
    router.stop_ttfb_metrics = noop
    router.create_task = create_task
    return router


def stopped_frames(router):
    return [f for _, f in router.appended if isinstance(f, TTSStoppedFrame)]


def audio_frames(router):
    return [f for _, f in router.appended if isinstance(f, TTSAudioRawFrame)]


async def test_midturn_flush_final_does_not_finalize_generation():
    router = make_router()
    state = _Generation(engine=ENGINE, provider=FakeProvider())
    router._generations["ctx1"] = state

    await router._dispatch_event(KEY, TTSStreamEvent(
        kind="audio", generation_id="ctx1", audio=b"\x01\x02" * 8,
    ))
    # Flush-hint-induced provider final while the LLM is still streaming.
    await router._dispatch_event(KEY, TTSStreamEvent(kind="final", generation_id="ctx1"))
    assert "ctx1" in router._generations          # generation survives
    assert router.removed == []                    # audio context stays open
    assert stopped_frames(router) == []
    assert state.midturn_final_seen is True

    # Synthesis continues on the same generation: audio is still accepted.
    await router._dispatch_event(KEY, TTSStreamEvent(
        kind="audio", generation_id="ctx1", audio=b"\x01\x02" * 8,
    ))
    assert len(audio_frames(router)) == 2

    # End of turn: the completion marker is set, the next final closes out.
    state.turn_complete = True
    await router._dispatch_event(KEY, TTSStreamEvent(kind="final", generation_id="ctx1"))
    assert "ctx1" not in router._generations
    assert router.removed == ["ctx1"]
    assert len(stopped_frames(router)) == 1


async def test_completion_marker_set_before_end_of_turn_flush():
    """The end-of-turn flush (run by super().on_turn_context_completed) must
    always find turn_complete already set — otherwise the final it produces
    would race the marker and could be dropped as a mid-turn final."""
    router = make_router()
    provider = FakeProvider()
    state = _Generation(engine=ENGINE, provider=provider)
    state.got_audio = True
    router._generations["ctx2"] = state
    router._turn_context_id = "ctx2"

    marker_at_flush = []
    original_flush = provider.flush

    async def observing_flush(generation_id):
        marker_at_flush.append(state.turn_complete)
        await original_flush(generation_id)

    provider.flush = observing_flush
    await router.on_turn_context_completed()
    assert marker_at_flush == [True]


async def test_ignored_final_with_no_more_text_closes_at_end_of_turn():
    """A flush-hint final followed by NO further text: the provider owes no
    second final, so end-of-turn must close the generation directly instead
    of waiting forever."""
    router = make_router()
    state = _Generation(engine=ENGINE, provider=FakeProvider())
    state.got_audio = True
    router._generations["ctx3"] = state

    await router._dispatch_event(KEY, TTSStreamEvent(kind="final", generation_id="ctx3"))
    assert "ctx3" in router._generations

    router._turn_context_id = "ctx3"
    await router.on_turn_context_completed()
    assert "ctx3" not in router._generations
    assert router.removed == ["ctx3"]
    assert len(stopped_frames(router)) == 1


async def test_pause_mode_sentence_finals_still_drive_serialization():
    """Pause mode relies on per-sentence finals for sub-generations — they
    must keep releasing the next sentence mid-turn and must NOT be gated."""
    router = make_router(pause_ms=200)
    provider = FakeProvider()
    state = _Generation(engine=ENGINE, provider=provider)
    router._generations["ctx4"] = state
    state.pending.append(_Sentence(text="One."))
    state.pending.append(_Sentence(text="Two."))

    await router._dispatch_next_sentence("ctx4", state)
    assert state.active == "ctx4~1"

    # Mid-turn per-sentence final releases the next sentence — no close-out.
    await router._dispatch_event(KEY, TTSStreamEvent(kind="final", generation_id="ctx4~1"))
    assert state.active == "ctx4~2"
    assert "ctx4" in router._generations

    state.turn_complete = True
    await router._dispatch_event(KEY, TTSStreamEvent(kind="final", generation_id="ctx4~2"))
    assert "ctx4" not in router._generations
    assert len(stopped_frames(router)) == 1


async def test_finalize_backgrounds_the_recorder_write():
    """The tts_provider_used persistence runs off the event pump — finalize
    schedules it as a task instead of awaiting the Mongo round-trip."""
    recorder = FakeRecorder()
    router = make_router(recorder=recorder)
    state = _Generation(engine=ENGINE, provider=FakeProvider())
    router._generations["ctx5"] = state

    await router._finalize_generation("ctx5", failed=False)
    assert len(router.tasks) == 1
    await asyncio.gather(*router.tasks)
    assert recorder.persisted == ["tts_provider_used"]


async def test_language_switch_prewarms_unconnected_engine():
    router = make_router()
    router._language_map = {
        "en-US": {"provider": "elevenlabs", "model": "eleven_flash_v2_5",
                  "voice": "v1", "params": {}, "api_key_reference": "env:X"},
    }
    warmed = []
    provider = FakeProvider()

    async def fake_get_provider(engine, locale):
        warmed.append((engine.get("provider"), locale))
        return provider

    router._get_provider = fake_get_provider
    await router.process_frame(
        SwitchVoiceLanguageFrame(language="en-US"), FrameDirection.DOWNSTREAM
    )
    await asyncio.gather(*router.tasks)
    assert warmed == [("elevenlabs", "en-US")]
    assert ("connect",) in provider.calls


async def test_reply_marker_rides_the_generation_and_reports_completion_upstream():
    """ReplyMarkerFrame → attached to the NEXT generation created; finishing
    that generation pushes ReplyTTSCompleteFrame upstream with the marker."""
    from voice_runtime.frames import ReplyMarkerFrame, ReplyTTSCompleteFrame

    router = make_router()
    pushed = []

    async def push(frame, direction=FrameDirection.DOWNSTREAM):
        pushed.append((frame, direction))

    router.push_frame = push
    await router.process_frame(ReplyMarkerFrame(marker=7), FrameDirection.DOWNSTREAM)
    assert router._pending_marker == 7
    assert pushed == []                      # never forwarded to the transport

    # The generation the reply creates consumes the marker …
    state = _Generation(engine=ENGINE, provider=FakeProvider())
    state.marker, router._pending_marker = router._pending_marker, None
    router._generations["ctx7"] = state
    assert state.marker == 7 and router._pending_marker is None

    # … and completion reports it upstream once, after the audio.
    await router._dispatch_event(KEY, TTSStreamEvent(
        kind="audio", generation_id="ctx7", audio=b"\x01\x02" * 8,
    ))
    state.turn_complete = True
    await router._dispatch_event(KEY, TTSStreamEvent(kind="final", generation_id="ctx7"))
    completes = [f for f, d in pushed if isinstance(f, ReplyTTSCompleteFrame)]
    assert len(completes) == 1
    assert completes[0].marker == 7 and completes[0].failed is False
    assert pushed[-1][1] == FrameDirection.UPSTREAM


async def test_untracked_generation_reports_nothing_and_failure_is_flagged():
    from voice_runtime.frames import ReplyTTSCompleteFrame

    router = make_router()
    pushed = []

    async def push(frame, direction=FrameDirection.DOWNSTREAM):
        pushed.append(frame)

    router.push_frame = push
    plain = _Generation(engine=ENGINE, provider=FakeProvider())
    router._generations["ctx-plain"] = plain
    plain.turn_complete = True
    await router._dispatch_event(KEY, TTSStreamEvent(kind="final", generation_id="ctx-plain"))
    assert not [f for f in pushed if isinstance(f, ReplyTTSCompleteFrame)]

    silent = _Generation(engine=ENGINE, provider=FakeProvider(), marker=3)
    router._generations["ctx-silent"] = silent
    silent.turn_complete = True            # no audio ever arrived
    await router._dispatch_event(KEY, TTSStreamEvent(kind="final", generation_id="ctx-silent"))
    completes = [f for f in pushed if isinstance(f, ReplyTTSCompleteFrame)]
    assert len(completes) == 1 and completes[0].marker == 3 and completes[0].failed is True


async def test_interrupted_generation_never_reports_completion():
    from voice_runtime.frames import ReplyTTSCompleteFrame

    router = make_router()
    pushed = []

    async def push(frame, direction=FrameDirection.DOWNSTREAM):
        pushed.append(frame)

    router.push_frame = push

    async def _noop_super(context_id):
        pass

    router._generations["ctx-cut"] = _Generation(
        engine=ENGINE, provider=FakeProvider(), marker=9,
    )
    import voice_runtime.tts_router as mod
    original = mod.TTSService.on_audio_context_interrupted
    mod.TTSService.on_audio_context_interrupted = lambda self, cid: _noop_super(cid)
    try:
        await router.on_audio_context_interrupted("ctx-cut")
    finally:
        mod.TTSService.on_audio_context_interrupted = original
    assert "ctx-cut" not in router._generations
    assert not [f for f in pushed if isinstance(f, ReplyTTSCompleteFrame)]


async def test_a_pause_hint_speaks_the_buffered_words_as_a_continuation():
    """A stalled reply stream sends a pause hint: the words still in the
    aggregator are spoken at once, in the reply's context, as the middle of a
    sentence (no sentence pause before what follows). They used to be lost:
    the router called a method Pipecat 1.13 no longer has."""
    from pipecat.frames.frames import TextFrame
    from pipecat.processors.frame_processor import FrameDirection

    from voice_runtime.frames import TTSFlushHintFrame
    from voice_runtime.spoken_text import SpokenTextReference

    spoken = SpokenTextReference()
    router = make_router(spoken_text=spoken)
    provider = FakeProvider()
    router._turn_context_id = "probe"
    router._generations["probe"] = _Generation(engine=ENGINE, provider=provider)
    seen = []
    run_tts = router.run_tts

    async def watching(text, context_id):
        seen.append((text.strip(), router._mid_turn_flush))
        async for frame in run_tts(text, context_id):
            yield frame

    async def discard(*args, **kwargs):
        pass

    router.run_tts = watching
    router.push_frame = discard
    try:
        await router._handle_text(TextFrame("Pick the green lever"))
        assert seen == []                                     # still waiting for the end of the sentence
        await router.process_frame(TTSFlushHintFrame(), FrameDirection.DOWNSTREAM)
        assert seen == [("Pick the green lever", True)]
        assert not spoken.is_echo("pick the green lever")     # sent, no audio yet
        await router._dispatch_event(KEY, TTSStreamEvent(kind="audio", generation_id="probe", audio=b"\x01\x02" * 8))
        assert spoken.is_echo("pick the green lever")
        assert router._mid_turn_flush is False
    finally:
        for task in router.tasks:
            task.cancel()
        await asyncio.gather(*router.tasks, return_exceptions=True)


async def test_a_sentence_waiting_behind_the_spoken_one_is_not_yet_on_the_line():
    """Pause mode sends one sentence at a time. Only a sentence sent for
    synthesis can come back as echo: the next one, still queued, is not in
    the reference until it is sent (and never if it is cancelled first)."""
    from voice_runtime.spoken_text import SpokenTextReference

    spoken = SpokenTextReference()
    router = make_router(spoken_text=spoken, pause_ms=350)
    provider = FakeProvider()
    router._turn_context_id = "probe"
    router._generations["probe"] = state = _Generation(engine=ENGINE, provider=provider)
    try:
        async for _ in router.run_tts("Open the brass gate.", "probe"):
            pass
        async for _ in router.run_tts("Then close the copper door.", "probe"):
            pass
        async for _ in router.run_tts("Lastly lock the silver box.", "probe"):
            pass
        assert len(state.pending) == 2                        # the others wait for the first
        assert spoken.is_echo("open the brass gate") is False  # sent, no audio yet

        async def sounds():
            await router._dispatch_event(KEY, TTSStreamEvent(
                kind="audio", generation_id=state.active, audio=b"\x01\x02" * 8,
            ))

        await sounds()
        assert spoken.is_echo("open the brass gate") is True
        assert spoken.is_echo("close the copper door") is False
        await router._dispatch_next_sentence("probe", state)  # the first finished: the second is sent
        assert spoken.is_echo("close the copper door") is False   # ... and has no audio yet
        await sounds()
        assert spoken.is_echo("close the copper door") is True
        assert spoken.is_echo("lock the silver box") is False  # the third still waits
    finally:
        for task in router.tasks:
            task.cancel()
        await asyncio.gather(*router.tasks, return_exceptions=True)


def _words_of(spoken, text):
    """When the words of ``text`` in the reference can first be heard."""
    from voice_runtime.spoken_text import echo_word
    keys = {echo_word(w) for w in text.split()}
    return [at for key, at, *_ in spoken._words if key in keys]


async def test_a_piece_is_dated_when_its_audio_can_first_play():
    """Audio arrives ahead of playout: the second sentence's words can be
    heard only after the first sentence and the pause before it have played,
    not when its audio reached the router."""
    from voice_runtime.spoken_text import SpokenTextReference

    spoken = SpokenTextReference()
    router = make_router(spoken_text=spoken, pause_ms=350)
    router.audio_context_available = lambda context_id: True
    provider = FakeProvider()
    router._turn_context_id = "probe"
    router._generations["probe"] = state = _Generation(engine=ENGINE, provider=provider)
    try:
        async for _ in router.run_tts("Open the brass gate.", "probe"):
            pass
        async for _ in router.run_tts("Then close the copper door.", "probe"):
            pass
        first = state.active
        await router._dispatch_event(KEY, TTSStreamEvent(kind="audio", generation_id=first, audio=b"\x01\x02" * 16000))
        await router._dispatch_event(KEY, TTSStreamEvent(kind="final", generation_id=first))
        await router._dispatch_event(KEY, TTSStreamEvent(kind="audio", generation_id=state.active, audio=b"\x01\x02" * 160))
        [opened] = set(_words_of(spoken, "open brass gate"))
        [closed] = set(_words_of(spoken, "close copper door"))
        assert closed - opened >= 1.0 + 0.35 - 0.05           # one second of speech, then the pause
    finally:
        for task in router.tasks:
            task.cancel()
        await asyncio.gather(*router.tasks, return_exceptions=True)


async def test_silent_audio_puts_no_piece_on_the_line():
    from voice_runtime.spoken_text import SpokenTextReference

    spoken = SpokenTextReference()
    router = make_router(spoken_text=spoken, pause_ms=350)
    provider = FakeProvider()
    router._turn_context_id = "probe"
    router._generations["probe"] = state = _Generation(engine=ENGINE, provider=provider)
    try:
        async for _ in router.run_tts("Open the brass gate.", "probe"):
            pass
        await router._dispatch_event(KEY, TTSStreamEvent(kind="audio", generation_id=state.active, audio=b"\x00\x00" * 160))
        assert spoken.is_echo("open the brass gate") is False
        await router._dispatch_event(KEY, TTSStreamEvent(kind="audio", generation_id=state.active, audio=b"\x01\x00" * 160))
        assert spoken.is_echo("open the brass gate") is True
    finally:
        for task in router.tasks:
            task.cancel()
        await asyncio.gather(*router.tasks, return_exceptions=True)


async def test_a_later_sentence_does_not_fill_in_a_silent_one_before_it():
    from voice_runtime.spoken_text import SpokenTextReference

    spoken = SpokenTextReference()
    router = make_router(spoken_text=spoken, pause_ms=350)
    provider = FakeProvider()
    router._turn_context_id = "probe"
    router._generations["probe"] = state = _Generation(engine=ENGINE, provider=provider)
    try:
        async for _ in router.run_tts("Open the brass gate.", "probe"):
            pass
        async for _ in router.run_tts("Then close the copper door.", "probe"):
            pass
        await router._dispatch_event(KEY, TTSStreamEvent(kind="final", generation_id=state.active))   # no audio at all
        await router._dispatch_event(KEY, TTSStreamEvent(kind="audio", generation_id=state.active, audio=b"\x01\x00" * 160))
        assert spoken.is_echo("close the copper door") is True
        assert spoken.is_echo("open the brass gate") is False
    finally:
        for task in router.tasks:
            task.cancel()
        await asyncio.gather(*router.tasks, return_exceptions=True)


async def test_stream_audio_before_a_flush_final_belongs_to_the_flushed_texts():
    """Stream mode: the provider ends each flush's audio with a final. Audio
    that comes before it is the flushed text's, never a text sent after the
    flush; inside one flush the byte share places it."""
    from voice_runtime.spoken_text import SpokenTextReference

    spoken = SpokenTextReference()
    router = make_router(spoken_text=spoken)
    provider = FakeProvider()
    router._turn_context_id = "probe"
    router._generations["probe"] = state = _Generation(engine=ENGINE, provider=provider)
    sound = b"\x01\x00" * 160
    try:
        async for _ in router.run_tts("Open the brass gate.", "probe"):
            pass
        await router.flush_audio("probe")
        assert state.flush_marks == [1]
        await router._dispatch_event(KEY, TTSStreamEvent(kind="audio", generation_id="probe", audio=sound))
        async for _ in router.run_tts("Then close the copper door.", "probe"):
            pass
        for _ in range(3):
            await router._dispatch_event(KEY, TTSStreamEvent(kind="audio", generation_id="probe", audio=sound))
        assert spoken.is_echo("open the brass gate") is True
        assert spoken.is_echo("close the copper door") is False    # still the first flush's audio
        await router.flush_audio("probe")
        assert state.flush_marks == [1, 2]
        await router.flush_audio("probe")
        assert state.flush_marks == [1, 2]                         # nothing new: no new group
        await router._dispatch_event(KEY, TTSStreamEvent(kind="final", generation_id="probe"))
        await router._dispatch_event(KEY, TTSStreamEvent(kind="audio", generation_id="probe", audio=sound))
        assert spoken.is_echo("close the copper door") is True
    finally:
        for task in router.tasks:
            task.cancel()
        await asyncio.gather(*router.tasks, return_exceptions=True)


async def test_a_cut_reply_forgets_the_words_no_one_could_hear_yet():
    from voice_runtime.spoken_text import SpokenTextReference

    spoken = SpokenTextReference()
    router = make_router(spoken_text=spoken, pause_ms=350)
    provider = FakeProvider()
    router._turn_context_id = "probe"
    router._generations["probe"] = state = _Generation(engine=ENGINE, provider=provider)
    try:
        async for _ in router.run_tts("Open the brass gate.", "probe"):
            pass
        async for _ in router.run_tts("Then close the copper door.", "probe"):
            pass
        await router._dispatch_event(KEY, TTSStreamEvent(kind="audio", generation_id=state.active, audio=b"\x01\x02" * 16000))
        await router._dispatch_event(KEY, TTSStreamEvent(kind="final", generation_id=state.active))
        await router._dispatch_event(KEY, TTSStreamEvent(kind="audio", generation_id=state.active, audio=b"\x01\x02" * 160))
        assert spoken.is_echo("close the copper door") is True     # queued behind a second of speech
        await router.on_audio_context_interrupted("probe")
        assert spoken.is_echo("close the copper door") is False    # cut before it could play
        assert spoken.is_echo("open the brass gate") is True       # that one was playing
    finally:
        for task in router.tasks:
            task.cancel()
        await asyncio.gather(*router.tasks, return_exceptions=True)
