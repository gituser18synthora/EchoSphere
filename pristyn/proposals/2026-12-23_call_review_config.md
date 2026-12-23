# Pristyn Care bot: configuration proposals from the 2026-12-23 call review

Status: **prepared for review. Nothing here has been applied** to production,
DEMO or the local database. The code these settings rely on exists only in the
local workspace (branch `turn-ownership-audio-quality`); a setting marked
"needs the new code" does nothing on a server that does not run it.

Every item is a bot or tenant setting. None of it is in the shared runtime,
and no other bot is affected by it.

Apply order when approved: deploy the code, test on DEMO with test calls,
then production, one item at a time, each as a new workflow version / release
so that a rollback is "publish the previous release".

---

## 1. Opening greeting (issue: 10.4 s median, target 4 to 5 s)

Today (greeting prompt `pr_02e043b2240c`, version 14):

```
hi-IN: Namaskar मैं , Pristyn Care से Priya बोल रही हूँ। {contextLine}
en-IN: I'm calling from Pristyn Care. You were looking into treatment for [contextLine].
```

`contextLine` is supplied per lead by the dialer and is a full sentence that
names the treatment category and asks for a consultation. It is the long part
of the greeting, and it is spoken before anyone has said who picked up.

### Option A (recommended): short greeting, context moves to the first step

Greeting (about 4 s at the current pace):

```
hi-IN: नमस्कार, मैं Pristyn Care से Priya बोल रही हूँ। क्या अभी एक मिनट बात हो सकती है?
en-IN: Hello, this is Priya calling from Pristyn Care. Is this a good time for a minute?
```

Workflow: one new intent hub between `n_start` and `n_hub_city_confirm`:

```json
{
  "id": "n_hub_context",
  "kind": "intent",
  "label": "Reason for the call",
  "config": {
    "prompt": "[contextLine]",
    "responseMode": "fixed",
    "textByLanguage": { "hi": "[contextLine]", "en": "[contextLine]" }
  }
}
```

Edges of `n_hub_context` (reuse the existing label sets, unchanged):

| label set                                   | to                   |
|---------------------------------------------|----------------------|
| yes words (the yes part of today's confirm edge) | `n_hub_city_confirm` |
| "not interested / wrong number" set         | `n_end_polite`       |
| "call back / busy" set                      | `n_end_callback`     |
| "agent / human" set                         | `n_handover_bd`      |
| `else`                                      | `n_hub_city_confirm` |

The edge `n_start -> n_hub_city_confirm` becomes `n_start -> n_hub_context`.
The answer to the greeting's own question ("is this a good time?") is read by
`n_hub_context`: a yes speaks the context line, a no or "busy" takes the
callback ending, which is what the caller asked for.

What changes for the caller: who is calling and a yes/no question in 4 s; the
treatment is named only after they agree to talk.

Not verified: `alsoCapture greeting_answered` and `n_cond_city_asked` on
`n_hub_city_confirm` were built for today's one-step opening. They must be
re-tested on DEMO with this extra step (a bare "nahi" at the greeting, a bare
"nahi" at the context line, and a bare "nahi" at the city question must each
reach the ending they reach today).

### Option B: keep the flow, shorten what the dialer sends

No workflow change. The dialer sends a shorter `contextLine`, for example:

```
Aapne <treatment> ke liye enquiry ki thi. Kya abhi baat ho sakti hai?
```

Greeting about 6 s. This is a dialer (external) change.

### Either way

Pace is a voice setting (`tts_settings.pace`, 1.0 now). Raising it shortens
every line of the call, not only the greeting; it is not proposed here.

---

## 2. City questions: no transfer on a reply that is not a place (needs the new code)

Today every city hub has `elseIsAnswer: true` with `else -> n_handover_bd`:
any reply that matches no label is stored as the city and transferred
("I really don't know", "करवाना है", a sentence about something else).

Add to the `config` of `n_hub_city_confirm`, `n_hub_city_ask` and
`n_hub_city_reason`:

```json
"elseAnswerGuard": {
  "maxWords": 4,
  "notValues": [
    "karwana hai", "karvana hai", "karwana", "करवाना है", "करवाना",
    "treatment", "ट्रीटमेंट", "ilaj", "ilaaj", "इलाज", "consultation",
    "doctor", "डॉक्टर", "appointment", "hello", "हेलो", "हैलो", "kya", "क्या"
  ],
  "rejectReplyByLanguage": {
    "hi": "जी, कृपया सिर्फ़ अपने शहर का नाम बताइए।",
    "en": "Please tell me just the name of your city."
  },
  "maxRejects": 2,
  "fallbackTo": "n_end_no_city"
}
```

and one edge per hub so that `fallbackTo` has a path (the label is never
matched by a caller; it only makes the node reachable):

```json
{ "from": "n_hub_city_confirm", "to": "n_end_no_city", "label": "city not given" }
{ "from": "n_hub_city_ask",     "to": "n_end_no_city", "label": "city not given" }
```

(`n_hub_city_reason` already has an edge to `n_end_no_city`.)

Result: a short unlisted place ("Meerut") is still the answer and still goes
to the clinic team. "I don't know", a long sentence or a listed non-place word
is asked again with the fixed line, twice, and then gets the existing
"our team will contact you" ending. It is never transferred.

The words in `notValues` are the bot owner's to edit.

---

## 3. Speech recognition key terms (needs the new code for the first form)

The bot has no key terms of its own, so the platform derives 50 from the
workflow. For this workflow 48 of them are everyday answer words
(`chahiye, call, अभी, abhi, dekh, देख, number, चाहिए, ...`); two of the forty
city names make the list. Recognition is leaned toward the words that decide
the flow's branches, and gets no help with the place names it needs.

Preferred (`voice_bot_settings.stt_settings`):

```json
{ "keyterms_auto_scope": "names" }
```

The derived list becomes the forty place names of the workflow and nothing
else.

Works on the code production runs today (an operator list always wins):

```json
{ "keyterms": ["Pristyn Care", "Delhi", "New Delhi", "Gurgaon", "Gurugram",
  "Noida", "Faridabad", "Ghaziabad", "Mumbai", "Thane", "Navi Mumbai", "Pune",
  "Bangalore", "Bengaluru", "Hyderabad", "Chennai", "Kolkata", "Ahmedabad",
  "Surat", "Jaipur", "Lucknow", "Kanpur", "Indore", "Bhopal", "Nagpur",
  "Patna", "Chandigarh", "Ludhiana", "Kochi", "Coimbatore", "Visakhapatnam",
  "Bhubaneswar"] }
```

Or, to measure the effect in isolation: `{ "keyterms_auto": false }`.

This item is a suspicion, not a confirmed cause. What was measured on the
day's 6,233 caller segments: 400 segments of at most four words hold a listed
word ("नहीं, इंटरेस्ट नहीं है।" 35 times word for word). What was not: whether
the list produced them; no recording was re-transcribed with and without it
(checklist item 7 does that first).

The most frequent doubtful segment, "करवाना है।" (182 times, 37 of them from
less than 0.4 s of detected speech), is **not** explained by the list:
"करवाना" is not one of the 50 terms. It is handled by section 2 instead (the
reply is not accepted as a city), whatever its cause.

---

## 4. Agent transfer: ring limit sent to the switch (needs the new code and a switch change)

Add to the `config` of `n_handover_bd`:

```json
"ringTimeoutSeconds": 25
```

The transfer message then carries `"ring_timeout_seconds": "25"` beside
`transfer_no`. The bot's media socket is closed 10 ms after the transfer
message, so only the switch can apply it. See section 5.

---

## 5. External telephony items (switch / dialer; not in this repository)

For the telephony owner to review. Nothing was changed on the switch.

1. **Busy and unanswered agents.** 38 transfers on 2026-12-23 ended
   `USER_BUSY` about 45 s after the request, and 66 callers hung up while
   waiting. The dialplan that dials `transfer_no` decides how long one number
   rings, whether the next number of `bdList` is tried, and what the caller
   hears meanwhile. Requested: ring one number for at most
   `ring_timeout_seconds` (25 s when sent, a dialplan default otherwise), try
   the remaining numbers of the list, play ringback or a hold line, and on
   failure of all numbers play a closing line instead of dropping the caller.
2. **Return to the bot on failure.** The bot cannot take the caller back: its
   WebSocket is closed by the switch when the transfer starts. If "all agents
   busy, we will call you back" should be spoken by the bot, the switch has to
   keep the media fork open until the bridge is answered (bridge first, close
   on answer). This is a dialplan design change.
3. **Agent-leg events.** The platform sees the agent leg only when it
   bridges. If the dialplan fires `echosphere::transfer` custom events with
   `Transfer-Status: failed` and a `Transfer-Detail` (busy / no answer /
   which number), the stored outcome becomes exact instead of being read from
   the caller channel's hangup cause.
4. **Event socket coverage.** 3 transfers had no confirmed outcome in the ring
   window. Check that the event socket the voice runtime connects to is on the
   switch that carries the call (two switches are in use).
5. **Dialer.** Shorter `contextLine` if Option B of section 1 is chosen.
   Capacity: 177 transfer requests met 69 answers; agent staffing against
   dialing pace is a dialer setting.

---

## 6. Platform settings added by the code (defaults; env-overridable)

These apply to every tenant and are listed here so the values are known
before a rollout. Each has an "off" value that restores the old behaviour.

| setting (env name is the upper-case form)   | default | off    |
|---------------------------------------------|---------|--------|
| `voice_late_merge_max_rewinds`              | 2       | 0      |
| `voice_stuck_speech_dispatch_seconds`       | 6.0     | 0      |
| `voice_unheard_opening_recovery_enabled`    | true    | false  |
| `voice_unfinished_utterance_wait_seconds`   | 2.0     | 0      |
| `voice_max_question_reasks`                 | 3       | 0      |
| `voice_unsupported_language_max_requests`   | 2       | 0      |
| `automated_line_detection_enabled`          | true    | false  |
| `automated_hold_max_seconds`                | 120     | (min 10) |

---

## 7. Production validation checklist (after an approved deployment)

No improvement is claimed until these are measured on real calls.

1. **Silent after interruption.** Calls that end after a
   `generation_cancelled reason=late_transcript_merge` with no `turn_latency`,
   `bot_audio_end` or `workflow_reply_heard` after it, per day. Baseline
   2026-12-23 (2,944 sessions): 486 calls had a reply taken back at least
   once, 127 had the same reply taken back three or more times in a row, and
   142 ended with the reply taken back and never spoken (98 of them longer
   than 10 s). Expect the last two figures to fall sharply;
   `late_merge_bound_reached` events show the bound at work. A caller who
   hangs up while a first reply is still being prepared will still be counted.
2. **Greeting never heard.** Calls with `opening_greeting_interrupted
   played_s < 0.5` whose first caller turn has route `pickup_greeting`
   (was: `chat` / `clarify` on 96 calls).
3. **Automated lines.** Count of `automated_line_detected` by `notice`; no
   call with a `network_hold_announcement` lasting past 130 s; listen to 20
   calls ended this way to confirm none was a person.
4. **Unfinished sentence.** `unfinished_utterance_wait` followed by a merged
   turn; no `n_end_polite` closing within 3 s of a turn that ends in "but /
   लेकिन / बट".
5. **Transfers.** `transcripts.transfer.outcome` filled for every call with
   `end_reason: transferred`; distribution of `connected / agent_busy /
   no_answer / caller_hung_up / failed / unconfirmed`. The connect rate itself
   changes only with section 5.
6. **Transfers without a clear answer.** Calls whose last caller turn before
   `handoff` matches no city label: read 30 of them.
7. **Key terms.** Before changing section 3: re-transcribe 50 recorded caller
   segments of at most four words that hold a listed word, and 50 whose text
   was "करवाना है।", with the current list, with the names list and with no
   list. After the change: daily count of the ten most frequent segment texts.
8. **Greeting length.** Median of `bot_audio_start` to first `bot_audio_end`
   on calls with no interruption.
9. **Other bots.** Same latency (`turn_latency.total_ms` p50/p90) and
   call-length medians as the week before for two unrelated bots.
10. **Loops.** `no_progress_bound_reached` and `language_unsupported_close`
    counts; read ten of each.

## 8. Rollback

- Bot configuration: publish the previous release (never "Rollback" in
  Studio, which unpublishes the bot).
- Platform behaviour: set the "off" value of section 6 in the environment and
  restart the voice services, or run the previous commit.
- Local workspace: `git revert <commit>` for the commits of this work, or
  `git reset --hard 7a63e12a` to return to the state before it (this also
  discards any other uncommitted work in the tree).
