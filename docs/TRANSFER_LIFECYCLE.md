# When a transfer leaves the bot

Code: `voice_runtime/transfer_lifecycle.py`. Tests: `tests/unit/test_transfer_lifecycle.py`,
`tests/unit/test_transfer_announcement_pipeline.py`.

A transfer that has left cannot be called back: the switch bridges the call and the bot's
media socket closes about 30 ms later. Until 2026-12-26 the transfer control was queued once
and sent by whichever came first: the bot falling quiet, any caller speech start, or the end
of the call. On the production calls of 2026-12-25, 414 of 1,434 transfers left at the moment
the caller spoke again, 109 of them after the deciding turn had already been rewound or
replaced.

## Rules

A hand-over (a workflow `handover` step, or the router's own handoff) announces the transfer
and leaves a pending transfer with the brain. It is sent only when all of this holds:

1. **The deciding turn still stands.** A turn that is rewound to be read again with more words
   takes its transfer with it (`transfer_withdrawn`, reason `turn_rewound`).
2. **The announcement has played out.** An ordered fence frame follows the announcement
   through speech synthesis and the output transport; its receipt is the only proof used.
   Bot audio falling quiet proves nothing. A step that announces nothing sends at once.
3. **The line is quiet.** The caller is not speaking, no words of theirs are still being taken
   in, and no reply is being prepared.

Caller speech never sends a transfer. Words said before it left are read first, from the
words alone (no model call):

| The caller said | What happens |
|---|---|
| Only a no, or a hang-up, callback, wrong-person or stop-calling request | The transfer is taken back (`caller_refused`). A flow returns to the question the hand-over turn answered and reads the words there. |
| Only a yes or a reaction ("ok", "hello?", "thank you") | The transfer stands (`transfer_kept`). A cut announcement is spoken once more, then it leaves. |
| Anything else | One question, "Shall I connect you now?" (`transfer_confirm`, all 12 languages). Nothing is armed while it waits. A yes transfers; anything else takes the transfer back (`not_confirmed`) and is read by the flow. |
| Nothing (noise cut the announcement) | After 1.2 s of quiet the announcement is spoken again, then it leaves. |

Bounds: the announcement is spoken at most twice and the question is asked at most once per
transfer. If no playback receipt ever arrives (speech synthesis failed), a quiet call gets its
transfer after the speaking time of the line plus 6 s (`transfer_playback_receipt_missing`).
The end of the call sends nothing (`transfer_not_sent`). A hand-over turn that ran a tool is
never replayed: its transfer can be taken back, the flow is not rewound.

## Events

`transfer_held`, `transfer_kept`, `transfer_announcement_repeated`,
`transfer_confirmation_asked`, `transfer_confirmed`, `transfer_withdrawn` (reason),
`transfer_not_sent`, `transfer_playback_receipt_missing`,
`workflow_reopened_after_transfer_withdrawn`. `transfer_requested` is still the moment the
control reaches the switch.

A call whose hand-over was taken back is not counted as escalated
(`shared.transfer_outcomes.handoff_stands`).

## Not covered here

Whether the hand-over should have been decided at all (consent before the offer was heard, a
flow reopened after its closing line) is decided before this module, by two rules a flow can
declare: see `docs/TRANSFER_CONSENT_AND_FINAL_CLOSE.md`. This module only governs a transfer
that was decided. A transfer the caller took back sets the flow's `reopened` evidence, so the
next yes is confirmed before it is announced again.
