"""Language pack contract.

A pack holds the SURFACE FORMS of one language: lexicons (whole tokens), regex
fragments (alternatives without a leading ``|``) and per-script conventions
(letter ranges for word-end guards, sentence terminators). It carries no
domain meaning — what a phrase MEANS is a signal pack's business
(``shared/orchestration/signals``); a language pack only says how it is said.

Fragments may use ``{L}`` for "every registered script's letters" (word-end
guards across mixed-script utterances). Packs are plain data: adding a
language is a new module registered in ``shared/orchestration/lang``, never
an edit to the router or the engine.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Mapping

from .calendar_words import CalendarWords


@dataclass(frozen=True)
class LanguagePack:
    code: str
    label: str
    # Regex character-class body of the script's letters and combining marks
    # ("" for Latin, where ``\\w`` already works).
    letters: str = ""
    # Code of the language whose script this one is written in, when it has
    # no letters of its own.
    script: str = ""
    # Callers of this language often answer in short tokens: minimum token
    # length for a word to count as knowledge-topic vocabulary.
    short_token_floor: int = 3

    # ── lexicons (lower-case whole tokens) ──────────────────────────────────
    bare_yes: frozenset[str] = frozenset()
    bare_no: frozenset[str] = frozenset()
    fillers: frozenset[str] = frozenset()           # ignorable in a bare answer
    strip_fillers: frozenset[str] = frozenset()     # discourse words trimmed at the edges
    generic_answer_tokens: frozenset[str] = frozenset()  # never a CONTENT answer
    canonical_yes: frozenset[str] = frozenset()     # words that name a YES canonical
    canonical_no: frozenset[str] = frozenset()
    stop_tokens: frozenset[str] = frozenset()       # never a knowledge topic
    # Whole words of a reply that carry no answer of their own. Each set is a
    # CATEGORY (every script, spelling and common speech-to-text rendering of
    # it), not a list of the forms one call happened to contain.
    courtesy_words: frozenset[str] = frozenset()    # forms of address: sir, ma'am, please
    filler_words: frozenset[str] = frozenset()      # demonstratives and emphasis particles, nothing beside an answer
    attention_words: frozenset[str] = frozenset()   # contact checks: hello, hmm, "boliye"
    # The part of attention_words that asks "are you there?" / "listen": a
    # caller may cut the bot's speech with one such word. "boliye", a hum or
    # a returned greeting never does (they invite the bot to go on).
    contact_words: frozenset[str] = frozenset()
    hello_words: frozenset[str] = frozenset()       # hello spellings for a contact check or pickup
    greeting_words: frozenset[str] = frozenset()    # other salutations at pickup
    presence_words: frozenset[str] = frozenset()    # words of a reply to a hearing check
    thanks_words: frozenset[str] = frozenset()      # thank you / dhanyavaad / welcome
    farewell_words: frozenset[str] = frozenset()    # bye / tata / alvida
    intensifier_words: frozenset[str] = frozenset()  # "bilkul": strengthens a yes OR a no
    lead_in_words: frozenset[str] = frozenset()     # "chalo": neutral beside a yes/no, an answer alone
    # Yes words that are also a DESCRIPTION: "ठीक है" agrees to a proposal ("may
    # I forward it?") but describes the product at a status question ("does
    # it still have a problem?"). A subset of bare_yes.
    agreement_words: frozenset[str] = frozenset()
    copula_words: frozenset[str] = frozenset()       # "is" after an agreement
    polite_words: frozenset[str] = frozenset()       # yes alone, courtesy beside a no
    closing_extra_words: frozenset[str] = frozenset()  # words of a returned farewell or greeting

    # ── regex fragments ─────────────────────────────────────────────────────
    # (pattern, category) folded to a single token before reading a short reply.
    # Categories are thanks, bye, namaste (a returned greeting) and yes.
    reaction_phrases: tuple[tuple[str, str], ...] = ()
    affirm_tokens: tuple[str, ...] = ()             # bare confirmations
    leading_affirm_tokens: tuple[str, ...] = ()     # confirmations that may OPEN an utterance
    no_tokens: tuple[str, ...] = ()                 # bare negations
    courtesy_tails: tuple[str, ...] = ()            # "please", "thanks", …
    contradiction: tuple[str, ...] = ()             # words that cancel a leading yes
    question_markers: tuple[str, ...] = ()          # interrogatives, anywhere in a clause
    question_aux: tuple[str, ...] = ()              # clause-initial auxiliaries (English)
    question_subjects: tuple[str, ...] = ()         # subject words after an auxiliary
    clause_connectors: tuple[str, ...] = ()         # "waise", "and", "but", …
    sentence_terminators: str = ""                  # characters that end a sentence
    token_strip_extra: str = ""                     # punctuation stripped off tokens
    digits_restart: tuple[str, ...] = ()            # "start again", "dobara"
    digits_readback: tuple[str, ...] = ()           # "what did you note?"
    value_readback_request: tuple[str, ...] = ()    # "confirm/repeat the value"
    value_readback_negation: tuple[str, ...] = ()
    caller_value_reference: tuple[str, ...] = ()    # "my …", "what I told you"
    hangup_negation: tuple[str, ...] = ()           # "don't hang up" (negations win)
    hangup_patterns: tuple[str, ...] = ()           # full regexes, any one ends the call
    dnc_patterns: tuple[str, ...] = ()              # "never call me again"
    dnc_patterns_extra: tuple[str, ...] = ()        # the rest of the do-not-call category
    dnc_patterns_weak: tuple[str, ...] = ()         # forms that also occur inside statements: they count only ...
    dnc_weak_support: tuple[str, ...] = ()          # ... in a short utterance or beside "again / me / please"
    dnc_not_now: tuple[str, ...] = ()               # "don't call me NOW": another time, no revocation ...
    dnc_permanent: tuple[str, ...] = ()             # ... unless "again / ever / never" is also said
    dnc_reported: tuple[str, ...] = ()              # "he said / usne kaha": someone else's words, quoted, are no request
    hangup_report: tuple[str, ...] = ()             # "he hung up" / "the call dropped": not a request
    emergency: tuple[str, ...] = ()                 # words that are an emergency on their own
    emergency_weak: tuple[str, ...] = ()            # words that also name places, brands or faults count only ...
    emergency_weak_support: tuple[str, ...] = ()    # ... beside a call for help in the same utterance
    consent_refusal: tuple[str, ...] = ()           # "don't record"
    smalltalk: str = ""                             # whole-utterance smalltalk regex
    call_control_patterns: tuple[tuple[str, str], ...] = ()  # (regex, action)
    handoff_words: str = ""                         # "human|agent|…"
    kb_question_words: tuple[str, ...] = ()         # "what", "how", "can i", …
    hmm_forms: tuple[str, ...] = ()                 # listening hums ("hmm", "हम्म")
    # Grammatical glue (postpositions, auxiliaries, pronouns, conjunctions):
    # never worth biasing a recognizer toward (STT key-term derivation).
    function_words: frozenset[str] = frozenset()
    # Discourse fillers that carry no answer on their own ("to", "aur",
    # "matlab", "ok") and words that are filler only when such a filler
    # follows them ("haan to", "achha to"): an utterance made only of these
    # (and hums) is never an answer to the pending question.
    filler_only_tokens: frozenset[str] = frozenset()
    filler_only_openers: frozenset[str] = frozenset()
    # Extra alternatives this language contributes to a named SIGNAL pattern
    # ("hardship", "payment_intent", …) — the semantic pattern is owned by the
    # signal pack; the pack only adds how this language says it.
    signal_fragments: Mapping[str, str] = field(default_factory=dict)
    # Single-word stop/wait commands recognized by the contextual interruption reader.
    directed_stop_words: frozenset[str] = frozenset()
    # Words that may stand beside a directed stop without making it content.
    directed_stop_companions: frozenset[str] = frozenset()
    # Words that make the number spoken after them negative ("minus seventeen").
    negative_number_words: frozenset[str] = frozenset()
    # Words that turn what is said around ("not", "never", "nahi", "mat"),
    # forbid it ("mana", "paadilla") or nearly so ("hardly"): a return of the
    # bot's sentence that lacks one is not the bot's sentence.
    negation_words: frozenset[str] = frozenset()
    # Words that join the items of a list ("one, two or three"): digits read
    # with pauses before such a word are separate choices, not one number.
    # Words that turn a sentence toward what comes next ("but", "lekin"),
    # and the words a clause opens with before it says anything ("I", "my",
    # "mujhe"): an utterance that ends on one of the first, or on only the
    # second after it, was cut short (shared.orchestration.unfinished).
    # "I don't know", "not sure", "pata nahi": said alone, the caller has
    # no answer to give (regex fragments; shared.orchestration.unfinished).
    unsure_phrases: tuple[str, ...] = ()
    contrast_words: frozenset[str] = frozenset()
    clause_opening_words: frozenset[str] = frozenset()
    list_conjunctions: frozenset[str] = frozenset()
    # The list words that offer alternatives ("or"), as opposed to those that
    # add an item ("and"): digits before "or" are choices, not one code.
    alternative_words: frozenset[str] = frozenset()
    # ── calendar words (a spoken day: "kal", "ನಾಳೆ", "22 ಡಿಸೆಂಬರ್") ───────────
    # The day a word names counted from today (0 today, 1 tomorrow, 2 the
    # day after), the weekdays (0 Monday … 6 Sunday) and the months (1 …
    # 12) as this language says and writes them, English names in its script
    # included; its word for a date of the month ("tarikh") and what follows
    # a day number ("22nd"). Only explicit calendar endings may be consumed.
    calendar: CalendarWords | None = None
    day_words: Mapping[int, tuple[str, ...]] = field(default_factory=dict)
    weekday_words: Mapping[int, tuple[str, ...]] = field(default_factory=dict)
    month_words: Mapping[int, tuple[str, ...]] = field(default_factory=dict)
    date_words: tuple[str, ...] = ()
    ordinal_suffixes: tuple[str, ...] = ()
    # How this language is named, in each script of the platform ("Telugu",
    # "तेलुगु", "తెలుగు"): a short turn that names a language is about
    # language, whatever it is labelled.
    language_names: frozenset[str] = frozenset()
