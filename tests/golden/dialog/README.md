# Whole-conversation replay

Mutation IDs and lines refer to the tree after the second merge of `voice-improvements` (`f7fdb744`, 2026-12-05). Rows were paired by position with the rows before it and carry their previous outcomes.

The callers send transcript and audio frames through the assembly virtual loop.
The agentic brain fixture supplies its normal asyncio task adapters. Bot configuration,
customer data, workflow, tools, knowledge, guardrails and seeded speech planning enter
at construction. Dialog scenes replace the transport and client boundaries and
record recorder events. A provider script that runs out fails after cleanup.

Run `env/bin/python -m tests.golden.dialog.record --check` to verify the recording
and `env/bin/python -m tests.golden.dialog.record --entered` to list method coverage.

The sole hand-set policy field in `policy_action_rejected` is
`CollectionCallPolicy.verification_outcome = "pending"`. The reference is still
absent. An account lookup before a reference can only set a verified outcome.
A pending outcome from the reference checker requires a captured reference.
The inconsistent pair exercises the real executor's refusal to mark payment
details recorded. The normal reference and account-check cases use real turns.

The `audio_gate` constructor argument wraps the identifier tests' gate.
Rows named `audio_gate.<method>` contain positional and keyword arguments for
the gate calls, including speech snapshots and the utterance-retention lifecycle.
The clock also fixes the date used by workflow visit validation and overdue-day
calculation. Per-case STT metrics and timestamps identify finals on one connection.

The optional `latency_filler` argument records `latency_filler.arm` and
`latency_filler.cancel`. The delay in a hangup cancellation allows a decision
already in flight to return after the closing flag is set. The
`workflow_engine` can start a real asyncio task for a scripted prepared
extraction. Workflow request arguments identify that task by its originating
workflow and caller text. Method-entry monitoring is used only by `--entered`.

Two cases end while the latest generation is waiting on a client notification.
Their end rows preserve the transcript markers at that instant. Normal `cleanup`
then cancels the pending work. Each case checks for outstanding tasks and timers.

## Method coverage

The first replay entering each method is taken from `record --entered`.

| Method | First replay |
|---|---|
| `_handle_turn` | `plain_two_turns` |
| `_conversation_stage` | `plain_two_turns` |
| `_bare_yes_no_turn` | `unheard_yes` |
| `_handle_workflow` | `workflow_entered` |
| `_workflow_turn_inputs` | `workflow_entered` |
| `_sync_identifier_capture` | `workflow_entered` |
| `_end_identifier_capture` | `plain_two_turns` |
| `_start_extraction_ahead` | `plain_two_turns` |
| `_discard_extraction_ahead` | `plain_two_turns` |
| `_answer_workflow_closing_followup` | `terminal_rollback_refused` |
| `_answer_closing_followup_bounded` | `terminal_rollback_refused` |
| `_closing_acknowledgement` | `workflow_closing_ack` |
| `_closing_reanswer_option` | `terminal_reaffirm` |
| `_retain_completed_close` | `workflow_closing_ack` |
| `_reopen_completed_workflow` | `terminal_reopen` |
| `_terminal_turn_reanswerable` | `terminal_rollback_refused` |
| `_record_late_workflow_correction` | `terminal_correction_after_action` |
| `_handle_call_control` | `classified_hangup` |
| `_handle_handoff` | `request_transfer` |
| `_close_with_flow_do_not_call` | `workflow_dnc_declared` |
| `_do_not_call_flow` | `workflow_dnc_declared` |
| `_do_not_call_flow_name` | `opening_then_turn` |
| `_known_do_not_call_flow` | `do_not_call` |
| `_learn_do_not_call_target` | `workflow_entered` |
| `_start_do_not_call_lookup` | `opening_then_turn` |
| `_acknowledge_hold` | `hold_and_return` |
| `_end_hold` | `plain_two_turns` |
| `_hold_ack_reply` | `plain_two_turns` |
| `_hold_active` | `plain_two_turns` |
| `_answer_hearing_probe` | `hearing_probe_presence` |
| `_presence_check_only` | `hearing_probe_presence` |
| `_attention_only_turn` | `workflow_closing_ack` |
| `_attention_reaction` | `unheard_substantive` |
| `_answering_machine_prompt` | `plain_two_turns` |
| `_run_intent_tool` | `plain_two_turns` |
| `_refresh_account_amounts` | `collections_ask_amount` |
| `_verify_payment_reference` | `collections_reference` |

## Mutation map

| Method | Generated | Caught | Accepted | MISSED | Invalid |
|---|---:|---:|---:|---:|---:|
| `_handle_turn` | 495 | 457 | 38 | 0 | 0 |
| `_conversation_stage` | 7 | 4 | 0 | 3 | 0 |
| `_bare_yes_no_turn` | 26 | 11 | 0 | 15 | 0 |
| `_handle_workflow` | 349 | 158 | 0 | 191 | 0 |
| `_workflow_turn_inputs` | 7 | 6 | 0 | 1 | 0 |
| `_sync_identifier_capture` | 28 | 19 | 0 | 9 | 0 |
| `_end_identifier_capture` | 18 | 11 | 0 | 7 | 0 |
| `_start_extraction_ahead` | 20 | 10 | 0 | 10 | 0 |
| `_discard_extraction_ahead` | 17 | 10 | 0 | 7 | 0 |
| `_answer_workflow_closing_followup` | 22 | 18 | 0 | 4 | 0 |
| `_answer_closing_followup_bounded` | 31 | 20 | 0 | 11 | 0 |
| `_closing_acknowledgement` | 18 | 7 | 0 | 11 | 0 |
| `_closing_reanswer_option` | 13 | 6 | 0 | 7 | 0 |
| `_retain_completed_close` | 23 | 9 | 0 | 14 | 0 |
| `_reopen_completed_workflow` | 33 | 14 | 0 | 19 | 0 |
| `_terminal_turn_reanswerable` | 5 | 2 | 0 | 3 | 0 |
| `_record_late_workflow_correction` | 51 | 28 | 0 | 23 | 0 |
| `_handle_call_control` | 14 | 2 | 0 | 12 | 0 |
| `_handle_handoff` | 10 | 9 | 0 | 1 | 0 |
| `_close_with_flow_do_not_call` | 21 | 11 | 0 | 10 | 0 |
| `_do_not_call_flow` | 6 | 5 | 0 | 1 | 0 |
| `_do_not_call_flow_name` | 11 | 7 | 0 | 4 | 0 |
| `_known_do_not_call_flow` | 5 | 4 | 0 | 1 | 0 |
| `_learn_do_not_call_target` | 21 | 11 | 0 | 10 | 0 |
| `_start_do_not_call_lookup` | 9 | 3 | 0 | 6 | 0 |
| `_acknowledge_hold` | 18 | 13 | 0 | 5 | 0 |
| `_end_hold` | 8 | 4 | 0 | 4 | 0 |
| `_hold_ack_reply` | 22 | 9 | 0 | 13 | 0 |
| `_hold_active` | 4 | 2 | 0 | 2 | 0 |
| `_answer_hearing_probe` | 46 | 19 | 0 | 27 | 0 |
| `_presence_check_only` | 12 | 7 | 0 | 5 | 0 |
| `_attention_only_turn` | 12 | 3 | 0 | 9 | 0 |
| `_attention_reaction` | 5 | 0 | 0 | 5 | 0 |
| `_answering_machine_prompt` | 21 | 9 | 0 | 12 | 0 |
| `_run_intent_tool` | 49 | 35 | 0 | 14 | 0 |
| `_refresh_account_amounts` | 26 | 14 | 0 | 12 | 0 |
| `_verify_payment_reference` | 35 | 19 | 0 | 16 | 0 |
| **Total** | 1518 | 976 | 38 | 504 | 0 |
