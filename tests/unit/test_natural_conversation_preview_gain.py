"""Bot breathing previews use the same attenuation as call playback."""

from types import SimpleNamespace

import pytest

import backend.routers.natural_conversation as router
from shared.audio.pcm import wav_to_pcm
from voice_runtime.latency_filler import FillerClipLibrary, scale_pcm


@pytest.mark.parametrize("gain", [0.0, -6.0])
def test_clip_preview_applies_effective_bot_gain_without_changing_shared_pcm(monkeypatch, gain):
    library = FillerClipLibrary(None)
    clip_id = "synth:breath:male:3"
    original = library.render_clip(clip_id, router.PREVIEW_SAMPLE_RATE)
    monkeypatch.setattr(router, "get_filler_library", lambda: library)
    monkeypatch.setattr(router, "_bot_checked", lambda *args: SimpleNamespace(id="bot-test"))
    monkeypatch.setattr(router, "_load_config_sync", lambda *args: SimpleNamespace(
        human_speech={"breath_gain_db": gain},
    ))

    response = router.natural_conversation_clip("bot-test", id=clip_id, user=None, db=None)

    pcm, rate = wav_to_pcm(response.body)
    assert rate == router.PREVIEW_SAMPLE_RATE
    assert pcm == scale_pcm(original, gain)
    assert library.render_clip(clip_id, rate) == original
    # A settings change must revalidate the otherwise unchanged preview URL.
    assert response.headers["cache-control"] == "private, no-cache"


def test_catalog_separates_native_choices_from_default_rotation(monkeypatch):
    languages = ["te", "kn", "ml", "ta", "gu"]
    config = SimpleNamespace(language="hi-IN", languages=["en", *languages], human_speech={},
                             tts={"provider": "sarvam", "model": "bulbul:v3", "voice": "tanya"})
    monkeypatch.setattr(router, "_bot_checked", lambda *args: SimpleNamespace(id="bot-test"))
    monkeypatch.setattr(router, "_load_config_sync", lambda *args: config)
    monkeypatch.setattr(router, "get_filler_library", lambda: FillerClipLibrary(None))
    monkeypatch.setattr(router, "get_voiced_cue_library", lambda: SimpleNamespace(ready=lambda *args: False))
    cues = router.natural_conversation_audio("bot-test", user=None, db=None)["data"]["cues"]
    for lang in languages:
        assert cues[lang]["defaultSelection"] == {"primary": "hmm", "alternates": []}
        ids = [o["id"] for o in cues[lang]["options"]["hmm"]]
        assert len(ids) == 6 and ids[1:] == cues[lang]["nativeSelection"]["alternates"]
    assert all("nativeSelection" not in cues[lang] for lang in ("hi", "en"))
