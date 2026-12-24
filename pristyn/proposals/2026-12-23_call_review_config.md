# Pristyn Care bot: configuration proposals from the 2026-12-23 call review

Status: **prepared for review. Nothing here has been applied** to production,
DEMO or the local database. The code these settings rely on exists only in the
local workspace (branch `turn-ownership-audio-quality`); a setting marked
"needs the new code" does nothing on a server that does not run it.

Every item is a bot or tenant setting. None of it is in the shared runtime,
and no other bot is affected by it.

**The proposal is executable.** `pristyn/call_review_config.py` holds every
value below and builds the proposed workflow from an exported one:

```
env/bin/python pristyn/call_review_config.py EXPORTED_WORKFLOW.json -o PROPOSED.json
```

It reads a file and writes a file; it connects to nothing. The same code is
run by `tests/unit/test_call_review_workflow_config.py` on a sanitized copy of
the live workflow structure (`tests/fixtures/workflows/city_confirmation_flow.json`),
through the workflow engine, as whole calls. What those tests prove is the
workflow's behaviour for given caller words. What they cannot prove is listed
under "Not verified" in each section: speech recognition, the decision model
and the telephony side are not part of them.

Apply order when approved: deploy the code, save the proposed workflow on DEMO
as a new version, test with calls, then production, each as a new workflow
version / release so that a rollback is "publish the previous release".

---

## 1. Opening: short greeting, treatment named only after the person is confirmed (needs the new code)

Today (greeting prompt, version 14) the greeting says who is calling and then
speaks the dialer's `contextLine`, a full sentence that names the treatment
category, before anyone has said who picked up. It is the long part of the
greeting (10.4 s median) and it is health information given to whoever
answers the phone.

### Greeting

```
hi-IN: नमस्कार, मैं Pristyn Care से Priya बोल रही हूँ। क्या आपने हमारे यहाँ enquiry की थी?
en-IN: Hello, this is Priya from Pristyn Care. Did you recently make an enquiry with us?
```

It names the caller and asks the one question that decides whether the right
person is on the line. No treatment, no category.

When the dialer also sends the lead's name (a dialer change, section 5):

```
hi-IN: नमस्कार, मैं Pristyn Care से Priya बोल रही हूँ। क्या मेरी बात [customerName] जी से हो रही है?
en-IN: Hello, this is Priya from Pristyn Care. Am I speaking with [customerName]?
```

With a name in the question the platform's identity confirmation applies
(Studio, Runtime context, "Identity confirmation": standard or strict). That
is the stronger check and the recommended end state; the first form is what
can be done with the variables the dialer sends today.

### Workflow: two new steps before the city question

`n_start -> n_hub_identity -> n_hub_context -> n_hub_city_confirm`

`n_hub_identity` carries the new option `answersOpening: true`: the greeting
asks its question, so the first reply of the call is read by this hub's own
edges.

| reply to the greeting                                   | goes to              |
|---------------------------------------------------------|----------------------|
| a yes ("haan", "ji haan", "ki thi", "yes")              | `n_hub_context`      |
| "haan boliye", "boliye", "kaun?" (permission to talk, a question back) | `n_hub_identity` again: the question is asked once more in its plain form |
| a no, "galat number", someone else ("main unka bhai bol raha hoon") | `n_end_polite` |
| the bot's existing "not interested" phrases             | `n_end_polite`       |
| the bot's existing "busy / call later" phrases          | `n_end_callback`     |
| anything else                                           | no edge: the conversation answers, the hub keeps waiting |

There is deliberately **no else edge**: `n_hub_context` is reachable only
through the yes edge. Permission to talk is not treated as confirmation.

`n_hub_context` speaks `[contextLine]` and reads the answer: yes or anything
unclear goes on to the city question, "not interested" and "busy" end as they
do today, a request for a person is transferred.

Cost: one more exchange on every call (greeting, yes, reason, yes, city).

### Not verified

- The engine tests feed the caller's words as text. On a call the first reply
  reaches the workflow through the router; a reply that the router sends to
  the conversation model instead ("who is this?") is answered by the model,
  which has `contextLine` in its context. Add to the bot's instructions:
  "Until the caller has confirmed the enquiry, do not name the treatment or
  its category." A prompt rule is not a guarantee; the platform has no switch
  that withholds a context value until a step is passed. This is reported as
  open, not solved.
- "Did you make an enquiry with us?" confirms the enquirer, not a named
  person. A relative who knows of the enquiry can say yes.
- Greeting length in seconds (checklist item 8).

---

## 2. City questions: a reply is the city only when it names a place (needs the new code)

Today every city hub has `elseIsAnswer: true` with `else -> n_handover_bd`:
any reply that matches no label is stored as the city and transferred
("करवाना है", "Call me tomorrow", "I am busy").

Add to the `config` of `n_hub_city_confirm`, `n_hub_city_ask` and
`n_hub_city_reason`:

```json
"elseAnswerGuard": {
  "expects": "place",
  "maxWords": 4,
  "notValues": [
    "karwana",
    "karvana",
    "करवाना",
    "treatment",
    "ट्रीटमेंट",
    "ilaj",
    "ilaaj",
    "इलाज",
    "consultation",
    "doctor",
    "डॉक्टर",
    "appointment",
    "hello",
    "हेलो",
    "हैलो"
  ],
  "rejectReplyByLanguage": {
    "hi": "जी, कृपया सिर्फ़ अपने शहर का नाम बताइए।",
    "en": "Please tell me just the name of your city."
  },
  "maxRejects": 2,
  "fallbackTo": "n_end_no_city",
  "routes": {
    "callback": "n_end_callback",
    "busy": "n_end_callback"
  }
}
```

and one edge per hub that lacks it, so that `fallbackTo` has a path (the
label is never matched by a caller; it only makes the node reachable):

```json
{ "from": "n_hub_city_confirm", "to": "n_end_no_city", "label": "city not given" }
{ "from": "n_hub_city_ask",     "to": "n_end_no_city", "label": "city not given" }
```

What `expects: place` does (shared code, `shared/orchestration/lang/place_answers.py`):

| the caller says                                  | result                                  |
|--------------------------------------------------|-----------------------------------------|
| "Meerut", "Old Westbrook"                        | recorded, transferred                   |
| "I am from New Delhi", "Main Greater Noida se bol raha hoon", "Mera ghar Navi Mumbai mein hai" | the place is recorded (not the sentence), transferred |
| "Nahi, Delhi se nahi Jaipur se"                  | Jaipur recorded, transferred            |
| "Call me tomorrow", "Main abhi busy hoon"        | `routes`: the callback ending           |
| "I cannot hear you", "Aapki awaaz nahi aa rahi"  | the question again; never transferred   |
| "Karwana hai", "Mujhe nahi pata", a sentence with no place | "please tell me just the name of your city", twice, then `n_end_no_city` |
| "Delhi ya Noida"                                 | asked again (two places claimed)        |

A place is read from where it stands in the sentence or from a reply that is
nothing but a name. There is no list of cities: a town the flow never listed
is still accepted. `notValues` holds this bot's own words that are never a
city and is the owner's to edit.

Limits, stated plainly: the word lists are English, Hindi and Hinglish. A
reply in another script is accepted only as a bare name of at most three
words. An everyday word that is on no list could still be read as a place
when it is said alone ("Hmm, okay" is covered; a rare word may not be).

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
message, so only the switch can apply it. The local switch script
(`free_sweetch/voicebot_event_monitor.lua`) now puts the value on the
caller's channel as `call_timeout` before the transfer and leaves it in
`voicebot_transfer_ring_timeout`; whether the live dialplan honours either is
for the telephony owner to confirm (section 5). A field in a message does not
prove that a phone stops ringing.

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
5. **Dialer.** Send the lead's name (`customerName`) so that the greeting
   can confirm the person by name (section 1). Capacity: 177 transfer requests met 69 answers; agent staffing against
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
- Local workspace: `git revert <commit>` for the commits of this work, newest
  first. Do not reset the branch: the workspace is shared and other work is
  committed on it.
