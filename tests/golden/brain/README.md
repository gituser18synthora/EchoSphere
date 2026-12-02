# Turn-understanding characterization

## Step 5 extraction

The current replay boundary is `TurnUnderstanding.run` in
`voice_runtime/turn_understanding.py`, reached through the real
`ConversationBrain._handle_turn` input/port/result glue. The brain adapter
looks methods up at each call. Mutable workflow, language and clarification
state is read live; history is the same list, and writes occur in place.
The input contains only six immutable per-turn values. No clocks were added.

The corpus now contains **297 cases and 298 caller turns**, with **307 brain
tests** including the history-bound, seven counterfactual, and two API
contract tests. All original 288 recordings remain byte-identical. Step 5
adds the long-history guardrail case and eight wait-boundary cases only.
Nothing was re-recorded after item 2a (`0994d4b4`). The final recording SHA-256
is `32f0cdfa3b30775e1e1f50fb6b3f436ff9846cbabef5845c08135f5ecb782d17`;
three pre-move checks produced that same hash.

The optional `decision_wait_state` and `classifier_wait_state` inputs assign
named private brain attributes after the original awaited call returns.
Five decision cases change workflow, conversation language, detected language,
pending clarification or workflow-entry permission. Two disabled-engine cases
change workflow or clarification during classification. Every assignment's
recording differs from the same case without it, and both replays reach the
intended wait. Optional `record_say_entry` captures markers and history before
the original `_say`; ordinary cases acquire no extra observation fields.

The two new extraction contracts exercise real turns: input mutation raises
`FrozenInstanceError`, and a blocked turn clears a pre-existing merge record
before safe speech. The harness and recording are unchanged by the move.
A static comparison preserves all original conditions, 113 comment lines,
live-state access sites, side-effect order and original await sites.

`brain.py` shrinks from 11,978 to **11,735 lines** and `_handle_turn` from
1,125 to **776 lines**. The new module's **571 lines** are explicitly tracked.
Their combined size is 12,306: **328 measured API/port lines above the old
brain allowance**, as authorized by the owner for Step 5. The core Indic
literal allowance remains 1,285; tenant-literal allowances do not change.
The only edit to an existing test file is adding the new module to
`test_core_ratchet.py::SIZE_TRACKED`; existing test functions are unchanged.

### Differential replay (reviewer's tool, added by the Step 5 review)

`differential_replay.py` builds random turns from the golden cases (other words,
other pending question, other decision, state that changes during a wait) and
replays them through the harness. It is run on the commit before a move and on
the commit after it, and the two result files must be identical. A normal test
run does not collect it; its docstring has the commands. Step 5: 20,000 turns
from two seeds, `0994d4b4` against `a146dd63`, identical; fault M45 seeded into
the new code changes 38 of 1,500 results.

### Mutation gates before and after the move

The default tools now select the whole understanding module, the whole
`_BrainUnderstandingPorts` adapter and exactly the input/result glue, ending
before the unrelated `reanswer` code. File/range/marker options remain
available. All 50 handwritten IDs and descriptions are retained. M45–M49
copy one port property at `run` entry while forwarding all other reads and
writes; M50 clears markers after safe speech. All six are expressible.

| Kind | Before: caught / approved | After: caught / approved | MISSED before / after | Invalid before / after |
|---|---:|---:|---:|---:|
| bound | 3 / 0 | 3 / 0 | 0 / 0 | 0 / 0 |
| clause | 83 / 9 | 83 / 9 | 0 / 0 | 0 / 0 |
| drop-assign | 44 / 3 | 95 / 3 | 0 / 0 | 0 / 0 |
| drop-call | 24 / 0 | 32 / 0 | 0 / 0 | 0 / 0 |
| drop-delete | 1 / 0 | 1 / 0 | 0 / 0 | 0 / 0 |
| drop-return | 1 / 0 | 28 / 0 | 0 / 0 | 0 / 0 |
| flag | 5 / 0 | 8 / 0 | 0 / 0 | 0 / 0 |
| member | 22 / 10 | 22 / 10 | 0 / 0 | 0 / 0 |
| negate | 32 / 1 | 34 / 1 | 0 / 0 | 0 / 0 |
| text | 14 / 1 | 14 / 1 | 0 / 0 | 0 / 0 |
| total | 229 / 24 | 320 / 24 | 0 / 0 | 0 / 0 |

The item 2 baseline and the item 2a run have identical per-kind results.
The moved selection adds 91 generated mutations: 51 assignments (35 module,
7 port, 9 glue), 8 port call statements, 27 returns (6 module, 20 port,
1 glue), 3 flags (input freezing and the two handled results), and 2 handled
conditions (module and glue). Module assignments add 21 required dataclass
fields, 3 moved constants, 6 text aliases, a collaborator alias, a route-call
result and 3 stage-result unpacks. Clause/member/bound/text/delete totals
remain unchanged. Exactly the same 24 approved proofs are retained; one ID
changes from `clause-1634730b` to `clause-62467d4a` for its live-port spelling.

Run the current gates from the repository root in a fresh local worktree:

```bash
git worktree add --detach /tmp/brain-mut HEAD
env/bin/python tests/golden/brain/mutation_check.py /tmp/brain-mut
env/bin/python tests/golden/brain/auto_mutations.py /tmp/brain-mut
git worktree remove --force /tmp/brain-mut
```

Fast checks passed: 1,746 goldens in 18.51 seconds and 219 focused unit/ratchet
tests in 14.12 seconds. The current 307 brain tests passed in the unmodified
mutation worktree in 5.70 seconds. Both pre-move and post-move handwritten gates
caught all 50 mutations with none missed or skipped. Generation, application
and judgment code is unchanged; only target selection and mutation spelling
changed. For full-suite and fresh two-phase validation, see the Step 5 Codex
report in `docs/architecture/brain-refactor-steps.md`.

The remaining sections preserve the Step 4 characterization and review
history; their original case counts, source lines and mutation results refer
to that earlier revision.

This corpus freezes the existing `ConversationBrain._handle_turn` behavior from
`self._router.decide(...)` through `self._router.apply_entry_fallback(...)`,
inclusive. At runtime baseline `686c1989` that section is
`voice_runtime/brain.py:7500–7869`.

The Step 4 review accepted the three unreachable paths documented below and
amended the coverage gate to **every reachable branch**. Coverage alone did
not establish a sufficient characterization: the review's mutation check
found 15 changes that the original recordings missed. This revision records
the affected side effects, collaborator inputs, and turn state, and adds the
missing scenarios. Step 5 remains gated on review approval of this revision.

## Files and replay boundary

- `cases.py` generates the input table without deriving expected outcomes.
- `harness.py` replays one caller utterance through `_handle_turn` from a
  fresh, fixed starting state. One review case replays two consecutive turns
  on the same brain to characterize guardrail state reset.
- `understanding.json` contains the input rows and recorded outcomes.
- `test_understanding.py` contains one parametrized test that checks both the
  frozen inputs and the complete recorded result.
- `record.py` records the current implementation or checks it without writing.
- `mutation_check.py` changes one understanding behavior at a time in a
  separate local linked worktree and runs the frozen goldens against it.

The harness reuses `make_agentic_brain`, `_AgenticLLMStub`, and `events` from
`tests/unit/test_agentic_orchestration.py`, plus `_WorkflowStub`, `bot_replies`,
and `snapshot` from `tests/unit/test_brain_collection_policy.py`. It calls
`_handle_turn` directly; the existing frame-driven `turn` helper waits for
endpoint timers and is outside this completed-turn boundary.

The router, guardrails, identity rules, decision schema, decision engine,
classifier, deterministic-answer resolution, and understanding code are real.
The LLM returns scripted JSON and speech tokens. Workflow progression and
knowledge retrieval return local stub results. The tool boundary reuses
`FakeExecutor` from `tests/golden/harness.py`; it cannot load a database
connection. Socket connection, address resolution, and connection-loader
attempts fail the replay, including when a runtime fallback swallows the
initial exception. No MySQL, PostgreSQL, Redis, or MongoDB is needed.

Module-local wall clocks are frozen at `2026-12-01T06:30:00Z`, and local
monotonic/performance clocks return a fixed value. Brain background delays
remain pending until cleanup; scheduler yields still run. The asyncio event
loop clock is unchanged. Every task created by the brain is tracked, canceled,
and awaited before a replay exits. No case waits for elapsed wall time or uses
the `timing` marker. Measured durations and timestamps are removed recursively
from recorded semantic output.

Each outcome contains:

- Ordered events and their semantic fields for `deterministic_fast_path`,
  `decision_skipped_deterministic`, `identity_rule`, `intent_classified`,
  `hold_label_corroborated`, `hold_label_rejected`,
  `context_clarification_return_to_business`,
  `workflow_answer_needs_clarification`, and `guardrail_blocked_turn`.
- Whether the decision LLM and fallback classifier were called.
- The route, reason, action, and signal at the understanding seam, plus the
  caller turn's recorded route and signal.
- The bot's spoken text, the resolved pending-ask kind, and the tool-call count.
- An ordered trace of calls to `_start_kb_prefetch`,
  `_start_extraction_ahead`, `_start_speculative_reply`,
  `_discard_decision_prefetch`, `_say`, and
  `_snapshot_context_clarification`; guardrail `begin_turn`,
  `check_user_input`, and `redact_for_persistence`; and naturalness
  `set_turn_criticality`.
- Arguments received by the intent pipeline's `from_decision`, the goal
  session's `apply` or the collections policy's `observe_user`, and the
  brain's `_run_intent_tool`, `_handle_workflow`, and
  `_answer_context_clarification` methods, when those boundaries are reached.
- Every call to the workflow stub, reply LLM, and tool executor, including
  their arguments. These calls are ordered within each downstream list.
- State after each turn: the persisted caller turn, the retained history
  entries, `_open_turn_text`, whether `_open_turn_record` is `None`, the
  pending context clarification, and whether guardrails still block the turn.

Instance-method wrappers record inputs at entry and invoke the original
method with the original objects. The snapshots preserve the state of mutable
arguments such as history at the moment the receiver saw them. Callable
signatures normalize positional and keyword calls; dataclasses and validated
models retain their semantic fields, enums use their values, and sets are
sorted. The LLM has a stable type marker; guardrail arguments include the
rule codes and `turn_blocked` state. Unknown objects fail recording instead
of producing unstable representations. No execution frame or local variable
of `_handle_turn` is inspected. The recording format is schema version 2.

Before each replayed utterance, the harness initializes the dispatch merge
marker (`_open_turn_text` to the utterance and `_open_turn_record` to `None`).
This makes early-return cleanup observable. The two-turn case retains the
first turn's real history and guardrail engine for the second turn.

The language stamp is captured by the real `from_decision` call, after the
understanding code assigns it. A rejected hold's classification is captured
when later methods receive it. These inputs would be lost by recording only
spoken text and the final local signal. `FakeExecutor` itself does not enforce
guardrail permissions: the two-turn tool case freezes the guardrail reset in
the executor's received arguments, rather than claiming to test real tool
execution or its enforcement.

## Run and record

Run these commands from the repository root:

```bash
env/bin/python -m pytest tests/golden/brain -q
env/bin/python -m tests.golden.brain.record --check
```

To deliberately replace the recording with the current implementation:

```bash
env/bin/python -m tests.golden.brain.record
```

Review the JSON diff before accepting a new recording. An extraction should
pass the existing recording without running the write command.

## Case matrix

The corpus contains 288 cases and 289 caller turns. Each case starts with a
fresh brain; the guardrail-reset case preserves that brain across its two turns.

| Table | Construction | Cases |
|---|---|---:|
| Main matrix | 14 utterance types × 3 scripts × 4 engine profiles | 168 |
| Quoted comment wording | One named case for every quoted string listed below | 13 |
| Hold boundaries | Label evidence and trust boundaries in each script | 24 |
| Focused branches | Identifier, identity, deterministic answer, clarification, and priority cases | 23 |
| Review regressions | Failed-engine affirmation, clarification confidence, routed-workflow entry, and two-turn guardrail reset | 6 |
| Hold clauses | Independent evidence, counter-evidence, source, policy, and question boundaries | 10 |
| Clarification return clauses | Scope, action, signals, tool requests, policy, and workflow state | 11 |
| Clarification follow-up clauses | Control priorities, tool exclusions, ambiguity, and presence checks | 19 |
| Early understanding clauses | Missing context, language fallback, policy ownership, identifier precedence, and telemetry | 13 |
| Identifier rollback | Capture retained after a newly opened workflow is rewound | 1 |

The main matrix covers yes, no, short answer, identifier, question, hold,
hang-up, do-not-call, agent request, off-topic, knowledge, caller's own facts,
current date/time, and guardrail-blocked wording. Each has English, Roman
Hinglish, and Devanagari Hindi forms. Engine profiles are successful decision,
failed decision, disabled decision with fallback classifier, and a second
decision profile varying confidence and scope. Scope includes `in_scope`,
`out_of_scope`, and `injection_attempt`.

Workflow and collections-policy state vary across rows. The recorded corpus
contains 240 active-workflow and 48 inactive-workflow cases, with collections
policy present in 91 and absent in 197. Engine state is successful in 182,
failed in 48, and disabled in 58 cases. These are input states; deterministic
and platform paths can skip the configured engine entirely.

The six review cases add an `hmm` affirmation with a failed engine and no
policy; clarification returns at confidence `.84` and `.86`; labelled and
unlabelled affirmations after a workflow was routed, with no active workflow;
and a card-number guardrail block followed by a configured booking-status
tool request. The latter has two turns and checks that the previous turn's
block does not survive into the next tool request.

The second review adds 54 rows without changing any field of the original
234 inputs or outcomes. Five small case-builder modules keep the independent
hold, return, follow-up, early-understanding, and rollback witnesses readable. Optional
`policy_state` input initializes real collections-policy state. Optional
`extra_events` records additional events only for the new case requesting
them: the deterministic-answer telemetry case includes `orchestration_turn`
so a lost interpretation stamp is observable. Neither option changes the
original cases' observations, and no internal collaborator is replaced. An optional
`identifier_capture` input initializes the real capture dataclass with a fixed
start time, reproducing state that real late-transcript rollback can retain
after restoring the prior inactive workflow.

All supported pending-ask kinds are observed: `none`, `yes_no`, `choice`,
`number`, `date`, `time`, and `free_text`. The corpus also includes workflow
`hub` asks. Hold confidence inputs straddle the label threshold `.6`
(`.599`, `.601`) and trust threshold `.9` (`.899`, `.901`).

`COMMENT_UTTERANCES` preserves 13 exact quoted strings from seam comments:

| Named case suffix after `comment_` | Exact wording |
|---|---|
| `own_checkin_date` | `what is my check-in date?` |
| `current_date` | `What is today's date?` |
| `hold_false_positive_no_person` | `Koi nahi hai sir` |
| `hold_false_positive_resume` | `haan bataiye kya bol rahe ho sir` |
| `hold_checking_hindi_punctuated` | `जी, मुझे थोड़ा टाइम दीजिए, मैं देख रहा हूँ।` |
| `hold_check_vid` | `can you just give me some time so that I can check the VID?` |
| `hold_stay_on_line` | `Please stay on the line.` |
| `hold_checking_hindi` | `जी मुझे थोड़ा टाइम दीजिए मैं देख रहा हूँ` |
| `hold_payment_time` | `thoda time dijiye` |
| `hold_check_question` | `can you give me some time so that I can check?` |
| `hold_elapsed_question` | `kitna time lagega?` |
| `quoted_order_recipient` | `whom did you hand the order to?` |
| `quoted_not_understood` | `sorry, I did not understand` |

The final two are quoted bot speech; they are retained conservatively as
caller inputs in addition to the 11 quoted caller utterances.

## Reproducibility and execution time

The earlier schema-1, 228-case recording passed three identical recording
checks, its focused run in 5.75 seconds, a run without `.env` in 5.87 seconds,
and the full unit/golden suite with 9,984 passes and 4 skips. Those are
historical results for the original recording, not validation of this
expanded corpus.

Three consecutive checks of the current schema-2, 288-case recording passed
with SHA-256
`e7a5e43d53ef62f8f63b5963e5012659b69b9dc0c3adbd2fe8a05636772e31c6`.
Their command durations were 6.382, 6.252, and 6.270 seconds. The focused
288-case test passed in 4.94 seconds, below the 60-second gate, while the
independent worktree mutation checks were also running. A separate checkout
without `.env`, with six generated startup values, passed all 288 cases in
3.47 seconds (6.349 seconds including command startup). Socket access stayed
blocked by the harness.

The common fast checks passed: 1,727 goldens in 32.85 seconds and 217 focused
unit tests in 12.98 seconds. The final full-suite and mutation results below
refer to this same expanded corpus.

The required full command, `env/bin/python -m pytest tests/unit tests/golden -q`,
finished with **10,044 passed, 4 skipped, 0 failed**, and 1,060 warnings in
885.98 seconds. It ran after both mutation tools finished, included all 288
brain cases in the same process as the unit suite, and required no isolated
reruns or changes to existing test functions.

## Mutation check

The reviewer supplied 28 mutations, M01–M28. This revision keeps all 28 and
adds 16, M29–M44, on source lines the original mutations do not change:

| Mutations | Behavior under test |
|---|---|
| M29 | Blocked-turn event stage |
| M30–M32 | Deterministic-answer event resolver, signal, and value privacy |
| M33–M36 | Identity mode, explicit-question flag, resolution branch, and re-ask signal |
| M37–M40 | Clarification snapshot words, pending frame, signal, and decision metadata |
| M41–M42 | Hold trust diagnostics and confidence threshold |
| M43–M44 | Ordinary and identifier fast-path event rules |

All 44 must be caught, with no skipped mutation. A caught mutation means the
unmodified goldens pass, the mutation matches and compiles, and the goldens
then fail. The tool restores the runtime file after each attempt and on
exit. A mutation-check failure must be investigated; recordings must never
be regenerated from mutated code. The reviewer may also check mutations
outside this list.

The current harness caught **44 mutations, missed 0, and skipped 0**: all 28
reviewer mutations and all 16 additions. The unmodified 288-case baseline
passed in 7.86 seconds while the independent automatic mutation run was also
running. The tool restored its runtime target byte for byte; neither tool's
generation, application, or judgment was changed. All original 234 inputs
and outcomes are unchanged, including their existing serialized fields.

The tool's docstring gives the committed-checkout command:

```bash
git worktree add --detach /tmp/brain-mut HEAD
env/bin/python tests/golden/brain/mutation_check.py /tmp/brain-mut
git worktree remove --force /tmp/brain-mut
```

Use a fresh, unused local path. To check only selected mutations, add
`--only M20,M26` to the tool command. When validating an uncommitted harness
revision, create the linked worktree first, then copy only the owned fixture
files (`cases.py`, `harness.py`, `understanding.json`, and the five
`*_cases.py` builders added in this revision) from `tests/golden/brain/` into the matching directory
before running the tool. That copies the frozen revision into the disposable
checkout; only the tool mutates its local runtime file. No production files
or services are involved.

## Automatic mutation gate

`auto_mutations.py` derives 252 mutations from the section's AST and runs each
in a fresh pytest process in an isolated linked worktree. It is unchanged,
as is the 44-mutation handwritten tool. Use `--ids` or `--kinds` for focused
iteration; the release gate is one unfiltered run:

```bash
git worktree add --detach /tmp/brain-auto HEAD
env/bin/python tests/golden/brain/auto_mutations.py /tmp/brain-auto
git worktree remove --force /tmp/brain-auto
```

The final unfiltered run passed with no missed or invalid mutation and no
stale accepted ID:

| Kind | Caught | Accepted proofs | MISSED | Invalid |
|---|---:|---:|---:|---:|
| bound | 3 | 0 | 0 | 0 |
| clause | 83 | 9 | 0 | 0 |
| drop-assign | 44 | 3 | 0 | 0 |
| drop-call | 24 | 0 | 0 | 0 |
| drop-return | 1 | 0 | 0 | 0 |
| flag | 5 | 0 | 0 | 0 |
| member | 22 | 10 | 0 | 0 |
| negate | 32 | 1 | 0 | 0 |
| text | 14 | 1 | 0 | 0 |
| **Total** | **228** | **24** | **0** | **0** |

The official targeted iteration (`--ids` on the 11 early-section survivors)
caught nine and identified two candidates for equivalence. The subsequent
source audit disproved one candidate with a real rollback state; its new
case catches that mutation in the final unfiltered run. Compared with the
reviewer's 175-caught/77-missed baseline, the added cases catch 53 more
observable mutations, leaving the 24 explicit proofs below.

The proposed equivalent/unreachable mutations and every detailed reason are
listed by exact ID in [accepted_survivors.json](accepted_survivors.json).
The reviewer decides whether each proof is acceptable. They identify schema
normalization, an implied sibling clause, an unreachable classifier source,
a router/workflow invariant, or all later readers of a dead assignment.

The active-workflow check in identifier capture is deliberately **not** in
that list. Real `_rollback_open_turn` can restore an inactive workflow while
retaining capture created by its rewound first turn. The added rollback case
replays that state: normal code consults the decision engine, while removing
the active-workflow clause incorrectly takes identifier capture's fast path.

## Coverage and reachable branches

The revised 234-case run used Coverage.py 7.18.0 with branch measurement,
restricted here to lines 7500–7869. These coverage totals match the original
run and are independent of the review's additional mutation gate:

| Measurement | Observed |
|---|---:|
| Executable statements | 101 |
| Executed statements | 99 |
| Branch outcomes | 52 |
| Executed branch outcomes | 50 |
| Missing executable lines | 7730, 7731 |
| Missing branch outcomes | 7758 → 7783; 7863 → 7865 |

The following map relates each branch location to the input scenarios. The
prefixes refer to `cases.py` names, not to separately maintained tests. Normal
matrix rows also exercise the false outcomes of focused conditions.

| Branch location in `brain.py` | Scenario | Named case prefix or case |
|---|---|---|
| 7508 | Own-fact question overrides tenant knowledge | `comment_own_checkin_date`, `matrix_own_facts_` |
| 7522 | Current date/time overrides tenant knowledge | `comment_current_date`, `matrix_date_time_` |
| 7542 | Guardrail block and preserved call-control/handoff priority | `matrix_guardrail_`, `focused_guardrail_` |
| 7572 | Knowledge prefetch runs only for knowledge route | `matrix_knowledge_`, ordinary `matrix_` rows |
| 7576 | Completed follow-up skips extraction | `focused_completed_workflow_followup`, ordinary `matrix_` rows |
| 7590 | Platform routes bypass business understanding | `matrix_hangup_`, `matrix_dnc_`, `matrix_agent_`, `focused_sensitive_disclosure_safety` |
| 7600 | Dictated identifier or confirmation takes capture fast path | `focused_identifier_` |
| 7621 | Deterministic answer versus normal understanding | `focused_deterministic_answer_`, ordinary `matrix_` rows |
| 7642 | Existing fast path versus decision call | `focused_identity_`, `focused_identifier_`, ordinary `matrix_` rows |
| 7643 | Identifier event is emitted once; other fast paths emit here | `focused_identifier_`, `focused_identity_` |
| 7648 | Policy-free identity rule versus other fast paths | `focused_identity_`, `matrix_` policy rows |
| 7654 | Identity confirmed versus strict explicit re-ask | `focused_identity_standard_confirmation`, `focused_identity_strict_explicit_reask` |
| 7666 | Decision-derived classification versus no decision | `matrix_` decision/failed/disabled profiles |
| 7681 | Disabled-engine classifier versus failed-engine regex/policy preemption | `matrix_` failed/disabled profiles |
| 7691 | Decision signal owns meaning versus fallback signal chain | `matrix_` decision/failed/disabled profiles |
| 7704 | Uncorroborated model hold versus ordinary or lexical signal | `comment_hold_false_positive_`, `hold_label_boundary_`, `matrix_hold_` |
| 7742 | Hold evidence accepted or rejected around `.6` | `hold_label_boundary_`, `hold_classifier_boundary_` |
| 7748 | Optional decision trust around `.9`, or rejection | `hold_trust_boundary_`, `comment_hold_false_positive_no_person` |
| 7758 | Rejected hold clears its classification signal; false outcome unreachable | `comment_hold_false_positive_`, `hold_label_boundary_` |
| 7760 | Wording-only recovery eligible versus model/policy-owned meaning | `focused_failed_engine_wording_hold_recovery`, `matrix_` |
| 7776 | Explicit wait request versus ordinary time wording | `focused_failed_engine_wording_hold_recovery`, `matrix_` failed profiles |
| 7784 | Clarification abandoned for a substantive business answer | `focused_context_clarification_return_to_business`, `focused_context_clarification_retained_` |
| 7827 | Remaining clarification owns the caller's reply | `focused_context_clarification_`, ordinary `matrix_` rows |
| 7837 | In-scope decision becomes a clarification question; other scope does not | `focused_context_clarification_retained_acknowledgement`, `focused_context_clarification_retained_out_of_scope` |
| 7847 | Ambiguous workflow answer cannot advance workflow | `focused_workflow_answer_`, ordinary `matrix_` rows |
| 7863 | Ambiguous answer clears its classification signal; false outcome unreachable | `focused_workflow_answer_` |

### Why the remaining paths are unreachable

1. **Confidence-conversion exception, lines 7730–7731.** A validated
   `ConversationDecision` clamps confidence to a float in
   `shared/orchestration/decision_schema.py`. The fallback classifier clamps
   JSON confidence to a float in `HybridIntentPipeline._from_llm`; its phrase and
   regex paths also produce numeric confidence. `from_decision` preserves the
   validated numeric value. Consequently the float conversion at line 7729
   cannot raise `TypeError` or `ValueError` through these collaborators.
2. **Rejected hold without classification, arc 7758 → 7783.** Every model hold
   reaches this block with an `IntentClassification`: decision processing
   creates it at line 7676, and fallback classification returns it. Without
   either model result, the router's `hold` signal comes from the same pure
   `classify_user_signal(text)` function checked at line 7704. Such a lexical
   hold cannot enter the rejection block, whose condition requires that same
   function to disagree with `hold`. Identity-only route overrides issue
   `affirm`, not `hold`.
3. **Ambiguous workflow answer without classification, arc 7863 → 7865.** The
   ambiguity guard requires a non-null orchestrated decision, which already
   created a classification at line 7676. The intervening statement that can
   clear classification, line 7846, belongs to the clarification block that
   changes the route to `CHAT` at line 7832. That route cannot satisfy the
   ambiguity guard's required `WORKFLOW` route at line 7848.

Hitting these paths would require replacing a real internal collaborator with
one that violates its current contract, or changing runtime behavior. Neither
has been done. The Step 4 review independently checked and accepted all three
proofs above, and amended the requirement to every reachable branch. All 50
reachable outcomes are exercised. This acceptance resolves the coverage
question; it does not waive the mutation, repeatability, hermeticity, or full
test gates.

### Reproduce coverage without changing project dependencies

The optional coverage package can be installed into a disposable directory.
The repository's requirements and interpreter environment stay unchanged:

```bash
coverage_scratch=$(mktemp -d)
env/bin/python -m pip install --no-deps --target "$coverage_scratch/package" coverage==7.18.0
COVERAGE_FILE="$coverage_scratch/.coverage" PYTHONPATH="$coverage_scratch/package" \
  env/bin/python -m coverage run --branch --source=voice_runtime.brain \
  -m pytest tests/golden/brain -q
COVERAGE_FILE="$coverage_scratch/.coverage" PYTHONPATH="$coverage_scratch/package" \
  env/bin/python -m coverage json -o "$coverage_scratch/coverage.json"
env/bin/python - "$coverage_scratch/coverage.json" <<'PY'
import json
import sys

measured = json.load(open(sys.argv[1]))["files"]["voice_runtime/brain.py"]
inside = lambda line: 7500 <= line <= 7869
executed = [line for line in measured["executed_lines"] if inside(line)]
missing = [line for line in measured["missing_lines"] if inside(line)]
covered_arcs = [arc for arc in measured["executed_branches"] if inside(arc[0])]
missing_arcs = [arc for arc in measured["missing_branches"] if inside(arc[0])]
print("Statements:", len(executed), "/", len(executed) + len(missing))
print("Branch outcomes:", len(covered_arcs), "/", len(covered_arcs) + len(missing_arcs))
print("Missing lines:", missing)
print("Missing branch outcomes:", missing_arcs)
PY
rm -rf "$coverage_scratch"
```
