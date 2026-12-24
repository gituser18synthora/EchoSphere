"""A lone "hello" from the caller: at pickup, and while the bot's reply is on its way.

Three moments, one rule each.

While the opening greeting is still playing, nothing changes: the greeting
goes on (see ``answer_pickup``).

After a greeting that ASKS something ("... am I speaking to X?"), a lone hello
gets that question again, as before. After a greeting that asks NOTHING ("Hello,
this is X calling."), a lone hello means "I am here, go on": the conversation
goes on at once (``goes_on``). It used to get the fixed word "Alright." and
then silence, so the caller said hello again and again and heard the reason
for the call ten seconds late (production, 2026-12-24). Where the bot opens
with a flow, the hello enters that flow without waiting for the decision
model (``fast_path``, the router's ``hello_enters``).

While a reply is being prepared and the caller checks the line again, they are
told at once, in the bot's own voice, that they are heard; the reply follows
the acknowledgement (``acknowledge_waiting``). One acknowledgement per reply,
none when the reply is already on its way to the speaker, none for words that
say more than hello. The sound is a short pre-rendered clip played by the
latency-filler processor, like the other waiting sounds: it is not the reply,
so the reply's own playback measurements stay exact, and caller speech cuts
it like any other sound of the bot.
"""

from __future__ import annotations

import logging
import re
import time
import unicodedata

from shared.orchestration.deterministic_answers import hello_only, pickup_salutation_only
from shared.orchestration.phrases import canned, entry_question
from shared.orchestration.voice_identity import active_voice_identity, adapt_authored_speaker_grammar

logger = logging.getLogger(__name__)

_CLAUSES = re.compile("(?<=[.!?" + chr(0x964) + "])\\s+")
# Letters of a word that carry a sound of their own (vowel signs are marks).
_SLIVER_LETTERS = 1
_SLIVER_LETTERS_LATIN = 2
FAST_PATH = "opening_hello"
ROUTE_REASON = "hello_entry_workflow"
# Two acknowledgements closer than this are one too many: the second hello
# is answered by the reply itself.
ACK_MIN_GAP_S = 6.0


def goes_on(brain, text: str) -> bool:
    """Whether a lone hello continues the conversation instead of being
    answered at pickup: the opening asked nothing, and the caller has had it."""
    opening = brain._opening_greeting
    if not opening or entry_question(opening["text"]) or not pickup_salutation_only(text):
        return False
    cut = opening["interrupted"] or opening["failed"]
    if not cut and not opening["heard"]:
        return False                       # still playing: the greeting goes on
    if cut and not opening["heard"] and not opening["recovered"] and opening["played"] < (
            brain._greeting_question_heard_after(opening["text"], opening.get("audio_s"))):
        return False                       # cut before it was heard: said again once
    brain._router.hello_enters = True
    return True


def fast_path(brain, text: str) -> str | None:
    """The hello enters the opening flow by rule: no decision request."""
    router = brain._router
    if (getattr(router, "hello_enters", False) and router.affirm_entry is not None
            and not brain._workflow_ever_routed and brain._active_workflow is None
            and pickup_salutation_only(text)):
        return FAST_PATH
    return None


def without_scrap(brain, text: str) -> str:
    """"Hello hello. Ho." is a hello: a sliver of a word next to a contact
    check is how speech-to-text ends a hello it half heard, and the decision
    model read that sliver as a yes and transferred the call (LOCAL audio
    run, 2026-12-24). The sliver is dropped. A yes or a no, a number, a
    question, or any word long enough to be an answer ("Hello. Delhi.") is
    the caller's and stays.
    """
    from shared.orchestration.ask_resolution import _BARE_NO_WORDS, _BARE_TOKEN_SPLIT, _BARE_YES_WORDS
    from shared.orchestration.spoken_numbers import is_number_word

    if hello_only(text) or brain._identifier_capture is not None or any(c.isdigit() for c in text):
        return text
    clauses = [clause.strip() for clause in _CLAUSES.split(text) if clause.strip()]
    hellos = [clause for clause in clauses if hello_only(clause)]
    rest = [clause for clause in clauses if not hello_only(clause)]
    words = [word for clause in rest for word in _BARE_TOKEN_SPLIT.split(clause.lower()) if word]
    if not hellos or len(words) != 1 or "?" in "".join(rest):
        return text
    word = words[0]
    letters = sum(1 for char in word if unicodedata.category(char).startswith("L"))
    if (letters > (_SLIVER_LETTERS_LATIN if word.isascii() else _SLIVER_LETTERS)
            or word in _BARE_YES_WORDS or word in _BARE_NO_WORDS or is_number_word(word)):
        return text
    kept = " ".join(hellos)
    brain._recorder.add_event("hello_stray_word_dropped", text=text[:120], kept=kept[:120])
    return kept


def listening_line(brain) -> str:
    """"Hello, yes, I am listening." in the call's language and the voice's gender."""
    language = brain._conversation_language
    return adapt_authored_speaker_grammar(
        canned("hello_listening", language), active_voice_identity(brain._config.tts, language),
    )


def warm(brain) -> None:
    """Have the acknowledgement rendered in the bot's voice before it is needed."""
    filler = brain._latency_filler
    prepare = getattr(filler, "prepare_contact_ack", None)
    if prepare is None:
        return
    try:
        prepare(engine=brain._latency_cue_engine(), language=brain._conversation_language,
                text=listening_line(brain))
    except Exception:  # noqa: BLE001 - decoration must never break a call
        logger.debug("hello acknowledgement could not be prepared", exc_info=True)


async def acknowledge_waiting(brain) -> bool:
    """The caller said hello again while the reply is still being prepared."""
    text = " ".join(brain._pending_segments).strip()
    filler = brain._latency_filler
    play = getattr(filler, "play_contact_ack", None)
    now = time.monotonic()
    state = vars(brain)
    if (
        play is None or brain._closing or not hello_only(text)
        or brain._turn_reply_queued or brain._reply_audio_started or brain._bot_speaking
        or brain._identifier_capture is not None
        or state.get("_hello_ack_turn") == brain._turn_counter
        or now - state.get("_hello_ack_at", -ACK_MIN_GAP_S) < ACK_MIN_GAP_S
    ):
        return False
    line = listening_line(brain)
    if not line:
        return False
    state["_hello_ack_turn"] = brain._turn_counter
    try:
        played = await play(
            turn_id=brain._latency_filler_turn_id, gender=brain._active_identity().gender,
            language=brain._conversation_language, engine=brain._latency_cue_engine(), text=line,
        )
    except Exception:  # noqa: BLE001 - decoration must never break a turn
        logger.debug("hello acknowledgement could not be played", exc_info=True)
        played = False
    brain._recorder.add_event(
        "hello_while_waiting", acknowledged=bool(played), text=text[:80],
        **({"line": line} if played else {"reason": "clip_not_ready"}),
    )
    if not played:
        return False
    state["_hello_ack_at"] = now
    brain._early_ack_spoken_turn = brain._turn_counter
    # The hello has its answer: it is not kept as the start of the next turn.
    brain._pending_segments.clear()
    brain._last_buffered_final = None
    brain._pending_level_samples.clear()
    brain._pending_turn_audio.clear()
    brain._pending_language = None
    return True


async def answer_pickup(brain, text: str, audio_started_at: float | None) -> None:
    """A pure hello at pickup: the opening goes on, is said again once when
    it was cut before it was heard, or its question is asked again."""
    # The brain module's own clock and record type: this is the brain's turn,
    # moved here whole.
    from voice_runtime import brain as runtime

    time, TurnRecord, turn_time_iso = runtime.time, runtime.TurnRecord, runtime.turn_time_iso

    opening = brain._opening_greeting
    brain._open_turn.semantic_snapshot = {"text": text, "opening_greeting": dict(opening)}
    brain._turn_counter += 1
    brain._latency.turn_id = brain._turn_counter
    brain._turn_reply_queued = False
    brain._turn_speech_plan = None
    brain._naturalness.set_turn_criticality(True, "pickup_greeting")
    brain._discard_decision_prefetch("pickup_greeting")
    brain._discard_extraction_ahead()
    record = TurnRecord(role="user", text=text, audio_started_at=audio_started_at,
                        route="pickup_greeting")
    brain._recorder.add_turn(record)
    brain._open_turn.record = record
    brain._history.append({"role": "user", "content": text})
    del brain._history[:-runtime._HISTORY_MAX_TURNS]
    await brain._notify_client({"type": "transcript", "text": text,
                                "at": turn_time_iso(time.time())})
    if not opening["interrupted"] and not opening["failed"] and not opening["heard"]:
        # A soft hello may miss the turn controller's interruption gate.
        # The existing opening is still queued/playing: let it finish,
        # rather than queueing a second identity question behind it.
        brain._recorder.add_event("pickup_hello_answered", opening_continues=True)
        brain._open_turn.text = brain._open_turn.record = None
        return
    brain._begin_reply_tracking()
    reply = ""
    # A cut can discard the final playback fence after the question has played.
    question_heard = opening["interrupted"] and opening["played"] >= brain._greeting_question_heard_after(
        opening["text"], opening.get("audio_s")
    )
    recover = bool((opening["interrupted"] or opening["failed"])
                   and not opening["heard"] and not opening["recovered"] and not question_heard)
    if recover:
        reply = opening["text"]
        # Router sentence byte shares may describe only a synthesized
        # fragment, not completed sentence playback. Only the ordered
        # opening fence proves delivery; recover the full rendered
        # introduction once rather than infer an unheard sentence tail.
        brain._recorder.add_event("opening_greeting_recovered", marker=opening["marker"],
                                  played_s=round(opening["played"], 2))
    else:
        reply = entry_question(opening["text"]) or canned("ack", brain._conversation_language)
        brain._recorder.add_event("pickup_hello_answered", opening_heard=opening["heard"],
                                  recovery_used=opening["recovered"])
    # Pure hello never reaches the identity rule, workflow capture, or
    # decision model. One introduction recovery prevents a hello loop.
    if recover and reply:
        await brain._say_opening_greeting(reply, authored=opening["authored"], recovered=True)
    else:
        brain._opening_greeting = None
        await brain._ensure_session_setup()
        await brain._say(reply)
    if brain._turn_reply_queued and not brain._reply_audio_started:
        brain._open_turn.completed_at = time.monotonic()
