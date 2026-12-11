"""One word in two Unicode spellings is one key term.

DEMO, 2026-12-11: a saved workflow carried one Hindi word both with a
precomposed nukta letter and with the base letter plus U+093C. The automatic
key-term list then held it twice, Sarvam closed every streaming socket with
code 4000 "Keyterms must not contain duplicates", and seven calls in a row had
no transcription. A probe of the endpoint the same day: canonically equivalent
spellings and exact repeats are refused; case, punctuation, compatibility
forms and a different spelling of the same word are accepted.
"""

import json
import unicodedata

from websockets.exceptions import ConnectionClosedError
from websockets.frames import Close

from shared.bot_config import ResolvedBotConfig
from shared.providers.stt.sarvam_keyterms import (
    MAX_KEYTERMS,
    derive_keyterms,
    keyterm_problems,
    normalize_keyterms,
)
from voice_runtime.pipeline import build_stt_service

PRECOMPOSED = "फ़ोन"          # one code point for the nukta letter
DECOMPOSED = "फ़ोन"     # base letter + U+093C
REFUSAL = "Keyterms must not contain duplicates. (request_id: test)"


def _nfc(terms):
    return [unicodedata.normalize("NFC", term) for term in terms]


class _Recorder:
    def __init__(self) -> None:
        self.events: list[tuple[str, dict]] = []

    def add_event(self, kind: str, **data) -> None:
        self.events.append((kind, data))

    def of(self, kind: str) -> list[dict]:
        return [data for k, data in self.events if k == kind]


def _closed(code: int, reason: str) -> ConnectionClosedError:
    return ConnectionClosedError(Close(code, reason), Close(code, reason), True)


def _config(keyterms: list[str]) -> ResolvedBotConfig:
    return ResolvedBotConfig(
        tenant_id="t", bot_id="b", bot_name="Test", version="1", published=True,
        language="hi-IN", languages=["hi-IN", "en-IN"],
        stt={
            "provider": "sarvam", "model": "saaras:v4", "language": "",
            "api_key_reference": "env:TEST_SARVAM_API_KEY",
            "settings": {"keyterms": keyterms},
        },
    )


class TestOneTermPerWord:
    def test_the_two_spellings_differ_as_strings_and_are_canonically_equal(self):
        assert PRECOMPOSED != DECOMPOSED
        assert _nfc([PRECOMPOSED]) == _nfc([DECOMPOSED])

    def test_second_spelling_is_dropped_and_the_first_is_kept_as_written(self):
        assert normalize_keyterms([PRECOMPOSED, "bill", DECOMPOSED]) == [PRECOMPOSED, "bill"]
        assert normalize_keyterms([DECOMPOSED, "bill", PRECOMPOSED]) == [DECOMPOSED, "bill"]

    def test_terms_sarvam_accepts_as_distinct_stay_distinct(self):
        # Each pair connected in the probe of 2026-12-11.
        pairs = [
            ["Bill", "bill"],                                   # case
            ["bill", "bill."],                                  # punctuation
            ["post paid", "post-paid"],
            ["दूँगा", "दूंगा"],   # chandrabindu / anusvara
            ["bill", "ｂｉｌｌ"],               # full-width Latin
            ["bill", "बिल"],                     # Latin / Devanagari
        ]
        for pair in pairs:
            assert normalize_keyterms(pair) == pair, pair

    def test_a_second_spelling_does_not_count_against_the_limit(self):
        terms = [f"t{i}" for i in range(MAX_KEYTERMS - 1)] + [PRECOMPOSED, DECOMPOSED]
        assert keyterm_problems(terms) == []
        assert len(normalize_keyterms(terms)) == MAX_KEYTERMS


class TestDerivedList:
    def _workflow(self, *labels: str) -> dict:
        return {"nodes": [], "edges": [{"from": "a", "to": "b", "label": label} for label in labels]}

    def test_a_workflow_with_both_spellings_gives_the_word_once(self):
        workflow = self._workflow(
            f"{PRECOMPOSED} band hai/{DECOMPOSED} band hai",
            f"{DECOMPOSED} kharab/{PRECOMPOSED} kharab",
        )
        terms = derive_keyterms(workflows=[workflow], languages=["hi-IN", "en-IN"])
        assert terms.count(PRECOMPOSED) + terms.count(DECOMPOSED) == 1
        assert len(set(_nfc(terms))) == len(terms)

    def test_both_spellings_count_as_one_word_for_the_ranking(self):
        # Four phrases use the word (two per spelling); three use "kharab".
        workflow = self._workflow(
            f"{PRECOMPOSED} aaya/{PRECOMPOSED} gaya/{DECOMPOSED} mila/{DECOMPOSED} diya",
            "kharab hai/kharab tha/kharab hua",
        )
        terms = derive_keyterms(workflows=[workflow], languages=["hi-IN", "en-IN"])
        assert terms.index(PRECOMPOSED) < terms.index("kharab")

    def test_a_list_without_a_second_spelling_is_unchanged(self):
        workflow = self._workflow(f"{PRECOMPOSED} band hai/bill jama/payment receipt", "bill galat/receipt nahi mili")
        terms = derive_keyterms(workflows=[workflow], languages=["hi-IN", "en-IN"])
        assert PRECOMPOSED in terms and "bill" in terms and "receipt" in terms
        assert terms == normalize_keyterms(terms)


class TestRefusedListDoesNotStopTheCall:
    async def test_refusal_drops_the_key_terms_for_the_next_connect(self, monkeypatch):
        monkeypatch.setenv("TEST_SARVAM_API_KEY", "k")
        recorder = _Recorder()
        service = build_stt_service(_config(["Zepto", "New Delhi"]), recorder=recorder)
        try:
            proxy = service._sarvam_client._speech_to_text_streaming
            assert json.loads(proxy.connect_defaults["keyterms"]) == ["Zepto", "New Delhi"]

            service._note_closed_socket(_closed(4000, REFUSAL))

            assert service.keyterms == [] and service._keyterms == []
            assert "keyterms" not in proxy.connect_defaults
            assert proxy.connect_defaults["input_audio_codec"] == "pcm_s16le"
            captured: dict = {}

            class _Inner:
                def connect(self, **kwargs):
                    captured.update(kwargs)
                    return "ctx"

            proxy._client = _Inner()
            proxy.connect(model="saaras:v4")
            assert "keyterms" not in captured
            [event] = recorder.of("stt_keyterms_refused")
            assert event["count"] == 2 and "duplicates" in event["detail"]
            assert service._socket_send_failed is True
        finally:
            await service.cleanup()

    async def test_refusal_is_seen_when_the_socket_was_already_marked_closed(self, monkeypatch):
        monkeypatch.setenv("TEST_SARVAM_API_KEY", "k")
        recorder = _Recorder()
        service = build_stt_service(_config(["Zepto"]), recorder=recorder)
        try:
            service._note_closed_socket(_closed(1006, "abnormal closure"))
            assert service.keyterms == ["Zepto"]
            service._note_closed_socket(_closed(4000, REFUSAL))
            assert service.keyterms == []
            assert len(recorder.of("stt_socket_send_closed")) == 1
            assert len(recorder.of("stt_keyterms_refused")) == 1
        finally:
            await service.cleanup()

    async def test_refusal_is_recorded_once(self, monkeypatch):
        monkeypatch.setenv("TEST_SARVAM_API_KEY", "k")
        recorder = _Recorder()
        service = build_stt_service(_config(["Zepto"]), recorder=recorder)
        try:
            service._note_closed_socket(_closed(4000, REFUSAL))
            service._note_closed_socket(_closed(4000, REFUSAL))
            assert len(recorder.of("stt_keyterms_refused")) == 1
        finally:
            await service.cleanup()

    async def test_a_close_for_another_reason_keeps_the_key_terms(self, monkeypatch):
        monkeypatch.setenv("TEST_SARVAM_API_KEY", "k")
        recorder = _Recorder()
        service = build_stt_service(_config(["Zepto"]), recorder=recorder)
        try:
            service._note_closed_socket(_closed(1011, "internal error"))
            proxy = service._sarvam_client._speech_to_text_streaming
            assert service.keyterms == ["Zepto"]
            assert json.loads(proxy.connect_defaults["keyterms"]) == ["Zepto"]
            assert recorder.of("stt_keyterms_refused") == []
        finally:
            await service.cleanup()
