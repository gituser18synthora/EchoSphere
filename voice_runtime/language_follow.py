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

A turn is counted once: one that is dispatched and taken back counts with
the words that replace it, a label counts only with words that are in the
turn, and hesitation sounds settle nothing. A move made for a reply the
caller never heard (not started, or cut at its start) is taken back with the
turn: the whole utterance is read from where the call was. The language the
voice speaks in is state: it is not dropped with speech an interruption
clears.

A turn of several labels is read with care: a name, a number or an answer
under one label and a sentence under another look alike. In such a turn only
the label the turn ends in can earn a vote, on words that stand on their own
(a part that stands alone and ends the turn is the turn, whatever name came
before it); everything else in it can only withhold a vote. Words that say
nothing after it (a number, a bare yes) stop the vote too, unless that
language was already nominated by a turn before.

A label speaks for its own words, and the turn as a whole can still say no.
A label moves the call, or nominates its language, only if its words carry
real content and the turn read as a whole, in the order it was said, does
not contradict it: a name in another language at the end of a question is
not that language. A turn that ends in the language of the call is not a
turn in another language, whatever came before (a name, a clause); where a
turn ends is read from its last words that say something, not from a number,
a hesitation or a bare yes at its end. Words
under no label count with a label only when every label of the turn is in
its place. The language the call is in is confirmed by its own words, or by
a labelled part of a turn that reads in it as a whole, and never by a turn
that reads as another language.

A question the bot asks again is asked in the language of the call
(:func:`in_call_language`): as its workflow step authored it for that
language when it did, else in a constrained rewrite. A step that must be
spoken exactly as authored is never rewritten.

The rules that decide whether an utterance carries enough of a language
(word counts, script against label, borrowed words, dictated identifiers)
are the ones the conversation engine had before this module existed; they
are kept as they were.
"""

from __future__ import annotations

import asyncio
import unicodedata
from dataclasses import dataclass, field

from shared.orchestration.deterministic_answers import acknowledgement_only
from shared.orchestration.lang.scripts import (
    CLAUSE_BREAKS, LANGUAGE_ANSWER_NO, LANGUAGE_NEGATION_REACH, LANGUAGE_NEGATION_TAGS,
    LANGUAGE_NEGATIONS_BEFORE_EXTRA, LANGUAGE_REQUEST_ASKS, LANGUAGE_REQUEST_COMPANIONS, WORD_BREAKS,
)
from shared.orchestration.phrases import canned, entry_question
from shared.orchestration.placeholders import resolve_placeholders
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
    everything else, and is dropped with it when the turn is: what a turn
    that was taken back said travels here too, with the words put back.
    """

    segments: tuple[tuple[str, str, str | None], ...] = ()
    # The text of a turn taken back whose request settled the language of
    # the utterance it is part of.
    requested: str = ""


def heard(pending, label: str, text: str, first_text: str | None = None) -> HeardLanguage:
    """``pending`` (the label so far, or None) extended by one segment."""
    value = HeardLanguage(label)
    value.segments = (*getattr(pending, "segments", ()), (label, text, first_text))
    value.requested = getattr(pending, "requested", "")
    return value


class PendingQuestion(str):
    """The question a workflow step is waiting on, with what the step says
    about it: whether it must be spoken exactly as authored, and its forms
    as authored per language: ``short`` (asked again) and ``text`` (asked
    in full), each with ``""`` for a language the step has nothing for. The
    value is a plain question to everything else, and what belongs to the
    step is restored with it when a turn is taken back."""

    sensitive: bool = False
    exact: bool = False
    short: dict = {}
    text: dict = {}


def asked(question: str, *, exact: bool = False, prompts: object = None, hub=None) -> PendingQuestion:
    """``question`` as the workflow gave it, with its step's own rules."""
    pending = PendingQuestion(question or "")
    pending.sensitive = bool(hub)
    pending.exact = bool(exact)
    for form in ("short", "text"):
        given = prompts.get(form) if isinstance(prompts, dict) else None
        setattr(pending, form, {
            str(language): text for language, text in (given if isinstance(given, dict) else {}).items()
            if isinstance(text, str) and text
        })
    return pending


@dataclass
class FollowState:
    """What the caller's turns have said about language so far."""

    settled_turns: int = 0
    nominee: str | None = None
    nominee_turns: int = 0
    nominee_gap: int = 0
    # What moved the call in the turn being handled ("" when nothing did),
    # and whether that turn asked for a language and answered nothing.
    moved_in_turn: str = ""
    request_alone: bool = False
    # The last turn read: (text, segments, what was counted before it).
    judged: tuple | None = None
    # Authored questions put into the language of the call: (language, text)
    # → the task that rewrites it. Kept for the call; ``closed`` once it ends.
    rewrites: dict = field(default_factory=dict)
    # The rewrite prepared for the question of the turn being answered:
    # (its key, the turn).
    prepared: tuple | None = None
    closed: bool = False

    def counters(self) -> tuple:
        return self.settled_turns, self.nominee, self.nominee_turns, self.nominee_gap

    def restore(self, counters: tuple) -> None:
        self.settled_turns, self.nominee, self.nominee_turns, self.nominee_gap = counters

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
    if _contradicts(" ".join(meaningful), detected):
        return None
    if len(content_words(meaningful)) < MIN_SWITCH_CONTENT_WORDS:
        return None
    return brain._match_supported(detected)


def _contradicts(residual: str, detected: str) -> bool:
    """Whether words that carry language cannot be read under the label
    ``detected``: they are written in another script, or in Latin letters
    and lean the other way."""
    if not script_supports_language(residual, detected):
        return True
    leaning = romanized_language_leaning(residual)
    return leaning is not None and _base(detected) in ("hi", "en") and leaning != _base(detected)


def _edge(word: str, *, end: bool) -> str:
    """``word`` without the marks before it (after it, for ``end``)."""
    while word and unicodedata.category(word[-1 if end else 0]).startswith("P"):
        word = word[:-1] if end else word[1:]
    return word


def _stands(words: list[str], start: int, run: list[str]) -> bool:
    """Whether ``run`` is the words of the turn from ``start``, as they
    stand. Only at the two edges of the turn the marks do not count: what
    is left of a turn a recording notice was cut out of has lost them
    there, and nowhere else."""
    part = words[start:start + len(run)]
    if part == run:
        return True
    part, run = list(part), list(run)
    if start == 0:
        part[0], run[0] = _edge(part[0], end=False), _edge(run[0], end=False)
    if start + len(run) == len(words):
        part[-1], run[-1] = _edge(part[-1], end=True), _edge(run[-1], end=True)
    return part == run


def _placed(words: list[str], segments: tuple) -> list[tuple[int, int]]:
    """Which segments stand in ``words`` and where each starts, in the order
    heard: whole words as they stand in the turn ("plant" is not "planter"),
    each word once."""
    end, found = len(words), []
    for index in range(len(segments) - 1, -1, -1):
        run = segments[index][1].split()
        at = next((
            start for start in range(end - len(run), -1, -1) if _stands(words, start, run)
        ), -1) if run else -1
        if at >= 0:
            end = at
            found.append((index, at))
    return found[::-1]


def _as_stood(text: str, segments: tuple) -> tuple:
    """``segments`` with the words of each as they stand in the turn
    ``text``: a turn that is taken back and continued keeps the place its
    segments had in it, also when its edge is not the edge any more."""
    words, stood = (text or "").split(), list(segments)
    for index, at in _placed(words, segments):
        label, said, first = segments[index]
        stood[index] = (label, " ".join(words[at:at + len(said.split())]), first)
    return tuple(stood)


def replaced(pending, text: str):
    """A longer reading of the same speech replaced what was collected:
    what the shorter readings were labelled goes with them, and only the
    label the longer one came with (if any) is left."""
    segments = tuple(
        segment for segment in getattr(pending, "segments", ())[-1:] if segment[1] == text
    )
    requested = getattr(pending, "requested", "")
    if not segments and not requested:
        return None
    value = HeardLanguage(segments[-1][0] if segments else "")
    value.segments, value.requested = segments, requested
    return value


def _spoken(brain, provider: str, raw, text: str, segments: tuple) -> tuple[list, str, bool, list]:
    """The turn in the order it was said, as ``(language, words)`` parts
    ("" for words that stand under no label); the language of the newest
    label ("" when the turn has none); whether every label of the turn is
    in its place; and, for each part, the finals it is made of (finals
    under one label, one after the other, are one part).

    A segment counts only with words that are in the turn, each word once
    and in the order heard: a final that was dropped, or held and
    discarded, left its label behind but none of its words, and such a
    label says nothing about the words of another segment. Words stand
    under no label when their final came without one, when they were put
    back from a turn taken back, or when a recording notice was cut out of
    their segment.
    Without segments the turn text stands under its label.
    """
    if not segments:
        language = to_platform_language(provider, raw) if raw else ""
        return ([(language, text)] if language else []), language or "", True, [[text]] if language else []
    settled = brain._language_follow.settled
    words = text.split()
    placed = _placed(words, segments)
    parts, ends, upto, newest = [], [], 0, ""
    for index, at in placed:
        label, said, first = segments[index]
        language = to_platform_language(provider, label) or ""
        if at > upto:
            parts.append(("", " ".join(words[upto:at])))
            ends.append([parts[-1][1]])
        said, upto = first if first and settled and language else said, at + len(said.split())
        finals = [said]
        if parts and parts[-1][0] == language:
            finals = ends.pop() + finals
            said = f"{parts.pop()[1]} {said}"     # finals under one label, one after the other
        parts.append((language, said))
        ends.append(finals)
        newest = language or newest
    if upto < len(words):
        parts.append(("", " ".join(words[upto:])))
        ends.append([parts[-1][1]])
    return parts, newest, len(placed) == len(segments), ends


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
    segments = tuple(getattr(raw, "segments", ()))
    requested = getattr(raw, "requested", "")
    before = (
        state.counters(), brain._language_candidate, brain._language_candidate_count,
        brain._caller_language_confirmed, brain._conversation_language,
    )
    state.moved_in_turn, state.request_alone = "", False
    if requested and f"{text or ''} ".startswith(f"{requested} "):
        # The same utterance, continued: its request still stands.
        brain._last_turn_detected_language = None
        state.moved_in_turn = "request"
    else:
        await _follow(brain, state, text, raw, segments)
    if not state.closed:
        state.judged = (text, _as_stood(text, segments), before)


async def rewound(brain, text: str, *, heard: bool) -> None:
    """The turn ``text`` was dispatched and is taken back, to run again with
    the words that followed it: what it said about language is counted once,
    with the turn that replaces it.

    A call the turn moved by use goes back to where it was when the caller
    never heard a reply to the turn (``heard`` is False): the first words of
    an utterance do not decide for all of it. When a reply was heard the
    call stays where the caller was answered, and only the turn's own count
    is given back. A turn whose request settled the call has settled the
    language of the utterance it is part of. What is given back travels with
    the words put back (the label of the turn being collected), and is
    dropped with them."""
    state = brain._language_follow
    judged, state.judged = state.judged, None
    if judged is None or judged[0] != text:
        return
    pending = brain._pending_language
    back = HeardLanguage(pending or "")
    back.segments = tuple(getattr(pending, "segments", ()))
    if state.moved_in_turn == "request":
        back.requested = text
    else:
        if state.moved_in_turn and heard:
            state.settled_turns = max(0, state.settled_turns - 1)
        else:
            counters, candidate, count, confirmed, language = judged[2]
            state.restore(counters)
            brain._language_candidate, brain._language_candidate_count = candidate, count
            brain._caller_language_confirmed = confirmed
            if language != brain._conversation_language:
                brain._recorder.add_event(
                    "language_move_taken_back", language=language,
                    previous=brain._conversation_language,
                )
                await _speak_in(brain, language)
        back.segments = (*judged[1], *back.segments)
    brain._pending_language = back


async def _follow(brain, state: FollowState, text: str, raw, segments: tuple) -> None:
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
    provider = brain._config.stt.get("provider", "")
    parts, detected, complete, ends = _spoken(brain, provider, raw, (text or "").strip(), segments)
    spoken: dict[str, str] = {}
    for language, said in parts:
        if language:
            spoken[language] = f"{spoken[language]} {said}" if language in spoken else said
    if not spoken:
        # No label, or none whose words are in this turn.
        brain._reset_language_candidate()
        return state.pass_turn()
    brain._last_turn_detected_language = detected
    if len(parts) == 1:
        # One label, and the turn is its words.
        if not await _follow_one(brain, state, parts[0][1], detected):
            state.pass_turn()
        return
    carried = {language: _real_content(brain, said, language) for language, said in spoken.items()}
    targets = {target for target in carried.values() if target}
    whole = " ".join(said for _, said in parts)
    residual = " ".join(meaningful_language_words(whole))

    def reads(language: str) -> bool:
        """Whether the turn as a whole can be read under the label."""
        return not (residual and _contradicts(residual, language))

    def lexical(words: str) -> list[str]:
        """The words with letters in them (a number has none)."""
        return [
            word for word in content_words(meaningful_language_words(words))
            if any(mark.isalpha() for mark in word)
        ]

    def telling(words: str) -> list[str]:
        """The words a language can be told from: not a number (also one
        joined to a word), a hesitation or a bare yes or no, in any script."""
        if acknowledgement_only(words):
            return []
        return [word for word in lexical(words) if not any(mark.isdigit() for mark in word)]

    def says(words: str) -> bool:
        return bool(telling(words))

    def misread(words: str, language: str) -> bool:
        return _contradicts(" ".join(meaningful_language_words(words)), language)

    def ends_in(language: str) -> bool:
        """Whether the last words of the turn that say something are under
        the label; words under no label after them, or under a label their
        own script contradicts, must read in it."""
        for (owner, said), finals in zip(reversed(parts), reversed(ends)):
            if not says(said):
                continue
            if owner and not misread(said, owner):
                return owner == language
            # Its last final that says something is its own, one before was
            # not (a number in a final of its own after it changes nothing).
            tip = next((final for final in reversed(finals) if says(final)), "")
            if owner and tip and not misread(tip, owner):
                return owner == language
            if misread(said, language):
                return False
        return False

    def stands(language: str, said: str) -> bool:
        """Whether the words are evidence of the language on their own:
        enough of them say something, and the turn as a whole reads in it."""
        return (
            len(telling(said)) >= MIN_SWITCH_CONTENT_WORDS
            and bool(_real_content(brain, said, language)) and reads(language)
        )

    def unopposed(index: int, language: str) -> bool:
        """Whether nothing after the part speaks against its label: no words
        under a label (words that say nothing may follow a language that is
        already nominated), and words under no label that read in it."""
        tail = parts[index + 1:]
        if any(owner for owner, _ in tail) and _base(state.nominee) != _base(language):
            return False
        return all(
            not lexical(said) or (not owner and not misread(said, language)) for owner, said in tail
        )

    # A turn of several labels of languages the bot speaks: a name, a number
    # or an answer under one label and a sentence under another look alike.
    # Only the label such a turn ends in can earn a vote, on words that
    # stand on their own; everything else in it can only withhold one.
    several = len(spoken) > 1 and all(brain._match_supported(language) for language in spoken)

    async def vote(said: str, language: str) -> bool:
        """A vote for a language other than the one the call is in. A
        language the bot speaks earns none in a turn of several labels
        (also when another label is of a language it does not speak)
        unless the turn ends in it, on words that stand on their own."""
        if len(spoken) > 1 and brain._match_supported(language):
            last = max(index for index, (owner, _) in enumerate(parts) if owner == language)
            failed = (
                "placement" if not complete else "order" if language != detected
                else "opposed" if not unopposed(last, language)
                else "strength" if not (says(parts[last][1]) and stands(language, said)) else ""
            )
            if failed:
                if state.nominee and _base(state.nominee) != _base(language) and stands(language, said):
                    state.drop_nominee()        # words that stand, in a third language
                brain._reset_language_candidate()
                brain._recorder.add_event(
                    "language_switch_blocked", detected=language, reason="not_where_the_turn_ends",
                    failed=failed, current=brain._conversation_language,
                )
                return False
        return await _follow_one(brain, state, said, language)

    if len(spoken) > 1:
        alone = [
            (index, owner, said) for index, (owner, said) in enumerate(parts)
            if owner and stands(owner, said)
        ]
        if len(alone) == 1:
            index, language, said = alone[0]
            # With a label of a language the bot does not speak in the turn,
            # only for a language that is already nominated.
            known = several or (
                brain._match_supported(language) and _base(state.nominee) == _base(language)
            )
            if (
                known and _base(language) != _base(brain._conversation_language)
                and unopposed(index, language)
            ):
                # One part stands on its own and the turn ends with it (a
                # name before it is not a second language): it is the turn.
                brain._last_turn_detected_language = language
                if not await _follow_one(brain, state, said, language):
                    state.pass_turn()
                return

    fits = [language for language in spoken if carried[language] and reads(language)]
    if len(targets) > 1 and (
        brain._conversation_language in targets or len(fits) != 1 or not ends_in(fits[0])
    ):
        # Real content under two labels in one turn: the caller mixed
        # languages, or one label is wrong. Neither moves the call, unless
        # the language of the call is not one of them and the turn as a
        # whole reads only as the one it ends in (the other was a name).
        brain._reset_language_candidate()
        brain._recorder.add_event(
            "language_switch_blocked", detected=detected, reason="mixed_turn",
            languages=sorted(targets), current=brain._conversation_language,
        )
        if brain._conversation_language in targets:
            return state.drop_nominee()     # the caller is still using it
        return state.pass_turn()

    def with_rest(language: str) -> str:
        """The words under the label and, when every label of the turn is in
        its place, the words under none (their final came without one), in
        the order they were said."""
        return " ".join(said for owner, said in parts if owner == language or (complete and not owner))

    async def confirmed(language: str) -> bool:
        """The language the call is in: its own words confirm it, and so
        does a labelled part of a turn that reads in it as a whole. A turn
        that reads as another language confirms nothing."""
        said = spoken[language]
        # Not by words of the whole turn when a part under another label
        # stands on its own: that part is not the call's language.
        rival = any(
            owner and _base(owner) != _base(language) and stands(owner, words)
            for owner, words in parts
        )
        if rival and _base(detected) == _base(language) and reads(language) and ends_in(language):
            # No turn is counted, but the caller ended the turn in it, under
            # its label: a short answer that follows may be read again in it.
            brain._caller_language_confirmed = True
        return reads(language) and (
            await _follow_one(brain, state, said, language)
            or (said != whole and not rival and await _follow_one(brain, state, whole, language))
        )

    current = next((
        language for language in spoken if _base(language) == _base(brain._conversation_language)
    ), None)
    # Whether the caller said something in the language of the call, and
    # whether the turn ends in it.
    here = current is not None and says(spoken[current])
    # The last words that say something are in it; or the last label is its
    # own, on words that say nothing, and the turn as a whole reads in it.
    ends_here = current is not None and (
        ends_in(current) or (here and detected == current and reads(current))
    )
    strong = [
        language for language in spoken if language != current and (
            carried[language] or (complete and _real_content(brain, with_rest(language), language))
        )
    ]
    viable = [language for language in strong if reads(language)]
    if len(viable) == 1 and not ends_here:
        language = viable[0]
        said = spoken[language] if carried[language] else with_rest(language)
        if not await vote(said, language):
            state.pass_turn()
        return
    if strong:
        # Real content under a label, in a turn that ends in the language of
        # the call, or that reads as another language (or as two): it moves
        # nothing and nominates nothing.
        brain._recorder.add_event(
            "language_switch_blocked", detected=(viable or strong)[-1],
            languages=sorted(viable or strong), current=brain._conversation_language,
            reason=(
                "rest_of_turn" if not viable
                else "current_language_in_turn" if len(viable) == 1 else "mixed_turn"
            ),
        )
        if ends_here and _base(state.nominee) not in {_base(language) for language in strong}:
            # Real content under another label, and the turn ends in the
            # language of the call: not a turn in a third language that was
            # nominated before. Any other stopped turn only spends its gap.
            state.drop_nominee()
    if (here or (current is not None and detected == current)) and await confirmed(current):
        return
    if strong or detected == current or not reads(detected):
        # Nothing in this turn was weak evidence of a language either.
        brain._reset_language_candidate()
        return state.pass_turn()
    # No label of a language the bot speaks carries the turn: the newest one
    # is read (weak evidence, or a language the bot does not speak).
    if not await vote(with_rest(detected), detected):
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
        if len(content_words(meaningful)) < MIN_SWITCH_CONTENT_WORDS:
            return False                 # hesitation sounds settle nothing
        # A turn of real content in the current language: the CALLER is
        # using it (the greeting default was only a guess).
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
    brain._caller_language_confirmed = True
    brain._language_follow.moved(turns)
    brain._language_follow.moved_in_turn = by
    await _speak_in(brain, target)


def pending_hub(result) -> bool:
    """Both paused and regular results carry the waiting hub's guard."""
    # Keep the result with the question so a rewind restores its guard
    # without changing the routing ask shape.
    # A missing definition must not interrupt dispatch or invite speech.
    return bool(not result.get("done") and result.get("awaitingKind") == "intent"
                and result.get("hubSensitive") is not False)


async def arm_for_dispatch(brain, text, start, owner, label):
    """Return the claimed fragment once if speech resumed during dispatch."""
    from shared.orchestration.lang import lines

    if owner is None or _base(brain._conversation_language) not in lines.NATIVE_ACKS:
        await brain._arm_latency_filler(text)
        return True

    def resumed():
        return (brain._physical_speech_active
                or owner != (brain._vad_episode, brain._speech_start_serial))

    if not resumed():
        await brain._arm_latency_filler(text)
        if not resumed():
            return True
        await brain._cancel_latency_filler("caller_speech")
    brain._pending_segments.insert(0, text)
    brain._transcript_timing.include(start)
    brain._pending_turn_audio[:0] = brain._open_turn.audio
    brain._pending_level_samples[:0] = brain._open_turn.level_samples
    brain._open_turn.audio = []
    brain._open_turn.level_samples = []
    await rewound(brain, text, heard=False)
    # A plain provider label has no segment history. Preserve the original
    # label when no continuation supplied a newer one.
    if label and not brain._pending_language:
        brain._pending_language = label
    return False


def dispatch_owner(brain):
    if has_filler_pack(brain._config):
        return brain._vad_episode, brain._speech_start_serial
    return None


def native_field_pending(brain) -> bool:
    shape = getattr(brain, "_pending_ask_shape", None) or {}
    return bool(
        getattr(brain, "_identifier_capture", None) is not None
        or getattr(brain, "_pending_exact_ahead", False)
        or getattr(brain, "_pending_identifier_confirmation", False)
        or getattr(getattr(brain, "_pending_workflow_question", None), "sensitive", False)
        or shape.get("confirmationRole") == "identity"
        or shape.get("kind") in ("number", "date", "time", "address", "identifier")
    )


def has_filler_pack(config) -> bool:
    from shared.orchestration.lang import lines

    return any(_base(code) in lines.NATIVE_ACKS for code in (
        getattr(config, "language", ""), *(getattr(config, "languages", None) or ()),
    ))


def filler_route(brain, text):
    return brain._router.decide(
        text, active_workflow=brain._active_workflow,
        allow_affirm_entry=not brain._workflow_ever_routed,
        pending_kind=brain._pending_ask().kind,
    ) if text else None


def shared_filler_route(brain, text):
    """The ladder and acknowledgement see the same routing inputs in one arm."""
    from shared.orchestration.lang import lines

    if not text or _base(brain._conversation_language) not in lines.NATIVE_ACKS:
        return None
    decision = None

    def decide():
        nonlocal decision
        if decision is None:
            decision = filler_route(brain, text)
        return decision

    return decide


def withhold_filler(brain, text, resume):
    from shared.orchestration.naturalness import native_filler_check

    return native_filler_check(
        brain._naturalness, "withhold", brain._conversation_language, text,
        exact_pending=native_field_pending(brain), new_turn=not resume,
    )


def configure_fillers(brain, filler):
    from shared.orchestration.naturalness import SpeechNaturalnessPlanner

    if has_filler_pack(brain._config):
        if filler is not None:
            filler.active_language = lambda: brain._conversation_language
        if isinstance(brain._naturalness, SpeechNaturalnessPlanner):
            brain._naturalness.filler_languages = frozenset(
                _base(code) for code in [brain._config.language, *(brain._config.languages or [])]
            )


def stale_filler_plan(brain, plan) -> bool:
    from shared.orchestration.naturalness import native_filler_check

    return has_filler_pack(brain._config) and native_filler_check(
        brain._naturalness, "stale", brain._conversation_language, plan.telemetry.get("language"),
    )


async def _speak_in(brain, target: str) -> None:
    """The voice, the policy, the session and the client follow the call."""
    if brain._conversation_language != target and has_filler_pack(brain._config):
        await brain._cancel_latency_filler("language_change")
        brain._latency_cue_plan = None
    brain._conversation_language = target
    brain._voice_context = voice_context_values(active_voice_identity(brain._config.tts, target))
    if brain._policy is not None:
        # Domain-policy canned phrases and spoken-number verbalization must
        # follow the caller too, not the greeting language.
        brain._policy.language = target
    # Session-state mirror: exports/summaries report the call's language.
    brain._recorder.language = target
    await brain.push_frame(SwitchVoiceLanguageFrame(language=target))
    await brain._notify_client({"type": "language", "language": target})


# ── a language asked for, or turned down, by name ───────────────────────────
#
# "हेलो, कन्नडा", "Kannada please", "हिंदी नहीं, तमिल में बोलो": the caller
# names the language they want. The turn decision reads such a turn as a
# language request most of the time; when it does not, the name alone was
# answered with a generic "please tell me more", turn after turn (production
# 2026-12-23). The names every language pack lists decide it without a model.
#
# A name is not always a request. "I don't speak Kannada", "Kannada nahi",
# "mujhe Hindi nahi aati" turn the language down. English puts the negation
# in front of the name, the Indian languages after it, so each negation word
# is read in the direction of the language it belongs to, inside its own
# clause.

_REQUEST_MAX_WORDS = 8
_REQUEST_COMPANIONS = LANGUAGE_REQUEST_COMPANIONS
_REQUEST_SPLIT = WORD_BREAKS


@dataclass(frozen=True)
class LanguageMention:
    """What a turn says about languages by name (base codes)."""

    requested: str | None = None
    declined: tuple[str, ...] = ()


def _language_name_codes() -> dict[str, str]:
    from shared.orchestration import lang as _lang

    names: dict[str, str] = {}
    for pack in _lang.packs():
        for name in pack.language_names:
            names.setdefault(unicodedata.normalize("NFC", name).casefold(), pack.code)
    return names


def _negations() -> tuple[frozenset[str], frozenset[str]]:
    """Negation words that stand before the name they refuse (English) and
    after it (every other language of the platform)."""
    from shared.orchestration import lang as _lang

    before = frozenset(_lang.union("negation_words", ["en"])) | LANGUAGE_NEGATIONS_BEFORE_EXTRA
    others = [code for code in _lang.codes() if code != "en"]
    after = frozenset(_lang.union("negation_words", others)) - before - LANGUAGE_NEGATION_TAGS
    return before, after


_LANGUAGE_NAMES: dict[str, str] | None = None
_NEGATIONS: tuple[frozenset[str], frozenset[str]] | None = None


def language_mentions(text: str, *, alone: bool = True) -> LanguageMention | None:
    """The languages ``text`` asks for and turns down by name; None when it
    names none. With ``alone`` (the default) also None when the turn says
    anything besides: only a turn that is about languages is read.

    "Hindi nahi, English mein bolo" asks for English and turns Hindi down;
    "I don't speak Kannada" and "Kannada nahi aati" turn Kannada down and
    ask for nothing."""
    global _LANGUAGE_NAMES, _NEGATIONS
    if _LANGUAGE_NAMES is None:
        _LANGUAGE_NAMES = _language_name_codes()
    if _NEGATIONS is None:
        _NEGATIONS = _negations()
    before_words, after_words = _NEGATIONS
    folded = unicodedata.normalize("NFC", text or "").casefold().replace("’", "'")
    clauses = [[word for word in _REQUEST_SPLIT.split(clause) if word] for clause in CLAUSE_BREAKS.split(folded)]
    words = [word for clause in clauses for word in clause]
    if not any(word in _LANGUAGE_NAMES for word in words):
        return None
    if alone and (
        len(words) > _REQUEST_MAX_WORDS
        or any(
            word not in _LANGUAGE_NAMES and word not in _REQUEST_COMPANIONS
            and word not in before_words and word not in after_words
            for word in words
        )
    ):
        return None
    requested: list[str] = []
    declined: list[str] = []
    for clause in clauses:
        named = [(index, _LANGUAGE_NAMES[word]) for index, word in enumerate(clause) if word in _LANGUAGE_NAMES]
        for place, (index, code) in enumerate(named):
            earlier = named[place - 1][0] if place else -1
            later = named[place + 1][0] if place + 1 < len(named) else len(clause)
            before = clause[max(earlier + 1, index - LANGUAGE_NEGATION_REACH):index]
            after = clause[index + 1:min(later, index + 1 + LANGUAGE_NEGATION_REACH)]
            if any(word in after_words for word in after):
                refused = True                       # "Kannada nahi", "Hindi mein mat bolo"
            elif any(word in before_words for word in before):
                # "No Kannada", "I don't speak Kannada", "not Kannada"; a
                # plain "no" in front of a name that is then asked for is
                # the answer to something else.
                refused = not (
                    all(word in LANGUAGE_ANSWER_NO for word in before if word in before_words)
                    and any(word in LANGUAGE_REQUEST_ASKS for word in after)
                )
            else:
                # "Kannada no": the last name of its clause, refused after it.
                refused = later == len(clause) and any(word in before_words for word in after)
            (declined if refused else requested).append(code)
    asked = requested[-1] if requested else None
    return LanguageMention(
        requested=asked,
        declined=tuple(dict.fromkeys(code for code in declined if code not in requested)),
    )


def named_language_request(text: str) -> str | None:
    """Base code of the language ``text`` asks for by name, when the turn
    says nothing else; None for every other turn, and for a turn that only
    turns a language down."""
    mention = language_mentions(text)
    return mention.requested if mention else None


def step_offers_language_name(brain, text: str) -> bool:
    """Whether the step waiting for an answer lists a language name said in
    ``text`` among its own options ("Which subject?": "Hindi"). There the
    name is the answer, whatever languages the bot speaks."""
    global _LANGUAGE_NAMES
    if _LANGUAGE_NAMES is None:
        _LANGUAGE_NAMES = _language_name_codes()
    said = {
        word for word in _REQUEST_SPLIT.split(unicodedata.normalize("NFC", text or "").casefold())
        if word in _LANGUAGE_NAMES
    }
    if not said:
        return False
    offered: list[str] = []
    for edge in getattr(brain, "_pending_hub_edges", None) or ():
        if isinstance(edge, dict):
            offered.append(str(edge.get("label") or ""))
    for option in getattr(brain, "_pending_hub_options", None) or ():
        offered.append(str(option.get("label") if isinstance(option, dict) else option))
    listed = set(_REQUEST_SPLIT.split(unicodedata.normalize("NFC", " ".join(offered)).casefold().replace("/", " ")))
    return not said.isdisjoint(listed)


async def answer_unsupported_request(
    brain, text: str, language: str, audio_started_at: float | None,
) -> None:
    """The caller asked, by name and with nothing else, for a language the
    bot does not speak.

    The answer is the notice of which languages it does speak, every time it
    is asked, and nothing after it: the business question asked again in the
    language the caller just declined is what kept such calls going in
    circles. A caller who keeps asking cannot be helped on this call; it is
    closed politely (``voice_unsupported_language_max_requests``).
    """
    from voice_runtime import closing_lifecycle, turn_guards

    count = _count_unsupported_request(brain)
    turn_guards.open_fixed_turn(brain, text, audio_started_at, "language_unsupported")
    await turn_guards.notify_transcript(brain, text)
    brain._recorder.add_event(
        "language_request_unavailable", language=language, request=count, source="named",
    )
    limit = brain._unsupported_language_max_requests
    if limit > 0 and count > limit:
        brain._recorder.flush_event_soon(
            "language_unsupported_close", language=language, requests=count,
        )
        brain._open_turn.text = brain._open_turn.record = None
        await closing_lifecycle.begin(brain, "no_response", reason="language_unsupported")
        return
    brain._begin_reply_tracking()
    await brain._ensure_session_setup()
    brain._notified_unsupported_languages.discard(language)
    brain._unsupported_notice_spoken = False
    await _notify_unsupported(brain, language)
    turn_guards.fixed_turn_done(brain)


# Turns answered in between after which a request for a language the bot
# does not speak is a new one, not the same one again.
UNSUPPORTED_REQUEST_RUN_TURNS = 2


def _count_unsupported_request(brain) -> int:
    """Count a request for a language the bot does not speak. Only requests
    that follow each other add up: once the caller has gone on with the call
    for a few turns, an earlier request is not held against them."""
    last = getattr(brain, "_unsupported_language_turn", None)
    if last is not None and brain._turn_counter - last > UNSUPPORTED_REQUEST_RUN_TURNS:
        brain._unsupported_language_requests = 0
    brain._unsupported_language_turn = brain._turn_counter
    brain._unsupported_language_requests += 1
    return brain._unsupported_language_requests


def _other_language_names(brain, declined: tuple[str, ...]) -> tuple[list[str], str]:
    """Locales the bot speaks other than ``declined``, and their names said
    in the language of the call."""
    kept = [locale for locale in brain._supported_languages() if _base(locale) not in declined]
    return kept, brain._supported_language_names(without=declined)


def _choice_line(brain, names: str) -> str:
    """Which languages the call can go on in, asked without the apology for
    a language that was not understood (nothing was misunderstood)."""
    from shared.orchestration import lang as _lang

    line = canned("language_unsupported", brain._conversation_language)
    ends = _lang.sentence_terminators() + ".?!"
    for at, char in enumerate(line):
        if char in ends and "{languages}" in line[at + 1:]:
            line = line[at + 1:].strip()
            break
    return line.replace("{languages}", names)


async def answer_declined_language(
    brain, text: str, mention: LanguageMention, audio_started_at: float | None,
) -> bool:
    """The caller turned a language down by name and asked for none ("mujhe
    Hindi nahi aati", "I don't speak Kannada"). True when the turn was
    answered here.

    Turning down a language the call is not in changes nothing: the turn is
    left to be answered like any other. Turning down the language the call
    IS in means the caller cannot follow it: the call moves to the one other
    language the bot speaks, or, with several, the caller is asked which.
    Nothing here counts towards closing the call: a refusal is not a request
    for a language the bot cannot speak."""
    from voice_runtime import turn_guards

    current = _base(brain._conversation_language)
    if current not in mention.declined:
        brain._recorder.add_event("language_declined", languages=list(mention.declined), current=current)
        return False
    others, names = _other_language_names(brain, mention.declined)
    brain._recorder.add_event(
        "language_declined", languages=list(mention.declined), current=current, others=len(others),
    )
    if len(others) == 1:
        # One language is left: the call goes on in it, and this turn is
        # answered there.
        brain._reset_language_candidate()
        await _move(brain, others[0], by="declined", turns=SETTLED_TURNS)
        return False
    turn_guards.open_fixed_turn(brain, text, audio_started_at, "language_declined")
    await turn_guards.notify_transcript(brain, text)
    brain._begin_reply_tracking()
    await brain._ensure_session_setup()
    if others:
        await brain._say(_choice_line(brain, names))
    else:
        # The bot speaks this language only: said plainly, as often as asked.
        brain._notified_unsupported_languages.discard(current)
        brain._unsupported_notice_spoken = False
        await _notify_unsupported(brain, current)
    turn_guards.fixed_turn_done(brain)
    return True


def _as_the_caller_said(brain, code: str | None) -> tuple[str | None, bool]:
    """``code`` (the language the turn decision read a request for) checked
    against the caller's own words. Returns the language to act on and
    whether the request stands at all: a model reads "I don't speak Kannada"
    as a request for Kannada often enough."""
    text = getattr(brain._open_turn, "text", None) or ""
    mention = language_mentions(text) or language_mentions(text, alone=False)
    if mention is None:
        return code, True
    if mention.requested:
        clean = language_mentions(text)
        # A turn about languages only says which one it wants itself.
        return (mention.requested if clean is not None else code), True
    if code in mention.declined or not code:
        return code, False
    return code, True


async def follow_request(brain, decision) -> bool:
    """The caller asked to continue in a language (the turn decision read the
    request): do so now when the bot speaks it. True when the call moved.

    The decision itself is left as the model gave it, but for a reply that
    was written for another language than the call is in now."""
    state = brain._language_follow
    if state.moved_in_turn:
        # A reply written with the decision was written for the language the
        # call has just left (the decision may have been prepared ahead of
        # the turn): this turn's reply is generated in the new one.
        decision.response_text = ""
    requested = (getattr(decision, "language_request", "") or "").strip()
    if not requested or decision.confidence < REQUEST_MIN_CONFIDENCE:
        return False
    # The turn asks for a language and, as the decision read it, says
    # nothing else (the decision is validated to state nothing else then):
    # a workflow step that is waiting keeps waiting, see
    # :func:`pauses_workflow`. Measured on 2026-12-17, the other fields of a
    # decision do not tell such a turn from one that answers in free words:
    # both come without a signal and without slots.
    state.request_alone = decision.language_only
    code, stands = _as_the_caller_said(brain, language_code(requested))
    if not stands:
        # The caller turned that language down; nothing was asked for.
        brain._recorder.add_event("language_request_ignored", language=code or "other", reason="declined")
        return False
    target = brain._match_supported(code) if code else None
    if target == brain._conversation_language:
        # Asked for, and the call is in it (by this turn's own words, by a
        # turn before, or from the start): it is settled there.
        state.settled_turns = max(state.settled_turns, SETTLED_TURNS)
        state.drop_nominee()
        state.moved_in_turn = "request"
        return False
    decision.response_text = ""
    if target is None:
        # Asked for by name: said at once, without waiting for the label of
        # a second utterance, which languages the call can continue in.
        brain._recorder.add_event("language_request_unavailable", language=code or "other")
        if 1 < _count_unsupported_request(brain) <= brain._unsupported_language_max_requests:
            # Asked again: said again. The notice is otherwise spoken once
            # per call, and the second request was met with the business
            # question alone. Bounded by the same setting that bounds the
            # requests made by name alone; 0 keeps "once per call".
            brain._notified_unsupported_languages.discard(code or "other")
            brain._unsupported_notice_spoken = False
        await _notify_unsupported(brain, code or "other")
        return False
    brain._reset_language_candidate()
    await _move(brain, target, by="request", turns=SETTLED_TURNS)
    return True


def pauses_workflow(brain, answered: object) -> bool:
    """Whether this turn only asked for a language: nothing of it answers the
    step the workflow is waiting on (the words of the request are not a
    value, a missing answer is not a retry), and nothing else read an answer
    from it either (``answered``: an option, a signal, a call control). The
    step is asked again after the reply."""
    return brain._language_follow.request_alone and not answered


def reply_in_call_language(brain, reply: str, result: dict) -> bool:
    """Whether a workflow reply is in the language of the call as it is.

    What its steps author for that language (``replyAuthoredByLanguage``)
    is: the author's own words for this caller, whatever loan words and
    brand names they are written with, and is neither checked nor put into
    the language again, as the same text is not when it is asked again
    (:func:`_authored`). Only the rest of the reply (an engine phrase, a
    step that has nothing for this language, an answer placed before it) is
    read for its language."""
    language = brain._conversation_language
    authored = (result.get("replyAuthoredByLanguage") or {}).get(_base(language)) or ()
    rest = reply
    for part in authored:
        rest = rest.replace(part, " ")
    if authored and not any(char.isalpha() for char in rest):
        return True
    return bool(rest) and (not language or script_supports_language(rest, language))


def authored_for_call(brain, question: str) -> bool:
    """Whether ``question`` is the waiting step's own text for the language
    of the call: spoken as written, like every asking of it."""
    pending, language = brain._pending_workflow_question, _base(brain._conversation_language)
    return bool(question) and isinstance(pending, PendingQuestion) and question in (
        pending.short.get(language), pending.text.get(language),
    )


def _authored(brain, question: str) -> tuple[str, bool]:
    """``question`` as its workflow step authored it for the language the
    call is in now, and whether it is spoken as written (the step says so,
    or the text is the one authored for this language). A question that is
    not the one a step is waiting on stands as given."""
    pending = question if isinstance(question, PendingQuestion) else brain._pending_workflow_question
    if not isinstance(pending, PendingQuestion) or pending != question:
        return question, False
    language = _base(brain._conversation_language)
    # A form authored for this language is the text, in whatever letters:
    # its short form, else its full text. In the bot's own language the
    # step's general short form stands before the full text, as the
    # workflow itself asks it again.
    own = pending.short.get(language)
    if not own and not (language == _base(brain._config.language) and pending.short.get("")):
        own = pending.text.get(language)
    if own:
        return own, True
    return pending.short.get("") or pending.text.get("") or question, pending.exact


def _rewrite_key(brain, question: str) -> tuple[str, str] | None:
    """The key of an authored question that is not in the language of the
    call and may be rewritten; None when it is spoken as written."""
    language = brain._conversation_language
    if not question or not language or brain._language_follow.closed:
        return None
    if "{{wording:" in question.replace(" ", ""):
        return None
    # The rule a workflow step is first spoken by: in the bot's own language
    # the authored text is the text, whatever it is written in.
    if language == brain._config.language and not brain._conversation_uses_other_indic_script():
        return None
    return None if script_supports_language(question, language) else (language, question)


def _in_call(brain, question: str) -> tuple[str, tuple[str, str] | None]:
    """The authored text for the language of the call, and the key of its
    rewrite when that text is in another language and may be rewritten."""
    text, exact = _authored(brain, question)
    return text, None if exact else _rewrite_key(brain, text)


async def _rewrite(brain, key: tuple[str, str]) -> str | None:
    """The question of ``key`` in the language of ``key``; None when the
    call is in another language before or after the rewrite is made (the
    rewrite itself reads the language of the call), or is over."""
    language, question = key
    if brain._conversation_language != language:
        return None
    rewritten = await brain._adapt_scripted_ask(question)
    usable = brain._conversation_language == language and not brain._language_follow.closed
    return rewritten if usable else None


def _usable(task) -> bool:
    return task.done() and not task.cancelled() and task.exception() is None and bool(task.result())


def _failed(task) -> bool:
    return task is not None and task.done() and not _usable(task)


def _prepare(brain, key: tuple[str, str]):
    """The rewrite of ``key``: the one being made or already made, else a
    new one. One that failed is not kept: the next asking tries again."""
    rewrites = brain._language_follow.rewrites
    task = rewrites.get(key)
    if task is None or _failed(task):
        task = rewrites[key] = brain.create_task(_rewrite(brain, key))
    return task


def prepare_call_language(brain, question: str) -> None:
    """Start putting an authored question into the language of the call, so
    that it is ready by the time the question is asked again."""
    _, key = _in_call(brain, question)
    if key is not None:
        _prepare(brain, key)
        brain._language_follow.prepared = (key, brain._turn_counter)


def remember(brain, question: str, rewritten: str) -> None:
    """``rewritten`` is ``question`` as it was just spoken in the language of
    the call: asking it again needs no second rewrite."""
    state = brain._language_follow
    key = (brain._conversation_language, question)
    known = state.rewrites.get(key)
    if rewritten and not state.closed and (known is None or _failed(known)):
        state.rewrites[key] = asyncio.get_running_loop().create_future()
        state.rewrites[key].set_result(rewritten)


def close(brain) -> None:
    """The call is over: no rewrite is started, awaited or spoken after it."""
    state = brain._language_follow
    state.closed, state.judged = True, None
    brain._pending_language = None
    for entry in brain._held_multiword:
        entry.pop("heard", None)
    for task in state.rewrites.values():
        if not task.done():
            task.cancel()
    state.rewrites.clear()


def ready_in_call_language(brain, question: str) -> str:
    """:func:`in_call_language` for a prompt that must not wait: the rewrite
    when it is ready, else the authored question while the rewrite is
    prepared for the next time it is needed."""
    text, key = _in_call(brain, question)
    if key is None:
        return text
    task = _prepare(brain, key)
    return task.result() if _usable(task) else text


async def in_call_language(brain, question: str) -> str:
    """An authored question in the language of the call.

    As its workflow step authored it for that language when it did. Else
    spoken as written when it already is in that language, when it must be
    spoken exactly as authored, or when the constrained rewrite fails (a
    question in another language still keeps the call answerable). A rewrite
    is made once per call and language, and is used only if the call is
    still in that language when it is ready. One asking waits for one
    rewrite: when the one prepared for it has failed, the authored question
    is not kept waiting for a second, and the next asking tries again (one
    that failed for an earlier asking is made again now).
    Nothing is spoken for a call that ended meanwhile.
    """
    if brain._language_follow.closed:
        return ""
    text, key = _in_call(brain, question)
    if key is None:
        return text
    state = brain._language_follow
    rewrites, rewritten = state.rewrites, None
    if not (_failed(rewrites.get(key)) and state.prepared == (key, brain._turn_counter)):
        try:
            rewritten = await asyncio.shield(_prepare(brain, key))
        except asyncio.CancelledError:
            if asyncio.current_task().cancelling():
                raise                # this reply was cancelled; the rewrite goes on
        except Exception:  # noqa: BLE001 — the authored question stands
            pass
    if brain._language_follow.closed or brain._closing:
        return ""                    # the call ended, or is ending, meanwhile
    if _failed(rewrites.get(key)):
        del rewrites[key]
    if not rewritten or _in_call(brain, question) != (text, key):
        return _in_call(brain, question)[0]      # failed, or the call moved on meanwhile
    brain._recorder.add_event(
        "pending_question_language_adapted", language=key[0],
    )
    return rewritten


def held(entry: dict, label: str | None, text: str, first_text: str | None) -> None:
    """A final that is held back keeps its label for the turn it may join."""
    if label:
        entry["heard"] = (label, text, first_text)


def reclaimed(brain, entry: dict) -> None:
    """A held final joins the turn being collected, with its label."""
    if entry.get("heard"):
        brain._pending_language = heard(brain._pending_language, *entry["heard"])


def generic_clarify(brain, reason) -> str:
    """The generic "tell me a bit more" clarification, recorded as the repair
    it is (plan Step 7) wherever it is chosen: the route's CLARIFY, the
    opening re-prompt without a question and an ambiguous workflow answer
    without one. The reason is a bounded code: never an intent name
    ("low_confidence_intent:pay_now" is recorded as "low_confidence_intent")
    and never the caller's words."""
    code = str(reason or "").split(":", 1)[0]
    brain._recorder.add_event("repair_selected", repair="clarify", reason=code or None)
    return canned("clarify", brain._conversation_language)


async def opening_again(brain) -> str:
    """The greeting's question after a turn that did not answer it. In the
    bot's own language it is the authored question, with the apology for
    not having understood, as it always was. In another language of the
    call it is asked in that language, and without the apology when the
    turn only asked for that language."""
    language = brain._conversation_language
    question = entry_question(brain._config.greeting)
    if not question:
        # An outbound greeting can take its whole question from a value the
        # dialer fills in ("... {contextLine}"): read it from the greeting as
        # the caller heard it, or the reprompt is a generic "tell me more".
        question = entry_question(resolve_placeholders(
            brain._config.greeting, brain._placeholder_values(),
        ))
    if not question:
        return generic_clarify(brain, "entry_reprompt")
    if language != brain._config.language:
        # The question is taken from the authored greeting first: a value
        # filled into it ("2.5", "Dr. Rao") must not end a sentence.
        question = await in_call_language(
            brain, resolve_placeholders(question, brain._placeholder_values()),
        )
        if brain._language_follow.request_alone or not question:
            return question
    return canned("entry_retry_prefix", language) + question
