# Consent before a transfer, and closings that end the call

Two rules a flow can declare. A flow that declares neither runs exactly as
before: no new input, no new result key, no new event.

They work with `docs/TRANSFER_LIFECYCLE.md` (when an announced transfer
leaves the bot): consent decides whether a transfer is announced at all, the
lifecycle decides whether an announced transfer is sent, a final closing
decides that a call that was closed stays closed.

Code: `shared/orchestration/consent_gate.py` (the rule),
`shared/orchestration/workflow_engine.py` (where it is applied),
`voice_runtime/consent_evidence.py` (what the audio layer adds),
`voice_runtime/final_close.py`.

## 1. Consent: `consent` on a handover step

```json
{"id": "n_handover", "kind": "handover",
 "config": {"consent": {"confirm": "n_hub_confirm",
                        "question": "n_msg_answer",
                        "unconfirmed": "n_end_later",
                        "minConfidence": 0.85}}}
```

| key | meaning |
| --- | --- |
| `confirm` | required. The step that asks the one short confirmation question (an `intent` step with its own yes / no connections into the same handover and the closings). |
| `question` | optional. Where a question goes that was about to be read as a yes: it is answered first. |
| `unconfirmed` | optional. Where an unclear reply **to the confirmation** goes, so it is asked once and never twice. Without it: the confirmation step's own `else` connection. |
| `minConfidence` | optional, default 0.85. Applies only to the caller's own request (below). |
| `confirmMinConfidence` | optional, default 0.5. The same, for the request said alone in reply to the confirmation ("करो।", "जोड़िए।"): the caller is answering a second time. |

Whenever a turn at an `intent` step would be answered with that handover,
the turn is read once more. The transfer goes ahead only on one of these:

* **a plain yes** ("haan", "ji haan", "yes", ...; the platform's yes/no
  reader, no model needed) to an offer that was **heard**;
* **a yes word beside the caller's own request and nothing else** ("haan
  karwaiye", "theek hai, karwa dijiye"), on the same terms: no model needed
  (2026-12-26; a model that fails or runs out of time takes nothing away);
* **the caller's own request** in the words the flow's author wrote on a
  connection into the handover ("doctor se baat kara dijiye"), when the
  decision model read **this turn** the same way (its option leads to the
  handover, or it named none and labelled the turn a yes / a request for a
  person) with at least `minConfidence`, and the offer was heard.

Never enough, each with the reason written to the `consent_gate` event:

| reason | what happened | where the call goes |
| --- | --- | --- |
| `other_answer` | the caller's words are those of another connection ("already done", "call me later", "which doctor"), with no request and no plain yes | that connection's own target, whatever the model said |
| `question` | a question, without the caller's own request | `question` |
| `mixed_answer` | a request or a yes together with a no, or with the words of a connection that ends the call | `confirm` |
| `offer_not_heard` | the step's question never played to its end, or this turn was spoken before / over it | `confirm` |
| `not_the_caller` | the words are the bot's own sentence coming back, or an automated line with nobody on the call | `confirm` |
| `after_closing` | the flow was brought back behind a closing line, or behind a transfer the caller took back. Also when the question it came back to is the confirming one: the words that brought the call back (`came_back` in `consent_evidence`) do not also answer it | `confirm` |
| `decision_disagrees` | a plain yes, but the model named an option that leads elsewhere | `confirm` |
| `request_not_confirmed`, `low_confidence` | the caller's request without the model's agreement | `confirm` |
| `no_clear_words` | the model called it a yes; the caller's words hold neither a yes nor a request | `confirm` |
| `quiet_voice` | a short yes far quieter than the caller's voice, or a word the voice detector never heard on a line whose gate stayed open (section 3) | `confirm` |
| `leaning_yes` | no reading placed the reply, but something in it agrees, and the question was heard: a hello with a yes ("हेलो। हाँ।", "हाँ। हेलो।"), or "जी, डॉक्टर।" / "ठीक है।" when no decision read the turn (section 3) | `confirm` |

At the `confirm` step itself the same rule applies; anything unclear goes to
`unconfirmed`. Two replies are clear there and only there, because the caller
is answering a second time: a yes beside a hello ("जी मैम। Hello", read as its
yes; audit `yes_beside_hello`), and the request said alone when no decision
read the turn (`request_to_confirm`: a model that failed takes nothing away). A no-word that the author wrote into a request phrase
("kar do na") belongs to the request.

**What counts as heard** (`voice_runtime/consent_evidence.py`): the step's
line played to its end at least once (the existing delivery record), or the
flow's waiting question was spoken again (after a "hello?", or behind an
answer of the assistant) and played out without a barge-in; and this turn
is not on record as spoken before the question began or over its first
moments. A first reply to the opening line has no offer to have heard.

Events: `consent_evidence` (heard, voice, reopened, decided, confidence) on
every flow turn of a declaring flow, `consent_gate` (node, clear, reason, to)
when the rule ran, `consent_question_heard` (node).

## 2. Final closings: `finalClose` on the start step

```json
{"id": "n_start", "kind": "start", "config": {"finalClose": true}}
```

A closing line of such a flow ends the call:

* words said over or after it are written to the transcript with the route
  `closing_final` and are not answered. No model reads them; a hello, a yes,
  an echo, a late transcript or a decision still on its way changes nothing
  (`workflow_closing_kept`, `by: final`);
* a closing line cut in its first words is spoken once more
  (`workflow_farewell_replayed`), then the call ends behind it;
* the end is bounded: the line's speaking time plus 6 s after the closing
  began, whatever keeps interrupting it (`workflow_closing_forced`);
* the outcome the closing step wrote (callback, not interested, ...) stays,
  and a transfer that was taken back stays taken back;
* one thing brings the call back, once: the caller asking for the transfer
  in the words the author wrote on a connection into a handover that asks
  for consent (`workflow_closing_request_heard`). That turn is read as any
  other, and the consent rule then confirms before anything is transferred
  (`after_closing`).

A stop-calling request keeps its own path and closing.

Keep closing lines short. On the production calls of 2026-12-25, 87 calls
were reopened after a goodbye; the closing lines took seven to eight seconds.

## 3. Transfers that should have happened (2026-12-26)

On the production calls of 25 and 26 Dec, 54 callers agreed and were not
transferred. The causes, and what each now does. None of it weakens section
1 or 2: every path below ends at the consent rule, and what is not a clear
yes gets the one short question of `confirm`.

| cause (calls) | what happened | now |
| --- | --- | --- |
| the time of the yes (17) | A short "haan" reached the recognizer with no speech episode of its own. It was dated by the newest episode on record, the caller's "hello" ten seconds earlier, so it counted as spoken before the question and the question was asked again. | `voice_runtime/spoken_time.py`: an episode is the transcript's own only while it is open, or closed moments ago and not yet read. Otherwise the caller-audio gate places the words (`CallerAudioGate.speech_span`). Event `segment_spoken_without_episode`. A line without a gate keeps the old reading. |
| hello and yes (10) | "हलो।" under the bot's line and "हाँ।" after the question were read as one contact check, and the whole question was asked again. | `answer_evidence.answer_after_hello`: the hello no longer asks for the question again when the answer came after the line ended (`hello_before_answer_set_aside`). A request behind it is read alone. A bare yes behind it, and "हेलो। हाँ।" / "हाँ। हेलो।" in one transcript, reach the consent rule as `leaning_yes` when the question was heard to its end: the short question, no transfer on that word (a caller who talked under the question may not have followed it; the replay showed four such transfers that were wrong). Before the question was heard it is a contact check and the question is asked, as it was. "हेलो, हाँ बोलिए" and "हाँ हेलो?" stay contact checks. To the confirming question itself the yes beside a hello is the yes. |
| a quiet yes (10) | The background guard held it and the whole question was asked again; of 14 such repeats one ended in a transfer. | `voice_runtime/quiet_answer.py`: in a flow with a consent rule, a timely plain yes to a heard question, with nothing else unexplained on the line, goes to the flow marked `quiet` and gets the short question (`quiet_answer_to_confirm`, `quiet_voice`). The same yes again is the caller answering a second time. Nothing is learned from the quiet word; a quiet no, talk, a word under the line and flows without the rule keep the repeat. The repeat itself is now the hub's own question: a yes over it counts from its first word. |
| the wish in other words (6) | "बात करो", "हाँ, ठीक है, चाहेंगे", "Okay, karva do", "जोड़िए", "करो" were on no connection. | Spelling variants on the flow's connections; "करो" / "कर दो" / "बोल दो" only on the confirmation's own connection (`GO_AHEAD_WORDS`), with "मत करो" on the refusal. A yes beside the request is consent (section 1). The request said to "shall I put you through now?" keeps the transfer (`transfer_lifecycle._read`, `consent_evidence.asks_again`). The go-ahead words are not among the words that bring a call back after a goodbye. |
| no decision (5) | With the model failing, "ठीक है।" and "जी, डॉक्टर।" ended in a goodbye. | `leaning_yes`: a reply to a heard question that agrees to something, read by no decision, gets the short question. A plain yes was and is transferred without any model; so is the request said alone to the short question. |
| "okay" (3) | The decision named no option and the question was repeated. | Verified, no change: with the label "agrees" it is a yes; read as undecided it is answered and asked; to the confirmation it is a yes with or without the model. |
| single calls (3) | A "जी।" dropped as a late transcript although the gate had been open for 17 s. | `quiet_answer.late_word_to_the_flow`: the same step as a quiet yes. The other two are not changed: a bare "No." to the opening line closes politely (owner's rule of 2026-12-22), and an answer followed by a second voice waited for that voice to stop (turn-taking, shared by every bot). |

## Builder

`validate_definition` treats the `confirm`, `question` and `unconfirmed`
steps of a reachable handover as reachable: they need no drawn connection.
