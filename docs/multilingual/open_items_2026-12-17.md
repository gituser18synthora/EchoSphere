# Multilingual open items

Owner decision of 2026-12-17: these items are tracked here, separately from the turn-ownership steps. None of them is part of Steps L26 to L28. Each row says what was measured, what is not known, and what the item needs before a step can be written. Platform languages: hi, en, ml, ta, te, mr, gu, pa, kn, bn, ur, or.

| # | Item | Status |
| --- | --- | --- |
| M1 | Native-language review of the drafted word lists and lines | OPEN, waits for reviewers |
| M2 | Spoken numbers in the regional languages | OPEN, needs a measurement with real speech-to-text output |
| M3 | Collections replies and collections understanding | OPEN, needs an owner decision on scope |
| M4 | Visit date and time in the regional languages | OPEN, needs a design decision (word lists or a model-read date) |
| M5 | Languages without a working voice (Odia, Urdu) | OPEN, needs a provider decision |
| M6 | Bots with the decision engine off | OPEN, needs an owner decision |
| M7 | Turns without a decision (time-outs) | OPEN, observation only |

## M1. Native-language review

- **What exists.** The word lists of Steps L24 and L24b, the 40 fixed lines of Steps L25 and L21, the guardrail lines and the listening sounds were drafted by the reviewer for te, mr, gu, pa, kn, bn, ur and or, and extended for ml and ta. Review sheet: `docs/multilingual/native_review_sheet_2026-12-16.md`.
- **What was checked.** Each spoken line was sent through the voice and read back by the speech-to-text service for te, mr, gu, pa, kn, bn (score 0.99). That shows the line can be spoken and heard; it does not show that it is natural.
- **Needs.** One native speaker per language. Corrections come back as a list (key, language, new text or word); one step applies them and re-runs the list tests.

## M2. Spoken numbers

- **Measured** (`shared/orchestration/spoken_numbers.py`, four single-digit words per language, 2026-12-17): digit words are read in hi, en, ta, te, mr, gu, ml, pa and ur. They are **not** read in bn, kn and or (the result is empty). Digits written in any Indian script are read in every language.
- **Not measured.** Tens and compound number words, "double" and "triple" forms outside hi and en, amounts, and what the speech-to-text service returns for a spoken number in each language (digits or words).
- **Needs.** A recorded set per language through the real speech-to-text service first; then number words for bn, kn and or, and whatever the set shows is missing.

## M3. Collections

- **Lines.** `voice_runtime/call_policy.py` has its own fixed lines in en, hi, ml and ta. In any other language the lookup returns an empty line.
- **Understanding.** Its 28 patterns (dispute, hardship, promise to pay and the like) are written for Hindi, Hinglish and English.
- **Exposure today.** Not counted per bot. The four languages with lines are the ones collections bots were built in so far.
- **Needs.** An owner decision whether collections in other languages is wanted now. If yes: lines in the eight missing languages (with M1), and the signals read from the decision instead of new pattern lists.

## M4. Visit date and time

- **Measured** (`shared/orchestration/visit_datetime.py`, the word for "tomorrow", 2026-12-17): read in hi and en; `unknown` in ta, te, mr, bn, gu, kn and ml.
- **Needs.** A design decision: day and time words per language in the packs, or a date the decision model reads and the code validates (range, past date, working days). The second reuses the decision and needs no word list; it must be measured before a step is written.

## M5. Languages without a working voice

- **Odia.** The Sarvam voice model `bulbul:v3` rejects Odia under both codes (`od-IN`, `or-IN`). The fixed lines exist and cannot be spoken.
- **Urdu.** Not in `SARVAM_SUPPORTED_LOCALES`; not tried with another provider.
- **Needs.** A provider decision per language (another voice provider, or the language is marked unavailable for voice bots). Until then no voice bot should be published in or or ur.

## M6. Bots with the decision engine off

- **Counted, read-only, 2026-12-17.** DEMO: 49 published bots, 21 with `goal_engine_enabled` false, 21 without the setting, 7 with it true. Production: 6 published bots, 2 false, 2 unset, 2 true. Of 514 DEMO calls since 2026-12-01 with at least two caller turns, 234 had no decision event.
- **What such a bot does not get.** The caller's request read by the model (Step L23): hang-up, wait and do-not-call are understood only by the Hindi and English word paths. An announcement ("I have a question") is not recognised (Step L21). After a goodbye, any turn that is not a listed reaction reopens the call, because nothing can tell background speech from speech to the bot.
- **What it still gets.** The reaction, contact and reply word lists in twelve languages (Steps L24, L24b), the fixed lines in twelve languages (Step L25), and the fixed-line behaviour of Steps L26 and L27.
- **Exposure today.** Every published bot with the engine off, on DEMO and on production, is hi and en.
- **Needs.** An owner decision: publish a bot in another language only with the engine on (a readiness check can enforce it), or build a model path for engine-off bots (an extra model call on those bots).

## M7. Turns without a decision

- **Counted, read-only, DEMO, 2026-12-01 to 2026-12-17.** 1,632 decisions, 46 without one (2.7%), all time-outs at the 2.5 s budget (two at 2.0 s). Decision latency: median 1.43 s, 90th percentile 1.76 s, 99th 2.2 s. 38 of 280 engine calls had at least one. None fell on a turn after a goodbye.
- **Effect.** That turn falls back to the word paths: as M6, for one turn. After a goodbye a turn without a decision keeps the call open (hang-up and bot-decided closes) or gets the fixed line (do-not-call close), never a silent cut.
- **Not proposed.** A retry (a second model call) or a longer budget (more waiting on every slow turn). Watch the rate; act if it grows.
