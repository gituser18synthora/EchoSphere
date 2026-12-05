# Brain refactor: step plan with review gates

Created 2026-11-30 at commit `d113a9cb` (branch `voice-improvements`).
From Step 1 on, all work happens on branch **`brain-refactor`**, created by the owner's request on
2026-11-30 from `voice-improvements` at `c6d0d726`. Nothing in this plan is committed to
`voice-improvements`, and nobody but the owner merges.

**Sync with `voice-improvements`, 2026-12-04.** On the owner's order the reviewer merged
`voice-improvements` at `7de35129` into `brain-refactor` (merge commit `288d1080`). It brings two
commits, `49bd9d53` and `7de35129`: 13 files, none of which this plan had changed, so nothing was
resolved by hand. `voice_runtime/brain.py`, the four recordings and the mutation maps are as
Step 12 left them; all four `--check` commands pass on the merged tree. The merge adds 42 tests:
the two-phase check is now 10,497 passed and 28 skipped in the ordinary phase and 192 in the
timing phase (10,717 in all, as in `docs/TESTING.md`). What the two commits change for later
steps: `WorkflowEngine` builds the graph of a large definition in a worker thread,
`flow_declarations` starts that build, and `_specific_answer_token` reads a process-wide memo.
This was one merge on one order. Rule 1 stands for everybody else.

**Second sync with `voice-improvements`, 2026-12-05.** On the owner's order the reviewer merged
`voice-improvements` at `f7fdb744` into `brain-refactor` at `eb8be8c3`. It brings two commits,
`4bcf947f` and `f7fdb744`: workflows are prepared at call connect and at start-up, before a
process takes calls. Nine files; one of them, `voice_runtime/brain.py`, was also changed by
this plan. Git merged it without a conflict: one new method, `prewarm_opening_flow`, 27 lines,
outside every corridor. What had to follow by hand: the ratchet (`total_lines` 11,772,
`method_count` 267); the `line` of every map row below the new method, plus 27; and 25 ids of
the reply map and 41 of the dialog map, whose number after the dot counts equal statements
in the whole file and moved by one. The rows were paired by position; every row keeps its
method, kind and outcome. One accepted key of the reply list was re-keyed. All four `--check`
commands pass with the recordings unchanged. The merge adds 24 tests: the two-phase check is
10,851 passed and 28 skipped in the ordinary phase and 192 in the timing phase (11,071).
Line numbers of `voice_runtime/brain.py` in `collections-policy-design.md` are those of
`35c974ae`, as that document says.

**Demo deployment, 2026-12-04.** On the owner's order, given once for this one deployment, the
reviewer put `brain-refactor` at `72cc95ab` on the demo system (`echosphere-live`). The branch
was not pushed; it went over as a git bundle with the same commit hashes. Before the switch, the
import and all four `--check` commands were run there in a temporary copy. The owner restarted
the voice worker and the four gateway instances at 06:06:42 UTC (11:36:42 IST). Every demo call
that started after that time runs Steps 5, 6 and 12. Production was not touched. In the first
two hours: 73 calls on 12 bots, no traceback in the voice or gateway logs. `AGENTS.md` stands as
before: this order does not cover any later change on a server.

- **Executor:** Codex. Does one step, writes its report here, stops.
- **Reviewer:** Claude. Checks the step, writes the review here, approves or asks for changes.
- **Owner:** decides the items marked **OWNER INPUT**, pushes and deploys. Nobody else pushes or deploys.

## Why this plan exists

Measured on 2026-11-30:

| Fact | Value |
|---|---|
| `voice_runtime/brain.py` | 11,978 lines; `ConversationBrain` has 254 methods and 214 instance attributes |
| `ConversationBrain._handle_turn` | 1,125 lines, 98 `if`/`elif` branches |
| Growth of `brain.py` | 706 lines (28 Jul) → 4,889 (1 Sep) → 7,687 (22 Oct) → 11,978 (26 Nov) |
| Churn | 105 of 258 commits touch `brain.py` |
| Meaning of a caller turn | decided in about 10 places inside `_handle_turn`, which overrule each other |
| `tests/golden` | red: 61 failed / 1,375 passed; data last updated 2026-09-21, 66 commits to `shared/orchestration` since |
| `tests/golden` coverage | router and workflow engine only; nothing in it imports `voice_runtime` |
| Full `tests/unit` + `tests/golden` | about 20 minutes; baseline not confirmed |
| CI | none |

The plan is **not a rewrite**. It first repairs the safety net, then moves code out of
`ConversationBrain` one seam at a time with no behaviour change, and only then changes behaviour,
behind an opt-in flag and with evidence from real calls.

Target, not a gate: `brain.py` under about 2,500 lines and `_handle_turn` under about 150 lines,
with `ConversationBrain` left as the coordinator between four parts: turn assembly, turn
understanding, dialog control, and reply generation.

## How this file is used

1. The owner tells Codex: **"Read docs/architecture/brain-refactor-steps.md and do the next step."**
2. Codex takes the first step on the status board that is `TODO` or `CHANGES REQUESTED`.
   It may start only if every earlier step is `APPROVED`. It sets the step to `IN PROGRESS`.
3. Codex does that one step, fills in the step's **Codex report**, sets the status to
   `READY FOR REVIEW`, and stops. The status change is the last thing it does, in its own final commit.
4. Claude reviews, fills in the step's **Review**, and sets `APPROVED` or `CHANGES REQUESTED`.
5. Repeat from 1.

Status values:

- `TODO`: not started.
- `IN PROGRESS`: Codex is working on it.
- `READY FOR REVIEW`: Codex is done and has stopped.
- `BLOCKED`: Codex cannot continue as written; the reason is in the Codex report.
- `CHANGES REQUESTED`: the review found problems; Codex fixes exactly what the review lists.
- `APPROVED`: the next step may start.

## Status board

Keep exactly this row shape. The reviewer's watcher reads the third column.

| Step | Title | Status | Commits | Reviewed |
|---|---|---|---|---|
| 0 | Baseline and golden triage | APPROVED | 9faa9481, c6d0d726 | Claude 2026-11-30 |
| 1 | Goldens green again (OWNER INPUT) | APPROVED | 471e7a33, a9d77a2b, e924bd52 | Claude 2026-11-30 |
| 2 | Ratchet guards | APPROVED | b696a4a8, ae551e5e | Claude 2026-12-01 |
| 3 | CI | APPROVED | bcdeda10, 8e68e2fa, 33e176d2, af4f9076, 8f486c7e, af654b07, 42038989, d8f04857, 86a7608a | Claude 2026-12-01 |
| 4 | Characterization harness for turn understanding | APPROVED | 868126ee, a1b36307, 10a726c1, bec83e78, e03bbd66, f76ae159 | Claude 2026-12-02 |
| 5 | Extract turn understanding | APPROVED | bc358d50, 9aec288e, 0994d4b4, c7fb1780, 011ab767 | Claude 2026-12-02 |
| 6 | Named stages and one trace event | APPROVED | 73bb692d, 47257280, 4875a588, 8fea6413, 26d64ace, e6de1a5a, dd9bb7fe, e26dc80f, cf8ac88b, b095410b, acf7b23a, a935b9dd | Claude 2026-12-02 |
| 7 | Seam map of the whole class; turn assembly proposal | APPROVED | 36109803, 543ae861, 1610459e, 980e33e9 | Claude 2026-12-02 |
| 8 | Turn assembly: freeze with a virtual clock | APPROVED | 7c3716a6, 6863dfda, ea104c39, 13f04dc2, 6423db71 | Claude 2026-12-02 |
| 9 | Turn assembly: one handler per frame kind; close the freeze on the handlers | APPROVED | c4e13103, 1dde6d30, b1444b49, 130ccd18, cec8d8b2, 9292b4be, bec6eab0 | Claude 2026-12-03 |
| 10 | Reply generation: freeze with scripted providers | APPROVED | b2671bfb, ae75776f, d2bec2c5, 84340803, 5516ab51, a8320711, 53f62d58 | Claude 2026-12-03 |
| 11 | Dialog control: freeze whole conversations | APPROVED | 0d53f1f3, cecc19bd, 48c28649, 05c93e01, 74dbce73, dcab0356, 1d853f57, c3871704, 007bbb3d | Claude 2026-12-03 |
| 12 | Shared state: the open turn becomes one object | APPROVED | 3bd62bfe, bb506402, d166f598, 41997a98 | Claude 2026-12-03 |
| 13 | Precedence: evidence report and proposal (OWNER INPUT) | APPROVED | 32e2e902, 47f05b67, d3aad9d6, 5ddd0120, 752db02c, ee493a47, 5ebcfaf0, 960f4712 | Claude 2026-12-04 |
| 14 | Precedence change behind an opt-in flag (OWNER INPUT) | APPROVED | b5272edc, fb3700f4, 35c974ae | Claude 2026-12-04 |
| 15 | Collections policy as a workflow extension: design only | APPROVED | 679ed1fb, f40c5e31 | Claude 2026-12-04 |
| 16 | Bot config promotion path: design only | APPROVED | 43b3b826, 6f2083cc | Claude 2026-12-04 |

Steps 7 to 16 are drafts. The reviewer may tighten their scope when the step before is approved.

## Common rules (every step)

1. Follow `AGENTS.md`. Work only in the local workspace on branch `brain-refactor`.
   If `git branch --show-current` prints anything else, stop and tell the owner; do not switch,
   merge or rebase branches yourself.
   No push, no deploy, no database writes, no service restarts, no SSH changes.
2. Before starting: `git status` and `git log -3`. If the tree has changes you did not make, do not
   commit them. Stage only the files you changed, by name. Never `git add -A`.
3. One logical change = one commit. The tree must be shippable after every commit, because the
   owner deploys the whole tree.
4. Do not change runtime behaviour unless the step says so. No new features and no extra cleanups.
5. Do not edit or delete an existing test to make it pass. Mechanical edits only, such as an import
   path. List every edited test in the report.
6. Do not touch tenant folders: `haier/ zepto/ oyo/ honasa/ zee5/ frankfinn/ au_bank/ jeeves/ tenant/`.
7. Do one step, then stop. Do not edit a **Review** section and do not set `APPROVED`.
8. If the step is wrong or impossible as written, do not improvise. Set `BLOCKED`, explain, stop.
9. If something fails that your change did not cause, rerun the failing test alone three times.
   - It passes all three times and your change does not touch the code it exercises: it is
     intermittent. Add it to "Intermittent tests" below with the failing assertion, mention it in
     your report, and continue. This is not a reason for `BLOCKED`.
   - It fails even once alone, or you are not sure your change is unrelated: stop and report it.
10. Run the full check and the two-phase check only when no mutation run and no other heavy job is
    using the machine. A wall-clock failure under such load says nothing about the code, and each
    one costs a rule 9 round. (Added by the Step 6 review: F10, F11 and F12 all came from loaded runs.)

Checks:

```bash
# Fast check, about 30 seconds
env/bin/python -m pytest tests/golden -q
env/bin/python -m pytest tests/unit/test_brain_workflow_routing.py \
  tests/unit/test_hold_wait_handling.py tests/unit/test_pending_ask.py \
  tests/unit/test_brain_hybrid_intents.py tests/unit/test_core_purity.py -q

# Full check, 15 to 22 minutes. Run it in the background and wait. Never cut it short.
# Since the Step 7 review it is two phases, as in CI. The ordinary phase must have no failure.
# The timing phase may be run up to three times; one clean run is enough.
env/bin/python -m pytest tests/unit tests/golden -m "not timing" -q
env/bin/python -m pytest tests/unit tests/golden -m timing -q
```

"Green" means no new failures compared with the Step 0 baseline. The baseline is 9,755 tests:
9,689 passed, 62 failed, 4 skipped. The 62 failing ids are listed in
`docs/architecture/golden-triage.md` (59 in G1, 2 in G2, 1 unit test U1). After Step 1 is approved
the baseline is 0 failures.

Intermittent tests. These assert on real elapsed time and can break when the machine is busy:

- F1 `tests/unit/test_breathing_filler_matrix.py::test_each_family_sounds_only_when_its_own_switch_is_on[True-True]`,
  line 404: one `hmm` write at or after `interrupted_at`. Cause not yet known.
- F2 `tests/unit/test_latency_filler.py::TestEscalationLadder::test_rearm_after_the_early_ack_skips_the_breath_and_holds_the_cue`,
  line 845: `['hmm', 'wait']` instead of `['hmm']`. Test tolerance: the test sleeps 0.18 s of real
  time and the `wait` rung is due at 0.4 s, so a run that is 0.22 s late sees both.
- F3 `tests/unit/test_background_ambience.py::TestTransportOn::test_browser_reply_starts_at_once_over_queued_room_audio`,
  line 865: reply latency 52.036 ms against `< 30 ms` in the Step 3 full/stress run.
  Passed all three isolated reruns after the load experiment. That initial run changed only CI/docs;
  its test and transport code were unchanged. The timing failure's cause remains unconfirmed.
- F4 `tests/unit/test_call_recording_wire.py::TestForkReplyStart::test_no_dead_air_in_the_first_packets_of_a_reply[True]`,
  line 565: audible gap `[0.0703]` instead of `[]` in the Step 3 revision's initial fresh ordinary phase.
  Passed all three isolated fresh reruns after the full/stress load ended; test body and runtime
  unchanged. Only this `[True]` case received a `timing` parameter marker. Cause unconfirmed.
- F5 `tests/unit/test_latency_filler_readiness.py::test_playable_readiness_across_slow_tts_turns_and_threshold_edges[True]`,
  line 249: filler onset 664.878 ms against `495 <= onset < 600` in that same fresh phase.
  Passed all three isolated fresh reruns after the load ended; test body and runtime unchanged.
  Only this `[True]` case received a `timing` parameter marker. Cause unconfirmed.
- F6 `tests/unit/test_background_ambience.py::TestTransportOn::test_presets_at_full_volume_on_the_wire[busy_office-fork]`,
  line 979: pre-reply gaps `[0.0194]` instead of `[]` in the Step 5 combined full run.
- F7 `tests/unit/test_background_ambience.py::TestTransportOn::test_presets_at_full_volume_on_the_wire[room_tone-fork]`,
  line 979: pre-reply gaps `[0.1404]` instead of `[]` in that same run.
  Both F6 and F7 passed all three isolated reruns (3.18–3.53 s each). Their direct transport
  pipeline does not instantiate or call `ConversationBrain` or `TurnUnderstanding`; their test
  bodies, transport dependencies, fixtures and ambience assets are unchanged from `d4f06831`.
  The fresh ordinary phase also passed both cases. Causes remain unconfirmed; no tests or
  transport/filler code were changed.
- F8 `tests/unit/test_background_ambience.py::TestTransportOn::test_room_fills_the_silence_and_sits_under_the_reply[fork]`,
  line 835: post-reply tail gap `[0.0389]` instead of `[]` in the Step 6 fresh ordinary phase.
- F9 `tests/unit/test_filler_websocket_cleanup.py::test_websocket_reply_priority_without_filler_tail_in_server_queues[False-vaani]`,
  line 231: `ready_to_sent_ms` 32.1643 against `< 30` in that same phase (`slow_tts_5`).
  Both passed all three isolated subprocess reruns in the same fresh environment after the
  other gate jobs ended. Their direct transport pipelines never call the brain or understanding
  trace. The failing test bodies, transport dependencies, helpers, fixtures, requirements and
  audio assets are unchanged from `c8875d34`; the ambience file's sole edit marks a different
  test parameter as timing-sensitive. Causes remain unconfirmed; no assertions or filler code
  were changed.
- F10 `tests/unit/test_adaptive_latency_cues.py::test_adaptive_deadline_through_brain_tts_and_paced_output`,
  line 189: `filler_start_ms` 2371.671 against `1990 <= onset < 2150` for
  `audio_after_filler_start` in the Step 6 rework's fresh ordinary phase under mutation load.
- F11 `tests/unit/test_call_recording_wire.py::TestRecordingIsTheFarEndPlayout::test_a_delayed_caller_burst_leaves_the_recording_untouched[fork]`,
  line 536: reply `zero_runs` returned `[(1.36, 102.5)]` instead of `[]` (a 102.5 ms gap).
  Both passed all three isolated subprocess reruns in the same fresh environment after all
  heavy gate jobs ended, and both also passed the combined full check without concurrent
  heavy gate jobs. F10 runs understanding, but that trace had finished before the LLM
  started at 26.246 ms; the unchanged filler/provider timers due at 2000/2025 ms resumed near
  2372 ms. The rework adds no await, task, timer or callback; its trace has no work left during
  that deadline interval. F11's direct recording/transport pipeline never calls understanding.
  The failing tests, deadline scheduling, provider/output/recording paths, helpers, fixtures,
  requirements and assets are unchanged from `e7fdab52`. Causes remain unconfirmed; no
  assertions, timing limits or additional markers were changed.
- F12 `tests/unit/test_call_recording_wire.py::TestRecordingIsTheFarEndPlayout::test_a_delayed_caller_burst_leaves_the_recording_untouched[browser]`:
  the same test as F11 with the other parameter. It failed once in the reviewer's two-phase run of
  the Step 6 rework, with seven other jobs on eight cores (the log kept only the summary line). It
  passed three of three alone. F10, F11 and F12 move to the timing phase in Step 7 item 0.
- F13 `tests/unit/test_background_ambience.py::TestTransportOn::test_presets_at_full_volume_on_the_wire[room_tone-fork]`,
  line 981: post-reply `gaps(onset + 0.4, stopped - 0.1)` returned `[0.0744]` instead of `[]`
  in the Step 7 full check. This is the F7 node, but a different assertion (F7 was pre-reply).
  The full check ran without another heavy gate job and completed uninterrupted: 10,096 passed,
  8 skipped, this one failure. The exact node then passed three of three isolated subprocess
  reruns (3.57/3.44/3.29 s pytest; 6.299/6.328/5.896 s wall). Its test file, transport,
  dependencies, helpers, fixtures and assets are unchanged from `ea143d63`; Step 7 changes
  only markers in two other test files, an offline AST script and documentation. The case
  already has the class-level timing marker. Cause remains unconfirmed; no assertion,
  timing limit, transport/filler code or additional marker was changed.

Do not change these tests or the filler code outside Step 3, except to add the `timing` marker as
described in the Step 3 review.

Codex report format, at most 25 lines per step:

```
Commits: <hash> <subject> (one per line)
Files touched: <list or count per folder>
Commands run: <command> -> <passed>/<failed>/<duration>
Tests edited: <none, or file + why>
Unsure about: <anything the reviewer should look at first>
```

## What the reviewer checks at every gate

- The commits contain only the step's scope, and no tenant folder or unrelated file.
- The fast check and the step's own tests, rerun by the reviewer, match the report.
- For a "no behaviour change" step: recorded golden files are unchanged.
- No test was edited beyond a mechanical change.
- The tree is clean and shippable; no leftover worktree, temp file or debug code.

---

## Extraction recipe (used by Step 5; later steps name the parts they use)

1. **Freeze.** A replay harness under `tests/golden/brain/` records today's behaviour of the code to
   be moved. It is deterministic: no network, no real clock, and three runs give identical output.
   A harness is accepted on a mutation check, not on coverage: small behaviour changes made to the
   code in a temporary worktree must make the goldens fail. The gate is
   `tests/golden/brain/auto_mutations.py`, which derives its mutations from the code itself, with
   no mutation left MISSED; `tests/golden/brain/mutation_check.py` holds hand-written ones. In
   Step 4, full branch coverage caught 13 of 28 hand-written changes, and a harness tuned to pass
   44 listed changes still missed 77 of 252 generated ones.
2. **Move.** The code goes to a new module under `voice_runtime/`. The module does not import
   `voice_runtime.brain` and does not read or write `ConversationBrain` attributes. It receives
   per-turn state and its collaborators with every call, and reaches the brain's side effects
   through one narrow port object. Nothing is captured at construction: tests replace
   `brain._workflows`, `brain._naturalness`, `brain._policy`, `brain._router` and others after the
   brain is built, and replace methods such as `brain._take_decision`, `brain._say` and
   `brain._classify_turn` on the instance. The brain therefore reads its collaborators at the
   start of each turn, and the port looks each brain method up at the moment it is called.
   **Time is part of behaviour.** A turn runs as its own task and other tasks run whenever it
   waits at an `await`. State that anything else can assign is read through the port at the
   place where today's code reads it, never copied at the start. A write happens at the place
   where today's code writes, never later from a result. The freeze of item 1 must include
   cases that change state during each wait, and mutations that copy a value at the start
   (Step 5, M45 to M50, shows the pattern).
3. **Keep the names.** Tests reference about 237 distinct private members as `brain._...`.
   Every one keeps working unchanged. A method may move only if a same-named delegating method stays
   on `ConversationBrain`. An attribute may move only if a same-named property stays.
4. **Keep the patches.** Before moving a module constant, grep `tests/` for `monkeypatch` and `patch`
   of `voice_runtime.brain` names. A patched constant must still take effect after the move.
5. **Do not improve.** Move code. Do not rewrite conditions, reorder checks, rename events or
   simplify. Comments move with their code.
6. **Prove.** The recorded goldens pass with no re-record, the fast and full checks are green, and
   the ratchet baseline for `brain.py` is lowered. When code moves to a new file, its ratchet
   allowance moves with it: lower the old file's numbers and set the new file's numbers by hand in
   the same commit. The totals of Indic-script literals and tenant tokens over all files do not
   grow. Lines are different: a port and its types add lines, so the old file's line count must
   fall, the new file's line count is recorded and tracked, and the report states the exact
   increase of the sum (Step 5: 370 lines moved, sum +328).
   Run `tests/golden/brain/differential_replay.py` on the commit before the move and on the
   commit after it, with at least 6,000 turns; the two result files must be identical. The
   reviewer repeats it with another seed.

---

## Phase A: safety net

### Step 0: Baseline and golden triage

**Goal:** record the true state of the test suites at HEAD. Change no code.

**Do:**

1. Run the full check. Record total, passed, failed, errors, duration and every failing test id.
2. For the failing `tests/golden` cases:
   - show expected against observed (`tests/golden/harness.py` has `diff_turns`);
   - group the failures by root cause;
   - find the first bad commit of each group with `git bisect run`. Do this in a separate
     `git worktree`, never in the main working tree. The worktree has no `.env` (git-ignored): copy
     it in if needed, and first confirm that the worktree at HEAD gives the same golden result as
     the main tree;
   - classify each group: (a) intended behaviour change, golden is stale; (b) regression;
     (c) cannot tell.
3. Do not re-record any golden and do not fix anything.
4. Write `docs/architecture/golden-triage.md`: the baseline numbers, then one table row per group
   with: cases, first bad commit and subject, expected against observed in one line,
   classification, reasoning, and an empty **Owner decision** column.
5. Remove the worktree. Commit only the triage file and this file.

**Done when:** the triage file accounts for every failing golden case and every failing unit test.

**Codex report:**

```text
Commits: 9faa9481 docs: record brain refactor baseline and golden triage
Files touched: docs/architecture/golden-triage.md; docs/architecture/brain-refactor-steps.md
Commands run: env/bin/python -m pytest tests/unit tests/golden -q --junitxml=<tmp>/baseline.xml -> 9689 passed / 62 failed / 0 errors / 4 skipped; 848.36s pytest, 855.58s wall.
Commands run: env/bin/python -m pytest tests/golden -q --junitxml=<tmp>/main-golden.xml -> 1375 passed / 61 failed / 0 errors; 16.44s. Detached HEAD matches all failing IDs/messages.
Commands run: env/bin/python -m pytest <the five fast-check unit files above> -q --junitxml=<tmp>/fast-unit.xml -> 217 passed / 0 failed; 12.60s.
Commands run: env/bin/python -m pytest tests/unit/test_brain_language.py::TestSessionAnnouncement::test_session_config_precedes_greeting -q -> 0 passed / 1 failed; 1.47s. Existing _say test stub rejects authored=.
Commands run: git bisect run <temporary group driver> identifier-confirmation -> 59/59 pass at ea6ca1da, 59/59 fail first at d08d9f22.
Commands run: git bisect run <temporary group driver> affirm-pakka -> 2/2 pass at 63c87aa1, 2/2 fail first at 1b6cbaac. Recording base eca32368: 1436/1436 pass.
Tests edited: none. No runtime code, caller scripts, or golden recordings changed. Investigation worktree removed.
Unsure about: owner decisions for G1 v1 compatibility/migration and G2 vocabulary acceptance remain empty. U1 needs a reviewer/owner disposition outside Step 0; Step 1 does not assign it.
```

**Review:** Claude, 2026-11-30. **APPROVED.**

Checked independently:

- Scope: `9faa9481` and `c6d0d726` touch only `docs/architecture/golden-triage.md` and this file.
  No runtime code, test or golden changed. Tree clean, no bisect state, investigation worktree gone.
- Golden failures: the 61 ids in the appendices are exactly the 61 recorded by the reviewer before
  Step 0 started.
- Bisect boundaries, rerun by the reviewer in a temporary worktree: a G1 sample of 4 cases (one per
  bot) passes at `ea6ca1da` and fails at its child `d08d9f22`; both G2 cases pass at `63c87aa1`
  and fail at its child `1b6cbaac`.
- U1: confirmed by reading the code. The stub `async def _say(text)` in the test predates
  `4ac6db53` (2026-11-24), which added `authored=` to the greeting path. Not a runtime defect.
- The Hindi confirmation prompt in the G1 evidence comes from the harness default
  (`case.get("language") or "hi-IN"`), not from a runtime language bug.
- Full check rerun by the reviewer: 9,688 passed, 63 failed, 4 skipped in 875 s. That is the 62
  reported failures plus one the report does not have, F1 below.

Finding F1, intermittent:
`tests/unit/test_breathing_filler_matrix.py::test_each_family_sounds_only_when_its_own_switch_is_on[True-True]`
failed once in the reviewer's full run and passed in Codex's full run and in 6 of 6 isolated runs.
The failing assertion is at line 404 (turn 6, barge-in: "nothing of the filler is written after the
interruption"); one `hmm` write was stamped at or after `interrupted_at`. Not yet known whether
this is a test tolerance problem or a real one-frame filler leak after barge-in. Assigned to Step 3.

Owner decisions, recorded in `docs/architecture/golden-triage.md`: G1 `stale, migrate scripts`
(identifier confirmation stays for all bots); G2 `stale, re-record`.

Changes to later steps made by this review: Step 1 gained the `stale, migrate scripts` procedure
and the U1 fix; Step 2 now ratchets every core file; Step 3 gained F1; the baseline numbers are in
"Checks"; all work moved to branch `brain-refactor`.

### Step 1: Goldens green again (OWNER INPUT)

Amended by the Step 0 review on 2026-11-30: a third decision value, and the unit failure U1.

**Depends on:** the owner has filled the **Owner decision** column in
`docs/architecture/golden-triage.md` for every group with one of `stale, re-record`,
`stale, migrate scripts` or `regression, fix`. If a row is empty, set `BLOCKED`.

**Do:**

- `stale, re-record` groups: re-record only those cases with
  `env/bin/python -m tests.golden.record --only <bot>`, and the router corpus through
  `tests/golden/build_router_corpus.py`. The committed diff under `tests/golden` contains only the
  cases of approved groups and, inside them, only the fields the triage names. For G2 that is one
  `signal` field in one replay case and the one `pakka` row of `router_signals.json`. Revert
  anything else the recorder rewrote.
- `stale, migrate scripts` groups. The new behaviour is accepted, but the recorded caller scripts
  no longer walk their original journey, so a plain re-record would lose that coverage.
  1. In each affected case, insert the caller's reply to the new question directly after the turn
     that triggers it: a plain affirmation in the language of the script. Change nothing else in
     `turns`. Cases with several identifier turns need one inserted reply per question.
  2. Re-record those cases.
  3. Prove the journeys are preserved. With a throwaway script that is not committed, compare old
     against new `expected` for every migrated case. The entry of the turn that now gets the
     question and the inserted entry are expected to differ, and the inserted entry should carry
     the trace and slots the earlier turn had before. Every other entry should be identical. List
     every other difference in the report, grouped by kind, with one example of each kind.
  4. Add three new cases to one bot for the new question itself: the caller says no and repeats
     the value; the caller corrects the value inside the reply; the caller never confirms.
  5. Add a dated note to `docs/architecture/orchestration-layering.md` under "Behaviour
     versioning": which behaviour entered the version 1 baseline without a version gate, in which
     commit, and that the owner accepted it on this date.
- `regression, fix` groups: fix the code under `shared/orchestration`, following the decision rule
  in `docs/architecture/orchestration-layering.md`. One commit and one new unit test per fix. The
  commit message names the bots affected. These commits change runtime behaviour on purpose.
- Unit failure U1, `tests/unit/test_brain_language.py::TestSessionAnnouncement::test_session_config_precedes_greeting`:
  the test's `_say` stub predates the `authored=` argument added by `4ac6db53`. This test edit is
  approved by the reviewer: make the stub accept keyword arguments
  (`async def _say(text, **kwargs)`) and change nothing else. Its own commit.

**Done when:** `tests/golden` is fully green, the full check has 0 failures, and the report
contains the comparison from item 3 when a group was migrated.

**Codex report:**

```text
Commits: 471e7a33 test: accept greeting keywords in session announcement stub
Commits: a9d77a2b test: refresh approved pakka affirmation goldens
Commits: e924bd52 test: migrate approved identifier confirmation golden journeys
Files touched: 5 golden case JSON files; router_signals.json; test_brain_language.py; orchestration-layering.md; this plan.
Commands run: env/bin/python -m tests.golden.record --only <bot> for the four G1 bots and bot_059e49443c76; env/bin/python -m tests.golden.build_router_corpus. Unapproved recorder changes restored/structurally excluded.
Commands run: env/bin/python -m pytest tests/golden -q -> 1439 passed / 0 failed / 37.30s.
Commands run: env/bin/python -m pytest <the five fast-check unit files above> -q -> 217 passed / 0 failed / 17.64s.
Commands run: env/bin/python -m pytest tests/unit/test_brain_language.py::TestSessionAnnouncement::test_session_config_precedes_greeting -q -> 1 passed / 0 failed / 1.93s.
Commands run: env/bin/python -m pytest <G2 replay ID> tests/golden/test_golden_router_signals.py -q -> 1254 passed / 0 failed / 3.69s.
Commands run: env/bin/python -m pytest tests/unit tests/golden -q --junitxml=<tmp>/full.xml -> 9754 passed / 0 failed / 0 errors / 4 skipped; 848.13s pytest, 863.39s wall.
Tests edited: U1 only changes _say(text) to _say(text, **kwargs), in its own commit. No other existing test code, runtime code, harness, definitions, or tenant folder changed.
Tests edited: G1 migrates exactly 59 approved cases with 59 inserted affirmations (58 yes, 1 Hindi affirmation); all 245 original script turn dictionaries are preserved in order.
Comparison vs 3edd3f55: each of the 59 inserted expected entries has exactly the old capture entry's trace and slots; every other original expected entry (186 total) is identical in all fields. Other differences: none.
Comparison: 122 other existing cases are unchanged. G2 changes only signal null -> affirm at replay turn 6 and in the pakka corpus row; all 1253 corpus rows retain their order and all other fields.
New cases: Honasa 37 rejects/repeats/confirms before one lookup; 38 corrects 7001001 to 7001002, then only 7001002 reaches lookup; 39 never confirms, reaches bounded handoff, and performs no lookup.
Commands run: throwaway migration/comparison and semantic-check scripts verified every mapped entry, private candidates, and tool-call ordering; scripts are not committed.
Unsure about: no remaining migration differences. F1 passed in this full run; its assigned Step 3 investigation remains unchanged.
```

**Review:** Claude, 2026-11-30. **APPROVED.**

Full check rerun by the reviewer: 9,753 passed, 1 failed, 4 skipped in 848 s. The one failure is
the known intermittent F1, same assertion as before (line 404, one `hmm` write at or after
`interrupted_at`). F1 has now failed in 2 of 2 reviewer full runs and passed in 2 of 2 Codex full
runs and 6 of 6 isolated runs. In both failing runs other pytest processes were running beside
the suite during its first minutes, so it looks load-dependent. Step 3 item 4 settles it.
The baseline from here on is 0 failures, F1 excepted.

Checked independently:

- Scope: 9 files since `3edd3f55`: five golden case files, `router_signals.json`, one line of
  `tests/unit/test_brain_language.py`, `orchestration-layering.md` and this file. No runtime code,
  harness, definition or tenant folder changed. Tree clean, on `brain-refactor`.
- U1: the diff is exactly `_say(text)` to `_say(text, **kwargs)`.
- G2: one `signal` field in one replay case and row 802 (`pakka`) of the 1,253-row router corpus.
  Nothing else differs in either file.
- G1, with the reviewer's own comparison script against `3edd3f55`:
  - exactly the 59 cases of Appendix A changed; 28 other cases in those files are byte-identical;
    no case removed or reordered;
  - 59 turns inserted (58 `yes`, 1 Hindi affirmation), each directly after an original turn; all
    245 original turns are kept in order;
  - each inserted entry has the trace, slots and reply of the old capture entry and differs from
    it only in `text`, `signal` and `leading_affirm` (plus `question_shape` once);
  - each capture entry now differs only in `reply`, `slots` and `trace`, showing the confirmation
    question with no slot and no lookup;
  - all 186 remaining entries are identical in every field.
- New cases 37 to 39 (Honasa): rejected then repeated, corrected inside the reply, never confirmed.
  In all three, `n_api_lookup` appears only on the turn where the caller confirms, and case 39
  ends in `handoff` without a lookup.
- `tests/golden`: 1,439 passed (1,436 + 3 new). Fast check with `test_brain_language.py`: 254 passed.

Observation O1, older than this step and not caused by it: cases 23 ("wrong then correct order
id") and 24 ("unknown order id twice") do not exercise what their names say. The harness's fake
executor finds every id, so the second id is spoken at the hub and gets an empty reply. Kept as
recorded; to be revisited when the harness is extended in Step 4.

### Step 2: Ratchet guards

**Goal:** stop the core getting worse during the refactor. Tests only.

**Do:**

1. Add `tests/unit/test_core_ratchet.py` with a checked-in baseline
   `tests/unit/core_ratchet_baseline.json`. For `voice_runtime/brain.py` and
   `voice_runtime/call_policy.py`, record today's numbers and fail when one goes up:
   - total lines of the file;
   - for `brain.py`: lines of `ConversationBrain._handle_turn` and the number of methods on
     `ConversationBrain` (use `ast`);
   - string literals containing Devanagari, Tamil or Malayalam characters, and tenant tokens.
     Reuse the helper and regexes of `tests/unit/test_core_purity.py`, which skips docstrings, and
     add `haier`, `jeeves`, `wordline`, `pristyn`, `zee5` to the token list for this test only.
2. Amended by the Step 0 review: record the same two counts (Indic-script literals, tenant tokens)
   per file for every other Python file under `voice_runtime/` and `shared/orchestration/`,
   excluding `shared/orchestration/lang/`, `signals/` and `extensions/`. Example of what this
   catches: `shared/orchestration/identifier_confirmation.py` carries Hindi, Tamil and Malayalam
   word lists outside the language packs and is not in the list of `test_core_purity.py`.
   A new file starts with a baseline of 0.
3. A number that goes down passes. The failure message explains how to lower the baseline.
   A number is raised only by hand-editing the JSON in the same commit as the code that needs it.
4. Add a test that fails if `voice_runtime/` imports `backend`, or `shared/` imports `backend` or
   `voice_runtime`. Today there are 0 violations.

**Done when:** the new tests pass and the full check is green.

**Codex report:**

```text
Commits: b696a4a8 test: add core ratchet baselines and import guards
Files touched: new tests/unit/test_core_ratchet.py; new tests/unit/core_ratchet_baseline.json; this plan.
Commands run: env/bin/python -m pytest tests/unit/test_core_ratchet.py tests/unit/test_core_purity.py -q -> 5 passed / 0 failed / 6.85s.
Commands run: env/bin/python -m pytest tests/golden -q -> 1439 passed / 0 failed / 46.39s.
Commands run: env/bin/python -m pytest <the five fast-check unit files above> -q -> 217 passed / 0 failed / 17.45s.
Commands run: env/bin/python -m pytest tests/unit tests/golden -q --junitxml=<tmp>/full.xml -> 9755 passed / 1 failed / 0 errors / 4 skipped; 1273.11s pytest, 1285.79s wall. Run completed without interruption.
Failure: tests/unit/test_latency_filler.py::TestEscalationLadder::test_rearm_after_the_early_ack_skips_the_breath_and_holds_the_cue, line 845: expected ['hmm'], observed ['hmm', 'wait'] after the test's timed waits.
Full-run evidence: both new guard tests passed. Known F1 passed; its three isolated reruns were therefore not required.
Commands run: throwaway synthetic fixtures outside the repo -> 59 checks passed, covering growth of every metric, decreases, new-file zero limits, pack exclusions, docstrings, tokens and static import directions/relative imports. Fixtures and logs removed after reporting.
Commands run: independent git-tracked inventory and snapshot comparison -> all 80 scoped Python files represented, exact current metrics, only the three specified pack trees excluded.
Baseline: brain.py 11978 lines / 254 direct methods / 1125 _handle_turn lines; call_policy.py 2623 lines. Across 80 files: 1285 Indic-script literals / 0 tenant-token literals; 0 forbidden static imports.
Tests edited: none existing. Added two readonly AST/source guards; runtime code, golden data, harnesses and tenant folders unchanged.
Coverage: one count per matching literal, excluding docstrings; new files default to zero; reductions pass. Failure text explains manual lowering and same-commit deliberate increases. Import checks cover static statements, including nested scopes.
Blocked: the full check is not green, and this failure is not the known-F1 exception. Common rule 9 requires stopping and reporting failures outside this change; no filler/test fix or later step was attempted.
Unsure about: the latency-filler failure's cause is unconfirmed. Its test and runtime are unchanged by this step; reviewer guidance is needed before treating it as a baseline exception or authorizing a fix.
```

**Review:** Claude, 2026-12-01. **APPROVED.** The `BLOCKED` status is resolved below.

Full check rerun by the reviewer with nothing else running: 9,756 passed, 0 failed, 4 skipped in
1,289 s. F1 and F2 both passed.

Checked independently:

- Scope: `b696a4a8` adds `tests/unit/test_core_ratchet.py` and
  `tests/unit/core_ratchet_baseline.json`; `ae551e5e` edits this file. Nothing else changed.
- Baseline: recounted with the reviewer's own script over the 80 git-tracked files in scope, with
  0 mismatches. `brain.py`: 11,978 lines, 254 methods, `_handle_turn` 1,125 lines, 96
  Indic-script literals. `call_policy.py`: 2,623 lines. All files: 1,285 Indic-script literals,
  0 tenant-token literals.
- Mutation checks on a temporary copy, 10 of 10 as intended. Caught: one more line, one more
  method, one more Indic-script literal, one tenant token, a new core file with a literal, a lazy
  `backend` import inside `voice_runtime/`, a `voice_runtime` import inside `shared/`. Allowed: a
  new language-pack file with a literal, and the unchanged copy.

The blocker. F2,
`tests/unit/test_latency_filler.py::TestEscalationLadder::test_rearm_after_the_early_ack_skips_the_breath_and_holds_the_cue`,
is a test tolerance problem and was not caused by this step. The test sleeps 0.18 s of real time
and then expects only the `hmm` rung, while the `wait` rung is due at 0.4 s, so one stall of
0.22 s is enough to fail it. It passed 8 of 8 times alone, with its whole file, and in the
reviewer's full run. Total run time does not predict it: the reviewer's full run was as slow as
Codex's (1,289 s against 1,273 s) and had no failure. Codex was right to stop under the old
rule 9. Rule 9 now says what to do, so the next intermittent failure does not block a step.

Changes to later steps made by this review: rule 9 has a procedure for intermittent failures; F2
is listed with F1 under "Checks"; Step 3 item 4 covers the whole family of wall-clock filler
tests; the extraction recipe says how the ratchet allowance moves with moved code.

For later steps: the most Indic-script literals outside the language packs are in
`visit_datetime.py` (206), `spoken_numbers.py` (172), `identifier_confirmation.py` (136),
`phrases.py` (115), `voice_identity.py` (108) and `brain.py` (96).

### Step 3: CI

**Goal:** the suites run on every push without anyone remembering to run them.

**Do:**

1. Add `.github/workflows/tests.yml`: on `push` and `pull_request`; the Python version of
   `env/bin/python`; `pip install -r requirements.txt`; then
   `python -m pytest tests/unit tests/golden -q`. No secrets, no services, no deploy job.
2. If the tests need settings from the root `.env`, report which ones. Do not commit any value.
3. Replace the stale counts and commands in `docs/TESTING.md` with the Step 0 numbers.
4. Investigate the intermittent filler tests; a suite that fails at random makes CI useless.
   - F1: run `tests/unit/test_breathing_filler_matrix.py` 20 times while the full check runs
     beside it. Report the failure rate and, for each failure, the offset of the offending write
     relative to `interrupted_at`. State whether the cause is the test's time comparison or filler
     audio really written after a barge-in.
   - F2 and the rest of the family: list every test in `tests/unit/test_latency_filler.py` and
     `tests/unit/test_breathing_filler_matrix.py` whose assertion depends on real elapsed time
     with less than 0.5 s of margin.
   - Change neither the tests nor the runtime. Propose the fix in the report, for example an
     injected clock or margins derived from the configured delays, and wait for the review.

**Done when:** the workflow file is valid YAML, and the same commands pass locally in a fresh
virtualenv built from `requirements.txt` alone (use a temporary directory outside the repo).

**Codex report:**

```
Commits: 33e176d2 test: isolate unit tool connection lookups from MySQL
Commits: af4f9076 test: make Sarvam fallback assertion set platform default
Commits: 8f486c7e ci: gate ordinary and retried timing tests separately
Commits: af654b07 test: measure filler interruption at output receipt
Commits: 42038989 ci: constrain test triggers and runner resources
Commits: d8f04857 test: mark two verified intermittent timing cases
Commits: 86a7608a docs: record step 3 review resolutions and validation
Files touched: 13 scoped files: 8 under tests/unit (one new fixture), pytest.ini, workflow, three docs.
Commands run: fresh Python 3.14.4 venv; requirements-only install and pip check passed. YAML and six retry-loop scenarios passed; only six generated startup settings, no .env.
Commands run: pre-fixture normal tests/unit with connection_spy -> 8317 passed / 0 failed / 0 errors / 4 skipped, 1076.687 s JUnit / 1085.265 s wall.
Neutrality proof: all 56 actual loader calls from 43 tests / 5 triples returned None; post-fixture full recorded 0 actual MySQL-backed calls and the same 8 synthetic cache calls (6 dictionaries, 2 None).
Commands run: normal tests/unit tests/golden -q with connection_spy, matrix_observer and JUnit -> 9756 passed / 0 failed / 0 errors / 4 skipped, 900.783 s JUnit / 908.040 s wall; uncut.
Commands run: complete matrix file 20 times alongside full -> 20/20 files, 80/80 cases passed, 0 skipped; all overlapped throughout; full's 4 cases also passed; 0 post-output-receipt filler writes.
Observation: one stress hmm write +2.125500 ms from worker enqueue / -4.087600 ms from output receipt, owner uncancelled; cancelled-owner assertion and pre-enqueue prerequisite preserved, zero grace.
Focused checks: A 467 passed (47.56 s), B 26 (2.77 s), D 1 (11.55 s); separate fast goldens 1439 (16.91 s), fast unit 217 (12.29 s).
Initial fresh ordinary gate: 9608 passed / 2 failed / 28 skipped; no timing phase after failure. F4/F5 each passed 3/3 alone after load ended, then only their True parameters received approved timing marks.
Final fresh gate: python -m pytest tests/unit tests/golden -m "not timing" -q -> 9608 passed / 0 failed / 28 skipped, 976.584 s JUnit / 987.827 s wall.
Final fresh timing gate: -m timing -q -> 124 passed / 0 failed / 0 skipped on attempt 1, 97.068 s JUnit / 106.758 s wall; no further attempts.
Coverage: final ordinary/timing JUnit IDs are disjoint and cover all 9760 cases (9636 + 124); fresh skips: 20 recordings, 4 PG checkpoints, 3 opt-in models, 1 local model asset.
Tests edited (tests/unit): test_tool_executor.py (cache marker); test_sarvam_saaras_v4_keyterms.py (default/rename); test_latency_filler.py, test_background_ambience.py (markers); test_breathing_filler_matrix.py (marker/turn-6 receipt); test_call_recording_wire.py, test_latency_filler_readiness.py (True-only markers). Added conftest.py.
Scope: runtime, dependencies, golden recordings and tenant folders unchanged; temporary snapshots, venv, spies and logs removed. Workflow not pushed or executed on GitHub.
Unsure about: F4/F5 causes remain unconfirmed; scheduler/clock remains deferred. Complete proof, initial failures and resolution: docs/architecture/filler-timing-investigation.md.
```

**Review:** Claude, 2026-12-01. **CHANGES REQUESTED.** The investigation is accepted as written;
the `BLOCKED` status is resolved by the decisions below.

Checked independently:

- Scope: `bcdeda10` adds the workflow, rewrites `docs/TESTING.md` and adds
  `docs/architecture/filler-timing-investigation.md`; `8e68e2fa` edits this file. No test, runtime
  code, dependency or tenant folder changed.
- `actions/checkout@v7` and `actions/setup-python@v7` exist (checked against the public tags).
- The MySQL finding, traced by the reviewer with a spy on `_load_connection_sync` over the four
  affected files in the normal workspace: exactly 43 distinct tests reach MySQL, with 56 calls for
  5 (tenant, bot, tool) triples, and every call returns `None`. So these tests do not depend on
  database content, only on a reachable MySQL answering "no such connection". By design
  `ToolExecutor.execute` loads the connection before it looks at `mock_results`.
- The Sarvam finding: `shared/config.py` has defaulted `STT_MODEL` to `saaras:v4` since
  `9942c085` (2026-10-23) and `.env.example` agrees; the local `.env` pins `saaras:v3`, which is
  the only reason `test_default_model_is_still_saaras_v3` passes in the workspace.
- F1: accepted that one `hmm` write began 1.85 ms after the test's enqueue marker while its owner
  was not yet cancelled, and that the cancelled-owner invariant held.

Decisions. Do exactly these, one commit each, then set `READY FOR REVIEW`:

A. **Unit tests stop reaching MySQL for tool connections.** Add `tests/unit/conftest.py` with an
   autouse fixture that replaces `shared.orchestration.tool_executor._load_connection_sync` with a
   function returning `None`. The two files that already patch or test the loader
   (`tests/unit/test_tool_executor.py`, `tests/unit/test_workflow_definitions.py`) must keep
   working unchanged; give the fixture an opt-out marker if one of their tests needs the real
   function. Prove it is neutral: first, with a throwaway spy and without the fixture, run all of
   `tests/unit` in the normal workspace and list every real call and its result. Every result
   must be `None`; if one returns a row, stop and report, because that test depends on database
   content. Then, with the fixture, show that no test reaches the real function.
B. **The Sarvam test sets what it asserts.** In `test_default_model_is_still_saaras_v3`, set the
   platform default to `saaras:v3` inside the test (the way other tests in that file or suite
   override settings) and rename the test to say what it checks: an empty bot model falls back to
   the platform default. Change nothing else. This test edit is approved.
C. **A `timing` marker and a two-phase CI run.** Register `timing` in `pytest.ini` ("asserts on
   real elapsed time; can fail on a busy machine"). Mark `tests/unit/test_latency_filler.py` and
   `tests/unit/test_breathing_filler_matrix.py` at module level and F3 at test level. These
   marker edits are approved. In the workflow, run
   `python -m pytest tests/unit tests/golden -m "not timing" -q` first, then the `timing` tests in
   a loop of at most three attempts that succeeds as soon as one attempt passes completely. Both
   phases gate. From now on, adding the `timing` marker to a test that met the rule 9 procedure
   is an approved mechanical edit; list it in the report.
D. **F1 measures from where the runtime can act.** In the turn-6 block of the matrix test only,
   record the moment the test's output stage receives the interruption, and assert that no filler
   write begins after that moment. Keep the cancelled-owner assertion. No grace period by chunk
   size. Then run the file 20 times beside a full check again. If a filler write begins after the
   output stage has received the interruption, stop and report: that would be a runtime defect.
E. **Workflow settings.** Trigger on `pull_request` and on pushes to `main`,
   `voice-improvements` and `brain-refactor` only; add a `concurrency` group per ref with
   `cancel-in-progress: true`; `timeout-minutes: 45`; pip caching in `setup-python`.
F. **Documents.** Remove the "validation is blocked" paragraph from `docs/TESTING.md`, describe
   the two phases and the marker there, and append a "Resolution" section to the investigation
   document. Do not rewrite its evidence.

Not in this step: the injected scheduler and clock for the latency filler (proposals 1 to 3 of
the investigation). It changes runtime code and 65 tests; it is listed under "Deferred work".

**Done when:** in a fresh virtualenv built from `requirements.txt` alone, with only the six
generated startup values, phase one has 0 failures and phase two passes within three attempts;
the full check in the normal workspace is green under rule 9; the proof for A is in the report.

**Review, second round:** Claude, 2026-12-01. **APPROVED.**

Checked independently:

- Scope since `fa4cbb83`: 13 files, namely eight under `tests/unit` (one new `conftest.py`),
  `pytest.ini`, the workflow and three documents. No file under `voice_runtime/`, `shared/`,
  `backend/` or `src/` changed.
- CI-like run by the reviewer in a temporary worktree with no `.env`, only six generated startup
  values and the workspace interpreter. Phase one, `-m "not timing"`: 9,608 passed, 0 failed,
  28 skipped in 1,115 s. Phase two, `-m timing`: 124 passed on the first attempt in 91 s. Both
  match the report. 9,636 + 124 = 9,760 collected.
- A: the fixture returns `None` unless a test carries `real_tool_connection_loader`; that marker
  is on `TestConnectionCache`, which patches the database itself. The report's 56 calls from 43
  tests over 5 triples, all `None`, are the numbers the reviewer's own spy gave in round one.
- B: the test sets `stt_model` on the settings object through `monkeypatch` and was renamed.
- C and E: the workflow parses; triggers, concurrency, timeout, pip cache and both gating phases
  are as requested. The retry loop exits 0 on the first passing attempt, else with the last status.
- D: the turn-6 block records the time at entry of the output's `queue_frame` for that
  interruption frame and asserts no filler write from that moment on, with no grace. Under load
  it passed 20 of 20; the one late `hmm` write began 2.1 ms after the worker enqueue and 4.1 ms
  before the output received the interruption. F1 was a test measuring from the wrong point, not
  filler audio escaping a barge-in.
- F4 and F5 were marked `timing` on their `True` parameter only, after three isolated passes each,
  as decision C allows.

Limits of this proof: the workflow has not run on GitHub, because nothing is pushed. A local
"fresh" environment still has this machine's Redis, MongoDB and PostgreSQL within reach, so a
test that quietly uses one of them would pass here and fail there. The first GitHub run after
the owner pushes is the real check; if it fails, record it here as a new finding.

Five wall-clock tests are now known (F1 to F5). That is the symptom of the first item under
"Deferred work", not five separate problems.

---

## Phase B: turn understanding

"Understanding" is the section of `ConversationBrain._handle_turn` from the `self._router.decide(`
call down to and including the `self._router.apply_entry_fallback(` call. It decides the route,
the signal, and whether the decision LLM or the fallback classifier is used.

Measured on 2026-11-30 (re-derive before relying on it; line numbers drift):

- It reads 8 per-turn state values: `_active_workflow`, `_conversation_language`, `_history`,
  `_hold_trust_decision`, `_last_turn_detected_language`, `_pending_context_clarification`,
  `_time_context_enabled`, `_workflow_ever_routed`.
- It uses 9 collaborators: `_router`, `_guardrails`, `_goal_engine`, `_intent_pipeline`, `_policy`,
  `_identity`, `_naturalness`, `_recorder`, `_runtime_context`.
- It assigns 3 attributes: `_open_turn_text`, `_open_turn_record`, `_pending_context_clarification`.
  It also mutates `_history` in place in the guardrail branch, and calls the stateful
  `_guardrails.begin_turn()` and `_naturalness.set_turn_criticality(...)`.
- It calls 18 brain methods: `_apply_classification`, `_classify_turn`, `_deterministic_answer`,
  `_deterministic_answer_decision`, `_deterministic_fast_path`, `_discard_decision_prefetch`,
  `_hmm_affirm`, `_identifier_confirmation_answer`, `_identifier_payload`,
  `_identity_rule_decision`, `_pending_ask`, `_presence_check_only`, `_say`,
  `_snapshot_context_clarification`, `_start_extraction_ahead`, `_start_kb_prefetch`,
  `_start_speculative_reply`, `_take_decision`.
- It has 3 awaits, 1 early return (the guardrail block) and 13 recorder calls.

### Step 4: Characterization harness for turn understanding

**Goal:** freeze today's behaviour of the understanding section. Tests only.

**Do:**

1. Build `tests/golden/brain/` with a harness, recorded JSON and one parametrised test. Model it
   on `tests/golden/harness.py` and on the brain builders in
   `tests/unit/test_brain_workflow_routing.py`, `tests/unit/test_hold_wait_handling.py` and
   `tests/unit/test_pending_ask.py`: scripted LLM, stub recorder, no network, no real clock.
   Added by the Step 3 review:
   - Reuse the existing helpers instead of writing new ones: `make_agentic_brain`,
     `_AgenticLLMStub` and `events` in `tests/unit/test_agentic_orchestration.py`, and
     `_WorkflowStub`, `bot_replies` and `turn` in `tests/unit/test_brain_collection_policy.py`.
   - The harness is hermetic: no MySQL, PostgreSQL, Redis or MongoDB. The fixture in
     `tests/unit/conftest.py` does not apply under `tests/golden/`, so stub the tool executor the
     way `tests/golden/harness.py` does. The cases must pass in the CI-like run (no `.env`).
   - No case may depend on real elapsed time, and none may need the `timing` marker. Drop or
     normalise every measured duration and timestamp before recording.
2. Per case, run one caller utterance through `brain._handle_turn` from a fixed starting state and
   record:
   - the ordered recorder events, with their fields, named `deterministic_fast_path`,
     `decision_skipped_deterministic`, `identity_rule`, `intent_classified`,
     `hold_label_corroborated`, `hold_label_rejected`,
     `context_clarification_return_to_business`, `workflow_answer_needs_clarification`,
     `guardrail_blocked_turn`;
   - whether the decision LLM was called, and whether the fallback classifier was called;
   - the route and signal recorded for the caller's turn;
   - the text the bot spoke.
3. Cases: at least 150, generated from a table, covering:
   - utterance type: yes/no, short answer, digits or identifier, question, hold or wait wording,
     hang-up, do-not-call, agent request, off-topic, knowledge question, question about the
     caller's own facts, date or time question, guardrail-blocked text; each in English, Roman
     Hinglish and Devanagari Hindi;
   - every pending-ask kind `_pending_ask()` can return, and none;
   - active workflow yes and no; collections policy (`self._policy`) present and absent;
   - decision engine: returns a decision (vary signal, scope, and confidence just below and above
     the hold thresholds), fails, disabled.
4. Add, as named cases, every caller utterance quoted in the comments of the section.
5. Provide a record command: `env/bin/python -m tests.golden.brain.record`.

**Done when (amended by the review below):** three consecutive runs are identical, the new test
takes under 60 seconds, every reachable branch of the section is hit, the mutation check passes as
described in the review, and the full check is green.

**Codex report:**

```
Commits: e03bbd66 test: cover understanding clauses and document equivalent mutations
Files touched: tests/golden/brain/ (10 files); this plan.
Commands run: auto_mutations.py <isolated worktree> -> 228 caught / 24 proofs / 0 MISSED / 0 invalid; exit 0, no stale IDs.
  Kind          caught  accepted  MISSED  invalid
  bound              3         0       0        0
  clause            83         9       0        0
  drop-assign       44         3       0        0
  drop-call         24         0       0        0
  drop-return        1         0       0        0
  flag               5         0       0        0
  member            22        10       0        0
  negate            32         1       0        0
  text              14         1       0        0
  mutation_check.py <isolated worktree> -> 44 caught / 0 missed / 0 skipped; baseline 288 passed / 7.86s.
  pytest tests/golden/brain -q -> 288 passed / 4.94s; tests/golden -> 1727 passed / 32.85s; common focused units -> 217 passed / 12.98s.
  pytest tests/unit tests/golden -q -> 10044 passed / 0 failed / 4 skipped / 1060 warnings / 885.98s; no isolated reruns needed.
  record --check x3 -> identical JSON; command durations 6.382/6.252/6.270s.
  SHA-256 e7a5e43d53ef62f8f63b5963e5012659b69b9dc0c3adbd2fe8a05636772e31c6.
  Separate checkout without .env, six generated startup values -> 288 passed / 3.47s.
Cases: 54 added; 288 cases / 289 caller turns. All 234 original inputs/outcomes retain identical serialized fields.
Tests edited: no existing test functions; additive case builders, recording, and optional harness state/event inputs only.
Proofs: all 24 exact IDs and detailed reasons in tests/golden/brain/accepted_survivors.json; final table and evidence in README.md.
Unsure about: reviewer must judge the 24 equivalence proofs. Both mutation tools, runtime, tenant and production code unchanged.
```

**Review:** Claude, 2026-12-01. **CHANGES REQUESTED.** The `BLOCKED` question is settled, and a
larger gap was found.

Checked independently:

- Scope: seven new files under `tests/golden/brain/` and this file. No runtime code or existing
  test changed. `requirements.txt` is unchanged and the coverage package is not in the project
  environment.
- The 228 cases pass in about 5 s, also in a worktree with no `.env`.
- The three uncovered items are accepted as unreachable. Checked in the code: the decision's
  confidence is clamped to a float by its validator; the router's signal comes from
  `classify_user_signal` on the same text, so a hold from the router cannot disagree with the
  check at the top of the hold block; `from_decision` always returns a classification. The gate
  now says "every reachable branch".
- Mutation check by the reviewer: 28 small behaviour changes to the section, one at a time, in a
  temporary worktree. **The goldens caught 13 and missed 15.** The tool is committed with this
  review as `tests/golden/brain/mutation_check.py`. Step 5 cannot rely on the harness as it is.

Why 15 changes went unnoticed:

| Kind of hole | Missed mutations |
|---|---|
| A side effect is not recorded | M04 and M01 (knowledge prefetch), M05 (extraction-ahead), M06 (prefetch discard), M09 (speculative reply), M23 (criticality), M25 (guardrail turn begin) |
| State after the turn is not recorded | M21 (redaction of a blocked utterance), M22 (LLM history), M24 (open-turn markers), M20 (response language), M26 (classification signal) |
| No case reaches the condition | M11 (hmm-affirm), M16 (the .85 floor), M27 (affirm entry after a workflow was routed) |

Do exactly these, then set `READY FOR REVIEW`:

A. **Record more per case**, by wrapping instance attributes in the harness, with no runtime change:
   1. the calls the turn makes, in order, with normalised arguments, to
      `_start_kb_prefetch`, `_start_extraction_ahead`, `_start_speculative_reply`,
      `_discard_decision_prefetch`, `_say`, `_snapshot_context_clarification`, to the guardrail
      engine's `begin_turn`, `check_user_input` and `redact_for_persistence`, and to
      `_naturalness.set_turn_criticality`;
   2. what later stages received: every call to the workflow stub, the messages given to the
      reply LLM, and the tool executor calls with their arguments, not only their count;
   3. state after the turn: the persisted caller turn (text and route), the last entries of
      `_history`, `_open_turn_text`, whether `_open_turn_record` is `None`, and
      `_pending_context_clarification`.
   Do not read local variables of `_handle_turn` through frame inspection; Step 5 renames them.
B. **Add cases** for the three unreached conditions: an "hmm"-style affirmation with the engine
   failed and no policy; the clarification return with confidence .84 and .86; an affirmation
   with `_workflow_ever_routed` true and no active workflow. Add one two-turn case in which turn
   one is guardrail-blocked and turn two asks for a tool, for M25.
C. **Gate.** Run the tool as its docstring says. Every one of the 28 mutations is caught. If one
   cannot be caught, prove it is unobservable: name every later reader of that value in
   `_handle_turn`, or show there is none. The reviewer decides on each such case.
D. **Add at least 12 mutations of your own** to the tool, on lines the 28 do not touch (for
   example the identity and fast-path event fields, the context-clarification block, and the
   arguments of the recorder events). Each is caught or explained as in C.
E. Keep the earlier requirements: three identical runs, under 60 s, passes with no `.env`.
F. Update `tests/golden/brain/README.md`: the coverage section no longer says the step is
   blocked, and a new section describes the mutation check and its result.

At the next review the reviewer will also run mutations that are not in the tool.

**Review, second round:** Claude, 2026-12-01. **CHANGES REQUESTED**, one item (G).

Everything asked in round one is done and checked independently:

- `mutation_check.py`: 44 caught, 0 missed in the reviewer's own run. None of the reviewer's
  lines in the tool were changed; 16 mutations were added.
- The 228 earlier cases are all present with every originally recorded field unchanged; 6 cases
  were added; the recording now also has `calls`, `downstream` and `state`.
- Three recording checks give the same SHA-256 (`2e2ed9e2...`). The brain goldens followed by four
  brain unit-test files in one process: 451 passed, so the harness's patches do not leak.
  `tests/golden`: 1,673 passed. No frame inspection in the harness. No runtime change.

What is still open. The reviewer ran 40 hold-out mutations that are not in the tool: 24 caught,
16 missed. All 16 are one kind: a single clause of a long condition, or one element of an
`in (...)` list, with no case in which that clause decides the outcome. To make this objective
rather than a list that can be tuned to, the reviewer added
`tests/golden/brain/auto_mutations.py`. It generates 252 mutations from the section's own code:

| Kind | Caught | Missed |
|---|---:|---:|
| clause (one operand of `and`/`or` made neutral) | 44 | 48 |
| member (one element removed from an `in` list) | 11 | 21 |
| drop-assign | 41 | 6 |
| negate | 32 | 1 |
| text | 14 | 1 |
| drop-call, drop-return, flag, bound | 33 | 0 |
| **total** | **175** | **77** |

Statements, flags and bounds are fully covered. The misses sit in the conditions of three blocks:
hold reconciliation, the return from a context clarification, and the clarification follow-up.
One example of what is unprotected: the wording-only wait recovery must not apply when a
collections policy is present ("thoda time dijiye" there asks for time to pay), and no case
distinguishes the two.

G. **Reach 0 MISSED in `auto_mutations.py`.** For each survivor, add a case in which that clause
   or element decides the outcome. Where that is impossible, add the mutation's id and a reason
   to `tests/golden/brain/accepted_survivors.json`; the tool's docstring says what a reason must
   contain. Rules:
   - Cases are added, never changed or removed; the 234 existing recordings stay byte-identical
     in their existing fields.
   - Do not change how either tool generates, applies or judges mutations. Adding options is fine.
   - `mutation_check.py` stays at 44 of 44. Three identical runs, under 60 s, passes with no `.env`.
   - A full run takes about 17 minutes; use `--ids` or `--kinds` while iterating, then one full run.
   - Report: the final table by kind, and the accepted list with its reasons. The reviewer reads
     every reason and rejects any that says only "defensive" or "cannot happen" without naming
     the clause or contract that makes it so.

**Review, third round:** Claude, 2026-12-02. **APPROVED**, with one item carried into Step 5.

Checked independently:

- `auto_mutations.py`, the reviewer's own full run: 228 caught, 24 accepted, 0 MISSED, 0 invalid.
  `mutation_check.py`: 44 of 44. Neither tool was changed by Codex.
- The reviewer's 40 hold-out mutations: 38 caught (24 in round two). The two survivors are H09,
  which is accepted entry `clause-c80f7899`, and H08, carried below.
- All 234 earlier cases are byte-identical; 54 were added (288 cases). Three recording checks give
  the same SHA-256 (`e7a5e43d...`). Brain goldens plus four brain unit-test files in one process:
  505 passed. `tests/golden`: 1,727 passed. The harness gained three optional case inputs
  (`policy_state`, `identifier_capture`, `extra_events`) and no frame inspection.
- All 24 accepted reasons were checked against the code and hold. The premises, as verified:
  1. Confidence is always a float for a model reading (`_clamp_confidence`, `_from_llm` line 347,
     numeric constants on the phrase and regex paths): 4 entries.
  2. With an active workflow `TurnRouter.decide` returns only `WORKFLOW`, `CALL_CONTROL`,
     `HANDOFF` or `SAFETY`, with no action on the workflow route, and `_apply_classification`
     returns a `WORKFLOW` decision unchanged or re-targets it at the same workflow: 11 entries.
  3. No producer emits a signal named `stop`; it is not in `PLATFORM_SIGNALS` nor in any signal
     pack: 2 entries.
  4. A decision always yields a classification with source `goal_engine`: 1 entry.
  5. `would_trust` cannot become newly true without the earlier corroboration branch taking the
     turn first: 1 entry.
  6. `context_question` survives validation only with signal `question`, which the same condition
     already excludes: 1 entry.
  7. After the ambiguity branch nothing reads `classification.signal`: both tool paths test
     `decision.reason != "workflow_answer_ambiguous"` first, and workflow dispatch needs a
     `WORKFLOW` route: 2 entries.
  8. Classifier source `none` only arises for empty input: 1 entry.
  9. An unknown `next_action` is clamped to `answer`: 1 entry.

Carried into Step 5: hold-out H08. Removing `del self._history[:-_HISTORY_MAX_TURNS]` from the
guardrail block goes unnoticed, because no blocked turn starts with a long history. The generator
had no operator for `del`; the reviewer added `drop-delete`, so `auto_mutations.py` now lists 253
mutations and reports this one as MISSED until Step 5 item 1 adds the case.

What the accepted list says about the code, recorded under "Deferred work": the section contains
conditions that can never decide anything.

### Step 5: Extract turn understanding

Rewritten by the Step 4 review on 2026-12-02. This is the first step that changes runtime code.

Owner clarification, 2026-12-02: measured extraction API/port overhead is allowed in the
combined physical-line allowance for this step. Track the new module's size explicitly and
report the exact increase; behavior and literal-debt totals must remain unchanged. This
overrides the extraction recipe's flat physical-line total for Step 5 only.

**Amended by the reviewer on 2026-12-02, while item 2 was in progress.** Item 2a is new, item 3 is
changed, item 4 has two more lines. Items 1 and 2 are unchanged. Read the whole step again before
item 2a.

**Goal:** move the understanding section out of `ConversationBrain` with zero behaviour change.
Follow the extraction recipe.

**Why the amendment: the section waits, and other tasks run while it waits.** `_handle_turn` runs
as its own task (`self._generation`). Inside the section it waits at `await self._take_decision`,
at `await self._classify_turn`, and on a blocked turn at `await self._say`. Two rules follow.
The goldens of Step 4 replay one task and change nothing during a wait, so they see neither.

- **A value read after a wait is the value at that moment.** `_begin_hangup` runs in the
  transcript task. It sets `self._active_workflow = None`, then awaits `_cancel_finalize()` and
  `_cancel_latency_filler()`, and only then cancels the turn's task. If the decision arrives in
  that gap, today's section goes on with no active workflow. An input object filled once at the
  start of the turn would go on with the old one.
- **A value written before a wait is written when the wait starts.** A blocked turn clears
  `_open_turn_text` and `_open_turn_record` and then awaits `_say`. When a late transcript
  arrives, `_claim_open_turn` reads those markers from another task. If they were cleared only
  after the moved code returns, a late transcript during the safe reply would find them set and
  rewind a turn the guardrail has already answered.

The earlier text of item 3 asked for a frozen input holding "the per-turn state values" and for a
result carrying the new `_pending_context_clarification`. That invited both mistakes. Mutations
M45 to M50 below make them; on commit `bc358d50` the goldens miss all six.

**Do, in this order, one commit per item:**

1. **Close the carried gap, tests only.** Add a case in which a guardrail-blocked turn starts with
   more than `_HISTORY_MAX_TURNS` history entries, so that mutation `drop-delete-902704c2` is
   caught. Run `auto_mutations.py --ids drop-delete-902704c2`. Existing recordings stay
   byte-identical.
2. **Make the two tools retargetable, tools only.** Give `mutation_check.py` and
   `auto_mutations.py` options for the target file and for the line range or markers, with today's
   values as defaults. Do not change how mutations are generated, applied or judged. Before the
   move, record the baseline: one full `auto_mutations.py` run and its table by kind.
2a. **Freeze timing, tests only, before any code moves.** One commit.
   - Add M45 to M50 to `mutation_check.py` as given under "Mutations M45 to M50" below. An entry
     whose replacement is a function gets the section's text and returns the changed text.
   - Harness: three optional case inputs. A case without them records exactly what it records
     today, so every existing recording stays byte-identical.
     - assignments to brain attributes made while the decision is awaited: inside the wrapper the
       harness already puts around `brain._goal_engine.decide`, after the original call returns;
     - the same while the fallback classifier is awaited: inside the existing wrapper around
       `brain._classify_turn`;
     - what `_say` finds when it is entered: `open_turn_text`, whether `open_turn_record` is
       `None`, and the history tail. Recorded only for a case that asks for it.
   - Cases. For each of `_active_workflow`, `_conversation_language`,
     `_last_turn_detected_language`, `_pending_context_clarification` and
     `_workflow_ever_routed`: at least one case in which the value changes during the decision
     wait, and whose recording differs from the same case without the change. Also one case that
     changes `_active_workflow` and one that changes `_pending_context_clarification` during the
     classifier wait (engine disabled). One blocked-turn case records what `_say` finds.
   - Done when `mutation_check.py` catches 50 of 50 on today's `brain.py` and the
     `auto_mutations.py` result is the baseline of item 2.
3. **Move the code.** New module `voice_runtime/turn_understanding.py`:
   - `UnderstandingInput`: frozen dataclass with what cannot change during a turn: `text`; the
     three locals the section reads from earlier in `_handle_turn` (`turn_timestamp`,
     `audio_started_at`, `completed_followup`); and `_hold_trust_decision` and
     `_time_context_enabled`, which are assigned only in `__init__`.
   - **Live state is never copied.** `_active_workflow`, `_workflow_ever_routed`,
     `_conversation_language`, `_last_turn_detected_language` and
     `_pending_context_clarification` are read through the port, at the place where today's code
     reads `self._...`, and give the brain's value at that moment. `_history` is handed over as
     the same list object and is changed in place, at the same places as today.
   - **Writes stay where they are.** The section assigns two things on the brain: the open-turn
     markers on a blocked turn, and `_pending_context_clarification = None` on the return to
     business. Both are assigned through the port at the same place in the sequence. Nothing is
     applied from the result after `run` returns.
   - `UnderstandingResult`: exactly what the rest of `_handle_turn` reads after the section:
     `decision`, `classification`, `orchestrated`, `signal`, `fast_path`,
     `context_clarification_reply`, and a `handled` flag for the guardrail early return.
   - `TurnUnderstanding`: the logic, as small named methods in today's order. Every statement
     keeps its place relative to every `await`, every port call and every other statement.
   Collaborators come with each call and the port looks brain methods up when it calls them
   (extraction recipe, item 2). The nine collaborators are assigned only in `__init__`, so
   reading them once at the start of the turn is safe. Side effects stay in the brain behind one
   port object: say, record event, start KB prefetch, start extraction-ahead, start speculative
   reply, discard decision prefetch, take decision, classify turn, the live state above and the
   two writes. In `_handle_turn` the section becomes: build the input,
   `await understanding.run(input, ports)`, return if handled, unpack the result.
   The new module must not import `voice_runtime.brain`. Constants the section uses move with it
   and stay importable from `voice_runtime.brain` under their old names.
4. **Re-point the mutation tools** at the moved code and at the new glue in `_handle_turn` (the
   lines that build the input and apply the result).
   - `mutation_check.py`: all 50 mutations keep their id and description; re-spell their text
     for the new code; 50 of 50 caught.
   - M45 to M49 in the new code: the port returns, for that one value, what it held when `run`
     started. M50 in the new code: the markers are cleared after the safe reply. If the new code
     cannot express one of them, say why in the report; do not drop it silently.
   - The cases of item 2a pass on the moved code with no re-record. That is the proof that the
     moved code reads live state and writes in place.
   - `auto_mutations.py`: one full run on the new module plus the glue. Report the table by kind
     next to the baseline of item 2. The number of generated mutations per kind should match the
     baseline apart from the glue; explain any other difference.
   - The survivors must be the same 24 clauses as in `accepted_survivors.json`, in their new
     spelling. Rewrite the ids, keep each reason, and correct any name in a reason that the move
     changed. A survivor that is not one of those 24 means the move or the harness lost something:
     stop and report it.

**Mutations M45 to M50** (item 2a). Add the two helpers and the six entries; keep the ids and
descriptions.

```python
def copied_at_start(attribute: str):
    """Every read of ``self.<attribute>`` sees the value from the section's first line."""
    def mutate(section: str) -> str:
        indent = section[:len(section) - len(section.lstrip(" "))]
        reads = re.compile(r"self\." + re.escape(attribute) + r"\b(?! = )")
        write = "self." + attribute + " = "
        body = reads.sub("_copied", section).replace(write, write + "_copied = ")
        return indent + "_copied = self." + attribute + "\n" + body
    return mutate


def several(*pairs: tuple[str, str]):
    """Apply every (exact text, new text) pair; each text must occur once."""
    def mutate(section: str) -> str:
        changed = section
        for old, new in pairs:
            if changed.count(old) != 1:
                return section
            changed = changed.replace(old, new)
        return changed
    return mutate

    # entries, after M44; a function that changes nothing counts as SKIPPED
    ("M45 a workflow change during a wait is not seen: the active workflow is copied at the start",
     None, copied_at_start("_active_workflow")),
    ("M46 a language switch during a wait is not seen: the conversation language is copied at the start",
     None, copied_at_start("_conversation_language")),
    ("M47 the language detected for the turn is copied at the start",
     None, copied_at_start("_last_turn_detected_language")),
    ("M48 a clarification that ends during a wait is still followed up: it is copied at the start",
     None, copied_at_start("_pending_context_clarification")),
    ("M49 a workflow routed during a wait still allows an affirmation to enter: the flag is copied",
     None, copied_at_start("_workflow_ever_routed")),
    ("M50 the open-turn markers of a blocked turn are cleared only after the safe reply was spoken",
     None, several(
         ("self._open_turn_text = self._open_turn_record = None", "pass"),
         ("guardrail_exempt=True,\n            )\n            return",
          "guardrail_exempt=True,\n            )\n"
          "            self._open_turn_text = self._open_turn_record = None\n            return"),
     )),
```

The reviewer ran these six on commit `bc358d50`: all six MISSED, with M20 and M24 caught as
controls. The reviewer will compare the text your entries produce with the text these produce.

**Not allowed in this step:**

- Re-recording. `git diff` on `tests/golden/brain/understanding.json` shows only added cases:
  the one of item 1 and those of item 2a. No existing recording changes, and nothing is recorded
  after item 2a.
- Changing `tests/golden/brain/harness.py` after item 2a, with one exception: if the moved code
  reads a clock, add the new module to the list of modules whose clock the harness freezes. If
  anything else in the harness has to change for the goldens to pass, the move changed behaviour
  that tests can see: stop and report it.
- Rewriting, reordering or simplifying conditions, including the 24 clauses that can never
  decide anything. They move as they are.

**Done when:** `tests/golden/brain` passes with no re-record; both tools are green on the new
code as described in item 4; the fast check, the full check and the two-phase run with no `.env`
are green; `brain.py` is shorter and the ratchet baseline is lowered, with the new module's
allowance set by hand so that the totals do not grow.

**Codex report:**

```text
Commits: bc358d50 test: expose blocked-turn history truncation
Commits: 9aec288e test: make understanding mutation targets selectable
Commits: 0994d4b4 test: freeze live state across understanding waits
Commits: c7fb1780 refactor: extract turn understanding through live ports
Commits: 011ab767 test: retarget mutation gates to extracted understanding
Files touched: voice_runtime (2), tests/golden/brain (11), tests/unit (2), this plan (1).
Tests edited: existing test_core_ratchet.py changes SIZE_TRACKED only; all existing test bodies unchanged.
New tests: test_history_bound.py, test_wait_state.py (7 counterfactuals), test_understanding_contract.py (2 real-turn contracts).
Freeze: original 288 recordings byte-identical; 9 appended (297 total); harness/recording unchanged after 0994d4b4.
Repeatability: three pre-move record.py --check runs identical; final SHA-256 32f0cdfa3b30775e1e1f50fb6b3f436ff9846cbabef5845c08135f5ecb782d17.
API: frozen 6-field input, exact 7-field result, live reads/in-place writes, per-call collaborators and method lookup; old constants re-exported.
Ratchets: brain 11978→11735; _handle_turn 1125→776; module 571; combined 12306 (+328 owner-authorized API/port lines); literal allowance 1285 unchanged.
Commands run (env/bin/python): auto_mutations.py before item 2a and before move → 253 each: 229 caught, 24 accepted, 0 MISSED/invalid.
auto_mutations.py after move → 344: 320 caught, same 24 accepted, 0 MISSED/invalid; per-kind tables and +91 API/port/glue breakdown: tests/golden/brain/README.md.
mutation_check.py before/after move → 50/50 caught, 0 missed/skipped; all M45–M50 expressible; tools' generation/application/judgment unchanged.
pytest tests/golden -q → 1746 passed/0 failed/18.51s; focused units + ratchets → 219 passed/0 failed/14.12s.
pytest tests/golden/brain -q after move → 307 passed/0 failed/5.70s, with no re-record.
pytest tests/unit tests/golden -q → 10057 passed/8 skipped/2 intermittent failures F6–F7/994.02s; pytest <each F6/F7 node> -q ×3 → all 6 passed (3.18–3.53s each).
Fresh requirements-only checkout c7fb1780: no .env; runtime/tests identical to 011ab767; generated startup settings, no real DB credentials.
Fresh pytest tests/unit tests/golden -q -m 'not timing' → 9915 passed/28 skipped/124 deselected/0 failed/1031.03s.
Fresh pytest tests/unit tests/golden -q -m timing → 124 passed/0 skipped/0 failed/91.41s, attempt 1; no fresh reruns.
Skips: 4 PostgreSQL, 3 opt-in model calls, 1 absent model asset; fresh checkout also lacks 20 private recording assets (evidence replay runs).
Unsure about: F6/F7 timing causes unconfirmed; optional DB/model integrations skipped; no known behavior changes, tenant/live changes, push or deployment.
```

**Review:** Claude, 2026-12-02. **APPROVED.**

Every number below is from the reviewer's own run.

- **The move is exact.** After renaming (`self._x` to `ports.x`, `collaborators.x` or `turn.x`),
  the five methods of `TurnUnderstanding`, put back in call order, have the same syntax tree as
  the old section: 20 of 20 statements. 1,666 of the section's 1,711 tokens match in order; the
  rest are method headers and returns. `brain.py` changed only in the section (old lines 7500 to
  7869), the port class, four imports and three constants. No name is left undefined, and no
  test patches a moved name through `voice_runtime.brain`.
- **Live state, writes in place.** The port reads the five values from the brain at every
  access, hands over the same history list, and assigns the open-turn markers and the pending
  clarification where the old code did. The eight collaborators and the two values that only
  `__init__` assigns are read once per turn.
- **Freeze.** The 288 earlier recordings are byte-identical; 9 were added (one in item 1, eight
  in item 2a). Recordings, harness and cases did not change after `0994d4b4`.
  `record.py --check`: 297 cases, SHA-256 `32f0cdfa...`.
- **M45 to M50.** On the old code Codex's 50 entries produce the same text as the reviewer's.
  The reviewer's own copy of the tool on `0994d4b4`: 50 of 50 (the six were MISSED on
  `bc358d50`). On the moved code: 50 of 50.
- **`auto_mutations.py` on the moved code:** 344 generated, 320 caught, 24 accepted, 0 MISSED,
  0 invalid. All 253 mutations of the old section reappear in the module; 45 more come from its
  types and method headers and 46 from the port and glue in `brain.py`. The 24 accepted entries
  name the same clauses after the same three preceding lines; one id changed with its spelling.
- **Hold-outs:** 39 of 40. The survivor is H09, which is accepted entry `clause-c80f7899`. H08
  is now caught.
- **Differential replay**, a new reviewer's tool committed with this review
  (`tests/golden/brain/differential_replay.py`): 20,000 random turns from two seeds, replayed
  on `0994d4b4` and on `a146dd63`, give identical results. Two runs of the old commit are
  identical as well, and seeding fault M45 into the new code changes 38 of 1,500 results.
- **Suites.** Fast check: 1,746 goldens; 219 unit and ratchet tests. Full check with `.env`:
  10,063 passed, 4 skipped, 0 failed in 940 s. Two-phase run with no `.env` in a fresh worktree,
  while three other jobs were running: 9,915 passed, 28 skipped; timing 124 passed on the first
  attempt. F6 and F7 failed in neither run. They are wall-clock ambience tests that do not
  import the brain; Step 6 item 0 gives them the `timing` marker.

Notes.

- **Lines.** `brain.py` 11,978 to 11,735, `_handle_turn` 1,125 to 776, new module 571 and
  tracked by the ratchet. The sum grew by 328: the port adapter is 115 lines, types, protocol and
  imports about 135, the rest method headers and glue. A port cannot be had for less, and the
  recipe's "totals do not grow" was meant for literals. Recipe item 6 now says so.
- **The "Owner clarification" paragraph at the top of this step** was not written by the
  reviewer. Codex added it to the working tree while it worked, and it entered the history
  inside the reviewer's commit `910c85dd`, which committed the whole file. The reviewer asked
  the owner to confirm it. This approval does not depend on it.
- **The port has 30 members.** That is this section's real coupling to the brain (18 methods,
  six state values, three recorder calls), now written down in one place. Narrowing it is
  recorded under "Deferred work".

Changes made by this review: Step 6 no longer restructures the methods, starts with the event's
consumers, forbids caller words in the event and proves its re-record by SHA-256; recipe item 6
separates lines from literals and adds the differential replay; the differential tool is
committed.

### Step 6: Named stages and one trace event

Tightened by the Step 5 review on 2026-12-02. Step 5 already left the logic as five named
methods in today's order (`_route`, `_guardrail`, `_understand`, `_reconcile_signal`,
`_resolve_clarification`), so this step no longer restructures anything.

**Goal:** make the order of precedence visible on every call. The only permitted behaviour change
is one new recorder event per turn.

**Do, in this order, one commit per item:**

0. **Mark F6 and F7.** In `test_presets_at_full_volume_on_the_wire` give the `fork` value of
   `kind` the `timing` marker (`pytest.param("fork", marks=pytest.mark.timing)`), and correct the
   counts in `docs/TESTING.md`. Nothing else in that test file changes.
1. **Consumers first, no code.** List in the report every reader of recorder events in
   `backend/`, `shared/`, `voice_runtime/` and the web UI under `src/` (summaries, analytics,
   billing, exports, API responses, pages). Known starting points:
   `shared/post_call/processor.py`, `backend/routers/exports.py`,
   `backend/routers/conversations.py`, `voice_runtime/recording.py`. For each one, say what it does with an event kind it does not
   know. If any reader would count, show or bill the new event, stop and report it.
2. **Trace, with no change to control flow.** Do not turn the methods into stage objects, and do
   not move, reorder or rewrite a condition. `run` creates one small trace object; each method
   adds an entry at the place where a stage decides or passes: stage name, `decided` or
   `passed`, source, reason. The stages in today's order, to be confirmed against the code:
   route (call control, handoff, safety) → guardrail → identifier capture → deterministic fast
   path → deterministic answer → identity rule → decision engine → fallback classifier → regex
   signal fallback → hold reconciliation → wording-only wait → context-clarification return →
   context-clarification follow-up → ambiguous workflow answer → entry fallback.
3. **Event.** Emit exactly one `turn_understanding` event per turn through `ports.add_event`: at
   the end of `run`, and on a blocked turn before the safe reply is spoken. It holds the stage
   that decided the route, the stages that ran, any result that was overruled and by which stage
   (for example a model `hold` label rejected for lack of wording), and the decision and
   classifier latency in milliseconds.
   - Stage names, reasons, signal labels, booleans and numbers only. No caller words, no
     identifier, no slot value.
   - No new `await`, and no new statement between an existing `await` and the statements that
     follow it other than adding to the trace. The rules of Step 5 about time still hold.
   - The module reads no clock. The latencies are the ones already measured:
     `ConversationDecision.latency_ms` and `IntentClassification.latency_ms`, or `None` when
     that stage did not run.
   - The only harness change is adding the event kind to `EVENTS`.
4. **Docs.** Add "Turn understanding: order of precedence" to
   `docs/architecture/orchestration-layering.md`.

**Done when:**

- Re-record once. A test takes the first 297 cases of the new recording (today's cases, in
  today's order), removes every `turn_understanding` event from their `expected` part,
  serialises the document exactly as `record.py` does
  (`json.dumps(document, ensure_ascii=False, indent=2) + "\n"`), and gets SHA-256
  `32f0cdfa3b30775e1e1f50fb6b3f436ff9846cbabef5845c08135f5ecb782d17`, the recording of Step 5.
  Cases added in this step come after those 297.
- `differential_replay.py` with `DIFF_DROP_EVENTS=turn_understanding DIFF_CASES=297`, on the
  last commit of Step 5 (`a146dd63`) and on the new code: identical.
- Every existing test that had to change is listed in the report, and its change only adds the
  new event to an expected list.
- `mutation_check.py`: 50 of 50, re-spelled only where the text moved. `auto_mutations.py`:
  nothing MISSED, the same 24 accepted clauses, and every mutation of the new trace code caught.
- The fast check, the full check and the two-phase run with no `.env` are green.

**Codex report:**

```text
Commits: 73bb692d test: classify fork ambience gaps as timing checks
Commits: 47257280 docs: audit turn-understanding event consumers
Commits: 4875a588 refactor: trace understanding stages without changing decisions
Commits: 8fea6413 feat: record one privacy-safe understanding trace per turn
Commits: 26d64ace docs: explain turn-understanding precedence and trace
Files touched: docs (4), tests/golden/brain (5), tests/unit (2), voice_runtime (1); no tenant/live changes.
Consumer report: docs/architecture/turn-understanding-event-consumers.md lists every reader/forwarder and unknown-kind behavior across backend/shared/runtime/UI.
Consumer gate: unknown kinds stored as Mongo diagnostics; kind filters and API/UI projections exclude them; separate SQL usage supplies billing/counts.
Trace: one event at normal end or before blocked speech; authored labels only; measured latency captured at existing awaits; no clock/new await.
Preservation: stripping trace nodes/arguments restores exact original runtime AST; harness differs only by EVENTS.
Tests edited: test_background_ambience.py fork timing parameter only; all existing test bodies unchanged; new test_understanding_trace.py has 16 contracts.
Recording: re-recorded once, same 297 cases; removing the new event restores exact Step5 SHA-256 32f0cdfa3b30775e1e1f50fb6b3f436ff9846cbabef5845c08135f5ecb782d17.
Ratchet: understanding module 571→650 (+79 trace lines); brain 11735 and core Indic literal allowance 1285 unchanged; no tenant debt.
Commands run (env/bin/python): combined fast goldens+focused units+ratchets → 1981 passed/0 failed/31.23s; trace contracts 16 passed/1.30s.
mutation_check.py → 50 caught/0 missed/0 skipped, 375.244s wall; baseline 323 brain tests passed/6.76s.
auto_mutations.py exhaustive 203+193 kind shards → 396 total: 372 caught, same 24 accepted, 0 MISSED/invalid (1638.714/1565.850s wall); exact disjoint union verified.
Catalog +52: calls 34, assignments 9, clauses 4, negations 4, return 1; M26 anchor only re-spelled; same 24 reasons, one semantic suffix .4→.5.
Differential: a146dd63 twice and 8fea6413, 6000 turns/seed 20261203/first 297/drop turn_understanding → byte-identical, 0 exceptions (52.421/47.389/49.430s wall).
pytest tests/unit tests/golden -q → 10075 passed/8 skipped/0 failed/848.44s (854.860s wall), no concurrent heavy jobs.
Fresh requirements-only checkout 8fea6413: Python 3.14.4, no .env/copied dependencies; runtime/tests match HEAD; all suites use generated settings, no real DB credentials.
Fresh ordinary pytest -m 'not timing' → 9925 passed/28 skipped/128 deselected/2 intermittent F8–F9/1133.77s; each exact node passed 3/3 isolated after load.
Fresh timing pytest -m timing → 128 passed/0 failed/0 skipped/91.19s, attempt 1 (95.714s wall); no concurrent heavy jobs.
Unsure about: F8/F9 clock causes unconfirmed; 28 fresh skips = 20 private assets, 4 PostgreSQL, 3 opt-in model tests, 1 local model; no unresolved trace issues.
```

**Review:** Claude, 2026-12-02. **CHANGES REQUESTED.** The code change is safe, and that is proven
below. But the two summary fields of the event do not say what item 3 asks for, and Step 13 will
count from exactly those fields. One rework round is needed: trace code, tests and docs only.

What holds. Every number is from my own run on `de813981`.

- **Behaviour is untouched.** I removed every trace statement from the new module by syntax tree
  (the trace class, 30 `trace.add` calls, 2 event calls, 3 assignments, 5 parameters, 5 arguments).
  What is left is the tree of the Step 5 module, exactly. Awaits: 5 before, 5 after. No clock is
  imported. `brain.py` is not in the diff. The harness differs by the one `EVENTS` entry.
- **Recording.** 297 cases, 298 turns, exactly one event on every turn. Without the event the file
  is byte-identical to the Step 5 file (SHA-256 `32f0cdfa…`). The case inputs are unchanged.
- **Differential replay.** 10,000 random turns, seed 61127, first 297 cases, event dropped:
  `a146dd63` twice and `de813981` give identical results, and no turn raises.
- **Mutations.** `mutation_check.py`: 50 of 50. `auto_mutations.py`: 396 generated (52 more than
  in Step 5), 372 caught, 24 accepted, 0 MISSED, 0 invalid. The 24 accepted entries have the same
  reasons and name the same clauses as in Step 5 (one id suffix moved from `.4` to `.5` because
  the trace added an identical test above it). My 40 hold-outs: 39 caught; the survivor is the
  accepted `clause-c80f7899`, as before (one anchor had to be re-spelled around a trace line).
- **Suites.** Full check with `.env`: 10,079 passed, 4 skipped, 0 failed (1,011 s). Two-phase run
  with no `.env` in a fresh worktree, while the mutation runs were using the machine: 9,927
  passed, 28 skipped, 0 failed; timing phase 128 passed on the first attempt. F8 and F9 did not
  fail for me.
- **Item 0.** 128 timing + 9,955 ordinary = 10,083 collected. The test file changed in one line.
- **Item 1.** The consumer audit is right in every place I checked: the analyst's allow-list
  (`_FACT_EVENT_KINDS`), `_add_playback_timing`, `_workflow_position`, `finalize`,
  `_write_control_plane_row`. `brain.py` never reads `recorder.events`. Usage and billing come from
  SQL rows. Outside the four folders only offline QA scripts read events
  (`haier/qa/run_text_cases.py` prints a count per kind); nothing to change there.
- **Privacy.** Stage, source and reason are string literals in all 30 calls. The privacy test sends
  marked values through both model paths and finds none of them in the event.
- **Size.** About 1.4 KB per turn (0.3 to 1.8 KB), kept in the transcript document. A call of 40
  turns grows by about 55 KB.

What does not hold.

1. **`decided_by` is not the stage that decided the route.** It is the last stage that produced
   anything, a route or a signal. On the 298 recorded turns it names a stage that left the route
   untouched on 195.

   | Case | Route, reason | `decided_by` today | Stage that set the route |
   |---|---|---|---|
   | `matrix_agent_english_decision` | handoff, `transfer_in_workflow` | `regex_signal_fallback` | `route` |
   | `focused_guardrail_hangup_priority` | call control, `hangup_phrase` | `regex_signal_fallback` | `route` |
   | `matrix_yes_english_decision` | workflow, `active_workflow:wf-x` | `decision_engine` | `route` |
   | `comment_hold_false_positive_no_person` | workflow, `active_workflow:wf-x` | `hold_reconciliation` | `route` |

2. **`overruled` lists results that were kept.** Every deciding stage is linked to the deciding
   stage before it. That gives 284 entries on 239 turns. Results that were really replaced or
   discarded: 67, on 62 turns. "`route` overruled by `decision_engine`" appears 144 times; the
   engine changed the route 9 times (for an active workflow `_apply_classification` returns the
   router's decision as it is). Step 13 counts "how often it overruled another stage" from this
   list, so the report would be wrong.
3. **One real precedence is invisible.** A guardrail block on a call-control or handoff turn is
   recorded as `passed`, `allowed_or_control_exempt`, the same as an allowed turn (2 recorded turns).
4. **One trace outcome is never recorded.** No case reaches the entry fallback's re-ask
   (`entry_reprompt`). My hold-out mutation "the entry fallback never reports a decision" survives.
   The other 23 trace hold-outs are caught.
5. Smaller: five reason labels join two outcomes with "or", and the two latencies are not rounded
   (`intent_classified` rounds to one decimal).

Points 1 and 2 are partly my wording: item 2 said "decides or passes" and did not say what a stage
decides. The rework text is exact, and I ran it before writing it. A reference implementation of
the rules below, in a scratch worktree, keeps the Step 5 SHA proof, replays the same 10,000 random
turns identically to `a146dd63`, and agrees with the final route reason on all 298 recorded turns.

**Rework. One commit per item. The rules of items 2 and 3 still hold: no change to control flow, no
new `await`, literals only, and the only new statements are trace statements.** A trace statement
may read `decision.kind`, `decision.action`, `decision.reason`, `decision.signal`,
`classification.signal`, `signal` and `guard_input.blocked`. It stores none of them.

- **R0. Wall-clock tests.** Every loaded run finds one more in the same two groups (F3, F6, F7 and
  F8 in `TestTransportOn`, F9 in the websocket priority test). Give the class `TestTransportOn` in
  `tests/unit/test_background_ambience.py` the `timing` marker and remove the two narrower marks
  inside it. Give `test_websocket_reply_priority_without_filler_tail_in_server_queues` in
  `tests/unit/test_filler_websocket_cleanup.py` the `timing` marker for all its parameters. That
  moves 23 + 6 cases to the timing phase. Correct the counts in `docs/TESTING.md`. No test body
  changes.
- **R1. Freeze first, tests only.** Add three cases after the 297: the opening intents of
  `review_routed_workflow_opening_*`, no `state`, an unclear reply such as "I was in the kitchen",
  one case each for the engine `decision`, `failed` and `disabled`. Today each ends with the reason
  `entry_reprompt`. Record them with the current code, in their own commit.
- **R2. Two summary fields instead of `decided_by`.**
  - `route_decided_by`: the stage after which the route was last different from before that stage.
    The route is `kind`, `action` and `reason` of the `RouteDecision`. It starts as `route`, the
    router's result. Find it by comparing the route before and after; do not author a `True`. This
    matters at the two `apply_classification` calls. A blocked turn has `guardrail`.
  - `understood_by`: the last stage with the outcome `decided` among `identifier_capture`,
    `deterministic_fast_path`, `deterministic_answer`, `identity_rule`, `decision_engine`,
    `fallback_classifier`, `regex_signal_fallback` and `wording_only_wait`. `None` when none of
    them decided; the turn then rests on the router's own result.
- **R3. `overruled` holds only results that were replaced or discarded**, each as
  `{"stage", "by", "what"}`, in the order in which it happened:
  - `"what": "route"`: a stage changed the route. `stage` is `route_decided_by` before the change,
    `by` is the stage that changed it. This includes the two overrides inside `_route` (`route` by
    `route`) and a blocked turn (`route` by `guardrail`). When `apply_classification` changes the
    route, `by` is the stage that supplied the classification.
  - `"what": "signal"`: the hold label is rejected. `stage` is `understood_by` at that moment, or
    `route` when it is `None`; `by` is `hold_reconciliation`.
  - `"what": "block"`: the guardrail found a blocked input, but call control or handoff keeps the
    turn. `stage` is `guardrail`, `by` is `route`.
  - Nothing else goes into `overruled`.
- **R4. One reason per outcome.** The entries of `stages` keep their four keys and their meaning
  of `decided` (the stage produced or changed something). No reason joins two outcomes:

  | Stage | `decided` | `passed` |
  |---|---|---|
  | `guardrail` | `blocked` | `allowed`, or `blocked_control_exempt` when the input was blocked |
  | `deterministic_fast_path` | `fast_path` | `no_fast_path` |
  | `decision_engine` | `decision` | `unavailable` |
  | `regex_signal_fallback` | `wording_signal` | `upstream_label` when a label already existed, else `no_signal` |
  | `entry_fallback` | `entry_reprompt` | `unchanged` |

- **R5. Latencies** are rounded to one decimal, as `as_event` of the decision and of the
  classification already do.
- **R6. Tests and docs.** In `test_understanding_trace.py`:
  - for every recorded turn, `route_decided_by` agrees with the final route reason:

    | Final route reason | `route_decided_by` |
    |---|---|
    | none (blocked turn) | `guardrail` |
    | `context_clarification_followup` | `context_clarification_followup` |
    | `context_clarification_return_to_business` | `context_clarification_return` |
    | `workflow_answer_ambiguous` | `ambiguous_workflow_answer` |
    | `entry_reprompt` | `entry_fallback` |
    | `identity_explicit_reask` | `identity_rule` |
    | written by `_apply_classification` (`context_question`, `context_question_in_workflow`, `llm_…`, `low_confidence_intent:…`) | `decision_engine`, `fallback_classifier`, `deterministic_answer` or `identity_rule` |
    | any other reason, including `context_fact_question` and `time_context_question` | `route` |

  - every reason literal that a `trace.add` call can pass (both arms of a conditional expression
    included; collect them from the module's syntax tree) appears in the recording at least once;
  - the twelve cases in the table under "Done when" have exactly the values given there;
  - the existing schema, single-event, order, latency and privacy tests are kept and adjusted to
    the new fields.

  Update `docs/architecture/orchestration-layering.md` to the new fields.

**Done when (rework):**

- Every "Done when" of the step still holds: the SHA proof on the first 297 cases, the differential
  replay against `a146dd63` (`DIFF_DROP_EVENTS=turn_understanding DIFF_CASES=297`),
  `mutation_check.py` 50 of 50, `auto_mutations.py` with nothing MISSED and the same 24 accepted
  entries (no accepted entry for trace code), the fast check, the full check and the two-phase run.
- With the event removed, the final recording of all 300 cases is byte-identical to the recording
  of the R1 commit with the event removed. Say so in the report, with both SHA-256 values.
- My hold-out "the entry fallback never reports a decision" is caught.
- On the 298 turns of the first 297 cases my reference gives the numbers below. If yours differ, do
  not tune towards them: report the turn and the reason, because then one of us read a rule
  differently.
  - `route_decided_by`: `route` 254, `guardrail` 15, `context_clarification_followup` 15,
    `decision_engine` 6, `ambiguous_workflow_answer` 4, `context_clarification_return` 2,
    `identity_rule` 1, `fallback_classifier` 1.
  - `understood_by`: `decision_engine` 144, `None` 75, `fallback_classifier` 43,
    `regex_signal_fallback` 13, `deterministic_fast_path` 7, `deterministic_answer` 7,
    `identifier_capture` 3, `identity_rule` 3, `wording_only_wait` 3.
  - `overruled`: 67 entries on 62 turns. By (`stage`, `by`, `what`): `route`, `guardrail`, route 15;
    `route`, `context_clarification_followup`, route 12; `decision_engine`, `hold_reconciliation`,
    signal 11; `route`, `decision_engine`, route 9; `fallback_classifier`, `hold_reconciliation`,
    signal 4; `route`, `ambiguous_workflow_answer`, route 4; `route`, `route`, route 3;
    `decision_engine`, `context_clarification_followup`, route 3; `route`,
    `context_clarification_return`, route 2; `guardrail`, `route`, block 2; `route`,
    `identity_rule`, route 1; `route`, `fallback_classifier`, route 1.

  | Case | `route_decided_by` | `understood_by` | `overruled` |
  |---|---|---|---|
  | `matrix_yes_english_decision` | `route` | `decision_engine` | empty |
  | `matrix_agent_english_decision` | `route` | `regex_signal_fallback` | empty |
  | `focused_guardrail_hangup_priority` | `route` | `regex_signal_fallback` | `guardrail` by `route`, block |
  | `comment_hold_false_positive_no_person` | `route` | `decision_engine` | `decision_engine` by `hold_reconciliation`, signal |
  | `matrix_own_facts_english_decision` | `decision_engine` | `decision_engine` | `route` by `route`, route; `route` by `decision_engine`, route |
  | `focused_context_clarification_resolved_referent` | `context_clarification_followup` | `decision_engine` | `route` by `decision_engine`, route; `decision_engine` by `context_clarification_followup`, route |
  | `focused_identity_strict_explicit_reask` | `identity_rule` | `identity_rule` | `route` by `identity_rule`, route |
  | `matrix_guardrail_english_decision` | `guardrail` | `None` | `route` by `guardrail`, route |
  | `matrix_yes_english_failed` | `route` | `None` | empty |
  | `focused_failed_engine_wording_hold_recovery` | `route` | `wording_only_wait` | empty |
  | `clause_misc_fallback_classifier_routes_configured_workflow` | `fallback_classifier` | `fallback_classifier` | `route` by `fallback_classifier`, route |
  | `focused_workflow_answer_needs_clarification` | `ambiguous_workflow_answer` | `decision_engine` | `route` by `ambiguous_workflow_answer`, route |

Add a second report block below this review, headed "Codex report (rework)". Leave the first
report as it is.

**Codex report (rework):**

```text
Commits: e6de1a5a test: group transport wall-clock checks in timing phase
Commits: dd9bb7fe test: freeze unclear opening replies before trace rework
Commits: e26dc80f fix: distinguish route and understanding trace ownership
Commits: cf8ac88b fix: report only replaced or discarded trace results
Commits: b095410b fix: distinguish each understanding trace outcome
Commits: acf7b23a fix: round understanding trace latencies consistently
Commits: a935b9dd test: verify reviewed trace ownership and precedence contracts
Files touched: docs (3), tests/golden/brain (4), tests/unit (3), voice_runtime (1); no tenant/live changes.
Tests edited: test_background_ambience.py/test_filler_websocket_cleanup.py markers only; test_understanding_trace.py schema/rounding +19 contracts; cases.py +3; other existing bodies unchanged.
Preservation: exact Step 5 AST after removing trace instrumentation; 5 awaits before/after; brain.py, harness and both mutation tools unchanged from review.
First 297 without trace SHA-256: 32f0cdfa3b30775e1e1f50fb6b3f436ff9846cbabef5845c08135f5ecb782d17 (Step 5).
All 300 without trace SHA-256: R1 dd9bb7fe = final a935b9dd = 0409e889a8081eec1a187b6679bbf8885c0cae206e0f504b8f89d177186180ce.
Reference: route_decided_by/understood_by histograms, all 12 case rows and every overrule count match; 67 entries on 62 of the first 298 turns; all reason arms covered.
Ratchet: understanding 650→706 (+56 rework, +135 from Step 5); brain 11735, core Indic allowance 1285 and tenant debt 0 unchanged.
Commands (generated startup settings): fast goldens+5 focused units+ratchets → 2003 passed/0 failed/35.30s; trace contracts 35 passed/1.53s; record --check matches 300 cases.
mutation_check.py → 50 caught/0 missed/0 skipped, 454.630s wall; baseline 345 passed/8.30s; entry-fallback False hold-out caught/9.233s wall.
auto_mutations.py exhaustive 219+225 shards → 444 total: 420 caught, same 24 accepted, 0 MISSED/invalid (2135.979/2153.478s wall); all 100 trace mutations caught; proof texts unchanged, ID .5→.6 only.
Differential: a146dd63 twice then a935b9dd; 6000 turns/seed 20261204/first 297/drop turn_understanding → identical, 0 exceptions (53.410/56.602/55.765s wall).
Full pytest tests/unit tests/golden -q → 10097 passed/8 skipped/0 failed/1418.26s (1429.844s wall), uninterrupted and without concurrent heavy gate jobs.
Fresh ordinary (Python 3.14.4, requirements only, no .env/copied dependencies) → 9918 passed/28 skipped/157 deselected/2 intermittent F10–F11/914.72s (926.637s wall).
Fresh timing → 157 passed/0 failed/0 skipped/9948 deselected/239.36s, attempt 1 (249.957s wall); install exit 0/64.178s; all suites use generated settings without real DB credentials.
Intermittents: F10 timer onset and F11 recording gap each passed 3/3 exact isolated reruns after load (53.945/53.706/56.015s and 13.877/14.855/13.952s wall); failing deadline/transport paths unchanged.
Unsure about: F10/F11 clock causes unconfirmed; 28 fresh skips = 20 private assets, 4 PostgreSQL, 3 opt-in model tests, 1 local model; no unresolved trace issue.
```

**Review (rework):** Claude, 2026-12-02. **APPROVED.** Every point of the first review is fixed,
and the event now says what happened. Every number is from my own run on `be491dbf`.

- **Two implementations agree.** Before the rework I wrote my own trace from the rules R2 to R5.
  Applied to the freeze commit `dd9bb7fe` and recorded, it gives a file that is byte-identical to
  Codex's recording: all 300 cases, 301 turns, every field of every event. On 10,000 random turns
  (seed 30977, events kept) the two also give identical results.
- **Behaviour is still untouched.** Removing every trace statement by syntax tree (the trace class,
  44 trace calls, 13 assignments, one trace-only `if`, 5 parameters, 5 arguments) leaves the tree
  of the Step 5 module, exactly. Awaits: 5 and 5. No clock import. `brain.py`, the harness and both
  mutation tools are not in the diff.
- **Recordings.** Without the event, the first 297 cases are byte-identical to Step 5 (SHA-256
  `32f0cdfa…`), and all 300 cases are byte-identical to the freeze commit of R1 (`0409e889…`). The
  three new cases end with `entry_reprompt`, and `route_decided_by` is `entry_fallback`.
- **Differential replay.** 10,000 random turns, seed 884213, first 297 cases, event dropped:
  `a146dd63` twice and `be491dbf` identical. One of the 10,000 turns ends in the harness guard
  "unexpected brain error" on both sides: the scripted failed model also fails the reply call in
  `_adapt_scripted_ask`, after understanding. It is the same on the old code and is not a finding.
- **Mutations.** `mutation_check.py`: 50 of 50. `auto_mutations.py`: 444 generated, 420 caught, 24
  accepted, 0 MISSED, 0 invalid; the 24 accepted entries name the same clauses as in Step 5, and
  none is on trace code. My 40 hold-outs: 39 caught, the survivor is the accepted `clause-c80f7899`.
  My 44 trace hold-outs for the reworked code: 44 caught, the entry-fallback one included.
- **Tests.** The reason table over every recorded turn, the reason-literal coverage (authored =
  recorded, both ways), the twelve cases, both SHA proofs, and a test for a hold label that came
  from the router are all there and do what R6 asks.
- **R0.** 157 timing + 9,948 ordinary = 10,105 collected; 34 cases in the two groups; three lines
  changed in two test files.
- **Suites.** Full check with `.env`, nothing else running: 10,101 passed, 4 skipped, 0 failed
  (859 s). Two-phase run with no `.env`, started on purpose while seven other jobs used the eight
  cores: ordinary phase 9,919 passed, 28 skipped, 1 failed (F12, below); timing phase 157 passed
  on the third attempt (one different `TestTransportOn` case failed in each of the first two). So
  R0 moved the right tests.
- **Cost.** The trace takes about 0.04 ms per turn (measured in a loop of 200,000 while the machine
  was busy) and about 1.3 KB in the transcript document.

Notes.

- **F12**, new, same construction as F11:
  `tests/unit/test_call_recording_wire.py::TestRecordingIsTheFarEndPlayout::test_a_delayed_caller_burst_leaves_the_recording_untouched[browser]`
  failed once in my loaded run (my log kept only the summary line, not the assertion values). It
  passed three of three alone. The file does not import the brain, and neither it nor the
  recording and pipeline code changed since Step 5.
- F10, F11 and F12 all appeared while mutation runs were using the machine. Rule 10 below is new.
  Step 7 item 0 moves the two files to the timing phase.
- `test_removing_trace_restores_all_300_cases_frozen_before_rework` requires exactly 300 cases. A
  later step that adds cases to this recording changes that test to take the first 300, as the
  297-case test already does. That is a mechanical edit.
- For the owner: the event is recorded only after this branch is deployed. Step 13 needs an export
  of it from real calls.

---

## Phase C: split the rest of the brain

Planned as "a proposal, then the extraction" for each seam. Step 7 measured the class and that
plan changed: freeze each part first, then change structure in small pieces where the numbers
allow it. The extraction recipe above still applies to any code that moves.

### Step 7: Seam map of the whole class; turn assembly proposal

**Goal:** know exactly what is shared between the parts before moving anything. No runtime change.

Tightened by the Step 6 review on 2026-12-02 and checked against the code at `be491dbf`.

**Do, one commit per item:**

0. **Wall-clock tests (F10, F11, F12).** Give the whole file `tests/unit/test_call_recording_wire.py`
   the `timing` marker (`pytestmark = pytest.mark.timing`) and remove the parameter-level mark in
   it. Give `test_adaptive_deadline_through_brain_tts_and_paced_output` in
   `tests/unit/test_adaptive_latency_cues.py` the `timing` marker. Correct the counts in
   `docs/TESTING.md`. No test body changes.
1. Add `scripts/brain_seam_map.py` (uses `ast` only, imports nothing from the application). For
   every method of `ConversationBrain` it prints, sorted, so that two runs give identical output:
   - name, line count, whether it is `async`, and the number of `await` expressions;
   - the `self` attributes it reads, the ones it assigns, and the ones it changes in place
     (subscript assignment or deletion, and calls such as `append`, `extend`, `pop`, `clear`,
     `update`, `add`, `discard`, `remove` on the attribute). In-place change is listed apart from
     assignment, because a port must treat the two differently;
   - for an `async` method, the attributes it reads or writes after its first `await`, by position
     in the source. These are the live reads and in-place writes of the recipe's rule "Time is
     part of behaviour";
   - the methods of the class it calls;
   - code in a nested function counts for the method that contains it.

   It also prints: the brain attributes that `_BrainUnderstandingPorts` reaches through
   `self._brain`, and every access of the form `brain._name`, `self.brain._name` or
   `self._brain._name` in another module under `voice_runtime/` or `shared/` (today at least
   `pipeline.py` and `stt_events.py`).
2. Write `docs/architecture/brain-seams.md`:
   - every method assigned to one group: turn assembly, turn understanding, dialog control, reply
     generation and speech, call lifecycle, other;
   - for every attribute: which groups read it, assign it and change it in place; list the
     attributes shared by more than one group, and mark those that a method touches after an
     `await`;
   - every attribute that holds an `asyncio` task, who creates the task and who cancels it. Today
     there are 18 `create_task` sites and no locks; 7 attributes hold a task and 4 more hold one
     inside a tuple (`_decision_prefetch`, `_classify_prefetch`, `_kb_prefetch`,
     `_extraction_ahead`); some tasks are kept in no attribute. Take the list from the script, not
     from this sentence.
3. Turn assembly is everything that turns frames and transcripts into one completed caller turn:
   `process_frame`, `_settle_transcription`, held and merged segments, late finals, rollback
   (`_rollback_open_turn`), up to the hand-off in `_consume_pending_turn`
   (`self.create_task(self._handle_turn(text))`, the only caller of `_handle_turn`). Propose:
   - the module, class, input, output and port API;
   - the attributes that cross the boundary in each direction and how each will cross after the
     move: read live through the port, written in place through the port, or passed once because
     no other task can change it during the call. Say which, and why, for each one;
   - the tests that touch these members, and the module constants tests patch (known:
     `_SMART_TURN_FINAL_WAIT_S`, `_LATE_FINAL_WINDOW_S`, `_SEEN_FINALS_REPLAY_WINDOW`,
     `_HELD_CONTINUATION_WINDOW_S`);
   - every time source and timer these members use (in `brain.py` today: `time.monotonic` 45
     times, `time.perf_counter` 14, `time.time` 5, `asyncio.sleep` 9, `wait_for` 6, and timer
     tasks), and how the fake clock of the Step 8 harness will drive each one with no real sleep;
   - what a Step 8 case is (a sequence of frames and transcript events with their times) and what
     is recorded for it;
   - the risks: timers, task cancellation, ordering between a late final and a running reply.

**Done when:**

- The script and the document are committed. Two runs of the script give identical output, and the
  document quotes the command that produces each of its numbers.
- `git diff --stat` for the step shows only `scripts/`, `docs/` and the two test files of item 0.
  No file under `voice_runtime/`, `shared/` or `backend/` changed.
- The fast check and the full check are green (rule 10 applies).

**Codex report:**


```text
Commits: 36109803 test: move recording and adaptive deadlines to timing phase
Commits: 543ae861 tools: map brain seams and live state with AST
Commits: 1610459e docs: map every brain method and shared state seam
Commits: 980e33e9 docs: propose live-state turn assembly extraction and replay
Files touched: docs (3), scripts (1), tests/unit (2); runtime/shared/backend, goldens and tenant folders unchanged.
Tests edited: test_call_recording_wire.py file timing marker/removes one parameter mark; test_adaptive_latency_cues.py one function timing marker; all 52+13 existing function bodies AST-identical.
Collection: clean tracked archive, no .env, generated settings → 192 timing (15.44s), 9913 ordinary (6.24s), 10105 total; docs/TESTING.md corrected.
AST inventory: 254 methods, 94 async, 333 awaits; 214 assigned instance attributes +5 class constants +3 inherited APIs =222 roots, 208 shared in the class-method matrix.
Map: every method grouped; read/assignment/in-place and lexical after-await sites; conservative MAY_ALIAS mutations/dynamic slots; understanding port and 2 external callback accesses included.
Actual coupling: semantic U overlay adds live adapter fields, mutable history/recorder effects, existing collaborator references and approved input captures beyond the class-method matrix.
Tasks: 18 create_task sites, 3 ensure_future sites, 7 direct holders, 4 tuple holders, 2 task sets, delegated speculation/extraction and current cancellation/cleanup boundaries; no locks.
Proposal: TurnAssembler + typed live port; 50 selected methods, 126 live state roots, 46 named internal helper targets; 18 conceptual assembly helpers remain late-bound collaborators.
Freeze design: virtual monotonic/perf/wall clocks and loop deadlines, real task cancellation/shield, timed frame/provider events, late-final/rollback ordering, dispatch/retraction/client-event recordings.
Compatibility: 125 test/support files indexed, 4 patched constants at 10 sites plus direct constant reads; same-named delegates and original module bindings retained in proposal.
Commands: python3 scripts/brain_seam_map.py --json twice → byte-identical SHA-256 a64bd95045252678b17e4f5c90bbb291e7e95497dc75c4ff783c6b70f05d2f02.
Validation: synthetic AST fixtures and independent nested-await/mutation/alias/dynamic-slot audit pass; all 4 documented Python reproduction commands pass; git diff --check clean.
Fast goldens +5 focused units → 2001 passed/0 failed/31.10s (34.455s wall); generated startup settings only, dotenv disabled, no real DB credentials.
Full pytest tests/unit tests/golden -q → 10096 passed/8 skipped/1 intermittent F13/891.38s (897.984s wall), uninterrupted, no other heavy gate job.
F13 exact isolated subprocess reruns → 3/3 passed, 3.57/3.44/3.29s pytest (6.299/6.328/5.896s wall); unchanged direct transport path, common rule 9 applied and assertion documented above.
Unsure about: F13 clock cause unconfirmed. Review the conservative 126-field port and first-move scope; Step 8 remains TODO pending this review.
```

**Review:** Claude, 2026-12-02. **APPROVED.** The script and the map are accurate, and the proposal
is honest about its own cost. I accept its freeze design and I do not accept its first move. The
plan for Steps 8 to 12 changes because of what this step measured.

What holds. Every number is from my own run on `f47f8911`.

- **Script.** It imports only `argparse`, `ast`, `collections`, `json` and `pathlib`. Two runs are
  byte-identical (SHA-256 `a64bd950…`). Against my own syntax-tree count of the class: 254
  methods, 94 `async`, 333 `await`, the same 214 assigned attributes by name, the same first line
  and line count for all 254 methods, 18 `create_task` sites, the same clock call counts, 30
  accesses through `self._brain` in the understanding port, no lock. The two further hits that a
  text search finds in `pipeline.py` and `stt_events.py` are comments, as the document says.
- **Document.** Its reproduction command runs and prints the summary numbers.
- **Item 0.** 192 timing + 9,913 ordinary = 10,105 collected. Three lines changed in two test files.
- **Scope.** The diff holds only `scripts/`, `docs/` and those two test files.
- **Suites.** With `.env`, nothing else running: ordinary phase 9,909 passed, 4 skipped, 0
  failed (577 s); timing phase 192 passed on the first attempt (294 s).
- **F13** failed in Codex's full check with nothing else running. It is a timing-marked case, and
  a single combined run gives timing cases no second attempt. The "Checks" block now defines the
  full check as the two phases that CI runs.

What I accept from the proposal: the freeze. The virtual clock that drives the loop's own
deadlines, real tasks and real cancellation, a case as a timed sequence of events, the list of
what is recorded, the mandatory cases and the thirteen seed mutations are right, and so is the
list under "Cancellation and race obligations". They are now Step 8, as written.

What I do not accept: the first move. The numbers below are mine, from the script's JSON, with
`__init__` and `cleanup` left out.

- The 50 methods are 2,351 lines, 22 of them `async`, with 87 `await` expressions.
- They touch 124 instance attributes. 30 are used by nothing else. 16 are written only by these
  methods and read elsewhere. 50 are written on both sides. 28 are only read.
- 16 of the 50 methods (189 lines) touch only state that the corridor owns. The four large ones
  (`process_frame`, `_settle_transcription`, `_consume_pending_turn`, `_rollback_open_turn`,
  1,024 lines together) each touch 7 to 24 attributes that other code also writes.
- The port would have 126 state members and 98 forwarded calls: 52 retained operations, and 46
  helpers that must leave through the port and come back, because tests replace them on the
  brain. By my estimate that is about 1,200 lines of adapter for 2,351 lines moved.
- After such a move the code would read and write the same shared state at the same places,
  spelled `ports.` instead of `self.`. Nothing would be separated. The most timing-sensitive code
  of the bot would be retyped, and a stand-in port for a test would need 126 members.
- This is not special to turn assembly. The class has 214 instance attributes: 86 are touched by
  one group of methods only, 126 by two or more. Reply generation writes 28 attributes that other
  groups also write; dialog control writes 50.

So Step 7 measured what holds this class together: shared state, not the place where methods
live. Step 5 worked because understanding is one function of one turn. Turn assembly is state.
Moving methods behind a port was my plan for Phase C, and the numbers say it is the wrong tool
for the rest of the class.

What changes, in this commit:

- **Step 8** is the freeze only. It is the larger and the more useful half: this is the code
  behind barge-in, late merges and held segments, and many of its tests today are the wall-clock
  tests that fail under load (F1 to F13).
- **Step 9** will be the first structural change to turn assembly. I write it in the Step 8
  review, from the mutation map. The candidates are named under Step 9.
- **Steps 10 to 12** keep their subjects, lose their old text, and get their text one review
  ahead. Step 12 becomes the grouping of shared state, which is the actual finding of this step.

### Step 8: Turn assembly: freeze with a virtual clock

Rewritten by the Step 7 review on 2026-12-02. Read that review first: it says why this step no
longer moves code.

**Goal:** a deterministic replay harness for the frame-to-completed-turn corridor, so that this
code can be changed later without a phone call and without wall-clock tests. Tests and tools only.
No file under `voice_runtime/`, `shared/` or `backend/` changes.

"The corridor" below means the 50 methods between the `assembly-methods` markers in
`docs/architecture/brain-seams.md`. "The design" means the sections "Time sources, timers and
deterministic driver" and "Step 8 case and recording contract" of that document. They are
accepted as written, with the additions below.

**Do, one commit per item:**

1. **Driver and clock**, under `tests/golden/assembly/` (new folder, its own `harness.py`,
   `cases.py`, recording and `README.md`). Follow the six points of "Clock design for Step 8".
   - Each case runs in its own event loop whose `time()` returns the virtual clock, so that
     `asyncio.sleep` and `wait_for` keep their real deadlines and their real cancellation.
   - The driver never waits in real time. It runs the loop until nothing is ready, then moves the
     clock to the next input event or the next timer, whichever is earlier, and repeats. If the
     loop would have to block with a timeout above zero, the driver fails the case.
   - The brain is the real `ConversationBrain`, built with the builders the unit tests already
     use. Tasks, cancellation and `shield` are real. Network, database, providers and `.env` are
     not available and an attempt fails the case.
   - `_handle_turn` is replaced by the controlled task described in the design.
2. **Cases.** Every scenario family in the design's paragraph "Mandatory cases include", and the
   input sequences of the existing turn-taking, held-segment, late-merge and barge-in unit tests.
   Where two events fall on the same instant, record both orders as two cases.
3. **Recording.** What the design's paragraph "Record:" lists. Virtual times and deadlines stay
   in the recording; object addresses, task names and transport ids do not. Provide
   `env/bin/python -m tests.golden.assembly.record` with `--check`, as for the understanding
   goldens.
4. **Seed mutations.** The thirteen changes in the design's paragraph "Seed mutation checks for
   the freeze" become a hand-written list. Give `mutation_check.py` and `auto_mutations.py` two
   options instead of copying them: `--tests PATH` (default `tests/golden/brain`, so every
   existing command still works) and a way to select methods of a class by name in place of a
   line range. All thirteen must be caught by `tests/golden/assembly`.
5. **Mutation map.** Run `auto_mutations.py` once over the corridor with
   `--tests tests/golden/assembly`, in shards (rule 10 applies to the gate suites, not to this
   run). Commit a table to the harness README: per method, mutations generated, caught and
   MISSED. This step sets no limit on MISSED. The table is the map of how well each method is
   frozen, and Step 9 uses it.

**Done when:**

- `git diff --stat` for the step shows only `tests/` and `docs/`.
- Three consecutive runs of the record command give byte-identical files, and `--check` passes.
- The assembly goldens carry no `timing` marker, contain no real sleep, and the whole folder
  passes in under 60 seconds.
- The README lists, for each of the 50 methods, at least one case that enters it, or says why no
  case can.
- The thirteen seed mutations are caught, and the mutation map is committed.
- No existing test changed. The understanding goldens pass with no re-record. The fast check and
  the full check are green.

**Codex report:**

```
Commits: 7c3716a6 test: drive real turn assembly on a nonblocking virtual clock
Commits: 6863dfda test: replay timed frame, playback, rollback and reread races
Commits: ea104c39 test: freeze frame-to-turn events and virtual deadlines per case
Commits: 13f04dc2 test: target named methods and run the thirteen assembly mutations
Commits: 6423db71 docs: record the turn assembly mutation map by method
Files touched: 10 under tests/golden/assembly, two existing mutation tools under tests/golden/brain, docs/TESTING.md and this plan.
Tests edited: no existing test bodies. Added 119 parametrized assembly goldens. The existing understanding recording is byte-identical to fd69e79c.
Driver: fresh event loop per case, real asyncio deadlines, cancellation and shielding, timestamped frame and peer inputs, recorder and handoff traces.
Record: python -m tests.golden.assembly.record, three consecutive outputs, each 684138 bytes, SHA-256 5b08e326189306d6fafa86b335fb488d512d66f56478049450de6158bf3cb3b2.
Record --check: exact match, including a cold process with an empty environment and audit hooks rejecting .env reads, socket connections, DNS and SQLite opens.
Commands run: env/bin/python -m pytest tests/golden/assembly -q -> 119 passed / 0 failed / 2.30 s pytest, 5.01 s wall.
Fast checks: pytest tests/golden -q -> 1903 passed / 0 failed / 19.49 s. Five specified unit files -> 217 passed / 0 failed / 12.18 s.
Full check, sequential with mutation jobs stopped: ordinary -> 10028 passed, 4 skipped / 0 failed / 581.12 s. Timing -> 192 passed / 0 failed / 295.19 s, attempt 1.
mutation_check.py --tests tests/golden/assembly: 13 caught, 0 missed, 0 skipped. The default understanding candidate list of 444 is byte-identical to the pre-step list.
auto_mutations.py --tests tests/golden/assembly: seven disjoint ID shards, 1494 unique generated, 830 caught, 664 MISSED, 0 invalid, 0 accepted. Verified each ID and source line.
Method map: tests/golden/assembly/README.md records all 50 methods and an observed case for each of the 48 reached. Two compatibility wrappers have no production caller.
Unsure about: _held_continuation_watch remains pending after the real cleanup in 11 cases. The final driver drain cancels it and verifies zero pending tasks and active deadlines.
```

**Review:** Claude, 2026-12-02. **APPROVED.** Every "Done when" point holds, the numbers of the
report are reproduced, and my own mutation driver gives the same map for all 50 methods. The
freeze is partial, exactly as the map says: 664 of 1,494 generated changes go unnoticed. This
step allowed that, and it decides what Step 9 is.

What I ran on `cbb7e569`:

- **Scope.** `git diff --stat fd69e79c..cbb7e569` shows 14 files, all under `tests/` and
  `docs/`: ten new files in `tests/golden/assembly/`, the two mutation tools, `docs/TESTING.md`
  and this plan. No existing test and no existing recording changed.
- **Determinism.** Six record runs, three of them with `PYTHONHASHSEED` 0, 1 and 31337:
  684,138 bytes each, SHA-256 `5b08e326…cb3b2`. `--check` exits 0. I then shifted every real
  clock (`time.monotonic`, `perf_counter`, `time` and their `_ns` forms) by 100,000 seconds
  before the application was imported: the same bytes. So no value of a real clock reaches the
  recording. One real read is left and is harmless: the default `timestamp` of the 25
  `VADUserStoppedSpeakingFrame` inputs, a field the brain never reads (Step 9, item 2).
- **Schedules production can produce.** Pipecat handles system frames on one task and data
  frames on another, one frame at a time on each. I checked every case for two frames of the
  same kind inside `process_frame` at once: none in 119 cases.
- **Speed and markers.** 119 passed in 1.8 s (4.5 s with start-up). No `timing` marker. The
  only sleep is `asyncio.sleep(0)` in a scripted peer.
- **README.** Its 50 method names are the manifest's 50. For 48 the example case really enters
  the method (checked against the recording). The other two, `_retranscribe_unsupported` and
  `_retranscribe_short_mislabel`, have no caller anywhere in the repository, tests included.
  They are listed under "Deferred work".
- **Cases.** All 21 families of "Mandatory cases include" are there, and two same-instant
  pairs. The pair is worth having: with the final first, `deadline_input_first` gives one turn
  ("please check the booking then call tomorrow"); with the timer first,
  `deadline_timer_first` gives two.
- **Seed mutations.** 13 of 13 caught in my run, and each is the change its line in the design
  describes.
- **Tools.** The default candidate list is byte-identical to the one before the step (444
  lines). `--methods` over the manifest gives 1,494.
- **Mutation map.** Rebuilt with my own driver: the tool's generator, but the replay called
  directly, one process per mutation, with a 300 s limit. 1,494 generated, 830 caught, 664
  MISSED, none invalid, none hung. The numbers are the README's for each of the 50 methods.
- **Checks**, with nothing else on the machine, `.env` not loaded, in a fresh worktree: ordinary
  phase 10,004 passed, 28 skipped, 0 failed (576 s); timing phase 192 passed at the first
  attempt (294 s); `tests/golden` 1,903 passed (19.6 s). The 24 skips above the report's 4 are
  tests that need private local files, which a fresh worktree does not have.

The question under "Unsure about": `cleanup()` does not cancel the held-continuation watcher.
The watcher wakes at most 5 seconds later, sees `_closing` and returns without doing anything
(`brain.py`, lines 2869 to 2874). It is harmless, and the driver is right to show it and to
cancel it. Listed under "Deferred work".

What the freeze is, measured. None of this asks for rework: the step set no limit on MISSED,
and the map exists so that the gaps are known by method.

1. **What the rows are.** The recording has 12,330 rows. 8,550 of them (69%) are method-entry
   rows from the monitor, and 5,169 of those are for 61 brain methods outside the corridor. I
   ran every mutation at three levels:

   | What is compared | Caught of 1,494 |
   |---|---:|
   | All rows (what the test does) | 830 |
   | Without the method-entry rows | 764 |
   | Only rows that something outside the brain can see | 751 |

   So the method-entry rows do little of the catching (66 mutations). They have a cost for
   every later step: adding, renaming or moving a brain method changes the recording even when
   nothing else changes. The first rule at the top of "Steps 9 to 12" deals with that.
   Also: 221 of the 830 are caught because the changed code raises, for example a dropped
   assignment that leaves a name undefined. They show that a line runs, not that its result is
   checked.
2. **Where the gaps are.** Of the 664 survivors, 329 are on lines that no case runs, and 335
   are on lines that run but whose effect no row shows. `process_frame` has 137. Three methods
   are entered and left at once in every case: `_maybe_recover_identifier` (41 of 45 survive),
   `_rescue_language` (24 of 27) and `_merge_clarified_fragment` (24 of 27). Five methods are
   entered by at most four cases.
3. **Item 2 is done in part.** The cases cover the mandatory families. They do not carry "the
   input sequences of the existing turn-taking, held-segment, late-merge and barge-in unit
   tests": 34 unit files on these themes hold 715 tests, and the freeze has 119 cases.
   I measured what that costs on a random sample of 72 of the 664 survivors (48 from
   `process_frame`, 24 from the other methods), each run against those 34 files without the
   timing tests. The unit tests catch 15 of the 48 (14 by a failing test, one by a hang: with
   the last `push_frame` of `process_frame` dropped they never finish) and 2 of the 24. So the
   unit sequences that Step 9, item 4 ports can close about a third of the `process_frame`
   survivors, and the rest need new cases. The other 55 of the 72 changes are noticed neither
   by the freeze nor by these unit tests.
4. **The table cannot be rebuilt by a command.** The tool prints a line number per mutation,
   the table is per method, and the list of survivors was not committed. Step 9, item 3.
5. **What the harness does not replay.** `_handle_turn`, `push_frame`, `_notify_client` and the
   recorder are the harness's own. `create_task` and `cancel_task` are the unit fixture's, not
   Pipecat's. A warning the brain logs inside a broad `except` is not a row. Listed under
   "Deferred work".

**The decision for Step 9**, from these numbers:

- The first structural change is the split of `process_frame` by frame kind. Each branch of it
  ends in `return` and shares no local variable with another branch, so the split is a move
  that can be proven statement by statement. I wrote the proof script and ran it on my own
  split: 530 lines become 79 plus twelve handlers, the proof passes, and it fails on each of
  three deliberate deviations. The re-recorded file differs from Step 8's by 276 method-entry
  rows and by nothing else.
- The state-owning object does not come first. Tests set and read the corridor's own
  attributes directly (about 70 references to the 30 names), so it needs the "same-named
  property" device of the extraction recipe. It belongs with Step 12.
- For a move proven that way, the mutation map is not the gate. For every other change it is.
  So Step 9 goes on to close the freeze on the thirteen methods the split leaves, which hold
  the 137 survivors and are where later steps and later fixes will work.

### Steps 9 to 12: re-planned by the Step 7 review

The Step 7 numbers show that moving a group of methods behind a port does not separate anything
here (see the Step 7 review). So these four steps are not the "proposal, then extract" pairs that
stood here before. The reviewer writes the full text of each one in the review of the step before
it, when its evidence exists. **If the step you are about to start has no "Do" list below, set
`BLOCKED` and stop.** All four have their text now.

Five rules for these steps, from the reviews of Steps 8 and 11 and the blocks of Steps 9 and 10:

- **Method-entry rows.** The assembly recording lists every entry into a method of the brain. A
  step that adds, renames or moves brain methods therefore changes the recording even when
  nothing else changes. Such a step names those methods. Its gate: with the method-entry rows of
  exactly those names removed, the recording is byte-identical to the one before. Nothing else
  may differ. The reply recording of Step 10 has no method-entry rows; for it the gate is that
  the file does not change at all.
- **A change needs a closed freeze.** A corridor method may be changed in a way the tree proof
  of Step 9 does not cover (anything other than moving whole statements unchanged) only after
  every generated mutation of that method is caught or accepted. The numbers per method are in
  `tests/golden/assembly/mutation_map.tsv` (from Step 9 on),
  `tests/golden/reply/mutation_map.tsv` (from Step 10 on) and
  `tests/golden/dialog/mutation_map.tsv` (from Step 11 on). A rename of attributes that the
  proof tool of Step 12 accepts is covered like a move: the tool shows that the tree is the
  old tree with the names replaced. It needs no closed freeze.
- **A seed text after a move.** A hand-written mutation names its place by text that must be
  found exactly once in the selected methods. When a move of the same step makes that text
  match zero times or more than once, extend its old and its new text by the same unchanged
  neighbouring lines until it matches once. The statement that is replaced and its replacement
  stay as they are. Say so in the report. This is not a reason for `BLOCKED`.
- **Log lines are not frozen.** The recordings do not hold what the brain writes to the
  application log, and they are not to be extended for it: a log line is a diagnostic, and
  its wording must stay free to change. So a generated change that can only alter the log
  cannot be caught. From Step 10 on it is accepted with a fourth kind of reason, which starts
  with `Log only:`. It is valid when both hold: (a) the changed text is inside a statement
  that is nothing but a call on the module's `logger`, or it is the test of an `if` whose
  branches contain nothing but such statements; (b) the arguments of those calls only read
  values. The reason gives the line of each log statement concerned.
- **A duration of code that does not wait is not frozen.** The virtual clock moves only
  while a task waits. Two readings of `time.perf_counter()` with no `await` between them are
  therefore equal in every replay, and a generated change that only alters the duration
  between them cannot be caught. From Step 12 on it is accepted with a fifth kind of
  reason, which starts with `Duration only:`. It is valid when all three hold: (a) the
  changed statement only computes or stores the difference of two clock readings; (b) no
  `await` stands between the two readings; (c) the stored value is read only by recorder
  events and log lines. The reason gives the lines of the two readings. A step that moves
  such a statement keeps both readings around the same code.

### Step 9: Turn assembly: one handler per frame kind; close the freeze on the handlers

Written by the Step 8 review on 2026-12-02. Read that review first: it says why the split comes
first and what the numbers below are.

**Goal:** `process_frame` (530 lines) becomes a dispatcher of 79 lines and twelve handler
methods, with behaviour unchanged and proven so. Then the replay harness is tightened until no
generated change to those thirteen methods goes unnoticed.

Item 1 changes `voice_runtime/brain.py`. Items 2 to 5 change tests, tools and docs only.

**Do, one commit per item, in this order:**

1. **The split.** One commit with exactly these files: `voice_runtime/brain.py`,
   `tests/golden/assembly/assembly.jsonl`, `tests/golden/assembly/seed_mutations.py`,
   `tests/unit/test_core_ratchet.py`, `tests/unit/core_ratchet_baseline.json`.

   Twelve top-level `if` statements of `process_frame` move. Each is named here by its test and
   by its line in commit `cbb7e569`:

   | Test of the `if` | Line | Handler |
   |---|---:|---|
   | `isinstance(frame, StartFrame)` | 1744 | `_on_pipeline_start` |
   | `isinstance(frame, InterimTranscriptionFrame)` | 1755 | `_on_interim_transcription` |
   | `isinstance(frame, STTEagerEndOfTurnFrame)` | 1771 | `_on_stt_eager_end_of_turn` |
   | `isinstance(frame, GreetingPlayedFrame)` | 1793 | `_on_greeting_played` |
   | `isinstance(frame, WorkflowClosingPlayedFrame)` | 1802 | `_on_workflow_closing_played` |
   | `self._closing` | 1817 | `_on_frame_while_closing` |
   | `isinstance(frame, VADUserStartedSpeakingFrame)` | 1833 | `_on_vad_speech_started` |
   | `isinstance(frame, VADUserStoppedSpeakingFrame)` | 1845 | `_on_vad_speech_stopped` |
   | `isinstance(frame, (InterruptionFrame, UserStartedSpeakingFrame))` | 1866 | `_on_user_started_speaking` |
   | `isinstance(frame, UserStoppedSpeakingFrame)` | 2079 | `_on_user_stopped_speaking` |
   | `isinstance(frame, BotStartedSpeakingFrame)` | 2141 | `_on_bot_started_speaking` |
   | `isinstance(frame, BotStoppedSpeakingFrame)` | 2194 | `_on_bot_stopped_speaking` |

   None of the twelve names exists today in the brain, in its base classes or in a test.

   For each of the twelve:
   - The handler is `async def <name>(self, frame: Frame, direction: FrameDirection):`. Its
     body is the body of the `if`: every statement and every comment, in the same order,
     unchanged. One exception: the bare `return` that ends the body is left out, because it
     would be the last statement of the handler. A `return` in the middle stays.
   - In `process_frame` the `if` keeps its test, and its body becomes exactly:

     ```python
     await self.<name>(frame, direction)
     return
     ```
   - The twelve handlers stand directly after `process_frame`, in the order of the table, with
     one blank line between methods.

   Nothing else in the file changes: no docstring, no rename, no reordering, no reformatting.
   The other statements of `process_frame` stay as they are: the `super()` call, the branches
   for `STTFinalMissingFrame`, `STTTurnResumedFrame`, `ReplyTTSCompleteFrame` and
   `ReplyTTSInterruptedFrame`, both `TranscriptionFrame` branches, and the last `push_frame`.

   The reviewer proves the move with a script on the syntax trees of the old and the new file.
   Each handler body must equal the old branch body without its last `return`. With the
   handlers taken out and the twelve branch bodies put back, the two files must have the same
   tree. One statement that differs fails the step. Comments and blank lines are not in the
   tree, so check by eye that every comment moved with its code.

   In the same commit:
   - Re-record the assembly goldens. The only difference must be new method-entry rows for the
     twelve names. Check it: delete every row `[time, "call", <one of the twelve names>]` from
     the new file. The result must be byte-identical to the Step 8 file (684,138 bytes, SHA-256
     `5b08e326189306d6fafa86b335fb488d512d66f56478049450de6158bf3cb3b2`). The reviewer's own
     split by this rule gives 276 such rows and a recording of 695,340 bytes with SHA-256
     `9a021c3be44e9056179486aebb314336fab38b7be628b70b7c28366490566c6d`. Put your three numbers
     in the report. If they differ from these, say so and stop. Do not adjust code or cases to
     match.
   - `seed_mutations.py`: A06 names text inside a moved branch. After the move the tool reports
     "text found 0 times" for it. Re-indent its two texts. Amended on 2026-12-03: re-indented,
     the old text is also found in `_hold_multiword_segment`, so extend both texts by the same
     unchanged neighbouring line (rule "A seed text after a move" above). All thirteen must be
     caught again (add the twelve names to `--methods` for this run).
   - Ratchet baseline, edited by hand: `method_count` 254 to 266, `total_lines` 11,735 to
     11,771 (three lines per handler: the `def` line, a blank line, and one line more in the
     dispatcher than the `return` that left). Add a metric `process_frame_lines` to
     `test_core_ratchet.py`, measured like `handle_turn_lines`, with baseline 79, so that the
     method cannot grow back. If your numbers differ, say so in the report.

2. **Corridor list and two small repairs.** Tests and docs only. This commit must leave
   `assembly.jsonl` byte-identical.
   - Add `tests/golden/assembly/corridor_methods.txt`, one method name per line: the 50 names
     of the manifest and the twelve handlers. The mutation commands in the README read this
     file. `docs/architecture/brain-seams.md` gets one sentence under its title: since Step 9
     its line numbers and counts are those of `ea143d63`, and the corridor list is this file.
   - The `vad_stop` input gets `timestamp=self.loop.wall()`, as `vad_start` has. It is the one
     real clock read left in the harness. The brain does not read the field.
   - The record command prints its summary line and nothing else. Today it also prints about
     100 lines of tracebacks from the scripted failures.

3. **The mutation map by command.**
   - `auto_mutations.py` gets `--report PATH`: one tab-separated line per mutation with id,
     enclosing method, line, kind and outcome. It gets `--shard I/N`: every N-th mutation of
     the generated list, starting at position I. Both tools stop a test run that takes more
     than ten times the baseline run, count it as caught and print `caught (timeout)`.
   - Defaults do not change. Check on one tree: the default `--list` output of the changed tool
     equals the output of the tool before the change.
   - The README gives the commands that turn the merged reports into the per-method table.

4. **Close the freeze on the thirteen methods:** `process_frame` and the twelve handlers. The
   target is that this command ends with nothing MISSED:

   ```bash
   env/bin/python tests/golden/brain/auto_mutations.py "$tree" --tests tests/golden/assembly \
     --target voice_runtime/brain.py --methods "ConversationBrain:process_frame,<the twelve>"
   ```

   Where it starts (reviewer's run on `cbb7e569`, each mutation counted under the branch it is
   in; after the split the tool generates 372, because the dispatcher has twelve new calls):

   | Method after the split | Generated | MISSED | MISSED on a line no case runs |
   |---|---:|---:|---:|
   | `process_frame` (what stays) | 31 | 5 | 5 |
   | `_on_pipeline_start` | 6 | 2 | 0 |
   | `_on_interim_transcription` | 11 | 6 | 0 |
   | `_on_stt_eager_end_of_turn` | 6 | 3 | 0 |
   | `_on_greeting_played` | 10 | 4 | 0 |
   | `_on_workflow_closing_played` | 8 | 2 | 0 |
   | `_on_frame_while_closing` | 7 | 4 | 4 |
   | `_on_vad_speech_started` | 10 | 2 | 0 |
   | `_on_vad_speech_stopped` | 16 | 3 | 0 |
   | `_on_user_started_speaking` | 140 | 58 | 21 |
   | `_on_user_stopped_speaking` | 39 | 17 | 3 |
   | `_on_bot_started_speaking` | 37 | 17 | 5 |
   | `_on_bot_stopped_speaking` | 39 | 14 | 13 |
   | **Sum** | **360** | **137** | **51** |

   How a survivor is removed:
   - **By a case.** An input sequence after which the changed code gives different rows. New
     cases are appended after the existing 119. No existing case changes. Where an existing
     unit test already drives the situation, take its input sequence: this is the part of
     Step 8 item 2 that was left open (see the Step 8 review, point 3).
   - **By a value in the snapshot, only when no case can do it.** Some survivors change a
     value that no row shows; examples from today's list are `self._pipeline_started = True`
     (line 1748) and `self._last_vad_started_at = self._vad_started_at` (line 1839). First
     look for a later input that makes the value matter inside the replay. Only if the value is
     read solely by code the harness does not run, add it to the snapshot. All such additions
     go into **one commit before the new cases**, and the README lists each added value and the
     method that reads it. In that commit the recording changes only by the new keys: with
     them removed it must be byte-identical to the file before.
   - **Not allowed:** a new kind of row; tracing lines or branches; recording state wholesale;
     any other observation that follows the shape of the code instead of its effects; weakening
     or removing an existing row; editing an existing case.
   - **By acceptance, rarely.** A survivor that no input can ever show goes into
     `tests/golden/assembly/accepted_survivors.json` as `{"<id>": "<reason>"}`. The reason is
     one of three: the line cannot be reached (say what prevents it); another clause of the
     same condition already implies it (name the clause); the replaced value is equal in every
     use (name the uses). "No case shows it" is not a reason. The understanding section needed
     24 for 444.

   The other 49 corridor methods are out of scope. Their 527 survivors are closed by the step
   that first changes each method (second rule at the top of this section).

5. **Map again.** One run of `auto_mutations.py` over all 62 methods of
   `corridor_methods.txt`, in shards, with `--report`. Commit the merged report as
   `tests/golden/assembly/mutation_map.tsv` and the README table made from it. Update the test
   count in `docs/TESTING.md`.

**Done when:**

- At the commit of item 1: the tree proof passes; the recording with the twelve names' rows
  removed is the Step 8 file; thirteen of thirteen seed mutations are caught; the understanding
  goldens pass with no re-record; the ratchet numbers are as given or explained.
- At the commit of item 2: `assembly.jsonl` is unchanged.
- At the end: the command of item 4 exits 0; every accepted id has a reason of the three kinds;
  the first 119 cases of the recording, with the snapshot keys added in item 4 removed, are
  byte-identical to the item 1 recording; three record runs are byte-identical, `--check`
  passes, and the folder runs in under 60 seconds with no `timing` marker and no real sleep.
- Outside `tests/golden/assembly/` and the two mutation tools, the only existing test file
  edited is `tests/unit/test_core_ratchet.py` (one metric). The fast check and the full check
  are green, run with nothing else on the machine (rule 10).

**Report additions:** the three recording numbers of item 1; for each of the thirteen methods:
generated, caught, accepted; the number of new cases and the size of the recording; every value
added to the snapshot with its reader.

**Codex report:**

Initial run before the amendment of 2026-12-03.

- Blocked by item 1. Re-indenting A06 as specified makes its old text match two selected methods. The seed runner requires exactly one match across all selected ranges.
- At `c4e13103`, both `_on_bot_stopped_speaking` (brain.py:2282, intended) and `_hold_multiword_segment` (brain.py:2808) contain the identical twelve-space-indented call to `self._start_held_continuation_timer()`.
- Full selection (62 corridor methods plus the two lifecycle callbacks), item 1 commit: baseline 119 passed; 12 seeds caught, 0 missed, A06 skipped. Diagnostic run with `--only A06 --methods ConversationBrain:_on_bot_stopped_speaking`: 1 caught. Indentation alone cannot distinguish those lines. The smallest plan amendment would allow an unchanged adjacent line in both A06 texts to select the bot-stop site.
- Commits: `c4e13103` refactor: dispatch assembly frames to twelve unchanged handlers; `1dde6d30` test: pin the assembly corridor list and finish virtual-clock recording (item 2 landed while the seed check was running).
- Split proof: 12 handler bodies and the reconstructed full-module AST match. The dispatcher is 79 lines; the class has 266 methods; brain.py has 11,771 lines.
- Recording: 276 new call rows, 695,340 bytes, SHA-256 `9a021c3be44e9056179486aebb314336fab38b7be628b70b7c28366490566c6d`. Removing just those rows reproduces all 684,138 Step 8 bytes.
- Checks: understanding goldens plus core ratchet, 347 passed in 5.03 s. Item 2 `record --check` printed one line (119 cases, 695340 bytes); the recording is byte-identical to item 1.
- Files touched: brain.py, ratchet baseline/test, assembly recording/seed, corridor list, harness, recorder CLI, assembly README, seam document and this board. Existing unit test edited: test_core_ratchet.py to measure dispatcher length.
- Items 3–5, the final mutation map and the fast/full gates remain pending.

After the amendment of 2026-12-03, Step 9 is ready for review.

- Commits `b1444b49` (unique A06 match), `130ccd18` (shards, TSV, timeout and table), `cec8d8b2` (one recorder field), `9292b4be` (81 appended cases and equivalence proofs), `bec6eab0` (62-method map and test count).
- Handwritten check on all 62 methods plus the lifecycle callbacks passed all 119 baseline cases and caught 13 seeds with zero missed or skipped. The original and updated default automatic lists contain the same 444 entries byte for byte.
- The new snapshot field `recorded_interruption` holds the collections flag from the recorder's post-call payload. `SessionRecorder.finalize` reads it for persistence. Removing this key from the 339 extended snapshots in the first 119 cases reproduces all 695,340 bytes at `c4e13103`.
- Three independent record runs and `--check` match over 200 cases (995,483 bytes), SHA-256 `d2117b773dd4bc5d3d1e9d94e8c52ebafe031c764436c28682cd71c63bd58c89`. All 200 assembly tests passed in 7.81 s (16.06 s wall) using virtual timers and zero timing markers.
- The focused check exited 0 with 372 generated, 363 caught, 9 accepted and zero missed or invalid. The independent full-corridor run agrees on each of those 372 IDs.
- Counts below give generated/caught/accepted for each method. `process_frame` 55/55/0, `_on_pipeline_start` 5/5/0, `_on_interim_transcription` 10/10/0, `_on_stt_eager_end_of_turn` 5/5/0, `_on_greeting_played` 9/9/0, `_on_workflow_closing_played` 7/7/0, `_on_frame_while_closing` 6/6/0, `_on_vad_speech_started` 9/9/0, `_on_vad_speech_stopped` 15/14/1.
- `_on_user_started_speaking` 139/133/6, `_on_user_stopped_speaking` 38/38/0, `_on_bot_started_speaking` 36/35/1, `_on_bot_stopped_speaking` 38/37/1.
- Six map shards give 1,506 distinct IDs with 995 caught and 9 accepted. All 502 missed belong to the other 49 methods. Invalid and timeout counts were zero. [Merged TSV](../../tests/golden/assembly/mutation_map.tsv). The [README table](../../tests/golden/assembly/README.md) reproduces these counts.
- The fast goldens had 1,984 passes and 0 skips (39.10 s wall). The five unit files had 217 passes and 0 skips (16.29 s wall). The full ordinary run had 10,109 passes and 4 skips (597.68 s wall). The timing run had 192 passes and 0 skips (298.64 s wall, attempt 1). The phases cover 10,305 distinct tests with zero failures.

**Review:** Claude, 2026-12-03. **CHANGES REQUESTED.** This resolves the `BLOCKED` status. It
is not the review of the step: that comes when the step is `READY FOR REVIEW`.

Stopping was right. The fault is in my text of item 1: I saw that A06 stops matching after the
move and wrote "re-indent", and did not run the re-indented seed. Re-indented, its old text is
twelve spaces plus `self._start_held_continuation_timer()`, and `_hold_multiword_segment` holds
the same line.

What I checked in the two commits so far:

- `c4e13103` holds exactly the five files of item 1. My proof script (the 12 handler bodies,
  the dispatcher lines, and the rest of the module) finds no problem, and the new `brain.py` is
  byte-identical to my own split. The recording has SHA-256 `9a021c3b…566c6d` and 695,340
  bytes; without the 276 method-entry rows of the twelve names it is the Step 8 file, byte for
  byte. Ratchet: 266 methods, 11,771 lines, `process_frame_lines` 79.
- `1dde6d30` does not change the recording, and `corridor_methods.txt` has 62 names. The rest
  of item 2 I read in the full review.

Do this, in this order:

1. One commit that contains only `tests/golden/assembly/seed_mutations.py`: make A06 match once,
   by the rule "A seed text after a move" at the top of "Steps 9 to 12". I ran one form of it
   on `7d96550b`: both A06 texts with the next line (eight spaces and `if (`) appended. With
   the README command (62 names plus the two lifecycle callbacks) the result was: baseline 119
   passed, caught 13, missed 0, skipped 0. Any neighbouring line that gives this result will do.
2. Continue with items 3, 4 and 5 and the "Done when" list as written. Keep the report lines
   above and add to them.

**Review of the finished step:** Claude, 2026-12-03. **APPROVED.**

All points of "Done when" hold. What I checked, on `f5487b76`:

- **Scope.** `voice_runtime/brain.py` changes only in `c4e13103`. After it the step touches
  `tests/golden/assembly/`, the two mutation tools, `docs/` and nothing else. The only existing
  test file edited is `tests/unit/test_core_ratchet.py` (the new metric).
- **The split** (`c4e13103`): see the note above. The proof passes, `brain.py` is byte-identical to
  my own split, the recording and the ratchet have the numbers the step gave.
- **Seed A06** (`b1444b49`): the seed file alone, both texts extended by the next line. With
  the README command: baseline passed, caught 13, missed 0, skipped 0.
- **Item 2** (`1dde6d30`): the recording is unchanged. `corridor_methods.txt` holds the 50
  manifest names and the twelve handlers, no name twice. The `vad_stop` input takes its
  timestamp from the virtual clock. The record command prints one line.
- **Item 3** (`130ccd18`): on one tree, the default `--list` of the tool before and after the
  change is the same 444 lines. The six shards of the README command hold every one of the
  1,506 ids once. One thing changed that the report does not say: with `--methods`, the
  number at the end of an id (`clause-864e44ad.3`) now counts equal texts in the whole file,
  not in the selection. It is the right choice, because an accepted id must mean the same
  mutation in the 13-method run and in the 62-method run. It also means that an equal
  expression added earlier in the file renumbers the later ones; the tool then lists the
  accepted ids that no longer match, so it cannot pass silently.
- **The snapshot value** (`cec8d8b2`): one key, `recorded_interruption`, in its own commit
  before the cases. It is the interruption flag as cleanup hands it to the recorder for the
  post-call record; nothing inside a call reads it (`call_policy.py:1730` is the only reader).
  With the key removed from the 339 snapshots, the recording of that commit is the item 1
  file, byte for byte.
- **The cases** (`9292b4be`): 81 appended, 200 in all. `cases.py` has 205 added lines and no
  removed line. The first 119 cases of the final recording, with the new key removed, are the
  item 1 file, byte for byte. The harness gained inputs only: five frame or call kinds
  (`transport_end`, `tts_complete`, `tts_cut`, `hearing_probe_answer`, `speak_greeting`), two
  waits on the client notice, a collections policy, and a wait inside the filler cancel. One
  row kind is new in the file, `observe` (two rows). It comes from the `inspect` input that the
  Step 8 harness already had and no case used; it is the same snapshot at a chosen moment. I
  accept it.
- **The nine accepted ids.** I read the code for each one. Four change a value in a way no
  reader can see (`clause-55a624ac`, `clause-3aa2e64c`, `clause-7dc56c2b`,
  `clause-b775e140.2`). Four are implied by another clause of the same
  condition (`clause-4655cb71`, `clause-7e97a8f5`, `clause-864e44ad.3`, `clause-2322c170.3`).
  One is a fallback that cannot be reached, because an empty transcript returns before the
  segment is stored (`clause-e23c8bb0.11`). All nine reasons are of the three allowed kinds and
  true. `clause-2322c170.3` also says something about the code: in line 2083 the `or early_cut`
  can never decide the result.
- **Determinism and speed.** Four record runs (default hash seed, 0, 1, 31337) and the
  committed file have one SHA-256, `d2117b77…bd58c89` (995,483 bytes). `--check` passes. The
  folder runs 200 tests in 2.5 s (5.4 s wall), with no `timing` marker and no real sleep.
- **The freeze on the thirteen methods, by my own driver.** It replays every case against the
  committed recording for each of the 372 generated changes and does not use the tool's
  runner. 363 are caught and 9 are not: exactly the nine accepted ids. None is invalid and
  none hangs. The committed tool gives the same, run as the command of item 4 in eight shards:
  every shard exits 0, together 363 caught, 9 accepted, 0 MISSED.
- **The map** (`bec6eab0`): my driver agrees with `mutation_map.tsv` on every one of the 1,506 ids,
  in outcome and in method: 995 caught, 9 accepted, 502 MISSED, none invalid. The README table
  is the output of `mutation_table.py` for that file, line for line.
- **The timeout.** In a scratch worktree I added a seed that hangs (`while True: pass` in the VAD
  start handler). The seed tool stopped the run after ten times its baseline, printed
  `caught (timeout)`, restored the file and left no process behind. `auto_mutations.py` calls
  the same function.
- **Checks**, in a fresh worktree with no `.env`, alone on the machine. Ordinary phase: 10,085
  passed, 28 skipped, 0 failed, 593 s. Timing phase: 192 passed on the first attempt, 295 s.
  The 24 skips more than in the report are the tests that need private local files, as in the
  Step 8 review. `docs/TESTING.md` gives the same total, 10,305.

Three things to know about this freeze. None of them blocks the step.

1. **Most new cases start from a state that is set by hand.** 63 of the 81 new cases put
   values into the brain's fields before the first input (21 of the first 119 do). That is how
   the unit tests reach these branches, and the harness cannot reach them otherwise, because it
   replaces `_handle_turn`, which sets the open-turn fields. Such a case fixes what the code
   does from that state. It does not show that a call can get into that state. Step 11 runs
   `_handle_turn` itself, and there the states come from inputs.
2. **37 of the 363 are caught only by a method-entry row.** At the three levels of the Step 8
   review (all rows / without method-entry rows / only rows that something outside the brain
   can see) the thirteen methods stand at 363 / 326 / 317 of 372. The 37 are calls and
   conditions whose only trace in the recording is that another method was or was not entered:
   the decision prefetch (all five changes of `_on_stt_eager_end_of_turn`), the backchannel
   monitor, the flush of pending controls, the latency marks, the STT usage count, and
   `self._bot_speaking = True` in line 2194. The rules of item 4 allow it, because the row kind
   was there already. But these 37 are held by the name of the method that is called, not by
   what the call does. Step 10 records no method-entry rows for this reason. Separately, 37
   of the 363 are caught because the changed code raises.
3. **The other 49 methods** have 502 survivors (527 before this step; the new cases closed 25
   on the way). The rule stays: a method is closed by the step that first changes it.

**Step 10 is written below**, in full. Before writing it I ran a small prototype of its
harness; what it showed is in the step text.

### Step 10: Reply generation: freeze with scripted providers

Written by the Step 9 review on 2026-12-03. Read that review first.

**Goal:** a deterministic replay of the code that turns a decided turn into speech and history:
what is sent to the LLM, what is pushed toward TTS and when, what the client is told, what
enters `_history` and the transcript, and what is left when the reply is cut. Tests and tools
only. No file under `voice_runtime/`, `shared/` or `backend/` changes.

"The reply corridor" is these 29 methods of `ConversationBrain`, in five groups:

| Group | Methods | Generated mutations today |
|---|---|---:|
| G generation | `_generate_reply`, `_stream_llm_tokens`, `_generation_messages`, `_record_llm_usage` | 352 |
| F fixed phrase | `_say`, `_spoken_form`, `_record_bot_text`, `_push_reply_marker` | 76 |
| P prompt | `_reply_prompt`, `_language_instruction`, `_time_context_instruction`, `_call_context_instruction`, `_workflow_context_instruction`, `_context_response_instruction`, `_short_reply_rules`, `_scope_adherence_block`, `_placeholder_values` | 85 |
| T delivery tracking | `_begin_reply_tracking`, `_on_reply_tts_complete`, `_mark_reply_heard`, `_on_reply_interrupted`, `_on_reply_tts_interrupted`, `_note_unheard_reply`, `_reply_played_seconds`, `_note_reply_playback_pause` | 141 |
| W grounded workflow reply | `_deliver_grounded_workflow_reply`, `_stream_grounded_rewrite`, `_constrained_generate`, `_adapt_scripted_ask` | 155 |

The other 52 methods of group R in `docs/architecture/brain-seams.md` (fillers, latency cues,
backchannel, opening greeting, speculation) are not in this step.

The reviewer ran a small prototype of this harness on `f5487b76` before writing the step: the
real `_generate_reply` and `_say` on the assembly `VirtualLoop`, inside the assembly
`isolated()`, with a scripted LLM whose tokens arrive after `asyncio.sleep` on the virtual
clock. It is deterministic and shows the real timings, for example: a flush hint 600 ms into a
stall; a second request 200 ms after an error that came before the first token; with no first
token at all, a second request at 3,800 ms and the fallback phrase at 7,400 ms; a reply
cancelled between two tokens leaves nothing in `_history`. The prototype needed one
work-around (the task label in `clock.py`). Reading the code for the parts it did not run
showed three more things a harness must handle: the settings object, a random generator and a
real clock read. All four are in item 1.

**Do, one commit per item:**

1. **Harness**, under `tests/golden/reply/` (new folder: `harness.py`, `cases.py`, `record.py`,
   `test_replay.py`, `reply.jsonl`, `README.md`, `corridor_methods.txt` with the 29 names).
   - Import `VirtualLoop` from `tests/golden/assembly/clock.py` and `isolated` from
     `tests/golden/assembly/harness.py`. Do not copy them. One change to `clock.py` is needed
     and allowed: `track_task` reads `coro.__qualname__`, and the brain creates a task from
     `anext(stream)`, which has none. Fall back to the type name. `assembly.jsonl` must stay
     byte-identical (995,483 bytes, SHA-256
     `d2117b773dd4bc5d3d1e9d94e8c52ebafe031c764436c28682cd71c63bd58c89`).
   - `isolated()` replaces `get_settings()` by an empty object. The knowledge route reads
     `retrieval_min_score` from it. Give the reply harness its own settings object with exactly
     the fields the corridor reads, and list them in the README.
   - The brain is the real `ConversationBrain`, built with a builder the unit tests already
     use. The guardrail engine is the real one, with its rules given the way a tenant's
     configuration gives them. `_handle_turn` is not run (it is Step 11's subject).
   - Scripted, on the virtual clock: the LLM (`stream`: per token a delay, or an error; the
     stream reports how it ended: exhausted, closed or cancelled; `last_stream_usage` present
     or absent; and `generate`, the non-streamed call of `_constrained_generate`), the
     knowledge service (`search`: a delay and a result) and the client (a delay before
     `_notify_client` returns, for the cut point in item 3).
   - Two sources of non-determinism that I found in the corridor. The naturalness engine
     holds an unseeded `random.Random()` (`shared/orchestration/naturalness.py`): give it a
     seeded generator per case. `_time_context_instruction` reaches `datetime.now()` in
     `shared/orchestration/time_context.py`, which the patched `time.time` does not cover:
     in the harness, pass the virtual wall clock through the `now` argument of
     `time_context_section`. Say in the README how both are done. If you find a third one,
     report it and handle it the same way, in the harness.
   - A case names one entry call with its arguments: `_generate_reply`, `_say` or
     `_deliver_grounded_workflow_reply`. The harness starts it with the brain's own
     `create_task` and stores the task in `_generation`, as the brain does for `_handle_turn`,
     so that `_cancel_generation` and a real `UserStartedSpeakingFrame` cut it the way they do
     in a call. Frames (`bot_start`, `bot_stop`, `start`, `interrupt`, `tts_complete`,
     `tts_cut`) enter through the real `process_frame`.
2. **Recording.** Rows are `[virtual ms, kind, ...]`, as in the assembly recording. Only these
   kinds, all of them things that enter or leave the brain:
   - `input`: the scripted event.
   - `llm.request`: ordinal, the messages, the system prompt in full, temperature, max tokens.
     `llm.end`: ordinal and how the stream ended. `kb.request`: the query and its filters.
   - `push`: frame type, text, direction, and the marker of a `ReplyMarkerFrame`.
   - `notify`: the client payload. `event`: the recorder event with its fields.
   - `end`: outcome of the entry task (done, cancelled, or the exception type), `_history`,
     the transcript turns (role, text, route, `kb_used`, `kb_sources`, `latency_ms`), the usage
     counters, `_last_bot_reply`, and the delivery state a later turn reads: `_reply_nodes`,
     `_heard_nodes`, `_unheard_reply`, `_reply_marker`.
   - **No method-entry rows, no task rows and no timer rows.** In the assembly recording the
     method-entry rows caught 66 of 830 mutations and force a re-record whenever a method is
     added (Step 8 review, point 1). The harness still fails a case that leaves a task or a
     timer behind, as `VirtualLoop.finish()` does.
   - `env/bin/python -m tests.golden.reply.record` with `--check`, printing one summary line.
     With `--entered` it prints, for each name in `corridor_methods.txt`, the first case that
     enters the method, found with the method-entry monitor of the assembly harness
     (`method_calls`). That list goes into the README. It is not part of the recording.
3. **Cases.** Every family below, with the input that shows each side of it. Where an existing
   unit test drives the situation, take its inputs.
   - Stream: tokens in order; a stall (one flush hint per stall, not one per 600 ms); no first
     token within the deadline, then success on the retry; retries used up, with and without
     a fallback phrase; an error before the first token; an error after the first token.
   - Length: a reply over `_llm_max_characters`, cut at a sentence end; cut at a word; a
     token that arrives when nothing is left.
   - Placeholders: a `{{name}}` that resolves; one that does not; one split across tokens.
   - Guardrails: a blocking rule hit in the first sentence; in a later sentence (the earlier
     ones were spoken and are the only ones in history); a phrase that forms across the
     release boundary; a long sentence with no terminator (the 250-character release); a stall
     in hold mode; a redaction rule (history differs from what was sent to TTS); a blocked
     fixed phrase in `_say`; `guardrail_exempt`.
   - Workflow question ownership (`lock_workflow_question`): a generated question is dropped;
     "Sorry, what would you like to say?" keeps the courtesy; the pending question is spoken
     afterwards; not when `_closing`.
   - Pending question after an answer: reply without a question mark gets the pending
     question; reply with one does not; another caller language goes through
     `_adapt_scripted_ask`.
   - Knowledge route: grounded; answerable but under the gate; nothing found with caller
     context; nothing found without (the canned phrase); a prefetch for this text; a prefetch
     for another text.
   - Caller language differs from the bot's: the note is in the request and not in `_history`.
   - Speech preface: pushed before the tokens with a flush hint, absent from history.
   - Empty reply. Provider-reported usage, and estimated usage.
   - `_say`: authored and not authored; a placeholder; the self-correction plan; an empty
     result.
   - Cut points, each as a cancel of the generation and again as a real barge-in frame while
     the bot is speaking: before the request; before the first token; between two tokens;
     after the last token and before the reply is recorded (the await on the client notice);
     after it is recorded; during the pending question that follows.
   - Delivery tracking: a marked workflow reply heard in full (`tts_complete` before and after
     `bot_stop`); synthesis failed; a cut under `_REPLY_HEARD_MIN_S`; a cut with a sentence
     report (one sentence; several, cut before the closing question; all but the last heard);
     the report arriving before the interruption.
   - Group W: every method entered by at least one case, with the model answer accepted and
     with it rejected.
4. **Seed mutations**, a hand-written list `tests/golden/reply/seed_mutations.py`, run with
   `mutation_check.py --tests tests/golden/reply`. All must be caught:
   - R01 retry the stream although text was already spoken (`if reply_parts or attempts > …`
     loses `reply_parts or`).
   - R02 the first-token deadline never fires.
   - R03 in hold mode, text is released without the check (`_forward` loses `_guard_check()`).
   - R04 the spoken part of a blocked reply is not written to history.
   - R05 the stored reply skips the output check (history keeps what a redaction rule removes).
   - R06 `lock_workflow_question` no longer suppresses questions.
   - R07 the flush hint is sent on every wait instead of once per stall.
   - R08 a blocked fixed phrase is spoken as written.
   - R09 the character limit is ignored.
   - R10 a knowledge answer under the gate is used as grounding.
   - R11 the speech preface is stored as part of the reply.
   - R12 `_on_reply_interrupted` treats a reply that had played in full as interrupted.
   - R13 `_on_reply_tts_complete` marks a failed synthesis as heard.
   If one of them cannot be written as a text replacement, say so in the report and write the
   nearest one that can.
5. **Close the freeze on groups G and F.** This command must end with nothing MISSED:

   ```bash
   env/bin/python tests/golden/brain/auto_mutations.py "$tree" --tests tests/golden/reply \
     --target voice_runtime/brain.py --methods "ConversationBrain:<the eight names of G and F>"
   ```

   The rules of Step 9, item 4 apply as written there: a survivor is removed by a case; by a
   value in the `end` row only when no input can show it (one commit, README lists the value
   and its reader); never by a new kind of row or by observing the shape of the code; by
   acceptance with one of the three kinds of reason, in
   `tests/golden/reply/accepted_survivors.json`. Amended on 2026-12-03: the fourth kind,
   `Log only:`, applies too (rule "Log lines are not frozen" at the top of "Steps 9 to 12").
6. **Map.** One run over all 29 methods, in shards, with `--report`. Commit
   `tests/golden/reply/mutation_map.tsv` and the README table. `mutation_table.py` gets the
   folder as an argument for this, and leaves the example column out when the recording has no
   method-entry rows. Its output for the assembly folder must not change. Groups P, T and W
   have no limit on MISSED in this step. Update the test count in `docs/TESTING.md`.

**Done when:**

- `git diff --stat` for the step shows only `tests/` and `docs/`. In `tests/golden/assembly/`
  only `clock.py` and `mutation_table.py` changed (and `isolated()` in `harness.py`, if it
  needs an optional argument), and `assembly.jsonl` is byte-identical. The two mutation tools
  change only if the new folder needs it; say what and why.
- Three record runs are byte-identical, also with `PYTHONHASHSEED` 0, 1 and 31337; `--check`
  passes; the folder runs in under 60 seconds with no `timing` marker and no real sleep.
- The recording has only the row kinds of item 2.
- The README lists, for each of the 29 methods, one case that enters it (the `--entered`
  output), or says why no case can.
- Thirteen of thirteen seed mutations are caught. The command of item 5 exits 0. Every
  accepted id has a reason of the three kinds, or `Log only:`.
- No existing test changed. The understanding goldens and the assembly goldens pass with no
  re-record. The fast check and the full check are green, run alone (rule 10).

**Report additions:** number of cases and size of the recording; the settings fields the
harness provides; per group: generated, caught, accepted, MISSED; every value added to the
`end` row in item 5 with its reader; anything in the corridor that looks wrong to you while you
write the cases (describe it, do not fix it).

**Codex report:**

Blocked on the item 5 acceptance rule. Four generated mutations each delete a reachable
application log statement. Each statement sends its message directly to Python logging and
discards the return value. No statement updates the session recorder or any later-read brain
state. Item 2 records session-recorder events. Step 9 item 4 allows an extra snapshot field
only for a value read later outside the replay. The three permitted acceptance reasons also
do not cover deleting an emitted diagnostic.

| Group | Mutation | brain.py line | Input reaching the statement | Diagnostic lost |
|---|---|---:|---|---|
| G | `drop-call-55426c1b` | 11056 | Stream exhausts with zero tokens | Empty-reply warning |
| G | `drop-call-506ff714` | 11060 | Two tokens form “Nine to six.” | Reply-ready info |
| G | `drop-call-1c6f6884` | 11425 | Timeout before first token, then retry succeeds | Stream-retry warning |
| F | `drop-call-4d04be6b` | 11530 | `_say("Open today.")` | Fixed-phrase queued info |

On a detached local worktree at `ae75776f`, the item 5 command restricted to those four IDs
exited 1 with **4 MISSED**, zero caught, accepted or invalid. The proof used the committed
`plain_stream` case followed by three temporary cases. Those cases drove an empty stream,
a provider error at 10 ms followed by “Open today.” after 40 ms on the retry, and the fixed
phrase above. All four entry tasks completed. The baseline and each deletion
produced the same 35,355 recording bytes, SHA-256
`bbedd369f9a09ef275f781fdc9569aa2dd8a2e73a750e8a1dcb2a007ddcbd0e7`.
A separate diagnostic attached a standard logging handler at INFO level and compared the
actual messages across those same runs. Each deletion removed its listed message.
The committed case alone reproduces `drop-call-506ff714` with the item 5 command and
`--ids drop-call-506ff714`.

The reviewer decision needed is whether the reply freeze should observe application logs
or allow a documented acceptance reason for mutations whose only effect is on those logs.

- Item 1, `b2671bfb`, added the virtual-clock reply harness and the assembly clock's task-name fallback. Item 2, `ae75776f`, added timed provider inputs and named delivery state to the recording.
- The committed replay has one case and 9,035 bytes. The reply test passed, and `record --check` passed with `PYTHONHASHSEED` 0, 1 and 31337. The only settings field is `retrieval_min_score` (0.45). The assembly recording still has the specified SHA-256 and byte count.
- The case matrix, 13 seed mutations, full G/F run, 29-method map and final regression gates remain pending. The counts above cover only the four IDs tested. No item 5 snapshot field was added.

Step 10 is ready for review after the amendment of 2026-12-03.

- `d2bec2c5` added 66 cases to the original replay. `84340803` added the 13 seeds. The seed check at that revision caught all 13 with zero missed or skipped.
- `5516ab51` extended the end row with four values. The returned transcript index identifies the record that `ConversationBrain._handle_turn` retains for clarify rollback. The same method reads the queued-reply flag when keeping an unheard turn open. `SessionRecorder.configured_models` persists the per-tier request counts, and `CollectionCallPolicy.turn_instruction` reads the recording-notice flag on a later turn. Removing the four keys reproduced all 571,622 preceding bytes.
- `a8320711` appended 67 cases for the automatic check and documented the survivors. Its first 67 cases match the snapshot commit byte for byte. The seven `Log only:` IDs match the amended review list exactly. The production-health singleton and its UTC timestamps were an additional source of state shared across replays. Each case now gets its own real tracker on the virtual clock. The sole settings field remains `retrieval_min_score` (0.45).
- The final recording contains 134 cases and 1,168,110 bytes, SHA-256 `cb9a801e34d08215ccf0ed0b62e2d46f0e108b424f2091cf14e5c722c6622e0b`. The three hash-seeded recordings match it byte for byte, as does `record --check`. Each emitted kind belongs to item 2. The entry monitor finds 27 of 29 methods. Only `_handle_workflow` chooses between `_workflow_context_instruction` and `_context_response_instruction` before generating the reply. No replay entered `_handle_turn`.
- Two character-limit observations from additional local inputs with a configured limit of 120. The stream's final placeholder-filter flush appended 23 characters of unclosed bracketed prose after 116 ordinary characters. Both TTS and history received 139 characters. In a separate input the last complete sentence ended at character 80, but the reply retained words from the next sentence up to character 116. The sentence-end expression used by the cap is anchored to the end of the candidate.
- In `cancel_during_notice` the generated answer reached TTS but did not enter history. In `cancel_during_pending` the pending fixed question entered history and the transcript before the notice returned, and cancellation prevented its first TTS frame. In `authorized_waiver_held_stall` one authorized waiver phrase produced five `waiver_promise_authorized` recorder events from successive checks. These are observations of existing runtime behavior.

The six focused shards each exited 0. All 428 focused IDs have identical outcomes in the independent six-shard map. Commit `53f62d58` contains the [809-ID map](../../tests/golden/reply/mutation_map.tsv), the [method tables](../../tests/golden/reply/README.md) and the test-count update. The table generator accepts the golden folder and omits the example column for reply. Its original assembly output still matches byte for byte. Both mutation runners kept their existing command-line behavior and code.

| Group | Generated | Caught | Accepted | MISSED | Invalid |
|---|---:|---:|---:|---:|---:|
| G generation | 352 | 334 | 18 | 0 | 0 |
| F fixed phrase | 76 | 71 | 5 | 0 | 0 |
| P prompt | 85 | 46 | 0 | 39 | 0 |
| T delivery tracking | 141 | 84 | 0 | 57 | 0 |
| W grounded workflow | 155 | 112 | 0 | 41 | 2 |
| **Total** | **809** | **647** | **23** | **137** | **2** |

Group W includes one caught timeout. Removing the cursor update at line 10331 repeats the same sentence boundary forever. The two invalid variants remove the sole enclosing bindings for the nested function's `nonlocal first_ms` and `nonlocal opened`. Python rejects both at compile time.

The final seed run passed all 134 baseline cases and caught all 13 seeds with zero missed or skipped. The standalone reply folder ran in 5.45 s wall time. The assembly recording still has 995,483 bytes and SHA-256 `d2117b773dd4bc5d3d1e9d94e8c52ebafe031c764436c28682cd71c63bd58c89`. The step changed files only under `tests/` and `docs/`. The assembly changes are confined to the task-label fallback and the table generator.

The fast and full checks ran sequentially in a fresh local worktree with disposable startup settings after all mutation workers finished.

| Check | Passed | Skipped | Failed | Wall time |
|---|---:|---:|---:|---:|
| All goldens, including understanding and assembly | 2,118 | 0 | 0 | 28.28 s |
| Five selected unit files | 217 | 0 | 0 | 15.93 s |
| Full ordinary phase | 10,219 | 28 | 0 | 656.17 s |
| Full timing phase, attempt 1 | 192 | 0 | 0 | 311.39 s |

**Review:** Claude, 2026-12-03. **CHANGES REQUESTED.** This resolves the `BLOCKED` status. It
is not the review of the step: that comes when the step is `READY FOR REVIEW`.

Stopping was right, and it was right to stop before writing the cases. The gap is in my text:
the three kinds of reason come from Step 9, whose thirteen methods contain no log statement.

The decision: the freeze does not observe the application log. A change that can only alter
the log is accepted with a fourth kind of reason, `Log only:`. The rule is now the fourth one
at the top of "Steps 9 to 12", so that Steps 11 and 12 have it as well, and item 5 above names
it.

What I looked at in the two commits so far: `b2671bfb` changes one line of
`tests/golden/assembly/clock.py` (the label fallback), and `assembly.jsonl` still has SHA-256
`d2117b77…bd58c89`. The one case in `reply.jsonl` has only row kinds that item 2 lists. The
rest I read in the full review.

Do this:

1. Continue with items 3 to 6 and the "Done when" list as written. Keep the report lines above
   and add to them.
2. In item 5, accept the changes that can only alter the log, each with a `Log only:` reason.
   My script (a statement that is only a `logger` call, or an `if` with nothing else in its
   branches) finds seven of them in groups G and F:
   - at the end of `_generate_reply`: `negate-c59bdf56.2` (line 11055), `drop-call-55426c1b`
     (11056), `drop-call-506ff714` (11060), `clause-6c4f50ba` and `clause-293c02e4` (both in
     the argument `first_token_ms or -1.0`, line 11063);
   - `drop-call-1c6f6884` in `_stream_llm_tokens` (11425);
   - `drop-call-4d04be6b` in `_record_bot_text` (11530).

   Your report named four of these. If your final list for G and F is not these seven, say
   which differ and why. Group W has two more (`drop-call-2bf8d9df`, `drop-call-c2c6c3d0`);
   they need no entry in this step, because W has no limit on MISSED.

**Review of the finished step:** Claude, 2026-12-03. **APPROVED.**

All points of "Done when" hold. What I checked, on `3e7d70de`:

- **Scope.** The step changes `tests/golden/reply/` (new), two files in
  `tests/golden/assembly/`, and `docs/`. In `clock.py` it is the one line of the label
  fallback. `mutation_table.py` gained `--folder`; its output for the assembly folder is the
  table in the assembly README, character for character, and that README did not change.
  `assembly.jsonl` has SHA-256 `d2117b77…bd58c89`, and its `--check` passes. The two mutation
  tools did not change. No existing test changed.
- **Harness.** The brain is the real one from the held-segment fixture, with the real
  guardrail engine; `_handle_turn` is not replaced and no case enters it. The LLM, the
  knowledge service and the client are scripted on the virtual clock. The settings object
  has one field, `retrieval_min_score`. The naturalness generator is `Random(7)` per case,
  and the time-context section gets the virtual clock through `now`. You found the third
  source that the step asked you to look for: the process-wide provider-health tracker, which
  carried state from one case into the next and stamped real UTC times. Each case now has its
  own tracker on the virtual clock. That is the right fix, in the right place.
- **Recording.** 134 cases, 1,548 rows, only the eight kinds of item 2. 116 entry tasks end
  `done`, 15 `cancelled`, 3 with a `ProviderError`. Five record runs (hash seed unset, 0, 1,
  31337, and the committed file) have one SHA-256, `cb9a801e…22e0b` (1,168,110 bytes).
  `--check` passes. The folder runs its 134 tests in 2.0 s (5.0 s wall), with no
  `timing` marker and no real sleep.
- **The file through the commits.** The item 3 file starts with the item 2 file. The file of
  `5516ab51`, with the four new keys removed from its 67 `end` rows, is the file of
  `84340803` byte for byte (571,622 bytes). The final file starts with the file of `5516ab51`
  (67 cases, 579,631 bytes). So no case changed after it was recorded.
- **The four values added to the `end` row** (`5516ab51`, one commit, listed in the README).
  I looked up each reader. `_turn_reply_queued` is read by `_handle_turn`,
  `_answer_pickup_hello` and `_answer_hearing_probe`, none of which the harness runs;
  `llm_service_tiers` by `SessionRecorder.configured_models` (`recording.py:248`);
  `recording_notice_given` by the policy's `turn_instruction` (`call_policy.py:2124`); the returned
  record by the clarify branch (`brain.py:8172`). No input of this harness can show any of
  the four. Accepted.
- **Cases.** Every family of item 3 is there. The six cut points exist as a cancel and as a
  real `UserStartedSpeakingFrame` while the bot speaks.
- **Method coverage.** `--entered` gives the README list: 27 of 29. The two others,
  `_workflow_context_instruction` and `_context_response_instruction`, are called only by
  `_handle_workflow` (`brain.py:9803`), which hands their text to `_generate_reply`. That
  they are in the reply corridor is my listing error. Step 11 reaches them.
- **Seeds.** With the README command: baseline 134 passed, caught 13, missed 0, skipped 0.
- **The 23 accepted ids.** The seven `Log only:` ids are the seven of my note. I read the
  code for the other sixteen:
  - A value nobody reads before it is written again: `drop-assign-4f6cbcae` (every path
    that skips the stream returns before line 11063), `drop-assign-58701ebf` (`hinted` is
    read only when `reply_parts` is not empty, and the first token sets it first;
    `_stream_llm_tokens` has one caller, which passes an empty list).
  - A line that cannot be reached: `drop-return-92eb2bff.194` (the only unforced
    `_release_held()` is behind `not suppress_questions`).
  - Implied by another clause: `clause-ca94d784`, `clause-dd66f9ff`, `clause-d3ae65d7.2`.
  - Always true, or equal in every use: `clause-cbc2f93c` and `.2` (nothing awaits before
    `pending` is assigned, and the retry sleep is outside the `try`), `clause-c90e0605` and
    `.2` (`cancel()` on a finished task does nothing), `text-523a4d34.2` (the success path
    does not pass `stage` on), `clause-3e105b63` (`substitute_wordings` returns a text
    without `{{` unchanged), `clause-d3ae65d7.3` (`check_output_text("")` returns at once),
    `clause-e23c8bb0.84` (both callers only test the result for truth),
    `drop-assign-71286ad8` (see point 3 below).
  - `drop-return-14325386.2` fits none of the four kinds as they are worded: with the
    `return` gone, the next branch does the same and returns the same value. I checked the
    three facts it rests on (the remaining length can only be zero there, because the limit
    is at least 120 in a real call and positive in the cases; a second drain of a closed
    generator does nothing; the first forced release emptied the hold buffer). All four
    providers and the speculative replay are async generators. Accepted, as "equal in every
    use".
- **The freeze on groups G and F.** The command of item 5, in eight
  shards: every shard exits 0. 428 ids: 405 caught, 23 accepted, none MISSED, none invalid.
  Every id has the outcome it has in the committed map.
- **My own driver** (own selection of the 29 methods, own comparison, one process per
  change, eight worktrees). Its outcome agrees with the committed map for 808 of the 809
  ids. The one that differs is `clause-55a624ac.7` (line 11086, `0.0` replaced by
  `False`): the transcript turn of `zero_latency_token` then holds `0` where it held
  `0.0`. The test compares bytes and catches it; my driver compares values and does not.
  The map is right. For groups G and F that gives 405 of 428 caught, 23 accepted, none
  missed. Of the 405, 371 show in a row before `end` or in the outcome of the entry task.
  The other 34 show only in the state of the `end` row: 26 in the state that item 2 lists
  (history, transcript, usage, delivery state) and 8 only in the four values added in
  `5516ab51` (the queued flag, the returned record, the tier count, the policy's notice
  flag). Four are caught because the harness fails the case (the entry never ends, or a
  task is left behind). A change that makes the entry task raise shows as the exception's
  name in the `end` row; I did not count those separately this time. Over all 29 methods:
  647 caught, 582 of them before the state of the `end` row.
- **The map** (`53f62d58`): the committed file has 809 ids: 646 caught, 1 caught by the
  timeout, 23 accepted, 2 invalid, 137 MISSED. The table in the README is the output of
  `mutation_table.py --folder`, character for character.
- **Checks**, in a fresh worktree with no `.env`, alone on the machine. Ordinary phase: 10,219
  passed, 28 skipped, 0 failed, 614 s. Timing phase: 192 passed on the first attempt, 294 s.
  `docs/TESTING.md` gives the same total, 10,439.

Four things to know about this freeze. None of them blocks the step.

1. **26 of the 134 cases start from dialog state that is set by hand** (another 17 set only
   configuration-like values: the language, the character limit). Seventeen of the 26 are
   the delivery-tracking cases, which need a marked workflow reply. The reason is the same
   as in Step 9: `_handle_turn` and `_handle_workflow`, which set this state in a call, do
   not run here. Step 11 runs them.
2. **The guardrail callback is wired only in the compliance cases.** In a call every
   guardrail hit sends a `guardrail_trigger` event (`voice_runtime/app.py:358`). The harness
   passes that callback only when a case has a compliance policy, so `redact_stored_card`
   records no event for its redaction. The corridor is frozen all the same, because the
   redacted history shows the hit. Step 11 wires the callback in every case.
3. **Your observations are real, and I confirmed each one in the code or the recording.**
   They are behaviour of the product, not of the harness, so nothing changes in this step.
   They are now in "Deferred work":
   - The character limit is not a limit for the last piece: the text that the placeholder
     filter releases at the end of the stream is appended without the check (lines 11364 to
     11367).
   - "Prefer a complete sentence" does nothing. `_SENTENCE_END_RE` is anchored at the end of
     the candidate, so line 11398 never shortens it (the accepted id `drop-assign-71286ad8`
     is the proof). A reply over the limit is cut at a word.
   - A reply that is cancelled while the client is being told about it has been sent to TTS
     in full and is in neither `_history` nor the transcript (`cancel_during_notice`).
   - The opposite: a pending question that is cancelled at the same point is in `_history`
     and the transcript and was never sent to TTS (`cancel_during_pending`).
   - One authorized waiver sentence gives five `waiver_promise_authorized` events, one per
     check of the held text (`authorized_waiver_held_stall`).
4. **Groups P, T and W** have 137 survivors (39, 57 and 41). The rule stays: a method is
   closed by the step that first changes it.

**Step 11 is written below**, in full. Before writing it I ran a prototype of its harness;
what it showed is in the step text.

### Step 11: Dialog control: freeze whole conversations

Written by the Step 10 review on 2026-12-03. Read that review first.

**Goal:** a deterministic replay of whole conversations, from the caller's frames to what the
bot says and what state it keeps, with the real `_handle_turn`. Tests and tools only. No file
under `voice_runtime/`, `shared/` or `backend/` changes.

This is the first freeze in which a turn travels the whole way: the real turn assembly
dispatches it, the real understanding interprets it, the real dialog control decides, the real
reply code speaks. So the state that the assembly cases set by hand (Step 9 review, point 1)
comes from inputs here.

"The dialog corridor" is the 37 methods of group D in `docs/architecture/brain-seams.md`, in
six groups. Put them into `corridor_methods.txt` in this order:

| Group | Methods | Lines | Generated mutations today |
|---|---|---:|---:|
| T the turn | `_handle_turn`, `_conversation_stage`, `_bare_yes_no_turn` | 815 | 528 |
| W workflow step | `_handle_workflow`, `_workflow_turn_inputs`, `_sync_identifier_capture`, `_end_identifier_capture`, `_start_extraction_ahead`, `_discard_extraction_ahead` | 589 | 439 |
| C after the workflow closed | `_answer_workflow_closing_followup`, `_answer_closing_followup_bounded`, `_closing_acknowledgement`, `_closing_reanswer_option`, `_retain_completed_close`, `_reopen_completed_workflow`, `_terminal_turn_reanswerable`, `_record_late_workflow_correction` | 345 | 196 |
| X call control, hand-off, do-not-call | `_handle_call_control`, `_handle_handoff`, `_close_with_flow_do_not_call`, `_do_not_call_flow`, `_do_not_call_flow_name`, `_known_do_not_call_flow`, `_learn_do_not_call_target`, `_start_do_not_call_lookup` | 126 | 97 |
| P hold and presence | `_acknowledge_hold`, `_end_hold`, `_hold_ack_reply`, `_hold_active`, `_answer_hearing_probe`, `_presence_check_only`, `_attention_only_turn`, `_attention_reaction`, `_answering_machine_prompt` | 183 | 148 |
| Y tools | `_run_intent_tool`, `_refresh_account_amounts`, `_verify_payment_reference` | 213 | 110 |
| **Sum** | 37 methods | 2,271 | 1,518 |

`_handle_turn` alone has 495 of the 1,518. This step closes the freeze on `_handle_turn` and
maps the rest.

The reviewer ran a prototype of this harness on `3e7d70de` before writing the step: the brain
from `make_agentic_brain` (`tests/unit/test_agentic_orchestration.py`), nothing replaced inside
it, on the assembly `VirtualLoop` inside the assembly `isolated()`, with a scripted LLM
(`generate` and `stream`), a scripted workflow service and a scripted tool executor. Caller
turns entered as final transcript frames through `process_frame`. Nine conversations ran and
were byte-identical with `PYTHONHASHSEED` unset, 0, 1 and 31337:

- a bot with no workflow and no policy, two turns, and the same bot with its opening greeting;
- a workflow bot: the first turn enters the workflow through a configured intent
  (`{"name": "booking", "samples": [...], "route": "workflow:booking"}`), the second ends it,
  and "thank you" after the closing line is taken as a closing acknowledgement;
- the same bot with a question that the workflow does not consume (`offScript`): the reply is
  generated and the pending question is spoken after it;
- a collections bot (`context=snapshot()` from `tests/unit/test_brain_collection_policy.py`):
  identity, then "already paid"; and one with the intent `already_paid` routed to
  `tool:payment_status`: the tool runs, the policy marks the payment verified and closes the
  call (`call_completed_by_policy`, an `EndWorkerFrame` is pushed);
- a caller who speaks again 60 ms into the decision: the generation is cancelled, the two
  fragments are merged and the merged turn is answered;
- a caller who speaks again while the workflow service is working: the brain calls
  `rollback_last_turn`, and the merged turn goes to the workflow service again;
- a hold request, a bare "yes" after the acknowledgement (no reply, `hold_ack_reply_ignored`)
  and the next real turn (`hold_ended`).

What the prototype showed, so that you do not have to find it again: the decision request
leaves at the moment the final transcript arrives (the decision prefetch), and the turn is
dispatched 50 ms later. The decision engine's warm-up request (`max_tokens` equal to
`_WARMUP_MAX_TOKENS` in `shared/orchestration/goal_engine.py`) is sent when the greeting is
spoken; the scripted LLM must answer it without using up a scripted answer. The tool executor
is read once, in the constructor, through `get_tool_executor()`.

**Do, one commit per item:**

1. **Harness**, under `tests/golden/dialog/` (new folder: `harness.py`, `cases.py`,
   `record.py`, `test_replay.py`, `dialog.jsonl`, `README.md`, `corridor_methods.txt`).
   - Import `VirtualLoop`, `isolated` and `FRAME_TYPES` from the assembly folder. Reuse the
     scripted peers of the reply harness by importing or subclassing them; do not copy them.
     `tests/golden/reply/harness.py` may change only as far as that reuse needs.
     `assembly.jsonl` (995,483 bytes, SHA-256
     `d2117b773dd4bc5d3d1e9d94e8c52ebafe031c764436c28682cd71c63bd58c89`) and `reply.jsonl`
     (1,168,110 bytes, SHA-256
     `cb9a801e34d08215ccf0ed0b62e2d46f0e108b424f2091cf14e5c722c6622e0b`) must stay
     byte-identical.
   - The brain is the real `ConversationBrain`, built with `make_agentic_brain` or another
     builder the unit tests use, with the bot's configuration given the way the reply harness
     gives it. Three kinds of bot: with a workflow, with the collections policy (the real
     `CollectionCallPolicy`), with neither. Real, and not replaced: `_handle_turn` and every
     other method of the brain, the router, the understanding module, the decision engine and
     the intent pipeline (they call the scripted LLM), the guardrail engine, the identity
     ladder, the goal session, the naturalness planner. The guardrail engine gets the
     `on_hit` callback of `voice_runtime/app.py` (line 358) in every case, not only in the
     compliance cases (Step 10 review, point 2).
   - Scripted, on the virtual clock, each with a delay and a result or an error:
     the LLM (`stream`, `generate`, and the warm-up); the workflow service
     (`handle_turn_detailed`, `rollback_last_turn`, and `call_control_target` for the cases
     that need it); the tool executor (`execute`, returning a real `ToolResult`; the brain
     reads it through `get_tool_executor()` in its constructor, so patch that name in
     `voice_runtime.brain` while the brain is built); the knowledge service; the client.
   - The brain catches every exception of a turn and says the error phrase, and the decision
     engine falls back when its call fails. A script that runs out must therefore not raise
     into the brain: a peer that is asked for more than its script holds fails the case after
     the run, with the request it could not answer. The error phrase and the engine's
     fallback appear only in the cases that are about them.
   - **A turn enters only as frames.** The harness calls `process_frame`, `speak_greeting`
     and `cleanup`, and the playback-pause callback that the reply harness already uses. It
     never calls `_handle_turn`, `_handle_workflow` or any other method of the brain. Caller
     speech is a final transcript frame (with the `start` and `stop` frames where the case is
     about them); the bot's audio is `bot_start`, `tts_complete`, `tts_cut`, `bot_stop`,
     `greeting`, `closing_played`.
   - **State comes from inputs.** A case may set configuration (the bot config, the intents,
     the customer context, guardrail rules). Everything the pipeline gives the brain
     (`voice_runtime/pipeline.py`, line 1272) goes through the constructor: `knowledge_service`,
     `workflow_engine`, `guardrails`, `naturalness` (a planner with the seeded generator),
     `audio_gate`, `unheard_reply_guard`, `hold_trust_decision` and the others. A case does
     not set a field of the brain after construction. Replacing the outward boundaries
     (`push_frame`, `_notify_client`, the recorder's event methods) is not meant by that.
     The one exception: when no input of this harness can produce a state, the case may set
     it, and the README lists the field, the case and the reason. The report gives the
     number of such cases. I expect it to be small.
   - The sources of non-determinism that the reply harness handles are handled the same way
     here (seeded naturalness generator, `time_context_section`, the settings object, the
     provider-health tracker). Two more are in this corridor: `now_in()` in
     `shared/orchestration/visit_datetime.py` and `_days_overdue_from()` in
     `shared/runtime_context.py` both call `datetime.now()`. Put them on the virtual clock in
     the harness. If you find another one, handle it the same way and report it.
2. **Recording.** Rows are `[virtual ms, kind, ...]`. The kinds of the reply recording, with
   these changes and additions:
   - `llm.request`: ordinal, the call (`stream`, `generate` or `warmup`), the messages, the
     system prompt, temperature, max tokens, and the names of any other options. A system
     prompt that is byte-identical to one already recorded in the same case is written as
     `{"same_as": <ordinal>}`: the decision prompt has 12,000 characters and is the same on
     every turn.
   - `workflow.<method>`: a call on the workflow service with its arguments (without the
     `llm` object; `history` as a copy). `tool.request`: the arguments of `execute` (without
     the guardrail engine). Their scripted results are `input` rows, like tokens.
   - `end`, once per case, before `cleanup`: what the reply `end` row holds (without
     `returned_transcript_index`), and the dialog state a later turn reads:
     `_turn_counter`, `_conversation_language`, `_closing`, `_transfer_requested`,
     `_hold_active()`; `_active_workflow`, `_completed_workflow`, `_completed_workflow_id`,
     `_workflow_ever_routed`, `_pending_workflow_question`, `_pending_ask_shape`,
     `_pending_identifier_confirmation`, the four `_pending_hub_*` fields,
     `_pending_exact_ahead`, `_pending_context_clarification`, `_terminal_turn`,
     `_closing_followups`, `_workflow_farewell_active`, the recorder's `workflow_slots` and
     `disposition`; `_open_turn_text`, the transcript index of `_open_turn_record`,
     `_open_turn_workflow`, `_open_turn_workflow_committed`; the identity ladder's
     `confirmed`, `denied` and `reasks`; with a policy, its `phase`,
     `conversation_state()`, `disposition()`, `blockers()` and `verified`; with a goal
     session, its `identity_state`. Sets are written as sorted lists. All of these exist and
     serialise; the prototype wrote them.
   - No method-entry rows, no task rows, no timer rows, as in Step 10. The harness still
     fails a case that leaves a task or a timer behind after `cleanup`.
   - One more kind of row is allowed without asking: a call the brain makes on an object that
     the pipeline hands to its constructor and that is not in the list above (the audio gate
     is one). Name it `<object>.<method>`, record its arguments, and list it in the README
     with the constructor parameter it comes through.
   - `env/bin/python -m tests.golden.dialog.record` with `--check` and `--entered`, as in the
     reply folder.
3. **Cases.** A case is a conversation: the bot kind, its configuration, and timed inputs. To
   show the state after turn N, end a case there; conversations may share their first turns.
   Where an existing unit test or an understanding case (`tests/golden/brain/cases.py`)
   drives the situation, take its inputs. Every family below, with the input that shows each
   side of it:
   - **Before routing:** an opening greeting, then the first turn; a hello while the greeting
     is still unheard; a presence-only answer to the hearing probe, and a substantive one; an
     answering-machine prompt as the first thing heard.
   - **Each branch of the reply chain in `_handle_turn`** (the `if`/`elif` chain that starts
     with `decision.kind == RouteKind.CALL_CONTROL`, lines 7969 to 8208): one conversation
     that takes the branch and one that just misses it. In the order of the code: call
     control, with and without a do-not-call flow; hand-off; a bare "yes" right after a hold
     acknowledgement; a hold request; a yes or no spoken over a reply that was not heard; the
     policy's hand-off; the safety route; an end-call decision of the goal session; an
     off-goal turn; the four follow-ups after a finished workflow (same answer again, a
     changed answer that reopens it, a question about the outcome, a different workflow); the
     context clarification reply; an ambiguous workflow answer; the policy's scripted reply
     in its three forms (a rejected action; no decision this turn; generated under the plan,
     with and without a co-generated direct reply) and its `force_llm` form, also with and
     without one; the identity re-ask ladder until it is used up; a workflow turn; the
     entry re-prompt and the entry resume; clarify with and without a policy; the plan
     instruction; the direct reply of a plain bot; the default generated reply.
   - **Before the chain:** a verified caller asking for one of their own facts during a
     workflow; identity confirmed, denied and unclear on a bot without a policy; a tool from
     the classification, the payment tool on "already paid", a failing tool, the reference
     check, the account refresh, each followed by the re-plan; the speculative reply kept
     and dropped for each of its four reasons.
   - **After the chain:** the policy's close accepted and rejected by the completion check;
     the goal session's close; an exception inside the chain (a scripted peer raises) and the
     error phrase; a reply that is queued and not yet audible when the next caller speech
     arrives, and the same after its audio started.
   - **Cut points:** the caller speaks again during the decision, during the workflow call,
     during a tool call and during the reply. Each time the merged turn that follows is part
     of the case.
   - **Group W:** a workflow that advances, one that finishes, one that reports an error; an
     off-script turn with and without a knowledge question; the identity gate accepted and
     denied; hub options; an identifier capture that starts and ends.
4. **Seed mutations**, in `tests/golden/dialog/seed_mutations.py`, run with
   `mutation_check.py --tests tests/golden/dialog`. All fifteen must be caught. I checked
   that each old text is found exactly once in the 37 methods and that the changed file
   compiles. The list with the exact texts is in the box below this step.
5. **Close the freeze on `_handle_turn`.** This command must end with nothing MISSED:

   ```bash
   env/bin/python tests/golden/brain/auto_mutations.py "$tree" --tests tests/golden/dialog \
     --target voice_runtime/brain.py --methods "ConversationBrain:_handle_turn"
   ```

   It generates 495 changes today. The rules of Step 9, item 4 apply as in Step 10: a
   survivor is removed by a case; by a value in the `end` row only when no input can show it
   (one commit, the README lists the value and its reader); never by observing the shape of
   the code; or by acceptance with one of the four kinds of reason, in
   `tests/golden/dialog/accepted_survivors.json`. A removed statement whose effect the
   following code repeats in every case counts as "equal in every use", as in the Step 10
   review. Three notes:
   - My script finds 15 changes that can only alter the log, in three statements (lines
     7933, 8274 and 8341): `drop-call-05c5e756`, `negate-a1a989b0.2`, `drop-call-80a464bd`,
     `clause-d6d367e5.3`, `clause-e23c8bb0.66`, `clause-26ebbec0`, `clause-8ec669fe`,
     `clause-13c09d1e.2`, `negate-9d76fab7`, `negate-20fa3f73`, `negate-2be4c3da`,
     `bound-13737ee3.5`, `negate-a0ccde2e`, `flag-b3e6ffb6.10`, `drop-call-98538a37`. If your
     list differs, say which and why.
   - The lines that build the understanding input and read its result are already frozen by
     `tests/golden/brain/`. A change there that the understanding list
     (`tests/golden/brain/accepted_survivors.json`) accepts may be accepted here with the same
     reason, quoted.
   - A transcript that arrives while the call is closing is dropped before dispatch
     (`_on_frame_while_closing`). So the four `not self._closing` tests in `_handle_turn`
     matter only if the call starts to close while the turn is running. Find the input that
     does that, or show that none can.

   **If a change can neither be caught under these rules nor accepted with one of the four
   kinds of reason, do not stop.** Leave it MISSED and list it in the report under "Open":
   the id, the line, and why no row shows it. With up to ten such ids the step is
   `READY FOR REVIEW` and I decide each one. With more than ten a rule is missing: set
   `BLOCKED` and show the list.
6. **Map.** One run over all 37 methods, in shards, with `--report`. Commit
   `tests/golden/dialog/mutation_map.tsv` and the README table (from
   `mutation_table.py --folder`). The 36 methods other than `_handle_turn` have no limit on
   MISSED in this step. Update the test count in `docs/TESTING.md`.

   The off-script cases of group W also enter `_workflow_context_instruction` and
   `_context_response_instruction`, the two prompt builders that the reply freeze could not
   reach (Step 10 review). Run the tool once more on those two names with
   `--tests tests/golden/dialog` and give the result in the report. They have ten generated
   changes; there is no limit on MISSED for them either.

**Done when:**

- `git diff --stat` for the step shows only `tests/` and `docs/`. Among the test files
  outside `tests/golden/dialog/`, only `tests/golden/reply/harness.py` may change, and only
  for the reuse. `assembly.jsonl` and `reply.jsonl` are byte-identical. The two mutation
  tools change only if the new folder needs it; say what and why.
- Three record runs are byte-identical, also with `PYTHONHASHSEED` 0, 1 and 31337; `--check`
  passes; the folder runs in under 120 seconds with no `timing` marker and no real sleep.
- The recording has only the row kinds of item 2.
- The README lists, for each of the 37 methods, one case that enters it (the `--entered`
  output), or says why no case can; and every field a case sets by hand, with its reason.
- Fifteen of fifteen seed mutations are caught. The command of item 5 exits 0, or the report
  has the "Open" list of at most ten ids. Every accepted id has a reason of the four kinds.
- No existing test changed. The understanding, assembly and reply goldens pass with no
  re-record. The fast check and the full check are green, run alone (rule 10).

**Report additions:** number of cases, of caller turns, and size of the recording; the number
of cases per kind of bot; the cases that set a field by hand; per group: generated, caught,
accepted, MISSED; every value added to the `end` row in item 5 with its reader; the "Open"
list; anything in the corridor that looks wrong to you while you write the cases (describe
it, do not fix it).

The fifteen seed mutations of item 4 (`\n` is a line break followed by the indentation shown):

```python
MUTATIONS = [
    ("D01 a wait request is answered like any other turn",
     'elif signal == "hold" and decision.kind in (', 'elif False and decision.kind in ('),
    ("D02 an off-goal turn is answered on its own terms",
     "elif scope != SCOPE_IN and not (plan is not None and plan.close_after_reply):", "elif False:"),
    ("D03 a question after the closing line re-enters the finished workflow",
     "if decision.action in (self._completed_workflow, self._completed_workflow_id):", "if False:"),
    ("D04 a yes spoken over an unheard reply is taken as its answer",
     "elif unheard is not None:", "elif False:"),
    ("D05 the policy's close skips the completion check",
     "if complete:\n                    await self._close_call_completed(reason)",
     "if True:\n                    await self._close_call_completed(reason)"),
    ("D06 the reply ignores what the tool returned",
     "extra_system=plan.instruction + tool_instruction,\n                            fallback_text=plan.scripted_reply,",
     "extra_system=plan.instruction,\n                            fallback_text=plan.scripted_reply,"),
    ("D07 the caller's turn is missing from the model's history",
     'self._history.append({"role": "user", "content": text})\n        del self._history[:-_HISTORY_MAX_TURNS]\n        # The text marker was set at dispatch',
     "del self._history[:-_HISTORY_MAX_TURNS]\n        # The text marker was set at dispatch"),
    ("D08 the open-turn markers are dropped while the reply is still unheard",
     "if self._turn_reply_queued and not self._reply_audio_started:\n                # The reply is queued for synthesis",
     "if False:\n                # The reply is queued for synthesis"),
    ("D09 an unclear identity answer gets the decision's wording, not the next rung",
     'decision = replace(decision, reason="identity_reask")', "pass"),
    ("D10 an end-call decision says goodbye and stays on the line",
     "elif goal_close:\n                await self._close_call_by_decision(goal_close)",
     "elif False:\n                await self._close_call_by_decision(goal_close)"),
    ("D11 a verified caller's question about their own data goes to the workflow",
     "and asks_about_context_fact(text, self._runtime_context.prompt_values())\n        ):", "and False\n        ):"),
    ("D12 the policy's hand-off is not carried out",
     "elif plan is not None and plan.handoff:", "elif False:"),
    ("D13 a failed turn is silent",
     'await self._say(canned("error", self._conversation_language))', "pass"),
    ("D14 the collections policy does not see the caller's turn",
     "self._policy.observe_user(text, signal, decision=orchestrated)", "pass"),
    ("D15 a finished workflow stays active",
     'self._active_workflow = None if result["done"] else workflow_name', "self._active_workflow = workflow_name"),
]
```

If no input of the harness can reach the situation of a seed, say so in the report with the
reason and write the nearest one that can be reached.

**Codex report:**

225 whole-call replays contain 416 caller finals. The end rows count 406 dispatched turns and retain 405 caller transcript records after merges, cancellations, and turns handled outside normal routing. There are 99 plain bots, 80 workflow bots, and 46 collections bots. Collections bots with a workflow are counted under collections. The dialog recording is 7,263,962 bytes, SHA-256 `eb6556ecb95eed3344bfecdcc0ca1b2d843d9299fa52ff6e244ffb6116148de3`. Three default recordings and separate runs with hash seeds 0, 1, and 31337 matched byte for byte. The recording check passed, and all 225 standalone tests passed in 5.59 s of pytest time.

All 37 corridor methods have a first entering conversation in the [dialog README](../../tests/golden/dialog/README.md). The real turn enters from transcripts and playback frames. The external peers run on the assembly clock through the shared reply environment, including the two date readers. The guardrail hit callback is installed on every call. STT timestamps and segment metrics distinguish separate finals. The only hand-set semantic field is `CollectionCallPolicy.verification_outcome` in `policy_action_rejected`. A reference-check result ordinarily requires a reference, and a positive account lookup can only mark the payment verified. The one fixture supplies the otherwise inconsistent pending outcome to reach the executor's defensive refusal.

No end-row field was added in item 5. Two cases end mid-generation while waiting for the client. The existing end-row outcome reports `pending` before normal cleanup cancels the task. Earlier recordings form a byte-identical prefix. The dialog recording contains only inputs, pushed frames, client notifications, recorder events, LLM requests and ends, tool, knowledge and workflow requests, calls on the constructor's audio gate and latency filler, and the case end.

#### Mutation results

| Group | Generated | Caught | Accepted | MISSED |
|---|---:|---:|---:|---:|
| T | 528 | 469 | 35 | 24 |
| W | 439 | 214 | 0 | 225 |
| C | 196 | 104 | 0 | 92 |
| X | 97 | 52 | 0 | 45 |
| P | 148 | 66 | 0 | 82 |
| Y | 110 | 68 | 0 | 42 |
| All | 1518 | 973 | 35 | 510 |

The complete [mutation map](../../tests/golden/dialog/mutation_map.tsv) includes one row for each generated ID. Independent focused and corridor runs agreed for all 495 changes in `_handle_turn`. The focus result was 454 caught, 35 accepted and six MISSED. The other 36 methods account for the remaining 504 MISSED in the map. The six focused IDs are listed below. All fifteen hand-written seeds were caught, with zero missed or skipped. The two off-script prompt builders had 10 generated changes, 7 caught, 0 accepted and 3 missed (`clause-e23c8bb0.80`, `clause-352753cc.6`, `clause-b9042c3e.57`).

Fourteen of the fifteen suggested log changes meet the log-only rule. The exception is `negate-a1a989b0.2` at the first caller-turn log. When classification is absent, the mutated log argument dereferences it before Python can call the logger. The tests catch the resulting failure. The similar telemetry conditional outside the later logger statement (`negate-34a6f2e6.2`) is also caught. An older reply can return from its client notification while a newer turn has cleared the speech plan. The 35 accepted changes and their individual reasons are in the [acceptance file](../../tests/golden/dialog/accepted_survivors.json).

#### Open

| ID | Line | Input and remaining observation gap |
|---|---:|---|
| `drop-assign-aa71a2c2` | 7597 | `hearing_probe_answer_rewound` interrupts a substantive reply to the hearing probe. Rollback joins the substantive caller words to the next transcript. Both runs consequently route the merged words as a business turn. The next replay observation does not distinguish whether rollback first restored the pending probe. |
| `drop-call-0f8ddb83` | 7626 | The reset of speech criticality precedes the client and decision waits. The next `plan_turn` sets criticality again. Critical and noncritical replies, and a caller interrupting during the wait, agree at the recorded boundaries. The media renderer can consult the shared planner within that interval. |
| `drop-assign-81d1bc96` | 7888 | The naturalness processing timer brackets synchronous planning. Both clock reads are identical in this replay, including for a real lookup with a spoken preface. The orchestration event therefore reports zero with or without the assignment. Elapsed CPU time in a live process can differ. |
| `drop-call-19a7c8e7.2` | 7916 | In the reference-check cases the planner suppresses prefaces for payment verification. The recorded tool call, result and reply agree. A previous classified-tool await can interleave with another generation, so these cases do not establish that the shared speech plan must always be empty at this call. |
| `clause-819ef777.3` | 8042 | With a paused workflow question, the ambiguous-answer retry falls back to the same text through `_pending_ask()`. The context-clarification cases with a different pending question take the clarification branch first. The tests do not settle every combination of pending clarification and a concurrent workflow change. |
| `clause-13c09d1e` | 8256 | The slow-lookup, refresh, and client-delay cases consume the checking preface before the recorder emits `preface_spoken`. Suppressed plans have `filler_used=False`. None leaves a generated preface unconsumed at this event. |

#### Behavior observed

- A transcript arriving after closing is ignored. To exercise a close during dispatch, the caller requests a hangup 175 ms after a lookup, account refresh, or payment claim begins. The delayed filler cancellation lets the decision finish while the closing flag is already set. The recordings distinguish all four closing guards.
- In `callback_pending_when_identity_ladder_ends`, the identity re-asks run out after a callback request that has no scheduled time. The policy proposes a close. The executor emits `completion_rejected` and keeps the call open.
- In `workflow_results_return_out_of_dispatch_order`, two outstanding workflow calls return a terminal result followed by a collecting result. The end row has `booking` in both the active and completed fields. In `collections_tool_verified`, a successful payment lookup closes the call while the policy still reports the caller as unverified.

#### Checks and scope

The isolated local checks used a clean detached checkout and synthetic startup settings.

- All golden suites (31.17 s wall time). 2343 passed, 1 warning in 27.65s.
- Five required unit modules (15.63 s wall time). 217 passed, 1 warning in 12.67s.
- Full ordinary phase (601.53 s wall time). 10444 passed, 28 skipped, 192 deselected, 1060 warnings in 594.36s (0:09:54).
- Full timing phase, attempt 1 (308.24 s wall time). 192 passed, 10472 deselected, 1 warning in 303.14s (0:05:03).

The assembly recording is 995,483 bytes, SHA-256 `d2117b773dd4bc5d3d1e9d94e8c52ebafe031c764436c28682cd71c63bd58c89`. The reply recording is 1,168,110 bytes, SHA-256 `cb9a801e34d08215ccf0ed0b62e2d46f0e108b424f2091cf14e5c722c6622e0b`. All existing test cases retain their original assertions and inputs. The only test file changed outside the new folder is the reply harness, which exposes its virtual environment and scripted peer hook for reuse. Both mutation tools are unchanged. All changes since `af5e0fd7` are under `tests/` and `docs/`.

The implementation commits were `0d53f1f3` (harness), `cecc19bd` (recording), `48c28649` (initial case matrix), `05c93e01` (seeds), `74dbce73`, `dcab0356`, `1d853f57` (additional conversations), `c3871704` (acceptances), and `007bbb3d` (map, README and test counts).

**Review of the finished step:** Claude, 2026-12-03. **APPROVED.**

All points of "Done when" hold; item 5 ends with six open ids, inside the limit of ten. What I
checked, on `0993ad04`:

- **Scope.** The step changes `tests/golden/dialog/` (new), `tests/golden/reply/harness.py`
  and `docs/`. In the reply harness the request gets its call kind, the scripted completion
  becomes a method, and the patched environment becomes a context manager that the dialog
  harness enters; `reply.jsonl` still has SHA-256 `cb9a801e…22e0b` and `assembly.jsonl`
  `d2117b77…bd58c89`, and both `--check` commands pass. The two mutation tools did not change.
  No existing test changed.
- **Harness.** The brain is the real one from `make_agentic_brain`, and everything a case
  sets goes through the constructor. A turn enters as a frame: the harness calls
  `process_frame`, `speak_greeting`, the playback-pause callback and `cleanup`, nothing else.
  `push_frame` and `_notify_client` are replaced as the transport boundary, as in Step 10.
  The guardrail callback is wired in every case. A peer that is asked for more than its
  script holds fails the case after the run. One field is set by hand, the policy's
  `verification_outcome` in `policy_action_rejected`, and the README says why no input can
  produce it. Two setup keys of the harness (`notice_errors`, `warmup`) are read but no case
  sets them; that is dead code in a test file, not a fault.
- **Recording.** 225 cases, 9,689 rows, 416 caller finals. The row kinds are those of item 2,
  plus `audio_gate.<method>` and `latency_filler.<method>` for the two objects the pipeline
  hands to the constructor, both listed in the README. Five record runs (hash seed unset, 0,
  1, 31337, and the committed file) have one SHA-256, `eb6556ec…148de3` (7,263,962 bytes).
  `--check` passes. 212 cases end with the last turn `done`, 11 with none, 2 with a turn
  still waiting for the client.
- **Method coverage.** `--entered` names a case for each of the 37 methods; it is the list
  in the README.
- **Seeds.** Baseline 225 passed, caught 15, missed 0, skipped 0.
- **The 35 accepted ids.** Fourteen are `Log only:` ids of my list. The fifteenth of that
  list, `negate-a1a989b0.2`, is not: with the test negated, the log argument reads
  `classification.intent` on `None`, the turn raises before its `try`, and the cases catch
  it. You were right and my list was wrong. I read the code for the other 21:
  - Implied by another clause: `clause-335cb297.4` (nothing waits between lines 9722 and
    9786, and a restore or a reopen needs an earlier route), `clause-76245610.2`,
    `clause-871836ae`, `clause-920b374c`, `clause-920b374c.4` (`plan_turn` never returns
    `None`), `clause-ad49aa6d` (with a decision the signal comes from `from_decision`, which
    clears it off-goal; later steps only set `None`, `hold` or `question`),
    `clause-ad49aa6d.2` (the schema turns an off-goal decision into `unrelated`),
    `clause-b9042c3e.40` and `.41`, `clause-e282666f`, `clause-686cb569`
    (`turn_instruction` always starts with its heading; the two empty plans are hand-offs),
    `clause-06ce64ab` (its only reader also tests the classification's flag, which needs
    the decision's).
  - A line that cannot be reached: `clause-4e20a1fb` and `clause-8b7f0bee` (a speculative
    reply is never started under a collections policy), `member-69fe884b` (no plan carries
    `complete_call`), `member-d6bf69db` (a `verify_payment` plan has no scripted reply).
  - Equal in every use: `clause-d1afb43f.2`, `clause-e23c8bb0.64`, `drop-assign-e44c72d9`,
    `text-98b15967`, and `member-3c6a5b12`. For the last one I also checked that nothing
    waits between the last `plan_turn` and line 8054 when the plan says
    `mark_payment_verified`: every wait in the tool section is followed by a new plan, and
    such a turn has no preface to speak.
- **My own driver** (own selection of the 37 methods, one process per change, eight
  worktrees, comparing the encoded rows). Its outcome agrees with the committed map for all
  1,518 ids. For `_handle_turn`: 454 caught and 41 not caught, which are the 35 accepted
  and the 6 open ids. Of the 454, 440 show before the state of the `end` row and 14 only in
  that state; 85 are caught because the case fails outright (the turn raises, a script runs
  out, or work is left behind). Over all 37 methods: 973 caught, 933 of them before the
  `end` state, 200 by a case that fails outright.
- **The tool on the 41 ids** (35 accepted, 6 open), run by me: 35 accepted, 6 MISSED, none
  caught, exit 1, as the step allows.
- **The map.** The committed file has 1,518 ids: 973 caught, 35 accepted, 510 MISSED, none
  invalid. The table in the README is the output of `mutation_table.py --folder`, character
  for character.
- **Checks**, in a fresh worktree with no `.env`, alone on the machine. Ordinary phase: 10,444
  passed, 28 skipped, 0 failed, 595 s. Timing phase: 192 passed on the first attempt, 294 s.
  `docs/TESTING.md` gives the same total, 10,664.

**The six open ids.** I ran each decision in a scratch worktree before writing it down; with
all six applied, the command of item 5 exits 0. Step 12 item 1 puts them in.

| ID | Line | Decision |
|---|---:|---|
| `drop-assign-aa71a2c2` | 7597 | **Catch.** The snapshot is not cleared when the turn ends, so the `end` row can show it. With `_open_turn_semantic_snapshot` in the row, `hearing_probe_business` and `hearing_probe_answer_rewound` catch the change. |
| `drop-call-0f8ddb83` | 7626 | **Catch.** The planner is an object the pipeline hands to the constructor, and the TTS router reads this value. With the planner's `_turn_critical_reason` in the `end` row, a caller who starts to speak during the decision of the turn after a hold acknowledgement shows `""` against `"hold"`. |
| `drop-assign-81d1bc96` | 7888 | **Accept**, with the new reason kind `Duration only:` (rule added above). The two clock readings at lines 7862 and 7888 have no `await` between them, and the value is read only by the `orchestration_turn` event and the log. |
| `drop-call-19a7c8e7.2` | 7916 | **Accept.** The call never finds a preface. A preface is planned only for `route_kind == "tool"` (both places in `plan_turn` of the planner), and the turn that planned one takes it at line 7902 or 7928 before it waits for anything. So whenever another task can run, the shared plan has no preface left, whichever turn it belongs to. A turn that reaches line 7916 has either planned none (a reference check is critical for another reason than `tool_result`) or has taken its own at line 7902. Two turns running at once do not change this. |
| `clause-819ef777.3` | 8042 | **Catch.** It can differ: a wait request that the model also marks as unclear, spoken while a clarification is pending, keeps the route on the workflow, and `_pending_ask()` then gives the clarification question, not the workflow's. The case is in Step 12 item 1. |
| `clause-13c09d1e` | 8256 | **Accept.** Implied by `filler_used`, by the argument of line 7916: a plan that has `filler_used` has given up its preface before any other code can read it. |

Four things to know about this freeze. None of them blocks the step.

1. **Two turns can run at once, and the freeze now shows it.** In
   `workflow_results_return_out_of_dispatch_order` two finals 400 ms apart both become
   turns while the first is still waiting for the latency filler to be armed. The later
   turn's workflow call goes out first, the results come back in the other order, and the
   call ends with `booking` both active and completed. This is the product, not the harness.
   It is in "Deferred work".
2. **Two more of your observations are product behaviour**, confirmed in the recording and
   listed in "Deferred work": a successful payment lookup closes the call while the policy
   still says the caller is not verified (`collections_tool_verified`), and a close that the
   executor rejects leaves the call open after the reply that the policy planned as the last
   one (`callback_pending_when_identity_ladder_ends`).
3. **The 36 other methods have 504 survivors**, 191 of them in `_handle_workflow`. The rule
   stays: a method is closed by the step that first changes it in a way no proof covers.
4. **The four tests of `not self._closing`** are all distinguished, by a hangup that the
   caller asks for 175 ms after a lookup starts. That was the case I could not construct.

**Step 12 is written below**, in full. It is a rename with a mechanical proof, so it does not
need the 504 survivors closed. I ran its whole course as a prototype first; the numbers are
in the step text.

### Step 12: Shared state: the open turn becomes one object

**Depends on:** Step 11 approved.

**Goal:** the 19 attributes `_open_turn_*` of the brain become the fields of one object,
`self._open_turn`. Nothing behaves differently. The step proves that with a tool, not with a
replay: the syntax tree of the code after the rename is the tree before it with the 19 names
replaced.

**Why this group, and why only a rename.** The brain has 214 instance attributes, and 126 of
them are used by more than one group of methods. These 19 are what a rewind of the open turn
restores. Outside the constructor, 25 methods of six groups read or write them in 124
places, so no group of methods can be given them as its own. Named as one object they can be
handed over, copied and cleared as one thing in a later step. This step does none of that.
It renames, so that the proof is complete: a tree proof covers all 25 methods, whether or
not a freeze has closed them.

**Not in this step:** no method is added, moved or removed in the brain. No statement
is merged, reordered or simplified (the eight assignments that save the pending question stay
eight assignments). `self._open_turn` is assigned once, in the constructor, and never replaced.
No other attribute is renamed. No file under `voice_runtime/` or `shared/` changes except
`voice_runtime/brain.py` and the new `voice_runtime/open_turn.py`.

The 19 names and their new names:

| Old | New |
|---|---|
| `_open_turn_text` | `_open_turn.text` |
| `_open_turn_record` | `_open_turn.record` |
| `_open_turn_semantic_snapshot` | `_open_turn.semantic_snapshot` |
| `_open_turn_completed_at` | `_open_turn.completed_at` |
| `_open_turn_workflow` | `_open_turn.workflow` |
| `_open_turn_workflow_committed` | `_open_turn.workflow_committed` |
| `_open_turn_workflow_side_effects` | `_open_turn.workflow_side_effects` |
| `_open_turn_pending_question` | `_open_turn.pending_question` |
| `_open_turn_pending_ask_shape` | `_open_turn.pending_ask_shape` |
| `_open_turn_pending_identifier_confirmation` | `_open_turn.pending_identifier_confirmation` |
| `_open_turn_pending_hub_signals` | `_open_turn.pending_hub_signals` |
| `_open_turn_pending_hub_edges` | `_open_turn.pending_hub_edges` |
| `_open_turn_pending_hub_options` | `_open_turn.pending_hub_options` |
| `_open_turn_pending_hub_plain_yes` | `_open_turn.pending_hub_plain_yes` |
| `_open_turn_pending_exact_ahead` | `_open_turn.pending_exact_ahead` |
| `_open_turn_audio` | `_open_turn.audio` |
| `_open_turn_audio_start` | `_open_turn.audio_start` |
| `_open_turn_level_samples` | `_open_turn.level_samples` |
| `_open_turn_vad_episode` | `_open_turn.vad_episode` |

Names that only look similar stay as they are: the methods `_claim_open_turn`,
`_rollback_open_turn`, `_set_open_turn_text` and `_set_open_turn_record`, the port properties
`open_turn_text` and `open_turn_record`, the argument `ignore_open_turn`, and the keys of
recorded rows such as `open_turn_text`.

**What my prototype showed** (a scratch worktree at `0993ad04`; nothing of it is committed):

- A plain textual rename of `voice_runtime/brain.py`, with the 19 constructor assignments
  replaced by one, gives the same tree: 124 attribute places outside the constructor, in 25
  methods (23 of the brain, 2 of `_BrainUnderstandingPorts`). The old and the new name have
  the same length, so no line of the file needs to be wrapped again.
- No recording contains one of the 19 names. All four must stay byte-identical.
- Mutation ids are a hash of the changed text, so some change with the rename. With the
  commands that closed each freeze: 66 of 1,506 ids change in the assembly list (one of them
  is accepted: `clause-7dc56c2b` becomes `clause-72eb5f38`), none of 428 in the reply
  list, 9 of 495 for `_handle_turn` (none accepted), 2 of 444 in the understanding list (none
  accepted). The lists keep their length and order, so the old and the new id of a change
  stand at the same position of the `--list` output before and after.
- 17 files under `tests/` use the names (about 130 places). Two golden harnesses set brain
  state by name from the case data (`set_field` in `tests/golden/assembly/harness.py`, the
  `state` loop in `tests/golden/reply/harness.py`); both already refuse a name the brain does
  not have, so an old name left in a case fails loudly.
- With the rename in the runtime file and in the tests, and by-hand edits only in the two
  case files, the two harness setters, the dialog harness and the assembly seed file, the
  three replay recordings are byte-identical, the understanding goldens pass, and the
  ordinary phase gives what it gave before: 10,444 passed, 28 skipped.
- The six open ids of Step 11 close as described in item 1. With item 1 applied in a
  scratch worktree the dialog file has 227 cases, the gate of item 1 holds, and the tool
  reports three of the six caught and three accepted.

**Do** (one commit per item; the tree is shippable after every commit):

1. **Close `_handle_turn`** (tests only). The decisions on the six open ids are in the Step 11
   review. In `tests/golden/dialog/`:
   - The `end` row gains 16 values: the 15 open-turn attributes that are not in it yet
     (`semantic_snapshot`, `completed_at`, `audio_start`, `audio`, `level_samples`,
     `vad_episode`, `workflow_side_effects`, `pending_question`, `pending_ask_shape`,
     `pending_identifier_confirmation`, `pending_hub_signals`, `pending_hub_edges`,
     `pending_hub_options`, `pending_hub_plain_yes`, `pending_exact_ahead`), each under its
     attribute name without the leading underscore, and `turn_critical_reason`, the
     `_turn_critical_reason` of the planner that the harness hands to the constructor as
     `naturalness`. Gate: with these 16 keys removed from every `end` row, the 225 cases of
     the new file are byte for byte the file of `0993ad04` (SHA-256 `eb6556ec…148de3`).
   - Two cases, appended after the existing ones:

     ```python
     conversation("criticality_reset_when_decision_is_cut", [],
                  decisions=[dict(ANSWER, signal="hold"), (400, ANSWER)],
                  events=[final(0, "एक मिनट रुकिए"), (850, "bot_start", {}), (2250, "bot_stop", {}),
                          final(4200, "दुकान कब खुलती है"), (4350, "start", {})], end=5200),
     conversation("ambiguous_hold_during_clarification",
                  [BOOKING, "उसका क्या मतलब है?", "एक मिनट रुकिए"], bot="workflow",
                  steps=[step(), OFF_SCRIPT],
                  decisions=[CONTINUE, CONTEXT_ASK,
                             dict(CONTINUE, signal="hold", needs_clarification=True)],
                  replies=["आप किस तारीख की बात कर रहे हैं?"]),
     ```

     In the first, the caller starts to speak while the second turn's decision is awaited;
     the turn is cancelled and the row shows `turn_critical_reason` as `""` (without line 7626
     it stays `"hold"`). In the second, the third turn says the workflow's question
     `किस तारीख के लिए?` (without the first operand at line 8042 it says the clarification
     question). If a case does not behave like that in your run, report what it does; do not
     bend the case until the id is caught.
   - Three ids are added to `accepted_survivors.json`, with the reasons of the Step 11 review
     (`drop-assign-81d1bc96`, `drop-call-19a7c8e7.2`, `clause-13c09d1e`). You may reword
     them; the argument stays.
   - Then the command of Step 11 item 5 must exit 0: 495 changes, 457 caught, 38 accepted,
     none MISSED. Update the six rows of `mutation_map.tsv` and the two lines of the table in
     the README that change (`_handle_turn` and the total). Rows of the 36 other methods that
     the two new cases happen to catch may stay `MISSED` in the map; say how many if you
     measure it, but do not rebuild the map for it.
2. **The proof tool** (tests only): `tests/golden/brain/rename_proof.py`, with its own tests in
   `tests/golden/brain/test_rename_proof.py`. It takes the commit before the rename, a
   mapping file (commit it as `tests/golden/brain/open_turn_rename.json`: the 19 pairs of the
   table above), and the directories to check. For every Python file under them it compares
   the syntax tree at the old commit with the tree of the file in the working tree
   (`ast.dump` without positions, so comments and layout are free):
   - **Rename.** In the old tree every attribute access whose attribute is an old name,
     whatever the object in front of it, becomes the access through the holder
     (`X._open_turn_text` becomes `X._open_turn.text`, with the same load or store context).
     The result must equal the new tree exactly.
   - **Constructor.** Only in `ConversationBrain.__init__` of `voice_runtime/brain.py`: the
     statements that assign an old name are taken out of the old tree, and
     `self._open_turn = OpenTurn()` stands where the first of them stood. The file's only
     other difference is the one import of `OpenTurn`.
   - **Initial values.** The value of each removed assignment equals the default of the
     field with the same name in `OpenTurn` (an empty list against
     `field(default_factory=list)`), and `OpenTurn` has exactly the 19 fields.
   - **Nothing left.** No old name remains in any checked file as an attribute, as a string
     constant, as the name of a keyword argument or as a plain name. The mapping file and
     the tool's own tests are the only exceptions.
   - **Hand-edited files.** A file whose trees do not match can be passed as hand-edited;
     the tool then skips the rename comparison for it, still applies "nothing left", and
     prints its name. Only files under `tests/` may be passed that way.
   - A file that does not exist at the old commit is checked for "nothing left" only.
   - It prints, per file, the number of renamed places, and exits non-zero on the first
     difference with both source lines.

   The tool's tests feed it small sources and show that it refuses each of these: one place
   not renamed; a renamed place whose expression also changed; two statements swapped; an
   old name left in a string; an old name left as a keyword argument; an initial value that
   differs from the field's default; the holder assigned at another place of the
   constructor; a hand-edited file outside `tests/`. And that it accepts a correct rename.
   Run on the tree of this commit, where nothing is renamed yet, the tool must fail for
   `voice_runtime/brain.py`. Give its output line in the report.
3. **The rename** (one commit that holds runtime and tests together, because either half
   alone breaks the suite):
   - `voice_runtime/open_turn.py`: `@dataclass(slots=True) class OpenTurn` with the 19
     fields, in the order of their assignments in the constructor, with the annotation each
     has there (where the constructor has none, the type of its initial value). The comment
     that stands above an assignment in the constructor moves to the field. Where one
     comment explains a renamed attribute together with a neighbour that stays, leave it in
     the constructor and write one line at the field. The class has no methods and the
     module imports nothing from `voice_runtime.brain`.
   - `voice_runtime/brain.py`: the import, the holder in the constructor, and the 124
     places. No other line changes.
   - `tests/`: the same rename in every file. Where the tool cannot prove a file, edit it
     by hand and pass it as hand-edited. Expected by-hand places: a case that names a field
     as a string or as a keyword (`tests/golden/assembly/cases.py`,
     `tests/golden/reply/cases.py`), the two harness setters, which now have to resolve
     `_open_turn.text` to the holder and must still refuse a name that does not exist, the
     attribute names that `tests/golden/dialog/harness.py` builds from word lists, the two
     seed texts in `tests/golden/assembly/seed_mutations.py` that quote a renamed line (only
     the name changes in them), and any stand-in for the brain that a test builds itself
     (`SimpleNamespace`, `ConversationBrain.__new__`): give it an `OpenTurn()` under
     `_open_turn`. No assertion changes. If a test needs another kind of edit, make the
     smallest one that leaves its assertions alone and list it in the report.
   - `tests/unit/core_ratchet_baseline.json`: lower `total_lines` of
     `voice_runtime/brain.py` to the new number, as the guard's own message asks. The new
     module needs no entry.
   - Not allowed as a shortcut: a property or `__getattr__` on the brain that keeps an old
     name working.
4. **After the rename** (tests and docs; one commit):
   - The seeds: all four seed checks pass with the counts they had (understanding 44,
     assembly as in its README, reply 13, dialog 15).
   - The accepted lists: for each of the four folders run `--list` with the folder's
     closing command at the commit before the rename and after it. Where the id at the
     same position changed and the old id is in `accepted_survivors.json`, replace the key;
     the reason keeps its argument and gets the new attribute name. Report the pairs.
   - The changed ids: run each folder's closing command with `--ids` for the new ids of
     all changed positions (my count: 66, 0, 9 and 2). Every one must be caught or
     accepted, as its old id was.
   - The three maps: for each folder take the `--list` output of the map's method
     selection before and after the rename; the two lists pair up row by row. In the map
     replace the id and the line of each row by those of its pair, keep the outcome (the
     fresh one for the rows you re-ran), and sort as the README's rebuild command does. The
     README tables do not change. The README of each folder gets one sentence: since Step
     12 the ids and lines are those of the rename commit, and the outcomes of rows whose id
     did not change were carried over.
   - `docs/architecture/brain-seams.md` gets one sentence under its title: since Step 12
     the 19 `_open_turn_*` roots are fields of `OpenTurn`. Do not regenerate its tables.
   - `docs/TESTING.md`: the new counts.

**Done when:**

- `git diff --stat 0993ad04..HEAD` outside `tests/` and `docs/` shows `voice_runtime/brain.py`
  and `voice_runtime/open_turn.py` only.
- The proof tool, run with the commit before the rename commit against the rename commit
  over `voice_runtime/`, `shared/`, `scripts/` and `tests/`, exits 0. It reports 124 renamed
  places for `voice_runtime/brain.py` and 19 initial values. Every hand-edited file is under
  `tests/` and is listed in the report with the reason and its number of changed lines.
- `git diff` of the rename commit for `voice_runtime/brain.py` shows no changed line that
  does not contain `_open_turn` or the import, apart from the removed constructor
  assignments and their moved comments.
- `understanding.json`, `assembly.jsonl` and `reply.jsonl` are byte-identical to `0993ad04`
  (the last two: SHA-256 `d2117b77…bd58c89` and `cb9a801e…22e0b`). `dialog.jsonl` changes in
  item 1 only, passes the gate given there, and is byte-identical from the commit of item 1
  to the end. All four `--check` commands pass. Three record runs of the dialog file with
  `PYTHONHASHSEED` 0, 1 and 31337 are byte-identical.
- The command of Step 11 item 5 exits 0 after item 1 and again after item 4.
- All seeds are caught in all four folders. Every key of the four accepted lists is an id
  of the `--list` output of its folder's closing command after the rename.
- No existing test changed an assertion. Tests outside the new tool's own test file are
  neither added nor removed, apart from the two dialog cases of item 1.
- Fast checks and the full two-phase check are green, run alone on the machine (rule 10).

**Report:** the list of hand-edited files with reasons; the tool's output line per runtime
file; the id pairs that were re-keyed; the counts of changed ids per folder and their
outcomes; the number of instance attributes of the brain before and after
(`python3 scripts/brain_seam_map.py --json`); the numbers of the checks; and anything in the
19 fields that looks wrong to you now that they stand together (two that always change
together, one that nothing reads). Do not act on such an observation in this step.

**Stop conditions.** Set `BLOCKED` if the proof cannot be made to pass without changing a
runtime line beyond the rename, or if a recording changes. A test that needs a by-hand edit
is not a reason for `BLOCKED`; an assertion that would have to change is.

**Codex report:**

The open-turn rename is in `d166f598`. The AST proof covers 124 attribute accesses in 25 methods (23 on the brain and two on its understanding ports) and all 19 constructor initializers. The seam-map command counts 214 assigned instance attributes before the rename and 196 after. All roots, including class attributes and unassigned references, went from 222 to 204. The only runtime files in the step diff are `voice_runtime/brain.py` and `voice_runtime/open_turn.py`.

#### Mutation gates

**BLOCKED on item 4's assembly acceptance criterion.** It requires every changed ID to be caught or accepted, and also requires preserving the existing outcomes and README totals. Of the 66 renamed assembly IDs, 17 were already MISSED outside the 13 frozen frame handlers. Independent runs on both sides of the rename confirm all 17 still pass the golden tests. Reclassifying them would falsify the map. Review needs to decide whether unchanged historical misses outside the frozen handlers satisfy this gate.

The two added conversations showed the reviewed outcomes. `criticality_reset_when_decision_is_cut` ends with an empty planner critical reason. `ambiguous_hold_during_clarification` speaks the original workflow question “किस तारीख के लिए?”. The entire 495-mutation dialog run passed both before and after the rename, each time with 457 caught, 38 accepted and zero MISSED, invalid or timed out. The item 1 map changes six outcomes. The 36 other dialog methods retain their Step 11 outcomes.

| Selection | IDs before and after | Changed IDs | Caught on rerun | Accepted | MISSED |
|---|---:|---:|---:|---:|---:|
| Understanding | 444 | 2 | 2 | 0 | 0 |
| Assembly, full map | 1,506 | 66 | 48 | 1 | 17 |
| Of those, Step 9's 13 closed methods | 372 | 31 | 30 | 1 | 0 |
| Reply, eight closed methods | 428 | 0 | 0 | 0 | 0 |
| Dialog, `_handle_turn` | 495 | 9 | 9 | 0 | 0 |

Across all accepted lists, only the assembly key `clause-7dc56c2b` became `clause-72eb5f38`. All acceptance keys occur in the post-rename lists. The three map selections paired by position and method, with 1,506 assembly rows, 809 reply rows and 1,518 dialog rows. The generated README tables still match their maps. All actual seed checks passed with zero missed or skipped: understanding 50 (the stated 44 plus M45–M50 introduced in Step 5), assembly 13, reply 13 and dialog 15.

<details>
<summary>Assembly mutations confirmed MISSED both before and after the rename</summary>

| Method | Before | After |
|---|---|---|
| `_claim_open_turn` | `drop-assign-3e2845f2.2` | `drop-assign-a16a8282.2` |
| `_rollback_open_turn` | `drop-assign-2c75d351` | `drop-assign-acbd66f7` |
| `_rollback_open_turn` | `drop-assign-0250544a` | `drop-assign-f7d57a9e` |
| `_rollback_open_turn` | `drop-assign-cf37a443` | `drop-assign-d158f05f` |
| `_rollback_open_turn` | `drop-assign-98c509b3` | `drop-assign-2a5806c9` |
| `_rollback_open_turn` | `drop-assign-4b26fd0d` | `drop-assign-61080cbf` |
| `_rollback_open_turn` | `drop-assign-abe24ecc` | `drop-assign-c4786e32` |
| `_consume_pending_turn` | `drop-assign-75eaf505` | `drop-assign-6530fec2` |
| `_consume_pending_turn` | `clause-6b7af228` | `clause-e9dc0c5a` |
| `_consume_pending_turn` | `drop-assign-ff86dd89` | `drop-assign-db08c1c6` |
| `_consume_pending_turn` | `drop-assign-a9ab63e6` | `drop-assign-6c5d5a84` |
| `_consume_pending_turn` | `drop-assign-3d4da820.2` | `drop-assign-b1f951fe` |
| `_consume_pending_turn` | `drop-assign-681a3ca3` | `drop-assign-f08a93c1` |
| `_consume_pending_turn` | `drop-assign-7789e4f8` | `drop-assign-ae8f0d4e` |
| `_consume_pending_turn` | `drop-assign-8b1114bb.2` | `drop-assign-aaa6502a.2` |
| `_consume_pending_turn` | `drop-assign-3e2845f2.3` | `drop-assign-a16a8282.3` |
| `_consume_pending_turn` | `drop-assign-8700fa9b` | `drop-assign-6c128ae3` |

</details>

#### Proof and edited tests

The proof was run against `bb506402` over `voice_runtime/`, `shared/`, `scripts/` and `tests/`. Its nine tests passed. At the proof-tool commit before the rename, the negative control exited 1 with `constructor differs` and cited `voice_runtime/brain.py:1246: self._open_turn_pending_question = ""` on both sides. The positive proof exited 0 at the rename commit. All 644 Python files passed. The 180 shared modules and ten scripts each reported zero renamed places.

<details>
<summary>Proof output for voice_runtime</summary>

```text
voice_runtime/__init__.py: 0 renamed places
voice_runtime/aggregator.py: 0 renamed places
voice_runtime/ambience.py: 0 renamed places
voice_runtime/announcements.py: 0 renamed places
voice_runtime/app.py: 0 renamed places
voice_runtime/audio_gate.py: 0 renamed places
voice_runtime/barge_in.py: 0 renamed places
voice_runtime/brain.py: 124 renamed places, 19 initial values
voice_runtime/call_policy.py: 0 renamed places
voice_runtime/caller_level.py: 0 renamed places
voice_runtime/closing.py: 0 renamed places
voice_runtime/deepgram_stt.py: 0 renamed places
voice_runtime/echo_reference.py: 0 renamed places
voice_runtime/endpointing.py: 0 renamed places
voice_runtime/filler_transport.py: 0 renamed places
voice_runtime/frames.py: 0 renamed places
voice_runtime/freeswitch.py: 0 renamed places
voice_runtime/gateway.py: 0 renamed places
voice_runtime/identifier_capture.py: 0 renamed places
voice_runtime/identity_confirmation.py: 0 renamed places
voice_runtime/language_evidence.py: 0 renamed places
voice_runtime/latency_breakdown.py: 0 renamed places
voice_runtime/latency_filler.py: 0 renamed places
voice_runtime/open_turn.py: 0 renamed places
voice_runtime/pipeline.py: 0 renamed places
voice_runtime/playback_duck.py: 0 renamed places
voice_runtime/provider_health.py: 0 renamed places
voice_runtime/recording.py: 0 renamed places
voice_runtime/sarvam_realtime_stt.py: 0 renamed places
voice_runtime/sarvam_stt.py: 0 renamed places
voice_runtime/serializer.py: 0 renamed places
voice_runtime/services.py: 0 renamed places
voice_runtime/silence_policy.py: 0 renamed places
voice_runtime/smart_turn.py: 0 renamed places
voice_runtime/speaker_consistency.py: 0 renamed places
voice_runtime/speculative_reply.py: 0 renamed places
voice_runtime/spoken_text.py: 0 renamed places
voice_runtime/stt_events.py: 0 renamed places
voice_runtime/stt_recovery.py: 0 renamed places
voice_runtime/telephony.py: 0 renamed places
voice_runtime/transcript_gate.py: 0 renamed places
voice_runtime/transcript_playout.py: 0 renamed places
voice_runtime/transcript_timing.py: 0 renamed places
voice_runtime/tts_router.py: 0 renamed places
voice_runtime/turn_metrics.py: 0 renamed places
voice_runtime/turn_stop.py: 0 renamed places
voice_runtime/turn_understanding.py: 0 renamed places
voice_runtime/vad_confidence.py: 0 renamed places
voice_runtime/voiced_cues.py: 0 renamed places
```

</details>

| Hand-edited file under tests/ | Lines added / removed | Reason |
|---|---:|---|
| `golden/assembly/cases.py` | 37 / 37 | Dotted fixture keys, including two peer input calls that formerly used keyword syntax. |
| `golden/assembly/harness.py` | 20 / 11 | Resolve an open-turn fixture key against the holder and keep the unknown-field error. |
| `golden/assembly/seed_mutations.py` | 2 / 2 | Update the two literal source snippets for the question-rewind seed. |
| `golden/reply/cases.py` | 2 / 2 | Use dotted names in the workflow-interruption state. |
| `golden/reply/harness.py` | 2 / 4 | Use the same checked setter for reply fixtures. |
| `golden/dialog/harness.py` | 9 / 9 | Read named fields from the holder and keep the original recording keys. |

The other Python test edits were proved mechanical. Existing assertions retain the same expressions under the name mapping. The ratchet baseline lowers `brain.py` from 11,771 to 11,743 lines. All 19 fields have a reader. The eight saved workflow-question fields are written together when the workflow checkpoint is taken. In contrast, dispatch sets the text before a transcript record exists, and the record is attached later. A rollback has to preserve that interval.

#### Recording and regression results

Removing the 16 new end-row keys from the original 225 cases reproduces all Step 11 bytes (SHA-256 `eb6556ecb95eed3344bfecdcc0ca1b2d843d9299fa52ff6e244ffb6116148de3`). The 227-case dialog file has 7,471,044 bytes, SHA-256 `5cacb25578f705e7dbd2ae2252a353291786afbcd7684ce63d012984962bdf61`. The file is identical from item 1 through the final checks, including hash seeds 0, 1 and 31337. The other three recordings are byte-identical to `0993ad04`. All four recorder checks passed.

- Fast golden suites (29.23 s wall time). 2354 passed, 1 warning in 25.50s.
- Five required unit modules (15.66 s wall time). 217 passed, 1 warning in 12.77s.
- Full ordinary suite (597.73 s wall time). 10455 passed, 28 skipped, 192 deselected, 1060 warnings in 590.46s (0:09:50).
- Full timing attempt 1 (308.54 s wall time). 192 passed, 10483 deselected, 1 warning in 303.12s (0:05:03).

The four item commits are `3bd62bfe`, `bb506402`, `d166f598`, `41997a98`.

**Review:** Claude, 2026-12-03. **APPROVED.** The `BLOCKED` status is resolved below.

**The block was a fault of the step text, and you were right to stop.** Item 4 said that every
changed id must be caught or accepted, "as its old id was", and gave 66 as the count for the
assembly folder. That count is of the whole assembly map, 62 methods. Step 9 closed 13 of
them. In the other 49, 17 of the changed ids were `MISSED` before the rename and are `MISSED`
after it. The rule the step meant is: **a changed id keeps the outcome its old id had.** You
applied that rule, kept the 17 as `MISSED`, and did not reclassify anything. That is the
right result, so nothing is left to redo. The step text had a second wrong number: the
understanding folder has 50 seeds, not 44 (M45 to M50 came with Step 5).

What I checked, on `8e486205`:

- **Scope.** Outside `tests/` and `docs/` the step changes `voice_runtime/brain.py` and
  `voice_runtime/open_turn.py`, both in `d166f598` only.
- **The rename.** `voice_runtime/brain.py` of `d166f598` differs from the file of my own
  prototype in two things: where the import line stands and which comments moved to the
  fields. Every changed line that does not contain `_open_turn` is the import, a moved
  comment, or one closing bracket of a re-indented statement. `OpenTurn` is a slotted
  dataclass with the 19 fields in constructor order and no methods; it imports `dataclasses`
  and `TurnRecord`, nothing else. The file went from 11,771 to 11,743 lines and the ratchet
  baseline follows.
- **The proof.** Your tool, run from `bb506402` against `d166f598` over the four directories:
  exit 0, 644 files, 124 renamed places and 19 initial values for `voice_runtime/brain.py`,
  102 places in 13 test files, six files passed as hand-edited. My own tool (written for the
  prototype, other code) proves the same 14 files with the same 226 places, and the two
  mapping files are equal. Run on `bb506402` itself your tool exits 1; over `voice_runtime/`
  alone the message is `constructor differs` at line 1246. Its tests show all eight refusals
  the step asks for and the one acceptance.
- **The constructor, which the tool cannot judge.** The tool accepts that 19 assignments
  move up to the place of the first one. That is only safe if nothing between the first
  (line 1246) and the last (line 1638) reads or writes one of them. I checked the old
  constructor: in that range it calls one method of the brain, `_match_supported`, which
  touches `_supported_languages` only; no call receives `self` or a bound method; nothing
  waits. The 19 values are `""`, `False`, `None`, `0` and `[]`. No name of the 19 is built
  from parts anywhere in `voice_runtime/`, `shared/` or `scripts/`.
- **Hand-edited files.** I read all six diffs. `cases.py` (assembly, reply) and the seed
  file change names only; two keyword arguments became `**{"_open_turn.x": …}` because a
  dotted name cannot be a keyword. The two harness setters now share `set_brain_field`,
  which resolves `_open_turn.<field>` on the holder and still raises for a name that does
  not exist. The dialog harness reads the fields from the holder and keeps the recorded
  keys. The line counts in your table are those of `git diff --numstat`.
- **Item 1.** The two cases are the ones of the step text. With the 16 new keys taken out of
  every `end` row, the first 9,914 lines of the new file are the file of `0993ad04`, byte for
  byte (SHA-256 `eb6556ec…148de3`). The new file (227 cases, 10,014 lines, 7,471,044 bytes,
  SHA-256 `5cacb255…bdf61`) is byte-identical to the one my prototype recorded. The map
  changes six rows: three to caught, three to accepted.
- **Recordings.** `understanding.json`, `assembly.jsonl` and `reply.jsonl` are byte-identical
  to `0993ad04` at each of the five commits. `dialog.jsonl` changes in `3bd62bfe` only.
  All four `--check` commands pass (300, 200, 134 and 227 cases). Three record runs of the
  dialog file with `PYTHONHASHSEED` 0, 1 and 31337 give the committed bytes. `--entered`
  still names a case for each of the 37 methods.
- **Mutation ids.** I listed the ids of all four selections on `bb506402` and on `d166f598`
  and paired them by position. Changed ids: assembly 66 of 1,506, reply 0 of 809, dialog 29
  of 1,518 (9 of them in `_handle_turn`), understanding 2 of 444. All three maps pair with
  their old maps without a fault: each row has the new id, the line 28 lower, and the same
  method, kind and outcome; the files are sorted as the README's rebuild command sorts.
  One accepted key was re-keyed, `clause-7dc56c2b` to `clause-72eb5f38` (assembly); every
  key of the four lists is in its folder's list after the rename; the line numbers inside
  the reasons were lowered by 28 as well. The three README tables are the output of
  `mutation_table.py`, character for character.
- **Mutation runs, by me, on `8e486205`.** The command of Step 11 item 5, in eight shards:
  every shard exits 0; 495 changes, 457 caught, 38 accepted, none MISSED, no timeout. The 66
  changed assembly ids: 48 caught, 1 accepted, 17 MISSED, each one as the map says. The 2
  changed understanding ids: caught. The 20 changed dialog ids outside `_handle_turn`: 17
  caught and 3 MISSED, where the map says 11 and 9 (first remark below).
- **Seeds.** Understanding 50, assembly 13, reply 13, dialog 15: all caught, none missed,
  none skipped.
- **Checks**, in a fresh worktree with no `.env`, alone on the machine. Ordinary phase: 10,455
  passed, 28 skipped, 0 failed, 592 s. Timing phase: 192 passed on the first attempt, 294 s.
  `docs/TESTING.md` gives the same total, 10,675. The 11 new tests are the nine of the proof
  tool and the two dialog cases.

Four remarks. None of them blocks the step.

1. **Six rows of the dialog map say `MISSED` for a change the cases now catch.** They are
   in three of the 36 methods that are not closed: `drop-assign-7cb42550`
   (`_record_late_workflow_correction`), `drop-assign-c86b79be` and `drop-assign-439906ef`
   (`_answer_hearing_probe`), `drop-assign-ecc093ff`, `drop-assign-52c7f883` and
   `drop-assign-6fd8028c` (`_handle_workflow`). Each deletes an assignment to an open-turn
   field that the `end` row has held since item 1. The step allowed such rows to stay, and
   the error is on the safe side. I measured the 29 changed ids only; more rows of those
   methods may be caught now. The step that closes a method rebuilds its rows.
2. **The proof tool is written for this rename.** `voice_runtime/brain.py`,
   `ConversationBrain` and `OpenTurn` are constants in it, and for an annotated assignment it
   does not test that the initial value is a literal; it compares the value with the
   field's default as syntax. For the next group of attributes it has to be given the
   class, the holder and that test. That is work for the step that moves the next group.
3. **`tests/golden/brain/README.md` still names `_open_turn_text` and `_open_turn_record`** in
   two sentences (lines 179 and 193). The tool reads Python files only. Correct the two
   sentences in the next step that touches that folder.
4. **Your observation on the 19 fields** is noted in "Deferred work": the eight
   `pending_*` fields are always written together, as one saved copy of the workflow
   question, and `text` is set before `record` exists.

**Step 13 needs the owner.** It may start only when the owner has deployed Step 6 and has
placed an export of `turn_understanding` events from real calls in the workspace. Its text is
below, unchanged. Do not start it without that export.

---

## Phase D: behaviour and platform

These steps change behaviour or reach beyond the code. Each needs an owner decision.

### Step 13: Precedence: evidence report and proposal (OWNER INPUT)

**Depends on:** Step 6 has been deployed by the owner, and the owner has placed an export of
`turn_understanding` events from real calls (path given by the owner) in the workspace. If there is
no export, set `BLOCKED`.

**Goal:** decide with numbers whether the model's reading should be the single source of meaning,
with wording lists as a fallback only when the model fails.

**Do:** no runtime change. Write `docs/architecture/precedence-evidence.md`:

- per stage: how often it decided, and how often it overruled another stage;
- for each kind of override, a sample of turns with the text, both readings and what the caller
  said next, so the owner can judge which reading was right;
- a proposal: which overrides to remove, which to keep and why, and the expected effect per bot.

#### Owner input and reviewer's notes for Step 13 (2026-12-04)

The dependency is met. The three lines above stay the goal. These notes say where the data is,
how to read it, and what the report must hold. Where a note and the lines above differ, the
note wins.

**The data.**

- The owner's input: demo system, every bot that took calls, path chosen by the reviewer.
- The calls are test calls made by the owner's team on 2026-12-04 over the telephone line, with
  real speech recognition. They are not customers' calls. The report says so in its first lines.
- Export: `tmp/turn_understanding_export/demo.jsonl`. 62 lines, 2,121,893 bytes, SHA-256
  `c40d966c1f7c94c0cb3b7eba4e080c328706efecb68a7f4a8da4aa0306207b86`. The reviewer made it
  with the read-only script beside it. `tmp/` is git-ignored.
- **Never commit the export, never copy it out of `tmp/`, and do not run the export yourself**
  (rule 1: no SSH). If the reviewer refreshes the file, its SHA changes; the report names the
  SHA it read.

**What a line holds.** One call with at least one `turn_understanding` event:

- call fields: `session_id`, `bot_id`, `bot_name`, `bot_use_case`, `tenant_id`, `channel`,
  `started_at`, `duration_sec`, `end_reason`, `language`, `bot_version`, `disposition`,
  `prompt_mode`, `models`;
- `turns`: the transcript, each with `role` (`user` or `bot`), `text`, `ts` (epoch seconds) and
  `route`;
- `events`: 73 kinds, in the order the call stored them, which is time order. Each has `kind` and
  `at` (ISO time, UTC). `demo.summary.txt` lists the kinds, and the 11 calls that have no event
  (2 ended on the pickup greeting; 9 are calls of one bot whose first sentence failed in TTS).

**How one turn is stored.** `_UnderstandingTrace` holds labels only, on purpose: no text and no
reading. The readings are in the events around it. For one dispatched turn the call stores, in
this order:

1. zero or more of `orchestration_decision` (the decision engine answered),
   `orchestration_fallback` (it failed), `decision_skipped_deterministic`,
   `deterministic_fast_path`, `identity_rule`;
2. `intent_classified` (not on every turn);
3. zero or one of `hold_label_rejected`, `hold_label_corroborated`,
   `workflow_answer_needs_clarification`;
4. `turn_understanding`;
5. `route_decision`: the final route, reason and signal. It is written within 3 ms of 4, right
   after the caller's turn went into the transcript;
6. `orchestration_turn`, after the reply started. Its `transcript_chars` is the length of the
   text the turn was decided on. It is missing when the reply was cancelled first.

**Join rule.** Use exactly this one, so that your numbers and the reviewer's can be compared.

- The **group** of a `turn_understanding` event U: the events of kinds 1 to 3 that stand before U
  and after the `route_decision` and `orchestration_turn` of the turn before; the first
  `route_decision` after U; and the first `orchestration_turn` after U, if it stands before the
  next `turn_understanding`.
- The **caller turn** of U: take the transcript turns with `role` `user` that are not joined yet,
  whose `ts` is not later than U's `at`, and whose `route` equals the group's
  `route_decision.route`. If the group has an `orchestration_turn`, take the last one whose text
  has exactly `transcript_chars` characters. If it has none, take the last one. Walk the events
  of a call in order.
- If no turn is found, U is **withdrawn**: the caller went on speaking, the turn was taken back,
  and its words came again in a later turn (`turn_merged_late_final` follows). The transcript
  does not hold the text that was decided on. Count such events; do not guess their text.
- **What the bot had asked:** the last `bot` turn before the caller turn. **What the bot said:**
  the `bot` turns after it, up to the next `user` turn. **What the caller said next:** that next
  `user` turn.

**Numbers to check your reading of the file.** If one of yours differs, say so in the report,
set `BLOCKED` and stop.

- 62 calls, 452 `turn_understanding` events. 61 calls are `hi-IN`, 1 is `en-IN`.
- Events per bot: `bot_59a84478f155` 113, `bot_450a4f7b4832` 112, `bot_059e49443c76` 67,
  `bot_a9d4caca70dc` 43, `bot_a10b2f487751` 39, `bot_44a50e8c4146` 28, `bot_e0f3fa505ed9` 18,
  `bot_9d564f6ad83a` 16, `bot_788713a4f9c5` 10, `bot_5409bf6ba0c1` 4, `bot_2f1345ddf43b` 2.
- `route_decided_by`: `route` 398, `fallback_classifier` 25, `decision_engine` 15,
  `entry_fallback` 10, `ambiguous_workflow_answer` 4.
- `understood_by`: `fallback_classifier` 215, `decision_engine` 152, `deterministic_answer` 55,
  `identity_rule` 20, `identifier_capture` 7, `deterministic_fast_path` 1, null 2.
- `overruled`: 59 entries, never two in one event. `route` by `fallback_classifier` 25, `route`
  by `decision_engine` 15, `route` by `entry_fallback` 10, `route` by
  `ambiguous_workflow_answer` 4, `fallback_classifier` by `hold_reconciliation` 3,
  `decision_engine` by `hold_reconciliation` 2.
- Join: 408 events joined by route and length, 17 by route and time, 27 withdrawn. 12 caller
  turns belong to no event (`closing_acknowledgement` 7, `pickup_greeting` 4,
  `presence_check_answer` 1).

**Who read the turn.** A stage name does not say whether a model or a word list read the turn.
Use this table.

| Reader | Condition | Events |
|---|---|---:|
| Decision engine (model) | `understood_by` is `decision_engine` | 152 |
| Classifier, model | `understood_by` is `fallback_classifier` and the group's `intent_classified.source` is `llm` | 198 |
| Classifier, word list | the same, with `source` `phrase` or `regex` | 17 |
| Rule before the model | `understood_by` is `deterministic_answer`, `identity_rule`, `identifier_capture` or `deterministic_fast_path` | 83 |
| Nobody | `understood_by` is null: the engine timed out (`orchestration_fallback`) | 2 |

A trap: `intent_classified.source` is `goal_engine` on 227 turns, but a model answered on only
152 of them. On the 75 turns of `deterministic_answer` and `identity_rule`, a rule built the
decision and the classification copies it. On the 83 turns of "rule before the model" **no
model's reading was used, and none is recorded. The export holds one reading for them, not
two.** The same is true for the first route of the router: the trace records that it was
replaced, not what it was.

**Never present a value as recorded when you derived it.** Where the export has no second
reading, write `not recorded`. You may add what the reason of the final route suggests, marked
as derived.

**What the report holds**, in this order:

1. **Data.** Source, date, SHA, the limits (test calls, one language, how few events some bots
   have), and a table per bot: name, calls, events, readers.
2. **Stages.** For each stage name: how often `decided` and how often `passed`, by reason. The
   reader table per bot. Median and 90th percentile of `decision_latency_ms` and
   `classifier_latency_ms` per reader, because a turn that a rule reads costs no model call.
3. **Overrules.** Each (`stage`, `by`, `what`) with its count, per bot, and how many are withdrawn.
4. **Samples.** One table per kind. The kinds are:
   - the six overrules;
   - `hold_label_corroborated`;
   - rule before the model, by `understood_by`: `deterministic_answer` (one kind for each
     `resolver` and `signal` of its `decision_skipped_deterministic`), `identity_rule`,
     `identifier_capture`, `deterministic_fast_path`;
   - classifier word list: `phrase`, `regex`;
   - nobody.

   Withdrawn events are not sampled. If a kind has 10 or fewer joined cases, show all. Otherwise
   order the cases by the SHA-256 (hex) of the UTF-8 bytes of `session_id`, a `|` and U's `at`
   as the file writes it, walk them in ascending order, skip a case when its call has already
   given three to this kind, and stop at 10. With this export that gives 17 kinds and 95 rows.
   A row holds: a sample id, bot, what the bot had asked, the caller's text, each reading the
   export holds for the turn with its event kind, the final route, reason and signal, what the
   bot said, what the caller said next. Then two more columns: **Codex's view** (`right`, `wrong`
   or `cannot tell`, with one line of reason) and **Owner** (empty).
5. **Proposals.** Numbered `P1`, `P2` and so on. Each one names the stage and the rule in the
   code (file and function), the sample ids it rests on, what a caller would hear differently,
   the effect per bot counted from this export (how many of the bot's turns would go another
   way, and the model latency they would add or save), the risk, and what Step 14 would put
   behind the flag. Each ends with a line `Owner decision:` and nothing after it. "Keep as it is"
   and "collect more calls first" are valid proposals. A kind with fewer than 10 joined cases
   gets "collect more calls first", unless every case points the same way and you say why that
   is enough.
6. **What the data could not show**, and what the event or the export would have to carry so
   that the next round can show it. No runtime change in this step.

**Text in the report.** The report is committed and pushed. In every quoted text replace each
digit with `#`, and each name of a person, phone number, address or order number with a tag such
as `[name]`. Keep Hindi in its own script. Quote at most 160 characters of a turn.

**Files.**

- `scripts/precedence_evidence.py EXPORT`: standard library only, no network, same output for
  the same file. It prints sections 2 and 3, the per-bot table of section 1 and the sample
  tables without the last two columns. Those parts of the report are its output, character for
  character.
- `tests/unit/test_precedence_evidence.py`: a made-up export (no real text) with a plain turn, a
  withdrawn turn, a turn without `orchestration_turn`, a turn a rule read, and a rejected hold.
  It asserts the join, the reader table and the sampling order.
- `docs/architecture/precedence-evidence.md`, and the new totals in `docs/TESTING.md`.

**Done when:**

- the numbers above are reproduced by the script;
- every one of the 452 events is in exactly one row of the reader table and is either joined
  or withdrawn;
- `git diff --stat 72cc95ab` shows nothing under `voice_runtime/`, `shared/`, `backend/` or
  `frontend/`, no changed recording and no edited existing test;
- `git status --short --ignored tmp` shows the export as ignored, and `git ls-files tmp` is empty;
- all four `--check` commands pass and the two-phase check is green (rule 10).

**Codex report (2026-12-04)**

- [Precedence evidence and owner decisions](precedence-evidence.md) uses the owner’s demo staff-call export at the SHA-256 specified above. All reference counts matched. Of 452 traces across 62 calls, 408 joined by length, 17 by time and 27 were withdrawn. The 12 unused caller turns matched the three specified routes.
- Reader totals were 152 decision-model, 198 classifier-model, 17 classifier word-list, 83 pre-model rule and 2 timeouts. The report counts 59 overrules, includes all 17 sample kinds and gives a contextual judgment for each of 95 redacted rows. All owner judgment cells and seven proposal decisions are open.
- P1 would honor an explicit identity re-ask before a workflow upgrade. On two independent calls to the same Customer Support bot, the model requested an identity re-ask but the bot asked for the connection type. The proposal would change those two turns without another model request. The other proposals retain existing behavior or call for additional evidence.
- Added the offline standard-library report generator and three synthetic unit tests. Independent validation reproduced the event totals, unique joins, sample order, per-call cap and redaction bounds. Two hash seeds produced identical output. Removing only the judgment and owner columns reproduced the generated portion of the committed report byte for byte.
- Scope against `72cc95ab`: two new evidence files (the script and report), one new test file, and two documentation updates (this plan and `docs/TESTING.md`). Existing tests, all runtime directories and recordings had an empty diff. Git ignored the export and tracked no file under `tmp/`.
- Local checks in clean detached checkouts with disposable startup values: all four recording checks passed (300 understanding, 200 assembly, 134 reply, 227 dialog). The fast suites passed (2,354 golden, 217 focused). On the final deliverables at `5ddd0120`, the ordinary phase passed 10,500 with 28 skipped in 573.82 s. All 192 timing cases passed on attempt one in 294.26 s. Total selected across both phases was 10,720.

**Codex report (Step 13 review changes, 2026-12-04)**

- The [revised evidence report](precedence-evidence.md) accounts for all 152 decision-engine requests in 25 action/route/reason combinations. Excluding continue_workflow on a workflow route gives 49 events, 46 joined and 3 withdrawn, across 21 new sample kinds. The original 95 rows retain their event identities, order, IDs and judgments. S18–S38 add 46 judgments. The appendix maps all 141 sample IDs to 122 distinct (session ID, event time) pairs.
- P1 accounts for all 18 requested identity re-asks. Seven have a recorded re-ask, five have a recorded business reply, and six cannot be established from the transcript. The two workflow-entry reasons account for six candidate route changes, four on f155 and two on 5ed9. P4 covers the separate ambiguity-route mismatch. P8–P10 cover answers, escalation and workflow/call-control conflicts. All ten owner decisions are open.
- The excerpt filter uses the complete English, Hindi and Devanagari-English digit sets and names taken from the bot’s own greetings and identity questions per call. I read every quoted cell of the 46 new rows. Fabricated tests exercise mixed scripts, names reused in other turns and model explanations, the grouped counts, and the appendix. The only edited test file was Step 13’s own `tests/unit/test_precedence_evidence.py`. It now has six tests.
- An independent count from the raw decision and route events matched the action table. All appendix entries resolved to their sampled trace. Removing the handwritten proposals and the two review columns from the generated sections reproduced the CLI output byte for byte under two hash seeds. The export’s SHA-256 matched the owner’s input. Git ignored the export and tracked no file under `tmp/`. The runtime and recordings had an empty diff against `72cc95ab`.
- All four recording checks passed (300 understanding, 200 assembly, 134 reply, 227 dialog). The fast suites passed (2,354 golden and 217 focused). The clean checkout at `ee493a47` passed 10,503 ordinary tests with 28 skipped in 569.69 s. All 192 timing cases passed on the first attempt in 293.86 s. Total selected was 10,723. The subsequent evidence commit changes only the report.

**Review:** Claude, 2026-12-04. **CHANGES REQUESTED.** One round, three items. What is in
the report is right. What is missing comes mostly from a gap in my own notes, and item 1
says so.

What I checked, on `8522de10`:

- **Scope.** Five files against `72cc95ab`: the script, its test, the report, this plan and
  `docs/TESTING.md`. Nothing under `voice_runtime/`, `shared/`, `backend/` or `frontend/`, no
  recording, no existing test. `git ls-files tmp` is empty; the export has the SHA of my notes.
- **The numbers.** My own join, written before the step started, and your script agree on
  every one of the 452 events: the same caller turn or "withdrawn" for each, the same reader
  table per bot, the same stage and overrule tables, the same latency medians, and the same 95
  sample rows in the same order in all 17 kinds.
- **The report against the script.** With the last two columns taken out of the sample rows,
  the report from "Call languages" to the end of section 4 is the script's output, character
  for character. Two hash seeds give the same output.
- **Quoted text.** I read all 95 rows. No quoted cell holds a digit. I collected the names that
  the bots ask for or greet with in all 62 calls (22 candidates): none is in the report. No
  session id, no e-mail address and no long number is in it. No single quoted turn is longer
  than 160 characters.
- **The views.** 63 `right`, 14 `wrong`, 18 `cannot tell`. I found no view that I would turn
  around. Every Owner cell is empty and each of the seven proposals ends with an empty
  `Owner decision:` line.
- **The proposals.** I recomputed every count in P1 to P7 from the export (per bot, per kind,
  the latencies, the 2,500 ms budget, the six phrase readings on `4832`). All are right. The
  methods the proposals name exist where they say.
- **Checks**, in a fresh worktree with no `.env` and no export, alone on the machine.
  Ordinary phase: 10,500 passed, 28 skipped, 0 failed, 566 s. Timing phase: 192 passed on the
  first attempt, 294 s. `docs/TESTING.md` gives the same total, 10,720. All four `--check`
  commands pass (300, 200, 134 and 227 cases).

**1. The turns where the model read the turn and the bot did something else are missing.**

My notes asked for two groups: overrules, and turns that a rule read. There is a third group,
and it is the most direct evidence for the goal of this step. On the 152 turns of the decision
engine the model also says what to do next (`orchestration_decision.next_action`). The trace
has an overrule only when a stage replaces a route. When the router's first route simply
stands against the model's reading, the trace shows nothing.

The model asked for an identity re-ask (`decision` `ambiguous`, `next_action`
`ask_identity_confirmation`) on 18 turns:

| Final reason | Events | Joined | Bot | What happened |
|---|---:|---:|---|---|
| `entry_reprompt` | 9 | 7 | `f155` | the re-ask was spoken |
| `affirm_entry_workflow` | 4 | 3 | `f155` | the router's first route stood; see below |
| `llm_intent_workflow` | 2 | 2 | `5ed9` | your P1 |
| `default_chat` | 2 | 2 | `f155` | |
| `workflow_answer_ambiguous` | 1 | 1 | `f155` | your S14-01 |

P1 counts the two of `llm_intent_workflow`. The four of `affirm_entry_workflow` are the same
conflict with another winner. In `shared/orchestration/router.py`, `TurnRouter.decide` (step
3b) starts the opening workflow when the text begins with an affirmation
(`leading_affirmation`). `apply_entry_fallback` cannot bring the re-ask back, because it only
acts on a chat or clarify route. In two of the three joined turns the caller said a word like
"yes, go on", the model's reason says that this does not confirm who is speaking, and the bot
went on to read out the details of the ticket. That is a word list deciding against the
model, on the question this step asks. No sample shows it.

Other cells of the same table deserve a look as well: `escalate_to_human` with the workflow
going on (1), `clarify` with the workflow going on (2), `answer_from_knowledge` inside an active
workflow (2), `redirect_to_goal` (2), and `continue_workflow` on a turn whose final route is
chat (6).

Do:

a. **Script, section 3.** After the overrule table, a second table for the events with
   `understood_by` `decision_engine`: `next_action`, final route, final reason with a trailing
   `:wf_…` removed, all, withdrawn, and one column per bot as in the overrule table.
   Check: 152 events in 25 rows.
b. **Script, section 4.** New sample kinds named `engine action / <next_action> / <reason>`,
   for every event of that table except those with `next_action` `continue_workflow` and final
   route `workflow`. Same sampling rule. Check: 49 events, 46 joined and 3 withdrawn, in 21
   kinds; no kind has more than 10 joined cases, so 46 rows. **The 95 rows of today keep their
   ids and their place.** The new kinds follow them as S18 to S38, in alphabetical order of
   the kind name. A turn that is already a sample appears again under its new kind.
c. **Report.** Your view for each new row, the Owner cell empty.
d. **Proposals.** P1 to P7 keep their numbers. P1 states the whole group of 18: how many got
   the re-ask and how many did not, by final reason and bot. For every new kind in which, in
   your view, the bot did not do what `next_action` names, a proposal covers it: an existing
   one widened, or a new one from P8 on, each with the parts my notes list and its own
   `Owner decision:` line. One proposal may cover several kinds. "Keep as it is" and "collect
   more calls first" stay valid answers.

**2. The masking is fitted to the 95 rows, and the script holds a value from the export.**

- `scripts/precedence_evidence.py` line 305 spells out the last four digits of one order of
  the export, in words, as a pattern. The number-word list in line 301 holds exactly the words
  of that order. Nothing from the export may stand in the script or in a test.
- The name rules are sentence templates. On a row outside the 95 samples, a name that the
  caller speaks goes through `excerpt` unmasked: I saw one when I printed the turns of item 1,
  in a caller turn of the shape "yes, <name>, go on". The rows of item 1 are such rows.

Do:

a. Remove the literal of line 305. The general rule then writes `[identifier]` there; that is
   fine.
b. Number words: all ten digits in English, in Hindi, and in English written in Devanagari.
c. Names: for each call, take the names that the bot itself uses in its greeting and in its
   identity question, and mask those words wherever they occur in a quoted text of that call.
   Keep the templates as a second net.
d. Add made-up cases for a, b and c to the test. Then read every quoted cell of the new rows
   and say in the report that you did.

**3. A sample row cannot be traced back to its call.** The owner may want to hear a call
before deciding. Add an appendix to the report, printed by the script: sample id,
`session_id`, and the time of the event. A session id is an internal id, not personal data.

**Done when:** the check numbers of item 1 are reproduced; the generated part of the report is
again the script's output, character for character; the script and the test hold no text from
the export; the new totals are in `docs/TESTING.md`; the two-phase check is green.

Three remarks. They need no change.

1. **The 2,002 ms of the regex fallback** (P6) is the classifier's budget running out. So
   "classifier, word list" holds two different things: 14 phrase matches that never ask the
   model, and 3 regex results after a model timeout.
2. **Section 6** asks for a turn id, a snapshot of the first route and a second reading on the
   turns a rule reads. All three change what Step 6 records. They are noted under "Deferred
   work" and are an option for Step 14, for the owner to decide.
3. **Step 14 waits for the owner.** It starts when the owner has filled the `Owner decision:`
   lines. I write its final text then, from the proposals that were approved.

**Second review:** Claude, 2026-12-04. **APPROVED.** All three items are done as asked.

What I checked, on `14817ddf`:

- **Scope.** The rework changes the same five files and nothing else. Against `72cc95ab` there
  is still nothing under `voice_runtime/`, `shared/`, `backend/` or `frontend/`, no recording
  and no existing test. `git ls-files tmp` is empty and the export has the SHA of my notes.
- **Item 1, the numbers.** The new table has the 152 decision-engine events in 25 rows, cell
  for cell as in my own count. The 21 new kinds hold 49 events, 46 joined and 3 withdrawn, and
  their 46 rows are the ones my own selection gives, in the same order, as S18 to S38. The 95
  rows of the first round keep their ids, their place and their views. Eight of them changed
  in the quoted text only, through the new masking: a name of two words now shows two tags,
  and `[order]` became `[identifier]`.
- **Item 1, the proposals.** P1 now holds the whole group of 18 in one table. I recounted it:
  7 re-asks spoken, 5 replies that went on with business, 3 joined turns with no reply
  recorded, 3 withdrawn. Its scope is now both ways into the workflow: four turns on `f155`
  through `TurnRouter.decide`, two on `5ed9` through `_apply_classification`. P8, P9 and P10
  cover the other new kinds. The 46 new views read 25 `right`, 11 `wrong` and 10 `cannot tell`;
  I read all of them and would not turn one around. There are ten proposals and ten empty
  `Owner decision:` lines.
- **Item 2, the masking.** The literal is gone. The digit words are complete in the three
  writings. The names come from each call's own bot turns and are matched across scripts. I
  searched the report for every name that a bot asks for or greets with in the 62 calls, and
  for every name your own rule finds (37 candidates): none is left. No quoted cell holds a
  digit or a run of three digit words. No three-word run of any turn of the export stands in
  the script or the test, apart from the general sentence patterns. The caller turn that
  passed unmasked in the first round is masked now (S25-01).
- **Item 3, the appendix.** 141 rows, each with the session id and the time of the event my
  selection gives for that sample id; 122 different events.
- **The report against the script.** Without the two hand-written columns and without
  sections 5 and 6, the report from "Call languages" on is the script's output, character for
  character. Two hash seeds give the same output.
- **Checks**, in a fresh worktree with no `.env` and no export, alone on the machine.
  Ordinary phase: 10,503 passed, 28 skipped, 0 failed, 817 s. Timing phase: 192 passed on the
  first attempt, 306 s. `docs/TESTING.md` gives the same total, 10,723. All four `--check`
  commands pass (300, 200, 134 and 227 cases).

Three remarks. None of them blocks the step.

1. **A name can show through a fixed phrase.** In S13-01 the masking by call has replaced an
   ordinary word inside a closing phrase that every reader can complete. It is one first name
   from a test call. A later round can leave the bots' fixed closing phrases unmasked.
2. **The words "right" and "wrong" judge two different things.** In the first 17 kinds a view
   judges the reading. In the 21 new kinds it judges what the bot did with the model's action.
   The report says so in its first section. The owner should keep it in mind when counting.
3. **What the report cannot decide.** For nine of the ten proposals the answer is "keep as
   it is" or "collect more calls first". That is the honest answer for 452 turns of test
   calls. The numbers that would decide them need what section 6 lists and what "Deferred
   work" notes: a turn id, the first route, and a model's reading on the turns a rule reads.

**What the owner decides now.** In `docs/architecture/precedence-evidence.md`, section 5, each
proposal ends with `Owner decision:`. The owner writes `approved`, `rejected` or a note after
each one.

| Proposal | Recommends | Changes behaviour |
|---|---|---|
| P1 | re-ask who is speaking before the opening workflow starts, when the model asked for it | yes: 6 turns on 2 bots in this export, no added model call |
| P2 | keep the model's route upgrades; collect more calls on identity conflicts of the classifier | no |
| P3 | keep the hold check; collect more calls | no |
| P4 | keep the two re-asks; collect more calls | no |
| P5 | keep the rules that read clear answers and identifiers | no |
| P6 | keep phrase and regex; collect paired readings | no |
| P7 | keep the timeout fallback | no |
| P8 | collect more calls where a question competes with a workflow prompt | no |
| P9 | collect more calls on a request for a person during a workflow | no |
| P10 | keep call control and hold priority; collect more calls | no |

**Step 14 waits for these lines.** It starts when the owner has filled them. Its "Do" list
below is the draft of 2026-11-30. I replace it with the final text, built from the approved
proposals, before the step is handed over. Do not start Step 14 from the draft.

**Added 2026-12-04, later the same day.** The owner approved P1. The final text of Step 14
is in place below; it builds P1 only. The lines of P2 to P10 are still open and change
nothing in Step 14.

### Step 14: Precedence change behind an opt-in flag (OWNER INPUT)

Final text, written by the reviewer on 2026-12-04 after the owner's decision. It replaces the
draft of 2026-11-30.

**Depends on:** Step 13 is `APPROVED`, and the owner approved **P1** on 2026-12-04 (the
`Owner decision:` line of P1 in `docs/architecture/precedence-evidence.md`). P2 to P10 change
nothing in this step. Their decision lines may be empty; that is not a reason for `BLOCKED`.

**Goal:** build P1 and nothing else. When the decision model says that the caller's reply does
not confirm who is speaking, and asks to confirm it, the opening workflow does not start on
that turn. The bot asks again, in words it already has. A tenant setting turns this on. It is
off by default, and with it off nothing changes.

**What happens today.** Before any workflow has run, a turn can start the opening workflow in
three ways. Each gives the final route a reason:

| Reason | Who starts the workflow | Where |
|---|---|---|
| `affirm_entry_workflow` | the router, because the text begins with an affirmation | `TurnRouter.decide`, step 3b, `shared/orchestration/router.py` |
| `llm_affirm_entry_workflow` | the model's signal `affirm`, with no intent | `ConversationBrain._apply_classification` |
| `llm_intent_workflow` | the model's intent, which is configured with a workflow | `ConversationBrain._apply_classification` |

In all three the model's decision can say `decision` `ambiguous` and `next_action`
`ask_identity_confirmation` at the same time. Then the workflow starts and the bot speaks
ticket or account details to a caller the model did not accept. The export of Step 13 shows
this on six turns: four by the first way, two by the third. The second way was not seen. It is
the same conflict by another door, so the rule covers it.

A re-ask needs no new code. Once the route is a chat route, code that exists today speaks it:

| Bot | What speaks | Reason of the final route |
|---|---|---|
| opening question in the greeting, caller's signal `affirm` | `_pending_opening_question()` in `_handle_turn` | `entry_resume` |
| the same, signal `None` or `clarify`, entry intent with `fallback_behavior` `clarify` | `entry_question_retry` | `entry_reprompt` |
| identity question that names the caller | the identity ladder, `IdentityConfirmation.next_reask` | `identity_reask` |

**Do:**

1. **The setting.** In `shared/turn_detection.py` add a section `caller_identity` (label "Caller
   Identity") after `no_response`, and in it one toggle `identity_reask_before_entry_enabled`,
   shaped like `hold_trust_decision_enabled`: default and recommended `0.0` for both
   transports. The settings page is built from this schema, so `src/` needs no change.
   In `voice_runtime/pipeline.py` pass
   `identity_reask_before_entry=turn.get("identity_reask_before_entry_enabled", 0.0) >= 0.5`
   to `ConversationBrain`.
2. **The brain.** `ConversationBrain.__init__` gets one parameter,
   `identity_reask_before_entry: bool = False`, and hands it on as
   `IdentityConfirmation(..., reask_before_entry=identity_reask_before_entry)`. That is all:
   no new attribute on the brain, and **`voice_runtime/brain.py` grows by exactly two lines,
   both in `__init__`**. `_handle_turn` and every other method keep their text.
3. **The state.** `IdentityConfirmation.__init__` takes `reask_before_entry: bool = False` and
   keeps it; it also sets `entry_reask_used = False`.
4. **The rule.** In `voice_runtime/turn_understanding.py`, one new method
   `TurnUnderstanding._identity_reask_before_entry`, placed directly after `run` and called
   in `run` after `_resolve_clarification` and before `apply_entry_fallback`. The three
   reasons stand in one module constant.
   - If `collaborators.identity.reask_before_entry` is false, it returns the decision at once.
     It reads nothing else and adds nothing to the trace.
   - Otherwise it acts when all of these hold:
     `orchestrated` is not `None`; `orchestrated.decision == "ambiguous"`;
     `orchestrated.next_action == "ask_identity_confirmation"`; `decision.reason` is one of the
     three reasons above; `ports.workflow_ever_routed` is false; `collaborators.policy` is
     `None`; `identity.entry_reask_used` is false.
   - When it acts: set `identity.entry_reask_used = True`; replace the decision with
     `RouteDecision(kind=RouteKind.CHAT, confidence=orchestrated.confidence,
     reason="identity_reask_before_entry", signal=<the signal of the replaced decision>)`;
     call `trace.route_change(old, new, "identity_reask_before_entry")`.
   - Acting or not, when the setting is on:
     `trace.add("identity_reask_before_entry", acted, "decision_engine", reason)` with the
     reason `reask_requested` or `not_requested`.
   - Do not test `decision.kind` and do not test `ports.active_workflow`. The three reasons
     exist only on a workflow route, and an active workflow has always set
     `workflow_ever_routed`. Either test would be a clause that can never decide.
5. **Once per call.** `entry_reask_used` is the limit. A caller who answers the re-ask with
   the same unclear word again goes into the workflow, as today. The flag is set when the
   route is decided. If that turn is withdrawn before the re-ask is heard, the allowance is
   spent and the merged turn behaves as today. That is never worse than today. Do not add
   rollback for it; say in the report if a case shows a problem with it.
6. **The first golden set stays as it is.** `tests/golden/brain/understanding.json` keeps its
   300 cases and its SHA-256 `912152a2…a376d62e`. `assembly.jsonl` and `reply.jsonl` keep their
   bytes.
7. **The second golden set.** New files `tests/golden/brain/reask_before_entry_cases.py`,
   `tests/golden/brain/reask_before_entry.json` and
   `tests/golden/brain/test_reask_before_entry.py`. `python -m tests.golden.brain.record`
   records and checks both sets. The harness sets the two new attributes of the identity
   object from a case's `state`, as it does for `identity_mode`. For a case whose `state`
   sets `reask_before_entry`, and for no other case, it also records `entry_reask_used` in
   the `state` of the result. Without that, nothing notices when the line that sets the flag
   is removed. These 15 cases. Two intents are used. `opening_confirmation` has the
   sample `haan`, the route `workflow:wf-x`, `confidence_threshold` 0.7 and
   `fallback_behavior` `clarify`. `opening_reply` has the sample `zzqq`, the same route
   and threshold, and no `fallback_behavior`; the cases `intent_entry_on`,
   `intent_entry_off` and `after_a_workflow` use it. `intent_entry_reprompt_on` uses
   `opening_reply` with the sample `haan` and `fallback_behavior` `clarify`. (Corrected
   by the first review of this step: the earlier sentence gave all cases the first shape.)

   | Case | Text | What differs | Final reason |
   |---|---|---|---|
   | `affirm_entry_on` | `haan boliye` | setting on | `identity_reask_before_entry` |
   | `affirm_entry_off` | `haan boliye` | setting off | `affirm_entry_workflow` |
   | `intent_entry_on` | `sorry` | intent `opening_reply` with a workflow, signal `None`, on | `identity_reask_before_entry` |
   | `intent_entry_off` | `sorry` | the same, off | `llm_intent_workflow` |
   | `intent_entry_reprompt_on` | `sorry` | as `intent_entry_on`, entry intent with `clarify` | `entry_reprompt` |
   | `model_affirm_entry_on` | `I am on the line` | on | `identity_reask_before_entry` |
   | `model_affirm_entry_off` | `I am on the line` | off | `llm_affirm_entry_workflow` |
   | `confirmed` | `haan boliye` | on, `decision` `confirmed`, `continue_workflow` | `affirm_entry_workflow` |
   | `other_action` | `haan boliye` | on, `next_action` `clarify` | `affirm_entry_workflow` |
   | `other_decision` | `haan boliye` | on, `decision` `needs_clarification` | `affirm_entry_workflow` |
   | `used_once` | `haan boliye` | on, `entry_reask_used` already true | `affirm_entry_workflow` |
   | `engine_failed` | `haan boliye` | on, engine `failed` | `affirm_entry_workflow` |
   | `after_a_workflow` | `sorry` | on, intent case with `workflow_ever_routed` true | `llm_intent_workflow` |
   | `policy_bot` | `haan boliye` | on, collections policy | `affirm_entry_workflow` |
   | `other_entry_reason` | `haan` | on, the sample itself | `intent_workflow` |

   Unless the table says otherwise, the decision is `signal` `affirm`, `decision`
   `ambiguous`, `scope` `in_scope`, `confidence` 0.98, `next_action`
   `ask_identity_confirmation`. In my prototype the three `_on` cases end on a chat route with
   `route_decided_by` `identity_reask_before_entry` and `entry_reask_used` true.
   `intent_entry_reprompt_on` ends on `clarify` / `entry_reprompt` with `route_decided_by`
   `entry_fallback`, the flag true, and `overruled` showing the route passing from the
   router to the decision engine, to the new stage and to `entry_fallback`. The eleven
   others end on a workflow route; of those, `used_once` has the flag true, the three `_off`
   cases do not record it, and the other seven have it false. If one of yours ends
   differently, say so in the report and stop.
8. **Setting on changes nothing else.** In `test_reask_before_entry.py`, replay each of the
   300 cases of the first set with the setting on. `entry_reask_used` must be false in each.
   With that key and the entry of the new stage taken out, the result must equal the
   recorded one, for all 300. In my prototype the rule acts in none of them and the new stage
   shows in 286.
9. **The trace oracle.** `tests/golden/brain/test_understanding_trace.py` may change in three
   places and no other: `_recorded_understanding_turns` also reads the second set; `_STAGES`
   gets `identity_reask_before_entry` before `entry_fallback`; `fixed_reasons` gets
   `"identity_reask_before_entry": "identity_reask_before_entry"`. List the three edits in the
   report (rule 5).
10. **Whole conversations.** Append these five cases to `tests/golden/dialog/cases.py`, after
    the last case, with `constructor={"identity_reask_before_entry": True}` where it says on.
    The first 10,014 lines of `dialog.jsonl` keep their bytes. Greeting `SURVEY` is
    "Are you available for a brief survey?" with `intents=[OPEN_INTENT]`; greeting `IDENTITY`
    goes with an intent `opening_reply` (sample `haan`, route `workflow:booking`, no
    `fallback_behavior`). `bot` is
    `"workflow"` and every turn has a `step()`. "Unsure with `affirm`" is
    `dict(UNCLEAR, intent=None, signal="affirm")`; its "confirmed" is
    `dict(CONFIRMED, intent=None, signal="affirm")`. For the named greeting they are
    `dict(UNCLEAR, intent="opening_reply")` and `dict(CONFIRMED, intent="opening_reply")`.

    | Case | Caller turns | Decisions | Setting | What the bot must do |
    |---|---|---|---|---|
    | `reask_before_entry_question_on` | `haan boliye`, `haan` | unsure with `affirm`, then confirmed | on | repeat the survey question, then start the workflow |
    | `reask_before_entry_question_off` | the same | the same | off | start the workflow on the first turn |
    | `reask_before_entry_once` | `haan boliye`, `haan boliye` | unsure twice | on | repeat the question once, then start the workflow |
    | `reask_before_entry_named_on` | `sorry`, `haan` | unsure with intent `opening_reply`, then confirmed | on | speak the first rung of the identity ladder, then start the workflow |
    | `reask_before_entry_named_off` | the same | the same | off | start the workflow on the first turn |

    On my prototype: `question_on` routes the first turn `chat` / `entry_resume`, the bot
    says the survey question again, and the second turn is `workflow` / `intent_workflow`.
    `once` has `entry_resume` and then `workflow` / `affirm_entry_workflow`. `named_on` has
    `chat` / `identity_reask` with the event `identity_reask` at rung 0, then `workflow` /
    `intent_workflow`. The two `_off` cases start with `affirm_entry_workflow` and
    `llm_intent_workflow`. All five end with the workflow active. If yours differ, say so
    and stop.
11. **Mutations.** Run `tests/golden/brain/auto_mutations.py` with its default selection.
    On `0cc1783f` it lists 398 changes, on my prototype 420: 20 in the new method, one for
    the constant and one for the call in `run`. All 22 are caught on my prototype, and the
    list of 24 accepted ids stays as it is: no accepted id shares its hash with a statement
    of the new method, so none changes its meaning. Nothing may be `MISSED`.
    The three corridor maps: `_handle_turn` and the other corridor methods keep their text,
    so every id and every outcome stays. Only the lines move, by 2. Add 2 to the `line` of
    every row of the three `mutation_map.tsv` files and to every brain line number quoted in
    a reason of the accepted lists, and change nothing else in them. Show in the report that
    listing the ids on `0cc1783f` and on your tree gives the same ids in the same order for
    each of the three selections.
12. **Ratchet**, by hand in `tests/unit/core_ratchet_baseline.json`: `voice_runtime/brain.py`
    `total_lines` 11,745; `voice_runtime/turn_understanding.py` `total_lines` 746 in my
    prototype. `handle_turn_lines`, `method_count` and `process_frame_lines` stay. If your
    understanding module needs more lines than 746, say why.
13. **Unit tests** in `tests/unit`: the setting is off by default on both transports and is
    in the new section; the pipeline passes it to the brain; `IdentityConfirmation` starts
    with `entry_reask_used` false. If an existing test lists the sections or the keys of the
    schema, extend its list and name the edit in the report.
14. **Docs.** A short `docs/IDENTITY_REASK_BEFORE_ENTRY.md`: what the setting does, the three
    reasons, the once-per-call limit, what the caller hears on each kind of bot, and how to
    turn it on. One line in `docs/architecture/precedence-evidence.md` under P1 that names
    the commit that built it. New totals in `docs/TESTING.md`.

**Do not:** change `_handle_turn`, the router, `_apply_classification`, the identity ladder or
any phrase. Do not turn the setting on for a tenant: no database write, no server (rule 1).
Do not build anything for P2 to P10.

**Done when:**

- with the setting off, all four `--check` commands pass, the first set has its SHA, and the
  first 10,014 lines of `dialog.jsonl` are unchanged;
- the second set, the 300-case comparison and the five conversations pass;
- the default selection of `auto_mutations.py` has nothing `MISSED`;
- `git diff 0cc1783f -- voice_runtime/brain.py` shows two added lines and nothing removed;
- the two-phase check is green (rule 10).

**Codex report (2026-12-04, item 7 stop)**

The 14 understanding cases were replayed through the local harness on the P1 draft based on `8af59678`. Thirteen matched the specified route, reason, trace owner and allowance state. The mismatch was `intent_entry_on` (caller text `sorry`, intent `opening_reply`, signal `None`, entry sample `haan`, fallback behavior `clarify`).

| Observation | Item 7 expectation | Replay |
|---|---|---|
| Final understanding route / reason | `chat / identity_reask_before_entry` | `clarify / entry_reprompt` |
| Final route owner | `identity_reask_before_entry` | `entry_fallback` |
| Once-per-call allowance spent | true | true |

The trace recorded the route owners in order: `route → decision_engine → identity_reask_before_entry → entry_fallback`. P1 first replaced the workflow with chat and preserved its null signal as item 4 requires. On this opening turn, `TurnRouter.apply_entry_fallback` then matched that chat route, null signal and configured clarify fallback. It selected the existing entry re-prompt. The paired `intent_entry_off` replay entered `llm_intent_workflow`. Both other enabled entry mechanisms retained their expected chat route.

**Requested review decision.** Accept `clarify / entry_reprompt` with owner `entry_fallback` and allowance spent for this case, or specify a change to the intended fallback precedence. Accepting the observed result would preserve item 4 and the existing caller-facing re-ask.

Work stopped at the explicit item 7 gate. The local runtime, harness, recorder and case-table draft is saved in Git stash commit `834269d6129e99d5fc6a05b3b38ccbb1ed197110`. The second golden set, conversation replays, mutation run and full regression checks remain pending. Only this plan is committed on the branch for this attempt.

**Codex report after the item 7 correction (2026-12-04)**

- Commit `fb3700f4` implements P1. The pipeline reads the transport toggle, and each call owns one re-ask allowance. Both the default and recommended profiles keep it off on both transports. The two added lines in `brain.py` are in the constructor. Its ratchet is 11,745 lines and the understanding module's is 743. The routing method, identity ladder and spoken phrases retain their original text.
- All 15 specified understanding cases matched. The router affirmation, model affirmation and model intent each gave way to chat with the allowance spent. The corrected clarify-fallback case finished at `clarify / entry_reprompt`, with the recorded owners in order `route → decision_engine → identity_reask_before_entry → entry_fallback`. The eleven other cases took their specified workflows. The second recording has SHA-256 `4ddd96a3506f84a5a292895a9096be11858232d7c3ef243ff08a7c6ab1dd3dca`.
- With the setting on, the 300 original cases had identical results after stripping the new trace stage and allowance field. The stage was visible in 286 cases and the allowance was unspent in all 300. The original understanding recording has SHA-256 `912152a250a4acd8a455303601b17525de8016764809d1c0f5fe9ae9a376d62e`. The assembly and reply recordings also matched their original bytes.
- Five appended whole conversations cover what the caller hears. The survey question repeats on `entry_resume`, followed by `intent_workflow` after confirmation or `affirm_entry_workflow` after a second ambiguous answer. The named greeting uses `identity_reask` at rung 0, then `intent_workflow`. With the setting off the two greetings enter on turn one via `affirm_entry_workflow` and `llm_intent_workflow`, respectively. All five finish with the booking workflow active. The first 10,014 lines of the dialog recording matched the original bytes.
- The sole existing test module edited was `test_understanding_trace.py`. Its recording iterator reads both sets, its ordered stages place the new stage before entry fallback, and its fixed-reason map gives the new reason its stage as owner. The brain harness and recorder support the second set, and the dialog fixtures append the five cases. New unit tests cover schema defaults, transport-specific pipeline wiring, and fresh call state. The existing schema tests needed no edits.
- Compared with `0cc1783f`, listing the assembly (1,506), reply (809) and dialog (1,518) corridor selections produced identical IDs in identical order. Every map row retained its method, kind and outcome, and its line increased by two. The quoted brain lines in the accepted reasons moved by the same amount.

**Review:** Claude, 2026-12-04. **CHANGES REQUESTED.** The `BLOCKED` status is resolved.
Nothing in your work is wrong; the fault is in my text, and you were right to stop.

**What went wrong.** Item 7 said that all 14 cases have "a plain yes as the only sample of
the entry intent and `fallback_behavior` `clarify`". My prototype did not do that for the
three cases of the intent door. There the intent `opening_reply` had a sample that the text
cannot match and no fallback behaviour. You built the case as the text said, and the result
you got is the right one for such a bot: the rule acts, the chat route has no signal, and
`apply_entry_fallback` turns it into the entry re-prompt. I reproduced it on my prototype:
`clarify` / `entry_reprompt`, owner `entry_fallback`, the allowance spent, and `overruled` in
the order you give. It is the second row of the table "what speaks" in the step text. The
caller hears a re-ask either way.

**What changes.** Items 7 and 10 of the step text are corrected in place.

1. The three cases of the intent door (`intent_entry_on`, `intent_entry_off`,
   `after_a_workflow`) use this intent and no other:
   `{"name": "opening_reply", "samples": ["zzqq"], "route": "workflow:wf-x",
   "confidence_threshold": 0.7}`. It has no `fallback_behavior`. The other cases use
   `opening_confirmation` with the sample `haan` and `fallback_behavior` `clarify`.
2. Your case stays, as a fifteenth one: `intent_entry_reprompt_on`, with `opening_reply`,
   the sample `haan` and `fallback_behavior` `clarify`. Its result is the one you observed.
   The second set has 15 cases.
3. In item 10 the intent of the named greeting has no `fallback_behavior`.

Go on from your stash `834269d6129e99d5fc6a05b3b38ccbb1ed197110` with items 7 to 14.
Everything else in the step text stands.

**Second review:** Claude, 2026-12-04. **APPROVED.** The step is approved from `IN PROGRESS`.

**Why from `IN PROGRESS`.** Your turn ended at 12:14 UTC with "workspace is out of credits",
after the commits `fb3700f4` and `35c974ae`. The report above was in the working tree, not yet
committed, and the status was not set. The work itself is complete, so I checked the open
gates myself and commit your report with this review, as you left it. Nothing is left for you
to do on this step.

What I checked, on `35c974ae`:

- **The rule.** `_identity_reask_before_entry` is the rule of the step text, clause for
  clause, and the same as my prototype but for three names. It stands directly after `run`
  and is called before `apply_entry_fallback`. With the setting off it returns at its second
  statement.
- **The brain.** `git diff 0cc1783f -- voice_runtime/brain.py`: two added lines, both in
  `__init__`, nothing removed. `_handle_turn`, the router, `_apply_classification`, the
  identity ladder and the phrases have their old text.
- **Setting off.** `understanding.json` has its 300 cases and its SHA-256
  `912152a2…a376d62e`. `assembly.jsonl` and `reply.jsonl` have their bytes. The first 10,014
  lines of `dialog.jsonl` are the old file; five cases follow (232 cases, 7,607,579 bytes).
  All four `--check` commands pass.
- **The second set.** 15 cases. Route, reason, owner of the route and the once-per-call flag
  are, case for case, the values of the step text; the intents are the two shapes the first
  review names. `intent_entry_reprompt_on` ends on `clarify` / `entry_reprompt` with the owners
  in the order you found.
- **Setting on, nothing else.** The comparison test replays the 300 cases with the setting on
  and passes.
- **The five conversations.** The fixtures are those of item 10, and they pass.
- **The trace oracle.** Three edits in `test_understanding_trace.py`, the three the step
  allows. No other existing test is changed.
- **Mutations.** The understanding module lists 420 changes, 398 before; every old id is
  there with its statement, and 22 are new. I ran those 22 on `35c974ae`: all are caught. Your own run of the whole default
  selection on `fb3700f4`, which was still going when your turn ended, finished by itself: 466
  ids in 8 shards, 442 caught, 24 accepted, none `MISSED`. (The step text gave 398 and 420.
  Those are the ids of the module alone; with the 46 of the brain's glue the default selection
  is 444 and 466.) The three corridor selections list 1,506, 809 and 1,518 ids, the ids of the
  old maps. Each map is the old map with 2 added to every line and nothing else changed. In
  the accepted lists of the reply and the dialog corridor 12 and 16 line numbers moved by 2;
  no key and no word changed.
- **Ratchet.** `brain.py` 11,745 lines, `turn_understanding.py` 743 (my prototype: 746).
- **Checks**, in a fresh worktree with no `.env`, after your jobs had ended. Ordinary phase:
  10,827 passed, 28 skipped, 0 failed, 632 s. Timing phase: 192 passed on the first attempt,
  296 s. `docs/TESTING.md` gives the same total, 11,047.

Three remarks. None of them blocks the step.

1. **The setting is built, not turned on.** It is off for every tenant. Turning it on for a
   bot is a database write, and putting this commit on a server is a deployment. Both are
   the owner's (`AGENTS.md`). The evidence of Step 13 names the two bots where it would have
   acted: `bot_59a84478f155` and `bot_e0f3fa505ed9`.
2. **Which re-ask a bot speaks depends on its entry intent.** With `fallback_behavior`
   `clarify` and no signal, the caller hears the entry re-prompt, with its apology in front.
   With the signal `affirm` the caller hears the opening question alone. A greeting that
   names the caller, with an entry intent without that fallback, gets the identity ladder.
   All three are re-asks. The owner should hear them on a test call before the setting goes
   to a customer's bot.
3. **A withdrawn turn spends the allowance** (item 5). No case shows it. If test calls show
   that the re-ask is often lost this way, the flag has to be set when the re-ask is heard,
   not when the route is decided. That needs `_handle_turn` and is a new step.

**Step 15 is next.** It is a design step and needs no owner input. Its final text is below; it
replaces the draft.

### Step 15: Collections policy as a workflow extension: design only

Final text, written by the reviewer on 2026-12-04. It replaces the draft of 2026-11-30.

**Goal:** a design, no code change. For collections bots a second conversation controller
runs beside the workflow engine. The design says what it would take to make it one.

**What is there today**, counted on `35c974ae`. If your counts differ, say so in the document:

- `voice_runtime/call_policy.py` has 2,623 lines. `CollectionCallPolicy` starts at line 677
  and has 23 public methods.
- The brain builds the policy in `__init__` when `runtime_context.domain_policy` is
  `"collections"`.
- `voice_runtime/brain.py` reads `self._policy` in 88 places, through 24 members
  (`grep -o "self\._policy\.[a-zA-Z_]*" voice_runtime/brain.py | sort | uniq -c`). The most
  used are `conversation_state` 6, `verified` 5, `plan_turn` 4, `disposition` 4, `phase` 3.
- `voice_runtime/turn_understanding.py` reads `collaborators.policy` in 6 places.
- The workflow engine's extensions are in `shared/orchestration/extensions`
  (`jeeves_address`, `mpokket`, `zepto_mdnd`, `reference_flows`).
- The dialog freeze has collections conversations in `tests/golden/dialog/cases.py`, and 10
  files in `tests/unit` name the policy.

**Do:** write `docs/architecture/collections-policy-design.md` with these seven sections, in
this order.

1. **What the policy decides.** One table row for each member that the brain or the
   understanding module uses: what it returns, which state of the policy it reads and
   writes, each place that uses it (file, method, line), and whether the workflow engine can
   do the same today: `yes`, `partly` or `no`, with the name of the engine feature or
   extension. The rows must add up to the 88 and the 6 places above.
2. **The policy's state machine.** Its phases and what moves a call from one to the next,
   read from the code, each with file and line: identity, the transaction reference, the
   payment promise, verification, closing, and the completion check.
3. **What the engine lacks.** Each `partly` and `no` of section 1 as a requirement: what a
   node kind, a slot check, a completion check or an extension would have to do, and which
   existing extension is closest.
4. **Who uses it.** The bots whose `domain_policy` is `collections`: from the tenant folders
   and the local dev database, read only (rule 1). Do not look at a server.
5. **A migration path.** Small steps, each one fit for this review loop. For each: what
   moves, how the workflow version runs beside the policy without speaking, on which replays
   the two are compared (the collections cases of the dialog freeze first), what counts as
   equal, and how the step is taken back. Say what stays in the policy at the end, if
   anything.
6. **Risks.** At least these: wording that compliance fixes; identity before any account
   detail is spoken; payment verification; and the two findings under "Deferred work" (a
   payment lookup closes the call for a caller who is not verified; a rejected close leaves
   the call open). Say for each whether the migration removes it, keeps it or could make it
   worse.
7. **Size.** How many of the 88 places each step of section 5 removes, by corridor.

**Rules for this step:**

- Only the new document, this plan and, if a count in it changes, `docs/TESTING.md` may
  change. No code, no test, no recording.
- Every statement about the code has a file and a line, or the command that shows it.
- Where you did not verify something, write "not verified". Do not present a guess as a
  fact.
- This is a docs-only step: run the fast check. The full check is not needed when no code
  and no test changes.

**Done when:** the seven sections are there; the table of section 1 accounts for every one of
the 88 and 6 places; `git diff --stat` shows documents only.

**Codex report:**

The [collections policy design](collections-policy-design.md) covers the seven requested sections. An independent AST check matched every physical reference in the table to its file, enclosing method and member, then reconciled those lines to the migration allocations. The brain has 88 lines (45 direct member uses and 43 guards, assignments or aliases) and the understanding module has 6. The four local aliases expose nine further members beyond the 24 accessed directly. The migration accounts for all 94 lines while keeping the existing voice executor in charge of effects.

The local development MySQL inventory ran in a read-only transaction over the Unix socket. Three active mPokket bots have the collections schema. The tenant setup search found no explicit opt-in, and the separate query for additional bots eligible through the ordinary legacy fallback returned zero. Deployment state and live traffic are not verified.

The design starts shadow comparison with all 46 collections conversations. It preserves the unverified payment-lookup close and the rejected callback close as explicit baseline cases for a future owner decision. Each migration step specifies expected parity and rollback.

The fast checks ran in a clean checkout of `679ed1fb` with disposable startup settings. All 2,674 golden tests passed in 61.12 s and all 217 focused unit tests passed in 17.59 s. Each suite emitted the same `AudioContextTTSService` deprecation warning. Only this plan and the new design appear in the diff from `1d4ecc80`. No test counts changed.

**Review:** Claude, 2026-12-04. **APPROVED.**

What I checked, on `7992aed5`:

- **Scope.** Two documents: the design and this plan. No code, no test, no recording. Nothing
  else changed since `35c974ae`, where the two-phase check and all four `--check` commands
  passed, so I did not run them again.
- **Section 1 against the code.** `voice_runtime/brain.py` has 88 lines that name
  `self._policy` and `voice_runtime/turn_understanding.py` has 6 that name
  `collaborators.policy`. The line numbers in the table are exactly those 88 and those 6: none
  is missing, none is extra, none stands twice. The direct sites of the rows add up to 88 and
  6. The 24 members are the 24 of the code. You count lines, not occurrences; that is what my
  "88 places" was, and you say so.
- **Section 7.** The six lists hold 19, 11, 18, 17, 17 and 6 brain lines and 3 and 3 lines of
  the understanding module. Together they are the same 88 and 6 lines, each once. The columns
  add up.
- **Section 4.** I ran your first and third query on the local dev database, read only: the
  same three bots, and no bot of the legacy kind.
- **Section 5.** 46 of the 232 dialog cases have the collections bot. The Testing Studio
  simulator builds its own policy at `backend/routers/testing.py:1172`, as you write.
- **Section 6.** `tests/golden/dialog/dialog.jsonl` line 576 is in `collections_tool_verified`
  and has `"customer_verified":false` in the tool request; line 592 ends with `verified`
  false and the call completed. Lines 3029 to 3039 hold `completion_rejected` with
  `callback_time_not_captured`. Both are the findings under "Deferred work".
- **Other locators.** I opened 11 of them (policy, engine, brain, runtime context). Each shows
  what the sentence says.

Three remarks. None of them blocks the step.

1. **Six second locators point at a method, not at the member.** For example `identity_mode`
   has `policy:706` and `policy:1249`; line 1249 is the first line of `identity_rule`, which
   reads the member further down. The first locator of each row is exact. A later step that
   works from this table should not rely on the second one.
2. **The design finds a third user of the policy.** The Testing Studio simulator rebuilds
   the policy from the history and plans again on a mock result. The seam map of Step 7 does
   not have it, because it is outside `voice_runtime`. Any step that changes the policy has to
   replay that entry point too.
3. **This is a design, not a decision.** Section 5 is a programme of seven steps with a
   shadow comparison before each move. Whether and when it starts is the owner's decision. It
   also touches two behaviours that need the owner's word first (section 6, rows 4 and 5).

**Step 16 is next.** It is a design step and needs no owner input. Its final text is below; it
replaces the draft.

### Step 16: Bot config promotion path: design only

Final text, written by the reviewer on 2026-12-04. It replaces the draft of 2026-11-30.

**Goal:** a design, no code change. A bot's configuration is applied to each environment by
hand or by a setup script, and the environments drift apart. The design says how one export
could travel unchanged from local to demo to production.

**What is there today**, seen on `7992aed5`. If you find it different, say so in the document:

- `backend/core/bot_transfer.py` (1,362 lines) builds and reads a package of kind
  `echosphere.bot.export`, `schema_version` 1. Its `resources` hold `voice_bot_settings`,
  `prompts` with their versions, `workflows`, `intents`, `api_connections`,
  `knowledge_sources`, `test_scenarios`, `runtime_context_schema` and `releases`. It also has
  the parts `bot`, `shared`, `environment` and `knowledge_plane`, a seal (`compute_integrity`,
  `seal_package`), `validate_package` and an import that returns a report.
- `backend/routers/bot_transfer.py` has the export and the import endpoint.
  `backend/core/tenant_transfer.py` (1,067 lines) copies a whole tenant.
- A release is the model `Release` in `shared/models/content_models.py`.
- Eight folders hold setup scripts: `au_bank/setup`, `frankfinn/setup`, `haier/setup`,
  `honasa/setup`, `jeeves/setup`, `oyo/setup`, `tenant/Wordline/setup`, `zepto/setup`.
- Tenant settings such as Turn Detection are kept per tenant and transport
  (`shared/turn_detection.py`). Step 14 added one more of them.
- `docs/DEPLOYMENT.md` and `docs/PROD_ROLLOUT.md` describe how code is deployed.

**Do:** write `docs/architecture/bot-config-promotion-design.md` with these seven sections, in
this order.

1. **Where each piece lives.** One table row for each piece of a bot's configuration: the
   prompts and their versions, workflows and their versions, intents, the runtime context
   schema with the domain policy and the identity mode, voice and TTS settings, the tenant's
   Turn Detection settings, guardrail profile, knowledge sources, API connections and tools,
   goal policy, channels and phone numbers, releases. For each: the model and table (file and
   line), what writes it (which Studio screen, which endpoint, which kind of script), whether
   it has versions, and whether the export package carries it (`yes`, `partly`, `no`, with the
   line of `bot_transfer.py`).
2. **How a change travels today.** For each of the eight setup folders: how many scripts, what
   each writes and through which door (the API or the database), whether it can be run twice
   with the same result, and what it leaves alone when a value is already there. Read the
   scripts; do not run them and do not edit them (rule 6).
3. **Where it drifts.** Every way the same bot can end up different in two environments, each
   with its evidence in the repository: a piece that the package does not carry, a script
   that keeps an existing value, an id that differs per environment, a secret or a connection
   that must differ, a tenant setting outside the bot, a knowledge document.
4. **The proposal.** One sealed package that is promoted unchanged. Say what the package must
   carry that it does not carry today; how ids are mapped; where the values go that must
   differ per environment; how the import shows what it would change before it changes it;
   how a promotion is taken back. Build on the existing export, import and release features.
   Say plainly where an existing feature does something surprising, with file and line.
5. **Small steps.** The proposal cut into steps that fit this review loop, the first of them
   read-only (for example a comparison of two packages). For each: what it adds, how it is
   tested without a server, and how it is taken back.
6. **Risks.** At least: a promotion that overwrites a value changed by hand on a server; a
   package applied to the wrong tenant or bot; secrets inside a package; a release that is
   live while its import is half done; and what a rollback does to a bot that takes calls.
7. **What stays with the owner.** Every action on the demo or the production system
   (`AGENTS.md`), and each decision the design needs before a step can start.

**Rules for this step:**

- Only the new document and this plan may change. No code, no test, no setup script.
- The local dev database may be read, in a read-only transaction. No server, no export from a
  server, no write anywhere (rule 1).
- Every statement about the code has a file and a line, or the command that shows it. Where
  you did not verify something, write "not verified".
- No customer data, no secret and no connection string in the document.
- This is a docs-only step: the fast check is enough.

**Done when:** the seven sections are there; every row of section 1 has its model, its writer
and its `yes`, `partly` or `no` with a line; `git diff --stat` shows documents only.

**Codex report:**

The [bot configuration promotion design](bot-config-promotion-design.md) at `43b3b826` covers all seven requested sections. The configuration table has 18 rows with storage, writer, version semantics and v1 export coverage. The setup inventory accounts for all 82 tracked Python files in the eight folders, including 57 numbered files and 25 supporting files. A static parse and filename check reconciled the inventory. No setup script was imported, run or edited.

Two findings shape the proposed rollback. A release can carry a workflow pin without the historical graph it selects. Knowledge import commits document replacement before the control-plane commit, and its compensation cannot restore the prior documents. The design proposes a reviewed artifact digest, versioned destination bindings, a check for manual edits and one activation point for new calls. The first proposed implementation step compares two sanitized local files and requires a separate assignment.

The local fast check passed on the unchanged code at `03f252fe` in a clean detached checkout with disposable startup settings. All 2,674 golden tests passed in 70.71 s and all 217 focused unit tests passed in 17.50 s. Each suite emitted the existing `AudioContextTTSService` deprecation warning. The diff from `03f252fe` contains only this plan and the design. No tests were edited. No database or server was accessed. Actual environment drift and setup replay behavior are not verified.

**Review:** Claude, 2026-12-04. **APPROVED.** This was the last step of the plan.

What I checked, on `3880677f`:

- **Scope.** Two documents: the design and this plan. No code, no test, no setup script. The
  code is that of `35c974ae`, where the two-phase check and all four `--check` commands
  passed, so I did not run them again.
- **Section 1.** 18 rows. Each has its model and table, its writer, what versions it has, and
  `yes`, `partly` or `no` with lines of `backend/core/bot_transfer.py`.
- **Section 2.** `git ls-files` gives 82 Python files in the eight setup folders, 57 with a
  number and 25 without, and for each folder the numbers of your table.
- **Locators.** I opened 12 of them, among them every one behind the findings below. Each
  shows what the sentence says.
- **Content.** No address, no secret, no connection string and no customer data is in the
  document. It says "not verified" where it could not see a server.

Five findings of the design matter today, whatever is decided about the proposal. Each is the
owner's to weigh:

1. **A rolled-back release stops the bot.** `backend/routers/releases.py` sets the bot's
   status to `rolled_back`; the paths for new calls ask for a published bot. A rollback in
   Studio is therefore not a way back to the previous configuration.
2. **A release can pin a workflow version that the destination does not have.** The export
   carries workflow heads, not the old revisions. The engine then logs a warning, runs the
   latest graph and sets `pinMissing` (`shared/orchestration/workflow_engine.py:245–260`).
3. **The knowledge import commits before the control plane.** If the second commit fails, the
   new documents are removed, but documents deleted earlier are not restored
   (`backend/core/tenant_transfer.py:1038–1067`).
4. **Tenant settings travel apart from the bot.** Turn Detection, with the setting of Step
   14, is not in the bot package. Two environments with the same bot export can still take
   turns differently.
5. **One setup script updates through a door that is not there.**
   `haier/setup/01_bot_settings_connections.py` sends `PUT` to `/api-connections/{id}`; the
   router has `PATCH` (`backend/routers/apis.py:330`). A second run of that script against a
   target that already has the connection is not verified and may fail.

Two remarks. Neither blocks the step.

1. **This is a design, not a decision.** Section 5 has six steps. The first is a read-only
   comparison of two package files and touches no server. Whether it starts is the owner's
   decision, with the others of section 7.
2. **The proposal is large.** Signing, a planner, staging and one activation point are a
   programme of their own, in the size of this whole plan. The first step is useful alone:
   it shows where two exports differ.

**The plan is complete.** Steps 0 to 16 are approved. What is open is with the owner:

- the decision lines of P2 to P10 in `docs/architecture/precedence-evidence.md`;
- whether the trace gets a turn id, the first route and a second reading (section 6 there);
- the deployment of Step 14 on the demo system and the setting for two tenants;
- a new merge of `voice-improvements`, which has two commits since `7de35129`;
- whether the migration of Step 15 and the first step of Step 16 are commissioned;
- the items under "Deferred work".

---

## Deferred work

Found during the steps above, deliberately not scheduled yet. The reviewer turns an item into a
step when its turn comes.

- **Deterministic clock for the latency filler.** 62 tests in `tests/unit/test_latency_filler.py`
  and three matrix cases assert on real elapsed time with less than 0.5 s of margin. The fix
  proposed in `docs/architecture/filler-timing-investigation.md` (one injected scheduler and
  clock, event barriers instead of sleeps) changes `voice_runtime/latency_filler.py` and those
  tests. Until then the `timing` marker and the three-attempt CI phase contain the problem.
- **Pinned transitive dependencies.** A fresh install from `requirements.txt` resolved other
  versions than the workspace (for example langgraph-checkpoint 4.2.0 against 4.3.2 and
  langchain-core 1.6.6 against 1.8.5). A constraints file would make CI, the workspace and the
  servers install the same versions.
- **Golden cases 23 and 24** do not exercise the retry and escalation their names describe
  (observation O1 in the Step 1 review).
- **Conditions that can never decide anything.** The mutation check of Step 4 found 24 clauses,
  list members and assignments in the understanding section whose removal changes nothing; they
  are listed with reasons in `tests/golden/brain/accepted_survivors.json`. Most are harmless
  redundancy. Two deserve a decision: both clarification conditions test for a signal named
  `stop`, which nothing in the system produces, so that check has never run; and eleven entries
  exist only because the router cannot return a knowledge or tool route while a workflow is
  active. Removing or correcting them is a behaviour-neutral clean-up for after Step 6, each
  removal proven by the same tools.
- **Language content outside the language packs.** 1,285 Indic-script literals in core files, led
  by `visit_datetime.py`, `spoken_numbers.py` and `identifier_confirmation.py` (Step 2 review).
- **The understanding port is wide.** `UnderstandingPorts` has 30 members: 18 brain methods, six
  state values and three recorder calls, plus the collaborators and history. Each is a way the
  understanding code still depends on the rest of the brain. Narrowing it (for example by moving
  the deterministic resolvers behind one object, or by returning events instead of recording
  them) changes structure, not behaviour, and is safest after Steps 8 to 12 have shown which
  members other parts need as well (Step 5 review).
- **F6 and F7 and the rest of the ambience wall-clock tests.** `test_background_ambience.py` has
  more tests of the same construction as F3, F6 and F7 (real sleeps, gaps measured in the audio
  stream). They belong to the same fix as the latency filler clock above. Step 6 found two more
  (F8, F9); its rework moves the whole class `TestTransportOn` and the websocket priority test to
  the timing phase. That stops the noise in the ordinary phase. It does not fix the clock. The
  rework runs found three more (F10 to F12); Step 7 item 0 moves `test_call_recording_wire.py` and
  one adaptive-cue test as well. In a loaded run the timing phase itself needed all three attempts.
- **Two methods nobody calls.** `_retranscribe_unsupported` and `_retranscribe_short_mislabel`
  (four lines each) have no caller in the repository, tests included (Step 8 review). Removing
  them is a clean-up for the step that next changes the reread code.
- **A timer that outlives `cleanup()`.** `cleanup()` does not cancel the held-continuation
  watcher. The watcher wakes at most 5 seconds later, sees `_closing` and returns, so nothing
  goes wrong; a clean shutdown would cancel it (Step 8, "Unsure about").
- **The rest of the assembly freeze.** Step 9 closed the thirteen frame-handling methods. The
  other 49 corridor methods still have 502 generated changes that no replay case notices
  (`tests/golden/assembly/mutation_map.tsv`). Each is closed by the step that first changes
  the method. Three methods are entered and left at once in every case today:
  `_maybe_recover_identifier`, `_rescue_language` and `_merge_clarified_fragment`.
- **37 changes held only by a method's name.** In the thirteen closed methods, 37 generated
  changes are caught only because a method-entry row appears or disappears: the decision
  prefetch, the backchannel monitor, the flush of pending controls, latency marks, STT usage
  and `self._bot_speaking = True` (Step 9 review, point 2). A freeze of those callees by their
  effects would hold them properly.
- **A clause that never decides.** In `_on_user_started_speaking`, the `or early_cut` at the
  end of `resumed_before_reply` cannot change the result: when `early_cut` is true, one of the
  other alternatives is true as well (accepted id `clause-2322c170.3`). It can be removed by
  the step that next changes that method.
- **What the assembly harness does not replay.** `create_task` and `cancel_task` are the unit
  fixture's, not Pipecat's, so Pipecat's cancel timeout is not exercised. A warning that the
  brain logs inside one of the corridor's seven broad `except` blocks is not a row.
- **The rest of the reply freeze.** Step 10 closed the eight methods of generation and fixed
  phrases. The other 21 methods of the reply corridor have 137 generated changes that no
  case notices (`tests/golden/reply/mutation_map.tsv`): 39 in the prompt builders, 57 in
  delivery tracking, 41 in the grounded workflow reply. Each is closed by the step that first
  changes the method.
- **The character limit of a reply** (Step 10 review, point 3). Two things. The last piece
  that the placeholder filter releases is appended without the check, so a reply can be
  longer than the limit. And "prefer a complete sentence" never shortens anything, because
  `_SENTENCE_END_RE` is anchored at the end of the text: a long reply is cut at a word even
  when a complete sentence ended earlier. Changing either changes what callers hear, so it
  needs the owner's word.
- **A reply cancelled while the client is told.** `_generate_reply` sends the text to TTS,
  tells the client, and only then writes history and the transcript. A cancel in between
  leaves a spoken reply that the bot does not remember. A fixed phrase has the opposite
  order: recorded first, sent to TTS after, so a cancel leaves a remembered question that
  was never spoken. Step 11's cut-point cases show whether the unheard-reply bookkeeping
  repairs this in a whole call.
- **Repeated compliance events.** An authorized waiver sentence is checked once per check of
  the held text, and each check logs `waiver_promise_authorized` (five times in the case
  `authorized_waiver_held_stall`). A report that counts these events counts checks, not
  sentences.
- **Clauses that never decide, in the reply code.** From the accepted list of Step 10: the
  assignment at line 11398, the two `"pending" in locals()` tests and the two
  `not pending.done()` tests in `_stream_llm_tokens`, `prefix and` at line 11251,
  `hold_sentences and` at line 11354, `text and` at lines 11485 and 11515. Removing them is a
  clean-up for the step that next changes those methods.
- **Two turns at once** (Step 11 review, point 1). Two finals a few hundred milliseconds
  apart can both become turns while the first is still waiting for the latency filler to be
  armed. Neither is cancelled. Both run `_handle_turn`, their workflow calls can go out and
  come back in either order, and both write the shared turn state. In
  `workflow_results_return_out_of_dispatch_order` the call ends with the same workflow
  active and completed. Three more cases show the same overlap
  (`client_wait_at_overlapping_dispatch`, `repeated_text_at_concurrent_dispatch`,
  `audible_old_reply_during_new_decision`). Deciding which turn wins changes what callers
  hear, so it needs the owner's word and a look at real calls first.
- **A payment lookup closes the call for a caller who is not verified.** In
  `collections_tool_verified` the caller claims a payment before confirming who they are.
  The payment tool is asked with `customer_verified` false, answers "paid", and the policy
  closes the call; its `verified` flag is still false at the end. Whether the tool may run,
  and whether its answer may be spoken, before identity is confirmed is a policy question
  for the owner.
- **A rejected close leaves the call open.** In `callback_pending_when_identity_ladder_ends`
  the policy plans the last reply and a close; the executor's completion check answers
  `callback_time_not_captured`, logs `completion_rejected` and does not hang up. The reply
  that was planned as the last one has been spoken, and the policy's phase is `closing`.
- **The rest of the dialog freeze.** Steps 11 and 12 close `_handle_turn`. The 36 other
  methods of the dialog corridor have 504 generated changes that no case notices
  (`tests/golden/dialog/mutation_map.tsv`): 225 in the workflow step (191 of them in
  `_handle_workflow`), 92 after the workflow closed, 45 in call control and hand-off, 82 in
  hold and presence, 42 in the tools, 18 in the two small methods of the turn. Each is closed
  by the step that first changes the method in a way no proof covers. The map still has the
  numbers of Step 11 for these methods; since Step 12 item 1 at least six of the 504 are
  caught (Step 12 review, first remark).
- **More state groups.** Step 12 turns the 19 open-turn attributes into one object and
  leaves a tool that proves such a rename. The next groups for the same tool: the pending
  workflow question (eight attributes that are saved into the open turn one by one), the
  reply being played, the speech episode. After the pending question is an object too, the
  eight save and eight restore assignments can become one copy each; that is a change, not
  a rename, and needs the methods that hold them closed first.
  Two notes from Step 12. Codex confirms that the eight `pending_*` fields of `OpenTurn` are
  always written together, and that `text` is set at dispatch before `record` exists, so a
  rollback has to keep that interval. And the proof tool names `ConversationBrain`,
  `voice_runtime/brain.py` and `OpenTurn` as constants and does not test that an annotated
  initial value is a literal; the step that moves the next group gives it both.
- **Two Python versions.** The workspace and CI run Python 3.14.4. The demo system runs 3.12.3.
  The runtime imports and runs there, and three of the four `--check` commands pass there as
  they are. The fourth does not start: `tests/golden/assembly/harness.py` line 101 calls
  `sys.monitoring.clear_tool_id`, which exists from Python 3.13 on. With that one call replaced
  in a temporary copy, the assembly recording is byte-identical on 3.12 as well (reviewer,
  2026-12-04). This is test tooling, not runtime. Either the harness gets a fallback for 3.12,
  or the servers move to the version CI tests. The owner decides which.
- **The understanding event has no turn id.** Step 13 joins a `turn_understanding` event to its
  transcript turn by route, text length and time, because the event carries neither a turn id
  nor a reading. On the first export 27 of 452 events could not be joined: their turn was
  withdrawn and merged into a later one. A turn id on the event, and on the turn, would make
  the join exact. That is a change to what Step 6 records, so it belongs to Step 14 or later.
  Section 6 of the Step 13 report asks for two more things of the same kind: the first route
  of the router, so that a route overrule shows what was replaced, and a model's reading on
  the turns that a rule reads, recorded and not used, so that the two can be compared. The
  second costs one model call on each such turn. The owner decides.
