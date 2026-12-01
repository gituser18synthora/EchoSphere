# Turn-understanding characterization

This corpus freezes the existing `ConversationBrain._handle_turn` behavior from
`self._router.decide(...)` through `self._router.apply_entry_fallback(...)`,
inclusive. At runtime baseline `686c1989` that section is
`voice_runtime/brain.py:7500–7869`.

Step 4 is **BLOCKED as written** on its literal requirement that every branch
be exercised. The corpus exercises every reachable branch with the real
understanding collaborators. Two defensive branch outcomes and an exception
handler cannot be reached through their current contracts. The evidence and
proof are below. This does not constitute a reviewer-approved exception to the
gate, and the next extraction step must not start without a plan amendment or
another explicit reviewer disposition.

## Files and replay boundary

- `cases.py` generates the input table without deriving expected outcomes.
- `harness.py` replays exactly one caller utterance through `_handle_turn` from
  a fresh, fixed starting state.
- `understanding.json` contains the input rows and recorded outcomes.
- `test_understanding.py` contains one parametrized test that checks both the
  frozen inputs and the complete recorded result.
- `record.py` records the current implementation or checks it without writing.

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

The corpus contains 228 independent cases:

| Table | Construction | Cases |
|---|---|---:|
| Main matrix | 14 utterance types × 3 scripts × 4 engine profiles | 168 |
| Quoted comment wording | One named case for every quoted string listed below | 13 |
| Hold boundaries | Label evidence and trust boundaries in each script | 24 |
| Focused branches | Identifier, identity, deterministic answer, clarification, and priority cases | 23 |

The main matrix covers yes, no, short answer, identifier, question, hold,
hang-up, do-not-call, agent request, off-topic, knowledge, caller's own facts,
current date/time, and guardrail-blocked wording. Each has English, Roman
Hinglish, and Devanagari Hindi forms. Engine profiles are successful decision,
failed decision, disabled decision with fallback classifier, and a second
decision profile varying confidence and scope. Scope includes `in_scope`,
`out_of_scope`, and `injection_attempt`.

Workflow and collections-policy state vary across rows. The recorded corpus
contains 196 active-workflow and 32 inactive-workflow cases, with collections
policy present in 84 and absent in 144. Engine state is successful in 137,
failed in 43, and disabled in 48 cases. These are input states; deterministic
and platform paths can skip the configured engine entirely.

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

Three consecutive full recording checks produced the same SHA-256:

```text
eedaf8201f3454cb6e2ca448f3ab504c42be414a01e3c86145b5c823b830c6ca
```

Their measured command durations were 6.890, 7.365, and 6.757 seconds. The new
parametrized test passed all 228 cases in 5.75 seconds, below the 60-second
gate. A CI-like run without `.env` passed the same 228 cases in 5.87 seconds.
Common fast checks passed: 1,667 goldens in 42.48 seconds and 217 focused
unit tests in 15.97 seconds. The full unit/golden check passed 9,984 tests,
with 4 skips and 0 failures, in 1,224.35 seconds; it included all 228 new
cases. It emitted 1,060 warnings, including dependency deprecations and
unawaited Pipecat coroutine warnings in two existing playback tests. No
existing test or runtime module was changed. The Step 4 Codex report is in
`docs/architecture/brain-refactor-steps.md`.

## Coverage and the strict gate

Coverage.py 7.18.0 with branch measurement reports, for lines 7500–7869 only:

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
has been done. All 50 reachable branch outcomes are exercised; the literal
52-of-52 gate remains unmet and Step 4 remains blocked pending reviewer
disposition.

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
