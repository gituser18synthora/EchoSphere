Base commit `e8705ea9bc6bd0cc22f5ba0ffda57d1c87433ab6` on `turn-ownership-audio-quality`.

# Step 6a4 · Local Silero and legacy Sarvam

> **Amended by the review (Claude, 2026-12-14).** The plan's "Step 6a4: review" is part of this design. Where the two differ, the review holds.
> - **No extraction.** X1 to X8 of §7 are not used, and the brain file is not edited. A producer whose ticket is revoked is cancelled at its next output call instead (`push_frame` before and after the push, and the entries of `_say`, `_record_bot_text` and `_push_reply_marker`).
> - **X1, X2 and X8** become "no added check": they are races legacy has today, and enforce does not add to them.
> - **Legacy classes are subclassed, not edited,** wherever a subclass can do the job. The test-only builder patches the two constructor names in `voice_runtime.pipeline` for the length of a test; `build_voice_pipeline` gets no new parameter.
> - **Sub-steps:** 6a7 has no extraction. The rest of §6 stands.

**Design for an offline builder.** Admit one dispatch before the first await, let it consume the live buffer once, and fence the effects of its reply independently. The 43 explicit frame pushes share one output method. Streamed history has two direct writers outside that method. Section 7 prices the small extractions needed for those and other interior mutations. Real-call admission stays closed.

## 1. Ticket and port

**Authority.** The proposed `EnforceUserTurnProcessor` occupies the slot at `voice_runtime/pipeline.py:1490`, after STT and immediately before the brain. It replaces the one effectful SDK `UserTurnProcessor`. It owns listening, the endpoint deadline, starts, cuts, park/release and recovery grants for one `local_legacy_sarvam` call. The proposed `EnforceConversationBrain(ConversationBrain)` executes business turns. Production assembly at line 1306 keeps constructing the base class for legacy and shadow. No nullable port or policy branch belongs in either.

**Legacy outcome L.** Feed the same selected start and stop strategies the actual ordered VAD, transcript, bot lifecycle, audio ticks and timer wakes. Preserve their configuration and state, including provisional mode, startup hold, background safeguards, Smart Turn and the Sarvam final wait. Use a decision-only adapter: the arbiter proposes at `WordConfirmedBargeInStrategy._confirm` **before** its resets, provisional callback and broadcast. Direct `trigger_user_turn_started` paths in `_quiet_start` and `process_frame`, and the `VADUserTurnStartStrategy` configuration, also propose. Route provisional and stop callbacks to the same owner. Run the SDK start/stop transition and effects exactly once on grant. A second running legacy controller, or intercepting only the SDK's already-started event, would have acted too early. Preserve SDK forwarding order for ordinary input.

Stamp observations synchronously at their first push and timer firing, using one monotonic clock and an ordinal for ties. Evaluate L at the original transition before the first external effect. Snapshot the reason, `BrainTurnContext.snapshot`, episode and **already available** matched veto there. Consume in event order without the observer queue or a recorder scan after acceptance. Reuse `turn_decisions.episode_span`, `short_word_decision`, `positive_veto`, `candidate_cap_ms`, endpoint and recovery rules. Reuse the sibling key, per-source spans, first-accept class freeze and comparison semantics of `turn_shadow._frame_key`, `_Overlap` and `ShadowLedger`. The ledger finishes comparisons retrospectively. Its eventual verdict cannot drive an SDK reset. In this mode the shadow reference span is local VAD. Retain pre-gate samples for a mixed-input test; the seam cannot recover samples already zeroed upstream. A Sarvam mid-utterance flush is input evidence, never an independent close. Only a calibrated, already available result for the same epoch, generation and sample span can veto. No real channel currently supplies it. Late results cannot retract an accept. Keep unavailable context unknown. Preserve onset and independent valid late finals.

**Ticket.** The seam issues an immutable call-local (call identity, stream epoch, episode, turn, output generation, transition id, purpose). A dispatch, output, terminal action and input receipt have distinct lifetimes. The per-call port offers synchronous `take(ticket, consumer)` for a one-time effect and `valid(ticket)` for continuing work. Only the owner issues or revokes. Revoke the targeted output synchronously on acceptance, supersession or disconnect. A clear has a separate consumable right against that retired output. The sender adds lane and sequence. A committed action keeps its own idempotency key. No task gains permission by reading the latest generation.

**Across queues and tasks.** Bind both frame IDs of each SDK broadcast to its ticket at issue, before either push. User-start and interruption are two broadcasts with distinct sibling pairs but a common transition. Tag the original ingress frame independently. Use a bounded call-local identity map, preserve provenance when deriving a frame, and release entries after the designated consumers or at epoch end. In the subclass's `process_frame` override restore the mapped ticket in a `ContextVar` before `super().process_frame`, then reset in `finally`. SDK input/process tasks have their own context. For an invalid start, suppress it **before enqueue/reset**. Validate marker/played callbacks by original token. Never discard a valid late input merely because its output generation retired.

Set the committed dispatch context around the **whole** call to `super()._consume_pending_turn()`. This includes generation creation at 4959 and done-callback registration at 4965. Bind the opening at `speak_greeting` entry, retain the queued origin until `_on_pipeline_start` creates its task at 1818, and cover the direct `_open_session` path. At the entry to timer/monitor/reask scheduling bind the specific reservation around task creation (4206, 5373, 6739, 3261). In particular a done callback inherits registration context, which can differ from the child's. Label the callback with the child's grant. Provider callbacks restore their TTS context's original ticket. Test two calls with interleaved tasks and colliding local IDs.

**Dispatch boundary.** A stale or duplicate close returns at entry, before even cancelling a timer. A valid entry reserves a single consumer and a new reply origin. An accepted dispatch runs to completion under its own claim. Physical resumption and late finals can still update the buffer. They do not revoke that claim. In the 6a3 race let segment A be pending, block finalizer A cancelling the monitor, then deliver resumption and final B. Release A before the next close. Its join at 4852 takes A followed by B, takes the original onset and clears once. Its one child handles both segments. A second close finds an empty buffer. A segment arriving *after* the join stays pending for the next close, subject to the existing straggler merge. Coalesce concurrent closes, recheck for remaining input at completion and re-arm from the latest real stop. Never hold an ingress lock across the monitor await. Keep identifier recovery, language switching, prefetch, rollback and committed tools on the original path. A subsequently revoked reply may lose its output grant without losing the dispatch.

**Egress.** At `EnforceConversationBrain.push_frame` drop a revoked producer's `LLMFullResponseStartFrame`, `TextFrame`, `TTSFlushHintFrame`, `LLMFullResponseEndFrame`, `ReplyMarkerFrame`, `GreetingPlaybackFrame`, and delivery-only urgent messages (assistant text or recovery unlock). Retire its TTS context separately so dropping an old end cannot strand it or end the replacement stream. Always preserve legitimate forwarded input, VAD and speaking lifecycle in their original directions, session/language setup, usage/errors, hard end/cancel and committed telephony control. Classify by origin **and** purpose: authorized interruption/clear, farewell and `WorkflowClosingFrame` carry their own transition or close token. An old clear or acknowledgement cannot act on a new stream. Do duplicate suppression before generic SDK processing. An output filter must not start forwarding inputs that the base consumes internally.

**Non-frame writes.** `_notify_client` sends an urgent frame, so check assistant notifications at its entry and at egress. Keep genuine input notifications. `_push_reply_marker` increments the counter and updates opening state before its push, so check its entry. Fixed and grounded text use `_record_bot_text`; its synchronous history/observer/recorder writes precede the client await. Retain an already committed record and record any delivery gap separately. Normal generated history after notification and guardrail partial history have **no common record method** (11064–11085 and 11018–11021). Section 7 gives each a synchronous commit primitive. Denial skips its entire group, including observer, last-reply and latency writes. Account actual provider use independently. Preserve the legacy heard-node markers, pause-adjusted duration, `_REPLY_HEARD_MIN_S` and `_reply_cut_early` where rendering is unknown.

## 2. Site table

The line is the target in the base brain. The key identifies the exact multi-line anchor in the [6a3 table](TURN_OWNERSHIP_PORT_6A.md#2-hook-table-at-the-handover-revision). The verifier below resolves it from the committed blob. Each key is also the proposed case ID of `test_enforce_brain_site[key]`. Each pin names the exact existing test in the [legacy pin index](TURN_OWNERSHIP_PORT_6A.md#legacy-pin-index). E = entry override, F = output primitive, N = no additional check, X = named extraction in §7. Each last cell is the assertion on refusal or revocation.

| Key / new case | Base line | Site | Disposition | Legacy pin | Assert |
| --- | ---: | --- | --- | --- | --- |
| class_default | 902 | __init__ | N | wrapper | Base class and direct constructors need no port. |
| keyword | 937 | __init__ | N | assembly | Only the test builder supplies a port to the subclass. |
| instance | 939 | __init__ | E | assembly | Bind once at construction. Distinct calls cannot share grants. |
| paired_start | 1906 | _on_user_started_speaking | E + X1 | assembly | Reject duplicate consumer before mutation. A current complementary frame forwards once with its own lifecycle bookkeeping. |
| rewind | 4589 | _on_physical_speech_resumed | N | resume | Physical input retains timer/merge handling. Only an eligible open turn rewinds. |
| cancel_target | 5246 | _cancel_generation | E | cancel | Refuse a stale target before close/speculation/filler retirement. Preserve shutdown and self-cancel semantics. |
| cancel_markers | 5253 | _cancel_generation | X2 | cancel | After filler cancellation, keep replacement markers. Finish retiring the captured task. |
| deadline | 4204 | _schedule_finalize | E | resume | An obsolete request cannot replace a timer or start prefetch. |
| dispatch_entry | 4831 | _consume_pending_turn | E | merge | Refusal preserves segments, onset, timer and monitor. |
| dispatch_monitor | 4833 | _consume_pending_turn | N | resume | Detach the old monitor and finish its cancellation. Accept incoming finals during the wait. |
| dispatch_merge | 4836 | _consume_pending_turn | N | merge | Run the original straggler decision once after the wait. |
| dispatch_claim | 4852 | _consume_pending_turn | N | merge | Join the buffer then present, in order, and take onset once. |
| dispatch_identifier | 4917 | _consume_pending_turn | N | identifier | Keep recovery and language for the admitted dispatch. |
| dispatch_language | 4919 | _consume_pending_turn | N | merge | Complete the legacy language transition. |
| dispatch_tracking | 4920 | _consume_pending_turn | N | merge | Reset tracking once for the joined turn. |
| dispatch_task | 4935 | _consume_pending_turn | N | merge | Keep the dispatch marker after the filler await. |
| dispatch_create | 4959 | _consume_pending_turn | N | merge | Exactly one generation inherits this dispatch and its onset. |
| opening | 11551 | _open_session | N + F | setup | Preserve setup, lookup and warmup. Gate greeting delivery by the queued origin. |
| backchannel | 6781 | _backchannel_monitor | F | back | Gate the per-call planner's plan_backchannel at entry. Denial returns no token and spends no slot. |
| filler | 6941 | _arm_latency_filler | E | filler | No stale arm or resume. Retire any already armed owner at the sender. |
| transient | 7201 | _speak_transient | E + F | back | Gate _play_backchannel before the echo window, then each transient frame. No history. |
| fixed | 11439 | _say | E | fixed | Return None before normalization, observer writes or recording. |
| fixed_after_notify | 11452 | _say | X3 | fixed | Keep the record returned to the caller. Skip old decoration, queued flag, marker and frames. |
| stream_open | 10974 | _generate_reply | X4 | stream | No obsolete queued flag, marker or stream start after retrieval. |
| stream_fallback | 11004 | _generate_reply | X5 + F | guard | Keep actual usage. Gate partial-history commit and _say fallback separately. |
| stream_notify | 11058 | _generate_reply | F | stream | Suppress stale assistant text at _notify_client and send. |
| stream_history | 11064 | _generate_reply | X6 | stream | A revoke during client send cannot update history, observers or pending latency. |
| ground_piece | 10287 | _stream_grounded_rewrite | F | ground | Gate _spoken_form at entry before any effects. Return empty for a stale piece. No open or append for it. |
| ground_result | 10356 | _stream_grounded_rewrite | X7 | ground | Keep usage. Skip stale fallback, node clearing and record. |
| ground_history | 10373 | _stream_grounded_rewrite | F | ground | Gate _record_bot_text. Keep already delivered fragments attributable to the original turn. |
| missing | 5322 | _resume_missing_stt_final | E | missing | Defer as False while busy. At a quiet opportunity select the §3.4 repair. |
| notice | 6002 | _maybe_resume_interrupted_reply | E | notice | Require an isolated notice and matching unheard output before reserving one delivery. |
| silence | 5392 | _on_silence_timeout | E | ladder | Ignore stale timer before spending a rung or entering close. |
| reask_select | 3258 | _reask_after_quiet_answer | E | reask | Return False before the reservation. Key by question revision. |
| reask_deliver | 3281 | _say_quiet_reask | X8 | reask | After wait, obsolete reservation cannot reset tracking or deliver. |
| unheard | 5983 | _repeat_unheard_reply | E | unheard | Preserve heard state. A denied repeat does not mark nodes repeated. |
| language_notice | 4049 | _speak_unsupported_language_notice | E | lang | Denial leaves the once-per-language slot available. |
| machine | 5933 | _close_answering_machine | E | machine | One authorized terminal latch and disposition. |
| machine_clear | 5947 | _close_answering_machine | F | machine | One targeted clear followed by terminal end. |
| hangup | 6013 | _begin_hangup | E | hangup | Irreversible intent takes precedence. Seal once before ordinary cancellation. |
| hangup_clear | 6031 | _begin_hangup | F | hangup | One derived clear. Preserve this terminal acknowledgement and end. |
| dnc | 6054 | _begin_do_not_call | E | hangup | Honor original DNC obligation once, including persistence. |
| dnc_clear | 6069 | _begin_do_not_call | F | hangup | No second wire clear from a duplicate terminal ticket. |
| no_response | 5424 | _end_call_no_response | E | ladder | Only the current quiet ladder may commit this termination. |
| shutdown | 7213 | begin_shutdown | E | shutdown | Seal the epoch even during graceful close. Real disconnect always passes. |
| policy_close | 6228 | _close_call_completed | E | policy | Preserve disposition and original farewell drain once. |
| workflow_close | 6663 | _finish_workflow_close | E | wfclose | Only the matching played token may finish this pending close. |
| decision_close | 6687 | _close_call_by_decision | E | decision | Protect the already accepted business close and its end. |
| handoff | 9463 | _handle_handoff | E + F | transfer | Reserve the router control before the announcement. Flush the committed transfer once on cut. |
| workflow_handoff | 9980 | _handle_workflow | F | wftransfer | Reserve at workflow result before announcement/flush. Retain queue and data through cancellation. |
| frame | 1731 | process_frame | E | assembly | Restore provenance and call super for valid input. Hard teardown always passes. |
| business | 7581 | _handle_turn | N | merge | Execute the admitted turn whole. Output revocation cannot rerun a committed effect. |

## 3. What a caller would meet

These are **offline candidate** differences with no qualified veto. Real calls still get their admitted legacy or shadow behavior.

| Situation | Difference and decision site |
| --- | --- |
| Legacy accepts L | Accept immediately at the original event except the amended lexical contact case. Never wait for acoustic work. Freeze contact evidence at first accept, including same-clock order. A later fallback VAD accept without lexical attribution is L, not proof of contact. See `_Overlap.legacy_accept/decision` and `barge_in.WordConfirmedBargeInStrategy`. |
| Amended rule S | A lone known contact check earns no cut or answer. L1 already covers the short-final path. S may stop sooner than L on a matched final, current/recent span and audible target for directed stop/wait or a compatible presented answer, including an active hearing probe. An explanation acknowledgement earns no extra acceptance. Readback correction needs positive presentation evidence, currently unknown in the snapshot. Use `BrainTurnContext.snapshot` and the refined class. Never pass raw attention to the compatibility alias. |
| Candidate window and park | Local maximum 1,200 ms from first qualifying observation or earlier park deadline. No sliding window. On expiry follow L, preserve onset and accept a valid late final for its still-current episode. Only independently resolved quiet, complete unsent parks resume. Legacy `PlaybackDuck.resume` lacks these checks. |
| End of thought | One absolute deadline from the last credible sample/boundary. Apply `IdentifierCapture.hold_delay` first, otherwise `endpoint_features`, `within_thought_pause_ms` and `extra_pause_ms`. Extra/cap in ms: binary, hub, none 0/3000; choice 150/3150; number 350/3350; date and time 250/3250; free text 500/3500. On the qualifying cue, extra is the minimum of the kind maximum, a quarter of the base pause, and the positive excess of observed within-thought median over base pause. Unknown cadence adds zero. Subtract elapsed silence once. Preserve provider floors and 600–4000 ms identifier windows. Renew on credible resumed speech. Unqualified background cannot renew indefinitely. No extra model call. |
| Missing final on a cut | At quiet, re-ask the pending question or use the ordinary repeat under the existing two-attempt limit. Legacy `turn_recovery.resume_missing_stt_final` can replay the whole cut reply. Leave an ongoing question alone and preserve owed input. |
| Positively unheard critical result | `critical_statement` and `recovery_candidate` require original heard evidence and same-turn action linkage. Keep unknown inputs unknown. At the next authorized quiet delivery prepend that original result once with one space, with no new action, generation of wording or duplicate history. Reserve/release by original reply ID. |
| Recording notice | One quiet redelivery for an isolated positively identified notice and unheard reply. Mixed genuine input enters the turn. Missing text or suspicion is insufficient. Preserve the client unlock in `maybe_resume_interrupted_reply`. |
| Output races / all other behavior | An obsolete chunk, prompt, history update or second clear is suppressed. Business flow, heard rules and ordinary authorized speech use legacy behavior. Guidance remains observational in 6a. No inventory of contact devices or far-end render time is available. |

## 4. Media side

| Path | Present in the base | Missing and proposed owner |
| --- | --- | --- |
| FreeSWITCH fork | `FreeSwitchAudioForkSerializer.serialize` clears partial PCM, resets ramp/playout estimate and emits one `killAudio` per interruption frame. Filler-only clear produces no global kill. | 6a8 consumes one clear right per retired generation before serialization. Discard its pending packet and resampler tail. Serialize the old clear before any replacement bytes. A duplicate input frame is currently capable of a second kill. |
| Browser websocket | `RawPCMSerializer.serialize` emits the interruption event. `VoiceClient.handleMessage` stops scheduled audio and gates subsequent audio. Filler clear uses its own owner. Ordinary binary PCM carries no generation. | 6a8 fences ordinary PCM, reconnect epoch and unlock at the ordered writer. Accept only the authorized unlock. Already sent bytes and client-rendered audio are separate facts. |
| Both writers | `FillerWebsocketOutputTransport._write_frame` rechecks a filler owner **after** serialization under its send lock. The ordinary path delegates to SDK `FastAPIWebsocketOutputTransport._write_frame` or `_write_with_ambience`. The SDK may send multiple fixed-size chunks. | 6a8 binds original TTS context, chunk, serializer accumulator, fixed packet and ambience-mixed tail before queuing. Validate after each serialization and before each socket handoff under one sequencer. An in-progress send may complete before clear. Mark its result or uncertainty. No retrospective cancellation or automatic retry of an ambiguous global clear. |
| Filler, duck and TTS | `LatencyFillerProcessor.cancel`, transport `queue_frame/handle_interruptions`, and `PlaybackDuck._discard_held` retire owners, clear partial audio/reset resampler and discard a committed park. `StreamingTTSRouter.on_audio_context_interrupted` retires synthesis work. Duck resumes its transport then flushes its held deque. | 6a8 binds each park to epoch, generation and contiguous unsent sequence. Invalidate on eviction, active caller, clear or newer generation. Recheck each release, old TTS callback, delayed filler and ambience write. One retirement may clear a whole stream once. A filler-only cancellation never spends that right. |

Existing pins include `test_interruption_retires_filler_during_async_serialization`, `test_telephony_interruption_clears_partial_packet_only_in_its_call` and `test_six_interruptions_and_slow_response_recovery`. They exercise local handoff. Far-end stop and any render cursor remain unknown.

## 5. Tests

Proposed race tests use a virtual clock, barriers and opaque segment/sequence IDs. The first has also been tried in an in-memory scratch probe.

1. `test_dispatch_merges_final_received_during_monitor_cancel` suspends cancellation inside the real base body, resumes VAD, delivers B, then releases A. Assert one child with ordered A+B and earliest onset, one consumption of each segment/sample, an empty buffer and no second dispatch. Move B past the join and assert it survives for the next close. The probe tested the first interleaving with two numeric sentinels and a recording child. It observed one ordered dispatch and no duplicate. It did not test the full worker, samples or the second interleaving.
2. `test_first_accept_uses_only_available_evidence` exercises L, S-only, amended contact, mixed evidence, absent V, on-time V and V one tick late. Include alternate legacy start strategies, matching recent VAD, same-time ordinals, active speech at expiry and every arbitration reason. Compare the timestamp and SDK frame order with legacy.
3. `test_queue_restores_ticket_for_each_consumer` delays both sibling pairs in both orders across two turns and two calls. One destructive transition, both valid lifecycle consumers once, independent late input and correct task/callback context. Verify `test_revoked_timer_cannot_replace_live_handle` for finalize, silence, backchannel and same-worded question revisions.
4. `test_cut_during_bot_notify_or_stream_finally` pauses fixed, normal, blocked-partial and grounded paths. Check actual handoffs/usage, stale ends, client text, record, marker, planner and latency mutations. `test_close_or_transfer_survives_cut_and_disconnect` covers router announcement, workflow-result flush, duplicate control, shutdown during drain and late acknowledgements. Keep the tool reservation on uncertain completion.
5. `test_wire_retirement_orders_one_clear` stalls normal PCM and filler inside serialization and inside send for fork and browser. Mix in a duck flush, TTS retry, partial packet, ambience and epoch change. Assert exact local send order, zero stale next-generation bytes, no hole/duplicate on resume and no claim of remote acknowledgement.
6. `test_quiet_recovery_preserves_late_final` runs the docket missing-final fixture and September notice fixtures, with complete, partial and unknown action linkage, caller resumption and terminal cancellation. Assert original turn IDs, delivery count, no repeated workflow/tool and no new quality prompt. `test_one_deadline_per_stop` checks every §3.5 row, identifier priority, active caller, cap boundaries and provider floors.
7. Legacy/shadow parity: run the original assembled exchange and Step 5d paired replays, including concurrent calls, startup and late transcript. Compare ordered frames, event projections, sequence identities and traces with the original harness. Keep `tests/golden`, the eight `tests.golden.{brain,assembly,reply,dialog}.record --check` runs with TURN_POLICY unset and shadow, core purity/ratchet and the two-phase review check. Compare allow-all to legacy separately. An unavailable private clip is missing coverage.

## 6. Reach and proposed implementation order

The production resolver in `voice_runtime/channel_profiles.py:resolve_admission_settings` continues returning legacy and `policy_not_available` for enforce. A test explicitly imports a builder in `tests/`. Let Step 5d's `replay` pass it to `play` as an explicit dependency, with the existing `build_voice_pipeline` as default. Reuse the same assembly through a private factory parameter or internal assembly function. Only the test builder supplies the two constructors and call-local port. Ordinary build, env, tenant settings and the admin API cannot select them. Preserve `isinstance(brain, ConversationBrain)`. The harness also checks exact start/stop strategy types and looks up a `UserTurnProcessor`; give the new candidate its own assembly assertions. Keep both original parity runs and their strict comparisons intact. The test double for transport output cannot establish wire behavior.

| Step | Files and estimated size | Offline completion evidence |
| --- | --- | --- |
| 6a5 | New enforce module for port, processor and brain shell, private assembly seam in pipeline.py, test builder and harness. Small, two substituted constructor sites. | Allow-all assembly, real-call refusal, sibling/task identity, dispatch race and isolation. No deny-capable mode in ordinary construction. |
| 6a6 | barge_in.py, turn_stop.py, turn_decisions.py, enforce processor and focused decision/clock tests. Medium, one strategy adapter and one deadline executor. | Same pre-effect L and SDK ordering, amended S, no observer queue, one deadline and one dispatch. Stop paths including settled grace and Smart Turn propose deadlines to this owner. |
| 6a7 | New external brain helper module, bounded extractions in brain.py (§7), subclass and brain-site tests. Medium, eight named extractions. | Entry and output fences cover direct history, marker, prompts, callbacks, terminal and committed transfers. Legacy golden/parity and size gates before dependent work. |
| 6a8 | tts_router.py, filler_transport.py, playback_duck.py, latency_filler.py, fork/browser serializers and offline socket tests. Medium, two writers and one ordered clear per retirement. | Paused serializer, TTS, filler and duck races with exact byte sequences on both paths. |
| 6a9 | Enforce recovery delegate beside turn_recovery.py, replay/clock tests and matched-pair report. Small recovery selector plus integration evidence. | Quiet repair and critical obligation, no repeated actions, full offline parity/regression and disagreement report. Any real admission or device claim needs separate evidence and owner decision. |

Sizes are design estimates. Each implementation text follows review of its predecessor. No new runtime selector is part of this sequence.

## 7. What does not hold

**Decisions 1–2 and 4.** A subclass and a frame fence alone cannot protect a write performed by the base method after an await. In particular, returning normally from a denied bot-text send still lets the next statement assign the last reply. Cancelling the task is insufficient as a correctness contract for arbitrary awaited providers. Use the extraction alternative explicitly allowed by decision 2. Move each named block once into a default function in the proposed external brain_delivery.py. Bind it as an ordinary method on the base class. The enforce subclass overrides its entry and calls super on allow. Default helpers execute the original logic, order, arguments and return values, without a policy lookup. Keep both protected methods intact. Legacy/shadow construction is identical; behavioral parity of the extracted bodies still needs testing.

| ID | Committed brain lines to move | Proposed method entry | Replacement lines in brain | Net brain lines |
| --- | --- | --- | ---: | ---: |
| X1 | 1918–1922 | _complementary_start(now, frame_kind, window), existing time/kind predicate | 1 | −4 |
| X2 | 5253–5258 | _clear_cancelled_markers(reason, generation), default marker cleanup | 1 | −5 |
| X3 | 11452–11467 | _deliver_fixed_tail(text, authored, guardrail_exempt), async | 1 | −15 |
| X4 | 10974–10976 | _open_generated_output(), async | 1 | −2 |
| X5 | 11018–11021 | _commit_guardrail_partial(spoken, decision, TurnRecord), synchronous | 1 | −3 |
| X6 | 11064–11085 | _commit_stream_reply(reply, reply_timestamp, decision, kb_sources, retrieval_ms, first_token_ms, started, TurnRecord), synchronous | 3 | −19 |
| X7 | 10356–10373 | _finish_grounded_output(failure, spoken, script, workflow_name, first_ms, total_ms), async | 3 | −15 |
| X8 | 3281–3284 | _deliver_quiet_reask(question), async | 1 | −3 |

Replace each block with the indicated call, including the closing parenthesis for a wrapped call. Add one module import and eight class attributes binding the extracted functions as methods. Keep the literal class declaration used as a section delimiter by `tests/golden/brain/mutation_check.py:55`. Pass the original constant and turn-record factory where required. Net **−57** physical lines, yielding 11,706 against 11,772. The base class still declares 267 methods, with protected spans 776 and 79. These are exact costs for this layout. Verify behavioral parity and the actual ratchet before enabling denial in the offline builder.

**Decision 3 holds for the specified race.** The single admission is for a dispatch, not a frozen list of segment IDs. Never revalidate the dispatch partway through identifier, monitor, language or filler awaits. The recording child probe in §5 exercises the real join rather than inferring it from an entry ticket. It does not prove concurrent handler exclusion.

**Decisions 5–6 need adapters.** A shadow comparison can close long after the effect. The legacy `on_confirmed` callback is already downstream of provisional cleanup. Centralize proposals before any action, including the SDK controller's own started latch, queue reset and paired broadcasts. The test-only factory and the candidate harness assertions in §6 are required for actual reach. Setting TURN_POLICY to enforce in the existing replay tests the refusal path.

| Open point in 6a3 §5 | Fate under this design |
| --- | --- |
| Obsolete line offsets and budget | Solved at design time by the 52 relocations below and the extraction budget above. Keep both recovery wrappers and their legacy delegates. |
| Paired starts, frame timing and post-await claim | X1 uses transition identity for a valid complement. Both consumers carry original cancel/flush targets. Serialize destructive start effects per call, and hold replacement installation until the admitted handler finishes. Preserve independent ingress. A late obsolete complement cannot disarm a new timer, claim a new open turn or flush its controls. Still needs the both-orders race. |
| Dispatch claim rollback and done/silence callbacks | The post-await refusal problem no longer arises. Close coalescing owns dispatch. At timer replacement retire the original handle, cancel and join before installing the next handle. Have the enforce scheduler wake by reservation ID *before* invoking the base zero-wait finalize body. Use the same ownership at silence wake and _arm_silence_timer entry for done callbacks. Exceptions and existing early-return paths retain legacy semantics. |
| Cancel await overwrites newer markers | X2 tests the original marker revision captured at entry, even for an empty task slot. Complete cancellation of the local task. Target filler and speculative work separately. Never refuse inside an already admitted dispatch to discard its input. |
| Stream history, blocked partial and grounded fallback | X3–X7, _record_bot_text, _notify_client, _push_reply_marker and push_frame cover the writes. Gate _consume_speech_preface and _stream_llm_tokens at entry if an earlier output primitive returned empty. A suspended sender may already have handed bytes off. Keep those attributable and reconcile partial delivery separately from semantic commit. |
| Opening setup/finally, planner and filler | Bind one opening instance at request. Finish its finally before installing a replacement opening. Setup/DNC work survives a revoked greeting. Gate _say_opening_greeting and _play_backchannel at entry. Reserve the planner on the original monitor, release on miss, and retire that monitor's provisional echo window/filler at revoke. |
| Missing final, notice and critical repair | Reuse the base two-attempt counter and unheard evidence. Use generation-open context and same-turn event order, including unknown linkage. Keep independent late-final rights. Reserve the original critical result until quiet handoff. Quiet browser unlock is delivery-only. |
| Quiet-reask, silence rung and language flag | Reserve by episode, question revision and purpose at entry. X8 checks the original reservation after sleep at the new primitive's entry. Release an unsent reservation on cancellation or task creation failure. Preserve a spent attempt after actual handoff and any newer reservation. |
| Transfer committed before outward queueing | Wrap the enforce instance's workflow collaborator at handle_turn_detailed: reserve and copy the handoff result's queue/data before returning it to _handle_workflow. Let an already started result complete under task supervision. At router _handle_handoff entry reserve from the accepted decision. Both paths use the same one-shot obligation. Keep sent/unknown tool reservations through revocation and reconcile uncertain outcomes. _queue_control/_flush_pending_controls deliver once after announcement or cut; disconnect records incomplete/unknown if sending is impossible. An acoustic decision cannot undo DNC or the business handoff. |
| Queue provenance and last media write | SDK queues do not propagate task context. The frame mapping and sender sequence fence address local ownership. The base has neither a general post-serialization generation check nor a remote render cursor. Wire-race tests, pre-gate onset/overlap evidence and far-end calls remain open. |

**Reproduce the source check.** Run from the repository root. The verifier reads the handover blobs and this note. It resolves the original exact quotes without reproducing any conversation material. It also verifies the legacy test symbols and the base size ceiling.

~~~sh
awk '/^```python$/{copy=1;next} /^```$/{copy=0} copy' docs/TURN_OWNERSHIP_ENFORCE_6A.md | env/bin/python -
~~~

```python
import ast
import html
import json
import re
import subprocess
from pathlib import Path

base = "e8705ea9bc6bd0cc22f5ba0ffda57d1c87433ab6"
def blob(path):
    return subprocess.check_output(["git", "show", f"{base}:{path}"]).decode()

src = blob("voice_runtime/brain.py")
lines = src.splitlines()
brain, = [n for n in ast.parse(src).body if getattr(n, "name", "") == "ConversationBrain"]
methods = {n.name: n for n in brain.body if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))}
old = blob("docs/TURN_OWNERSHIP_PORT_6A.md")
note = Path("docs/TURN_OWNERSHIP_ENFORCE_6A.md").read_text()
assert note.splitlines()[0].startswith(f"Base commit `{base}`")
pins = {k: (p, t) for k, t, p in re.findall(
    r"^\| (\w+) \| \[.*? · (test_\w+)\]\(\.\./([^#]+)#", old, re.M)}
assert len(pins) == 27
for path, test in pins.values():
    assert any(getattr(n, "name", "") == test for n in ast.walk(ast.parse(blob(path)))), test
rows = {}
for row in note.splitlines():
    m = re.match(r"^\| (\w+) \| (\d+) \| (\w+) \| [ENFX][^|]* \| (\w+) \|", row)
    if m:
        key, line, method, pin = m.groups()
        assert key not in rows and pin in pins
        rows[key] = int(line), method, pin
count = 0
for row in old.splitlines():
    if not row.startswith("| ") or "<!-- anchor " not in row:
        continue
    method, target, key, first, text = re.search(
        r"^\| `(\w+)` \[L(\d+)\].*?<!-- anchor (\w+) (\d+) --><code>(.*?)</code>", row).groups()
    quote = html.unescape(text.replace("<br>", "\n")).splitlines()
    hits = [i for i in range(len(lines)) if lines[i:i + len(quote)] == quote]
    assert len(hits) == 1, key
    offset = int(target) - int(first)
    line = hits[0] + 1 + offset
    assert 0 <= offset < len(quote) and methods[method].lineno <= line <= methods[method].end_lineno
    pin = row.split(" | ")[-1].split(" / ")[0]
    assert rows.pop(key) == (line, method, pin), key
    count += 1
assert count == 52 and not rows
pushes = [n for n in ast.walk(brain) if isinstance(n, ast.Call) and ast.unparse(n.func) == "self.push_frame"]
def span(name):
    return methods[name].end_lineno - methods[name].lineno + 1
assert (len(pushes), len(lines), len(methods), span("_handle_turn"), span("process_frame")) == (43, 11763, 267, 776, 79)
ceiling = json.loads(blob("tests/unit/core_ratchet_baseline.json"))["voice_runtime/brain.py"]["total_lines"]
assert ceiling == 11772
cost = 1 + 8  # module import and class method bindings
extractions = re.findall(r"^\| X\d+ \| (\d+)–(\d+) \| [^|]+ \| (\d+) \| −(\d+) \|", note, re.M)
def is_statement_block(first, last):
    for node in ast.walk(brain):
        for _, body in ast.iter_fields(node):
            if isinstance(body, list):
                statements = [n for n in body if isinstance(n, ast.stmt)]
                if any(n.lineno == first and any(m.end_lineno == last for m in statements[i:])
                       for i, n in enumerate(statements)):
                    return True
    return False

for start, end, replacement, reduction in extractions:
    assert is_statement_block(int(start), int(end)), (start, end)
    delta = int(replacement) - (int(end) - int(start) + 1)
    assert delta == -int(reduction)
    cost += delta
assert len(extractions) == 8 and cost == -57 and len(lines) + cost == 11706
print("52 unique anchors, 27 legacy pins, 43 pushes, 9 free lines, projected brain 11706")
```
