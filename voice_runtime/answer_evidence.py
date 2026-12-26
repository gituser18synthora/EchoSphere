"""Evidence that what was heard is an answer, and the caller's own words.

Two questions the level of a sound cannot settle by itself:

**Had the question been asked?** A reply of ONE long sentence that ends in a
question ("Last time ... you were out of town, would you like to speak to the
doctor now?") was treated as heard whenever two seconds of it had played. A
"theek hai" picked up 1.5 s into such a line then counted as the answer to a
question that was still seven seconds away, and the call was transferred
(production, 2026-12-24). ``one_sentence_cut`` measures where the question
starts inside the sentence; a cut before that point is recorded as an unheard
question, exactly like a reply of several sentences cut before its last one.
The existing unheard-reply rule then keeps a bare yes/no or a contact check
from answering it and has the line spoken again, once.

What counts is when the words were SPOKEN, not when the reply was cut: three
quiet words 1.3 s into the line were held while the bot spoke, and the
caller's "hello?" cut the line three seconds later; by then the question had
begun, but nobody had answered it (LOCAL audio run, 2026-12-24).
``segment_spoken`` notes the position of the reply at which each buffered
segment was spoken, and ``spoken_before_question`` applies the same rule to a
reply that played to its end with such words held under it.

**Are these the bot's own words?** Speech-to-text returns the bot's sentence
back when its audio leaks into the caller's line. ``echoes_bot`` compares the
words heard while the bot spoke with the words the bot had spoken by then, in
either script.
"""

from __future__ import annotations

import logging
import math
import re
import time

logger = logging.getLogger(__name__)

QUESTION_MARKS = ("?", "？", "؟")
# A pause the speaker makes inside a sentence: what follows the last one is
# the clause that asks.
_CLAUSE_BREAK = re.compile(r"[,;:،—–]\s+")
_SENTENCE_END = re.compile("[.!?" + chr(0x964) + "]+\\s+")
_SENTENCE_BREAK = re.compile("[.?!,;:" + chr(0x964) + "]+")     # with the danda
_MIN_CLAUSE_WORDS = 3
# Fast speech, so that the question is never placed later than it really is:
# an early estimate can only let an answer through, a late one would make the
# bot repeat a question the caller did hear.
_CHARS_PER_SECOND = 20.0
_PLAYOUT_SLACK_S = 0.3
# With no clause of its own, a question has been asked once half of it played.
_WHOLE_QUESTION_SHARE = 0.5

ECHO_MIN_WORDS = 3
_FUZZY_MIN_SOUNDS = 4
ECHO_MIN_SHARE = 0.75
# The bot's words at the caller's own level are the caller repeating them
# ("free consultation?"), not an echo: an echo comes back quieter.
ECHO_BELOW_CALLER_DB = 6.0
_ECHO_LAG_S = 1.0
_VOWELS = re.compile(r"[aeiouy]+")
_SOUND_ALIKE = (
    ("ph", "f"), ("ck", "k"), ("q", "k"), ("c", "k"), ("gy", "j"), ("gi", "j"), ("ge", "j"),
    ("z", "j"), ("w", "v"), ("sh", "s"), ("th", "t"), ("dh", "d"), ("bh", "b"), ("kh", "k"),
)


def question_starts_at(text: str, delivered_s: float = 0.0) -> float | None:
    """Seconds into a reply at which its closing question begins; None when
    it does not end in a question.

    The question is the last clause of the last sentence. A last sentence
    with no clause of its own begins the question where it starts; a reply
    that is nothing but such a sentence has asked it once half of it played.
    """
    text = (text or "").strip()
    if not text.endswith(QUESTION_MARKS):
        return None
    total = max(float(delivered_s or 0.0), len(text) / _CHARS_PER_SECOND)
    sentence = 0
    for found in _SENTENCE_END.finditer(text):
        if text[found.end():].strip():
            sentence = found.end()
    start = 0
    for found in _CLAUSE_BREAK.finditer(text, sentence):
        if len(text[found.end():].split()) >= _MIN_CLAUSE_WORDS:
            start = found.end()
    start = start or sentence
    share = start / len(text) if start else _WHOLE_QUESTION_SHARE
    return total * share


def _judged(brain) -> dict | None:
    """The reply the caller's words are judged against: the last one whose
    audio started. While it plays (or was cut) its facts are read from the
    brain and kept; once the turn has been dispatched the brain forgets
    them, but a turn that is cancelled and dispatched again with one more
    word (late merge) is still an answer to that same reply."""
    started = brain._reply_audio_started_at
    kept = vars(brain).get("_judged_reply")
    if started is None:
        return kept
    if kept is None or kept["started"] != started:
        kept = vars(brain)["_judged_reply"] = {
            "started": started, "nodes": [], "cut": None, "delivered": 0.0,
            # The line as it was spoken: a flow's own text may still hold the
            # names of the values it is filled with.
            "text": (brain._last_bot_reply or brain._reply_text or "").strip(),
        }
        vars(brain)["_spoken_positions"] = [
            entry for entry in vars(brain).get("_spoken_positions", ()) if entry[1] == started
        ]
    marker = brain._reply_marker
    cut = brain._reply_cut or vars(brain).get("_last_cut")
    if cut and cut["marker"] == marker:
        kept["cut"] = cut
    nodes = list(brain._reply_nodes) or list((kept["cut"] or {}).get("nodes") or [])
    if nodes:
        kept["nodes"] = nodes
    report = brain._reply_cut_report
    if report is not None and report.marker == marker:
        kept["delivered"] = sum(float(seconds or 0.0) for _, seconds in report.sentences)
    spoken = _report_text(report if report is not None and report.marker == marker else None)
    kept["text"] = (kept["cut"] or {}).get("text") or spoken or kept["text"]
    return kept


def _report_text(report) -> str:
    """The text speech synthesis was given for a reply, from its report."""
    return " ".join(str(text) for text in (getattr(report, "texts", None) or [])).strip()


def segment_spoken(brain, text: str) -> None:
    """Note where the bot's reply was when these words were spoken."""
    try:
        reply = _judged(brain)
        if reply is None:
            return
        spoken_at = brain._pending_newest_spoken_at or time.monotonic()
        position = spoken_at - reply["started"]
        stopped = getattr(brain._bot_line, "_stopped_at", None)       # None while the bot is audible
        if (reply["cut"] is None and not brain._bot_speaking and stopped is not None
                and stopped >= reply["started"] and spoken_at >= stopped - _PLAYOUT_SLACK_S):
            # Said once the line had played to its end: the question was
            # heard, however long the line is estimated to be.
            position = math.inf
        log = vars(brain).setdefault("_spoken_positions", [])
        log.append((position, reply["started"], text))
        del log[:-12]
    except Exception:  # noqa: BLE001 - evidence must never break a turn
        logger.exception("answer evidence: segment not noted")


def cut_taken(brain, report=None) -> dict | None:
    """The cut of the reply as its report is consumed, kept with the text
    that was being spoken for the turn that follows it (see
    ``spoken_before_question``)."""
    cut = brain._reply_cut
    vars(brain)["_last_cut"] = dict(cut, text=_report_text(report)) if cut else None
    return cut


def _own_words(brain, reply: dict | None) -> tuple[list[float], bool]:
    """Positions of the reply at which the caller's words of their own
    (anything but a hello) were spoken, and whether the last thing they said
    under or after that reply was a hello."""
    from shared.orchestration.deterministic_answers import hello_only

    if reply is None:
        return [], False
    heard = [
        (position, text) for position, started, text in vars(brain).get("_spoken_positions", ())
        if started == reply["started"]
    ]
    own = [position for position, text in heard if not hello_only(text)]
    return own, bool(heard) and hello_only(heard[-1][1])


def spoken_before_question(brain) -> None:
    """As the caller's turn is dispatched: were its words an answer to the
    question of the reply they were heard under? Not when

    - all of them were spoken before that question had begun: they react to
      what came before it; or
    - they were spoken while the bot was speaking and the caller then asked
      "hello?": someone who checks whether anybody is there has not heard
      the question out, whatever was picked up under it (the same production
      call with the quiet words a few seconds later, LOCAL audio run).

    The question then goes on record as unheard: a turn that only reacts has
    it asked again, once; a turn that says what the caller wants is answered.
    Covers a reply that played to its end and one that a later word cut.
    """
    try:
        _judge_turn(brain)
    except Exception:  # noqa: BLE001 - evidence must never break a turn
        logger.exception("answer evidence: turn not judged")


def answer_after_hello(brain, segments: list[str]) -> list[str]:
    """The caller said "hello" under the bot's line, heard the line to its
    end and then answered. The hello asked whether anybody was there; it no
    longer asks for the question again.

    PRODUCTION 2026-12-25 (cv ...643960cb8f4f): "हलो।" six seconds before the
    question ended, "हाँ।" 1.1 s after it. Read as one reply, "हलो। हाँ।" was
    a contact check, the question was asked again and the caller hung up.

    Only for a turn whose own words were ALL spoken once the line had played
    to its end; a hello after the answer, or an answer under the line, keeps
    the turn as it is. Returns the segments that make up the turn: the answer
    alone, or, when the answer is a bare yes, the whole turn. A caller who
    talked under the question and then says only "yes" may not have followed
    it; the flow reads "hello, yes" to a heard question as worth one short
    confirming question (a flow without one asks its question again, as it
    did), and transfers nobody on it."""
    from shared.orchestration.deterministic_answers import hello_only, yes_beside_hello

    try:
        reply = _judged(brain)
        lead = 0
        while lead < len(segments) - 1 and hello_only(segments[lead]):
            lead += 1
        rest = segments[lead:]
        if reply is None or not lead or any(hello_only(part) for part in rest):
            return segments
        heard = [
            (position, text) for position, started, text in vars(brain).get("_spoken_positions", ())
            if started == reply["started"]
        ]
        hellos = [position for position, text in heard if hello_only(text)]
        own = [position for position, text in heard if not hello_only(text)]
        if not own or min(own) != math.inf or not hellos or min(hellos) == math.inf:
            return segments
        record = brain._unheard_reply
        if record is not None and record.get("reason") == "held_answer_before_question_end":
            brain._unheard_reply = None
        bare_yes = bool(yes_beside_hello(" ".join(segments)))
        brain._recorder.add_event(
            "hello_before_answer_set_aside", hello=" ".join(segments[:lead])[:80], answer=" ".join(rest)[:120],
            kept=bare_yes,
        )
        return segments if bare_yes else rest
    except Exception:  # noqa: BLE001 - evidence must never break a turn
        logger.exception("answer evidence: hello before the answer not read")
        return segments


def _verdict(brain, reply: dict | None) -> tuple[str, float, float] | None:
    """``(reason, spoken_s, question_at_s)`` when the caller's words under
    this reply are no answer to its question, else None."""
    own, hello_last = _own_words(brain, reply)
    if (not own or not reply["nodes"] or not reply["text"] or brain._unheard_reply is not None
            or not brain._active_workflow):
        return None
    spoken = max(own)
    text, cut = reply["text"], reply["cut"]
    asks_at = question_starts_at(text, reply["delivered"])
    if asks_at is None:
        return None
    length = float(cut["played"]) if cut else max(reply["delivered"], len(text) / _CHARS_PER_SECOND)
    if spoken + _PLAYOUT_SLACK_S < asks_at:
        return "question_not_started", spoken, asks_at
    if hello_last and spoken < length:
        return "contact_check", spoken, asks_at
    return None


def _judge_turn(brain) -> None:
    reply = _judged(brain)
    verdict = _verdict(brain, reply)
    if verdict is None:
        return
    reason, spoken, asks_at = verdict
    cut = reply["cut"]
    brain._recorder.add_event(
        "answer_spoken_before_question", spoken_s=round(spoken, 2),
        question_at_s=round(asks_at, 2), nodes=list(reply["nodes"]), reason=reason,
    )
    brain._note_unheard_reply(
        reply["nodes"], spoken, reason, reply["text"], marker=cut["marker"] if cut else brain._reply_marker,
    )


def hello_ends_turn(brain) -> bool:
    """A hello that arrives while the reply to the caller's turn is being
    prepared normally changes nothing, and the reply goes on. It does change
    a turn whose words were spoken under the bot's line: the caller is asking
    whether anybody is there, so those words were no answer. The hello then
    joins the turn, which is dispatched again and judged with it (LOCAL audio
    run: "Hello. He doctor." was on its way to a transfer when the caller
    said "Hello?")."""
    from shared.orchestration.deterministic_answers import hello_only

    try:
        if not hello_only(" ".join(brain._pending_segments).strip()):
            return False
        return _verdict(brain, _judged(brain)) is not None
    except Exception:  # noqa: BLE001 - evidence must never break a turn
        logger.exception("answer evidence: hello not judged")
        return False


def one_sentence_cut(brain, cut: dict, sentences: list, texts: list) -> None:
    """A reply of one sentence was cut by the caller: was its question asked?"""
    from voice_runtime import brain as runtime

    played = float(cut["played"])
    text = texts[0] if len(texts) == 1 else ""
    delivered = float(sentences[0][1] or 0.0) if len(sentences) == 1 else 0.0
    asks_at = question_starts_at(text, delivered)
    # The caller's words held under the reply were spoken earlier than the
    # cut: a later "hello?" that stopped the line did not make them an answer.
    own, _ = _own_words(brain, _judged(brain))
    spoken = max(own) if own else None
    answered_at = played if spoken is None else min(played, spoken)
    pending = brain._unheard_reply
    unheard = bool(
        asks_at is not None and answered_at + _PLAYOUT_SLACK_S < asks_at
        # A cut in the reply's first moments is already on record.
        and not (pending and pending.get("marker") == cut["marker"])
        and (played >= runtime._REPLY_HEARD_MIN_S or spoken is not None)
    )
    brain._recorder.add_event(
        "reply_cut_measured", played_s=round(played, 2),
        sentences=len(sentences), texts=len(texts), heard=None,
        **({"question_at_s": round(asks_at, 2), "question_heard": not unheard}
           if asks_at is not None else {}),
        **({"answer_spoken_s": round(spoken, 2)} if spoken is not None else {}),
    )
    if unheard:
        brain._note_unheard_reply(
            cut["nodes"], played, "question_not_started", text, marker=cut["marker"],
        )


# Reasons that say the caller cannot have heard what the reply asks.
_NOT_ASKED_YET = ("question_not_started", "early_cut", "contact_check")
# A turn with at most this many words of its own, besides hello / yes / "ok",
# reacts to something; it does not answer a question it has not heard.
_REACTION_OWN_WORDS = 2


def only_reacts(record: dict, text: str, signal: str | None) -> bool:
    """Whether a turn heard over a question not asked yet is only a reaction.

    "Hello? Theek hai doctor. Hello." carries a yes word and one word of the
    line the bot was saying: by itself that must never agree to the question
    that follows. A turn that says what the caller wants ("yes, put me through
    to the doctor"), asks something, or dictates digits is their own content
    and is answered as before.
    """
    from shared.orchestration.ask_resolution import _BARE_NO_WORDS, _BARE_TOKEN_SPLIT, _BARE_YES_WORDS
    from shared.orchestration.deterministic_answers import attention_only
    from shared.orchestration.router import looks_like_question

    if record["reason"] not in _NOT_ASKED_YET or signal not in (None, "affirm"):
        return False
    lowered = (text or "").lower()
    if sum(char.isdigit() for char in lowered) >= 2:
        return False
    own = 0
    for clause in _SENTENCE_BREAK.split(lowered):
        clause = clause.strip()
        if not clause or attention_only(clause):
            continue
        if looks_like_question(clause):
            return False
        own += sum(
            1 for word in _BARE_TOKEN_SPLIT.split(clause)
            if word and word not in _BARE_YES_WORDS and word not in _BARE_NO_WORDS
            and not attention_only(word)
        )
    return own <= _REACTION_OWN_WORDS


def _sound(word: str) -> str:
    for spelled, sound in _SOUND_ALIKE:
        word = word.replace(spelled, sound)
    return _VOWELS.sub("", word) or word[:1]


def _same_word(heard: str, said: str) -> bool:
    """The same word by its sounds. A longer word may differ in one sound:
    an English word of the bot comes back in the transcript's own spelling
    ("advisor" as "edvaizar")."""
    if heard == said:
        return True
    if min(len(heard), len(said)) < _FUZZY_MIN_SOUNDS or abs(len(heard) - len(said)) > 1:
        return False
    start = 0
    while start < min(len(heard), len(said)) and heard[start] == said[start]:
        start += 1
    a, b = heard[start:], said[start:]
    return a[1:] == b[1:] or a[1:] == b or a == b[1:]


def _in_order(heard: list[str], said: list[str]) -> int:
    """Longest run of heard words found in the same order among the said ones."""
    row = [0] * (len(said) + 1)
    for word in heard:
        previous = 0
        for index, other in enumerate(said, 1):
            kept = row[index]
            row[index] = previous + 1 if _same_word(word, other) else max(row[index], row[index - 1])
            previous = kept
    return row[-1]


def echo_share(heard_text: str, bot_text: str, spoken_share: float = 1.0) -> float:
    """How much of what was heard is the bot's own sentence, in order (0..1).

    ``spoken_share`` is how much of the bot's sentence had been spoken: words
    it had not reached yet cannot have come back as an echo.
    """
    from voice_runtime.spoken_text import echo_words

    heard = [_sound(word) for word in echo_words(heard_text)]
    said = [_sound(word) for word in echo_words(bot_text)]
    if len(heard) < ECHO_MIN_WORDS or not said:
        return 0.0
    reached = min(len(said), math.ceil(len(said) * max(0.0, min(1.0, spoken_share))) + 1)
    said = said[:reached]
    # An echo is one stretch of the sentence, a word garbled here and there.
    # A caller who asks for what the bot offered uses its words too ("doctor
    # se baat karni hai"), but picks them from all over the sentence.
    stretch = len(heard) + 1
    return max(
        _in_order(heard, said[start:start + stretch]) for start in range(max(1, len(said) - stretch + 1))
    ) / len(heard)


def echoes_bot(brain, text: str, during_bot_audio: bool, level_dbfs: float | None = None) -> bool:
    """Whether a segment heard while the bot spoke is the bot's own words."""
    said = brain._last_bot_reply or ""
    if not during_bot_audio or not said or not text:
        return False
    baseline = brain._caller_level
    reference = None if baseline is None else (baseline.provisional()[0] or baseline.baseline_dbfs)
    if reference is not None and level_dbfs is not None and level_dbfs > reference - ECHO_BELOW_CALLER_DB:
        return False
    share = 1.0
    if brain._bot_speaking:
        share = (brain._reply_played_seconds() + _ECHO_LAG_S) * _CHARS_PER_SECOND / max(1, len(said))
    try:
        return echo_share(text, said, share) >= ECHO_MIN_SHARE
    except Exception:  # noqa: BLE001 - evidence must never break a turn
        return False
