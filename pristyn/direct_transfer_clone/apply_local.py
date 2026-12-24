"""Save the direct-transfer flow on the cloned LOCAL Pristyn bot.

    env/bin/python pristyn/direct_transfer_clone/apply_local.py            # dry run: prints every write
    env/bin/python pristyn/direct_transfer_clone/apply_local.py --apply    # sends them

One bot only: ``bot_d207e4421a55`` ("Health Care Today (copy)") on the LOCAL
API at 127.0.0.1. The script stops when the API address is not this machine,
when the bot is not that clone, or when it is asked for the original bot. It
never talks to DEMO or PRODUCTION and changes no code.

What it saves (``flow_config.py`` + ``system_prompt.txt`` hold the content):

1. greeting: the opening line only (a new published version when it differs;
   the owner's own wording of 2026-12-24 is what ``flow_config`` holds);
2. system prompt: a new published version;
3. workflow: a new approved revision (first reply -> reason for the call ->
   transfer or close; a clinic, doctor or place question is answered and
   followed by an offer to connect; no city step);
4. intents: changed in place where they exist, created where they do not
   (seven in all; the disabled "Talk to human" is left alone, and what is
   left of the old city flow is archived);
5. the Studio test payload: ``contextLine`` gets the wording the dialer sends
   in production, so a Studio test hears the question a real call hears.

Run it twice and the second run writes nothing. Older prompt versions and
workflow revisions stay in the bot as the way back.
"""
from __future__ import annotations

import os
import sys
from urllib.parse import urlparse

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(os.path.dirname(HERE))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(REPO, "haier", "setup"))

import flow_config as F  # noqa: E402
from _common import APPLY, BASE, banner, check, client, summary, write  # noqa: E402

BOT = "bot_d207e4421a55"
ORIGINAL_BOT = "bot_33fa43aa0668"
TENANT = "tn_73ce3e10cf60"
KEEP_INTENT_CODES = {"human_handoff"}
NOTE = "Direct transfer flow 2026-12-24: greeting alone, acknowledgement, reason for the call, transfer without a city step"

# What the dialer sends in production (the treatment category changes per lead).
TEST_CONTEXT_LINE = ("Aapne Pristyn Care mein proctology related treatment ke liye enquiry ki thi, "
                     "kya aap doctor se free consultation ke liye baat karna chahenge?")
TEST_SCENARIO = ("Direct transfer flow: greeting -> acknowledgement -> reason for the call (contextLine) -> "
                 "interested = transfer, not interested = polite close.")


def _guard(c) -> dict:
    host = urlparse(BASE).hostname
    if host not in ("127.0.0.1", "localhost"):
        raise SystemExit(f"STOP: this script only writes to the LOCAL API, not to {BASE}")
    if BOT == ORIGINAL_BOT:
        raise SystemExit("STOP: the original bot is never changed by this script")
    bot = check(c.get(f"/bots/{BOT}"), "read bot")
    if bot.get("tenantId") != TENANT or "(copy)" not in str(bot.get("name")):
        raise SystemExit(f"STOP: {BOT} is not the Pristyn clone: {bot.get('name')!r} / {bot.get('tenantId')}")
    print(f"     {bot['id']} {bot['name']!r} status={bot.get('status')} on {BASE}")
    return bot


def _publish(c, prompt: dict, what: str, body: dict) -> None:
    write(c, "POST", f"/prompts/{prompt['id']}/versions", f"{what}: new version", json_body={**body, "note": NOTE})
    write(c, "PATCH", f"/prompts/{prompt['id']}", f"{what}: approve", json_body={"state": "approved"})
    write(c, "PATCH", f"/prompts/{prompt['id']}", f"{what}: publish", json_body={"state": "published"})


def prompts(c) -> None:
    by_type = {p["type"]: p for p in check(c.get(f"/bots/{BOT}/prompts"), "list prompts")}
    for kind in ("greeting", "system"):
        prompt = by_type[kind]
        live = next((v for v in prompt["versions"] if v["version"] == prompt.get("publishedVersion")), {})
        if kind == "greeting":
            want = [{"language": language, "content": text} for language, text in F.GREETING.items()]
            have = {v["language"]: v["content"] for v in live.get("variants") or []}
            if have == F.GREETING and prompt.get("state") == "published":
                print(f"     greeting v{prompt.get('publishedVersion')} already says the new opening")
                continue
            _publish(c, prompt, "greeting", {"variants": want})
        else:
            if (live.get("fullPrompt") or "").strip() == F.SYSTEM_PROMPT and prompt.get("state") == "published":
                print(f"     system prompt v{prompt.get('publishedVersion')} is already the new one")
                continue
            _publish(c, prompt, "system prompt", {"promptMode": "full", "fullPrompt": F.SYSTEM_PROMPT})


def workflow(c) -> None:
    live = check(c.get(f"/bots/{BOT}/workflow"), "read workflow")
    if live["id"] != F.WORKFLOW_ID:
        raise SystemExit(f"STOP: unexpected workflow {live['id']}")
    want = F.workflow()
    if live.get("nodes") == want["nodes"] and live.get("edges") == want["edges"] and live.get("status") == "approved":
        print(f"     workflow v{live.get('version')} is already the new flow")
        return
    write(c, "PUT", f"/bots/{BOT}/workflow",
          f"workflow: revision after v{live.get('version')} ({len(want['nodes'])} nodes, {len(want['edges'])} edges)",
          json_body={"name": live.get("name"), "nodes": want["nodes"], "edges": want["edges"], "status": "approved"})


def _intent_body(item: dict) -> dict:
    body = {
        "name": item["name"], "code": item["code"], "category": item["category"],
        "description": item["description"], "samples": item["samples"], "languages": ["hi-IN", "en-IN"],
        "confidenceThreshold": item.get("confidence_threshold", F.INTENT_THRESHOLD), "route": item["route"],
        "workflowId": F.WORKFLOW_ID, "priority": item["priority"], "status": "active",
    }
    if item.get("fallback_behavior"):
        body["fallbackBehavior"] = item["fallback_behavior"]
    return body


def _same_intent(row: dict, body: dict) -> bool:
    return (all(row.get(key) == value for key, value in body.items() if key != "fallbackBehavior")
            and (row.get("fallbackBehavior") or None) == body.get("fallbackBehavior"))


def intents(c) -> None:
    rows = check(c.get(f"/bots/{BOT}/intents"), "list intents")
    wanted = {item["code"]: _intent_body(item) for item in F.INTENTS}
    kept = set()
    for row in rows:
        if row["code"] in KEEP_INTENT_CODES:
            print(f"     intent {row['name']!r} ({row['status']}) left alone")
        elif row["code"] in wanted and _same_intent(row, wanted[row["code"]]):
            kept.add(row["code"])
            print(f"     intent {row['name']!r} is already the new one")
        elif row["code"] in wanted and (wanted[row["code"]].get("fallbackBehavior")
                                        or not row.get("fallbackBehavior")):
            # (The API cannot clear a fallback behaviour, only replace it.)
            # Changed in place. Archiving it would keep its name taken: a bot
            # cannot hold two intents of one name, archived or not.
            kept.add(row["code"])
            write(c, "PATCH", f"/intents/{row['id']}", f"intent {row['name']!r} ({row['code']}): update",
                  json_body=wanted[row["code"]])
        else:
            write(c, "DELETE", f"/intents/{row['id']}", f"intent {row['name']!r} ({row['code']}): archive")
    for code, body in wanted.items():
        if code not in kept:
            write(c, "POST", f"/bots/{BOT}/intents", f"intent {body['name']!r}: create", json_body=body)


def test_payload(c) -> None:
    schema = check(c.get(f"/bots/{BOT}/runtime-context"), "read runtime context") or {}
    payload = dict(schema.get("testPayload") or {})
    if payload.get("contextLine") == TEST_CONTEXT_LINE:
        print("     Studio test payload already has the production wording")
        return
    payload.update({"contextLine": TEST_CONTEXT_LINE, "_scenario": TEST_SCENARIO})
    body = {key: schema.get(key) for key in ("name", "sourceMode", "apiConnectionId", "responsePath", "fields",
                                              "allowAdditional", "missingValuePolicy", "domainPolicy",
                                              "identityConfirmationMode")}
    write(c, "PUT", f"/bots/{BOT}/runtime-context", "Studio test payload: contextLine as the dialer sends it",
          json_body={**body, "testPayload": payload})


def main() -> None:
    banner(f"Pristyn clone {BOT}: direct transfer flow")
    c = client(prefer_tenant_admin=False)
    _guard(c)
    prompts(c)
    workflow(c)
    intents(c)
    test_payload(c)
    summary()
    if not APPLY:
        print("Nothing was sent. Add --apply to send these writes to the LOCAL API.")


if __name__ == "__main__":
    main()
