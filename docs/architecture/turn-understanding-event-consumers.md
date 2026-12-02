# Turn-understanding recorder event: consumer audit

Step 6, item 1 of [the brain refactor plan](brain-refactor-steps.md). Audited on
2026-12-02 after item 0 (`73bb692d`), before adding the event or changing runtime
code. Source line numbers below identify that audit baseline.

**Gate result:** no reader in `backend/`, `shared/`, `voice_runtime/` or `src/`
would count, display or bill a recorder event whose kind is `turn_understanding`.
The recorder retains unknown kinds in its raw Mongo transcript document. That
storage is intentional; it does not expose those events in a conversation API,
summary, export, page or bill.

## Event streams and audit scope

`SessionRecorder.events` is a list of dictionaries with `kind` and `at` fields.
`SessionRecorder.add_event` appends synchronously; it does not broadcast over the
browser WebSocket or create a billable usage row. Finalization stores the list in
Mongo `conversation_transcripts.events`. The flush methods additionally write
selected events to Mongo `voice_events` with their payload under `data`.

SQL `UsageEvent` rows are a separate stream, created from provider usage counters
and elapsed call duration. SQL audit logs, monitoring history, provider streaming
events and browser lifecycle messages are also separate streams. Their generic
event counters are not counters of `SessionRecorder.events`.

The audit searched recorder references, `.events` access, dictionary event-list
access, event-kind predicates, both Mongo collection names, all Mongo accessors,
and the callers of the resulting readers. The tables include direct readers,
internal forwarding functions and the display/billing boundaries reached through
them. This was a source-only audit: no services, database queries or production
access were used.

## Runtime storage and finalization

Source: [voice_runtime/recording.py](../../voice_runtime/recording.py).

| Function and baseline line | What it reads or writes | Unknown-kind behavior; effect of `turn_understanding` |
| --- | --- | --- |
| `SessionRecorder.add_event`, 272 | Appends `{kind, at, **data}` to `self.events`. | Accepts any kind. Adds one diagnostic entry; does not increment usage, create a transcript turn, broadcast, display or bill. |
| `SessionRecorder.flush_event`, 279; `flush_event_soon`, 284; `_persist_event`, 304 | Append and/or persist an event in Mongo `voice_events`. | Preserve any supplied kind without interpreting it. These are persistence paths, not display or billing readers; Step 6 uses `add_event`. |
| `SessionRecorder.finalize`, 317 | Builds the transcript payload; `events: self.events` at 349; writes it at 370. | Stores the complete list, including unknown kinds. No event-length count, per-event billing or raw-event response is produced. It forwards the recorder to post-call enqueue at 432, audited below. |
| `SessionRecorder._write_control_plane_row`, 438 | Computes escalation with `any(e.get("kind") == "handoff" ...)` at 450. | Every other kind is ignored. The new kind cannot change containment, escalation or the call rollup. |
| `SessionRecorder._record_usage_events`, 497 | Reads `self.usage` at 524, user turns for STT fallback at 563, `self.tts_usage` at 592, and duration for telephony at 608 onward. | Does not read the recorder event list. A new recorder kind creates no usage row and changes no charge. |

The remaining runtime references to Mongo `voice_events` are producers, including
the FreeSWITCH writer; provider `.events` queues contain TTS streaming messages,
not recorder events. There is no additional runtime recorder-event interpreter.

## Summaries and post-call analysis

| File, function and baseline line | Read/forward path | Unknown-kind behavior; effect of `turn_understanding` |
| --- | --- | --- |
| [shared/post_call/processor.py](../../shared/post_call/processor.py), `_workflow_position`, 67 | Scans recorder events in reverse for `orchestration_turn` at 71. | Skips every other kind; new entries cannot replace the last workflow stage. |
| Same file, `enqueue_post_call`, 99 | Checks for `handoff` at 124 and calls `_workflow_position` at 125. | Ignores the new kind for escalation/workflow state. Eligibility is based on `recorder.turns` at 107, not event count. |
| Same file, `_load_transcript_doc`, 258 | Loads the Mongo transcript document at 262. | Retains unknown events internally; neither counts nor returns them to clients. |
| Same file, `process_memory_row`, 404 | Copies `doc.events` at 431 and passes the list to `analyze_call` at 442–446. | Forwards unknown kinds to the allow-list below; no generic interpretation or event-count billing. |
| [shared/post_call/analyzer.py](../../shared/post_call/analyzer.py), `analyze_call`, 348 | Calls `_fact_events_block(events)` at 364 to construct analyst facts. | Only the filtered facts enter the model request. Unknown diagnostic events never enter the prompt. |
| Same file, `_fact_events_block`, 187 | Checks `_FACT_EVENT_KINDS` at 191 before appending a fact or applying the limit. | `continue` at 192 skips unknown kinds before the maximum-12 check at 198. New events neither become facts nor displace existing facts. |

The analyzer's exact allow-list at lines 54–57 is `tool_executed`,
`payment_verification`, `call_control`, `handoff`, `intent_classified`,
`orchestration_decision`, and `language_detected`. `turn_understanding` is absent.
Consequently, adding the diagnostic event changes neither the analysis prompt
nor its token usage. Evidence extraction reads turns, not the recorder event
list. Summary persistence and next-best-action logic operate on the filtered
analysis and final state.

## Transcript APIs, exports and passive monitoring

| File, function and baseline line | Read/forward path | Unknown-kind behavior; effect of `turn_understanding` |
| --- | --- | --- |
| [backend/core/transcripts.py](../../backend/core/transcripts.py), `find_transcript_doc`, 34 | Resolves and returns a transcript document to internal callers. | Preserves unknown events internally; callers project the fields they need. No raw document API is exposed. |
| Same file, `ui_turns`, 169 | Converts only `raw` turns, then forwards events to `_add_playback_timing` at 182. | An event cannot become an extra turn. Unknown kinds have no effect through the timing helper. |
| Same file, `_add_playback_timing`, 120 | Uses `bot_audio_end` at 134; otherwise continues unless `kind == "turn_timing"` at 138. | Unknown kinds contribute neither bot-end timestamps nor user playback timing. |
| [backend/routers/conversations.py](../../backend/routers/conversations.py), `get_conversation`, 189 | Calls `ui_turns(doc.turns, doc.events)` at 203. | Raw events stop at the conversion boundary; only the resulting turns, summary, recording metadata and costs enter the response. |
| Same file, `get_conversation_recording`, 317 | Loads the transcript document at 330 and reads only `recording` at 331. | Ignores all event kinds; serves the referenced audio file. |
| [backend/routers/exports.py](../../backend/routers/exports.py), `export_conversation_transcript`, 327 | Calls `ui_turns` at 358, then the export/document builders. | Unknown kinds cannot produce rows. Export row counts use document turns at 376 or converted turn rows at 379. |
| [backend/core/ai_health.py](../../backend/core/ai_health.py), `_read_events`, 45 | Mongo query has `kind: "turn_timing"` at 48, with a bounded projection and limit. | The query excludes the new kind before sampling or counting. |
| Same file, `probe_ai_latency`, 62 | Reads only `_read_events` results, extracts measured spans and reports `eventsRead` at 95. | Unknown kinds are absent from its source; the new event cannot consume the sample limit or alter displayed latency counts. |
| [backend/scripts/backfill_conversation_call_ids.py](../../backend/scripts/backfill_conversation_call_ids.py), `_call_id_map`, 23 | Mongo query has `kind: "call_started"` at 29. | The query excludes the new kind. It cannot alter a call-ID mapping. |
| [backend/scripts/backfill_conversation_costs.py](../../backend/scripts/backfill_conversation_costs.py), `_session_id_map`, 36 | Projects only `control_plane_id` and `session_id` at 42–44. | Event lists are not loaded or interpreted; the new kind cannot alter a session mapping or cost. |

The final projection boundaries are explicit:

- [backend/serializers.py](../../backend/serializers.py), `serialize_conversation`
  (677), has no raw-event response field; `transcript` at 746 is the converted
  turn list. `serialize_conversation_memory` (790) reads derived summary data.
- [backend/reports/operational.py](../../backend/reports/operational.py),
  `build_transcript_export` (350), builds rows from converted turns only.
  [backend/reports/conversation_document.py](../../backend/reports/conversation_document.py),
  `build_conversation_document` (214), likewise builds document turns at 255–267.
  Their CSV/XLSX/PDF/text renderers never receive recorder events.
- [backend/core/service_health.py](../../backend/core/service_health.py),
  `probe_services` (297), receives the already filtered `probe_ai_latency` cards
  at 304. It does not load or display raw recorder events.

## Billing, usage and analytics boundaries

| File, function and baseline line | Source used | Unknown recorder kinds |
| --- | --- | --- |
| [shared/billing/metering.py](../../shared/billing/metering.py), `record_usage_event`, 36; `rollup_call`, 204 | Creates SQL `UsageEvent` at 122 from explicit usage arguments; rolls up one finalized call. | Recorder events are not inputs. A diagnostic event cannot become a request or call. |
| [shared/billing/conversation_cost.py](../../shared/billing/conversation_cost.py), `conversation_cost`, 224 | Selects SQL `UsageEvent` at 240; counts those rows at 245 and sums stored costs at 261. | Generic counting applies only to SQL usage rows. Mongo recorder events cannot affect it. |
| [backend/routers/conversations.py](../../backend/routers/conversations.py), `_character_usage`, 227; `_cost_breakdown`, 291; `_ai_summary`, 257 | Selects SQL usage characters at 239, invokes `conversation_cost` at 304, or selects `ConversationMemory` at 265. | No raw-event input. Character totals, costs and summaries exclude the new kind. |
| [backend/routers/usage.py](../../backend/routers/usage.py), `session_usage`, 213; summary/breakdown queries in the same file | Selects SQL `UsageEvent` at 225; exposes those usage rows under `events` at 255. | The similarly named API field is unrelated to recorder events; new recorder kinds cannot appear or be billed. |
| [backend/routers/analytics.py](../../backend/routers/analytics.py), `_daily_usage`, 46; `tenant_analytics`, 129; other analytics endpoints | Uses SQL `UsageRecord` rollups at 49, `ConversationSession` at 167, and `UsageEvent` characters at 183. | No Mongo event-list reader. New diagnostic events change no call, containment, character, cost or intent counts. |
| [backend/scripts/backfill_conversation_costs.py](../../backend/scripts/backfill_conversation_costs.py), `run`, 53 | Uses the projected session mapping and `conversation_cost` at 81. | Reconstructs costs from SQL usage rows; unknown recorder kinds cannot change a backfill result. |

## Web UI boundaries

No recorder-event type or field exists in the conversation UI contract.
The browser receives projected transcripts, summaries, audio descriptors,
monitoring cards and costs, not the stored Mongo event list.

| File, function/component and baseline line | Browser input | Unknown recorder kinds |
| --- | --- | --- |
| [src/types/domain.ts](../../src/types/domain.ts), `Conversation`, 1800; `ConversationCost`, 1920 | `transcript`, `summary`, `recording`, `cost`, `characterUsage`; cost `eventCount` is the SQL usage-row count. | No raw recorder-event field to render or count. |
| [src/services/api.ts](../../src/services/api.ts), `listConversations`, 644; `getConversation`, 657 | Conversation endpoint projections. | Does not request or extract recorder events. |
| [src/pages/tenant/Conversations.tsx](../../src/pages/tenant/Conversations.tsx), `Conversations`, 74; `ConversationDrawer`, 314 | Relational list metadata; detail transcript at 337, recording at 338, cost at 339. | Only transcript entries are rendered at 514. No generic recorder-event list or count. |
| Same file, `CharacterUsageRow`, 608; `AiSummarySection`, 638; `CostBreakdown`, 804; `RecordingRow`, 897 | Projected counters, summary, cost lines and audio descriptor. | None accepts a recorder event. Cost lines come from SQL usage; summary facts already passed the analyzer allow-list. |
| [src/services/recordingTimeline.ts](../../src/services/recordingTimeline.ts), `recordingMarkerOffset`, 4; `recordingOffset`, 16 | Projected `TraceStep` timestamps and audio metadata. | Does not read event kinds; the backend filters timing evidence before these functions run. |
| [src/services/exportDownload.ts](../../src/services/exportDownload.ts), `downloadConversationTranscript`, 69 | Downloads server-generated CSV/XLSX/PDF/text files. | Does not load the Mongo document or events; server export projection applies. |
| [src/pages/tenant/Analytics.tsx](../../src/pages/tenant/Analytics.tsx), `Analytics`, 29; [src/pages/admin/Usage.tsx](../../src/pages/admin/Usage.tsx), `UsageReport`, 9 | Backend analytics and SQL usage summaries. | No recorder-event input; displayed event/pricing counts concern SQL usage only. |
| [src/pages/admin/Monitoring.tsx](../../src/pages/admin/Monitoring.tsx), `Monitoring`, 137; `RecordedHistory`, 104; `AlertDetails`, 55 | Health cards and persisted monitoring/alert history. | These are separate monitoring records. AI event-sample counts already exclude unknown kinds in the backend query. |
| [src/services/voiceClient.ts](../../src/services/voiceClient.ts), `VoiceClient.handleMessage`, 351; [src/pages/tenant/studio/TestingTab.tsx](../../src/pages/tenant/studio/TestingTab.tsx), `TestingTab`, 54 | Live WebSocket messages using `type`, including lifecycle `{type: "event", name: ...}` at 392. | Recorder `add_event` does not emit this protocol. The callback at TestingTab 169 handles specific lifecycle names and ignores others; no recorder event is rendered. |

Browser audit/security event pages read SQL audit APIs, and TTS provider event
queues carry provider messages. Their use of the word “event” does not create a
path from recorder diagnostics to display or billing. Adding `turn_understanding`
through the existing recorder port therefore passes the Step 6 consumer gate.
