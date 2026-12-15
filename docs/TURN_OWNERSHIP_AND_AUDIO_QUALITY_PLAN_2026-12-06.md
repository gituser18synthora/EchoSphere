# EchoSphere turn ownership and audio quality plan — Revision 4

APPROVED FOR STEPS 0–5 · Revision 4 (Codex's Revision 3 plus the reviewer's edits listed in §10) · 2026-12-06

**Branch** · `turn-ownership-audio-quality`, created from `brain-refactor` at `12862fa6b32187643c54327ed05409c24fe20ef2`. Revision 2 is `db8755b0`. Its review and the owner's access decision are recorded in `00eca21c` and §9. The owner specifies this local branch wherever the common rules name `brain-refactor`. The approval scope is Steps 0–5. Steps 6a–9 require the reviewed Step 5 addendum. Implementation begins on a separate owner instruction. [AGENTS.md](../AGENTS.md) · [Common rules](architecture/brain-refactor-steps.md)

## 0. Revision changelog

| Review item | Change in Revision 3 |
| --- | --- |
| R1 | §§4.1–4.3, Steps 2 and 8, §7 and §8 preserve all 46 tenant writes and the whole-profile PUT. Channel defaults use the shared schema. |
| R2 | §3.2 defines signal producers, default short-word acceptance, veto timing and candidate expiry. Steps 4 and 6 specify paired clock tests. |
| R3 | §§3.1 and 3.3 and Steps 4–6 specify an on-demand read-only projection, zero shadow edits to the brain and a budgeted enforce touch list. |
| R4 | §3.4 uses same-turn side-effect, tool and heard evidence to deliver stored text once. Four traces specify the exact output. |
| R5 | §3.5 covers all eight runtime ask kinds, deterministic detectors, zero-extra fallbacks and clock tests. |
| R6 | §2, Step 1a and §8 specify media-only Twilio, Plivo and Telnyx, their missing termination owner and the credential decision. |
| R7 | The header and §6 limit readiness to Steps 0–5. The status board tracks each implementation step separately. |

## 1. Findings and evidence

**Confirmed.** Aaj actual turn owner STT mode ke saath badalta hai. Local path par Pipecat ka start strategy playback interrupt kar sakta hai aur brain independently decide karta hai kab buffered transcript dispatch karna hai. Flux adapter khud interruption broadcast karta hai. Sarvam realtime server-VAD ke proposals ko Pipecat ka external strategy accept karta hai. Natural-conversation ka planner alag hai, lekin uske backchannels, prefaces aur latency fillers usi output path par bajte hain. Sirf tenant thresholds badalne se yeh saare paths cover nahi honge.

**Confirmed in this checkout.** Ek in-memory probe mein Sarvam `vad.speech_start` ke baad SDK ki `_provider_speech_active=True` thi, app ki `_vad_open=False` thi aur ek valid-shaped final ke guard ka result `no_vad_speech` tha. Is mode mein pipeline local Silero banati hi nahi. Revision 2 ke playback probe mein native mode ne 320 nonzero bytes ring mein rakhe aur 0 forward kiye. Open local utterance wale manual control ne wahi 320 bytes forward kiye. Isliye server mode mein genuine input ke liye ek circular dependency hai. Exact-zero input is also skipped by the current realtime adapter and may send a keepalive. Verify that a native-mode fix delivers the silence cadence needed by server endpointing. Yeh adapter test hai. Customer call par iska incidence unknown hai.

**Confirmed in this checkout.** Dummy stream-start messages se real `build_media_serializer` call kiya. Twilio aur Plivo ke constructors mein default auto-hangup ko chahiye credentials factory pass nahi karti. Telnyx mein required `inbound_encoding` argument missing tha. Dono direction encodings aur dummy call-control ID dene par Telnyx auto-hangup ne missing API key report ki. Media-only constructor chala. Exotel aur Vaani bhi construct hue. Is difference ko channel coverage mein dikhana zaroori hai. Constructor success se bidirectional audio ya remote clear verify nahi hota.

**Confirmed validation limit.** Frozen background set mein 6 calls ke 20 clips hain. Ek confirmed background clip par historical baseline ne bot interrupt kiya. Genuine caller overlap ka confirmed denominator zero hai. Baaki labels se missed-interruption rate ya device performance nikalna galat hoga. Revision 1 aur Revision 2 dono mein yeh chaar files chali: `tests/unit/test_background_replay.py`, `tests/unit/test_barge_in_short_finals.py`, `tests/unit/test_playback_pause_transport.py`, `tests/unit/test_sarvam_realtime_echo_guard.py`. Revision 2 rerun: 95 passed, do warnings (deprecated TTS base aur pause-transport test mein unawaited coroutine). In checks mein private clip integrity, contextual short finals, local sender pause/resume aur manual realtime echo guard shamil the. Full suite, end-to-end STT aur device calls is run ka hissa nahi the. [Baseline](background_speech/BASELINE.md) · [Validation](background_speech/VALIDATION.md)

**Revision 2 baseline, local checks.** All four unchanged golden recorders passed in check-only mode on the reviewed revision: understanding 300 cases and re-ask 15, assembly 200 cases / 995,483 bytes, reply 134 / 1,168,110 bytes, dialog 232 / 7,607,579 bytes. Five additional checks passed: the docket-replay and still-playing-question cases in `test_demo_call_runtime_regressions.py`, and the open-turn, fused-notice and client-wire announcement cases in `test_brain_unheard_reply.py` (§3.4). These are current-code checks. The full two-phase run and candidate/shadow comparisons are implementation gates.

**Hypotheses to test.**

- Speakerphone ya route change par return delay/gain badalne se old echo lag, tail aur level baseline mislead kar sakte hain. Quiet near-end speech aur louder TV same mono track par level/word gates ko ulta decision de sakte hain.
- Warm-up/pre-roll, gated silence, STT flushes aur provider packet backlog ke clocks align na hon to first word miss ya audible stop late ho sakta hai. Packetized transport mein queued bytes aur ambience ki wajah se current pre-write echo reference actual sent waveform se alag ho sakta hai.
- Koi late final ya missing-final recovery purane reply ko poora re-speak kar sakti hai. Kitna audible duplication hota hai, iske liye delivery trace chahiye. Historical replay aur code path is possibility ko support karte hain, incidence measure nahi karte.

**Unknown.** Target calls ka actual provider/mode, remote module/version and clear effect, caller device/output route, hardware AEC/NR, far-end render position, original pre-gate audio for most calls, aur labeled short/double-talk/TV recall. Ek mixed mono recording mein foreground kaun hai kabhi indeterminate rahega. Missing confidence, speaker attribution, noise floor, lag aur playout proof ki sahi report “unknown” hai. Source defaults aur local test outcomes se deployment values abhi unknown rehti hain.

## 2. Current code, event and configuration map

### Media and playback paths

Session issue/lookup mein `shared/voice_sessions.py`, `backend/routers/voice_sessions.py` aur `shared/telephony_webhooks.py` hain. `voice_runtime/app.py::voice_session`, `telephony_session` aur `_run_call` session/bot tenant verify karte hain, per-call pipeline banate hain aur call end handle karte hain. Repository ka FreeSWITCH bridge `free_sweetch/voicebot.lua` specifically `uuid_audio_fork` ke saath mono 8k maangta hai. Factory mein alag `audio_stream` stereo handler bhi hai. Deployed module aur affected call ka path trace se verify karna hoga. [Runtime entry](../voice_runtime/app.py) · [Serializer factory](../voice_runtime/telephony.py)

| Actual path | Capture, buffering and clock | Output and interruption contract observed locally |
| --- | --- | --- |
| Browser | `src/services/voiceClient.ts` requests mono mic and `echoCancellation: true`, AudioWorklet/ScriptProcessor fallback, capture-rate conversion to 16 kHz, 512-sample/32 ms signed PCM chunks. Mute sends zeros. `RawPCMSerializer.deserialize` tracks monotonic receive time. Binary input carries no device route or capture timestamp. | `session_config` announces output Hz (default 24 kHz). `PcmPlaybackQueue` schedules Web Audio nodes at a rolling playhead, `stop()` clears them on interruption. Filler has owner tokens. Ordinary audio is untagged binary and the client reopens its stale-audio gate on reply events. `onended` is local, no inbound render acknowledgement consumed by the server. No explicit browser noise-suppression or isolation setting verified in this path. |
| FreeSWITCH `audio_stream` | `FreeSwitchAudioStreamSerializer.deserialize` selects first/read channel from stereo little-endian 8 kHz L16, exposes channel peaks. Write channel is available at ingress on this path, normally discarded. | Buffered 8 kHz mono JSON/base64 output, partial-packet flush, `killAudio` controlled by `freeswitch_send_kill_audio` (code default true). Local pending queue can be cleared even with remote kill disabled. |
| FreeSWITCH `audio_fork` | `FreeSwitchAudioForkSerializer.deserialize` accepts 8 kHz mono PCM. Byte count, monotonic inter-arrival and gap stats in `inbound_media_stats`. No separate handset reference track. | `serialize` clears pending PCM and emits `killAudio`. Local ramp/drain estimate `_RampedAudioMixin.playout_remaining_s` uses bytes and time. |
| Vaani | `VaaniFrameSerializer.deserialize` decodes base64 PCM16, validates stream SID, drops non-increasing media chunk numbers when present. Factory checks 8 kHz/mono. Binary input path also exists. | Buffered media messages with chunk index and wall-clock timestamp, `clear` for interruption, separate stop/transfer controls. No verified render cursor. |
| Twilio / Telnyx / Plivo / Exotel | `FillerSafeSerializer` delegates to pinned `pipecat/serializers/{twilio,telnyx,plivo,exotel}.py`. Code paths use respectively µ-law, PCMU/PCMA by direction, µ-law and PCM, normally 8 kHz. Track negotiated encoding separately in both directions. | Delegate interruption payloads are respectively `clear`, `clear`, `clearAudio`, `clear`. First three have the construction failures above. The application’s host-side hangup in `voice_runtime/app.py:_run_call` calls `hangup_channel_soon` only for a non-transferred FreeSWITCH call. Twilio, Plivo and Telnyx have no host-side leg termination here. They remain unqualified in Step 1a even after media-only construction succeeds. |

`_run_call` fixes STT input at 8 kHz phone / 16 kHz browser. TTS rate is separately read from `audio_settings`. Studio's telephony codec preference (default `mulaw`) does not describe the actual FreeSWITCH/Vaani L16 wire. Their ordinary output serializers accumulate frame bytes under an 8 kHz contract. Include a mismatched legacy output-rate fixture. Across transports there is no shared sample-time/clock-domain ID. `TranscriptSpeechTiming.speech_started` uses VAD timestamp minus start confirmation or wall time. `TurnLatencyTracker` uses monotonic marks. Flux maps provider word ends to sent-audio time. A media timeline needs independent observations of receipt time, estimated frame onset and far-end playback. [Browser client](../src/services/voiceClient.ts) · [Voice settings](../shared/bot_config.py) · [Speech timing](../voice_runtime/transcript_timing.py)

### Pipeline and competing control paths

Normal assembly in `voice_runtime/pipeline.py::build_voice_pipeline` is transport input → optional `CallerAudioGate` and speaker tap → local VAD/probes when applicable → STT → `UserTurnProcessor` → `ConversationBrain` → TTS → optional latency filler and `PlaybackDuck` → transport output → ordered observers/recording. Echo reference can attach inside output. `build_stt_service`, `build_user_turn_stop_strategies`, `build_tts_service` and `build_llm_provider` select actual paths. This is cascaded STT → application LLM → TTS. The inspected realtime speech services produce evidence/transcripts, with no demonstrated realtime speech-to-speech LLM generating its own bot reply. [Pipeline](../voice_runtime/pipeline.py) · [Provider registry](../shared/providers/factory.py)

| Mode | Start/interrupt today | End/dispatch today |
| --- | --- | --- |
| Local Silero + legacy Sarvam streaming (source default for Sarvam) | Local `ConfidenceTrackingSileroVADAnalyzer` → `WordConfirmedBargeInStrategy.process_frame`. Quiet bot opens on VAD. During output there are word-count finals, contextual short final plus recent VAD, stable interims where available, sustained VAD fallback/duck commit, bot-stopped-during-gated-speech, and a pure-VAD configuration. Transcript-required mode can disable short-final exception and ducking. Local-mode Sarvam provider VAD signals are disabled. | `EndpointedSarvamSTTService.process_frame` flushes at VAD stop, periodically flushes during overlap (~0.7 s), marks mid-utterance finals, retries missing final once (~0.65 s then another wait), buffers pre-connect audio up to 6 s. A flush can produce a final before turn end. STT precedes the turn processor so stop reaches the adapter. |
| Local Silero + Sarvam realtime `manual` (opt-in, supported model) | Same local strategy. Adapter keeps utterance open/reopens on stop, guards zero/overlap audio, retains a 0.4 s pre-VAD ring, uses sender-side text matching and pending-final window. Partials are useful for activity but specifically excluded from the brain's interim-agreement reference. | Manual `speech_end` + finalized text, then local stop/brain rules. `RealtimeSarvamSTTService._transcript_drop_reason` can drop repeated bot wording during the echo window. `SpokenTextReference` is fed by streaming TTS submission and does not establish which words played. |
| Deepgram Flux | `EchoDeepgramFluxSTTService._handle_start_of_turn` / `_maybe_confirm_barge_in` broadcast actual start and interruption themselves. Audible bot gates on transcript word count at Start/Update/Eager/End, zero bypasses. Bot stops with held speech → start without explicit interrupt. No local Silero or local word strategy. | `TurnInfo` updates give interims, eager EOT starts speculation, resumed discards it, pinned SDK finalizes on EndOfTurn and proposes stop. External strategy consumes it. App `authoritative_eot` normally schedules immediate dispatch on accepted final, with overlap/identifier exceptions. |
| Sarvam realtime `vad` | Pinned `SarvamRealtimeSTTService._handle_speech_start` broadcasts `ProposedUserStartedSpeakingFrame`. `ExternalUserTurnStrategies()` resolves proposals with interruptions enabled. The local strategy is bypassed. Subclass still guards audio/transcripts using local VAD state (probe above). | SDK proposes stop and emits partial/final messages separately. External stop tracks transcript and interim state. The brain's provider-final branch can dispatch independently of that stop. Verify stop-before-final, final-before-stop and no-final explicitly. |
| Other configured STT (e.g. Whisper/OpenAI, AssemblyAI, mock) | `EchoSTTService` wraps Pipecat `SegmentedSTTService`. Normal host uses local VAD/start strategy. WAV segments are decoded for the configured transcriber. Finals provide only adapter-supplied optional quality fields. | Local stop strategy, usually no true partials and no Sarvam-specific final wait. Exercise late segment returns through real frame handlers. |

**Where delay is already accounted for.** `build_user_turn_stop_strategies` deducts VAD silence from the local total pause using `max(0.2, user_speech_timeout - stop_secs)` seconds. The Sarvam final safety wait runs alongside that timer, with P99 minus VAD silence and a bounded retry adjustment. Smart Turn v3.2 and the timeout race to close. `ConversationBrain._settle_transcription` can shortcut on lexical completeness, `_smart_turn_short_circuit` uses current-episode final and probability, and `_settled_grace` can add debounce for a fresh final. Identifier capture has its own pause/validity rule. `UserTurnProcessor` also has a 5 s inactive-turn fallback (when an open user turn has no user-speaking flag). Flux normally skips the ordinary brain debounce. Pipecat's external stop strategy defaults to a 0.5 s periodic check, relevant when transcript and stop arrive out of order. Measure gate hangover, provider detection/final return, model inference, app waits and first queued/rendered audio separately. For example, with the v1 telephony defaults of 0.2 s VAD stop and a 0.7 s total pause, the local fallback timer waits another 0.5 s after VAD stop. A fresh final can still add 0.12 s of brain debounce on that path. The Smart Turn and lexical paths can finish earlier. Measure end-to-end latency separately. [Local stop](../voice_runtime/turn_stop.py) · [Smart Turn](../voice_runtime/smart_turn.py) · [Lexical completeness](../voice_runtime/endpointing.py) · [Identifier handling](../voice_runtime/identifier_capture.py)

**Input evidence.** `CallerAudioGate._process_audio` tracks a floor, applies level, persistence, hangover and echo-window checks, substitutes zeros, then releases marked pre-roll when opening. Pre-roll has already consumed time downstream as silence. `speech_snapshot` uses a fallback floor before a measured one is available. `EchoReference.decide` uses normalized correlation, learned lag and relative level, with off/shadow/enforce modes. The default is off. In enforce mode, correlated audio is treated as below threshold. Whether the gate substitutes silence also depends on its current state and hangover. `CallerLevelBaseline` learns relative levels from accepted/trusted segments. `SpeakerConsistency.score` optionally computes GE2E evidence on accepted audio off-thread. The brain records attribution. A mismatch does not establish a second simultaneous voice. ONNX and mel-filter assets exist locally. No wired server adaptive acoustic echo canceller, source separation or continuous diarization found. `segment_quality`, `assess_transcript`, `_apply_caller_level` and announcements filter input again after STT. Seeing valid words at STT is independent of whether the brain should accept them. [Gate](../voice_runtime/audio_gate.py) · [Echo reference](../voice_runtime/echo_reference.py) · [Speaker evidence](../voice_runtime/speaker_consistency.py) · [Transcript gate](../voice_runtime/transcript_gate.py)

**Output producers and cancellation.** `SpeechNaturalnessPlanner.plan_turn/plan_segment/plan_backchannel` shares per-call state with brain and TTS. The brain's `_backchannel_monitor`, greetings, silence/hold ladder, missing-final recovery, prefaces, early acknowledgements, `LatencyFillerProcessor` and ambience have independent timing or output paths. The source defaults allow a backchannel after 4 s of caller speech with an 8 s minimum gap and a four-per-call cap. The initial latency-filler deadline is 1500 ms and the two longer-wait cues use 3500/5000 ms. Adaptive cue timing is opt-in. Eligibility, criticality, provider readiness, tenant and bot values can change which cue actually plays. Fillers have ownership and cut/clear semantics. TTS uses `VoiceSentenceAggregator`, `StreamingTTSRouter` for mapped Sarvam/ElevenLabs/Deepgram models, `EchoTTSService` for segmented fallback. Provider factory also registers OpenAI/Azure/Google TTS and OpenAI/Anthropic/Google LLM. Preserve model selection, pacing, critical-content suppression and workflow delivery. [Planner](../shared/orchestration/naturalness.py) · [Filler](../voice_runtime/latency_filler.py) · [Sender](../voice_runtime/filler_transport.py)

`ConversationBrain.process_frame` handles both `UserStartedSpeakingFrame` and `InterruptionFrame`. Its `_on_user_started_speaking` handler time-deduplicates complementary frame types and cancels generation. Physical VAD resume, late-final merge, superseding a queued unheard answer, new turns, closing acknowledgements, no-response end, presence handling and teardown can also invalidate work. `_close_answering_machine`, `_begin_hangup` and `_begin_do_not_call` explicitly push interruptions. Provider stop, disconnect, max duration, transfer and worker cancellation are lifecycle controls. Keep terminal control priority and delivery-once semantics. `_cancel_generation` cancels running tasks and speculation. `StreamingTTSRouter.on_audio_context_interrupted` removes contexts/subgenerations, cancels watchdog/pending work, asks provider to cancel and accounts usage. `_dispatch_event` drops stale contexts. `PlaybackDuck` buffers/pause-controls local sender, can drop oldest held bytes at its cap, and discards on committed interruption. The custom media sender already clears resampler tail and partial PCM on interruption and cancels the parked audio task before unpausing. Remote packets may already be playing. [Brain](../voice_runtime/brain.py) · [TTS router](../voice_runtime/tts_router.py) · [Duck](../voice_runtime/playback_duck.py)

**Recovery today.** The brain already has separate paths for rejected language, wait requests, silence, pending-question re-asks and lost STT finals. The latter has a two-attempt counter which accepted speech can reset. No shared persistent acoustic-cause classifier, cross-category cooldown and lifetime guidance budget was found on the normal path. Preserve the reason for each recovery so a provider failure cannot become a volume warning.

**Heard history and external actions.** `ClosingPlaybackObserver` acknowledges ordered greeting/closing fences after output. `_note_reply_playback_pause` and reply TTS markers estimate heard questions. `_record_bot_text` writes generated text to policy, identity, LLM history, recorder and client. Optional `PlayoutLedger.for_turn` matches text/prefix to contexts for persisted bot rows only. Markers can be missing on REST and mid-sentence. `_maybe_resume_interrupted_reply` re-speaks saved whole text, including from `_resume_missing_stt_final` under certain conditions. `OpenTurn.workflow_side_effects` guards some rewinds. `ToolExecutor.execute` checks Redis by session/connection/arguments and stores successful results after execution. There is a race between lookup and write, and a canceled task cannot prove that an external action failed. [Playback fences](../voice_runtime/closing.py) · [Ledger](../voice_runtime/transcript_playout.py) · [Tool executor](../shared/orchestration/tool_executor.py)

**Config and observability.** `TenantSetting.turn_detection` is nullable JSON. `shared/turn_detection.py` defines 46 v1 fields, bounds and three modes. `shared/bot_config.py::resolve_bot_config` resolves/caches both transport maps and merges naturalness platform → tenant → bot. Hot lookup uses bot ID plus published/draft selector, also writes a tenant/bot key. Host verifies tenant against session. New snapshots prefer tenant values. Old snapshots/direct callers use STT settings fallback in `resolve_turn_detection/resolve_noise_gate`. Tenant-admin GET/PUT in `backend/routers/tenants.py` validates, audits and invalidates snapshots on PUT. Studio `TurnDetectionTab.tsx`, `turnDetectionTransfer.ts`, `VoiceTab.tsx` and `NaturalConversationTab.tsx` expose distinct controls. `resolve_silence_policy` uses equality to the schema default for legacy hold-grace inheritance, so provenance matters. [Schema](../shared/turn_detection.py) · [Tenant API](../backend/routers/tenants.py) · [Studio](../src/pages/tenant/studio/TurnDetectionTab.tsx)

`SessionRecorder` stores voice events and transcripts in Mongo and call/usage summaries in the control plane. `AlignedRecordingProcessor` and `AlignedStereoRecorder` align caller samples with bot wire output or transport fallback, handle flushes and gate pre-roll. `TurnLatencyTracker.structured`, `VADConfidenceProbe`, `barge_in_confirmed`, `stt_segment_rejected`, `echo_reference_burst` and media-gap stats are starting evidence. Local logs are under `storage/logs/` and `.devrun/logs/`, recordings under `storage/recordings/`. Post-gate silence cannot recover the original quiet voice. `tests/background_replay.py` and `scripts/validate_background_replay.py` replay recorded events/features. `scripts/replay_turn_detection.py` runs WAVs through gate/Silero and pause arithmetic. Neither exercises a full device call. [Recording](../voice_runtime/recording.py) · [Metrics](../voice_runtime/turn_metrics.py) · [Replay workflow](background_speech/WORKFLOW.md)

**Versions inspected.** `requirements.txt` pins direct dependencies including Pipecat 1.13.0 (bundled Silero v6.2 and Smart Turn v3.2), sarvamai 0.1.35, NumPy 2.5.3, SciPy 1.18.1, OpenAI 3.22.1, LangGraph 1.2.12 and FastAPI 0.142.2. Local distributions match those pins. ONNX Runtime 1.24.4, soxr 1.0.0 and websockets 16.1.1 are local transitive resolutions. Python has direct pins rather than a complete transitive lock. SDK behavior above was read in `env/lib/python3.14/site-packages/pipecat/{turns,services,serializers}/`. Frontend pnpm lock v9 resolves React/DOM 19.3.0, Router 7.18.4, Vite 8.3.2, TypeScript 7.0.2 and Vitest 5.0.3. [Python pins](../requirements.txt) · [Frontend lock](../pnpm-lock.yaml)

## 3. Proposed architecture and ownership

### 3.1 Processor boundary, context and single decision owner

In `voice_runtime/pipeline.py:build_voice_pipeline`, keep transport input → optional input tap/gate → applicable local VAD/probes → STT. Physical VAD must reach STT before turn arbitration. Legacy keeps its existing `UserTurnProcessor` → `ConversationBrain` → TTS → existing cue/duck/sender/observers. Shadow adds a bounded passive observation feed at the STT/turn seam and copies pre-gate samples, provider events before direct broadcasts, and post-output observations where available. Only legacy emits effects. Enforce replaces the effectful `UserTurnProcessor` at that seam for the selected mode. At adapter source, replace Flux broadcasts, Sarvam external proposals' automatic acceptance, and local/Pipecat timers with inputs into the same call-scoped controller. A downstream tap cannot undo an upstream interrupt.

| Decision | Controller input | Decision and effect |
| --- | --- | --- |
| A. Usable audio | Original sample span, rate, discontinuities, gate/floor provenance, speech and STT evidence with optional independent near-end component | Capture immediately, label usable/uncertain/non-speech. Retain the first word while evaluating. |
| B. End of thought | Episode silence, revisions, provider stop/final or Smart Turn, current ask/field and trusted within-thought cadence | Listen, wait to §3.5 deadline or grant one business dispatch and response. A partial/flush final can update text before commit. |
| C. Directed interruption | Audible generation/queued-only status, current caller episode, delivered ask/assertion, qualified negative and positive evidence | Continue, provisionally park supported unsent output, accept and stop generation, or resume exactly once under §3.4. |
| D. Need for guidance | Distinct eligible understanding failures, actual delivery of prior repair, provider health and an available repair slot | Suppress, defer, cancel or grant one recovery prompt under §5. The brain supplies approved language and business content. |

**Frame contract.** Consume or observe `InputAudioRawFrame` spans via the upstream tap, `VADUserStartedSpeakingFrame`/`VADUserStoppedSpeakingFrame`, `InterimTranscriptionFrame`/`TranscriptionFrame`, external `ProposedUserStartedSpeakingFrame`/`ProposedUserStoppedSpeakingFrame`, Flux eager/resumed and end/word events, `STTFinalMissingFrame`, `BotStartedSpeakingFrame`/`BotStoppedSpeakingFrame`, played/marker/interrupt events and terminal lifecycle frames. Keep source/direction, epoch, span and monotonic receipt time. A read-only observation tap provides alignment evidence where these frames do not carry a capture timestamp. Preserve original transport and STT control frames where their consumers need them. Deliver each final and UI partial once, associate with its input episode even after output cancels. In enforce, mirror the pinned start order: broadcast `UserStartedSpeakingFrame` upstream/downstream when enabled, then broadcast the interruption once when authorized; a stop broadcasts `UserStoppedSpeakingFrame` when enabled. Preserve the SDK callback and idle-tracking order. A provider start received when output has already drained must not clear a later generation. Supply single-use grants for dispatch, speaking, park/resume and repair via a call-local port. Feed acknowledgments and actuator failures back as observations. Never feed an emitted frame back as a new candidate. Open listening during bot speech. Queued but inaudible output can be superseded without inventing heard text. Terminal disconnect/DNC/transfer invalidates pending grants immediately, using the existing close/drain order.

**Read-only context.** In Step 4 add the proposed `voice_runtime/turn_context.py:BrainTurnContext.snapshot` beside the brain in `build_voice_pipeline`. Read existing state on demand in the event-loop callback, as the assembly already does with `short_final_context=brain._short_barge_in_context`. Return a frozen value containing the current `PendingAsk`/options, presented ask or evidenced correction target, reply marker/heard status, identifier/hold/closing flags, current turn and its side-effect evidence. Join controller-owned generation/stream IDs from the observation feed. Missing or stale fields stay unknown. The adapter neither mutates the brain nor requires it to publish anything. Step 4 changes **zero lines** of `voice_runtime/brain.py`. The brain supplies business meaning, workflow, tools, greeting and wording. `shared/orchestration/naturalness.py:SpeechNaturalnessPlanner` retains cue selection and pacing. `shared/orchestration/delivery.py:delivery_instructions` supplies style. Only an approved enforce mode needs output grants.

Keep new code outside the brain. The measured file and existing ratchet both have 11,772 lines and 267 methods. The ceilings for `_handle_turn` and `process_frame` are 776 and 79 lines respectively. Net line and method growth available at this revision is zero. Keep `tests/unit/test_core_ratchet.py` green, including size ceilings for tracked files, brain method count, `_handle_turn` and `process_frame` lengths, no new language/tenant literals in core, and no `shared` → runtime/backend or runtime → backend imports. Keep phrase/intent lexicons in appropriate language resources. Reuse/extract existing seams without raising `core_ratchet_baseline.json` or editing tests to obtain parity. Distinguish a shadow decision record from an effect by construction: it has no sender, cancellation handle, business port or DB writer.

### 3.2 Per-mode interruption decision contract

`L` is the effect-free legacy decision at the current event and monotonic time, with the same tenant settings, timers and events. It includes the original accept, park, hold, continue or listen outcome. A healthy default call can use the short-word rule below with echo reference, speaker evidence and background guard all off. A candidate keeps its input episode separate from the output generation it targets.

**Invariant.** Absence of evidence yields the legacy outcome at the legacy time. Only positive measured evidence may veto a legacy action. No single signal decides: voice activity, a nonempty transcript, loudness, a keyword, a voice change or text similarity with the bot's output can each contribute, and none of them alone adds an acceptance or a veto.

| Evidence term | Producer and decision rule | Unit | Available modes | At default settings | When unavailable |
| --- | --- | --- | --- | --- | --- |
| Attributable / caller-linked speech activity | Proposed pure `episode_span` joins the current call, stream epoch and episode to **any one** of a gate-open interval from `CallerAudioGate._process_audio`/`speech_snapshot`, local VAD start/stop frames, or a provider speech span. Flux emits turn lifecycle evidence through `EchoDeepgramFluxSTTService._handle_start_of_turn`/`_handle_end_of_turn`. Native Sarvam uses the SDK speech-start/end handlers after the native repair in Step 6c. Local short finals retain `WordConfirmedBargeInStrategy._short_final_reason`'s active/recent VAD window (2 s after stop). For provider finals use an open or just-ended matched provider episode, with the same 2 s post-stop lookback for S. | Episode ID, start/end ms, source, optional input sample offsets | Local Sarvam/manual/segmented have local VAD when wired. Flux/native Sarvam have provider spans. All can use a wired gate. | Local VAD or provider span suffices. Attribution here ties sound to an episode, without claiming speaker identity. | Unknown if spans cannot be joined. Preserve input and L. |
| Word class / corroborated directed short speech | Read `ConversationBrain._short_barge_in_context(text)` for `attention` or `answer`. Proposed pure `short_word_decision` joins that class to the above span and current audible target. It additionally recognizes bare negation of a still-current, marked-as-presented structured readback (§3.1). No current marked readback means no correction exception. | Word class, target generation, episode ID | All five | Available from brain context plus one speech source. Heard markers retain their existing meaning. | Unknown class or stale target gives L. |
| Independent ingress speech evidence | Proposed pure `ingress_overlap` intersects pre-STT gate-open or local VAD spans with the candidate's input range. `CallerAudioGate.speech_snapshot` and `last_speech_at` distinguish active/finished gate segments. A provider span alone can still satisfy S. | Overlap ms, source, optional samples | All with a wired gate, local modes also have VAD | Conditional on the gate actually opening or VAD reporting a span. Optional for S. | Unknown. Neither a zero PCM substitute nor an absent gate establishes silence. |
| Measured non-echo near-end activity | Proposed pure `near_end_residual` compares residual speech energy to a **measured** local floor after fitting gain to a verified time-aligned sent reference. Require stable lag, independent speech activity in the same residual span and the calibrated channel envelope. `EchoReference.decide` provides correlation, lag and relative levels. `CallerAudioGate.stats` distinguishes an established floor from the snapshot fallback. | Residual dB above measured floor, interval and lag ms, or unknown | Only channels with validated aligned PCM and calibration | Unknown with echo reference off. Optional for S. | Unknown on drift, missing reference/floor, uncalibrated channel or worker deadline. |
| Qualified positive veto V | Proposed pure `positive_veto` consumes an already returned channel-calibrated result for the **same** samples, target generation and epoch. Echo-only needs plausible, stable aligned return plus residual inside the measured echo-only envelope across that span. Mixed/near-end residual prevents this veto. Background-only needs an independently validated background source plus span alignment and no measured near-end contribution. No such TV classifier is established here. | Echo-only / background-only / no positive veto, span and completion time | Any mode with the specific calibrated evidence | Acoustic/source veto unavailable by default. A replay label is ground truth only. | Unknown or late means no veto. A text match, keyword, confidence, level or speaker mismatch cannot substitute. |
| Credible caller sample | Proposed pure `last_caller_sample` selects the last time-indexed ingress sample covered by a current episode span with no positive veto, excluding gaps, synthesized zeros, reference-only and stale spans. A provider-only span without sample alignment supplies a timestamped boundary with its clock provenance. | Sample offset and Hz, or boundary ms with provenance | All, subject to input timeline | Sample when alignment exists, otherwise the existing mode's speech boundary | Sample position unknown. Use the legacy endpoint clock without adding sample-based patience. |
| Trusted cadence | Proposed pure `within_thought_pause_ms` takes the median of at most the last three observed gaps between speech spans later accepted as **one** caller turn. Use same call/epoch, no veto, provider outage, gap or intervening bot audio. Require two qualifying observations. | ms per call | All with trustworthy timestamps on both boundaries | Unknown on a fresh call, learned only from qualifying completed turns | Zero added patience. No identity enrollment or estimated volume is needed. |

**Default short rule S.** Accept a final when the brain classifies it as an answer or attention request (or the defined readback correction), speech activity belongs to that episode, the addressed output is still audible, and no positive veto covers it. This is at least as permissive as the default local short-final rule. One gate-open, local VAD **or** provider span qualifies activity. A separate residual, speaker match, second transcript or level cutoff is optional. Preserve the explicit transcript-only floor as an opt-in under legacy; keep incompatible profiles in shadow pending an explicit migration. A directed `rukiye`/`stop`/`wait` can claim the floor without a pending ask. Bare `nahi` answers a presented binary/compatible hub ask or corrects a presented structured fact, with no automatic inversion of a stored value. Contextual `haan` answers the presented ask. During an explanation an acknowledgment alone leaves playback running under S. Preserve genuine caller repeats and handoffs. First enforcement adds zero confirmation turns.

**Rule S as amended by the owner, 2026-12-07.** A lone contact check never stops the bot: "hello", "suniye" or "hello ji", in any spelling, including over the greeting and over a question with options. The bot finishes, and the check is not taken as an answer. A directed stop or wait, such as `rukiye`, `ruko`, `stop`, `wait` or `bas` in their spellings, still claims the floor without a pending ask. `haan`, `nahi` and other short answers stop the bot only when they answer the ask being presented at that moment. Evidence: on DEMO, legacy held a lone "Hello" during a choice question, the caller then answered it, and the unamended rule would have cut about 2.7 s of the question. This amendment applies to the candidate, which means to shadow and to every enforce mode. Legacy behavior is unchanged.

**Maximum candidate ms bounds the lifetime of a v2-only S candidate and of a provisional park. A legacy accept is never deferred, and any veto computation still pending at that instant counts as unavailable.** Evaluate L on every event/timer tick at its original time. Apply only an already available positive V, otherwise enact an L accept immediately. A result arriving later cannot undo the stop. When L has not accepted, evaluate S as soon as its inputs arrive. Capture original bytes and offsets from first acoustic onset, including pre-roll/preconnect and the head of segmented audio. Begin a v2-only lexical wait on its first relevant word-class observation. Time a provisional park from the instant it holds unsent output. If both exist, use the earlier expiry. Neither timer slides with noise or duplicate updates.

| Actual STT path | Input and acceptance beyond L | Veto and expiry outcome | Maximum candidate ms, trial |
| --- | --- | --- | ---: |
| Local Silero + legacy Sarvam | Local gate/VAD span plus context and a matched flush/final can satisfy S immediately, including a recent stopped span. A mid-utterance flush does not commit EOT. | Timely V only. On expiry retire the tentative wait, follow L and retain original audio/final association for retry. | 1200 |
| Local Silero + Sarvam realtime manual | Local span plus matched manual final can satisfy S. Keep partials as activity and retain owed-final association after stop. | Timely V only. A bot-text match cannot suppress a genuine correction. On expiry follow L and preserve late-final handling. | 500 |
| Sarvam realtime native `vad` | After the native repair in Step 6c, a matched provider speech span and final plus brain context satisfy S. It needs no local Silero. A manual fallback uses the actual manual row. | Timely V only. On expiry follow L and reconcile stop/final order. | 600 |
| Deepgram Flux | A single EndOfTurn final `rukiye`, `stop` or `wait` with a matched StartOfTurn speech span, current audible bot and brain `attention` qualifies immediately. The default needs no local VAD, word timestamps or extra Update. Two distinct consecutive Updates with the same directed word may qualify earlier on that span. A matched gate-open span also works if provider start is unavailable. Use the same context rule for `nahi`/`haan`. | A timely positive echo veto on the same span prevents the cut. A lone keyword with no speech span or an eager prediction alone gives L. On expiry follow L with no dangling park. | 400 |
| Segmented STT | Local VAD/gate span plus the matched batch final and brain context satisfy S. Retain the full segment during batch processing. | Timely V only. On expiry follow L and retain the request/episode for a late result. | 1200 |

A provisional pause requires a resumable local cursor. At expiry end the provisional state exactly once. Release only same-generation unsent bytes under the quiet-floor checks in §3.4. If a caller/newer turn/terminal state prevents safe release, invalidate the park, record the delivery gap and leave the floor with its current owner. Never turn expiry or missing STT into proof of a false interruption. A newly arrived valid final can be evaluated synchronously for its still-current episode and audible target without rearming an expired park. After playback drains, it is listening input. Each sample goes to a given STT stream at most once.

**Clock fixtures.** For each mode arrange an L accept at time t and finish the optional veto job at t+1 ms. Assert one stop at t, zero later corrections and retained caller onset. Compare with a positive V already available at t for exactly the same span. Run the single-final Flux `rukiye` pair with ordinary default inputs (one accept) and with a measured positive echo veto (zero accepts). Test the cap boundary, long STT wait, unmatched span, explanation acknowledgment, no optional signals and mixed echo/caller audio. Measure the trial caps before any per-mode enforcement.

**Echo and source limitations.** Capture the outgoing reference after actual channel conversion/packetization/mix where observable, including cues, with generation, sequence, write result and clock. Browser capture requests AEC; actual track settings, device processing and route may be unknown. Existing `EchoReference` correlates audio. It does not adaptively cancel it. For any later server AEC experiment use verified FreeSWITCH stereo read/write or a verified post-conversion send reference, resample to one PCM clock, estimate variable lag/drift, invalidate alignment after clear/route/gap, freeze adaptation in double talk and bypass on missing reference. Mono fork has only a local send proxy. Nonlinear handset processing and remote queue variation limit cancellation. Compare raw near-end preservation and CPU before considering a dependency. On enforcement profiles, classify the original input before irreversible gate/STT text suppression. A v2 echo-only veto applies just to the qualified span. Retain mixed audio and submit genuine overlap once, including any buffered onset, even if the old guard would have zeroed it. Use the same source uncertainty when listening as when speaking. Preserve genuine repeats and handoffs, including a quiet participant behind a louder voice. No first-voice/loudest lock and no inferred Bluetooth/speakerphone flag.

### 3.3 Decision-site inventory and regression pins

This is an inventory of current decisions and proposed enforce dispositions. Every brain row is observational in Step 4. “Moved” describes authority after an approved mode cutover, and does not authorize editing every listed method. Step 5 must map each necessary grant check to an exact site and a budget-neutral change before 6a. Each comma-separated symbol is a method of the indicated class unless qualified. `brain` means `voice_runtime/brain.py:ConversationBrain`. `SDK` means `env/lib/python3.14/site-packages/pipecat/`. Test basenames in this table live under `tests/unit/` unless another path is given. **Moved** transfers effect authority to the controller on an opted-in mode. **Evidence** retains computation/observations without a second grant. **Unchanged** retains business meaning, provider protocol or actuator behavior under a grant. Listed suites are existing regression anchors. The proposed matched-pair harness in §6 must pin transitions the existing suites exercise only in isolation.

| File and decision site | Decision category today | Enforced disposition | Test pin / required addition |
| --- | --- | --- | --- |
| `voice_runtime/pipeline.py:build_voice_pipeline`, `build_user_turn_stop_strategies` | Choose pure VAD vs word arbiter, map local stop/smart timeout or external strategies, duck and brain context callbacks | Moved for floor ownership. Unchanged for topology, STT flush order and provider choice | `test_voice_pipeline_stt_config.py`, `test_barge_in.py` + proposed per-mode assembly/actuator-count test |
| `SDK turns/user_turn_processor.py:UserTurnProcessor._on_user_turn_started`, `_on_user_turn_stopped`, `_on_user_turn_stop_timeout` and `SDK turns/user_turn_controller.py:UserTurnController._user_turn_stop_timeout_task_handler` | Emit actual lifecycle/interrupt frames and inactive-turn fallback | Moved. Preserve directions, pairing, inactivity semantics and notification count | `test_brain_turn_dedup.py` + proposed pinned-SDK timeout and duplicate-order tests |
| `SDK turns/user_start/external_user_turn_start_strategy.py:ExternalUserTurnStartStrategy.process_frame`, `SDK turns/user_stop/external_user_turn_stop_strategy.py:ExternalUserTurnStopStrategy.process_frame` | Convert external proposals to actual turns | Evidence on enforce, legacy unchanged | `test_deepgram_flux_stt.py`, `test_sarvam_realtime_stt.py` + native stop/final order tests |
| `voice_runtime/audio_gate.py:CallerAudioGate._process_audio`, `speech_snapshot`, `voice_runtime/echo_reference.py:EchoReference.decide`, `voice_runtime/speaker_consistency.py:SpeakerConsistency.score` | Silence substitution, onset, return evidence, attribution | Evidence from original+processed taps. Keep protocol behavior in legacy. Source calibration before any new suppression | `test_caller_audio_gate.py`, `test_echo_reference.py`, `test_speaker_consistency.py` + paired double talk |
| `voice_runtime/barge_in.py:WordConfirmedBargeInStrategy.process_frame`, `_interim_confirms`, `_short_final_reason`, `_sustain_window`, `_sustained` | Quiet start, final word floor, stable interim, short contextual final, sustained clock, gated speech at bot stop | Moved for start/confirm, evidence for these individual arbiters | `test_barge_in.py`, `test_barge_in_short_finals.py`, `test_barge_in_interims.py`, `test_barge_in_hybrid.py` |
| Same class `_startup_hold`, `_background_suspect`, `_background_suspect_live_for_pause`, `_begin_provisional`, `_end_provisional`, `_confirm` | Startup protection, background shadow/enforce incl. recheck, provisional pause/commit/resume and emission | Evidence for guards, moved for provisional/commit actuators | `test_barge_in_background.py`, `test_barge_in_hybrid.py`, `test_playback_duck.py` |
| `voice_runtime/sarvam_stt.py:EndpointedSarvamSTTService.process_frame`, `run_stt`, `_barge_in_flush_loop`, `_missing_final_retry`, `push_frame` | Send held onset, flush during speech/at stop, mark mid-utterance finals, retry then missing-final signal | Unchanged for provider I/O and retry. Evidence for floor and repair, never an independent replay grant | `test_sarvam_first_turn_handshake.py`, `test_demo_call_runtime_regressions.py` + overlap flush / late final pairs |
| `voice_runtime/sarvam_realtime_stt.py:RealtimeSarvamSTTService.run_stt`, `process_frame`, `_open_utterance`, `_handle_message`, `_transcript_drop_reason`, `push_frame`, `_reconnect_websocket` and `SDK services/sarvam/stt.py:SarvamRealtimeSTTService._handle_speech_start`, `_handle_speech_end`, `_handle_final_transcript` | Authorize audio/partials/finals, track manual/native boundary, propose start/end | Unchanged manual protocol. The native protocol is repaired in Step 6c. Evidence for floor and matching returned text. Moved for native proposal acceptance | `test_sarvam_realtime_stt.py`, `test_sarvam_realtime_echo_guard.py` + native/manual paired socket fixture |
| `voice_runtime/deepgram_stt.py:EchoDeepgramFluxSTTService._handle_start_of_turn`, `_maybe_confirm_barge_in`, `_handle_update`, `_handle_eager_end_of_turn`, `_handle_turn_resumed`, `_handle_end_of_turn`, `process_frame` | Direct start/interrupt, word gate at four event sites, eager speculate/resume, release held start on bot stop, final/proposed stop | Moved for actual starts/stops/interrupts. Evidence for transcript updates, eager/resumed and word timings | `test_deepgram_flux_stt.py` + one-event, two-update and final-only short word with real pipeline |
| `voice_runtime/services.py:EchoSTTService.run_stt`, `voice_runtime/turn_stop.py:FinalBoundedTurnStopStrategy._maybe_trigger_user_turn_stopped`, `voice_runtime/smart_turn.py:EndpointReportingSmartTurnStrategy._handle_prediction_result`, `trigger_user_turn_stopped` | Produce segment, arbitrate timeout/final, alternate model completion | Batch transcribe unchanged. Stop and model verdict become evidence for one endpoint | `test_turn_endpointing.py`, `test_smart_turn_short_circuit.py` + delayed segment/reorder tests |
| brain `process_frame`, `_on_vad_speech_started`, `_on_vad_speech_stopped`, `_on_physical_speech_resumed`, `_on_user_stopped_speaking`, `_on_bot_started_speaking`, `_on_bot_stopped_speaking` | Physical/turn/bot status, pending timers, resuming or superseding | Evidence for physical and playback clocks. Moved for stop/dispatch/resume | `test_brain_turn_taking.py`, `test_brain_turn_dedup.py`, `test_brain_late_merge_race.py` |
| brain `_on_user_started_speaking`, `_claim_open_turn`, `_rollback_open_turn`, `_supersede_unheard_reply`, `_cancel_generation` | Start/interrupt pair dedup, rewind/merge, undo unheard reply, protect workflow effects | Moved for accepting/canceling once. Unchanged for safe business merge/checkpoint and side-effect fence | `test_brain_late_merge_race.py`, `test_brain_unheard_reply.py`, `test_workflow_checkpoint_reconnect.py` |
| `voice_runtime/announcements.py:strip_recording_announcement`, `voice_runtime/transcript_gate.py:assess_transcript`, `voice_runtime/barge_in.py:_non_substantive_transcript` | Remove known notice spans, assess usable text, withhold non-substantive interims/finals | Evidence. Preserve residual caller text and the existing locale/word resources | `test_transcript_gate.py`, `test_brain_unheard_reply.py`, `test_barge_in_background.py` |
| brain `_on_interim_transcription`, `_on_stt_eager_end_of_turn`, `_on_transcription`, `_settle_transcription`, `_reject_segment`, `_apply_caller_level`, `_drop_stale_held_short_text`, `_reclaim_held_for_confirmed_barge_in`, `_held_continuation_watch`, `_short_barge_in_context` | Filter/hold fragments, short-answer context, supersede or merge valid trailing text, lexical/provider final dispatch | Evidence for C/B and classified fragments. Moved for floor commitment, unchanged routing on accepted input | `test_transcript_gate.py`, `test_confirmed_barge_in_trailing_final.py`, `test_barge_in_short_finals.py`, `test_filler_only_held_text.py` |
| brain `_smart_turn_short_circuit`, `_settled_grace`, `_schedule_finalize`, `_finalize_after_grace`, `_consume_pending_turn` and `voice_runtime/identifier_capture.py:IdentifierCapture.hold_delay` | Smart/lexical dispatch, fresh-final debounce, digit collection, final grace timer | Evidence for deadlines, moved for one commit. Unchanged identifier matcher/overflow and suffix protection | `test_smart_turn_short_circuit.py`, `test_turn_endpointing.py`, `test_identifier_hold_runtime.py`, `tests/golden/assembly/test_replay.py` |
| brain `_on_pipeline_start`, `_open_session`, `speak_greeting`, `_say_opening_greeting`, `_answer_pickup_hello`, `_on_greeting_played` | Greeting/attention start, coalescing and presented opening ask | Content/eligibility unchanged, moved for output grant, evidence from marker | `test_brain_call_session.py`, `test_brain_unheard_reply.py` + pre-audio onset |
| brain `_backchannel_monitor`, `_play_backchannel`, `_arm_latency_filler`, `_cancel_latency_filler`, `_speak_transient`, `_speak_preface`, `voice_runtime/latency_filler.py:LatencyFillerProcessor.arm`, `_run`, `_cut`, `voice_runtime/ambience.py:AmbienceMixer.arm`, `stop` | Backchannel while caller talks, staged cue/ack, filler expiry/cut, ambience | Cue selection/pacing unchanged. Moved for permission and cancellation of each output lane | `test_naturalness_runtime.py`, `test_latency_filler.py`, `test_filler_interruption_pipeline.py`, `test_background_ambience.py` |
| `voice_runtime/silence_policy.py:SilencePolicy.delay_for`, `prompt_key` | Hold-aware next quiet deadline and choice of ladder phrase | Unchanged computations, evidence for scheduler | `test_brain_silence_policy.py` |
| brain `_arm_silence_timer`, `_disarm_silence_timer`, `_silence_watch`, `_on_silence_timeout`, `_acknowledge_hold`, `_end_call_no_response`, `_answer_hearing_probe` | Silence ladder, presence re-ask, hold/expiry and close | Eligibility/wording/rungs unchanged; moved for when to issue or cancel, including terminal priority | `test_brain_silence_policy.py`, `test_brain_turn_taking.py`, `test_brain_telephony_control.py` |
| brain `_recover_missing_stt_final`, `_resume_missing_stt_final`, `_missing_stt_repeat_prompt`, `_maybe_resume_interrupted_reply`, `_repeat_unheard_reply`, `_reask_after_quiet_answer`, `_say_quiet_reask`, `_speak_unsupported_language_notice` | Lost-final repeat vs recovery/replay, quiet re-ask, language repair | Moved for delivery, resumption and coalescing. Existing reason/locale retained. Apply §3.4 and §5 | `test_demo_call_runtime_regressions.py`, `test_brain_unheard_reply.py`, `test_brain_language.py` + late caller/critical fact pairs |
| brain `_handle_turn`, `_handle_workflow`, `_answer_context_clarification`, `_redirect_off_goal`, `_deliver_grounded_workflow_reply`, `_stream_grounded_rewrite`, `_generate_reply`, `_say`, `_record_bot_text` | Clarify or act, choose response, stream TTS and record generated reply | Business/LLM/content unchanged. Moved for audible-start grant, evidence at repair selection, delivery tracked separately | `test_brain_workflow_routing.py`, `test_workflow_engine.py`, `test_brain_response_modes.py`, reply/dialog goldens |
| brain `_close_answering_machine`, `_begin_hangup`, `_begin_do_not_call`, `_handle_handoff`, `_handle_call_control`, `_finish_workflow_close`, `_on_frame_while_closing`, `_on_workflow_closing_played`, `_answer_workflow_closing_followup`, `_answer_closing_followup_bounded`, `_retain_completed_close`, `_flush_pending_controls`, `cleanup` and `voice_runtime/app.py:_run_call` | Interrupt, terminal/hold/transfer, order closing audio then control, disconnect/timeout | Terminal priority and business disposition unchanged. Moved for idempotent output-clear/cancel and pending-grant invalidation | `test_brain_telephony_control.py`, `test_workflow_closing_pipeline.py`, `test_end_call_playout.py` |
| brain `_reply_cut_early`, `_reply_played_seconds`, `_note_reply_playback_pause`, `_push_reply_marker`, `_mark_reply_heard`, `_on_reply_interrupted`, `_on_reply_tts_complete`, `_on_reply_tts_interrupted`, `voice_runtime/closing.py:ClosingPlaybackObserver.process_frame`, `voice_runtime/transcript_playout.py:PlayoutLedger.for_turn` | Track onset/paused duration, ordered fences, heard nodes and persisted transcript | Unchanged evidence under §3.4. Mirror in shadow before any reader changes | `test_brain_unheard_reply.py`, `test_transcript_playout.py`, `test_end_call_playout.py` |
| `voice_runtime/playback_duck.py:PlaybackDuck.set_provisional`, `pause`, `resume`, `process_frame`, `_flush_held`, `_discard_held`, `_synthesize_stop` | Hold/drop byte queue, resume/commit, synthesize stop on discard | Moved for decision, unchanged local ordering/actuation under grant | `test_playback_duck.py`, `test_playback_pause_transport.py` + overflow/retired grant |
| `voice_runtime/tts_router.py:StreamingTTSRouter.on_audio_context_interrupted`, `_dispatch_event`, `voice_runtime/filler_transport.py:FillerOutputTransportMixin.pause_playback`, `resume_playback`, `process_frame`, `FillerWebsocketOutputTransport._write_frame` | Stop TTS contexts, ignore late provider events, parked sender/resampler, wire fence | Unchanged actuators; recheck retired generation after every awaited write boundary and before the next send | `test_tts_router_flush_finals.py`, `test_filler_buffer_cleanup.py`, `test_playback_pause_transport.py` + stale callback fixture |
| `voice_runtime/services.py:EchoTTSService.process_frame`, `run_tts` | REST/fallback synthesis and output without a streaming-provider cancel contract | Unchanged synthesis; enforce output-generation fencing for late batch returns | `test_providers_and_audio.py` + canceled REST returns after a replacement generation |
| `voice_runtime/serializer.py:RawPCMSerializer.serialize`, `voice_runtime/telephony.py:build_media_serializer`, `FillerSafeSerializer.serialize`, `FreeSwitchAudioStreamSerializer.serialize`, `FreeSwitchAudioForkSerializer.serialize`, `VaaniFrameSerializer.serialize`, `src/services/voiceClient.ts:PcmPlaybackQueue.stop` | Wire clear, packet tails, browser stop/reopen | Unchanged per actual capability. Moved for who issues clear, with serialized generation fence | `test_filler_websocket_cleanup.py`, `test_telephony_filler_ownership.py`, `src/services/voiceClient.test.ts` + five real factories and per-wire clear |

Before each mode cutover use the §6 Step 5 touch list to trace every start/stop, interrupt broadcast, clear, park/resume, dispatch and speak/prompt against this inventory. Identify which downstream methods are already covered by a single upstream grant. For each actual brain change require a legacy pass-through and the ratchet evidence. An unmapped effect site blocks that mode until its trace and budget are reviewed.

### 3.4 Interrupted delivery, three recovery triggers and external actions

Use tenant/session/stream epoch, caller episode, turn, generation, TTS context and monotonic output sequence. Deduplicate paired frames by identity. On acceptance atomically retire the targeted generation before awaiting I/O. Cancel queued generation/speculation, TTS/watchdogs and filler, discard duck/sender/resampler/serializer tails, then clear the actual transport. Fence new output behind the ordered old clear or its declared drain boundary. Ignore stale callbacks and late global clears for retired generations. Record local discard, clear sent, acknowledged and known rendered separately. Original caller audio and valid late input survive this output fence. Deduplicate provider revisions with `voice_runtime/stt_events.py:final_event_key` plus episode/span; identical text in subsequent episodes is legitimate.

| Existing trigger and pin | First enforce rule at the quiet boundary |
| --- | --- |
| Recording announcement cuts output, `_maybe_resume_interrupted_reply`. September 23 fixture | Strip only the known announcement portion. Deliver mixed genuine input to the caller turn. When the whole final is a known notice with no caller words (`recording_announcement_ignored`), the interruption has a positively identified non-caller source: re-deliver the cut reply once, as legacy does, from its stored text, delivery only, at the quiet boundary after the turn closes, and only if the existing heard rules say it was not heard. This is the one case where a cut reply is spoken again without the critical predicate. A notice fused with caller words is the caller's turn and re-delivers nothing. |
| Missing final with interrupted reply, `_recover_missing_stt_final` → `_resume_missing_stt_final`, `cv_c337303f00bb` | Keep the original input episode for late STT. Leave a still-playing question alone. Missing text is never proof of a false interruption, so the cut reply is not replayed for that reason. At the quiet boundary speak the existing repeat prompt (`_missing_stt_repeat_prompt`: re-ask of the pending question, or a request to repeat) under the existing two-attempt counter. Prepend the cut reply only when the critical predicate below holds. |
| Reversible `PlaybackDuck.resume` on provisional rejection | Require a valid parked generation and epoch, quiet caller and no pending newer turn, clear, terminal event or superseding reply. Release each unsent sequence once after a positive rejection or an independently established end of the same tentative pause under the legacy rule. A missing transcript cannot establish that end. If any held bytes were evicted, mark the gap and withhold a discontinuous resume. |

**Critical-statement predicate.** For the interrupted generation, require (1) the existing heard/marker rules classify that reply as *unheard* and (2) the same turn either had `OpenTurn.workflow_side_effects == True` (from `turnSideEffects` in `ConversationBrain._handle_workflow`) or reported an actual `tool_executed` result. Capture the association before the open turn is rewound or replaced. An intended tool call, a ticket-like phrase, an unrelated result or a missing final is insufficient. If heard status or result linkage is unknown, do not enqueue an obligation.

**Text and delivery.** Retain that turn's own stored reply text verbatim, its turn/generation ID and heard evidence. At the next authorized quiet output, prepend that stored text once, joined with one space to the already selected utterance. An ordinary repair prompt counts as the next output. If it already includes the same owed reply by turn/ID, emit the text only once. Until that boundary the obligation causes no audio. Use a delivery-only grant: no model call, new translation, template, tool, workflow rerun or duplicate history row. Atomically reserve by original turn/reply, release an unsent reservation on caller resumption, and fence a handed-off attempt from repetition. Record incomplete/unknown delivery if the call terminates. The stored reply can include an early fragment that played before the existing rule classified it as unheard. This one bounded redelivery is explicit in the trace, separate from cursor-based playback resume.

| Enforce trace and fixed inputs | Exact newly spoken bot text, in order | Playback and side-effect assertion |
| --- | --- | --- |
| `cv_c337303f00bb` docket reply cut at 1.15 s, STT final missing. The existing unit fixture seeds only the interrupted text. Its enforce copy also supplies the originating committed workflow flag, unheard marker, Hindi locale and the existing pending help question. Use the already eligible `_missing_stt_repeat_prompt()` repair boundary. | On missing-final arrival alone `[]`. At that quiet repair boundary, one joined utterance: `["सर, आपका service docket successfully raise हो गया है। माफ़ कीजिए, समझ नहीं आया। क्या मैं आज आपकी किसी और चीज़ में मदद कर सकता हूँ?"]`. | One stored docket statement handed off, one original docket operation in total. A duplicate callback/next reply adds zero copies. With neither commitment nor tool result only the existing repair text is spoken. |
| 2026-09-23 `TestAnnouncementRecovery._cut_greeting`, notice-only final, no render cursor, no side effect or tool result. The fixture's existing `REPLY` is “Theek hai, aapke ticket par MDND deduction 400 rupaye ka hai.” | After the notice final, while the turn is open: `[]`. After the turn closes: `["Theek hai, aapke ticket par MDND deduction 400 rupaye ka hai."]`, the same as legacy (`test_final_inside_the_open_turn_resumes_when_the_turn_closes`). | One re-delivery, no user turn from the notice, `bot_speaking_started` sent to the browser client first. With the reply already heard by the existing rule (`test_announcement_after_a_heard_reply_does_not_replay_it`): `[]`. A notice fused with genuine speech keeps the caller's words and re-delivers nothing. |
| Missing final while the bot is still speaking, with existing pending `क्या यह सही है?` (`test_missing_final_while_reply_keeps_playing_never_replaces_the_question`). | From missing final through bot stop: `[]`. | The original question finishes once. No repeat, clarification or critical delivery. |
| Provisional park ends without commit. Reuse `test_pause_holds_data_frames_then_resume_releases_in_order`, same generation, quiet floor and no newer turn. | At park and release: `[]`. | Send only the originally parked PCM frames starting `01 00`, `TTSStoppedFrame`, then PCM `02 00`, in order. A second resume emits nothing. |

Assert exact strings/empty lists at those observation boundaries. Exercise true workflow flag and true same-turn tool result separately, plus heard, unknown and wrong-turn negatives. Keep the original legacy assertions as they stand.

**Heard semantics on paths without a render cursor.** Keep `_REPLY_HEARD_MIN_S` (2.0 s), `_reply_cut_early`, pause-adjusted `_reply_played_seconds` and existing reply/greeting/closing markers and heard nodes. Preserve their current distinctions between early, heard-by-policy and uncertain. Keep generated history and billed synthesis traceable. In shadow, mirror these exact decisions to a delivery ledger linked by generation/span and compare every node, pending ask and persisted row. Existing `PlayoutLedger.for_turn` is optional text-based persistence, not a far-end cursor. Do not infer a character offset from elapsed time. Future negotiated client render evidence can improve a separate channel only after comparison. The ledger may mark a reply unheard by the existing policy while exact word position remains unknown.

Keep the existing tests unchanged, including `test_missing_final_that_cut_a_reply_resumes_that_reply`, `test_missing_final_while_reply_keeps_playing_never_replaces_the_question` and `test_missing_final_reasks_the_pending_question_not_a_generic_clarification` in `tests/unit/test_demo_call_runtime_regressions.py`. Preserve the 2026-09-23 deep-test cases in `tests/unit/test_brain_unheard_reply.py`, including `test_speech_before_first_audio_rewinds_the_unheard_turn`, `test_speech_after_a_fully_heard_reply_is_not_a_barge_in`, `test_announcement_after_a_heard_reply_does_not_replay_it`, `test_final_inside_the_open_turn_resumes_when_the_turn_closes`, `test_notice_fused_with_speech_runs_only_the_speech_and_does_not_resume` and `test_resume_lifts_the_browser_clients_post_interruption_audio_gate`. Add policy-specific copies of the input traces for enforce with exact new expectations, plus late-final-before/after-boundary, newer caller and “docket created once and communicated” cases. Pin duck order and duplicate resumption with `tests/unit/test_playback_duck.py` (`test_pause_holds_data_frames_then_resume_releases_in_order`, `test_pause_and_resume_are_idempotent`).

Reserve logical external actions independently of generation. `shared/orchestration/tool_executor.py:ToolExecutor.execute` currently checks then stores success; two dispatches can both pass that check. Key a reservation by tenant, call and logical operation/decision identity. Record reserved/sent/succeeded/failed/unknown, reuse results, reconcile remote status or idempotency key if actually supported. A canceled or crashed caller after send cannot start the operation again. Unknown outcome remains pending reconciliation. New intentional operations can use the same arguments. Audio recovery has no execute capability.

### 3.5 End-of-turn deadlines by runtime ask kind

`ConversationBrain._pending_ask` reads the workflow's declared shape. `shared/orchestration/ask_resolution.py:ask_answer_shape` supplies the ordinary ask kinds. The brain also recognizes `ASK_KIND_HUB` from `shared/orchestration/deterministic_answers.py` in `_short_barge_in_context` and uses authored hub edges in deterministic resolution. Treat an explicit hub shape or a paused intent hub with declared edges as `hub` in the projection. The fallback `_pending_ask_from_last_reply` also supplies free-text, choice, binary or no ask. A raw future/unrecognized shape gets zero extra. The endpoint reducer calls no LLM, classifier service or other external service. Preserve §2's concurrent provider wait and acoustic/lexical shortcuts.

The table specifies **trial maxima**, in ms after the last credible sample/boundary defined in §3.2. `cue(text)` below means the existing `voice_runtime.endpointing.ends_with_continuation_cue(text)`. `complete(text)` means `utterance_looks_complete(text)`. `short(text)` means `is_short_complete_reply(text)`. A false `complete` alone is ambiguous and earns zero extra. For a choice, the proposed pure `exact_option` compares the trimmed, case-folded text against each trimmed, case-folded authored option. A match takes priority over a trailing cue. Test a complete option that itself ends in a digit as well as a partial option. The proposed pure `extra_pause_ms` reads only the current ask shape, buffered text, stable final/revisions, identifier verdict and observed cadence. It cannot route or modify the workflow.

| PendingAsk.kind | Maximum extra ms | Hard total discretionary quiet cap ms | Deterministic condition and virtual-clock fixture |
| --- | ---: | ---: | --- |
| `yes_no` | 0 | 3000 | Heard ask plus stable `short("haan")` takes the existing short path. Even a trailing cue adds 0. New speech cancels the pending endpoint. |
| `choice` | 150 | 3150 | On an unfinished explicit continuation, e.g. `"Monday ya"`, `cue` true and `complete` false. Exact authored option or uncued partial like `"Mon"` adds 0. |
| `hub` | 0 | 3000 | Preserve the existing directed edge/answer interpretation and heard ask. Test a matching option and an unmatched fragment, both 0 extra. |
| `number` | 350 | 3350 | Apply only when the trimmed text ends in a Unicode decimal digit, `cue` is true, `complete` is false and no active identifier rule applies. Test digit group `"12 34"` and a finished short reply. A trailing digit is a lexical cue, not proof a numeric slot is invalid. |
| `date` | 250 | 3250 | Apply only on a positive continuation cue, e.g. `"July aur"`. A month alone with unknown completeness adds 0. No date-component inference. |
| `time` | 250 | 3250 | Apply only on a positive continuation cue, e.g. `"three and"`. An uncued `"three"` adds 0. No inference about a missing hour/minute. |
| `free_text` | 500 | 3500 | Apply only on a positive continuation cue, e.g. `"Main Street,"`, a list ending in `"and"` or an existing identifier lead-in. A bare name or address with no cue and no deterministic detector adds 0. |
| `none` | 0 | 3000 | For an unprompted complete thought or an unclassified fragment, use the existing endpoint. Test both with no extra. |

First use `IdentifierCapture.hold_delay(buffered_text)` whenever there is a capture. Its non-null result overrides the table, with 0 extra. Keep the configured 600–4000 ms quiet window (3000 default), the existing exact-match rule, numeric prefix awaiting an alphanumeric suffix, overflow and the 120 s lifetime. A null result falls through. Next use the existing short/complete endpoint for stable complete text. Otherwise, for the positive conditions above only, set added patience to `min(kind maximum, 0.25 × resolved base pause, max(0, observed within-thought median − base pause))` in ms. Unknown cadence or no positive condition adds zero. Cap base plus extra to the hard limit and subtract elapsed silence **once**. Existing longer provider/legacy floors remain separate, measured constraints. An incompatible profile stays in shadow.

Use a virtual clock for each row's positive and zero-extra condition, the exact cap and one tick on either side. Pin known/unknown cadence, null/zero/nonzero identifier return, suffix, exact match, overflow, a late final and resumed speech during the wait. A self-correction that resumes speech reopens listening regardless of its first words. Active credible speech retains the floor. Background-only spans cannot renew the timer. Expiry releases discretionary waiting and never forces playback over an active caller.

## 4. Settings, precedence and compatibility

### 4.1 Resolution order, storage, editors and fallback

**Owner decision on ownership (2026-12-06).** All 46 existing fields remain tenant-writable through the existing interface and stored in `TenantSetting.turn_detection`. Common decision logic, safety rules, defaults, bounds and schema live in one place. Within the common bounds, an explicit tenant value wins over its channel default. Removing write access to any currently writable field requires separate owner approval for that named field.

| Order | Storage and editor | Resolution rule at admission |
| --- | --- | --- |
| 1. Common default | `shared/turn_detection.py` is the single source of truth for turn-setting fields, units, types, defaults, Recommended values and bounds. Platform maintainers review schema and common engine changes. | Load the schema-defined default and preserve its provenance. Keep process capability switches separate. |
| 2. Actual channel default | Proposed `voice_runtime/channel_profiles.py`, maintained by the media/runtime team, describes negotiated codec/rates, adapter, endpoint mode, clear/reference capabilities and a schema-backed channel default. | Import bounds and default values from the common schema. Select the applicable browser/telephony baseline or Recommended preset there. Put any future calibrated channel default into the same schema and refer to it by key. Keep unsupported capability facts explicit. |
| 3. Explicit tenant value | Tenant admin via `backend/routers/tenants.py:update_tenant_turn_detection` and the existing Studio tab, using the current JSON field. | Apply explicit custom keys by presence within common bounds, including false, zero and values equal to defaults. `system_default` follows default values, `recommended` selects the existing full Recommended maps, `custom` overlays sparse keys on system defaults as today. New presets may supply an absent value only. Preserve the stored choice even on a channel that cannot use it. |
| 4. Bounded per-call adaptation | Fresh in-memory state in `voice_runtime/pipeline.py:build_voice_pipeline`. | Apply only the allowlist below. Retain the immutable resolved base, schema/profile versions, presence, sources, stream facts and fingerprint for the call. Reconnect retains these and the cooldown/budget. A route change starts a new media epoch for measurements. |

Keep legacy bot `identifier_pause_window` and Flux-only `eot_threshold`, `eager_eot_threshold`, `eot_timeout_ms` in their existing STT lane. Current snapshots use the resolved tenant transport maps. Older/direct callers keep `resolve_turn_detection`/`resolve_noise_gate` bot STT fallbacks. Keep platform → tenant → bot naturalness resolution for content. Snapshot the effective `SMART_TURN_ENABLED`, `SARVAM_REALTIME_STT`, `SARVAM_REALTIME_ENDPOINTING`, `SARVAM_REALTIME_STREAM_TYPE`, `FREESWITCH_SEND_KILL_AUDIO`, speaker-model availability/version from `SPEAKER_MODEL_PATH`, STT/TTS defaults and silence/hold defaults. Store no credentials in the fingerprint. On invalid proposed policy at admission emit one sanitized `turn_policy_fallback` event and proceed under ordinary legacy resolution.

**Save and rollback.** Keep the existing GET and whole-sparse-profile PUT. Studio's normal save sends `draft.mode` and `compactOverrides(draft.overrides)` for both transports, including untouched explicit overrides. Omission expresses inheritance. Reset/import deliberately replaces the whole sparse selection. Keep backend validation, canonicalization, authentication, auditing and cache invalidation. Add patience, responsiveness, guidance opt-out and wording choices by extending `shared/turn_detection.py` first, then the pipeline consumer and the existing Studio tab, following `identity_reask_before_entry_enabled`. For named/wording choices, extend the shared field typing, sanitizer, validator, resolver and Studio transfer contract together. Keep existing acoustic maps numeric and use typed fields for the new choices. An approved wording ID selects localized content. Store new fields in the same `TenantSetting.turn_detection` document. Enable them only with readers/writers that preserve the full sparse draft on save. Old profiles need no conversion. Roll back by selecting legacy for subsequent calls. Keep approved full-profile exports for restoration and pin active calls to their existing base. No new storage column or admin endpoint is required.

**Per-call adaptation allowlist.** Update measured noise floor, caller-level distributions, calibrated echo lag/gain/reliability and within-thought cadence for this call/epoch. Their only timing adjustment is the nonnegative extra pause in §3.5, bounded by 25% of the resolved base and the ask-kind maximum. Unknown, stale or uncalibrated signals provide no adjustment. Ring indices, IDs, cooldown timestamps and delivered counts are call-local bookkeeping. No learned value overwrites a tenant choice, provider capability, common bound or shared object.

### 4.2 Crosswalk of all 46 existing turn-detection fields

**Every row stays tenant-writable.** “Default comes from” identifies how the one shared schema supplies the fallback. **Platform** means the listed default and Recommended values are uniform across transports. **Channel** means one or both pairs vary by transport. The numbers are browser/telephony in that order and include the existing schema bounds. A tenant can set any valid value in either case. Each existing setting keeps its effective legacy behavior and provenance. If a mode cannot honor an explicit setting under enforce, leave that combination on legacy/shadow until the owner reviews it.

**Observed override manifest (local development database, read-only query by Claude on 2026-12-06; DEMO and production were not read).** 50 tenant settings rows, 14 with a stored profile: 6 `recommended`, 8 `custom`. The custom profiles override these 25 keys (number of tenants in brackets). `turn_detection`: `confidence` (7), `start_secs` (7), `stop_secs` (7), `min_volume` (7), `complete_endpoint` (7), `short_reply_endpoint` (7), `finalize_grace` (7), `finalize_settle` (7), `barge_in_vad_fallback_secs` (7), `user_speech_timeout` (6), `silence_prompt_seconds` (6), `silence_retry_seconds` (5), `barge_in_min_words` (5), `barge_in_duck_enabled` (3), `held_segment_guard_enabled` (2), `unheard_reply_guard_enabled` (1), `barge_in_commit_secs` (1), `barge_in_require_transcript` (1). `noise_gate`: `min_speech_ms` (7), `hangover_ms` (7), `min_threshold_dbfs` (7), `noise_margin_db` (7), `echo_tail_ms` (7), `preroll_ms` (7), `echo_min_speech_ms` (7). This is the key manifest for the parity fixtures of Steps 2 and 8. Values and tenant identities are deliberately not recorded here. The owner can supply the same manifest from DEMO or production to widen the fixtures.

| Existing field | Default comes from | Meaning | Unit | Default [Recommended] B/T | Schema bounds | Application and migration |
| --- | --- | --- | --- | --- | --- | --- |
| `confidence` | Channel | Silero speech likelihood cutoff | ratio | 0.7/0.6 [0.65/0.58] | 0.3–0.95 | Channel calibration |
| `start_secs` | Channel | Silero onset confirmation | s | 0.3/0.2 [0.2/0.25] | 0.1–1 | Channel calibration |
| `min_volume` | Channel | Silero normalized volume floor | ratio | 0.6/0.4 [0.5/0.35] | 0–1 | Channel calibration |
| `stop_secs` | Channel | Silero quiet time before stop evidence | s | 0.2/0.2 [0.2/0.25] | 0.1–2 | Charge to total pause budget |
| `user_speech_timeout` | Channel | Total caller pause target | s | 1.2/0.7 [1.2/1.3] | 0.2–3 | Use tenant pause when explicit, otherwise the selected default |
| `complete_endpoint` | Channel | Local complete-phrase wait | s | 0.35/0.2 [0.55/0.6] | 0.1–1.5 | Respect explicit endpoint and cap added patience |
| `smart_turn` | Platform | Smart Turn off/auto/on | mode | 1/1 [1/1] | 0–2 | Profile capability plus platform switch |
| `smart_turn_threshold` | Platform | Minimum confidence for the brain's Smart Turn shortcut | probability | 0.7/0.7 [0.7/0.7] | 0.5–0.99 | Calibrate per supported language/mode |
| `short_reply_endpoint` | Channel | Local complete short-response wait | s | 0.12/0.1 [0.25/0.3] | 0–1 | Also require appropriate question context |
| `barge_in_min_words` | Platform | Legacy local/Flux word-count trigger | words | 2/2 [2/2] | 0–10 | Preserve v1. Use as evidence under v2 |
| `barge_in_vad_fallback_secs` | Channel | Sustained-VAD fallback window | s | 1/1 [0.5/0.8] | 0–5 | Preserve the tenant’s legacy fallback clock separately from the common candidate cap |
| `barge_in_require_transcript` | Platform | Legacy mandatory transcript gate | on/off | 0/0 [0/0] | 0–1 | Honor explicit transcript-only floor or keep this profile in legacy/shadow |
| `barge_in_meaningful_words` | Platform | Legacy meaningful-word floor | words | 2/2 [2/2] | 1–10 | Preserve v1. Keep count as one feature |
| `transcript_playout_only` | Platform | Transport-prefix persistence opt-in | on/off | 0/0 [0/0] | 0–1 | Version reader and delivery ledger separately |
| `barge_in_duck_enabled` | Platform | Allow provisional local pause | on/off | 0/0 [0/0] | 0–1 | Require reversible transport cursor |
| `barge_in_commit_secs` | Platform | Legacy sustained-VAD commit during duck | s | 1/1 [1/1] | 0.3–3 | Keep the tenant’s commit setting in L. Additional park lifetime is bounded separately |
| `held_segment_guard_enabled` | Platform | Guard held unconfirmed overlap at dispatch | on/off | 0/0 [0/0] | 0–1 | Preserve v1. One episode owner in v2 |
| `unheard_reply_guard_enabled` | Platform | Guard answer to an unheard question | on/off | 0/0 [0/0] | 0–1 | Preserve v1. ID-based delivery context in v2 |
| `tts_english_identifier_digits` | Platform | Language for spoken identifier digits | on/off | 0/0 [0/0] | 0–1 | Retain explicit business wording setting |
| `finalize_grace` | Channel | Maximum local final merge debounce | s | 0.3/0.12 [0.18/0.2] | 0–1.5 | Account against elapsed budget |
| `finalize_settle` | Channel | Age after which a final is settled | s | 0.15/0.1 [0.1/0.12] | 0–1 | Use provider-specific final semantics |
| `silence_prompt_seconds` | Platform | First no-response wait | seconds | 15/15 [15/15] | 5–15 | Keep bounded no-response policy |
| `silence_retry_seconds` | Platform | No-response retry interval | seconds | 15/15 [15/15] | 5–15 | Keep bounded no-response policy |
| `silence_max_prompts` | Platform | No-response ladder budget | prompts | 3/3 [3/3] | 1–5 | Retain independently of guidance budget |
| `silence_hold_grace_seconds` | Platform | Grace after a caller asks to wait | seconds | 45/45 [45/45] | 15–120 | Keep v1 inheritance. Track explicit source in v2 |
| `hold_trust_decision_enabled` | Platform | Allow decision-classified hold | on/off | 0/0 [0/0] | 0–1 | Retain business-policy opt-in |
| `identity_reask_before_entry_enabled` | Platform | Opening workflow identity re-ask | on/off | 0/0 [0/0] | 0–1 | Retain business-policy opt-in |
| `background_speech_guard` | Platform | Enable legacy relative-level enforcement | on/off | 0/0 [0/0] | 0–1 | Preserve v1. Shadow in v2 until calibrated |
| `background_start_protection` | Platform | Hold overlap before a trusted level exists | on/off | 0/0 [0/0] | 0–1 | Preserve v1. Unknown alone cannot veto |
| `background_quiet_failopen_enabled` | Platform | Legacy escape after repeated quiet suspects | on/off | 1/1 [1/1] | 0–1 | Preserve v1. Qualify handoffs and uncertainty explicitly |
| `background_quiet_max_holds` | Platform | Consecutive suspect holds before legacy escape | segments | 2/2 [2/2] | 0–10 | Preserve v1. No automatic identity inference |
| `background_speech_margin_db` | Platform | Relative quiet-speech margin | dB | 12/12 [12/12] | 4–20 | Use relative level only as evidence |
| `background_bot_audio_allowance_db` | Platform | Additional overlap margin | dB | 12/12 [12/12] | 0–20 | Calibrate with double-talk data |
| `background_baseline_min_segments` | Platform | Segments required for legacy level reference | turns | 3/3 [3/3] | 2–6 | Update only from trusted call-local spans |
| `speaker_consistency_mode` | Platform | Optional speaker evidence off/shadow/enforce selector | mode | 0/0 [0/0] | 0–2 | Keep v2 shadow-only pending labeled handoff tests |
| `noise_gate.enabled` | Platform | Enable caller audio gate | on/off | 1/1 [1/1] | 0–1 | Respect disabled gate and unknown features |
| `noise_gate.noise_margin_db` | Channel | Speech margin over local floor | dB | 10/8 [9/8] | 3–24 | Validate on raw inputs by channel |
| `noise_gate.min_threshold_dbfs` | Channel | Absolute lower bound on gate threshold | dBFS | -50/-50 [-50/-52] | -70–-20 | Preserve negative units |
| `noise_gate.min_speech_ms` | Channel | Gate opening persistence | ms | 120/120 [100/140] | 40–500 | Ensure ring covers effective confirmation |
| `noise_gate.hangover_ms` | Channel | Gate release delay | ms | 320/350 [300/380] | 100–1500 | Measure together with VAD/model waits |
| `noise_gate.preroll_ms` | Channel | Closed-gate onset buffer | ms | 160/160 [180/220] | 0–600 | Preserve v1 effective minimum and sample ownership |
| `noise_gate.echo_min_speech_ms` | Channel | Gate opening persistence during echo window | ms | 180/200 [180/220] | 40–800 | Protect independent near-end speech |
| `noise_gate.echo_margin_db` | Channel | Additional level margin during echo window | dB | 6/5 [6/5] | 0–24 | Use calibrated evidence profile |
| `noise_gate.echo_tail_ms` | Channel | Post-playback echo risk window | ms | 250/300 [250/320] | 0–1500 | Profile plus bounded lag observation |
| `noise_gate.echo_reference_mode` | Platform | Telephony correlation off/shadow/enforce | mode | 0/0 [0/0] | 0–2 | Only applicable with a supported reference and gate |
| `noise_gate.echo_reference_max_lag_ms` | Platform | Echo delay search span | ms | 700/700 [700/700] | 100–1500 | Restrict to measured supported path |

### 4.3 Common mechanics, channel capabilities and additional controls

Ring bytes, candidate caps, reason codes and policy version are common controller mechanics because bounded memory, cancellation ordering and comparable telemetry must hold across tenants. These internal limits are separate from every tenant-writable field in §4.2.

| Setting and scope | Meaning and unit | Default or source | Bounds | Override and migration |
| --- | --- | --- | --- | --- |
| Policy selection and decision identity · common | Engine version, reason, tenant/session/epoch/turn/generation IDs | Legacy at admission, opt-in shadow or approved per-mode enforce | Valid scoped IDs, finite values or unknown, one effect owner | Internal mechanics pinned for the call. |
| Buffers and candidate/park clocks · common | Retained PCM in bytes/samples and absolute deadline in ms | Rate × channels × sample width × retention time, using ingress jitter and gate/VAD pre-roll. Trial per-mode caps in §3.2 | Finite byte/concurrency budget, absolute expiry. Existing Sarvam handshake ring has its own lifecycle | Choose and load-test byte ceilings at Step 5. Original tenant gate/pre-roll and commit settings still resolve independently. |
| Wire and endpoint capability · channel | Actual codec/rate, clear/ack/cursor, speech-start and reference source | Handshake, verified serializer/model, effective process flags | Unsupported/unknown information stays explicit. Flux existing limits are EOT 0.5–0.9, eager 0.3–0.9, timeout 500–60000 ms | Capability limits what an adapter can do. Preserve explicit tenant values, applicable bot provider keys and per-call provenance. |
| Patience and interruption responsiveness · tenant | Two independent enum selections | Inherit existing setting initially. Proposed named choices include patient, balanced and responsive | Within schema bounds and §3.2/§3.5 mechanics. Explicit existing numeric fields win over preset suggestions | Add to the existing schema, JSON and Studio. Preserve custom settings on adoption and export. |
| Question context / participant policy · tenant | Declared ask or dictation preference, participation/role policy | Workflow, identity and consent rules continue to apply | Schema choices within existing business constraints | Keep legitimate handoffs possible. Preserve bot-level identifier exception. |
| Guidance opt-out and wording · tenant | Boolean and approved localized phrase ID | Inherit existing language/content settings, neutral default for §5 | Approved locale/wording IDs, no embedded actions | Add typed choices to the existing schema/PUT/Studio. Existing bot naturalness continues to apply. |
| Guidance eligibility, cooldown and budget · common behavior | Distinct failed attempts, elapsed s, optional prompts/call | Trial two of last three eligible attempts in 60 s, shared 60 s cooldown and two deliveries per call | One pending reservation, up to two optional deliveries. Ordinary repairs/ladder anchor cooldown | Tenant opt-out disables optional guidance. These limits do not alter the tenant's silence-ladder settings. |
| Measurement and scheduling state · per call | Measured floor/level dBFS, lag and pause ms, age and scope, IDs/cursors/counters | Initially unknown or empty | Only §4.1 allowlist, §3.2 evidence availability and §3.5 caps | Reset incompatible measurements on route change. Preserve call budget, counters and pinned configuration. |

## 5. Quality guidance contract

An **eligible attempt** is one distinct caller speech episode at the listening floor or an accepted interruption, attributable to the current input, during a real opportunity to answer. Require linked current speech evidence and an independent reason to regard it as caller-directed (e.g. presented ask plus attributable near-end input). Use local `vad_segment` where wired or the available provider start/end/segment span, and join final/rejection/accepted turn by episode. Exclude known return audio, TV-only, announcements, plain backchannels, silence/hold, provider outages and unresolved source. Missing measurements stay unknown. Count once across interims, split/duplicate finals, retries or reconnect. A normal `orchestration_turn` or accepted/understood content clears that difficulty streak.

An **understanding failure** is an eligible attempt that ends without usable content *and* actually needs input repair. Existing anchors include `stt_segment_rejected` with an intelligibility-related reason, `stt_final_missing` followed by `stt_repeat_requested` with `ask_repeat`/`reask_pending_question`, and initial generic `clarify`/`wf_repeat` because no understandable answer was recovered. Verify the reason and the link. A rejection for language, background or policy; `stt_final_missing_ignored`; `resume_interrupted_reply`; a business validation re-ask; and low confidence alone do not qualify. `stt_segment_appended` and `orchestration_turn` may establish success in conjunction with the accepted outcome. `wf_repeat` and `clarify` are phrase/branch keys, not universal emitted events. Add a typed repair-selected / repair-handed-off observation at `ConversationBrain._missing_stt_repeat_prompt`, relevant `_handle_turn`/workflow reply selection and the playback boundary so coverage includes those branches. Do not identify them by comparing prompt text.

**First enforce release:** offer *only* “Maaf kijiye, aakhri baat saaf nahi sunai di. Kya aap dobara keh sakte hain?” or the approved neutral locale equivalent. Replace/coalesce an otherwise eligible **generic** repair slot. Preserve specific pending workflow questions, identity/consent repairs, hold, language switching and terminal priority. Add zero confirmation turns. Proposed trial persistence is two failed distinct episodes among the last three eligible attempts of the current unresolved interaction, within 60 s. Successful understanding clears the streak. Schedule only at the next quiet boundary with no pending usable final. Recheck before enqueue and wire handoff. Cancel for resumed speech, recovered audio/understanding, fresher turn, closing or hold. Release an unsent reservation.

Use **one** shared 60 s trial cooldown from delivery of any quality prompt, missing-STT repeat, `wf_repeat`, `clarify` or an actually delivered silence-ladder prompt. Anchor the ladder on output handoff, counting no optional guidance token for it. Count a shared event once when the same repair has multiple tags. Track delivery/handoff provenance. An existing required workflow repair may still run and anchors the cooldown. Charge an optional guidance replacement once on first actual output handoff, including an interrupted delivered prompt. The trial lifetime budget is two optional guidance prompts in total. Ordinary business repairs consume no optional token. Zero budget or tenant opt-out disables guidance. No route change, success, handoff, reconnect or category switch resets that budget. One per-call reservation across all paths prevents races.

| Cause under evaluation | Positive evidence needed in addition to repeated understanding failure | Example wording for a later calibrated channel |
| --- | --- | --- |
| Noise/masking | Sustained measured background floor and masking of identifiable caller spans across episodes. | Aapki baat saaf nahi sunai de rahi. Ho sake to aas-paas ka shor thoda kam kar dijiye. |
| Weak received voice | Persistently low *received near-end* voice on a calibrated path plus independent failed intelligibility. Check gaps, mute and provider health. | Aapki awaaz halki aa rahi hai. Kya aap thoda zor se bol sakte hain ya mic ke paas aa sakte hain? |
| Overlapping people | Independent tracks or calibrated overlap evidence of concurrent voices during failed understanding. A sequential handoff is legitimate. | Ek saath kai awaazein aa rahi hain. Kya ek-ek karke baat kar sakte hain? |

All three cause-specific messages stay shadow-only until a channel is calibrated, independently reviewed and separately selected. Clear slow speech earns patience, weak but understood speech proceeds normally, and STT outages use existing provider recovery. Calibrate thresholds and persistence on labeled eligible *and suppressed* opportunities per channel, language and actual route. Log reason codes, evidence missingness, reservation/cancel/handoff and cooldown/budget decisions without new raw transcript fields in metrics.

## 6. Ordered local implementation steps and evidence gates

**Scope of approval.** This revision can be approved for Steps 0–5 only. Steps 6a–9 are conditional plans. They start only after Claude reviews and clears the Step 5 evidence addendum, the owner authorizes implementation, and the relevant mode's evidence gate is met. No mode is approved for enforcement by this plan.

**Implementation status board**

| Step | Status | Commits | Reviewed |
| --- | --- | --- | --- |
| 0 | APPROVED | `53004a1d` | Claude, 2026-12-06 |
| 1a | APPROVED | `ecb1626a`, `f764322a` | Claude, 2026-12-06 |
| 1b | APPROVED | `853bbfd9`, `4d1fe889` | Claude, 2026-12-06 |
| 2 | APPROVED | `1a099737`, `2a426ded` | Claude, 2026-12-06 |
| 3 | APPROVED | `67b8ef00`, `4071d4c4` | Claude, 2026-12-06 |
| 4a | APPROVED | `f07d2b75`, `3b3a3753` | Claude, 2026-12-06 |
| 4b | APPROVED | `64aef15e` | Claude, 2026-12-06 |
| 4c | APPROVED | `6d8e1760` | Claude, 2026-12-06 |
| 4d | APPROVED | `65733781` | Claude, 2026-12-06 |
| 4e | APPROVED | `0b2040ed` | Claude, 2026-12-07 |
| 5 | APPROVED | `7f4907f7` | Claude, 2026-12-07 |
| 5b | APPROVED | `27b62bca`, `e84c6887` | Claude, 2026-12-07 |
| 5c | APPROVED | `65fa4a8c`, `5335c55b`, `05f7da0a` | Claude, 2026-12-07 |
| 5d | APPROVED | `6487e407` | Claude, 2026-12-07 |
| 5e | APPROVED | `a83261f8` | Claude, 2026-12-07 |
| 6a1 | APPROVED | `8f101020`, `0b9cfa03`, `3206eb61` | Claude, 2026-12-07 |
| 6a2 | APPROVED | `0897579c` | Claude, 2026-12-07 |
| [6a3](TURN_OWNERSHIP_PORT_6A.md) | APPROVED (design note); 6a implementation stopped for an owner decision | `b527f726` | Claude, 2026-12-07 |
| 6a | RESUMED by the owner, 2026-12-14. Runs as sub-steps 6a4 onward (see "Step 6a: split, revised") | — | — |
| [6a4](TURN_OWNERSHIP_ENFORCE_6A.md) | APPROVED (design note, with the review's amendments) | `d89d12c4` | Claude, 2026-12-14 |
| 6a5 | APPROVED | `1d410698` | Claude, 2026-12-14 |
| L1 | APPROVED | `a725322f` | Claude, 2026-12-07 |
| L2 | APPROVED | `36f37216` | Claude, 2026-12-08 |
| L3 | APPROVED | `1d615d46` | Claude, 2026-12-08 |
| L4 | APPROVED | `1e4ba5d3` | Claude, 2026-12-08 |
| L5 | APPROVED | `773a8814` | Claude, 2026-12-08 |
| L6 | APPROVED | `4170aba5` | Claude, 2026-12-09 |
| L7 | APPROVED | `7ee862d9` | Claude, 2026-12-09 |
| L8 | APPROVED | `3a8a879b` | Claude, 2026-12-09 |
| L9 | APPROVED | `0aeea9e6` | Claude, 2026-12-10 |
| L10 | APPROVED | `66727700` | Claude, 2026-12-10 |
| L11 | APPROVED | `5d154041` | Claude, 2026-12-11 |
| L12 | APPROVED | `6326bab3` | Claude, 2026-12-11 |
| L13 | APPROVED | `f54c84c1` | Claude, 2026-12-11 |
| L14 | APPROVED | `d3a5bb7a` | Claude, 2026-12-11 |
| L15 | APPROVED | `eabeaf06` | Claude, 2026-12-12 |
| L16 | APPROVED | `f2a95d2b` | Claude, 2026-12-14 |
| L17 | APPROVED | `4e059fdf` | Claude, 2026-12-14 |
| L18 | APPROVED | `a8aba4db` | Claude, 2026-12-15 |
| L19 | APPROVED | `c471122b` | Claude, 2026-12-15 |
| L20 | APPROVED | `0e043421` | Claude, 2026-12-15 |
| 6b | TODO | — | — |
| 6c | TODO | — | — |
| 6d | TODO | — | — |
| 6e | TODO | — | — |
| 7 | TODO | — | — |
| 8 | TODO | — | — |
| 9 | TODO | — | — |

Start future work on an owner instruction on `turn-ownership-audio-quality`. Follow the linked common rules for local work, one logical change per commit, existing tests and per-step review. Use offline provider doubles, in-memory persistence and local replay. Keep legacy as the default. Select a new policy only at admission. Run `tests/unit/test_core_ratchet.py` at every implementation commit. For Steps 6a–6e, use exactly the approved brain touch list for that mode, baseline pass-through and line/method accounting from Step 5. Extend and review it before touching another site.

| Step / purpose | Files or components and dependencies | Expected behavior | Validation and retained evidence | Migration / rollback |
| --- | --- | --- | --- | --- |
| **0. Freeze working behavior and defect witnesses.** | §§2–3 sites, `tests/golden/{brain,assembly,reply,dialog}`, existing runtime/transport tests. Start at reviewed SHA. | Capture config/profile fingerprints, real event order, naturalness cues, generated/heard state, tool calls and legacy bytes. Retain clean conversation, short corrections and the two historical recovery families. | Run the four checks below and two-phase check; create new **failing-first** factory and native-mode reproductions for Step 1 against this baseline, attach expected failure and control output. Preserve original test and fixture hashes. | Reference only. Do not rerecord a golden to accommodate a change. |
| **1a. Repair media construction on the legacy path.** | `voice_runtime/telephony.py:build_media_serializer`, `voice_runtime/app.py:telephony_session` / `_run_call`, pinned serializer constructors. Depends on 0. | Construct Twilio, Plivo and Telnyx media-only with each SDK's `InputParams(auto_hang_up=False)`. Supply both Telnyx encodings in the SDK’s direction: `inbound_encoding` for serialize, `outbound_encoding` for deserialize. Once per admitted call, after recorder creation, record proposed `telephony_termination_unowned` with provider and session scope. End/cancel may close media but leaves PSTN leg termination unowned for these three providers. | Failing-first real factory tests for **Twilio, Plivo, Telnyx, Exotel, Vaani**. Cover malformed starts, correct direction with asymmetric PCMU/PCMA, serialized clear, zero SDK hangup attempts, and exactly one event for each affected call despite repeated end/cancel or media reconnect. Verify zero such events for the control providers and retain FreeSWITCH hangup/transfer tests. | Media repair is independent of v2. **Twilio, Plivo and Telnyx remain unqualified** until an owner approves provider hangup wiring (§8) and termination is verified. |
| **1b. Stop admitting the broken native Sarvam realtime `vad` mode.** | `voice_runtime/pipeline.py:build_voice_pipeline` decides, `build_stt_service` gets one new keyword. Depends on 0. Exact text in §11. | When `SARVAM_REALTIME_ENDPOINTING=vad` is requested, `build_voice_pipeline` selects `manual` plus local Silero once at admission, builds that topology, and records one event with requested mode, effective mode and reason. `build_stt_service` called directly keeps its behavior, because two existing tests pin it. No other behavior changes. The native repair (continuous ingress including the quiet samples the server endpoint needs, provider speech spans, owed finals) is part of Step 6c, because a repaired native mode on the legacy path would interrupt on the provider's voice activity alone, with no word gate and no echo evidence. | Failing-first test that shows today's native mode dropping every transcript (`no_vad_speech`) and forwarding no audio during playback. After the change: requested `vad` builds the manual topology with a local VAD processor, exactly one fallback event per call, transcripts flow, one turn owner. Manual and legacy-streaming calls are byte-identical. | Targeted fallback. Reverting the commit restores the old (non-working) native wiring. The flag keeps its default (`manual`). |
| **2. Freeze admission settings and prove tenant parity.** | `shared/turn_detection.py`, `shared/bot_config.py`, `shared/config.py`, proposed `voice_runtime/channel_profiles.py`, pipeline and offline harness. Depends on 1a–1b. | Resolve common → channel → explicit tenant → bounded per-call adaptation. Keep defaults/bounds in the shared schema. Preserve the current bot fallbacks, presence and stable snapshot. | Run the §7 profile-shape matrix through the existing and candidate resolver on both transports. Diff complete maps including false/zero. Assert a valid explicit tenant value wins over a different channel default. Verify fallback event + successful legacy admission on an invalid candidate policy. | Read existing JSON via the current resolver. No persistence change. |
| **3. Reserve external operations independently.** | `shared/orchestration/tool_executor.py:ToolExecutor.execute`, each actual workflow/transfer/handoff side-effect dispatch site, immutable result lookup. Depends on 0, independently reviewable from the turn controller. | Implement §3.4 reservation and reconciliation as a separate opt-in seam. Share a logical operation across replies and retries. On reservation-store failure, defer the effect or use an existing verified remote idempotency contract; never dispatch unprotected then retry. | Fake store atomic reservation + two concurrent workers, lost result, timeout before/after send, cancel/reconnect, duplicate callback and a separate authorized operation with identical arguments. Pin once-only business effects and spoken result. | Gate independently. No real store writes in this work. Keep existing legacy execution contract under baseline/shadow. Disabling reservations cannot release unknown sent operations for replay. |
| **4. Implement shadow only.** | New read-only `voice_runtime/turn_context.py`, proposed decision reducers, pipeline taps, delivery mirror, recorder/replay. Depends on 2. **Zero edits to voice_runtime/brain.py.** | Pull context on demand. Mirror decisions and heard evidence from frames, existing callbacks, recorder events and the read-only adapter. Unknown where evidence is absent. Run correlation off-thread. Only legacy emits effects. | Attach Step 4’s `git diff --stat` against its starting commit and `git diff --exit-code <step-4-base> HEAD -- voice_runtime/brain.py` showing zero changes. Keep ratchet green on every commit. Run both policies’ four byte checks and two phases, all five late-veto clock pairs, default/vetoed Flux final, four recovery traces, ask-kind clocks, zero-effect assertion and p99 loop comparison. | Disabling shadow affects only later admissions. Keep baseline traces byte-identical. |
| **5. Review evidence and exact enforce touch list.** | Local shadow report and [Step 5 enforcement addendum](TURN_OWNERSHIP_ENFORCEMENT_ADDENDUM_6A.md). Depends on 4 and §7 evidence. | Report mode-specific disagreements, labels/unknowns, prior deadlines, delivery parity and loop lag. For first-mode 6a list **each** effect site needing a grant by file, method, line and effect. Identify downstream sites covered by that grant. For each changed brain method specify the legacy/shadow pass-through (same original call, order, arguments and bytes), the enforced check, added/removed lines, before/after method count and grade of coverage. | Attach trace/golden results, calibrated windows, thresholds, rollback criteria and an explicit budget calculation against 11,772 lines / 267 methods and the two method ceilings in §3.1. Run the ratchet per commit. Claude must review the completed addendum before 6a–9 start. Extend it for each later mode. Missing evidence or a change that cannot fit stays deferred. | Evidence gate only. Any request for more ratchet budget requires a separate §8 decision. |
| **6a. Enforce local Silero + legacy Sarvam first.** | `barge_in.py`, `sarvam_stt.py`, `turn_stop.py`, `smart_turn.py`, controller, brain, TTS/sender. Depends on 3–5, the approved 6a grant-site list and this mode's qualifying evidence. | Only this row of §3.2 emits through the controller. Preserve flush/retry, mature naturalness, first word, working questions and identifier pauses. Enforce cancellation, recovery and EOT grants. | Local quiet-vs-TV stop, identical-text genuine vs returned speech, early/final-before-stop, `nahi` and contextual `haan`, missing final and both historical fixture families. Check byte parity on legacy/shadow, single clear, stale output and tool fence. | Per actual channel/mode opt-in. Roll back new admissions independently; finish pinned calls. |
| **6b. Enforce Sarvam realtime manual.** | `sarvam_realtime_stt.py`, local strategy/controller, ring/late-final association. Depends on 6a review and a reviewed manual evidence slice. | Apply manual row and keep manual utterance messages; matching bot words do not drop a corroborated correction. | Paired echo/double-talk with identical final, ring offsets, late valid final after stop, partial revisions, reconnect and late callback. Repeat common checks. | Manual mode only. Retain unaffected native path and manual legacy toggle. |
| **6c. Repair and enforce Sarvam realtime native `vad`.** | `voice_runtime/sarvam_realtime_stt.py:RealtimeSarvamSTTService`, external proposals, controller/brain. Depends on 1b, 6b review and reviewed native evidence. | First repair the native adapter under the controller: continuous real ingress at the expected cadence including quiet samples, provider speech start/end and owed final per episode and connection, onset preserved while the bot speaks, state cleared on reconnect, no dependence on local VAD. Then consume proposals as evidence, qualify current generation/episode, emit once; fallback callers use their actual mode. | Paired start/partial/end/final permutations, returned output vs caller repeat, omitted optional data, no local VAD, continuously forwarded onset and one authority. Repeat common checks. | Select native only. Calls without this approved mode keep the Step 1b fallback to manual. |
| **6d. Enforce Flux.** | `deepgram_stt.py` handlers and pinned external stop, controller/brain. Depends on 6c review and reviewed Flux evidence. | Replace direct broadcasts at their source. Apply §3.2 short stop/wait and correction rules, preserve eager/resumed speculation and final dispatch. | Paired default Flux single-final `rukiye` (accept) and timely measured echo veto (no cut), late veto at legacy accept time, plus one-word Updates/End with TV, genuine stop, backchannel and answer, duplicate revision, word times missing, pending start when bot stops and stale eager. Repeat common checks. | Single Flux profile opt-in. Other provider modes retain their pinned policy. |
| **6e. Enforce segmented STT.** | `services.py:EchoSTTService.run_stt`, local strategy, segment association/controller. Depends on 6d review and reviewed segmented evidence. | Preserve segment head, keep current episode across slow batch result, and safely consume late finals. | Identical audio shape with quiet genuine/TV, delayed/failed segment, correction/head-word integrity, obsolete generation, late result after next turn. Repeat common checks. | Select each qualified actual transcriber/channel combination. Roll back independently. |
| **7. Enable optional neutral repair on qualified modes.** | §5 source branches, existing phrase resources, workflow/brain repair port, output delivery. Depends on chosen 6-mode review, shadow opportunity labels and separate budget gate. | Coalesce only eligible generic recovery, preserve critical/pending ask and existing business repair behavior. Specific diagnoses remain shadow. | Score eligible/suppressed opportunities, missing-STT/`wf_repeat`/`clarify` and delivered silence-ladder shared cooldown, one handoff charge, retry, hold, route change, resumed speech and exhausted budget. | Per-mode optional selector and tenant opt-out. Switch off for subsequent calls. |
| **8. Extend existing tenant controls and rehearse rollback.** | `shared/turn_detection.py` → `voice_runtime/pipeline.py`, `shared/bot_config.py`, existing tenant router/JSON and Studio `TurnDetectionTab.tsx` / `turnDetectionTransfer.ts`. Depends on 2, Step 5 review and the relevant approved behavior. | Add opt-in patience, responsiveness, guidance opt-out and approved wording IDs through the existing schema, following `identity_reask_before_entry_enabled`. Keep all 46 fields tenant-writable. Save complete sparse drafts using the current PUT. Verify typed controls round-trip without changing numeric maps. | Test normal Studio save/import/reset, schema validation, all 46 save/load pairs, two transports, explicit false/zero and §7’s system default, Recommended and custom shapes covering all 25 observed override keys. Equal legacy maps before and after. Pin active calls during a tenant edit. Use fake persistence only. | Existing JSON and route remain in service. Disable new behavior for new admissions. Preserve custom settings and exports for rollback. |
| **9. Qualify each channel or leave it shadow-only.** | §7 metrics/replay, `tests/integration/test_natural_conversation_audio.py`, `tests/perf/test_turn_latency.py`, client and device evidence. Depends on prior mode review and measured holdout. | Deliver local report per mode, codec, path and known route. Establish behavior across real hardware only on authorized controlled calls with synchronized far-end capture. | Repeat two-phase, goldens, clean naturalness/tool history, matched-pair control and labeled audio suites, loop/memory concurrency and rollback; publish counts, unknowns and failures. | Promotion remains an owner decision. No code push, production settings, deployment or restart in this plan. |

**Common evidence packet for each implementation step.** Record commands, input/recording hashes, dependency and profile versions, per-mode decision and wire traces, failures and the scope of each check. Run all four byte comparisons on legacy; from Step 4 run the same comparisons under *both* injected policies and retain both results. Do not regenerate fixtures. The policy test harness must prove the selected policy actually ran. Golden harnesses which directly instantiate a brain must be supplemented by an assembled-pipeline replay proving shadow was invoked and emitted zero effects. In paired runs compare actual ordered output bytes/events, workflow/operation count, ordinary history and naturalness cue timing outside the separate shadow telemetry sink.

~~~bash
env/bin/python -m tests.golden.brain.record --check
env/bin/python -m tests.golden.assembly.record --check
env/bin/python -m tests.golden.reply.record --check
env/bin/python -m tests.golden.dialog.record --check
env/bin/python -m pytest tests/unit tests/golden -m "not timing" -q
env/bin/python -m pytest tests/unit tests/golden -m timing -q
~~~

Run the ordinary and timing phases separately on an otherwise idle machine per `docs/TESTING.md` and the common rules, with one traceable run per tested selector. Dispatch counts and control frame ordering are exact assertions. Compare naturalness timings with a fake clock under deterministic fixtures and with distributions for real audio. For **every STT mode**, pair the same words/frames under different source and presented-question context, prior to/at/after candidate expiry, including no optional signals. Assert both fallback decision *and timestamp*, no extra confirmation, one heard/turn update, and exact retained caller samples. Event-only fixtures validate control even on a mode lacking the real-call evidence to qualify it.

## 7. Acceptance scenarios and measurement plan

Run three complementary assessments. **Event/integration tests** use the real processor wiring, pinned adapters with recorded or fake provider events, a controllable clock and observable socket/queue/actions. They establish control correctness. **Audio replays** feed synchronized raw caller and outgoing reference from the actual path, preserving rate, jitter, clears and timing. Use fixed provider transcripts/events for paired controller comparisons and separately evaluate fresh STT for audio-dependent behavior. Mark synthetic mixtures and post-gate-only cases. **Device calls** use controlled, authorized endpoints with a synchronized far-end observation. They establish audible stop, route and hardware claims. Record source and uncertainty for every clock/label.

| Scenario | Observable acceptance | Evidence |
| --- | --- | --- |
| Clean conversation, greeting, carry-on before first reply, workflows, hold and closing | Same meaningful caller turns, business outcomes, actual actions, natural pause distribution, cue eligibility and critical-content suppression. No quality warning. Confirm filler/ambience cannot take the main floor. | Golden + event + clean audio, browser and representative phone test calls |
| Echo alone / echo plus real “stop” / caller repeating a name or amount the bot spoke | Echo alone cannot cancel or enter history as caller. Genuine interruption yields once, keeps the opening word and correction even with matching text. Rejecting echo must preserve near-end audio in double talk. | Aligned reference, raw audio and independently labeled controlled calls. Sweep delay, attenuation, clipping and jitter |
| TV with fluent valid transcripts or keywords, during output and while listening | No false clear, turn commit or workflow effect in labeled background-only cases. Quiet caller with louder TV can answer or interrupt. Mixed ambiguous cases stay uncertain and retain the default decision and existing repair options without adopting the loud voice. | Raw mixtures at varied relative levels, TV-only negatives, post-gate limitations, labeled real calls |
| Short contextual speech | “Haan” answers a presented question and “haan/ji” as an explanation backchannel leaves playback running. Directed “nahi/rukiye/stop” as genuine corrections are accepted. Same words from TV or a recording announcement do not bypass evidence. | Matched pairs with identical texts and different playback/ask context across local, provider and segmented paths |
| Incomplete turn and slow clear caller | Hold mid-number, address, name, list, hesitation and self-correction. Preserve all fields, dispatch once on completion. Prompt short yes/no answers promptly. Continuous credible speech holds the floor. Continuous noise cannot keep renewing the deadline. Slow clear speech gets no volume guidance. | Event deadlines, raw audio annotated with last voiced sample and thought boundaries, per-language golden workflow tests |
| Weak, noisy or unclear input and multiple participants | Weak but understood → normal response. Weak + persistently unintelligible, masking or overlapping voices → neutral wording only in an eligible existing repair slot. Record the supported cause in shadow. Valid participant handoff → normal turn. A low-confidence-only case gets no volume diagnosis. | Annotated audio plus healthy/failing provider controls, multi-person calls, quality scheduler unit tests |
| Headset, speakerphone, Bluetooth and mid-call route change | On labeled devices measure missed/false interruptions, first word and stop. On change invalidate incompatible alignment/calibration, keep business state and warning budget. On unobservable routes emit unknown and continue. | Actual test phone/browser, known handset/BT accessory, route log and synchronized remote recording. A synthetic echo test cannot verify hardware route. |
| Delayed/failed STT, blank final, out-of-order revisions, repeated identical speech | Missing final never resumes an old answer by itself. Recover/tie eligible late valid final to its input episode once, including first-word fragments and trailing finals after output cancel. Same words in a distinct new episode remain valid. Expired/misattributed callbacks cannot run earlier actions. | Sarvam legacy/manual/server sequences incl. reconnect, Flux Update/Eager/Resumed/End, segmented REST, provider failure and controlled clock permutations |
| Duplicate start/stop/clear, stale TTS, dropped ack, canceled pause, closing and action race | One logical acceptance/clear, no writes from the retired generation, no old clear over fresh playback, no repeated old-generation bytes or duplicate delivery of the §3.4 stored-text obligation, no resume while caller/terminal/newer turn owns the floor. Honest history on partial/unknown delivery. One external action including when canceled between remote send and local result. | Event permutations with blocked network writer/fake provider, delayed ack after clear, same-text adjacent generations, filler, REST, streaming and client tests. Verify per-transport clear signal and record unsupported effect |
| Guidance scheduling | No prompt on a single blip, clear slow caller, privacy/hold/closing or pure STT outage. One pending prompt across categories. Shared cooldown, charged delivered count, hard total budget. Cancel before send on resumed caller or recovered audio. No phantom history or double charge. | Virtual clock/budget boundary tests and replay of opportunities including eligible but suppressed prompts |
| Isolation, tenant-write compatibility and rollback | Compare both complete browser and telephony maps before/after resolution using offline fixtures for absent/system default, Recommended and each anonymized custom stored-profile shape. Cover the union of 25 overridden keys reported in §9, including explicit false, zero, explicit default and absent keys. Compare every existing field and verify each of the 46 can still be saved/reloaded. Test identical IDs on two concurrent tenants and two calls sharing one tenant. An edit affects new calls only. | Build fixtures from sanitized shape/key manifests (no tenant secrets or database writes). Use the old resolver as oracle, current full-payload PUT against a fake session, Studio save/import/export, cache hit/miss and pinned-call rollback. Record exact key-set coverage. The 25-key manifest is in §4.2 and comes from the local development database. Synthetic all-46 sweeps are supplementary. Parity for DEMO and production profile shapes stays unverified until the owner supplies their manifests. |

**Sampling and labels.** Freeze baseline commit/config/dependency versions and record candidate version, profile, device provenance and timing reference. Split by call/participant/room or source recording, with separate tuning and untouched evaluation groups. Never put windows from one call in both. Label intentional directed interruption, acceptable backchannel, background/echo alone, double talk, onset/end of usable speech, intended completion, whether the question was presented, intelligibility, quality opportunity/cause and evidence of audible cut. Review ambiguous windows with a second listener who does not see the model decision. Keep adjudicated and unknown counts separate. Report per provider/mode, codec/transport, locale, short vs long input, relative caller level, route and missing evidence. Add sample counts and coverage. Use local private assets under existing conventions and scrub new shared fixtures.

| Metric | Same calculation for legacy and candidate | Acceptance / reporting |
| --- | --- | --- |
| False interruptions | Wrong committed output cuts / labeled non-interrupting overlap episodes, plus false cuts per bot-speaking minute. Count audible false provisional pauses separately, with duration. | Target fewer false cuts on echo/TV slices without masking misses. Report count, rate and paired difference. Include TV accepted as caller / labeled background-only listening windows. |
| Missed genuine interruptions | Directed interruptions without a timely accepted stop / labeled genuine interruptions while output is audible. Predeclare the acceptable stop window by channel. Count late and absent stops separately. | Report short, quiet and double-talk recall. Report N/A with zero labeled positives. Do not count a held-but-eventually-accepted user transcript as a timely stop. |
| Premature EOT | Caller turns committed before the labeled thought boundary / labeled caller turns. Also count false spoken starts, premature business commits and merge/repair occurrences. | Check identifier/address completion, short answers and slow cadence separately. Track excess wait after finished thoughts as a countermetric. |
| Interruption-to-audible-stop latency | From manual near-end directed onset to last old-generation audio at far-end render (ms). Also break down onset → candidate → accept → clear sent → observed stop. | Report p50/p90/p95, misses/timeouts separately, routes and observation coverage. If only server data exist, label local-stop or clear-send proxy and leave audible latency unknown. |
| Response latency | End of caller thought/last voiced audio → first audible substantive response (ms). Separately time first filler, STT final, policy commit, LLM, TTS and first wire/render. | Same distribution on baseline/candidate for clean, short, hesitant and provider-mode slices. A fast filler cannot hide a slower answer. |
| Caller onset loss | From annotated first usable near-end sample to first retained/forwarded corresponding sample (ms). Count first-word/digit deletions or duplications / labeled onsets. Separate capture loss, STT omission and transcript filtering. | Synthetic marker/sample fixtures require zero lost/duplicated expected samples within the supported buffer. Real audio uses annotated confidence, first-word accuracy and p50/p95 lost ms. |
| Inappropriate or repeated quality prompts | Incorrect diagnosis or prompt during understood speech / delivered quality prompts, plus prompts per clean call and per call overall. Repeated/over-budget/cooldown violations, caller-overlap and prompts after recovery counted separately. Also report appropriate delivery / independently labeled eligible opportunities. | Baseline includes existing equivalent repeat/re-ask behavior, with reason recorded separately. Zero deterministic budget/cooldown/race violations. Avoid reporting 100% precision if no prompts were issued. |

**Decision rule for review.** Freeze numerical performance margins per channel after baseline measurement and before viewing candidate holdout results. Use paired counts and confidence intervals clustered by call (and percentiles with denominators). Size the holdout for both labeled background *and* genuine overlap. Require improvement in false cuts on the intended adverse slices and a pre-agreed non-inferiority bound on genuine-interruption misses, premature endpoints, clean-call response latency, onset loss and inappropriate prompts. If either bound is inconclusive, collect more labels or keep that slice shadow-only. Require zero duplicate external actions, stale generation writes after the local stop fence, unauthorized replays, cross-call leaks and deterministic guidance-limit violations across event permutations. Estimate old audio already beyond the fence separately and verify its clearance on hardware. Have Claude inspect failing traces as well as aggregate metrics. A channel with unverified remote clear cannot pass an audible-stop claim.

**Existing validation to reuse.** Start with `tests/unit/test_barge_in_short_finals.py`, `test_confirmed_barge_in_trailing_final.py`, `test_turn_endpointing.py`, `test_sarvam_realtime_echo_guard.py`, `test_deepgram_flux_stt.py`, `test_echo_reference.py`, `test_background_replay.py`, `test_playback_pause_transport.py`, `test_transcript_playout.py`, `test_tool_executor.py` and `test_tenant_turn_detection.py` in that directory. Add mode-specific production-entry wiring cases to the existing pipeline suites. Run client queue and Studio transfer tests, golden understanding/dialog/reply/assembly, natural-conversation audio, call-recording timelines, filler and telephony control tests. Keep the repo's normal and wall-clock timing runs separate. Cross-check legacy semantics against [November's proposal](TURN_DETECTION_APPROACH_REVIEW_2026-11-26.md), [brain refactor constraints](architecture/brain-refactor-steps.md) and [test guidance](TESTING.md).

### 7.1 Event-loop and concurrency gate

Run legacy and shadow on identical warmed hardware, workers, codec chunk sizes, trace order, mocks, duration and concurrency, then repeat in reversed order. Test one call, a representative concurrent batch and the declared worker-capacity target, including interleaved tenants and simultaneous overlaps. Record the actual concurrency and duration in the report. Run these comparisons separately from the ordinary/timing test suite. Sample event-loop lag as max(0, actual monotonic callback time minus its scheduled time) in ms on a fixed periodic schedule. Report sample counts, p50/p95/p99/max, CPU, RSS, queue depths, dropped analysis jobs, media gaps and baseline/candidate latency. Shadow/enforce p99 loop lag must be no worse than legacy at each tested concurrency. Repeat noisy runs; inconclusive comparisons keep the mode in shadow.

Run heavy reference correlation/resampling and speaker scoring off-thread in a bounded worker pool with per-call sample/epoch tags, bounded queues and stale-result discard. Never block media dispatch waiting for a result. Saturation drops the analysis job, exposes the missing feature and uses L. Count these losses and verify that no PCM, callbacks, settings or history leak across calls. Retain onset, wire and outstanding-task checks during overload and teardown. Tune against clean as well as adverse calls; a gain on echo-only samples cannot conceal worse genuine overlap or loop lag.

## 8. Open owner decisions and missing validation

| Decision owner | Open decision | When it matters |
| --- | --- | --- |
| Product/platform owner | **Decided 2026-12-06:** tenant write access to the existing fields is retained (§4.1, owner decision). Only a proposal to move one named field out of tenant control comes back to the owner. | Closed. |
| Product and voice-runtime owners | Which explicitly non-equivalent profiles (e.g. pure VAD or mandatory multiword floors) may migrate, and acceptable per-channel trade-offs for missed genuine stops, false cuts, response latency, onset loss and prompt burden. Freeze non-inferiority margins before holdout. | Before the corresponding measured enforcement addendum. |
| Runtime/telephony owner | Decide whether to authorize separate scoped provider credentials and SDK hangup integration for Twilio, Plivo and Telnyx. Assign credential ownership and verify exactly-once termination on an authorized endpoint before qualifying each provider. Select devices for audible-stop measurements. | These three have no termination owner after the media-only fix. This decision is outside Step 1a. |
| Platform/data owner | Authorize any future real operation-reservation store and designate reconciliation for sent operations whose outcome remains unknown. | Before any real persistence or external operational change. Local fake-store validation can proceed. |
| Reviewer and owner | If a named enforcement site cannot fit the existing core ratchet, review the extracted alternatives, exact shortfall and impact before considering any ceiling change. | Only upon a documented Step 5 shortfall. No increase is assumed. |

There is **no blocking question for this planning revision or the first offline implementation step**. The current corpus has zero confirmed genuine-overlap positives. The paired TV-with-valid-transcript/quiet-caller slice also has zero confirmed examples in this frozen corpus. Aligned pre-gate/raw double-talk recordings and controlled device calls with far-end timing are still needed. Obtain these for the relevant channels before claiming promotion; unavailable SNR, confidence, lag, route, remote clear or rendered cursor remain unknown. The new selector, controller, shadow report, reviewed enforcement addendum and candidate performance results are future deliverables.

## 9. Review of Revision 2 (Claude, 2026-12-06)

**Verdict: PLAN_REVISION_REQUIRED.** Revision 2 answers the eleven instructions of the first review and its facts hold. Seven points remain. Six are precision gaps that would force the implementer to invent rules. One (R1) is the owner's decision, which Revision 2 was written without.

**What I checked against the code at `12862fa6`.**

- §3.3: all 194 symbols named in the 27 inventory rows exist in the named files. Every test file named there exists.
- §3.4: the eleven named tests exist.
- §1: the three golden recordings have the stated sizes (995,483 / 1,168,110 / 7,607,579 bytes).
- §3.1: `shared/orchestration/delivery.py:delivery_instructions` and `voice_runtime/frames.py:STTFinalMissingFrame` exist.
- §3.5: `IdentifierCapture.hold_delay` and the 120 s capture lifetime exist. The kind list is incomplete (R5).
- §1 Telnyx note: correct. In the pinned SDK `inbound_encoding` is used in `serialize` and `outbound_encoding` in `deserialize`.
- §1 zero-input note: correct. `RealtimeSarvamSTTService.run_stt` never sends exact-zero audio, so a native `vad` repair has to restore the silence the server endpoint needs.
- Not re-run by me: Codex's in-memory Sarvam probe and its 95-test run. I ran the eleven files of §7 "Existing validation to reuse" plus the ratchet on the same commit: 287 passed.

**Required changes for Revision 3.** Replace text in place. Do not append a second copy of a section. Keep §0 as a short changelog that maps R1–R7 to the changed sections.

**R1. Ownership follows the owner's decision (§4.1, §4.2, §4.3, Step 8, §7 isolation row).**

- Why: §4.2 gives 38 of 46 fields to platform or channel and §4.3 says "No tenant numeric override". The owner decided otherwise (§4.1, owner decision). The code already calls three of those fields tenant opt-ins (`voice_runtime/pipeline.py` lines 1232, 1310, 1313). In the local database 14 of 50 tenants store a profile, 8 of them custom, and 22 of the 25 fields they override are fields the table would lock.
- Change:
  1. In §4.2 replace the column "V2 owner" by "Default comes from" (platform or channel). Add one sentence above the table: every row stays tenant-writable.
  2. One source for defaults and bounds: `shared/turn_detection.py`. A channel profile may carry capability facts and a channel default. It imports bounds from the schema and never overrides an explicit tenant value.
  3. Precedence everywhere: common default, then channel default, then explicit tenant value inside the common bounds, then bounded per-call adaptation.
  4. New tenant-facing choices (patience, responsiveness, guidance opt-out, wording) are added as new fields of the existing schema, the way `identity_reask_before_entry_enabled` was added: `shared/turn_detection.py`, then `voice_runtime/pipeline.py`, stored in `TenantSetting.turn_detection`, shown in the existing Studio tab.
  5. Remove from the required scope: the `TenantSetting.turn_policy_v2` column, the version-aware endpoint and the partial-update PUT. The existing PUT keeps replacing the whole sparse profile, which is safe because Studio keeps sending every field. If Codex still sees a need for one of the three, it goes to §8 as a proposal with the reason.
  6. Controller internals that are mechanics (ring bytes, candidate caps, reason codes, policy version) stay common. Say so in one line with the reason, so that "no tenant override" applies only to those.
- Verify: for every stored-profile shape (system default, recommended, custom with the 25 overridden fields) the resolved maps are identical before and after, on fixtures built from the shapes, with no database write. Every field a tenant admin can save today can still be saved.

**R2. Bind the evidence words to signals, and say what the candidate window bounds (§3.2).**

- Why: "attributable", "caller-linked", "corroborated", "independent ingress speech evidence", "measured non-echo near-end activity", "qualified", "trusted cadence" and "credible caller sample" decide the outcome and are not defined. With the default configuration (echo reference off, speaker evidence off, background guard off) rule S may never be satisfiable, and then `rukiye` or `stop` stays unusable on Flux, which accepts only a word count today (`voice_runtime/deepgram_stt.py:209-222`). Separately, the table gives up to 1200 ms per candidate without saying whether an accept that legacy would make can be delayed.
- Change:
  1. Add a glossary table: term, the function that produces it (existing, or a named new pure function), unit, availability per mode, availability under the default configuration, value when unavailable.
  2. State that under the default configuration rule S is not stricter than the existing local short-final rule (`WordConfirmedBargeInStrategy._short_final_reason` with `ConversationBrain._short_barge_in_context`): word class from the brain context, speech activity in the same episode (gate-open span, local VAD span or provider speech span), and no positive veto.
  3. State in one sentence what "Maximum candidate ms" bounds: the lifetime of a v2-only S candidate and of a provisional park. An accept that legacy makes is never deferred. A veto computation that has not returned at that moment counts as unavailable.
- Verify: per mode, a fixture where the veto job returns late shows the stop at the legacy time. A Flux fixture with a single final `rukiye` under the default configuration is accepted. The same word with a positive echo veto is not.

**R3. `brain.py` is exactly at its ratchet ceiling (§3.1, §3.3, Steps 4 to 6).**

- Why: `tests/unit/core_ratchet_baseline.json` holds 11,772 lines and 267 methods for `voice_runtime/brain.py`, and the file has 11,772 lines today. One added line or method fails the test. §3.1 says "Publish immutable copies at existing state transitions", which means edits inside the brain, and §3.3 marks about sixty brain methods as "Moved" while legacy must stay byte-identical.
- Change:
  1. Step 4 (shadow) edits no line of `brain.py`. The context projection is a read-only adapter in a new module that reads existing brain state on demand, the way `pipeline.py:1413` already passes `brain._short_barge_in_context`. If one line cannot be avoided, list it with the line that is removed for it.
  2. The Step 5 addendum must contain the brain touch list for the first enforce mode: each effect site that gets a grant check, the pass-through default that keeps legacy byte-identical, the line and method budget, and how the ratchet stays green. A wish to raise the ceiling is a §8 item for the reviewer and the owner. It is not assumed.
  3. Replace the push wording in §3.1 accordingly.
- Verify: `git diff --stat` of Step 4 shows no change to `voice_runtime/brain.py`. `tests/unit/test_core_ratchet.py` passes at every commit.

**R4. Critical statement: predicate and text come from existing data (§3.4).**

- Why: "a newly composed, localized declarative sentence" has no composer. A model would add a call and could invent content. A template would need new language resources in core.
- Change:
  1. Predicate: the cut reply belongs to a turn with `OpenTurn.workflow_side_effects` true, or to a turn that reported a tool result, and the existing heard rules say it was not heard.
  2. Text: that turn's own stored reply text, delivered once, delivery only, joined to the next output. A repair prompt counts as the next output. No model call.
  3. Add a table with the exact expected bot utterances under enforce for four traces: `cv_c337303f00bb` (docket confirmation cut, final missing), the 2026-09-23 announcement that cut the greeting, a missing final while the reply keeps playing, and a provisional pause that ends without commit.
- Verify: policy-specific copies of those traces assert the utterance sequence, one delivery of the fact, and no replay when the predicate is false.

**R5. Ask kinds and their conditions (§3.5).**

- Why: the kind `hub` is missing. It exists (`shared/orchestration/deterministic_answers.py:56`) and the brain tests for it at `brain.py:5830`. The column "When the extra applies" names conditions (unfinished option, missing time component, incomplete name or address) without a detector.
- Change: list every value `PendingAsk.kind` takes at runtime, `hub` included. Bind each condition to an existing function (`utterance_looks_complete`, `ends_with_continuation_cue`, `is_short_complete_reply` in `voice_runtime/endpointing.py`, `IdentifierCapture.hold_delay`) or to a named new pure function with unit tests. Where no deterministic detector exists, the extra is 0.
- Verify: one virtual-clock test per kind and condition.

**R6. Step 1a: say who ends the call (§6).**

- Why: the step leaves the choice open ("only if host control demonstrably ends that leg"). The code settles it: host-side termination exists only for FreeSWITCH (`voice_runtime/app.py:752`, `hangup_channel_soon`). For Twilio, Plivo and Telnyx nothing ends the leg unless the SDK serializer does, and it has never been constructed successfully in this build.
- Change: Step 1a constructs the three serializers media-only, records one event that termination has no owner on that provider, and lists the three providers as not qualified. Wiring provider credentials for hang-up becomes a §8 item for the owner. Keep the five-provider factory tests.
- Verify: the factory tests, plus one test that the event is recorded once per call.

**R7. Scope of readiness and a status board (header, §6).**

- Why: Steps 6a to 9 depend on measurements that do not exist yet. An approval of the whole table would approve rules nobody has measured.
- Change: state at the top of §6 that this plan can be approved for Steps 0 to 5, and that Steps 6a to 9 start only after the Step 5 addendum is reviewed. Add a status board at the top of §6 with the columns Step, Status, Commits, Reviewed, one row per step, all `TODO`.
- Verify: the board exists and the header names the branch `turn-ownership-audio-quality`.

**Optional.** In §5, let a silence-ladder prompt anchor the shared cooldown as well, so that a quality prompt does not follow it within seconds.

**Hand-back.** Edit only this file. Do not commit: Claude commits the revision after reading it. Set the status line to `READY FOR REVIEW · Revision 3` and stop.

## 10. Review of Revision 3 (Claude, 2026-12-06)

**Verdict: PLAN_READY_FOR_IMPLEMENTATION, for Steps 0 to 5.** The effective plan is this file as Revision 4: Codex's Revision 3 plus the five reviewer's edits below. Steps 6a to 9 are not approved. Each starts only after the Step 5 addendum is reviewed (§6, scope of approval). This verdict is about the approach. Every implemented step still gets its own code review. Implementation starts on the owner's instruction, not on this approval.

**What Revision 3 did with R1 to R7.**

| Item | Result | Checked how |
| --- | --- | --- |
| R1 ownership | Done. All 46 rows tenant-writable, defaults and bounds in `shared/turn_detection.py`, tenant value over channel default, no new column, endpoint or PUT semantics. | Read §4.1 to §4.3 and Step 8. `compactOverrides` and the whole-profile save exist in `TurnDetectionTab.tsx` (lines 77, 223). |
| R2 evidence glossary | Done. Seven terms bound to producers. Default rule S needs word class from the brain, one speech span and an audible target. A legacy accept is never deferred. | `_SHORT_FINAL_VAD_LOOKBACK_S` is 2.0 (`barge_in.py:103`). `CallerAudioGate.last_speech_at` and `speech_snapshot` exist. |
| R3 ratchet | Done. Step 4 edits zero lines of `brain.py`, context is pulled through a new read-only adapter, Step 5 carries the enforce touch list and budget. | Baseline and file both at 11,772 lines and 267 methods. |
| R4 critical statement | Done, with one correction (edit 2 below). Predicate from `OpenTurn.workflow_side_effects` or a same-turn `tool_executed`, text is the stored reply, no model call. | `turnSideEffects` is read at `brain.py:9626`. `tool_executed` is recorded at `brain.py:9265`. The docket fixture strings match `test_demo_call_runtime_regressions.py` and the Hindi `wf_retry_prefix`. |
| R5 ask kinds | Done. Eight kinds including `hub`, every condition bound to an existing function or a named pure function, zero extra where nothing deterministic exists. | `ask_answer_shape` exists (`ask_resolution.py:449`). |
| R6 termination | Done. Media-only construction, one `telephony_termination_unowned` event, three providers unqualified, credentials are a §8 item. | Matches `app.py:752`. |
| R7 scope and board | Done. | Header, §6. |

**Reviewer's edits in Revision 4.**

1. **Invariant restored (§3.2).** Revision 3 replaced the paragraph that held it by tables. The sentence is back: absence of evidence gives the legacy outcome, only positive measured evidence vetoes, no single signal decides.
2. **Recording notice (§3.4, first trigger and second trace).** Revision 3 expected no speech after a notice cut a reply. Legacy speaks the reply again (`test_final_inside_the_open_turn_resumes_when_the_turn_closes` asserts it), and that fix exists because callers heard a cut reply followed by silence. A final that is entirely a known notice is positive identification of a non-caller source, so enforce re-delivers once, as legacy does. A notice fused with caller words re-delivers nothing.
3. **Missing final (§3.4, second trigger).** The row said "starts no replay or new question" while its own trace speaks the repeat prompt. The row now says what the trace says: the existing repeat prompt is spoken at the quiet boundary, and the cut reply is prepended only under the critical predicate.
4. **Sarvam native `vad` (Step 1b, Step 6c, §3.2, §3.3).** Revision 3 repaired the native mode on the legacy path. A working native mode there would interrupt on the provider's voice activity alone: no word gate as Flux has, no echo evidence. That is the pattern this plan exists to remove. Step 1b is now the admission fallback to manual with one event. The native repair moved into Step 6c, under the controller.
5. **Override manifest (§4.2, §7).** The 25 overridden keys and their tenant counts from the local database are recorded, so the parity fixtures of Steps 2 and 8 do not wait for it.

**Known cost of the approach, to be measured in Step 5.** Under enforce, a reply that was cut, whose final is missing and that is not a critical statement is not spoken again. The caller gets the repeat prompt and the pending question. Legacy speaks the whole reply again. The Step 5 report must count these episodes in shadow and show, for each, what legacy spoke and what enforce would speak, so that the owner sees the difference before any mode is enforced.

**Not verified by this review.** Codex's in-memory probes were not re-run by me. Remote clear, audible stop, device routes, DEMO and production profile shapes, and every acoustic threshold are unmeasured, and the plan says so. The candidate windows in §3.2, the patience caps in §3.5 and the guidance numbers in §5 are trial values.

**Line for Codex when the owner wants implementation to start:** `Read docs/TURN_OWNERSHIP_AND_AUDIO_QUALITY_PLAN_2026-12-06.md and do the next step on the status board in section 6. One step, then set it READY FOR REVIEW and stop.`

## 11. Implementation: protocol, step texts, reports and reviews

**Owner's instruction, 2026-12-06:** Claude hands the steps to Codex and reviews each one. This covers Steps 0 to 5. Steps 6a to 9 stay behind the Step 5 gate (§6).

**Owner's instruction, 2026-12-07** (after the gate): "abhi plan jo bana hua hai use follow karo aur kam ko aage badho, codex ka kam pura karana hai" — follow this plan as written and continue the work with Codex. The first step after the gate is Step 5b, the observer cost reduction that the Step 5 review recommends. The evidence gates of §6 and the addendum stay in force: no mode is admitted under enforcement until its evidence qualifies it. The record of the owner's real-line shadow run is at the end of this section.

**Protocol for every step.**

1. Work only on the local branch `turn-ownership-audio-quality`. No push, no deploy, no database write, no service restart, no SSH.
2. Do exactly one step: the first row of the §6 board that is `TODO` or `CHANGES REQUESTED`. Set it to `IN PROGRESS` when you start.
3. Follow the step text in this section. Where it and the §6 row differ, this section wins. If the text is wrong or cannot be done as written, do not improvise: set the row to `BLOCKED`, say why under the step's report, and stop.
4. Do not commit and do not stage. Claude commits after the review, one commit per logical change. In your report, group the changed files by logical change so the commits can be cut that way.
5. Do not edit or delete an existing test. Do not change `voice_runtime/brain.py` unless the step text names the lines. Do not touch tenant folders.
6. Keep the tree shippable: with your change the fast check and `tests/unit/test_core_ratchet.py` pass. Run only the checks the step text lists, plus (added after the Step 4a review) every test that reads the source text of a file you changed: search `tests/` for `read_text()` and `getsource(`. Today that means `tests/unit/test_pipecat_112_followups.py` for `voice_runtime/pipeline.py`, `voice_runtime/app.py` and `voice_runtime/gateway.py`, and `tests/unit/test_opening_flow_prewarm.py` for `voice_runtime/app.py`. Claude runs the full two-phase check in the review.
7. When done, write `### Step N: report (Codex)` at the end of this section: files by logical change, commands with their results, anything you are unsure about. Set the row to `READY FOR REVIEW` and stop.

### Step 0: text

Tests only. No runtime file changes.

**Do.**

1. Create `tests/unit/test_media_serializer_factory.py`. Call the real `voice_runtime.telephony.build_media_serializer`.
   - Passing today, no marker: Exotel and Vaani with a valid start message, FreeSWITCH default and `transport="audio_fork"`, and one malformed start (missing stream identifier) per provider that raises `ApiError`.
   - Twilio, Plivo and Telnyx with a valid start message, one test each, marked `@pytest.mark.xfail(strict=True, reason="Step 1a: media-only construction")`. Each asserts what Step 1a must deliver: the result is a `FillerSafeSerializer`, its `delegate` is the SDK serializer of that provider, and the delegate was built with `auto_hang_up` false. The Telnyx test also asserts both encodings are set on the delegate.
2. Create `tests/unit/test_sarvam_native_vad_admission.py`.
   - Passing today, no marker: with endpointing `vad`, a `RealtimeSarvamSTTService` built the way `tests/unit/test_sarvam_realtime_stt.py` builds it returns `no_vad_speech` from `_transcript_drop_reason` for a final when no local VAD frame arrived. This documents why the mode is not admitted.
   - Marked `@pytest.mark.xfail(strict=True, reason="Step 1b: admission fallback to manual")`: with `sarvam_realtime_stt` on and `sarvam_realtime_endpointing` set to `vad`, `build_voice_pipeline` for a Sarvam `saaras:v4` bot builds a pipeline that contains a `VADProcessor`, whose `UserTurnProcessor` does not use `ExternalUserTurnStrategies`, whose STT service reports `endpointing == "manual"`, and whose recorder holds exactly one event `stt_realtime_endpointing_fallback` with `requested="vad"` and `effective="manual"`. Build the pipeline the way an existing test does (`tests/unit/test_identity_reask_before_entry.py` or `tests/unit/test_opening_flow_prewarm.py`).
3. `strict=True` matters: Steps 1a and 1b remove the markers, and a marker left behind fails the suite.

**Run and report.** The two new files. The four `--check` commands of §6. `env/bin/python -m pytest tests/unit/test_core_ratchet.py tests/unit/test_sarvam_realtime_stt.py tests/unit/test_providers_and_audio.py -q`. Report the SHA-256 of the four golden recordings.

### Step 1a: text

**Do.**

1. In `voice_runtime/telephony.py:build_media_serializer`, construct the Twilio, Plivo and Telnyx serializers with that SDK class's `InputParams(auto_hang_up=False)`. Keep `FillerSafeSerializer` around each. For Telnyx keep `outbound_encoding` from `start.media_format.encoding` as today (the SDK decodes received audio with it) and pass `inbound_encoding` (the SDK encodes sent audio with it): the same value, default `PCMU`.
2. Add a small pure function in `voice_runtime/telephony.py` that says whether a provider has a termination owner in this build: false for `twilio`, `plivo`, `telnyx`. In `voice_runtime/app.py`, after the recorder for the call exists, record `telephony_termination_unowned` with the provider once per call when it is false. Nothing else in the call flow changes.
3. Remove the three `xfail` markers of Step 0. Add tests: the event is recorded exactly once for each of the three providers and never for FreeSWITCH, Exotel or Vaani; serialization of an `InterruptionFrame` yields that provider's clear message; an `EndFrame` makes no HTTP call (no credentials exist, so assert the SDK's hang-up path is not entered).

**Run and report.** The factory test file, `tests/unit/test_providers_and_audio.py`, the telephony test files you touched, the four `--check` commands, the ratchet test.

### Step 1b: text

**Do.**

1. Give `voice_runtime/pipeline.py:build_stt_service` one new keyword, `realtime_endpointing: str | None = None`. `None` keeps today's behavior (read the setting). A value overrides the setting for this call. This keeps `test_vad_endpointing_and_fast_cadence_from_settings` and `test_vad_endpointing_never_sends_client_boundaries` in `tests/unit/test_sarvam_realtime_stt.py` unchanged and green.
2. In `build_voice_pipeline`, where `provider_owns_turns` is set for Sarvam realtime `vad` (lines 1102 to 1112 at `12862fa6`): do not set it. Instead remember that `vad` was requested, pass `realtime_endpointing="manual"` to `build_stt_service`, and after the service is built record one event `stt_realtime_endpointing_fallback` with `requested="vad"`, `effective="manual"`, `reason="native_vad_not_qualified"`. The rest of the function then builds the ordinary manual topology (local Silero, local strategies). Deepgram is untouched.
3. Do not change `voice_runtime/sarvam_realtime_stt.py`.
4. Remove the Step 0 `xfail` marker. Add one test that a `manual` request records no fallback event and one that a Deepgram bot still gets `ExternalUserTurnStrategies`.
5. Correction from the Step 1a review, docstring only, no behavior change: in `voice_runtime/telephony.py:has_termination_owner` replace the docstring by: `"""False for the providers whose SDK hang-up this build switches off and does not replace (Twilio, Plivo, Telnyx). FreeSWITCH legs are ended by the host (hangup_channel_soon). Exotel and Vaani end the leg on their side when the media stream stops; this build has not changed or verified that."""`

**Run and report.** The admission test file, `tests/unit/test_sarvam_realtime_stt.py`, `tests/unit/test_sarvam_realtime_echo_guard.py`, `tests/unit/test_deepgram_flux_stt.py`, `tests/unit/test_voice_pipeline_stt_config.py`, the four `--check` commands, the ratchet test.

### Step 2: text

**Purpose.** One frozen record per call of every turn-related setting the call runs on, with the source of each value, plus a policy selector whose default is `legacy`. A call under default settings must not change: the pipeline keeps taking its values from `resolve_turn_detection` and `resolve_noise_gate`, and a legacy call records no new event. Claude ran a prototype of the layered resolver of item 2 against today's resolvers over 320 profile shapes (absent, both presets, every field at minimum, maximum, default, wrong type and out of range, 300 random sparse profiles): zero differences.

**Do.**

1. `shared/config.py`: add `turn_policy: str = "legacy"` beside `smart_turn_enabled`, with a comment. Accepted value in this step: `legacy` only. Step 4 adds `shadow`.
2. `shared/turn_detection.py`: add one pure function, `resolve_tenant_turn_detection_layered(value, transport, *, channel_turn_defaults=None, channel_gate_defaults=None)`. It sanitizes `value` with `sanitize_tenant_turn_detection`, then resolves in this order: the base is the full Recommended map of that transport when the mode is `recommended`; otherwise the channel default passed in, or the schema default of that transport when none is passed. On mode `custom` the explicit tenant keys are laid over the base with `resolve_bounded`. It returns `mode`, the two resolved maps and `tenant_keys`: the sorted `group.key` names the tenant set explicitly (a value equal to the default, `False` and `0` count as set). Do not change `resolve_tenant_turn_detection`: it is the oracle of the parity test.
3. `shared/bot_config.py`: add the field `turn_detection_profile: dict = field(default_factory=dict)` after `turn_detection` and fill it in `_load_config_sync` with `sanitize_tenant_turn_detection(...)` of the same row value. `turn_detection` stays as it is. A cached snapshot written before this field loads with `{}`.
4. New file `voice_runtime/channel_profiles.py`. It contains no numeric setting value: every default is read from `shared/turn_detection.py`.
   - `ChannelProfile` (frozen): `id`, `transport_kind`, `turn_defaults`, `gate_defaults`. `channel_profile_for(transport_kind)` returns the `browser` or `telephony` profile built from the schema default maps, and `None` for any other kind.
   - `AdmissionSettings` (frozen, maps read-only and deep-copied): `policy`, `policy_requested`, `policy_fallback_reason`, `transport_kind`, `channel_profile`, `schema_version`, `mode`, `basis` (`layered` or `legacy`), `turn`, `noise_gate`, `tenant_keys`, `process`, `fingerprint`.
   - `resolve_admission_settings(config, transport_kind, *, settings, legacy_turn, legacy_gate, realtime_endpointing_requested=None, realtime_endpointing_effective=None, channel_profile=None)`. Pure, no import from `voice_runtime.pipeline`.
     - Use the layered resolver when `config.turn_detection_profile` holds a mode and a channel profile exists for the transport. If its two maps equal `legacy_turn` and `legacy_gate`, the basis is `layered`. If they differ, keep the legacy maps, set basis `legacy` and fallback reason `settings_parity_mismatch`.
     - Otherwise (older snapshot, direct caller, bot STT fallback, unknown transport) the maps are the legacy maps, basis `legacy`, no tenant keys, no fallback reason.
     - Policy: `settings.turn_policy` lower-cased and stripped; `legacy` is accepted. Anything else gives policy `legacy` with fallback reason `policy_not_available`, and `policy_requested` reduced to the characters `a-z 0-9 _ -`, at most 32.
     - `process`: `smart_turn_enabled`, `sarvam_realtime_stt`, the two endpointing values passed in, `sarvam_realtime_stream_type`, `freeswitch_send_kill_audio`, `silence_hold_grace_seconds`, whether the file at `speaker_model_path` exists (cache the check per path for the process), `config.silence_timeout`, and provider and model of `config.stt` and `config.tts`. No key reference, no credential.
     - `fingerprint`: SHA-256 hex of the canonical JSON (sorted keys, compact separators) of every field above except `fingerprint` itself. No timestamp.
5. `voice_runtime/recording.py`: in `SessionRecorder.__init__` add `self.turn_admission = None`.
6. `voice_runtime/pipeline.py:build_voice_pipeline`: directly after `gate_conf = resolve_noise_gate(config, transport_kind)`, call `resolve_admission_settings` with `turn` and `gate_conf` as the legacy maps and with the requested and effective Sarvam realtime endpointing of Step 1b (`None` for both when Sarvam realtime is not used by this call). Store the result with `recorder.turn_admission = ...`. If it carries a fallback reason, record one event `turn_policy_fallback` with `requested`, `effective="legacy"`, `reason` and `fingerprint`. Record nothing otherwise. `turn` and `gate_conf` keep being used exactly as today.
7. No change to `voice_runtime/brain.py`, to `backend/`, to Studio, or to any existing test.

**Tests: new file `tests/unit/test_turn_admission_settings.py`.**

1. Parity, both transports, for each of these shapes: `None`, `{}`, `system_default`, `recommended`, `custom` with no overrides, an unknown mode, a non-dict; every one of the 46 fields set alone to its minimum, maximum, schema default, a wrong type and an out-of-range value; one profile that sets exactly the 25 keys of the §4.2 manifest on telephony and one that sets them on both transports; 300 sparse profiles from a seeded generator. For each: the layered maps equal `resolve_tenant_turn_detection(value)[transport]`, and for a `ResolvedBotConfig` carrying both fields the way the loader fills them, `resolve_admission_settings` returns basis `layered` and maps equal to `resolve_turn_detection` and `resolve_noise_gate`. Assert the coverage itself: the fields exercised are all 46, and the manifest fixture's key set is the 25 listed in §4.2.
2. Presence: an explicit value equal to the default, an explicit `False` and an explicit lower bound are in `tenant_keys`; an absent key is not.
3. Tenant over channel: with an injected `ChannelProfile` whose default for `stop_secs` and for one noise-gate key differs from the schema, an explicit tenant value wins and an absent key takes the channel default; under `recommended` the Recommended value stands.
4. Legacy basis: a config with only `turn_detection`, a config with only bot STT settings, and an unknown transport kind give basis `legacy` and the legacy maps.
5. Policy: under the default, `build_voice_pipeline` records no event whose kind starts with `turn_policy` and `recorder.turn_admission.policy == "legacy"`. With `turn_policy` set to `shadow`, to `enforce` and to a 60-character string with capitals and symbols: the pipeline builds, holds the same processor classes in the same order as under the default, and records exactly one `turn_policy_fallback` with the sanitized request. Build the pipeline as `tests/unit/test_sarvam_native_vad_admission.py` does.
6. Parity mismatch: with the layered resolver patched to return one different value, there is one `turn_policy_fallback` with reason `settings_parity_mismatch` and the admission maps are the legacy maps.
7. Fingerprint: equal for two builds of the same inputs; different after one tenant value changes and after one process flag changes; the JSON it is computed from contains neither `api_key_reference` nor the value of any key reference in the config.
8. Snapshot: `ResolvedBotConfig.from_json(config.to_json())` keeps `turn_detection_profile`; JSON without that key loads with `{}`. Writing to `admission.turn` raises; changing the config's profile dict after admission does not change the admission.

**Run and report.** The new file, `tests/unit/test_tenant_turn_detection.py`, `tests/unit/test_delivery_tuning.py`, `tests/unit/test_sarvam_native_vad_admission.py`, `tests/unit/test_identity_reask_before_entry.py`, `tests/unit/test_opening_flow_prewarm.py`, the four `--check` commands, the ratchet test, and `env/bin/python -m pytest tests/golden -q`. Report the exact key-set coverage of test 1.

### Step 3: text

**Purpose.** A seam that lets a state-changing tool call be reserved before it is sent, so that two dispatches of one logical operation cannot both act. It is opt-in and nothing in production opts in during this step: `get_tool_executor()` keeps building an executor without a store, and with no store `ToolExecutor.execute` runs today's code path unchanged. Wiring a caller to the seam, and any real store, belong to the Step 5 addendum and the §8 owner decision.

**Facts checked in the code (12862fa6).** `ToolExecutor.execute` reads the idempotency record, sends, then writes the record only on success (`shared/orchestration/tool_executor.py` lines 363 to 412): two concurrent calls both pass the read. `_request` re-sends after status 0, 502 or 504 when the connection has `retries`, also for a state-changing tool. `shared/safe_http.fetch_json` returns status 0 for a refused URL, a connect failure and a timeout alike, so status 0 does not say whether the request left.

**Do.**

1. New file `shared/orchestration/operation_reservations.py`.
   - States: `reserved`, `sent`, `succeeded`, `failed`, `unknown`.
   - `ReservationStore` protocol, all methods async: `owner` is a fresh random token per `execute` call. `reserve(key, owner)` creates the record in state `reserved` if there is none, or if the existing one is `failed`, and says whether this call created it; otherwise it returns the existing record untouched. `mark_sent(key, owner)`. `complete(key, owner, state, payload=None)`. `release(key, owner)` removes a record that is still `reserved` and owned by `owner`. `reconcile(key, state, payload=None)` moves an `unknown` or `sent` record to `succeeded` or `failed` (for a future reconciler; nothing calls it in this step except tests).
   - `InMemoryReservationStore`: the implementation for tests and offline harnesses. No Redis, no database.
   - `reservation_key(tenant_id, session_id, connection_id, operation_id, args)`: `toolop:{tenant}:{session}:{connection}:{operation}` where the operation part is `operation_id` when given, else the same 24-character argument digest the executor computes today.
2. `shared/orchestration/tool_executor.py`.
   - `ToolExecutor.__init__(self, reservations=None)`. `execute` gets one new keyword, `operation_id: str | None = None`. `_request` gets one new keyword, `single_attempt: bool = False`.
   - With `reservations is None` nothing changes, including the Redis idempotency read and write and the retry loop. On that path call `_request(connection, args, context_values or {})` exactly as today, without the new keyword: existing tests replace `_request` with a three-argument fake.
   - With a store, for a state-changing connection with a `session_id`, and only after the permission, guardrail, verification, argument-validation and mock branches (a denied, invalid or mocked call never touches the store), replace the idempotency block by:
     1. `reserve`. If the store raises anything but a cancellation: return `ToolResult(ok=False, status="deferred", error="This action could not be reserved.")` and send nothing.
     2. Existing record `succeeded`: return the stored result with `status="duplicate"`, same shape as today's replay. Existing record `reserved`, `sent` or `unknown`: return `ToolResult(ok=False, status="pending", ...)` with the state in the trace, and send nothing.
     3. Own record: `mark_sent`, then `_request(..., single_attempt=True)` (one send, no re-send after 0, 502 or 504).
     4. Complete it (corrected in the Step 3 review): `succeeded` with `ok`, `data`, `mapped` when the result is `ok`. `failed` only when a response came back with an HTTP status from 400 to 499 and the result is not `ok`: the server refused the request. `unknown` in every other case, because the server may have acted: no response, status 0, any status from 500 up, and a status below 400 whose result is not `ok` (a 200 whose body fails the response schema, or a status the connection's success condition does not accept). The result returned to this caller is built exactly as today.
     5. If `reserve` or `mark_sent` raises, or the call is cancelled before `mark_sent` returned: `release` the reservation (shielded from the cancellation). Then re-raise a cancellation. For any other exception log it once with `logger.exception` and a fixed message, and return the same `deferred` result as in item 1 (corrected in the Step 3 review: the callers expect a `ToolResult`, none of them catches an exception from `execute`). After `mark_sent` returned never release: the record stays `sent`.
     6. If `complete` raises, log it and still return the real result. The record stays `sent`.
   - Do not call `_idempotency_get` or `_idempotency_put` on this path.
3. No change to `voice_runtime/` (apart from item 4), to `shared/orchestration/workflow_engine.py`, or to any existing test. `tests/unit/test_tool_executor.py` and `tests/unit/test_guardrail_engine.py` pass unchanged.
4. Correction from the Step 2 review, a separate logical change (list it apart in the report; Claude commits it apart): in `voice_runtime/pipeline.py:build_voice_pipeline`, put the call of `resolve_admission_settings` and the assignment to `recorder.turn_admission` inside `try`/`except Exception`. On an exception: `logger.exception` with a fixed message that contains no config value, `recorder.turn_admission = None`, and one event `turn_policy_fallback` with `effective="legacy"`, `reason="admission_error"`, `error` = the exception's class name. Nothing else changes: the rest of the function already uses `turn` and `gate_conf`. Add one test to `tests/unit/test_turn_admission_settings.py` (adding a test to that file is allowed; leave its existing tests as they are): with `voice_runtime.pipeline.resolve_admission_settings` patched to raise `RuntimeError`, `build_voice_pipeline` builds the same processor classes in the same order as without the patch, `recorder.turn_admission is None`, and the recorder holds exactly that one `turn_policy_fallback`.

**Tests: new file `tests/unit/test_tool_reservations.py`.** Patch `_load_connection_sync` and `_request` the way `tests/unit/test_tool_executor.py` does (the fake `_request` of the new file accepts `single_attempt`). Count sends. For test 4 patch `shared.safe_http.fetch_json` instead, so that the real `_request` loop runs.

1. Legacy witness, no store: two concurrent `execute` calls of one state-changing tool with the same arguments both send (2 sends). This documents the race and must keep passing.
2. With the store, the same two concurrent calls: 1 send, one result `ok`, the other `pending`. A third call afterwards: `duplicate` with the same `data` and `mapped`, still 1 send.
3. Lost result: the store's `complete` raises. The caller gets its `ok` result, the next call gets `pending`, 1 send.
4. No answer: status 0 with `retries=2` gives 1 send and state `unknown`; the next call gets `pending`. The same for 502 and for 504.
5. Definite refusal: HTTP 400, 404, 409, 422 and 429 give state `failed`; the next call sends again (2 sends in total). Possible action: HTTP 500 and 503, a 200 whose body fails the connection's response schema, and a 200 on a connection whose success condition is `status==201` give state `unknown`; the next call gets `pending` (1 send).
6. Cancellation before send (the store's `mark_sent` blocks, the task is cancelled): the record is gone and a later call sends once. Cancellation while `_request` is in flight: state `sent`, the later call gets `pending`, 1 send.
7. Store failure on `reserve`: `deferred`, 0 sends.
8. Identity: two different `operation_id` values with identical arguments send twice. The same `operation_id` in two sessions, and in two tenants, are independent. Without `operation_id`, different arguments are independent and identical arguments are one operation.
9. Not touched: a tool that is not state-changing, a mocked result, a denied call, invalid arguments, and a state-changing call without `session_id` (which sends as today, retries included) leave the store empty.
10. Reconcile: an `unknown` record reconciled to `succeeded` with a payload makes the next call a `duplicate`; reconciled to `failed`, the next call sends.
11. `get_tool_executor()` returns an executor whose store is `None`.

**Run and report.** The new file, `tests/unit/test_tool_executor.py`, `tests/unit/test_guardrail_engine.py`, `tests/unit/test_turn_admission_settings.py`, the four `--check` commands, the ratchet test, `env/bin/python -m pytest tests/golden -q`.

### Step 4: split

Step 4 is too large for one review. It is done as five steps, each with its own board row. The §6 row "4" describes the whole; these texts say what each part delivers. The texts of 4b to 4e are written after 4a is approved, because they build on its interfaces.

- **4a** observation feed, read-only brain context, ledger of what legacy did. No candidate decision yet.
- **4b** interruption candidate (rule S and the veto slot of §3.2) for the five STT paths, with the clock fixtures.
- **4c** end-of-thought candidate (§3.5 deadlines by ask kind, trusted cadence).
- **4d** delivery mirror, the four recovery traces of §3.4, guidance scheduling of §5, all as records only.
- **4e** event-loop gate of §7.1 and the shadow report that Step 5 reads.

### Step 4a: text

**Purpose.** Under `turn_policy=shadow` a call gets a passive observer that sees the frames at the turn seam, joins them into caller episodes and bot generations, and records what the legacy path did. It decides nothing and can do nothing: it holds no transport, no worker, no task handle and no recorder writer. Under `legacy` nothing is built and the call is byte-identical to today. Zero lines of `voice_runtime/brain.py` change.

**Facts checked in the code.** Pipecat 1.13 observers (`pipecat/observers/base_observer.py`) receive `on_push_frame(FramePushed)` with `source`, `destination`, `frame`, `direction`, `timestamp` and `first_push`, without being in the frame path; `build_voice_pipeline` already passes `observers=[TurnLatencyBreakdownObserver(recorder)]`. `ConversationBrain._short_barge_in_context(text)` is documented as "no routing or state mutation" and is already read by the assembly (`short_final_context=`). `ConversationBrain._pending_ask()` returns a frozen `PendingAsk`. Claude read both methods and everything they call (`_pending_opening_question`, `_pending_ask_from_last_reply`, `_placeholder_values`, `_bare_yes_no_turn`, `_attention_only_turn`, `_presence_check_only`, `CallerAudioGate.speech_snapshot`, `CallerLevelBaseline.classify`) on 2026-12-06: none of them assigns state, so calling them from shadow leaves legacy unchanged.

**Do.**

1. `voice_runtime/channel_profiles.py`: accept `shadow` as a policy (the admission's `policy` is then `shadow`; any other value than `legacy` or `shadow` keeps the Step 2 fallback). Add a pure function `turn_mode_for(stt_provider, realtime_endpointing_effective, use_vad)` that mirrors the branches of `build_stt_service` (lines 362, 364, 413, 593, 606 and 632 at `2a426ded`), with the provider defaulting to `sarvam` as there: `deepgram` gives `deepgram_flux`; `sarvam` with a realtime endpointing value gives `local_sarvam_realtime_manual` for `manual` and `sarvam_realtime_native_vad` for `vad`; `sarvam` without one gives `local_legacy_sarvam`; any other provider gives `segmented`. With `use_vad` false every mode except `deepgram_flux` is `unknown` (no production caller passes it false today). Add `turn_mode` to `AdmissionSettings` and to the fingerprint, and pass `use_vad` from `build_voice_pipeline` to `resolve_admission_settings`. Test: for each branch, the STT service that `build_voice_pipeline` builds is the class of that branch (`EchoDeepgramFluxSTTService`, `RealtimeSarvamSTTService`, `EndpointedSarvamSTTService`, `EchoSTTService`) and the admission names the matching mode.
2. New file `voice_runtime/turn_context.py`: `BrainTurnContext(brain)` with one method, `snapshot(text=None)`, returning a frozen `TurnContextSnapshot`: `closing` (`brain._closing`), `bot_speaking` (`brain._bot_speaking`), `reply_audio_started` (`brain._reply_audio_started`), `identifier_capture_active` (`brain._identifier_capture is not None`), `ask_kind` (`brain._pending_ask().kind` when it is one of the eight kinds of §3.5, where `shared/orchestration/deterministic_answers.py:ASK_KIND_HUB` is `hub`; a pending question while `brain._pending_hub_options` is non-empty is also `hub`, as `_short_barge_in_context` reads it; anything else is `none`), `ask_presented` (the pending ask has a question), `reply_marker` (`brain._reply_marker`), `open_turn_has_text` (`brain._open_turn.text is not None`), `workflow_side_effects` (`brain._open_turn.workflow_side_effects`, see `voice_runtime/open_turn.py`), `short_word_class` (the result of `brain._short_barge_in_context(text)` when `text` is given, else `None`), and `unknown`: the names of the fields whose read raised. Every read is guarded on its own; `snapshot` never raises. The file assigns nothing on the brain, deletes nothing, and calls only `_pending_ask` and `_short_barge_in_context`.
3. New file `voice_runtime/turn_shadow.py`.
   - `ShadowSink`: a bounded `deque` of records (4,000 per call) with a `dropped` count and a `counts()` summary. In memory only.
   - `ShadowLedger(turn_mode)`: a pure reducer. Input: observations (`kind`, pipeline timestamp, `time.monotonic_ns()` at receipt, direction, frame id, and for transcripts the word count, a 12-character SHA-256 prefix of the text and the context snapshot). Never the text itself. It keeps a caller-episode counter and a bot-generation counter and emits records:
     - `speech_open` / `speech_close` for each source on its own, each with its own span counter: `vad` (`VADUserStartedSpeakingFrame` / `VADUserStoppedSpeakingFrame`), `user_turn` (`UserStartedSpeakingFrame` / `UserStoppedSpeakingFrame`), `provider` (`ProposedUserStartedSpeakingFrame` / `ProposedUserStoppedSpeakingFrame`). A start while that source's span is open, or a stop while it is closed, is counted as a duplicate and opens or closes nothing. A user turn can hold several VAD spans; they are not merged.
     - The **episode** used by the joins below is the span of the most specific source the turn mode has: `vad` for the three local modes and `segmented`, `provider` for `sarvam_realtime_native_vad`, `user_turn` for `deepgram_flux` and `unknown`.
     - `generation_open` / `generation_close` from bot started and stopped speaking frames.
     - `legacy_accept` for an `InterruptionFrame`, joined to the open or just-closed episode and to the generation that was audible, or `unknown` for either.
     - `final`, `interim` and `final_missing` (`STTFinalMissingFrame`), joined to the open episode, or to one closed at most 2 s earlier (the lookback of `voice_runtime/barge_in.py:_SHORT_FINAL_VAD_LOOKBACK_S`, imported, not copied), else `unknown`; with `bot_audible` and the `short_word_class` of the snapshot.
     - `terminal` for end and cancel frames.
     A frame is counted once however many processors push it: use `first_push` and the frame id, and count a broadcast pair once (`FrameProcessor.broadcast_frame` sends one copy each way and the two name each other in `broadcast_sibling_id`; bot and user speaking frames and `InterruptionFrame` arrive this way).
   - `ShadowTurnObserver(BaseObserver)`: built from a context reader (a callable), a ledger and a sink, nothing else. `on_push_frame` returns at once for any frame type that is not in its table of watched types (one dict lookup on `type(frame)`; the first time a type is seen, resolve it once through its MRO, so subclasses such as `GreetingPlaybackFrame` are not missed, and cache the result), so audio frames cost one lookup. It never copies audio in this step. Any exception inside it is caught, counted on the sink and never raised.
   - Before using a frame class, confirm it exists in the pinned Pipecat. List in the report the frame classes watched per STT path and any class named in §3.1 that does not exist.
4. `voice_runtime/recording.py`: in `SessionRecorder.__init__` add `self.turn_shadow = None`.
5. `voice_runtime/pipeline.py:build_voice_pipeline`: when `recorder.turn_admission` is not `None` and its `policy` is `shadow`, build the context, ledger, sink and observer after the brain exists, set `recorder.turn_shadow` to the sink, add the observer to the worker's `observers`, and record one event `turn_policy_admitted` with `policy`, `turn_mode` and `fingerprint`. If building any of them raises: `logger.exception` with a fixed message, leave `recorder.turn_shadow` `None`, add no observer, record one `turn_policy_fallback` with `requested="shadow"`, `effective="legacy"`, `reason="shadow_build_error"`, `error` = the exception's class name, and build the rest of the call as legacy. Under `legacy`, or with no admission record, build none of it: the `observers` list and every processor are as today.
6. Import `voice_runtime.turn_context` and `voice_runtime.turn_shadow` at the top of `voice_runtime/pipeline.py`, not inside the shadow branch: an import inside a call runs on the event loop and stalls every call of the process (`voice_runtime/gateway.py:_FIRST_CALL_MODULES`, measured 2026-12-03).
7. No change to `voice_runtime/brain.py` or to any existing test, with one exception decided by the reviewer (see "Step 4a: unblock" below): in `tests/unit/test_turn_admission_settings.py::test_policy_selector_preserves_processor_order_and_sanitizes_events`, remove the `("shadow", "shadow")` case from the selector table; its other three cases stay as they are. Update the comment on `turn_policy` in `shared/config.py` to say it accepts `legacy` (default) and `shadow`.

**Tests: new file `tests/unit/test_turn_shadow.py`.**

1. Admission: under `shadow` there is no `turn_policy_fallback`, exactly one `turn_policy_admitted`, and `recorder.turn_shadow` is a `ShadowSink`. Under the default `recorder.turn_shadow is None` and the worker has the same observers as before this step. Under `shadow` with the observer's constructor patched to raise: the same observers and processors as legacy, `recorder.turn_shadow is None`, and exactly one `turn_policy_fallback` with reason `shadow_build_error`.
2. Same processors, same order, under both policies.
3. Ledger, fed observations directly: an interruption during an audible generation with an open `vad` span on a local mode gives one `legacy_accept` joined to both; the same on `deepgram_flux` joins the `user_turn` span; a broadcast pair (two frames naming each other in `broadcast_sibling_id`) gives one record; two `vad` spans inside one `user_turn` span give two episodes on a local mode; a final 1.9 s after the episode closed joins it and one 2.1 s after does not; the same frame id pushed five times gives one record; record 4,001 drops the oldest and counts one drop.
4. Context: with a stub whose every attribute raises, `snapshot` returns with every field in `unknown`. With the brain that `build_voice_pipeline` returns, 100 snapshots (with and without text) leave `{name: id(value) for name, value in vars(brain).items()}` unchanged, and `ask_kind` is one of the eight kinds.
5. No effect by construction: parse the source of the two new files and assert that neither contains a call or attribute named `push_frame`, `queue_frame`, `queue_frames`, `broadcast_frame`, `broadcast_interruption`, `create_task`, `add_event`, `flush_event`, `flush_event_soon`, `cancel` or `setattr`, and that `turn_context.py` contains no assignment or deletion whose target is reached through the brain.
6. Assembled replay: build the real pipeline with the mock LLM and TTS providers and a transport whose output keeps every frame it receives, run it the way `tests/integration/test_tts_router.py` runs a worker, and feed one scripted exchange: bot greeting, caller speech with VAD start, interim, final, VAD stop, a bot reply, an interruption during the reply, call end. Run it once under `legacy` and once under `shadow`. Assert: the ordered frame types and payloads at the output are identical; `recorder.events` are identical in kind and payload apart from `turn_policy_admitted` (ignore the `at` time); the shadow sink holds at least one `legacy_accept`, one `final` and one `generation_open`. If the assembled run cannot be made deterministic with the mock providers, set the step to `BLOCKED` and say what varies: do not weaken the comparison.

**Run and report.** The new file, `tests/unit/test_turn_admission_settings.py`, `tests/unit/test_sarvam_native_vad_admission.py`, `tests/unit/test_identity_reask_before_entry.py`, `tests/unit/test_opening_flow_prewarm.py`, `tests/integration/test_tts_router.py`, the ratchet test, `env/bin/python -m pytest tests/golden -q`, and the four `--check` commands twice: once as they are and once with `TURN_POLICY=shadow` in the environment. Also `git diff --stat 12862fa6 -- voice_runtime/brain.py`, which must print nothing.

### Step 4b: text

**Purpose.** In shadow, for every stretch of caller speech that overlaps audible bot output, record what the candidate rule S of §3.2 would have decided and compare it with what legacy did. Records only. No frame, no cancel, no park.

**Facts from Step 4a and the pinned Pipecat.** Observers are not on the frame path: `pipecat/pipeline/worker_observer.py` puts each first push on a per-observer queue and the observer's own task handles it. `FramePushed.timestamp` is the pipeline clock in nanoseconds, read at the push before the frame is queued (`pipecat/processors/frame_processor.py`, `push_frame`); `Observation.receipt_ns` is `time.monotonic_ns()` when the observer task handles the frame, and the brain context is read at that moment too, normally within the same loop iteration as the push.

**How legacy is read.** Legacy is observed, not recomputed: an `InterruptionFrame` is its accept. Its reasons are on the call's own event list (`barge_in_confirmed`, `barge_in_provisional`, `barge_in_resumed`, `barge_in_background_suppressed`, `barge_in_background_shadow`, written by the callbacks at `voice_runtime/pipeline.py` `on_confirmed`, `on_provisional_change`, `on_suppressed`). `ShadowTurnObserver` gets one more constructor argument, `events_reader`: a callable given at build time that returns `recorder.events[cursor:]` for the cursor the ledger passes. It is read only on watched frames and at `terminal`, and nothing writes through it. How an enforce mode computes L without acting is a question for the Step 5 addendum, not for this step.

**Do.**

0. `voice_runtime/turn_shadow.py`: use `Observation.timestamp` (the push time) for every span boundary, every join and every decision time below; keep `receipt_ns` in the records only, so Step 4e can measure the observer's queue delay. The Step 4a ledger tests feed equal values for both and must pass unchanged.
1. New file `voice_runtime/turn_decisions.py`, pure functions and frozen values only, no Pipecat import, no clock read (time is an argument):
   - `episode_span(...)`: joins a transcript observation to the episode of Step 4a (the span of the most specific source of the turn mode), open or closed at most `_SHORT_FINAL_VAD_LOOKBACK_S` earlier. When that source has no span at all on this call, any one other source's span may stand in, and the record names the source used (§3.2: one gate-open, local VAD or provider span qualifies activity). Returns the episode id and the source, or unknown.
   - `short_word_decision(word_class, episode, generation_audible)`: `accept` when the class is `attention` or `answer`, the episode is known and the generation is audible; else `no_candidate`. It does not look at the words: the class comes from `BrainTurnContext.snapshot(text).short_word_class`. The readback-correction exception of §3.2 needs a presented-readback marker that the brain does not expose today: record it as `unknown` and add no acceptance for it.
   - `positive_veto(result)`: returns `echo_only`, `background_only` or `none`. In this step the only producer is a test double. At default settings the result is always `none`. A veto counts only if it was available at or before the decision time for the same episode and generation: a later one is recorded as `late_veto_ignored`.
   - `candidate_cap_ms(turn_mode)`: the trial caps of the §3.2 table (1200, 500, 600, 400, 1200), `None` for `unknown`.
2. `voice_runtime/turn_shadow.py`: for each pair (caller episode, audible generation) the ledger emits exactly one `interrupt_decision` record when the pair ends (the episode closed and its lookback passed, or the generation ended, or the call ended), with:
   - `legacy`: `accept` with its time and the `barge_in_confirmed` reason when one was read, else `none`; plus whether a provisional pause and a resume were seen.
   - `candidate`: `accept` with its time, `vetoed`, `expired` (a candidate opened by a relevant word class that did not complete within the cap), or `none`.
   - `outcome`: `agree_accept`, `agree_continue`, `v2_only_accept`, `legacy_accept_no_veto` (legacy accepted, S did not: by the invariant the candidate follows legacy), `legacy_accept_vetoed`, `late_veto_ignored`.
   - `turn_mode`, `ask_kind`, the evidence that was `unknown`, and the delay in ms between the two accepts when both exist.
   A legacy accept is never delayed in the record: its time is the time of the frame.
3. No change to `voice_runtime/brain.py`, to the pipeline topology or to any existing test; the tests of Steps 4a and earlier pass unchanged. Legacy calls build none of this.

**Tests: new file `tests/unit/test_turn_decisions.py`.** Feed the ledger scripted observations with explicit times; no sleeps.

1. For each of the five turn modes: legacy accept at `t`, veto result arriving at `t+1 ms` gives `late_veto_ignored` with the accept at `t`; the same veto available at `t` gives `legacy_accept_vetoed`.
2. Flux, default inputs: one final `rukiye` (class `attention` from a context stub), a matched provider speech span, an audible generation, no legacy accept gives `v2_only_accept`. With a positive echo veto on the same span: `vetoed`, no accept. With no speech span: `none`.
3. Local Silero path: a short final `nahi` with class `answer` 1.9 s after VAD stop gives a candidate accept; at 2.1 s it gives none. An acknowledgment during an explanation (class `None`) gives `agree_continue`.
4. Cap: a candidate opened by an interim with a relevant class that completes one tick before the cap is `accept`, one tick after is `expired`, per mode. Duplicate interims do not extend it.
5. One record per pair: three finals in one episode give one `interrupt_decision`. A new episode against the same generation gives a second record.
6. Unknown evidence: no episode span, or an unknown turn mode, gives `candidate: none` with the missing term listed, and the legacy outcome is recorded unchanged.
7. Purity: `turn_decisions.py` imports nothing from `pipecat` or `voice_runtime.brain`, and contains none of the calls on the deny list of Step 4a test 5.
8. A new test in `tests/unit/test_turn_shadow.py` that reuses the replay helper of Step 4a test 6 with the one-word final `stop` during the bot's reply (adding tests to that file is allowed; you may give `_replay` one parameter for the caller's second utterance, defaulting to the current one; `test_assembled_exchange_has_identical_output_and_recorder_events` keeps its exchange and assertions): output frames and recorder events are still identical under `legacy` and `shadow`, the recorder's event list is not written by shadow, and the sink holds one `interrupt_decision`.

**Run and report.** Not `tests/integration/test_tts_router.py`: two of its tests fail on the branch base already (see the Step 4a review). The new file, `tests/unit/test_turn_shadow.py`, `tests/unit/test_turn_admission_settings.py`, `tests/unit/test_pipecat_112_followups.py` (it reads the source of `voice_runtime/pipeline.py`), `tests/unit/test_barge_in_short_finals.py`, `tests/unit/test_confirmed_barge_in_trailing_final.py`, `tests/unit/test_deepgram_flux_stt.py`, the ratchet test, `env/bin/python -m pytest tests/golden -q`, the four `--check` commands with and without `TURN_POLICY=shadow`, and `git diff --stat 12862fa6 -- voice_runtime/brain.py` (must print nothing).

### Step 4c: text

**Purpose.** In shadow, at every close of a caller turn, record the end-of-thought deadline §3.5 would have set next to the moment legacy closed the turn. Records only: nothing is held, dispatched or re-timed.

**Facts checked in the code (Claude, 2026-12-06).**
- Legacy closes a caller turn with `UserStoppedSpeakingFrame` (the `user_turn` source of Step 4a). Its pause budget from the last voiced sample is `user_speech_timeout`: `voice_runtime/pipeline.py:build_user_turn_stop_strategies` says "The caller's total pause budget IS user_speech_timeout" and starts the stop timer at the VAD stop with `max(0.2, user_speech_timeout - stop_secs)`. Smart Turn may close earlier.
- `voice_runtime/endpointing.py` has `is_short_complete_reply` (line 100), `ends_with_continuation_cue` (110) and `utterance_looks_complete` (135). On the §3.5 fixtures they return: `"Monday ya"`, `"12 34"`, `"July aur"`, `"three and"`, `"Main Street,"` cue true and complete false; `"Mon"`, `"July"`, `"three"`, `"Main Street"` cue false and complete false; `"haan"` short true and complete true.
- `IdentifierCapture.hold_delay` and the helpers it calls read the clock and assign nothing.
- Shadow records never hold caller text (Step 4a). Text features are computed in the observer and only the features are recorded.

**Do.**

1. `voice_runtime/turn_decisions.py`, pure, no clock:
   - `exact_option(text, options)`: trimmed, case-folded equality with any trimmed, case-folded option.
   - `EndpointFeatures` (frozen): `cue`, `complete`, `short`, `ends_with_digit` (the last non-space character is a Unicode decimal digit), `exact_option`, `identifier_delay_ms` (`None`, `0` or a positive value), `word_count`.
   - `endpoint_features(text, options, identifier_delay_s)`: built with the three `voice_runtime.endpointing` functions, imported, not copied.
   - `extra_pause_ms(ask_kind, features, base_pause_ms, cadence_ms)` returns `(extra_ms, hard_cap_ms, reason)` and follows §3.5 in this order. (a) `identifier_delay_ms` is not `None`: extra 0, reason `identifier`. (b) `short`, or `complete` without `cue`: extra 0, reason `complete`. (c) The row's positive condition: `choice` when `cue` and not `complete` and not `exact_option`; `number` when `ends_with_digit` and `cue` and not `complete`; `date`, `time` and `free_text` when `cue`; never for `yes_no`, `hub` and `none`. Without it: extra 0, reason `no_condition`. (d) With it: extra = `min(row maximum, 0.25 × base_pause_ms, max(0, cadence_ms − base_pause_ms))`; `cadence_ms` `None` gives extra 0, reason `unknown_cadence`; otherwise reason `cue`. Row maximum and hard cap in ms, from the §3.5 table: `yes_no` 0/3000, `choice` 150/3150, `hub` 0/3000, `number` 350/3350, `date` 250/3250, `time` 250/3250, `free_text` 500/3500, `none` 0/3000; an unknown kind is treated as `none`.
   - `within_thought_pause_ms(gaps_ms)`: the median of the last three, `None` with fewer than two.
2. `voice_runtime/turn_context.py`: add `ask_options` (a tuple, default `()`, from `brain._pending_ask().options`) and `identifier_hold_delay` (default `None`; `brain._identifier_capture.hold_delay(text)` when a capture is active and text is given) as the last fields of `TurnContextSnapshot`. Read both through the same guarded `read`, so the Step 4a test that expects every field in `unknown` for a broken brain passes unchanged.
3. `voice_runtime/turn_shadow.py`:
   - The observer keeps the texts of the finals since the last `user_turn` stop in a private list: in memory only, never in a record, cleared at every `user_turn` stop and at `terminal`. At a `user_turn` stop it reads the context once with the joined text, computes `endpoint_features` with that snapshot's `ask_options` and `identifier_hold_delay`, and passes features and snapshot in the observation.
   - `ShadowLedger(turn_mode, base_pause_ms=None)`. `build_voice_pipeline` passes `recorder.turn_admission.turn["user_speech_timeout"] * 1000`.
   - Cadence: inside each `user_turn` span, the gaps between consecutive `vad` spans (push time of a stop to push time of the next start), counted only when no generation opened in between. At the turn's close they join the call's cadence history. Only the local modes and `segmented` have `vad` spans; elsewhere cadence stays unknown.
   - One `end_of_thought` record per `user_turn` stop: `ask_kind`; `legacy_silence_ms` = push time of the stop minus the close of the last span of the speech source that is not `user_turn` (`vad` for the local modes and `segmented`, `provider` for native), `unknown` for `deepgram_flux` and `unknown`; `extra_ms`, `hard_cap_ms`, `reason`; `candidate_total_ms` = `min(legacy_silence_ms + extra_ms, hard_cap_ms)` when the legacy silence is known; `relation` = `earlier`, `same`, `later` or `unknown`; `cadence_ms`; `word_count`; and the unknown terms.
4. `voice_runtime/pipeline.py`: only the `base_pause_ms` argument. No other change to the topology.
5. No change to `voice_runtime/brain.py`, `voice_runtime/endpointing.py` or any existing test; the tests of Steps 4a and 4b pass unchanged. Adding tests to `tests/unit/test_turn_decisions.py` and `tests/unit/test_turn_shadow.py` is allowed.

**Tests.**
1. For each row of §3.5, the positive fixture with a known cadence that exceeds the base and its zero fixture, with the values above: `choice` `"Monday ya"` / `"Mon"` and an exact option, also one ending in a digit; `number` `"12 34"` / `"haan"`; `date` `"July aur"` / `"July"`; `time` `"three and"` / `"three"`; `free_text` `"Main Street,"` / `"Main Street"`; `yes_no`, `hub` and `none` always 0.
2. The three bounds of the formula, each the binding one in turn (row maximum, a quarter of the base, cadence minus base), and the hard cap with one millisecond on either side.
3. Cadence unknown, and fewer than two gaps: extra 0. Identifier delay `None`, `0` and positive.
4. Ledger: legacy silence measured from the last `vad` close; a generation that opens between two `vad` spans keeps that gap out of the cadence; `relation` for each case; Flux gives `legacy_silence_ms` `unknown`.
5. Privacy: no record holds a final's text or the joined text; the observer's private list is empty after a `user_turn` stop and after `terminal`.
6. A new test in `tests/unit/test_turn_shadow.py` reuses `_replay`: output frames and recorder events identical under both policies, one `end_of_thought` per caller turn.

**Run and report.** The two test files above, `tests/unit/test_turn_admission_settings.py`, `tests/unit/test_turn_endpointing.py`, `tests/unit/test_pipecat_112_followups.py`, the ratchet test, `env/bin/python -m pytest tests/golden -q`, the four `--check` commands with and without `TURN_POLICY=shadow`, and `git diff --stat 12862fa6 -- voice_runtime/brain.py` (must print nothing).

### Step 4d: text

**Purpose.** In shadow, record for every interrupted bot generation what legacy did to recover and what the §3.4 rules would have done, and record each quality-guidance opportunity of §5 with the decision the scheduler would have made. Records only: no prompt, no re-delivery, and no cooldown or budget that legacy reads.

**How legacy is read.** Through the read-only event cursor of Step 4b. Kinds and the fields used, as emitted today: `stt_final_missing` (`generation`), `stt_final_missing_ignored` (`generation`, `reason`), `stt_repeat_requested` (`attempt`, `action`: `resume_interrupted_reply`, `reask_pending_question` or `ask_repeat`), `recording_announcement_ignored`, `tool_executed`, `silence_prompt` (`attempt`, `after_hold`), `orchestration_turn` (once per handled caller turn, from `_handle_turn`), `stt_segment_rejected` (`reason`), `stt_segment_appended`. `clarify` and `wf_repeat` are phrase keys, not events (§5): their coverage is recorded as `unknown`, never inferred from text. Events carry only a wall-clock `at`, no push time: the time of an event in every rule below is the push timestamp of the observation during which the ledger read it, recorded with `event_time_source: "read_at_push"`. Its error is the gap to the next watched frame, which is small against the 60 s windows of §5; do not parse `at`.

**Do.**

1. `voice_runtime/turn_decisions.py`, pure:
   - `critical_statement(legacy_unheard, workflow_side_effects, tool_executed_same_turn)` (`workflow_side_effects` from the generation's snapshot of item 3): `true` only when the reply is unheard by legacy's own rule and one of the two others is true; `unknown` when any input is unknown. Legacy's rule is read from legacy's action: `stt_repeat_requested` with `resume_interrupted_reply` means legacy held the cut reply as unheard (`ConversationBrain._interrupted_reply` was set).
   - `recovery_candidate(trigger, critical, legacy_action)`: the first-enforce column of the §3.4 table. Missing final with a cut reply: the repeat prompt legacy would choose without a cut reply (`reask_pending_question` when the generation's snapshot has `ask_presented`, else `ask_repeat`), with the cut reply prepended only when `critical` is `true`. Notice-only final: re-deliver once, as legacy does. Missing final while the reply keeps playing (`stt_final_missing_ignored` with `reply_still_playing`): nothing, as legacy does.
   - `rejection_class(reason)`: `intelligibility` for `no_speech`, `noise_duration`, `impossible_rate` and `weak_signal:*` without `bot_audio_overlap`; `excluded` for `unsupported_language`, `unsupported_script`, `recording_announcement`, `empty`, `low_confidence` (low confidence alone does not qualify, §5) and `weak_signal:*` with `bot_audio_overlap` (possible return audio); `unknown` for any other reason. Record the raw reason code too. This split is a trial for the Step 5 review.
   - `guidance_decision(attempts, repairs, now_ms, budget_used, opted_out)`: the §5 trial rules. Two failed distinct episodes among the last three eligible attempts within 60 s; one shared 60 s cooldown from any delivered repair (a missing-STT repeat, a `silence_prompt`, a quality prompt); a budget of two per call; opt-out. Returns `deliver` or `suppress` with one reason: `not_eligible`, `single_failure`, `cooldown`, `budget`, `opted_out`, `hold`, `closing`, `pending_final`, `unknown_source`.
2. `voice_runtime/turn_shadow.py`:
   - An interrupted generation is one whose Step 4b comparison has a legacy accept. One `recovery_decision` record per interrupted generation, once its trigger is resolved: trigger, legacy action, candidate action, `critical` with its inputs, and `outcome` (`agree`, `legacy_redelivers_candidate_prompts`, `both_prompt_candidate_prepends`, `unknown`). `legacy_redelivers_candidate_prompts` is the known cost of §10 and must be counted on its own.
   - "Same turn" for `tool_executed` (corrected in the Step 4d review): by the order of the recorder's event list, not by push time. At each `user_turn` stop the ledger notes the event cursor it held before reading that observation's slice. A generation belongs to the last `user_turn` stop observed before its `generation_open`. `tool_executed_same_turn` is true when a `tool_executed` event sits at or after that cursor position and was read no later than the generation's first legacy accept, false when there is none, and `unknown` for a generation with no `user_turn` stop before it (the greeting).
   - One `guidance_opportunity` record per eligible caller episode (an episode of Step 4a that ended in an `orchestration_turn`, a `stt_segment_appended`, a rejection, or a missing final), with its outcome (`understood`, `failure`, `excluded`, `unknown`), the rejection class, and the decision of `guidance_decision`. The ledger keeps its own cooldown and budget clock from event times. Legacy never reads them.
3. `voice_runtime/turn_shadow.py`, observer: at each `generation_open` read the context once without text and pass it in the observation; the ledger keeps that snapshot's `workflow_side_effects` and `ask_presented` for the generation. Read at the bot's start, the open turn that produced the reply has its side-effect flag set (`ConversationBrain._handle_workflow`) and no interruption has rewound it yet; a read at the `InterruptionFrame` could come after the brain's rewind, because the observer runs in its own task. `voice_runtime/turn_context.py` needs no new field.
4. No change to `voice_runtime/brain.py`, the pipeline topology or any existing test; the tests of Steps 4a to 4c pass unchanged.

**Tests: add to `tests/unit/test_turn_decisions.py`.** The four traces of §3.4 as scripted observations and events, with exact expected records:
1. `cv_c337303f00bb` docket reply cut, final missing, workflow side effect true: legacy `resume_interrupted_reply`, candidate repeat prompt with the reply prepended, `critical` true. The same without side effect and without tool result: candidate repeat prompt only, outcome `legacy_redelivers_candidate_prompts`. With a `tool_executed` of the same turn instead: `critical` true. With a `tool_executed` of the previous turn: `critical` false. With no `orchestration_turn` seen: `unknown`.
2. Notice-only final (`recording_announcement_ignored` while the reply was cut): `agree`, both re-deliver once.
3. Missing final while the reply keeps playing: `agree`, nothing.
4. Provisional park released without commit (legacy `barge_in_provisional` then `barge_in_resumed`): `agree`.
Plus guidance: one failure gives `single_failure`; two failures in three attempts within 60 s give `deliver`; a third 30 s later gives `cooldown`; a `silence_prompt` delivered 20 s before gives `cooldown`; after two deliveries `budget`; a `low_confidence` rejection is `excluded`; a `weak_signal:single_token+bot_audio_overlap` rejection is `excluded`; an unknown reason code is `unknown`. A new test in `tests/unit/test_turn_shadow.py` reuses the replay helper of Step 4a test 6 with a missing final after a cut reply: the replay still matches under both policies and the sink holds one `recovery_decision`.

**Run and report.** `tests/unit/test_turn_decisions.py`, `tests/unit/test_turn_shadow.py`, `tests/unit/test_turn_admission_settings.py`, `tests/unit/test_pipecat_112_followups.py`, `tests/unit/test_brain_unheard_reply.py`, `tests/unit/test_demo_call_runtime_regressions.py`, `tests/unit/test_playback_duck.py`, the ratchet test, `env/bin/python -m pytest tests/golden -q`, the four `--check` commands with and without `TURN_POLICY=shadow`, and `git diff --stat 12862fa6 -- voice_runtime/brain.py` (must print nothing).

### Step 4e: text

**Purpose.** Three local deliverables that Step 5 reads: (1) the event-loop gate of §7.1 (does shadow cost event-loop time); (2) a shadow report over the scripted scenarios of Steps 4a to 4d; (3) a text-free shadow summary saved with the call at its end, so that a later shadow run on a real line leaves evidence. Running shadow on any real line is not part of this plan: it is a configuration change on a server and needs the owner's approval.

**Facts checked in the code.** Observers run in their own task (`pipecat/pipeline/worker_observer.py`); each one's queue is `worker._observer._proxies[observer].queue`, an `asyncio.Queue`. At cleanup Pipecat cancels each observer's task without draining its queue (`WorkerObserver.cleanup`, `cancel_task(proxy.task)`), so the last frames of a call, `EndFrame` included, can go unobserved. `SessionRecorder.finalize` runs exactly once (`_finalized`). The production load test of 2026-12-03 found that one gateway process carries about five calls on its event loop. The recorder persists `self.events` from `SessionRecorder.finalize` (`voice_runtime/recording.py`, the payload built after line 339).

**Do.**

1. New script `scripts/turn_shadow_loop_lag.py`. Not a test: §7.1 runs it apart from the suites.
   - Build N assembled pipelines in one process with the mock LLM and TTS, as `tests/unit/test_turn_shadow.py:build` does, each with its own recorder, on the real event loop.
   - Drive each with the exchange of `_replay` plus 20 ms `InputAudioRawFrame`s of synthetic 16 kHz PCM for the whole run, at real pace, with staggered starts.
   - Every 10 ms sample the loop lag (`max(0, actual − scheduled)` in ms) and the depth of each shadow observer's queue.
   - Run the order legacy, shadow, shadow, legacy for N = 1, 5 and 8, each for `--seconds` (default 60).
   - Write `docs/turn_shadow/loop_lag.json` and a short `docs/turn_shadow/loop_lag.md`: per policy and N the sample count, p50, p95, p99 and maximum lag, process CPU seconds (`resource.getrusage`), maximum RSS, maximum observer queue depth, sink drops and errors, and the spread between the two runs of the same policy. Verdict per N: `no_worse` when the shadow p99 is at most the legacy p99 plus the larger same-policy spread, otherwise `worse`; with fewer than 1,000 samples per run, `inconclusive`.
2. New script `scripts/turn_shadow_report.py`. Run the scripted scenarios under shadow (the assembled replays of `tests/unit/test_turn_shadow.py` and the ledger traces of `tests/unit/test_turn_decisions.py`, imported, not changed) and write `docs/turn_shadow/report.json` and `docs/turn_shadow/report.md`: per turn mode, the counts of each `interrupt_decision` outcome, `end_of_thought` relation and reason, `recovery_decision` outcome (the known cost `legacy_redelivers_candidate_prompts` on its own line) and `guidance_opportunity` decision; unknown terms by frequency; the observer's queue delay per call (receipt time minus push time, minus its minimum over the call), p50, p95 and maximum; sink drops and errors. The report says plainly that every input is scripted or synthetic and that no real call was observed.
3. `voice_runtime/recording.py:SessionRecorder.finalize`: before the payload is built, when `self.turn_shadow` is set, append one event `turn_shadow_summary` with the sink's `counts()`, `dropped`, `errors`, `terminal_seen` and `open_comparisons` (two fields the observer keeps on the sink after every observation: whether the ledger has seen `terminal`, and how many comparisons it still holds open), and its decision records only (`interrupt_decision`, `end_of_thought`, `recovery_decision`, `guidance_opportunity`), at most 500, the oldest dropped first and counted. Convert every value to plain JSON (dataclasses through `dataclasses.asdict`). Guard the whole addition: an exception is logged with a fixed message and `finalize` continues exactly as before. Under legacy nothing is added.
4. No change to `voice_runtime/brain.py`, the pipeline topology or any existing test; adding tests to the turn test files is allowed.

**Tests.**
1. New file `tests/unit/test_turn_shadow_summary.py`: `finalize` with a sink gives exactly one `turn_shadow_summary` that `json.dumps` accepts, holds at most 500 decision records and contains neither a scripted final's text nor the joined turn text; a sink whose ledger never saw `terminal` reports `terminal_seen` false and its open comparisons; `finalize` without a sink adds no such event; a sink whose `counts()` raises leaves `finalize`'s payload as it is without the event, and logs once.
2. A smoke test of each script with tiny parameters (`--seconds 2`, N = 1) that checks only the shape of the output, marked `timing` because the loop-lag script uses real time.
3. Run both scripts once at their defaults and commit their outputs under `docs/turn_shadow/` as evidence; Claude reruns the loop-lag script alone on the machine in the review.

**Run and report.** The new and the turn test files, `tests/unit/test_pipecat_112_followups.py`, every test that reads `voice_runtime/recording.py` (rule 6), the ratchet test, `env/bin/python -m pytest tests/golden -q`, the four `--check` commands with and without `TURN_POLICY=shadow`, `git diff --stat 12862fa6 -- voice_runtime/brain.py` (must print nothing), and the two scripts' outputs.

### Step 5: text

**Purpose.** The evidence gate before any enforcement. Codex writes an addendum, Claude reviews it, and then the work stops for the owner. No code, test or configuration changes in this step. Steps 6a to 9 do not start on the strength of this step alone: they need the reviewed addendum and the owner's go-ahead.

**Do.** Write `docs/TURN_OWNERSHIP_ENFORCEMENT_ADDENDUM_6A.md`. Give the commit it was written against on its first line, and link it from row 5 of the §6 steps table. It has these sections:

1. **Evidence status.** What Step 4e measured (`docs/turn_shadow/report.md`, `docs/turn_shadow/loop_lag.md`, and the reviewer's rerun in the Step 4e review): on what inputs, with what result, and the loop-lag verdict for each N. Then an explicit list of the evidence that does not exist, at least these items:
   - no real call has run under shadow;
   - no labeled genuine overlaps (§8 counts zero confirmed);
   - no device or route measurements;
   - no calibrated veto.

   Say plainly that every window and threshold of §3.2 and §3.5 is still a trial value.
   Address the reviewer's loop-lag rerun on an idle machine (Step 4e review). It gave `worse` at eight calls: pooled p99 2.494 ms under legacy against 3.789 ms under shadow, with both shadow runs above both legacy runs. At one and five calls it gave `no_worse`. State what this means for any shadow run on a real line, where production carries about five calls per process. Then propose, without implementing it, how to cut the shadow observer's per-frame cost. Pipecat queues the first push of every frame to it, audio frames included. The ledger's `_seen` set grows for the whole call. The event slice is read at every watched frame.
2. **6a scope.** The mode `local_legacy_sarvam` only. Starting from the 27 rows of §3.3, list each effect site that 6a would route through the controller: file, function or method, line at the stated commit, the effect (accept and cancel, clear, park and resume, recovery prompt, end of turn), and the grant it needs. List the §3.3 rows that 6a does not touch, with the reason.
3. **Downstream coverage.** For each grant, the downstream sites it covers, for example one accept grant and the cancellation of TTS, the filler, the duck tail and the transport clear.
4. **Brain method changes.** For each `ConversationBrain` method that 6a would change, give:
   - its behavior today;
   - the legacy and shadow pass-through: the same original call, order, arguments and bytes;
   - the enforced check;
   - the lines added and removed;
   - the effect on `_handle_turn` (ceiling 776 lines) and `process_frame` (ceiling 79 lines).
5. **Budget.** An explicit calculation against `tests/unit/core_ratchet_baseline.json` (`voice_runtime/brain.py`: 11,772 lines, 267 methods, `_handle_turn` 776, `process_frame` 79; net growth available: 0). Show where every added line is paid for, by extraction to another module or by removal, so that the net is at most 0. If it cannot fit, say so and stop there: more budget is an owner decision (§8).
6. **Rollback criteria and tests.** Give three things:
   - what observed evidence would turn 6a off for new admissions;
   - the existing tests that pin legacy behavior for this mode, by name;
   - the new tests 6a needs.
7. **Decisions for the owner.** At least these:
   - real-call evidence needs `TURN_POLICY=shadow` on a server, which is a configuration change and a restart, so the owner must approve it;
   - the non-inferiority margins of §7, to be frozen before any holdout;
   - the termination owner for Twilio, Plivo and Telnyx (§8).

**Rules.** Check every file-and-line reference at the stated commit. Give the source of every number; anything not measured is `unknown`. Do not soften a gap: if 6a cannot be specified safely from the present evidence, the addendum says so.

**Run and report.** `git status --short` must show only the addendum and this plan. Run the ratchet test and `env/bin/python -m pytest tests/golden -q` to show that nothing else changed. Write your report at the end of §11 with the addendum's path and a short list of what is missing.

### Step 5b: text

**Purpose.** Cut the shadow observer's per-frame cost (addendum §1, "Proposed observer cost reduction") and rerun the event-loop gate. Shadow only: a legacy call keeps the stock Pipecat worker and every byte it has today. `voice_runtime/brain.py` is not touched.

**Facts checked in the code (pinned `pipecat-ai==1.13.0`).**
- `PipelineWorker.__init__` builds `self._observer = WorkerObserver(observers=observers)` (`pipecat/pipeline/worker.py:598`) after appending its own observers (turn tracking, idle frames) to the same list. It hands that object to every processor at setup (`worker.py:1405`, `1415`) and uses the attribute again at cleanup and pipeline start.
- Every `FrameProcessor.process_frame` reports a `FrameProcessed` to it (`pipecat/processors/frame_processor.py:849-855`). `WorkerObserver.on_process_frame` (`worker_observer.py:172`) puts that event in the queue of **every** observer through `_send_to_proxy` (`:239`). `WorkerObserver.on_push_frame` (`:180`) puts every first push in every queue. Each put wakes that observer's own task.
- `ShadowTurnObserver` has no use for processing events or repeated pushes, and returns at once for any frame type outside `_TYPES` (`voice_runtime/turn_shadow.py:747`).
- Claude's prototype, on the three assembled replays of `tests/unit/test_turn_shadow.py` (`_replay` with "Please stop right there", with "stop", and the missing-final variant): the deliveries to the shadow observer fell from 603, 603 and 727 to 26, 26 and 31. The sink records (apart from `receipt_ns`), the summary, the output frames and the recorder events stayed identical.

**Do.**

1. In `voice_runtime/turn_shadow.py`:
   - Add `ShadowTurnObserver.wants_frame(self, frame) -> bool`: true when the frame's class, or a base in its MRO, is in `_TYPES`. Use the same per-class cache `self._types` and the same lookup as `on_push_frame`, so the two can never disagree; `on_push_frame` keeps its own checks.
   - Add `class SubscribingWorkerObserver(WorkerObserver)` overriding `on_push_frame` and `on_process_frame` only. An observer with a callable `wants_frame` attribute is a **subscriber**: it receives a `FramePushed` only on a first push for which `wants_frame(frame)` is true, and never a `FrameProcessed`. Every other observer receives exactly what the stock `WorkerObserver` gives it, in the same order: same first-push bookkeeping in `self._frames_pushed`, same `observe_every_push` rule. Everything else is inherited.
   - Add `class ShadowPipelineWorker(PipelineWorker)`: call `super().__init__` with the same arguments, then replace `self._observer` with a `SubscribingWorkerObserver` built from the list the stock observer holds (`self._observer._observers`), so Pipecat's own observers keep their order.
2. In `voice_runtime/pipeline.py:build_voice_pipeline`, construct `ShadowPipelineWorker` only when the shadow observer was built (`shadow_observers` is not empty), and `PipelineWorker` exactly as today otherwise. Import it with the existing module-level import from `voice_runtime.turn_shadow`. Keep the literal `observers=[TurnLatencyBreakdownObserver(recorder)] + shadow_observers` (pinned by `tests/unit/test_pipecat_112_followups.py`).
3. Not in this step, report only: bounding the ledger's `_seen` set and the recorder slicing in `events_reader`. After this change the shadow handles only watched frames; the real DEMO calls in the record below saw about 100 to 200 watched records per call.
4. New file `tests/unit/test_shadow_subscription.py`:
   - **Differential.** Feed a stock `WorkerObserver` and a `SubscribingWorkerObserver` the same scripted sequence: first pushes, a repeated push of the same frame, `FrameProcessed`, pipeline started. Attach the same two recording non-subscriber observers to each, one with `observe_every_push` true and one false. The event lists they record must be identical between the two.
   - **Subscriber.** A `ShadowTurnObserver` under `SubscribingWorkerObserver` receives only first pushes of watched types, including a subclass of a watched type, in push order, and no `FrameProcessed`.
   - **Assembly.** Under `TURN_POLICY=shadow`, `build_voice_pipeline` returns a `ShadowPipelineWorker` whose `_observer` is a `SubscribingWorkerObserver` holding the same observer types in the same order as before (the `topology()` helper). Under legacy the worker's type is exactly `PipelineWorker` and its `_observer` is exactly `WorkerObserver`.
   - **Parity.** For each of the three `_replay` variants named above: shadow output frames and recorder events equal legacy's (as today), and the shadow sink's records and summary equal those of the same replay with `voice_runtime.pipeline.ShadowPipelineWorker` monkeypatched to `PipelineWorker`, compared without `receipt_ns`. Count the calls: under the subscription `on_process_frame` is never called and `on_push_frame` is called only for watched first pushes.
   - **Pin.** The installed `pipecat-ai` version equals the pin in `requirements.txt`, and the private attributes relied on exist (`PipelineWorker._observer`; `WorkerObserver._observers`, `_proxies`, `_frames_pushed`), so an SDK upgrade must revisit this code.
5. **Event-loop gate.** On an otherwise idle machine run `env/bin/python scripts/turn_shadow_loop_lag.py --output-dir docs/turn_shadow/step5b` (defaults: 60 s, 1, 5 and 8 calls, order legacy, shadow, shadow, legacy). Leave the committed `docs/turn_shadow/loop_lag.{md,json}` as they are. In the report put the new pooled p99 and verdict per N beside the committed Step 4e run and the reviewer's idle rerun (1: 2.125 / 2.121 ms, 5: 3.076 / 1.429 ms, 8: 2.494 / 3.789 ms `worse`).
6. **Scenario report.** Run `env/bin/python scripts/turn_shadow_report.py --output-dir <scratch directory>` and compare its decision counts and outcomes per mode with the committed `docs/turn_shadow/report.json`. Only the queue-delay figures may differ. List any other difference with its cause; do not commit the scratch output.

**Run and report.** The new file; `tests/unit/test_turn_shadow.py`, `test_turn_shadow_summary.py`, `test_turn_decisions.py`, `test_turn_admission_settings.py`, `test_pipecat_112_followups.py`, `test_opening_flow_prewarm.py` and the ratchet test; the four `--check` commands with and without `TURN_POLICY=shadow`; `git diff --stat 1129a468 -- voice_runtime/brain.py` (must print nothing); the gate of item 5 and the comparison of item 6.

### Step 5c: text

**Purpose.** Make the real-line shadow calls usable as evidence for the §7 decision rule: addendum §6, "Performance and held-out calls" (pre-registered split, denominators, unknowns, paired results). Fix the one shadow measurement defect those calls exposed. Legacy behavior does not change; `voice_runtime/brain.py` is not touched.

**Input.** Claude exports each shadow call read-only from DEMO to `storage/tmp/turn_shadow_demo/calls/<control_plane_id>.json`; `storage/tmp/` is in `.gitignore`. 27 calls are there now. Each file is the call's `conversation_transcripts` document reduced to these keys:
- `session_id`, `control_plane_id`, `bot_id`, `channel`;
- `started_at` (ISO, UTC), `duration_sec`, `end_reason`;
- `turns`: `role`, `text`, `ts`, `audioStartTs`;
- `events`: every event as stored, each with `kind` and an ISO `at`.

These files hold callers' words. Their text never enters git, a committed report or a test fixture.

**Facts from the export (Step 5b review).**
- The call's time origin is its `call_started` event.
- Legacy's audible cuts are the `barge_in` events with `during_bot_audio: true`. Each matches one interruption comparison with `legacy == "accept"`, whose `legacy_at_ns` (pipeline clock) lies about 0.1 s after the event. `barge_in_confirmed` is not a cut count.
- The defect: in `cv_ac2cd066578a`, user turn 7 measured its silence from a VAD span that had closed about 4.3 s before that user turn opened.

**Do.**

1. **Ledger fix** in `ShadowLedger._end_of_thought` (`voice_runtime/turn_shadow.py`). Use the physical span's close as this turn's boundary only when that close is no earlier than `_LOOKBACK_NS` before the current user turn opened (`self._spans["user_turn"].opened_ns`). Otherwise keep `legacy_silence_ms`, `candidate_total_ms` and `relation` unknown, as when no span qualifies. Add these to `tests/unit/test_turn_shadow.py` as new tests (existing tests unchanged):
   - **The defect:** a span closes, a user turn opens more than the lookback later with no new span, then stops. All three values are unknown.
   - **The kept path:** a span closes, and a user turn opens within the lookback (a short final confirmed by transcript after the VAD stop), then stops. Measured exactly as today.
2. **Report tool** `scripts/turn_shadow_calls_report.py --input DIR --output-dir DIR --private-dir DIR [--labels CSV]`. It uses only the standard library and repository code, with no network and no database. It writes `report.md` and `report.json` (text-free) to `--output-dir`, and `labels_todo.csv` to `--private-dir`.
   - **Health, per call (text-free).**
     - Admitted policy and mode, taken from `turn_policy_admitted`.
     - Whether a summary is present; `errors`, `dropped`, `terminal_seen`, `open_comparisons` and `decisions_dropped`; decision counts by kind.
     - A call without admission or without a summary is listed, and excluded from the totals.
   - **Totals, per mode (text-free).**
     - Interruption comparisons, by `outcome`, `legacy_reason` and `candidate`.
     - End of thought, by `relation`, by `reason`, and by whether `extra_ms > 0`.
     - Guidance, by `decision`, `reason` and `outcome`; recovery, by `trigger` and `outcome`.
     - How often each name appears in `unknown`.
   - **Cross-checks, per call (text-free).**
     - **Audible cuts:** match each audible cut to the nearest unmatched shadow legacy accept within 0.5 s. Report matched pairs, cuts without an accept, accepts without a cut, and the median of accept minus cut as the call's clock offset.
     - **Other legacy events, counted beside:** `barge_in_confirmed`, split by reason; `stt_final_missing` against `counts["final_missing"]`; `hold_acknowledged` against guidance records whose reason is `hold`.
     - Report a mismatch. Do not correct it.
   - **Rows for labeling (private).** One row for each of these decisions:
     - an interruption comparison whose outcome is not `agree_accept`, `agree_continue` or `legacy_accept_no_veto`;
     - an end of thought with `extra_ms > 0` or a `relation` other than `same` and `unknown`;
     - a guidance record with `decision == "deliver"`;
     - a recovery whose outcome is not `agree`.

     Each row carries:
     - a stable `id`: `<control_plane_id>:<kind>:<timestamp>`;
     - call, kind and outcome;
     - the time from call start, in seconds: the decision `timestamp` minus the call's clock offset, or minus the median offset of all calls when the call has no matched pair (marked as such);
     - transcript rows within ±5 s of that time, and `stt_segment_held_during_bot_audio` texts in the same window;
     - an empty `label` column.
   - **Pre-registered split.** A call is in the holdout when `int(sha256(control_plane_id.encode()).hexdigest(), 16) % 2 == 1`, otherwise in tuning. The rule is fixed now, before any label exists. Record each call's split in the text-free report.
   - **With `--labels`** (CSV with `id` and `label`), count each paired class per split. Do not apply any pass or fail rule: the margins are the owner's decision (§8).

     Labels for interruption rows are `genuine_interrupt`, `backchannel`, `background`, `echo` and `unclear`. The paired classes:
     - `v2_only_accept` + genuine = candidate stops in time where legacy missed;
     - `v2_only_accept` + backchannel, background or echo = candidate false cut;
     - `legacy_accept_vetoed` + genuine = candidate miss;
     - `legacy_accept_vetoed` + any other label except `unclear` = candidate removes a false cut;
     - `late_veto_ignored` = informational.

     Labels for end-of-thought rows are `complete`, `incomplete` and `unclear`. The paired classes:
     - `earlier` + incomplete = candidate premature;
     - `earlier` + complete = candidate faster;
     - `later` + complete = candidate slower;
     - `later` + incomplete = candidate avoids a premature end.

     Count `unclear` and unlabeled rows separately.
3. **Tests**, new `tests/unit/test_turn_shadow_calls_report.py`, on synthetic documents only. Cover:
   - health counting, a missing summary and a missing admission;
   - cut matching, including a duplicate `barge_in_confirmed` and a "bot stopped during gated speech";
   - offset estimation with and without pairs;
   - every row-selection rule, stable ids, determinism of the split, and label aggregation;
   - **text-free outputs:** give a caller turn a unique marker string and assert it appears in neither `report.md` nor `report.json`.
4. **Run it on the export:** `--input storage/tmp/turn_shadow_demo/calls --output-dir docs/turn_shadow/demo --private-dir storage/tmp/turn_shadow_demo`. Leave `docs/turn_shadow/demo/` unstaged for Claude's commit. In the report give:
   - the call count and health;
   - the totals and the cross-check results;
   - the number of label rows by class.

   Do not quote any caller words.

**Run and report.** The two test files, `tests/unit/test_turn_shadow_summary.py`, `test_shadow_subscription.py`, `test_turn_decisions.py` and the ratchet test; the four `--check` commands with and without `TURN_POLICY=shadow`; `git diff --stat 1129a468 -- voice_runtime/brain.py` (must print nothing); the run of item 4.

### Step 5d: text

**Purpose.** Addendum §6, first item of "Required new evidence before 6a could qualify": drive the real `build_voice_pipeline` in the production mode `local_legacy_sarvam` — local Silero VAD, the actual legacy Sarvam adapter around a fake socket, the real start and stop strategies — and compare legacy with shadow end to end on real recorded audio. Enforce does not exist yet. This step builds the harness that 6a will reuse, and proves legacy/shadow parity in the mode DEMO runs. No runtime file changes.

**Facts checked in the code.**
- `_replay` in `tests/unit/test_turn_shadow.py` drives the assembled worker on `tests.golden.assembly.clock.VirtualLoop`. It uses `EchoSTTService` (segmented mock), queues VAD frames itself, and in one variant disables Smart Turn because Smart Turn inference runs on its own thread.
- Pipecat 1.13 `VADAnalyzer.analyze_audio` runs `_run_analyzer` in a thread executor (`pipecat/audio/vad/vad_analyzer.py:178-194`). On the virtual loop, Silero therefore needs a test shim that calls `_run_analyzer` inline: the same model and code, in the same order.
- `build_stt_service` builds the legacy adapter `EndpointedSarvamSTTService` (`voice_runtime/sarvam_stt.py:144`) on Pipecat's `SarvamSTTService` and the sarvamai SDK client. Existing tests fake that client and its socket: `tests/unit/test_stt_finalization_latency.py` (`_Client`, `_Socket`), `tests/unit/test_telephony_ingress_evidence.py` (flush), `tests/unit/test_sarvam_first_turn_handshake.py`.
- Private local clips are in `storage/tmp/background_replay/clips/`: 20 stereo 8 kHz WAV files from DEMO recordings, git-ignored. Caller and bot are on separate channels.
  - The committed manifest `tests/fixtures/background_replay_manifest.json`, read through `tests/background_replay.load_clips`, gives per clip `start_s`, `end_s`, and segments with `text`, `offset_s`, `during_bot_audio` and the recorded legacy action.
  - `tests/unit/test_background_replay.py` skips when the private files are absent. Follow that convention.

**Do.**
1. New module `tests/unit/test_turn_shadow_production_mode.py` with a harness that builds the call through `build_voice_pipeline` for a Sarvam bot on the legacy streaming path (`sarvam_realtime_stt` off), so that `turn_mode_for` yields `local_legacy_sarvam`. The VAD processor, `EndpointedSarvamSTTService`, the user-turn start and stop strategies and the brain must be the production ones. Replace only these:
   - **The network.** Use a fake sarvamai client and socket. It accepts the audio the adapter sends, honors flush, and returns each manifest segment text as a final, following the adapter's real message protocol. Document whether a final is released at its recorded offset or at the first flush after it.
   - **LLM and TTS.** Use the offline doubles that `_replay` uses.
   - **Silero.** Run it inline through a documented shim of `VADAnalyzer.analyze_audio`.
   - **Smart Turn.** Disable it as `_replay` does, or replace it with a documented deterministic stub.
   - **Bot speech.** Drive the output side so that the bot is audible when the clip's bot channel has speech energy (document the threshold). Caller speech then overlaps bot audio where the recording says it did.
2. Run every clip on `VirtualLoop`. Feed the caller channel as 20 ms input audio frames at the virtual cadence. Skip the module when the private files are absent. For each clip run legacy and shadow, and assert:
   - identical ordered output frames and payload bytes;
   - identical recorder events, apart from `turn_policy_admitted` and top-level `at`;
   - shadow sink `errors == 0`, `terminal_seen`, `open_comparisons == 0`;
   - each legacy `InterruptionFrame` pushed while a generation is audible has exactly one interruption comparison with `legacy == "accept"`;
   - each shadow `vad` span corresponds to a VAD start and stop pushed by the VAD processor.

   **Payload objects that compare by identity** (added in the Step 5d unblock). `voice_runtime/frames.py:FillerAudioOwner` is `@dataclass(eq=False)`. Its `token` comes from `uuid4` imported directly into that module, so the test's `uuid.uuid4` patch does not reach it, and two runs never share a token. In each run's frame snapshots, replace every `FillerAudioOwner` with a value projection: `("FillerAudioOwner", turn_id, cancelled at capture, ordinal)`. The ordinal numbers distinct owners in first-seen order within that run, so frames that shared one owner still share one ordinal. Do not drop the field. If another payload object compares by identity, project it the same way: its stable fields plus a first-seen ordinal. List each such object in the report.
3. Report per clip, text-free: frames fed, VAD spans, legacy accepts, shadow decision counts by kind and outcome, run time.

**Rules.** No runtime file changes, and `voice_runtime/brain.py` untouched. No private audio, transcript text or caller words in git, fixtures, assertion messages or the report: use clip ids and counts. If a seam cannot be made deterministic without changing runtime code (for example, the adapter's receive loop cannot run against a fake), set the row to BLOCKED and name the exact obstacle.

**Run and report.**
- The new module twice: with the private files present, and with them hidden to show the skip.
- `tests/unit/test_turn_shadow.py`, `test_background_replay.py`, `test_shadow_subscription.py` and the ratchet test.
- `git diff --stat e0e18b68 -- voice_runtime/` (must print nothing). The base was `1129a468` until the Step 5d unblock; that was wrong, because Steps 5b and 5c changed runtime files after it.

### Step 5e: text

**Purpose.** Complete addendum §6 item 1 on the Step 5d harness (`tests/unit/test_turn_shadow_production_mode.py`): admission fallback, incompatible tenant overrides, another mode in parallel. Also bring the remaining production stop strategy, Smart Turn, into the harness. Legacy against shadow only. No runtime file changes, `voice_runtime/brain.py` untouched, private-asset rules as in 5d.

**Facts checked in the code.**
- With Smart Turn active, `build_user_turn_stop_strategies` (`voice_runtime/pipeline.py`) returns `[EndpointReportingSmartTurnStrategy, FinalBoundedTurnStopStrategy]`.
- `build_smart_turn_strategy` (`voice_runtime/smart_turn.py`) activates the strategy only when `smart_turn_decision` allows it. In mode `auto` that needs a supported language; DEMO's `hi-IN` gives `auto_supported_language`. The strategy records a `smart_turn_gate` event.
- The analyzer is `SharedSmartTurnAnalyzer`, the real v3 ONNX model on one shared session. Pipecat's `BaseSmartTurn.analyze_end_of_turn` (`pipecat/audio/turn/smart_turn/base_smart_turn.py:154-168`) runs `_process_speech_segment(self._audio_buffer)` in `self._model_executor`, then clears on `COMPLETE`. As with Silero, the virtual loop needs an inline shim with the same body, model and order. Only the executor hop goes.
- `tests/unit/test_turn_admission_settings.py:_config(value)` builds a bot from a tenant turn-detection profile through `resolve_tenant_turn_detection` / `sanitize_tenant_turn_detection`. Field keys and bounds are in the `shared/turn_detection.py` schema; for example, `barge_in_min_words` is an integer from 0 to 10, default 2.

**Do** (extend the 5d module; reuse its harness, checks and privacy rules).
1. **Smart Turn on.**
   - Set the call language to `hi-IN`, turn `smart_turn_enabled` on, and run Smart Turn through an inline shim of `BaseSmartTurn.analyze_end_of_turn` as described above.
   - Assert the stop strategies are `[EndpointReportingSmartTurnStrategy, FinalBoundedTurnStopStrategy]`, and that the `smart_turn_gate` event records `enabled: true` with reason `auto_supported_language`.
   - Run all 20 clips under both policies with every 5d parity check.
   - Report per clip the counts of `smart_turn_short_circuit` and other `smart_turn_*` events, and the shadow decision counts. Keep the 5d runs with Smart Turn off as they are.
2. **Admission fallback.**
   - On `incident_later`, set `TURN_POLICY` to `enforce`, which admission does not accept. Assert:
     - exactly one `turn_policy_fallback` event with the effective policy `legacy`, and no shadow sink;
     - output frames and recorder events identical to the plain legacy run of the same clip, except for the admission and fallback events and top-level `at`.
3. **Tenant overrides.**
   - Choose two schema fields that the local path reads and that change what the clips exercise. One must be `barge_in_min_words` (set it to 3). Name the second field and its value in the report.
   - With that profile, on two clips that contain an interruption during bot audio (for example `incident_later` and `overlap_no`), assert:
     - each override reaches the built object that uses it (read the attribute that object stores);
     - the admission fingerprint differs from the default profile's;
     - legacy and shadow keep every 5d parity check.
   - Report whether any legacy accept appeared or disappeared against the default profile.
4. **Another mode in parallel.**
   - On one `VirtualLoop`, run two shadow calls concurrently:
     - a `local_legacy_sarvam` call on a clip through the harness;
     - a `segmented` call through the existing `_replay` exchange of `tests/unit/test_turn_shadow.py`, or an equivalent built from it.
   - Assert that each call's sink holds only records of its own `turn_mode` and its own frame ids, that neither sink reports errors or open comparisons, and that each call's output and recorder events equal those of the same call run alone.
   - If the process-wide patches of the two harnesses cannot coexist on one loop without a runtime change, mark this item BLOCKED with the exact conflict. Items 1 to 3 still go through.

**Run and report.** The module with the private files present, and with them hidden; `tests/unit/test_turn_shadow.py`, `test_background_replay.py`, `test_shadow_subscription.py`, `test_smart_turn*.py` (whatever exists) and the ratchet test; `git diff --stat <step 5e handover commit> -- voice_runtime/` (must print nothing). The handover commit is the one that adds this text; its hash is in the message that hands the step over.

### Step 6a: split

Step 6a is large, so it runs as reviewed sub-steps. Enforcement stays unadmitted throughout (owner decisions after Step 5e). The text of each later sub-step is written after the review of the one before it.

- **6a1:** the amended rule S in the candidate, shadow only (text below).
- **6a2:** ratchet room. Move the bodies of `_resume_missing_stt_final` and `_maybe_resume_interrupted_reply` to `voice_runtime/turn_recovery.py` with delegating wrappers (addendum §5). Legacy stays byte-identical.
- **6a3:** the hook design note (documentation only, revised after the 6a2 review). It fixes, for every row of addendum §4, the port call, its exact anchor in the current code, the path taken on denial, and the tests. Claude reviews it against the code before any hook is written.
- **6a4:** the turn port and the null-port pass-through hooks as the reviewed note specifies. Legacy and shadow stay byte-identical; the ratchet net is ≤ 0.
- **6a5:** the enforce controller for `local_legacy_sarvam`, covering listen and accept-and-cancel. Only a test-only builder can reach it. The harness compares enforce with legacy on the clips.
- **6a6:** turn-close and dispatch.
- **6a7:** speak, repair and terminal grants, with output fences.
- **6a8:** the validation set of §6 row 6a, and the rollback criteria.

### Step 6a1: text

**Purpose.** Implement the owner's amended rule S (§3.2) in the candidate. Shadow uses it now, and every enforce mode will use it later. Legacy does not change, and `voice_runtime/brain.py` is not touched.

**Facts checked in the code.**
- **Where the class comes from.** `BrainTurnContext.snapshot(text)` takes `short_word_class` from `brain._short_barge_in_context(text)` (`voice_runtime/turn_context.py:76`).
- **What "attention" covers.** `_short_barge_in_context` (`voice_runtime/brain.py:5788`) returns `"attention"` for three different things, in this order:
  1. a single directed stop word while the bot is speaking (the regex at `brain.py:5811-5815`: stop, wait, ruko, rukiye, rukie, रुको, रुकिए, रुकिये, बस, after `strip().casefold()`);
  2. a presence reply to a pending hearing probe (`_hearing_probe_pending` plus `_presence_check_only`);
  3. a contact check at a presented question (`_attention_only_turn`, or `contact_check_only` from `shared/orchestration/deterministic_answers.py` when hub options exist).
- **What "answer" covers.** It returns `"answer"` for a bare yes or no at a presented yes/no or hub ask, under its heard conditions.
- **Legacy's cuts.** Legacy cuts on a contextual short final of either class (`voice_runtime/barge_in.py:272-290`, reason `contextual short final (attention|answer)`). It also cuts on any transcript of at least `barge_in_min_words` words (reason `transcript (N words >= M)`), so "hello hello" cuts by word count.
- **The scope of `contact_check_only`.** `contact_check_only(text)` is exactly "hello?", "हेलो हेलो", "सुनिए" and the like: content-free contact checks. "boliye", hums and returned greetings already never cut.
- **The candidate rule today.** `short_word_decision` (`voice_runtime/turn_decisions.py:37`) accepts `"attention"` and `"answer"`. `_Overlap` (`voice_runtime/turn_shadow.py`) scores the first qualifying final against legacy's accept.

**Do.**
1. **Refined class** (`voice_runtime/turn_context.py` and a pure helper in `voice_runtime/turn_decisions.py`). The first match wins:
   1. `"stop"`: the brain class is `"attention"` and the text matches `DIRECTED_STOP`. That is a new compiled pattern in `turn_decisions.py` with exactly the brain's words and normalization.
   2. `"answer"`: the brain class is `"answer"`, or it is `"attention"` with a pending hearing probe and `brain._presence_check_only(text)`.
   3. `"contact"`: `contact_check_only(text)` or `brain._attention_only_turn(text)` holds, whatever the brain class, including `None`.
   4. Otherwise the brain class as today.

   The snapshot no longer emits `"attention"`. `short_word_decision` accepts `"stop"` and `"answer"`. It also keeps accepting `"attention"` as an alias of `"stop"`, documented for callers and existing tests that pass the unrefined class. `"contact"` gives `no_candidate`.
2. **Overruling a legacy cut on a contact check** (`_Overlap` in `turn_shadow.py`). Keep the refined class of every final and interim in the pair. When legacy accepted with a transcript-based reason (`contextual short final …`, `transcript (…)` or `interim transcript (…)`), the overrule applies if both hold:
   - every final and interim observed in the pair up to the accept time is `"contact"`;
   - at least one was observed.

   The comparison then records `candidate = "overruled"` and `outcome = "legacy_accept_overruled"`. A legacy accept on sustained VAD or on "bot stopped during gated speech" is never overruled, because a later final cannot undo an earlier accept. Everything else keeps its current scoring.
3. **Report tool** (`scripts/turn_shadow_calls_report.py`).
   - Add `legacy_accept_overruled` to the outcome allowlist and to the rows selected for labeling.
   - Add `overruled` to the candidate allowlist.
   - Paired classes: overruled + `genuine_interrupt` = candidate miss; overruled + backchannel, background or echo = candidate removes a false cut.
   - Add the holdout cutoff from the Step 5c review: `--holdout-after` (ISO UTC), default `2026-12-07T09:06:00Z`. A call that started before it is in tuning whatever its hash; after it the hash rule applies. Record the cutoff in both reports.
   - Rerun the report on the existing export into `docs/turn_shadow/demo`. The 27 calls were recorded under the old rule, so only the split changes.
4. **New tests only; existing tests stay unchanged.**
   - **Class table**, through `BrainTurnContext.snapshot` on a stub brain:
     - stop, rukiye and बस while the bot speaks give `"stop"`;
     - hello, "हेलो हेलो", सुनिए and "hello ji" give `"contact"`;
     - haan at a presented yes/no ask gives `"answer"`;
     - hello at a pending hearing probe gives `"answer"`;
     - boliye gives `None`.
   - **Consistency pin.** For the brain's directed-stop words and some near misses, `DIRECTED_STOP` matches exactly when the real `ConversationBrain._short_barge_in_context`, called on a stub, returns `"attention"` through its directed-stop branch (bot speaking, no probe, no presented ask).
   - **Ledger:**
     - a pickup "hello" during an audible generation, with legacy reason `contextual short final (attention)`, gives `legacy_accept_overruled`;
     - a lone "hello" during a choice question with no legacy accept gives `agree_continue`;
     - "rukiye" keeps `agree_accept`, or `v2_only_accept` without a legacy accept;
     - a legacy accept on sustained VAD followed by a contact final keeps `legacy_accept_no_veto`;
     - "hello hello" with reason `transcript (2 words >= 2)` gives `legacy_accept_overruled`;
     - a contact interim, then a non-contact final before the accept, is not overruled.
   - **Report tool:** the new outcome in totals, rows and paired classes; the cutoff split.

**Run and report.**
- The new tests.
- `tests/unit/test_turn_decisions.py`, `test_turn_shadow.py`, `test_turn_shadow_summary.py`, `test_turn_shadow_calls_report.py`, `test_shadow_subscription.py`, `test_turn_shadow_production_mode.py` (private clips present) and the ratchet test.
- The four `--check` commands with and without `TURN_POLICY=shadow`.
- `git diff --stat <handover commit> -- voice_runtime/brain.py` (must print nothing).
- The rerun report's split and totals.

### Step 6a2: text

**Purpose.** Make room in `voice_runtime/brain.py` for the 6a3 hooks, as addendum §5 plans. Move the bodies of the two legacy recovery methods into a new module. Behavior stays byte-identical on every selector.

**Facts checked in the code.**
- **The brain is at every ceiling.** `brain.py` sits at 11,772 lines, 267 methods, `_handle_turn` 776 and `process_frame` 79 (`tests/unit/core_ratchet_baseline.json`). `git diff --stat 12862fa6 -- voice_runtime/brain.py` is empty, so the addendum's line references still hold.
- **The two bodies.**
  - `_resume_missing_stt_final` is declared at 5277; its body after the docstring runs from 5283 to 5330 (48 lines).
  - `_maybe_resume_interrupted_reply` is declared at 5985; its body runs from 5994 to 6020 (27 lines).
  - Outside comments, both bodies use only attributes reached through `self` and the builtin `len`. They need no module-level name from `brain.py`, so the new module needs no import of the brain.
  - Neither body contains an Indic or tenant literal, so the new module stays at zero on the ratchet's literal counts.
- **The ratchet's rule.** `tests/unit/test_core_ratchet.py` passes reductions and asks for the JSON to be lowered by hand. An increase needs a hand-edited value in the same commit as the code that needs it.

**Do.**
1. New module `voice_runtime/turn_recovery.py` with two coroutine functions: `resume_missing_stt_final(brain) -> bool` and `maybe_resume_interrupted_reply(brain) -> None`.
   - Each holds the original body verbatim: statements, comments and internal blank lines, with only `self` renamed to `brain`.
   - Every call stays dynamically bound through `brain`, so test patches on the instance or class keep working.
   - Add a module docstring that names the brain methods it serves.
2. In `brain.py`, keep both methods with their signatures and docstrings. Each body becomes a single delegating line, `return await turn_recovery.resume_missing_stt_final(self)` and `await turn_recovery.maybe_resume_interrupted_reply(self)`, plus one import line. The method count stays 267, and `_handle_turn` and `process_frame` are untouched.
3. **Ratchet.** Do **not** lower `voice_runtime/brain.py`'s `total_lines` in `core_ratchet_baseline.json` in this step. Addendum §5 earmarks the freed lines for the 6a3 hooks, and 6a3 sets the value to its measured final count, at most 11,772. Report the new line count.
4. **New tests, existing tests unchanged.**
   - Each brain method awaits its module function with the brain itself and returns its result (patch the module function).
   - A source check that each moved body equals the original body at `cefe20f8`, apart from the `self`/`brain` rename. Pin the SHA-256 of each original body, computed once from that commit with lines 5283–5330 and 5994–6020 dedented and `self` renamed to `brain`. The test reads the new module's function source with `inspect.getsource`, strips the signature line, dedents, and compares hashes. It must not call git.

**Run and report.**
- The new tests, `tests/unit/test_demo_call_runtime_regressions.py`, `test_brain_unheard_reply.py`, `test_turn_shadow.py`, `test_turn_shadow_production_mode.py` (private clips present), `test_core_ratchet.py` and `test_core_purity.py`.
- The four `--check` commands with and without `TURN_POLICY=shadow`.
- `wc -l voice_runtime/brain.py`, and `git diff --stat <handover commit> -- voice_runtime/` (only `brain.py` and the new module).

### Step 6a3: text

**Purpose.** A design note, written before any hook, that pins every brain check site of addendum §4 to the current code. The addendum describes the checks by intent and gives line numbers from before Step 6a2. The hooks are written in 6a4 only after Claude has reviewed this note against the code. Documentation only: no code or test change.

**Base.** The tree at the 6a3 handover commit (see the handover message). `voice_runtime/brain.py` is 11,700 lines after 6a2. The ratchet allows at most 11,772, so the 72 freed lines are the whole budget, and the method count stays 267. `_handle_turn` and `process_frame` get no line.

**Do.** Write `docs/TURN_OWNERSHIP_PORT_6A.md`. Give the commit it was written against on its first line, and link it from row 6a3 of the §6 board. It has these sections:

1. **Port API.** The proposed `voice_runtime/turn_port.py` (created in 6a4).
   - Name every method the brain will call. Give its arguments: call, stream epoch, input episode or turn revision, output generation, lane and purpose, whichever apply. Give its return type.
   - Every check is synchronous: no `await`, no event, no clock read, no task. Say how a port supplies a scheduling delegate where addendum §4 asks for one (`_schedule_finalize`), and how a denied candidate leaves buffers, prompt attempts and output slots unconsumed.
   - Name the identity each grant is bound to (addendum §3), and where the brain gets it.
2. **Hook table.** One row per §4 row, every method named there, including the two recovery wrappers whose bodies 6a2 moved. Each row gives:
   - the method;
   - the **anchor**: the exact current statement the check comes before, quoted, plus its line in the base tree;
   - the check call;
   - the **deny path**: which statements are skipped and which still run, such as kept evidence, timer cancellation and frame bookkeeping, as the §4 text requires;
   - lines added;
   - the existing tests that pin the legacy path;
   - the new fake-port test that pins allow and deny.

   Where §4 gives several boundaries for one method (for example `_consume_pending_turn` and `_generate_reply`), give one row per boundary.
3. **Budget.** A running total against the 72 freed lines: per method, then in total. The method count, and the spans of `_handle_turn` (776) and `process_frame` (79), stay unchanged. If the hooks cannot fit, say exactly where they overflow and stop there. More budget is an owner decision (§8).
4. **Null-port and allow-all guarantees.**
   - **Null port.** With the port `None`, each site adds one attribute test and nothing else. List any site where that is not true.
   - **Allow-all port.** It must reproduce legacy output byte for byte. Describe how a test-only builder injects it into the Step 5d harness without a setting or environment variable. 6a4 will run every harness clip, the golden suites and the brain tests under it.
5. **Open points.** Every place where addendum §4 is ambiguous or no longer matches the code after Steps 6a1 and 6a2, each with a proposed resolution.

**Rules.** Check every quoted anchor against the base tree. Do not change code, tests or other documents apart from linking row 6a3. If the hooks cannot be specified safely, the note says so.

**Run and report.** `git status --short` (only the note and this plan); the ratchet test; a script or command that checks every quoted anchor occurs exactly once in `voice_runtime/brain.py` at the base. Give the command and its output.

### Step L1: text

**Purpose.** This is an owner decision (question dialog, 2026-12-07, after the 6a3 note). In the live (legacy) path, a lone contact check no longer stops the bot. That covers "Hello", "hello hello" and "suniye" in any spelling, over the greeting or over any question. Directed stop and wait words (rukiye, ruko, stop, wait, bas) and real answers still stop it. The change is built and tested locally only; deploying it to DEMO is the owner's decision. Step 6a is paused and its design stays on record.

**Facts checked in the code.**
- **The arbiter while the bot speaks.** `WordConfirmedBargeInStrategy.process_frame` (`voice_runtime/barge_in.py`) handles an interim (about lines 418–430) and a final (about lines 431–452) like this:
  - A non-substantive text (`_non_substantive_transcript`, line 106: a hum, a notice or punctuation) sets `self._non_substantive`, which also stops the sustained-VAD fallback for that speech, and returns CONTINUE.
  - Otherwise a final with at least `min_words` meaningful words confirms with reason `transcript (N words >= M)`.
  - A shorter final may confirm through `_short_final_reason` (line 272, reason `contextual short final (…)`), which consults the brain's `_short_barge_in_context`.
- **What counts as a contact check.** `contact_check_only(text)` (`shared/orchestration/deterministic_answers.py:245`) is exactly the content-free contact check: "hello?", "हेलो हेलो", "सुनिए", optionally with yes or courtesy words. "boliye", hums and returned greetings fall outside it, and any content word ("hello, mera bill galat hai") makes it false.
- **What happens after the bot stops.** The held segment goes through `_drop_stale_held_short_text` (`voice_runtime/brain.py`).
  - A short held text older than `_HELD_SHORT_MAX_AGE_S` (2.5 s; with hub options, a window based on the question's length) is dropped at reply end, as its docstring says of "a 'hello' said as the reply began".
  - With an active workflow and the unheard guard, the question is asked again instead.
  - At the opening no workflow is active, so a pickup "Hello" from the first seconds of the greeting is dropped when the greeting ends. The caller gets the floor and nothing is replayed.
- **DEMO evidence.** Three Haier greetings were cut 1.0–1.4 s in by a pickup "Hello" and replayed in full. In one Wordline call legacy held a "Hello" during a choice question, and the caller answered after the question.
- **No brain change needed.** The arbiter can recognize the contact check before it consults the brain. `_short_barge_in_context`, which the shadow snapshot also reads, and the golden assembly traces of its calls stay as they are.

**Do.**
1. **`voice_runtime/barge_in.py`.** While the bot speaks, treat an interim or final for which `contact_check_only(text)` holds like a non-substantive transcript, before the word-count rule and before `_short_final_reason`:
   - set `self._non_substantive = True`;
   - reset the interim words as the existing non-substantive branch does;
   - call a new optional hook `on_contact_check()`, which takes no arguments and gets no text;
   - return CONTINUE.

   A later content-bearing interim or final restores the ordinary rules, as today. Directed stop words are not contact checks and keep their behavior.
2. **`voice_runtime/pipeline.py`.** Wire `on_contact_check` to record a text-free event per occurrence, `recorder.add_event("barge_in_contact_check_held")`. Keep every literal pinned by `tests/unit/test_pipecat_112_followups.py`.
3. **`voice_runtime/brain.py`.** No change.
4. **Tests.**
   - **New `tests/unit/test_barge_in_contact_checks.py`**, with the bot speaking:
     - Each of "Hello.", "hello hello", "हेलो हेलो", "हैलो?", "सुनिए", "suniye", "hello ji", "hello sir", "हाँ, हेलो", "hi" and "hey", as an interim and as a final, gives CONTINUE, no confirmation and one hook call per frame, and suppresses the sustained-VAD fallback for that speech.
     - "rukiye", "ruko", "stop", "wait" and "बस" still confirm through a directed-stop context.
     - "hello, mera bill galat hai" confirms by word count.
     - "haan" at a heard question still confirms as an answer.
     - A hum stays non-substantive.
     - A contact check followed by a content-bearing final in the same speech confirms on the content.
     - Report any contact phrase that still confirms.
   - **Brain-level test** (follow the fixtures of `tests/unit/test_pickup_response_before_question.py`). A pickup "Hello" final during the opening greeting, with the bot audible and no workflow routed:
     - does not interrupt;
     - the greeting plays once, with no `opening_greeting_interrupted` and no `opening_greeting_recovered`;
     - at greeting end the held hello is dropped as stale and no reply is generated;
     - a following "haan" then answers the identity question as before.
   - **Authorized edits of exactly two existing tests in `tests/unit/test_barge_in_short_finals.py`.** Both pin the old cut. Nothing else in that file changes.
     - `test_hello_requests_attention_without_becoming_an_answer`: change only its expectation to CONTINUE, no `on_confirmed` reason, `trigger_user_turn_started` not awaited. A rename that describes the new behavior is allowed.
     - `test_strategy_uses_actual_brain_hearing_context`, added in the Step L1 unblock: in its parameter list change only the `("Hello", False, True)` case to `("Hello", False, False)`. The `हाँ` and `नहीं` cases and the test body stay as they are.
   - **Every other existing test stays unchanged.** Search `tests/` for `contact`, `pickup`, `hello` and `attention`, and run what you find. If another existing test pins the old cut, set the row to BLOCKED and name it; do not edit it.
5. **Goldens.** Run the four `--check` commands. If any recording changes, do not re-record. Report the cases and their first differing lines; Claude decides.

**Run and report.**
- The new tests and the edited test.
- `test_barge_in_short_finals.py`, `test_barge_in_interims.py`, `test_barge_in_hybrid.py`, `test_pickup_response_before_question.py`, `test_nov23_semantic_turn_recovery.py`, `test_background_replay.py`, `test_turn_shadow.py`, `test_turn_contact_rule.py`, `test_turn_shadow_production_mode.py` (private clips present), `test_pipecat_112_followups.py`, the ratchet and purity tests.
- The four `--check` commands with and without `TURN_POLICY=shadow`.
- `git diff --stat <handover commit> -- voice_runtime/brain.py` (must print nothing).

### Step L2: text

**Purpose.** The owner tested L1 on DEMO with a real call and asked to fix what went wrong (record at the end of §11). Two live-path decisions disagreed with the owner's rule S (§3.2):
- **A directed stop did not stop the bot.** A lone "rukiye" over a question was held.
  - The Haier tenant runs the opt-in transcript-only floor: `barge_in_require_transcript` = 1 and `barge_in_meaningful_words` = 3.
  - Under that floor the arbiter grants no short final at all, so no one- or two-word stop can ever claim the floor.
  - The shadow candidate recorded `v2_only_accept` at that moment.
- **A go-ahead phrase cut the greeting.** A three-word "haan to bolo" over the end of the greeting confirmed by word count. The identity question was then asked twice more.

L2 makes the live path follow rule S for both cases:
- A directed stop or wait claims the floor in every tenant profile, including the transcript-only floor.
- A go-ahead phrase never cuts the bot. That is the whole attention category: "haan bolo", "ji boliye", "bataiye", with or without yes or courtesy words, like L1's contact checks.

This narrows one sentence of §3.2 ("Preserve the explicit transcript-only floor") for directed stops only. Every other short final keeps that floor. Built and tested locally; deployment stays the owner's decision.

**Facts checked in the code** (handover tree; Claude ran a scratch prototype of exactly the changes below outside the repository):
- **The floor.** `WordConfirmedBargeInStrategy._short_final_reason` (`voice_runtime/barge_in.py`, about line 276) returns None first thing when `self._require_transcript` is set.
- **The live stop matcher.** `ConversationBrain._short_barge_in_context` (`voice_runtime/brain.py`, about line 5745) recognizes a stop with a hard-coded regex that matches one stop word only:
  - it matches `stop|wait|ruko|rukiye|rukie|रुको|रुकिए|रुकिये|बस` plus punctuation;
  - "रुको, रुको", "वेट करो" and "ruk jaiye" fall outside it.
- **The shadow stop matcher.** `voice_runtime/turn_decisions.py` compiles `DIRECTED_STOP` from the language packs' `directed_stop_words`. `tests/unit/test_turn_contact_rule.py::test_directed_stop_pattern_matches_real_brain_branch` pins the two matchers to the same set.
- **The go-ahead category.** `attention_only(text)` (`shared/orchestration/deterministic_answers.py`, about line 215) is the content-free attention category: contact checks, go-ahead phrases, hums and returned greetings. A bare "haan", "haan ji" or "ji" is not in it. `contact_check_only` (about line 245) is its contact subset, and its docstring already says go-ahead phrases "invite the bot to go on; they are no reason to stop it mid-sentence".
- **L1's branch.** It uses `contact_check_only`, about line 422 of `barge_in.py`.
- **Reply end in the brain.**
  - About line 2265, `brain.py` runs `_drop_stale_held_short_text` for contact-only held text whatever the guard (L1).
  - `_drop_stale_held_short_text` keeps every held text of ≥ `_HELD_MULTIWORD_MIN_WORDS` (3) meaningful words.
  - So with the guard off, a stale "हाँ बोलो। हाँ तो बोलो।" was dispatched at greeting end and the identity question was spoken again. The prototype reproduced this.
- **Prototype results.**
  - The new cases behaved as intended.
  - On the brain opening scenario with the guard on and off, the greeting played once and the next "हाँ बोल रहा हूँ।" confirmed identity on the first answer.
  - 35 related existing files (1,170 tests) failed only on the four parameters authorized below.
  - The four goldens were byte-identical.

**Do.**
1. **Language packs, `shared/orchestration/lang/{base,en,hi}.py`.** New words live only here (core purity ratchet).
   - Add the field `directed_stop_companions: frozenset[str] = frozenset()` to `base.py`, with a one-line comment: words that may stand beside a directed stop without making it content.
   - `hi.py` `directed_stop_words`: keep the existing words and add `"ruk"`, `"bas"`, `"रुक"`, `"रुकें"`, `"वेट"`, `"स्टॉप"`, `"स्टाप"`.
   - `hi.py` `directed_stop_companions`: `"karo"`, `"kijiye"`, `"kariye"`, `"jao"`, `"jaiye"`, `"ja"`, `"na"`, `"zara"`, `"jara"`, `"ek"`, `"minute"`, `"second"`, `"करो"`, `"कीजिए"`, `"करिए"`, `"करिये"`, `"जाओ"`, `"जाइए"`, `"जाइये"`, `"जा"`, `"ना"`, `"ज़रा"`, `"जरा"`, `"एक"`, `"मिनट"`, `"सेकंड"`.
   - `en.py` `directed_stop_companions`: `"a"`, `"just"`, `"minute"`, `"moment"`, `"second"`, `"sec"`.
2. **`shared/orchestration/deterministic_answers.py`.** Add `directed_stop_only(text) -> bool`: a directed stop or wait and nothing else.
   - **Tokens.** Use the module's `_tokens`, and treat "…" as punctuation, so "  WAit…!? " still matches.
   - **Length.** At most `_REACTION_MAX_WORDS` tokens.
   - **Allowed words.** Every token is a stop word (`_lang.union("directed_stop_words")`), a companion (`_lang.union("directed_stop_companions")`), a neutral word (`_NEUTRAL_WORDS`) or a contact word (`_CONTACT_WORDS`). At least one token is a stop word.
   - **Literals.** Add no literal word lists to this module.
   - **True for:** "रुकिए।", "rukiye", "रुको, रुको।", "अरे रुको, रुको, रुको।", "वेट करो।", "wait karo", "ruk jaiye", "बस बस", "bas", "stop please", "please wait", "wait a second", "ek minute ruko", "hello ruko", "रुकिए जी", "stop,".
   - **False for:** "ruko mat", "bas itna hi", "bas ho gaya", "ek minute", "hello", "हाँ", "stopping", "nonstop", "", "wait, I have a question", "रुकिए, मुझे कुछ पूछना है".
3. **`voice_runtime/brain.py`, three edits and nothing else.**
   - In `_short_barge_in_context`, replace the regex test with the shared matcher, under a new import alias `directed_stop_only as _directed_stop_only_reply` beside the existing ones. The position, the `(self._bot_speaking or self._reply_audio_started)` condition and the `"attention"` return stay. So do the `_closing` and caller-level checks before it.
   - At reply end (L1's line), use `_attention_only_reply` in place of `_contact_check_only_reply`. The latter stays imported; it has another use.
   - In `_drop_stale_held_short_text`, the multi-word exemption no longer applies to attention-only held text: `if words >= _HELD_MULTIWORD_MIN_WORDS and not _attention_only_reply(held): return False`. Every other rule of the method stays.
   - Report the line and method counts. They must stay ≤ 11,772 lines and at 267 methods.
4. **`voice_runtime/barge_in.py`.**
   - **The floor.** In `_short_final_reason`, the transcript-only floor still refuses every short final except one for which `directed_stop_only(text)` holds. Such a final goes through the same checks as today:
     - recent caller VAD;
     - the brain context `"attention"`;
     - the background, start-protection and caller-level checks.
     
     Rewrite the comment above it to say exactly this.
   - **The hold.** L1's branch holds while the bot speaks when `attention_only(text)` holds and `_non_substantive_transcript(text)` does not. A hum keeps today's non-substantive handling without the event.
     - The hook (`on_contact_check`, zero arguments) stays.
     - The event (`barge_in_contact_check_held`) and its text-free shape stay.
     - The rest of the branch stays.
   - **Docstrings.** Update the module docstring and the `on_contact_check` argument text: contact check or go-ahead.
5. **`voice_runtime/turn_decisions.py`.** `refined_short_word_class` uses `directed_stop_only(text)` in place of `DIRECTED_STOP.fullmatch(...)`. Remove `DIRECTED_STOP`, `_STOP_WORDS`, `_STOP_PUNCTUATION` and any import left unused. Shadow and the live path then share one matcher.
6. **`voice_runtime/pipeline.py`.** No change.
7. **Tests.**
   - **New `tests/unit/test_directed_stop_and_go_ahead.py`.** Reuse the fixtures of `tests/unit/test_barge_in_contact_checks.py` and `tests/unit/test_turn_contact_rule.py`.
     - **The matcher table** above.
     - **The arbiter at Haier's floor.** Use `require_transcript=True`, `meaningful_words=3` and the real brain short context (`StubBrain(ask="yes_no")._short_barge_in_context`), with the bot speaking:
       - the stop finals confirm with reason `contextual short final (attention)`;
       - "अरे रुको, रुको, रुको।" confirms by count;
       - "हाँ बोलो।", "हाँ तो बोलो।", "ji boliye" and "haan haan bolo" give CONTINUE, one hook call each and no confirmation;
       - "हाँ" and "नहीं" give CONTINUE without the hook, because the floor stays;
       - "ruko mat" gives CONTINUE;
       - a stop with no recent caller VAD, with start protection and no caller reference, or with a background-suspect verdict does not confirm;
       - the brain context during closing stays None.
     - **The arbiter without the floor.** With `min_words` 2 and then 3, the same go-ahead finals give CONTINUE, which changes the old cut by count. The stop finals still confirm.
     - **Interims.** A go-ahead interim is held with the hook and resets interim stability. A later content-bearing interim or final confirms as today.
     - **Brain opening scenario, guard on and guard off.** Over the opening greeting, add a two-word go-ahead final aged 6 s and a three-word go-ahead final aged 3 s. Check that:
       - the greeting plays once;
       - there is no `opening_greeting_interrupted`, `opening_greeting_recovered` or `pickup_hello_answered`;
       - nothing is spoken at greeting end;
       - the next "हाँ बोल रहा हूँ।" confirms identity with no re-ask.
     - **Brain, guard off, recent go-ahead.** A go-ahead final aged 0.2 s at greeting end. Pin what is spoken, as L1 did for a recent "Hello".
   - **Authorized edit of exactly one existing test.** It is `tests/unit/test_turn_contact_rule.py::test_directed_stop_pattern_matches_real_brain_branch`.
     - Import `directed_stop_only` in place of `DIRECTED_STOP` and assert `directed_stop_only(text) == matches` beside the unchanged brain-branch assertion.
     - In its table only "wait please", "stop," and "bas" change, to True.
     - Every other case stays, and new cases go in the new file.
   - **Every other existing test stays unchanged.** Search `tests/` for `require_transcript`, `meaningful_words`, `directed_stop`, `DIRECTED_STOP`, `contact_check`, `attention_only`, `boliye`, `bolo` and `रुक`, and run what you find. If another existing test pins the old behavior, set the row to BLOCKED and name it.
8. **Goldens.** Run the four `--check` commands with `TURN_POLICY` unset and with `TURN_POLICY=shadow`. If any recording changes, do not re-record. Report the cases and their first differing lines.

**Run and report.**
- The new file and the edited test.
- The searched files, plus `test_barge_in_contact_checks.py`, `test_barge_in_short_finals.py`, `test_barge_in_interims.py`, `test_barge_in_hybrid.py`, `test_background_opt_in.py`, `test_background_replay.py` and `test_turn_shadow_production_mode.py` (private clips present).
- Also `test_turn_shadow.py`, `test_turn_decisions.py`, `test_turn_contact_rule.py`, `test_pickup_greeting_recovery.py`, `test_pickup_response_before_question.py`, `test_nov23_semantic_turn_recovery.py`, `test_hold_wait_handling.py`, `test_pipecat_112_followups.py`, the ratchet and purity tests, and `tests/golden`.
- The eight `--check` runs.
- `wc -l voice_runtime/brain.py` and `git diff --stat <handover commit> -- voice_runtime/brain.py`.

**Out of scope here.** These come in later steps, after L2:
- **L3.** The unheard-reply guard holds an identity answer given at the start of an identity re-ask.
- **Understanding defects seen in the same call.** A go-ahead plus "what are you saying?" after a hold was taken as a yes. A wait request followed by content in one turn was taken as a hold.

### Step L3: text

**Purpose.** In the owner's DEMO test call (record at the end of §11), the unheard-reply guard (`unheard_reply_guard_enabled`, on for Haier) took two wrong decisions:
- **The caller answered twice.**
  - The caller had heard the identity question in the greeting. They answered it 0.05 s after the bot began the rephrased identity question.
  - The guard treated that answer as a reaction to an unheard reply (`unheard_reply_not_answered`, `early_cut`, 1.3 s played) and asked the same question again.
- **An answer was applied to a question the caller never heard.**
  - The caller cut the purpose line with a wait request before its question started (`reply_cut_measured`: 0 of 2 sentences heard).
  - The hold turn consumed the guard's record. After the hold, the caller's go-ahead plus "what are you saying?" was taken as a yes to the never-heard question, and the bot moved on.

L3 fixes both in `_take_unheard_reply` and changes nothing else in the guard.

**Facts checked in the code** (Claude ran a scratch prototype of exactly these changes outside the repository):
- **The record.** `_note_unheard_reply` (`voice_runtime/brain.py`) records a cut workflow reply with `reason` `early_cut` (under `_REPLY_HEARD_MIN_S` = 2.0 s played) or `question_not_started`.
- **The check.** `_take_unheard_reply(text, signal)` pops that record on every caller turn. It returns it only for the caller's very next turn, when the turn is a bare yes/no (`_bare_yes_no_turn`: any turn labelled `affirm` or `refusal`) or an attention reaction. The turn handler then repeats the reply (`_repeat_unheard_reply`) instead of answering.
- **The identity tracker.** `IdentityConfirmation` (`voice_runtime/identity_confirmation.py`) counts every identity question the bot has spoken, by wording (`observe_bot`, `_asked`). It knows the identity sentences of a text (`_ask_sentences`), including the re-ask ladder rungs.
- **The hold turn.** It calls `_take_unheard_reply` like any turn (about line 7895). The record is cleared because a `hold` signal is neither bare nor attention. `_hold_ack_reply` (a bare "haan" right after the hold acknowledgement) is computed just after it and only reads state.
- **Prototype results.**
  - Unit cases: an identity re-ask after the greeting's identity question is no longer held for a self-identification, a "haan" or a "nahi". An attention reaction is still held. A first-time identity ask cut early is still held. `question_not_started` is unchanged.
  - The SMS-flow harness of `tests/unit/test_midday_call_review_runtime.py` ran a reply cut 0.9 s in, then "एक मिनट रुकिए।" (acknowledged hold), then "हाँ बोलो।": the reply was repeated, with one `unheard_reply_not_answered`. Without L3 the go-ahead was answered as a yes.
  - The related suites passed and the four goldens were byte-identical.

**Do.**
1. **`voice_runtime/identity_confirmation.py`.** Add to `IdentityConfirmation`:
   ```python
   def asked_before(self, text: str) -> bool:
       """Whether ``text`` asks the identity question again: an identity
       question had already been spoken before the one(s) in ``text``."""
       asks = self._ask_sentences(text)
       return bool(asks) and sum(self._asked.values()) > len(asks)
   ```
2. **`voice_runtime/brain.py`, `_take_unheard_reply`.** Two changes, nothing else in the guard.
   - **The hold keeps the record.** The method takes a keyword `waiting: bool = False`. When `waiting` is true and the record exists and this is the record's next turn (`self._turn_counter == record["turn"] + 1`), keep the record for the caller's following turn (`self._unheard_reply = dict(record, turn=self._turn_counter)`) and return None. Say in the docstring: a wait request keeps the record for the caller's turn after the wait.
   - **An identity re-ask.** Add to the existing condition list one clause: `record["reason"] == "early_cut" and not self._attention_reaction(text) and self._identity.asked_before(record["text"])` returns None. Comment: a cut identity re-ask; the caller answers the question already heard.
3. **`voice_runtime/brain.py`, the call site** (about line 7895). Compute `hold_ack_reply = self._hold_ack_reply(text, signal, decision)` first, then `unheard = None if completed_followup else self._take_unheard_reply(text, signal, waiting=signal == "hold" or hold_ack_reply)`. Keep the comment about the bare acknowledgement above `hold_ack_reply`. The `_end_hold` line and every branch below stay as they are.
4. **Budget.** After L2 the brain has 11,701 lines; the prototype added 10. Report the brain line count, which must stay ≤ 11,772, and the method count, which must stay at 267 (no new brain method).
5. **Tests.** Add a new file, `tests/unit/test_unheard_guard_reask_and_wait.py`. Reuse `tests/unit/test_midday_call_review_runtime.py` (`_sms_call`, `_cut`, `_said`, `_events`) and the identity fixtures of `tests/unit/test_workflow_identity_coherence.py` or `tests/unit/test_identity_reask_before_entry.py`.
   - **Identity re-ask, unit level.** An `IdentityConfirmation` (standard mode, subject "Gaurav") has observed a greeting ending in "क्या मेरी बात Gaurav जी से हो रही है?" and then the first re-ask rung. A reply made of that rung is cut 1.32 s in.
     - The next turn's "हाँ बोल रहा हूँ।" (`affirm`), "हाँ" (`affirm`) and "नहीं" (`refusal`) return None.
     - "हेलो।" returns the record.
     - Without the greeting's question (a first-time ask), "हाँ" and "हाँ बोल रहा हूँ।" return the record.
     - A `question_not_started` record over the rung returns the record for "हाँ".
   - **Identity re-ask, assembled.** A workflow identity gate whose first reply does not confirm identity must re-ask. Use strict mode or a go-ahead the gate does not accept; report what you used.
     - Answering at the start of the re-ask (cut 0.05 s in) with "हाँ बोल रहा हूँ।" confirms identity.
     - The next workflow question is spoken once, with no `unheard_reply_not_answered`.
   - **Wait keeps the record.**
     - In the SMS-flow harness, cut the reply 0.9 s in, then send "एक मिनट रुकिए।" (one `hold_acknowledged`, record kept), then "हाँ बोलो।". The reply is spoken again, with one `unheard_reply_not_answered`.
     - After the hold acknowledgement, a bare "हाँ।" inside its window (`hold_ack_reply_ignored`) and then a second "एक मिनट रुकिए।" both keep the record. The following "हाँ बोलो।" gives exactly one repeat. Claude's prototype showed this.
     - A real answer to a reply the caller had heard (no record) is unchanged.
     - The repeat still happens once per reply (`test_the_repeat_happens_once_so_the_call_cannot_loop` stays green).
   - **Every existing test stays unchanged.** Search `tests/` for `unheard`, `_take_unheard_reply`, `hold_ack`, `identity_reask` and `asked_before`, and run what you find. If an existing test pins the old behavior, set the row to BLOCKED and name it.
6. **Goldens.** Run the four `--check` commands with `TURN_POLICY` unset and with `TURN_POLICY=shadow`. If any recording changes, do not re-record. Report the cases and their first differing lines.

**Run and report.**
- The new file.
- `test_midday_call_review_runtime.py`, `test_nov23_semantic_turn_recovery.py`, `test_remaining_runtime_corrections.py`, `test_stale_held_short_text.py`, `test_hold_wait_handling.py`, `test_identity_reask_before_entry.py`, `test_workflow_identity_coherence.py`, `test_brain_unheard_reply.py`, `test_barge_in_contact_checks.py` and `test_directed_stop_and_go_ahead.py`.
- The searched files, the ratchet and purity tests, and `tests/golden`.
- The eight `--check` runs.
- `wc -l voice_runtime/brain.py` and `git diff --stat <handover commit> -- voice_runtime/brain.py`.

**Out of scope, open for the owner.** In the same call, a repeated wait followed by a time preference in one turn was taken as a hold. That is the hold corroboration in `shared/orchestration/hold_intent.py`, tuned on 1,841 DEMO calls. Changing it needs the owner's decision and labelled calls. The post-hold go-ahead defect is covered by item 2 of this step.

### Step L4: text

**Purpose.** In the owner's DEMO test call of 2026-12-08 at 12:41 (record at the end of §11), the owner said "Hello" at pickup. The greeting then played twice in full, back to back.
- **The race.** The caller spoke while the call's first TTS socket was still connecting (674 ms). `StreamingTTSRouter.start()` holds the StartFrame until that start-up connect is done (`70fc8c07`, 2026-10-26), so the greeting's frames waited behind it in the router's input queue.
- **Why the interruption missed.** The hello's speech start broadcast an `InterruptionFrame`. It is a SystemFrame, and Pipecat dequeues SystemFrames before data frames. The router handled the interruption first, found nothing to cancel, and synthesized the greeting afterwards.
- **Why the caller heard it twice.** The brain had correctly taken the interruption as cancelling the queued greeting (`opening_greeting_interrupted`, 0.0 s played). At the pickup turn it spoke the greeting once more (`opening_greeting_recovered`).
- **Why it shows now.** Before L1 and L2, the hello's final cut the playing first copy by transcript. Now a contact check or a go-ahead no longer cuts, so both copies play.

L4 moves the wait out of `start()`. The call's first downstream non-system frame waits instead, in Pipecat's processing task, where an interruption cancels it like any queued reply. The brain does not change.

**Facts checked in the code** (Claude ran a scratch prototype of exactly this change outside the repository):
- **Pipecat 1.13.**
  - `FrameProcessorQueue` (`pipecat/processors/frame_processor.py`) dequeues in three tiers: the StartFrame, then SystemFrames, then data and control frames.
  - The input task processes system frames itself, so `start()` runs there. It moves every other frame to the process queue.
  - `_start_interruption` cancels the process task and resets the process queue. Frames still in the input queue are untouched.
- **The router** (`voice_runtime/tts_router.py`).
  - `setup()` begins the connect (`_begin_startup_connect`).
  - `start()` waits for it with `asyncio.wait_for(asyncio.shield(task), timeout=_STARTUP_CONNECT_WAIT_S)` and records `tts_startup_connect` (`held_ms`, `timed_out`).
  - `_shutdown_providers` cancels a connect that is still pending.
- **The brain** (`voice_runtime/brain.py`).
  - On the caller's speech start it calls `_interrupt_opening_greeting()` (its comment: "also cancel a queued greeting before its first audio").
  - `_answer_pickup_hello` speaks an interrupted, unheard greeting once more.
  - Both are right once the interruption really cancels the queued greeting.
- **DEMO data** (read-only; 905 calls since 2026-11-20 have the start-up event).
  - 19 greetings were interrupted before any audio.
  - 2 of those interruptions fell inside the start-up wait.
  - The owner's call is the only recovered greeting whose first copy also played.
- **Prototype results.**
  - **Router alone.** A pipeline test uses the router with a 0.4 s connect, queues a greeting, then an `InterruptionFrame` during the connect. It fails on the current code (the greeting is synthesized) and passes with the change. The next reply is synthesized on the same socket, with one connect.
  - **Assembled.** A brain + router + paced-output test sends a pickup hello during a 0.5 s connect. The current code synthesizes the greeting twice; with the change, once.
  - **Tests that pin the old wait.** Four tests in `tests/unit/test_sarvam_tts_warm_spare.py::TestRouter` pin where the wait used to be. They are listed in Do 3.
  - **Suites and goldens.** The tts, router, filler, greeting, pickup, transcript-playout, production-mode and ratchet suites passed: 1,110 tests plus those four, after the edits in Do 3. The four goldens were byte-identical under both selectors.

**Do.**
1. **`voice_runtime/tts_router.py`.**
   - **`start()`.**
     - It keeps `await super().start(frame)`, and starts the connect when `setup()` did not (`self._startup_connect or self._begin_startup_connect()`).
     - It no longer waits. When a connect task exists, it sets `self._startup_deadline = loop.time() + _STARTUP_CONNECT_WAIT_S`.
     - Rewrite its docstring. Say why the greeting waits for the connect, and why the wait is not in `start()` (the queue tiers and this DEMO call). Keep the best-effort contract.
   - **New method `_await_startup_connect()`.**
     - It records when the first wait began in `self._startup_wait_started`, kept across an interrupted wait.
     - If the connect task exists and is not done, it runs `await asyncio.wait({task}, timeout=max(0.0, deadline - loop.time()))`. `asyncio.wait` never cancels the task; a cancelled caller just propagates `CancelledError`.
     - It then clears `_startup_deadline` and logs. It records the same `tts_startup_connect` event with the same fields: `held_ms`, counted from the first wait, and `timed_out`.
     - It warns on a timeout, as `start()` did.
   - **`process_frame`.** Its first statement: `if self._startup_deadline is not None and direction == FrameDirection.DOWNSTREAM and not isinstance(frame, SystemFrame): await self._await_startup_connect()`. Non-system frames are processed in the processing task. System frames, `InterruptionFrame` included, never wait. Import `SystemFrame`.
   - **State and comment.** Initialize `_startup_deadline` and `_startup_wait_started` to None in `__init__`. Update the `_STARTUP_CONNECT_WAIT_S` comment: the first reply waits, counted from the router's start.
   - **Nothing else changes:** `setup()`, `_begin_startup_connect`, `_warm_engine`, `_shutdown_providers` and the bound's value.
2. **Tests.** Add a new file, `tests/unit/test_tts_startup_interruption.py`, through real Pipecat queues. Use `PipelineWorker`, `_run_worker` and `until` from `tests/unit/test_filler_interruption_pipeline.py`, and `FakeProvider` and `FakeRecorder` from `tests/unit/test_tts_router_flush_finals.py`. Give the router a fake key through `api_key_reference: "env:…"` and a monkeypatched variable.
   - **Interrupted during the connect.** Queue an interruption while the connect is pending.
     - Nothing is synthesized after the connect.
     - The next reply is synthesized once, on the same socket (one `connect`).
     - `tts_startup_connect` has `timed_out` False.
   - **No interruption.** Synthesis starts only after the connect, and `held_ms` covers most of the connect time.
   - **Hung handshake.** The first reply is released at the bound (`timed_out` True), and the connect is not cancelled.
   - **End to end.** Assemble brain + router (slow-connect provider) + paced output: `ObservedOutput` with the FreeSWITCH serializer, as in `tests/unit/test_pickup_greeting_pipeline.py`.
     1. Speak the greeting.
     2. During the connect, queue `UserStartedSpeakingFrame` and `InterruptionFrame`.
     3. Send a "hello" final and `UserStoppedSpeakingFrame`.
     4. Check: exactly one greeting is synthesized (the recovery), `opening_greeting_recovered` once, the recovered greeting is heard (`opening_greeting_heard`), and one connect.

   Claude's prototype of these tests lives outside the repository. Write your own.
3. **Authorized edits**, only in `tests/unit/test_sarvam_tts_warm_spare.py::TestRouter`:
   - **`test_start_holds_until_the_socket_is_open`.** Rename it; it now tests that the first reply waits.
     - After `start()` there is no `tts_startup_connect` event yet.
     - After `await router._await_startup_connect()` the connect is done, and the event has `timed_out` False and `held_ms` ≥ 100.
   - **`test_a_slow_handshake_stops_holding_the_start`.** Rename it. Call `_await_startup_connect()` after `start()`, with the same assertions.
   - **`test_start_without_setup_still_connects`.** Wait for the connect (`_wait_for`) instead of asserting right after `start()`.
   - **`test_the_greeting_finds_an_open_socket`.** Call `_await_startup_connect()` after `start()` and before synthesizing.
   - **Module docstring.** Update its sentence about the StartFrame wait.

   If any other existing test pins the old behavior, set the row to BLOCKED and name it.
4. **Brain.** Do not change it. `git diff <handover commit> -- voice_runtime/brain.py` must be empty.
5. **Goldens.** Run the four `--check` commands with `TURN_POLICY` unset and with `TURN_POLICY=shadow`. If any recording changes, do not re-record. Report the cases and their first differing lines.

**Run and report.**
- The new file and `tests/unit/test_sarvam_tts_warm_spare.py`.
- Every file from `ls tests/unit/*.py | grep -i -E "tts|router|filler|greeting|opening|pickup|startup|transcript_playout|core_ratchet|pipecat_112|sarvam|shadow_production"`.
- Search `tests/` for `tts_startup_connect`, `_startup_connect`, `_STARTUP_CONNECT_WAIT_S` and `start-up connect`, and run what you find.
- The eight `--check` runs and `git diff --stat <handover commit>`.

**Out of scope, open for the owner.** Before the greeting's first audio, a caller's first words that are neither a pickup salutation nor a go-ahead still cancel the greeting. The bot then answers them without having introduced itself. This is pre-existing: 12 of the 19 pre-audio interruptions on DEMO since 2026-11-20 had no greeting recovery. Whether the opening greeting should be protected from pre-audio speech is a behavior decision for the owner.

### Step L5: text

**Purpose.** In a DEMO call of 2026-12-08 at 17:57 (record at the end of §11), the bot spoke its whole greeting again after the caller had answered it.
- **The cut.** The caller answered the greeting's question as it ended. The barge-in discarded the last ~0.1 s of greeting audio, so the playback fence never came and the greeting counted as unheard (`opening_greeting_interrupted`, 5.06 s played).
- **The replay.** Live STT turned the answer into a pickup salutation. `_answer_pickup_hello` speaks an interrupted, unheard greeting again in full (`opening_greeting_recovered`).
- **A correct yes would have fared the same** in this answer-contract flow. `_pickup_response_before_question` compares the played seconds with `_greeting_question_heard_after(text)`, which assumes 14 characters a second. This voice speaks about 20: the 104-character greeting lasted about 5.2 s, and the estimate put its question at 5.79 s.

L5 times the question at the greeting's own speaking rate once its synthesized length is known. A greeting cut after its question had played is then no longer spoken again in full: a pickup salutation gets only the question (as after a fully played greeting), and a yes answers it.

**Facts checked in the code** (Claude ran a prototype of exactly this change outside the repository):
- **The router.** When a marked generation's synthesis completes, `ReplyTTSCompleteFrame.sentences` lists (characters, audio seconds) per sentence (`voice_runtime/tts_router.py`, the completion push). The greeting carries a marker (`_push_reply_marker`). In streaming mode the split between sentences is a character-share approximation (`_sentence_index`), but the total is the exact synthesized length. L5 uses only the total.
- **The brain** (`voice_runtime/brain.py`).
  - `_on_reply_tts_complete` reads that frame for the greeting only to set `failed`.
  - `_greeting_question_heard_after` has one caller, `_pickup_response_before_question` (and `tests/unit/test_pickup_response_before_question.py`).
  - In `_answer_pickup_hello`, `recover` is: interrupted or failed, not heard, not yet recovered. Otherwise the reply is `entry_question(opening["text"])` with `pickup_hello_answered`.
  - Ratchet: 11,709 lines (ceiling 11,772); 267 methods (the ceiling: no new method); `_handle_turn` 776 lines (the ceiling: untouched).
  - The goldens record `opening_greeting_interrupted` and `pickup_hello_answered`, so no event or event field may change.
- **DEMO data** (read-only, since 2026-11-20). 47 greetings were spoken again: 7 cut before any audio, 38 after less than 60 % of their estimated audio, 2 after more than 90 % (this call and `cv_381a226ea384`, 2026-12-04).
- **Prototype results.** 13 new tests: 7 fail on the current brain, and all pass with the change. The 20 unit files that touch the greeting, pickup or identity rule (1,082 tests) pass with the ratchet and purity tests. The four goldens were byte-identical under both selectors. The brain grew to 11,722 lines.

**Do.**
1. **`voice_runtime/brain.py`.**
   - **`_on_reply_tts_complete`.** After the `failed` branch: when the frame's marker is the greeting's, the frame is not failed and it has sentences, store `opening["audio_s"]`, the sum of the sentence seconds. Comment why. Do not add the key to `_prepare_opening_greeting`; read it with `opening.get("audio_s")`.
   - **`_greeting_question_heard_after(text, audio_s=None)`.** Same sentence split. `rate = len(text.strip()) / audio_s` when `audio_s` is truthy, else 14.0. Return `before / rate + min(1.5, len(question) / (2 * rate))`. With no `audio_s` the result must be exactly today's. Update the docstring with this DEMO reason.
   - **`_pickup_response_before_question`.** Pass `opening.get("audio_s")`.
   - **`_answer_pickup_hello`.** `question_heard` = the greeting was interrupted and its played seconds are at least `_greeting_question_heard_after(opening["text"], opening.get("audio_s"))`. `recover` also requires `not question_heard`. Comment why.
   - **Nothing else.** No new method, no change to `_handle_turn`, no new event and no new event field.
2. **Tests.** Add `tests/unit/test_greeting_question_heard_timing.py`, built on the fixtures of `tests/unit/test_pickup_greeting_recovery.py` (`brain`, `greet`, `cut`, `hello_turn`, `spoken`, `GREETING`, `QUESTION`). The router reports a length that makes the voice 20 characters a second, through `ReplyTTSCompleteFrame` for the greeting's marker.
   - **The estimate.** It is unchanged with no length or a zero length, equal at 14 characters a second and smaller at 20.
   - **Salutation after the question.** Cut 0.1 s before the reported end, then a salutation (Latin and Devanagari forms). The bot speaks `[GREETING, QUESTION]`. There is no `opening_greeting_recovered`; `pickup_hello_answered` has `opening_heard` False. Identity is not confirmed, and no decision call is made.
   - **Salutation over the intro.** Same length, cut at 1.0 s: the greeting is spoken again in full, once.
   - **Answer contract.** After the question, yes forms are neither `_pickup_response_before_question` nor `_pickup_hello_pending`. Over the intro (1.0 s), a yes is still pending.
   - **No completed length.** No report, a `ReplyTTSInterruptedFrame`, a stale marker or a failed completion: the key stays absent, and the same late cut replays the greeting in full (the estimate decides).

   Claude's prototype of these tests lives outside the repository. Write your own.
3. **Existing tests.** None should change. If one does, set the row to BLOCKED and name it.
4. **Router.** Do not change it. `git diff <handover commit> -- voice_runtime/tts_router.py` must be empty.
5. **Goldens.** Run the four `--check` commands with `TURN_POLICY` unset and with `TURN_POLICY=shadow`. If any recording changes, do not re-record. Report the cases and their first differing lines.

**Run and report.**
- The new file.
- Every file from `grep -rlE "_opening_greeting|ReplyTTSCompleteFrame|opening_greeting|pickup|_greeting_question_heard_after|identity_rule|GreetingPlay" tests/unit`, with `tests/unit/test_core_ratchet.py` and `tests/unit/test_core_purity.py`.
- The eight `--check` runs, `git diff --stat <handover commit>` and the brain's line count.

**Out of scope, open for the owner.**
- The barge-in that cut the greeting's last 0.1 s was confirmed on 1 s of sustained speech before any transcript existed: the first live transcript came in another script and was re-transcribed. The L1 contact-check hold needs that text. This is unchanged.
- An answer that live STT turns into a salutation still gets the question once more; after L5 it is only the question.

### Step L6: text

**Purpose.** On 2026-12-09 two DEMO calls and six production calls accepted the caller's identity from a word that could not have answered the identity question (record at the end of §11).
- **A held word.** A one-word yes spoken 1.2 s into the greeting was held while the greeting played. A later cut dispatched it alone, and it started the workflow.
- **A later yes.** A greeting was cut before its question. The caller's first turn was side talk, and the bot's reply asked something else. The next one-word yes started the workflow. The identity question was never played in that call.
- **A yes over the intro.** On production, greetings cut in their first seconds were followed by a reply that began with a yes.

Three rules turn a yes into the opening's workflow entry: the router's leading affirmation (`affirm_entry_workflow`), a sample match of the confirmation intent (`intent_workflow`), and the model's reading (`llm_affirm_entry_workflow`, or `llm_intent_workflow` naming the confirmation intent). None of them asks whether the opening question was heard. `_pickup_response_before_question` does ask, but only for a plain yes or an attention phrase, only in an answer-contract flow, only on the first reply, and by the seconds played at the cut.

**The rule L6 adds.** A yes starts the opening's workflow only when the caller could have heard the opening question. Otherwise the bot asks that question, once, and the next yes answers it.
- **Unheard** is decided where the brain retires the opening today, at the caller's first substantive turn:
  - the greeting was cut, or its synthesis failed, before its playback fence; and
  - what had played **when the words of this turn began** is less than `_greeting_question_heard_after(text, audio_s)`. When the turn's speech began before the cut, the seconds played at the cut are reduced by the time between the two. With no speech start on record, the seconds played at the cut decide.
- **While unheard**, a decision that would start the opening's workflow through its confirmation becomes `entry_resume`: the bot speaks the pending opening question, as it already does for an acknowledgement that did not route. Nothing of that turn is kept as an identity or decision outcome.
- **It ends** when the opening question has been asked again: the bot's own re-ask once it was spoken, in whatever wording or language, or any later reply that ends on the identity question or on the opening's own question. A re-ask that was rewound with its turn never played and ends nothing.
- **Every other meaning keeps its route**: a refusal, a wrong number, a question, a do-not-call request, another journey.
- **Scope.** Bots whose opening question gates a workflow (`router.affirm_entry` is set) and that have no collections policy. `_pickup_response_before_question` stays as it is, answer-contract flows only: there a plain yes or attention phrase on the first reply still gets the greeting again. L6 holds what that guard does not catch, on every gated bot.

**Facts checked in the code** (Claude ran a prototype of exactly this change outside the repository):
- **Ratchet** (`tests/unit/core_ratchet_baseline.json`).
  - `voice_runtime/turn_understanding.py` is at its ceiling of 743 lines: the change there must be net zero.
  - `voice_runtime/brain.py`: 11,722 of 11,772 lines; 267 methods (the ceiling: no new method); `_handle_turn` 776 lines (the ceiling: one line is swapped, none added).
  - `shared/orchestration/router.py`, `voice_runtime/identity_confirmation.py` and `voice_runtime/turn_recovery.py` are not size-tracked.
- **Goldens.** A dialog golden records the whole opening dictionary in `open_turn_semantic_snapshot` (case `pickup_after_cut`). A new key written by `_interrupt_opening_greeting` changes that recording, so the cut time is a brain attribute, not a key.
- **The brain** (`voice_runtime/brain.py`).
  - `_handle_turn` retires the opening with `self._opening_greeting = None`, right after the pickup check. `audio_started_at` is in scope there: the wall-clock start of the turn's earliest accepted speech episode (`TranscriptSpeechTiming`).
  - `_consume_pending_turn` calls `_begin_reply_tracking()` before the turn runs, so `_reply_audio_started_at` is already None in `_handle_turn`. The time of the cut has to be kept at the cut.
  - After understanding, a CHAT decision with an affirm signal and a pending opening question becomes `entry_resume` (the block before `identity = self._identity`). The `entry_resume` branch of the dispatch chain speaks `_pending_opening_question()`, adapted when the conversation language differs.
  - `self._goal_session.apply(orchestrated)` moves the goal session's identity state on a `confirmed` decision. A held turn must therefore carry no decision.
  - `_rollback_open_turn` sets `_last_bot_reply` back to the previous bot turn when the rewound turn's reply never played.
  - A greeting can be generated (`_say_opening_greeting(text, authored=False)`). The re-ask always comes from the authored greeting (`_pending_opening_question`).
- **The understanding stage** (`voice_runtime/turn_understanding.py`). `run()` ends with `collaborators.router.apply_entry_fallback(...)`, the one call every decision passes after the model stage. `collaborators.identity` is the call's `IdentityConfirmation`.
- **Prototype results.** 23 new tests: 21 fail on the current code, and all pass with the change. A wide related selection passes with the ratchet and purity tests: 2,385 tests, the new ones of L6 and L7 included (opening, pickup, greeting, understanding, identity, router, recovery, unheard, hold, workflow, brain). The four goldens were byte-identical under both selectors. No existing test changed. The brain grows to 11,724 lines.
- **DEMO data** (read-only, since 2026-11-20). 166 greetings were interrupted before their playback fence. In 28 of them the first routed turn was the opening's yes, on a greeting that ends with a question. By the brain's own estimate, 20 to 23 of those greetings had been cut before the question, and 2 to 4 more yes words were spoken before it (the range is the estimate at 20 and at 14 characters a second). 1 to 6 would stand.

**Do.**
1. **`voice_runtime/identity_confirmation.py`, `IdentityConfirmation.__init__`.** Three attributes with a comment:
   - `opening_unheard: str | None = None`: the rendered opening whose question the caller has not heard.
   - `opening_reasked = False`: the bot has been told to ask it again.
   - `opening_spoken: int | None = None` (review, round 2; it replaces `opening_last_reply`): the number of bot turns on record when the caller's previous turn began.
2. **`voice_runtime/turn_recovery.py`.** A new function `retire_opening_greeting(brain, audio_started_at)`. Import `entry_question` from `shared.orchestration.phrases` at module level. Give it a docstring that states the rule and the two DEMO cases.
   - It takes the opening and sets `brain._opening_greeting = None`, in every case.
   - **An opening was pending** (the first substantive turn). Reset both attributes, then set `opening_unheard = opening["text"]` only when all of these hold:
     - `brain._policy is None`, and `brain._pending_opening_question()` is not empty (a gate exists and the authored greeting has a question);
     - the opening is not `heard`, and it is `interrupted` or `failed`;
     - `entry_question(opening["text"])` is not empty;
     - the seconds heard are less than `brain._greeting_question_heard_after(opening["text"], opening.get("audio_s"))`. The seconds heard are `opening["played"]`, reduced by `brain._opening_cut_at - audio_started_at` (never below zero) when both times are known and the speech began before the cut.
   - **`spoken`** (review, round 2): the number of turns in `brain._recorder.turns` whose role is `"bot"`. A rewind and `_supersede_unheard_reply` both delete the record of a reply that never played, so this number goes back with them. Texts are not compared: a re-ask can repeat the words of the reply before it.
   - **No opening was pending** (a later turn) and `opening_unheard` is set. Take `last = brain._last_bot_reply`:
     - `spoken == opening_spoken`: no reply stands since the previous turn began, so a re-ask that was rewound never played. Set `opening_reasked = False`. Keep a one-line comment that says so.
     - otherwise, when `opening_reasked` is set, or `identity.is_identity_ask(last)`, or `entry_question(last) == entry_question(opening_unheard)`: the question has been asked again. Set `opening_unheard = None`.
     - otherwise leave both.
     - Then, in every case, store `opening_spoken = spoken`.
     - `last` is no longer compared with `opening_unheard`.
   - **Where `opening_unheard` is set** (the pending branch), also store `opening_spoken = spoken`.
3. **`voice_runtime/brain.py`** (two added lines and one swapped line; no new method).
   - `__init__`: `self._opening_cut_at: float | None = None`, next to `_opening_greeting`.
   - `_interrupt_opening_greeting`: `self._opening_cut_at = time.time()`, after `played` is stored. Do not add a key to the opening dictionary.
   - `_handle_turn`: replace `self._opening_greeting = None` with `turn_recovery.retire_opening_greeting(self, audio_started_at)`. Keep the two comment lines above it. `_handle_turn` stays at 776 lines.
4. **`shared/orchestration/router.py`, `apply_entry_fallback`.** A new keyword `question_unheard: bool = False`. Before the existing checks:
   - when `question_unheard`, `active_workflow is None`, `allow_affirm_entry`, an affirm entry exists, the decision is `WORKFLOW` with `action == self._affirm_entry[1]`, and `decision.signal == "affirm" or decision.intent == self._affirm_entry[0]`:
   - return `RouteDecision(kind=RouteKind.CHAT, confidence=decision.confidence, reason="entry_resume", signal="affirm")`.
   - Extend the docstring: what `question_unheard` means, and that every other meaning keeps its route.
5. **`voice_runtime/turn_understanding.py`, the end of `run()`** (net zero lines; no line over 119 characters).
   - Pass `question_unheard=bool(collaborators.identity.opening_unheard)` to `apply_entry_fallback`.
   - The `entry_fallback` trace stage stays byte-identical for today's outcomes: `decided` with reason `entry_reprompt`, otherwise `passed` with `unchanged`. For the new outcome it is `decided` with reason `entry_resume`.
   - When the returned reason is `entry_resume`: the result carries `classification=None` and `orchestrated=None`, and `collaborators.identity.opening_reasked` is set to True.
   - The prototype fits this by folding the four-line `trace.add` call into two lines.
6. **Nothing else.** No new event, no new event field, no new port, no change to `_pickup_response_before_question` or `_answer_pickup_hello`.
7. **Tests.** Add `tests/unit/test_opening_answer_before_question.py`, on the fixtures of `tests/unit/test_pickup_greeting_recovery.py` (`brain`, `greet`, `cut`, `hello_turn`, `spoken`, `GREETING`, `QUESTION`) and `greet_with_completed_audio`, `LATE_CUT_S` from `tests/unit/test_greeting_question_heard_timing.py`. Give the brain a gate: a `TurnRouter` whose confirmation intent has bare yes samples and routes to a workflow, the same list in `_config.intents`, a stand-in `_workflows`, and `_handle_workflow` and `_generate_reply` as `AsyncMock`.
   - **Yes over the intro** (cut at 0.8 s; Latin and Devanagari forms, a leading yes with more words). The bot speaks `[GREETING, QUESTION]`. The workflow is not entered, identity is not confirmed, the route is `entry_resume`, and the trace has the `entry_fallback` stage `decided` with `entry_resume`. The next yes enters the workflow and is not held.
   - **Yes after the question** (completed audio, cut at `LATE_CUT_S`): entered as today, nothing held.
   - **Another meaning** over the intro (a transfer request): its own route, nothing held.
   - **A later yes.** Cut at 0.8 s, a first turn that is a question, a reply that does not ask the opening question, then a yes: held, the question is asked. The next yes enters.
   - **The reply asked it.** The same, but the reply ends with the opening question: the yes enters, and `opening_unheard` is None.
   - **The model's reading.** The router routes to chat, `_classify_turn` returns an affirm signal without an intent: held (`llm_affirm_entry_workflow` is replaced), identity not confirmed.
   - **A spoken re-ask in other words** (make `_pending_opening_question` return another wording): the yes after it enters. The hold happened once.
   - **A re-ask that never played**: the two real-rewind cases below. Remove the case that only sets `_last_bot_reply` back to the greeting: it leaves the re-ask on record, which a rewind never does.
   - **A greeting that is only its question** (review, round 2). Two greetings: a single question that is not an identity question, and a single sentence with a salutation and the identity question. Cut at 0.2 s, then a yes: held, and the question is asked once. After the bot frames that mark the re-ask as played, the next yes enters the workflow.
   - **Hello over the intro, then yes** (review, round 2). The replayed greeting plays through its fence (`GreetingPlayedFrame`): the yes enters and nothing is held. The replayed greeting is cut at 0.5 s: the yes is held.
   - **`retire_opening_greeting` by time**, with `_opening_cut_at` at a fixed time and a late cut: no speech start, speech after the cut and speech 0.2 s before it are heard; speech 3 s before it is unheard. Also: a cut over the intro, a failed synthesis, a heard opening, an opening that was not interrupted, and a greeting without a question.
   - **A re-ask rewound after another reply** (added by the review). Through a real rewind, not by setting `_last_bot_reply`:
     - Cut at 0.8 s, a first turn that is a question, a reply that does not ask the opening question, and the bot frames that mark that reply as played.
     - A yes through real frames. Keep its generation open after the re-ask is queued (wrap `_say` so that it waits after the original call), then send `UserStartedSpeakingFrame`: `turn_merged_late_final` is recorded.
     - The merged turn is held again. The yes after that re-ask enters the workflow.
     - The same rewind for a yes on the first turn: held again.
   - **A held word, through the turn path** (added with the unblock). Completed audio, a cut at `LATE_CUT_S`, then `_handle_turn` with `_turn_audio_start` set 3 s before now: held, the question is asked, and the next yes enters. This is the Jio call of the record.
   - **Scope.** With a policy, or with a router that has no affirm entry, `opening_unheard` stays None.
   - **`apply_entry_fallback` alone.** Held: the affirm entry, the model's affirm entry, and the confirmation intent without a signal. Not held: `question_unheard` False, `allow_affirm_entry` False, an active workflow, another workflow, a question signal with another intent, a chat decision, and a router without an entry.

   Claude's prototype of these tests lives outside the repository. Write your own.
8. **Existing tests.** None should change, apart from the two edits that item 10 authorizes in `tests/golden/brain/test_understanding_trace.py`. If another one does, set the row to BLOCKED and name it.
9. **Goldens.** Run the four `--check` commands with `TURN_POLICY` unset and with `TURN_POLICY=shadow`. No existing recording may change: do not re-record one. If one differs, report the cases and their first differing lines. Item 10 adds one new brain recording, which the brain `--check` then also covers.
10. **A recording for the new trace reason** (added 2026-12-09, see "Step L6: unblock"). Every reason literal of a `trace.add` call must occur in a frozen recording (`test_every_authored_trace_reason_occurs_in_the_recording`). `entry_resume` gets its own recording, the way `reask_before_entry.json` was added for its stage.
   - **`tests/golden/brain/harness.py`** (three additive edits; no existing row changes).
     - `UNHEARD_RECORDING = HERE / "opening_unheard.json"`.
     - The case-state keys `opening_unheard`, `opening_reasked` and `opening_spoken` are set on `brain._identity`, in the branch that sets `reask_before_entry`.
     - When a case's state has `opening_unheard`, the recorded `state` also carries the identity's `opening_unheard` and `opening_reasked` after the turn.
   - **`tests/golden/brain/opening_unheard_cases.py`.** Build the cases with `entry_case(..., enabled=False)` from `reask_before_entry_cases.py`. The base state is `opening_unheard` = a greeting that ends with a question, `last_bot_reply` = the same greeting, and `opening_spoken` = 0. The harness brain has no pending opening and no bot turn on record, so `retire_opening_greeting` takes its later-turn branch and finds that no reply stands since the previous turn. A case in which a reply was spoken since sets `opening_spoken` to None.
     - **Held:** a leading affirmation; a sample match of the confirmation intent ("haan"); the model's affirm ("I am on the line"); the model's `confirmed` decision; a re-ask that was rewound (`opening_reasked` True while the greeting is still the last reply); a re-ask that was rewound after another reply (`opening_reasked` True, and the last reply is another reply).
     - **Not held:** another meaning (a wrong-number reply); after a workflow (`workflow_ever_routed`); and three cases with a reply spoken since:
       - the re-ask was spoken (`opening_reasked` True, the last reply is the question);
       - the re-ask was spoken in the greeting's own words (`opening_reasked` True, the last reply is still the greeting text);
       - a reply asked the question (the last reply ends with the greeting's question).
     - No policy case: `retire_opening_greeting` never sets the state for a policy bot.
   - **`tests/golden/brain/record.py`.** A third pair in the loop of `main`. Write the recording with `env/bin/python -m tests.golden.brain.record`. Afterwards `git status` must not list `understanding.json` or `reask_before_entry.json`, and the printed hashes of both must equal those of the handover commit.
   - **`tests/golden/brain/test_opening_unheard.py`.**
     - Every case replays to its recorded row, as in `test_reask_before_entry`.
     - Every held row has the understanding reason `entry_resume`, no workflow call, no `goal_session.apply` call, and `opening_reasked` True.
     - No other row has that reason.
   - **`tests/golden/brain/test_understanding_trace.py`**, two authorized edits and nothing else.
     - `_recorded_understanding_turns` also reads `harness.UNHEARD_RECORDING`.
     - `fixed_reasons` in `test_recorded_route_owner_agrees_with_every_final_route_reason` gains `"entry_resume": "entry_fallback"`.
   - **Prototype result** (on Codex's L6 tree, outside the repository): 9 cases; `tests/golden/brain` 687 passed; the brain `--check` identical under both selectors, with the hashes of the two existing recordings unchanged.

**Run and report.**
- The new file.
- Every file from `grep -rlE "_opening_greeting|opening_greeting|pickup|entry_resume|entry_reprompt|apply_entry_fallback|affirm_entry|identity_rule|IdentityConfirmation|turn_understanding|turn_recovery" tests/unit`, with `tests/unit/test_core_ratchet.py` and `tests/unit/test_core_purity.py`.
- The whole `tests/golden` folder with pytest.
- The eight `--check` runs, `git diff --stat <handover commit>`, and the line counts of `voice_runtime/brain.py` and `voice_runtime/turn_understanding.py`.

**Out of scope, open for the owner.**
- **A "no" before the question.** A denial said before the opening question still routes as today. L6 covers acceptance only.
- **Collections-policy bots** keep their own identity state and are not changed.
- **The speech start is the turn's earliest accepted speech.** A caller who said a word over the intro and answered again after the question, in one turn, is asked the question once more.
- **The response is the question alone**, also when the greeting was cut over its intro. The full greeting is spoken again only by the existing pickup paths.

### Step L7: text

**Purpose.** In the DEMO call `cv_947b100b3d52` (2026-12-09, record at the end of §11) a one-word yes after a wait was applied as the answer to a question of which 1.28 s had played. The tenant has the unheard-reply guard on, and L3 keeps the unheard record across a wait. Neither ran.
- **Cause.** `_take_unheard_reply` accepts the record only on turn `record["turn"] + 1`. `_handle_turn` increments `_turn_counter` at every dispatch. A dispatch that a late final rewinds before it is understood (`turn_merged_late_final`) still counts. In this call the caller's turn was rewound three times: the reply was noted on turn 9, and the wait arrived as turn 13.
- **L7.** The record follows the caller's turn through rewinds.

**Facts checked in the code** (prototype outside the repository):
- `_rollback_open_turn` has three callers: the late-final merge in `_consume_pending_turn`, the speech-resume merge in the user-started handler, and the rewind after an early endpoint when speech resumes. All of them put the text back for a merged dispatch.
- A turn that reached its answer has already called `_take_unheard_reply`: the record is then gone, or stamped with that turn's own counter for a wait. So a record that is still stamped `_turn_counter - 1` at a rewind belongs to a turn that was never understood.
- A superseded turn needs no change. With an active workflow, a turn whose engine step has not committed is always merged (`uncommitted_workflow_turn`), and a committed one has already taken the record.
- When the rewound turn's own workflow step is rolled back, `_rollback_open_turn` clears the record afterwards, as today.
- **Prototype results.** 5 new tests through real frames: 3 fail on the current code, and all pass with the change. The related selection and the goldens are those of L6, run on both changes together: 2,385 passed, 8 of 8 byte-identical. The brain grows by one line, to 11,725.

**Do.**
1. **`voice_runtime/turn_recovery.py`.** A new function `carry_unheard_reply(brain)`: when `brain._unheard_reply` is not None and its `turn` equals `brain._turn_counter - 1`, set its `turn` to `brain._turn_counter`. The docstring states the cause and this DEMO case.
2. **`voice_runtime/brain.py`, `_rollback_open_turn`.** One line, `turn_recovery.carry_unheard_reply(self)`, after `text, record, workflow_turn = claimed`. No other change: no new method, `_handle_turn` untouched.
3. **Tests.** Add `tests/unit/test_unheard_reply_across_rewound_turns.py`, on `_sms_call`, `_cut`, `_said`, `_events` and `SMS_STEPS` from `tests/unit/test_midday_call_review_runtime.py`. Rewind through real frames: hold understanding open (`_classify_turn` and `_take_decision` wait on an event), send `UserStartedSpeakingFrame`, a final and `UserStoppedSpeakingFrame`, wait until the turn is dispatched, then send `UserStartedSpeakingFrame` again and check `turn_merged_late_final`.
   - **Answer after rewinds** (0, 1 and 3 rewinds): a go-ahead after the cut repeats the unheard reply once (`unheard_reply_not_answered`).
   - **Wait after rewinds.** Three rewinds, then a wait request: `hold_acknowledged`, and the record is kept with the wait turn's counter. A one-word yes after the wait repeats the reply.
   - **An answered turn ends the record.** A substantive turn after the cut clears it, as today.

   Claude's prototype of these tests lives outside the repository. Write your own.
4. **Existing tests.** None should change. If one does, set the row to BLOCKED and name it.
5. **Goldens.** As in L6.

**Run and report.**
- The new file.
- Every file from `grep -rlE "_unheard_reply|unheard_reply|turn_merged_late_final|late_transcript_merge|_rollback_open_turn|turn_recovery" tests/unit`, with `tests/unit/test_core_ratchet.py`.
- The eight `--check` runs, `git diff --stat <handover commit>` and the brain's line count.

**Out of scope.** A turn that took the record and was rewound before its repeat was audible (a window of one TTS start) still loses it. Restoring it needs the open turn's snapshot, which the dialog goldens record.

### Step L8: text

**Purpose.** Owner request of 2026-12-09: while the bot talks, a caller says "haan", "hmm", "achha", "theek hai", "okay", "yes" or "no" the way a listener does. The runtime takes these words as the next workflow answer and moves on. The owner asks for three outcomes, for every bot and language and at every point of the call:
- **a listening signal**: the bot goes on and nothing is answered;
- **a real interruption**: the bot stops and responds, as today;
- **a valid answer**: accepted once the question has been said, even while some audio is still playing.

No keyword filter and no "ignore speech during TTS": the decision uses what the bot was saying, how far the question had been delivered, when the word was spoken, and what it means.

**What the traces and LOCAL audio show** (read-only; the record with the numbers is at the end of §11).
- **Three paths take the word today.**
  - **The arbiter cuts the bot.** `WordConfirmedBargeInStrategy` confirms a transcript of `min_words` words ("theek hai", "haan ji" are two) and, without a transcript, speech longer than `vad_fallback_secs`.
  - **A held word is dispatched.** A word below the word gate is held while the bot speaks and dispatched when the bot falls quiet, as the answer to the question that reply ended with. The two protections that exist (`_drop_stale_held_short_text` by age, the unheard-reply repeat) run only with the tenant toggles `held_segment_guard` and `unheard_reply_guard`, or for an attention phrase.
  - **Understanding accepts it.** After the ask was delivered, an acknowledgement is taken as a free-text value. That is a different finding and not part of this step.
- **Not every such word is a listening signal.** Of 229 acknowledgement-only turns on DEMO that began while a reply was playing (977 calls since 2026-11-20, timing approximate), 72 began inside the answer window of the reply's question and were answers. A rule that ignores these words under bot audio would break them.
- **The interruption is half of the damage.** Of the 119 that began before the ask, in its first second, or over a reply with no question, 73 cut the bot.
- **The word does not decide; the time does.** The same "haan" is an answer in the last second of a question and a listening signal eight seconds before it.

**The rule L8 adds** (one rule for every tenant; no new setting).
- **An acknowledgement** is text that is nothing but acknowledgements: yes, no and okay words, "achha", a listening hum, with or without a form of address, one or a few in a row. A contact check ("hello?"), a stop or wait request, and anything with content are not acknowledgements and keep today's handling.
- **It never stops the bot by its word count or its duration.** It stops the bot only where the brain already says a bare yes or no answers the ask being presented (`_short_barge_in_context` returns `"answer"`).
- **It is judged when the bot falls quiet**, by when the caller began to say it:
  - **The bot's line** is everything the bot says until it falls quiet: one reply, or an answer to the caller's own question followed by the waiting question again.
  - **The line's ask** is its last question (a sentence that ends in a question mark, with whatever follows it). For a workflow step that waits for an answer without a question mark, it is the closing sentence ("Please confirm with yes or no.").
  - **Inside the answer window** the acknowledgement is the answer. The window is the second half of the question, at least 1 s and at most 2 s of it, and whatever follows the question. For a closing request it opens half a second before the request, at most 2.5 s before the end: what the request is about has been said by then.
  - **Earlier inside the question** it is not accepted on its own. The caller has 1.5 s after the line to answer the finished question. What they say then is the answer, and the question is not put again; the same holds for words begun inside the answer window whose transcript arrives after the bot fell quiet. When nothing comes, a workflow step's question is put again, once, through the unheard-reply repeat that exists. When the line is only a question the caller has heard in full before, the answer counts from its first word.
  - **Before the ask, in the first second of the ask, or over a line that asks nothing,** it is a listening signal: it is dropped, the silence timer is armed, and nothing is answered. Nothing of a question can be answered in its first second; a word begun there acknowledges the sentence before it.
- **Seconds are playback seconds.** The time the bot's audio was held back while the caller made a sound does not count.
- **A line in parts.** When a line has more than one text, the bot can fall quiet between them. An acknowledgement that would be kept then waits 0.8 s; if the bot speaks again, the word was said under an earlier part and is dropped.
- **A cut before any transcript** (the duration fallback) cannot be prevented by this rule. The cut reply is therefore put on record for every tenant, and an acknowledgement as the caller's next turn gets the reply again instead of answering it. For any other text the tenant's `unheard_reply_guard` decides, as today.
- **Unchanged:** the opening greeting (L5 and L6 own it), identifier dictation, the hearing check, the closing of a completed flow, a line whose text is not on record, every held text that is not an acknowledgement, and both tenant toggles for everything else.

**Facts checked** (Claude ran a prototype of exactly this change outside the repository, and tested it with audio calls on LOCAL):
- **Ratchet.** `voice_runtime/brain.py` is 11,725 of 11,772 lines; the prototype is 11,741. 267 methods is the ceiling: no new method. `_handle_turn` is at its ceiling and is not touched. `indic_literals` must not grow in any core file: take sentence marks from `shared.orchestration.lang.sentence_terminators()`, as `workflow_engine._SENTENCE_SPLIT` does, and write examples in docstrings and comments only.
- **Goldens.** `tests/golden/assembly` names `_drop_stale_held_short_text` in `corridor_methods.txt`, `mutation_map.tsv` and `assembly.jsonl`: that method stays where it is and as it is. The assembly log records every brain method that is entered. In the prototype the new rule reads the bot's line before it calls any brain method, and returns at once when no line is on record. The golden cases put no bot text on record, so all four goldens are byte-identical under both selectors.
- **Reply tracking is per caller turn, not per line.** `_begin_reply_tracking` runs when a turn is dispatched; `_reply_text` is set for a workflow step's reply only; `_last_bot_reply` is the last text queued. An answer to the caller's own question and the waiting question (`pending_question_resumed`) are two texts and, on LOCAL, two stretches of audio with a `BotStoppedSpeakingFrame` between them. Neither `_reply_text` nor `_last_bot_reply` describes such a line. The recorder does: `_record_bot_text` and the generation path both add a bot `TurnRecord` with the wall-clock time, and a rewind deletes the record of a reply that never played.
- **A provisional barge-in holds the playback** for 0.3 to 0.5 s around each acknowledgement (`barge_in_provisional`, `barge_in_resumed`); the brain is told through `_note_reply_playback_pause`.
- **`pending.kind` is not reliable while the reply plays** (a hub ask was logged as `free_text`). The rule does not read it, except to log it.
- **`_take_unheard_reply`** already returns the record only for a bare yes or no or an attention reaction, on the caller's very next turn, once per reply.
- **Prototype results.**
  - 90 prototype tests through real frames pass. They stay outside the repository and are run in the review.
  - On the prototype tree the full unit and golden run has two failures, both expected and named under Tests. The eight `--check` runs are byte-identical and the core ratchet passes.
  - LOCAL audio, 20 cases on two tenant settings (table in the record at the end of §11): every listening signal left the bot talking and answered nothing, every valid answer was taken, and a question and a wait request still stopped the bot.
  - The prototype is saved as `/tmp/claude-1000/s/121308348443/scratchpad/proto_bc/final_code.patch` (runtime files only).

**Do.**
1. **`shared/orchestration/deterministic_answers.py`.** A new public function `acknowledgement_only(text: str) -> bool`, after `attention_only`. Import `is_bare_hmm` from `shared.orchestration.router`.
   - Split the text at sentence marks. One to four sentences, and every one of them must be a single acknowledgement:
     - `_reaction_tokens(part)` gives 1 to `_REACTION_MAX_WORDS` tokens;
     - it is not `directed_stop_only(part)`, and it is not `attention_only(part)` unless `is_bare_hmm(part)`;
     - `yes_no_polarity(part)` is not None, or `is_bare_hmm(part)`, or it has at most three tokens and `classify_user_signal(part)` is `SIGNAL_YES` or `SIGNAL_NO`.
   - No new word list. The docstring says what counts and what does not.
2. **`voice_runtime/barge_in.py`, `WordConfirmedBargeInStrategy.process_frame`.** One new branch, after the contact-check branch (`attention_only`) and before the general `InterimTranscriptionFrame` branch. It applies while `self._bot_speaking`, to an interim or a final whose text is `acknowledgement_only` and not `_non_substantive_transcript`:
   - a final: `why = self._short_final_reason(text)`; when it is not None and `self._background_suspect("short_transcript")` is false, `return await self._confirm(why)`;
   - otherwise set `self._non_substantive = True`, clear `self._interim_words`, and return `ProcessFrameResult.CONTINUE`.
   - A comment states the rule. Nothing else in the strategy changes: content after the acknowledgement in the same breath still confirms by its words, and speech with no transcript still confirms by duration.
3. **`voice_runtime/overlap_speech.py`** (new; nothing of it goes into the brain). The module docstring states the rule above. Claude's prototype of this module is at `/tmp/claude-1000/s/121308348443/scratchpad/proto_bc/wt/voice_runtime/overlap_speech.py`. You may start from it; you own the result, so read it, question it and test it.
   - **Constants:** `ANSWER_WINDOW_MIN_S = 1.0`, `ANSWER_WINDOW_MAX_S = 2.0`, `REQUEST_LEAD_S = 0.5`, `REQUEST_WINDOW_MAX_S = 2.5`, `ASK_HEAD_S = 1.0`, `LINE_BREAK_S = 1.5`, `NEXT_PART_WAIT_S = 0.8`, `EARLY_WORD_WAIT_S = 1.5`.
   - **`opens_with_its_ask(text, *, request=False) -> bool`**: the text's first sentence is its ask (its last question; with `request`, its only sentence).
   - **`ask_span(text, total_s, *, request=False) -> tuple[float, float] | None`**: `(answer window opens, ask begins)` in seconds before the end; None when the text asks nothing or `total_s` is not positive. A sentence's seconds are its share of the characters.
     - **sentences** (amended in the review): a sentence ends at a sentence mark followed by whitespace. A danda, a question mark and an exclamation mark also end it when the next sentence follows without a space. A full stop does not: `10.30`, `5.5 kg` and an e-mail address stay inside their sentence.
     - a question: `window = clamp(0.5 * question, 1.0, 2.0)`; with `tail` the seconds after the question, the result is `(tail + window, tail + max(question, window))`;
     - a closing request (only with `request`, and only when no sentence ends in a question mark): `(min(2.5, closing + 0.5), closing)`.
   - **`BotLine`**: what the bot is saying until it falls quiet.
     - `texts(recorder)`: the bot texts on record whose time is not before the line's own start mark, oldest first.
     - `async audible(brain)`: the bot's audio starts. A new line begins on the first audio of the call, after more than `LINE_BREAK_S` of quiet, or when `brain._turn_counter` has changed; texts recorded before the bot last fell quiet then belong to the previous line. When the line continues and a held acknowledgement is waiting for the next part (pending segments and a pending finalize), cancel the finalize, drop the word (`reason="acknowledgement_before_ask"`, `next_part=True`) and clear an unheard record that an early word left (reason `held_answer_before_question_end`). Amended in the review: the drop applies when the held text is still nothing but acknowledgements, whenever its words began. Content that the caller added stays in the buffer.
     - `quiet()`: the bot fell quiet; closes an open hold and resets `grace` and the early-word mark.
     - `hold(active)`: a provisional hold of the playback begins or ends.
     - `played(since)`: playback seconds from `since` (monotonic) to now, the holds taken out.
     - `grace`: seconds the brain adds to the finalize delay: `NEXT_PART_WAIT_S` while a kept word waits for the next part, `EARLY_WORD_WAIT_S` while an early word waits for the caller's answer, else 0.
   - **`settle_held_acknowledgement(brain) -> str | None`**: `"dropped"`, `"kept"`, or None when the older rules decide.
     - None, **before any brain method is called**, when nothing is held, no speech time is on record (`_pending_newest_spoken_at`), the line has no text or no start, the call is closing, the flow is completed, an identifier is being captured, or the opening greeting is pending. None also when the held text is not an acknowledgement, or it is a presence answer to a pending hearing check.
     - The held text is an acknowledgement when `acknowledgement_only(without_stray_fragments(held))` and `brain._bare_yes_no_turn(held, "affirm")` (no digits, none of the ask's own options).
     - `request` is true when a workflow is active, an ask is pending and the reply has nodes. `span = ask_span(line text, playback seconds of the line, request=request)`; `before_end` is the playback seconds since the word began.
     - **Answer:** `before_end <= span[0]`, or `before_end <= span[1]` on a line that `opens_with_its_ask` and repeats an ask heard before (`_reply_reasked` once the reply is marked heard, else all reply nodes in `_heard_nodes`). Return `"kept"`.
     - **Early inside the ask** (`before_end <= span[1] - ASK_HEAD_S`, not an answer):
       - with `request`: `_note_unheard_reply(brain._reply_nodes, 0.0, "held_answer_before_question_end", pending.question)`, event `stale_held_short_recovered` with `action="repeat_pending_question"`, remember the moment the answer window opened (now minus `span[0]`), set `grace` to `EARLY_WORD_WAIT_S`, return `"kept"`;
       - no workflow ask pending: return `"kept"` (the model answers, as today);
       - a workflow ask pending and a reply without nodes (the waiting question said again after an answer): drop, `reason="acknowledgement_early_in_ask"`.
     - **Otherwise** drop: `reason="acknowledgement_before_ask"` when the line has an ask (this includes the first `ASK_HEAD_S` of the ask), `"acknowledgement_without_ask"` when it has none.
     - **Kept on a line of more than one text:** the word waits for the next part (`grace`).
   - **`caller_went_on(brain)`**: more of the caller's words reached the buffer. When an early word's record is pending (`brain._unheard_reply` with reason `held_answer_before_question_end`) and the new words began at or after the moment the answer window opened (`brain._pending_newest_spoken_at`), clear the record and the mark and add the event `stale_held_short_recovered` with `action="answered_after_question"`. The merged turn is then the caller's answer. Words that began earlier leave the record in place. It calls no brain method. Amended in the review: it does not end the wait for the next part. An acknowledgement said in the quiet between two parts is dropped with the word before it when the line goes on.
   - **Drop** means: event `stale_held_short_dropped` (`words`, `reason`, `text` cut to 120 characters, `age_ms`, `max_age_ms`, `ask_ms`, `pending_kind`), `brain._latency.count("stale_held_short_dropped")`, clear the pending segments with their level samples, turn audio, language and `_last_buffered_final`, and arm the silence timer. No new event kind.
4. **`voice_runtime/brain.py`** (at most 11,746 lines; no new method; `_handle_turn` and `_drop_stale_held_short_text` untouched).
   - Imports: `overlap_speech` beside `turn_recovery`; `acknowledgement_only` from `deterministic_answers`.
   - `__init__`: `self._reply_heard = self._reply_reasked = False` and `self._bot_line = overlap_speech.BotLine()`. `_begin_reply_tracking` resets `_reply_reasked` with `_reply_heard`.
   - `_mark_reply_heard`: before the loop that appends, `self._reply_reasked = all(node in self._heard_nodes for node in self._reply_nodes)`.
   - `_on_bot_started_speaking`: `await self._bot_line.audible(self)` after `_reply_audio_started_at` is set. Not on the backchannel early return.
   - `_on_bot_stopped_speaking`: `self._bot_line.quiet()` under the existing `if not self._backchannel_active:`. In the held-text block, after `_drop_filler_only_held_text()`:
     - `settled = overlap_speech.settle_held_acknowledgement(self)`;
     - return when `settled == "dropped"`;
     - the existing guard-or-attention condition with `_drop_stale_held_short_text()` runs only when `settled is None`;
     - the finalize delay becomes `self._settled_grace() + self._bot_line.grace`.
   - `_note_reply_playback_pause`: `self._bot_line.hold(active)`.
   - `_append_segment`: `overlap_speech.caller_went_on(self)` right after `_pending_newest_spoken_at` is set.
   - `_should_hold_multiword`: an acknowledgement is never held as multi-word speech (`and not acknowledgement_only(text)`).
   - `_short_barge_in_context`: the "all reply nodes heard" condition also needs `overlap_speech.opens_with_its_ask(self._reply_text, request=True)`. Under an explanation spoken before the repeated question, the word waits for the end of the line.
   - `_note_unheard_reply`: remove the tenant gate (the record is kept for every bot); correct the docstring.
   - `_take_unheard_reply`: one more reason to return None: the tenant's guard is off, the record's reason is neither `tts_failed` nor `held_answer_before_question_end`, and the text is not `acknowledgement_only`. Put the two reasons in a module constant.
5. **The audio test tool is already in the repository** (Claude's handover commit): the turn options `min_line_s`, `over_line` and `quiet_s` in `haier/qa/run_voice_cases.py`, and the cases in `haier/qa/haier_voice_cases_backchannel.json` (synthetic caller sentences only). Do not change either file.
6. **Nothing else.** No new setting, no new event kind, no change to the shadow policy, to `_held_answer_window`, or to any tenant configuration.

**Tests.**
- **New file `tests/unit/test_acknowledgement_overlap.py`** (write your own; Claude's prototype tests stay outside the repository and are run in the review). Through real frames, on the fixtures of `tests/unit/test_held_segment_guard.py` (`make_brain`, `say`, `kinds`) and `tests/unit/test_brain_turn_taking.py` (`settle_turn`, `stub_turn_handler`). Put the bot's line on record with a bot `TurnRecord`, then `BotStartedSpeakingFrame`. Cover, with the tenant guards off and on where it applies:
  - `acknowledgement_only`: yes, no, okay, "achha", a hum, with a form of address, repeated, several sentences, in Hindi, English, Tamil and Malayalam; and what it must refuse: a contact check, a stop request, a question mark, content after the word, five sentences, an empty text;
  - before the ask: dropped, nothing dispatched, no unheard record;
  - in the answer window: dispatched as the answer;
  - early inside a workflow question: not dispatched at once (`grace` is 1.5 s), the unheard record and `stale_held_short_recovered` are there; after the wait it is dispatched with the record;
  - the caller answers after the question ended (a yes, and a content answer): the record is gone, `action="answered_after_question"`, one merged turn is dispatched;
  - a transcript that arrives after the bot fell quiet counts by when its words began: inside the answer window the record goes, earlier it stays;
  - the first second of the ask: dropped as before the ask, no record;
  - a line that asks nothing: dropped;
  - a question heard before, alone on its line: the answer from its first word; the same question after an explanation: dropped before the ask;
  - a closing request without a question mark: in and out of its window;
  - several acknowledgements in a row;
  - a line in two texts: before the ask and early in the ask are dropped; kept at the end of the first part and dropped when the bot speaks again (an early word's record goes with it); in the window it is dispatched after the wait;
  - (review) a line in two texts, a word kept at the end of the first part, then more caller words that began after the bot fell quiet, then the next part: a second acknowledgement is dropped with the first and nothing is dispatched; content is kept and dispatched, with no drop event;
  - (review) `ask_span` and `opens_with_its_ask` on a question that holds a time (`10.30`), a decimal and an e-mail address: one sentence; and on a danda followed directly by the question: two sentences;
  - playback seconds: a hold between the word and the end is taken out;
  - a new line after a caller turn does not carry the previous line's texts;
  - a line that is not on record: the older rules decide, for guard off and on;
  - `ask_span` and `opens_with_its_ask` on their own.
- **New file `tests/unit/test_barge_in_acknowledgements.py`**: an acknowledgement interim and final do not stop the bot by word count or by duration, in four languages; with the answer context they stop it; under `require_transcript` nothing changes; content alone, and content after an acknowledgement in the same breath, still stop it; speech with no transcript still stops it by duration; a new speech episode is judged afresh.
- **`tests/unit/test_midday_call_review_runtime.py`**: add a test that, with the tenant guard off, an acknowledgement after a cut reply repeats the reply once, and a content turn after the same cut is answered as today.
- **Existing tests that may change** (name each one in the report):
  - `tests/unit/test_midday_call_review_runtime.py::test_without_the_tenant_flag_nothing_changes`: remove `assert brain._unheard_reply is None`. The record is now kept; the rest of the test stands.
  - `tests/fixtures/background_replay_baseline.json`, row `overlap_no`: `"interrupted": true` becomes `false`. The clip is a doubled "no" said 1.5 s into a question (DEMO call `cv_434cd7562fba`, see the record). It is an acknowledgement for this rule, and two words no longer stop the bot by their count. `tests/unit/test_background_opt_in.py::test_all_new_flags_off_reproduce_the_frozen_pre_fix_baseline` reads this file. No other row changes.
  - (review) `tests/fixtures/background_replay_baseline.json`, row `continuous_review_1`: `"interrupted": true` becomes `false`. The clip is the same call as `overlap_no` and its last segment is the same doubled "no".
  - (review) `tests/unit/test_turn_shadow_production_mode.py::test_tenant_overrides`: parametrize `("clip_id", "interrupts")` with `("incident_later", True)` and `("overlap_no", False)`, and the check becomes `check(bool(original) is interrupts, "default interruption during playback")`. Nothing else in that file changes.
  - If any other existing test fails, set the row to BLOCKED and name it.
- **Goldens.** The eight `--check` runs must be byte-identical. If one differs, set the row to BLOCKED and say which case.

**Run and report.**
- The new files, and every file from `grep -rlE "stale_held_short|_pending_segments|unheard_reply|_short_barge_in_context|WordConfirmedBargeInStrategy|attention_only|yes_no_polarity|_bot_stopped|held_segment" tests/unit`, with `tests/unit/test_core_ratchet.py` and `pytest tests/golden`.
- The eight `--check` runs, `git diff --stat HEAD` (you do not commit, so HEAD is the handover commit), and the brain's line count.
- You cannot place calls. Claude runs the audio cases on LOCAL in the review.

**Out of scope** (reported to the owner as open points).
- An acknowledgement taken as the value of a free-text or date ask after the ask was delivered (understanding).
- A tenant that confirms an interruption by duration alone (no required transcript, no provisional hold): the bot is still cut before any text exists. This step makes that cut harmless (the reply is said again, nothing is answered); it does not prevent it.
- "samajh gaya", "I see", "got it", "uh huh" and the polite Tamil forms of yes and okay are in no word category today, and languages without a language pack have no lexicon at all. A listening-words category in the language packs is a follow-up step.
- Held text that speech-to-text turned into content stays with the tenant's `held_segment_guard`.
- A reply cut inside its closing question by the duration fallback is still counted as heard.
- The delivery evidence of Step 6a (which sentence reached the caller) would replace the character-share estimate used here.

### Step L9: text

**Purpose.** In the DEMO call `cv_bb1873f32d19` (2026-12-10, record at the end of §11) the bot never spoke its purpose line. It went from the identity question straight to the short form of the first business question.
- **Trace.** The caller's yes to the identity question is dispatched at 21.15 s (`identity_rule`). At 21.25 s new speech cancels that turn: `unheard_reply_superseded` with a gap of 4.72 s, `generation_cancelled` with `superseded_by_new_turn`. There is no `workflow_identity_accepted` and no `workflow_timing` for the turn, so the brain never received the engine's result. The caller's next word is dispatched at 21.73 s. At 22.95 s the bot speaks the clarify wording of the first question (`n_intro_unit_ok_clarify`).
- **Cause.** `_on_user_started_speaking` merges a workflow turn that has not committed, whatever the gap, only when `self._active_workflow is not None`. A turn that ENTERS a workflow has `_active_workflow` None until the engine returns. Such a turn is superseded ("the previous turn stands"). But its engine call was in flight, and a checkpointer on the network had already written some or all of its steps. The flow then waits at its first question, the brain knows neither the reply nor the active workflow, and the caller's next words answer a question nobody spoke.
- **L9.** A turn whose engine call has started and not returned is merged, with or without an active workflow.

**Facts checked in the code** (prototype outside the repository):
- `_handle_workflow` sets `_open_turn.workflow = (workflow_name, self._active_workflow, text)` just before `handle_turn_detailed`, and `_open_turn.workflow_committed = True` on the line after it returns, with no await between the two.
- `_rollback_open_turn` already rewinds the engine for the claimed workflow turn (`rollback_last_turn`) and restores `_active_workflow` to the value before the turn, which is None for an entry turn.
- **LOCAL reproduction** with the real engine and the Haier flow, checkpoint writes delayed by 15 ms: a cancel 60 to 80 ms into the entry turn leaves the thread at the first question, and the next word gets that question's short form. `rollback_last_turn` followed by one merged turn gives the full purpose line for every cancel point from 0 to 400 ms.
- **One golden case records today's behaviour for exactly this state:** `long_pause_workflow_uncommitted` in the assembly recording (the open turn has a workflow, it has not committed, no workflow is active, the gap is 5 s). It changes from `unheard_reply_superseded` to the merge. No other case of the four recordings changes.
- **One test helper models a state the code never produces.** `dispatch_and_finish` in `tests/unit/test_brain_unheard_reply.py` plays a workflow turn whose generation has finished, and leaves `workflow_committed` False. With that corrected, `test_long_gap_before_queued_unheard_reply_is_a_new_turn` passes unchanged.
- **Prototype results.** 4 new tests through real frames and the real engine: 2 fail on the current code, and all pass with the change. With L10 applied as well: 6,196 tests of the related selection passed, and the 8 golden checks passed after the one case was recorded again. The brain's line count does not change.

**Do.**
1. **`voice_runtime/brain.py`, `_on_user_started_speaking`.** Two lines change. No new method, and `_handle_turn` is untouched.
   - In `uncommitted_workflow_turn`, replace `and self._active_workflow is not None` by `and (self._active_workflow is not None or self._open_turn.workflow is not None)`.
   - In the `unheard_turn_merged_uncommitted` event, replace `workflow=self._active_workflow` by `workflow=self._active_workflow or self._open_turn.workflow[0]`.
   - Extend the comment above the condition by two sentences: the entry turn, and this DEMO call.
2. **`tests/unit/test_brain_unheard_reply.py`, `dispatch_and_finish`.** This step allows one added line in this existing helper: after `brain._open_turn.workflow = ("wf_x", "wf_x", text)` set `brain._open_turn.workflow_committed = True`, with a comment that the engine has returned. No other existing test changes. If one does, set the row to BLOCKED and name it.
3. **Tests.** Add `tests/unit/test_workflow_entry_turn_cancelled.py`. Use the real engine with a `MemorySaver`, the way `_sms_call` in `tests/unit/test_midday_call_review_runtime.py` builds it, and `make_brain` and `transcript` from `tests/unit/test_brain_workflow_routing.py`.
   - **The flow:** a start node, a message node (the purpose), an ask whose entity is a number (so a yes cannot answer it), and an end node. One intent with yes samples routes to the flow. `_active_workflow` stays None.
   - **A deterministic cancel.** Do not cancel by a sleep: the test is then flaky. Wrap the saver's `aput`: on its N-th call set an event, then sleep 0.2 s before the real write. The test waits for the event, sets `_last_vad_stopped_at` 4.7 s back, and sends the next utterance through `UserStartedSpeakingFrame`, a final and `UserStoppedSpeakingFrame`.
   - **Cancelled in flight** (N = 1 and N = 2): `unheard_turn_merged_uncommitted` names the flow, there is no `unheard_reply_superseded`, the bot's only reply is the purpose and the question in one turn, one caller turn holds both utterances, and the flow is active.
   - **The uncancelled entry turn** writes at least two checkpoints and speaks the same single reply.
   - **A chat turn in flight** is still superseded after a long gap (`test_long_gap_while_generation_in_flight_cancels_it_as_a_new_turn` covers it; do not copy it).

   Claude's prototype of these tests lives outside the repository. Write your own.
4. **Goldens.** Record the assembly recording again with `env/bin/python -m tests.golden.assembly.record`. Only the case `long_pause_workflow_uncommitted` may differ. Show its diff in the report. The other three recordings stay byte-identical. If another case differs, set the row to BLOCKED.

**Run and report.**
- The new file, eight times in a row.
- Every file from `grep -rlE --include="test_*.py" "_unheard_reply|unheard_reply|turn_merged_late_final|late_transcript_merge|_rollback_open_turn|unheard_turn_merged|superseded|workflow_committed" tests/unit`, with `tests/unit/test_core_ratchet.py` and `tests/golden`.
- The eight `--check` runs, `git diff --stat <handover commit>` and the brain's line count.

**Out of scope.**
- A caller turn that is cancelled before its engine call starts (still being understood) is superseded as today: the flow has not moved, and the question is asked again.
- An entry turn that has committed and whose reply produced no sound stands, as today. The unheard-reply rules of L1, L3 and L7 apply to the caller's next turn.
- The gap is measured from the last voice-activity stop. In this call the caller's yes arrived as a final without a speech segment, so the gap read 4.72 s although the two words were less than a second apart. That measurement is not changed here.

### Step L10: text

**Purpose.** In the DEMO call `cv_ae9b8f1ddedf` (2026-12-10) the identity question was asked five times. In `cv_9f5adce91192` it was asked once more after a clear answer.
- **What the callers said.** Each time, a yes followed by the bot's own words: the pattern "yes, [we are] speaking" in reply to "am I speaking with …?", or "yes, [I] am" in reply to "are you …?".
- **Cause.** `classify_identity_reply` reads only replies built from its known words. One other word leaves the reply to "semantic judgment", which is the decision engine. These bots run without a decision engine. Their classifier labelled the replies with the opening confirmation intent at 0.98 to 0.99, but a workflow identity gate accepts only a decision or the rule (`identity_resolution`).
- **DEMO since 2026-11-20:** the classifier labelled 13 turns in 8 calls with the confirmation intent at 0.85 or more while the gate asked again. All are from the one bot that has an identity gate and no decision engine. Of the 8 replies that clearly came from the person, the echo reads 5. Speech-to-text garbled the other 3.
- **L10.** After a leading yes, the words of the identity question the bot asked may be said back. Such a reply adds no word of its own, so it is an affirmation. No list of phrases is needed: the words come from the bot's own question. The comparison covers the scripts `normalize_word` gives a key for, Latin and Devanagari (amended in the round 1 review).

**A design that was prototyped and rejected:** letting the classifier's label confirm the identity when no decision engine runs. The label is the tenant's opening intent, and on three other DEMO bots that intent means "any reply to the opening" (`…_opening_any`). The classifier also gave the signal `affirm` to a bare contact check at 0.99. Both would confirm an identity that nobody confirmed.

**Facts checked in the code** (prototype outside the repository):
- `IdentityConfirmation.observe_bot` already receives every identity question the bot speaks, sentence by sentence (`_ask_sentences`). `normalize_words` gives script-independent words that keep "rahi" and "raha", "hai" and "hain" apart. The name skeleton of `_name_key` does not: it must not be used for the echo.
- A question mark, a negation, a question word, a relative, someone speaking for the person and a reply of more than ten words are refused before the echo is looked at. The echo cannot override any of them.
- Another name after the yes still fails: its words are not in the question, and `_name_key` does not match the subject.
- The collections policy calls `classify_identity_reply` without a question. It is unchanged.
- The core ratchet counts Indic literals per core file, and the language packs are outside it. The new words therefore belong in the packs.
- **Prototype results.** 29 new tests: 17 fail on the current code, and all pass with the change. Related selection and goldens: see L9 (both changes were run together).

**Do.**
1. **`shared/orchestration/lang/base.py`.** A new field `filler_words: frozenset[str] = frozenset()` beside `attention_words`, with the comment: demonstratives and emphasis particles, nothing beside an answer.
2. **`shared/orchestration/lang/hi.py` and `en.py`.** Fill it as a category, every script and common spelling.
   - Hindi: the demonstratives "ye / yeh / yah / yahi / yehi / wahi / vahi / wohi" and the particles "to / toh / hi", in Latin and in Devanagari. Not "bhi" (removed in the round 1 review: "also" speaks of one more person).
   - English: "it", "that", "thats", "so", "well", "indeed".
   - No Tamil or Malayalam words in this step: the echo itself needs no word list.
3. **`voice_runtime/identity_confirmation.py`.**
   - `_FILLER_WORDS = _lang.union("filler_words")`, with the import `from shared.orchestration import lang as _lang`.
   - `classify_identity_reply(text, subject_name="", echo=frozenset())`. In the final loop a token also passes when it is in `_FILLER_WORDS`, when `normalize_word(token)` is in `echo`, or when `_name_key(token)` is in the subject's keys. The docstring says what `echo` is and why such a reply is an affirmation.
   - `IdentityConfirmation`: a set `_echo`, filled in `observe_bot` with `normalize_words(sentence)` of every identity question sentence, and passed by `rule` as a frozenset.
   - No new Indic literal in this file.
4. **Tests.** Add `tests/unit/test_identity_echo_answers.py`. Write your own phrases. Do not use caller transcripts.
   - **Confirmed in both modes**, after an opening that ends on "…क्या मेरी बात <name> जी से हो रही है?": yes plus the verb phrase, yes plus "ye" plus the verb phrase, yes plus the name plus the rest of the question, yes plus "meri baat ho rahi hai", and one with a filler in the middle.
   - **Left open:** the verb phrase with no yes in front, a negation, a question mark, a relative, another name, a word of the caller's own after the yes, and a contact check.
   - **Only this call's questions count:** "yes, [I] am" is open after the opening alone and confirmed once the re-ask "…क्या आप <name> जी हैं?" was observed. With no question observed, nothing is an echo.
   - **English:** after "Hello, am I speaking with <name>?", "yes, speaking with <first name>" confirms and the same with another name does not.
   - **A filler beside a go-ahead:** confirmed in standard mode, `explicit_reask` in strict mode before the explicit question.
   - **The bare function** `classify_identity_reply(text, name)` without `echo` returns None for the echo phrases.
   - **Brain and graph**, with `brain_with_engine` and the fixtures of `tests/unit/test_workflow_identity_coherence.py`: an echo reply to the opening passes the gate once (`workflow_identity_accepted` once, `identity_rule` with `identity_confirmed`), the first business question follows, and no decision call is made.
5. **Existing tests.** None should change. If one does, set the row to BLOCKED and name it.
6. **Goldens.** The eight `--check` runs pass as they are after L9.

**Run and report.**
- The new file.
- Every file from `grep -rlE --include="test_*.py" "identity|classify_identity_reply|IdentityConfirmation|attention_words|lang\." tests/unit`, except `tests/unit/test_security_management.py`, with `tests/unit/test_core_ratchet.py`, `tests/unit/test_core_purity.py` and `tests/golden`.
- The eight `--check` runs and `git diff --stat <handover commit>`.

**Out of scope.**
- A reply that speech-to-text garbled, and a surname it spelled differently, stay open and are asked again, as today.
- A romanized reply to a Devanagari question (or the reverse) is matched only where `normalize_word` gives the same word.
- The verb phrase alone, without a yes, stays open.
- A yes together with a contact check stays open: the caller may not be hearing the bot.
- A word in a script other than Latin and Devanagari has no comparison key and is never an echo. A Tamil or Malayalam reply is read as today: by the decision engine, or asked again. The rule's leading yes is Hindi or English as well. In those two languages the verb of the answer also differs from the verb of the question (person ending), so an exact echo is rare.

### Step L11: text

**Purpose.** In the DEMO call `cv_ae9b8f1ddedf` (2026-12-10) speech-to-text put the word "police" into a garbled identity answer. The emergency rule announced a transfer to an agent. The owner asked for a study and a fix.
- **The rule today.** `detect_emergency` (`shared/orchestration/router.py`) fires on any one pattern of the language packs' `emergency` lists, anywhere in the utterance, ahead of an active workflow and of every model. The route is a handoff with reason `emergency`.
- **DEMO since 2026-09-01** (4,173 calls, 20,771 caller turns, read-only): the rule fired 8 times, in 5 bots. None was an emergency.
  - 7 on the word "police": twice the caller named a locality that the bot itself had just offered as an option and that has the word in its name; once it was the tenant's brand name as speech-to-text wrote it; four times it stood in a garbled short answer.
  - 1 on "mar raha hai", said about a line or a voice that keeps failing, in a 45-word utterance.
  - No turn held "emergency", "ambulance", "accident ho", "heart attack" or a word for suicide.
- **Production since 2026-09-01** (268 calls, 1,109 caller turns): the rule never fired.
- **What a wrong reading costs.** The bot says the handoff line and asks the switch for a transfer. From then on it never closes the call itself (`close_skipped_transfer_pending`, `_close_workflow_completed` returns), and the call is recorded as `transferred`.
- **L11.** Words that also name places and brands, and that speech-to-text produces from other words, no longer decide alone. They count only beside a call for help in the same utterance. The other emergency words decide alone, as today. This is the shape `dnc_patterns_weak` and `dnc_weak_support` already have.

**Facts checked in the code and on real turns** (prototype outside the repository):
- Only the English and the Hindi pack have an `emergency` list.
- The Hindi pattern for "mar raha" has no word boundary today: it also matches inside a name that ends in "mar".
- A turn that the rule no longer takes goes on to the normal route: an active workflow reads it as an answer, and a bot with a decision engine can still escalate it (`emergency` is an escalation category of the goal policy).
- **Differential on the 21,880 real caller turns** (DEMO and production): the current rule fires on 8, the prototype on 0, and no other turn changes.
- **Prototype results.** `tests/unit/test_platform_commands.py` and `tests/golden` pass unchanged (2,695 passed); the language, router and ratchet selection passes (668 passed).

**Do.**
1. **`shared/orchestration/lang/base.py`.** Two fields after `emergency`: `emergency_weak: tuple[str, ...] = ()` and `emergency_weak_support: tuple[str, ...] = ()`. Comments in the style of the two `dnc_*weak*` fields: words that also name places, brands and faults count only beside a call for help. Give `emergency` the comment "words that are an emergency on their own".
2. **`shared/orchestration/lang/en.py`.**
   - Move the "police" pattern from `emergency` to `emergency_weak`.
   - `emergency_weak_support`: the words that make the utterance a call for help, as one word-bounded pattern: call, send, get, need, want, help, urgent(ly), quick(ly), hurry, "right now", immediately.
3. **`shared/orchestration/lang/hi.py`.**
   - Move the "police" pattern and the "mar raha" pattern from `emergency` to `emergency_weak`. Bound both with the file's `_W` class on each side. Cover the Latin spelling of the Devanagari word as well, and "rahe" beside "raha / rahi".
   - `emergency_weak_support`, in Latin and in Devanagari, every common form: the verbs for "call here" and "send" (bulao, bulaiye, bula do, bhejo, bhejiye, bhej do, …), "chahiye", "madad", "bachao", "jaldi", "turant", "help" in Devanagari, and "phone / call" followed by a form of "kar" or "laga". Not a bare "call" or "phone": callers say those words about the call they are on.
   - Follow the file's pattern for long alternations: module constants such as `_EMERGENCY_WEAK` and `_EMERGENCY_WEAK_SUPPORT` near the `_DNC_*` ones.
4. **`shared/orchestration/router.py`.** Compile the two new lists with `_lang.compile_alternation`. `detect_emergency` returns True for a match of the strong list, or for a match of the weak list together with a match of the support list. A comment says why, in one or two sentences. Nothing else in the router changes: the same position in `decide`, the same route and reason.
5. **Tests.** Add `tests/unit/test_emergency_weak_words.py`. Write your own phrases. Do not use caller transcripts.
   - **Still an emergency:** the four phrases of `TestEmergency.test_emergency_forms`; a request to call the police in English, in romanized Hindi and in Devanagari; "send the police quickly"; "I need the police"; someone is dying together with a call for help, in both scripts.
   - **Not an emergency:** the weak word alone, in both scripts; a locality, a road and a station with the word in the name; a statement that a phone or a line "is dying"; a first name that ends in "mar" followed by "raha"; a sentence about a police verification or a police case with no call for help; a brand-like name with the word inside.
   - **Router:** inside an active workflow the weak word alone is routed to the workflow, and with a call for help it is a handoff with reason `emergency`.
   - **Each pack's lists compile**, and no pattern of `emergency_weak` is also in `emergency`.
6. **Existing tests.** None should change. If one does, set the row to BLOCKED and name it.
7. **Goldens.** The eight `--check` runs pass unchanged. Do not add probes to the router corpus.

**Run and report.**
- The new file and `tests/unit/test_platform_commands.py`.
- Every file from `grep -rlE --include="test_*.py" "detect_emergency|emergency|compile_alternation|lang\." tests/unit`, with `tests/unit/test_core_ratchet.py`, `tests/unit/test_core_purity.py` and `tests/golden`.
- The eight `--check` runs and `git diff --stat <handover commit>`.

**Out of scope.**
- The strong words stay as they are. No real turn has matched one, so there is nothing to judge them by.
- Tamil, Malayalam and the other packs have no emergency list today and get none here.
- A caller who says the weak word alone in a real emergency is no longer handed off by this rule. The decision engine can still escalate the turn where a bot runs one.
- A transfer request that the switch does not take up is Step L12.

### Step L12: text

**Purpose.** In the DEMO call `cv_ae9b8f1ddedf` (2026-12-10) the bot asked the switch for a transfer and the switch did nothing. The call stayed with the bot for 128 s more. The bot could not close it, and the record says `transferred`.
- **What a transfer request sets today.** `recorder.transferred = True` at the moment the message reaches the wire (`_on_freeswitch_control` in `voice_runtime/app.py`): the end reason becomes `transferred`, teardown does not hang the channel up, and the hangup monitor stands down within a second. In the brain `_transfer_requested` stays True for the rest of the call: no close by policy, workflow or decision (`close_skipped_transfer_pending`), and no silence timer.
- **DEMO since 2026-09-01** (read-only): 59 transfer requests. In 58 the media socket closed within 0.3 s of the request. In this one it stayed open; the transfer monitor recorded `transfer_unconfirmed` after 150 s and `transfer_monitor_timeout` after two hours, with the state still `requested`.
- **The gateway log** shows the transfer message leaving for the switch. Why the switch did not act is outside this repository.
- **L12.** A transfer the switch takes up closes the media socket at once. When the socket is still open a few seconds after the request and the switch has reported nothing, the transfer was not taken up: the call is the bot's again, and its record must not say `transferred`.

**Facts checked in the code** (prototype outside the repository):
- The transfer monitor already holds what is needed: `machine.state` stays `requested` until the switch reports the transfer, a bridge or a hangup, and `recorder.end_reason` is None while the session is live.
- `start_hangup_monitor` starts a new monitor once the earlier one has ended (it removes itself from `_active_hangup_monitors`).
- `ConversationBrain` is at its method ceiling in `tests/unit/core_ratchet_baseline.json` (267), with 29 lines of room. A module-level function in `voice_runtime/brain.py` keeps the ratchet.
- **Prototype results.** Five new tests pass; `tests/unit/test_freeswitch_transfer.py`, `test_freeswitch_hangup.py`, `test_transfer_and_speech_guards.py`, `test_opening_flow_prewarm.py`, `test_core_ratchet.py` and `test_core_purity.py` pass unchanged (84 passed).

**Do.**
1. **`shared/config.py`.** `freeswitch_transfer_take_up_seconds: float = 5.0` after `freeswitch_transfer_ring_seconds`, with a comment: a transfer the switch takes up closes the media socket at once; when the socket is still open this long after the request and the switch has reported nothing, the transfer was not taken up; 0 switches the check off.
2. **`voice_runtime/freeswitch.py`, `FreeSwitchTransferMonitor`.**
   - A new optional argument `on_not_taken_up` (an async callable, default None) on the class and on `start_transfer_monitor`.
   - In `_watch`: once `freeswitch_transfer_take_up_seconds` have passed, if the setting is above 0, `machine.state` is still `requested` and the session is live (`recorder is not None and recorder.end_reason is None`), then set `recorder.transferred = False`, record `transfer_not_taken_up` with `state` and `waited_s`, await `on_not_taken_up` when given, and end the monitor.
   - While the state is `requested` and the take-up time has not passed, the wait for the next switch event is bounded by the time left, so the check runs on time and not at the next 30 s tick.
   - Every other path is unchanged: a session that has ended, a state past `requested` and a setting of 0 behave as today.
3. **`voice_runtime/brain.py`.** A module-level function `withdraw_transfer(brain) -> bool`, not a method: when the brain is not closing and a transfer is requested, it clears `_transfer_requested`, calls `_arm_silence_timer()` and returns True; otherwise it returns False and changes nothing. A docstring says what it is for.
4. **`voice_runtime/app.py`.** Pass a hook to `start_transfer_monitor`. The hook returns when `recorder.end_reason` is set or `withdraw_transfer(brain)` is False; otherwise it starts the hangup monitor again with the same arguments as at call start (`_end_call_on_hangup`). Amended in the round 1 review: before the hangup monitor it also re-arms the serializer (`transfer_withdrawn()`), so that a later handoff reaches the wire.
5. **No new spoken line.** The bot says nothing at the withdrawal. It answers when the caller speaks, and the silence prompts run as before the request.
6. **Tests.** Add `tests/unit/test_transfer_not_taken_up.py`, with a scripted switch client in the style of `_ScriptedESL` in `tests/unit/test_freeswitch_hangup.py` and small take-up times set on the settings object.
   - **Withdrawn:** a live session and a silent switch give `transfer_not_taken_up` once, `recorder.transferred` False before the hook runs, the hook called once, and no wait longer than the take-up time.
   - **Left alone:** a session that has ended; a state of `initiated`; a switch event that moves the state before the time is up; a setting of 0 (the monitor then ends by `transfer_monitor_timeout` as today).
   - **`withdraw_transfer`:** True once, with the flag cleared and the silence timer armed; False when no transfer is requested; False and no change when the brain is closing.
   - **Brain:** after a handoff and `withdraw_transfer`, a workflow that reaches its end closes the call (no `close_skipped_transfer_pending`), and a second handoff requests a transfer again.
   - **Wiring:** in `voice_runtime/app.py` the transfer monitor is started with the hook (a source test in the style of `tests/unit/test_opening_flow_prewarm.py` is enough).
7. **Existing tests.** None should change. If one does, set the row to BLOCKED and name it.
8. **Goldens.** The eight `--check` runs pass unchanged.

**Run and report.**
- The new file, `tests/unit/test_freeswitch_transfer.py`, `tests/unit/test_freeswitch_hangup.py`, `tests/unit/test_transfer_and_speech_guards.py`, `tests/unit/test_opening_flow_prewarm.py`.
- Every file from `grep -rlE --include="test_*.py" "_transfer_requested|transferred|handoff|start_transfer_monitor|start_hangup_monitor" tests/unit`, with `tests/unit/test_core_ratchet.py`, `tests/unit/test_core_purity.py` and `tests/golden`.
- The eight `--check` runs and `git diff --stat <handover commit>`.

**Out of scope.**
- Why the switch did not act on the transfer message for this call. That is the switch's dialplan.
- The call summary still counts the call as escalated (`handoff` event): a handoff was attempted.
- A transfer the switch reports and then abandons (`transfer_initiated`, `transfer_abandoned`) is unchanged.
- Without the event socket the transfer monitor does not run, and nothing is withdrawn.

### Step L13: text

**Purpose.** In the DEMO call `cv_fb5dd83617fe` (2026-12-11) the bot prepared two lines 0.3 s apart: its reply to the identity answer, which ends in a question, and a "sorry, I did not understand" for that same question. The caller hung up.
- **What happened.**
  - The caller answered the identity question and made a short sound after the answer. The turn was dispatched on the answer.
  - The final for the short sound arrived 2.1 s after the sound: 0.1 s after the reply was queued and 0.1 s before its first audio.
  - No turn was open and the bot was quiet, so the "No open user turn" branch of `_on_transcription` armed the debounce timer. `_final_is_late` did not drop the final, because the audio gate had seen the sound.
  - The timer fired 0.1 s after the reply's audio began. The generation had ended, so `_consume_pending_turn` dispatched the one word as a new turn.
  - The workflow took it as the answer to the question the reply was only beginning to ask, and queued its "did not understand" line.
- **The same final 0.2 s later** would have arrived under the reply's audio. The same branch holds such a final (`stt_segment_held_during_bot_audio`) and the end-of-reply rules judge it.
- **How often** (read-only, an upper bound taken from turn times): since 2026-11-01 DEMO has 8,621 pairs of a bot reply followed by a caller turn, in 1,579 phone calls. In 35 of them the caller turn was accepted within 1.2 s of the reply being recorded, with no barge-in, merge or hold event in between. 24 are one word and 6 are two words. Production has 1 in 706 pairs.
- **When a queued reply becomes audible** (DEMO and production, 2026-11-20 to 2026-12-11, 7,045 replies): the median is 0.21 s on both servers, and 90 % are audible within 0.35 s on DEMO and 0.41 s on production.
- **L13.** One or two words that were finalized with no speech episode of their own, after their turn was answered, do not run as a turn while that reply is queued or has just begun to play. They are held like words heard under the reply, and at the end of the reply they are judged as words that cannot answer it.

**Facts checked in the code** (prototype outside the repository):
- `_finalize_after_grace` clears `_finalize_task` before it does anything else, so it can arm the timer again from inside itself.
- `_turn_reply_queued` is True from the moment a turn's reply is queued until the next turn starts. `_open_turn.completed_at` is set while that reply is queued and not yet audible, and cleared at its first audio. `_reply_audio_started_at` is set once per turn at the reply's first audio and cleared by `_begin_reply_tracking` at the next dispatch.
- **Two wider rules were tried and dropped.**
  - Every finalize timer, not only the one of the orphan branch: 31 existing tests failed. The rewind and merge paths rely on the timer.
  - Text of any length: 4 existing tests failed and one dialog golden changed (`client_wait_at_overlapping_dispatch`). A longer text that follows an answered turn is a continuation of the caller's turn, and the merge, the clarified-fragment rewind and the new-turn path own it.
- **The end of the reply.** The sound in this call was transcribed as a word that no listening-word list knows. On a bot without `held_segment_guard` such a word, held under the reply, runs as a turn when the reply ends, and the workflow would say "did not understand" straight after its question. Words that L13 held were finalized before the reply's first audio: they go to `_drop_stale_held_short_text` on every bot.
- **Timestamps do not prove it.** `tests/unit/test_stale_held_short_text.py` moves `_pending_newest_final_at` back to age a held word. A rule that compares that time with the reply's start breaks `test_guard_off_keeps_todays_behaviour`. The prototype keeps an explicit mark of the words it held.
- `ConversationBrain` is at its method ceiling (267) and has 20 lines of room in `tests/unit/core_ratchet_baseline.json`. The prototype adds 6 lines to `voice_runtime/brain.py` and puts the rule in `voice_runtime/turn_recovery.py`.
- **Prototype results.** 13 new tests through real frames: 6 fail on the current code and all pass with the change. The eight golden `--check` runs are byte-identical. A selection of the turn, reply, workflow and session tests with `tests/golden` passes (6,959 passed, 68 skipped), and no existing test changed.

**Do.**
1. **`voice_runtime/turn_recovery.py`.**
   - Two constants: `REPLY_AUDIO_DUE_S = 1.0`, with a comment that gives the measured times above, and `SHORT_FINAL_WORDS = 2`.
   - `short_final_after_reply_queued(brain) -> str | None`, with a docstring that names the call and the three results.
     - `None` when there are no buffered segments, `_turn_reply_queued` is False, a generation is in flight, identifier capture is active, or the buffered text has more than `SHORT_FINAL_WORDS` words by `meaningful_language_words`.
     - When `_reply_audio_started_at` is set: `None` unless the bot is speaking and `_pending_newest_final_at` is not later than `_reply_audio_started_at`. Otherwise set `brain._held_before_reply` to `_pending_newest_final_at`, record `stt_segment_held_during_bot_audio` with `reason="reply_pending"` and the text (200 characters at most), and return `"held"`.
     - When it is not set: `"wait"` while `_open_turn.completed_at` is set and not older than `REPLY_AUDIO_DUE_S`, else `None`.
   - `held_before_reply(brain) -> bool`: the mark is set and equals `_pending_newest_final_at`. A newer final makes it False, so words that arrive under the reply bring the buffer back to the existing rules.
2. **`voice_runtime/brain.py`.**
   - `__init__`: `self._held_before_reply: float | None = None`, next to `_reply_audio_started_at`.
   - `_schedule_finalize` and `_finalize_after_grace` take `orphan: bool = False` and pass it on. Only the two `_schedule_finalize` calls at the end of the "No open user turn" branch of `_on_transcription` pass `orphan=True`.
   - `_finalize_after_grace`, after the `_turn_active` check and before `mark_endpoint_by`: when `orphan` is set, ask `turn_recovery.short_final_after_reply_queued(self)`. On `"wait"` arm the timer again with `orphan=True` and return. On `"held"` return.
   - `_on_bot_stopped_speaking`: the condition that sends held text to `_drop_stale_held_short_text` gets a third alternative, `turn_recovery.held_before_reply(self)`.
   - No new method on `ConversationBrain`. Keep the ratchet.
3. **Tests.** Add `tests/unit/test_final_after_reply_queued.py`. Use real frames through `process_frame`, with the helpers of `tests/unit/test_smart_turn_short_circuit.py` (`make_brain`, `_speech`, `_vad_stop`, `_verdict`, `_dispatched`) and the gate stub of `tests/unit/test_late_final_and_episode_close.py`. Write your own phrases. Do not use caller transcripts.
   - **Set-up for each test:** one caller turn is dispatched and its stub generation has ended. Then set `_turn_reply_queued = True` and `_open_turn.completed_at = time.monotonic()`, which is what the reply path does when it queues speech.
   - **Held:** a one-word final arrives while the bot is quiet, and `BotStartedSpeakingFrame` arrives before the debounce fires. Nothing is dispatched, the word stays in `_pending_segments`, and the event has `reason == "reply_pending"`.
   - **Wait, then held:** the debounce fires before the audio. Nothing is dispatched and a timer is pending. After `BotStartedSpeakingFrame` the word is held and no timer is pending.
   - **The audio never comes:** with `REPLY_AUDIO_DUE_S` patched to 0.5, the word is not dispatched while the audio is due and is dispatched after that. No hold event is recorded.
   - **The end of the reply,** with `held_segment_guard` off and on, and `_HELD_SHORT_MAX_AGE_S` patched small: a one-word text that is not a filler, an acknowledgement or an attention phrase is held, and after `BotStoppedSpeakingFrame` it is dropped with `stale_held_short_dropped` and never dispatched.
   - **Left alone:**
     - No reply was queued: the word runs as a turn (`test_speech_the_gate_saw_after_the_close_is_never_late` stays as it is).
     - A text of more than two words runs at once, with the reply queued and with its audio begun.
     - Identifier capture is active: the function returns `None`.
     - The reply has played out and the bot speaks again later: a final from just before that later audio runs as a turn.
     - A barge-in turn with its own speech episode is dispatched as today.
   - **A second final while the first one waits.**
     - A second one-word final arrives during the wait, then the audio: both words are held, one hold event is recorded, nothing is dispatched and no timer is pending.
     - A final that makes the buffer three words long arrives during the wait: the whole buffer runs as one turn and no hold event is recorded.
4. **Existing tests.** None should change. If one does, set the row to BLOCKED and name it.
5. **Goldens.** The eight `--check` runs pass unchanged.

**Run and report.**
- The new file, `tests/unit/test_late_final_and_episode_close.py`, `tests/unit/test_stale_held_short_text.py`, `tests/unit/test_brain_call_session.py`, `tests/unit/test_pickup_greeting_recovery.py`, `tests/unit/test_unheard_reply_across_rewound_turns.py`, `tests/unit/test_held_segment_guard.py`.
- Every file from `grep -rlE --include="test_*.py" "_schedule_finalize|_finalize_after_grace|_pending_segments|stt_segment_held_during_bot_audio|_drop_stale_held_short_text|turn_recovery" tests/unit`, with `tests/unit/test_core_ratchet.py`, `tests/unit/test_core_purity.py` and `tests/golden`.
- The eight `--check` runs and `git diff --stat <handover commit>`.

**Out of scope.**
- A reply that is discarded and prepared again on every speech start or late final (the 37 s of silence in `cv_57c017b24c39` and the 13 s in `cv_8ecdb6d916d0`). That is the next step.
- A text of three words or more that arrives after its turn was answered. Today's paths keep it.
- A queued reply that is not audible within `REPLY_AUDIO_DUE_S`: the short word then runs as a turn, as today.
- A reply shorter than `_HELD_SHORT_MAX_AGE_S`: the age rule of `_drop_stale_held_short_text` lets the held word run as a turn when the reply ends.
- The listening-word lists, and every flow and prompt.

### Step L14: text

**Purpose.** A reply that is being prepared is discarded at every speech start, before one word of the new speech is known (`_on_user_started_speaking`: `generation_cancelled late_transcript_merge` or `superseded_by_new_turn`). The turn is then prepared again. In the owner's DEMO calls of 2026-12-11 this gave 13 s of silence after two wordless sounds (`cv_8ecdb6d916d0`).
- **How often** (read-only, phone calls 2026-11-01 to 2026-12-11, events `turn_merged_late_final` and `unheard_reply_superseded` that no final triggered): 2,763 on DEMO in 1,863 calls and 461 on production in 225 calls.
- **What the speech then brought, and how long it was** (`vad_segment.duration_s`, the length of the speech itself):

| The first accepted final after the speech start | DEMO | shorter than 0.6 s | Production | shorter than 0.6 s |
| --- | --- | --- | --- | --- |
| None | 336 | 50 % | 48 | 57 % |
| Held as background by the level guard | 37 | 46 % | 17 | 31 % |
| One word | 746 | 48 % | 105 | 60 % |
| Two words | 322 | 48 % | 58 | 41 % |
| Three words or more | 1,322 | 8 % | 233 | 4 % |

- **The path.** 1,478 of 1,524 such events on DEMO since 2026-11-20 are followed within 0.25 s by `barge_in_duplicate_suppressed`: they come from the turn start that `WordConfirmedBargeInStrategy` triggers at the VAD start when the bot is quiet. The rest come from `_on_physical_speech_resumed` (speech inside an open turn) and are not part of this step.
- **Where the turn was.** 184 of the 1,524 carry `workflow_turn_rolled_back`: the turn had reached a workflow step. The other 88 % were discarded while the reply was still being decided.
- **Actions.** All `tool_executed` events of the period are workflow-step actions (342 of 342 on DEMO, 23 of 23 on production). A turn that has reached its workflow step is left to today's rule: the cancel at the speech start must not wait there.
- **The owner's two calls are mostly not reached.** In `cv_8ecdb6d916d0` the two sounds were 0.75 s and 1.57 s long. In `cv_57c017b24c39` one of nine speech starts was shorter than 0.6 s (0.4 s); the others lasted 0.64 s to 9.4 s and brought zero to five words, in a call whose caller level was never trusted. L14 removes the short sounds, which are about half of the wordless cases across all calls. Long noise and background speech with an untrusted level need the level guard or a limit on restarts, which are not in this step.
- **L14.** While the reply to a caller turn is being decided and the bot is quiet, a speech start opens the turn only when the speech lasts 0.6 s after the VAD start, when its final brings three words or more, or when the preparation moves on while the caller is still speaking. A shorter sound opens no turn. Its final, if one comes, is a final without an open turn, and the brain's existing rules decide: merge with the turn in preparation (`_consume_pending_turn`), or the L13 rule once the reply is queued. Speech that the level guard judges background does not open the turn on bots that enforce the guard.

**Facts checked** (prototype outside the repository):
- **Timing.** A VAD start frame arrives `start_secs` after the speech began and a VAD stop frame `stop_secs` after it ended. Both are 0.2 s on telephony, so "no VAD stop within 0.6 s of the VAD start" is "the speech itself was longer than 0.6 s".
- **The controller.** `UserTurnController.process_frame` gives every frame to the start strategy, also audio frames (about every 20 ms) and also while a user turn is open. `_trigger_user_turn_start` does nothing when a turn is open.
- **A turn opened by a final after the VAD stop** is today's path of a transcript-confirmed barge-in with Sarvam. `SpeechTimeoutUserTurnStopStrategy.handle_user_turn_started` resets its timers and `_handle_transcription` then starts the pause timer for a transcript without a VAD stop, so the turn closes after `user_speech_timeout`.
- **The brain needs no change.** Four tests on the unchanged brain pass: the predicate below follows the stages; a VAD start and stop with no turn frame leaves the generation alone; a one-word final with no open turn is merged into the turn in preparation as today; `UserStartedSpeakingFrame` after the VAD stop, then a four-word final and `UserStoppedSpeakingFrame`, give one merged turn.
- **Markers.** `_open_turn.text` is set from dispatch until the turn completes or is claimed. `_open_turn.workflow` is set at the start of the workflow step (`brain.py`, the assignment before `pending_question`) and cleared at the next dispatch. `_turn_reply_queued` becomes True when the reply's first speech is queued.
- **The level check** reuses `_background_suspect`, which asks `classify_live` (300 ms of live speech needed, the wider bot-audio margin). Its start-protection branch must not apply here: with the bot quiet a turn opens today whether or not a caller reference exists.
- **Prototype results.** 14 new strategy tests pass; the nine existing barge-in test files (151 tests), `tests/unit/test_core_ratchet.py`, `tests/unit/test_core_purity.py` and the assembly golden `--check` pass unchanged. With the prototype, 55 unit test files that touch the strategy, `turn_recovery` or the pipeline pass together with `tests/golden` (4,446 passed, 45 skipped), the eight golden `--check` runs are byte-identical, and `tests/integration -m "not timing"` has the same 10 failures as the handover commit (1,065 passed).

**Do.**
1. **`voice_runtime/turn_recovery.py`.** Add `reply_in_preparation(brain) -> bool`, with a docstring. True when all of these hold: `_open_turn.text` is not None, `_open_turn.workflow` is None, `_generation_in_flight()`, `_turn_reply_queued` is False, `_reply_audio_started` is False, `_bot_speaking` is False, `_identifier_capture` is None.
2. **`voice_runtime/barge_in.py`.**
   - Three module constants with a comment that gives the table above: `_QUIET_START_S = 0.6`, `_QUIET_START_SHORT_WORDS = 2`, `_QUIET_START_FINAL_WAIT_S = 1.5`.
   - `WordConfirmedBargeInStrategy.__init__` takes two optional arguments and documents them in the class docstring: `reply_in_preparation` (zero-argument callable returning bool) and `on_quiet_start` (evidence hook `(outcome, reason, held_seconds)`). A failing callable counts as False and a failing hook is swallowed, like the other hooks of this class.
   - State: the time of the held VAD start (None when nothing is held), the time of its VAD stop, whether this speech was judged background, and whether a user turn is open. `handle_user_turn_started` clears the held start and marks the turn open; add `handle_user_turn_stopped`, which marks it closed and calls `super()`.
   - `_background_suspect` gets a keyword `startup_hold: bool = True`; with False it skips the `_startup_hold()` branch. Existing callers do not change.
   - One new method, called first in `process_frame`; when it returns a result, `process_frame` returns it, and when it returns None the existing code runs.
     - **Nothing is held.** A `VADUserStartedSpeakingFrame` while the bot is not speaking, no user turn is open and `reply_in_preparation()` is true: remember the start, clear `_last_suppressed_at`, return CONTINUE. Every other frame: return None.
     - **Something is held, by frame:**
       - `BotStartedSpeakingFrame`: if the speech has not stopped, set `_vad_speech_since` to the held start. End the hold with outcome `released`, reason `bot_started_speaking`. Return None, so the existing code handles the frame.
       - `VADUserStartedSpeakingFrame`: the held start becomes now and the stop is cleared. CONTINUE.
       - `VADUserStoppedSpeakingFrame`: remember the stop. CONTINUE.
       - `TranscriptionFrame`: count `meaningful_speech_words`. More than `_QUIET_START_SHORT_WORDS` words and the speech was not judged background: end the hold with `confirmed`, reason `transcript (N words)`, call `trigger_user_turn_started()`, return STOP. Otherwise, if the speech has stopped, end the hold with `not_confirmed`, reason `background` or `short_final`. CONTINUE.
       - Any other frame, speech stopped: when the stop is older than `_QUIET_START_FINAL_WAIT_S`, end the hold with `not_confirmed`, reason `no_final`. CONTINUE.
       - Any other frame, speech in progress: do nothing until the held start is `_QUIET_START_S` old or `reply_in_preparation()` has become false. Then, unless `_last_suppressed_at` is younger than `_SUPPRESSION_RECHECK_S`, ask `_background_suspect("reply_in_preparation", startup_hold=False)`. True: mark the speech as background, CONTINUE. False: end the hold with `confirmed`, reason `sustained speech` or `preparation moved on`, call `trigger_user_turn_started()`, return STOP.
3. **`voice_runtime/pipeline.py`.** Where `WordConfirmedBargeInStrategy` is built, pass `reply_in_preparation=lambda: turn_recovery.reply_in_preparation(brain)` and an `on_quiet_start` that records the event `"speech_start_" + outcome` with `reason` and `held_s` (two decimals).
4. **`voice_runtime/brain.py` does not change.**
5. **Tests.** Add `tests/unit/test_speech_start_during_reply_preparation.py`. Write your own phrases. Patch the three constants and `_SUPPRESSION_RECHECK_S` small.
   - **Strategy, driven by frames** (the helper style of `tests/unit/test_barge_in_background.py`, with a `reply_in_preparation` the test can switch):
     - No reply in preparation: a VAD start opens the turn at once and no hook is called.
     - Held: a VAD start, then audio frames inside the window: no turn.
     - A VAD stop inside the window and no final: no turn; after the final wait the hook reports `not_confirmed`, `no_final`. The next VAD start with no reply in preparation opens at once.
     - A VAD stop and a two-word final: no turn, `not_confirmed`, `short_final`. A one-word final that arrives while the speech is still in progress does not end the hold.
     - A VAD stop and a three-word final: the turn opens, `confirmed`.
     - Speech in progress past the window: the turn opens, `sustained speech`; one frame before the window it has not opened.
     - `reply_in_preparation` turns false during speech inside the window: the turn opens at the next frame, `preparation moved on`. It turns false after the VAD stop: no turn.
     - A second VAD start after a stop restarts the window.
     - Background, guard enforced: no turn at the window and none when the preparation moves on; `on_suppressed` is called with the arbiter `reply_in_preparation`; the long final of that speech opens no turn and the hook reports `not_confirmed`, `background`. When the classifier later says caller, the turn opens.
     - Background, guard observing: `on_suppressed` reports it with `enforced` False and the turn opens.
     - A classifier that raises, and a classifier that returns None: the turn opens at the window.
     - Start protection on and no caller reference: the turn still opens at the window (the `startup_hold=False` path).
     - `BotStartedSpeakingFrame` during held speech: `released`, and the sustained-VAD rule for an audible reply then confirms from the held start. During the final wait: `released` and no `_vad_speech_since`.
     - A user turn is open: a VAD start is not held. After `handle_user_turn_stopped` it is held again.
     - A `reply_in_preparation` that raises: the VAD start opens the turn at once.
   - **Predicate, on a real brain** (the helpers of `tests/unit/test_final_after_reply_queued.py`, with a `_handle_turn` stub that waits on an event): true during the generation; false with `_open_turn.workflow` set, with `_turn_reply_queued`, with `_reply_audio_started`, with `_bot_speaking`, with identifier capture, and after the generation ended; false before any turn was dispatched.
   - **Brain, on real frames,** to pin what the held start relies on: a VAD start and stop with no turn frame leaves the generation running and records no `generation_cancelled`; a one-word final with no open turn is merged into the turn in preparation; `UserStartedSpeakingFrame` after the VAD stop, a four-word final and `UserStoppedSpeakingFrame` give one merged turn.
   - **Wiring:** one test that the strategy built by the pipeline has both arguments set (the style of the existing pipeline tests that inspect `start_strategy`), or, if no such test style exists, say so in the report.
6. **Existing tests.** None should change. If one does, set the row to BLOCKED and name it. This holds for `tests/integration` too.
7. **Goldens.** The eight `--check` runs pass unchanged.

**Run and report.**
- The new file and the nine barge-in files: `tests/unit/test_barge_in.py`, `test_barge_in_acknowledgements.py`, `test_barge_in_background.py`, `test_barge_in_contact_checks.py`, `test_barge_in_hybrid.py`, `test_barge_in_interims.py`, `test_barge_in_short_finals.py`, `test_bargein_latency_regressions.py`, `test_confirmed_barge_in_trailing_final.py`.
- Every file from `grep -rlE --include="test_*.py" "WordConfirmedBargeInStrategy|barge_in|turn_recovery|build_pipeline" tests/unit`, with `tests/unit/test_core_ratchet.py`, `tests/unit/test_core_purity.py`, `tests/unit/test_final_after_reply_queued.py` and `tests/golden`.
- `tests/integration -m "not timing"`: list the failures and compare them with the handover commit.
- The eight `--check` runs and `git diff --stat <handover commit>`.

**Out of scope.**
- Speech inside an open user turn (`_on_physical_speech_resumed`).
- A turn that has reached its workflow step, a reply that is queued, and identifier dictation: the speech start opens the turn at once, as today.
- A one- or two-word final during the preparation: it is still merged and the turn is prepared again, now at the final and not at the speech start.
- A short sound whose final brings three words or more after the reply became audible: the rules for an audible reply decide, as for any final under the reply.
- A turn opened by a final measures its gap from the end of that short speech, so the brain reads it as a continuation and merges it. Today a speech start after a long silence supersedes the unheard reply and stands as its own turn.
- Calls in which the caller's level is not trusted, the level guard on bots that only observe, and a limit on repeated restarts. The first is studied below; the other two are the owner's decisions.
- Bots built without `WordConfirmedBargeInStrategy` (`barge_in_min_words` 0, no transcript requirement, no start protection).
- **A known race.** When the turn reaches its workflow step while a held speech is in progress, the turn opens at the next frame, about 20 ms later, and the cancel reaches the step after it has begun. Today the cancel came up to 0.6 s earlier. An action that the step sends in those first milliseconds can run on a first half of an utterance, as it can today when speech starts during the action. Workflow steps ran an action in 3.2 % of the DEMO turns and 2.3 % of the production turns.
- The window is fixed at 0.6 s. The events `speech_start_confirmed`, `speech_start_not_confirmed` and `speech_start_released` carry `held_s` and the reason, so DEMO calls can show whether another value is better (0.8 s would cover 68 % of the wordless cases on DEMO and 1.0 s 76 %).
- Every flow and prompt.

### Step L15: text

**Purpose.** After L14 a short sound during the preparation of a reply opens no turn, but its one- or two-word final still discards the reply when it arrives before the reply is queued (`_consume_pending_turn`: `late_transcript_merge`). Whether a caller's "haan" costs a restart then depends on when its final lands: after the reply is queued the L13 rule holds it, before that the turn is prepared again.
- **First DEMO calls with L14** (20 phone calls, 2026-12-12 after 11:23 IST; 32 held speech starts): 16 opened the turn as sustained speech and 11 because the preparation moved on (10 of those 11 were speech longer than 0.6 s). Five were short and opened no turn. Two of the five finals came after the reply was queued and were held under the reply (L13). Three came before and discarded the reply. No turn was lost.
- **Six weeks before L14** (read-only, DEMO phone calls 2026-11-01 to 2026-12-12 05:50 UTC; 2,763 replies discarded at a speech start). The cases L14 leaves to this rule are a first final of one or two words, speech shorter than 0.6 s, and a final that arrived before the reply was queued (earlier than the call's median dispatch-to-audio time):

| The one or two words | Cases | L15 |
| --- | --- | --- |
| A contact check ("hello", "boliye", "hmm") | 40 | Waits for the reply |
| A yes word after a turn of three words or more | 39 | Waits for the reply |
| A yes word after a turn that is itself a yes | 35 | Waits for the reply |
| Other words (a time, an amount, a name, a question word) | 99 | Merged as today |
| A no word | 11 | Merged as today |
| A yes word after a turn of one or two other words, a contact check or a no | 11 | Merged as today |
| Text not recoverable from the stored turns | 27 | Not known |

- **Reach.** 114 of the 2,763 discards (4 %). The same finals with speech shorter than 0.6 s that arrived after the reply was queued number 232 and are already held by L13.
- **Production** is not classified: its code has no `acknowledgement_only`. It had 105 one-word and 58 two-word cases among 461 discards in the same weeks.
- **L15.** While the reply to a caller turn is being prepared, a final of one or two words with no open user turn does not discard the reply when it adds nothing to that turn: a contact check, or a yes word after a turn that is a yes or has three words or more. It stays in the buffer until the reply is queued, and from there the L13 rule decides, as for a final that arrived after the queue. Every other final is merged as today.

**Facts checked** (prototype outside the repository):
- **The path.** A final with no open user turn and a quiet bot is scheduled with `_schedule_finalize(orphan=True)`. `_finalize_after_grace` asks `turn_recovery.short_final_after_reply_queued` first: "wait" re-arms the timer with `reply_audio_recheck_delay`, "held" ends it, None goes on to `_consume_pending_turn`. Today the rule returns None while the generation is in flight, and `_consume_pending_turn` cancels and merges.
- **The classifiers exist.** `shared.orchestration.deterministic_answers` has `attention_only`, `acknowledgement_only` and `yes_no_polarity`; `voice_runtime/overlap_speech.py` already uses them for held words. A bare hum counts as a contact check.
- **Fillers do not count as reply audio.** Filler and cue clips raise no `BotStartedSpeakingFrame` (`voice_runtime/latency_filler.py`, "Invisible to turn bookkeeping"), so `_reply_audio_started_at` and `_bot_speaking` change only with reply speech.
- **Reply audio can start while the generation still streams.** `_on_bot_started_speaking` then keeps `_open_turn.text`. A waiting word must be held under that audio and must not reach `_consume_pending_turn`, which would cancel an audible reply.
- **`reply_audio_recheck_delay` reads `_open_turn.completed_at`,** which is None until the reply is queued. It must return the debounce in that case.
- **The assembly golden records calls of `_generation_in_flight`.** A first prototype that called it for every buffered final changed nine cases. The rule may call it only when `_turn_reply_queued` is True, as today, and must read `brain._generation` directly otherwise.
- **The brain needs one line:** the initial value of a marker that keeps the evidence event to one per final. The ratchet allows it (11,762 lines of 11,772).
- **Prototype results.** 36 prototype tests pass. 76 unit test files that touch these paths pass together with `tests/golden` (4,988 passed, 45 skipped) and the eight golden `--check` runs are byte-identical. `tests/integration -m "not timing"` had 12 failures (1,063 passed): 11 from the list of earlier runs and `test_end_to_end.py::test_full_flow`, a control-plane test that then passed alone three times on the prototype and twice on the handover code.

**Do.**
1. **`voice_runtime/turn_recovery.py`.**
   - Import `acknowledgement_only`, `attention_only` and `yes_no_polarity` from `shared.orchestration.deterministic_answers`.
   - Add `adds_nothing_to_turn(turn: str | None, text: str) -> bool`, with a docstring. False when `turn` is empty or `text` contains a digit. True when `attention_only(text)`. Otherwise True only when `acknowledgement_only(text)` and `yes_no_polarity(text) == "yes"`, and the turn is either `acknowledgement_only(turn)` with `yes_no_polarity(turn) == "yes"`, or not `attention_only(turn)` and longer than `SHORT_FINAL_WORDS` by `meaningful_language_words`.
   - `short_final_after_reply_queued` checks in this order:
     - No buffered segment: None.
     - `_turn_reply_queued` is True: `preparing = brain._generation_in_flight()`. Otherwise `preparing` is "`brain._generation` is not None and not done", read without calling `_generation_in_flight`, and None is returned when it is False.
     - Identifier capture: None.
     - More than `SHORT_FINAL_WORDS` meaningful words: None.
     - `preparing` and not `adds_nothing_to_turn(brain._open_turn.text, text)`: None (merged as today).
     - `_reply_audio_started_at` is set: today's block, unchanged (None, or "held" with the event `stt_segment_held_during_bot_audio`, reason `reply_pending`).
     - `preparing`: record the event `listening_word_waits_for_reply` with `text` (200 characters) once per final, using a marker that holds `_pending_newest_final_at`, and return "wait".
     - Otherwise today's wait for the first audio, unchanged.
   - Update the docstring of `short_final_after_reply_queued` to cover both stages.
   - `reply_audio_recheck_delay` returns `debounce` when `_open_turn.completed_at` is None.
2. **`voice_runtime/brain.py`.** One line in `__init__`, after `self._held_before_reply`: `self._listening_word_wait: float | None = None`. Nothing else in this file changes.
3. **Tests.** Add `tests/unit/test_listening_word_during_reply_preparation.py`. Write your own phrases. Use a real brain with a `_handle_turn` stub that waits on an event, as the `deciding` fixture of `tests/unit/test_speech_start_during_reply_preparation.py` does, with the first turn's text as a parameter.
   - **`adds_nothing_to_turn`, as a table:** each row of the table above in Hindi and in English, a digit in the text, an empty turn, a bare hum.
   - **Waits:** for a contact check after any turn, a yes word after a long turn, and a yes word after a yes turn, the generation object is the same and not done, nothing is dispatched, the buffer holds the word, the timer is pending, `generation_cancelled` is not recorded and `listening_word_waits_for_reply` is recorded once after several rechecks.
   - **Merges as today:** a content word, a no word, a number word, a digit, a yes word after a no turn, after a contact-check turn and after a turn of two other words. One merged turn is dispatched and the new event is not recorded.
   - **Three listening words in the buffer** merge as today.
   - **The reply follows:** the stub sets `_turn_reply_queued` and `_open_turn.completed_at` and ends; the word is still buffered and the timer pending; `BotStartedSpeakingFrame` gives one `stt_segment_held_during_bot_audio` with reason `reply_pending`, no dispatch and no pending timer.
   - **No reply follows:** the generation ends with nothing queued and the word is dispatched as its own turn.
   - **Reply audio starts during the generation:** `BotStartedSpeakingFrame` while the stub still waits gives the `reply_pending` hold; the generation is not cancelled.
   - **A second final while waiting:** a content word merges the turn with both finals in order; a second listening word keeps waiting and records the event a second time.
   - **The caller speaks on:** `UserStartedSpeakingFrame`, a longer final and `UserStoppedSpeakingFrame` during the wait give one merged turn that contains the waiting word.
   - **Identifier capture:** with a listening word waiting, `short_final_after_reply_queued` returns "wait"; with `_identifier_capture` set it returns None.
   - **With L14:** a VAD start and stop with no turn frame, then a listening word, leave the generation running.
   - **`reply_audio_recheck_delay`** with no `completed_at` returns the debounce.
4. **Existing tests.** None should change. If one does, set the row to BLOCKED and name it. This holds for `tests/integration` too.
5. **Goldens.** The eight `--check` runs pass unchanged.

**Run and report.**
- The new file with `tests/unit/test_final_after_reply_queued.py` and `tests/unit/test_speech_start_during_reply_preparation.py`.
- Every file from `grep -rlE --include="test_*.py" "turn_recovery|short_final|late_final|_finalize|held_before_reply|stale_held|overlap_speech|barge_in" tests/unit`, with `tests/unit/test_core_ratchet.py`, `tests/unit/test_core_purity.py` and `tests/golden`.
- `tests/integration -m "not timing"`: list the failures and compare them with the handover commit.
- The eight `--check` runs and `git diff --stat <handover commit>`.

**Out of scope.**
- One or two words that are not listening words, and every final of three words or more: merged as today.
- A listening word whose speech lasted 0.6 s or more: L14 opens the turn at 0.6 s and the reply is discarded there, as today (about 100 such cases on DEMO in the six weeks).
- What happens to the held word after the reply: the L13 and `overlap_speech` rules, unchanged.
- The decision prefetch that `_schedule_finalize` starts for the buffered word, as it does today for every final without a turn.
- A longer L14 window. Speech of three words or more that is shorter than the window opens its turn at the final, and that turn closes on the pause timer, later than a turn the VAD opened. 26 % of the three-word cases on DEMO are shorter than 1.0 s against 8 % shorter than 0.6 s. The delay is not measured.
- The level guard on bots that only observe and a limit on repeated restarts: the owner's decisions.
- Every flow and prompt.

### Step L16: text

**Purpose.** A question with `answerOptions` lets the decision model choose the answer by meaning. The engine takes the option the model names before it looks at the words. When the caller says a plain yes or no, the model sometimes names the opposite option, and the flow follows the model.
- **Owner test calls on DEMO, 2026-12-14** (eight Jio calls on flow version 14). A plain "no" at the question about the reason for the delay was said three times. The decision gave it the `refusal` label once and no label twice, and without a label the same question was asked again. Flow version 15 closes that with a label for a "no" that ends a sentence. The same calls show answers the decision understood (its reason text names the option) while the flow's word lists did not, for example a misheard "wireline".
- **Text replays** (the real brain and the real decision model on the exported DEMO configuration of the Jio bot, in memory, nothing written). 32 synthetic answers, three runs each:

| Flow | Answers placed | Not placed (question asked again) |
| --- | --- | --- |
| Version 15 (word lists) | 23 | 9 |
| Candidate with `answerOptions` on four questions | 32 | 0 |

- **The fault that blocks the candidate.** In 38 replays of a plain no word on the candidate the model named the yes option six times, with the label `refusal` and a reason that says the caller said no. With today's engine 3 of 14 such replays went to the yes branch. With the prototype of this step 0 of 32 plain yes and no replays did.
- **Why it is not seen today.** The comment above `_OPTION_SIGNALS` says a plain yes or no is resolved without the model. That holds only in the brain, in `_deterministic_answer`, for a bot with `deterministic_answers`. A collections bot never takes that path. The only live flow with `answerOptions` is the Haier flow on DEMO, whose bot has the setting on (81 option questions). Production has none.
- **L16.** On a question with `answerOptions`, a reply that is a plain yes or no takes the option that carries that signal, also when the decision named another option. Everything else is read as today.

**Facts checked** (prototype outside the repository):
- **The place.** `shared/orchestration/workflow_engine.py`, in the turn of an intent node, the block that starts with the comment "A hub with answerOptions reads the MEANING of the reply first". `polarity` is already computed there with the question's `answerAgreementWords` and is None for a text with a question mark. The chain is: reaction, then `requested in options`, then `polarity`.
- **The change is an order.** The option for the polarity is looked up first. The chain becomes: reaction, plain yes or no with an option that carries the signal, the decision's option, the rest unchanged. When no option carries the signal, the decision's option decides as today.
- **An agreement word at a question that proposes nothing** ("theek hai" where `answerAgreementWords` is not set) has no polarity there and stays with the decision's option.
- **Prototype results.** `tests/unit/test_answer_options_engine.py` passes unchanged (60 tests). `tests/golden` passes (2,685).

**Do.**
1. **`shared/orchestration/workflow_engine.py`.**
   - In that block, after `reaction` is computed, set `plain_option`: None, or, when `polarity` is not None, the first option whose `signal` is `affirm` for a yes and `refusal` for a no.
   - Order the chain: `if reaction:` (unchanged), `elif plain_option is not None:` take it with the reason `"option_signal"`, `elif requested in options and not (…)` (unchanged). Remove the old `elif polarity is not None:` branch, which the new one replaces.
   - In the new branch, when `requested` is a valid option id other than the one taken, append an audit entry `{"action": "option_overruled_by_plain_answer", "node": awaiting, "option": requested, "taken": plain_option["id"]}`.
   - Correct the comment above `_OPTION_SIGNALS`: the engine itself now gives a plain yes or no to the option with that signal, with or without a decision.
2. **Tests** in `tests/unit/test_answer_options_engine.py`, with your own phrases, in Hindi and in English:
   - A plain no with the yes option named goes to the no option's node and records the audit entry. The same for a plain yes with the no option named, and with a third option named.
   - A plain yes or no with its own option named, or with none, records no such entry.
   - A yes or no word inside a longer sentence with an option named follows the named option.
   - A text with a question mark follows the named option, and `notOnQuestion` holds as today.
   - An agreement word with an option named: the named option at a question without `answerAgreementWords`, the yes option at a question with it.
   - A question whose options carry no signal: a plain yes or no with an option named follows the named option.
   - A reaction ("hello", "thank you") with an option named is still a reaction.
3. **Existing tests.** None should change. If one does, set the row to BLOCKED and name it.
4. **Goldens.** The eight `--check` runs pass unchanged.

**Run and report.**
- `tests/unit/test_answer_options_engine.py` and every file from `grep -rlE --include="test_*.py" "answerOptions|answer_option|option_override|option_signal" tests`.
- `tests/golden`, `tests/unit/test_core_ratchet.py`, `tests/unit/test_core_purity.py`.
- The eight `--check` runs and `git diff --stat <handover commit>`.

**Out of scope.**
- `voice_runtime/brain.py` and the decision prompt.
- Any flow. The Jio candidate with `answerOptions` is an owner decision and is applied on DEMO only after this step runs there.
- A no word inside a longer reply, and a reply the decision placed wrongly without a plain yes or no in it.

### Step L17: text

**Purpose.** One closing lifecycle. Every goodbye the bot speaks stays open to the caller until the goodbye has played and a short grace has passed. Only then is the call latched and the hang-up sent. Today that holds for a completed flow only. Five other closes latch the call before the goodbye has played (three before it is spoken, two right after it is queued), and from that moment every caller sound and word is dropped.

**Owner's decision, 2026-12-14.**
- "For no-response closing, any genuine caller speech should resume the conversation."
- "For normal and caller-requested closing, meaningful questions, corrections, unresolved concerns, or requests to continue should cancel the goodbye and pending hangup."
- "Policy-based closing must preserve mandatory restrictions."
- "For DNC, preserve the recorded request and allow relevant clarification without restarting solicitation."
- "Do not impose a fixed reopen limit. Handle repetitive conversations using context and intent."
- "Ensure goodbye cancellation, hangup cancellation, context preservation, and interruption handling work consistently without race conditions."
- "Do not assume that existing behavior is correct simply because it is existing behavior. Regression testing should preserve correct behavior, not existing defects."

**Evidence** (phone calls since 2026-11-22; counts only).

| | DEMO | Production |
| --- | --- | --- |
| Calls the bot closed | 467 | 74 |
| Closed by the completed-flow close (already open to the caller) | 434 | 62 |
| Closed by a latched close | 33 | 12 |
| Completed-flow goodbyes started | 714 | 95 |
| Of those, interrupted by the caller and handled | 196 | 24 |
| Latched closes after which caller words were dropped | 6 | 2 |

- One production no-response call: the caller spoke seven times in the 33 seconds after the goodbye. Every final was dropped.
- `tests/unit/test_brain_goal_end_call.py::test_speech_after_the_goodbye_gets_no_new_reply` records why the decision close was latched: on 2026-09-25 an "Aa okay" after the goodbye restarted the survey. L17 must not bring that back.

**Facts checked** (prototype and model study outside the repository, not committed).
- **The existing mechanism carries every close.** A prototype subclass sent the no-response, hang-up-request, do-not-call, policy and decision closes through the closing fence (`WorkflowClosingFrame`, `WorkflowClosingPlayedFrame`, the wait loop of `_finish_workflow_close`). With a silent caller each committed once, with the same `EndWorkerFrame` reason and records as today. A final after the commit was dropped as today.
- **No-response needs nothing new for the caller's words.** `_hearing_probe_pending` is still set when the ladder is spent. After the goodbye, "haan theek hai" and "hello" were answered by `_answer_hearing_probe` (the bot repeated its pending question, the flow was not called). A real answer reached the flow. When the caller went quiet again the ladder ran again and the call closed.
- **Without a rule, words after a goodbye are taken as answers.** With the real decision model on the exported DEMO Haier configuration, after a hang-up goodbye in the middle of a flow: "ok bye bye" and "haan theek" were consumed by the flow as a yes to the pending question, and "Aa okay" got `signal=affirm, next_action=continue_workflow`. Sentences not meant for the bot (eight made-up ones, such as asking someone to switch off the television) got the pending question asked again.
- **A note in the decision's state separates them.** The same study with `call_connected`, `closing_interrupted` and a note at the start of `pending_question` (three runs per phrase):

| Made-up phrases said after the goodbye | `next_action=end_call` |
| --- | --- |
| 12 that speak to the bot to go on (wait, do not disconnect, a question, a correction, new information) | 0 of 36 |
| 8 not meant for the bot | 18 of 24 (two phrases were never `end_call`: a question, and "yes, I am coming") |
| "Aa okay" and "hmm theek hai bye" | 6 of 6 |

  The note used: "The caller asked to end the call and the bot has said goodbye; the line is still open. Choose end_call when the caller's words are an acknowledgement, thanks, a goodbye, or are not addressed to the bot. Choose another action only when the caller clearly speaks to the bot to go on: asks to wait or not to disconnect, asks a question, corrects something or gives information for this call. The question that was pending before the goodbye: …". The three state keys are already rendered by `GoalEngine._live_state_block`; the engine and its prompt do not change.
- **The off-goal redirect comes before the follow-up answer** in the reply chain of `_handle_turn`. In the prototype a decision close that reused the completed-flow follow-up state sent the caller's question to `_redirect_off_goal`, which pulls the caller back to the survey. A decision close must not go through that branch after a goodbye.

**The lifecycle.**
- **Begun.** The bot has decided to end the call and speaks the goodbye. Nothing is latched. A closing fence is queued behind the goodbye audio.
- **Pending.** From the begin until the commit. The caller can be heard. A confirmed start cancels the pending close, as it does for a flow today.
- **Committed.** The fence has played, the grace (`_WORKFLOW_CLOSE_GRACE_S`, unchanged) has passed, and no caller speech, open turn, buffered segment, finalize, reply or bot audio is in flight (the wait loop of `_finish_workflow_close`, unchanged). In one step before the first await: `_closing = True`, the records of that close, `EndWorkerFrame` with today's reason. After the commit everything is as today (`_on_frame_while_closing`).
- For the five closes below, the commit is the only place that sets `_closing`.

**The five closes.**

| Close | At the begin | Moved to the commit | The caller's turn while it is pending |
| --- | --- | --- | --- |
| No response (`_end_call_no_response`) | Stop what could speak over the goodbye (finalize, generation, backchannel, prefetch). Speak the goodbye. `_hearing_probe_pending` is kept | `_closing`, the disposition, the `call_control` record, ending the identifier capture, clearing pending controls | Every caller turn reopens. Nothing new decides it: the presence check and normal routing handle the turn as after a silence prompt. The silence count starts again |
| Caller asked to end (`_begin_hangup`) | As today: stop the reply, `InterruptionFrame`, the caller's turn record, the goodbye | `_closing`, the `call_control` record, `_active_workflow = None`, ending the identifier capture, `_clarify_rollback`, pending controls | Rule A below. Reopened: the conversation goes on where it was, the flow included |
| Do not call (`_begin_do_not_call`) | As today, and at once: `_dnc`, the disposition, the call state, the `call_control` record, `_active_workflow = None`. None of these is ever undone | `_closing` | Rule A, but a turn that would reopen gets one short answer instead and the close begins again. The flow is never called again. The answer is generated under a rule that says: the request is recorded and stays; answer only what the caller asks about it or about this call; do not offer, persuade or continue the earlier conversation |
| Policy (`_close_call_completed`) | The goodbye is already spoken | `_closing`, `mark_closed`, the disposition, `call_completed_by_policy` (awaited flush, as today) | A reaction retains the close. Any other turn is planned by the same policy object, with nothing in it reset. It closes again when its plan says so |
| Decision (`_close_call_by_decision`) | The goodbye is already spoken | `_closing`, `call_completed_by_decision` | Rule A. `end_call` again takes the existing end-call reply and begins the close again. The off-goal redirect is never used for this turn: an off-goal turn is answered as an end-call reply |

Unchanged: the completed-flow close with its follow-up and `closingFollowups`, the answering machine close, `begin_shutdown`, a pending transfer (no close begins), a disconnect.

**Rule A: the caller's turn after a goodbye.** Applied in this order, each time, with no counter.
1. **A reaction** (`is_filler_only` or `closing_reaction`) retains the close. No model is asked. The goodbye is said again only when the interruption cut it early (the rule `_retain_completed_close` has for a farewell, once).
2. **A hang-up or do-not-call request** begins that close, as today. A request that arrives while its own goodbye is still playing uncut does not speak a second goodbye.
3. **Any other turn** is read by the decision model with the closing note in its state: `call_connected`, `closing_interrupted`, and the note of "Facts checked" at the start of `pending_question`, worded for the close ("the caller asked to end the call" or "the bot ended the conversation"). `next_action == "end_call"` retains the close. Anything else reopens it: the same turn then continues through normal handling with that decision. No second decision is taken.
4. **No decision** (engine off, failed or timed out): the turn reopens. A caller who speaks is not disconnected on a guess.

**Words after a goodbye are not answers to the question before it.**
- While one of these closes is pending, or was cancelled by the caller and the turn is not yet handled, the turn is not resolved by `_deterministic_answer` against the question that was pending before the goodbye. Steps 1 to 4 read it first.
- At the begin of a hang-up-request close, when a question is pending, `_hearing_probe_pending` is set as a silence prompt sets it. A content-free word that reopens the call ("nahi", "hello") then gets the pending question again through `_answer_hearing_probe`, and never reaches the flow as a yes or a no.

**After an interruption that brings no turn** (a confirmed start with no final, or a final dropped as noise or filler): the base asks to repeat or arms the silence timer, as today. For these five closes the first silence timeout after that begins the same close again instead of a silence prompt. A call is never left with no pending close, no armed silence timer, no open caller turn and no reply in flight.

**Records.** `closing_started`, `closing_cancelled` (with the reason), `closing_retained` (with `by`: reaction, decision or silence) and `closing_reopened`, each with a field `close` naming the close (not `kind`: the recorder takes that name). The flow close keeps its `workflow_closing_*` records. `call_control` for a hang-up request and for no response, and `call_completed_by_*`, are written at the commit, so a call that went on does not carry a record that it ended. `shared/post_call/analyzer.py` reads `call_control`.

**Do.**
1. **Runtime.** Put the lifecycle in a module outside the brain: extend `voice_runtime/closing.py` or add one module next to it. `voice_runtime/brain.py` has nine free lines and a fixed method count: the close methods become delegates, the file does not grow, and `core_ratchet_baseline.json` does not change. Do not add a second mechanism beside the closing fence, and do not copy the wait loop.
2. **Tests, new file `tests/unit/test_closing_lifecycle.py`,** made-up content, the helpers of `tests/unit/test_workflow_closing.py`:
   - **Silent caller,** each close: no `EndWorkerFrame` and `_closing` False until the fence played and the grace passed; then exactly one, with today's reason and records. A final after the commit is dropped and recorded.
   - **Reaction,** each close but no response, during the goodbye and in the grace: retained, no model call, no flow call, one `EndWorkerFrame`.
   - **A turn that speaks to the bot,** each close, during the goodbye and in the grace, with a decision stub that is not `end_call`: no `EndWorkerFrame`; hang-up request: the flow receives the turn and `_active_workflow` is the one before the goodbye; policy: the turn is planned with the policy state unchanged (wrong party stays wrong party) and `mark_closed` was not called; decision: no off-goal redirect.
   - **`end_call` from the decision stub** after a hang-up goodbye: retained. After a decision goodbye: the end-call reply and a new close. The 2026-09-25 case: "Aa okay." after the wrong-person goodbye with a stub that says `end_call`, and with a stub that says `affirm` and `continue_workflow`: state in the report what the caller would meet in the second case.
   - **No decision** (the stub returns None or raises): reopened.
   - **A bare no or yes after a hang-up goodbye,** with a bot that has `deterministic_answers` and a yes/no question pending: the flow never receives it as the answer. Reopened by the decision: the bot repeats the pending question.
   - **No response through the real ladder** (`_on_silence_timeout` until the goodbye): presence words get the pending question again and the flow is not called; an answer reaches the flow; quiet again runs the ladder again and closes with one `EndWorkerFrame`.
   - **Do not call:** the disposition, `_dnc` and the call state hold on every path; the flow is never called after the request; the answer's system text carries the rule; the close begins again after the answer.
   - **Five reopenings in a row,** each by a turn that speaks to the bot: all honoured. Then a reaction: closed.
   - **Second requests through every guard:** the silence timeout fires while a close is pending; a hang-up request while a no-response goodbye plays; a hang-up request repeated while its goodbye plays uncut; do not call while a flow farewell is pending; each close method called after the commit.
   - **Races,** with barriers, never a sleep that cancels: a start accepted in the same step as the commit (the commit is before the first await: either the close is cancelled or the start is dropped, never both); a played fence with a stale token; a start with no final, then silence; shutdown and disconnect while a close is pending (no `EndWorkerFrame` from the closing task); a close begun inside the reply task with a start accepted before the goodbye is spoken.
   - **The assembled pipeline** (as `tests/unit/test_workflow_closing_pipeline.py` does for a flow): the hang-up-request and the no-response goodbye pass the real TTS router and transport; `EndWorkerFrame` leaves only after the played fence.
3. **Existing tests that change by the owner's decision.** List each in the report with the old and the new expectation. I expect: `tests/unit/test_workflow_closing.py::test_explicit_hangup_and_dnc_remain_irreversible`, `tests/unit/test_brain_goal_end_call.py::test_speech_after_the_goodbye_gets_no_new_reply` and the assertions on `_closing` right after the goodbye in that file, and the last assertions of `tests/unit/test_turn_enforce.py::test_start_at_terminal_delivery`. Any other existing test that fails: do not change it, set the row to BLOCKED and name it.
4. **The enforce classes.** `voice_runtime/turn_enforce.py` should need no change: the base-against-enforce comparisons follow the base. If one differs, report it.
5. **Goldens.** The eight `--check` runs. No golden case contains one of the five end reasons today, so none should change. If one does, list it with the reason.

**Run and report.**
- `tests/unit/test_closing_lifecycle.py`, `tests/unit/test_workflow_closing*.py`, `tests/unit/test_brain_goal_end_call.py`, `tests/unit/test_turn_enforce.py`, and every file from `grep -rlE --include="test_*.py" "_closing|EndWorkerFrame|_begin_hangup|_begin_do_not_call|_end_call_no_response|_close_call" tests`.
- `tests/golden`, `tests/unit/test_core_ratchet.py`, `tests/unit/test_core_purity.py`, the eight `--check` runs.
- `tests/integration`: this step changes when a call ends. Name each new failure against the list of failures the tree had before.
- `git diff --stat <handover commit>` and the line and method counts of `voice_runtime/brain.py`.

**Out of scope.**
- The completed-flow close, its follow-up and `closingFollowups`. The length of the grace. The vocabulary of `closing_reaction`. The decision engine and its prompt.
- A deadline for the hang-up after the commit (the two production calls of 2026-12-03 are a separate finding).
- The defect of today's dispatch named in "Step 6a5: review, round 2".
- Any deploy. LOCAL only until the review approves.

**What the owner can test after L17 on DEMO** (after the review, a push and a restart on the owner's word).
1. Stay silent through the three "can you hear me" prompts. When the bot says it will connect later, say "haan, main sun raha hoon". Expected: the bot does not hang up and asks its last question again.
2. In the middle of a call say "phone rakh dijiye". While the bot says goodbye, say "ek minute, ek baat aur". Expected: the bot stays on the line and the call goes on from where it was.
3. Say "phone rakh dijiye", then only "theek hai" or "bye". Expected: the call ends.
4. Say "mujhe dobara call mat karna". While the bot confirms, ask "aapko mera number kahan se mila?". Expected: one short answer, no offer, and the call ends. The call record shows do not call.
5. Let a call finish normally and say nothing. Expected: it ends as before, about one second after the goodbye.

### Step L18: text

**Purpose.** The owner made ten test calls on DEMO on 2026-12-15 with L17 live (two bots, mode `local_legacy_sarvam`). L17 did what it was built for wherever a close began:

| Case | Calls | Result |
| --- | ---: | --- |
| No-response goodbye, the caller speaks | 2 | Goodbye and hang-up cancelled, the call went on to its end |
| Hang-up request, then a short goodbye word | 3 | Retained as a reaction with no model call; one goodbye; ended |
| Do not call, silent | 1 | Ended, disposition `do_not_call` |
| Do not call, then a question | 1 | One short answer, no offer, the close began again, disposition `do_not_call` |

Two defects showed in the other calls. Both are older than L17.

- **A. One letter, two spellings.** Unicode has two spellings for the Devanagari letters with a dot below: the base letter followed by U+093C, and one code point (U+0958 to U+095F). The speech-to-text service returns both. Every word list in the repository is written in the first. A hang-up request that arrived in the second was not recognised: `detect_hangup` returned False for it and True for the same words in the first spelling. The turn went to the decision model instead, and no close began.
  - Measured on DEMO, read-only, caller turns since 2026-11-15: 8,220 turns; 284 carry the first spelling, 56 carry the second (50 calls, 11 bots).
  - Hang-up requests missed for this reason: 6 (2 before L17, 4 in three of the ten test calls).
  - Five other detectors on the same 56 turns (do not call, closing reaction, contact check, directed stop, filler only) gave the same answer in both spellings. They have the same weakness; no stored turn hit it.
- **B. The flow's own do-not-call closing loses the disposition.** `_close_with_flow_do_not_call` sets the disposition `do_not_call`. When the goodbye has played, `_finish_workflow_close` writes the policy's disposition (None for a bot with no policy) over it. One test call shows it: the record `call_control` with `action=do_not_call` and `closing=workflow`, then `call_completed_by_workflow` with no disposition, and the stored conversation has none. The docstring of `_close_with_flow_do_not_call` says the revocation is recorded exactly as on the platform path.

**Facts checked** (prototype outside the repository):
- **The normal form.** NFC maps each of U+0958 to U+095F to the base letter and U+093C, and does the same for the letters of this kind in Bengali, Gurmukhi and Odia. Every text file under `shared`, `voice_runtime` and `control_plane` is already NFC, except one line of `shared/orchestration/identifier_confirmation.py` that lists both spellings on purpose. So normalising the caller's text to NFC cannot take a match away.
- **The place.** A frame processor directly after the speech-to-text service in `build_voice_pipeline`, before the turn processor and the brain, covers every provider and every reader (the start strategy, the turn end, the brain). With it in place `tests/golden` passes unchanged (2,685) and the pipeline tests pass (`tests/unit/*pipeline*.py`, `test_turn_enforce.py`, `test_core_ratchet.py`: 149 passed).
- **The transcript frames can be rewritten in place** (`frame.text = …`).
- **The ratchet** counts Indic letters in a new runtime file from zero. Write code points as escapes in the module; the tests may hold the letters.

**Do.**
1. **New module `voice_runtime/transcript_text.py`.**
   - `caller_text(text)`: the text in NFC. Empty or None comes back as it is. A text that is already NFC, ASCII included, comes back as the same object.
   - `CallerTextNormalizer(FrameProcessor)`: sets `frame.text = caller_text(frame.text)` on `InterimTranscriptionFrame` and `TranscriptionFrame`, and pushes every frame on, the same object, in the same order and direction. It changes nothing else on a frame.
2. **`voice_runtime/pipeline.py`.** Append one `CallerTextNormalizer()` directly after `stt`, for every provider and every profile.
3. **Typed text.** Apply `caller_text` where a typed user message enters the runtime: the Studio test chat (`backend/routers/testing.py`) and the WhatsApp chat. One place per channel, at the entry, before any detector reads the message. Name the places in the report. If a channel has no single entry, leave it and say so.
4. **`voice_runtime/brain.py`, `_finish_workflow_close`.** When `self._dnc` is set, the disposition that is stored and recorded in `call_completed_by_workflow` is `do_not_call`. `mark_closed` and everything else stay. Correct nothing else there.
5. **Tests.** Made-up phrases only.
   - **New file `tests/unit/test_transcript_text.py`.**
     - Each of U+0958 to U+095F and one such letter of Bengali: the one-code-point spelling in, the two-code-point spelling out. NFC text, ASCII, empty and None: unchanged, the same object.
     - The processor: an interim and a final are rewritten; any other frame passes as the same object; the order of a mixed sequence holds; a frame with no text passes.
     - A hang-up request and a do-not-call request, each in both spellings, are recognised after `caller_text`, and the one-code-point spelling is not recognised without it (this pins the reason for the step).
   - **Assembly.** For each speech-to-text provider the pipeline builds (`tests/unit/test_voice_pipeline_stt_config.py` shows how): the normaliser is the processor directly after the service.
   - **Through the pipeline.** A final with a hang-up request in the one-code-point spelling begins the hang-up close (`closing_started` with `close=hangup`) and the decision model is not asked.
   - **The flow's do-not-call closing** (the helpers of `tests/unit/test_workflow_closing.py` and the existing tests of that closing):
     - After the goodbye has played: the recorder's disposition is `do_not_call`, the completion record carries it, and the call state has `last_disposition`.
     - The same when the caller asks a question during that goodbye and the flow answers and closes again.
     - A flow close with no do-not-call request stores the policy's disposition, as today.
6. **Existing tests and goldens.** None should change. The eight `--check` runs pass unchanged. If one changes, set the row to BLOCKED and name it.

**Not in this step.**
- A decision that asks for `end_call` on a bot without the `endCall` opt-in: the reply says goodbye and the call stays open (12 decisions in 8 of 855 DEMO calls since 2026-11-25). That is the opt-in's documented behaviour and the owner's decision.
- A caller who hangs up during a flow's goodbye: the call is stored with `workflow_closing_cancelled` (`shutdown`) and no completion record. Nothing else is lost.

**Run and report.**
- The new test file and every file you touched.
- `tests/unit/*pipeline*.py`, `tests/unit/test_workflow_closing*.py`, `tests/unit/test_closing_lifecycle.py`, and every file from `grep -rlE --include="test_*.py" "do_not_call|detect_hangup" tests/unit`.
- `tests/golden` with pytest and the eight `--check` runs, `tests/unit/test_core_ratchet.py`, `tests/unit/test_core_purity.py`.
- `tests/integration`, against the known list.
- Report: the places of item 3, the free lines of `brain.py` after the change, and anything that was not as this text says.

### Step L19: text

**Purpose.** Two defects of L17 showed in the owner's DEMO test calls of 2026-12-15 (DEMO at `b280885`, L17 and L18 live). The recordings confirm both: each channel was cut into speech segments and transcribed again.

**A. The caller's own start cancels the close it asked for.**
- **What the caller heard.** In four Haier calls the caller asked to hang up while the bot was speaking. The bot stopped, then stayed silent for 6.8 to 7.2 s, and only then said the goodbye.
- **The events,** in stored order (one of the four calls, seconds from the call start):

| Time | Event |
| --- | --- |
| 20.260 | `barge_in_confirmed` (reason: transcript) |
| 20.262 | `closing_started` (hangup) |
| 20.274 | `closing_cancelled` (caller_interruption) |
| 20.274 | `barge_in` |
| 20.287 | `barge_in_duplicate_suppressed` (InterruptionFrame) |
| 20.303 | `tts_generation_interrupted` |
| 26.829 | `closing_retained` (silence), then the goodbye |

- **Cause.** `UserTurnProcessor.process_frame` in pipecat pushes every frame before its controller runs (`user_turn_processor.py`: `await self.push_frame(frame, direction)`, then `await self._user_turn_controller.process_frame(frame)`). When a final confirms a start, the brain receives the final first, then `UserStartedSpeakingFrame`, then `InterruptionFrame`.
  - The hang-up fast path in `_settle_transcription` begins the close on the final.
  - The two start frames then cancel it: the first line of `_on_user_started_speaking` calls `_cancel_workflow_close("caller_interruption")`. The barge-in's `_cancel_generation("barge_in")` would cancel it a second time.
  - The interruption clears the goodbye that was already queued.
- **When the start came first,** the close began after it and worked: a barge-in confirmed by sustained speech, and a call where the brain was busy so the start overtook the final.
- **Not seen on DEMO yet, same cause:** a request during a reply in preparation. The start strategy holds starts then too, and `begin` awaits the filler clear. A start that arrives during that await cancels the close, and `begin` returns without a goodbye.
- **On DEMO since L17 went live:** 35 closes, 4 cancelled within 100 ms of their start, all four of this kind.

**B. A goodbye heard in full is said again.**
- **What the caller heard.** In one Jio call the goodbye played in full (15.90 to 18.38 s in the recording). The caller's "ok bye" began at that moment, and the bot said the whole goodbye again (19.86 to 22.76 s).
- **The events:** `bot_audio_end` 18.501, `barge_in_confirmed` 18.502, `closing_cancelled` 18.503, `closing_retained` (reaction) 19.370.
- **Cause.** `closing_lifecycle.cancelled` sets `cut_seconds = 0.0` whenever the bot is not speaking, which `retain` reads as "nothing played".
- **On DEMO since L17 went live:** 4 of the 35 closes were cancelled within 250 ms after the bot audio ended.

**Facts checked** (three prototypes outside the repository; scratch tests with made-up phrases).
- **Reproduced.** A scratch test reproduces A: a request final during bot audio, then `UserStartedSpeakingFrame` and `InterruptionFrame`. It records `closing_started` then `closing_cancelled`, and the goodbye text is pushed before the two start frames. A second scratch test reproduces B: the goodbye is spoken twice.
- **Rejected design 1: hold the whole begin until the start has passed.** It fixes the calls, but while the request waits the replaced turn keeps working. In the dialog goldens `hangup_during_*` its decision, tool call and reply ran again; L17 had removed exactly that.
- **Kept design** (prototype 3, the rule of "Do"): the close begins at the final as today. While its own start has not passed, no caller start can cancel it. Only the reply clear and the goodbye wait.
  - With it all six scratch tests pass:
    - the two reproductions;
    - a goodbye whose audio never started is said once more;
    - a request with no start gets its goodbye at the bound;
    - the start arriving during a slow filler clear neither cancels nor delays the goodbye beyond the clear;
    - the start already in before the final, as today.
  - Of the existing suites only cases that send a request final during bot audio without its start frames change:
    - `tests/unit/test_closing_lifecycle.py::test_duplicate_and_superseding_requests`;
    - `tests/unit/test_brain_turn_taking.py::TestSegmentsHeldDuringBotAudio::test_hangup_during_bot_audio_is_still_immediate`;
    - `tests/unit/test_brain_turn_taking.py::TestHangup::test_hangup_cancels_in_flight_reply`;
    - `tests/unit/test_held_segment_guard.py::TestHeldMultiword::test_hangup_phrase_during_bot_audio_is_still_immediate`;
    - the golden `hangup_during_bot_audio` (assembly).
  - The three dialog goldens `hangup_during_*` do not change: their 800 ms filler clear ends after the bound. With the whole suites prototype 3 changes exactly these: `tests/golden` 2,684 passed and the one case above; `tests/unit` 9,364 passed and 5 failed (the four tests above, and the ratchet, from the prototype's hook in `process_frame`); timing 194 passed.
- **Size limits.** `brain.py` has 119 free lines. Its method count is at its limit (267), and so is `process_frame` (79 lines). The prototype's hook in `process_frame` broke the ratchet, so put it elsewhere.

**Do.**
1. **The close waits for the request's own start** (`voice_runtime/closing_lifecycle.py`; in `brain.py` only calls into the module).
   - **When.** The hang-up or do-not-call fast path in `_settle_transcription` reads a request in a final, no start has reached the brain for this speech (`_speech_start_open` is False), and the start strategy is holding starts: the bot's reply is audible, or a reply is in preparation (`turn_recovery.reply_in_preparation`). Compute this before `begin` cancels anything. No other caller of `begin` waits.
   - **From the first line of `begin`** until that start has passed, `_cancel_workflow_close` ignores the reasons `caller_interruption` and `barge_in`. Every other reason works as today.
   - **`begin` runs as today** up to the reply clear: the reservation, the records, the do-not-call disposition, every cancellation and the filler clear. There it continues at once if the start has already passed. Otherwise it leaves a continuation and returns; it does not block the frame path.
   - **The start has passed** at the first of:
     - the `InterruptionFrame` of that start, after `_on_user_started_speaking` has handled it and pushed it on;
     - 300 ms after the final.
   - **The continuation** checks that the reservation is still the same. Then it does what `begin` does today from the reply clear on: the `InterruptionFrame`, the criticality, the reply tracking and the goodbye with its fence.
   - **A caller start after that point** cancels the close as today (L17's reading of the turn).
   - **A second request while one waits** (a hang-up waiting, then do not call) follows `begin`'s rule for a superseding request. The wait goes on for the new close.
   - **Teardown.** The bound is cancelled, the continuation dropped and the close settled as L17 does. No test file may log more "Task was destroyed but it is pending" than it does on the unchanged tree (today, run alone, `tests/unit/test_brain_turn_taking.py` logs 3 and the closing files none).
2. **What the caller's start leaves of a goodbye** (`closing_lifecycle.cancelled`):
   - audio of the goodbye started and stopped before this start: `cut_seconds = None`;
   - audio still playing: `_reply_played_seconds()`, as today;
   - no audio of the goodbye yet: 0.
   - `retain` stays as it is.
3. **Record.** When a goodbye waited, one event `closing_goodbye_waited`, with `ms` (from the final to the goodbye) and `by` (`start` or `bound`).
4. **Tests** in `tests/unit/test_closing_lifecycle.py` (made-up phrases, the helpers there):
   - **Pipecat's order** while the reply is audible, for hang-up and for do not call: final, `UserStartedSpeakingFrame`, `InterruptionFrame`. Check:
     - no `closing_cancelled`;
     - the goodbye text comes after the caller's `InterruptionFrame` in `brain._pushed`;
     - one goodbye;
     - after the fence and the grace, one `EndWorkerFrame` with today's reason;
     - the do-not-call disposition and call state kept.
   - **The same while a reply is in preparation:** the replaced turn's generation is cancelled at the final.
   - **The start during a slow filler clear** (patch the clear to take longer than the start): no cancel; the goodbye right after the clear, not at the bound.
   - **The start already in** (start frames before the final): the goodbye at once, as today; no `closing_goodbye_waited`.
   - **No start:** the goodbye at the bound. Use a patched bound or a fake clock; do not sleep in a race test.
   - **A new caller start after the own start passed and before the goodbye:** the close is cancelled and the turn is read as L17 reads it.
   - **A hang-up waiting, then a do-not-call final:** the do-not-call close wins, with one goodbye after the start.
   - **Teardown during the wait:** no `EndWorkerFrame`, the request's records kept, no pending task.
   - **B:**
     - the goodbye played and stopped, then a start and a reaction: one goodbye, retained;
     - cut early while playing: said once more;
     - no audio before the start, then a reaction: said once more;
     - played, then a turn that reopens: no replay, reopened.
5. **Existing tests and goldens.**
   - **The four unit tests named above:** give each pipecat's order (the start frames right after the final) so it keeps its meaning. Where a test is about the bound itself, use the bound.
   - **The golden `hangup_during_bot_audio`:** add the caller's start right after the request final, in pipecat's order. Add a second case without a start for the bound. Re-record both, and show in the report that the goodbye follows the start (or the bound) and nothing else in the trace moved.
   - **Any other change:** set the row to BLOCKED and name it.

**Run and report.**
- `tests/unit/test_closing_lifecycle.py`, `tests/unit/test_workflow_closing*.py`, `tests/unit/test_brain_telephony_control.py`, `tests/unit/test_brain_turn_taking.py`, `tests/unit/test_held_segment_guard.py`, `tests/unit/test_transcript_text.py`.
- The whole of `tests/unit` (both markers), `tests/golden` with pytest and the eight `--check` runs, `tests/integration` against the known list.
- Report: the changed tests, the "Task was destroyed but it is pending" counts of the files you touched, before and after, the free lines of `brain.py` and the size of `process_frame` after the change, and anything that was not as this text says.

### Step L20: text

**Purpose.** On 2026-12-15 two Jio test calls ended as do-not-call when the caller had only refused to pay. The bot said the number would go on the do-not-call list, and the conversation was stored with the do-not-call disposition. The recordings confirm the words: a refusal to pay, with "never" in it, and no request to stop calling.

**Cause.** The first Hindi pattern of `dnc_patterns` in `shared/orchestration/lang/hi.py` reads an adverb (dobara, phir, aage, kabhi), an optional call word, a negation and any form of "kar". It accepts:
- first-person statements and apologies ("I will never do it", "I won't do it again, my mistake");
- statements with an auxiliary ("…call na karna pade").

The careful family below it (`_DNC_EXTRA`) was built for the same category: it needs the object, reads "mat" as a prohibition, accepts after "nahi" only an unmistakable imperative, and guards against an auxiliary or a condition. The old pattern was never brought in line with it. It also misses a polite prohibition with no object ("दोबारा मत कीजिए").

**Measured.**

| Set | Today | Candidate below |
| --- | ---: | ---: |
| 21 made-up statements, refusals and apologies (none is a request) | 15 accepted | 0 |
| 20 made-up requests to stop calling | 1 missed | 0 |
| DEMO caller turns since 2026-11-15, read-only (8,328) | 13 accepted | 10 accepted |

The three DEMO turns the candidate drops are all wrong today:
- the two Jio refusals of 2026-12-15;
- a Wordline turn of 2026-11-30 where the caller said they themselves did not want to call again, also stored as do-not-call.

The candidate adds no turn.

**Facts checked** (prototype outside the repository):
- The candidate placed in the language pack passes `tests/unit/test_answer_word_categories.py`, `tests/unit/test_platform_commands.py` and `tests/golden` unchanged (3,045). The golden router corpus does not change.
- The English pack's patterns all need a contact word: no defect of this shape. Tamil and Malayalam declare no do-not-call patterns.
- After L18 the caller's text is NFC. `_DNC_OBJ` already covers both spellings of "फ़ोन".

**Do.**
1. **`shared/orchestration/lang/hi.py`.**
   - Add `_DNC_AGAIN`, next to the other `_DNC_*` pieces. It covers dobara, dubara, doobara, phir (se), fir (se), firse, aage (se) and kabhi (bhi), and the same words in Devanagari.
   - Replace the first pattern of `dnc_patterns` with two patterns built only from the existing pieces:
     - `_DNC_AGAIN`, an optional "se", `_DNC_OBJ`, then one of `_DNC_FORBID`, `_DNC_FORBID_WEAK`, or `_DNC_NAHI` followed by the infinitive (karna, करना). Guard it with `(?!{_W})`, `_DNC_NOT_AUX` and `_DNC_NOT_CONDITION`.
     - `_DNC_AGAIN`, then `_DNC_FORBID` or `_DNC_FORBID_WEAK` with no object, with the same guards.
   - Keep the second pattern of `dnc_patterns` and everything else as it is.
   - Comment each pattern with one example it accepts.
2. **Tests,** in a new file `tests/unit/test_do_not_call_statements.py`, with made-up phrases of your own in Hindi, Hinglish and Devanagari:
   - First-person refusals and apologies with dobara, phir se, aage se and kabhi are not requests.
   - An auxiliary ("pade", "hai", "tha") or a condition ("to") after the verb is not a request.
   - Third-person "करे" is not a request.
   - Requests are recognised: with an object and mat, nahi or na; with no object and mat; the polite forms (kijiye, karein, kariye).
   - **Through the brain:** a refusal of the "never" kind during a call reaches normal handling: no close, no `call_control`, no disposition. A request ends the call as today.
3. **Existing tests and goldens.** None should change. If one does, set the row to BLOCKED and name it.

**Run and report.**
- The new file, `tests/unit/test_answer_word_categories.py`, `tests/unit/test_platform_commands.py`, and every file from `grep -rlE --include="test_*.py" "do_not_call|detect_do_not_call|dnc" tests/unit`.
- `tests/golden` with pytest and the eight `--check` runs, `tests/unit/test_core_ratchet.py`, `tests/unit/test_core_purity.py`.
- The whole of `tests/unit` (both markers).

### Step 6a: split, revised (Claude, 2026-12-14)

**Owner decision, 2026-12-14: "complete 6a".** The pause of 2026-12-07 is lifted. Two earlier owner decisions stay in force: enforcement is admitted for no real call (decision after Step 5e), and rule S is the amended one. Production is not touched; work is on LOCAL, and DEMO only on the owner's word.

**Why the old split cannot go on as written.**
- The 6a3 note showed that checks placed inside the brain cost 86 lines against 72, and that a refusal after an await in the dispatch path can lose a caller's words.
- Since then Steps L1 to L16 used the room. `voice_runtime/brain.py` has 11,763 lines against a ceiling of 11,772: nine lines are free.
- The ceiling stays. A larger ceiling was the owner's option (b) and was not chosen.

**The route.** Option (a) of the 6a3 review, in the smallest form: the enforce path lives outside the brain file, and nothing can refuse where a refusal loses input. Step 6a4 turns this into a checked design. The old items 6a4 to 6a8 are replaced by:

- **6a4:** the enforce design note (documentation only, text below).
- **6a5 onward:** code, in the order the reviewed note fixes. Each sub-step is reachable only from a test-only builder, and its text is written after the review of the one before it.

### Step 6a4: text

**Purpose.** A design for enforcement in the mode `local_legacy_sarvam` that fits the code as it is today. It replaces the direct-hook layout of `docs/TURN_OWNERSHIP_PORT_6A.md`, which stays as a record. Documentation only.

**Base.** The handover commit. `voice_runtime/brain.py`: 11,763 lines, 267 methods, `_handle_turn` 776, `process_frame` 79.

**Do.** Write `docs/TURN_OWNERSHIP_ENFORCE_6A.md` and link it from row 6a4 of the §6 board. Its first line names the commit it was written against. The six decisions below are the reviewer's. Check each against the code. Where one does not hold, say so at that place and give the nearest design that does.

1. **The brain file is not edited.** The enforce brain is a subclass of `ConversationBrain` in a new module. Only the enforce builder constructs it. Legacy and shadow construct `ConversationBrain` as today, so they are unchanged by construction and need no null-port branch.
2. **A refusal sits only at the entry of a method,** before its first await and its first change of state. In the subclass that is an override which returns, or calls `super()`. No body of a brain method is copied. For a site of the 6a3 table that an entry check cannot cover, choose one of these and give the reason:
   - a fence at an output primitive (decision 4);
   - no check, because the legacy handling already gives the right result;
   - a named extraction in the brain file, with its exact line cost, inside the nine free lines.
3. **Dispatch has one check, at the entry of `_consume_pending_turn`.** After it the legacy body runs whole. The segments in the buffer at the join belong to this dispatch, as they do in legacy, which merges them. No refusal after an await. Take the counterexample of the 6a3 note (finalizer A blocked in the monitor cancellation, the caller resumes, a final for B arrives, A is released) and show what happens under this rule: which words are dispatched, how often, and in which order.
4. **Stale work is stopped where it leaves the brain.** Every output of the brain goes through `self.push_frame` (43 call sites at the base; confirm). The subclass overrides it. A task carries the ticket it was created under (a context variable set where the task is created; say exactly where). For a revoked ticket, list the frame types the fence drops and the ones that always pass (lifecycle, control and terminal frames, input forwarded downstream). Say the same for the writes that are not frames: the history record, the client text notification, the reply marker. Name the method each goes through, or say that none exists.
5. **The decision owner sits before the brain.** Plan §3.1 puts it at the seam after STT, in place of the effectful `UserTurnProcessor`. For this mode, name:
   - the object the enforce builder constructs, and the legacy object it replaces in `build_voice_pipeline`;
   - what it reuses from `voice_runtime/turn_decisions.py` and `turn_shadow.py`, and how the legacy outcome L is computed at the original event time without the queue the shadow observer uses;
   - how a ticket reaches the brain across the SDK queue between the seam and the brain.
6. **Reach.** A test-only builder. `resolve_admission_settings` keeps refusing `enforce` with `policy_not_available`. No setting, environment variable or tenant field opens it. Say how the Step 5d harness (`replay` → `play` → `build_voice_pipeline`) reaches the enforce builder.

**Sections of the note.**
1. **Ticket and port.** The fields, who issues a ticket, who revokes it, and the few calls the subclass makes. Keep it as small as the six decisions need.
2. **Site table.** One row for each of the 52 anchors of the 6a3 table, at its line in the base: entry override, output fence, no check, or extraction; the path on refusal; the test that pins the legacy behavior; the new test.
3. **What a caller would meet.** Every difference between enforce and legacy on a call with no veto evidence, which is every real call today: rule S, the §3.5 deadline, the recovery choice of §3.4, and anything else. One line each, with the code that decides it. "None" is an acceptable entry when it is true.
4. **Media side.** Which fences exist today for the FreeSWITCH fork path and the browser path (single clear, stale audio after serialization, filler and duck tails), which are missing, and which sub-step would add each.
5. **Tests.** The race tests by name and what each asserts, with the dispatch counterexample first. The parity checks for legacy and shadow.
6. **Sub-steps.** A proposed order for 6a5 onward. For each: the files, the size, and what the test-only builder can show when it is done.
7. **What does not hold.** Every place where a decision above fails against the code, and every open point of 6a3 §5 with its fate under this design: solved, no longer arises, or still open.

**Rules.**
- Check every quoted anchor against the base, with a verifier in the note as in 6a3.
- A scratch prototype outside the repository is allowed, to check a claim (the subclass, the output fence, the counterexample). Report what it showed. Nothing of it is committed.
- No change to code, tests, or other documents, apart from the link in row 6a4.
- No caller words.
- Keep the note short: plain sentences, short table cells.
- If decisions 1 to 4 cannot hold for a site and none of the three alternatives of decision 2 works, report BLOCKED with that site.

### Step 6a5: text

**Purpose.** The enforce shell: the ticket and the port, the enforce brain with its output fence, the enforce turn processor, and a test-only builder. No decision changes in this step: the shell decides what legacy decides. What is new is ownership: a reply that was retired cannot write or speak any more.

**Base.** The handover commit. The design is `docs/TURN_OWNERSHIP_ENFORCE_6A.md` as amended by "Step 6a4: review".

**Do.**
1. **One new runtime file, `voice_runtime/turn_enforce.py`.** No other file under `voice_runtime/`, `shared/` or `backend/` changes.
   - **Ticket and port** as note §1, as small as this step needs. One port per call.
   - **`EnforceConversationBrain(ConversationBrain)`.**
     - It takes the port and keeps the current ticket in a context variable.
     - `_consume_pending_turn`: one check at entry, before anything else. On allow, bind a new reply ticket around the whole call of the base method, so the reply task and its callbacks inherit it. No other check in the dispatch path.
     - `push_frame`: when the producer's ticket is revoked and the frame is one of the reply-output types of note §1 "Egress", raise `asyncio.CancelledError` before the push. After the push returns, check again and raise if the ticket was revoked meanwhile. A frame pushed with no ticket, and every always-pass type, goes through untouched.
     - `_say`, `_record_bot_text` and `_push_reply_marker`: the same rule at entry.
     - A reply retired by the fence leaves the record legacy leaves for a reply it cancels: one `generation_cancelled` event with the original reason, once the brain handles the start.
   - **`EnforceUserTurnProcessor(UserTurnProcessor)`.** The SDK behavior is unchanged. When a user turn start is accepted it revokes the ticket of the reply in flight, synchronously and before the SDK broadcasts. It issues what the brain needs to accept the next dispatch.
2. **A test-only builder under `tests/`.** For the length of a test it replaces the names `ConversationBrain` and `UserTurnProcessor` in `voice_runtime.pipeline` with the two enforce classes, gives each construction a fresh port, calls the real `build_voice_pipeline`, and restores the names. `build_voice_pipeline` and `resolve_admission_settings` do not change.
3. **Tests, in `tests/unit/test_turn_enforce.py`,** all with made-up content:
   - **Parity with a port that never revokes.** Every clip of the Step 5d harness, enforce shell against legacy at the same admitted policy: the same ordered frames, recorder events and tool calls.
   - **With the real port, on the same clips:** list every difference from legacy. Each one must be an output of a retired reply that no longer leaves the brain. Anything else is a defect.
   - **The fence.** Generated reply, provider failure with the authored fallback, fixed reply, grounded rewrite, and a reply blocked by an output guardrail; revoked at the stream start, the first text, the end frame and the client text. After the revocation: no frame of that reply leaves, the task ends cancelled, and a generated reply writes no history, last reply or bot turn. A fixed reply keeps the record it made before delivery, as in legacy. The next dispatch works.
   - **Dispatch.** Test 1 of note §5, both interleavings.
   - **Frames with no ticket** (forwarded input, lifecycle, terminal) pass while a reply ticket is revoked.
   - **Two calls.** Revoking in one never touches the other, also with equal local numbers.
   - **After the fence.** A reply retired by the fence, then the start handled by the brain: the silence timer, the open-turn markers and the recorder events equal legacy's for the same input.
   - **Reach.** Without the builder, `build_voice_pipeline` constructs the base classes. No module under `voice_runtime/`, `shared/` or `backend/` imports `turn_enforce`. `resolve_admission_settings` still answers `policy_not_available` for `enforce`.
4. **Checks.** The core ratchet and import-boundary tests, the eight golden `--check` runs, and the existing tests of the files the new classes extend.

**Rules.**
- Do not edit an existing runtime file or an existing test. If the Step 5d harness needs a parameter to accept the builder, name that one change in the report.
- Do not copy the body of a base method into a subclass.
- If the SDK processor cannot revoke before its broadcast from a subclass, or a clip differs under the never-revoking port, report BLOCKED with the evidence.
- Name `tests/integration` in the report if any timing of a turn could change. It should not: no runtime path constructs the new classes.

**What the owner can test after 6a5.** Nothing by voice. No call can reach the new classes.

### Step 0: report (Codex)

Local baseline `880cd75e` on `turn-ownership-audio-quality`.

| Logical change | Files | Evidence |
| --- | --- | --- |
| Media factory contract | `tests/unit/test_media_serializer_factory.py` (new) | Real factory calls cover valid Exotel/Vaani starts, both FreeSWITCH transports, and missing stream identifiers on all five providers that require one. Three strict expected failures assert the SDK delegate and media-only settings. Telnyx uses PCMA to distinguish an explicitly supplied encoding from the PCMU default in both directions. |
| Sarvam admission contract | `tests/unit/test_sarvam_native_vad_admission.py` (new) | The direct native service rejects the final with `no_vad_speech` when no local VAD frame arrived. The strict expected failure inspects a real assembled pipeline with offline transport endpoints and mock LLM/TTS. It specifies manual endpointing, a local VAD processor, non-external user-turn strategies, and exactly one requested/effective fallback event. |
| Step tracking | This plan | Section 6 board row and this report. All changes are unstaged and uncommitted. |

| Command | Result |
| --- | --- |
| `env/bin/python -m pytest tests/unit/test_media_serializer_factory.py tests/unit/test_sarvam_native_vad_admission.py -q -rx --xfail-tb --tb=short` | 10 passed, 4 strict xfailed, 1 deprecation warning. The traceback check caught an incomplete recorder stub in the initial draft. The final fixture uses an in-memory session recorder and reaches the endpointing assertion. |
| `env/bin/python -m pytest tests/unit/test_core_ratchet.py tests/unit/test_sarvam_realtime_stt.py tests/unit/test_providers_and_audio.py -q` | 86 passed, 4 deprecation warnings. |
| `env/bin/python -m tests.golden.brain.record --check` | Byte-identical for 300 understanding cases and 15 companion identity re-ask cases. |
| `env/bin/python -m tests.golden.assembly.record --check` | Byte-identical for 200 cases, 995,483 bytes. |
| `env/bin/python -m tests.golden.reply.record --check` | Byte-identical for 134 cases, 1,168,110 bytes. |
| `env/bin/python -m tests.golden.dialog.record --check` | Byte-identical for 232 cases, 7,607,579 bytes. |

The four expected-failure tracebacks reached the intended defects. Twilio requires `account_sid, auth_token` and Plivo requires `auth_id, auth_token` with SDK auto-hangup enabled. Telnyx lacks the constructor argument `inbound_encoding`. Sarvam admission returned `vad` where the new pipeline contract expects `manual`.

| Golden recording | SHA-256 from `sha256sum` |
| --- | --- |
| `tests/golden/brain/understanding.json` | `912152a250a4acd8a455303601b17525de8016764809d1c0f5fe9ae9a376d62e` |
| `tests/golden/assembly/assembly.jsonl` | `d2117b773dd4bc5d3d1e9d94e8c52ebafe031c764436c28682cd71c63bd58c89` |
| `tests/golden/reply/reply.jsonl` | `cb9a801e34d08215ccf0ed0b62e2d46f0e108b424f2091cf14e5c722c6622e0b` |
| `tests/golden/dialog/dialog.jsonl` | `043458ae54028a29b9c23b08c9d517bc148f61d9e053ce90ac85c172645120c3` |

The brain command also checked `tests/golden/brain/reask_before_entry.json`, SHA-256 `4ddd96a3506f84a5a292895a9096be11858232d7c3ef243ff08a7c6ab1dd3dca`. No open Step 0 questions. The full two-phase check belongs to Claude's review under §11.

### Step 0: review (Claude)

**APPROVED.** Commit `53004a1d` (tests only, no runtime file changed, no existing test edited).

- I ran the two new files: 10 passed, 4 strict expected failures. With the markers switched off (`--runxfail`) each of the four fails for the defect it is meant to witness: Twilio and Plivo `ValueError: auto_hang_up is enabled but missing required parameters`, Telnyx `TypeError: missing 1 required positional argument: 'inbound_encoding'`, Sarvam admission `assert 'vad' == 'manual'`.
- Four `--check` commands byte-identical. The four SHA-256 values in the report match the files. Ratchet and the two existing suites: 86 passed. `tests/golden`: 2,674 passed.
- Accepted as written: the media tests read the SDK serializer's private `_params`. The SDK is pinned (Pipecat 1.13.0) and there is no public accessor. If an upgrade renames it, these tests fail loudly, which is the wanted outcome.
- The full two-phase check was not run for this step: it adds tests only. It runs in the review of Step 1b, on the tree with Steps 1a and 1b applied.

### Step 1a: report (Codex)

Local branch `turn-ownership-audio-quality`, based on `ecec1134`. All Step 1a changes are unstaged and uncommitted.

| Logical change | Files | Evidence |
| --- | --- | --- |
| Media-only construction and playback control | `voice_runtime/telephony.py:build_media_serializer`, `tests/unit/test_media_serializer_factory.py` | The three Step 0 construction tests now pass as ordinary tests. Each factory result retains `FillerSafeSerializer` and disables SDK auto-hangup. Telnyx uses the start message’s encoding in both directions, tested with PCMA and the PCMU default. On interruption, Twilio emits `clear` with `streamSid`, Plivo emits `clearAudio` with `streamId`, and Telnyx emits `clear`. For each serializer an End, Cancel, End sequence produces zero entries into the SDK hang-up method. |
| Termination ownership at admission | `voice_runtime/telephony.py:has_termination_owner`, `voice_runtime/app.py:_run_call`, `tests/unit/test_telephony_termination_owner.py` (new) | After the telephony policy check admits the call, its recorder gets one `telephony_termination_unowned` event naming Twilio, Plivo or Telnyx. The test inspects the real recorder and attempts a second connection for the same active session. The retry closes with 4409. The event count is one for each affected provider and zero for FreeSWITCH, Exotel and Vaani. |
| Step tracking | This plan | Section 6 board row and this report. |

| Command | Result |
| --- | --- |
| `env/bin/python -m pytest tests/unit/test_media_serializer_factory.py tests/unit/test_telephony_termination_owner.py tests/unit/test_providers_and_audio.py tests/unit/test_core_ratchet.py -q` | 81 passed, one Pipecat deprecation warning for `AudioContextTTSService`. |
| `env/bin/python -m tests.golden.brain.record --check` | Byte-identical for 300 understanding cases and 15 identity re-ask cases. |
| `env/bin/python -m tests.golden.assembly.record --check` | Byte-identical for 200 cases, 995,483 bytes. |
| `env/bin/python -m tests.golden.reply.record --check` | Byte-identical for 134 cases, 1,168,110 bytes. |
| `env/bin/python -m tests.golden.dialog.record --check` | Byte-identical for 232 cases, 7,607,579 bytes. |

The first admission-test run stalled while dispatching the two policy fixtures through the thread pool. The final test supplies both policy reads in memory at that boundary. The runtime still uses its original policy loaders.

Twilio, Plivo and Telnyx still have no PSTN leg termination owner in this build. The local tests verify serialized playback control and the disabled SDK hang-up path. Provider-side call termination remains unverified and subject to the owner decision in §8.

### Step 1a: review (Claude)

**APPROVED.** Commits `ecb1626a` (serializer construction and its tests) and `f764322a` (termination-owner event and its test).

- I ran the report's command: 81 passed. Every telephony-related test under `tests/unit` and `tests/integration` (selected by name: telephony, vaani, freeswitch, exotel, twilio, plivo, telnyx): 248 passed, 1 skipped. Four `--check` commands byte-identical.
- The diff is what the text asked for: three constructors get `InputParams(auto_hang_up=False)`, Telnyx gets both encodings, one pure function, one event in `_run_call` after the policy check admits the call. No existing test was edited apart from the removal of the three Step 0 markers, which the text orders.
- One correction, docstring only, handed over with Step 1b: `has_termination_owner` says Exotel and Vaani have a call-end owner "in this build". The code shows a host hang-up only for FreeSWITCH (`voice_runtime/app.py`, `hangup_channel_soon`). Vaani sends one `stop` on the stream and the Exotel serializer has no hang-up; both rely on the provider ending the leg. That was so before this step and is not verified here. The function's result is right for the event (only the three providers whose SDK hang-up was switched off), the wording must not claim more.
- Accepted as written: `tests/unit/test_telephony_termination_owner.py` replaces `asyncio.to_thread` for the duration of the test to feed the two policy reads from memory. It is restored by `monkeypatch`, and an unexpected third use fails the test's own assertion.
- Still open, as the plan says in §8: nothing ends the PSTN leg of a Twilio, Plivo or Telnyx call. These three stay unqualified.

### Step 1b: report (Codex)

Local branch `turn-ownership-audio-quality`, based on `f353fd42`. All Step 1b changes are unstaged and uncommitted.

| Logical change | Files | Evidence |
| --- | --- | --- |
| Sarvam realtime admission | `voice_runtime/pipeline.py` (`build_voice_pipeline`, `build_stt_service`), `tests/unit/test_sarvam_native_vad_admission.py` | For a realtime-supported Sarvam model, a native `vad` request builds the manual service with local Silero and local turn strategies. After constructing the service, admission records exactly one `stt_realtime_endpointing_fallback` with `requested="vad"`, `effective="manual"` and `reason="native_vad_not_qualified"`. The override is local to the call. The manual-request control produces zero fallback events. The Deepgram control uses `ExternalUserTurnStrategies` and produces zero fallback events even with Sarvam realtime VAD requested in process settings. Direct factory calls still read the configured endpointing by default. |
| Step 1a review correction | `voice_runtime/telephony.py:has_termination_owner` | Item 5’s exact docstring identifies the FreeSWITCH host hang-up and the reliance on provider-side termination for Exotel and Vaani. The function body is identical to the reviewed version. |
| Step tracking | This plan | Section 6 board row and this report. |

| Command | Result |
| --- | --- |
| `env/bin/python -m pytest tests/unit/test_sarvam_native_vad_admission.py -q --runxfail --tb=short` (before the runtime edit) | 1 passed, 1 failed as predicted. The pipeline built the service with `vad` where the Step 0 test required `manual`. |
| `env/bin/python -m pytest tests/unit/test_sarvam_native_vad_admission.py tests/unit/test_sarvam_realtime_stt.py tests/unit/test_sarvam_realtime_echo_guard.py tests/unit/test_deepgram_flux_stt.py tests/unit/test_voice_pipeline_stt_config.py tests/unit/test_core_ratchet.py -q` | 86 passed, 4 deprecation warnings. The former strict expected failure now passes as an ordinary test. Both direct-factory native endpointing tests pass. |
| `env/bin/python -m tests.golden.brain.record --check` | Byte-identical for 300 understanding cases and 15 identity re-ask cases. |
| `env/bin/python -m tests.golden.assembly.record --check` | Byte-identical for 200 cases, 995,483 bytes. |
| `env/bin/python -m tests.golden.reply.record --check` | Byte-identical for 134 cases, 1,168,110 bytes. |
| `env/bin/python -m tests.golden.dialog.record --check` | Byte-identical for 232 cases, 7,607,579 bytes. |

The assembled-pipeline tests use offline transport endpoints. Native Sarvam VAD remains unqualified for calls. The full two-phase run for Steps 1a and 1b belongs to Claude’s review under §11.

### Step 1b: review (Claude)

**APPROVED.** Commits `853bbfd9` (admission fallback and its tests) and `4d1fe889` (the docstring correction from the Step 1a review).

- The diff is what the text asked for: one keyword on `build_stt_service`, the `vad` request remembered instead of setting `provider_owns_turns`, `realtime_endpointing="manual"` passed for that call, one event after the service is built. `voice_runtime/sarvam_realtime_stt.py` is untouched. The two existing tests that pin `build_stt_service` with `vad` are unchanged and green.
- The fallback flag is true only when the model is served by the realtime endpoint, so the event is never recorded for a call that runs on the streaming socket.
- I ran the report's test set plus the Step 1a files: 108 passed. Four `--check` commands byte-identical.
- **Full two-phase check on the tree with Steps 0, 1a and 1b, alone on the machine:** ordinary phase 10,902 passed, 4 skipped in 9 min 8 s; timing phase 192 passed in 4 min 55 s. The total of the ordinary phase is 27 above the last run on `12862fa6` (10,851 passed, 28 skipped), which is exactly the number of tests Steps 0 to 1b added. The lower skip count is from the environment of this run (24 tests that skipped then ran and passed now), not from this change.
- Native Sarvam `vad` stays unqualified. Its repair is Step 6c.

### Step 2: report (Codex)

Local branch `turn-ownership-audio-quality`, based on `06ca6c33`. Step 2 changes are unstaged and uncommitted.

| Logical change | Files | Result |
| --- | --- | --- |
| Resolve tenant settings and retain their source | `shared/turn_detection.py`, `shared/bot_config.py` | The loader derives both the existing effective maps and the sanitized sparse profile from the same row value. The layered resolver returns sorted explicit keys for each transport, including false, zero and values equal to the default. Older JSON snapshots load with an empty source profile. |
| Capture the call’s admission settings | `shared/config.py`, `voice_runtime/channel_profiles.py` (new), `voice_runtime/recording.py`, `voice_runtime/pipeline.py` | The recorder holds an immutable snapshot with the channel profile ID, schema version, resolution basis, mode, tenant keys, both maps, allowlisted process values and a canonical SHA-256 fingerprint. The pipeline continues to use the two existing runtime resolvers. Default legacy admission emits zero policy events. Both Sarvam endpointing fields are null when the call uses another STT path. |
| Verify parity, fallbacks and isolation | `tests/unit/test_turn_admission_settings.py` (new) | 25 test cases cover the matrix below, injected channel defaults, old snapshots and bot STT fallback, frozen maps, process-local file availability, fingerprint inputs, real pipeline processor order and both fallback reasons. No existing test or golden recording was edited. |
| Step tracking | This plan | Section 6 board row and this report. |

**Exact parity coverage.** 769 input profiles were checked on both browser and telephony, for 1,538 transport comparisons and zero differences. Each comparison checked both maps against the storage resolver and both pipeline resolvers, plus the layered admission basis. The profiles comprised seven base shapes, 460 isolated field cases (46 fields × two source transports × five inputs), two manifest profiles (telephony only and both transports), and 300 sparse profiles generated with seed `20261206`. The five inputs were minimum, maximum, transport default, wrong type and above maximum. The manifest fixtures use synthetic values.

| Group | §4.2 observed manifest, 25 keys | Additional schema keys tested, 21 keys |
| --- | --- | --- |
| `turn_detection` (35) | `confidence`, `start_secs`, `stop_secs`, `min_volume`, `complete_endpoint`, `short_reply_endpoint`, `finalize_grace`, `finalize_settle`, `barge_in_vad_fallback_secs`, `user_speech_timeout`, `silence_prompt_seconds`, `silence_retry_seconds`, `barge_in_min_words`, `barge_in_duck_enabled`, `held_segment_guard_enabled`, `unheard_reply_guard_enabled`, `barge_in_commit_secs`, `barge_in_require_transcript` | `smart_turn`, `smart_turn_threshold`, `barge_in_meaningful_words`, `transcript_playout_only`, `tts_english_identifier_digits`, `silence_max_prompts`, `silence_hold_grace_seconds`, `hold_trust_decision_enabled`, `identity_reask_before_entry_enabled`, `background_speech_guard`, `background_start_protection`, `background_quiet_failopen_enabled`, `background_quiet_max_holds`, `background_speech_margin_db`, `background_bot_audio_allowance_db`, `background_baseline_min_segments`, `speaker_consistency_mode` |
| `noise_gate` (11) | `min_speech_ms`, `hangover_ms`, `min_threshold_dbfs`, `noise_margin_db`, `echo_tail_ms`, `preroll_ms`, `echo_min_speech_ms` | `enabled`, `echo_margin_db`, `echo_reference_mode`, `echo_reference_max_lag_ms` |

| Command | Result |
| --- | --- |
| `env/bin/python -m pytest tests/unit/test_turn_admission_settings.py tests/unit/test_tenant_turn_detection.py tests/unit/test_delivery_tuning.py tests/unit/test_sarvam_native_vad_admission.py tests/unit/test_identity_reask_before_entry.py tests/unit/test_opening_flow_prewarm.py tests/unit/test_core_ratchet.py -q` | 85 passed, 3 deprecation warnings. |
| `env/bin/python -m tests.golden.brain.record --check` | Byte-identical for 300 understanding cases and 15 identity re-ask cases. |
| `env/bin/python -m tests.golden.assembly.record --check` | Byte-identical for 200 cases, 995,483 bytes. |
| `env/bin/python -m tests.golden.reply.record --check` | Byte-identical for 134 cases, 1,168,110 bytes. |
| `env/bin/python -m tests.golden.dialog.record --check` | Byte-identical for 232 cases, 7,607,579 bytes. |
| `env/bin/python -m pytest tests/golden -q` | 2,674 passed, 1 deprecation warning. The first sandboxed run stalled at the workflow replays. A local socket-pair probe returned `EPERM` on send. The same offline suite completed outside that sandbox using the existing fake executor and in-memory checkpointer. |

If an unsupported selector and a map mismatch coincide, the single fallback event reports `policy_not_available`; the snapshot uses the legacy maps and keeps the explicit tenant key names. Validation used local fixtures and offline pipeline construction. The full two-phase check belongs to Claude’s review.

### Step 2: review (Claude)

**APPROVED.** Commits `1a099737` (layered resolver and the sparse profile on the bot snapshot, `shared/`) and `2a426ded` (admission record, policy selector, pipeline call, tests).

- I ran the report's test set: 85 passed. Four `--check` commands byte-identical.
- **Parity on real stored shapes (read-only query on the local development database):** all 50 `tenant_settings` rows through the real `resolve_admission_settings` on both transports, with the loader's two fields: 100 comparisons, 0 differences, basis `layered` and no fallback on every one (72 `system_default`, 12 `recommended`, 16 `custom`). The 25 distinct tenant keys stored there are exactly the test's manifest and the §4.2 list. DEMO and production shapes remain unverified (§7).
- **Legacy calls unchanged:** the pipeline keeps taking its values from `resolve_turn_detection` and `resolve_noise_gate`; under the default no new event is recorded. The rewrite of the Step 1b lines now passes `realtime_endpointing="manual"` for every realtime call instead of `None` for a manual request. That is the same value: `normalize_endpointing` returns only `manual` or `vad`, and the model expression is the one `build_stt_service` uses (line 428).
- **Snapshot rollout:** an older process that reads a new snapshot from Redis fails in `from_json` on the unknown field. Its only reader, `resolve_bot_config`, catches every exception there and loads from the database. The same holds for every field added before.
- **Recorder:** nothing in the repository copies, pickles or dumps the whole recorder, so the read-only maps on `recorder.turn_admission` are safe.
- **Full two-phase check on the tree with Step 2, alone on the machine:** ordinary phase 10,927 passed, 4 skipped in 9 min 8 s (25 more than after Step 1b: the 25 new test cases); timing phase 192 passed in 4 min 55 s.
- Accepted as written: (1) an invalid selector together with a parity mismatch gives one event, reason `policy_not_available` (the report says so); a mismatch also shows on every call of that tenant under the default, so it is not lost. (2) `" leg!acy "` is refused because it is not exactly `legacy` after trimming and lower-casing; its event then reads `requested: "legacy"` after the character filter. That follows the text and is harmless. (3) The test names the 46 schema keys; Step 8, which adds fields, updates that list as an intended edit. (4) A channel default outside the common bounds would not be clamped under `system_default`; the parity check then keeps the legacy maps with `settings_parity_mismatch`. Channel defaults come only from the schema in this build.
- **One correction, handed over with Step 3 as item 4 (separate commit):** the admission call sits on the build path of every call, so an exception in it would fail the call. The record is telemetry in this step, and telemetry must never affect a call (the repository's own rule, see `voice_runtime/latency_breakdown.py`). The guard records `admission_error` and continues as legacy. Step 4a gets the same rule for building the shadow parts.

### Step 3: report (Codex)

Local branch `turn-ownership-audio-quality`, based on `2149a1e0`. All Step 3 changes are unstaged and uncommitted.

| Logical change | Files | Evidence |
| --- | --- | --- |
| Opt-in reservation for state-changing tool calls (items 1–3) | `shared/orchestration/operation_reservations.py` (new), `shared/orchestration/tool_executor.py`, `tests/unit/test_tool_reservations.py` (new) | Two overlapping legacy dispatches sent twice. Two executors sharing the in-memory store sent once, returned one success and one pending result, and replayed the same data and mapped fields on a third call. A store failure at reserve returned `deferred` with zero sends. The default executor still has no store. |
| Step 2 admission correction (item 4, separate logical change) | `voice_runtime/pipeline.py`, `tests/unit/test_turn_admission_settings.py` (one test appended) | With the resolver forced to raise `RuntimeError`, the real pipeline built the same processor classes in the same order as the baseline. The recorder held `turn_admission = None` and exactly one `turn_policy_fallback` with `effective="legacy"`, `reason="admission_error"` and `error="RuntimeError"`. |
| Step tracking | This plan | Section 6 board row and this report. |

The reservation key scopes an explicit operation ID or the existing 24-character argument digest to tenant, session and connection. Scope components are escaped so an embedded colon cannot merge two scopes. Each reserving dispatch gets a fresh UUID owner token. A stale owner cannot release or complete a later dispatch.

| Dispatch condition | Observed outcome |
| --- | --- |
| HTTP 0, 502 or 504 with two configured retries | Each case reached the fake HTTP endpoint once through the real retry loop. The store recorded `unknown` and the next dispatch returned `pending`. A missing response also entered `unknown`. |
| HTTP 400 or a reconciled failure | The next dispatch acquired the failed operation and sent again. Reconciliation to success replayed the supplied data and mapping. |
| Cancellation or exception before send | An owned, still-reserved record was released. If the store had already marked it sent but the acknowledgement was lost, the next dispatch saw `pending`. |
| Cancellation or exception during send, or lost completion | The record stayed `sent` and blocked a second send. When completion raised after a successful response, the original caller still received its successful result. |
| Outside the reservation path | Read-only, mocked, denied and invalid calls skipped reservation. A state-changing call without a session also skipped it and completed on its third HTTP attempt after two retryable responses. |

| Command | Result |
| --- | --- |
| `env/bin/python -m pytest tests/unit/test_tool_reservations.py tests/unit/test_tool_executor.py tests/unit/test_guardrail_engine.py tests/unit/test_turn_admission_settings.py tests/unit/test_core_ratchet.py -q` | 122 passed, 3 deprecation warnings. |
| `env/bin/python -m tests.golden.brain.record --check` | Byte-identical for 300 understanding cases and 15 identity re-ask cases. |
| `env/bin/python -m tests.golden.assembly.record --check` | Byte-identical for 200 cases, 995,483 bytes. |
| `env/bin/python -m tests.golden.reply.record --check` | Byte-identical for 134 cases, 1,168,110 bytes. |
| `env/bin/python -m tests.golden.dialog.record --check` | Byte-identical for 232 cases, 7,607,579 bytes. |
| `env/bin/python -m pytest tests/golden -q` | 2,674 passed, 1 deprecation warning. |

The two pytest commands ran locally outside the filesystem sandbox after a socket-pair probe confirmed it denied the asyncio wake-up send. Reservation evidence covers the in-memory store and synthetic requests. Durable reservation, production callers and remote reconciliation remain subject to the Step 5 addendum and §8 owner decision.

**Changes after the first review.** Only unsuccessful HTTP 400–499 responses now complete as `failed`. The five refusal cases each allowed a second send. HTTP 500, 503 and both rejected HTTP 200 responses stayed `unknown`, with one send each. After shielded release, a non-cancellation exception from `reserve` or `mark_sent` is logged once and returns `deferred` with zero sends. A lost mark acknowledgement leaves the next call `pending`. All six commands in the table above were rerun. The five-file unit command passed 132 tests, `env/bin/python -m pytest tests/golden -q` passed 2,674, and all four `record --check` commands were byte-identical.

### Step 3: review (Claude), first round

**CHANGES REQUESTED.** Two corrections, both in the reserved path of `ToolExecutor` (items 1 to 3). Item 4 (the admission guard) is accepted as it is. The Step 3 text above is corrected in items 2.1, 2.4, 2.5 and test 5 so that the text and these corrections agree.

1. **Completion state (the reviewer's error in the text, not Codex's).** The text said `failed` for any response that is not a success, and the code does that. `failed` lets the next dispatch send again, so it may only mean "the server did not act". A 200 whose body fails the response schema, a status the connection's success condition does not accept, and a 500 or 503 can all follow an action the server did perform; re-sending then is the duplicate this step exists to prevent. Required: `failed` only for an HTTP status from 400 to 499 whose result is not `ok`; `unknown` for everything else that is not `ok`. Verify with the statuses listed in the corrected test 5, each through the real executor, counting sends.
2. **Store failure at `mark_sent`.** A store exception at `reserve` returns `deferred`; the same at `mark_sent` (`test_exceptions_respect_the_send_boundary`, cases `before_mark` and `lost_mark_ack`) is raised out of `execute`. The five production callers (`voice_runtime/brain.py` lines 9253, 9322 and 9392, `shared/orchestration/workflow_engine.py` line 2397, `backend/routers/testing.py` line 1345) expect a `ToolResult` and none of them catches an exception from `execute`. Required: after the shielded release, re-raise only a cancellation; log any other exception once and return the `deferred` result. Verify: `before_mark` and `lost_mark_ack` return `deferred` with zero sends; after `lost_mark_ack` the next call is `pending` with state `sent`; `during_request` still raises, as an exception from `_request` does today without a store.

**Verified and accepted.** I ran the report's command: 122 passed. `argument_digest` is byte-for-byte the old expression, so the Redis idempotency keys of the path without a store are unchanged. The extraction of `_response_result` leaves that path's results and its idempotency write as they were, and it still calls `_request` with three arguments. The reserved path starts only after the guardrail, permission, verification, argument and mock branches. Escaping the scope parts of the key and the owner fencing of the in-memory store go beyond the text and are good. The admission guard in `voice_runtime/pipeline.py` and its test match item 4.

**For the second round.** Change only what the two corrections need, update `tests/unit/test_tool_reservations.py` to match (that file is new in this step, so changing it is allowed), add a short "Changes after the first review" paragraph to your Step 3 report with the commands rerun, set the row to `READY FOR REVIEW` and stop.

### Step 3: review (Claude), second round

**APPROVED.** Commits `67b8ef00` (reservation seam, items 1 to 3) and `4071d4c4` (admission guard, item 4).

- Both corrections are made as written. An `ok` result completes as `succeeded`; only a response with a 4xx status that is not `ok` completes as `failed`; everything else that is not `ok` is `unknown`. A store exception other than a cancellation, at `reserve` or at `mark_sent`, is logged once and returns `deferred` after the shielded release; a cancellation is re-raised.
- The tests go one step beyond the text: a connection whose success condition accepts 409 or 502 completes as `succeeded` and replays as `duplicate`, so an `ok` result wins over the status class.
- I ran the report's command: 132 passed. Four `--check` commands byte-identical.
- **Full two-phase check on the tree with Step 3, alone on the machine:** ordinary phase 10,963 passed, 4 skipped in 16 min 4 s (36 more than after Step 2: the 35 reservation cases and the admission-guard test); timing phase 192 passed in 5 min 8 s.
- Still open, as §8 says: no real store and no production caller. `get_tool_executor()` builds an executor without a store, so every call in the product takes the unchanged path. Wiring a caller belongs to the Step 5 addendum.

**Step 4a text refined before hand-over (Claude).** `turn_mode_for` is now defined from the branches of `build_stt_service`; the new modules are imported at module level (`voice_runtime/gateway.py:_FIRST_CALL_MODULES` shows why); the ledger keeps VAD, user-turn and provider speech spans apart and names which one is the episode for each turn mode; broadcast pairs (`broadcast_sibling_id`) count once; the context reader names the brain attributes it reads.

### Step 4a: report (Codex)

**BLOCKED at admission on `c836dc20`.** Step 4a item 1 and test 1 require a `shadow` request to select policy `shadow` and emit one `turn_policy_admitted`. The existing Step 2 test runs the same request through the real pipeline and explicitly requires policy `legacy` and one `turn_policy_fallback` with reason `policy_not_available`. Step 4a item 7 prohibits editing that test, and the required test set includes it. [Existing assertion and input](../tests/unit/test_turn_admission_settings.py#L241-L258)

The narrow unblock is to authorize removing the `("shadow", "shadow")` case from the old invalid-selector table. Its other cases still cover rejection and sanitization; Step 4a test 1 would cover successful shadow admission. Under §11 protocol item 3, work stopped before implementation. Replay determinism has not been evaluated.

| Check | Result |
| --- | --- |
| `env/bin/python -m pytest tests/unit/test_turn_admission_settings.py -q` | Baseline on the reviewed revision: 26 passed, 3 deprecation warnings, including the conflicting shadow expectation. |
| `git diff --stat 12862fa6 -- voice_runtime/brain.py` | Empty output. |

The only changed file is this plan (board row and report). The changes are unstaged and uncommitted.

### Step 4a: unblock (Claude)

**Decision: the block is resolved by the reviewer; no owner decision is needed.** Codex was right to stop. The conflict was in the texts, not in the code: Step 2 test 5 asked for `shadow` to be refused while no shadow policy existed, and Step 4a makes `shadow` a valid policy. That test pinned a transitional state the plan itself ends in this step, not a legacy behavior, so the protocol's rule against editing existing tests does not protect it. Item 7 of the Step 4a text now allows exactly one edit: the `("shadow", "shadow")` case leaves the refusal table; `enforce`, the 60-character string and `" leg!acy "` keep covering refusal and sanitizing. Test 1 of Step 4a covers the successful shadow admission. I checked that no other test pins `shadow` as invalid (`grep` for `turn_policy` and `"shadow"` under `tests/`). The row is back to `TODO`.

### Step 4a: report (Codex)

**BLOCKED on the required TTS integration check at `0e3e382d`.** The assembled replay passes its complete comparison. Two existing router tests each expect one Sarvam WebSocket and observe two, both in the required suite and when run individually. These tests construct `StreamingTTSRouter` directly and do not call `build_voice_pipeline`. The existing `SarvamWebSocketTTSProvider` provider schedules a warm spare after opening its primary socket. The provider, router and integration test match HEAD. Common rule 9 requires a stop on an isolated failure. The review decision concerns how to validate connection reuse with the default warm spare enabled. [Router assertions](../tests/integration/test_tts_router.py#L134) · [Second assertion](../tests/integration/test_tts_router.py#L323) · [Spare connection](../shared/providers/tts/sarvam_ws.py#L239) · [Common rule 9](architecture/brain-refactor-steps.md#L131)

**Files by logical change**

| Change | Files |
| --- | --- |
| Admit and fingerprint the effective STT turn mode. Document the shadow selector and remove its single obsolete refusal case. | `voice_runtime/channel_profiles.py`, `shared/config.py`, `tests/unit/test_turn_admission_settings.py`, admission call in `voice_runtime/pipeline.py` |
| Add the frozen read-only projection and passive observer. Track source spans independently, join transcripts and interruptions, deduplicate broadcast pairs and count errors and eviction. Attach the sink only after shadow construction succeeds. | New `voice_runtime/turn_context.py`, new `voice_runtime/turn_shadow.py`, `voice_runtime/recording.py`, shadow assembly in `voice_runtime/pipeline.py` |
| Pin admission, constructor failure, context reads, observer permissions, ledger behavior and full worker replay. | New `tests/unit/test_turn_shadow.py` |
| Record the board result and verification. | This plan |

**Frame inventory.** The observer uses one type table across modes. For every path it recognizes `UserStartedSpeakingFrame`, `UserStoppedSpeakingFrame`, `InterruptionFrame`, `BotStartedSpeakingFrame`, `BotStoppedSpeakingFrame`, `TTSStoppedFrame` and its subclasses (including the application's `GreetingPlaybackFrame`), `EndFrame` and `CancelFrame`. A TTS stop records a synthesis fence. Only a bot speaking edge opens or closes an audible generation.

| STT path | Speech and transcript frames used when delivered | Episode source |
| --- | --- | --- |
| Legacy Sarvam | `VADUserStartedSpeakingFrame`, `VADUserStoppedSpeakingFrame`, `TranscriptionFrame`, application `STTFinalMissingFrame` after retry exhaustion | VAD |
| Realtime Sarvam manual | Same VAD pair, `InterimTranscriptionFrame`, `TranscriptionFrame` | VAD |
| Realtime Sarvam native VAD | `ProposedUserStartedSpeakingFrame`, `ProposedUserStoppedSpeakingFrame`, interim and final transcript frames | Provider. Step 1b still admits a native request as manual. The native join is exercised only with synthetic observations. |
| Deepgram Flux | Actual user speaking edges, interim and final transcripts, SDK proposed stop | User turn |
| Segmented STT | Local VAD pair and segment `TranscriptionFrame` | VAD |
| Unknown / local VAD disabled | Actual user speaking edges and transcripts if delivered | User turn |

The named SDK frame classes in §3.1 exist in Pipecat 1.13.0. `STTFinalMissingFrame` exists in `voice_runtime/stt_recovery.py`, outside the SDK. Flux eager/resumed notifications are application frames in `voice_runtime/frames.py`. Raw input audio, Flux speculation and delivery-marker analysis belong to later step texts. The sink keeps 4,000 records per call. Its ledger retains seen turn-frame IDs for the call lifetime.

**Replay evidence.** The real worker and mock LLM/TTS run on the golden suite's virtual loop. The transport captures each received frame's direction, concrete type and complete instance payload, including audio bytes. It signals playback from the captured greeting and reply audio. The second caller onset and correction occur during reply playback. Both policies receive the same clock, UUID sequence, SDK ID seed at media start and naturalness seed. The initial development run exposed a differing greeting timestamp inside an output message. Feeding the same virtual wall clock to the turn-record timestamp factory resolved it. The comparison includes that timestamp. All ordered output frames and recorder payloads match, excluding only top-level recorder `at` and `turn_policy_admitted`. Shadow records a final and an accepted interruption joined to the second audible generation. This is simulated transport playback.

| Command | Result |
| --- | --- |
| `env/bin/python -m pytest tests/unit/test_turn_shadow.py tests/unit/test_turn_admission_settings.py tests/unit/test_sarvam_native_vad_admission.py tests/unit/test_identity_reask_before_entry.py tests/unit/test_opening_flow_prewarm.py tests/integration/test_tts_router.py tests/unit/test_core_ratchet.py -q` | 70 passed, 2 failed. All 22 new tests, including the replay, passed. Both failures are the connection-count assertions above. |
| `env/bin/python -m pytest tests/integration/test_tts_router.py::TestStreamingRouter::test_turn_streams_audio_in_order_and_stops -q --tb=short` | Isolated failure at line 134. The mock server received both sentences in order and counted two connections. |
| `env/bin/python -m pytest tests/integration/test_tts_router.py::TestStreamingRouter::test_per_language_provider_switch_reuses_connections -q --tb=short` | Isolated failure at line 323. The expected language turns reached the mock servers and Sarvam counted two connections. |
| `env/bin/python -m pytest tests/golden -q` | 2,674 passed. The initial sandbox run stalled at 45% and was interrupted. The local rerun completed. |
| `env/bin/python -m tests.golden.brain.record --check` | Default and `TURN_POLICY=shadow` both byte-identical, 300 understanding and 15 identity cases. |
| `env/bin/python -m tests.golden.assembly.record --check` | Both selectors byte-identical, 200 cases, 995,483 bytes. |
| `env/bin/python -m tests.golden.reply.record --check` | Both selectors byte-identical, 134 cases, 1,168,110 bytes. |
| `env/bin/python -m tests.golden.dialog.record --check` | Both selectors byte-identical, 232 cases, 7,607,579 bytes. |
| `git diff --stat 12862fa6 -- voice_runtime/brain.py` | Empty output. |

The Step 4a implementation and report are local, unstaged and uncommitted on `turn-ownership-audio-quality`.

**Changes after the first review.** Restored `observers=[TurnLatencyBreakdownObserver(recorder)] + shadow_observers` in `build_voice_pipeline`. The breakdown observer is first in every mode. The shadow observer follows only when shadow construction succeeds. `env/bin/python -m pytest tests/unit/test_pipecat_112_followups.py tests/unit/test_turn_shadow.py tests/unit/test_opening_flow_prewarm.py tests/unit/test_core_ratchet.py -q` passed all 40 tests, including the source assertion and assembled replay, with three dependency deprecation warnings.

### Step 4a: review (Claude), first round

**CHANGES REQUESTED, one correction.** The block on the two router integration tests is resolved by the reviewer: they fail the same way (`assert 2 == 1`) on a clean copy of the branch base `12862fa6`, they never call `build_voice_pipeline`, and the warm spare socket that causes the second connection came with `bbdd85be` (2026-10-23) while the test file was last changed on 2026-10-13. That is a pre-existing finding for the owner and does not hold this step.

**The correction.** The full two-phase check on the tree with Step 4a passed the timing phase (192) and failed one ordinary test: `tests/unit/test_pipecat_112_followups.py::TestRunnerUsage::test_pipeline_attaches_the_breakdown_observer` asserts that the source of `voice_runtime/pipeline.py` contains `observers=[TurnLatencyBreakdownObserver(recorder)]`, and Step 4a replaced that with `observers=observers`. The test is an existing one and stays as it is. Required: keep that literal and add the shadow observer after it, for example `observers=[TurnLatencyBreakdownObserver(recorder)] + shadow_observers`, where `shadow_observers` is `[]` under legacy and after a shadow build error, and `[observer]` after a successful shadow build. The observer order stays as it is now (breakdown, then shadow), so `test_admission_observer_and_constructor_failure` passes unchanged. Verify: that test file, `tests/unit/test_turn_shadow.py`, `tests/unit/test_opening_flow_prewarm.py` and the ratchet. The text did not list this test; protocol rule 6 now names every test that reads the source of a file we change.

**Everything else is accepted** (details in the approval once the correction is in): 70 passed in the step's set besides the two pre-existing router failures; four `--check` commands byte-identical with and without `TURN_POLICY=shadow`; `brain.py` untouched; the assembled replay matches frame for frame and event for event. Integration suite on this tree: 11 failed, 1,064 passed, 26 skipped. Ten of the eleven fail the same way on the clean branch base (two in `test_tts_router.py`, five in `test_orchestration_model_selection.py`, one each in `test_delivery_pause.py`, `test_production_init.py` and `test_tenant_api_token.py`). The eleventh, `test_admin_features.py::TestPasswordChange::test_successful_change_rotates_sessions`, passed once and failed once when I ran it alone twice on this tree: flaky, and in code this plan does not touch.

**For the second round.** Change only what the correction needs, add a short "Changes after the first review" paragraph to your Step 4a report with the commands rerun, set the row to `READY FOR REVIEW` and stop.

### Step 4a: review (Claude), second round

**APPROVED.** The correction of the first round is in: `voice_runtime/pipeline.py` keeps `observers=[TurnLatencyBreakdownObserver(recorder)]` and adds the shadow observer after it, and `tests/unit/test_pipecat_112_followups.py` passes unchanged. Commits `f07d2b75` (admission: `shadow` accepted, turn mode in the record, the one authorized test-case removal) and `3b3a3753` (observer, context reader, sink, tests).

- **Why the block does not hold the step.** The two failing tests in `tests/integration/test_tts_router.py` (`test_turn_streams_audio_in_order_and_stops`, `test_per_language_provider_switch_reuses_connections`) fail the same way, `assert 2 == 1`, on a clean copy of the branch base `12862fa6` and of `0e3e382d` (both run by me with `git archive`, the working tree untouched). They build `StreamingTTSRouter` directly and never call `build_voice_pipeline`. The warm spare socket that makes the second connection came with `bbdd85be` (2026-10-23, "TTS: warm spare socket after a barge-in cancel; connect at start-up"); the test file was last changed on 2026-10-13. The full two-phase check covers `tests/unit` and `tests/golden`, not `tests/integration`, which is why nobody saw it. It is a pre-existing finding for the owner, outside this plan: nothing here changes those tests or the provider. Codex was right to stop under rule 9; the failure is not caused by this step.
- **Integration suite, this tree against a clean copy of the branch base:** 11 failed, 1,064 passed, 26 skipped. Ten of the eleven fail the same way on the clean branch base (two in `test_tts_router.py`, five in `test_orchestration_model_selection.py`, one each in `test_delivery_pause.py`, `test_production_init.py` and `test_tenant_api_token.py`). The eleventh, `test_admin_features.py::TestPasswordChange::test_successful_change_rotates_sessions`, passed once and failed once when I ran it alone twice on this tree: flaky, in code this plan does not touch. All eleven are pre-existing findings for the owner.
- I ran the step's test set: 70 passed and the 2 failures above. Four `--check` commands byte-identical under the default and under `TURN_POLICY=shadow`. `git diff --stat 12862fa6 -- voice_runtime/brain.py` prints nothing.
- **Full two-phase check:** before the correction, ordinary phase 10,984 passed, 4 skipped, 1 failed (the test above) and timing phase 192 passed; after the correction, ordinary phase running on a clean copy of commit `3b3a3753` alongside Step 4b (the owner asked to continue); its result goes into the Step 4b review. The timing phase was not rerun: the correction changes only how the observer list is written, and the observers under legacy are the same objects in the same order. The targeted rerun after the correction: 75 passed (the source-pinning test included), and the four `--check` commands byte-identical under both policies.
- **Design facts confirmed in the pinned Pipecat.** `pipecat/pipeline/worker_observer.py` queues each push per observer and the observer's own task handles it, so shadow is never on the frame path; with `observe_every_push=False` only first pushes arrive. The cost on the frame path is one queue `put` per first push of every frame; Step 4e measures it.
- **Strongest evidence so far:** the assembled replay drives the production worker on the golden suite's virtual loop and compares every output frame (type and all attributes, audio bytes included) and every recorder event between legacy and shadow; they are identical, and shadow records the interruption joined to the second audible generation.
- Accepted beyond the text: `tts_stop` records (a synthesis fence; only bot speaking edges open or close a generation); a `shadow` request that meets a settings-parity mismatch falls back to legacy (conservative, and parity never failed on the stored shapes).
- **Carried into Step 4b as item 0:** joins and decisions use the push time (`Observation.timestamp`), not the time the observer task handles the frame; the 4a ledger tests feed equal values for both, so they pass unchanged.
- Noted for Step 4e, no change now: the ledger keeps every watched frame id for the call (`_seen`); only broadcast pairs repeat, so a short window would do. Measure before changing.
- Step 4b text added above (written after this review, against the code as built).

### Step 4b: report (Codex)

**READY FOR REVIEW** on `turn-ownership-audio-quality`, based on `71198f64`. Shadow now compares the observed legacy interruption with the short-word candidate for each caller episode overlapping an audible generation. In the assembled replay, both accepted the one-word `stop` during the second generation. The sink recorded one comparison, with legacy reason `contextual short final (attention)`. Every ordered output frame and payload, including audio bytes, matched legacy. The recorder comparison also matched with the Step 4a exclusions of `turn_policy_admitted` and top-level `at`.

| Logical change | Files and behavior |
| --- | --- |
| Push-clock joins and decision rules | New `voice_runtime/turn_decisions.py` and the span changes in `voice_runtime/turn_shadow.py`. The source, episode number and pipeline timestamp determine transcript joins. A secondary source can supply a span until the preferred source is first observed. The 2 s post-stop window includes its endpoint. A relevant interim opens the trial window once. A qualifying final can accept immediately. |
| Legacy evidence and per-pair comparison | `voice_runtime/turn_shadow.py` and the shadow constructor call in `voice_runtime/pipeline.py`. The observer reads new recorder events by cursor. The ledger retains the first legacy interruption push time and the first qualifying candidate time, and reports their signed difference in ms (candidate minus legacy). It emits the comparison on generation end, terminal, or the next watched push after the episode lookback expires. In the last case the recorded end is the logical expiry. Receipt time remains diagnostic. |
| Verification | New `tests/unit/test_turn_decisions.py` and the authorized addition to `tests/unit/test_turn_shadow.py`. Scripted observations vary observer lag independently of push time. The assembled test uses the existing worker replay with `stop` as its second utterance. The original replay keeps its default utterance and all its assertions. |
| Review handoff | This plan, §6 board and §11 report. |

**Decision evidence.** For all five modes, the scripted legacy interruption stayed at 15 ms. A matching veto at 15 ms gave `legacy_accept_vetoed`. At 16 ms it gave `late_veto_ignored`. The tests also cover mismatched sources, episodes and generations. Flux accepted a single classified `rukiye` on a matched provider span. With a matching echo veto it recorded `vetoed`, and without a span it recorded `none`. Local `nahi` classified as an answer joined at 1.9 s and exactly 2 s after VAD stop. At 2.1 s the episode was unknown. An acknowledgment with no directed word class yielded `agree_continue`.

The cap tests used 1,200 ms for local legacy Sarvam, 500 ms for realtime manual, 600 ms for native VAD, 400 ms for Flux and 1,200 ms for segmented STT. For each mode the final qualified one nanosecond before and exactly at the cap, then expired one nanosecond after it in the matched case. Repeating the interim left the deadline fixed. Additional cases cover multiple finals in one episode, two episodes during one reply, one episode across two replies, late frames after terminal, unknown mode and terminal event-cursor reads.

**Evidence limits.** The comparison records missing presented-readback evidence as unknown. Only the scripted tests supply a qualified veto in this step. The recorder's reason, provisional, resume and background callbacks carry neither an episode ID nor a pipeline timestamp. They describe events read alongside an overlap. The interruption frame supplies the authoritative legacy accept time. Real-device attribution, acoustic veto accuracy and observer queue-lag distributions remain unmeasured.

| Command | Result |
| --- | --- |
| `env/bin/python -m pytest tests/unit/test_turn_decisions.py tests/unit/test_turn_shadow.py tests/unit/test_turn_admission_settings.py tests/unit/test_pipecat_112_followups.py tests/unit/test_barge_in_short_finals.py tests/unit/test_confirmed_barge_in_trailing_final.py tests/unit/test_deepgram_flux_stt.py tests/unit/test_core_ratchet.py -q` | 173 passed, three dependency deprecation warnings. The rule 6 source-reader search covered the pipeline literal test and both AST checks. |
| `env/bin/python -m pytest tests/golden -q` | 2,674 passed, one dependency deprecation warning. |
| `env/bin/python -m tests.golden.brain.record --check` | Default and `TURN_POLICY=shadow` byte-identical. 300 understanding cases and 15 identity cases, SHA-256 prefixes `912152a250a4` and `4ddd96a3506f`. |
| `env/bin/python -m tests.golden.assembly.record --check` | Both selectors byte-identical. 200 cases, 995,483 bytes, SHA-256 prefix `d2117b773dd4`. |
| `env/bin/python -m tests.golden.reply.record --check` | Both selectors byte-identical. 134 cases, 1,168,110 bytes, SHA-256 prefix `cb9a801e34d0`. |
| `env/bin/python -m tests.golden.dialog.record --check` | Both selectors byte-identical. 232 cases, 7,607,579 bytes, SHA-256 prefix `043458ae5402`. |
| `git diff --stat 12862fa6 -- voice_runtime/brain.py` | Empty output. |

Local verification used Python 3.14.4, Pipecat 1.13.0 and sarvamai 0.1.35. The Step 4b changes are unstaged and uncommitted.

### Step 4b: review (Claude)

**APPROVED.** Commit `64aef15e` (comparison rules, ledger, observer event reader, tests).

- I ran the report's command: 173 passed. Four `--check` commands byte-identical under the default and under `TURN_POLICY=shadow`. `git diff --stat 12862fa6 -- voice_runtime/brain.py` prints nothing.
- **Full two-phase check on the tree with Step 4b, alone on the machine:** ordinary phase 11,032 passed, 4 skipped, 1 failed in 10 min 39 s. The failure, `tests/unit/test_classifier_prefetch.py::TestDegradation::test_provider_failure_in_the_prefetch_degrades_to_regex`, passes alone five times out of five and with its file (18 passed), passed in every earlier full run, builds a brain directly and touches no shadow code; it waits a fixed five loop iterations (`settle`) for work that can take longer under the full suite's load: flaky, outside this plan. A confirmation run of the ordinary phase on a clean copy of this commit goes alongside Step 4c; timing phase 192 passed in 4 min 55 s.
- **Step 4a confirmation run:** the ordinary phase on a clean copy of `3b3a3753` (made with `git archive`, `.env` and the untracked `storage/` folders linked) passed with 10,985 passed, 4 skipped, 0 failed: one more than before the Step 4a correction, which is the source-pinning test.
- **Decision table checked by hand against the code:** a veto available at or before the legacy accept gives `legacy_accept_vetoed`; a veto after the first accept gives `late_veto_ignored`; a veto between a legacy accept and a later candidate leaves the legacy accept standing (`late_veto_ignored`, the candidate itself `vetoed`), as §3.2 requires; a relevant interim opens the window once and a final after the cap gives `expired`; the legacy accept time is the push time of the `InterruptionFrame`.
- **Event cursor:** safe. `SessionRecorder.events` is only appended to (`voice_runtime/recording.py` line 275); nothing clears or replaces it.
- Accepted limits, stated in the report: the `barge_in_*` events carry no episode id or push time, so their reason is attributed to the overlap open when they are read; a comparison for a closed span is emitted at its logical expiry on the next watched push, or at generation close or terminal on a quiet line; the presented-readback exception stays `unknown`.
- Open for Step 4e, no change now: the ledger's `_seen` set grows for the call; the observer's queue delay can be measured from `receipt_ns` against the push time.
- Step 4c text added above, written against this code; its fixture values were checked by running the three endpointing helpers.

### Step 4c: report (Codex)

**READY FOR REVIEW** on `turn-ownership-audio-quality`, based on `d4f967fc`. At each logical caller-turn close, shadow records the observed legacy silence and the deadline implied by §3.5. In the assembled replay, each legacy output `UserStoppedSpeakingFrame` had one corresponding `end_of_thought` record. All ordered output frames and payloads, including audio bytes, matched between policies. Recorder events matched under the existing replay's exclusions for the admission event and top-level `at`.

| Logical change | Files and evidence |
| --- | --- |
| End-of-thought rules | `voice_runtime/turn_decisions.py` and additions to `tests/unit/test_turn_decisions.py`. The pure reducer uses the three existing endpointing helpers, exact choice matching and a Unicode decimal-digit check. Tests cover every ask-kind row, identifier delay precedence including zero, all three bounds on extra patience, and one millisecond either side of the cap. |
| Per-call observation and replay | `voice_runtime/turn_context.py`, `voice_runtime/turn_shadow.py`, the one constructor argument in `voice_runtime/pipeline.py`, and additions to both turn test files. The context supplies guarded ask options and identifier delay. The observer joins finals once per logical close, computes features, and discards the text. Both the observation and stored transcript context omit option strings. The ledger uses pipeline push times and the admitted base pause in milliseconds. |
| Review handoff | This plan's §6 board and §11 report. |

**Timing evidence.** In the local and segmented fixtures, eligible within-turn VAD gaps of 800 and 1,400 ms gave a call median of 1,100 ms. A 990 ms gap spanning a bot generation was excluded. With a 1,000 ms base and a continuation cue, 500 ms of observed legacy silence yielded a 600 ms candidate. A native-mode fixture measured silence from provider stop and left cadence unknown. Flux and unknown mode left silence, total and relation unknown. These are pipeline boundary timings from offline fixtures. Actual last-voiced-sample and device timing remain unmeasured.

**Privacy evidence.** Synthetic individual finals, their joined text, a matching choice option and an interim were absent from every shadow record. The private list cleared on caller-turn close and on both `EndFrame` and `CancelFrame`. A duplicate final counted once. A delayed stop sibling and a redundant stop preserved the next final.

| Command | Result |
| --- | --- |
| `env/bin/python -m pytest tests/unit/test_turn_decisions.py tests/unit/test_turn_shadow.py tests/unit/test_turn_admission_settings.py tests/unit/test_turn_endpointing.py tests/unit/test_pipecat_112_followups.py tests/unit/test_core_ratchet.py -q --tb=short` | 212 passed, three dependency deprecation warnings. The rule 6 search for source readers covered the pipeline literal test and the turn-module AST checks. |
| `env/bin/python -m pytest tests/unit/test_turn_endpointing.py -q` | 61 passed alone. This reproduced the combined run's two pending `ConversationBrain._silence_watch` task messages at teardown. |
| `env/bin/python -m pytest tests/golden -q` | 2,674 passed, one dependency deprecation warning. |
| `env/bin/python -m tests.golden.brain.record --check` | Byte-identical with the default selector and with `TURN_POLICY=shadow`. 300 understanding and 15 identity cases. |
| `env/bin/python -m tests.golden.assembly.record --check` | Byte-identical with both selectors. 200 cases, 995,483 bytes. |
| `env/bin/python -m tests.golden.reply.record --check` | Byte-identical with both selectors. 134 cases, 1,168,110 bytes. |
| `env/bin/python -m tests.golden.dialog.record --check` | Byte-identical with both selectors. 232 cases, 7,607,579 bytes. |
| `git diff --stat 12862fa6 -- voice_runtime/brain.py` and `git diff --exit-code HEAD -- voice_runtime/brain.py voice_runtime/endpointing.py` | Empty output from both. |

The changes are local, unstaged and uncommitted. The full two-phase check belongs to Claude's review under protocol rule 6.

### Step 4c: review (Claude)

**APPROVED.** Commit `6d8e1760` (end-of-thought rules, context fields, ledger and observer, tests).

- I ran the report's command: 212 passed. Four `--check` commands byte-identical under the default and under `TURN_POLICY=shadow`. `brain.py` and `endpointing.py` untouched. The two existing turn test files only gained lines.
- **Full two-phase check on the tree with Step 4c, alone on the machine:** ordinary phase 11,076 passed, 4 skipped in 12 min 38 s (43 more than the Step 4b confirmation run: the new cases); timing phase 192 passed in 4 min 56 s.
- **Step 4b confirmation run:** the ordinary phase on a clean copy of `64aef15e` passed with 11,033 passed, 4 skipped, 0 failed, so the classifier-prefetch failure of the Step 4b review was flaky.
- `extra_pause_ms` follows §3.5 in order and the table exactly: identifier delay first, then short or complete text, then the row's condition (choice without an exact option, number ending in a digit, a cue for date, time and free text), then the three bounds; hard cap 3000 plus the row maximum.
- Cadence comes only from gaps between VAD spans inside one user turn, and a generation that opens in between drops the gap. Legacy silence is measured from the close of the last physical span (VAD, or provider on native) to the push of the user-turn stop, and one span boundary is never used for two closes. Flux and unknown modes leave it `unknown`.
- Privacy holds: the observer keeps the finals' text only in a private list for the current turn, cleared at the turn's close and at `terminal`; records carry features (booleans, word count, identifier delay) and the context without its ask options.
- Accepted: finals that arrive between two turns join the next turn's text (legacy's aggregator does the same).
- Step 4d text added above, written against this code. It reads the generation's context at `generation_open`, because a read at the `InterruptionFrame` could come after the brain rewinds the open turn.

### Step 4d: report (Codex)

**READY FOR REVIEW** on `turn-ownership-audio-quality`, based on `2db8bb6f`. The shadow sink now records `recovery_decision` and `guidance_opportunity`. Legacy remains the sole owner of playback, recovery and prompts. The new scheduler's history, cooldown and simulated delivery count belong to the individual shadow ledger.

| Logical change | Files and evidence |
| --- | --- |
| Recovery comparison | `voice_runtime/turn_decisions.py`, `voice_runtime/turn_shadow.py`, and additions to `tests/unit/test_turn_decisions.py`. One text-free context read at each distinct bot start captures the originating workflow flag and presented ask. The first observed legacy accept freezes the same-turn tool evidence. The cut comparison resolves once. The still-playing and provisional-release controls are identified by `interrupted=False`. |
| Guidance comparison | The same two runtime modules and the guidance cases in `tests/unit/test_turn_decisions.py`. The opportunity is keyed by speech source and episode. Only eligible failures contribute to persistence. A directed attempt with an indeterminate outcome occupies a place in the last three. Understanding clears the difficulty streak. The two-delivery budget survives recovery and is independent across calls. |
| Assembled parity | `tests/unit/test_turn_shadow.py`. An optional input trace in the existing replay helper supplies stable interims, a cut and a scripted provider missing-final notification. The real brain selects `resume_interrupted_reply` and the replay receives the original reply bytes again. Legacy and shadow match on every ordered output frame and payload, including audio, and on recorder events under the existing exclusions of the admission event and top-level `at`. The sink contains one recovery comparison for bot generation 2. |
| Review handoff | This plan's §6 board and §11 report. |

**Recovery evidence.** In the `cv_c337303f00bb` fixture, a committed workflow flag and a same-turn tool result each independently qualify the cut statement for prepending to the ordinary repair. With neither, the candidate records the repair alone and the outcome is `legacy_redelivers_candidate_prompts`. A previous-turn result and a post-cut result do not qualify. With no preceding orchestration marker the tool input and critical verdict are null (unknown). The September 23 notice trace uses both the notice rejection and the existing `bot_reply_resumed_after_announcement` event to confirm legacy re-delivery. The still-playing trace records no action, and the quiet provisional trace records release of the parked audio.

**Guidance evidence.** The fixtures exercise one failure, two in the last three, exclusion of low confidence and possible echo, the 60 s persistence and cooldown boundaries, and exhaustion after two simulated deliveries. A delivered silence prompt or ordinary missing-STT repair anchors the shared cooldown. Selection is confirmed at bot start and timed from the push that read the event. Resumed speech can supersede an unsent selection. Unacknowledged loss alone supplies no failure. Tests also cover hold, closing, pending input, opt-out, superseding speech, duplicate evidence and a late usable final. Shadow records contain machine reason codes and outcomes. The privacy fixtures check rejected and joined caller input, announcement text and tool payloads.

**Evidence limits.** Event timestamps use `read_at_push`. Cursor delay to the next watched push limits their precision. The tool window uses strict push ordering, so a tool read on the interruption push cannot qualify. `clarify` and `wf_repeat` lack distinct delivery events and are reported as `unknown`. A simulated guidance delivery represents what the trial would schedule at a quiet boundary. The opt-out is an input to the shadow ledger with a default of false. This step introduces no tenant setting. The new assembled fixture uses the bounded pause timer with Smart Turn disabled under both selectors to avoid off-thread inference on the virtual clock. The pre-existing replay cases keep their original settings and assertions.

| Command | Result |
| --- | --- |
| `env/bin/python -m pytest tests/unit/test_turn_decisions.py tests/unit/test_turn_shadow.py tests/unit/test_turn_admission_settings.py tests/unit/test_pipecat_112_followups.py tests/unit/test_brain_unheard_reply.py tests/unit/test_demo_call_runtime_regressions.py tests/unit/test_playback_duck.py tests/unit/test_core_ratchet.py -q --tb=short` | 259 passed. Three dependency deprecation warnings and one Pipecat unawaited-coroutine warning in the PlaybackDuck teardown test. |
| `env/bin/python -m pytest tests/unit/test_playback_duck.py -q --tb=short` | 9 passed alone. The same Pipecat teardown warning reproduced. |
| `env/bin/python -m pytest tests/golden -q` | 2,674 passed, one dependency deprecation warning. |
| `env/bin/python -m tests.golden.brain.record --check` | Default and `TURN_POLICY=shadow` byte-identical. 300 understanding cases and 15 identity cases. |
| `env/bin/python -m tests.golden.assembly.record --check` | Both selectors byte-identical. 200 cases, 995,483 bytes. |
| `env/bin/python -m tests.golden.reply.record --check` | Both selectors byte-identical. 134 cases, 1,168,110 bytes. |
| `env/bin/python -m tests.golden.dialog.record --check` | Both selectors byte-identical. 232 cases, 7,607,579 bytes. |
| `git diff --stat 12862fa6 -- voice_runtime/brain.py` and `git diff --exit-code HEAD -- voice_runtime/brain.py voice_runtime/pipeline.py voice_runtime/turn_context.py` | Empty output. |

The rule 6 source-reader search identified the AST checks in both turn test files. All 37 previously existing test functions in those files match their HEAD syntax trees. The changes are unstaged and uncommitted. Claude's full two-phase check remains the review gate.

**Changes after the first review.** In `voice_runtime/turn_shadow.py`, each generation now inherits the recorder cursor held before reading the most recent caller-turn stop's event slice. Its first legacy accept freezes the tool result, including events first read on that accept. The four review fixtures in `tests/unit/test_turn_decisions.py` failed before the correction and passed afterward. They verify that the turn's own tool survives an orchestration marker and filler generation, a previous turn's tool is excluded, the accept slice counts, and greeting attribution stays unknown. The docket outcomes are preserved. The eight-file pytest command above passed 262 tests with the same four warnings. `env/bin/python -m pytest tests/golden -q` passed 2,674 tests. All four recorder `--check` commands were byte-identical under default and shadow. `git diff --stat 12862fa6 -- voice_runtime/brain.py` printed nothing.

### Step 4d: review (Claude), first round

**CHANGES REQUESTED, one correction, caused by the reviewer's text.**

**Same-turn tool evidence.** The text defined "same turn" through `orchestration_turn`, and the code follows it: a tool counts when its read time is later than the last `orchestration_turn` read before the generation opened. That rests on a wrong assumption about the order of events. `ConversationBrain._handle_turn` runs the turn's tools first (`voice_runtime/brain.py` lines 7904 to 7930, the workflow at 8141), then `_generate_reply` (8207), and records `orchestration_turn` only after that (8214). `_generate_reply` returns when the LLM stream ends (`_stream_llm_tokens`, then `LLMFullResponseEndFrame`, lines 10985 to 11013), not when the audio ends. So a turn's own `orchestration_turn` can be read before its bot audio starts. That happens when the LLM finishes before the first audio and a watched frame comes in between, for example a latency filler's frames. Then the current rule takes that turn's own `orchestration_turn` as the boundary and misses the turn's own tools: `critical` becomes false and `legacy_redelivers_candidate_prompts`, the known cost Step 5 must measure, is over-counted.

Required: use the order of the recorder's event list, as the corrected text above now says. At each `user_turn` stop, note the event cursor held before that observation's slice is read. A generation belongs to the last `user_turn` stop observed before its `generation_open`. `tool_executed_same_turn` is true for a `tool_executed` event at or after that cursor position that was read no later than the generation's first legacy accept; false when there is none; `unknown` when no `user_turn` stop came before the generation. Push times stay in the records. Verify with fixtures:
1. A turn's `orchestration_turn` is recorded before its `generation_open` and read on an earlier push, with a filler generation in between: the turn's tool counts.
2. A previous turn's tool does not count.
3. A tool read on the accept observation counts.
4. The greeting generation gives `unknown`.

The `cv_c337303f00bb` cases keep their expected outcomes.

**Everything else is accepted** (details in the approval once the correction is in). Only the `_replay` signature and one moved line left the existing test files, and the old path is unchanged. `critical_statement`, `recovery_candidate`, `rejection_class` and `guidance_decision` match the text. The notice path additionally requires the existing `bot_reply_resumed_after_announcement` event (`voice_runtime/brain.py` line 6007), which is a good guard. `stt_segment_rejected` keeps only a reason that matches the machine-code pattern, never its text.

**For the second round.** Change only what the correction needs. Add a short "Changes after the first review" paragraph to your Step 4d report with the commands rerun, set the row to `READY FOR REVIEW` and stop.

### Step 4d: review (Claude), second round

**APPROVED.** Commit `65733781` (recovery and guidance rules, ledger, observer, tests).

- The correction is in. A generation inherits the event cursor noted at the last `user_turn` stop before its `generation_open` (taken before that observation's slice is read). Tool events are tracked by their index in the recorder's event list, and the first legacy accept compares the latest tool index with that cursor after the accept's own slice has been scanned. The greeting stays `unknown`. The four fixtures failed before the correction and pass after it, and the `cv_c337303f00bb` outcomes are unchanged.
- I ran the report's command: 262 passed. Four `--check` commands byte-identical under the default and under `TURN_POLICY=shadow`. `brain.py` untouched. Only the `_replay` signature and one moved line left the existing test files.
- **Full two-phase check on the tree with Step 4d, alone on the machine:** ordinary phase 11,117 passed, 4 skipped in 17 min 14 s (41 more than after Step 4c: the new cases); timing phase 192 passed in 5 min 9 s.
- Accepted limits, stated in the report: event times are `read_at_push`; `clarify` and `wf_repeat` stay `unknown`; a simulated guidance delivery stands for what the trial would schedule; the opt-out is a ledger input that defaults to false, and no tenant setting exists yet; the new assembled fixture turns Smart Turn off under both selectors to keep model inference off the virtual clock.
- Noted for Step 5: the brain records `orchestration_turn` after the turn's LLM stream, so it can arrive after a later caller episode has started. Guidance therefore relies mainly on `stt_segment_appended` for "understood", and on the global clearing of the streak at each `orchestration_turn`.
- Step 4e text added above. It adds a text-free `turn_shadow_summary` event at the end of a call, with `terminal_seen` and the open comparisons, because Pipecat cancels an observer's task at cleanup without draining its queue (`WorkerObserver.cleanup`).

### Step 4e: report (Codex)

Local implementation on `turn-ownership-audio-quality`, based on `cb906fbb`.

| Logical change | Files | Evidence |
| --- | --- | --- |
| Call-end shadow summary | `voice_runtime/turn_shadow.py`, `voice_runtime/recording.py`, finalize cases in `tests/unit/test_turn_shadow_summary.py` | The observer copies the ledger's terminal flag and open interruption-pair count to the call's sink. Finalize saves the current state even if cleanup canceled the observer before its terminal frame. Only the newest 500 decisions enter the event. The omission count covers both earlier ring eviction and the summary cap. The two scripted final texts and their joined form are absent, and endpoint features serialize as ordinary JSON. A failed summary logs once and the rest of the payload matches the legacy fixture. |
| Real-loop load measurement | `scripts/turn_shadow_loop_lag.py`, its timing smoke in the new test file, `docs/turn_shadow/loop_lag.json` and `loop_lag.md` | Each trial starts a fresh process with one warmed event loop, interleaved synthetic tenants, one recorder per worker, continuous 16 kHz PCM in 20 ms chunks, and one scripted exchange per call. The driver waits for the mock reply audio and the actual transport interruption. Scripted STT results enter at the assembled mock STT output. The sampler measures independently scheduled 10 ms callbacks and samples each shadow observer queue. |
| Scripted decision report | `scripts/turn_shadow_report.py`, its timing smoke in the new test file, `docs/turn_shadow/report.json` and `report.md` | The script runs all three assembled exchanges and the existing parameterized decision fixtures. It counts each drained decision once. For each observed call it subtracts the minimum receipt-minus-push interval before computing percentiles. Direct ledger fixtures have no observer queue or sink. |

The scenario report covers 98 scripted traces, including five with an observer (three assembled replays and two observer fixtures) and 93 direct ledger traces. It contains 61 interruption decisions, 81 end-of-thought comparisons, 15 recovery decisions and 60 guidance opportunities. Four recovery comparisons recorded `legacy_redelivers_candidate_prompts`, three for local legacy Sarvam and one for segmented STT. The observed scenario sinks reported zero drops and zero errors. Scripted vetoes, injected delays and virtual clocks do not give production disagreement rates or far-end latency.

**Event-loop gate.** All 12 default 60-second trials finished separately from the suites. Each collected 6,000 samples and drove 3,000 PCM frames and one confirmed interruption per call. The 56 scripted exchanges completed. The observed shadow sinks recorded zero drops and zero errors. The table uses the pooled p99 for each policy. The limit adds the larger absolute same-policy p99 spread to the pooled legacy p99.

| Concurrent calls | Legacy p99 ms | Shadow p99 ms | Legacy / shadow spread ms | Limit ms | Verdict |
| ---: | ---: | ---: | ---: | ---: | --- |
| 1 | 1.493 | 1.483 | 0.031 / 0.018 | 1.524 | `no_worse` |
| 5 | 26.799 | 25.692 | 7.386 / 0.630 | 34.185 | `no_worse` |
| 8 | 45.847 | 49.589 | 1.072 / 5.241 | 51.087 | `no_worse` |

At eight calls shadow's measured p99 exceeded legacy by 3.742 ms, within the 5.241 ms repeat spread. At this concurrency, individual runs had 7,719–14,577 of 24,000 PCM slots queued at least 20 ms late, and the largest single input gap was 122.91 ms. The JSON retains these input gaps, per-run stop-to-mock-reply latency, CPU, peak RSS and queue maxima. The script counted each scheduled PCM slot, including frames buffered during a loop stall. Run-to-run variation and the synthetic transport limit interpretation. The reviewer independently reruns the gate. [Loop-lag measurements](turn_shadow/loop_lag.md) · [Scenario counts](turn_shadow/report.md)

Two of the eight-call trials (one per policy) logged an unretrieved async-generator `StopAsyncIteration`. The existing timing logger also discarded negative `stt_final` spans in both policies. The gate measures loop callbacks and the driver measures the actual mock reply at output. Real-call queue delay, far-end audible timing and device behavior remain unmeasured.

| Command | Result |
| --- | --- |
| `env/bin/python -m pytest tests/unit/test_turn_shadow_summary.py tests/unit/test_turn_shadow.py tests/unit/test_turn_decisions.py tests/unit/test_turn_admission_settings.py tests/unit/test_turn_endpointing.py tests/unit/test_recording_timeline.py tests/unit/test_pipecat_112_followups.py tests/unit/test_core_ratchet.py -q --tb=short` | 267 passed, including both real-time script smokes. Three dependency deprecation warnings. Rule 6 source reads include the runtime-directory scan in the Pipecat follow-ups, the ratchet and the turn-module AST guard. |
| `env/bin/python -m pytest tests/golden -q` | 2,674 passed, one dependency deprecation warning. |
| `env/bin/python -m tests.golden.brain.record --check` | Default and `TURN_POLICY=shadow` byte-identical. 300 understanding and 15 identity cases. |
| `env/bin/python -m tests.golden.assembly.record --check` | Byte-identical under both selectors. 200 cases, 995,483 bytes. |
| `env/bin/python -m tests.golden.reply.record --check` | Byte-identical under both selectors. 134 cases, 1,168,110 bytes. |
| `env/bin/python -m tests.golden.dialog.record --check` | Byte-identical under both selectors. 232 cases, 7,607,579 bytes. |
| `env/bin/python scripts/turn_shadow_report.py` | Default outputs saved under `docs/turn_shadow/report.{json,md}`. The imported decision suite passed all 126 cases. |
| `env/bin/python scripts/turn_shadow_loop_lag.py` | Default outputs saved under `docs/turn_shadow/loop_lag.{json,md}`. 72,000 lag samples in legacy, shadow, shadow, legacy order at each concurrency. |
| `git diff --stat 12862fa6 -- voice_runtime/brain.py` | Empty. The pipeline topology and all existing tests also match the step base. |

### Step 4e: review (Claude)

**APPROVED.** Commit `0b2040ed` (call-end summary, the two scripts, their evidence under `docs/turn_shadow/`, tests). One commit, because the summary tests and the scripts depend on each other.

- I ran the report's command: 267 passed, the two real-time script smoke tests included. Four `--check` commands byte-identical under the default and under `TURN_POLICY=shadow`. `brain.py` untouched; no existing test changed.
- **Full two-phase check on the tree with Step 4e, alone on the machine:** ordinary phase 11,120 passed, 4 skipped, 1 failed in 9 min 10 s. The failure, `tests/unit/test_runtime_context.py::TestCollectionsCompatibility::test_days_overdue_derives_from_due_date_when_not_supplied` (expects 8 days, gets 7), fails the same way on a clean copy of the branch base: the test builds the due date from the local date (`date.today()`) while the code counts in UTC, so it fails between 00:00 and 05:30 IST, and the run was at 00:48 IST. Pre-existing, outside this plan; timing phase 194 passed in 5 min 25 s (the two new script smoke tests included).
- **Call-end summary:** added in `SessionRecorder.finalize` after the transcript and before the payload, under a guard that logs a fixed message; nothing is added under legacy. `ShadowSink.summary()` keeps the newest 500 decision records and counts every omitted one, converts them to plain JSON (NaN refused), and reports `terminal_seen` and `open_comparisons`, which the observer refreshes after every observation.
- **Scripts:** local only. They write only to their output folder, start a fresh process for each loop-lag trial, and reuse helpers from the test modules, which is acceptable for local evidence scripts.
- **Event-loop gate, my independent rerun alone on the machine** (output kept in the session scratchpad, not committed): 1 call `no_worse` (pooled p99 legacy 2.125 ms, shadow 2.121 ms); 5 calls `no_worse` (3.076 ms, 1.429 ms; legacy spread 5.059 ms); **8 calls `worse`** (2.494 ms, 3.789 ms; legacy spread 0.038 ms, shadow spread 0.310 ms; both shadow runs, 4.020 and 3.711 ms, above both legacy runs, 2.456 and 2.494 ms; maximum lag 20.0 and 23.8 ms against 11.4 and 14.7 ms). The machine was idle, so the lag is far lower than in Codex's run (legacy p99 at eight calls 2.5 ms here against 46 ms there) and the shadow cost shows clearly: about 1.3 ms of p99 at eight calls. By the §7.1 rule shadow is `worse` at eight calls; Step 5 must weigh it, and its text now says so.
- **What the evidence is and is not.** Every input is scripted or synthetic and no real call was observed; `docs/turn_shadow/report.md` says so on its first line. At eight calls both policies already lag (p99 around 46 to 50 ms, thousands of the 24,000 PCM slots at least 20 ms late), which matches the production load test of 2026-12-03 (one gateway process carries about five calls). At that load the difference between shadow and legacy is inside the repeat spread.
- Observed, not investigated further: two eight-call trials (one per policy) logged an unretrieved async-generator `StopAsyncIteration` in teardown; it occurs under legacy too.
- Step 5 text added above. Step 5 is the last approved step; after its review the work stops for the owner.

### Step 5: report (Codex)

**READY FOR REVIEW.** The [local Silero + legacy Sarvam enforcement addendum](TURN_OWNERSHIP_ENFORCEMENT_ADDENDUM_6A.md) is based on `baa6ee196bc6f230591e6ce10a80882efc8cfa0f`. It recommends keeping 6a closed. The scripted recovery report contains four cases where legacy would repeat the interrupted reply and the candidate would issue a repair prompt. The addendum identifies each fixture and the available wording. Three ledger inputs carry no reply text. In the reviewer's idle rerun, one and five calls met the relative loop-lag gate. Eight calls failed with pooled p99 of 2.494 ms on legacy and 3.789 ms on shadow. Sources are in §1 of the addendum.

**Missing evidence.** There are no real shadow calls, confirmed genuine-overlap positives, paired TV/quiet-caller examples, aligned pre-gate input and sent output for calibration, device-route measurements or far-end stop timings. No veto is calibrated. The holdout margins, safe concurrency on the intended worker and PSTN termination owner for Twilio, Plivo and Telnyx remain open. A real-line shadow run requires separate owner approval for the configuration change and restart.

**Logical change for review.** `docs/TURN_OWNERSHIP_ENFORCEMENT_ADDENDUM_6A.md` contains the evidence, all 27 inventory rows, downstream permissions, per-method pass-through and coverage, rollback criteria and owner decisions. This plan links it from §6 and records the handover. The §4–5 line budget in the addendum projects 11,770 lines in the brain against the 11,772-line ceiling. This is a proposed budget. No implementation was attempted.

| Local verification | Result |
| --- | --- |
| `env/bin/python -m pytest tests/unit/test_core_ratchet.py -q` | 2 passed. |
| `env/bin/python -m pytest tests/golden -q` | 2,674 passed. One dependency deprecation warning for `AudioContextTTSService`. |
| Source and budget audit | Resolved all addendum links against the named Git revision or, for installed Pipecat sources, the local distribution’s SHA-256 RECORD entries. Checked all inventory rows, coverage of each proposed brain edit, the baseline AST counts and the projected arithmetic. |
| `git diff --check`, `git diff --cached --exit-code`, `git status --short` | Clean diff checks. Only this plan and the new addendum appear in the worktree. Both are unstaged. |

### Step 5: review (Claude)

**APPROVED. The approved scope, Steps 0 to 5, is complete. Steps 6a to 9 do not start.** The addendum concludes, and I agree, that the current evidence cannot justify enabling 6a. Any start of 6a needs the owner's go-ahead on the decisions below.

- Commit `7f4907f7` (the addendum and its link in §6).
- **References checked independently.** All 296 named method, class and test references in the addendum match their declaration lines at the stated commit `baa6ee19`. All 16 references into the installed Pipecat 1.13.0 match the local installation. Every linked repository file exists. The corpus figures (20 clips from six calls, one user-confirmed background clip, zero verified genuine overlaps) match `docs/background_speech/BASELINE.md` and `VALIDATION.md`.
- **Budget arithmetic checked.** The per-method additions of §4 sum to +72. The two moved bodies are 48 lines (5283 to 5330) and 27 lines (5994 to 6020). 11,772 − 48 − 27 + 1 + 72 = 11,770, with 267 methods, and `_handle_turn` and `process_frame` untouched. These are design allocations, not measured code.
- **Scope and honesty.** All 27 rows of §3.3 have a disposition. The four `legacy_redelivers_candidate_prompts` cases are listed with their fixtures and with the wording each side would use. The missing evidence is listed without softening. The loop-lag failure at eight calls is carried into the decisions, with a concrete cost-reduction proposal that is not implemented.
- Ratchet test 2 passed, `tests/golden` 2,674 passed. Only the addendum and this plan changed.

**Gate: decisions for the owner (addendum §7).**
1. Whether to collect real-line shadow evidence, and if so on which server and worker, for which traffic, with which concurrency bound, for how long and with what monitoring. Setting `TURN_POLICY=shadow` and restarting is a configuration change under the production rules of `AGENTS.md`.
2. The holdout margins of §7 of this plan, frozen before any holdout is looked at.
3. The termination owner for Twilio, Plivo and Telnyx.
4. Devices, profiles, and storage and reconciliation for real tool effects.

If the owner wants to go on, the recommended first technical step is the observer cost reduction of addendum §1, measured locally with the same loop-lag script, before any real-line shadow run.

**Pre-existing findings outside this plan**, all reproduced on clean copies of the branch base `12862fa6`:
- Ten integration tests fail there: two in `test_tts_router.py` since the warm spare socket of `bbdd85be`, five in `test_orchestration_model_selection.py`, and one each in `test_delivery_pause.py`, `test_production_init.py` and `test_tenant_api_token.py`.
- `test_runtime_context.py::...::test_days_overdue_derives_from_due_date_when_not_supplied` fails between 00:00 and 05:30 IST: the test uses the local date and the code uses UTC.
- Two tests are flaky under load: `test_admin_features.py::...::test_successful_change_rotates_sessions`, and the degradation test in `test_classifier_prefetch.py`, which waits a fixed five loop iterations.

### Real-line shadow on DEMO (owner, 2026-12-07; record by Claude)

Gate decision 1 was taken by the owner. Claude read the calls read-only (Mongo `conversation_transcripts`, the gateway journal) and changed nothing on DEMO.

- **Setup by the owner.** `1129a468` deployed on DEMO (`echosphere-live`). `TURN_POLICY=shadow` added to its `.env` at 12:06:31 IST. `echosphere-gateway@9101` to `@9104` and `echosphere-voice` restarted at 12:06:38. HAProxy admits at most five connections per gateway instance (`default-server maxconn 5`), so one process carries at most five calls, the concurrency at which both loop-lag runs gave `no_worse`. Test calls by the owner over FreeSWITCH.
- **Six calls, 12:08 to 12:44 IST.** Three on the Haier bot `bot_450a4f7b4832`, three on the Wordline bot `bot_a9d4caca70dc`, two of them overlapping. Every call was admitted in mode `local_legacy_sarvam` and saved its summary: errors 0, dropped 0, terminal seen, open comparisons 0. No shadow warning in the journal.
- **Legacy cuts.** Legacy cut the bot ten times; shadow recorded all ten as legacy accepts with the same reason. Two `barge_in_confirmed` events with reason "bot stopped during gated speech" were correctly recorded as no cut.
- **Totals.**
  - 32 interruption comparisons: 3 agree accept, 7 legacy accept without veto, 21 agree continue, 1 candidate-only accept.
  - 59 end-of-thought records, all `same` with 0 ms extra.
  - 36 guidance opportunities, all suppressed; the hold was correctly blocked with reason `hold`.
  - 4 recoveries, all `agree` (`reply_still_playing`).
- **The one disagreement.** `cv_64a3a5c758df`, about 21.9 s into the call: the caller said a lone "Hello" while the bot asked a choice question (paper roll or battery). Legacy held the segment (`stt_segment_held_during_bot_audio`), the bot finished at 24.6 s and the caller then answered the question. Rule S would have cut with about 2.7 s of the question unplayed (`v2_only_accept`, ask kind `choice`, class `attention`). Here legacy was better. It is one case, to be weighed in rule S before 6a.
- **Seen outside shadow.**
  - In all three Haier calls a pickup "Hello" at 0.3 to 0.9 s cut the greeting after 1.0 to 1.4 s (`contextual short final (attention)`); the greeting was then replayed in full once (`opening_greeting_recovered`). Shadow agreed with legacy there. The owner considers a greeting cut by a pickup "Hello" wrong. Per the owner's instruction the plan is followed as written, and this is noted for the rule S review.
  - Sarvam STT lost six caller utterances in the six calls ("no transcript after retried flush; utterance lost").
- **For analysis.** Shadow's `generation` counts `BotStartedSpeakingFrame`s, while the `generation` in legacy events is the brain's own counter. Match the two by order, not by number.

### Step 5b: report (Codex)

**READY FOR REVIEW.** Local base `3841009e` on `turn-ownership-audio-quality`. The subscription preserved the three scripted exchanges and reduced the callbacks delivered to shadow. The event-loop gate returned `no_worse` at one and five calls and **`worse` at eight calls**.

| Logical change | Files | Observable behavior |
| --- | --- | --- |
| Shadow observer subscription and regression tests | `voice_runtime/turn_shadow.py`, `voice_runtime/pipeline.py`, new `tests/unit/test_shadow_subscription.py` | The subscription shares the existing per-class frame-kind cache with the callback. The shadow worker filters before enqueue. Subscribed observers receive only watched first pushes and zero processed frames. Stock observers retain their push preferences, processed frames and lifecycle ordering. Legacy and shadow-build fallback use the stock worker. |
| Local gate evidence and review handover | New `docs/turn_shadow/step5b/loop_lag.json` and `loop_lag.md`, this plan | The new files hold the default gate's trials and pooled comparison. The committed Step 4e reports remain unchanged. |

**Assembled replay.** The counts below sum calls to `on_push_frame` and `on_process_frame` on the shadow observer. The test compared stock shadow with subscribed shadow and with legacy on the same virtual-clock input. Output frames and recorder events matched across all three runs for each input. The full sink records and summary matched between the two shadow runs after removing only `receipt_ns`. Every subscribed callback was a first push of a watched frame, in the same order as stock.

| Replay | Stock shadow callbacks | Subscribed push callbacks | Subscribed process callbacks |
| --- | ---: | ---: | ---: |
| “Please stop right there” | 603 | 26 | 0 |
| “stop” | 603 | 26 | 0 |
| Missing final after the cut | 727 | 31 | 0 |

**Event-loop gate.** Each cell gives the legacy / shadow pooled p99 in milliseconds and the verdict from that run. The comparison uses the larger within-policy repeat spread as its allowance. [Committed Step 4e gate](turn_shadow/loop_lag.md) · [Step 4e reviewer's idle rerun](#step-4e-review-claude) · [Step 5b gate](turn_shadow/step5b/loop_lag.md) · [Step 5b raw measurements](turn_shadow/step5b/loop_lag.json)

| Concurrent calls | Committed Step 4e | Reviewer's idle rerun | Step 5b |
| ---: | --- | --- | --- |
| 1 | 1.493 / 1.483 · `no_worse` | 2.125 / 2.121 · `no_worse` | 1.896 / 1.857 · `no_worse` |
| 5 | 26.799 / 25.692 · `no_worse` | 3.076 / 1.429 · `no_worse` | 11.171 / 8.553 · `no_worse` |
| 8 | 45.847 / 49.589 · `no_worse` | 2.494 / 3.789 · `worse` | 49.726 / 74.556 · **`worse`** |

The default 12 sequential trials collected 6,000 samples each. Every scripted exchange completed, with zero sink drops or errors. The tests finished before the gate started and no other task from this step ran alongside it. Before launch the local process check showed no competing test or benchmark. The final preflight `vmstat` samples showed 1–2% user CPU and 20–29% I/O wait. Absolute timings varied materially across the three runs.

At eight calls both new shadow trial p99s (77.408 and 68.115 ms) exceeded both legacy p99s (54.713 and 41.609 ms). Pooled shadow exceeded the 62.830 ms gate limit. Maximum sampled shadow queue depth was 4 in both eight-call trials, compared with 75 and 65 in the committed Step 4e trials. Queue depth and callback reduction are measured; the cause of the remaining lag is unknown. Eight-call capacity remains unqualified.

**Scenario comparison.** The scratch report and committed `docs/turn_shadow/report.json` matched on all per-mode decision counts, outcomes, reasons, unknowns, sample counts and sink results across 98 traces. Totals were 61 interruption comparisons, 81 end-of-thought comparisons, 15 recovery decisions and 60 guidance opportunities. Only the `relative_delay_ms` values on calls 45 and 92 differed. Both directly exercised an observer with a live receipt clock. Comparing the full parsed JSON after excluding those timing fields yielded equality. The scratch report stayed outside the worktree.

| Command | Result |
| --- | --- |
| `env/bin/python -m pytest tests/unit/test_shadow_subscription.py -q --tb=short --junitxml=/tmp/turn5b-subscription.xml -o junit_family=legacy` | 7 passed. The replay counts above are the recorded pytest properties. The SDK pin and private-field checks passed on Pipecat 1.13.0. |
| `env/bin/python -m pytest tests/unit/test_turn_shadow.py tests/unit/test_turn_shadow_summary.py tests/unit/test_turn_decisions.py tests/unit/test_turn_admission_settings.py tests/unit/test_pipecat_112_followups.py tests/unit/test_opening_flow_prewarm.py tests/unit/test_core_ratchet.py -q --tb=short` | 204 passed, including the ratchet and source-reading guards. The two pytest invocations emitted dependency deprecation warnings. |
| `env/bin/python -m tests.golden.brain.record --check` | Byte-identical with default and `TURN_POLICY=shadow`. 300 understanding and 15 identity cases. |
| `env/bin/python -m tests.golden.assembly.record --check` | Byte-identical with both selectors. 200 cases, 995,483 bytes. |
| `env/bin/python -m tests.golden.reply.record --check` | Byte-identical with both selectors. 134 cases, 1,168,110 bytes. |
| `env/bin/python -m tests.golden.dialog.record --check` | Byte-identical with both selectors. 232 cases, 7,607,579 bytes. |
| `env/bin/python scripts/turn_shadow_loop_lag.py --output-dir docs/turn_shadow/step5b` | Completed the default 60-second trials at 1, 5 and 8 calls, in legacy, shadow, shadow, legacy order. Verdicts above. |
| `env/bin/python scripts/turn_shadow_report.py --output-dir <scratch directory>` | Completed all 126 fixture cases. Parsed comparison above. |
| `git diff --stat 1129a468 -- voice_runtime/brain.py`, `git diff --check`, `git diff --cached --exit-code` | All produced no output. No existing test was edited. |

**Deferred under item 3.** The ledger's `_seen` set still grows over the call and `events_reader` still slices the recorder list at each watched frame. The DEMO record above gives the scale of about 100–200 watched records per call. The local gate did not isolate either cost.

### Step 5b: review (Claude)

**APPROVED.** Commits `27b62bca` (subscription, worker selection, tests) and `e84c6887` (Codex's gate run under `docs/turn_shadow/step5b/`).

- **Code.** It matches the text.
  - `SubscribingWorkerObserver` gives every non-subscriber exactly the stock delivery. The differential test drives first, repeated, unwatched, processed, started and subclass events through both observers.
  - A subscriber gets only the first pushes it watches, and no processing events.
  - `ShadowPipelineWorker` swaps the observer after Pipecat has appended its own. Legacy, and a shadow whose observer failed to build, keep the stock worker. `brain.py` is untouched.
  - Delivery counts in the replays: 603 → 26, 603 → 26 and 727 → 31, the same as my prototype.
- **Checks I ran.**
  - The four `--check` commands, byte-identical under both selectors.
  - Full two-phase check on the tree: ordinary phase 11,128 passed, 4 skipped, 0 failed (9 min 46 s); timing phase 194 passed (5 min 25 s).
  - `tests/integration`: 11 failed, 1,064 passed. These are exactly the known failures: the ten that fail on the base, plus the flaky admin session test. Nothing new failed.
- **Event-loop gate: inconclusive at eight calls.**

  | Calls | Codex's run, legacy / shadow p99 (ms) | My rerun at 14:00 IST, legacy / shadow p99 (ms) |
  | ---: | --- | --- |
  | 1 | 1.896 / 1.857, `no_worse` | 1.938 / 1.958, `no_worse` |
  | 5 | 11.171 / 8.553, `no_worse` | 12.642 / 19.742, `no_worse` |
  | 8 | 49.726 / 74.556, `worse` | 36.203 / 36.177, `no_worse` |

  Both runs were noisy. Legacy p99 at eight calls was 35 to 55 ms in both, against 2.5 ms in my idle rerun of Step 4e at 00:47; this WSL2 machine shares the host's CPU, which is busy in the daytime. In my run the shadow trials alone were 17.3 and 42.4 ms. Neither eight-call verdict is evidence.
  - At one and five calls, all four runs (Step 4e committed, my Step 4e rerun, both Step 5b runs) gave `no_worse`.
  - The deterministic evidence of the cost cut stands: about 95 % fewer deliveries, and a maximum shadow queue of 4 at eight calls, down from 65 to 75 in the committed Step 4e trials. CPU seconds per trial stayed within the noise (shadow / legacy between 0.95 and 1.11).
  - **Consequence:** the qualified operating point stays at five calls per process at most, which DEMO enforces (`maxconn 5` per gateway instance). Eight-call capacity remains unqualified; a rerun at a quiet hour may settle it.
- **Note.** `SubscribingWorkerObserver` calls `getattr(..., "wants_frame")` for every proxy on every event. This is cheap and acceptable; it could be cached per proxy if a later profile shows it.

**Real-line evidence at 14:36 IST (export of 27 calls, read-only).**
- Calls: 27, all admitted in `local_legacy_sarvam` and all with a summary, on eight bots between 12:08 and 13:57 IST. Several calls overlapped.
- Shadow health: errors 0, drops 0, terminal seen in every call, open comparisons 0, omitted decisions 0.
- **Legacy cuts.** Legacy's audible cuts are the `barge_in` events with `during_bot_audio: true`: 56 in 27 calls. Each matched exactly one shadow comparison with `legacy == "accept"`, about 0.1 s later, and no shadow accept lacked a cut.
  - `barge_in_confirmed` does not count cuts. It repeats within 10 ms for one cut (VAD fallback, then transcript). It appears for "bot stopped during gated speech" (13 times). And it appears with no audio playing: in `cv_aff0b8a64b38`, five confirmations in two seconds while the bot faced a recorded call-hold announcement.
- **Totals.**
  - 124 interruption comparisons: 5 agree accept, 51 legacy accept without veto, 67 agree continue, 1 candidate-only accept (the "Hello" case above).
  - 338 end of thought: 334 `same`, 3 `unknown`, 1 `earlier`.
  - 146 guidance opportunities, all suppressed.
  - 5 recoveries, all `agree`.
- **The one `earlier` endpoint is a ledger defect, not a candidate decision.** In `cv_ac2cd066578a`, user turn 7 (pipeline 48.19 s), the caller's "4A" (VAD span 8, closed at about 43.3 s) was held during bot audio and handled by identifier capture without a user-turn stop. The next words ("theek hai", about 47.6 s) produced no VAD span. At the stop of turn 7 the ledger took span 8's close as this turn's boundary: `legacy_silence_ms` 4,937 against the 3,500 ms cap. Step 5c fixes it.
- **What real-line shadow can and cannot show.** `veto_evidence` is unknown in every comparison, because no echo or background veto runs on real lines (addendum §1). So the candidate differs from legacy only by the short-word rule, and in the one real case that rule was worse.
  - Enforcing 6a today would therefore change behavior where the evidence points against the change, and would bring none of the intended benefit.
  - This is why §6 keeps 6a behind its evidence gate. The next step builds that evidence instead.

### Step 5c: report (Codex)

**READY FOR REVIEW.** Local base `1a9e2828` on `turn-ownership-audio-quality`. The [text-free DEMO report](turn_shadow/demo/report.md) and [machine-readable results](turn_shadow/demo/report.json) cover all 27 exported calls. The historical summaries remain as recorded. The ledger fix applies when observing subsequent events.

| Logical change | Files | Evidence |
| --- | --- | --- |
| Bound the physical close used as the current turn’s endpoint | `voice_runtime/turn_shadow.py`, additions to `tests/unit/test_turn_shadow.py` | A close more than the lookback before turn open now leaves legacy silence, candidate total and relation unknown. The synthetic case one nanosecond outside the window failed before the fix. The exact boundary and a recent pre-turn close retained their original measurements. |
| Offline export analysis and synthetic tests | `scripts/turn_shadow_calls_report.py`, `tests/unit/test_turn_shadow_calls_report.py` | Tested missing admissions/summaries, nearest unused cut matching, signed offsets and fallback, all selection and paired-label rules, the call-level split and separation of public counts from private context. |
| DEMO evidence and handover | `docs/turn_shadow/demo/report.md`, `docs/turn_shadow/demo/report.json`, this plan | Public output contains decision categories, counts, call IDs and timing. The private worksheet is `storage/tmp/turn_shadow_demo/labels_todo.csv`, in the ignored directory. No labels were supplied. |

**Health and totals.** All 27 calls were admitted under `shadow` in `local_legacy_sarvam`. All had a summary and saw terminal, with zero errors, drops, open comparisons or omitted decisions. The generated report gives each call’s counters, mode totals by field, and counts of each explicitly named unknown.

| Decision | Stored results |
| --- | --- |
| Interruption (124) | 5 agree accept, 67 agree continue, 51 legacy accepts without veto, 1 candidate-only accept. Candidate was accept on 6 and none on 118. Veto evidence was unknown for all 124. |
| End of thought (338) | 334 same, 3 unknown, 1 earlier. Zero positive extra patience. Reasons were complete 187, no condition 114, identifier 33, unknown cadence 4. The earlier row is the historical stale-span measurement documented in the Step 5b review. It remains in both the totals and the worksheet. |
| Guidance (146) | All suppressed. Reasons were not eligible 138, hold 5, closing 1, pending final 1, unknown source 1. Outcomes were understood 118, excluded 20, unknown 7, failure 1. |
| Recovery (5) | All five agree on the still-playing-reply trigger. |

**Cross-checks.** All 56 audible cuts matched distinct legacy accepts within 0.5 s, with zero unmatched cuts or accepts. There were 79 confirmation events, including 13 with the gated-speech bot-stop reason. The per-reason counts are in the public report. Nineteen calls had a matched pair. The median of their per-call offsets (accept minus cut) was +0.086053 s, used as the worksheet fallback for a call without a pair. Legacy and shadow missing finals matched on every call (14 / 14 overall). The hold counts differed on two calls: `cv_64a3a5c758df` had 1 acknowledgment / 2 guidance hold records, and `cv_aff0b8a64b38` had 2 / 3. Both mismatches are retained. The counts alone do not establish why they differ.

**Labeling.** The fixed hash split assigned 13 calls to tuning and 14 to holdout. Tuning had zero selected rows. Holdout had two unlabeled rows: one `interrupt_decision.v2_only_accept` and one `end_of_thought.earlier`. Guidance and recovery yielded zero label rows. No paired outcome has been established from a human label. No pass/fail margin was applied.

| Local command | Result |
| --- | --- |
| `env/bin/python -m pytest tests/unit/test_turn_shadow_calls_report.py tests/unit/test_turn_shadow.py tests/unit/test_turn_shadow_summary.py tests/unit/test_shadow_subscription.py tests/unit/test_turn_decisions.py tests/unit/test_core_ratchet.py tests/unit/test_pipecat_112_followups.py -q --tb=short` | 200 passed, 3 dependency deprecation warnings. Includes the direct shadow-source AST check, the ratchet and the runtime source scan. The 18 report tests also passed after adding the aggregate counts to the Markdown. |
| `env/bin/python -m tests.golden.brain.record --check` | Byte-identical under the default selector and `TURN_POLICY=shadow`. 300 understanding and 15 identity cases. |
| `env/bin/python -m tests.golden.assembly.record --check` | Byte-identical under both selectors. 200 cases, 995,483 bytes. |
| `env/bin/python -m tests.golden.reply.record --check` | Byte-identical under both selectors. 134 cases, 1,168,110 bytes. |
| `env/bin/python -m tests.golden.dialog.record --check` | Byte-identical under both selectors. 232 cases, 7,607,579 bytes. |
| `env/bin/python scripts/turn_shadow_calls_report.py --input storage/tmp/turn_shadow_demo/calls --output-dir docs/turn_shadow/demo --private-dir storage/tmp/turn_shadow_demo` | Completed locally. An independent comparison with the exports matched all per-mode totals, splits and selected private row IDs. The synthetic privacy marker was absent from both public formats and present in both private context fields. |
| `git diff --stat 1129a468 -- voice_runtime/brain.py`, `git diff --check`, `git diff --cached --exit-code` | All produced no output. Both public reports are unstaged. |

### Step 5c: review (Claude)

**APPROVED.** Commits:
- `65fa4a8c`: the ledger fix and its test;
- `5335c55b`: the report tool and its tests;
- `05f7da0a`: the text-free DEMO report.

**Ledger fix.** It is as written. I restored the sentence of the comment that explains `_last_endpoint_span`, and extended it to the lookback rule. The new test covers a close one nanosecond outside the window, the exact boundary, and a recent close just before the turn opened.

**Report tool.** It matches the text.
- Public fields pass through allowlists: machine codes, and the arbiter's numeric reason templates.
- The private worksheet is written atomically, with mode 0600, into the ignored directory.
- A label file cannot overwrite the worksheet. An unknown label id is an error.

**Privacy check.** I searched both public files for every word of five or more letters in the 27 exported transcripts. Only the report's own structural words matched (record, terminal, complete, status, health, before, within). There is no non-ASCII text except typography.

**Numbers.** They reproduce my independent pass: 56 of 56 audible cuts; 124, 338, 146 and 5 decisions; 14 of 14 missing finals.

**Checks I ran.**
- Targeted tests: 200 passed.
- The four `--check` commands: byte-identical under both selectors.
- Full two-phase check: ordinary 11,149 passed, 4 skipped, 0 failed (9 min 24 s); timing 194 passed (5 min 26 s).
- The integration suite was not rerun: no change reaches the legacy path. The ledger runs only under shadow, and the script is offline.

**Findings.**
- **The hold mismatch is definitional.** A guidance record exists per caller episode, and one hold can span several episodes. In `cv_64a3a5c758df`, one hold covered episodes at 45.4 s and 56.5 s, so equality is not expected. The meaningful check, that every hold-blocked record falls inside a hold window, is a later refinement.
- **The `earlier` row in the worksheet is the historical stale-span artifact** (Step 5b review), recorded before the fix. Label it `unclear` so it stays out of the paired counts.
- **Holdout purity.** The reviewer inspected all 27 calls before the split rule was fixed. That includes the only interruption disagreement, `cv_64a3a5c758df`, which the hash puts in the holdout. These 27 calls cannot serve as an untouched holdout and count as tuning. Holdout evidence starts with calls that began after the export (2026-12-07 14:36 IST, `09:06Z`); none of those has been looked at. The script needs a start-time cutoff for the holdout, added in the next step that touches it.

**Where the 6a evidence gate stands.**
- Real-line shadow works in this mode, and its view of legacy is exact.
- In ordinary calls the candidate differs from legacy only rarely, by the short-word rule.
- The candidate's intended benefit, vetoing echo and TV, cannot show up yet: no veto runs on real lines.
- The gate needs three things:
  - **Aligned audio of echo, TV and genuine overlap, with labels.** DEMO stores stereo recordings (caller left, bot right), which may serve as aligned caller and sent audio. Copying them off DEMO needs the owner's approval.
  - **Controlled test calls covering those situations.**
  - **The owner's margins** (addendum §7).
- Local work that needs none of this: the real-mode wiring harness, which is the first item of addendum §6 ("Required new evidence"). Enforce will need it anyway.

### Step 5d: report (Codex)

**BLOCKED under protocol rule 3.** The required command `git diff --stat 1129a468 -- voice_runtime/` reports two files, 61 insertions and 13 deletions. The same command comparing only committed trees (`git diff --stat 1129a468 e0e18b68 -- voice_runtime/`) gives identical output. `git log --oneline 1129a468..e0e18b68 -- voice_runtime/` identifies the approved Step 5b subscription change (`27b62bca`) and Step 5c endpoint-boundary correction (`65fa4a8c`). They affect `voice_runtime/pipeline.py` and `voice_runtime/turn_shadow.py`. The handover-relative check, `git diff --stat e0e18b68 -- voice_runtime/`, is empty. The reviewer needs to correct the required comparison base to make the empty-diff criterion satisfiable while preserving those commits.

| Logical change | File | State at the block |
| --- | --- | --- |
| Production-mode private replay | `tests/unit/test_turn_shadow_production_mode.py` (new, unstaged) | Builds legacy and shadow workers in `local_legacy_sarvam` with the real adapter, SDK parser, inline Silero, real turn strategies and brain. The fake network returns finals at their recorded offsets and accepts the adapter's flushes. The replay feeds 20 ms of caller PCM per frame. Bot lifecycle uses the other channel's RMS at −45 dBFS with a six-frame release. These are harness parameters. |
| Step tracking | This plan | Section 6 row and this report. |

**Replay results at the block.** `env/bin/python -m pytest -q --tb=line -o junit_family=legacy --junitxml=/tmp/step5d-private-counts.xml tests/unit/test_turn_shadow_production_mode.py` completed with 19 passed and 1 failed in 21.24 s. On `continuous_review_1` the first frame mismatch is at zero-based index 946. Both outputs carry a `FillerAudioRawFrame`; the sole differing field is `owner`. `voice_runtime/frames.py:FillerAudioOwner` has identity equality (`@dataclass(eq=False)`), a UUID token and an asyncio cancellation event. The harness compares separately deep-copied frame snapshots. The result establishes a comparison failure. Runtime audio divergence and parity for this clip are both unverified. The comparison still includes the owner. The earlier targeted run with `-k incident_later` passed after binding the VAD timestamp factory to the virtual clock.

Per-clip counts below come from that run's `clip_counts` properties. Frames count 20 ms caller frames per policy run. Accepts count distinct legacy interruption pushes during audible generations. The interruption columns count `interrupt_decision` outcomes. The endpoint columns count `end_of_thought` relations. Guidance counts `guidance_opportunity/understood`. All other decision outcomes, including recovery, had zero records in the 19 passing pairs. Elapsed seconds cover both workers and their comparison. The failing pair stopped before publishing counts.

| Clip ID | Frames | VAD spans | Accepts | Interrupt agree_continue | Interrupt legacy_accept_no_veto | Endpoint same | Endpoint unknown | Guidance understood | Pair seconds |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| `incident_later` | 99 | 1 | 1 | 0 | 1 | 1 | 0 | 0 | 0.608 |
| `incident_now_1` | 140 | 1 | 0 | 0 | 0 | 1 | 0 | 0 | 0.783 |
| `incident_now_2` | 66 | 0 | 0 | 1 | 0 | 0 | 0 | 0 | 0.303 |
| `incident_identity` | 88 | 1 | 0 | 0 | 0 | 1 | 0 | 0 | 0.396 |
| `incident_yes` | 127 | 1 | 0 | 0 | 0 | 1 | 0 | 0 | 0.542 |
| `incident_tomorrow` | 72 | 1 | 0 | 0 | 0 | 1 | 0 | 0 | 0.341 |
| `incident_soft_ok` | 88 | 1 | 0 | 0 | 0 | 1 | 0 | 0 | 0.366 |
| `recent_normal_1` | 135 | 0 | 1 | 1 | 1 | 0 | 1 | 1 | 0.547 |
| `recent_normal_2` | 177 | 1 | 0 | 0 | 0 | 1 | 0 | 0 | 0.748 |
| `start_incident` | 73 | 1 | 0 | 1 | 0 | 0 | 0 | 0 | 0.550 |
| `start_quiet` | 89 | 1 | 0 | 2 | 0 | 1 | 0 | 0 | 0.631 |
| `start_hello` | 70 | 1 | 0 | 1 | 0 | 0 | 0 | 0 | 0.310 |
| `start_latest` | 83 | 1 | 0 | 0 | 0 | 1 | 0 | 0 | 0.348 |
| `soft_recent_1` | 72 | 0 | 1 | 1 | 1 | 0 | 1 | 1 | 0.355 |
| `soft_recent_2` | 74 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0.302 |
| `soft_overlap` | 66 | 0 | 0 | 1 | 0 | 0 | 0 | 0 | 0.673 |
| `overlap_words` | 227 | 2 | 0 | 1 | 0 | 2 | 0 | 1 | 1.165 |
| `overlap_no` | 70 | 0 | 1 | 1 | 1 | 0 | 1 | 1 | 0.346 |
| `continuous_review_1` | unknown | unknown | unknown | unknown | unknown | unknown | unknown | unknown | unknown |
| `continuous_review_2` | 793 | 3 | 0 | 1 | 0 | 2 | 0 | 2 | 3.988 |

The hidden-files run, `test_turn_shadow.py`, `test_background_replay.py`, `test_shadow_subscription.py` and `test_core_ratchet.py` remain pending at the protocol stop. The source-reader search found no test referencing either changed file by name. The changes remain local and unstaged on `turn-ownership-audio-quality`; no commit was made.

### Step 5d: unblock (Claude)

**Decision: the reviewer resolves both blocks; no owner decision is needed.** Codex was right to stop.

1. **The comparison base was my text error.** `1129a468` predates the approved Steps 5b and 5c, which changed `voice_runtime/pipeline.py` and `voice_runtime/turn_shadow.py`. The step text now uses `e0e18b68`, the Step 5d handover commit, against which the runtime diff is empty.
2. **`continuous_review_1` differs only in object identity.**
   - It is the only clip whose output carries filler audio. `FillerAudioOwner` compares by identity (`eq=False`), and its `token` comes from `uuid4` imported straight into `voice_runtime/frames.py`, out of reach of the test's `uuid.uuid4` patch. No two runs can therefore produce equal owners.
   - I checked this on a scratch copy outside the repository. It replaces each owner with `("FillerAudioOwner", turn_id, cancelled, first-seen ordinal)` and leaves the harness untouched. With that, `continuous_review_1` passes every check of the harness, the integrity and push audits included.
   - Item 2 of the step text now requires this value projection, and the same treatment for any other identity-compared payload object.

The row is back to `TODO`. Continue from the unstaged harness. Then run the checks still pending.

### Step 5d: report (Codex)

**READY FOR REVIEW.** All 20 private clips passed the paired legacy/shadow replay in `local_legacy_sarvam`, including `continuous_review_1`. Each policy received 4,064 caller frames. All 21 shadow VAD spans matched the production VAD processor's start and stop pushes. Each of the five legacy interruptions during audible output had exactly one shadow comparison recording a legacy accept. Every shadow sink saw its terminal frame, with zero errors, dropped records or open comparisons.

| Logical change | Files | Review evidence |
| --- | --- | --- |
| Production-mode replay and output comparison | `tests/unit/test_turn_shadow_production_mode.py` (new) | Runs the real Silero model inline, legacy Sarvam adapter, user-turn strategies and brain on `VirtualLoop`. The fake socket accepts PCM and flushes. The real SDK parses finals released at recorded offsets. Smart Turn is disabled and LLM/TTS use the offline doubles. Caller PCM is fed every 20 ms. A bot-channel RMS threshold of −45 dBFS and a 120 ms release drive playback edges in the harness. |
| Step tracking | `docs/TURN_OWNERSHIP_AND_AUDIO_QUALITY_PLAN_2026-12-06.md` | Section 6 board row and this report after the reviewer's unblock note. |

**Payload comparison.** `FillerAudioOwner` was the only identity-compared payload object requiring a projection. At output capture the harness snapshots `("FillerAudioOwner", turn_id, cancelled, ordinal)`. Each run assigns the ordinal to the live owner at its first appearance, before copying the frame fields. A separate synthetic test covers distinct owners with the same turn ID, reuse after cancellation and preservation of the earlier cancellation state. The paired runs compared frame order, direction, class, all snapshot fields and payload bytes. Recorder comparisons excluded only the admission event `turn_policy_admitted` and the top-level `at` field.

**Per-clip evidence.** Each row comes from the paired test's `clip_counts` property. Frames are the caller frame count per run. Accepts count distinct audible legacy interruption pushes. Paired counts in each decision column follow the order shown. All other outcomes had zero records. Pair seconds are measured wall time for both workers and their comparison.

| Clip ID | Frames | VAD spans | Accepts | Interrupt `agree_continue / legacy_accept_no_veto` | End of thought `same / unknown` | Guidance `understood / excluded` | Recovery `agree` | Pair seconds |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| `incident_later` | 99 | 1 | 1 | 0 / 1 | 1 / 0 | 0 / 0 | 0 | 0.502 |
| `incident_now_1` | 140 | 1 | 0 | 0 / 0 | 1 / 0 | 0 / 0 | 0 | 0.558 |
| `incident_now_2` | 66 | 0 | 0 | 1 / 0 | 0 / 0 | 0 / 0 | 0 | 0.279 |
| `incident_identity` | 88 | 1 | 0 | 0 / 0 | 1 / 0 | 0 / 0 | 0 | 0.382 |
| `incident_yes` | 127 | 1 | 0 | 0 / 0 | 1 / 0 | 0 / 0 | 0 | 0.953 |
| `incident_tomorrow` | 72 | 1 | 0 | 0 / 0 | 1 / 0 | 0 / 0 | 0 | 0.367 |
| `incident_soft_ok` | 88 | 1 | 0 | 0 / 0 | 1 / 0 | 0 / 0 | 0 | 0.401 |
| `recent_normal_1` | 135 | 0 | 1 | 1 / 1 | 0 / 1 | 1 / 0 | 0 | 0.553 |
| `recent_normal_2` | 177 | 1 | 0 | 0 / 0 | 1 / 0 | 0 / 0 | 0 | 0.759 |
| `start_incident` | 73 | 1 | 0 | 1 / 0 | 0 / 0 | 0 / 0 | 0 | 0.387 |
| `start_quiet` | 89 | 1 | 0 | 2 / 0 | 1 / 0 | 0 / 0 | 0 | 0.663 |
| `start_hello` | 70 | 1 | 0 | 1 / 0 | 0 / 0 | 0 / 0 | 0 | 0.404 |
| `start_latest` | 83 | 1 | 0 | 0 / 0 | 1 / 0 | 0 / 0 | 0 | 0.435 |
| `soft_recent_1` | 72 | 0 | 1 | 1 / 1 | 0 / 1 | 1 / 0 | 0 | 0.365 |
| `soft_recent_2` | 74 | 0 | 0 | 0 / 0 | 0 / 0 | 0 / 0 | 0 | 0.321 |
| `soft_overlap` | 66 | 0 | 0 | 1 / 0 | 0 / 0 | 0 / 0 | 0 | 0.287 |
| `overlap_words` | 227 | 2 | 0 | 1 / 0 | 2 / 0 | 1 / 0 | 0 | 0.884 |
| `overlap_no` | 70 | 0 | 1 | 1 / 1 | 0 / 1 | 1 / 0 | 0 | 0.304 |
| `continuous_review_1` | 1455 | 5 | 1 | 9 / 1 | 3 / 1 | 1 / 3 | 3 | 5.859 |
| `continuous_review_2` | 793 | 3 | 0 | 1 / 0 | 2 / 0 | 2 / 0 | 0 | 3.040 |
| **Total** | 4064 | 21 | 5 | 20 / 5 | 16 / 4 | 7 / 3 | 3 | 17.703 |

**Checks.** Both environment paths below are under the same temporary directory outside the working tree.

| Command | Result |
| --- | --- |
| `env/bin/python -m pytest -q --tb=line --show-capture=no -o junit_family=legacy --junitxml=/tmp/turn-5d-review-lvZ1swCp/counts.xml tests/unit/test_turn_shadow_production_mode.py` | 21 passed in 19.25 s, including 20 private replay pairs and the owner snapshot test. One dependency deprecation warning. |
| `BACKGROUND_REPLAY_ROOT=/tmp/turn-5d-review-lvZ1swCp/empty env/bin/python -m pytest -q -rs --tb=line --show-capture=no tests/unit/test_turn_shadow_production_mode.py` | 21 skipped in 1.99 s with the private-files-absent reason. The test root was an existing empty directory. One dependency deprecation warning. |
| `env/bin/python -m pytest -q --tb=no --show-capture=no tests/unit/test_turn_shadow.py tests/unit/test_background_replay.py tests/unit/test_shadow_subscription.py tests/unit/test_core_ratchet.py` | 81 passed in 5.68 s. Three dependency deprecation warnings. |
| `git diff --stat e0e18b68 -- voice_runtime/` | Empty. |
| `git diff --check` and `git diff --cached --exit-code` | Both exited cleanly with empty output. The protocol rule 6 source-reader search found no additional test for the two changed paths. |

These results establish offline output and event parity for these clips under the documented replay settings. Speaker intent, far-end playout and device route remain unverified. Both changes are local and unstaged on `turn-ownership-audio-quality` at `004ef635`.

### Step 5d: review (Claude)

**APPROVED.** Commit `6487e407` (the harness module).

**What the harness drives and what it replaces.**
- `build_voice_pipeline` itself, in `local_legacy_sarvam`. The harness asserts the effective mode, the start strategy `WordConfirmedBargeInStrategy`, the stop strategy `FinalBoundedTurnStopStrategy`, the `ConfidenceTrackingSileroVADAnalyzer` and the brain inside the assembly.
- The network sits below the real sarvamai socket client and its message parser. The handshake checks `flush_signal`, `pcm_s16le` and 8 kHz.
- Any other socket connect fails the run. Silero is shimmed only around `run_in_executor`.
- An independent push audit counts first pushes. The adapter's finals must equal the manifest's segments, in order.
- `FillerAudioOwner` is numbered on the live object before the deep copy, so shared owners stay shared and the captured cancellation state is the one at that moment.

**Privacy.** Failure labels carry only harness-owned names, indexes and counts. Library logging is silenced during the replay, so transcripts never reach pytest output. Skipping when the clips are absent works through `BACKGROUND_REPLAY_ROOT`, as Codex's hidden-files run showed.

**Checks I ran.**
- The module: 21 passed in 18.9 s.
- Full two-phase check: ordinary 11,170 passed, 4 skipped, 0 failed (9 min 57 s); timing 194 passed (5 min 28 s).
- Runtime diff from `e0e18b68` is empty.

**Limits of this evidence** (none of them blocks):
- Smart Turn is off, so the stop strategies are not DEMO's pair. Step 5e brings Smart Turn in.
- The bot config uses `saaras:v3`; DEMO runs `saaras:v4` with key terms, which affect only the handshake.
- The bot's audible edges come from the recording's bot channel: −45 dBFS, with a 120 ms release.
- The clips are 20 short windows: five audible legacy accepts in all, and no candidate-only decision.

**Result.** Parity holds for every clip in the production mode, which is the precondition for comparing enforce against legacy later on the same harness.

### Step 5e: report (Codex)

**READY FOR REVIEW.** All four items passed on `turn-ownership-audio-quality` at handover `5e12af78`. With Smart Turn on, legacy and shadow matched on every clip. The model triggered the brain's short circuit on five clips. The concurrent calls also matched their standalone runs.

| Logical change | File | Evidence |
| --- | --- | --- |
| Smart Turn replay | `tests/unit/test_turn_shadow_production_mode.py` | The `hi-IN` call builds `EndpointReportingSmartTurnStrategy` with the real `SharedSmartTurnAnalyzer`, followed by `FinalBoundedTurnStopStrategy`. Both policies record one enabled `smart_turn_gate` with reason `auto_supported_language` per clip. The virtual-loop shim runs the SDK's segment processing inline, clears on `COMPLETE`, and returns the state and metrics. The 20 Smart Turn off pairs from Step 5d also pass. |
| Admission fallback | Same test module | On `incident_later`, `TURN_POLICY=enforce` produced exactly one `turn_policy_fallback` with `requested=enforce`, `effective=legacy` and reason `policy_not_available`. There was no shadow sink. The ordered output matched plain legacy. Recorder events matched after excluding the admission/fallback events and top-level `at`. |
| Tenant overrides | Same test module | A custom telephony profile set `barge_in_min_words=3` and `start_secs=0.8` s. The latter changes the duration of speech Silero needs before declaring onset. Both policies read back the values from `WordConfirmedBargeInStrategy._min_words` and the VAD analyzer's `params.start_secs`. Each fingerprint differed from the default for the **same** policy. Both override pairs passed every 5d parity check. |
| Concurrent mode isolation | Same test module | A recorded `local_legacy_sarvam` call and the synthetic `segmented` greeting, reply and interruption exchange overlapped on one `VirtualLoop`. Push times verified overlapping media. A test-only counter assigned disjoint even/odd sequences to SDK IDs, class counters and deterministic UUIDs in the two task contexts. Each solo rerun used its original sequence. Frame IDs stayed in the comparisons. |
| Step tracking | `docs/TURN_OWNERSHIP_AND_AUDIO_QUALITY_PLAN_2026-12-06.md` | Section 6 board and this report. |

**Smart Turn results per clip.** The counts come from the final module run's `smart_counts` properties. Gate and short-circuit counts are per policy. These were the only `smart_turn_*` recorder event kinds observed. The remaining columns count shadow records, with paired outcomes in the order shown. Every other decision outcome had zero records.

| Clip ID | `smart_turn_gate` | `smart_turn_short_circuit` | Interrupt `agree_continue / legacy_accept_no_veto` | End of thought `same / unknown` | Guidance `understood / excluded` | Recovery `agree` |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| `incident_later` | 1 | 0 | 0 / 1 | 1 / 0 | 0 / 0 | 0 |
| `incident_now_1` | 1 | 0 | 0 / 0 | 1 / 0 | 0 / 0 | 0 |
| `incident_now_2` | 1 | 0 | 1 / 0 | 0 / 0 | 0 / 0 | 0 |
| `incident_identity` | 1 | 1 | 0 / 0 | 1 / 0 | 0 / 0 | 0 |
| `incident_yes` | 1 | 0 | 0 / 0 | 1 / 0 | 0 / 0 | 0 |
| `incident_tomorrow` | 1 | 1 | 0 / 0 | 1 / 0 | 0 / 0 | 0 |
| `incident_soft_ok` | 1 | 1 | 0 / 0 | 1 / 0 | 0 / 0 | 0 |
| `recent_normal_1` | 1 | 0 | 1 / 1 | 0 / 1 | 1 / 0 | 0 |
| `recent_normal_2` | 1 | 0 | 0 / 0 | 1 / 0 | 0 / 0 | 0 |
| `start_incident` | 1 | 0 | 1 / 0 | 0 / 0 | 0 / 0 | 0 |
| `start_quiet` | 1 | 0 | 2 / 0 | 1 / 0 | 0 / 0 | 0 |
| `start_hello` | 1 | 0 | 1 / 0 | 0 / 0 | 0 / 0 | 0 |
| `start_latest` | 1 | 0 | 0 / 0 | 1 / 0 | 0 / 0 | 0 |
| `soft_recent_1` | 1 | 0 | 1 / 1 | 0 / 1 | 1 / 0 | 0 |
| `soft_recent_2` | 1 | 0 | 0 / 0 | 0 / 0 | 0 / 0 | 0 |
| `soft_overlap` | 1 | 0 | 1 / 0 | 0 / 0 | 0 / 0 | 0 |
| `overlap_words` | 1 | 0 | 1 / 0 | 2 / 0 | 1 / 0 | 0 |
| `overlap_no` | 1 | 0 | 1 / 1 | 0 / 1 | 1 / 0 | 0 |
| `continuous_review_1` | 1 | 1 | 9 / 1 | 3 / 1 | 1 / 3 | 3 |
| `continuous_review_2` | 1 | 1 | 1 / 0 | 3 / 0 | 2 / 0 | 0 |
| **Total** | 20 | 5 | 20 / 5 | 17 / 4 | 7 / 3 | 3 |

Each policy received 4,064 caller frames. The independent push audit matched all 21 VAD spans and all five audible legacy interruptions to the corresponding shadow records. Every sink saw terminal with zero errors, dropped records and open comparisons. These are offline parity measurements. Inline inference on a virtual clock does not measure deployment latency.

**Tenant profile results.** The `override_counts` properties compare legacy accepts by audible generation and push timestamp. One accept disappeared on each clip under the combined override. The experiment does not attribute the difference to either field individually or establish caller intent.

| Clip ID | Default accepts | Custom accepts | Appeared | Disappeared |
| --- | ---: | ---: | ---: | ---: |
| `incident_later` | 1 | 0 | 0 | 1 |
| `overlap_no` | 1 | 0 | 0 | 1 |

**Concurrent and standalone results.** The `concurrent_counts` property gives the counts below. Both calls matched their own solo frame sequence, payloads, recorder events (including admission, with only top-level `at` removed), and complete ordered shadow records. For each sink, every record carrying a mode named its own mode. Every recorded frame ID and broadcast sibling ID appeared in that worker's independent first-push audit. The workers' observed frame-ID sets were disjoint. Both sinks saw terminal with zero errors, dropped records and open comparisons.

| Mode | Output frames | Recorder events | Shadow records | Distinct referenced frame IDs |
| --- | ---: | ---: | ---: | ---: |
| `local_legacy_sarvam` | 137 | 17 | 13 | 20 |
| `segmented` | 46 | 21 | 20 | 26 |

**Checks.** The XML and the empty replay root were in the same temporary directory outside the repository.

| Command | Result |
| --- | --- |
| `env/bin/python -m pytest -q --tb=no --show-capture=no -o junit_family=legacy --junitxml=/tmp/turn-5e-review-OBQnroCG/final-counts.xml tests/unit/test_turn_shadow_production_mode.py` | 45 passed in 52.04 s, one dependency deprecation warning. |
| `BACKGROUND_REPLAY_ROOT=/tmp/turn-5e-review-OBQnroCG/empty env/bin/python -m pytest -q -rs --tb=no --show-capture=no tests/unit/test_turn_shadow_production_mode.py` | 45 skipped with the private-files-absent reason in 1.99 s, one dependency deprecation warning. |
| `env/bin/python -m pytest -q --tb=no --show-capture=no tests/unit/test_turn_shadow.py tests/unit/test_background_replay.py tests/unit/test_shadow_subscription.py tests/unit/test_smart_turn*.py tests/unit/test_core_ratchet.py` | 106 passed in 8.93 s, three dependency deprecation warnings. The glob selected `test_smart_turn.py` and `test_smart_turn_short_circuit.py`. |
| `git diff --stat 5e12af78 -- voice_runtime/` | Empty. |
| `git diff --check` and `git diff --cached --exit-code` | Both clean. The rule 6 source-reader search found no additional test for the two changed files. |

Only the harness and this plan have unstaged changes. Claude's full two-phase review remains pending.

### Step 5e: review (Claude)

**APPROVED.** Commit `a83261f8` (harness extension).

**What the extension adds.** The Step 5d parity test is unchanged in what it runs (Smart Turn off). The extension adds four tests on the same harness:
- Smart Turn parity on all 20 clips, with the real model inline and both production stop strategies;
- unsupported-policy fallback;
- tenant overrides on two clips;
- two calls in parallel.

**How it was checked.** Every check reads its evidence independently:
- override values are read back from `WordConfirmedBargeInStrategy._min_words` and the VAD analyzer's `start_secs`;
- the parallel test confirms overlapping media on the shared clock;
- frame-ID provenance comes from each worker's own push audit;
- each concurrent call's shadow records equal its solo run.

The deterministic disjoint ID sequences for concurrent calls are test-only.

**Checks I ran.**
- The module: 45 passed in 44.6 s.
- Full two-phase check: ordinary 11,194 passed, 4 skipped, 0 failed (10 min 24 s); timing 194 passed (5 min 32 s).
- Runtime diff from `5e12af78` is empty.

**Notes.**
- The override experiment shows that a stricter profile removes one legacy interruption on each of the two clips. Codex reports it correctly as combined: the experiment does not attribute the effect to either field, and it establishes no caller intent.
- Smart Turn short-circuited five clips, with parity intact. On a virtual clock, inline inference says nothing about latency.

**Where this leaves the plan.** Item 1 of addendum §6, mode and transport wiring for legacy and shadow, is now covered in the production mode, including admission fallback, a tenant override and another mode in parallel. Its enforce half needs enforce code.

The other items need either enforce code or the owner's data:
- **Item 2, matched pairs.** The ledger already has event-only veto injections from Step 4. Discrimination needs labeled aligned audio, and no veto producer runs at all.
- **Items 3 and 4, endpoint races and output effects.** They are defined against enforce.
- **Item 5, held-out calls.** It needs labels, the owner's margins, and controlled calls.

This is the second stop for owner decisions; see the summary to the owner.

### Owner decisions after Step 5e (2026-12-07)

The owner answered two questions in the question dialog.

1. **"Start 6a, Hello rule fixed."** Codex writes Step 6a (local Silero + legacy Sarvam) in reviewed sub-steps.
   - **Never admitted.** Enforcement is admitted for no real call. The admission keeps refusing `enforce` (`policy_not_available`) until the mode qualifies under §7 and the owner decides on promotion. Tests reach enforce only through a test-only path that no setting or environment variable can open.
   - **Rule S is amended** as recorded in §3.2: contact checks never stop the bot; directed stop/wait words do; short answers do only for the presented ask.
2. **Recordings: "Yes, copy them."** Read-only copies of the DEMO shadow calls' stereo recordings may live on this machine under `storage/tmp/` (git-ignored, never committed or shared).
   - Claude copied the 34 shadow calls recorded up to 16:10 IST: 88 MB, sha256 verified against DEMO, file mode 0600.
   - They are in `storage/tmp/turn_shadow_demo/recordings/<tenant>/<session>.wav`, with `index.tsv` mapping each call id to its file.
   - Seven of them began after the 14:36 IST export. Under the Step 5c review rule they are holdout candidates, and no one has looked at their decisions.

The decisions on the §7 margins, the Twilio/Plivo/Telnyx termination owner and devices remain open (addendum §7).

### Step 6a1: report (Codex)

**READY FOR REVIEW.** The shadow candidate distinguishes a directed stop, a contextual answer and a contact check. A contact check can overrule a transcript-based legacy cut in the comparison only when the pair contains at least one final or interim and every such observation through the first accept is classified as contact. The production-mode replay confirmed legacy/shadow output and recorder parity. Admission continues to refuse enforcement on real calls.

| Logical change | Files | Evidence |
| --- | --- | --- |
| Candidate classification and interruption comparison | `voice_runtime/turn_context.py`, `voice_runtime/turn_decisions.py`, `voice_runtime/turn_shadow.py`, `shared/orchestration/lang/{base,en,hi}.py`, new `tests/unit/test_turn_contact_rule.py` | The directed-stop pattern is compiled in `turn_decisions.py` from the two language packs. A consistency test checks the words, punctuation, case normalization and near misses against the real brain method. The snapshot gives the hearing-probe answer precedence over contact. The pure decision helper retains the old `attention` alias for direct callers. The ledger stores classes and push timestamps, freezes the evidence at accept and can read the arbiter reason later. Mixed input, missing evidence, sustained VAD and bot-stopped reasons keep their original scoring. A contact push received after accept cannot retroactively change it, even at the same timestamp. |
| Reporting, labeling and cutoff | `scripts/turn_shadow_calls_report.py`, new `tests/unit/test_turn_shadow_report_holdout.py` | The public allowlists include `overruled` and `legacy_accept_overruled`. An overruled row is selected for labeling. A genuine-interrupt label counts as a candidate miss. Backchannel, background and echo labels count as a false cut removed. Tests cover both report formats, a CLI cutoff override, both hash buckets, and calls on either side of the cutoff. |
| Public DEMO evidence and step tracking | `docs/turn_shadow/demo/report.json`, `docs/turn_shadow/demo/report.md`, this plan | Rebuilt the two public reports from the existing 27-call export. The earlier reviews and parent Step 6a board row are preserved. |

**Cutoff and historical totals.** Holdout eligibility uses the export's `started_at`. Only a known start strictly after `2026-12-07T09:06:00Z` goes through the existing hash split. A call at the exact cutoff, or with a missing or unzoned start, stays in tuning. The cutoff appears in both reports.

| Measure | Before | After |
| --- | ---: | ---: |
| Included / exported | 27 / 27 | 27 / 27 |
| Tuning / holdout calls | 13 / 14 | 27 / 0 |
| Tuning / holdout labeling rows | 0 / 2 | 2 / 0 |
| Interruption / end-of-thought / guidance / recovery decisions | 124 / 338 / 146 / 5 | 124 / 338 / 146 / 5 |
| Matched / audible legacy cuts | 56 / 56 | 56 / 56 |

The 124 historical interruption outcomes comprise 67 `agree_continue`, 51 `legacy_accept_no_veto`, 5 `agree_accept` and 1 `v2_only_accept`. The two selected rows are one `v2_only_accept` and one `earlier` endpoint, both unlabeled. An independent comparison of the regenerated JSON against its handover version verified every per-mode total and every per-call field other than the split. These calls contain decisions recorded under the former rule. The export supplies zero holdout calls and no measured real-call rate for the new overrule.

**Checks on the handover tree plus the unstaged change** (Pipecat 1.13.0, sarvamai 0.1.35).

| Command | Result |
| --- | --- |
| `env/bin/python -m pytest -q --tb=no --show-capture=no tests/unit/test_turn_contact_rule.py tests/unit/test_turn_shadow_report_holdout.py tests/unit/test_turn_decisions.py tests/unit/test_turn_shadow.py tests/unit/test_turn_shadow_summary.py tests/unit/test_turn_shadow_calls_report.py tests/unit/test_shadow_subscription.py tests/unit/test_core_ratchet.py tests/unit/test_core_purity.py tests/unit/test_pipecat_112_followups.py` | 260 passed, including 57 new cases. Three dependency deprecation warnings. The source-reader checks include the decision/context AST checks, the runtime source scan and the language-pack core guard. |
| `env/bin/python -m pytest -q --tb=no --show-capture=no tests/unit/test_turn_shadow_production_mode.py` | All 45 tests passed with the 20 private WAVs present. One dependency deprecation warning. The harness checked its manifest digests. |
| `env/bin/python -m tests.golden.brain.record --check`, `env/bin/python -m tests.golden.assembly.record --check`, `env/bin/python -m tests.golden.reply.record --check`, `env/bin/python -m tests.golden.dialog.record --check` | All four byte comparisons passed with `TURN_POLICY` unset and again with `TURN_POLICY=shadow`. All eight commands exited 0. |
| `git diff --stat cefe20f8 -- voice_runtime/brain.py`, `git diff --check`, `git diff --cached --exit-code` | All produced empty output. No existing test changed. |

The initial direct word pattern triggered the core ratchet's limit on new Indic literals. Moving the spellings into the registered language packs resolved it with the original test and baseline intact.

The public report rerun used the same builder and public writer as the CLI. Only the two public artifacts were written. The private worksheet and subsequent calls were left untouched.

```python
import json
from pathlib import Path
from scripts import turn_shadow_calls_report as reports

source = Path("storage/tmp/turn_shadow_demo/calls")
documents = (json.loads(path.read_text()) for path in sorted(source.glob("*.json")))
report, _ = reports.build_report(documents, {})
reports.write_public_report(Path("docs/turn_shadow/demo"), report)
```

All changes are unstaged on `turn-ownership-audio-quality` at `cefe20f8`. Claude's full two-phase review is pending.

### Step 6a1: review (Claude)

**APPROVED.** Commits:
- `8f101020`: refined class, rule and overrule, with tests;
- `0b9cfa03`: report tool;
- `3206eb61`: the rebuilt DEMO report.

**Rule.** It matches the amended §3.2. The refined class keeps the brain's own branch order: directed stop, then answer (including a hearing-probe presence reply), then contact. An `"attention"` that matches none of them becomes `None`, never a stop. `short_word_decision` keeps the documented `"attention"` alias, and the existing tests are unchanged.

**Overrule.** The evidence is frozen at the first legacy accept. A contact observation pushed after the accept, even at the same timestamp, cannot change it. Accepts on sustained VAD or a bot stop are never overruled.

**Deviation, accepted.** The text asked for the directed-stop words as a literal in `turn_decisions.py`. That trips the core purity ratchet on new Indic literals, so Codex put the words in a new `directed_stop_words` field of the language packs, as the repository's word-category convention expects. The field is additive and empty by default; no existing word set changed. `DIRECTED_STOP` is compiled from those packs. The consistency test checks words, punctuation, case and near misses against the real `ConversationBrain._short_barge_in_context`.

**Checks I ran.**
- The four `--check` commands, byte-identical under both selectors.
- Full two-phase check: ordinary 11,251 passed, 4 skipped, 0 failed (23 min 31 s on a loaded machine); timing 194 passed (5 min 38 s).
- Integration: 12 failed, 1,063 passed: the eleven known failures plus `test_post_call_memory.py::TestProcessing::test_llm_failure_retries_then_fails_with_fallback`. That test passes alone. Over five reruns of its whole file, four runs passed and one run failed four of its tests in 86 s. It is flaky and environment-bound, and the post-call code touches neither the language packs nor the turn modules. Pre-existing, outside this plan.

**What the DEMO report can and cannot show now.** All 27 calls are tuning under the cutoff, and their decisions were recorded under the former rule. The overrule therefore has no real-call count yet. It needs the new code on DEMO, which is a deployment for the owner to decide on. Note for that decision: after the next deployment the DEMO shadow will record `legacy_accept_overruled` wherever legacy cuts a greeting on a pickup "Hello", which is exactly the case the owner raised.

### Step 6a2: report (Codex)

**READY FOR REVIEW.** Extracting the two recovery bodies reduced `voice_runtime/brain.py` from 11,772 to 11,700 lines. The 72 freed lines are reserved for Step 6a3. The ratchet baseline retains its 11,772-line ceiling.

| Logical change | Files | Evidence |
| --- | --- | --- |
| Legacy recovery extraction and pins | `voice_runtime/brain.py`, new `voice_runtime/turn_recovery.py`, new `tests/unit/test_turn_recovery_delegation.py` | The brain retains both signatures and docstrings. Each wrapper awaits its module function with the same instance. Tests cover both boolean results of missing-final recovery and the interrupted-reply method's `None` contract. Calls inside the extracted functions still dispatch through the brain instance. |
| Step tracking | This plan | Section 6 board row and this report. |

**Source verification.** The handover copy of `brain.py` matched the bytes at `cefe20f8`. The tests hash the dedented source after each new function's signature, including comments, internal blank lines and the final newline. The reference hashes use the original inclusive line ranges and rename only the standalone `self` identifier.

| Extracted function | Original lines at `cefe20f8` | Verified SHA-256 |
| --- | --- | --- |
| `resume_missing_stt_final` | 5283–5330 | `00b3b9b220acc3bf65c4eea3bd84757f5f4e93870883161c5e76accdf2c7f311` |
| `maybe_resume_interrupted_reply` | 5994–6020 | `e5a7c59a5bc2fab499e36889c5afd6f35f87a43b254c52e998e69b1c2bc610b5` |

A separate whole-file comparison against `f6cb6ba9` verified that the brain diff consists of one import and the two specified delegating lines replacing the original bodies. `ConversationBrain` has 267 direct methods. The sources of `_handle_turn` (776 lines) and `process_frame` (79 lines) matched the handover exactly.

| Command | Result |
| --- | --- |
| `env/bin/python -m pytest -q --tb=short --show-capture=no tests/unit/test_turn_recovery_delegation.py tests/unit/test_demo_call_runtime_regressions.py tests/unit/test_brain_unheard_reply.py tests/unit/test_turn_shadow.py tests/unit/test_core_ratchet.py tests/unit/test_core_purity.py tests/unit/test_pipecat_112_followups.py` | 112 passed, including five new cases and the rule 6 runtime source scan. Three dependency deprecation warnings. |
| `env/bin/python -m pytest -q --tb=no --show-capture=no tests/unit/test_turn_shadow_production_mode.py` | 45 passed with all 20 private clips present. One dependency deprecation warning. |
| `env/bin/python -m tests.golden.brain.record --check`, `env/bin/python -m tests.golden.assembly.record --check`, `env/bin/python -m tests.golden.reply.record --check`, `env/bin/python -m tests.golden.dialog.record --check` | All eight runs were byte-identical with `TURN_POLICY` unset and with `TURN_POLICY=shadow`. Each selector checked 300 understanding cases, 15 identity re-asks, 200 assemblies, 134 replies and 232 dialogs. |
| `wc -l voice_runtime/brain.py` | 11,700. |
| `git diff --stat f6cb6ba9 -- voice_runtime/` | Tracked runtime diff lists only `brain.py`, with 3 insertions and 75 deletions. `git ls-files --others --exclude-standard -- voice_runtime/` lists only `turn_recovery.py`. Its separate `git diff --no-index --stat` against `/dev/null` shows 82 added lines. |
| `git diff --check` and `git diff --cached --exit-code` | Both clean. |

All changes are local and unstaged on `turn-ownership-audio-quality` at `f6cb6ba9`. Claude's full two-phase review is pending.

### Step 6a2: review (Claude)

**APPROVED.** Commit `0897579c`.

**Diff.** The brain diff is exactly the text's: one import, two one-line delegates, and the 75 body lines removed. `brain.py` goes from 11,772 to 11,700 lines and keeps 267 methods. `_handle_turn` and `process_frame` are untouched, and the ratchet baseline is kept as the text says.

**Verbatim move, checked independently.** I took lines 5283–5330 and 5994–6020 from `git show cefe20f8:voice_runtime/brain.py`, dedented them and renamed `self` to `brain`. Their SHA-256 equal the values pinned in `tests/unit/test_turn_recovery_delegation.py`, and that test checks the new module against the same values. The delegation test checks that each brain method awaits its function with the brain itself and returns its result.

**Checks I ran.**
- The four `--check` commands, byte-identical under both selectors.
- Full two-phase check: ordinary 11,256 passed, 4 skipped, 0 failed (11 min 5 s); timing 194 passed (5 min 25 s).
- Integration: exactly the eleven known failures. The flaky post-call memory test passed this time.

**Change to the 6a plan.** The hook sites are the most delicate part of 6a, so the split now puts a design note first (6a3), reviewed against the code, before any hook is written (6a4). The later sub-steps are renumbered (§11, Step 6a split).

### Step 6a3: report (Codex)

**READY FOR REVIEW.** The [hook design note](TURN_OWNERSHIP_PORT_6A.md) and its board link are the single documentation change at handover `360434ba`. The note maps the brain-facing calls, grant origins, allow/deny effects, legacy pins and proposed fake-port cases to 52 checked source locations.

**Implementation finding.** The direct placement costs an estimated 86 lines against 72 available. The no-response latch is the first over-budget site. A dispatch can yield before taking the pending segments, and a workflow transfer can yield before queuing its control. Checking only the addendum's late anchors cannot protect those effects. The note identifies the remaining ownership gaps and proposes a revision-owned dispatch coordinator for review. A safe in-budget implementation has not been established.

**Checks on the local branch.**

- `env/bin/python -m pytest -q tests/unit/test_core_ratchet.py` — 2 passed.
- The following command reads the verifier from the note and checks the quoted statements, exact locations, method spans and line-cost total against the committed blob. Output follows.

```sh
awk '/^```python$/{copy=1;next} /^```$/{copy=0} copy' docs/TURN_OWNERSHIP_PORT_6A.md | env/bin/python -
```

```text
360434ba: 52 anchors, each occurs exactly once at its stated location
brain: 11700 lines, 267 methods, _handle_turn 776, process_frame 79
direct layout: +86 lines; allowance 72; excess 14
```

- Rule 6 search of `tests/` for source-reading tests and the two document names found no test reading either document.
- `git diff --stat 360434ba -- voice_runtime tests`, `git diff --cached --stat` and `git diff --check` produced no output.
- `git status --short` showed only these two paths.

```text
 M docs/TURN_OWNERSHIP_AND_AUDIO_QUALITY_PLAN_2026-12-06.md
?? docs/TURN_OWNERSHIP_PORT_6A.md
```

### Step 6a3: review (Claude)

**The note is APPROVED as a design record. Implementation of 6a stops here for an owner decision**, as addendum §5 requires when the hooks do not fit.

**Checked independently.** I ran the note's verifier on the base: 52 anchors, each exactly once at the stated line; 11,700 lines and 267 methods; `_handle_turn` 776; `process_frame` 79; direct layout +86 against 72 allowed. I read `_consume_pending_turn` at the base. It awaits `_cancel_finalize`, `_stop_backchannel_monitor` and, on the straggler path, a cancel and a rollback, and only then joins and clears the **shared** `_pending_segments` buffer. Segments that arrived during those awaits are taken with it.

Legacy is not lossy here: it merges them into one turn. But a deny-capable design that checks only at entry, after identifier recovery and before spawn would drop a newer caller's words. The note's counterexample is correct.

**What the note establishes.**
1. The addendum's direct-hook layout costs at least 86 brain lines against 72, before the race fixes it lists.
2. Per-boundary checks inside the brain cannot by themselves protect dispatch, transfer latches or SDK-side interruption. Those need ownership outside the brain: a revision-owned dispatch coordinator, grants bound at the origin and carried across SDK queues, and media-side fences.
3. No safe in-budget implementation exists today.

**Options for the owner.**
- **(a)** Approve a structural redesign: the dispatch coordinator, with a new line count and race tests, before any hook.
- **(b)** Approve more ratchet room in `brain.py`, which on its own does not remove the races.
- **(c)** Stop 6a here. Keep shadow as the evaluation tool, and handle concrete behavior asks, such as the pickup "Hello" rule, as targeted legacy changes.

The reviewer's recommendation goes to the owner with the summary.

### Owner decisions after the 6a3 note (2026-12-07)

The owner answered two questions in the question dialog.

1. **"Pause 6a."** The new engine is not built further for now. The 6a3 design note, the shadow ledger and the production-mode harness stay on record. 6a resumes only on a new owner decision, for example once recordings and controlled test calls show the benefit of an echo or TV veto. Real-line shadow keeps measuring on DEMO.
2. **"Yes, change legacy."** Codex makes the targeted live-path change: a lone contact check never stops the bot, while directed stop/wait words and real answers still do. Step L1 above. It is built and tested locally; deployment stays the owner's decision.

### Step L1: report (Codex)

**BLOCKED at handover `a7af6cf3`.** The [Hello parameter in test_strategy_uses_actual_brain_hearing_context](../tests/unit/test_barge_in_short_finals.py#L207) supplies `("Hello", False, True)`. With the bot audibly asking a workflow question, that case sends a lone Hello final through the strategy using the brain's actual context callback. It requires both `ProcessFrameResult.STOP` and an awaited user-turn start. L1 requires `CONTINUE` and no start in this case.

Item 4 permits editing only `test_hello_requests_attention_without_becoming_an_answer`. The parameter above belongs to a separate test in the same file and triggers the explicit stop condition. To unblock L1, the step text would also need to authorize changing the expected interruption for this Hello parameter to false.

**Checks.** `env/bin/python -m pytest -q --tb=short 'tests/unit/test_barge_in_short_finals.py::test_strategy_uses_actual_brain_hearing_context[Hello-False-True]'` passed on the unchanged handover (1 passed, 1 dependency warning). `git diff --stat a7af6cf3 -- voice_runtime/brain.py` produced no output.

**Change scope.** Only the board row and this report changed. Work stopped before implementation, edits to tests, the remaining suites or golden checks. All changes are unstaged.

### Step L1: unblock (Claude)

**Decision: the reviewer resolves the block. The owner's decision already covers it.** Codex was right to stop.

`test_strategy_uses_actual_brain_hearing_context[Hello-False-True]` runs a lone "Hello" through the arbiter with the brain's real context callback, while the bot asks a workflow question, and expects the cut. That is the old behavior the owner reversed: a lone contact check never stops the bot. Its sibling cases (`हाँ` unheard: no cut; `नहीं` heard: cut) pin the answer rule, which L1 keeps.

Item 4 of the step text now authorizes exactly this parameter change, `("Hello", False, True)` → `("Hello", False, False)`, besides the first authorized edit. The test's own assertion that acquiring the floor runs no business logic stays. The row is back to `TODO`.

### Step L1: report (Codex)

**READY FOR REVIEW.** All eleven specified contact phrases held the floor for the bot, as both interims and finals. None confirmed an interruption, including on repeated updates or a subsequent frame past the sustained-VAD deadline. A content-bearing final in the same speech episode still confirmed. The five specified directed-stop finals (including `बस`) and a heard-question `haan` kept their original confirmation reasons.

| Logical change | Files | Evidence |
| --- | --- | --- |
| Hold contact-only transcripts while the bot is speaking | `voice_runtime/barge_in.py`, `voice_runtime/pipeline.py` | The strategy uses the existing `contact_check_only` predicate before its word, stability and context checks. A match clears interim evidence, suppresses the duration fallback for this speech and calls the optional zero-argument hook. The assembled pipeline recorded one `barge_in_contact_check_held` per matching frame, with only kind and timestamp. |
| Regression coverage for the changed decision | New `tests/unit/test_barge_in_contact_checks.py`; two authorized changes in `tests/unit/test_barge_in_short_finals.py` | The new cases cover contact, sustained speech, hums, stable interims after a hold, directed stops, answers, pipeline recording and opening playback. The renamed Hello test now expects CONTINUE, no reason and no user start. The real-context table changes only the Hello parameter to false. |
| Step tracking | This plan | Updated the board and added this report after the unblock note. |

**Opening and scope.** The brain-level test used the existing held-segment guard and an in-memory workflow. During an audible opening, the real strategy held the Hello final. The brain buffered it and dropped it as stale at bot stop. The original greeting marker completed once, with no interruption, recovery or generated reply to the Hello. The next `haan` filled the authored identity slot and advanced to the next question. The stale-drop path depends on `held_segment_guard_enabled`; the channel defaults are off. L1 acts when a contact transcript reaches the word-confirmed strategy. A provisional VAD pause, or a duration-based cut that happened before STT supplied text, remains possible.

**Checks on local handover `89c69652`.** The search covered `tests/` for `contact|pickup|hello|attention`. All keyword-matched unit test files ran. The category test named `test_a_contact_check_may_cut_the_bots_speech_with_one_word` asserts lexical classification only. Recovery fixtures that inject an interruption and shadow fixtures that inject a legacy decision still passed. Other matches such as API contact fields, sample upload bytes and opt-in real-provider eval data do not exercise this arbiter.

| Command or selection | Result |
| --- | --- |
| `env/bin/python -m pytest -q --tb=short --show-capture=no tests/unit/test_barge_in_contact_checks.py tests/unit/test_barge_in_short_finals.py` | 66 passed. |
| `env/bin/python -m pytest -q --tb=no --show-capture=no tests/unit/test_turn_shadow_production_mode.py tests/unit/test_background_replay.py` | 86 passed, zero skipped. All 20 private clips were available. |
| `env/bin/python -m pytest -q --tb=no --show-capture=no -m 'not timing'` with the 100 files described below | 4,449 passed. The complementary `-m timing` invocation deselected all 4,449 (pytest exit 5). This file set contains no timing-marked cases. |
| `env/bin/python -m pytest tests/golden -q --tb=no --show-capture=no` | 2,674 passed. |
| `env/bin/python -m tests.golden.{brain,assembly,reply,dialog}.record --check` (one module per invocation) with `TURN_POLICY` unset and again with `TURN_POLICY=shadow` | All eight checks passed byte-identically. Each selector checked 300 understanding cases, 15 identity re-asks, 200 assemblies, 134 replies and 232 dialogs. No recording changed. |
| `git diff --stat a7af6cf3 -- voice_runtime/brain.py`, `git diff --stat 89c69652 -- tests/golden`, `git diff --cached --stat`, `git diff --check` | All produced no output. |

The 100-file set is the union of `rg -il 'contact|pickup|hello|attention' tests/unit -g 'test_*.py'` and the `test_*.py` files for `barge_in`, `barge_in_interims`, `barge_in_hybrid`, `barge_in_background`, `turn_shadow`, `pipecat_112_followups`, `core_purity`, `core_ratchet`, `brain_workflow_routing`, `hold_wait_handling`, `pending_ask` and `brain_hybrid_intents`, excluding the separately run production-mode replay. This includes the pickup, November recovery and contact-rule suites and the rule 6 source readers. All changes are local and unstaged on `turn-ownership-audio-quality`.

### Step L1: review (Claude), first round

**CHANGES REQUESTED: one gap.** The arbiter change is right: minimal, placed before both word rules, text-free evidence, exactly the two authorized test edits, `brain.py` untouched. The gap is what happens **after** the greeting at the schema default.

- **The guard's default.** `held_segment_guard_enabled` (`shared/turn_detection.py`) defaults to **0** on browser and telephony. `brain.py` drops a stale held short text at reply end only under that guard: `if self._held_segment_guard and self._drop_stale_held_short_text(): return`, about line 2265. The new opening test sets `brain._held_segment_guard = True`.
- **What I ran.** On a scratch copy of that test with the guard **off** (outside the repository): the pickup "Hello." was held, then dispatched when the greeting ended (`pickup_hello_answered`). The bot spoke the identity question a second time, right after the greeting had asked it: spoken = [greeting ending "क्या मेरी बात Gaurav जी से हो रही है?", "क्या मेरी बात Gaurav जी से हो रही है?"].
- **Why it matters.** Before L1 the caller heard a stutter and a full replay. After L1, at the default, the caller hears the question twice. The owner's rule says the check is not taken as an answer, and that should hold for every tenant, not only those with the guard on.

**Requested change.**
1. **`voice_runtime/brain.py`, at that reply-end check.** Apply the existing stale-held drop to contact-only held text as well, whatever the tenant guard: `if (self._held_segment_guard or _contact_check_only_reply(" ".join(self._pending_segments))) and self._drop_stale_held_short_text(): return`. `_contact_check_only_reply` is the brain's existing import of `contact_check_only`. Format it as the file's style requires. Nothing else in the brain changes. `_drop_stale_held_short_text` keeps all its rules: the hearing-probe exception, identifier capture, the multi-word exemption, the age windows, and the hub/unheard re-ask. Report the new line count, which must stay ≤ 11,772.
2. **New tests, with the guard off:**
   - A pickup "Hello." during the opening that the greeting outlasts is dropped (`stale_held_short_dropped`), the greeting plays once, no second question is spoken, and a following "haan" answers the identity question.
   - A contact check said within the held-short window before the greeting ends keeps today's dispatch (`pickup_hello_answered`); pin what is spoken.
   - A non-contact short held text ("haan") keeps its exact current path with the guard off.
3. **Goldens.** Run the four `--check` commands. If any recording changes, do not re-record. Report the cases and first differing lines.

Everything else in the first round stands. Full check of the first-round tree, alone on the machine: four `--check` commands byte-identical under both selectors; ordinary 11,291 passed, 4 skipped, 0 failed (11 min 23 s); timing 194 passed (5 min 27 s); integration exactly the eleven known failures.

### Step L1: report (Codex), second round

**READY FOR REVIEW.** At the schema default, a pickup “Hello.” held early in the opening is now dropped when the greeting finishes. The caller hears the identity question once and can answer it with the next “haan”.

**Logical change.** At reply end, `ConversationBrain._on_bot_stopped_speaking` now calls the existing stale-held policy if the tenant guard is enabled or the joined pending segments are contact-only. All age limits, exemptions and workflow re-ask decisions still run in `_drop_stale_held_short_text`. This condition is the sole change in `voice_runtime/brain.py`. The three added guard-off cases are in the first round's new `tests/unit/test_barge_in_contact_checks.py`. This plan contains the board update and report.

| Held final with guard off | Observed outcome after the fix |
| --- | --- |
| “Hello.” aged 5 s before greeting end | One greeting, one `stale_held_short_dropped`, no pickup dispatch. The following “haan” fills the identity slot and advances to the next question. |
| “Hello.” aged 0.2 s before greeting end | One `pickup_hello_answered`. The bot speaks the greeting and then just the identity question, preserving the previous response to a recent contact check. |
| “haan” aged 5 s before greeting end | The held answer fills the identity slot once. The bot speaks the greeting followed by the authored introduction and next workflow question. |

**Verification.** Commands below used `env/bin/python`. Pytest file groups use Bash brace expansion.

| Command | Result |
| --- | --- |
| `-m pytest -q tests/unit/test_barge_in_contact_checks.py -k 'guard-off or with_guard_off'` | Before the fix, the stale “Hello.” case failed on an extra spoken identity question and both controls passed. After the fix, all 3 passed. |
| `-m pytest -q tests/unit/test_{barge_in_contact_checks,barge_in_short_finals,stale_held_short_text}.py` | 88 passed. |
| `-m pytest -q tests/golden tests/unit/test_{barge_in_interims,barge_in_hybrid,pickup_response_before_question,pickup_greeting_recovery,nov23_semantic_turn_recovery,turn_shadow,turn_contact_rule,pipecat_112_followups,core_ratchet,core_purity,brain_workflow_routing,hold_wait_handling,pending_ask,brain_hybrid_intents}.py` | 3,170 passed, including the fast check and rule 6 source readers. |
| `-m pytest -q --tb=no --show-capture=no tests/unit/test_{background_replay,turn_shadow_production_mode}.py` | 86 passed, zero skipped, all 20 private clips available. |
| `-m tests.golden.<suite>.record --check` for `brain`, `assembly`, `reply` and `dialog`, each with `TURN_POLICY` unset and with `TURN_POLICY=shadow` | All eight checks byte-identical. No recording changed. |
| `wc -l voice_runtime/brain.py` and `git diff --stat 2668f0cf -- voice_runtime/brain.py` | 11,703 lines against the 11,772 ceiling. One hunk, four insertions and one deletion. |
| `git diff --check`, `git diff --cached --stat` and `git diff --stat 2668f0cf -- tests/golden` | All produced no output. |

The first-round arbiter, event wiring and two authorized test edits remain in the working tree. All changes are local and unstaged on `turn-ownership-audio-quality`.

### Step L1: review (Claude), second round

**APPROVED.** Commit `a725322f`: the arbiter, the pipeline event, the brain reply-end check, the new tests and the two authorized test edits.

**The brain change.** It is exactly as requested. At reply end, `_drop_stale_held_short_text` now also runs for a contact-only held text whatever the tenant guard, so all of its existing rules apply. `brain.py` is 11,703 lines, under the 11,772 ceiling, with 267 methods.

**The new tests pin three cases.**
1. A pickup "Hello" that the greeting outlasts is dropped, guard on and guard off. The greeting plays once and the identity question is spoken once. "haan" then answers it.
2. A "Hello" within the held-short window at the end of the greeting keeps today's question-only reply.
3. A stale held "haan" keeps its identity-answer path with the guard off.

**Checks I ran on the second-round tree, alone on the machine.**
- The four `--check` commands, byte-identical under both selectors. No golden was re-recorded.
- Ordinary phase: 11,294 passed, 4 skipped, 0 failed (9 min 52 s).
- Timing phase: 194 passed (5 min 24 s).
- Integration: 10 failed, all from the known list. The flaky admin session test passed this time.

**What changes on a real call once deployed.**
- **Pickup.** A caller who says "Hello" while the bot greets no longer cuts the greeting. The greeting plays once and the old "Hello" is dropped.
- **During a question.** A lone "hello?" or "suniye" over a question is held. Today's held-text rules then decide whether the question is asked again.
- **Unchanged.** Speech that the duration fallback catches before any transcript exists can still cut, as can "rukiye/ruko/stop/wait/bas", content and answers to the presented ask.
- **Counting it.** `barge_in_contact_check_held` events count how often the rule held the bot's speech. They carry no text.

Deployment to DEMO is the owner's decision.

### Real-line test call after L1 (owner, 2026-12-07; record by Claude)

**Deployment.**
- The owner pulled `49d457c7` on DEMO at 23:11:33 IST and restarted the four gateway instances at 23:11:56.
- `TURN_POLICY=shadow` stayed in place.
- At 23:13:14 the owner made a Haier test call: `cv_659305385d8d`, 121 s, `local_legacy_sarvam`, shadow admitted, summary saved, errors 0.
- Claude read it read-only and copied its recording to the private local folder, sha256 verified.
- The two earlier Haier calls at 23:07 ran on the old code.

**Tenant settings in effect.**
- `barge_in_require_transcript` = 1 and `barge_in_meaningful_words` = 3: the transcript-only floor.
- `held_segment_guard_enabled` = 1 and `unheard_reply_guard_enabled` on.

**What the recording and the events show.**

| Moment | What happened | Owner's rule |
| --- | --- | --- |
| Pickup "Hello" before the greeting's first audio | The greeting synthesis was interrupted at 0.0 s played. The pre-existing opening recovery restarted it, and it then played once. L1 was not involved, because the bot was not yet audible. | Kept. |
| Two-word go-ahead over the greeting | Held. | Kept. |
| Three-word go-ahead ("haan to bolo") over the greeting's identity question | Confirmed by word count. The greeting was cut 14.6 s in, near its end. | Missed. A go-ahead invites the bot to go on. Step L2. |
| Identity answer at the start of the re-ask | The caller self-identified 0.05 s after the rephrased identity question began. The question was cut 1.3 s in, and the unheard-reply guard treated the answer as a reaction to an unheard question (`unheard_reply_not_answered`, `early_cut`). The bot asked the same question again, and the caller had to answer twice. | Missed. The caller had already heard the identity question in the greeting. Step L3. |
| Lone directed stop ("rukiye") over a question | Held, because the floor grants no short final. The bot finished the question. The shadow candidate: `v2_only_accept`. | Missed. Step L2. |
| Two-word wait ("wait karo" in Devanagari) over a question | Held by the same floor. The live matcher would not recognize the phrase either. | Missed. Step L2. |
| Four-word repeated stop over the closing | Cut by word count. The closing was cancelled. | Kept. |

**Understanding defects in the same call, outside the turn arbiter.**
- After a hold, the caller's turn was a go-ahead plus "what are you saying?". It was classified as a yes to the pending question, and the bot moved on.
- A repeated wait followed by a time preference in one turn was classified as a hold, so the time preference went unanswered.

These come after L2 and L3 as their own steps.

**Correction (Claude).** My L1 review said directed stop words "can still cut", and the test instructions I gave the owner said "rukiye" would stop the bot. That holds only for tenants without the transcript-only floor. I did not check the Haier tenant's settings before writing it.

### Owner instruction after the test call (2026-12-07, about 23:16 IST)

The owner said the call did not go right, and asked Claude to listen to it, have the problems fixed, move the steps forward and continue with the next steps. The owner will test everything together.

Reading of that instruction:
- **Next steps.** These are the live-path fixes from this call, in order: L2, then L3, then the understanding steps.
- **Step 6a stays paused.** It and the steps that depend on it (6b–9) remain paused under the owner's earlier decision. The instruction did not mention it.
- **L2 and the transcript-only floor.** L2 narrows §3.2's preserved transcript-only floor for directed stops. This follows the owner's amended rule S and the expectation the test call tested. The owner can still reverse it before deployment.

### Step L2: report (Codex)

Local handover `91c1aa32` on `turn-ownership-audio-quality`. Implementation and offline checks are complete. One verification item is **BLOCKED**. Item 7 calls for running the keyword-matched files. In `tests/integration/test_conversation_transcripts.py` the match is sample text used to test transcript export. Its module-wide `seed_and_cleanup` fixture (line 102) inserts MySQL rows (line 108) and MongoDB documents (line 159). §11 rule 1 prohibits database writes. Pytest collected all 16 cases without executing the fixture. No other check is outstanding.

| Logical change | Files and behavior |
| --- | --- |
| Shared stop classification | `shared/orchestration/lang/{base,en,hi}.py`, `shared/orchestration/deterministic_answers.py`, `voice_runtime/turn_decisions.py`, and the matcher import, predicate and three authorized expectations in `tests/unit/test_turn_contact_rule.py`. The live and shadow readers use the same bounded token matcher. Stop vocabulary and companions come from the language packs. |
| Interruption and reply end | `voice_runtime/barge_in.py` holds contact checks and go-aheads on both interim and final transcripts, using the existing zero-argument hook. A below-floor directed stop needs recent caller VAD, brain attention context and the existing protection checks. `voice_runtime/brain.py` uses the matcher in its short context and applies the existing stale check at reply end to attention-only text, including multi-word text, with either guard setting. |
| Regression coverage | New `tests/unit/test_directed_stop_and_go_ahead.py` exercises the transcript-only floor of 3, ordinary thresholds of 2 and 3, guard denials, and interim stability after a hold. In the opening replay, two finals aged 6 s and 3 s overlapped the same greeting. With either guard setting the greeting played once, greeting end emitted no extra speech, and the next identity answer advanced on the first attempt. The separate guard-off replay at 0.2 s pinned the greeting followed by the authored call introduction and contact question. |

| Command | Result |
| --- | --- |
| `env/bin/python -m pytest -q tests/unit/test_directed_stop_and_go_ahead.py tests/unit/test_turn_contact_rule.py --tb=short --show-capture=no` | 145 passed. The first run exposed the exact spoken reply in the recent-go-ahead case. The new assertion now pins that reply. |
| `env/bin/python -m pytest -q --tb=no --show-capture=no "${l2_units[@]}" tests/golden` | 5,026 passed, 3 dependency deprecation warnings. This includes the focused files, the §11 fast check, ratchet, purity and both private replay suites with clips present. |
| `env/bin/python -m pytest --collect-only -q tests/integration/test_conversation_transcripts.py` | 16 collected, execution blocked as described above. |
| `env -u TURN_POLICY env/bin/python -m tests.golden.<suite>.record --check` and `env TURN_POLICY=shadow env/bin/python -m tests.golden.<suite>.record --check`, for each of `brain`, `assembly`, `reply`, `dialog` | All eight byte comparisons passed. Per selector the checks covered 300 understanding cases, 15 identity re-asks, 200 assemblies, 134 replies and 232 dialogs. |
| `wc -l voice_runtime/brain.py`, AST count of direct sync and async methods on `ConversationBrain`, `git diff --stat 91c1aa32 -- voice_runtime/brain.py` | 11,701 lines, 267 methods, 4 insertions and 6 deletions. |
| `git diff --check`, `git diff --cached --exit-code`, `git diff --exit-code 91c1aa32 -- voice_runtime/pipeline.py tests/golden` | All clean. Work is unstaged and uncommitted. |

The test selection used `rg -l 'require_transcript|meaningful_words|directed_stop|DIRECTED_STOP|contact_check|attention_only|boliye|bolo|रुक' tests` and a source-reader search for `read_text(` and `getsource(`. The sorted, deduplicated `l2_units` array contained all 40 matching unit test files and 11 additional `tests/unit/test_*.py` files from the named checks: `background_replay`, `brain_hybrid_intents`, `core_purity`, `core_ratchet`, `pending_ask`, `pickup_greeting_recovery`, `pickup_response_before_question`, `pipecat_112_followups`, `turn_decisions`, `turn_shadow` and `turn_shadow_production_mode`.

### Step L2: unblock (Claude)

**Decision: the reviewer resolves the block, and Codex does not run that file.** Codex was right to stop rather than write to a database.

`tests/integration/test_conversation_transcripts.py` matched the keyword search only through sample transcript text used by the export tests. It does not touch the barge-in arbiter, the brain's short context, the held-text rules or the shadow reader. Its module fixture seeds and removes rows in the local development MySQL and MongoDB, as the integration suite always does.

That suite runs in Claude's review, on this machine only, as for every earlier step. Item 7's search is satisfied by every matched unit test file, which Codex ran. Nothing else was outstanding, so the review follows directly.

### Step L2: review (Claude)

**APPROVED.** Commit `36f37216`: language packs, shared matcher, arbiter, the three brain edits, shadow reader, the new test file and the one authorized test edit.

**The change matches the text, with one tightening by Codex that I accept.** Under the transcript-only floor, only the brain context `"attention"` passes, never `"answer"`. A stop-shaped text such as "ruko na" contains a bare-no word. If the brain's stop branch did not fire for it, the yes/no rule could have called it an answer and carried it below the floor.

**Checks I ran on the tree, alone on the machine.**
- The four `--check` commands, byte-identical under both selectors. No golden was re-recorded.
- Ordinary phase: 11,394 passed, 4 skipped, 0 failed (10 min 1 s).
- Timing phase: 194 passed (5 min 25 s).
- Integration: 10 failed, all from the known list. That includes `test_conversation_transcripts.py`, which passed.
- `brain.py`: 11,701 lines and 267 methods, against the 11,772 ceiling.

**What changes on a real call once deployed.**
- **Directed stop or wait.** A lone or repeated "rukiye", "ruko", "ruk jaiye", "wait karo" or "बस बस", with or without "ji", "please", "arre" or "ek minute", now stops the bot in every tenant profile. That includes Haier's transcript-only floor. It needs the caller's own recent speech, and the caller-level and background guards still apply.
  - A workflow goodbye that can still be cancelled is cut by it, and the close is cancelled, as a longer interruption does today.
  - Once the call is closing for good, a short stop still does not cut. That covers the caller asking to hang up, do-not-call, no response, an answering machine, and a finalized workflow close.
- **Go-ahead.** "haan bolo", "haan to bolo", "ji boliye", "bataiye" and their mixes with yes or courtesy words never cut the bot, like a contact check. Before L2, two or three such words cut it by word count in every tenant.
  - At reply end, such held text is dropped by the usual age rule, also when it has three or more words.
  - If it was said in the last moments of the reply, the existing dispatch decides, as for a recent "Hello".
- **Unchanged.**
  - Every other short final under the transcript-only floor ("haan", "nahi"): still held.
  - Real content, and answers to the presented ask in tenants without the floor.
  - Hums.
  - Speech the duration fallback catches before any transcript exists.
- **Counting it.** `barge_in_contact_check_held` now also counts held go-aheads. Stops show as `barge_in_confirmed` with reason `contextual short final (attention)`.

### Step L3: report (Codex)

Local handover `cfab2325` on `turn-ownership-audio-quality`. The strict-mode identity replay used the greeting question and a differently worded identity question on the in-memory workflow gate. The first go-ahead left identity unconfirmed. Cutting the re-ask 0.05 s into playback created an `early_cut` record for the identity node. The following self-identification confirmed identity and advanced to the next question exactly once, with zero `unheard_reply_not_answered` events.

| Logical change | Files and evidence |
| --- | --- |
| Answer to a repeated identity question | `voice_runtime/identity_confirmation.py` adds `IdentityConfirmation.asked_before`. In `voice_runtime/brain.py`, `_take_unheard_reply` uses it for early cuts. The unit cases in the new `tests/unit/test_unheard_guard_reask_and_wait.py` cover the 1.32 s cut, affirmative and negative replies, self-identification, an attention reaction, a first-time question and `question_not_started`. The same file exercises the strict workflow replay above. |
| Carry an unheard reply across a wait | In `voice_runtime/brain.py`, `_handle_turn` computes the hold acknowledgement before calling `_take_unheard_reply`. Each consecutive wait turn carries the same record forward by one turn. The SMS tests in the new file cut playback at 0.9 s and verified one repeat after a hold, including when a bare acknowledgement and a second wait intervened. A completed-playout control advanced on the caller's answer. The existing one-repeat limit test passed. |
| Step tracking | This plan's §6 board row and §11 report. |

| Command | Result |
| --- | --- |
| `env/bin/python -m pytest -q tests/unit/test_unheard_guard_reask_and_wait.py --tb=short --show-capture=no` | Against the handover code, 6 failed and 5 passed. The failures reproduced the repeated identity ask and the record lost on hold. With L3, all 11 passed. |
| `env/bin/python -m pytest -q --tb=no --show-capture=no "${l3_units[@]}" tests/golden` | Final run across 33 unit files and the golden suite: 3,894 passed, 3 dependency deprecation warnings. An earlier 32-file run had one ratchet failure because wrapping the call added two lines to `_handle_turn`. Using the single-line call in item 3 restored its 776-line ceiling. |
| `env -u TURN_POLICY env/bin/python -m tests.golden.<suite>.record --check` and `env TURN_POLICY=shadow env/bin/python -m tests.golden.<suite>.record --check` for each of `brain`, `assembly`, `reply` and `dialog` | All eight checks passed byte-for-byte. Per selector they covered 300 understanding cases, 15 identity re-asks, 200 assemblies, 134 replies and 232 dialogs. |
| `wc -l voice_runtime/brain.py`, AST count of direct sync and async methods on `ConversationBrain`, and `git diff --stat cfab2325 -- voice_runtime/brain.py` | 11,709 lines and 267 methods. The diff has 11 insertions and 3 deletions. |
| `git diff --check`, `git diff --exit-code cfab2325 -- tests/golden`, and `git diff --cached --exit-code` | All clean. The work is unstaged and uncommitted. |

The test selection used `rg -il 'unheard|_take_unheard_reply|hold_ack|identity_reask|asked_before' tests -g 'test_*.py'`. The 25 matching unit files and two matching golden files all ran. The `l3_units` array also included `test_{barge_in_contact_checks,brain_hybrid_intents,core_purity,core_ratchet,directed_stop_and_go_ahead,pending_ask,pipecat_112_followups,workflow_identity_coherence}.py` from `tests/unit/`. The §11 source-reader search for `read_text(` and `getsource(` included the Pipecat test that reads all top-level runtime modules. Verification used local fixtures. Database-writing integration tests and the full two-phase check remain with the reviewer.

### Step L3: review (Claude)

**APPROVED.** Commit `1d615d46`, which contains:
- `IdentityConfirmation.asked_before`;
- the two `_take_unheard_reply` changes;
- the new call-site order;
- the new test file.

**The change is exactly the text, with one correction by Codex that I accept.** Item 3 of my text showed the new call wrapped over two lines. That adds two lines to `_handle_turn`, which sits at its 776-line ceiling, so the ratchet failed. Codex kept the call on one line. My prototype had not run the ratchet test.

**Checks I ran on the tree, alone on the machine.**
- The four `--check` commands, byte-identical under both selectors. No golden was re-recorded.
- Ordinary phase: 11,404 passed, 4 skipped, 1 failed (9 min 59 s). The failure is `test_runtime_context.py::TestCollectionsCompatibility::test_days_overdue_derives_from_due_date_when_not_supplied`. It is the known local-date versus UTC test, which fails between 00:00 and 05:30 IST. The run was at about 00:30 IST, and the test fails the same way on the L3 handover tree.
- Timing phase: 194 passed (5 min 25 s).
- Integration: 10 failed, the same known list as for L2.
- `brain.py`: 11,709 lines and 267 methods, against the 11,772 ceiling. `_handle_turn` is within its ceiling.

**What changes on a real call once deployed.** This applies to tenants with `unheard_reply_guard_enabled`, Haier among them.
- **Identity re-ask.** Sometimes the identity question has already been asked, in the greeting or earlier. If an answer cuts the re-ask in its first moments, it is now taken as the answer, and there is no third ask.
  - An attention reaction ("hello") at that moment still gets the question again.
  - A first-time identity ask cut early is still repeated.
- **Waits.**
  - The memory of a reply the caller did not hear is no longer cleared by a wait request ("ek minute", "ruko", "wait karo"). Nor is it cleared by a bare "haan" right after the hold acknowledgement.
  - When the caller comes back with a yes, a no or a go-ahead, that reply is spoken again once. The go-ahead is no longer taken as a yes.
- **Unchanged.**
  - The one-repeat-per-reply limit.
  - The `question_not_started` and held-answer paths.
  - Every tenant without the guard.

### What the owner can test after L2 and L3 (Claude, 2026-12-08)

Pull `turn-ownership-audio-quality` on DEMO and restart the gateway instances. Keep `TURN_POLICY=shadow`. Then, on a Haier call:
1. **Pickup and greeting.** Say "Hello" at pickup, and "haan bolo" or "haan to bolo" while the greeting plays. The greeting plays to its end. Then answer the identity question once ("haan bol raha hoon"); it is accepted the first time.
2. **Directed stop.** While the bot asks a question, say just "rukiye", "ruko ruko" or "wait karo". The bot stops mid-sentence and then says it is on the line, as for any wait request. The stop shows as `barge_in_confirmed` with reason `contextual short final (attention)`.
3. **Go-ahead mid-question.** Say "haan bolo" in the middle of a question. The bot keeps speaking.
4. **Wait, then come back.**
   1. Cut the long purpose line with "ek minute wait karo" before its question.
   2. After the bot says it is on the line, come back with "haan bolo".
   3. The bot speaks the line and its question again.
5. **Not fixed yet (open).** A wait plus new content in one breath, such as "ruko ruko, haan, do din ke baad", is still taken as a hold.

Claude then reads the calls read-only, as before.

### Real-line test calls after L2 and L3 (owner, 2026-12-08; record by Claude)

**Deployment.**
- The owner pushed `33db6b15` and pulled it on DEMO. The four gateway instances restarted at 10:31:40 IST, and `TURN_POLICY=shadow` stayed in place.
- From 10:59 to 12:42 IST, DEMO took 12 calls: 6 phone and 6 browser.

**Owner report (about 12:44 IST).** In one call the owner said "Hello", and the bot repeated the whole greeting. Claude read that call read-only: `cv_12e583584e30` (Zepto MDND bot, FreeSWITCH, 12:41:38, 112 s, shadow admitted, recording on DEMO).

**What the recording and the events show** (seconds from call start):

| Time | What happened |
| --- | --- |
| 0.16 | The greeting is queued. The router holds its StartFrame for the start-up TTS connect. |
| 0.70 | The caller's speech starts. `UserTurnProcessor` broadcasts an interruption, and the brain records `opening_greeting_interrupted` (0.0 s played). |
| 0.84 | The connect is done (`tts_startup_connect`, 674 ms). The router handles the queued interruption first, then synthesizes the greeting. |
| 1.13–6.6 | The first copy plays in full. |
| 1.22 | The hello's final arrives. It is held as a contact check (L1). |
| 2.26 | The pickup turn: `opening_greeting_recovered`. The greeting is queued again. |
| 6.6–12.6 | The second copy plays in full. A go-ahead over it is held (L2) and dropped at its end (`stale_held_short_dropped`). |
| 14.5 | The identity answer is accepted on the first try. |

**Cause.** An interruption that arrives during the router's start-up hold overtakes the greeting it should cancel; Step L4 gives the detail.
- **Before L1 and L2.** The hello's final cut the first copy by transcript, so the caller heard a fragment and then one greeting.
- **Now.** A contact check or a go-ahead no longer cuts, so both copies play.

**Frequency on DEMO** (905 calls since 2026-11-20 with the start-up event):
- 19 greetings were interrupted before any audio.
- 2 of those interruptions fell inside the start-up wait.
- This call is the only recovered greeting whose first copy also played.

**Pre-existing, found on the way (open for the owner).** 12 of the 19 pre-audio interruptions had no greeting recovery: the caller's first words were neither a pickup salutation nor a go-ahead. The bot answered them without having introduced itself, in one call after more than 10 s of silence. Step L4's out-of-scope note covers this.

**Reading of the owner's report.**
- Fix the double greeting through Codex (Step L4). It is a live-path defect of the same kind as L2 and L3.
- 6a stays paused.
- The owner tests everything together after the next push.

### Step L4: report (Codex)

Local handover `f6361c0f` on `turn-ownership-audio-quality`. On the handover code the assembled brain, streaming router and paced FreeSWITCH output reproduced two syntheses of the greeting. With L4, the pickup interruption reached the queued greeting before its first audio. The same replay produced one synthesis, one `opening_greeting_recovered` event, audio packets and one `opening_greeting_heard` event for the recovery marker. The fake provider opened one connection. This verifies local queue and output ordering. Far-end playback on a new DEMO call remains unmeasured.

| Logical change | Files and evidence |
| --- | --- |
| Interruptible start-up wait | In `voice_runtime/tts_router.py`, `StreamingTTSRouter.start` sets the deadline using the original 1.5 s bound. The first downstream non-system frame waits in `_await_startup_connect`. Cancelling that wait preserves the connection task, deadline and first-wait timestamp. The completed wait emits one `tts_startup_connect` event with `held_ms` and `timed_out`. |
| Router and pickup regressions | New `tests/unit/test_tts_startup_interruption.py` exercises real Pipecat queues with a gated fake connection. The interrupted greeting is discarded and the next reply is synthesized once on that connection. An uninterrupted reply waits for the socket. With a hung handshake, the reply is released at the deadline measured from router start and the connection task can still finish. The fourth test covers the assembled pickup replay above. |
| Existing warm-socket contract | In `tests/unit/test_sarvam_tts_warm_spare.py` the four authorized `TestRouter` cases and module docstring now locate the wait at the first reply. |
| Step tracking | This plan's §6 board row and §11 report. |

| Command | Result |
| --- | --- |
| `env/bin/python -m pytest -q tests/unit/test_tts_startup_interruption.py --tb=short --show-capture=no` on the handover code | 3 failed, 1 passed. The router synthesized the interrupted greeting, the timeout event counted from start, and the assembled replay synthesized two copies. Ordinary warm-up passed. |
| `env/bin/python -m pytest -q tests/unit/test_tts_startup_interruption.py tests/unit/test_sarvam_tts_warm_spare.py --tb=short --show-capture=no` | 17 passed, including the interrupted-wait assertion that the router handles the interruption while the socket is still gated. |
| `env/bin/python -m pytest -q --tb=no --show-capture=no "${l4_suites[@]}" tests/golden tests/unit/test_{brain_workflow_routing,pending_ask,brain_hybrid_intents,hold_wait_handling,core_purity}.py` | 4,051 passed, 210 warnings. The array contained all 47 files from the L4 filename search, including the core ratchet, Pipecat source reader and private production-mode replay. |
| `env -u TURN_POLICY env/bin/python -m tests.golden.<suite>.record --check` and `env TURN_POLICY=shadow env/bin/python -m tests.golden.<suite>.record --check`, for each of `brain`, `assembly`, `reply` and `dialog` | All eight byte comparisons passed. Each selector checked 300 understanding cases, 15 identity re-asks, 200 assemblies, 134 replies and 232 dialogs. |
| `git diff --stat f6361c0f`, `git status --short --branch`, `wc -l tests/unit/test_tts_startup_interruption.py` | The tracked diff covers the plan, router (+37/−29) and warm-spare tests (+8/−6). The new 194-line test file is untracked. |
| `git diff --exit-code f6361c0f -- voice_runtime/brain.py tests/golden`, `git diff --check`, `git diff --cached --exit-code` | All clean. Work is unstaged and uncommitted. |

The search `rg -il 'tts_startup_connect|_startup_connect|_STARTUP_CONNECT_WAIT_S|start-up connect' tests` matched the two test files in the focused run. The §11 search for `read_text(` and `getsource(` covered source readers for the router. All verification ran locally.

### Step L4: review (Claude)

**Verdict: APPROVED** (`1e4ba5d3`).

**Code.** It matches the step text.
- `start()` no longer waits; it sets the deadline when a connect task exists.
- `_await_startup_connect()` waits with `asyncio.wait`, which never cancels the connect. A cancelled wait keeps the deadline and the first wait's start. One `tts_startup_connect` event is recorded, with the same fields.
- `process_frame` gates downstream non-system frames only.
- Unchanged: `setup()`, `_begin_startup_connect`, `_warm_engine`, `_shutdown_providers` and the bound's value.
- `voice_runtime/brain.py` and `tests/golden` have no diff against `f6361c0f`.
- No code outside the router reads `tts_startup_connect`.

**Tests.**
- The four edits in `tests/unit/test_sarvam_tts_warm_spare.py` are exactly the authorized ones.
- The new file runs through real Pipecat queues. The provider's connect is gated by an event, so no assertion depends on connect timing.
- I put the handover router back under the new file: three of its four tests fail.
  - The interrupted greeting is synthesized.
  - The bound is counted from the first wait instead of from start.
  - The assembled pickup synthesizes two greetings.
- The plain wait test passes on both, as expected. With L4 all four pass, stable over 11 runs.

**Reviewer edits (comments only).**
- I restored the measured reason for the wait in the `start()` docstring and in the bound's comment: ~715 ms cold vs ~35 ms warm, and the 38/38 live calls.
- I added a docstring to `_await_startup_connect`.

**Full check on the final tree.**
- Goldens: 8 of 8 byte-identical (legacy and `TURN_POLICY=shadow`).
- Ordinary phase: 11,409 passed, 0 failed.
- Timing phase: 194 passed.
- Integration: 11 failed, all on the known list from the 2026-12-06 base run.
  - The three router tests fail on the same assertion as on the base: the mock server sees 2 connections (the warm spare socket), not 1.
  - The password-change test is the known flaky one: it passed in the L3 run.

**Behavior after L4.**
- **Before the greeting's first audio.** The caller's speech start cancels the greeting in both windows, the start-up wait and synthesis, as the brain expects. After a pickup salutation the greeting then plays once, after the caller stops speaking.
- **During the greeting's audio.** Speech follows L1 and L2 as before.
- **`tts_startup_connect`.** It now times the first reply's wait, recorded when the first downstream non-system frame is processed. Before, it timed the StartFrame hold.

**Open, for the owner (pre-existing).** Before the greeting's first audio, first words that are neither a salutation nor a go-ahead still lose the greeting. L4 widens that window by the start-up wait, which is about 0–105 ms on a warm connect and was 674 ms in this call. The out-of-scope note of the step text gives the numbers.

### What the owner can test after L4 (Claude, 2026-12-08)

Deploy as before: push, pull on DEMO, then restart `'echosphere-gateway@*'` when no call is active. Keep `TURN_POLICY=shadow`. Then:
1. **Hello right at pickup.** Say "Hello" the moment the call connects, before the bot speaks.
   - The bot waits for the hello to end, then speaks the greeting once, from the start.
   - The events show `opening_greeting_interrupted` (0.0 s played), then one `opening_greeting_recovered` and one `opening_greeting_heard`.
2. **Hello while the greeting plays.** Say "Hello" after the greeting has begun. The greeting goes on to its end and is not repeated (L1).
3. **The L2 and L3 checks** in "What the owner can test after L2 and L3" are unchanged.

Claude then reads the calls read-only, as before.

### Real-line test calls after L4 (2026-12-08; record by Claude)

**Deployment.**
- DEMO runs `84d6869f`. The four gateway instances restarted at 15:25:22 IST, and `TURN_POLICY=shadow` stayed in place.
- From 16:15 to 18:14 IST, DEMO took 10 phone calls on 6 bots: three Trivitron bots (4 calls), Wordline (3), Zepto MDND (2) and Haier (1). All were admitted as shadow, and every summary has errors 0 and dropped 0.
- About 18:30 IST the owner asked Claude to check them. Claude read the events of all ten and the recordings of five, read-only on DEMO.

**L1 to L4 on the real line.**
- **L4.** No greeting played twice. The start-up wait held the first reply 0 ms in nine calls and 257 ms in one. No caller spoke before the greeting's first audio, so the pre-audio path did not run.
- **L1 and L2.** Two contact checks during bot speech were held (`barge_in_contact_check_held`): a salutation over an identifier question, and a short acknowledgement over a closing line. A directed stop with a wait phrase cut a purpose line, and the bot acknowledged a hold.
- **L3.** An affirmative with content 0.91 s into a question gave `unheard_reply_not_answered`, and the question was asked again. After the hold the caller asked what the bot had been saying. The off-script answer gave the purpose in one line and asked the pending question again; the reason sentence of the cut line was not repeated.

**The finding: a greeting spoken again in full after it was answered** (`cv_8753beea4944`, Zepto MDND, 17:57:48, 79 s; seconds from call start):

| Time | What happened |
| --- | --- |
| 0.44–5.50 | The greeting plays. The bot channel of the recording has the whole greeting, its question included. |
| about 5.2 | The caller answers as the question ends. |
| 5.50 | A provisional barge-in pauses playback with about 0.1 s of greeting audio left. |
| 6.51 | The barge-in is confirmed on 1 s of sustained speech, with no transcript yet: the first live transcript came in another script and was re-transcribed at 6.83. `opening_greeting_interrupted` records 5.06 s played; the playback fence never comes. |
| 8.21 | Live STT has turned the answer into a pickup salutation (a batch transcription of the recording reads a yes). `_answer_pickup_hello` records `opening_greeting_recovered`, and the greeting is spoken again in full. |
| 14.0 | The caller answers the replay as it ends, and identity is confirmed. |

**Cause.**
- An interrupted greeting without its playback fence counts as unheard, however much of it played.
- Its question counts as heard after `_greeting_question_heard_after`, which assumes 14 characters a second. This voice speaks about 20: the 104-character greeting lasted about 5.2 s, and the estimate put its question at 5.79 s. So even a correctly transcribed yes would have been taken as a pickup word in this answer-contract flow, and the greeting spoken again.

**Frequency on DEMO** (since 2026-11-20). 47 greetings were spoken again: 7 cut before any audio, 38 after less than 60 % of their estimated audio, and 2 after more than 90 % (this call and `cv_381a226ea384`, 2026-12-04).

**Seen on the way, not changed (pre-existing).**
- **Long bot silences** in three calls (`cv_242a32cab780`, `cv_b2fc3a270fc0` and the end of `cv_00e8ae0f7835`): the recordings show the caller speaking without a break, and the bot waited. At the start of `cv_00e8ae0f7835`, VAD held a 7.7 s segment of mostly low-level sound after the caller's first words, and 8.5 s passed before the bot's next line.
- **`cv_bbb65fa26025`.** A one-word acknowledgement cut the greeting at 2.46 s. The word count (2) came from the live transcript in another script, before its re-transcription (1 word).
- **`cv_3cebbafb5ebd`.** A two-word acknowledgement cut a closing line (the legacy short-final rule).
- **`cv_8753beea4944`.** A remark right after the identity answer superseded the answer's unplayed reply. The bot answered the remark and asked the identity question again.
- **Script.** Two LLM replies carried words in another script, which were stripped before TTS.

**Reading.**
- Fix the full replay through Codex (Step L5). It is the symptom the owner reported at 12:44, from a different cause.
- 6a stays paused.
- The owner tests everything together after the next push.

### Step L5: report (Codex)

Local handover `78abc9ff` on `turn-ownership-audio-quality`. In the synthetic pickup fixture, the 97-character greeting had 4.85 s of reported audio. The fallback put the question threshold at 5.50 s. Using the completed length put it at 3.85 s. At the 4.75 s cut a salutation produced only the closing question, with `pickup_hello_answered.opening_heard` false, no identity confirmation and no decision call. Under the answer contract, all three yes forms cleared both pickup predicates. A 1.0 s cut still led to one full replay after a salutation.

| Logical change | Files and evidence |
| --- | --- |
| Greeting timing and recovery | `voice_runtime/brain.py`: `_on_reply_tts_complete` stores the total sentence seconds on the opening after successful synthesis with the matching marker. `_greeting_question_heard_after` uses that total to estimate the voice's rate and falls back to 14 characters/s for a missing or zero duration. `_pickup_response_before_question` and `_answer_pickup_hello` use the same threshold. The full-greeting playback fence and recorder event fields retain their existing meanings. |
| Regression coverage | New `tests/unit/test_greeting_question_heard_timing.py` uses the existing greeting, cut and pickup fixtures. It covers the estimate, early and late cuts, Latin and Devanagari salutations and answer-contract routing. With an absent report, interruption report, stale marker or failed completion, the duration key stayed absent and the same late cut used the fallback. |
| Step tracking | Section 6 board row and this section 11 report. |

| Command | Result |
| --- | --- |
| `env/bin/python -m pytest -q tests/unit/test_greeting_question_heard_timing.py --tb=short --show-capture=no` | Handover runtime: 7 failed and 6 passed, including both unwanted full replays and the three late yes forms classified as pickup responses. With L5: 13 passed. |
| `env/bin/python -m pytest -q --tb=no --show-capture=no "${l5_suites[@]}" tests/unit/test_{core_ratchet,core_purity,pipecat_112_followups,brain_workflow_routing,hold_wait_handling,pending_ask,brain_hybrid_intents}.py tests/golden` | 3,980 passed, 3 dependency deprecation warnings. The array contained all 20 unit source files matched by the L5 search. The run included the fast check and the §11 tests that read the brain source. |
| `env -u TURN_POLICY env/bin/python -m tests.golden.<suite>.record --check` and `env TURN_POLICY=shadow env/bin/python -m tests.golden.<suite>.record --check`, for each of `brain`, `assembly`, `reply` and `dialog` | All eight byte comparisons passed. Each selector checked 300 understanding cases, 15 identity re-asks, 200 assemblies, 134 replies and 232 dialogs. |
| `wc -l voice_runtime/brain.py` and a Python AST comparison against `git show 78abc9ff:voice_runtime/brain.py` | 11,722 lines and 267 direct methods on `ConversationBrain`. The 776-line `_handle_turn` source is identical to the handover. |
| `git diff --stat 78abc9ff`, `git status --short --branch` and `wc -l tests/unit/test_greeting_question_heard_timing.py` | The tracked diff covers the plan and the brain (+22/−9 in the brain). The new 93-line test file is untracked. |
| `git diff --exit-code 78abc9ff -- voice_runtime/tts_router.py tests`, `git diff --check` and `git diff --cached --exit-code` | All clean. Work is unstaged and uncommitted. |

Validation used local fixtures. The question threshold remains an estimate of playout timing. Far-end hearing and live STT accuracy were not measured in this step.

### Step L5: review (Claude)

**Verdict: APPROVED** (`773a8814`).

**Code.** It matches the step text.
- `_on_reply_tts_complete` stores `opening["audio_s"]` only for the greeting's own marker, after a successful synthesis that reports sentences. A failed completion still sets only `failed`.
- `_greeting_question_heard_after(text, audio_s=None)` keeps today's formula at 14 characters a second when no length is known (a zero length included). Otherwise it uses `len(text) / audio_s`.
- `_pickup_response_before_question` and `_answer_pickup_hello` share that threshold. `recover` also requires that the question was not heard.
- No new method, `_handle_turn` unchanged at 776 lines, no new event and no new event field. The brain has 11,722 lines and 267 methods.
- `voice_runtime/tts_router.py` and the existing tests have no diff against `78abc9ff`.
- **The total is the playout length** in both router modes. Pause mode adds its inter-sentence silence and in-reply breaths to `audio_bytes` and to a sentence's share (`_materialize_gap`), so the rate includes them.
- **A greeting without a question mark** (an inbound "How can I help you, Sir.") gives an empty `entry_question`. A salutation at its end then gets the canned acknowledgement, as after a fully played greeting.

**Tests.**
- The new file has 13 cases on the existing greeting fixtures.
- I put the handover brain back under it:
  - 7 fail: the two estimate tests, both late salutations and the three late yes forms.
  - 6 pass: the salutation and the yes over the intro, and the four reports without a completed length.
- With L5 all 13 pass, stable over 3 runs.

**Full check on the final tree.**
- Goldens: 8 of 8 byte-identical (legacy and `TURN_POLICY=shadow`).
- Ordinary phase: 11,422 passed (L4's 11,409 plus the 13 new), 0 failed.
- Timing phase: 194 passed.
- Integration: 10 failed, all on the known list from the 2026-12-06 base run. The flaky password-change test passed this time.

**Behavior after L5.**
- **Cut after the question.** A greeting cut after its question had played (timed at the voice's own rate) is no longer spoken again in full. A pickup salutation gets only the question, as after a fully played greeting. In an answer-contract flow, a yes answers it.
- **Cut over the intro.** The greeting is spoken again in full, once, as before.
- **No completed synthesis report** (a cut during synthesis): the 14 characters a second estimate decides, as before.
- **The DEMO call.** With L5, the late answer that STT turned into a salutation would have got only the question.

**Open, for the owner (pre-existing).** See the out-of-scope notes of the step text.

### What the owner can test after L5 (Claude, 2026-12-08)

Deploy as before: pull on DEMO, then restart `'echosphere-gateway@*'` when no call is active. Keep `TURN_POLICY=shadow`. Then, on a bot whose greeting ends with a question (Zepto MDND, Haier):
1. **Answer as the question ends.** Say "haan ji" just as the greeting's question finishes, over its last word. The bot takes it as the answer and goes on. The greeting is not repeated.
2. **Hello as the question ends.** Say "hello" at the same moment. The bot asks only the question again, not the whole greeting.
3. **The earlier checks** after L2, L3 and L4 are unchanged.

Claude then reads the calls read-only, as before.

### Real-line test calls of 2026-12-09 (owner; record by Claude)

**Where the calls went.**
- DEMO runs `f361d3e9` (L5). The owner pulled it, the four gateway instances restarted at 10:30:59 IST, and `TURN_POLICY=shadow` stayed in place.
- The owner's test campaign of 11:02 IST reached **production** (`aurexion-voicebot`), not DEMO: 17 Haier calls. Production runs `voice-improvements` at `7de3512` (2026-12-03) with no `TURN_POLICY` line, so that campaign exercised none of L1 to L5.
- DEMO took 16 calls from 11:44 to 12:35 IST. The owner's four Haier calls started at 12:35. Claude read those four and two Jio calls. Everything was read-only, on both servers.

**Production, 17 Haier calls (code without L1 to L5).**
- 9 calls completed and the caller ended 8, five of them within 11 s, during an 18 s greeting that begins with a test notice.
- 12 greetings were cut, 6 of them by sustained speech alone. The production Haier tenant requires no transcript for a barge-in and uses a 0.8 s VAD fallback; on DEMO a transcript is required and the fallback is 1.0 s.
- In 6 calls identity was accepted from words said before the identity question had played.
- One turn ended on the platform's error line. Flow v85 routes one answer through 31 nodes, and the interpreter's budget is 30 (`max_node_steps`). Since 2026-11-01 this happened in 14 of 112 Haier calls on production and in 3 of 588 on DEMO. The repair has been in the repository since 2026-11-26 (`haier/setup/haier_answer_options_repair.py`, budget 120) and is published on neither server.
- Several cuts came from a lone contact check or a go-ahead, which L1 and L2 hold.

**DEMO, L5 code.**
- `cv_f4cc325f573b` (Haier) ran clean, and `cv_aeaa2ef5cf63` had silence prompts only. In `cv_c401e32ca283` side talk cut the greeting at 2.07 s; the bot asked the identity question and the caller left.
- `cv_ee2c5f83c3a0` (Jio): a salutation after a fully played greeting got only the question (`pickup_hello_answered`, opening heard).
- No caller answered or greeted exactly as the greeting's question ended, so the L5 moment was not exercised.

**Finding 1: identity accepted though the caller had not heard the question.** Neither flow uses the answer contract, so the pickup guard was off.

`cv_eebb8855a07c` (Jio; seconds from call start):

| Time | What happened |
| --- | --- |
| 0.4 | The greeting starts. |
| 1.6 | A one-word yes is spoken. It is held as short speech during the greeting (`stt_segment_held_during_bot_audio`). |
| 6.18 | Sustained speech cuts the greeting with 5.77 s played (`opening_greeting_interrupted`). Both transcripts of that speech are rejected (unsupported script). |
| 8.61 | The held word is dispatched alone as the caller's turn; its audio start is 1.60. |
| 10.09–10.17 | Route `affirm_entry_workflow`, then `workflow_identity_accepted`. The first business question is spoken. |

`cv_947b100b3d52` (Haier):

| Time | What happened |
| --- | --- |
| 0.2 | The greeting starts with a test notice. |
| 6.66 | Speech cuts it with 6.22 s played, before its identity question. |
| 24.6 | After seven rewinds, the caller's long side talk is dispatched as one turn. A context reply answers it and asks a different question (26.8). |
| 32.4 | A one-word yes matches a sample of the confirmation intent (`intent_workflow`). `workflow_identity_accepted` follows at 32.7. |

The identity question was not played once in this call.

**Cause.** Three rules turn a yes into the opening's workflow entry: the router's leading affirmation, a sample match of the confirmation intent, and the model's reading of the turn. None asks whether the opening question was heard. `_pickup_response_before_question` does, but only for a plain yes or an attention phrase, only in an answer-contract flow, only on the first reply, and by the seconds played at the cut rather than by when the words were spoken.

**Frequency on DEMO** (since 2026-11-20). 166 greetings were interrupted before their playback fence. In 28 of them the first routed turn was the opening's yes, on a greeting that ends with a question. By the brain's own estimate, 20 to 23 of those greetings had been cut before the question, and 2 to 4 more yes words were spoken before it. The range is the estimate at 20 and at 14 characters a second. 1 to 6 would stand.

**Finding 2: an answer applied to a question that was not heard** (`cv_947b100b3d52`; the tenant has the unheard-reply guard on).

| Time | What happened |
| --- | --- |
| 32.7 | The purpose line and its question start. |
| 34.18 | A cut after 1.28 s (`workflow_reply_interrupted`; `reply_cut_measured` heard 0 of 2 sentences). The guard notes the reply as unheard, on turn 9. |
| 38.3–47.2 | The caller's turn is dispatched and rewound three times by late finals (`turn_merged_late_final`). The dispatches take turn ids 10, 11 and 12. |
| 52.03 | The merged turn, id 13, is a wait request (`hold_acknowledged`). |
| 55.64 | A one-word yes after the wait, id 14, is applied as the answer (`decision_skipped_deterministic`), and the next question is asked. |

**Cause.** `_take_unheard_reply` accepts the record only on turn `record["turn"] + 1`. Every dispatch increments the counter, also one that is rewound before it is understood. After three rewinds the wait arrived as turn 13 instead of 10, and the record was dropped. L3's rule, that a wait keeps the record, never ran.

**Seen on the way, not changed.**
- **`cv_947b100b3d52`.** One question was asked four times: an affirmative that also complained about the repetition was read as a complaint. That is the flow's understanding. The unpublished Haier repair declares answer options for this question.
- **Three "please repeat" prompts in one call** were three separate lost Sarvam transcripts. The prompt counter resets on every accepted segment.

**Reading.**
- Fix both findings through Codex: Step L6 (a yes starts the opening's workflow only after a heard question) and Step L7 (the unheard record follows the caller's turn through rewinds).
- 6a stays paused.
- Open for the owner, each needing its own approval: publish the Haier repair on DEMO and on production; align the production Haier turn-detection settings with DEMO; deploy L1 to L7 on production after the DEMO tests.

### Step L6: report (Codex)

**BLOCKED on the existing trace-coverage contract.** Item 5 requires a decided `entry_fallback` stage with reason `entry_resume`. The fast check includes `tests/golden/brain/test_understanding_trace.py::test_every_authored_trace_reason_occurs_in_the_recording`. It compares every authored trace reason with the union of the reasons in `understanding.json` and `reask_before_entry.json`. Its exact result was `missing_from_recording=['entry_resume'], not_authored=[]`. The new synthetic tests exercise that reason. The existing test reads only the two frozen recordings. Items 8 and 9 preserve the existing tests and recordings. Completing the gate requires a reviewer decision on where the new trace proof can count.

**One logical change, left unstaged at handover `0f124c59`.** `voice_runtime/brain.py` records the cut time and passes the turn's speech onset to `voice_runtime/turn_recovery.py::retire_opening_greeting`. The helper tracks the unheard rendered question and its re-ask in the call's `IdentityConfirmation` in `voice_runtime/identity_confirmation.py`. `shared/orchestration/router.py::TurnRouter.apply_entry_fallback` withholds confirmation into the opening workflow when its question was unheard. `voice_runtime/turn_understanding.py::TurnUnderstanding.run` discards that turn's classification and decision before dispatch speaks the question. The new `tests/unit/test_opening_answer_before_question.py` covers speech onset, later answers, a spoken or rewound re-ask, model and router decisions, and the limits of the gate.

| Command or check | Local result |
| --- | --- |
| `env/bin/python -m pytest -q --tb=short --show-capture=no tests/unit/test_opening_answer_before_question.py` | 32 passed. |
| `rg -l --type py '_opening_greeting\|opening_greeting\|pickup\|entry_resume\|entry_reprompt\|apply_entry_fallback\|affirm_entry\|identity_rule\|IdentityConfirmation\|turn_understanding\|turn_recovery' tests/unit` | 24 Python test files, including the ratchet and recovery delegation. |
| `env/bin/python -m pytest -q --tb=no --show-capture=no "${l6_units[@]}" tests/unit/test_{core_purity,pipecat_112_followups,brain_workflow_routing,hold_wait_handling,pending_ask,brain_hybrid_intents}.py tests/golden` using the sorted search matches | 3,975 passed, 1 failed. Only the trace-coverage test named above failed. The ratchet and purity checks passed. |
| `env -u TURN_POLICY env/bin/python -m tests.golden.<suite>.record --check` and `env TURN_POLICY=shadow env/bin/python -m tests.golden.<suite>.record --check` for each of `brain`, `assembly`, `reply` and `dialog` | All eight byte-identical. Per selector, 300 understanding cases, 15 identity re-asks, 200 assembly, 134 reply and 232 dialog. |
| `wc -l voice_runtime/brain.py voice_runtime/turn_understanding.py` and Python AST count | 11,724 and 743 lines respectively. The brain has 267 direct methods. `_handle_turn` occupies 776 lines. |
| `git diff --stat 0f124c59` before the reports | 6 tracked files, 65 insertions and 15 deletions including the in-progress row. The new 198-line test file is untracked and separate from this count. |
| `git diff --check`, `git diff --cached --exit-code`, `git diff --exit-code 0f124c59 -- tests/golden` | All exited 0. Validation used local synthetic calls and replay checks. |

### Step L7: report (Codex)

**BLOCKED before implementation.** The board orders L7 after L6. Section 11 rule 3 stops work at the L6 trace-coverage conflict above. L7 has no runtime hunk, test file or validation result in this handover.

### Step L6: unblock (Claude)

**Decision: the new trace reason gets its own frozen recording. Codex was right to stop, and the gap was in the step text.**

- **What I missed.** My prototype run covered `tests/unit` and the four `--check` commands, not the pytest files under `tests/golden`. The line "no existing test changed" in the step text was therefore not checked against `tests/golden/brain/test_understanding_trace.py`.
- **Why a recording and not another reason.** The coverage test exists so that every trace reason has a frozen example. Reusing `entry_reprompt` for the hold would record a wrong reason. `reask_before_entry.json` is the precedent: a new stage came with its own small recording, and the main recording stayed as it was.
- **What stays.** The L6 code and `tests/unit/test_opening_answer_before_question.py` of the blocked handover. I read both, and they match items 1 to 7. Keep them.
- **What is added.**
  - Item 10: the third brain recording, its cases and its test, and the two authorized edits in the trace test.
  - Item 7: one more case, a held word through the turn path.
  - Run and report: the whole `tests/golden` folder with pytest.
- **Checked in a prototype on Codex's tree** (outside the repository). 9 cases. `tests/golden/brain`: 687 passed. The whole `tests/golden` folder with the L6 unit file and the ratchet tests: 2,734 passed. The two existing recordings kept their hashes under both selectors. The new case of item 7 passes.

L6 is back to `TODO`. L7 follows it, unchanged.

### Step L6: report 2 (Codex)

**READY FOR REVIEW at unblock base `faf44cc6`.** The held-word test drives `_handle_turn` with an onset three seconds before a late cut. The first yes produces the opening question once and leaves identity unconfirmed. The next yes enters the workflow. The former trace-coverage blocker passes with the new recording.

- **Opening gate and call-path coverage.** The runtime hunks in `shared/orchestration/router.py` and `voice_runtime/{identity_confirmation,turn_recovery,brain,turn_understanding}.py` are the reviewed L6 work from the first report. Item 7 extends `tests/unit/test_opening_answer_before_question.py` to 33 cases.
- **Frozen trace proof.** Under `tests/golden/brain/`, `opening_unheard_cases.py`, `opening_unheard.json` and `test_opening_unheard.py` add five held and four unaffected cases. The held rows show `entry_resume`, a requested re-ask, and zero workflow and goal-apply calls. `harness.py` exposes the two identity fields only for the new inputs. `record.py` includes the third corpus. The two edits in `test_understanding_trace.py` include it in the reason coverage and attribute the new reason to `entry_fallback`.

| Command or check | Local result before L7 |
| --- | --- |
| `env/bin/python -m tests.golden.brain.record` with a temporary write guard that byte-compared the two frozen outputs and allowed only the new recording to be written | 300 understanding, 15 identity re-ask and 9 unheard-opening cases. The new file's SHA-256 was `167820ba8232e476dcc24cd9d765747dd03923e8efddd44f2e6b5d2885ba155f`. |
| `git show faf44cc6:tests/golden/brain/<file> \| sha256sum`, working-tree `sha256sum`, and `git status --short --` both frozen paths | The recorder, handover and working-tree hashes agreed. `understanding.json` was `912152a250a4acd8a455303601b17525de8016764809d1c0f5fe9ae9a376d62e` and `reask_before_entry.json` was `4ddd96a3506f84a5a292895a9096be11858232d7c3ef243ff08a7c6ab1dd3dca`. Neither file appeared in status. |
| `env/bin/python -m pytest -q --tb=short --show-capture=no tests/unit/test_opening_answer_before_question.py tests/golden/brain/{test_opening_unheard,test_understanding_trace}.py` | 77 passed, including the test that blocked the first handover. |
| `env/bin/python -m pytest -q --tb=no --show-capture=no "${units[@]}" tests/unit/test_{core_purity,pipecat_112_followups,brain_workflow_routing,hold_wait_handling,pending_ask,brain_hybrid_intents}.py tests/golden` | 3,986 passed, one dependency deprecation warning. The array held all 24 Python files matched by the L6 search, including the ratchet and recovery source reader. This run included the whole golden folder. |
| `env -u TURN_POLICY env/bin/python -m tests.golden.<suite>.record --check` and `env TURN_POLICY=shadow env/bin/python -m tests.golden.<suite>.record --check` for brain, assembly, reply and dialog | 8/8 byte-identical. Per selector, the three brain files covered 300, 15 and 9 cases. Assembly, reply and dialog covered 200, 134 and 232. |
| `git diff --stat faf44cc6` before this report, `wc -l voice_runtime/{brain,turn_understanding}.py`, AST method count, `git diff --check` and cached diff | 9 tracked files, 75 insertions and 18 deletions, plus the four untracked files named above. Brain 11,724 lines, understanding 743, 267 direct brain methods and 776 lines in `_handle_turn`. Whitespace and index checks passed. |

### Step L7: report (Codex, after the unblock)

**READY FOR REVIEW.** A caller who gives the go-ahead after a cut now hears the interrupted question once, including after one or three redispatches. A wait after three rewinds keeps the record through to the next one-word yes. A substantive answer still takes its authored workflow branch.

**One logical change, separate from L6.** In `voice_runtime/brain.py`, the L7 hunk is the single call in `_rollback_open_turn` immediately after unpacking `claimed`. In `voice_runtime/turn_recovery.py`, the L7 hunk adds `carry_unheard_reply` at the end of the file. It advances the pending record's turn number only if it belongs to the immediately preceding dispatch. The existing workflow rollback still clears its own invalidated reply. The new `tests/unit/test_unheard_reply_across_rewound_turns.py` uses the in-memory SMS workflow and real start, transcript and stop frames. It waits for understanding to begin before resuming speech and verifies the merge event and the reconstructed user turn. The yes after the wait is placed outside the hold acknowledgement's reply window.

| Command or check | Local result |
| --- | --- |
| `env/bin/python -m pytest -q --tb=short --show-capture=no tests/unit/test_unheard_reply_across_rewound_turns.py` | Before the runtime change, 3 failed and 2 passed. The one- and three-rewind answers advanced the workflow, and the three-rewind wait lost the record. After the change all 5 passed, including the zero-rewind and substantive-answer controls. |
| `env/bin/python -m pytest -q --tb=no --show-capture=no "${units[@]}" tests/unit/test_{core_ratchet,core_purity,pipecat_112_followups,brain_workflow_routing,hold_wait_handling,pending_ask,brain_hybrid_intents}.py tests/golden` | 3,641 passed, three dependency deprecation warnings. The array held all 22 Python files matched by the L7 search. The combined run also emitted two pending `_silence_watch` task notices. A focused rerun of the new file with `PYTHONASYNCIODEBUG=1` passed all 5 without a pending-task notice. The source of the two notices in the combined run is unverified. |
| `env -u TURN_POLICY env/bin/python -m tests.golden.<suite>.record --check` and `env TURN_POLICY=shadow env/bin/python -m tests.golden.<suite>.record --check` for brain, assembly, reply and dialog | 8/8 byte-identical after L7. Per selector, 300 understanding, 15 identity re-ask, 9 unheard opening, 200 assembly, 134 reply and 232 dialog cases. |
| `git diff --stat faf44cc6` immediately before this report and `git diff -U0 faf44cc6 -- voice_runtime/brain.py` | Both steps together had 9 tracked files, 105 insertions and 19 deletions plus 5 untracked files. L7 accounted for one brain line, the 12-line addition in recovery and its own 98-line untracked test file. |
| `wc -l voice_runtime/{brain,turn_understanding}.py`, AST count, `git diff --check`, cached diff and frozen-recording diff against `faf44cc6` | Brain 11,725 lines, understanding 743. The brain has 267 direct methods and `_handle_turn` spans 776 lines. Whitespace, index and frozen-file checks passed. |

Validation used local calls with synthetic inputs. The separate window where a turn already consumed the record and its repeat was rewound before playback remains outside L7.

### Step L6: review (Claude)

**CHANGES REQUESTED: one gap.** Everything else is accepted as it is.

**The gap.** After a hold, `opening_reasked` ends the hold at the next turn unless the last bot reply is still the greeting. That detects a rewound re-ask only when the greeting was the reply before it.
- The Haier call of the record had another reply in between: greeting cut, side talk, a context reply, then the yes.
- When that yes is held and its turn is rewound before the re-ask plays, `_rollback_open_turn` sets `_last_bot_reply` back to the context reply, not to the greeting.
- The merged turn then sees `opening_reasked` set and a last reply that differs from the greeting. The hold ends, and the yes starts the workflow. The question has still not been played once.

I reproduced this through a real rewind on the handed-over tree: the workflow is entered. That caller's first turn was redispatched seven times, so rewinds are ordinary there.

**The correction** (step text items 1, 2, 7 and 10 are amended).
- `IdentityConfirmation.opening_last_reply`: the bot reply that was last when the caller's previous turn began.
- `retire_opening_greeting`, later-turn branch: when the last reply equals `opening_unheard` or `opening_last_reply`, nothing was spoken since the previous turn, so `opening_reasked` is reset and the hold stays. Then `opening_last_reply` is stored. The pending branch stores it where it sets `opening_unheard`.
- Two unit cases through a real rewind, and one more golden case. The harness sets `opening_last_reply` on the identity.
- Nothing else changes: not `voice_runtime/brain.py`, not `voice_runtime/turn_understanding.py`, not the router.

**Prototype of the correction** (outside the repository, on the handed-over tree).
- The two real-rewind cases pass. On the handed-over code, the case with another reply in between fails.
- `tests/golden/brain` with the L6 and L7 unit files and the ratchet tests: 728 passed.
- The new recording has 10 cases. The two existing recordings kept their hashes.

**Accepted as handed over.**
- **Router.** The hold sits before the existing checks and needs all of: the flag, no active workflow, the entry still allowed, a workflow decision on the entry's own action, and an affirm signal or the confirmation intent.
- **Understanding.** Net zero lines (743). The existing two trace outcomes are unchanged. The held turn carries no classification and no decision.
- **Brain.** Two added lines and one swapped line for L6: 267 methods, `_handle_turn` at 776 lines.
- **Unit tests.** 33 cases. On the handover runtime 32 fail and the transfer control passes.
- **The third recording.** Its 9 rows fail on the handover runtime. The two existing recordings are byte-identical under both selectors.

**L7, read with it.** The code matches its step text: one line in `_rollback_open_turn` and `carry_unheard_reply`. Its tests drive real frames; on the handover runtime 3 fail and the 2 controls pass. I see nothing to change. Its review follows with the full check on the final tree.

### Step L6: report 3 (Codex)

**READY FOR REVIEW.** On the working tree handed over at `bfb2710a`, one of the two new frame-driven cases reproduced the defect. When rollback restored an intervening context reply, the merged confirmation entered the workflow. The first-turn control passed. With the correction, both merged turns queue the identity question again. After the bot playback frames for that re-ask, the next yes enters the workflow exactly once.

- **Runtime.** `voice_runtime/identity_confirmation.py` adds the per-call `opening_last_reply`. In `voice_runtime/turn_recovery.py`, `retire_opening_greeting` saves the last bot reply when it first marks the question unheard. On later turns it compares the current reply with both the greeting and the previously saved reply before updating that value. A rewind to the intervening reply therefore keeps the question pending.
- **Evidence.** `tests/unit/test_opening_answer_before_question.py` adds two cases that pause the generation after the original `_say`, resume caller speech, and verify `turn_merged_late_final`, the restored reply and subsequent dispatch. Under `tests/golden/brain/`, `harness.py` accepts the new identity input and `opening_unheard_cases.py`, `test_opening_unheard.py` and `opening_unheard.json` add one held case. Its recorded outcome is `entry_resume` with zero workflow calls and zero goal applications.

| Command or check | Local result |
| --- | --- |
| `env/bin/python -m pytest -q --tb=short --show-capture=no tests/unit/test_opening_answer_before_question.py -k real_rewind` before the fix | 1 failed (workflow entered after another reply), 1 passed (first-turn control). |
| `env/bin/python -m pytest -q --tb=short --show-capture=no tests/unit/test_opening_answer_before_question.py tests/golden/brain/test_opening_unheard.py` | 45 passed, covering 35 unit cases and 10 recorded cases. |
| `env/bin/python -m tests.golden.brain.record` with the two frozen outputs set to compare-only for this invocation | Only `opening_unheard.json` was written. Its new SHA-256 is `d51dec0941fa9135aff38d387f5b443eb0c7a79b9ad25caafc535192cd1fa80c`. Omitting just the tenth case in memory reproduced the previous nine-case file's hash, `167820ba8232e476dcc24cd9d765747dd03923e8efddd44f2e6b5d2885ba155f`. |
| `env/bin/python -m pytest -q --tb=no --show-capture=no "${units[@]}" tests/unit/test_{core_purity,pipecat_112_followups,brain_workflow_routing,hold_wait_handling,pending_ask,brain_hybrid_intents,unheard_reply_across_rewound_turns}.py tests/golden` | 3,994 passed, one dependency deprecation warning. The array held all 24 Python files matched by the L6 search, including the ratchet and recovery source reader. The run covered the full golden folder and the L7 tests. |
| `env -u TURN_POLICY env/bin/python -m tests.golden.<suite>.record --check` and `env TURN_POLICY=shadow env/bin/python -m tests.golden.<suite>.record --check` for brain, assembly, reply and dialog | 8/8 byte-identical. Per selector the brain recordings covered 300, 15 and 10 cases, and the other suites covered 200, 134 and 232. Both frozen brain files matched their handover SHA-256 values. |
| `git diff --stat bfb2710a` before this report, `wc -l voice_runtime/{brain,turn_understanding}.py`, before/after SHA-256 checks and index check | Cumulative unstaged work against the plan commit showed 9 tracked files, 92 insertions and 18 deletions, with 5 untracked files outside that stat. Brain has 11,725 lines and understanding 743. The brain, understanding, router, L7 helper and L7 test file matched their pre-round bytes. The index was empty. |

### Step L6: review, round 2 (Claude)

**CHANGES REQUESTED: one correction, caused by the reviewer's design.** Report 3 did what round 1 asked, and its two real-rewind cases are right. The fault is in the signal I specified.

**The fault.** "Nothing was spoken since the previous turn" is decided by comparing reply texts: the last reply equals the greeting (my step text) or the reply stored a turn earlier (my round 1 correction). A re-ask can repeat those words.
- **A greeting that is only its question.** The re-ask is then the greeting text itself. After a played re-ask the last reply still equals the greeting, so the next yes is held again.
- **Measured on the handed-over tree.**
  - A single question that is not an identity question: five more yes answers were all held. Nothing ends it, because the same words are spoken every time.
  - A single sentence with the identity question: one extra hold. The identity ladder rewords the third ask, and only that ends it.
- The same holds whenever the pickup path has just spoken the question alone and the re-ask repeats it.

**The correction** (step text items 1, 2, 7 and 10 are amended).
- Count the bot turns on record instead of comparing texts. A rewind and `_supersede_unheard_reply` delete the record of a reply that never played, so the count goes back exactly then.
- `IdentityConfirmation.opening_spoken` replaces `opening_last_reply`. `retire_opening_greeting` compares the count, and no longer compares the last reply with the greeting.
- Tests: the two greetings above; hello over the intro and then yes, with the replay played and with the replay cut; the case that fakes a rewind by setting `_last_bot_reply` goes, since the real-rewind cases cover it.
- Golden cases: the base state gets `opening_spoken` = 0, the spoken cases set it to None, and one case is added (a re-ask spoken in the greeting's words). 11 cases.
- Nothing else changes: not `voice_runtime/brain.py`, not `voice_runtime/turn_understanding.py`, not the router, not L7.

**Prototype of the correction** (outside the repository, on the handed-over tree).
- Both greetings: asked once, and the next yes enters.
- Both real-rewind cases still pass.
- Hello over the intro, then yes: the played replay lets the yes in, the cut replay holds it.
- `tests/golden/brain` with the L6 and L7 unit files and the ratchet tests: 731 passed. The two existing recordings kept their hashes.

### Step L6: report 4 (Codex)

**READY FOR REVIEW at round 2 handover `86700eb5`.** Both question-only greetings reproduced the defect locally. After a cut at 0.2 s the bot re-asked its question. Even after the playback frames, the next yes failed to enter the workflow. With the correction, each greeting gets one re-ask and the yes following playback enters exactly once. Both real rewinds still hold the merged answer. After a pickup hello, the yes enters when the replay reaches its playback fence and stays held when the replay is cut at 0.5 s.

- **Runtime.** In `voice_runtime/identity_confirmation.py`, `opening_spoken` stores the recorded bot-turn count for this call. In `voice_runtime/turn_recovery.py`, `retire_opening_greeting` counts only while an unheard question is pending. An unchanged count keeps the hold across a rewind. A new bot turn lets the existing re-ask and question checks run even when the words repeat exactly.
- **Regression evidence.** In `tests/unit/test_opening_answer_before_question.py`, four frame-driven cases cover the two greeting forms and the two replay outcomes. The simulated text-only rewind was removed. Under `tests/golden/brain/`, `harness.py`, `opening_unheard_cases.py`, `test_opening_unheard.py` and `opening_unheard.json` cover 11 cases. The new same-word re-ask row records `intent_workflow` and one workflow call. The six held rows record `entry_resume` and zero workflow calls.

| Command or check | Local result |
| --- | --- |
| `env/bin/python -m pytest -q --tb=short --show-capture=no tests/unit/test_opening_answer_before_question.py -k 'question_only_greeting or after_pickup_hello or real_rewind'` before the runtime correction | Both question-only cases failed at the workflow-entry assertion. The two replay and two real-rewind controls passed. |
| `env/bin/python -m pytest -q --tb=short --show-capture=no tests/unit/test_opening_answer_before_question.py` after the correction | 38 passed. |
| `env/bin/python -m tests.golden.brain.record` with the two frozen paths compare-only for this invocation | Only `opening_unheard.json` was written. Its SHA-256 is `91eb949bc93d76209b267d4b67c67c7c20eb0cfbf897c18651532d8b613dbe87`. The hashes of `understanding.json` and `reask_before_entry.json` matched the handover. |
| `env/bin/python -m pytest -q --tb=no --show-capture=no "${units[@]}" tests/unit/test_{core_purity,pipecat_112_followups,brain_workflow_routing,hold_wait_handling,pending_ask,brain_hybrid_intents,unheard_reply_across_rewound_turns}.py tests/golden` | 3,998 passed, one dependency deprecation warning. The array held all 24 Python files from the L6 search, including the ratchet and recovery source reader. The run included the full golden folder and the L7 tests. |
| `env -u TURN_POLICY env/bin/python -m tests.golden.<suite>.record --check` and `env TURN_POLICY=shadow env/bin/python -m tests.golden.<suite>.record --check` for brain, assembly, reply and dialog | 8/8 byte-identical. Per selector, the brain recordings covered 300, 15 and 11 cases. Assembly, reply and dialog covered 200, 134 and 232. |
| `git diff --stat 86700eb5` before this report, `wc -l voice_runtime/{brain,turn_understanding}.py`, SHA-256 comparisons, `git diff --check` and cached diff | The cumulative unstaged diff against the plan commit covered 9 tracked files, 96 insertions and 18 deletions, with 5 untracked files outside that stat. Brain has 11,725 lines and understanding 743. Brain, understanding, router, the L7 helper and its test file matched their pre-round bytes. Whitespace and index checks passed. |

### Step L6: review, final (Claude)

**Verdict: APPROVED** (`4170aba5`).

**Code.** It matches the step text as amended by the unblock and the two review rounds.
- **`retire_opening_greeting`** (`voice_runtime/turn_recovery.py`).
  - At the first substantive turn it decides "unheard" from the seconds played when the caller's speech began, against the L5 threshold.
  - On later turns the hold ends once a reply stands on record since the previous turn and the question has been asked again: the bot's own re-ask, an identity question, or a reply that ends on the opening's question.
  - "A reply stands" is the count of bot turns on record. It is counted only while a question is unheard.
- **Router.** The hold sits before the existing checks of `apply_entry_fallback` and needs the entry's own workflow action with an affirm signal or the confirmation intent.
- **Understanding.** 743 lines, net zero. The two existing trace outcomes are unchanged. The held turn carries no classification and no decision.
- **Brain.** Two added lines and one swapped line: 11,724 lines with L6 alone, 267 methods, `_handle_turn` at 776 lines. No new event and no new event field.

**Tests.**
- `tests/unit/test_opening_answer_before_question.py` has 38 cases. On the runtime without L6, 37 fail and the transfer control passes.
- The third brain recording has 11 cases, 6 held and 5 not. All 11 fail on the runtime without L6.
- The two authorized edits in `tests/golden/brain/test_understanding_trace.py` are the only changes to an existing test.

**What the review changed, and why.**
- **Unblock.** The new trace reason needed a frozen recording. My prototype run had not included the pytest files under `tests/golden`.
- **Round 1.** A re-ask rewound after another reply ended the hold.
- **Round 2.** Comparing reply texts made a greeting that is only its question hold every later yes. That signal was mine, in the step text and again in round 1. The count of bot turns replaces it.

**Behavior after L6**, for a bot whose opening question gates a workflow and that has no collections policy.
- **A yes before the question was heard** does not start the workflow. The bot asks the opening question once, and the next yes is taken.
  - This covers a yes over the intro, and a word spoken early that is dispatched after a later cut.
  - It also covers a yes after side talk, when the reply in between did not ask the question.
  - It holds whichever rule read the yes: the router's affirmation, a sample of the confirmation intent, or the model.
- **A yes after the question** is taken at once, as with L5.
- **Every other meaning** keeps its route: a wrong number, a refusal, a question, a transfer request.
- **Hello over the intro** still gets the greeting again. A yes after that replay is taken when the replay played, and held when it was cut.

**Open, for the owner.** The out-of-scope notes of the step text stand: a "no" before the question, collections-policy bots, and the question alone as the response.

### Step L7: review (Claude)

**Verdict: APPROVED** (`7ee862d9`).

**Code.** It matches the step text: `carry_unheard_reply` in `voice_runtime/turn_recovery.py`, and one line in `_rollback_open_turn` right after the claimed turn is unpacked.
- All three callers of `_rollback_open_turn` rewind an open turn, so the record moves only with a real redispatch.
- A turn that already took the record leaves it gone, or stamped with its own counter for a wait. Neither is moved.
- A rewound workflow step still clears the record afterwards, as before.
- The brain has 11,725 lines. `_handle_turn` is untouched.

**Tests.** `tests/unit/test_unheard_reply_across_rewound_turns.py` has 5 cases through real frames. On the runtime without L7, 3 fail and the 2 controls pass.

**Behavior after L7**, for a tenant with the unheard-reply guard on. A go-ahead or a one-word yes after a cut question gets that question again, also when the caller's turn was redispatched before it was understood, and also when a wait request came in between.

**The two pending-task notices** of Codex's combined run are not in the log of my full run. That log does not print the captured output of passing tests, so it does not prove their absence. Codex's focused rerun with asyncio debug showed none, and no test failed on them.

### Full check on the final tree (Claude, 2026-12-09)

Run once on `7ee862d9`, alone on the machine.
- **Goldens:** 8 of 8 (legacy and `TURN_POLICY=shadow`). The two existing brain recordings and the assembly, reply and dialog recordings are byte-identical. The new brain recording matches under both selectors.
- **Ordinary phase:** 11,476 passed, 4 skipped, 0 failed. That is L5's 11,422 plus the 54 new cases.
- **Timing phase:** 194 passed.
- **Integration:** 11 failed.
  - 10 are on the known list from the 2026-12-06 base run.
  - The eleventh is `tests/integration/test_tenant_api_token.py::TestRotationAndRevocation::test_rotate_replaces_and_revokes`. It tests the control plane's API tokens against the local development database. Run alone on the tree without L6 and L7, it passed twice and failed twice. It is flaky and unrelated to these steps.
- **The L6 commit on its own** (`4170aba5`): the L6 unit file, `tests/golden/brain`, the ratchet and purity tests and the two greeting test files pass (806), and the brain `--check` is identical.

### What the owner can test after L6 and L7 (Claude, 2026-12-09)

Deploy as before: pull on DEMO, then restart `'echosphere-gateway@*'` when no call is active. Keep `TURN_POLICY=shadow`. Call DEMO, not production: production does not have L1 to L7.

**L6, on a bot whose greeting ends with an identity question (Haier, Jio, Zepto MDND).**
1. **Yes over the intro.** Say "haan" in the first two seconds of the greeting, then stay silent. The bot does not start its business questions. It asks the identity question once. Say "haan" after it: the bot goes on.
2. **Side talk, then yes.** Interrupt the greeting early with a question such as "kaun bol raha hai?". After the bot's reply, say "haan". If that reply did not ask the identity question, the bot asks it now. Identity is accepted only after that.
3. **Yes after the question.** Let the greeting finish, or answer as its question ends. The bot accepts it at once and does not repeat the question.
4. **Wrong number over the intro.** Say "galat number hai" early. The bot handles it as a wrong number, as before.

**L7, on Haier** (its unheard-reply guard is on).
5. **Cut a question, hesitate, wait, yes.** When the bot starts a workflow question, cut it in its first second with broken words ("ek... ek minute..."), pausing between them. Then say "ek minute rukiye". After the bot's acknowledgement, say "haan". The bot asks the cut question again. It does not move on to the next question.

**Not covered, as noted in the step texts.**
- A "no" said before the identity question still routes as before.
- Bots with a collections policy keep their own identity handling.
- The earlier checks after L2 to L5 are unchanged.

Claude then reads the calls read-only, as before.

### Acknowledgements while the bot speaks: traces, design and LOCAL audio (owner request of 2026-12-09; record by Claude)

**The request.** While the bot talks, a caller says "haan", "hmm", "yes", "no", "okay", "achha" or "theek hai" the way a listener does. The bot takes the word as the next workflow input and moves on. The owner asks the shared runtime to tell three things apart, for the whole call and for every language and bot:
- **a listening signal:** the bot goes on and the workflow does not advance;
- **a real interruption:** the bot stops and responds;
- **a valid answer:** accepted once the question has been communicated, even while some audio is still playing.

The owner rules out a keyword filter and ignoring speech during TTS, asks for the code and traces to be read independently and the assumptions challenged, and asks for audio calls on LOCAL before any deployment. Step L8 is the result. Nothing was changed on DEMO or production.

**How the word is consumed today** (code as of `ed624771`).
1. **The arbiter cuts the bot.** `WordConfirmedBargeInStrategy` confirms an interruption on a transcript of `min_words` words; "theek hai" and "haan ji" are two. Without a transcript, sustained speech confirms it after the tenant's fallback time, unless the tenant requires a transcript.
2. **A held word is dispatched.** A word below the word gate is held while the bot speaks. When the bot falls quiet it is dispatched as the caller's turn, and it answers the question that reply ended with, however early it was said.
3. **Understanding accepts it.** After a question was delivered, an acknowledgement can be taken as a free-text or date value. This is a separate finding and is not part of L8.

The protections that exist are tenant settings. Of the three bots checked on DEMO (Haier, Wordline, Zepto MDND) only Haier has them on: `held_segment_guard` drops a held short word by its age, `unheard_reply_guard` repeats a reply that was cut early. Both act after the fact. The second repeats the whole reply.

**DEMO, read-only** (977 calls and 5,367 caller turns since 2026-11-20; counts only). About 1,110 caller turns are nothing but acknowledgement words. 229 of them began while a reply was playing. Placed by the rule of Step L8:

| Where the word began | Turns | The bot was cut | The bot's next line was a new step |
| --- | --- | --- | --- |
| Before the ask of the reply | 65 | 43 | 50 |
| In the first second of the ask | 26 | 11 | 20 |
| Over a reply that asks nothing | 28 | 19 | 6 |
| Early inside the ask | 22 | 9 | 20 |
| Inside the answer window | 72 | 23 | 60 |
| Over the opening greeting (L5 and L6 own it) | 16 | 11 | 15 |

- **119 were listening signals** by this rule (the first three rows). 73 of them cut the bot, and after 76 the bot went on to a new step.
- **72 were answers.** A rule that ignores these words under bot audio would have broken them.
- **22 cannot be told** from the word and its time: said inside the question, before its second half.
- **The numbers are estimates.** A reply's audio start comes from `turn_timing`, the speaking rate from that call's own uncut replies, and a sentence's position from its share of the text.

**One call shows the whole chain** (`cv_434cd7562fba`, Haier, 2026-11-06; its second moment is the replay clip `overlap_no`).
- The caller said three one-word acknowledgements during the 16 s purpose line, the last one ten seconds before its end. They were held and dispatched at the end as one turn, taken as "yes" to the question the line ended with. The bot moved on.
- 1.5 s into the next question the caller objected with a doubled "no". Two words cut the bot, and "no" was applied to a question of which 1.5 s had played.
- With L8 the three words are listening signals, the bot waits for an answer to its first question, and there is nothing to object to.

**The owner's assumptions, checked.**
- **"These words are backchannels."** About half are. A third are answers (72 of 213 outside the greeting), and for 22 nobody can tell. The word does not decide; the time it was said does.
- **"The bot consumes them as the next input."** Yes. In addition the bot stops talking: 73 of the 119 listening signals cut it. The interruption is half of the damage.
- **"It happens beyond the introduction."** Yes: 213 of the 229 are after the greeting, at every step, on 17 bots.
- **Not in the request:** the word is not always lost when it is ignored. In the answer window an acknowledgement must stay an answer, or every caller who answers as the question ends is asked twice.

**Design options.**
- **A word list, or no listening while the bot speaks.** Ruled out by the owner, and by the 72 answers.
- **A model call per overlapping word.** The word carries no signal to classify, and what decides (how much of the ask had played) is not in the text. It would add latency to every acknowledgement.
- **The turn-ownership port (Step 6a).** It would own the decision with delivery evidence per sentence. It is paused by the owner; the 6a3 note shows why it does not fit the brain today.
- **Chosen: one timing rule in the legacy path**, for every tenant, in a module of its own (`voice_runtime/overlap_speech.py`), with two small hooks: the arbiter no longer confirms an acknowledgement by its word count or duration, and the brain judges a held acknowledgement when the bot falls quiet, against the ask of the bot's line. Delivery evidence can later replace the character-share estimate without changing the rule.

**The rule** is in the Step L8 text. In short, by when the caller began the word:
- before the ask, in its first second, or over a line that asks nothing: a listening signal, dropped, the bot has gone on;
- inside the answer window (the second half of the question, 1 to 2 s; from half a second before a closing request): the answer;
- earlier inside the question: the caller has 1.5 s to answer the finished question; if nothing comes, the question is put again once;
- a question, a stop or wait request, a contact check and anything with content: handled as before.

**LOCAL audio** (2026-12-09). Haier bot `bot_450a4f7b4832`, a synthetic caller voice through the real pipeline (Sarvam STT, the arbiter, the brain, TTS), `haier/qa/run_voice_cases.py` against side workers on spare ports. "Haier" is the tenant's own setting (both guards on, a transcript required); "default" is what every other tenant has (both guards off). "Before" is `ed624771`. "After" is Claude's prototype of Step L8; the reviewed tree is run again in the review.

| Case | The caller | Before, Haier | Before, default | After, both settings |
| --- | --- | --- | --- | --- |
| BC-01 | "haan" 4 s into the purpose line | not cut; the whole line is said again | taken as yes; next question | not cut; dropped; the question is asked once |
| BC-02 | "theek hai", same place | cut; the line is said again | cut; taken as yes; next question | not cut; dropped |
| BC-03 | "haan ji" 6 s into the line | cut; the line is said again | cut; taken as yes; next question | not cut; dropped |
| BC-04 | three acknowledgements over the line | cut; the line is said again | cut; one taken as an answer; the question again | not cut; dropped (Haier). Default: two of the words were transcribed as content, the older rule asked the first question again; not advanced |
| BC-05 | "Okay." 4 s into the line | not cut; nothing answered | taken as yes in 1 of 2 calls | not cut; nothing answered |
| BC-06 | "achha achha" 7 s into the line | cut; the line is said again | not cut; nothing answered | not cut; dropped |
| BC-07 | "nahin nahin" 4 s into the line | cut; the line is said again | "no" applied to the question not yet asked | not cut; dropped |
| BC-08 | "haan sahi hai" 5 s into the line | cut; the line is said again | cut; taken as yes; next question | not cut; dropped |
| BC-09 | "ji haan" 1.3 s before the question ends | the answer; the last second is cut | the same | the answer; not cut |
| BC-10 | a question 4 s into the line | the bot stops and answers | the same | the same |
| BC-11 | "ek minute rukiye" 4 s into the line | the bot stops and waits | the same | the same |
| BC-12 | "haan ji" after the question | the answer | the answer | the answer |
| BC-13 | a content answer over the last second | the answer | the answer | the answer |
| BC-14 | "haan ji" while the bot answers the caller's own question | cut; taken as yes to the waiting question | the same | not cut; dropped; the waiting question is asked and not answered |
| BC-15 | "theek hai", same place | the same as BC-14 | the same | the same as BC-14 |
| BC-16 | "theek hai" under a longer answer | the same as BC-14 | the same | the same as BC-14 |
| BC-17 | "Yes." 4 s into the line | not cut; the whole line is said again | taken as yes; next question | not cut; dropped |
| BC-18 | "ji" early inside the second question, the answer right after it | the whole reply is said again at once, while the caller is answering (1 of 2 calls) | "ji" taken as yes; the caller's answer goes to the next question | the caller's answer is taken; the question is said once (4 of 4 on the final prototype) |
| BC-19 | "ji" early inside the second question, then silence | the question is said again at once | "ji" taken as yes; next question | after 1.5 s the question is said again, once; the answer is then taken |
| BC-20 | a whole call: three acknowledgements over two lines, a real answer after each question | completes, two questions said twice (2 of 2) | completes, the first question said twice (2 of 2) | completes with every question said once (2 of 2 on each setting) |

- **Calls that do not count** were rerun: the synthetic voice is sometimes misheard (the identity answer as a denial, an answer as a question), and LOCAL alone has a workflow timeout after a rewound identity turn (0 in DEMO's logs since 2026-12-06).
- **A duration fallback without a transcript** (a tenant with `barge_in_require_transcript` off and no provisional hold; tested at 0.4 s): the bot is still cut before any text exists. Before: the bot is cut and the acknowledgement is taken as "yes" (3 of 3 calls; 2 cut by duration, 1 by its two words). After: 1 of the 3 is not cut and is dropped as a listening signal; 2 are cut by duration, the cut reply is said again once and nothing is answered. On DEMO the effective fallbacks are 0.8 to 1.0 s, or a transcript is required.

**Limits and open points** (for the owner).
- **Words the vocabulary does not have:** "samajh gaya", "I see", "got it", "uh huh", the polite Tamil forms of yes and okay. They are handled as content, as today. A listening-words category in the language packs is a follow-up step.
- **Languages without a language pack.** The shared yes, no and okay lexicon exists for English, Hindi, Tamil and Malayalam. Acknowledgements in any other language are not recognised, and those calls behave as today.
- **A doubled "no" during an explanation no longer stops the bot by itself.** With content after it ("no no, I did not refuse") it stops the bot as before. The frozen replay baseline changes in one row for this (`overlap_no`).
- **Speech-to-text can turn an acknowledgement into content** ("achha" as a fragment or a number). Such text is not an acknowledgement for the rule; the tenant's `held_segment_guard` still decides. Turning that guard on for every tenant is a settings decision.
- **The ask's position is estimated** from the text. A latency filler before the reply lengthens the line by up to about 2 s.
- **An acknowledgement taken as a free-text value** after the ask was delivered is a matter for understanding, not for this step.

### Step L8: report (Codex)

**BLOCKED at the existing-test gate.** Local branch `turn-ownership-audio-quality`, handover `74b635d0`. Two replay expectations require reviewer disposition.

| Existing test | Observation |
| --- | --- |
| `tests/unit/test_background_opt_in.py::test_all_new_flags_off_reproduce_the_frozen_pre_fix_baseline` | Compared all 20 rows from `tests.background_replay.baseline_table()` with the frozen table. The authorized `overlap_no.interrupted = false` matches. For `continuous_review_1`, the frozen value is `true` and L8 produces `false`. Replaying the same manifest with the strategy loaded from `git show 74b635d0:voice_runtime/barge_in.py` produces `true` for both clips. The handover permits one fixture row edit. |
| `tests/unit/test_turn_shadow_production_mode.py::test_tenant_overrides[overlap_no]` | The isolated run fails at `check(bool(original), "default interruption during playback")`. The harness requires at least one default legacy interruption for this clip. L8 produces zero. The override checks and the legacy/shadow delivery comparison preceding this assertion completed. |

**Changes by logical group**

- `shared/orchestration/deterministic_answers.py`, `voice_runtime/barge_in.py`, and new `tests/unit/test_barge_in_acknowledgements.py` recognize bounded acknowledgement phrases and route finals through the existing VAD, question-context and background checks. The frame tests cover four languages, the transcript-required path, content later in the same breath and a fresh speech episode.
- New `voice_runtime/overlap_speech.py`, the named hooks in `voice_runtime/brain.py`, and new `tests/unit/test_acknowledgement_overlap.py` track recorded bot lines and playback holds per call. Synthetic onset and final timestamps exercise the ask head, answer window, early repeat, late caller answer and multi-part continuation with the guards off and on. A resumed part retains the timing facts for a dropped acknowledgement. A substantive continuation keeps its buffered words.
- `tests/unit/test_midday_call_review_runtime.py::test_without_the_tenant_flag_nothing_changes` removes the assertion that the unheard record is absent. The new parameterized `test_guard_off_repeats_a_cut_step_once_for_a_plain_acknowledgement` checks the one-repeat limit and the content path through the in-memory workflow. The sole fixture edit is `tests/fixtures/background_replay_baseline.json`, field `overlap_no.interrupted`.

**Local checks**

- Final prescribed run, `env/bin/python -m pytest -q --tb=no --show-capture=no "${l8_units[@]}" tests/golden` — **4,759 passed, 2 failed**, 3 dependency deprecation warnings. The 57 unique unit paths were the Python files matching the L8 “Run and report” expression in `tests/unit`, both new files, the core ratchet, core purity, Pipecat source checks, turn-recovery delegation and the four fast-check files. The two failures are named above.
- `env/bin/python -m pytest -q --tb=no --show-capture=no tests/unit/test_{acknowledgement_overlap,barge_in_acknowledgements}.py tests/unit/test_midday_call_review_runtime.py::test_guard_off_repeats_a_cut_step_once_for_a_plain_acknowledgement tests/unit/test_core_ratchet.py` passed all 113 cases.
- `env/bin/python -m pytest -q --tb=line --show-capture=no 'tests/unit/test_turn_shadow_production_mode.py::test_tenant_overrides[overlap_no]'` reproduced the named assertion in isolation.
- All eight `env/bin/python -m tests.golden.<suite>.record --check` invocations were byte-identical at the final runtime state. Each of `brain`, `assembly`, `reply` and `dialog` ran under both `env -u TURN_POLICY` and `env TURN_POLICY=shadow`. The recordings contain 300 + 15 + 11 brain cases, 200 assembly, 134 reply and 232 dialog.
- `wc -l voice_runtime/brain.py` returned 11,743. An AST-bounded byte comparison to the handover counted 267 brain methods and matched `_handle_turn`, `_drop_stale_held_short_text` and `_held_answer_window` exactly. `git diff --check` passed. `git diff HEAD -- haier/qa tests/golden` and `git diff --cached` were empty.
- `git diff --stat HEAD` reports six tracked files, 118 insertions and 15 deletions including this report. Three new files remain untracked: `voice_runtime/overlap_speech.py` and the two new test files listed above.

The replays establish changes in control decisions. Caller intent on the additional clip and far-end audibility are unverified. The LOCAL audio run on this implementation belongs to the reviewer. All changes are local and unstaged.

### Step L8: review (Claude)

**CHANGES REQUESTED: two test dispositions and two corrections.** Everything else is accepted as handed over. The step text is amended where marked "review".

**The two replay expectations** (the reason for BLOCKED). Both follow from the rule, and both are omissions of the step text.
- **`tests/fixtures/background_replay_baseline.json`, row `continuous_review_1`:** `"interrupted": true` becomes `false`.
  - The clip is the same call as `overlap_no` (`cv_434cd7562fba`). Its sixth segment is the same doubled "no"; the five before it never interrupted.
  - I compared all 20 rows on the handed-over tree, field by field. This is the only other difference.
  - The step text named one row because I read only the first difference of the prototype run.
- **`tests/unit/test_turn_shadow_production_mode.py::test_tenant_overrides[overlap_no]`:** the test keeps both clips and states per clip what the default does.
  - Parametrize `("clip_id", "interrupts")` with `("incident_later", True)` and `("overlap_no", False)`. The check becomes `check(bool(original) is interrupts, "default interruption during playback")`. Nothing else in that file changes.
  - In this harness the bot's audio plays over the whole clip. On the handover commit 5 of the 20 clips have a default interruption: `incident_later`, `recent_normal_1`, `soft_recent_1`, `overlap_no`, `continuous_review_1`. The last four are acknowledgements and nothing else. With L8 only `incident_later` still has one, so no clip can replace `overlap_no`.
  - The prototype run did not show this test: the prototype's worktree has no private clips, so the test was skipped there.

**Correction 1: a full stop inside the question splits it.** `_SENTENCE_SPLIT` in `voice_runtime/overlap_speech.py` splits after any mark, with or without whitespace. The prototype needed whitespace.
- **What it does.** "Kya aap kal 10.30 baje available hain?" played in 4 s: the ask is taken as "30 baje available hain?".
  - `ask_span` gives (1.21, 2.42) where the whole question gives (2.0, 4.0).
  - An acknowledgement begun 1.8 s before the end is inside the answer window of the question. It is dropped as said before the ask.
  - `opens_with_its_ask` is false, so a question the caller has heard before loses the answer context in `_short_barge_in_context`.
  - The same happens with `5.5 kg`, `2.0` and an e-mail address.
- **What your change gets right.** A danda followed directly by the question is two sentences. The prototype saw one. Keep that.
- **The rule.** A sentence ends at a mark followed by whitespace. A danda, a question mark and an exclamation mark also end it when the next sentence follows without a space. A full stop does not.
- **Tests.** In `test_window_and_first_sentence`: a time, a decimal and an e-mail address inside the question (one sentence, `opens_with_its_ask` true); a danda without a space (two sentences).

**Correction 2: an acknowledgement in the quiet between two parts answers the question of the next part.** `caller_went_on` clears `_next_part_facts` when the new words began after the bot fell quiet, and again in the `answered_after_question` branch.
- **What it does** (reproduced through frames on the handed-over tree). A line of two texts: an answer to the caller's own question, then the waiting question.
  - The caller acknowledges 0.8 s before the end of the first part. The word is kept and waits for the next part.
  - The caller acknowledges once more in the quiet between the parts.
  - The question starts. Nothing is dropped. The finalize fires under the question and both words are dispatched as its answer.
  - This is the case L8 exists for: an acknowledgement of the bot's answer, said before the question.
- **What your change gets right.** `audible()` checks that the held text is still nothing but acknowledgements. Content added in the gap stays in the buffer; the prototype dropped it. Keep that check: it is the protection, and it does not need the clearing.
- **The correction.** Remove both assignments of `_next_part_facts` in `caller_went_on`. I tried this on a copy of the handed-over tree with Correction 1: your tests, the 90 prototype tests and the ratchet test pass (204 passed).
- **Tests.** A line of two texts, a word kept at the end of the first part, then words that began after the bot fell quiet, then the next part: a second acknowledgement is dropped with the first (`next_part` true, nothing dispatched); content is kept and dispatched with no drop event.

**Checked and accepted as handed over.**
- **Full unit and golden run on the handed-over tree:** 11,585 passed, 4 skipped, 2 failed. The two failures are the two expectations above.
- **The 90 prototype tests** pass on the handed-over tree.
- **`voice_runtime/barge_in.py`** is the prototype line for line. **`voice_runtime/brain.py`** differs from it in layout only: 11,743 lines, no new method.
- **Improvements over the prototype that stay:**
  - the quiet between two parts of a line is not counted as playback;
  - a held text with a digit is never an acknowledgement, whatever the fragment cleanup removes;
  - `acknowledgement_only` refuses any text with a question mark;
  - the drop event of a next part carries the timing facts;
  - the tests run on their own clock.
- **One assumption checked on DEMO, read-only, counts only** (982 calls since 2026-11-20, 6,784 bot texts). The rule judges a held word when the bot falls quiet, and a reply's audio can fall quiet and start again inside one text. That happened in 311 texts with no caller event near it. A word was held at that moment in 3 of them. The rule needs no extra wait for it.

**Run and report** as `### Step L8: report 2 (Codex)`: the two new test files, `tests/unit/test_background_opt_in.py`, `tests/unit/test_turn_shadow_production_mode.py`, `tests/unit/test_midday_call_review_runtime.py`, `tests/unit/test_core_ratchet.py`, and the eight `--check` runs. Claude runs the full suite and the audio cases on LOCAL after that.

### Step L8: report 2 (Codex)

**READY FOR REVIEW.** Both replay tests that blocked the first handover passed with the private clips present.

- **Replay expectations.** In `tests/fixtures/background_replay_baseline.json`, this round sets only `continuous_review_1.interrupted` to `false`. A field-by-field check of all 20 rows against `74b635d0` found only the two authorized flag changes across both rounds. In `tests/unit/test_turn_shadow_production_mode.py::test_tenant_overrides`, the default must interrupt for `incident_later` and must continue for `overlap_no`. Both cases exercise the tenant overrides and the legacy/shadow delivery comparison.
- **Question boundaries.** In `voice_runtime/overlap_speech.py`, a full stop splits sentences only before whitespace. The other sentence marks can still separate adjacent sentences. Four additions to `tests/unit/test_acknowledgement_overlap.py::test_window_and_first_sentence` check both the span and the first-sentence result for a time, decimal, email address and unspaced danda.
- **Speech between parts.** In the same runtime module, `caller_went_on` retains the timing facts until the next audible part can check the merged words. The new frame test covers an acknowledgement and a substantive answer spoken during the gap, with both guard settings and with the first word in either the answer window or the early-reask interval. Two affirmations are dropped together at the next part. Added content dispatches once. The test uses two agreeing words because the existing classifier treats mixed polarity as a possible correction.

**Verification**

| Local command | Result |
| --- | --- |
| `env/bin/python -m pytest -q --tb=no --show-capture=no tests/unit/test_{acknowledgement_overlap,barge_in_acknowledgements,background_opt_in,turn_shadow_production_mode,midday_call_review_runtime,core_ratchet}.py` | 295 passed, including both replay expectations. |
| `env/bin/python -m pytest -q --tb=no --show-capture=no tests/unit/test_{pipecat_112_followups,core_purity,brain_workflow_routing,hold_wait_handling,pending_ask,brain_hybrid_intents}.py` | 227 passed in the source-reader and fast checks. |
| `env/bin/python -m tests.golden.<suite>.record --check` for `brain`, `assembly`, `reply` and `dialog`, each with `env -u TURN_POLICY` and `env TURN_POLICY=shadow` | All eight byte-identical. Each selector checked 300 + 15 + 11 brain cases, 200 assembly, 134 reply and 232 dialog cases. |

An isolated check with the pre-correction splitter and marker clearing restored in memory reproduced the three question-span failures and four acknowledgement-gap failures with the final fixtures. The same cases passed in the 295-test run. The working tree is unstaged. The full suite and LOCAL audio calls remain with Claude for review.

### Step L8: review, final (Claude)

**Verdict: APPROVED** (`3a8a879b`).

**Report 2.** The four points of the first review are done as written.
- **Replay expectations.** The fixture differs from the handover in the two rows named, and in nothing else. `test_tenant_overrides` states per clip whether the default interrupts.
- **Sentences.** A full stop ends a sentence only before whitespace. A time, a decimal and an e-mail address stay inside their question, and a danda followed directly by the question still gives two sentences.
- **Words in the quiet between two parts.** `caller_went_on` no longer ends the wait for the next part. The probe of the first review passes: two acknowledgements are dropped together when the line goes on, and content is kept and dispatched once.
- **`voice_runtime/overlap_speech.py`** differs from my trial copy of the corrections only in how the split expression is written.

**Code.** It matches the step text as amended.
- `voice_runtime/barge_in.py` is the prototype line for line. `voice_runtime/brain.py` has 11,743 lines (the step allowed 11,746), no new method, and `_handle_turn`, `_drop_stale_held_short_text` and `_held_answer_window` untouched.
- `settle_held_acknowledgement` reads the bot's line before it calls any brain method, so a call with no line on record behaves as before. The goldens confirm it.
- No new setting, no new event kind, no tenant file touched.

**Tests.** 123 new cases: 121 in the two new files, 2 in `tests/unit/test_midday_call_review_runtime.py`. They run on their own clock, with the tenant guards off and on. My 90 prototype tests and the probe pass on the final tree; they stay outside the repository.

**Behavior after L8**, for every bot.
- **A listening signal** ("haan", "achha", "theek hai", "okay", a hum, also two or three in a row) said before the bot's question, in the first second of it, or over a line that asks nothing: the bot is not cut, and nothing is answered.
- **A valid answer** begun in the last part of the question (its second half, at most 2 s) or after it: accepted, as before.
- **A word inside the question but before that:** not accepted on its own. The caller's next words within 1.5 s are the answer. When nothing comes, a workflow step's question is put again once.
- **A real interruption** (a question, a wait or stop request, any content, also after an acknowledgement in the same breath): the bot stops, as before.

### Full check on the final tree (Claude, 2026-12-09)

Run on the tree of `3a8a879b`, at low priority beside the audio calls.
- **Goldens:** 8 of 8 byte-identical (legacy and `TURN_POLICY=shadow`).
- **Ordinary phase:** 11,598 passed, 4 skipped, 1 failed. That is L7's 11,476 plus the 123 new cases.
  - The failure is `tests/unit/test_workflow_checkpoint_reconnect.py::TestDroppedConnection::test_call_continues_after_the_connection_is_dropped`: a workflow timed out while the audio calls ran beside it. Its file passes alone (7 passed).
  - The run of the first handover, alone on the machine, failed only on the two replay expectations.
- **Timing phase:** 194 passed.
- **Integration:** 11 failed, 1,064 passed. All 11 are on the known list: the 10 of the 2026-12-06 base run and the flaky API-token test of the L7 record.

### LOCAL audio on the final tree (Claude, 2026-12-09)

Two side workers were started from the tree of `3a8a879b`: one with Haier's own turn settings (both guards on), one with the guards off. The runner placed real calls with synthesized caller audio: the 20 cases of `haier/qa/haier_voice_cases_backchannel.json`, 76 calls in all. The table of the record above was made on the prototype; this is the same on the delivered code.

| Cases | What the caller does | Result on both settings |
| --- | --- | --- |
| BC-01 to BC-08, BC-17 | One to three acknowledgements over the 16 s purpose line, Hindi and English, then silence | 20 of 20 calls: not cut by the word, the word dropped, the question asked once, nothing answered. In BC-05 nothing was transcribed. |
| BC-09 | "ji haan" about 1 s before the question ends | 4 of 4 valid calls: taken as the answer, the bot is not cut, the question is not repeated |
| BC-10, BC-11 | A question, and a wait request, 4 s into the purpose line | 4 of 4: the bot stops and responds |
| BC-12, BC-13 | A yes after the question; a content answer over its last second | 4 of 4: the answer, next question |
| BC-14, BC-15, BC-16 | An acknowledgement while the bot answers the caller's own question | 14 of 14: dropped, the waiting question is asked and not answered |
| BC-18 | "ji" early inside a question, the answer right after the question | 2 of 2: the answer is taken, the question is said once |
| BC-19 | "ji" early inside a question, then silence | 2 of 2: the question is put again once, then the answer is taken |
| BC-20 | A whole call with acknowledgements over two bot lines | 6 of 6: both groups of acknowledgements dropped, every question said once. 3 calls ended with the expected outcome; 3 did not end in time (see below). |

**What the other calls were.**
- **Timing of three cases.** BC-09, BC-14 and BC-15 placed their word by a fixed delay, and the bot line's length varies by a second between calls. In 3 of their first 18 calls the word fell elsewhere than the case's title says, and the runtime followed the rule for where it fell:
  - once 2.4 s before the end of the question: the question was put again once;
  - twice in the last 1.3 s of the repeated question: taken as its answer.
  - `42ae6fa4` retimes the three cases. The 18 calls after that are the rows above. Two of them, both BC-09, hit the LOCAL workflow timeout on the identity turn and are invalid.
- **BC-15, first two calls:** speech-to-text misheard the synthetic identity answer. Invalid, repeated.
- **BC-03 on the guards-off setting, 2 of 3 calls:** the caller's identity answer arrived as two finals and the second cut the first second of the purpose line. That is the existing late merge, before the acknowledgement was spoken.
- **BC-20, 3 of 6 calls:** a decision took 4 s or more on LOCAL, the script spoke its next answer before the bot's next question, and the call did not close in the 18 s the case allows. Two of them ran beside the unit suite. The acknowledgements and the questions were right in all six.

### What the owner can test after L8 (Claude, 2026-12-09)

Deploy as before: pull on DEMO, then restart `'echosphere-gateway@*'` when no call is active. Keep `TURN_POLICY=shadow`. Call DEMO, not production. Any bot with a workflow will do (Haier, Wordline, Zepto MDND, Jio); the rule has no tenant setting.

1. **Listening words over an explanation.** After the identity question, the bot explains why it calls and ends with a question. While it explains, say "haan" or "achha" once or twice, then stay silent. The bot keeps talking to the end of its question and does not move on. Answer the question now: the bot moves on.
2. **Two words.** The same with "theek hai" or "haan ji". The bot is not cut.
3. **An answer as the question ends.** Say "haan" during the last second of a question. The bot takes it as the answer and does not ask again.
4. **"Ji" in the middle of a long question, then the answer.** Say "ji" about halfway through a long question, and answer right after it ends. The bot takes the answer. It does not repeat the question.
5. **"Ji" in the middle of a long question, then silence.** Stay silent after the question. After about a second and a half the bot asks the question again, once. Answer it: the bot moves on.
6. **A real interruption.** During the explanation ask "aap kahan se bol rahe hain?", or say "ek minute rukiye". The bot stops and responds, as before.
7. **An acknowledgement of the bot's own answer.** Ask "aap kaun si company se bol rahe hain?". While the bot answers, say "theek hai". The bot goes on, asks its waiting question again, and waits for your answer.
8. **"Nahin nahin" with and without content.** During the explanation say "nahin nahin, maine mana nahin kiya": the bot stops. A bare "nahin nahin" alone does not stop it; the bot finishes its question and you answer then.

**Not covered, as noted in the record.**
- "samajh gaya", "got it" and similar words, and languages other than Hindi, English, Tamil and Malayalam: handled as today.
- The opening greeting keeps the L5 and L6 rules.
- A bot that stops on sound alone (no transcript required, no provisional hold) can still be cut by a long acknowledgement; it then says its line again and does not move on.

Claude then reads the calls read-only, as before.

### Real-line test calls of 2026-12-10 (owner; record by Claude)

**Deployment.** On the owner's word ("push on demo and pull and restart demo") the branch was pushed at `f38cb4af`, DEMO was fast-forwarded from `f361d3e` to `f38cb4a`, and the API, the voice runtime and the four gateway instances were restarted at 10:25:00 IST with no call active. `TURN_POLICY=shadow` is unchanged. Production was not touched.

**The calls.** One campaign at 11:01 IST: 13 calls of the Haier bot at the same time. 4 ended within 4 s, during the greeting. 9 held a conversation. Read-only from the call records and the gateway journal.

**L6 to L8 on these calls.**

| Step | What happened | Calls |
| --- | --- | --- |
| L8 | An acknowledgement during the purpose explanation was dropped (`acknowledgement_before_ask`). The bot was not cut and asked its question once. | `cv_53d7f4d6a98c` |
| L8 | A yes as the question began was dropped, not taken as the answer. The caller then declined, and the bot took the declining branch. | `cv_914b026188aa` |
| L6 | A yes, or a contact check with a yes, said during the greeting did not confirm the identity. The answer after the question did. | `cv_53d7f4d6a98c`, `cv_ae9b8f1ddedf` |
| L1 | The purpose line was cut after 2.26 s and spoken again in full (`unheard_reply_not_answered`, `question_not_started`). | `cv_9f5adce91192` |

No call shows a regression from L6, L7 or L8.

**Problems found. All of them predate L6 to L8.**

| # | What happened | Calls | Where |
| --- | --- | --- | --- |
| 1 | After a question the bot added the workflow error line ("something went wrong, connecting you to an agent"). No transfer followed. The caller's "okay" to that line was then taken as a yes to the question. | `cv_53d7f4d6a98c`, `cv_2c9306fb6a43` | Haier flow v85 on DEMO exceeds the step budget of 30. The journal has `exceeded step budget` at 11:02:03 and 11:02:10. The repaired flow (LOCAL v97, `max_node_steps` 120) is not published on DEMO. |
| 2 | The identity question was asked five times although the caller confirmed in the question's own words. | `cv_ae9b8f1ddedf`; once in `cv_9f5adce91192` | Shared runtime. Step L10. |
| 3 | The purpose line was never spoken. | `cv_bb1873f32d19` | Shared runtime. Step L9. |
| 4 | Speech-to-text heard the word "police" in a garbled identity answer. The emergency rule announced a transfer. No transfer happened, the bot went on, and the call is recorded as `transferred`. | `cv_ae9b8f1ddedf` | Shared runtime: one keyword decides. Not changed here: an owner decision. |
| 5 | The caller agreed twice and asked when the technician would come. The bot closed the call as "not confirmed". | `cv_9f5adce91192` | Haier flow and understanding of an answer with a question. To be tested on the repaired flow. |
| 6 | "Who fixed it" was asked five times in one call. In another the bot repeated the caller's answer and still asked again. | `cv_3315ddc07b0f`, `cv_2952290936df` | Haier flow and understanding. To be tested on the repaired flow. |
| 7 | The repeat of the purpose line was cut after 0.9 s as well, and a sentence that began with yes was taken as the answer to the question nobody heard. | `cv_9f5adce91192` | Shared runtime, by design: one repeat per reply. Open. |

**Speech-to-text on this campaign.**
- The lone word "abhi" came 9 times in 16 calls. On ordinary days it comes 1 to 8 times in 110 to 137 calls.
- Several finals were 3 to 12 s late (`stt_final_late`), and several turns took 2.5 to 5 s to answer.
- The 13 calls ran at the same time. Claude's reading is that the people sat in one room and the phones picked up each other's speech. That is not verified.

**Identity without a decision engine.** The Haier bot runs without the decision engine (`decision_engine: unavailable` on all 51 of its understood turns today, and on every Haier turn since 2026-12-07). Its identity gate therefore accepts the deterministic rule only. Since 2026-11-20 the classifier labelled 13 turns in 8 Haier calls with the confirmation intent at 0.85 or more while the gate asked again.

**What follows.** Steps L9 and L10 above. Problem 1 needs the owner's word for a DEMO database change (publishing the repaired Haier flow). Problems 4 and 7 are owner decisions. Problems 5 and 6 are checked on LOCAL with the repaired flow before anything is proposed. Their result is in "Problems 5 and 6 of the 2026-12-10 calls on the text harness" below.

### Step L9: report (Codex)

**READY FOR REVIEW** on `turn-ownership-audio-quality` at handover `61ee4492`. New speech during an in-flight workflow entry now takes the existing cancel, rollback and merge path even after a long measured pause. The merge event gets the workflow name from the open turn while the active workflow is still unset.

**Changes by logical group**

- **Workflow entry and regression tests.** `voice_runtime/brain.py::_on_user_started_speaking` checks the workflow claimed by the open turn as well as the active workflow. New `tests/unit/test_workflow_entry_turn_cancelled.py` drives real speaking and transcript frames into a four-node workflow with an in-memory checkpointer. A saver event signals the selected write before its 0.2 s delay. After a 4.7 s simulated speech gap, cancellation at either write 1 or write 2 yields one merged caller turn, one bot reply containing the purpose and numeric question, and an active flow. The uninterrupted control writes at least two checkpoints and delivers that same reply.
- **Completed-turn fixture.** The single added line in `tests/unit/test_brain_unheard_reply.py::dispatch_and_finish` marks the engine result committed. The existing long-gap tests for a completed workflow turn and an in-flight chat turn both passed.
- **Assembly recording.** `env/bin/python -m tests.golden.assembly.record` produced 200 cases and 996,797 bytes. A raw-byte comparison grouped by case header against `61ee4492` found exactly one changed case, `long_pause_workflow_uncommitted`. The other 199 cases and the three other recording suites match the handover byte for byte.

**Assembly case diff** (virtual milliseconds, with caller text elided and unchanged snapshot fields omitted). The full JSONL diff is available with `git diff -U0 61ee4492 -- tests/golden/assembly/assembly.jsonl`.

```diff
+5000  event unheard_turn_merged_uncommitted (gap_s=5.0, workflow=booking)
-5000  _supersede_unheard_reply → _on_reply_interrupted → event unheard_reply_superseded (reply_dropped=false)
-5000  push UserStartedSpeakingFrame → _flush_pending_controls → _start_backchannel_monitor → task.finish(1, done)
+5000  _rollback_open_turn → workflow.request (session=s-test, workflow=booking, user_text=<first utterance>)
+5010  workflow.result(true) → event workflow_turn_rolled_back (workflow=booking)
+5010  event turn_merged_late_final → notify turn_rewound (first utterance)
+5010  push UserStartedSpeakingFrame → _flush_pending_controls → _start_backchannel_monitor → task.finish(1, done)
-5110  end: segments=[], workflow=null; after.cleanup: workflow=null
+5110  end: segments=[<first utterance>], workflow=booking; after.cleanup: workflow=booking
```

The assembly harness restores its saved previous workflow, `booking`. The new engine tests start with no active workflow and verify re-entry through the configured intent.

**Local checks**

| Command | Result |
| --- | --- |
| `env/bin/python -m pytest -q tests/unit/test_workflow_entry_turn_cancelled.py` | On the handover runtime both cancellation cases failed at the missing merge event and the uninterrupted control passed. With L9, all 3 passed in each of 8 consecutive runs. |
| `env/bin/python -m pytest -q --tb=no --show-capture=no "${l9_units[@]}" tests/golden` | 3,963 passed, 3 dependency deprecation warnings. The array contained the 28 unit files matching the L9 search plus 8 fast-check, ratchet and source-reader files. |
| `env/bin/python -m tests.golden.<suite>.record --check` for `brain`, `assembly`, `reply` and `dialog`, each under `env -u TURN_POLICY` and `env TURN_POLICY=shadow` | All 8 passed. |
| `wc -l voice_runtime/brain.py` and method-body comparison to `61ee4492` | 11,743 lines and 267 methods. Only `_on_user_started_speaking` differs. `_handle_turn` matches byte for byte. |
| `git diff --stat 61ee4492`, `git diff --check` and `git diff --cached --exit-code` | Four tracked paths differ: the plan, assembly recording, completed-turn helper and brain. The new regression file is untracked. Whitespace and index checks passed. |

### Step L9: review (Claude)

**Verdict: APPROVED** (`0aeea9e6`).

**Code.** It matches the step text: two lines in `_on_user_started_speaking`, and the comment above them. Codex also re-wrapped the six existing comment lines, with no change of wording.
- The open turn's workflow claim is cleared at every dispatch and set only just before the engine call. "Claimed and not committed" therefore means one thing: this turn's engine call started and has not returned.
- That also covers an entry turn whose engine call failed or timed out and whose error line has not been heard yet. New speech then rewinds and merges it, as it already did inside an active workflow.
- The brain has 11,743 lines and 267 methods. `_handle_turn` is untouched.

**Tests.** `tests/unit/test_workflow_entry_turn_cancelled.py` has 3 cases through real frames and the real engine. I ran it on the runtime without L9: the two cancellation cases fail and the control passes. With L9 it passed in 3 of 3 runs of mine and in 8 of 8 of Codex's.

**Golden.** The assembly recording is byte-identical to the one my prototype produced. One case differs from the handover, `long_pause_workflow_uncommitted`, as the step text allows.

**Full check on `0aeea9e6`'s tree.**
- **Goldens:** 8 of 8 (legacy and `TURN_POLICY=shadow`).
- **Ordinary phase:** 11,602 passed, 4 skipped, 0 failed.
- **Timing phase:** 192 passed, 2 failed: both transports of `test_room_fills_the_silence_and_sits_under_the_reply` in `tests/unit/test_background_ambience.py` (one late audio chunk, one 0.2 s gap in the room sound). L9 does not touch that code. Run alone, the file's 28 timing cases passed 3 times of 3. I read the two failures as machine load, not as a result of this step.
- **Integration:** 11 failed, all on the known list of the base tree. No new failure.

### Step L10: report (Codex)

**BLOCKED under §11 rule 3.** The requested rule works for the Hindi and English fixtures. Its specified comparison cannot deliver the stated every-language behavior on the repository's own Tamil and Malayalam identity questions. Both questions are recognized. Even with the recognized English leading word `yes`, repeating the last word of either question leaves identity open.

**Reproducer.** This uses the authored re-ask and a synthetic reply. No recording or caller transcript is needed.

```python
from voice_runtime.identity_confirmation import IdentityConfirmation, identity_reask
from voice_runtime.spoken_text import normalize_word

for locale in ("ta", "ml"):
    question = identity_reask(0, locale, "Mira")
    word = question.split()[-1].rstrip("?")
    tracker = IdentityConfirmation(mode="standard", subject_name="Mira")
    tracker.observe_bot(question)
    print(locale, tracker.is_identity_ask(question), repr(normalize_word(word)), tracker.rule("yes " + word))
```

Output was `ta True '' None` and `ml True '' None`. In `voice_runtime/spoken_text.py`, `transliterate` maps Devanagari and `normalize_word` removes characters outside ASCII letters and digits. `normalize_words` then drops empty keys. L10 specifies these functions for recording and matching question words. **Reviewer disposition needed:** bound this step to words for which the helper produces keys, or amend the comparison for native-script words. An unrelated native-script word must remain distinguishable from a repeated question word.

**Changes by logical group**

- **Language categories.** `shared/orchestration/lang/base.py` defines `filler_words` with an empty default. `hi.py` and `en.py` supply the specified demonstratives and emphasis particles.
- **Identity rule.** `voice_runtime/identity_confirmation.py` keeps the normalized words of observed identity-question sentences on the call's tracker. The final check after a leading affirmation admits those words, fillers, and subject-name keys. The new allowance requires question vocabulary so collections callers of the bare function retain their existing reading. A pure contact check stays open: the Latin token `hi` is both a Hindi particle and an English greeting. Applying the allowance unconditionally made the in-memory workflow accept `yes, hi`; the final implementation uses the existing contact-check predicate and preserves the strict go-ahead re-ask.
- **Tests.** New `tests/unit/test_identity_echo_answers.py` covers standard and strict answers, a different person's name, negation, questions, own words, contact checks, per-call isolation and vocabulary accumulated at a re-ask. The brain and in-memory graph test verifies one `workflow_identity_accepted`, the `identity_confirmed` rule outcome, the first business question and zero decision calls.

**Verification**

| Command | Result |
| --- | --- |
| `env/bin/python -m pytest -q --tb=short --show-capture=no tests/unit/test_identity_echo_answers.py` | 51 passed. On the handover runtime, 15 of the initial 46 cases failed, including the graph acceptance case. |
| `env/bin/python -m pytest -q --tb=no --show-capture=no "${l10_units[@]}" tests/golden` | 5,940 passed, 4 skipped, 152 dependency warnings. The array held all 77 matching L10 unit files after the specified exclusion, plus the fast checks, source reader, ratchet and purity (82 unique unit files). |
| `env/bin/python -m tests.golden.<suite>.record --check` for `brain`, `assembly`, `reply` and `dialog`, each with `env -u TURN_POLICY` and `env TURN_POLICY=shadow` | All eight byte-identical to the L9 handover recordings. |
| `git diff --stat 50e17dea`, `git diff --check`, `git diff --cached --exit-code` | Five tracked paths differ, including this plan. The new test file is untracked. Whitespace and index checks passed. |

### Step L10: review (Claude), round 1

**Verdict: CHANGES REQUESTED.** The block is resolved by bounding the step. Two small changes follow from it and from one error in my step text.

**Disposition of the block.** Codex is right: `normalize_word` gives no key for Tamil and Malayalam script, so a word of such a question is never matched. The reply stays open, which is the safe side. I bound the step to Latin and Devanagari and amended the step text (purpose and out of scope).
- The identity rule has no Tamil or Malayalam yes today. A native-script comparison alone would read almost nothing.
- Extending the rule to those languages is a separate step. It needs real examples first.

**Code as delivered.** It matches the step text, with two additions of Codex's that I accept.
- A softener that does not follow a go-ahead still leaves the reply open, also when the question contains it.
- A yes with nothing but a contact check stays open (`contact_check_only`). The romanized "hi" is a Hindi particle and an English greeting.
- My 29 prototype tests pass on this code unchanged.

**Change 1: remove "bhi" and "भी" from `filler_words` in `shared/orchestration/lang/hi.py`.** This is my error in the step text. After the re-ask "…क्या आप <name> जी हैं?" the reply "हाँ, <name> भी हैं।" confirms the identity on this code. It says that the person is there as well, which means somebody else is speaking. Add tests:
- that reply stays open after the opening and after the re-ask;
- "हाँ, भी।" stays open;
- "हाँ जी, बात तो हो रही है।" and a reply with "ही" still confirm.

**Change 2: tests for the script bound.** For the authored Tamil and Malayalam re-asks (`identity_reask(0, locale, name)`), a yes followed by the last word of the question stays open, and so does a yes followed by an unrelated word in that script. This is your reproducer as a test.

**Known and left as it is.**
- The words of a whole identity question sentence count, including a lead-in such as "माफ़ कीजिए," in the same sentence. After a leading yes they add nothing a bare yes does not already mean.
- A name is compared by its consonant skeleton, as `_self_identified` already does. A different name with the same skeleton after a yes passes ("Rohan" and "Rehana").

**Run and report.** As in the step text. Write `### Step L10: report (Codex), round 2`.

### Step L10: report (Codex), round 2

**READY FOR REVIEW.** On the round 1 implementation, six new cases reproduced false identity confirmation in standard and strict mode.

- **Hindi identity replies.** In `shared/orchestration/lang/hi.py`, removed `bhi` and `भी` from `filler_words`. The new L10 test file, `tests/unit/test_identity_echo_answers.py`, checks that a yes saying the named person is also there leaves identity open after both the opening and the re-ask. A bare yes with either spelling of the particle also stays open. Affirmative echoes with the emphasis particles `तो` and `ही` still confirm. The workflow test now uses `तो` in its synthetic affirmative reply and retains all its gate assertions.
- **Script coverage.** The same test file exercises the authored Tamil and Malayalam questions from `identity_reask(0, locale, "Mira")`. Each question is recognized. A leading English yes followed by its last word, or by an unrelated word in that script, leaves identity open.

| Command | Result |
| --- | --- |
| `env/bin/python -m pytest -q --tb=line --disable-warnings --show-capture=no tests/unit/test_identity_echo_answers.py -k 'also or emphasizing or native_script'` before the vocabulary edit | 6 failed, 6 passed, 51 deselected. All six failures were false confirmations. |
| `env/bin/python -m pytest -q --tb=short --show-capture=no tests/unit/test_identity_echo_answers.py` after the edit | 63 passed. |
| `env/bin/python -m pytest -q --tb=no --show-capture=no "${l10_units[@]}" tests/golden` | 5,952 passed, 4 skipped, 152 warnings. The 82 unique unit files cover the step's search and exclusion, fast checks, source reader, purity and ratchet. |
| `env/bin/python -m tests.golden.<suite>.record --check` for `brain`, `assembly`, `reply` and `dialog`, each with `env -u TURN_POLICY` and `env TURN_POLICY=shadow` | All eight passed against the existing recordings. |
| `git diff --stat 50e17dea`, `git diff --check`, `git diff --cached --exit-code` | Five tracked paths differ from handover, including this plan. The L10 test file is untracked. Whitespace and index checks passed. |

### Step L10: review (Claude), round 2

**Verdict: APPROVED** (`66727700`; audio cases `aad0878c`).

**Round 2 changes.** Both are done as asked.
- "bhi" and "भी" are out of the Hindi filler words. "Yes, <name> is there too" stays open after the opening and after the re-ask, in both modes.
- The authored Tamil and Malayalam re-asks: a yes followed by the question's last word, or by an unrelated word in that script, stays open.

**Tests.** `tests/unit/test_identity_echo_answers.py` has 63 cases. My 29 prototype cases also pass on this code. I probed 30 more replies by hand. A negation, a question word, a relative, a softener, another name and a word of the caller's own each leave the reply open.

**Full check on `66727700`'s tree.**
- **Goldens:** 8 of 8 (legacy and `TURN_POLICY=shadow`), byte-identical to L9.
- **Ordinary phase:** 11,665 passed, 4 skipped, 0 failed. That is L9's 11,602 plus the 63 new cases.
- **Timing phase:** 194 passed. The two ambience cases that failed under load in the L9 run passed.
- **Integration:** 11 failed, all on the known list of the base tree.

### LOCAL audio after L9 and L10 (Claude, 2026-12-10)

Cases: `haier/qa/haier_voice_cases_identity_echo.json`, synthetic caller sentences, two calls each, on a LOCAL worker started from the final tree.

| Case | Caller's answer to the identity question | Result |
| --- | --- | --- |
| IE-01 | yes + the question's verb phrase | 2 of 2: confirmed by the identity rule, the question asked once, the purpose line follows |
| IE-02 | yes + the name + the rest of the question | 2 of 2: the same |
| IE-03 | yes + a demonstrative + the verb phrase + a go-ahead | 2 of 2: the same |
| IE-04 | yes + another name + the verb phrase | 2 of 2: the rule leaves it open. The decision engine then judged it: once "is <name> there?", once it accepted the caller. That is the engine's judgement, as before L10 |

- No decision call was made on the six confirmed calls.
- In one IE-01 call speech-to-text delivered the answer as two finals, the second 8.5 s late. The bot waited 18.9 s. DEMO has no such silent wait after a merge: in 485 merges since 2026-12-05 every wait of 3 s or more had caller speech in it. I read it as LOCAL speech-to-text and did not pursue it.

### Problems 5 and 6 of the 2026-12-10 calls on the text harness (Claude, 2026-12-10)

**A configuration difference found on the way.** The Haier bot on DEMO has `goal_engine_enabled: false` in its LLM settings. LOCAL does not have that key. This is why no decision is made on DEMO (`decision_llm_requests` is 0 on every Haier call since 2026-12-09). All LOCAL Haier QA of November ran with the decision engine. I do not know who set it or why.

**Method.** `haier/qa/run_text_cases.py` on the committed tree, with the effective configuration exported read-only from each environment. Synthetic caller sentences, three conversations per case. Nothing is written to a database.

| Case | DEMO as it runs (flow v85, engine off) | Flow v85, engine on | Flow v97, engine off | LOCAL as it runs (flow v97, engine on) |
| --- | --- | --- | --- | --- |
| Problem 5: yes + "what time will he come?" at the forward question and again at its confirmation | 1 of 3 (2 closed as "not confirmed") | 0 of 3 | 3 of 3 | 3 of 3 |
| Problem 6: "he did it" to "technician or on its own?" | 0 of 3 (question asked 3 times) | 0 of 3 | 0 of 3 | 3 of 3 |
| Problem 6: "the technician fixed it" in plain words | 3 of 3 | 3 of 3 | 3 of 3 | 3 of 3 |
| Problem 6: "it got fixed" four times, never saying who | closes as "not confirmed" after 2 asks | the same | the same | the same after 3 asks |

**Reading.**
- Problem 5 is in the old flow. The repaired flow v97 handles it with or without the decision engine.
- Problem 6 needs both: the repaired flow and the decision engine. Without the engine an answer that points at the technician without naming him is not understood.
- A caller who only repeats "it got fixed" never answers the question. The flow closes as "not confirmed" after two or three asks. In the DEMO call the question came five times because a contact check and a restated answer each put it again.

**What DEMO needs for the Haier bot**, each a DEMO database change that needs the owner's word: publish the repaired flow (v97), and switch the decision engine on again. L9 and L10 make the bot correct without the engine on the two points they cover. They do not replace it.

### What the owner can test after L9 and L10 (Claude, 2026-12-10)

Deploy as before: push, pull on DEMO, restart the API, the voice runtime and `'echosphere-gateway@*'` when no call is active. Keep `TURN_POLICY=shadow`. Call DEMO, not production. Use the Haier bot.

1. **Identity in the question's own words.** After "kya meri baat <name> ji se ho rahi hai?" answer "haan ji, baat ho rahi hai". The bot explains why it calls. It does not ask who you are again.
2. **With the name.** Answer "haan, <your name> se baat ho rahi hai". The same.
3. **Another name.** Answer "haan, <another name> se baat ho rahi hai". The bot does not go on to the explanation.
4. **Without a yes.** Answer "baat ho rahi hai" alone. The bot may ask once more. This is not covered.
5. **Yes, then one more word at once.** Answer "haan", and half a second later say "hello" or "boliye". The bot still speaks the full explanation before its first question. Before L9 it could skip the explanation.
6. **Several people calling from one room** (as on 2026-12-10): expect more late and misheard words than on a single call. That is speech-to-text, not these steps.

Not fixed by L9 and L10, until the Haier flow v97 is published on DEMO and the decision engine is on: the "something went wrong, connecting you to an agent" line, "yes, but what time will he come?", and "he did it" as an answer.

### Deployment of 2026-12-10 evening and the emergency-rule study (Claude)

**On the owner's word** ("push, then pull and restart on DEMO; yes to all"):
- The branch was pushed at `eb6961eb`. DEMO was fast-forwarded to it and the API, the voice runtime and the four gateway instances were restarted at 19:13:48 IST with no call active. `TURN_POLICY=shadow` is unchanged. Production was not touched.
- **Haier bot on DEMO, three writes through DEMO's own API at 19:26 IST**, after the owner chose "flow v86 + engine on" from the three options shown with the exact writes:
  1. workflow revision v86: the reviewed answer-options repair on v85. By logic digest it is the LOCAL v97 (no node differs).
  2. release v0.1.28, which pins v86.
  3. `llmSettings.goal_engine_enabled` false to true; no other key changed.
- **Verified by export afterwards:** the runtime loads v86, the engine is on, and only those three configuration keys differ from before.
- **Roll back:** publish a release with the v85 content and set the flag back. Not the Studio's Rollback button.

**Read-only findings behind that choice:**
- The decision engine had been switched off in the Studio on 2026-12-04 at 12:24 IST with the Haier tenant-admin login. That update changed only this key.
- Median reply time of the Haier bot on DEMO: 1.75 s with the engine on (404 turns, 11-24 to 12-04) and 1.56 s with it off (327 turns since). The code also changed in between.
- **Text harness on DEMO's own configuration, code `eb6961eb`:** as it ran, 139 of 223 conversations (56 of 89 cases); with v86 and the engine on, 201 of 223 (79 of 89). One case reads worse, CB-07 ("busy, call later" right after the identity): before, the bot only asked the identity again and again; now it goes on to the purpose. Neither is the polite close the case expects. It needs the opening line the owner has not chosen yet.

**Emergency rule (owner: study and fix):** the numbers are in `### Step L11: text`. The second half of the problem is separate: in that call the switch never took up the transfer.
- DEMO since 2026-09-01: 59 transfer requests. In 58 the media socket closed within 0.3 s of the request. In this one it stayed open for 128 s, the caller went on talking to the bot, the bot could not close the call, and the record says `transferred`.
- The gateway log shows the transfer message leaving for the switch. Why the switch did not act is not visible from this repository.
- **Owner's other answer:** a second cut of a replayed reply stays as it is for now.

### Step L11: report (Codex)

**READY FOR REVIEW** at handover `ef899f4f`. A lone police mention now reaches the active workflow. A police request with a call for help still preempts that workflow with action `transfer` and reason `emergency`.

**Changes by logical group**

- **Emergency vocabulary and routing.** `shared/orchestration/lang/base.py` defines the two optional weak-word and support lists. `en.py` and `hi.py` supply the patterns. The Hindi word boundaries keep names ending in `mar` and brand names containing the police word from matching. `shared/orchestration/router.py:detect_emergency` accepts a strong match immediately and checks both new lists against the same utterance for a weak match.
- **Regression coverage.** New `tests/unit/test_emergency_weak_words.py` uses synthetic English, Roman Hindi and Devanagari phrases to exercise requests, ordinary place and brand names, line faults, workflow precedence and pack compilation. The existing platform-command test also exercises its four original emergency phrases.

On resuming, inspection against item 5 found that the station fixture described a nearby police post. A second synthetic fixture names the station itself. The focused suite, §11 regression selection and eight recording comparisons below were all rerun on this working tree.

| Command | Result |
| --- | --- |
| `env/bin/python -m pytest -q --tb=no --show-capture=no tests/unit/test_emergency_weak_words.py` on the initial 46 cases against the handover runtime | 28 failed, 18 passed. The failures included an emergency handoff for a lone police mention inside an active workflow. |
| `env/bin/python -m pytest -q --tb=short --show-capture=no tests/unit/test_emergency_weak_words.py tests/unit/test_platform_commands.py` | 66 passed. |
| `env/bin/python -m pytest -q --tb=no --show-capture=no "${l11_units[@]}" tests/golden` | 2,990 passed, one SDK deprecation warning. The array contains all three files from the specified grep, the core ratchet and purity, and the four routing, hold/wait, pending-ask and intent fast-check files. |
| `env/bin/python -m tests.golden.<suite>.record --check` for `brain`, `assembly`, `reply` and `dialog`, each under `env -u TURN_POLICY` and `env TURN_POLICY=shadow` | All eight matched the existing recordings byte for byte. |
| `git diff --stat ef899f4f`, `git diff --check`, `git diff --cached --exit-code` | Five tracked files differ, including this plan. The new test file is untracked. Whitespace and index checks passed. |

**Scope of the rule.** A genuine emergency expressed only by a weak word also follows normal routing. The support check uses words from all registered packs. The Hindi pack requires a verb with the phone/call noun, while the English word `call` can supply support in a mixed-language utterance. The checks above used local synthetic inputs and frozen fixtures.

### Step L11: review (Claude)

**APPROVED**, commit `5d154041`. One round.

- **The code is the step.** The two lists are in the packs, the router asks for both on the same utterance, and nothing else in `decide` moved. The Hindi patterns are bounded on both sides, so a name that ends in "mar" no longer matches.
- **The tests are Codex's own phrases** (56 cases): strong words alone, the weak words with a call for help in three scripts, 23 ordinary mentions, the route inside an active workflow, and each pack's lists.
- **Real turns, read-only, final patterns:** 21,973 caller turns on DEMO and production since 2026-09-01. The old rule fires on 8, the new rule on 0, and no other turn changes. The 8 are the ones in the step text; none was an emergency.
- **One reading to know about.** "The police were calling" with the Hindi verb "kar" after "call" still counts, because "call" plus a form of "kar" is a support. No real turn has it.
- **A machine suspend interrupted Codex's turn** on 2026-12-10 during the test run. It resumed on 2026-12-11, added one more test phrase and more spellings, and ran its checks again on the final tree.

**Full check on the final tree:**
- The eight golden `--check` runs: byte-identical to the recordings (assembly 996,797 bytes, reply 1,168,110, dialog 7,607,579).
- Unit and golden, not timing: 11,720 passed, 4 skipped. Timing: 194 passed.
- Integration: 10 failed, all in the known list; 1,065 passed.
- The new file, `tests/unit/test_platform_commands.py`, the ratchet, the purity test and `tests/golden` were run once more after Codex's last edit: 2,756 passed.

### Step L12: report (Codex)

**BLOCKED under §11 rule 3.** The first unconfirmed transfer is withdrawn and a subsequent workflow can close. If the caller asks for another handoff, the brain sends a fresh control as required by item 6. The FreeSWITCH fork serializer drops it. The brain again holds the call open with a pending transfer, this time without a monitor that could withdraw it.

**Local reproduction.** Used the real `ConversationBrain` from the `make_brain` test harness and one `FreeSwitchAudioForkSerializer` for both attempts. For each handoff, delivered `BotStoppedSpeakingFrame` to flush its control, then passed that control to the serializer in an `OutputTransportMessageUrgentFrame`. Called `withdraw_transfer(brain)` between attempts. The serializer notification hook was an async spy.

| Attempt | Cumulative controls from brain | Wire message produced | Cumulative serializer hook calls |
| --- | ---: | --- | ---: |
| First | 1 | Yes | 1 |
| After successful withdrawal | 2 | No | 1 |

After attempt two, `brain._transfer_requested` was true and `_close_workflow_completed("example")` left `_pending_workflow_close` at `None`. At handover `12ac5c6b`, `voice_runtime/telephony.py:278` checks the serializer's per-call `_transfer_sent` flag before notifying the host. The existing `test_duplicate_transfer_control_is_sent_once` pins duplicate suppression. **Review needed:** specify how a confirmed withdrawal re-arms the serializer for a fresh request while preserving duplicate suppression for a pending request. The current step resets the recorder and brain only.

**Changes by logical group**

- **Transfer monitoring.** `shared/config.py` adds the five-second take-up setting with zero disabling the check. `voice_runtime/freeswitch.py` measures from the request, bounds the next event wait by the remaining time and clears the live recorder's transfer flag before recording `transfer_not_taken_up` and awaiting the hook.
- **Call recovery.** `voice_runtime/brain.py:withdraw_transfer` clears a pending transfer on an open brain and re-arms its silence timer. The hook in `voice_runtime/app.py:_run_call` restarts hangup monitoring with the original call arguments after a successful withdrawal. Withdrawal adds no spoken line.
- **Tests.** New `tests/unit/test_transfer_not_taken_up.py` covers elapsed setup time, the silent switch, session end, initiated state, a timely switch event, zero disabling the check, and idempotent brain recovery. It also checks workflow completion after withdrawal, a second request from the brain, and the host hook wiring. Switch time and events are scripted locally.

| Command | Result |
| --- | --- |
| `env/bin/python -m pytest -q --tb=short --show-capture=no tests/unit/test_{transfer_not_taken_up,freeswitch_transfer,freeswitch_hangup,transfer_and_speech_guards,opening_flow_prewarm}.py` | 85 passed, one SDK deprecation warning. |
| `env/bin/python -m pytest -q --tb=no --show-capture=no "${l12_units[@]}" tests/golden` | 4,237 passed, 1 skipped, one SDK deprecation warning. The array included all 40 unit files from the specified grep plus the §11 fast checks, source readers, core ratchet and purity, for 48 unique unit files. |
| `env/bin/python -m tests.golden.<suite>.record --check` for `brain`, `assembly`, `reply` and `dialog`, each with `env -u TURN_POLICY` and `env TURN_POLICY=shadow` | All eight matched the existing recordings byte for byte. |
| `git diff --stat 12ac5c6b`, `git diff --check`, `git diff --cached --exit-code` | Five tracked paths differ, including this plan. The new test file is untracked. Whitespace and index checks passed. |

### Step L12: review (Claude), round 1

**CHANGES REQUESTED.** The block is right, and the gap was in my step text: the prototype never sent a second request through the serializer.

- **What Codex found.** The fork serializer keeps `_transfer_sent` for the whole call (`voice_runtime/telephony.py`, `_serialize_control`). After a withdrawal the brain requests a transfer again, the serializer drops it as a duplicate, no monitor starts, and the call is held open again with nothing that could withdraw it.
- **Decision.** A withdrawal re-arms the serializer. The duplicate guard exists so that a retried decision cannot trigger the dialplan twice while a request is pending. A withdrawn request is no longer pending, so the next handoff is a fresh request: it goes to the wire, the host hook runs, and a new transfer monitor starts (the earlier one has ended and left `_active_monitors`).
- **The rest of the change is approved as written:** measuring from the request (`_requested_at`) and not from the event-socket connection is better than the prototype.

**Do in round 2.**
1. **`voice_runtime/telephony.py`.** A method `transfer_withdrawn()` beside `_serialize_control`, on the class that owns `_init_control`: it sets `_transfer_sent = False`. A docstring says when the host calls it. Nothing else in the serializer changes: while a request is pending a duplicate is still dropped.
2. **`voice_runtime/app.py`.** In `_on_transfer_not_taken_up`, after `withdraw_transfer(brain)` returned True and before the hangup monitor is started, call `serializer.transfer_withdrawn()`.
3. **Tests**, in `tests/unit/test_transfer_not_taken_up.py`:
   - Your reproduction as a test, now passing: the same serializer, two handoffs with a withdrawal and `transfer_withdrawn()` between them give two wire messages and two host hook calls.
   - Without a withdrawal the second control is still dropped (the existing `test_duplicate_transfer_control_is_sent_once` stays as it is).
   - The source test for the wiring also finds `transfer_withdrawn` in the hook.
   - `start_transfer_monitor` returns a new monitor for the same session once the first one has ended by `transfer_not_taken_up`.
4. **Run and report** as in the step text, with `tests/unit/test_telephony*.py` if the grep does not already list them.

### Step L12: report (Codex), round 2

**READY FOR REVIEW.** The round 1 reproducer now yields two transfer messages and two host hook calls through the same FreeSWITCH fork serializer. Replaying either control while its request is pending produces no additional message or hook call.

- **Serializer and host.** In `voice_runtime/telephony.py`, `_FreeSwitchControlMixin.transfer_withdrawn()` clears the per-call send flag. In `voice_runtime/app.py`, the host calls it after a successful brain withdrawal on a live call and before restarting hangup monitoring.
- **Tests.** In `tests/unit/test_transfer_not_taken_up.py`, two brain handoffs exercise the real serializer, including duplicate delivery during each pending request. The scripted switch test also starts a distinct monitor for the same session after the first task ends with `transfer_not_taken_up`. Both attempts record one withdrawal each. The source test pins the host hook ordering.

| Command | Result |
| --- | --- |
| `env/bin/python -m pytest -q --tb=short --show-capture=no tests/unit/test_transfer_not_taken_up.py -k 'same_serializer or call_host_wires or silent_switch'` before the runtime edit | 2 failed on the missing serializer method and host call. The monitor-restart test passed. |
| `env/bin/python -m pytest -q --tb=short --show-capture=no tests/unit/test_{transfer_not_taken_up,freeswitch_transfer,freeswitch_hangup,transfer_and_speech_guards,opening_flow_prewarm}.py` | 86 passed, one deprecation warning. |
| `env/bin/python -m pytest -q --tb=no --show-capture=no "${l12_units[@]}" tests/golden` | 4,283 passed, 1 skipped, 5 warnings. The 51 unique unit files include all 40 from the specified grep, all three `test_telephony*.py` files, the fast checks, source readers, core ratchet and purity. |
| `env/bin/python -m tests.golden.<suite>.record --check` for `brain`, `assembly`, `reply` and `dialog`, each with `env -u TURN_POLICY` and `env TURN_POLICY=shadow` | All eight matched the existing recordings byte for byte. |
| `git diff --stat 12ac5c6b`, `git diff --check`, `git diff --cached --exit-code` | Six tracked paths differ from handover, including this plan. The new L12 test file is untracked. Whitespace and index checks passed. |

Validation used local serializer output and scripted switch events. Live dialplan behavior remains unverified.

### Step L12: review (Claude), round 2

**CHANGES REQUESTED.** Round 2 does what round 1 asked, and the serializer part is approved. Reading the teardown path showed one more gap in my step text, with a worse cost than the one this step fixes.

- **The gap.** The monitor decides that the session is live from `recorder.end_reason is None` alone, and it clears `recorder.transferred` itself before the host is asked. `end_reason` is set when `recorder.finalize` starts, which is after the pipeline run has returned. On a call the switch did take, the media socket closes at once, but if the pipeline teardown then takes longer than the take-up time and the switch has reported nothing yet (20 of the 59 DEMO requests had the state `requested` for 1.3 s to 30 s after the socket closed), the monitor would clear the flag. The `finally` block of `_run_call` then calls `hangup_channel_soon` on a caller who is being connected to an agent.
- **Seen so far:** in the DEMO call of this step, 87 ms passed between the disconnect and the first event written by finalize. The case needs a slow teardown, and none has been seen. The cost is a dropped transferred caller, so one signal is not enough.
- **Decision.** The host decides, with the signal that is latched at the moment the socket closes: `brain.begin_shutdown()` runs in `on_client_disconnected`, in the hangup hook, at the session timer and at the maximum duration, before the worker is cancelled, and `withdraw_transfer` returns False for a closing brain. The monitor only asks. `recorder.transferred` is cleared by the host, and only after `withdraw_transfer(brain)` returned True.

**Do in round 3.**
1. **`voice_runtime/freeswitch.py`.** `on_not_taken_up` returns a bool: True when the host withdrew the transfer.
   - When the take-up time has passed with the state `requested`, the monitor awaits the hook once per monitor. It does not touch `recorder.transferred`.
   - **True:** record `transfer_not_taken_up` and end the monitor, as now.
   - **False, or no hook:** record nothing and keep watching exactly as before this step (ring window, maximum time). The check is not made again, and the wait for the next event goes back to the 30 s bound: no loop with a zero timeout.
   - The monitor's own test `recorder.end_reason is None` stays as a first filter before the hook is asked.
2. **`voice_runtime/app.py`.** `_on_transfer_not_taken_up` returns False when `recorder.end_reason` is set or `withdraw_transfer(brain)` is False. Otherwise, in this order: `recorder.transferred = False`, `serializer.transfer_withdrawn()`, the hangup monitor, and it returns True. No `await` between the `withdraw_transfer` call and `recorder.transferred = False`.
3. **Tests.**
   - **A closing brain keeps the transfer:** the hook built as in the host returns False for a brain after `begin_shutdown()`; `recorder.transferred` stays True, no `transfer_not_taken_up` is recorded, the serializer still drops a second control, and the monitor goes on to its later records (for example `transfer_unconfirmed` or `transfer_monitor_timeout` with small settings).
   - **No hook:** nothing is withdrawn and the monitor behaves as before the step.
   - **The hook is asked once:** a hook that returns False is not called again, and no wait is shorter than the scripted take-up remainder after that.
   - The existing withdrawal tests now assert that the flag is cleared by the hook, not by the monitor.
   - The source test for the wiring checks the order in the hook: `withdraw_transfer` before `recorder.transferred = False` before `transfer_withdrawn` before `start_hangup_monitor`.
4. **Run and report** as before, under `### Step L12: report (Codex), round 3`.

### Step L12: report (Codex), round 3

**READY FOR REVIEW.** The disconnect handler calls `brain.begin_shutdown()` before worker cancellation. At that point finalization can still be pending and `recorder.end_reason` can still be empty. The scripted teardown test reproduces this interval. The host declines withdrawal, the transfer flag stays set, the serializer suppresses a duplicate control, and the monitor records `transfer_unconfirmed` and then `transfer_monitor_timeout`. This preserves the flag used by the host's final channel-hangup guard.

- **Withdrawal ownership.** In `voice_runtime/app.py`, the host returns false for an ended session or an unsuccessful brain withdrawal. On success it clears `recorder.transferred` immediately, re-arms the serializer, starts the hangup monitor and returns true. In `voice_runtime/freeswitch.py`, the monitor checks the recorder and request state, asks the host once and records withdrawal only on acceptance. A refusal restores normal event waits. An absent hook uses the original monitoring schedule.
- **Fresh handoff during a write.** Recording now follows the host's acceptance. With that write deliberately paused, a retry initially returned the old monitor. The accepting monitor now releases its session registration before the write, and its eventual cleanup removes only its own registration. A new attempt can start and keep its own monitor during that interval.
- **Tests.** In `tests/unit/test_transfer_not_taken_up.py`, the accepting hook observes the flag still set before it clears it. The closing-brain, absent-hook and delayed-write cases pin the three paths above. On refusal the scripted waits were 0.125, 30 and 0.875 seconds, with one hook call. The wiring test checks the host's update order and the absence of an intervening await.

| Command | Result |
| --- | --- |
| `env/bin/python -m pytest -q --tb=short --show-capture=no tests/unit/test_transfer_not_taken_up.py -k 'disconnected_brain or no_hook or silent_switch or call_host_wires'` before the runtime edit | 3 failed, 1 passed. Both the closing-brain and absent-hook cases reproduced the incorrect flag clear. |
| `env/bin/python -m pytest -q --tb=short --show-capture=no tests/unit/test_transfer_not_taken_up.py` before the registration fix | 1 failed, 14 passed. The delayed-write case received the first monitor again. |
| `env/bin/python -m pytest -q --tb=short --show-capture=no tests/unit/test_{transfer_not_taken_up,freeswitch_transfer,freeswitch_hangup,transfer_and_speech_guards,opening_flow_prewarm}.py` | 89 passed, one deprecation warning. |
| `env/bin/python -m pytest -q --tb=no --show-capture=no "${l12_units[@]}" tests/golden` | 4,286 passed, 1 skipped, 5 warnings. The 51 unique unit files include all 40 from the specified grep, all three `test_telephony*.py` files, the fast checks, source readers, ratchet and purity. |
| `env/bin/python -m tests.golden.<suite>.record --check` for `brain`, `assembly`, `reply` and `dialog`, each with `env -u TURN_POLICY` and `env TURN_POLICY=shadow` | All eight matched the existing recordings byte for byte. |
| `git diff --stat 12ac5c6b`, `git diff --check`, `git diff --cached --exit-code` | Six tracked paths differ from handover, including this plan. The new L12 test file is untracked. Whitespace and index checks passed. |

Validation used local scripted switch events. Live dialplan behavior remains unverified.

### Step L12: review (Claude), round 3

**APPROVED**, commit `6326bab3`. Three rounds; both changes of plan came from gaps in my step text, the first found by Codex.

- **The monitor only asks.** After the take-up time, with the state `requested` and the recorder not ended, it awaits the host's hook once. On True it records `transfer_not_taken_up` and ends. On False, or with no hook, it goes on exactly as before the step, with the 30 s wait.
- **The host decides.** `_on_transfer_not_taken_up` returns False when the recorder has ended or the brain is closing. Otherwise it clears `recorder.transferred`, re-arms the serializer, starts the hangup monitor and returns True, with no `await` in between.
- **Codex's own addition is right:** the accepting monitor leaves `_active_monitors` before it writes its event, so a handoff that arrives during that write gets its own monitor, and the task's cleanup removes only its own registration.
- **Production, read-only, confirms the round 2 decision.** The one bot with transfers there made 10 requests since 2026-09-01. The media socket closed at 0.0 s in all 10, and the switch reported nothing to the monitor in any of them (`transfer_unconfirmed` at 120 s). The state alone would have withdrawn every one of those transfers. The closing latch refuses all of them.
- **Both servers together:** 68 transfers were taken up, and in all 68 the media socket closed within 0.3 s of the request.

**Known limit.** A switch that takes the transfer more than `freeswitch_transfer_take_up_seconds` after the request would find the transfer withdrawn, and the teardown would hang the channel up. Nothing near that has been seen (0.3 s against 5 s). The setting can be raised, and 0 switches the check off.

**Not verified on a real switch.** The tests script the switch. The first real check is the owner's test below.

**Full check on the final tree** (the six files were unchanged during the run):
- The eight golden `--check` runs: byte-identical to the recordings.
- Unit and golden, not timing: 11,736 passed, 4 skipped. Timing: 194 passed.
- Integration: 10 failed, all in the known list; 1,065 passed.

### What the owner can test after L11 and L12 (Claude, 2026-12-11)

Deploy as before: push, pull on DEMO, restart the API, the voice runtime and `'echosphere-gateway@*'` when no call is active. Call DEMO, not production. Use the Haier bot.

1. **A place name with "police" in it.** At any question say a locality such as "Police Line ke paas". The bot does not announce a transfer. It treats the words as an answer.
2. **The word alone.** Say only "police". No transfer is announced.
3. **A call for help.** Say "police ko bulao" or "emergency hai, ambulance chahiye". The bot says it is connecting you to an agent.
4. **After step 3, stay on the line and say nothing for ten seconds, then answer the bot.** If the switch does not transfer the call (as on 2026-12-10), the bot goes on with the conversation, can end the call itself, and the call is not recorded as transferred. The call record has the event `transfer_not_taken_up`.
5. **If the switch does transfer the call in step 3,** nothing changes from before: the bot leaves the call at once.

### Owner test calls on DEMO, 2026-12-11: study (Claude)

The owner made 11 test calls on four bots after the deploy of `e05ccc31` (14:50 IST). The study is read-only. Caller words stay out of this file.

**Seen working.**
- **L11.** In `cv_9e66af436753` the weak emergency word was said alone four times. No transfer was announced.
- **L8.** In four calls an acknowledgement said before the ask was dropped.
- **L12.** No transfer was requested after the deploy, so the step has not met a real switch yet.

**Findings.**

| # | Call | What the caller met | Cause | Where it goes |
| --- | --- | --- | --- | --- |
| 1 | `cv_57c017b24c39` (Haier) | The bot said nothing for 37 s. The caller asked whether anyone was there and hung up. | Quiet background speech (-35 to -50 dBFS, the caller's own voice is near -25) ran through the call. Every speech start and every late final discarded the reply in preparation (`generation_cancelled late_transcript_merge`, 9 times). The caller-level baseline was never trusted in this call, because the identity answer overlapped the bot's audio, so the enforced guard had nothing to compare with. | The next step (L14) |
| 2 | `cv_8ecdb6d916d0` (mPokket) | 13 s between the caller's answer and the reply. | The same family: three restarts, two of them on wordless speech episodes of under 3 s, each followed by a 1.3 s wait for a final that never came. | L14 |
| 3 | `cv_fb5dd83617fe` (Trivitron) | "Sorry, I did not understand" for a question that had not been asked yet. | A one-word final arrived between the reply being queued and its first audio, and ran as a turn. | L13 |
| 4 | `cv_d9bf3aba5210` (Haier) | The call was closed after the caller agreed, at the question whether the customer is available. | Two attention phrases counted as misses. On the third turn the decision model returned a yes signal with no option, and the give-up rule took the else edge, which ends the call. In 15 text replays the model picked the yes option every time. | Flow and understanding. An owner decision, not changed. |
| 5 | `cv_9e66af436753` (Haier) | The caller agreed and asked when the technician would come. The bot closed without an answer. | The flow has no answer for that question at that node. 3 of 3 text replays do the same. | Flow content. An owner decision. |
| 6 | `cv_feb9afa6b39c` (Trivitron) | The caller confirmed the name and was asked again. | The flow is a legacy graph with its own matcher, and its yes pattern lacks one joined spelling of the word. The event `workflow_identity_accepted` with `legacy: true` is recorded although the flow took its fallback. | Tenant flow. An owner decision. |
| 7 | `cv_ec7fb04ed5f2` (Metropolis) | The bot went on to the reminder after an unclear answer. | The decision said the contact was denied, and the flow's silent gate did not match. The transcript itself is unclear. | Noted only. |

**Smaller notes.**
- mPokket: an identity answer that names the bot instead of the caller is read as unclear, which costs one more question.
- Haier `cv_17c2b9c471a6`: a word said during the identity question cut the greeting, and the question was asked again.

### Step L13: report (Codex)

**READY FOR REVIEW** on `turn-ownership-audio-quality`, from handover `67181f7b`.

**Queued reply and orphan final.** `voice_runtime/turn_recovery.py` decides whether a buffered final of at most two meaningful words can dispatch, should wait for first audio, or should be held. The timer rechecks within the one-second window measured from queueing. If playback begins, the hold event carries `reason="reply_pending"`. At reply end the existing stale-text rule checks the marked final with either tenant guard setting. A newer final invalidates the mark. In `voice_runtime/brain.py` only the two timer calls for a final with no open caller turn opt in. The brain gained 10 net lines and remains at 267 methods, within the existing ratchet.

**Regression coverage.** The new `tests/unit/test_final_after_reply_queued.py` belongs with this change. Its 15 synthetic cases cover both orders of first audio and timer expiry, missing audio, reply end with the guard off and on, a newer final during playback, two finals during the wait, and the existing dispatch paths for a longer continuation and a confirmed barge-in. They also check the exemptions for active identifier capture and generation. The status row and this report are the documentation change.

| Command | Result |
| --- | --- |
| `env/bin/python -m pytest -q tests/unit/test_final_after_reply_queued.py` | Before the runtime edit, 10 failed and 5 passed. After the edit, all 15 passed. |
| `env/bin/python -m pytest -q tests/unit/test_{final_after_reply_queued,late_final_and_episode_close,stale_held_short_text,brain_call_session,pickup_greeting_recovery,unheard_reply_across_rewound_turns,held_segment_guard}.py` | 156 passed. |
| `env/bin/python -m pytest -q "${l13_units[@]}" tests/golden` | 3,957 passed. The array contained the 35 files matched by the L13 grep and the existing ratchet, purity, source and related turn checks, 41 unique unit files in total. |
| `env/bin/python -m tests.golden.<suite>.record --check` for `brain`, `assembly`, `reply`, and `dialog`, each with `env -u TURN_POLICY` and `env TURN_POLICY=shadow` | All eight exited zero and matched the existing recordings byte for byte. |
| `git diff --stat 67181f7b`, `git diff --check 67181f7b`, `git diff --exit-code 67181f7b -- tests`, `git diff --cached --exit-code`, `git status --short --branch` | The tracked diff covers this plan and the two runtime files. The new test file is untracked. Tracked tests and recordings match the handover, the whitespace check passed, and the index is empty. |

The broad run printed two pending `ConversationBrain._silence_watch` task notices at teardown. Earlier §11 reports also recorded these notices. Neither the standalone L13 run nor the seven-file run printed one. Validation used local synthetic frames and golden replays.

### Step L13: review (Claude), round 1

**CHANGES REQUESTED.** The code is right and stays as it is. Four of its conditions can be broken without a test failing.

**What I checked.**
- The rule follows the step text. `reply_audio_recheck_delay` is your addition: the timer looks again at the end of the window and not one debounce later. It is correct, because `completed_at` is set whenever the answer is `"wait"`.
- On the handover code 10 of the 15 tests fail, and with the change all pass.
- I broke the code in 12 ways, one at a time, and ran the new file. 8 are caught. These 4 pass all 15 tests:

| Breakage | Why no test sees it |
| --- | --- |
| `not brain._turn_reply_queued` replaced by `False` | `test_no_queued_reply_leaves_a_gate_seen_final_alone` leaves `completed_at` set, so the word waits one second and is dispatched inside the 2 s of `_dispatched`. |
| `not brain._bot_speaking or` removed | No test has the reply's audio begin and end before the timer fires. With the breakage the word is held with nothing left to settle it, and it stays in the buffer until the caller speaks again. |
| `orphan=True` removed from the first of the two calls in `_on_transcription` | Every test word takes the second call. The first one is for a text that `utterance_looks_complete` accepts. |
| `reply_audio_recheck_delay` returns `debounce` | The debounce in the fixture is 25 ms, so the two delays cannot be told apart. |

**Do.** Tests only, in `tests/unit/test_final_after_reply_queued.py`.
1. **No reply queued:** after the first timer has run, no timer is pending and the word has been dispatched. Do not rely on the 2 s of `_dispatched`.
2. **A reply shorter than the debounce:** a one-word final, then `BotStartedSpeakingFrame` and `BotStoppedSpeakingFrame`, both before the timer fires. The word is dispatched by that timer, no hold event is recorded and the buffer is empty.
3. **The complete-utterance call:** one of the held cases uses a text for which `utterance_looks_complete` is true, and asserts that before it sends the final. It is held like the other.
4. **`reply_audio_recheck_delay` directly:** with a debounce far above the window it returns no more than the time left in the window and never less than 0. With a debounce below the time left it returns the debounce.
5. Run the new file against each of the four breakages above and report that each one fails. Restore the code after each.

**Run and report.** The new file, the seven-file selection of the first report, `tests/unit/test_core_ratchet.py`, and `git diff --stat 67181f7b`. The goldens need no new run: the code does not change.

### Step L13: report (Codex), round 2

**READY FOR REVIEW.** The test changes are in `tests/unit/test_final_after_reply_queued.py`. The no-queue case now checks dispatch and pending-timer state immediately after the original timer completes. A new case sends both playback frames before that timer fires and checks that it dispatches the buffered word exactly once, empties the buffer and records no hold. The hold tests check `utterance_looks_complete` before sending each synthetic final and exercise both timer/audio orderings for complete and incomplete text. A direct test fixes the monotonic clock and checks the retry delay with 0.25 s remaining, a shorter 0.125 s debounce, and an expired window.

Each deliberate breakage was applied alone. The command for each was `env/bin/python -B -m pytest -q --tb=short --show-capture=no tests/unit/test_final_after_reply_queued.py`.

| Deliberate breakage | Failure observed | File result |
| --- | --- | --- |
| Replace the queued-reply guard with `False` | The no-queue case found a second timer pending after the first one ran. | 1 failed, 18 passed |
| Remove the bot-speaking guard | The original timer failed to dispatch the word after a short reply had finished playing. | 1 failed, 18 passed |
| Remove `orphan=True` from the complete-utterance call | The complete final dispatched in both timer/audio orderings. | 2 failed, 17 passed |
| Return `debounce` from `reply_audio_recheck_delay` | The helper returned 10 s with only 0.25 s remaining. | 1 failed, 18 passed |

After **each** run, the runtime file was restored from its round-start copy. The output of `git diff --binary --no-ext-diff 67181f7b -- voice_runtime/` matched the saved round-start diff byte for byte after each restore and in the final comparison (SHA-256 `d3729fcba20da38a688a73d5c7c19de224b21d5d8a0e4eb255067f19eb9d7174`).

| Command on the restored runtime | Result |
| --- | --- |
| `env/bin/python -m pytest -q tests/unit/test_final_after_reply_queued.py` | 19 passed |
| `env/bin/python -m pytest -q tests/unit/test_{final_after_reply_queued,late_final_and_episode_close,stale_held_short_text,brain_call_session,pickup_greeting_recovery,unheard_reply_across_rewound_turns,held_segment_guard}.py` | 160 passed |
| `env/bin/python -m pytest -q tests/unit/test_core_ratchet.py` | 2 passed |
| `git diff --stat 67181f7b`, `git diff --check 67181f7b`, `git status --short --branch`, `git diff --cached --exit-code` | The tracked diff lists the plan and the two first-round runtime files. The L13 test file is untracked. The whitespace and index checks passed. |

### Step L13: review (Claude), round 2

**CHANGES REQUESTED,** one item. The round 2 tests are accepted.

**Round 2 result.** I ran 14 breakages of the code against the 19 tests. 13 fail at least one test. The one that passes removes `newest is None or`, a guard for a state that cannot be reached with words in the buffer. On the handover code 13 of the 19 tests fail. The two runtime files are byte-identical to round 1.

**Full check on this tree.**
- The eight golden `--check` runs: byte-identical.
- Unit and golden, not timing: 11,755 passed, 4 skipped.
- Timing: 2 failed in `tests/unit/test_background_ambience.py` during the full run. The file passes alone (28 passed). The step does not touch that path, and the two tests measure audio on the wire under load.
- **Integration: one new failure,** `tests/integration/test_end_to_end.py::test_full_flow`. It passes on the handover code and fails with the step, alone as well.

**Why it fails.** The step text was mine and named only unit tests, so this was not yours to find.
- The pipeline of that test has no output transport, so the bot's reply never becomes audible.
- The test sends a two-word final 0.8 s after the first one. The first turn's reply was queued a few hundred milliseconds before that, so the final falls inside `REPLY_AUDIO_DUE_S` and waits for the audio, as the step intends.
- The window ends about when the test sends its third final. Both run as one turn, and the second route is `knowledge` where the test expects `chat`.
- A real call does not meet this: 90 % of replies are audible within 0.41 s of being queued. The window stays at 1.0 s.

**Do.** The runtime code and the unit tests stay as they are.
1. In `test_full_flow`, make the second final independent of the window: after the first final, wait until the first reply is on record (a bot turn in `recorder.turns`), then wait `turn_recovery.REPLY_AUDIO_DUE_S` and a little more before sending "thank you". A comment says why: no audio ever plays in this pipeline.
2. Check with `grep -rn "TranscriptionFrame" tests/integration` whether another integration test sends a final of one or two words less than a second after an answered turn with no bot audio. Report what you find. Change nothing that passes.

**Run and report.** `tests/integration/test_end_to_end.py` three times in a row, the new unit file, and `git diff --stat 67181f7b`. I run the full integration suite and the timing tests afterwards.

### Step L13: report (Codex), round 3

**READY FOR REVIEW.** The only test edit is in `tests/integration/test_end_to_end.py::test_full_flow`. Its feeder notes the recorder position before queueing a question, waits for a new bot turn, then waits `turn_recovery.REPLY_AUDIO_DUE_S + 0.05` seconds before sending the short answer. An earlier greeting cannot satisfy the wait. The collector never plays audio.

**Two waits in the same test.** Applying the wait before the acknowledgement fixed the expected `chat` route in all three initial runs. All three then failed the existing assertion that the workflow asks for a phone number. The two-word name was sent 0.5 s after the booking request. The route logs showed the booking reply followed by a 48-character handoff turn, the length of the name and handoff request joined. The feeder now uses the same recorded-reply wait before sending the name. All routing, workflow and persistence assertions remain in place.

**Integration search.** `grep -rn "TranscriptionFrame" tests/integration` found frame construction in two Python files. Outside `test_full_flow`, `test_voice_pipeline.py::TestKnowledgeGrounding::test_greeting_skips_kb` and `TestDeliveryInstructions::test_neutral_defaults_still_guard_reply_length` send a two-word hang-up 0.5 s and 0.6 s after their preceding final. Those intervals are measured from input, and the collector has no playback transport. Both take the immediate `detect_hangup` path before the orphan-final debounce. The remaining follow-ups in that file have at least three words. No other integration test needed an edit.

| Command | Result |
| --- | --- |
| `env/bin/python -m pytest -q --tb=short --show-capture=no tests/integration/test_end_to_end.py` | Final code passed three consecutive runs, one test each (11.52 s, 10.94 s, 12.04 s). Before that sequence it passed once, then failed once at the pre-voice upload assertion because the document was still `processing`. The upload failure's cause was not established. |
| `env/bin/python -m pytest -q --tb=short --show-capture=no tests/unit/test_final_after_reply_queued.py` | 19 passed. |
| `git diff --stat 67181f7b`, `git diff --check 67181f7b`, `git diff --cached --exit-code` | The tracked handover diff lists the plan, the integration test and the two earlier runtime files. Whitespace and index checks passed. |

The binary Git diff for `voice_runtime/` and `tests/unit/` matched the round-start snapshot byte for byte. The untracked L13 unit file also matched its round-start SHA-256. This round's plan edits are the status row and this report.

### Step L13: review (Claude), round 3

**APPROVED**, commit `f54c84c1`. Three rounds. The second and third came from my side: tests that did not pin four conditions, and a step text that named only unit tests.

- **The rule.** `short_final_after_reply_queued` in `voice_runtime/turn_recovery.py` answers for the timer of a final that had no open caller turn. One or two words wait while their turn's reply is queued and its audio is due, and are held once that audio has begun after them. Anything else runs as before.
- **The end of the reply.** Words held this way carry a mark, and `_on_bot_stopped_speaking` sends them to `_drop_stale_held_short_text` on every bot. A newer final clears the mark, and the buffer is then judged by the existing rules.
- **The brain** gained 10 lines and no method. The ratchet passes.
- **Tests.** 19 unit tests through real frames. 13 fail on the handover code. Of 14 deliberate breakages of the code, 13 fail a test, and the last one removes a guard for a state that cannot be reached.
- **The integration test.** `test_full_flow` now waits for a reply to be on record and for the audio window to pass before it sends a one- or two-word final. Codex found a second place in the same test (a two-word name sent 0.5 s after the booking request) and fixed it the same way. Its search found no other integration test that needs it: the two short finals in `test_voice_pipeline.py` are hang-up phrases, which are taken before the debounce.

**Known limits.**
- **A pipeline in which no bot audio is ever reported:** a one- or two-word final that arrives within `REPLY_AUDIO_DUE_S` of a queued reply waits for the end of that second. On a call this window passes unnoticed, because the audio starts within 0.41 s for 90 % of replies.
- **A reply shorter than 2.5 s:** the age rule lets a held word run as a turn when the reply ends.
- **Not seen on a live call yet.** The tests script the frames. The first real check is the owner's test below.

**Full check on the final tree** (the two runtime files were unchanged from round 1 on).
- The eight golden `--check` runs: byte-identical.
- Unit and golden, not timing: 11,755 passed, 4 skipped (before round 3, which changed one integration test only).
- Timing: 194 passed. In the first full run two tests of `tests/unit/test_background_ambience.py` failed under load. They pass alone and in this run.
- Integration: 10 failed, all in the known list; 1,065 passed.

### What the owner can test after L13 (Claude, 2026-12-11)

Deploy as before: push, pull on DEMO, restart the API, the voice runtime and `'echosphere-gateway@*'` when no call is active. Call DEMO, not production. Use the Trivitron bot, where the problem was seen, and the Haier bot.

1. **A short sound right after your answer.** Answer the identity question with a full sentence and add a short "hmm" or "ji" about a second later, before the bot starts to speak. The bot says its next line once. It does not follow it with "sorry, I did not understand".
2. **The call record** of step 1 has the event `stt_segment_held_during_bot_audio` with `reason: reply_pending`, and at the end of the bot's line `stale_held_short_dropped` or `filler_only_dropped`.
3. **A real answer still counts.** Let the bot finish its question, then answer with one word. The bot takes the answer as before.
4. **A longer sentence right after your answer** (three words or more, before the bot speaks) is handled as before this step.

The timing of step 1 is narrow (the sound must reach the bot between its reply being prepared and the first audio), so it may take a few calls to hit it. A call where it is not hit behaves as before.

### Replies discarded and prepared again: study for the next step (Claude, 2026-12-11)

Findings 1 and 2 of the test calls are one family: a reply in preparation is thrown away and the turn is run again. The study is read-only and holds no caller words.

**How the code does it.**
- **At a speech start** (`_on_user_started_speaking`): when the turn's reply has not been heard, the generation is cancelled and the open turn is rolled back at once, before any word of the new speech is known (`generation_cancelled late_transcript_merge`, `turn_merged_late_final`).
- **At a late final** (`_consume_pending_turn`): when the generation is still running, it is cancelled and the turn runs again with the longer text.
- Neither path has a limit. The barge-in arbiter has a guard for an audible reply ("live gated speech far below the caller's own level must not cancel the reply", `voice_runtime/pipeline.py`). A reply in preparation has no such guard.

**How often** (phone calls since 2026-11-01).

| | DEMO | Production |
| --- | --- | --- |
| Calls with at least one discarded reply | 813 of 1,588 | 96 of 178 |
| Discarded replies | 3,013 | 428 |
| The new speech brought 3 or more caller words | 51.5 % | 60.0 % |
| It brought 2 caller words | 9.7 % | 9.6 % |
| It brought 1 caller word | 22.4 % | 17.3 % |
| It brought no words at all | 9.7 % | 8.6 % |
| It brought only quiet speech that the level guard then discarded | 6.7 % | 4.4 % |
| Seconds from such a restart to the reply's audio, median / 90th percentile (no words) | 3.9 / 5.7 | 3.7 / 4.7 |
| Longest run of restarts before the caller heard a reply | 15 | 24 |
| Longest wait from the first restart to the reply's audio | 68 s | 151 s |

- **Where the time of a wasted restart goes.** The length of the sound, then the 1.3 s wait for a final that does not come, then the rest of the preparation. By the code the decision is prefetched during that wait (`_start_decision_prefetch`), so keeping the cancelled work would save only the last part. This is read from the code and not measured.
- **The longest runs are callers who keep talking.** In the production call with 24 restarts every piece is at the caller's level and brings 5 to 26 words. The bot is silent because the caller never stops for long. Whether the bot should cut in there is a product decision.
- **Finding 1 (`cv_57c017b24c39`)** is background speech that carried words, in a call whose caller-level baseline was never trusted. The level guard had nothing to compare with, so the words counted as the caller's. No rule about speech starts helps while the baseline is untrusted.
- **Finding 2 (`cv_8ecdb6d916d0`)** is two wordless sounds and one quiet phrase on a bot where the level guard only observes.

**What can be done, in order of risk.**
1. **The level guard for a reply in preparation,** on bots that enforce it and once the baseline is trusted: a speech start far below the caller's own level does not discard the reply. It is the rule the barge-in arbiter already applies to an audible reply. The live level needs 300 ms of speech and a speech start arrives after about 200 ms, so the decision has to wait about 100 ms. It reaches 6.7 % of the DEMO restarts and 4.4 % of the production ones.
2. **Trust the baseline earlier.** Today one sample must be vouched for by the call (identity confirmed, identifier validated, workflow advanced) with at least two words and 600 ms of speech, heard while the bot is quiet. A caller who gives one-word answers never qualifies. Loosening this risks learning the level of a background voice.
3. **Enforce the level guard on every tenant.** Today it only observes outside the bots that switched it on. An owner decision.
4. **A limit on restarts,** after which the bot speaks although the caller may still be talking. An owner decision.

**Not done here.** Items 2 to 4 change what callers of every tenant meet, and two of them are the owner's to decide. Item 1 is a contained step and can follow L13.

### Step L14: report (Codex)

**READY FOR REVIEW** on `turn-ownership-audio-quality`, from handover `b5c97db6`.

**Runtime change.** `voice_runtime/turn_recovery.py::reply_in_preparation` reads the current generation, workflow, playback and identifier state. In `voice_runtime/barge_in.py`, `WordConfirmedBargeInStrategy` holds a quiet VAD start during preparation. Ongoing speech can open the turn at 0.6 s or when preparation moves on, subject to the existing live background check. A final with at least three meaningful words can also open it unless the episode was judged background. A short stopped episode leaves the generation running. Its final continues to the brain's existing merge or queued-reply rules. If playback begins first, the audible-reply strategy inherits the start time only for speech still in progress. `voice_runtime/pipeline.py::build_voice_pipeline` wires the per-call predicate and the three `speech_start_*` events, with reason and held time in seconds rounded to two decimals.

**Regression coverage.** `tests/unit/test_speech_start_during_reply_preparation.py` is new. Synthetic frames and a controlled strategy clock exercise the onset, final wait, classifier recheck, playback transition, open-turn lifecycle and failing hooks. A real brain with a deliberately pending generation pins the preparation stages, preservation of the generation on VAD alone and both late-final merge paths. The assembled pipeline test checks the callbacks against its own brain and recorder. The board row and this report are the documentation change.

| Command | Result |
| --- | --- |
| `env/bin/python -m pytest -q tests/unit/test_speech_start_during_reply_preparation.py` | 32 passed. The three brain frame cases also passed on the handover runtime. |
| `env/bin/python -m pytest -q tests/unit/test_{speech_start_during_reply_preparation,barge_in,barge_in_acknowledgements,barge_in_background,barge_in_contact_checks,barge_in_hybrid,barge_in_interims,barge_in_short_finals,bargein_latency_regressions,confirmed_barge_in_trailing_final}.py` | 193 passed. |
| `env/bin/python -m pytest -q "${selected[@]}" tests/golden` | 4,689 passed. The selection included all 54 files from the Step L14 grep. With the named extras and source readers it covered 56 distinct unit files, including core ratchet, core purity, L13, Pipecat source checks and recovery delegation. |
| `env/bin/python -m tests.golden.<suite>.record --check` for `brain`, `assembly`, `reply` and `dialog`, each with `env -u TURN_POLICY` and `env TURN_POLICY=shadow` | All eight matched the existing recordings byte for byte. |
| `env/bin/python -m pytest -q --tb=short --show-capture=no -m 'not timing' tests/integration` | Run on the handover before applying the runtime changes, then on L14. Each run had 1,064 passed, 26 skipped and 11 failed. The failing node IDs and test traceback locations matched. |
| `git diff --stat b5c97db6`, `git diff --check b5c97db6`, `git diff --exit-code b5c97db6 -- voice_runtime/brain.py tests`, `git diff --cached --exit-code` | The tracked diff covers this plan and the three named runtime files. The new test file is untracked. The brain, tracked tests and golden recordings match the handover, the whitespace check passed, and the index is empty. |

**Integration failures on both revisions.** These are the 11 failures measured in this workspace. The prototype in the step text reported 10.

| File and class under `tests/integration/` | Failing tests on both runs |
| --- | --- |
| `test_admin_features.py::TestPasswordChange` | `test_successful_change_rotates_sessions` |
| `test_delivery_pause.py::TestRouterSentencePause` | `test_silence_between_sentences_only` |
| `test_orchestration_model_selection.py::TestOrchestrationSelection` | `test_gpt5_mini_conversation_decides_on_gpt4o_mini`, `test_pinned_fast_engine_when_platform_default_is_reasoning`, `test_disallowed_configured_engine_degrades_to_fast_default`, `test_no_candidate_allowed_degrades_to_conversation_llm`, `test_non_reasoning_conversation_model_needs_no_engine` |
| `test_production_init.py::TestProductionProfileOnEmptyDatabase` | `test_production_seed_creates_only_master_data_and_one_admin` |
| `test_tenant_api_token.py::TestTokenReads` | `test_password_login_path_is_unchanged` |
| `test_tts_router.py::TestStreamingRouter` | `test_turn_streams_audio_in_order_and_stops`, `test_per_language_provider_switch_reuses_connections` |

Validation was local. The two wordless sounds in the owner's 13-second example lasted 0.75 s and 1.57 s, both beyond the 0.6 s window. Any reduction in real-call silence remains unmeasured.

### Step L14: review (Claude), round 1

**CHANGES REQUESTED: tests only.** The three runtime files do what the step text says and are not to change in this round.

- **Read against the step text.** The predicate has the seven conditions. The strategy holds a VAD start only while the bot is quiet, no user turn is open and the predicate is true; every branch of the held state matches the text, including the release to the audible rules and the `startup_hold=False` level check. The pipeline passes both arguments. `voice_runtime/brain.py` is unchanged.
- **Deliberate breakages.** I copied the code and the new test file to a scratch worktree and broke one condition at a time: 38 breakages, 36 caught by the new file. The eight golden `--check` runs are byte-identical on the working tree.
- **Two breakages pass all 32 tests.** Each is behaviour the step text asks for.

| Breakage that the tests accept | Test to add |
| --- | --- |
| The check `self._bot_speaking` is removed from the condition that decides whether a VAD start is held. A VAD start while the bot is speaking would be held whenever the predicate is true, and the rules for an audible reply would never see it. | The strategy has seen `BotStartedSpeakingFrame` and `reply_in_preparation` returns True. A VAD start is not held: no `on_quiet_start` call, `_vad_speech_since` is set, and the sustained-VAD rule for an audible reply confirms at its own window. |
| `self._last_suppressed_at = None` is removed from the start of a held episode. A new speech episode that follows one judged background would wait out the recheck cadence before its own level is asked. | An episode is judged background at its window and stops. A new VAD start follows at once, with the classifier now returning a caller verdict. The turn opens at that episode's window, also when the window ends inside `_SUPPRESSION_RECHECK_S` of the earlier suppression. Patch the cadence larger than the window for this test. |

**Do.** Add the two tests to `tests/unit/test_speech_start_during_reply_preparation.py`. Run that file and the nine barge-in files. Report under `### Step L14: report (Codex), round 2`, set the row to READY FOR REVIEW and stop. I run the full check after that.

### Step L14: report (Codex), round 2

**READY FOR REVIEW.** Two frame-driven regression tests were added to `tests/unit/test_speech_start_during_reply_preparation.py`.

- With bot playback already active and the preparation predicate returning true, the strategy records the VAD onset. The turn stays closed at the 40 ms quiet-start window and opens exactly once at the 80 ms audible-reply window. The quiet-start hook receives no event.
- After the classifier suppresses background speech at 40 ms, that episode stops and a new one starts at 45 ms. At 85 ms the classifier evaluates the new episode, returns a caller verdict and opens the turn. The previous episode's 100 ms suppression interval is still running at that point.

| Command | Result |
| --- | --- |
| `env/bin/python -m pytest -q --tb=short --show-capture=no tests/unit/test_speech_start_during_reply_preparation.py` | 34 passed. |
| `env/bin/python -m pytest -q --tb=short --show-capture=no tests/unit/test_{barge_in,barge_in_acknowledgements,barge_in_background,barge_in_contact_checks,barge_in_hybrid,barge_in_interims,barge_in_short_finals,bargein_latency_regressions,confirmed_barge_in_trailing_final}.py` | 161 passed. |

The SHA-256 checksums for `voice_runtime/barge_in.py`, `pipeline.py`, `turn_recovery.py` and `brain.py` matched their round-start values. The plan changes are the board row and this report. The index is empty.

### Step L14: review (Claude), round 2

**APPROVED.** Commit `d3a5bb7a`.

- **The two tests are there.** `test_audible_reply_uses_its_vad_window_even_if_preparation_is_true` and `test_new_episode_rechecks_level_before_previous_suppression_expires`. The three runtime files have the checksums of round 1.
- **Deliberate breakages.** All 38 are now caught by the new file (34 tests).
- **Full check on the approved tree.**

| Run | Result |
| --- | --- |
| Eight golden `--check` runs | Byte-identical |
| `tests/unit tests/golden -m "not timing"` | 11,800 passed, 4 skipped |
| `tests/unit tests/golden -m timing` | 194 passed |
| `tests/integration -m "not timing"` | 11 failed, 1,064 passed, 26 skipped |

- **The integration failures.** Ten are the known ones. The eleventh was `test_post_call_memory.py::TestApi::test_detail_exposes_summary_and_nba` in my run and `test_admin_features.py::TestPasswordChange::test_successful_change_rotates_sessions` in Codex's two runs. Both are API tests that do not load `voice_runtime`. Run alone four times on the approved tree, the two files passed twice and the password test failed twice; on the handover code in a clean worktree both passed. They waver on the same code, so they are not counted against this step. The prototype run of the same change had the ten known failures only.
- **Not seen on a live call.** The rule is tested through frames, a real brain and the assembled pipeline. The first live check is the owner's test below.

**Known limits** (also in the step text):
- The owner's two calls of 2026-12-11 are mostly not reached: their sounds lasted 0.64 s to 9.4 s, with one exception of 0.4 s.
- A one- or two-word final during the preparation is still merged and the turn prepared again, now at the final.
- When the turn reaches its workflow step during a held speech, the cancel arrives about 20 ms after the step began.
- A turn opened by a final is read as a continuation of the turn in preparation, whatever the silence before that speech.
- Speech inside an open user turn, identifier dictation, and bots built without `WordConfirmedBargeInStrategy` keep today's behaviour.

### What the owner can test after L14 (Claude, 2026-12-11)

Use any bot on DEMO after this commit is deployed. The checks are easiest on a bot with a slow reply (a workflow question that needs a decision).

1. Answer a question with a full sentence. While the bot is silent and preparing its reply, make one short sound (a cough, or "hmm" once). The reply should come without an extra delay. Before L14 it started again and came about four seconds later.
2. Answer a question, pause briefly, and then add a second full sentence while the bot is still silent. The bot should answer both sentences together, as before.
3. Answer a question, and while the bot is silent say three or four quick words. The bot should take them into its answer, as before.
4. Interrupt the bot while it is speaking, with a full sentence. It should stop and answer, as before.

In the call's event list, step 1 shows `speech_start_not_confirmed` (reason `no_final` or `short_final`) and no `turn_merged_late_final`. Steps 2 and 3 show `speech_start_confirmed` (reason `sustained speech` or `transcript`).

### Step L15: report (Codex)

**READY FOR REVIEW** on `turn-ownership-audio-quality`, from handover `e6818c2b`.

**Runtime.** `voice_runtime/turn_recovery.py::adds_nothing_to_turn` checks what a short final contributes to the caller turn already being answered. A contact check can wait. A yes can wait after another yes or after a substantive turn of at least three meaningful words. In `short_final_after_reply_queued`, an eligible final stays buffered while generation continues. Each new final timestamp produces one `listening_word_waits_for_reply` event across debounce rechecks. First audio sends the buffered word through the existing L13 hold, including while generation is still streaming. A correction, a content word or a longer continuation keeps its merge path. If generation ends without a reply, the waiting word gets its own turn. `reply_audio_recheck_delay` uses the debounce until a queue timestamp exists.

**Brain and tests.** The only addition to `voice_runtime/brain.py` is the specified per-call `_listening_word_wait` initialization after `_held_before_reply`. A byte comparison against the handover plus that single insertion passed. The new `tests/unit/test_listening_word_during_reply_preparation.py` covers the Hindi and English decision table and exercises real brain frames with a generation held open by an event. Tests check repeated timers, the 200-character event cap, identifier capture, streaming and queued audio, a second final, the caller resuming, and a VAD episode with no open turn. The documentation change is this report and the status row.

| Command | Result |
| --- | --- |
| `env/bin/python -m pytest -q tests/unit/test_listening_word_during_reply_preparation.py -k 'orphan_listening_word_waits or meaningful_final_merges'` on the handover runtime | All three new waiting cases reproduced the unwanted restart. All seven merge cases passed. |
| `env/bin/python -m pytest -q tests/unit/test_{listening_word_during_reply_preparation,final_after_reply_queued,speech_start_during_reply_preparation}.py` | 114 passed, including all 61 L15 cases. |
| `env/bin/python -m pytest -q "${selected[@]}" tests/golden` | 5,244 passed. The selection covered all 76 files from the L15 grep, 78 unique unit files with the named checks and source readers. Core ratchet and core purity passed. |
| `env/bin/python -m tests.golden.<suite>.record --check` for `brain`, `assembly`, `reply`, and `dialog`, each with `env -u TURN_POLICY` and `env TURN_POLICY=shadow` | All eight matched the existing recordings byte for byte. |
| `env/bin/python -m pytest -q --tb=short --show-capture=no tests/integration -m 'not timing'` | Both the handover and L15 had 1,064 passed, 26 skipped and 11 failed. The failing node IDs and test traceback locations matched. |
| `git diff --stat e6818c2b`, `git diff --check e6818c2b`, `git diff --exit-code e6818c2b -- tests`, `git diff --cached --exit-code` | The tracked diff lists the plan and the two runtime files. The L15 test file is untracked. Tracked tests and golden recordings match the handover. Whitespace and index checks passed. |

**Integration failures on both revisions**

| File and class under `tests/integration/` | Failing tests |
| --- | --- |
| `test_admin_features.py::TestPasswordChange` | `test_successful_change_rotates_sessions` |
| `test_delivery_pause.py::TestRouterSentencePause` | `test_silence_between_sentences_only` |
| `test_orchestration_model_selection.py::TestOrchestrationSelection` | `test_gpt5_mini_conversation_decides_on_gpt4o_mini`, `test_pinned_fast_engine_when_platform_default_is_reasoning`, `test_disallowed_configured_engine_degrades_to_fast_default`, `test_no_candidate_allowed_degrades_to_conversation_llm`, `test_non_reasoning_conversation_model_needs_no_engine` |
| `test_production_init.py::TestProductionProfileOnEmptyDatabase` | `test_production_seed_creates_only_master_data_and_one_admin` |
| `test_tenant_api_token.py::TestTokenReads` | `test_password_login_path_is_unchanged` |
| `test_tts_router.py::TestStreamingRouter` | `test_turn_streams_audio_in_order_and_stops`, `test_per_language_provider_switch_reuses_connections` |

Validation was local. The change in restart frequency on real calls remains unmeasured.

### Step L15: review (Claude), round 1

**CHANGES REQUESTED: tests only.** `voice_runtime/turn_recovery.py` and the one line in `voice_runtime/brain.py` do what the step text says and are not to change in this round.

- **Read against the step text.** `adds_nothing_to_turn` has the rules in the order given. `short_final_after_reply_queued` checks in the order given and calls `_generation_in_flight` only when `_turn_reply_queued` is True. `reply_audio_recheck_delay` returns the debounce with no `completed_at`. The eight golden `--check` runs are byte-identical on the working tree.
- **Deliberate breakages.** I copied the code and the new test file to a scratch worktree and broke one condition at a time: 28 breakages, 24 caught by the new file (61 tests).
- **Two survivors need no test.** Removing the early return for "no reply queued and no generation" is caught by `tests/unit/test_final_after_reply_queued.py`. Removing the digit check changes no result: with today's classifiers no text with a digit is a contact check or a yes word. The check stays as a guard, like the one in `voice_runtime/overlap_speech.py`.
- **Two breakages pass and need a test.**

| Breakage that the tests accept | Test to add |
| --- | --- |
| `acknowledgement_only(text)` is removed, so `yes_no_polarity(text) == "yes"` alone lets a final wait. | A final that is a yes word and a separate stop sentence, such as `"ok. बस"`, after a turn of three words or more: `adds_nothing_to_turn` is False and, on the brain, the final is merged as today. |
| `acknowledgement_only(turn)` is removed, so a turn with yes polarity alone counts as a yes turn. | The turn `"ok. बस"` and then a yes word: `adds_nothing_to_turn` is False. |

**Do.** Add the two tests to `tests/unit/test_listening_word_during_reply_preparation.py`. Run that file with `tests/unit/test_final_after_reply_queued.py`. Report under `### Step L15: report (Codex), round 2`, set the row to READY FOR REVIEW and stop. I run the full check after that.

### Step L15: report (Codex), round 2

**READY FOR REVIEW.** Two regression tests in `tests/unit/test_listening_word_during_reply_preparation.py` use the review phrase `ok. बस`. Both verify that the polarity classifier returns `yes`.

- When the phrase arrives as a final after a longer caller turn, `adds_nothing_to_turn` returns false. The real brain merges the entire final into that turn exactly once and records no listening-word wait.
- When the phrase is the preceding caller turn and a plain yes follows, `adds_nothing_to_turn` also returns false. The stop sentence keeps the earlier turn from qualifying as a simple acknowledgement.

`env/bin/python -m pytest -q --tb=short --show-capture=no tests/unit/test_listening_word_during_reply_preparation.py tests/unit/test_final_after_reply_queued.py` passed all 82 tests, with one dependency deprecation warning. SHA-256 checksums for `voice_runtime/turn_recovery.py` and `voice_runtime/brain.py` matched their round-start values.

### Step L15: review (Claude), round 2

**APPROVED.** Commit `eabeaf06`.

- **The two tests are there** and the two runtime files have the checksums of round 1.
- **Deliberate breakages.** 27 of the 28 are now caught by the new file together with `tests/unit/test_final_after_reply_queued.py`. The one left is the digit check, which changes no result with today's classifiers.
- **Full check on the approved tree.**

| Run | Result |
| --- | --- |
| Eight golden `--check` runs | Byte-identical |
| `tests/unit tests/golden -m "not timing"` | 11,863 passed, 4 skipped |
| `tests/unit tests/golden -m timing` | 194 passed |
| `tests/integration -m "not timing"` | 11 failed, 1,064 passed, 26 skipped; all 11 are on the list of earlier runs |

- **Not seen on a live call.** The rule is tested on a real brain with frames. The first live check is the owner's test below.

**Known limits** (also in the step text):
- The reach is small: 114 of 2,763 discarded replies on DEMO in six weeks. Production is not classified.
- A no word, a content word, a number and three words or more are merged and the turn is prepared again, as before.
- A listening word whose speech lasted 0.6 s or more still opens the turn at 0.6 s (L14) and discards the reply there.
- After the reply the held word follows the L13 and `overlap_speech` rules, unchanged.

### What the owner can test after L15 (Claude, 2026-12-12)

Use any bot on DEMO after this commit is deployed.

1. Answer a question with a full sentence. While the bot is silent, say one quick "haan" or "theek hai". The reply should come without starting again, whether the word lands early or late in the silence.
2. Answer a question with a full sentence. While the bot is silent, say "hello" once. The reply should come without starting again.
3. Answer a question with "haan". While the bot is silent, say "nahin". The bot should take both words into account, as before.
4. Answer a question with a full sentence. While the bot is silent, add a short fact such as "kal" or an amount. The bot should take it into its answer, as before.

In the call's event list, steps 1 and 2 show `listening_word_waits_for_reply` and no `turn_merged_late_final`. Steps 3 and 4 show `turn_merged_late_final`.

### Owner test calls on DEMO, 2026-12-12 evening, and the Jio flow change of 2026-12-14: record (Claude)

`5bd87eac` (L1 to L15) was pushed, pulled on DEMO and restarted on 2026-12-12 at 16:39 IST, on the owner's one-time word. The owner then made five test calls on the Jio bot `bot_e0f3fa505ed9` (18:05 to 18:18 IST) and reported that the bot did not work properly. The study is read-only. Caller words stay out of this file.

**L15 has still not been seen on a live call.** No short word fell into the preparation of a reply in the calls after the deploy, so `listening_word_waits_for_reply` was not recorded. No turn was lost by L13, L14 or L15.

**Four separate causes.**

| # | What the caller met | Cause | What was done |
| --- | --- | --- | --- |
| 1 | From the third call on, the bot understood less and answered at once. | At 18:13:59 IST a Studio settings save on the Jio tenant wrote `goal_engine_enabled: false` (the audit log shows this one field). Calls 3 to 5 ran on the fallback classifier (`understood_by: fallback_classifier`, no `decision_warmup`). | The owner switched the decision engine back on (saved 19:05 IST, checked in the database). |
| 2 | The question about the reason for the delay was asked four times (`cv_fb47d19ba36d`). | The flow `wf_4d598554b337` (version 12) had no path for an answer that says nothing is wrong. An answer without a path is answered freely and the same question is asked again. | Flow change, see below. |
| 3 | A "no" said right after the caller's own "yes" was lost, or was applied to the next question (`cv_65484cb7ccba`, `cv_548c4df67690`). | With the decision engine off the reply starts 0.3 s after the turn is dispatched. The second word then lands on the first second of the next question. Without an open turn it is held and dropped at the end of the reply (`acknowledgement_before_ask`). In a turn that the turn controller had not closed yet, it ran as a turn of its own against the question that had just begun. | Not changed, see the measurement below. |
| 4 | Words at -47 to -52 dBFS (the caller is near -26) cut the greeting, moved the flow and flipped an answer. | The caller-level guard is in shadow mode on this tenant. Two of the three words carry `background_suspect_shadow`. | The owner decided on 2026-12-14 that the guard stays off. |

**Cause 3, measured.** DEMO, 1,921 calls since 2026-11-01:
- A final that runs as a turn of its own while the bot is audible, inside a caller turn that was still open: 12 times. Ten are digits during identifier capture, which is the intended path. Two are the owner's two calls above, both with the decision engine off.
- A bare "no" during the bot's audio after the caller's own bare "yes": 18 times, 8 of them dropped without a trace in the conversation.
- Production, 201 calls since 2026-11-20: the open-turn case did not occur.

With the decision engine on, a reply needs 1.5 s or more (83% of 9,970 replies), and a "no" inside that time is merged into the turn (`turn_merged_late_final`, test step 3 of L15). The gap is real, but two calls do not justify a step that cuts a reply on one word. **No L16 was built.** The gap in one sentence, for a later step if the numbers grow: speech that resumes inside an open caller turn after the reply has been queued or has begun to play gets neither the merge of the unheard reply nor the early-cut rule, because both live in the handler of a new turn start (`_on_user_started_speaking`), and `_on_physical_speech_resumed` covers only a reply that is still being generated. 31 of 81 bots on DEMO have the decision engine off, so the gap is open on those bots.

**Jio flow change (owner's request of 2026-12-14).** Applied on DEMO through the API. No code was changed.
- Version 13 of the flow (saved 2026-12-13 from the tenant's own login, release v0.1.10) already sends the literal nothing-is-wrong answers of cause 2 to a new question about the payment date.
- Version 14 (release v0.1.11, `rel_87b4335c1b8c`) closes what version 13 left open at the two delay-reason questions. Nodes are unchanged. Four edge labels grew and two edges are new.
  - A bare "no", "nothing", "all fine", "I forgot" and "I had no time", in Hindi, Roman Hindi and English, now go to the payment-date question. The no-issue edges carry the sentinel token `no-no-no-no`, which gives them the `refusal` label and never occurs in speech.
  - A past-tense money answer goes to the hardship path without a label.
  - An explicit refusal to pay goes to `n_mark_refused` and the support closing. Before, it was answered freely and the question was asked again.
- Checked: the edge choice for 50 synthetic answers under five labels, version 13 against version 14; the real graph; the backend validator; the DEMO runtime loader (it pins version 14). On recorded Jio calls the decision engine labelled a bare "no" as `refusal` in 19 of 19 turns, which is the label the new edge needs.
- Not checked yet: a live call on version 14.
- Known side effect: an answer that says nothing is wrong and also promises to pay goes to the no-issue path when the label is `refusal`. Both paths ask for the payment date.
- To go back: save the version 13 content again as a new version and publish a new release. Studio Rollback must not be used, it unpublishes the bot.

**What the owner can test on the Jio bot (DEMO).**

1. At the question about the reason for the delay, say "nahin". The bot should ask when the payment will be made.
2. Call again. At the same question say "kuch nahin, sab theek hai". The same result.
3. Call again. At the same question say "bhool gaya tha". The same result.
4. Call again. Say "haan" at that question, and at the next one ("which issue?") say "nahin, koi issue nahin hai". The bot should ask when the payment will be made.
5. Call again. At the same question say "bill nahin mila". The bot should explain the bill, as before.

**Still open with the owner.** The restart limit, the production deploy of L1 to L15, and the flow and understanding findings of 2026-12-11. Step 6a and its dependents stay paused.

### Owner test calls on DEMO, 2026-12-14, on Jio flow version 14: record (Claude)

Eight calls on `bot_e0f3fa505ed9` between 12:43 and 13:13 IST. The study is read-only. Caller words stay out of this file.

**Seen working.**
- **Flow version 14.** "Nothing, all fine", "I forgot" (two calls, one of them on a decision timeout), "no, there is no issue" and "the bill did not come" each took their path. Three calls ran to the closing line.
- **L15, first time on a live call.** `listening_word_waits_for_reply` was recorded twice in `cv_e85ebcaf89ae`. The reply in preparation was not discarded by the word.
- **Held words.** In `cv_d604610ca4b7` a "yes" said during the question was kept, the question was asked again (`unheard_reply_not_answered`), and the real answer was then placed.

**Findings.**

| # | Call | What the caller met | Cause | What was done |
| --- | --- | --- | --- | --- |
| 1 | `cv_e85ebcaf89ae`, `cv_0d0f0c00b5be` | A plain "no" at the delay-reason question: the same question again. In `cv_bf2fdcbcb07a` the same word was placed. | The decision gave the word the `refusal` label once and no label twice. Version 14 placed it only with the label. | Flow version 15, below. |
| 2 | `cv_87ad3ff1f834`, `cv_a1f2b5ecb768` | The connection type was asked again after a misheard "wireline". | The decision's reason names Wireline, but the question reads word lists and the heard form is not in them. | Step L16 and the candidate with `answerOptions`. An owner decision. |
| 3 | `cv_e85ebcaf89ae` | 12.7 s from the caller's first words to the reply. | The caller spoke five pieces over ten seconds, two of them at a background level, and each piece restarted the reply. | The restart limit. An owner decision. |
| 4 | `cv_87ad3ff1f834` | Another person's talk at -47 dBFS (the caller is near -24) became part of a turn and cut two replies. | The level guard is off on this tenant by the owner's decision of 2026-12-14. | Not changed. |

**Flow version 15** (release v0.1.12, `rel_d2a2282dea14`, applied on DEMO through the API). Nodes are unchanged. Six edge labels grew at the two delay-reason questions.
- A "no" that ends a sentence (the word with its full stop or danda) goes to the payment-date question without a label. A "no" inside a sentence that names a problem does not match.
- "The bill came not" and "no money" in inverted word order keep their own paths. Under the `refusal` label version 14 had sent them to the no-issue path.
- Checked: the edge matrix of version 14 against version 15, the real graph, the backend validator, the DEMO runtime loader, and 32 synthetic answers three times each through the real brain and decision model (all forms of a plain no placed).
- To go back: save the version 14 content again as a new version and publish a new release.

**What the owner can test on the Jio bot (DEMO).** At the question about the reason for the delay say only "nahin". The bot should ask when the payment will be made, on every call.

### Step L16: report (Codex)

**READY FOR REVIEW** against handover `d968a52a` on `turn-ownership-audio-quality`.

- **Routing and regression tests.** In `shared/orchestration/workflow_engine.py`, an intent hub handles a reaction first. For a plain yes or no it then takes the first authored option with the matching signal. If the decision named a different valid option, the audit records the node and both option IDs in `option_overruled_by_plain_answer`. When the hub has no matching signal, the existing named-option rule applies.
- **Coverage.** Appended 20 synthetic cases to `tests/unit/test_answer_options_engine.py`. They check conflicting, agreeing, absent and invalid option IDs, the first of two matching signals, longer answers, question marks with and without `notOnQuestion`, agreement words with and without `answerAgreementWords`, options without signals, and reactions. The original test file is a byte-identical prefix of the result.
- **Documentation.** This plan contains the §6 board update and the local verification results below.

| Command | Result |
| --- | --- |
| Before the engine change, `env/bin/python -m pytest -q tests/unit/test_answer_options_engine.py -k overrules_a_conflicting_option --tb=line` | All four new conflict cases reproduced the bug. Each took the model's option. |
| `grep -rlE --include='test_*.py' 'answerOptions\|answer_option\|option_override\|option_signal' tests`, then `env/bin/python -m pytest -q` on all eight returned files, including `test_answer_options_engine.py`, plus `tests/unit/test_core_ratchet.py tests/unit/test_core_purity.py` | 631 passed. One Pipecat deprecation warning. |
| `env/bin/python -m pytest -q tests/golden --tb=short` | 2,685 passed. One Pipecat deprecation warning. |
| `env/bin/python -m tests.golden.<suite>.record --check` for `brain`, `assembly`, `reply` and `dialog`, each under `env -u TURN_POLICY` and `env TURN_POLICY=shadow` | All eight checks matched the existing recordings byte for byte. |
| `git diff --stat d968a52a`, `git diff --check d968a52a`, `git diff --exit-code d968a52a -- tests/golden voice_runtime`, `git diff --cached --exit-code` | The diff covers the engine, its test file and this plan. The whitespace, golden/runtime-directory and index checks passed. |

Validation used the local workflow graph and scripted decisions. Live-call behavior with the candidate Jio flow remains unverified.

### Step L16: review (Claude)

**APPROVED.** Code commit `f2a95d2b`.

**What I checked.**
- **The diff.** `shared/orchestration/workflow_engine.py` only, in the intent-node block: `plain_option` is looked up once, and the chain is reaction, plain answer, the decision's option. The old `elif polarity` branch is gone. The two comments were rewritten. Nothing else in the file moved.
- **Mutation of the code against Codex's tests.** I broke the change in 14 ways in a copy of the tree. 13 were caught: the old order, any-signal lookup, yes and no swapped, no audit entry, an entry when the same option was named, an entry for an unknown or missing id, the named option ignored when no option carries the signal, the last matching option instead of the first, agreement words at every question, a question mark that no longer blocks the plain answer, swapped audit fields, a missing node in the entry, and the wrong branch name.
- **The one that was not caught** puts the plain answer before the reaction. It changes nothing: across 35 replies with and without agreement words, none is both a reaction and a plain yes or no, so no test can tell the two orders apart.
- **The real path.** 40 replays of a plain yes or no through the real brain and the real decision model, on the scratch candidate flow with Codex's code: 40 took the right branch. The model named the yes option for a "no" three times and was overruled each time.

**Full check on the final tree (Claude, 2026-12-14).**

| Check | Result |
| --- | --- |
| Eight golden `--check` runs (four suites, legacy and shadow) | All identical |
| `tests/unit tests/golden -m "not timing"` | 11,902 passed, 4 skipped, 1 failed |
| `tests/unit tests/golden -m timing` | 194 passed |
| `tests/integration -m "not timing"` | 1,078 passed, 26 skipped, 11 failed, all 11 on the list of earlier runs |

The one unit failure is `test_pickup_greeting_pipeline.py::test_opening_hello_through_real_audio_queues[streaming-complete-browser]`, a `CancelledError` in a test that runs real audio queues. It does not touch the workflow engine. The 40 replays ran on the same machine at that moment. The file then passed three times in a row (18 tests).

**What the owner can test after L16.** Nothing new by voice. The only live flow with `answerOptions` is the Haier flow, and its bot answers a plain yes or no before the decision is asked, so its calls do not change. The step matters for a flow with `answerOptions` on a bot without that setting.

**Stopped by the owner, 2026-12-14.** The Jio candidate flow with `answerOptions` is not applied and is not pursued. The Jio bot stays on flow version 15.

### A limit on restarts: measured, not built (Claude, 2026-12-14)

The owner agreed on 2026-12-14 to a step that limits how often a reply in preparation is discarded, after which the bot speaks although the caller may still be talking. I measured first. The study is read-only and holds no caller words. Phone calls since 2026-11-01; a run is a series of discarded replies before the caller hears a reply.

| | DEMO | Production |
| --- | --- | --- |
| Runs | 1,751 | 178 |
| Runs of one restart | 1,198 | 108 |
| Runs of two | 285 | 29 |
| Runs of three or four | 186 | 26 |
| Runs of five or more | 82 | 15 |
| Reply after the caller's last sound, turns with no restart, median / 90th percentile | 1.9 / 3.3 s | 1.9 / 3.7 s |
| The same in runs of three or four | 2.1 / 3.4 s | 2.1 / 3.1 s |
| The same in runs of five or more | 2.4 / 3.6 s | 2.6 / 3.2 s |
| First restart to the reply, runs of three or four / five or more, median | 10.2 / 19.7 s | 10.1 / 20.2 s |
| Share of that time the caller was speaking, runs of three or four / five or more, median | 62 % / 60 % | 63 % / 75 % |
| Longest silence between two pieces of the caller's speech, runs of five or more, median / 90th percentile | 2.1 / 3.3 s | 1.6 / 2.9 s |
| Runs with a silence of 3 s or more between two pieces | 39 of 1,589 | 9 of 152 |

**What a limit after three restarts would have met.** On DEMO 143 runs go on past the third restart (8 % of runs), with 467 further restarts. Of those, 275 brought three or more new caller words, 124 one or two, 53 none (15 not known). On production 28 runs go on, with 117 further restarts: 69 brought three or more words, 23 one or two, 19 none.

**Reading.**
- **The reply is not late once the caller stops.** After the caller's last sound the reply comes as fast in a long run as in a turn with no restart.
- **The long waits are the caller speaking.** The pauses between the pieces are shorter than the time any reply takes. A reply cannot fall into them.
- **A limit would talk into real speech.** About six of ten restarts beyond the limit carry three or more new words. The bot would speak over them, the caller's speech would then cut that reply, and the turn would be prepared again.
- **What a limit could save** is the run in which the caller was silent for 3 s or more and still heard nothing: 2.5 % of the runs on DEMO.

**Decision.** Not built. The owner confirmed on 2026-12-14: no restart limit for now. No step text and nothing handed to Codex. The lever for these runs is the time a reply takes after the caller stops (median 1.9 s), which is the decision call, and that is outside this step.

### Step 6a4: report (Codex)

**READY FOR REVIEW** against handover `e8705ea9` on `turn-ownership-audio-quality`.

- **Design.** [TURN_OWNERSHIP_ENFORCE_6A.md](TURN_OWNERSHIP_ENFORCE_6A.md) maps all 52 prior sites to the current brain, defines the single dispatch admission, and describes the test-only owner, queue and task identity, recovery, and the fork/browser wire fences.
- **Finding for review.** A frame fence cannot protect the two direct streamed-history writes or other state mutations after awaits. The design uses decision 2's extraction alternative at eight boundaries. The priced layout reduces the brain by 57 physical lines to 11,706 against 11,772 and preserves the golden mutation check's literal class delimiter. This is a projection for 6a7. Legacy and shadow parity after extraction still need implementation tests.
- **Tracking.** This plan links the note from the §6 board and records the evidence here.

| Check | Result |
| --- | --- |
| Source verifier in the note, run from the repository root with `awk` and `env/bin/python -` | All 52 exact anchors occur once at the stated targets. All 27 legacy pin symbols exist. AST counts are 43 explicit frame pushes, 11,763 brain lines, 267 declared methods and protected spans of 776 and 79 lines. The eight proposed extraction ranges are whole statement blocks. |
| In-memory `env/bin/python -` dispatch probe using the real superclass, VAD resumption and a late STT final during monitor cancellation | One child received both synthetic segments in original order. The buffer was empty and the next close caused no duplicate. The probe used a recording child, with no provider, socket or audio replay. |
| `git diff --check e8705ea9`, document link and whitespace check, `git diff --exit-code e8705ea9 -- . ':(exclude)docs'`, `git diff --cached --exit-code`, `git status --short --branch` | Only this plan and the new untracked design note changed. The index is clean. |

No runtime or test suite was changed or run. Media races, far-end timing and the future subclass's parity remain unverified. Admission remains closed for every real call.

### Step 6a4: review (Claude)

**APPROVED as the design for 6a, with the amendments below.** Note commit `d89d12c4`.

**Checked independently.**
- **The verifier.** I ran it: 52 anchors, each once at its stated line; 27 legacy pins exist; 43 frame pushes; 11,763 lines; nine free.
- **The dispatch rule (decision 3).** I read `_consume_pending_turn` at the base. Between the entry and the join there are only awaits; the join, the onset take and the clear run without a pause. Segments that arrive during the awaits are joined in order and dispatched once. A segment after the join stays for the next close. The single entry check loses nothing.
- **The note's finding is right.** A fence that only drops frames lets a retired reply still write its history after an await: the caller would not hear a sentence that the history says was spoken.

**Amendment 1: no extraction.** The note answers the finding with eight extractions from the brain file (X1 to X8). They are not needed, and they would move 80 lines of the live path.
- **The rule instead:** a producer whose ticket is revoked is cancelled at its next output call. The subclass raises `CancelledError` in `push_frame`, before the push and again after it returns, and at the entries of `_say`, `_record_bot_text` and `_push_reply_marker`.
- **Why it covers the writes.** `_notify_client` goes through `push_frame`, and every write group the note names follows one of these calls in the same task. The task unwinds the way it does when legacy cancels it at that await, so the existing `finally` blocks apply.
- **Prototype** (scratch, not committed): a subclass with only these overrides, on the fixtures of `test_brain_response_modes.py`. Generated reply, provider failure with fallback and fixed reply, each revoked at the stream start, the first text, the end frame and the client text: 15 cases. In every revoked case the task ended cancelled. A generated reply wrote no history, no last reply and no bot turn. A fixed reply kept the record it writes before delivery, which is what legacy does when it is cancelled there.
- **X1 (paired starts), X2 (markers cleared after the filler await) and X8 (quiet re-ask after its wait)** become "no added check". Each is a race legacy has today between the turn processor and the brain. Enforce does not widen it, and at X8 the entry check of `_say` stops the speech.
- **One thing to keep equal to legacy:** when the fence has already ended the task, the base `_cancel_generation` returns before it records `generation_cancelled`. The subclass records it. Step 6a5 tests this.

**Amendment 2: subclass before edit, everywhere.** The note plans a parameter on `build_voice_pipeline` and an adapter in `barge_in.py`. The rule of decision 1 applies to them as well: a legacy class is subclassed where a subclass can do the job, and an edit of a legacy file needs its exact diff in the step text. The test-only builder replaces the two constructor names in `voice_runtime.pipeline` for the length of a test, as the 6a3 note proposed, so production code has no way in at all.

**What stands.** The ticket and the port (§1), the site table with the dispositions E, F and N, the list of what a caller would meet (§3), the media side (§4), the tests (§5) and the order 6a5 to 6a9 (§6), with 6a7 carrying no extraction.

**For the owner, from §3 of the note.** With enforcement on, a caller would meet these differences from today: a short directed word ("stop", "wait", a plain answer to the question being asked) can stop the bot a little sooner; the wait before the bot answers grows by up to 0.5 s after a pause inside a number, a date or a free answer; after a lost final on a cut reply the bot asks its question again instead of replaying the whole reply. Everything else is the same. None of it is on for any call.

### Step 6a5: report (Codex)

**READY FOR REVIEW** at handover `b6ee1660` on `turn-ownership-audio-quality`.

**Files by logical change**

- `voice_runtime/turn_enforce.py` adds the call-local reply ticket, port and two subclasses. The SDK subclass retires the active reply before its first broadcast. The brain subclass binds the dispatch ticket across the base method, child task and callback registration. It checks reply output before and after handoff, plus the entry to the three delivery methods. A fenced child retains its logical in-flight status until the brain handles the start and records the original cancellation reason once.
- `tests/turn_enforce_builder.py` and `tests/unit/test_turn_enforce.py` assemble and exercise the shell offline. The builder scopes both constructor replacements to the real pipeline build and supplies one shared port per call. The replay test replaces the builder at the Step 5d harness's existing import site. The harness itself required no edit.

**Replay and cancellation evidence**

| Port at legacy admission | Step 5d clips compared | Differences in ordered output frames, recorder events or tool calls |
| --- | ---: | ---: |
| Never revokes | 20/20 | 0 |
| Real revocation | 20/20 | 0 |

Each comparison used the harness's existing frame and event projections with no extra exclusions and compared the ordered awaits and arguments at `ToolExecutor.execute`. The synthetic cases supply the cuts that the clip comparisons alone cannot demonstrate. All five delivery paths were cut at the start frame, first text, end frame and client text. For provider failure and output blocking, the cut was exercised during the authored replacement. A handoff already in progress could complete. The task then ended cancelled, sent no further reply frames and made no further reply-history writes. The next dispatch succeeded.

The normal generated reply left no assistant history, last reply or bot turn at any of the four cuts. Fixed delivery retained its pre-delivery record. The grounded rewrite also had a record by the client-text cut: it calls `_record_bot_text` at `voice_runtime/brain.py:10373`, which writes before notifying the client at `voice_runtime/brain.py:11519`. The test pins that existing order. It does not infer audible delivery from the record.

Both dispatch interleavings preserved segment order, onset and level samples. The tests also covered the first SDK broadcast, equal local ticket numbers across calls, forwarded and terminal frames, queued and direct openings, and silence timer, open-turn state and recorder parity after a fenced reply.

**Commands and results**

| Local command or selection | Result |
| --- | --- |
| `env/bin/python -m pytest -q tests/unit/test_turn_enforce.py tests/unit/test_core_ratchet.py tests/unit/test_core_purity.py --tb=line` | 77 passed, including 40 clip comparisons. After tightening the replacement-stream boundary assertions, the same command with `-k 'not offline_replay'` passed all 37 selected cases. |
| `env -u TURN_POLICY env/bin/python -m tests.golden.<suite>.record --check` and `env TURN_POLICY=shadow env/bin/python -m tests.golden.<suite>.record --check`, for `brain`, `assembly`, `reply` and `dialog` | 8/8 byte comparisons passed. |
| `env/bin/python -m pytest -q tests/golden tests/unit/test_{brain_workflow_routing,hold_wait_handling,pending_ask,brain_hybrid_intents,core_purity}.py --tb=no` | 2,902 passed. |
| `env/bin/python -m pytest -q "${base_tests[@]}" tests/unit/test_core_purity.py --tb=no`, with the 67 existing unit files containing the whole word `ConversationBrain` or `UserTurnProcessor` | 1,649 passed and one timing case failed, `tests/unit/test_latency_filler_readiness.py::test_playable_readiness_across_slow_tts_turns_and_threshold_edges[False]`. Rerunning `env/bin/python -m pytest -q tests/unit/test_latency_filler_readiness.py --tb=line` by itself passed both cases. The first failure's cause was not established. |
| `env/bin/python -m pytest -q "${indirect[@]}" --tb=no`, with the 37 additional unit files referencing brain helpers or importing the brain without naming either class | 1,295 passed. |
| `git diff --exit-code b6ee1660 -- voice_runtime shared backend tests`, `git diff --check`, `git diff --cached --exit-code` and `git ls-files --others --exclude-standard` | Tracked runtime and tests match handover. The index is clean. The three new Python files are listed above. |

The ordinary builder still constructs the base classes and admission still returns `policy_not_available` for `enforce`. No product module imports the shell. There is no change to real-call timing to validate in `tests/integration`; no live call or integration run was made.

### Step 6a5: review, round 1 (Claude)

**CHANGES REQUESTED.** The shell ends replies that legacy lets finish. Two cases, both reproduced with scratch probes that run the base brain and the enforce brain on the same script (not committed).

| Case | Legacy | Enforce shell |
| --- | --- | --- |
| The caller makes a sound while the goodbye of a hang-up request is going out (the reply task itself runs `_begin_hangup`) | The goodbye finishes and `EndWorkerFrame` is sent | The goodbye task is cancelled at the fence. `EndWorkerFrame` is never sent: the call does not end |
| The caller speaks while the opening is being set up, on the direct path (`speak_greeting` awaits `_open_session`) | The greeting is spoken | No greeting. `CancelledError` is raised into the caller of `speak_greeting`, which is the transport's handler |

**The cause is in the step text, not only in the code.** I wrote that an accepted start revokes "the ticket of the reply in flight". That is wrong in two ways.
- **Legacy does not always cancel at a start.** While the call is closing, the brain drops the start (`_on_frame_while_closing`: a barge-in must not cancel the goodbye already queued).
- **Legacy cancels only `self._generation`.** The direct opening, a delivery made inline inside the dispatch (pickup hello, the retained close, the notice resume) and a task the reply itself started are not cancelled by a start. The shell gives all of them the ticket: through the context variable, through `create_task`, and through `_check_reply`, which activates a ticket at the first output.
- `test_opening_keeps_its_ticket_across_session_setup[False]` pins the second case as if it were wanted.

**Required changes.**
1. **A fence may end only a task that legacy cancels at that event.** In this step the only revoking event is an accepted start, and legacy then cancels the task in `self._generation` and nothing else. A ticket therefore belongs to a generation task: a dispatched turn, or the queued opening that `_on_pipeline_start` creates. Key it by the task. Nothing inherits it. Output from any other task or caller passes untouched.
2. **While the call is closing the fence passes.** Test `_closing` at the moment of the output, not at the moment of the start: the reply itself can begin the close after the start was accepted.
3. **`CancelledError` never leaves into a caller outside a generation task.**
4. **Tests by comparison with legacy.** For each case below run the base brain and the enforce brain on the same script and compare the frames, the history, the recorder events and how the call returns. Do not assert what enforce does alone.
   - A start accepted while the goodbye goes out, for the hang-up request, do-not-call, the close by decision and the completed-flow close. `EndWorkerFrame` or the close marker leaves exactly as in legacy.
   - The same with the close begun by the reply after the start was accepted.
   - The direct opening with a start during the session setup; the queued opening with a start handled by the frame task.
   - Each inline delivery of the dispatch with a start accepted during it.
   - A task started by the reply that speaks after the start.
   - Replace the opening test named above.
5. **In the report, list every place where the base brain pushes a reply-output frame outside a generation task.** Step 6a7 needs the list.

**Not reviewed further in this round.** The mutation of the fence and the full check wait for the corrected code. The replay result (20 clips, both ports, no difference) and the dispatch tests stand as reported.

**Kept from this round.** The port's single admission of a dispatch, the entry checks of `_say`, `_record_bot_text` and `_push_reply_marker`, the check before and after `push_frame`, the builder, and the `generation_cancelled` record for a reply the fence ended.

### Step 6a5: report, round 2 (Codex)

**Handover** `a805baa0`, branch `turn-ownership-audio-quality`.

**Files by logical change**

- `voice_runtime/turn_enforce.py` associates the immutable ticket with the actual task when the base brain assigns `_generation`. The per-call port uses that same slot to select the task at SDK start acceptance. Clearing the slot detaches the task. Restoring a task preserves its ticket. No ticket is stored in a context variable. Dispatch admission still happens before the base method. The dispatch task retains the base's caller-onset context when scheduling the reply through an SDK task manager with a preset context.
- At each of the three delivery entries and on both sides of a reply-frame push, the fence consults the **current task** and the **current** `_closing` flag. A start can retire a reply before the reply commits a close. Closing output can still finish. The original cancellation reason is recorded once if the fence actually ends the task.
- `tests/unit/test_turn_enforce.py` replaces the opening expectation and runs the same synthetic scripts with the base and enforce classes. The scripts control SDK acceptance, frame-handler delivery and release of the pending output separately. They compare ordered frames including payload and direction, full message history, recorded turns and events, the pending close, and return versus cancellation. Frame IDs and timestamps are set deterministically at their sources. The Step 5d harness and the test-only builder from round 1 needed no change.

**Observed behavior.** Hang-up and do-not-call finished their goodbyes and emitted their terminal frames in both acceptance orders. A decision or policy goodbye could still be interrupted before close commitment. The completed-workflow path emitted its playback marker when it reached that handoff. A direct opening survived a start during session setup and returned normally to the transport. A queued opening belonged to the generation and was cancelled by the frame handler. The pickup, retained-close, recording-notice and unsupported-language branches all returned to their dispatch caller. A child spawned by the reply spoke after its parent had been cancelled, using either the SDK or asyncio task creator.

**Output inventory for 6a7.** Line numbers below are in `voice_runtime/brain.py` at `a805baa0` unless another file is named. The inventory traces the brain's frame pushes, shared delivery methods, task creation sites and the delegates in `voice_runtime/turn_recovery.py`.

| Source outside the generation task | Route to output |
| --- | --- |
| Direct transport opening | `voice_runtime/app.py:680` awaits `speak_greeting` (11759). On a started pipeline it awaits `_open_session` (11540) in that handler. The configured greeting (11565) and the memory greeting via `_speak_memory_greeting` (11756) reach `_say_opening_greeting` (7489), fixed speech and the greeting playback marker (7504). The queued variant is assigned to the generation slot by `_on_pipeline_start` at 1818. |
| Turn finalizer, including early dispatch returns | `_finalize_after_grace` (4523) awaits `_consume_pending_turn` (4555). Before spawning the reply at 4959 it can resume a recording-notice cut at 4869, retain a completed close at 4893 (farewell at 5901 and workflow marker via 5902), or answer a pickup at 4904 (opening recovery at 7572 or fixed answer at 7576, depending on opening state). The inline language switch at 4919 can also speak the unsupported-language notice at 5181 → 4059. |
| Transcript frame handler and detached final completion | `_on_transcription` (3286) and detached `_finish_interrupted_segment.finish` (3362, scheduled at 3364) reach `_settle_transcription`. Fast-path hang-up (3461) and do-not-call (3467) speak the acknowledgement at 6039 / 6082 and send the end at 6042 / 6083. `_reject_segment` resumes a cut reply at 3986 or requests the spoken language notice at 4017 → 4059. |
| Missing-final and ordinary stop-frame recovery | The missing-final frame at 1734 → 5314 and the user/bot stop handlers at 2133 / 2303 can enter `_resume_missing_stt_final`. In `voice_runtime/turn_recovery.py`, `resume_missing_stt_final` reasks via `_say` (183) or calls the interrupted-reply path (176). An ordinary user stop can also resume a notice cut directly at brain line 2144. All notice resumes reach `maybe_resume_interrupted_reply` in the delegate: client unlock at 210, transient speech at 212 and optional workflow close at 214. |
| Quiet-answer reask task | `_reask_after_quiet_answer` schedules `_say_quiet_reask` at 3261. That independent task speaks the question at 3284. |
| Silence timer | `_arm_silence_timer` creates `_silence_watch` at 5373, including from the reply-done callback at 4965. `_on_silence_timeout` speaks a ladder prompt at 5412 or calls `_end_call_no_response` at 5418, which speaks at 5444 and sends the end at 5445. |
| Backchannel monitor | `_start_backchannel_monitor` schedules the monitor at 6739. It calls `_play_backchannel` at 6787, which delegates to `_speak_transient` at 6829. |
| Existing generation task after self-detachment | On the routed hang-up / do-not-call paths (9437 / 9439), the generation can detach itself in `_cancel_generation` (5247) before speaking its goodbye. The same can happen for a retained close called from `_handle_turn` (7603 → 5872 → 5901). A start selects only the task installed at acceptance. The hearing-probe path explicitly restores its task at 6607 before its reply at 6633. |
| Transparent forwarding and separate terminal control | Generic `process_frame` (1808) and `_on_frame_while_closing` (1872) can forward a received reply-typed frame in the frame handler. For a completed workflow, `_close_workflow_completed` sends the close marker at 6266. The played-marker handler starts `_finish_workflow_close` at 1855, which later sends the terminal frame at 6676. These control frames carry through independently of the reply-output check. |

The shared writing sites for those routes are `_record_bot_text` (11533 → urgent client push at 7318), `_push_reply_marker` (5579), `_say` (11463–11467), `_speak_transient` (7202–7204) and the opening marker at 7504. The recovery unlock also uses 7318. Normal dispatch streaming, grounded rewriting and their flush hints are written by the reply generation itself. Production assembly and admission still use the base classes. There was no real-call timing change to exercise in `tests/integration`.

**Local verification**

| Command or selection | Result |
| --- | --- |
| `env/bin/python -m pytest -q tests/unit/test_turn_enforce.py tests/unit/test_core_ratchet.py tests/unit/test_core_purity.py --tb=line` | 93 passed. The 18 paired scripts above matched. Every one of the 20 Step 5d clips matched legacy with each port on ordered frames, recorder events and tool calls. Zero differences on either pass. The ratchet and import boundaries passed. The final focused run with `-k 'not offline_replay'` on the enforce file passed all 48 selected cases. |
| `env -u TURN_POLICY env/bin/python -m tests.golden.<suite>.record --check` and `env TURN_POLICY=shadow env/bin/python -m tests.golden.<suite>.record --check` for brain, assembly, reply and dialog | All eight matched byte for byte. |
| `env/bin/python -m pytest -q -m 'not timing' "${suites[@]}" tests/golden tests/unit/test_pending_ask.py tests/unit/test_core_purity.py tests/unit/test_core_ratchet.py --tb=no` | 5,507 passed, 122 deselected and one failed. The 104 existing unit files in `suites` reference either brain/turn-processor class, import the brain or use its test helpers. The failure was `tests/unit/test_latency_filler_readiness.py::test_playable_readiness_across_slow_tts_turns_and_threshold_edges[False]`, also observed in round 1. The fast-check files passed. |
| `env/bin/python -m pytest -q tests/unit/test_latency_filler_readiness.py --tb=line` run alone | Both parameters passed. The cause of the failure in the larger run is unconfirmed. |
| Same existing-file selection with `-m timing`, after the isolated rerun | 122 passed, 5,508 deselected. |
| `git diff --exit-code a805baa0 -- voice_runtime shared backend tests`, `git diff --check`, `git diff --cached --exit-code` and `git ls-files --others --exclude-standard` | Tracked runtime and tests match handover. The only untracked files are the three Step 6a5 files. The index is clean. |

**READY FOR REVIEW.**

### Step 6a5: review, round 2 (Claude)

**CHANGES REQUESTED, tests only.** The runtime file is accepted as delivered: do not change `voice_runtime/turn_enforce.py` in round 3 unless a new test shows a defect, and then report it.

**What was checked.**

| Check | Result |
| --- | --- |
| The five required changes of round 1 | Done. The ticket belongs to the generation task, nothing inherits it, the fence reads `_closing` at the output, and the 18 comparison cases run the base and the enforce brain on the same script |
| Eight golden `--check` runs (policy unset and shadow) | All match |
| `tests/unit` and `tests/golden`, not timing | 11,990 passed, 1 failed: `test_fence_during_delivery[start-generated]` (see required change 1). It passed 3 of 3 runs alone |
| `tests/unit` and `tests/golden`, timing | 194 passed |
| `tests/integration` | 1,079 passed, 10 failed, all in the list of failures the tree had before this step |
| 26 mutations of `turn_enforce.py`, one at a time, against `tests/unit/test_turn_enforce.py` | 19 caught. 2 change nothing a caller or a record could show (a finished task's ticket marked revoked; a mutation of mine that was a no-op). 5 not caught: required changes 2 to 5 |

**Required changes.**
1. **The fence tests must record only their own brain's frames.** `test_fence_during_delivery` and every other test that replaces `FrameProcessor.push_frame` on the class also receives frames from any processor another test left alive. In the full run a leftover `StreamingTTSRouter` pushed an `ErrorFrame` into the list and the test failed. Record a frame only when the pushing processor is the brain under test (or patch the method on that brain alone).
2. **A second close while the first dispatch is held after its join.** No test fails when the port admits every dispatch, or when it does not run again after a refused close. Add the interleaving: segment A is pending, the first close is held after the join (for example in `_maybe_recover_identifier`), a start and final B arrive, a second close is called, then the first is released. Run it with a child that finishes at once and with a child that is still running.
   - **Do not assert equality with the base here.** My scratch probe shows the base dispatches B first and A second, and with a running child it cancels the reply to B and answers A: the caller's later words lose their reply. The enforce brain handled A and B as one turn, in order. Assert that: every segment is answered once, in spoken order, none is left in the buffer, and the second close returned without waiting. Record the base's result in the same test as a known defect of today's code, not as the target.
3. **A restored task keeps its ticket.** Nothing fails when a task that is put back into the generation slot gets a new ticket. Add: a task is the generation, a start is accepted, the slot is cleared and the same task is restored; it is still revoked.
4. **One `generation_cancelled` record when the fenced reply is still unwinding.** Nothing fails without the `discard` in `cancel_task`. Add: the fence ends a reply whose `finally` still awaits, the brain then handles the start; exactly one `generation_cancelled` record (without the `discard` my probe got two).
5. **The entry check of `_say`.** Nothing fails without it, because `_record_bot_text` checks next. Either add a case that shows what the check at `_say` prevents for a revoked fixed reply (anything `_spoken_form` records or changes before the text is recorded), or report that it prevents nothing and remove the override.
6. **Mark what pins today's closing rule.** The last assertions of `test_start_at_terminal_delivery` state what the base does today for each close. The owner has decided that closing changes (Step L17, after this round). Say so in a comment at those assertions. The base-against-enforce comparison itself stays: it follows the base.

**Rule from the owner, 2026-12-14, for this and every later step.** "Do not assume that existing behavior is correct simply because it is existing behavior. Regression testing should preserve correct behavior, not existing defects." A test that asserts "equal to legacy" at a place where legacy is known or suspected to be wrong must say so, and must name the step that will change it.

**For the record: a defect of today's dispatch, not fixed in this step.** Required change 2 describes it. It needs a full second turn to close while the first dispatch is still awaiting identifier recovery, a clarify merge or a language switch. How often that happens on real calls is not measured. The enforce path does not have it. It is not part of L17.


### Step 6a5: report, round 3 (Codex)

**Handover** `fa460c4a` on `turn-ownership-audio-quality`. The implementation work in this round is confined to `tests/unit/test_turn_enforce.py`.

| Review item | Change and evidence |
| --- | --- |
| 1. Capture isolation | Each observed brain has its own linked SDK receivers. The two-call test has independent receivers on both calls. The fence test injects a foreign processor's synthetic `ErrorFrame` during the pending handoff, including in `[start-generated]`. It stays out of the brain's trace. No test in the module patches `FrameProcessor.push_frame` on the class. |
| 2. Second close after the join | The test holds A inside identifier recovery after the join, delivers a physical start and final B, and awaits the second close while the first is still held. With either child lifetime, enforce hands off exactly one reply for A+B in spoken order and drains the buffer. The same script records legacy's answers, cancellations and pending segments as pytest properties. With an immediate child, legacy answered B then A. With a running child, it cancelled B and answered only A. The test's correctness assertion applies to enforce. The legacy race has no assigned repair step. |
| 3. Task restoration | After acceptance, clearing and restoring the generation slot preserves the original ticket object and its revoked state. The restored producer ends cancelled and delivers zero frames. |
| 4. Cancellation during cleanup | A producer catches the fence's `CancelledError` and suspends in `finally`. The frame handler receives the start while that task is still alive. It finishes the cancellation and records exactly one `generation_cancelled` with reason `barge_in`. |
| 5. Fixed-reply entry check | A revoked fixed reply leaves the guardrail recorder untouched. The identical phrase on a fresh grant records one output-stage `guardrail_blocked_turn` with `fixed_phrase=True`. Bypassing only the `_say` entry check lets `_spoken_form` record that event for the revoked reply before `_record_bot_text` can stop it. The override is needed. |
| 6. Closing assertions | The comment at the final assertions of `test_start_at_terminal_delivery` identifies the current closing outcomes and the owner's Step L17. The paired execution continues to follow the base. |

**Sensitivity checks.** A process-local pytest plugin applied one mutation per named case using `pytest.MonkeyPatch.context()`. The six controls failed at the intended assertions: class-wide frame capture admitted the foreign error, unconditional dispatch admission reversed A and B, dropping the retry lost B's answer, reissuing the restored ticket let output through, bypassing the discard in `cancel_task` produced two cancellation records, and bypassing the `_say` entry check recorded the guardrail event. The probes made no filesystem changes to the runtime.

**Local verification**

| Command or selection | Result |
| --- | --- |
| `env/bin/python -m pytest -q tests/unit/test_turn_enforce.py tests/unit/test_core_ratchet.py tests/unit/test_core_purity.py --tb=line` | 98 passed, including all 40 Step 5d replay comparisons. |
| `env/bin/python -m pytest -q tests/unit/test_turn_enforce.py -k second_close_after_join -o junit_family=xunit1 --junitxml=<temporary-file>` | 2 passed. The recorded properties confirmed the legacy ordering and cancellation above. The buffer was empty in both legacy cases. |
| `env -u TURN_POLICY env/bin/python -m tests.golden.<suite>.record --check` and `env TURN_POLICY=shadow env/bin/python -m tests.golden.<suite>.record --check` for brain, assembly, reply and dialog | All eight matched byte for byte. |
| `env/bin/python -m pytest -q -m 'not timing' "${suites[@]}" tests/golden tests/unit/test_pending_ask.py tests/unit/test_core_purity.py tests/unit/test_core_ratchet.py --tb=no` | 5,601 passed, 122 deselected. The unit file selection included the enforce tests and the existing direct and helper-based tests of the brain and turn processor. The fast check and the previously failing start/generated case passed in this run. |
| Same file selection with `-m timing`, run separately | 122 passed, 5,601 deselected. |
| `sha256sum voice_runtime/turn_enforce.py tests/turn_enforce_builder.py`, `git diff --check`, `git diff --exit-code fa460c4a -- voice_runtime shared backend tests` and `git diff --cached --exit-code` | Runtime and builder hashes match round entry. The tracked runtime and tests match handover. The index is clean. |

**READY FOR REVIEW.**

### Step 6a5: review, round 3 (Claude)

**APPROVED.** Code commit `1d410698`.

| Check | Result |
| --- | --- |
| The six required changes of round 2 | Done. `voice_runtime/turn_enforce.py` and the builder are byte for byte those of round 2 |
| The five mutations that round 2 did not catch (no entry check at `_say`, no `discard` in `cancel_task`, a new ticket for a restored task, every dispatch admitted, no run after a refused close) | All five caught, each by the new test written for it. Four mutations that were caught before are still caught |
| No test replaces `FrameProcessor.push_frame` on the class | Confirmed |
| Eight golden `--check` runs | All match |
| `tests/unit` and `tests/golden`, not timing | 11,996 passed |
| `tests/unit` and `tests/golden`, timing | 194 passed |
| `tests/integration` | 1,078 passed, 11 failed, all in the list of failures the tree had before this step |

**Carried forward.**
- The defect of today's dispatch (a second close while the first dispatch is held after its join) is recorded by `test_second_close_after_join_preserves_spoken_order` as a property of the base, not as a target. It has no step yet.
- The last assertions of `test_start_at_terminal_delivery` state today's closing rule. Step L17 changes them.
- Next for 6a is 6a6, after Step L17 (the owner's order of 2026-12-14).

### Step L17: report (Codex)

**BLOCKED at handover `2585154c`.** Do items 2 and 3 cannot both be met with the current test-edit list. Item 2 requires the caller to remain connected until the goodbye's played fence and grace. Existing tests outside item 3 assert the latch, worker end, or other commit-only effects without ever delivering that fence.

**Reproduction.** On the unmodified runtime, `tests/unit/test_brain_silence_policy.py::TestSilenceLadder::test_final_retry_ends_the_call` drives the real ladder to its last expiry. Its `push_frame` stub at line 74 only appends the frame. At lines 159–165 the test requires `_closing is True`, one `EndWorkerFrame(reason="no_response")`, the `call_control` record and the no-response disposition. Under L17 the call must still be pending at that point. Waiting longer in this fixture cannot supply a played frame.

**Additional test contracts verified at handover** (paths relative to `tests/unit/`).

| File and test | Expectation before any played acknowledgement |
| --- | --- |
| `test_brain_silence_policy.py` · `TestSilenceLadder.test_final_retry_ends_the_call` | The final no-response expiry latches and ends the call and commits its records. |
| `test_brain_turn_taking.py` · `TestSegmentsHeldDuringBotAudio.test_hangup_during_bot_audio_is_still_immediate` · `TestHangup.test_hindi_hangup_interrupts_acks_and_ends_worker` · `test_hinglish_and_english_phrases_hang_up` · `test_hangup_cancels_in_flight_reply` · `test_second_hangup_request_is_idempotent` · `test_router_detected_english_hangup_uses_same_flow` (last four also in `TestHangup`) | Each requires a worker end. Several also require an immediate latch. The Hindi hang-up case requires the committed `call_control` record. The clear, one spoken acknowledgement and cancellation of an in-flight reply can still be checked at begin. |
| `test_brain_turn_taking.py` · `TestHangup.test_no_response_after_hangup_started` · `TestHangup.test_hangup_drops_pending_transfer_controls` | The former expects a post-hangup transcript-drop record. The latter expects pending controls already cleared. L17 keeps the line open to Rule A and moves the clear to commit. |
| `test_flow_do_not_call_closing.py` · `test_a_flow_without_such_a_closing_keeps_the_platform_acknowledgement` | Line 75 requires both the DNC disposition and the latch immediately. The disposition belongs at begin and the latch belongs at commit. |
| `test_brain_collection_policy.py` · `TestTerminalStates.test_wrong_party_closes_with_disposition` · `TestTerminalStates.test_callback_with_time_closes` | Lines 320–322 and 330–331 expect the worker end and disposition after the turn. The wrong-party case also expects `call_completed_by_policy`. |
| `test_recovery_flow.py` · `TestBrainPaymentVerification.test_reference_turn_runs_verification_tool` | Lines 393 and 400 expect the latch and the policy-completion record following verification. |

**Validation.** Ran the 13 pytest nodes above using `env/bin/python` and `pytest.main(['-q', '--tb=no', ...])`. A read-only `sys.setprofile` hook counted entries to `ConversationBrain._on_workflow_closing_played` and constructions of `EndWorkerFrame` during each case. All 13 passed on handover: zero played-handler entries across the cases, 17 end frames constructed (five in the five-phrase case, one in each other case). These are baseline results. No candidate or integration suite was run.

**One wording correction.** The purpose paragraph says all five paths latch before speaking. At handover the policy and decision closes already receive a queued goodbye (`voice_runtime/brain.py:6208` and `:6678`), as the five-closes table says. Their current terminal effect still precedes playback acknowledgement.

**Unblock needed.** Expand item 3 to authorize the pending-versus-committed assertion changes in these tests. Preserve immediate checks for the DNC record, policy restrictions, cancellation of old output and a single goodbye. Drive the existing played fence and grace before checking terminal effects.

**Scope.** Only the L17 board row and this report changed. `voice_runtime/brain.py` remains at 11,763 lines and 267 direct `ConversationBrain` methods, measured by line count and AST using the ratchet's definitions. The runtime, tests and ratchet baseline match handover.

### Step L17: unblock (Claude)

**The stop was right.** The 13 tests of the report pin the rule the owner has decided to change: the call is latched and ended before the goodbye has played. They are tests of today's behaviour, not of wanted behaviour. "Do" item 3 is extended.

**Item 3, extended.**
- **The 13 tests of the report** may change, each in one way only: split what it asserts.
  - **At the begin, kept as today:** the old output is stopped (the clear, the cancelled reply), exactly one goodbye is spoken, the caller's turn record, and for do not call the disposition, `_dnc`, the call state and the `call_control` record.
  - **After the played fence and the grace:** `_closing`, the `EndWorkerFrame` with its reason, `call_control` for a hang-up request and for no response, `call_completed_by_policy`, the policy disposition, cleared pending controls.
  - Between the two the test asserts that nothing is latched: `_closing` is False and no `EndWorkerFrame` exists.
- **`TestHangup.test_no_response_after_hangup_started`** (a transcript after a hang-up request): keep it as a test of the committed state (after the played fence the final is dropped and recorded). The pending state is covered by the new file.
- **`TestHangup.test_second_hangup_request_is_idempotent`:** one goodbye and one `EndWorkerFrame` still hold. The second request arrives while the first goodbye plays uncut, so no second goodbye (Rule A, step 2).
- **Any further existing test** that fails only because it asserts the latch, the worker end or an outcome record before the played fence may be changed in the same way. Every changed test is listed in the report with the old and the new expectation. A test that fails for any other reason is not changed: BLOCKED, with its name.
- A shared helper that delivers the played fence and waits for the commit may be added to a test helper module. It must wait on the closing task, not on a sleep.

**Everything else in "Step L17: text" stands.**

### Step L17: report, round 2 (Codex)

**BLOCKED at `cbd0f1cf` on transfer precedence.** The five-closes table ends with “Unchanged: … a pending transfer (no close begins)”. At handover, a caller can end the call or revoke contact consent while a transfer is pending. Whether the transfer control has reached the integration also matters. The round 1 test-edit restriction is resolved.

**Local reproduction.** Ran an in-memory probe with `env/bin/python -` using `tests.unit.test_brain_workflow_routing.make_brain`, its recorder and its frame sink. Each case started a fresh brain, initialized the recorder's call state and awaited the real `_handle_handoff(RouteDecision(kind=RouteKind.HANDOFF, action="transfer", reason="test"))`. For the sent cases, an upstream `BotStoppedSpeakingFrame` flushed the queued transfer control. The probe then delivered a synthetic English hang-up or DNC final to `process_frame` downstream. All four cases had `_transfer_requested == True` before and after the final.

| Caller request | Transfer control before final | Transfer outcome at the frame sink | Worker end reason (one frame per case) | Recorder outcome |
| --- | --- | --- | --- | --- |
| Hang up | Queued | Removed before send | `caller_hangup_request` | `call_control.action=hangup` |
| Hang up | Sent | Already sent once | `caller_hangup_request` | `call_control.action=hangup` |
| Do not call | Queued | Removed before send | `do_not_call_request` | `_dnc=True`, disposition and control action `do_not_call` |
| Do not call | Sent | Already sent once | `do_not_call_request` | `_dnc=True`, disposition and control action `do_not_call` |

**Why this needs an owner decision.** At handover, `voice_runtime/brain.py:3461` and `:3467` send those finals straight to the close handlers. Both handlers (`:6004`, `:6044`) check the closing latch, clear pending controls and send the worker end. By contrast, the shared played-fence loop that L17 requires keeping unchanged returns while `_transfer_requested` is true (`:6639–6643`). A blanket transfer guard at begin would also skip the DNC record. Please specify who owns disconnect for an explicit hang-up and a platform DNC request while the transfer is queued and once it has been sent. The DNC record must still be made immediately in both cases.

**Scope and checks.** Only the board row and this report changed. The four-case probe exited 0 on the handover runtime. Implementation stopped at the factual mismatch under §11 rule 3. The candidate runtime, lifecycle tests, existing-test edits, golden checks and integration run remain pending.

### Step L17: unblock, round 2 (Claude)

**My text was wrong.** "A pending transfer (no close begins)" holds for the flow, policy and decision closes only. A caller's hang-up or do-not-call request during a pending transfer ends the worker today, as the report shows. This needs no owner decision: a pending transfer is outside L17.

**While `_transfer_requested` is true, every close does exactly what it does today.**
- The flow, policy and decision closes do not begin (their existing checks).
- A hang-up request and a do-not-call request latch at once and send the worker end as today, with today's records and today's handling of the queued transfer control. They do not go through the closing fence. The do-not-call record is made at once, as everywhere.
- The no-response timer is not armed in that state today (`_arm_silence_timer`). Keep that.
- Add the four cases of the report to `tests/unit/test_closing_lifecycle.py` as they are today, with the comment that the transfer state is unchanged by L17.

**Working rule for the rest of this step.** The five closes change only in the ordinary state: no transfer pending, no shutdown, no disconnect. When the step text is silent or wrong about another state, keep today's behaviour for that state, say so in the report, and go on. Set BLOCKED only when a rule of the step for the ordinary state cannot be met, or when an existing test fails for a reason other than the one "unblock" allows.

**Everything else in "Step L17: text" and "Step L17: unblock" stands.**

### Step L17: report, round 3 (Codex)

**Implementation against `281b5018`.** The five ordinary closes now use the existing ordered playback fence, grace and wait loop. An end frame can leave once the matching receipt has played, the grace has elapsed and the caller and bot are idle. An accepted caller start can cancel the close up to that commit. The transport, grace duration, completed-flow follow-up, decision engine and enforce subclass retain their existing implementations.

| Logical change | Files | Behavior checked |
| --- | --- | --- |
| Ordinary close lifecycle | `voice_runtime/closing_lifecycle.py`, `voice_runtime/brain.py` | Call-local intent owns the reason, saved question and farewell replay eligibility. No-response and hang-up retain their pending context. Policy retains its restrictions. DNC records the request immediately and keeps it across one restricted answer and a new fence. The existing commit owns the latch, reason-specific completion effects and worker end. An obsolete producer is cancelled before waiting for an in-flight filler clear. |
| Lifecycle coverage | `tests/unit/test_closing_lifecycle.py`, `tests/closing_playback.py` | 53 synthetic cases cover all five reasons, speech during audio and grace, no decision, bare answers, silence recovery, repeated reopening, duplicate and stale receipts, teardown, transfer precedence and both orderings of a start racing commit. Two assembled tests drive the real TTS router and transport with a mock provider and socket. They hold the played receipt until PCM has been sent and verify one subsequent worker end. The shared unit helper awaits the real closing task. |
| Existing assertions | The 13 unit modules listed below | Each test distinguishes the effects at begin from those at commit. The base/enforce comparison runs the same script on both. |
| Review record | This plan | Board status, verification results and remaining integration coverage. |

**Rule A and the September regression.** A filler or farewell reaction retains the close without a decision call. Explicit controls come next. Other turns on the hang-up, decision and DNC paths take one decision with the closing state and the earlier question identified as context. A missing decision allows the caller back in. A short reaction cannot answer the question that preceded the goodbye. The no-response path still uses the hearing probe and ordinary routing. In the wrong-person survey fixture, a stub returning `end_call` produces the end-call reply and another fence. With `signal=affirm` and `next_action=continue_workflow`, the line reopens and the existing router asks its canned clarification once. The fixture records no survey answer or restart. This is a stub result. Live decision quality remains unmeasured.

**Outside the ordinary state.** The four pending-transfer cases check caller-requested hang-up and DNC both before and after the transfer control is sent. Each ends the worker immediately with its original reason. A queued control is removed, an already-sent control is sent only once and DNC remains recorded. The existing guards on flow, policy and decision closes, the disarmed transfer silence timer, shutdown, answering-machine handling and disconnect retain their previous behavior. A stale receipt after shutdown or disconnect produces no second end.

**Existing test changes.** Paths below are relative to `tests/unit/`. In the rows that drive playback, the shared helper first proves the latch is clear and no worker end has left. It delivers the actual pending token and awaits the closing task.

| File and test functions | Old expectation → new expectation |
| --- | --- |
| `test_workflow_closing.py` · `test_explicit_hangup_and_dnc_remain_irreversible` | Immediate worker end → immediate clear/acknowledgement, then one correctly reasoned end after playback. |
| `test_brain_goal_end_call.py` · `test_opted_in_wrong_person_says_goodbye_then_ends_the_call`, `test_denied_wrong_person_still_says_goodbye_and_ends_the_call`, `test_speech_after_the_goodbye_gets_no_new_reply` | The decision used to latch as the goodbye was queued. The goodbye remains immediate, completion follows the receipt, and the late final is tested after commit. |
| `test_turn_enforce.py` · `test_start_at_terminal_delivery` | The end frame used to be the pre-close barrier for four paths. The test now races the start at the goodbye or ordered fence, compares base and enforce, and verifies the pending close is cancelled, the correct producer returns or is cancelled, and no worker end leaves. |
| `test_brain_turn_taking.py` · `test_hangup_during_bot_audio_is_still_immediate`, `test_hindi_hangup_interrupts_acks_and_ends_worker`, `test_hinglish_and_english_phrases_hang_up`, `test_hangup_cancels_in_flight_reply`, `test_router_detected_english_hangup_uses_same_flow` | Immediate end → the clear, displaced reply cancellation and acknowledgement remain at begin. The end, latch and hang-up outcome follow playback. |
| Same file · `test_second_hangup_request_is_idempotent`, `test_no_response_after_hangup_started`, `test_hangup_drops_pending_transfer_controls` | An uncut repeated request still gets one goodbye and one end. Final-drop reporting and pending-control cleanup now follow commit. |
| `test_brain_silence_policy.py` · `test_final_retry_ends_the_call` | Last silence expiry used to end the worker and record an outcome. It now queues the goodbye. The disposition, control record and worker end follow playback. |
| `test_flow_do_not_call_closing.py` · `test_a_flow_without_such_a_closing_keeps_the_platform_acknowledgement` | Immediate disposition and latch → immediate disposition and acknowledgement, latch at commit. |
| `test_brain_collection_policy.py` · `test_wrong_party_closes_with_disposition`, `test_callback_with_time_closes`; `test_recovery_flow.py` · `test_reference_turn_runs_verification_tool` | Policy used to commit at the end of the turn. Wrong-party and callback state and reference verification still hold at begin. The completion effects are asserted after playback. |

Eight additional tests met the first unblock's criterion.

| File and test functions | Old expectation → new expectation |
| --- | --- |
| `test_agentic_orchestration.py` · `test_denied_decision_wins_over_affirmative_tokens`; `test_brain_hybrid_intents.py` · `test_confirmed_payment_reaches_prompt_and_state` | Immediate policy latch → check the committed state after playback. Identity and payment assertions still apply. |
| `test_brain_hybrid_intents.py` · `test_dnc_ends_call_with_disposition`, `test_nothing_speaks_after_dnc`, `test_hangup_never_reaches_classifier_or_tool` | DNC disposition and acknowledgement remain immediate. The worker end, post-commit silence and terminal hang-up assertions now follow the receipt. The classifier and tool remain unused on the hang-up path. |
| `test_deterministic_fast_paths.py` · `test_hangup_never_calls_the_llm`; `test_held_segment_guard.py` · `test_hangup_phrase_during_bot_audio_is_still_immediate`; `test_transcript_gate.py` · `test_hangup_still_detected_through_gate` | Immediate end → detection and clear at begin, worker end at commit. Existing fast-path and gating assertions remain. |

**Golden comparisons.** Ran `env/bin/python -m tests.golden.<suite>.record --check` for brain, assembly, reply and dialog under both legacy and shadow. Both brain suites (300, 15 and 11 cases per selector) and both reply suites (134 cases per selector) matched. Assembly and dialog each exited 1 under both selectors. The stored traces include these terminal paths even though the end reason itself was absent from the recording. The replays do not supply a played receipt for these closes. The 19 affected case IDs and their observed differences follow. No fixtures were regenerated.

| Suite and path | Affected cases | Difference from handover |
| --- | --- | --- |
| Assembly, hang-up | `hangup_during_bot_audio` | Clear and acknowledgement remain, the ordered fence is queued and the immediate worker end and hang-up outcome disappear. |
| Dialog, DNC | `do_not_call`, `workflow_dnc_default` | The DNC control remains at begin. The immediate terminal sequence is replaced by a pending close. |
| Dialog, decision | `goal_goodbye`, `speculation_goal_close`, `goal_close_with_tool`, `goal_close_instead_of_retrieval` | The goodbye queues a close. The old trace recorded decision completion without a playback receipt. |
| Dialog, policy | `collections_tool_verified`, `collections_reference`, `policy_wrong_party`, `policy_action_rejected`, `policy_identity_plan_closes_off_goal`, `closing_policy_with_unresolved_followup`, `name_mismatch_on_off_goal_turn` | The played commit now owns policy completion and its final disposition. |
| Dialog, hang-up | `classified_hangup`, `held_by_declared_control`, `hangup_during_generic_lookup`, `hangup_during_account_refresh`, `hangup_during_payment_reference` | Hang-up completion is deferred. In the last three, cancellation stops the obsolete producer before the filler-clear await, so late orchestration work also disappears. The dedicated cancellation-barrier test checks that a superseded reply cannot dispatch a new tool. |

**Integration coverage.** `env/bin/python -m pytest --collect-only -q tests/integration` collected 1,115 tests. The candidate ran `test_delivery_pause.py`, `test_tts_router.py`, `test_tts_router_v3_dialogue.py` and `test_voice_pipeline.py` with `pytest -q --tb=line` and the database service endpoints pointed at a closed loopback port. Result: 33 passed and three failed. All three node IDs are in the saved branch-baseline integration log used for L15 and the prior review's known-failure list.

- `test_delivery_pause.py::TestRouterSentencePause::test_silence_between_sentences_only`
- `test_tts_router.py::TestStreamingRouter::test_turn_streams_audio_in_order_and_stops`
- `test_tts_router.py::TestStreamingRouter::test_per_language_provider_switch_reuses_connections`

The same database-disabled environment passed three more nodes (`test_orchestration_model_selection.py::TestReasoningClassDetection` and `test_channels.py::test_mask_channel_config_masks_raw_secrets`). Collecting `test_mpokket_poc.py` with the service disabled fails its module-level MySQL lookup before its test can run. In total, 39 integration cases executed and 1,076 remain unverified on the candidate. The complete suite's normal fixtures create and delete data in local services (`tests/conftest.py`). Running those fixtures requires an exception to the §11 database-write restriction. No new failure was observed in the 39 executed cases. The full-suite regression count is unknown.


**Unit verification and scope.** The final selection used the step's recursive close-pattern search, the source readers of the changed runtime, and core purity. Ran `env/bin/python -m pytest -q --tb=line --show-capture=no` on those 59 unit files and `tests/golden`. Result: **5,054 passed, 19 failed**. Every failure is one of the golden cases listed above. The separately replayed `tests/unit/test_closing_lifecycle.py` passed all 53 cases. The additional run of `test_held_segment_guard.py`, `test_core_ratchet.py` and `test_core_purity.py` passed all 24 cases. The base/enforce comparison passed for every closing script.

`git diff --stat 281b5018` lists 15 tracked files, including this report. The three new, untracked files are the lifecycle module (359 lines), its test file (585) and the played-receipt helper (15). `voice_runtime/brain.py` changed by +69/−190 lines, from 11,763 to 11,642. An AST count gives 267 direct `ConversationBrain` methods on both sides. `git diff --check 281b5018` passed; the index, ratchet baseline, enforce runtime and golden files match handover. The 19 red replay cases and the outstanding full database-backed integration run are open review evidence.

### Step L17: review, round 1 (Claude)

**CHANGES REQUESTED.** The lifecycle is right and stays: one module outside the brain, the existing fence, one commit, Rule A in its order, no counter. Four things are missing before approval. The first one is the fault of my step text, not of the implementation.

**What I checked.**

| Check | Result |
| --- | --- |
| My own scenario files against the real brain (written before the implementation, from the prototype) | 44 of 44 pass |
| Real decision model on the candidate, words after a hang-up goodbye (synthetic phrases, 2 runs each) | 12 go-on phrases: 24 of 24 reopen. 8 phrases not for the bot: 15 of 16 retained (the one reopened got the presence check). 6 reactions: 12 of 12 retained, 10 of them with no model |
| Real model after a do-not-call goodbye (6 synthetic phrases, 2 runs each) | Every run: `_dnc` and the disposition kept, flow not called, one short answer, the close pending again. No offer in any answer |
| Unit, not timing | 12,035 passed, 19 failed: exactly the 19 golden cases of the report |
| Unit, timing | 194 passed |
| `tests/integration` (whole suite, my run) | 1,079 passed, 10 failed, all 10 in the known list |
| Ratchet | `brain.py` 11,642 lines, 267 methods, baseline untouched |
| 57 mutations of the new code against the close tests | 35 caught, 22 not caught (table below) |

**1. A caller who leaves during the goodbye loses the outcome records.** This is the common case on a real call: the caller hears "thank you" and hangs up. Measured with the same probe on both trees (begin the close, then `begin_shutdown()`):

| Close | Handover `281b5018` | Candidate |
| --- | --- | --- |
| Hang-up request | `call_control action=hangup` present | absent |
| No response | `call_control action=hangup reason=no_response` and the disposition present | both absent |
| Decision | `call_completed_by_decision` present | absent |
| Policy | disposition, `mark_closed`, `call_completed_by_policy` present (the old docstring: "flushed immediately so it survives even an unclean teardown") | all absent, and the disposition of that turn is not written at all |
| Do not call | present | present |

My step text moved these records to the commit and said nothing about a call that ends first. Correct it this way:

- **A close that is still intended when the call ends is settled in the records.** `begin_shutdown()` is the one place every teardown passes (`voice_runtime/app.py`, four callers, and `cleanup`). When the call was open and `_close_intent` is set, write exactly the records the commit writes for that close, with no frame and no await (`flush_event_soon`; `finalize` waits for these), then clear the intent. The logic lives in `closing_lifecycle`; the brain gets one call.
- **A reopened call still carries none of these records.** A reopening clears the intent, so nothing is settled for it.
- **The policy disposition is written at plan time, as at handover.** It is a fact of the policy state, it is recomputed every turn, and `disposition()` does not depend on `mark_closed()`. Revert the two hunks around `plan.close_after_reply` in `_handle_turn`. `mark_closed` and `call_completed_by_policy` stay at the commit and in the settle.
- **Tests:** for each of the five closes, the caller leaves while the goodbye plays, and again after an interruption with no turn: the records are there once, no `EndWorkerFrame`, and a later `cleanup()` adds nothing. A reopened call that ends has none. A committed call that is then torn down has each record once.

**2. The 19 golden cases.** My text said no golden case would change. That was wrong: the traces pin the terminal sequence without naming the end reason. Their scripts deliver no played receipt, so they now end with the close pending.

- Add the played receipt to the script of each of the 19 cases (the dialog and assembly harnesses already have `closing_played`), so every case still records its terminal effects.
- Re-record assembly and dialog. The diff of each recording touches these 19 cases and no other. `brain` and `reply` recordings do not change.
- In the report, one line per case: what moved after the receipt, and anything that disappeared. For the three `hangup_during_*` cases name the orchestration rows that no longer appear and why that is right.
- The eight `--check` runs and `tests/golden` are green.

**3. Comments.** `brain.py` lost 29 comment lines. It has 130 free lines now, so nothing forced that.

- Restore the comments on code this step did not change: in `_handle_turn` ("A substantive response still answers…", "The first substantive reply belongs to normal routing…", "A substantive accepted follow-up owns…", the four-line policy comment, the three-line completion-gate comment).
- Keep the two reasons in `_cancel_generation`: why the current task is never cancelled, and why the cancellation record is not awaited (a slow database on the interruption path).
- Carry the reasons into `closing_lifecycle.py` for the code that moved: why the audio is cleared at a hang-up, why a pending transfer must not end the worker, and why the end frame follows the goodbye.

**4. Tests for the mutations that were not caught.** For each row: a test that fails with the mutation, or remove the line and say why it is not needed.

| Mutation that passed every test | Rule it breaks |
| --- | --- |
| A reaction retains a no-response close | Every caller turn reopens a no-response close |
| A hang-up or do-not-call request inside a turn begins nothing; a goodbye word during a pending close counts as a new hang-up request | Rule A, steps 1 and 2 |
| After a do-not-call record, a later close is no longer a do-not-call close | Do not call is never undone |
| No stale check after the closing decision | A start while the decision is awaited: that turn does nothing more (barrier, no sleep) |
| No input guard before the closing decision | Guarded words reach no model |
| The silence count is not reset by a caller turn | After a reopening the ladder starts from zero |
| The decision prefetch runs while a close is pending | The prefetch would carry the wrong state |
| Clarify merge and identifier recovery run on words after a goodbye; identifier payload read; deterministic answer and fast path against the old question | Words after a goodbye are not answers to the question before it |
| The do-not-call answer is built from the normal prompt | The answer carries only the restricted rule |
| Policy commit without `mark_closed` | The policy is closed at the commit, not before |
| A policy or decision close begins while a transfer is pending | The transfer state is unchanged |
| The silence timer stays armed while a close is pending; pending controls are flushed while a close is pending | Nothing else acts on a pending close |
| The intent is kept after the commit; the flow close keeps a stale intent; a replaced close still sends its fence; the goodbye delivery is not the generation task | Show what each prevents, or simplify |

One mutation (no audio clear at a hang-up) made a test wait for ever instead of failing. Give that wait a deadline.

**5. Small.** `_end_call_no_response()` while another close is pending speaks a second goodbye. The timer cannot reach it today (it is disarmed, and `_on_silence_timeout` retains). Make it a no-op in that state and test it, so the guard does not depend on its callers.

**Accepted as built.** The reply is cancelled before the filler clear when a close begins (needed now that no latch stops the old reply). An out-of-scope turn after a decision close gets the end-call reply and a new close. The do-not-call answer uses the bot's own prompt plus the rule.

**Everything else stands.** Append "Step L17: report, round 4 (Codex)" and set the row to READY FOR REVIEW.

### Step L17: report, round 4 (Codex)

**Review changes against `65277061`.** When the caller disconnects with a goodbye still intended, `ConversationBrain.begin_shutdown` settles that intent synchronously. The teardown records the same outcome as the played commit and sends no worker end. The ordinary commit still awaits the policy flush. Shutdown queues it through `flush_event_soon` for finalization. An interrupted goodbye with no subsequent turn is still intended. A genuine reopening clears the intent. DNC was recorded at request time and is never recorded twice. The policy disposition is again visible from the planning turn, including while its goodbye is pending. Policy completion and `mark_closed` happen once at the played commit or at disconnect.

| Logical change | Files | Evidence |
| --- | --- | --- |
| Shutdown settlement, policy disposition and no-response guard | `voice_runtime/closing_lifecycle.py`, `voice_runtime/brain.py` | All five reasons are exercised during speech, after an interruption without a final, and after commit, with another cleanup in each case. Reopened calls have no terminal record from the abandoned goodbye. A direct no-response close cannot displace either a caller-requested goodbye or a completed-flow farewell. |
| Restore the maintenance comments | Same two runtime files | Restored the original hearing-probe, opening, follow-up, policy and completion-gate comments. Documented self-cancellation, asynchronous recording, transport audio clear, transfer ownership and end-frame ordering at their execution sites. The existing understanding adapter constructs its collaborators from the same brain fields in the same order. This makes room for the restored comments within the method ratchet. |
| Golden scripts and clock | `tests/golden/assembly/{cases.py,harness.py,assembly.jsonl}`, `tests/golden/dialog/{cases.py,dialog.jsonl}` | Receipt times are explicit on the virtual clock. Assembly also supplies the bot-stop frame because the case begins with the bot speaking. The shared replay harness supplies its existing virtual timestamp to the moved `TurnRecord` constructor. Two independent assembly runs initially exposed wall time in the caller-turn timestamp. The comparison still covers that field. |
| Mutation and teardown tests | `tests/unit/test_closing_lifecycle.py` | 92 cases passed. They include the new record assertions, old-question bypasses, stale work, timer and transfer guards, and a bounded wait for the audio clear. |

**Recording differences.** Compared the original raw JSONL blocks by case ID and order with `git show 65277061:<path>`. Exactly 1 of 200 assembly cases and 18 of 232 dialog cases changed. The other 413 blocks are byte-identical. In every changed case exactly one `EndWorkerFrame` now follows the receipt and the existing 750 ms grace. Times below are virtual milliseconds from case start. A dash means no previously recorded event or frame kind disappeared.

| Case | Receipt → worker end (ms) | What moved after the receipt | What disappeared |
| --- | --- | --- | --- |
| Assembly · `hangup_during_bot_audio` | 1,010 → 1,760 | Hang-up control record and worker end | The old `post_hangup_transcript_dropped` row. The second final still arrives at 30 ms, during the open goodbye, and is held as overlapping speech. |
| Dialog · `do_not_call` | 1,600 → 2,350 | Worker end. DNC is recorded at 0. | — |
| `goal_goodbye` | 1,600 → 2,350 | Decision completion and worker end | — |
| `collections_tool_verified` | 1,600 → 2,350 | Policy completion and worker end | — |
| `collections_reference` | 5,800 → 6,550 | Policy completion and worker end | — |
| `policy_wrong_party` | 4,800 → 5,550 | Policy completion and worker end | — |
| `workflow_dnc_default` | 5,800 → 6,550 | Worker end. DNC is recorded at 4,200. | — |
| `speculation_goal_close` | 1,600 → 2,350 | Decision completion and worker end | — |
| `policy_action_rejected` | 1,600 → 2,350 | Policy completion and worker end | — |
| `classified_hangup` | 1,600 → 2,350 | Hang-up control record and worker end | — |
| `goal_close_with_tool` | 1,600 → 2,350 | Decision completion and worker end | — |
| `goal_close_instead_of_retrieval` | 1,600 → 2,350 | Decision completion and worker end | — |
| `hangup_during_generic_lookup` | 1,775 → 2,525 | Hang-up control record and worker end | The superseded `ticket_status` turn lost its `orchestration_decision`, `intent_classified`, `turn_understanding`, `route_decision` and `orchestration_turn(action=answer)`. |
| `hangup_during_account_refresh` | 9,475 → 10,225 | Hang-up control record and worker end | The superseded amount turn lost its `orchestration_decision`, `intent_classified`, `turn_understanding`, `route_decision`, `policy_override` and `orchestration_turn(action=answer_amount_question)`. The earlier completed turn remains. |
| `hangup_during_payment_reference` | 1,775 → 2,525 | Hang-up control record and worker end | The superseded `already_paid` turn lost its `orchestration_decision`, `intent_classified`, `turn_understanding`, `route_decision`, `policy_override` and `orchestration_turn(action=verify_payment)`. |
| `policy_identity_plan_closes_off_goal` | 18,400 → 19,150 | Policy completion and worker end | — |
| `held_by_declared_control` | 4,800 → 5,550 | Hang-up control record and worker end | — |
| `closing_policy_with_unresolved_followup` | 10,000 → 10,750 | Policy completion and worker end | — |
| `name_mismatch_on_off_goal_turn` | 1,600 → 2,350 | Policy completion and worker end | — |

In each of the three lookup races, the explicit hang-up cancels the old producer before waiting for the 800 ms filler clear. Its simulated provider completion and token inputs, one reply-generation request/end, one notification and the LLM start/text/end frames therefore also disappear. The new trace records the cancellation. No tool action is newly dispatched.

**Mutation evidence.** Applied 29 single-source substitutions, one per isolated Python process, to the source loaded by the runtime module. Ran the relevant node in `tests/unit/test_closing_lifecycle.py` with `pytest -q -x -k <test>`. All 29 produced an assertion failure or the expected test deadline. Every run named the failing node; none needed the outer process timeout. The table groups substitutions that exercise the same decision. Test names omit the `test_` prefix.

| Deliberate breakage | Failing test or tests |
| --- | --- |
| Treat a reaction as retaining no-response; omit the caller's silence-count reset | `reaction_reopens_no_response_and_restarts_the_silence_count` |
| Suppress an explicit hang-up or DNC inside an assembled turn; send a farewell reaction through segment hang-up detection | `explicit_control_in_an_assembled_turn_replaces_the_close` (both controls); `farewell_segment_is_a_reaction_before_hangup_detection` |
| Downgrade a previously recorded DNC to hang-up | `dnc_outlives_a_subsequent_explicit_hangup` |
| Act on a decision after a newer speech start | `new_start_during_decision_invalidates_old_turn` blocks the model at a barrier and delivers the new start before releasing it. |
| Bypass the input guard; run speculative decisions during a close | `guarded_followup_reaches_neither_model`; `pending_close_suppresses_speculative_decision_until_reopened` |
| Run old clarify merge or identifier recovery | `dispatched_post_goodbye_turn_bypasses_old_question_shortcuts` |
| Consult old identifier payload, identifier confirmation, deterministic fast path or deterministic answer | `reopened_turn_uses_closing_decision_before_identifier_or_deterministic_answer` |
| Use the normal reply prompt for DNC | `restricted_dnc_answer_omits_normal_turn_instructions` |
| Skip policy `mark_closed`; skip shutdown settlement; defer the policy disposition | `disconnect_settles_only_the_intended_close_once`; `policy_disposition_visible_before_the_goodbye_is_played` |
| Let a policy or decision close take over a pending transfer | `transfer_owns_disconnect_over_bot_initiated_closes` (both reasons) |
| Leave the silence timer armed; flush a pending control during a goodbye | `pending_close_disarms_timer_and_holds_queued_controls` |
| Keep the intent after commit | `disconnect_settles_only_the_intended_close_once` checks the committed state before shutdown. |
| Let a flow close inherit the old intent; send an obsolete fence after replacement | `replaced_goodbye_cannot_emit_a_stale_fence_or_settle_its_outcome` |
| Detach the goodbye producer from the generation slot | `confirmed_start_cancels_the_goodbye_producer_before_its_next_output` |
| Omit the audio clear | `start_while_reply_is_clearing_audio_before_goodbye` fails at its two-second barrier deadline. |
| Allow a direct no-response close to pre-empt another goodbye | `no_response_cannot_replace_a_pending_goodbye` |

**Checks on the local candidate.**

- Ran `env -u TURN_POLICY env/bin/python -m tests.golden.<suite>.record --check` and `env TURN_POLICY=shadow env/bin/python -m tests.golden.<suite>.record --check` for brain, assembly, reply and dialog. All eight matched. `env/bin/python -m pytest -q tests/golden` passed 2,685 cases.
- `env/bin/python -m pytest -q tests/unit/test_closing_lifecycle.py tests/unit/test_core_ratchet.py tests/unit/test_core_purity.py` passed 97 cases. The brain has 11,653 lines and 267 direct methods. Its `_handle_turn` is 775 lines against the cap of 776.
- Ran `env/bin/python -m pytest -q --tb=line --show-capture=no` on the four database-independent integration files from the previous round, with database endpoints set to a closed loopback port. Of 36 cases, 33 passed and the same three baseline nodes failed: `test_delivery_pause.py::TestRouterSentencePause::test_silence_between_sentences_only`, `test_tts_router.py::TestStreamingRouter::test_turn_streams_audio_in_order_and_stops` and `test_tts_router.py::TestStreamingRouter::test_per_language_provider_switch_reuses_connections`. The reviewer's full-suite result of 1,079 passed and 10 known failures predates these revisions. The full database-backed suite was not rerun under the §11 database-write restriction.
- During the first combined run, the assembly clock mismatch and the method line limit were reproduced and corrected. The same run had one base/enforce wire mismatch in `test_start_during_inline_dispatch_matches_legacy[language_notice]`. All four parameters passed on a focused rerun. Two repeat runs (24 and 300) matched on both the handover brain and the candidate. The cause of that one mismatch is unconfirmed.
- The final combined run of the 59 selected existing unit files, the new lifecycle file and `tests/golden` passed **5,131 tests** in 535.77 seconds, including the language-notice comparison. Selection used the step’s close-pattern search and the §11 source-reader search. `git diff --check 65277061` passed. The index is empty, and the brain and reply golden directories, enforce runtime and ratchet baseline match handover.

### Step L17: review, round 2 (Claude)

**APPROVED.** Code commit `4e059fdf`. All five items of round 1 are done.

| Check | Result |
| --- | --- |
| Records when the caller leaves during the goodbye (my probe, each close) | Present once for every close, no `EndWorkerFrame`. A reopened call has none |
| Golden recordings, compared with `65277061` case by case (my script) | 1 of 200 assembly and 18 of 232 dialog cases changed, the 19 of round 1 and no other. In each, the outcome record and the one `EndWorkerFrame` come 750 ms after the receipt |
| The three `hangup_during_*` cases | The old trace let the replaced turn go on for 800 ms during the filler clear: its decision, and reply text pushed after the hang-up request. The new trace cancels it at the request. That is a fix |
| My scenario files against the real brain | 44 of 44 pass |
| 63 mutations (the 57 of round 1, re-anchored, and 6 for the new code) | 62 caught. The one left (settle also after a commit) is an equivalent mutant: the commit clears the intent first |
| The eight golden `--check` runs | All match |
| Unit, not timing | 12,093 passed, 0 failed |
| Unit, timing | 194 passed |
| `tests/integration` | 1,078 passed, 11 failed: 10 in the known list and `test_post_call_memory.py::TestProcessing::test_llm_failure_retries_then_fails_with_fallback` |
| Ratchet | `brain.py` 11,653 lines, 267 methods, `_handle_turn` 775 of 776, baseline untouched |

**The integration failure outside the list is not from this step.** The test asserts the state of a queue row in the local database (`processing` where it expects `queued`). It does not load the brain or the closing code. Alone it passed 3 of 3, and its file passed 17 of 17. Something else on the machine took the row during the long run. It is a flaky test of the local setup.

**Two notes for later steps, not for this one.**
- `test_turn_enforce.py::test_start_during_inline_dispatch_matches_legacy` failed once for Codex and several times for me, on the handover tree too, when the machine was loaded. It is a test of Step 6a5. Step 6a6 must make it independent of load before it adds to that file.
- The move of `UnderstandingCollaborators` into the ports class left one free line in `_handle_turn`. The next step that touches `_handle_turn` has no room.

**What is not shown by tests.** How the decision model reads words after a goodbye on real calls. My measurement with the real model on synthetic phrases is in round 1. The owner's test calls on DEMO are the next evidence.

**Test steps for the owner (DEMO).**
1. Stay silent until the bot says it will call later. While it says so, say a full sentence. The bot must stop, stay on the line and go on with the call.
2. Say "please cut the call". While the bot says goodbye, say "wait, one more thing" and ask a question. The bot must stay and answer. Then say "ok thank you": the call must end.
3. Say "please cut the call" and then only "ok bye". The call must end after one goodbye, with no second goodbye and no new question.
4. Say "do not call me again". While the bot confirms, ask "who gave you my number?". The bot must give one short answer, make no offer, and end the call. The conversation must show the do-not-call disposition.
5. Let a call reach its normal goodbye and hang up yourself in the middle of it. The conversation must still show its outcome.

### Step 6a6: measurement before the text (Claude, 2026-12-14)

**Not a step text yet.** Before writing Step 6a6 I measured what its decision owner would decide differently from legacy. The result changes what 6a6 should be, and that choice is the owner's.

**Measured on DEMO, read-only, from the shadow summaries stored with each call** (mode `local_legacy_sarvam`, numbers only).

| Since | Calls | Interruption decisions | Candidate differs | Turn-end decisions | Candidate differs |
| --- | ---: | ---: | ---: | ---: | ---: |
| 2026-12-07 | 353 | 716 | 6 | 2,558 | 0 with a longer wait, 1 earlier (the hard cap) |
| 2026-12-08 (amended rule S and L1/L2 live) | 310 | 546 | 0 | 2,111 | 0 |

- All 6 differences are from 2026-12-07, before the amendment. One of them is the lone contact check that led to the amendment.
- Since 2026-12-08: 241 legacy accepts, every one followed by the candidate; 305 continues, every one agreed; no legacy accept overruled; no candidate-only accept.
- The extra end-of-turn pause was 0 ms on every turn end. The cadence it needs was unknown on 2,133 of 2,558.
- Recovery: 33 decisions, 30 agree, 3 unknown. One is a missing final on a cut reply, where the candidate would re-ask instead of replaying the whole reply.
- Observer errors: 0. Decisions dropped: 0.

**Checked in the code.**
- In the default profile rule S adds no acceptance to legacy since L2. Legacy's short-final rule accepts on the same class (stop or answer), the same 2 s speech lookback and an audible reply.
- An overruled legacy accept needs a final that the brain's context calls a contact check while the arbiter's own word list does not. I searched every phrase of up to three words of the contact vocabulary: none exists. Legacy holds these itself.
- The veto slot has no producer on any real channel (§3.2 says so).
- So in this mode every branch of a start adapter beyond "follow L" is unreachable on a real call. It could be exercised only by fixtures.

**What this means.** For starts, the decision owner of §3.1 already exists in effect: the legacy strategy decides, and the 6a5 processor revokes the reply at the accepted start. A new adapter would add code that no call can reach.

**My recommendation.**
1. **6a6 becomes small:** no start adapter. Record the equivalence as tests (the candidate equals L on the clips and on clock fixtures), and build nothing for the veto until a calibrated source exists.
2. **The end-of-turn deadline** (one deadline, one dispatch) moves into the step that adds the entry checks at the timers (6a7), because that is where its races are. Its extra pause stays as specified and is 0 on today's evidence.
3. **The one difference a caller would meet is in recovery** (6a9): after a cut with no final, re-ask the pending question instead of replaying the whole reply. If the owner wants that on real calls, it can be a live step of its own, as L1 to L17 were. It does not need enforcement.

**Owner's decision needed:** finish 6a as recommended above, or build 6a6 to 6a9 exactly as the design note lists them. Enforcement stays off for every real call either way.

### Step L18: report (Codex)

**BLOCKED at `6863a6c2`.** The placement claim in “Facts checked” says that the two frame types in item 1 cover every transcript reader, including the brain. Deepgram Flux emits its eager transcript as `STTEagerEndOfTurnFrame` in `voice_runtime/deepgram_stt.py:231`. This frame derives from `DataFrame` in `voice_runtime/frames.py:101`. Item 1 requires it to pass through untouched. The brain reads its text directly for decision prefetch at `voice_runtime/brain.py:1858`. The eventual final can still be normalized. The earlier speculative read has already happened.

**Local reproduction.** Ran an in-memory probe with `env/bin/python -`, Pipecat 1.13.0, the Flux adapter from `tests.unit.test_deepgram_flux_stt.make_service` and the brain from `tests.unit.test_brain_workflow_routing.make_brain`. Sent a synthetic `TurnInfo/EagerEndOfTurn` message ending in U+095E through the real adapter. Applied the exact item 1 type check to its emitted frame and delivered it downstream through `ConversationBrain.process_frame`. A spy at `_start_decision_prefetch` observed one call. The frame matched neither target type. The observed suffix was U+095E and its NFC spelling is U+092B U+093C. The probe exited 0. The existing `tests/unit/test_deepgram_flux_stt.py:227` independently pins the distinct frame type. Realtime Sarvam also reads `frame.text` for its echo check inside the adapter, before a downstream processor can see it (`voice_runtime/sarvam_realtime_stt.py:360`).

**Scope to resolve.** Specify whether L18 covers only downstream interim/final readers, or also the eager-prefetch and adapter-internal readers. The current coverage claim and the instruction to preserve every other frame cannot both hold. The stop occurred before implementation or suite runs. Studio's `chat_test` and WhatsApp's `_bot_turn` both call `backend.routers.testing.run_chat_turn`. No typed entry, runtime, test or golden changed. The brain remains at 11,653 lines against the 11,772 ceiling (119 free). Only this report and the board row changed.

### Step L18: unblock (Claude)

The report is right on both points. My claim that two frame types cover every reader was wrong: I did not look for other frames that carry the caller's words, or at readers inside the adapters. The step covers every reader. Three corrections to the text; the rest stands.

1. **The eager frame.** The processor also rewrites `text` on `STTEagerEndOfTurnFrame`. Keep the frame types in one named tuple in the module. Add a test that walks `voice_runtime/frames.py` and the transcript frames of Pipecat that the repository reads, and fails when a frame class with a `text` field that carries caller words is not in the tuple (bot text frames are out; say in a comment how the test tells them apart, or list the bot frames by name).
2. **The echo check.** `voice_runtime/spoken_text.py` compares words by a letter map that reads one character at a time. The one-code-point letters are not in it, so the same word gives two keys in the two spellings. `normalize_words` applies `caller_text` before it splits. This covers both sides of the comparison, the bot's words and the heard words. Test: the same word in both spellings gives the same key, and `is_echo` holds for a heard text in the one-code-point spelling of the bot's words. Other adapter-internal readers (key terms, language hints) do not read the transcript; if you find one that does, name it in the report and leave it.
3. **Where `caller_text` lives.** The typed entry is `backend.routers.testing.run_chat_turn`, as you found. Put `caller_text` in a new pure module under `shared/` (only the standard library, no Pipecat) so the backend and the voice runtime import the same function. `voice_runtime/transcript_text.py` keeps the processor.

The tests of item 5 get one more case each for the eager frame: rewritten by the processor, and a hang-up request in the one-code-point spelling in an eager frame reaches `_start_decision_prefetch` in the two-code-point spelling.

### Step L18: report, round 2 (Codex)

**BLOCKED at `536f9410`.** A recovered transcript can still miss a genuine hang-up. `build_batch_transcriber` returns the provider's plain `result.text` at `voice_runtime/pipeline.py:866`. Inside the brain, `_reread_unsupported` feeds that string back to `_settle_transcription`, which calls `detect_hangup` at `voice_runtime/brain.py:3481`. This second transcription happens **after** the original frame has crossed the normalizer. The reader is the brain's live call-control path, outside the adapter-internal exception in the unblock. Short-segment rereading and identifier recovery also consume the same batch callable.

**Reproduction.** Ran an offline `env/bin/python -` probe on the candidate using the normalizer, the real `build_batch_transcriber` and the real brain rescue/dispatch path from `tests/unit/test_opening_affirm_and_language_rescue.py`. Two fresh calls received the same synthetic unsupported-language final and one second of synthetic PCM. Only the mocked batch provider's spelling of the synthetic hang-up request differed.

| Batch return | Provider calls | Ordinary turns dispatched | Recorded closes |
| --- | ---: | ---: | --- |
| U+095E spelling | 1 | 1 | 0 |
| U+092B U+093C spelling (NFC) | 1 | 0 | 1, `closing_started(close=hangup)` |

**Scope to resolve.** The shared batch callback is a single place to normalize all three recovery paths. Its output contract was outside the corrected edit list, so the candidate retains the failing path for review. There is also a separate observer boundary: Pipecat 1.13.0 queues its first-push observation before the successor receives the frame (`frame_processor.py:1202–1203`); `ShadowTurnObserver.on_push_frame` hashes the text and passes it to its context reader on that first push (`voice_runtime/turn_shadow.py:782–791`). A downstream in-place rewrite alone does not guarantee the spelling seen by that asynchronous observer. The paired reproduction above concerns the live hang-up path. Inside the Flux adapter, `_maybe_confirm_barge_in` and `_handle_end_of_turn` also count words before emission; those checks were left as instructed.

**Unstaged candidate.** `shared/transcript_text.py` supplies the pure NFC helper. `voice_runtime/transcript_text.py` handles interim, final and eager transcripts immediately after the STT service. `voice_runtime/spoken_text.py` normalizes both inputs to echo matching. Studio's `chat_test` and WhatsApp's `_bot_turn` both enter `backend.routers.testing.run_chat_turn`, where normalization precedes language detection. The one disposition change in `_finish_workflow_close` preserves DNC in both the recorder and workflow completion event. The brain remains at 11,653 lines against 11,772 (119 free).

**Checks completed before the stop.** `env/bin/python -m pytest -q tests/unit/test_transcript_text.py` passed all 40 new cases. The selected unit modules and `tests/golden` passed 3,999 cases together, including the ratchet and purity checks. The supplementary source-reader/chat/echo/admission run passed 100 cases, including the 40 new ones. All eight `python -m tests.golden.<suite>.record --check` runs passed for brain, assembly, reply and dialog with legacy and shadow. Existing tests and golden recordings match handover. The database-independent integration selection was stopped on confirming the blocker. No full integration result is claimed. No changes were staged or committed.

### Step L18: unblock, round 2 (Claude)

Both points of the report are right, and the second one changes the place. I checked them and looked for every other source of caller text, so this list is meant to be complete.

**Sources of caller text** (from `grep` over `voice_runtime`, `shared`, `backend`):
- The speech-to-text service placed in the pipeline: three frame types.
- `build_batch_transcriber`: one callable, three readers in the brain (unsupported-language reread, short-segment reread, identifier recovery).
- `backend.routers.testing.run_chat_turn`: typed text.

**Corrections. The rest of the text and of the first unblock stands.**
1. **Rewrite at the source, not after it.** An observer sees a frame at the service's own push, before a following processor has it. A rewrite in a processor after the service is a race for the shadow observer (`ShadowTurnObserver.on_push_frame` hashes the text and reads the context on the first push). So:
   - Remove `CallerTextNormalizer` from the processor list. The list stays as it is today.
   - In `voice_runtime/transcript_text.py` add one function that wraps the `push_frame` of a service instance: on a frame of `CALLER_TRANSCRIPT_FRAMES` it sets `frame.text = caller_text(frame.text)` and then calls the service's own `push_frame`. The wrapper is outermost, so the adapter's own checks in its `push_frame` (the echo check of the realtime Sarvam adapter) read the same spelling.
   - `build_voice_pipeline` applies it to the `stt` it places in the pipeline, whatever its class.
   - Checked: the adapters call `super().push_frame` only inside their own `push_frame` overrides (`sarvam_stt.py`, `sarvam_realtime_stt.py`), so no push goes around the wrapper. The word counts inside the Flux adapter before emission (`len(text.split())`) do not depend on the spelling; leave them.
2. **`build_batch_transcriber`** returns `caller_text(result.text or "")`.
3. **Tests** in place of the processor and assembly cases:
   - For each service class the factory can return (the streaming Sarvam adapter, the realtime Sarvam adapter, the Flux adapter, the echo service): a transcript in the one-code-point spelling pushed by the real service after the wrap is in the two-code-point spelling both where an observer first sees it and where the next processor receives it. For the Flux adapter this includes the eager frame.
   - The realtime Sarvam adapter's echo check: a heard text in the one-code-point spelling of the bot's words is dropped as echo.
   - `build_voice_pipeline`: the service in the processor list is wrapped, and the list has the same processors as before the step.
   - The batch callable: a provider result in the one-code-point spelling comes back in the two-code-point spelling. Your paired probe as a test: the same hang-up request through the unsupported-language reread begins the hang-up close in both spellings.
   - The frame-tuple test of the first unblock stays.

If you find one more source of caller text that is not in the list above, add `caller_text` at its entry, name it in the report and go on. Stop with BLOCKED only when a correction here cannot be done as written.

### Step L18: report, round 3 (Codex)

**DONE on handover `11d79bd4`.** A synthetic hang-up request in either Unicode spelling now begins the same hang-up close, including when the unsupported-language recovery obtains the request from batch STT. The workflow's played goodbye preserves a do-not-call disposition, including after a caller question.

| Logical change | Files and evidence |
| --- | --- |
| Caller text at voice and typed entry | `shared/transcript_text.py` supplies the pure NFC function. In `voice_runtime/pipeline.py`, `build_voice_pipeline` wraps the assembled STT instance with `voice_runtime.transcript_text.normalize_transcript_output`. The service's own push receives the normalized interim, final or Flux eager frame. The service object and processor order are preserved. `build_batch_transcriber` returns NFC to the brain's unsupported-language reread, short-segment reread and identifier recovery. `voice_runtime/spoken_text.py::normalize_words` uses the same spelling on both sides of the echo comparison. Studio's `backend/routers/testing.py::chat_test` and WhatsApp's `backend/whatsapp/chat.py::_bot_turn` enter `backend/routers/testing.py::run_chat_turn`. That shared entry normalizes the current message before language detection. |
| Workflow consent at completion | `voice_runtime/brain.py::_finish_workflow_close` selects `do_not_call` when the call's DNC flag is set. Ordinary completion still takes the policy disposition. Recorder disposition, workflow completion event and call state were checked after playback. The brain remains at 11,653 lines against the 11,772-line ratchet, with 119 lines free. |
| Regression coverage | New `tests/unit/test_transcript_text.py` uses synthetic phrases. All four real STT classes delivered NFC at the SDK first-push observer and the next processor. Shadow context and transcript hashes agreed for interim and final frames. The Flux eager frame reached prefetch in NFC. Realtime Sarvam recorded an echo drop inside its adapter. Fourteen browser/telephony assembly cases pinned the original processor order. In the paired batch reread, each spelling produced one provider call, one hang-up close and zero ordinary turns. |

**Commands and results**

| Command | Result |
| --- | --- |
| `env/bin/python -m pytest -q --tb=short tests/unit/test_transcript_text.py` | 48 passed. |
| `env/bin/python -m pytest -q --tb=line --show-capture=no $(cat /tmp/l18r3-units) tests/golden` | 4,107 passed. The 37 unit files were the deduplicated union of the step's pipeline, workflow-closing, closing-lifecycle and detector file selections, ratchet and purity, the new test, source readers, and the echo, chat, admission and turn-control regressions. The detector selection included every unit test file matching either `do_not_call` or `detect_hangup`. |
| `env -u TURN_POLICY env/bin/python -m tests.golden.<suite>.record --check` and `env TURN_POLICY=shadow env/bin/python -m tests.golden.<suite>.record --check` | Brain, assembly, reply and dialog matched their recordings under both selectors. All eight commands exited 0. |
| `env/bin/python -m pytest -q --tb=line --show-capture=no tests/integration` | First full run: 1,077 passed, 26 skipped, 12 failed. Eleven failures matched the saved branch baseline by node ID. The extra was `test_knowledge_service.py::TestUploadLifecycle::test_upload_ingest_search_delete` at line 103, which observed `processing` when it expected `ready`. |
| Same pytest flags on `tests/integration/test_knowledge_service.py`, then another full integration run alone | All 12 knowledge tests passed on the candidate and all 12 passed in a temporary export of handover. The second full run had 1,079 passed, 26 skipped and 10 failed. Every failure matched the saved baseline. The knowledge node and the baseline's intermittent password/session node both passed. The cause of the first knowledge failure is unconfirmed. |

The failure comparison used the pytest node IDs in the saved L15 branch-base integration log and the §11 reviews. The corrected STT placement and batch return cover all three caller-text entries listed in the unblock. Flux's pre-emission checks count whitespace-separated words and remain unchanged. `git diff --check 11d79bd4`, the tracked-test and golden diff against handover, and the index check all passed. The candidate is unstaged and uncommitted.

### Step L18: review, round 1 (Claude)

**CHANGES REQUESTED.** The candidate does what the text and the two unblocks say, and the code is small and in the right places. The review found one existing test that fails, one gap that is mine (the step text never looked at configured words) and tests that do not pin what they should.

**Checked.**
- Full check on the candidate: the eight golden checks match; unit 12,139 passed and **2 failed** (item 0); timing 194 passed; integration 1,078 passed, 11 failed: the 10 known and `test_post_call_memory.py::TestProcessing::test_analysis_persists_structured_memory` (`queued` in place of `completed`), which passes alone with its file (17 of 17) and does not load this step's code. It is the same local post-call queue flake as in the L17 review.
- 17 mutations on a scratch copy against `tests/unit/test_transcript_text.py`, `test_flow_do_not_call_closing.py` and `test_workflow_closing.py`: 14 caught, 3 survived (items 2 and 3).
- The eight golden checks match.

**0. An existing test fails.** `tests/unit/test_identity_reask_before_entry.py::test_pipeline_passes_transport_identity_toggle_to_brain` (both parameters): it patches `build_stt_service` to return None, and `normalize_transcript_output(None)` raises `AttributeError` before the brain is constructed. The report's unit selection did not include this file; the full unit run does.
- **Do.** Do not change that test. Wrap the service where it is placed in the processor list (directly before `processors.append(stt)`), not where it is built. The step said "the `stt` it places in the pipeline"; that is the place.
- Run the whole of `tests/unit` (both `-m "not timing"` and `-m timing`) before the next report, not a selection.

**1. Configured words in the other spelling (my gap).** After this step the caller's text is always NFC. A word in a stored workflow that is written with a one-code-point letter then never matches. Today it matches only when the speech-to-text service happens to return that spelling.
- Measured on DEMO, read-only, every text column of every configuration table (6,257 rows): the one-code-point letters are in `workflows.edges` (8 workflows, 31 edge labels) and `workflow_revisions.edges` (6 revisions), and in one prompt. Nowhere else.
- The engine compares edge tokens as written: `_edge_tokens` lower-cases the label and `_token_in` looks for the token in the utterance. Entity synonyms, allowed values and aliases in node configs are compared the same way at many places.
- **Do.** One place, at the load, not at each comparison:
  - `shared/transcript_text.py`: a function that returns a structure (dict, list, string, anything else as it is) with every string in NFC, keys included. A part that needs no change comes back as the same object.
  - `load_workflow_definition`: apply it to the definition before it is put in `_definition_cache` and returned, for the latest save and for a pinned revision.
  - Prototype: a label token in the one-code-point spelling did not match the NFC utterance before and matches after; a clean definition comes back as the same object; 1,059 edges with 50 tokens each take 5 ms; `tests/golden` and `test_answer_options_engine.py` pass.
- **Tests.** Through `load_workflow_definition` with a stored workflow (the helpers the loader's existing tests use): an edge label and a node-config synonym in the one-code-point spelling come out in the two-code-point spelling, for the latest save and for a pinned revision; the second call returns the cached definition. Through the engine: an utterance in either spelling takes the edge whose label is written in either spelling (four combinations).
- Bot-level configuration is not in this step: no such value exists in it on DEMO. Say in the report whether the resolved bot configuration has one load point where the same function would fit.

**2. The normal form is not pinned.** `caller_text` with NFD or with NFKC in place of NFC passes every test. For the Devanagari letters the three forms agree, so the tests cannot tell them apart. Add:
- A decomposed sequence that NFC composes comes back composed: a Tamil two-part vowel sign (U+0BC6 U+0BBE to U+0BCA) and a Latin letter with a combining accent. This fails for NFD.
- A text that holds both a one-code-point Devanagari letter and an already composed letter: the first is split, the second stays composed. This fails for NFD.
- A compatibility character (a full-width digit, a ligature) stays as it is. This fails for NFKC.

**3. Do not call on a bot with a policy.** The mutation "the policy's disposition wins when a policy exists" passes every test. Add the flow's do-not-call closing on a bot with a collection policy: the stored disposition and the completion record are `do_not_call`, and `mark_closed` ran.

**Unchanged, and right as they are:** the wrap at the service's own push, the frame tuple and its inventory test, the batch callable, the echo keys, the typed entry, the one line in `_finish_workflow_close`.

### Step L18: report, round 4 (Codex)

**DONE on handover `04d8021d`.**

| Review item | Changes and evidence |
| --- | --- |
| 0. STT wrap placement | In `voice_runtime/pipeline.py::build_voice_pipeline`, the wrap now runs immediately before `processors.append(stt)`. Both browser and telephony cases of `test_pipeline_passes_transport_identity_toggle_to_brain` reproduced the reported exception before the move and passed afterward with the original test. The adapter still normalizes at its own push. |
| 1. Configured workflow words | `shared/transcript_text.py::normalize_config_text` normalizes strings in dict keys, dict values and lists. Clean branches retain their original objects. The source data is never mutated. `shared/orchestration/workflow_engine.py::load_workflow_definition` applies it after resolving the latest save or pinned revision and before the cache write. The SQLite loader tests in `tests/unit/test_transcript_text.py` check distinct stored revisions, edge labels, node-config synonyms and a second load with database access disabled. The real engine followed the configured edge for all four combinations of stored and heard spelling. As with ordinary dict insertion, if two keys normalize to the same key, the later value wins. |
| 2. Exact Unicode form | The new test file checks Tamil and Latin composition, a string containing both a dotted Devanagari letter and a composed Latin letter, and preservation of a full-width digit and a ligature, including in a string that requires normalization. In process-local mutation checks, substituting NFD failed three cases and substituting NFKC failed two. |
| 3. Flow do-not-call with a collection policy | The new test sends a synthetic removal request through a declared workflow closing with a real `CollectionCallPolicy`. After playback, its state is `CALL_COMPLETED`, and the recorder disposition, stored `last_disposition` and `call_completed_by_workflow` all carry `do_not_call`. Giving the policy disposition precedence in an isolated process failed this test. This round made no change to the brain. |

**Bot configuration load point.** Fresh settings come from `shared/bot_config.py::_load_config_sync`. Redis hits return early from `resolve_bot_config` through `ResolvedBotConfig.from_json`, and the natural-conversation router also calls the synchronous loader directly. Both sources construct the same `ResolvedBotConfig` dataclass. Its construction is one place where selected configured fields could be normalized for both sources. A change confined to the database loader would miss cached snapshots. This round changes only workflow-definition loading.

| Local command | Result |
| --- | --- |
| `env/bin/python -m pytest -q --tb=short --show-capture=no tests/unit/test_transcript_text.py tests/unit/test_identity_reask_before_entry.py::test_pipeline_passes_transport_identity_toggle_to_brain` | 63 passed, including both formerly failing parameters. |
| `env/bin/python -m pytest tests/unit tests/golden -q --tb=line --show-capture=no -m 'not timing'` | Final full run: 12,154 passed, 4 skipped, 194 deselected. First run: 12,153 passed and one failure at `test_speculative_reply.py::TestTheBrain::test_the_tracker_measures_the_speculative_request` line 220. The first token was recorded approximately 41 ms after classification. The same node passed alone and in the complete rerun, on identical code. The cause of the first result is unconfirmed. |
| Same full command with `-m timing` | 194 passed, 12,158 deselected. Also 194 passed when run again immediately after the green ordinary phase. |
| `env -u TURN_POLICY env/bin/python -m tests.golden.<suite>.record --check` and `env TURN_POLICY=shadow env/bin/python -m tests.golden.<suite>.record --check` | Brain, assembly, reply and dialog matched byte-for-byte under both selectors. All eight exited 0. |
| `env/bin/python -m pytest tests/integration -q --tb=line --show-capture=no` | 1,079 passed, 26 skipped, 10 failed. All ten node IDs match the saved branch-base list used in round 3. Its intermittent password/session test passed. No additional failure. |

No tracked test or golden recording changed. The three mutation checks modified functions only in their respective Python processes. The brain is still 11,653 lines against the 11,772-line ratchet. The work is unstaged and uncommitted.

### Step L18: review, round 2 (Claude)

**APPROVED.** Commit `a8aba4db`.

**Checked on the round 4 candidate.**
- The eight golden checks match.
- `tests/unit` and `tests/golden`: 12,154 passed, 4 skipped. Timing: 194 passed.
- `tests/integration`: 1,078 passed, 11 failed, every one in the known list.
- 27 mutations on a scratch copy, the 17 of round 1 and 10 on the new parts (the place of the wrap, the loader, the structure walk): 27 caught. The three that survived in round 1 (NFD, NFKC, the policy's disposition before do-not-call) are caught.
- The four items of round 1 are done as written. The existing test passes unchanged.

**What the step leaves, for later steps.**
- **Bot-level configuration.** The report names the place: the construction of `ResolvedBotConfig`, which both the database load and the cached snapshot pass through. No value in the other spelling exists there on DEMO today. If one appears (a synonym or keyword list typed in Studio), the same function fits there.
- **A decision that asks for `end_call` on a bot without the `endCall` opt-in** says goodbye and leaves the call open. The owner's decision, asked on 2026-12-15.
- **Two tests that fail once under load and pass on a rerun:** `tests/unit/test_speculative_reply.py::TestTheBrain::test_the_tracker_measures_the_speculative_request` (Codex's first run) and the files `tests/integration/test_post_call_memory.py` and `test_knowledge_service.py` (a row still `queued` or `processing`). None loads this step's code.

**Lessons for step texts** (mine):
- Before a step that changes the form of a text, list every source of that text and every stored list it is compared with. This step needed two unblocks and one review item for sources I had not listed (the eager frame, the batch transcriber, workflow labels).
- A rewrite in a processor after the source is too late for an observer of the source's push.
- Ask for the whole of `tests/unit` in "Run and report". A selection missed a test that patches the factory.

**For the owner, on DEMO after the next deploy** (none is ordered yet):
1. Call the Haier bot and say "phone rakh dijiye". The bot must say one short goodbye and end the call, every time.
2. Say "phone rakh dijiye", and during the goodbye say "wait, one more thing" and ask a question. The bot must stay and answer.
3. Call the Haier bot and say "do not call me again". After the call the conversation must show the do-not-call disposition.

### Step L19: report (Codex)

**DONE on handover `0d487c7e`.** Local branch `turn-ownership-audio-quality`, unstaged and uncommitted.

**Runtime and unit tests**

- In `voice_runtime/closing_lifecycle.py` and its call sites in `voice_runtime/brain.py`, the hang-up and do-not-call fast paths check for an outstanding start while a reply is audible or in preparation. At the final, `begin` reserves the close, records the request and cancels the displaced generation. Only the reply clear and goodbye wait for the caller's interruption to be forwarded or for 300 ms from the final. Only `caller_interruption` and `barge_in` are ignored during that wait. A superseding do-not-call keeps the outstanding deadline and uses its own final for elapsed time. Cancellation drops the continuation, which also checks the reservation before delivery. Shutdown keeps L17's records.
- Pipecat's `FrameProcessor._start_interruption` can cancel the data-frame handler during filler clear. While `begin` handles that accepted final, its frame temporarily has `interruptible=False`. A `finally` restores the original flag. In the test using Pipecat's processor queues, both start frames arrive during the blocked clear. The goodbye follows immediately when the clear returns. `closing_goodbye_waited` records elapsed ms and `start` or `bound` only when a continuation actually waited.
- `closing_lifecycle.cancelled` distinguishes a stopped goodbye (`None`), one still playing (played seconds) and one without audio (zero). `retain` is unchanged. On handover the synthetic final-first sequence lost its close, and a reaction after audio stop got a second goodbye. Both reproductions now get one goodbye.
- `tests/unit/test_closing_lifecycle.py` adds 17 cases covering both requests while audible and preparing, cancellation at the final, the slow clear, start first, no start with a 0 or 120 ms clear on the virtual clock, a later reopening, supersession, shutdown and the four playback/reaction outcomes. The four existing cases given the missing start frames were `test_duplicate_and_superseding_requests` there, `TestSegmentsHeldDuringBotAudio::test_hangup_during_bot_audio_is_still_immediate` and `TestHangup::test_hangup_cancels_in_flight_reply` in `tests/unit/test_brain_turn_taking.py`, and `TestHeldMultiword::test_hangup_phrase_during_bot_audio_is_still_immediate` in `tests/unit/test_held_segment_guard.py`.

**Assembly cases and recording**

`tests/golden/assembly/cases.py` and `tests/golden/assembly/assembly.jsonl` contain the updated `hangup_during_bot_audio` and the new `hangup_during_bot_audio_without_start`. I generated a temporary recording with `env/bin/python -m tests.golden.assembly.record --output <temporary-file>`, compared it by case with the handover bytes and replaced only these traces. All 199 other cases are byte-identical.

| Replay | Order in virtual ms |
| --- | --- |
| With start | Final and reservation at 10, user start at 11, caller interruption pushed at 12, then reply clear, `closing_goodbye_waited` (2 ms, `start`), one goodbye and its fence at 12. User stop at 13. |
| Without start | Final and reservation at 10, bound fires at 310, then reply clear, `closing_goodbye_waited` (300 ms, `bound`), one goodbye and its fence at 310. |

Both retain the held segment at 30, bot stop at 1,000, played receipt at 1,010, call control and single worker end at 1,760, and cleanup at 2,000. The added start supplies speech serial 1 and the held segment's onset at 11 ms. I excluded the inserted start sequence and wait, normalized the delivery time (including the notification and bot turn) and accounted for task and timer numbering. All 113 remaining input, call, event, timer and output rows matched in each comparison. The three dialog `hangup_during_*` recordings still match with their 800 ms filler clear.

**Checks**

Each file ran alone with `env/bin/python -m pytest <file> -q --tb=line --show-capture=no` on handover and on the candidate. The last column counts `Task was destroyed but it is pending` in combined stdout and stderr. All three messages in both turn-taking runs identify `ConversationBrain._silence_watch`. Unit paths are relative to `tests/unit/`.

| File | Passed before / after | Pending before / after |
| --- | ---: | ---: |
| `test_closing_lifecycle.py` | 92 / 109 | 0 / 0 |
| `test_brain_turn_taking.py` | 32 / 32 | 3 / 3 |
| `test_held_segment_guard.py` | 19 / 19 | 0 / 0 |
| `tests/golden/assembly/test_replay.py` | 200 / 201 | 0 / 0 |
| `test_brain_telephony_control.py` | 6 / 6 | 0 / 0 |
| `test_transcript_text.py` | 61 / 61 | 0 / 0 |
| `test_workflow_closing.py` | 19 / 19 | 0 / 0 |
| `test_workflow_closing_bounded.py` | 32 / 32 | 0 / 0 |
| `test_workflow_closing_pipeline.py` | 24 / 24 | 0 / 0 |

The ratchet counts `brain.py` at 11,659 of 11,772 lines, **113 free**. `process_frame` remains at 79 of 79 lines and the class at 267 of 267 methods. The ratchet baseline did not change.

| Local command | Result |
| --- | --- |
| `env/bin/python -m pytest -q --tb=short --show-capture=no` on the lifecycle file plus the other three amended nodes | 112 passed. |
| `env/bin/python -m pytest tests/unit tests/golden -q --tb=line --show-capture=no -m 'not timing'` | 12,174 passed, 4 skipped, 194 deselected. This includes the two core ratchet tests. |
| Same command with `-m timing` | 194 passed on the first run, 12,178 deselected. |
| `env -u TURN_POLICY env/bin/python -m tests.golden.<suite>.record --check` and `env TURN_POLICY=shadow env/bin/python -m tests.golden.<suite>.record --check` | All eight exited 0. Brain, assembly, reply and dialog matched byte-for-byte under legacy and shadow. |
| `env/bin/python -m pytest tests/integration -q --tb=line --show-capture=no` | 1,078 passed, 26 skipped, 11 failed. Ten failed node IDs match the saved L18 round 4 set. The baseline password-change test passed. The additional failure was `test_post_call_memory.py::TestProcessing::test_analysis_persists_structured_memory` at line 259, with `queued` instead of `completed`, the exact case and assertion recorded in L18 review round 1. |
| `env/bin/python -m pytest tests/integration/test_post_call_memory.py -q --tb=line --show-capture=no` | All 17 passed on the unchanged candidate, including that node. No previously unreported integration failure. |
| `git diff --check 0d487c7e` and `git diff --cached --exit-code` | Both clean. |

The non-timing total reconciles with the approved L18 run (12,154), the two tests added by `5f34347f` before handover, the 17 lifecycle cases and one assembly case. The prototype's unit-only figure describes a separate run. No other existing test, recording or runtime file changed. These are local frame and replay results. No live call was placed.

### Step L19: review, round 1 (Claude)

**CHANGES REQUESTED: tests only.** The runtime is right as it is, and the design matches the text. Keep `frame.interruptible = False` while `begin` handles the final: it is a good find, and its test catches its removal.

**Checked.**
- Full check on the candidate: the eight golden checks match. `tests/unit` and `tests/golden`: 12,174 passed. Timing: 194 passed. `tests/integration`: 1,078 passed and 11 failed, every one in the known list.
- My five scratch reproductions of the prototype pass on the candidate.
- 27 mutations on a scratch copy, run against `test_closing_lifecycle.py`, `test_brain_turn_taking.py`, `test_held_segment_guard.py`, `test_workflow_closing.py` and the assembly goldens: 22 caught, 5 survived.
  - One survivor is close to equivalent: the reservation check in `_wait_for_start`. `_finish_begin` checks again, and `cancelled` cancels the continuation. Leave it.
  - The other four need a test each, below.

**Add.**
1. **The superseding request keeps the first deadline.** Today the mutation "a superseding request gets a fresh deadline" passes. Test: a hang-up final at t, a do-not-call final at t+200 ms, no start. The goodbye comes at t+300 ms, not t+500 ms.
2. **A new caller start after the own start has passed and before the goodbye, then a reaction.** The goodbye was never heard, so it is said once. Today the mutation that drops `wait` from the `cut_seconds = 0.0` branch passes. Without that branch, the old reply's audio time decides, and the caller hears no goodbye at all.
3. **The interruption first or alone.** The `start_pushed` hook of the main path is never reached by a test: in every test `UserStartedSpeakingFrame` comes first, and the `InterruptionFrame` passes through the duplicate path. Test: a request final, then an `InterruptionFrame` before `UserStartedSpeakingFrame`; and a request final with only an `InterruptionFrame`. Check one goodbye, after that frame, and no `closing_cancelled`. Two mutations survive today: the main-path hook missing, and the hook placed before the push.

**Run and report.** `tests/unit/test_closing_lifecycle.py`, then the whole of `tests/unit` (both markers) and `tests/golden`. The runtime should not change; if it has to, say why.

### Step L19: report, round 2 (Codex)

**Round 2 tests DONE on handover `12e83a36`. Runtime BLOCKED by one new regression test.** Only `tests/unit/test_closing_lifecycle.py` and this plan changed this round. The three new tests produce four cases.

| Test | Result |
| --- | --- |
| `test_superseding_dnc_keeps_first_request_deadline` | Passed. With no start, hang-up at 0 ms and do-not-call at 200 ms, the virtual clock saw no goodbye at 299 ms and one do-not-call goodbye at 300 ms. The event reported 100 ms from the second final. At 500 ms there was still only one goodbye and one fence, token 2. |
| `test_new_start_before_goodbye_then_reaction_keeps_one_unheard_goodbye` | Passed. While filler clear was blocked, the original request's start passed and the old reply stopped. A new start cancelled delivery before any goodbye. The reaction retained the close, delivered one goodbye and ended the worker once after playback. |
| `test_interruption_releases_goodbye_only_after_push[alone]` | Passed. The push yields before forwarding the caller interruption. No clear or text overtook it, the wait ended by `start`, and one goodbye completed without cancellation. |
| `test_interruption_releases_goodbye_only_after_push[first]` | Failed. A final followed by `InterruptionFrame` and then `UserStartedSpeakingFrame` records `closing_cancelled` with reason `caller_interruption`. |

**Why the paired case needs a runtime change**

In the unstaged candidate, `voice_runtime/brain.py:2128–2129` forwards the interruption and signals `start_pushed`. This ends the wait in `voice_runtime/closing_lifecycle.py:53–54,121–130`. The following `UserStartedSpeakingFrame` reaches `_cancel_workflow_close` at `brain.py:1925` before the duplicate check at lines 1937–1941. The reservation is cleared at lines 6168–6176 and `closing_lifecycle.cancelled` cancels the continuation. Only then does the brain record `barge_in_duplicate_suppressed` at lines 1971–1975.

I reproduced this with the unchanged `call()` sink as well. Back-to-back frames produced zero goodbyes and zero fences. Allowing delivery to finish before sending the complementary frame produced one goodbye and one fence, but still cleared the reservation before its receipt. The runtime needs to distinguish this complementary frame from a genuinely new caller start before cancelling the close. The latter must still cancel, as the reaction case verifies. I left the regression active and the runtime unchanged.

**Mutation checks**

I ran the new cases against the four review mutations in separate Python test processes. All four caused assertion failures in cases that pass on the candidate. A fresh deadline failed at 300 ms (line 396), and ignoring the outstanding wait lost the retained goodbye (line 368). With the interruption alone, removing the main-path hook gave `bound` instead of `start` (line 204), and signalling before the push let the goodbye overtake the caller frame (line 189). No mutation was written to disk.

**Checks**

| Local command | Result |
| --- | --- |
| `env/bin/python -m pytest tests/unit/test_closing_lifecycle.py -q --tb=short --show-capture=no` | 112 passed, 1 failed at `test_interruption_releases_goodbye_only_after_push[first]`. Zero pending-task warnings. |
| `env/bin/python -m pytest tests/unit tests/golden -q --tb=line --show-capture=no -m 'not timing'` | 12,177 passed, 4 skipped, 194 deselected. The same new case was the only failure. The golden and ratchet checks passed. |
| Same command with `-m timing` | 194 passed on the first run, 12,182 deselected. |

Removing just the three new functions from an in-memory copy reproduced the round 1 test file byte for byte. The diff of `voice_runtime/`, `tests/golden/` and the two other previously modified unit files has the same SHA-256 as before this round. No staging or commit.

### Step L19: unblock, round 2 (Claude)

The finding is right, and it is a real defect. Pipecat can send the start as `InterruptionFrame` first and `UserStartedSpeakingFrame` second. The interruption ends the wait, and the second frame, the complementary twin of the same physical start, then cancels the close. It does so because the first line of `_on_user_started_speaking` cancels before the twin is recognised.

**Runtime change (the only one).** In `_on_user_started_speaking`, decide `duplicate_start` first, exactly as the function defines it today (same window, same frame-kind rule). Then call `_cancel_workflow_close("caller_interruption")` only for a start that is not a duplicate.
- **Why this rule is right in general:** a duplicate is the same physical start as the frame before it, and that frame already had its chance to cancel.
- **Nothing else moves:** the bookkeeping and pushes of both paths stay as they are, and so does the `start_pushed` hook.

**Check in the report:**
- `test_interruption_releases_goodbye_only_after_push[first]` passes.
- The reaction case still shows that a genuinely new start cancels.
- No existing test changes. If one does, name it, and say whether it pinned a twin cancelling a close.

Then run the whole of `tests/unit` (both markers), `tests/golden` with the eight `--check` runs, and `tests/integration` against the known list. Append "### Step L19: report, round 3 (Codex)" and set the row to DONE.

### Step L19: report, round 3 (Codex)

**DONE on handover `6c7548a0`. Six assembly cases still expect the old method call.**

**Runtime**

The only runtime difference from the round 2 candidate is the move of `self._cancel_workflow_close("caller_interruption")` to the existing non-duplicate branch of `voice_runtime/brain.py::_on_user_started_speaking`. The duplicate window, frame-kind check, bookkeeping, pushes and both `start_pushed` hooks are unchanged. I compared the file against the pre-round copy and verified the move byte for byte. No test, recording or other runtime file changed this round.

**Behavior**

Both `test_interruption_releases_goodbye_only_after_push[first]` and `[alone]` pass. Each forwards the interruption before the goodbye and ends the worker once without `closing_cancelled`. In `test_new_start_before_goodbye_then_reaction_keeps_one_unheard_goodbye`, a genuinely new start still records `closing_cancelled` for `caller_interruption`. The reaction retains the request and one previously unheard goodbye plays. The superseding do-not-call deadline test also passes.

**Assembly differences**

`tests/golden/assembly/harness.py::method_calls` records every brain method entry, including calls that return without effect. In each affected `tests/golden/assembly/test_replay.py::test_assembly_replay` case, the saved trace includes a single extra `_cancel_workflow_close` call on the second frame of the same start. The table uses the recording's zero-based observation index and virtual clock.

| Case | Duplicate frame | Observation | Time (ms) |
| --- | --- | ---: | ---: |
| `actual_barge_in_after_reply` | `UserStartedSpeakingFrame` | 91 | 76 |
| `same_start_start_first` | `InterruptionFrame` | 35 | 10 |
| `same_start_interrupt_first` | `UserStartedSpeakingFrame` | 34 | 10 |
| `hangup_during_bot_audio` | `InterruptionFrame` | 73 | 12 |
| `complementary_starts_within` | `InterruptionFrame` | 24 | 900 |
| `barge_in_then_resume_unheard_words` | `UserStartedSpeakingFrame` | 51 | 10 |

**None required a duplicate to cancel a close.** Neither the saved nor the replayed traces report a cancellation in these cases. Only `hangup_during_bot_audio` records a close beginning. Its goodbye follows the interruption at 12 ms and the single worker end remains at 1,760 ms. All events, frames, timing and final state match. The other 195 of 201 assembly cases are byte-identical.

For a separate read-only diagnosis under both selectors, I compared the full byte stream from `tests.golden.assembly.record.lines()` with the saved recording minus just the six identified rows in memory. Both replays matched that projection exactly. The saved file is 1,009,188 bytes, and each replay is 1,008,953 bytes (235 fewer). The on-disk file stayed unchanged. The normal `--check` comparisons against it still fail for assembly.

**Checks**

| Local command | Result |
| --- | --- |
| `env/bin/python -m pytest tests/unit/test_closing_lifecycle.py -v --tb=line --show-capture=no` | 113 passed. No pending-task warning. |
| `env/bin/python -m pytest tests/unit tests/golden -q --tb=line --show-capture=no -m 'not timing'` | 12,172 passed, 4 skipped, 194 deselected. The six assembly cases above were the only failures. No unit failure. |
| Same command with `-m timing` | 194 passed on the first attempt, 12,182 deselected. |
| `env -u TURN_POLICY env/bin/python -m tests.golden.<suite>.record --check` and `env TURN_POLICY=shadow env/bin/python -m tests.golden.<suite>.record --check` | Six of eight passed. Brain, reply and dialog matched under both selectors. Assembly exited 1 under both, as detailed above. |
| `env/bin/python -m pytest tests/integration -q --tb=line --show-capture=no` | 1,079 passed, 26 skipped, 10 failed. All ten node IDs are on the branch-base list and exactly match the L18 round 4 failure set. The intermittent password-change test and the L19 round 1 post-call memory failure both passed. No new integration failure. |

The core ratchet passed with `brain.py` at 11,659 of 11,772 lines (113 free), 267 methods and 79 lines in `process_frame`. `git diff --check HEAD` and `git diff --cached --exit-code` passed. Nothing was staged or committed.

### Step L19: review note, round 3 (Claude)

The six assembly differences are expected: the twin no longer enters `_cancel_workflow_close`. The analysis shows each differs by exactly that one method-call row, and nothing else moves.
- Re-record `tests/golden/assembly/assembly.jsonl` with the assembly recorder.
- Show that the diff against the round 2 file removes those six rows and changes nothing else.
- Run the eight `--check` runs and `tests/golden` with pytest.
- Append "### Step L19: report, round 4 (Codex)" and set the row to DONE.

### Step L19: report, round 4 (Codex)

**DONE on handover `8aa23fc8`.** I re-recorded `tests/golden/assembly/assembly.jsonl` with `env -u TURN_POLICY env/bin/python -m tests.golden.assembly.record`. Only this recording and the plan changed this round.

**Diff against round 2**

I saved the unstaged round 2 recording before running the recorder. It had remained unchanged through round 3. `git diff --no-index --numstat` between that copy and the new file returned **0 additions and 6 deletions**. Each deleted row was `[time_ms,"call","_cancel_workflow_close"]` immediately after the duplicate frame entered `_on_user_started_speaking`.

| Case | Round 2 line (one-based) | Observation (zero-based) | Time (ms) |
| --- | ---: | ---: | ---: |
| `actual_barge_in_after_reply` | 959 | 91 | 76 |
| `same_start_start_first` | 1,474 | 35 | 10 |
| `same_start_interrupt_first` | 1,618 | 34 | 10 |
| `hangup_during_bot_audio` | 2,176 | 73 | 12 |
| `complementary_starts_within` | 13,621 | 24 | 900 |
| `barge_in_then_resume_unheard_words` | 15,209 | 51 | 10 |

I verified the case, observation, timestamp and method name for every deletion. Removing exactly these six lines from the saved bytes in memory reproduced the entire new 201-case recording byte for byte. The other 195 cases and all remaining rows in these six cases are unchanged.

| Recording | Lines | Bytes | SHA-256 |
| --- | ---: | ---: | --- |
| Round 2 | 18,086 | 1,009,188 | `98eadbeede2bac77a9e8dcf2cfc1d17fa26d629b1eec881887ab90161c7c1d65` |
| Round 4 | 18,080 | 1,008,953 | `a0c8be9fe4f46c6341925a0ef563883f96304895896ff05a26be6c9c6b3e2957` |

**Checks**

- `env -u TURN_POLICY env/bin/python -m tests.golden.<suite>.record --check` and `env TURN_POLICY=shadow env/bin/python -m tests.golden.<suite>.record --check` matched for brain, assembly, reply and dialog. All eight exited 0.
- `env/bin/python -m pytest tests/golden -q --tb=line --show-capture=no` passed all 2,686 tests. The only warning was the existing Pipecat deprecation of `AudioContextTTSService`.
- `git diff --check HEAD` and `git diff --cached --exit-code` passed. The remaining unstaged diffs match their pre-round SHA-256. No staging or commit.

### Step L19: review, round 2 (Claude)

**APPROVED.** Commit `c471122b`.

**Checked on the round 4 candidate:**
- The eight golden checks match. The assembly diff removes only the twin's `_cancel_workflow_close` rows, besides the rewritten `hangup_during_bot_audio` and its new variant.
- `tests/unit` and `tests/golden`: 12,178 passed. Timing: 194 passed.
- `tests/integration`: 1,076 passed and 13 failed. Three are outside the known list: `test_chunk_review.py::test_reindex_and_retry`, `test_chunk_review.py::test_zero_chunk_document`, and the post-call memory test seen before. All 35 tests of those two files pass alone. The run took 19 minutes instead of 10 because my mutations ran at the same time, and those files do not load the closing code.
- Targeted mutations: 8 of 8 caught. They cover the four survivors of round 1, the twin cancelling again, no start cancelling at all, no wait, and the old cut rule.
- My five scratch reproductions pass.

**For the owner, on DEMO after a deploy** (none is ordered):
1. Call the Haier bot and, while it is reading its long message, say "phone rakh dijiye". The goodbye must follow within about a second, and only once.
2. Say "phone rakh dijiye" after the bot's question, then "ok bye" right as the goodbye ends. The goodbye must not be repeated.

### Step L20: report (Codex)

**BLOCKED at handover `7a22d0ac`.** The condition and auxiliary exclusions in item 2 cannot hold for all of the requested forms if item 1 keeps the second Hindi pattern and the rest of the pack unchanged. The description of the existing guards also differs from the code.

I ran a read-only `env/bin/python` probe with synthetic phrases, checking individual registered patterns with `re.search`, then `detect_do_not_call` and `TurnRouter.decide` with an active sample workflow. Every example below returned `True` and routed to `call_control / do_not_call` with reason `dnc_phrase`.

| Synthetic input | Independent match that remains after replacing the first Hindi pattern |
| --- | --- |
| “Agar ve phir se phone nahi karein to main daftar jaunga.” | `shared/orchestration/lang/hi.py:69`, `_DNC_EXTRA[0]`, matches “phone nahi karein” before “to”. The Devanagari equivalent also matched. This pattern ends with `_DNC_NOT_AUX`. Only the weak object-first pattern at line 83 also checks `_DNC_NOT_CONDITION`. |
| “Unko dobara call mat karna tha.” | `shared/orchestration/lang/hi.py:400`, the second `dnc_patterns` entry, matches “call mat karna” before “tha” without an auxiliary guard. |
| “Please take me off the weekend roster.” | `shared/orchestration/lang/en.py:134` matches “take me off” alone, contradicting the stated requirement for a contact word in every English pattern. |

`shared/orchestration/router.py:150–152,170–181` accepts any matching strong pattern. Guarding the two proposed replacements cannot veto a separate match. The step needs to clarify whether to extend the guards to the preserved Hindi patterns or narrow the exclusions. The English finding is separate.

Following the stop rule, I changed only the board and this report. No application, test or golden file changed. The requested suites and eight recorder checks were not run. Nothing was staged or committed.

### Step L20: unblock (Claude)

All three findings are right, and they belong to the same category. My text missed them: I checked the old pattern, not every pattern that can accept the same words. The step covers them. Everything else in the text stands.

1. **`_DNC_EXTRA` first pattern** (object, then prohibition). Add `_DNC_NOT_CONDITION` after `_DNC_NOT_AUX`, as the weak object-first pattern already has it. A prohibition that is the condition of another clause ("…phone nahi karein to…") is not a request.
2. **The second `dnc_patterns` entry.** First check whether `_DNC_EXTRA` accepts every request form it accepts. Use your made-up requests and these forms:
   - object + mat + an imperative ("कॉल मत करो", "phone mat karna");
   - mat + an imperative + object ("मत करना कॉल").
   If it does, remove the entry, and say so in the report with the list you checked. If it does not, keep it, with `(?!{_W})`, `_DNC_NOT_AUX` and `_DNC_NOT_CONDITION` after the verb, and with the verb limited to `_DNC_DO`, not `kar\w*`.
3. **English `take me off`.** It counts only with a list or a calling object ("take me off your list", "take me off the calling list"), or as the whole request with at most a "please". Check the other English alternatives the same way: each needs a contact word, a list, or the whole utterance. Report what you find.
4. **Tests.** Add your three probe sentences, and one more of each kind with your own words, to `tests/unit/test_do_not_call_statements.py`, as not requests. Add the request forms above as requests.

Run and report as the step text says. Also list, for every pattern you changed or removed, one sentence it still accepts.

### Step L20: report, round 2 (Codex)

**DONE on handover `3b59769e`.** A synthetic payment refusal with “never” reached the active workflow through the brain. It produced no `call_control`, close intent, disposition or worker end. A request to stop calling bypassed the workflow, recorded `do_not_call`, queued the acknowledgement and ended the worker after the simulated playback receipt and grace period.

**Files by logical change**

- `shared/orchestration/lang/hi.py` splits the adverb rule into requests with and without a call object. The extra “nahi karna” form requires that object. Both rules guard the verb boundary, auxiliaries and conditions. `_DNC_EXTRA[0]` now checks for a condition too. The retained `mat` rule uses `_DNC_DO` and all three guards. With the object after the verb it uses the same compound exclusion as `_DNC_EXTRA[1]`.
- `shared/orchestration/lang/en.py` limits “take me off” and “unsubscribe” to explicit targets or standalone requests. The audit found that the old bare “unsubscribe” also matched “I cannot find the unsubscribe button.” The other alternatives already require call/calling/calls, phone, ring, contact or removal of my/this number. A standalone request can include one “please” before or after it.
- `tests/unit/test_do_not_call_statements.py` is new. It covers both language packs, the three original probes plus further examples, and the two in-memory brain paths above. The brain tests use the existing workflow stub and playback helper. All examples are synthetic. This plan contains the board update and report.

**Why the old second Hindi rule stays**

Before editing, I used `env/bin/python` with `re.search(..., re.I)` to compare the second `dnc_patterns` entry alone with the union of `dnc_patterns_extra`. These are all 22 inputs.

| Matches at handover | Synthetic inputs |
| --- | --- |
| Both (14) | `कॉल मत करो`, `phone mat karna`, `मत करना कॉल`, `फोन मत करना`, `मत करो फोन`, `call mat karo`, `mat karo call`, `mat karna phone`, `call mat kariye`, `फोन मत करिए`, `phone mat karein`, `कॉल मत करें`, `call mat karna`, `mujhe phone mat kariyega` |
| Old second only (4) | `phone mat kar`, `फोन मत कर`, `callमत करना`, `फोनमत करो` |
| Extra only (4) | `call mat kijiye`, `mat kijiye phone`, `फ़ोन मत करो` (U+095E), `फ़ोन मत करो` (U+092B U+093C) |

The separate rule still catches the two cases where the object and `mat` arrive without a space. The required `_DNC_DO` vocabulary omits bare `kar` and `कर`. I verified that the two bare forms above now return false and that `phone mat karna` still returns true.

**Accepted examples checked against each changed pattern**

I checked each expression directly with `re.search` and checked the same examples through `detect_do_not_call`. Indices below are zero-based in the new packs.

| Pattern | Still accepted |
| --- | --- |
| Hindi `dnc_patterns[0]` | `aage se phone nahi karna` |
| Hindi `dnc_patterns[1]` | `phir mat karna` and the newly covered `दोबारा मत कीजिए।` |
| Hindi `dnc_patterns[2]` (old second) | `callमत करना`, `मत करना कॉल` |
| Hindi `_DNC_EXTRA[0]` | `कॉल ही मत करो` |
| English `dnc_patterns[0]` | `Never call me.`, `Remove this number.`, `Please unsubscribe my number.`, `Stop these calls.` |
| English `dnc_patterns[1]` | `Please take me off your list.`, `Unsubscribe me from the calling list.` |
| English `dnc_patterns[2]` | `Take me off, please!`, `Please unsubscribe me.` |

**Checks**

The initial 85 cases in the new file produced 40 failures and 45 passes at handover, including failures on both brain paths. After I added seven examples, the first candidate passed 88 of 92. It missed the nukta spelling of “fir”, “take me off of your list”, “unsubscribe my number” and “unsubscribe me from your marketing calls”. The final results follow. Pytest commands use `env/bin/python -m pytest`. The selection in the second row was

```bash
env/bin/python -m pytest $(grep -rlE --include="test_*.py" "do_not_call|detect_do_not_call|dnc" tests/unit | sort) tests/unit/test_core_ratchet.py tests/unit/test_core_purity.py -q --tb=line --show-capture=no
```

| Command or selection | Result |
| --- | --- |
| `tests/unit/test_do_not_call_statements.py -q --tb=short --show-capture=no` | 92 passed. |
| DNC selection plus core ratchet and purity | 1,117 passed. The 17 grep matches included the new file, `test_answer_word_categories.py` and `test_platform_commands.py`. |
| `tests/golden -q --tb=line --show-capture=no` | 2,686 passed. |
| `tests/unit tests/golden -q --tb=line --show-capture=no -m 'not timing'` | 12,270 passed, 4 skipped, 194 deselected. |
| Same command with `-m timing` | 194 passed on the first run, 12,274 deselected. |

I ran `env -u TURN_POLICY env/bin/python -m tests.golden.<suite>.record --check` and `env TURN_POLICY=shadow env/bin/python -m tests.golden.<suite>.record --check` for each of `brain`, `assembly`, `reply` and `dialog`. All eight exited 0. Each policy checked 300 understanding, 15 reask, 11 opening, 201 assembly, 134 reply and 232 dialog cases.

The §11 search for `read_text(` and `getsource(` found no additional source-reading tests for the changed files. `git diff --check HEAD` passed. Existing tests, golden recordings, the router and `voice_runtime/` are unchanged. I used no live call data and did not repeat the DEMO measurements. Nothing was staged or committed.

### Step L20: review, round 1 (Claude)

**CHANGES REQUESTED: one small change.** Everything else is right.

**Checked.**
- **DEMO, read-only:** both packs were loaded in memory on the box and compared over every caller turn since 2026-11-15 (8,339). Today 13 are accepted, the candidate 10. The three it drops are the three wrong ones (the two Jio refusals and the Wordline "we don't want to call again"); it adds none.
- **Mutations:** 9 on a scratch copy against the new test file and the two category files, 9 caught. They cover each new guard, the old first pattern restored, and the two English rules.

**Change.** The report's limitation is a real loss: an informal "phone mat kar" is a request to stop calling, and today it is accepted. After "mat" the bare imperative cannot be a first-person statement.
- In `_DNC_MAT_DO` only, accept bare `kar` / `कर` as well, with the same guards (`(?!{_W})`, `_DNC_NOT_AUX`, `_DNC_NOT_CONDITION`).
- **Tests:** "phone mat kar", "मुझे कॉल मत कर" and "दोबारा फोन मत कर" are requests. "phone mat kar diya tha" and "call mat kar to…" are not.

**Run and report.** The new test file, `tests/golden` with the eight `--check` runs, and the whole of `tests/unit` (both markers). Append "### Step L20: report, round 3 (Codex)" and set the row to DONE.

### Step L20: report, round 3 (Codex)

**DONE on handover `a56640ef`.** The informal request `phone mat kar` and both requested Devanagari examples now trigger do-not-call. The past statement `phone mat kar diya tha` and the conditional `call mat kar to…` do not.

**One logical change**

- `shared/orchestration/lang/hi.py` accepts bare `kar` / `कर` after `mat` only in `_DNC_MAT_DO`. The word boundary, `_DNC_NOT_AUX` and `_DNC_NOT_CONDITION` apply to every alternative. The bare alternative excludes a following `diya` / `दिया` because the auxiliary guard sees only the next word and cannot see `tha` through `diya`.
- `tests/unit/test_do_not_call_statements.py` adds the five specified cases. On the round 2 candidate all three new requests failed (94 passed). Adding the bare forms with just the three existing guards left one failure (96 passed), the past statement above. The local exclusion fixed that failure.
- This plan records the result and board status. A comparison with the working tree at handover confirmed that the English pack and the rest of the Hindi pack stayed unchanged this round.

**Checks**

| Command | Result |
| --- | --- |
| `env/bin/python -m pytest tests/unit/test_do_not_call_statements.py -q --tb=short --show-capture=no` | 97 passed. |
| `env/bin/python -m pytest tests/golden -q --tb=line --show-capture=no` | 2,686 passed. |
| `env/bin/python -m pytest tests/unit tests/golden -q --tb=line --show-capture=no -m 'not timing'` | 12,275 passed, 4 skipped, 194 deselected. |
| Same command with `-m timing` | 194 passed on the first run, 12,279 deselected. |

For each of `brain`, `assembly`, `reply` and `dialog`, I ran `env -u TURN_POLICY env/bin/python -m tests.golden.<suite>.record --check` and `env TURN_POLICY=shadow env/bin/python -m tests.golden.<suite>.record --check`. All eight passed. The §11 source-reader search found no additional tests. `git diff --check HEAD` passed. No existing test or golden recording changed. Nothing was staged or committed.

### Step L20: review, round 2 (Claude)

**APPROVED.** Commit `0e043421`.

**Checked:**
- The eight golden checks match. `tests/unit` and `tests/golden`: 12,275 passed. Timing: 194 passed.
- `tests/integration`: 1,077 passed and 12 failed. The one outside the known list is in `test_post_call_memory.py`, the file that already failed alone in the L18 and L19 reviews; the whole file passes when run alone.
- **DEMO history, read-only, with the round 3 packs loaded in memory:** today 13 accepted, now 10. The same three wrong ones are dropped, and none is added.
- The bare imperative after "mat" is a request again. A statement with "diya tha" and a condition with "to" are not.
- 9 of 9 mutations of the round 2 patterns were caught. Round 3 only adds the bare imperative after "mat", and its tests.

**For the owner, on DEMO after a deploy** (none is ordered): on the Jio bot, refuse to pay with "kabhi nahi karunga". The bot must not say the number goes on the do-not-call list, and the conversation must not show the do-not-call disposition. "Mujhe dobara call mat karna" must still end the call as do-not-call.

