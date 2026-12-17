"""Which language the call continues in.

The call keeps the language the caller is using. It moves to another language
the bot speaks in three cases only:

- the caller has not settled a language yet (the greeting language was a
  guess, or the caller has used the current language for one real turn only)
  and says a turn of real content in another one;
- the caller keeps using another language: ``SUSTAINED_TURNS`` turns of real
  content in it, with no turn of real content in the current language and at
  most ``NOMINEE_MAX_GAP`` other turns between them;
- the caller asks for it (the turn decision's ``language_request``).

One turn alone never moves a settled call. The speech-to-text label of a
single utterance is wrong too often for that, whatever its length: measured
on 2026-12-17 on 177 caller segments of one bot configured for seven
languages, the label of a segment of one to three words agreed with the
language the caller was speaking in 4 of 16 cases, and of a longer one in 9
of 11; and the text comes back in the script of the label, so the script
cannot contradict it.

What a turn says about language is read per label: the segments of one turn
can carry different labels, and each label is judged on its own words. A
short segment that was read again in the current language still counts with
the words and the label it was first heard with, once the current language is
settled.

A question the bot asks again is asked in the language of the call
(:func:`in_call_language`): the authored text of a workflow step exists in
one language only.

The rules that decide whether an utterance carries enough of a language
(word counts, script against label, borrowed words, dictated identifiers)
are the ones the conversation engine had before this module existed; they
are kept as they were.
"""

from __future__ import annotations

import asyncio
from dataclasses import dataclass, field

from shared.orchestration.response_modes import language_code
from shared.orchestration.spoken_numbers import meaningful_language_words
from shared.orchestration.voice_identity import active_voice_identity, voice_context_values
from shared.providers.languages import to_platform_language
from voice_runtime.frames import SwitchVoiceLanguageFrame
from voice_runtime.language_evidence import content_words
from voice_runtime.transcript_gate import romanized_language_leaning, script_supports_language

# An utterance must carry this many words of language to say anything about
# the language of the call; inside a workflow an utterance of exactly this
# many is an answer to the pending question.
MIN_SWITCH_WORDS = 2
# Fillers and bare acknowledgements carry no language of their own; real
# content is this many other words.
MIN_SWITCH_CONTENT_WORDS = 3
# Caller turns of real content in the current language after which the call's
# language is settled.
SETTLED_TURNS = 2
# Turns of real content in another language that move a settled call there.
SUSTAINED_TURNS = 2
# Caller turns that say nothing about language (a one-word answer, a number)
# allowed between those turns.
NOMINEE_MAX_GAP = 1
# The turn decision's language request is followed at this confidence.
REQUEST_MIN_CONFIDENCE = 0.6


class HeardLanguage(str):
    """The speech-to-text label of the newest segment of the turn being
    collected, with every segment of that turn: ``(label, text, first_text)``.

    ``first_text`` is what the segment said before it was read again in the
    current language, or None when it was not. The value is a plain label to
    everything else, and is dropped with it when the turn is.
    """

    segments: tuple[tuple[str, str, str | None], ...] = ()


def heard(pending, label: str, text: str, first_text: str | None = None) -> HeardLanguage:
    """``pending`` (the label so far, or None) extended by one segment."""
    value = HeardLanguage(label)
    value.segments = (*getattr(pending, "segments", ()), (label, text, first_text))
    return value


@dataclass
class FollowState:
    """What the caller's turns have said about language so far."""

    settled_turns: int = 0
    nominee: str | None = None
    nominee_turns: int = 0
    nominee_gap: int = 0
    # The pending workflow question must be spoken exactly as authored.
    verbatim: bool = False
    # Authored questions put into the language of the call: (language, text)
    # → the task that rewrites it. Kept for the call.
    rewrites: dict = field(default_factory=dict)

    @property
    def settled(self) -> bool:
        return self.settled_turns >= SETTLED_TURNS

    def nominate(self, target: str) -> int:
        """One more turn of real content in ``target``; how many so far."""
        if self.nominee == target:
            self.nominee_turns += 1
        else:
            self.nominee, self.nominee_turns = target, 1
        self.nominee_gap = 0
        return self.nominee_turns

    def drop_nominee(self) -> None:
        self.nominee, self.nominee_turns, self.nominee_gap = None, 0, 0

    def pass_turn(self) -> None:
        """A caller turn that said nothing about language."""
        if self.nominee is None:
            return
        self.nominee_gap += 1
        if self.nominee_gap > NOMINEE_MAX_GAP:
            self.drop_nominee()

    def moved(self, turns: int) -> None:
        self.settled_turns = turns
        self.drop_nominee()


def _base(locale: str | None) -> str:
    return (locale or "").split("-")[0].lower()


def _real_content(brain, text: str, detected: str) -> str | None:
    """The language of the bot that ``text`` carries real content in, when its
    label says so and nothing contradicts the label; else None.

    No side effects: the same checks :func:`_follow_one` applies, without the
    events and without the candidate counter.
    """
    meaningful = meaningful_language_words(text)
    if len(meaningful) <= MIN_SWITCH_WORDS:
        return None
    residual = " ".join(meaningful)
    if not script_supports_language(residual, detected):
        return None
    leaning = romanized_language_leaning(residual)
    if leaning is not None and _base(detected) in ("hi", "en") and leaning != _base(detected):
        return None
    target = brain._match_supported(detected)
    if target is None:
        return None
    if target != brain._conversation_language and (
        len(content_words(meaningful)) < MIN_SWITCH_CONTENT_WORDS
    ):
        return None
    return target


def _spoken(brain, provider: str, raw, text: str) -> list[tuple[str, str]]:
    """``(language, words)`` for each label of the turn, in the order heard.

    Segments that share a label are one utterance. Without segments (the
    label came without them) the turn text stands under its label.
    """
    settled = brain._language_follow.settled
    spoken: dict[str, list[str]] = {}
    for label, said, first in getattr(raw, "segments", ()):
        language = to_platform_language(provider, label)
        if language:
            spoken.setdefault(language, []).append(first if first and settled else said)
    if not spoken:
        return [(to_platform_language(provider, raw), text)]
    return [(language, " ".join(part for part in parts if part)) for language, parts in spoken.items()]


def keeps_heard(brain, detected: str, text: str) -> bool:
    """Whether a short segment labelled as another language of the bot must
    stay as heard: it is the turn that moves a settled call to that language,
    and reading it again in the current language would only translate it."""
    state = brain._language_follow
    if not state.settled or state.nominee is None:
        return False
    target = _real_content(brain, text, detected)
    return target is not None and target == state.nominee and target != brain._conversation_language


async def follow(brain, text: str, raw) -> None:
    """Read one caller turn for language; move the call when it must."""
    state = brain._language_follow
    brain._last_turn_detected_language = None
    if brain._identifier_payload(text):
        brain._reset_language_candidate()
        brain._recorder.add_event(
            "language_switch_blocked", reason="identifier_dictation",
            current=brain._conversation_language,
        )
        return state.pass_turn()
    if brain._identifier_attempt(text):
        # A dictation the recognizer garbled is still a dictation.
        brain._reset_language_candidate()
        brain._recorder.add_event(
            "language_switch_blocked", reason="identifier_attempt",
            current=brain._conversation_language,
        )
        return state.pass_turn()
    if not raw:
        brain._reset_language_candidate()
        return state.pass_turn()
    provider = brain._config.stt.get("provider", "")
    detected = to_platform_language(provider, raw)
    if not detected:
        brain._reset_language_candidate()
        return state.pass_turn()
    brain._last_turn_detected_language = detected
    spoken = _spoken(brain, provider, raw, (text or "").strip())
    decisive = spoken[-1]
    if len(spoken) > 1:
        carried = {language: _real_content(brain, said, language) for language, said in spoken}
        targets = {target for target in carried.values() if target}
        if len(targets) > 1:
            # Real content under two labels in one turn: the caller mixed
            # languages, or one label is wrong. Neither moves the call.
            brain._reset_language_candidate()
            brain._recorder.add_event(
                "language_switch_blocked", detected=detected, reason="mixed_turn",
                languages=sorted(targets), current=brain._conversation_language,
            )
            return state.pass_turn()
        # The label that carries real content decides; without one, the newest.
        decisive = next((pair for pair in spoken if carried[pair[0]]), decisive)
    if not await _follow_one(brain, state, decisive[1], decisive[0]):
        state.pass_turn()


async def _follow_one(brain, state: FollowState, text: str, detected: str) -> bool:
    """One utterance under one label. True when it said something about the
    language of the call (the current one confirmed, another one nominated
    or the call moved)."""
    current = brain._conversation_language
    differs = _base(detected) != _base(current)
    # Number-language and conversation-language are separate concepts: a
    # caller reading out a UTR/OTP/amount in English digit words, or naming
    # code-switched business terms, has NOT switched languages. Only the
    # residual meaningful words may vote.
    meaningful = meaningful_language_words(text)
    if len(meaningful) < MIN_SWITCH_WORDS:
        if differs:
            # A one-word answer is simply too short to vote; only when digit
            # words / business terms were stripped is it a numeric payload.
            brain._recorder.add_event(
                "language_switch_blocked", detected=detected,
                reason=(
                    "numeric_or_technical_payload"
                    if len(text.split()) > len(meaningful) else "too_few_words"
                ),
                words=len(meaningful), current=current,
            )
        brain._reset_language_candidate()
        return False
    if brain._active_workflow is not None and len(meaningful) <= MIN_SWITCH_WORDS:
        # Inside a flow a one/two-word utterance is an ANSWER to the pending
        # question — a name, a yes/no, a place — not a change of language.
        if differs:
            brain._recorder.add_event(
                "language_switch_blocked", detected=detected,
                reason="short_answer_in_workflow", current=current,
            )
        brain._reset_language_candidate()
        return False
    residual = " ".join(meaningful)
    if not script_supports_language(residual, detected):
        brain._reset_language_candidate()
        return False
    # Romanized text carries no script evidence, so the label needs the
    # lexicon on its side: a leaning that contradicts it blocks the switch
    # (one borrowed word must never oscillate the language).
    leaning = romanized_language_leaning(residual)
    if leaning is not None and _base(detected) in ("hi", "en") and leaning != _base(detected):
        brain._recorder.add_event(
            "language_switch_blocked", detected=detected, leaning=leaning, current=current,
        )
        brain._reset_language_candidate()
        return False
    if (
        _base(detected) == "en" and _base(current) != "en"
        and len(meaningful) <= MIN_SWITCH_WORDS
        and brain._unrecognized_latin_fragment(text)
    ):
        # A short Indic answer written as an English look-alike: two Latin
        # tokens that read as no known reply never flip an Indic call.
        brain._recorder.add_event(
            "language_switch_blocked", detected=detected,
            reason="short_unrecognized_english", current=current,
        )
        brain._reset_language_candidate()
        return False

    target = brain._match_supported(detected)
    if target == current:
        brain._reset_language_candidate()
        if len(meaningful) <= MIN_SWITCH_WORDS:
            return False
        # A multi-word turn in the current language: the CALLER is using it
        # (the greeting default was only a guess).
        brain._caller_language_confirmed = True
        state.settled_turns += 1
        state.drop_nominee()
        return True

    if target is None:
        await _unsupported(brain, detected)
        return False

    content = content_words(meaningful)
    if len(content) < MIN_SWITCH_CONTENT_WORDS:
        # Low-content evidence ("Hmm hmm try ya", "ok ok sir"): such a turn
        # only NOMINATES the language. A turn with one content word or none
        # never switches by itself; a two-content-word turn switches only
        # when it reads as a known reply ("yes speaking") or the previous
        # final already nominated the same language.
        confirmed = brain._observe_language_candidate(target)
        recognizable = (
            len(content) >= MIN_SWITCH_CONTENT_WORDS - 1 and brain._recognizable_reply(text)
        )
        if len(content) < MIN_SWITCH_CONTENT_WORDS - 1 or not (confirmed or recognizable):
            brain._recorder.add_event(
                "language_switch_blocked", detected=detected, reason="low_content",
                words=len(meaningful), content_words=len(content),
                confirmations=brain._language_candidate_count, current=current,
            )
            return False
    brain._reset_language_candidate()
    if not state.settled:
        # Nothing settled yet: the reply to THIS utterance is already in the
        # caller's language.
        await _move(brain, target, by="use", turns=1)
        return True
    turns = state.nominate(target)
    if turns < SUSTAINED_TURNS:
        brain._recorder.add_event(
            "language_switch_blocked", detected=detected, reason="awaiting_sustained_use",
            turns=turns, current=current,
        )
        return True
    await _move(brain, target, by="sustained_use", turns=turns)
    return True


async def _unsupported(brain, detected: str) -> None:
    """A language the bot does not speak: only a repeated, script-consistent
    one deserves a warning, once per call."""
    if not brain._observe_language_candidate(detected):
        brain._recorder.add_event(
            "language_candidate", language=detected,
            current=brain._conversation_language,
            confirmations=brain._language_candidate_count,
        )
        return
    brain._reset_language_candidate()
    await _notify_unsupported(brain, detected)


async def _notify_unsupported(brain, language: str) -> None:
    if language in brain._notified_unsupported_languages:
        return
    brain._notified_unsupported_languages.add(language)
    brain._recorder.add_event(
        "language_unsupported", language=language, current=brain._conversation_language,
    )
    await brain._notify_client({
        "type": "event", "name": "language_unsupported", "language": language,
    })
    await brain._speak_unsupported_language_notice(language)


async def _move(brain, target: str, *, by: str, turns: int) -> None:
    """Continue the call in ``target``. History, intent state and the session
    are untouched; the reply to this turn is generated and spoken in it."""
    reason = {} if by == "use" else {"by": by}
    brain._recorder.add_event(
        "language_detected", language=target, previous=brain._conversation_language, **reason,
    )
    brain._conversation_language = target
    brain._caller_language_confirmed = True
    brain._language_follow.moved(turns)
    brain._voice_context = voice_context_values(active_voice_identity(brain._config.tts, target))
    if brain._policy is not None:
        # Domain-policy canned phrases and spoken-number verbalization must
        # follow the caller too, not the greeting language.
        brain._policy.language = target
    # Session-state mirror: exports/summaries report the call's language.
    brain._recorder.language = target
    await brain.push_frame(SwitchVoiceLanguageFrame(language=target))
    await brain._notify_client({"type": "language", "language": target})


async def follow_request(brain, decision) -> bool:
    """The caller asked to continue in a language (the turn decision read the
    request): do so now when the bot speaks it. True when the call moved."""
    requested = (getattr(decision, "language_request", "") or "").strip()
    if not requested or decision.confidence < REQUEST_MIN_CONFIDENCE:
        return False
    code = language_code(requested)
    target = brain._match_supported(code) if code else None
    if target == brain._conversation_language:
        return False
    if target is None:
        # Asked for by name: said at once, without waiting for the label of
        # a second utterance, which languages the call can continue in.
        brain._recorder.add_event("language_request_unavailable", language=requested)
        await _notify_unsupported(brain, code or requested.lower())
        return False
    brain._reset_language_candidate()
    await _move(brain, target, by="request", turns=SETTLED_TURNS)
    # A reply written with the decision was written for the language the
    # call has just left: this turn's reply is generated in the new one.
    decision.response_text = ""
    return True


def _rewrite_key(brain, question: str) -> tuple[str, str] | None:
    """The key of an authored question that is not in the language of the
    call and may be rewritten; None when it is spoken as written."""
    language = brain._conversation_language
    if not question or not language or brain._language_follow.verbatim:
        return None
    if "{{wording:" in question.replace(" ", ""):
        return None
    # The rule a workflow step is first spoken by: in the bot's own language
    # the authored text is the text, whatever it is written in.
    if language == brain._config.language and not brain._conversation_uses_other_indic_script():
        return None
    return None if script_supports_language(question, language) else (language, question)


def prepare_call_language(brain, question: str) -> None:
    """Start putting an authored question into the language of the call, so
    that it is ready by the time the question is asked again."""
    key = _rewrite_key(brain, question)
    rewrites = brain._language_follow.rewrites
    if key is not None and key not in rewrites:
        rewrites[key] = brain.create_task(brain._adapt_scripted_ask(question))


async def in_call_language(brain, question: str) -> str:
    """An authored question in the language of the call.

    Spoken as written when it already is in that language, when it must be
    spoken exactly as authored, or when the constrained rewrite fails (a
    question in another language still keeps the call answerable). A rewrite
    is made once per call and language.
    """
    key = _rewrite_key(brain, question)
    if key is None:
        return question
    prepare_call_language(brain, question)
    rewrites = brain._language_follow.rewrites
    try:
        rewritten = await asyncio.shield(rewrites[key])
    except asyncio.CancelledError:
        if asyncio.current_task().cancelling():
            raise                    # this reply was cancelled; the rewrite goes on
        rewritten = None             # the rewrite itself was (the call is ending)
    except Exception:  # noqa: BLE001 — the authored question stands
        rewritten = None
    if not rewritten:
        rewrites.pop(key, None)
        return question
    brain._recorder.add_event(
        "pending_question_language_adapted", language=key[0],
    )
    return rewritten
