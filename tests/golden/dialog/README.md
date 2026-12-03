# Whole-conversation replay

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
