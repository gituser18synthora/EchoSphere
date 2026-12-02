# Orchestration layering — where behaviour lives

Status: implemented locally 2026-09-18 (Phases 0–6 of the workflow-architecture hardening).

## Why

Every live incident used to be fixed by editing `shared/orchestration/router.py`
or `shared/orchestration/workflow_engine.py`. Those files ran for every tenant,
so a fix for Zepto could silently change mPokket, Honasa or OYO. The engine also
carried one tenant's node ids, one domain's vocabulary and three languages'
word lists.

## Layers

| Layer | Module(s) | Owns | Must never contain |
|---|---|---|---|
| **Core engine** | `workflow_engine.py`, `ask_resolution.py`, `workflow_state.py`, `behavior.py` | graph walk, checkpoints, retries, audit, off-script contract, the ask pipeline order | tenant names, node ids, slot names, caller-language words, domain vocabulary |
| **Core router** | `router.py` | route priority, intent matching, knowledge detection, call control composition | any regex literal in a caller language |
| **Behaviour versions** | `behavior.py` | frozen engine semantics per definition (`behavior.version` on the start node) | — |
| **Language packs** | `lang/{hi,en,ml,ta}.py` | surface forms: yes/no words, fillers, question markers, hang-up/DNC/emergency phrases, digit phrases, per-signal fragments | meanings |
| **Signal packs** | `signals/{core,collections,insurance}.py` | meanings (`refusal`, `hardship`…) with engine flags (entry, literal fallback, off-script, yes/no) and KB vocabulary | language forms other than the Hinglish/English baseline |
| **Extensions** | `extensions/{zepto_mdnd,mpokket,reference_flows}` | tenant graph builders, semantic-slot providers, custom ask resolvers — registered by NAME via `extensions/manifest.py` | — |
| **Workflow definition** | DB `workflows.nodes/edges` (+ `workflow_revisions` snapshots) | nodes, edges, synonyms, patterns, unmatched replies, `behavior`, `semanticSlots`, `semanticRole`, `askResolvers` | — |
| **Release** | `releases.pinned_workflows` | which workflow revision a published bot executes | — |

The guard test `tests/unit/test_core_purity.py` fails the build when a core
module gains an Indic-script literal, a tenant token, a workflow node/slot id,
or an import of a tenant extension.

## Turn understanding: order of precedence

`voice_runtime/turn_understanding.py::TurnUnderstanding.run` records the existing
understanding order. The five methods remain `_route`, `_guardrail`,
`_understand`, `_reconcile_signal` and `_resolve_clarification`; the trace adds no
stage objects, new waits or routing rules.

| Order | Trace stage | Existing decision or pass |
|---|---|---|
| 1 | `route` | Initial router result, including call control, handoff and safety. Runtime-fact and current-date/time questions can replace a knowledge route within this stage. |
| 2 | `guardrail` | A blocked input wins and ends understanding before the safe reply. An allowed input passes as `allowed`; a block exempted by call control or handoff passes as `blocked_control_exempt`. |
| 3 | `identifier_capture` | A pending workflow identifier or its confirmation bypasses model understanding. |
| 4 | `deterministic_fast_path` | The existing policy/parser or identity fast path resolves the pending reply. |
| 5 | `deterministic_answer` | With no fast path and no pending context clarification, the deterministic answer resolver may supply the decision. |
| 6 | `identity_rule` | A matching identity fast path supplies confirmation semantics or requests the explicit identity answer again. |
| 7 | `decision_engine` | The existing decision port returns a structured decision, or passes when unavailable. |
| 8 | `fallback_classifier` | The existing disabled-engine branch classifies the turn unless the policy preempts it. An enabled engine failure does not start a second model call. |
| 9 | `regex_signal_fallback` | Without a structured decision, the unchanged short-circuit expression uses the classification, route, regex or contextual affirmation signal. The stage passes when an upstream label already owns the signal. |
| 10 | `hold_reconciliation` | An uncorroborated hold label is retained for supporting wording/trust or rejected. Other labels pass. |
| 11 | `wording_only_wait` | With no model decision or domain policy, explicit waiting wording can recover a hold from the regex fallback. |
| 12 | `context_clarification_return` | A clear, validated answer to the underlying business question can end the pending side-question. |
| 13 | `context_clarification_followup` | An unresolved side-question can keep ownership of the reply and replace business-answer semantics. |
| 14 | `ambiguous_workflow_answer` | An ambiguous structured answer cannot advance the workflow. |
| 15 | `entry_fallback` | The router's existing opening-question fallback may request the pending entry question again. |

This table is an order, not a promise that every stage runs on every turn.
Platform routes skip business understanding, deterministic results skip the
decision call, and a blocked turn stops at the guardrail. `stages` contains
entries only for reached checks; each entry records `stage`, `outcome`
(`decided` or `passed`), `source` and an authored `reason`. The route stage may
appear again when the existing runtime/time-context override applies.

Exactly one `turn_understanding` recorder event is appended for a completed
`run`: after entry fallback on the normal path, or immediately before the
guardrail's safe-speech await on the blocked path. The summary separates routing
from understanding:

- `route_decided_by` starts as `route` and names the stage that last changed the
  route's `kind`, `action` or `reason`. Trace-only comparisons read the decisions
  before and after each existing route assignment without retaining these values
  in the diagnostic object. A blocked turn names `guardrail`. A classification
  that leaves an active workflow's route intact does not take route ownership.
- `understood_by` names the last deciding stage among `identifier_capture`,
  `deterministic_fast_path`, `deterministic_answer`, `identity_rule`,
  `decision_engine`, `fallback_classifier`, `regex_signal_fallback` and
  `wording_only_wait`. It is `None` when none decided. Hold reconciliation and
  clarification can change the result without changing who understood the turn.

`overruled` contains only replacements or discards, in execution order. Each
entry has `{stage, by, what}`:

- `what: "route"`: the route changed, linking its previous owner to the stage
  that changed it. A changed route from `apply_classification` belongs to the
  stage that supplied that classification. The runtime/time-context overrides
  can link `route` to itself.
- `what: "signal"`: an uncorroborated hold was rejected, linking `understood_by`
  (or `route` when absent) to `hold_reconciliation`. The understanding owner
  remains recorded even though its hold label was discarded.
- `what: "block"`: the guardrail found blocked input, but call control or
  handoff kept the turn; `guardrail` was overruled by `route`.

For example, an engine decision that supplies an ordinary workflow answer has
`route_decided_by: "route"`, `understood_by: "decision_engine"` and no overrule.
A rejected engine hold adds only the signal overrule; it does not claim the
workflow route was replaced. Stage reasons distinguish each reached outcome,
including `entry_reprompt` versus `unchanged` at entry fallback.

`decision_latency_ms` and `classifier_latency_ms` use the existing result's
measured latency immediately after their respective awaited calls. They are
`None` when no measured result was returned, including a deterministic decision
that did not invoke the model. A later clarification rewrite cannot erase the
captured measurements. Both are rounded to one decimal, matching the decision
and classification events. The module reads no clock and introduces no await.
Mutable conversation state is still read live through the port, and the two
brain writes remain at their original locations.

The event contains authored stage/source/reason labels, outcome labels and
latency numbers only. It excludes caller words, identifiers, slot/option values,
configured workflow/intent/tool names and arbitrary model reasons or sources.
The [consumer audit](turn-understanding-event-consumers.md) lists every event
reader and confirms that this diagnostic event is not counted, displayed or
billed. The trace is persisted with the existing recorder diagnostics.

## Behaviour versioning

* Undeclared definitions run **version 1** = live semantics as of 2026-09-17.
* A new definition saved through the API is stamped with the latest version on
  its start node (`config.behavior.version`). Existing definitions are never
  re-stamped automatically.
* Knobs (`question_label_yields_free_text`, `literal_answer_min_words`,
  `max_ask_retries`, `max_lookahead_hubs`, `max_node_steps`,
  `question_label_yields_hub`) may be overridden per definition.
* Adding a behaviour change = new version number in `behavior.py`, new defaults
  under that number, goldens re-recorded ONLY for definitions that opt in.

**Accepted baseline exception — 2026-11-30:** commit `d08d9f22`
(`17-11-2026`) added inferred identifier confirmation to version 1 without a
behaviour-version gate. Captured identifiers now remain private until the
caller confirms them before a lookup or other action. The owner accepted
this behaviour for all bots on 2026-11-30 and approved migrating the affected
golden caller scripts to answer the new confirmation question while retaining
their original business journeys. This records that specific exception;
future behaviour changes still follow the versioning rule above.

## Release pinning

* Every workflow save writes a `workflow_revisions` snapshot (once migration
  `a1b2c3d4e5f6` is applied; feature-detected at runtime).
* Publishing a release freezes `{workflow_id: version}` on the release.
* The runtime executes the pinned revision when it differs from the latest save
  and the snapshot exists; otherwise the latest save runs and the turn result
  carries `pinMissing`. Testing Studio always runs the latest save.

## Golden replays

`tests/golden/` freezes 182 engine cases (715 caller turns over 19 bots) and a
1,253-utterance router corpus, recorded from the dev control plane
(read-only). Run `pytest tests/golden` before and after any change under
`shared/orchestration`. Re-record only for a reviewed behaviour change:
`python -m tests.golden.record` and commit the case diff with the code.

## Decision rule for a shared-orchestration change

> Change core orchestration code only when a replay shows the engine producing
> the wrong outcome for a definition *as authored* under its behaviour version,
> and the fix contains no tenant vocabulary, node id, slot name or
> caller-language literal. If other tenants' goldens change, the fix ships
> behind a new behaviour version. Everything else is a definition, language
> pack, signal pack, extension or prompt change.

Checklist before merging a core change:
1. Reproduce with `tests/golden/harness.py` (or a new case), not on live.
2. At least two unrelated tenants would want the change.
3. `pytest tests/unit/test_core_purity.py tests/golden` green; goldens diff is
   empty or explicitly re-recorded with a behaviour version.
4. Add the incident as a golden case.

## Case A vs Case B (examples)

| Incident | Layer | Where it lives now |
|---|---|---|
| Hinglish "Are"/"do"/"is" read as English question auxiliaries | language pack | `lang/en.py` question aux + subject rule |
| Statement labelled `question` at a free-text ask should be the answer | behaviour v2 | `behavior.py`, opted in by Zepto MDND (`zepto/setup/06_single_bots.py`) |
| Demo Bot bare "busy" edge token | definition | workflow edge label |
| "X ke bajaye Y" amount contrast | definition | node `regexPatterns` |
| MDND four-fact semantics, verify-hub summary | extension | `extensions/zepto_mdnd` (`semanticSlots: mdnd_v1`, `semanticRole`) |
| mPokket MOP flow script | extension | `extensions/mpokket` |
| hardship / already_paid / payment_intent / "not my loan" | domain signal pack | `signals/collections.py` |
| Malayalam / Tamil yes-no, hardship, payment forms | language packs | `lang/ml.py`, `lang/ta.py` |
| Devanagari `\b` tokenization | core | `_is_word_char` |
