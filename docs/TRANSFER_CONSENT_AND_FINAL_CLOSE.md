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

Whenever a turn at an `intent` step would be answered with that handover,
the turn is read once more. The transfer goes ahead only on one of these:

* **a plain yes** ("haan", "ji haan", "yes", ...; the platform's yes/no
  reader, no model needed) to an offer that was **heard**;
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
| `after_closing` | the flow was brought back behind a closing line, or behind a transfer the caller took back | `confirm` |
| `decision_disagrees` | a plain yes, but the model named an option that leads elsewhere | `confirm` |
| `request_not_confirmed`, `low_confidence` | the caller's request without the model's agreement | `confirm` |
| `no_clear_words` | the model called it a yes; the caller's words hold neither a yes nor a request | `confirm` |

At the `confirm` step itself the same rule applies; anything unclear goes to
`unconfirmed`. A no-word that the author wrote into a request phrase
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

## Builder

`validate_definition` treats the `confirm`, `question` and `unconfirmed`
steps of a reachable handover as reachable: they need no drawn connection.
