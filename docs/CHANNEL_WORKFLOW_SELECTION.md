# Channel-wise workflow selection (future platform enhancement)

Status: **proposal, not implemented** (2026-12-16). Raised by the Haier WhatsApp work
(`haier/whatsapp/REQUIREMENTS.md`), where an inbound WhatsApp chat needs a different flow
from the same tenant's outbound voice bot.

## Today

A bot has one set of intents, one published system prompt and the workflows pinned by its
published release. Every channel uses all of them:

- Voice (`voice_runtime/brain.py`) and text chat (`backend/routers/testing.py` `run_chat_turn`,
  used by the Studio tester and WhatsApp) build the same `TurnRouter` from the bot's intents.
  A workflow starts when an intent routes to `workflow:<id|name>`.
- `ChannelConfig.workflow_name` (`shared/models/bot_models.py`) is saved by
  `PUT /bots/{bot_id}/channels/{type}` and shown in the Channels list, but no turn reads it.
  The Studio Channels tab never sends it.
- Workflow conditions read only workflow slots. A channel value can reach a condition only
  through an `ask` node with `prefillFromContext: "call_channel"` and `prefillOnly: true`.
  `call_channel` is the telephony provider name or "browser" on voice, and "whatsapp" on
  WhatsApp.
- Prompts are plain placeholder substitution with no channel conditions.

So one bot cannot run an outbound identity-check flow on calls and an inbound support flow on
WhatsApp. The current answer is **one bot per channel purpose**: for Haier, the voice bot
`bot_450a4f7b4832` plus a separate `Haier WhatsApp Support` bot.

## Proposal

Let a channel name the workflow (and optionally the system prompt) it uses, on the same bot
and the same release.

1. **Entry workflow per channel.** `ChannelConfig.workflow_name` (existing column) becomes the
   channel's entry workflow. With no active workflow, a turn whose decision is ordinary
   chat/clarify, or the first message of a conversation, enters that workflow. Router intents
   still work. Resolution uses `load_workflow_definition` (id, slug or name) with the release
   pins, so the entry workflow is versioned like any other.
2. **Allowed workflows per channel** (optional `config.allowedWorkflows`). Intents whose
   workflow is not allowed on the channel are left out of the router for that channel. For
   example, the outbound "yes, speaking" opening intent does not start the identity flow on
   WhatsApp.
3. **System prompt per channel** (optional `config.promptId`). `_testing_system_prompt` and the
   voice prompt resolution pick that prompt's published version instead of the bot's single
   system prompt. It must be validated to belong to the bot.
4. **Studio.** A workflow picker (and optional prompt picker) in the Channels tab. `saveChannel`
   already accepts `workflowName`. Readiness flags a channel whose workflow or prompt is
   missing from the published release.
5. **Release integrity.** Publishing checks that each channel's workflow and prompt are pinned
   in the release, so a channel never runs an unpinned draft.

## Where the code changes

| Area | Change |
|---|---|
| `backend/whatsapp/chat.py` | Pass the channel row's workflow/prompt choice into `ChatTurnProfile`. |
| `backend/routers/testing.py` | `ChatTurnProfile.entry_workflow` / `prompt_id`; entry routing; intent filtering; prompt choice. |
| `voice_runtime/brain.py` | Same selection for voice channels, from the session's channel. |
| `shared/bot_config.py` | Carry per-channel workflow/prompt choices in the resolved config. |
| `backend/routers/channels.py` | Validate `workflowName`, `allowedWorkflows` and `promptId` against the bot. |
| `src/pages/tenant/studio/ChannelsTab.tsx` | Pickers. |
| Tests | Router filtering, entry on first message, release pin checks, voice/chat parity. |

## Related gaps found on the same work

These are separate from channel selection but surfaced together (details in
`haier/whatsapp/REQUIREMENTS.md`):

- A `handover` node's `textByLanguage` is ignored by the engine.
- The spoken identifier read-back also fires in typed chat.
- The call-control lexicon has no chat opt-out wording ("message mat karo", "stop").
- No post-chat summary for WhatsApp conversations.
- Guardrail-engine safe replies are not written for Roman-Hinglish chat.
- A typed OTP is not covered by PII redaction.
