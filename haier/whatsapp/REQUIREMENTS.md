# Haier WhatsApp Support — draft bot, open requirements and rollout plan

Status: **DRAFT, LOCAL only** (2026-12-16). Not on DEMO. The Haier voice bot
`bot_450a4f7b4832`, its workflows and its calls are unchanged.

## What exists locally

| Item | Value |
|---|---|
| Tenant | `tn_fb39b67f5361` (Haier) — same id on DEMO |
| Bot | `bot_8d5fb44ff0fa` "Haier WhatsApp Support", languages en-IN, hi-IN |
| Workflow | "Haier WhatsApp support request" (12 nodes), entered by the intent `whatsapp_support_request` |
| Prompts | system (scope, no-facts boundary, privacy, written-chat style) + greeting, fallback, escalation, closing (en + Roman Hinglish) |
| LLM | same provider/model/settings as the voice bot (read from it) |
| Channel | local WhatsApp channel, Pinbot, +917304609236 (nothing is sent locally) |
| Setup | `haier/whatsapp/setup_local.py` — local API only, dry run by default |
| Chat test | `haier/whatsapp/run_local_chat.py` — real chat path and LLM, Pinbot sender replaced |

### Conversation the draft handles

1. Greets and asks what the customer needs (new installation/repair/service, or a follow-up).
   A bare "hi"/"ok" is not taken as the answer.
2. Recognises the request type and the product (AC, refrigerator, washing machine, TV,
   water heater, microwave, freezer) from any message; asks for the product only if missing.
3. Follow-up: asks for a complaint/request number (optional).
4. Asks for problem details (optional) and the customer's name.
5. Reads back what was noted and asks for confirmation; "no" → asks what to correct → reads back again.
6. Closes with "Your request has been noted and shared with the Haier support team" and
   marks the conversation **escalated** (`human_handoff`) on the Conversations page.

Questions outside the flow (price, warranty, …) get a one-line "cannot confirm that here",
then the current question is repeated. The bot states no Haier fact and promises no time,
visit or callback.

### Local test result (`run_local_chat.py`, 7 scenarios, real LLM)

| Scenario | Result |
|---|---|
| Hinglish new repair | correct readback, Roman-Hinglish closing, escalated |
| English follow-up with number HA123456 | number kept as typed (no spoken ID read-back), escalated |
| Everything in the first message | product/request taken from it, escalated |
| Correction at confirmation | correction captured, product updated, escalated |
| Price / warranty questions mid-flow | "cannot confirm here" + current question; flow continues |
| OTP typed | refused in Roman Hinglish; transcript stores `OTP [withheld]` |
| "mujhe message mat karo" | **not handled** — taken as an answer (platform gap P4) |

## Missing requirements (needed before the workflow is final)

Nothing below was invented; each item is a decision or input from Haier.

| # | Question | Why it matters / current draft behaviour |
|---|---|---|
| R1 | Which requests does the WhatsApp line handle? (installation, demo, repair, service, follow-up, product/sales enquiry, warranty, cancellation, technician complaint, …) | Draft: new request vs follow-up only. |
| R2 | Which details must be collected per request type? (name, alternate phone, address/city/PIN code, product model/serial, purchase date/invoice, preferred visit time) | Draft: product, details, name, optional reference number. |
| R3 | Where does a noted request go? Haier CRM/ticket API (endpoint, auth, payload, ticket number in the response), an agent inbox, or the Conversations page only? | Draft: escalated conversation on the Conversations page; no ticket number. The existing Haier "CRM hooks" are placeholders on `crm-integration.haier.example` and are **not** used. |
| R4 | Is there an API to look up complaint / work-order status by number or by phone? | Without it a follow-up can only be noted, never answered. |
| R5 | What may the bot tell the customer after noting a request? (who contacts them, how, within what time) | Draft wording is neutral and promises nothing; needs Haier approval. |
| R6 | Official helpline number, service hours, website to share | The Haier config only has a TEST placeholder (`1800 000 0000`). |
| R7 | FAQ / knowledge content (warranty, installation and service charges, …) if Haier wants answers | Draft: "cannot confirm here". The bot has no knowledge base. |
| R8 | Live-agent hand-over: is there an agent desk (Pinbot inbox / Haier CRM), and its hours? | Draft: escalation flag only. |
| R9 | Languages beyond English and Hindi/Hinglish | Draft: en-IN, hi-IN. |
| R10 | Greeting text, bot persona and tone | Draft greeting is generic. |
| R11 | Privacy notice / consent text and opt-out ("STOP") handling | Opt-out phrasing is not detected in chat (P4). |
| R12 | Behaviour outside service hours | Not modelled. |
| R13 | Photos / videos / invoices sent on WhatsApp | Draft: "please type your message". |
| R14 | Recognise existing customers by WhatsApp number (CRM lookup) | Would avoid asking the name; needs an API (R3/R4). |

## Platform gaps found while building (not fixed in shared/core code)

| # | Gap | Draft workaround |
|---|---|---|
| P1 | No per-channel workflow/prompt selection on one bot | Separate bot. See `docs/CHANNEL_WORKFLOW_SELECTION.md`. |
| P2 | Workflow engine sends a `handover` node's `text` without its `textByLanguage` (affects voice bots with translated handover nodes too: Zepto OB, Zepto MDND, AU Bank on DEMO) | Localized closing in a `message` node; the handover node carries only 🙏. |
| P3 | Asks whose variable name contains id/reference/number get the spoken identifier read-back ("I heard your ID as letter H…") in chat too | Variable named `earlier_request`. |
| P4 | Call-control lexicon misses chat wording ("message mat karo", "stop messaging"): opt-out is not detected | None — needs a platform change. |
| P5 | Guardrail-engine safe replies (e.g. a typed card number) stay Devanagari for a Hinglish typer | Chat-owned phrases now have Roman Hinglish (see below); guardrail-engine phrases do not. |
| P6 | No post-chat summary / structured fields for WhatsApp: the noted request exists only in the transcript | Readback text in the transcript; team reads the conversation. |
| P7 | Platform PII redaction does not cover a typed OTP | Chat stores safety/guardrail turns with digit runs withheld. |
| P8 | The model sometimes uses gendered first-person Hindi ("kar sakta") despite the prompt | Prompt asks for neutral wording. |
| P9 | A free-text first question accepts a question ("AC ka price kya hai?") as the request | Flow continues; customer can still describe the problem. |
| P10 | Escalated chats raise no alert; the team must watch the Conversations page | — |

### Code changes made with this draft (WhatsApp/chat code only)

- `backend/whatsapp/chat.py`: a workflow handover marks the chat escalated; a message refused
  for sensitive data is stored (transcript and LLM history) with digit runs withheld;
  fallback phrases follow the customer's script.
- `backend/routers/testing.py`: chat replies use the bot's reply options (`reply_reasoning_effort`,
  service tier, cache key) like calls do. Without it gpt-6-luna (the model on DEMO) returned empty
  replies with chat history, and the customer got a generic "please tell me more". Chat phrases
  follow the customer's script.
- `backend/core/written_phrases.py`: Roman-Hinglish chat phrases for customers typing in Latin letters.

## Rollout to DEMO (only after approval)

Prerequisite: the commit with the code changes above is pushed, pulled on DEMO and
`echosphere-api` restarted (the user does this).

1. Export the local bot (`GET /bots/bot_8d5fb44ff0fa/export`), preview the import on DEMO
   (`POST /bots/import/preview`) and show the report; import only after approval.
   Same tenant and bot id on DEMO.
2. On DEMO: save the WhatsApp channel on `bot_8d5fb44ff0fa` (provider pinbot, +917304609236,
   Phone ID 822615140946099, `env:WHATSAPP_API_KEY`, `env:WHATSAPP_WEBHOOK_SECRET`), run Test
   connection, activate. This gives a **new channel id**.
3. On DEMO: deactivate the WhatsApp channel `ch_ea40f564c97e` of the voice bot
   `bot_450a4f7b4832` (its voice channel is untouched).
4. User, in the Pinbot console: set the webhook URL to
   `https://preprod.edas.tech/echosphere-wa/<new channel id>/<webhook secret>` and remove the
   old preprod URL (`/prebackend/v1/inbound-webhooks/whatsapp`), which still receives every
   message today.
5. Send test messages; check the Conversations page (channel WhatsApp, escalated).

No `.env` or Apache change is needed: the secrets and the `/echosphere-wa/` proxy already exist.

## No-reply reminder and close (added 2026-12-17)

When the customer does not answer the bot's last message:

1. After **3 minutes** (`noReplyReminderSeconds: 180`) the bot sends ONE reminder, in the
   customer's language and script ("Kya aap abhi bhi chat par hain? Jab aap ready hon, mere
   pichhle message ka jawab bhej dijiye." / "Are you still there? Whenever you are ready, just
   reply to my last message.").
2. After **2 more minutes** (`noReplyCloseSeconds: 120`) it sends a goodbye ("…aap kabhi bhi yahan
   dobara message karke shuru kar sakte hain…"), and the chat is closed: the conversation's
   disposition is `no_response`, its transcript's `end_reason` is `no_response`, and the next message
   starts a new chat.
3. Any message from the customer resets the wait.
4. Nothing is sent after the closing/handover message, after a do-not-contact request, or when
   the bot's last reply was not delivered.

These are WhatsApp channel settings (Studio → Channels → WhatsApp, Pinbot only; empty = off,
60–3600 seconds, together under the 30-minute chat window). Every other channel keeps them off.
The due steps are in Redis (`wachat:noreply`) and are sent by a loop inside the API process
(`backend/workers/whatsapp_no_reply.py`, every 10 s; `WHATSAPP_NO_REPLY_WORKER_EMBEDDED=false`
turns it off). A step overdue by more than 10 minutes (API down) closes the chat without a message.

Local check with the real workflow and model (nothing sent to Pinbot, database settings unchanged):
`env/bin/python haier/whatsapp/run_local_chat.py --no-reply silent "hinglish new repair"`.

On DEMO, after the code is deployed (approval first): set the two fields on the WhatsApp
channel of `bot_8d5fb44ff0fa` (`ch_1322ce439af2`) to 180 and 120, then run Test connection (a
save marks the channel `configured` until tested). Saving does not change the channel id or the
webhook URL, and messages keep flowing meanwhile (only `enabled` gates them).
