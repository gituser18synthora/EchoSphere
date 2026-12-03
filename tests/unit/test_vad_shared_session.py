"""All calls of a process share one Silero ONNX session; each keeps its own state.

2026-12-03 (production load test): pipecat built a new ONNX Runtime session
for every call's analyzer — 150-180 ms of CPU under the interpreter lock, on
the event loop, each time a call connected (446 and 535 ms on a loaded
host). Every other call of that process lost its audio for that long. The
session is stateless (recurrent state and context go in and come out on
every run), so one is enough.
"""
import numpy as np
from pipecat.audio.vad import silero
from pipecat.audio.vad.silero import SileroVADAnalyzer
from pipecat.audio.vad.vad_analyzer import VADParams

from voice_runtime import vad_confidence
from voice_runtime.vad_confidence import ConfidenceTrackingSileroVADAnalyzer


def _analyzer(rate: int = 16000):
    analyzer = ConfidenceTrackingSileroVADAnalyzer(params=VADParams())
    analyzer.set_sample_rate(rate)
    return analyzer


def _windows(rate: int, count: int, seed: int) -> list[bytes]:
    """Speech-like bursts and silence, one analyzer window each."""
    rng = np.random.default_rng(seed)
    size = 512 if rate == 16000 else 256
    t = np.arange(size) / rate
    out = []
    for i in range(count):
        if (i // 12) % 2:
            wave = np.zeros(size)
        else:
            f0 = 110 + 40 * rng.random()
            wave = sum(np.sin(2 * np.pi * f0 * k * t + rng.random()) / k for k in range(1, 12))
            wave = wave * 6000 + rng.normal(0, 300, size)
        out.append(np.clip(wave, -32768, 32767).astype("<i2").tobytes())
    return out


def _scores(analyzer, windows) -> list[float]:
    return [float(np.asarray(analyzer.voice_confidence(w)).ravel()[0]) for w in windows]


def test_two_calls_share_the_session_and_not_the_state():
    a, b = _analyzer(), _analyzer()
    assert a._model.session is b._model.session
    assert a._model is not b._model and a._model._state is not b._model._state
    before = b._model._state.copy()
    _scores(a, _windows(16000, 30, seed=1))
    assert not np.array_equal(a._model._state, before)      # a moved on
    assert np.array_equal(b._model._state, before)          # b did not


def test_scores_equal_pipecats_own_analyzer_window_for_window():
    """Same model, same numbers: with interleaved calls at both sample rates."""
    for rate in (16000, 8000):
        reference = SileroVADAnalyzer(params=VADParams())
        reference.set_sample_rate(rate)
        assert type(reference._model) is vad_confidence._SILERO_MODEL      # its own session
        windows = _windows(rate, 60, seed=rate)
        expected = _scores(reference, windows)
        first, second = _analyzer(rate), _analyzer(rate)
        got_first, got_second = [], []
        for window in windows:                                # two calls, turn about
            got_first += _scores(first, [window])
            got_second += _scores(second, [window])
        assert got_first == expected and got_second == expected
        assert max(expected) > 0.5 > min(expected), "the fixture must cross the threshold"


def test_pipecat_is_left_as_it_was_after_a_call_is_built():
    original = silero.SileroOnnxModel
    _analyzer()
    assert silero.SileroOnnxModel is original
    assert original is vad_confidence._SILERO_MODEL


def test_building_a_call_after_the_first_does_not_load_the_model(monkeypatch):
    _analyzer()                                               # the process session exists
    import onnxruntime

    def refuse(*args, **kwargs):
        raise AssertionError("a second ONNX session was built")

    monkeypatch.setattr(onnxruntime, "InferenceSession", refuse)
    analyzer = _analyzer()
    assert _scores(analyzer, _windows(16000, 3, seed=3))


def test_the_confidence_history_is_still_recorded():
    analyzer = _analyzer()
    scores = _scores(analyzer, _windows(16000, 10, seed=5))
    recorded = [c for _t, c in analyzer._history]
    assert recorded == scores


def test_warm_up_builds_the_session_once(monkeypatch):
    vad_confidence.warm_silero_session()
    assert vad_confidence._session_templates
    assert len(vad_confidence._session_templates) == 1
