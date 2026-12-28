"""Jeeves (bot_44a50e8c4146): one workflow behaviour in all seven languages.

The flow's branches were word lists in Hindi and English on its edges. A
caller speaking Tamil, Telugu, Kannada, Malayalam or Gujarati matched none of
them and was read by a different rule (options guessed from the first words
of each label), so the same answer took a different branch, or none. This
stage gives every question of the flow ONE reading for every language:

  1. Intents (``intents_multilingual.json``, imported through the intents
     import API): the three opening intents gain phrases in the five other
     languages (their Hindi and English phrases stay as stored), and sixteen
     answer intents are added (route ``answer``: yes, no, go ahead, busy,
     visit today, address wrong, …) with natural phrases in all seven
     languages, code-switching included. An answer intent never routes a
     turn; it is the meaning of a workflow branch.
  2. Workflow (patched on the saved definition, edge by edge):
       - every question hub declares ``answerOptions`` (what each answer
         MEANS, in plain words): the decision model names the option in any
         language, and a plain yes / no is read by the platform's own
         language packs;
       - every branch names its intents (``edge.intents``): their phrases
         count as words of that branch, so a reply is still read when the
         decision model is late or fails;
       - the hubs that ask whether to go on take "haan boliye" / "okay, tell
         me" as the yes (``answerGoAheadWords``);
       - the two address hubs keep reading an address as before and offer
         "I do not know it" / "the one you have is right" as options
         (``answerOptionsOptional``);
       - the silent greeting check takes the platform's reading of "is this
         the right person?" (``confirmationRole: identity``), so "not me" is
         understood in every language, not only where its Hindi / English
         patterns match; and its "no" also comes from the phrases of the
         intent ``identity_denied`` (``entity.synonymIntents``), for the turn
         no decision model reads.
     Authored labels, texts and targets are left as they are.

Dry run by default; ``--apply`` imports the intents and saves a new workflow
version through the normal API. The new version is NOT live until a release
that pins it is published (Studio → Publish). Idempotent: a second run
changes nothing. Refuses a flow without the expected hubs and targets.

Needs the runtime of 2026-12-28 (``shared/orchestration/answer_intents.py``);
on an older runtime ``edge.intents`` and the new flags are inert.

    env/bin/python jeeves/setup/05_multilingual_answers.py            # dry run against local
    env/bin/python jeeves/setup/05_multilingual_answers.py --apply
Env: ECHOSPHERE_API_BASE (default http://127.0.0.1:9001/api/v1),
     JEEVES_SETUP_EMAIL / JEEVES_SETUP_PASSWORD (a Jeeves tenant admin, or a super admin).
"""
from __future__ import annotations

import argparse
import copy
import json
import os
import sys
from datetime import datetime
from pathlib import Path

import requests

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

BOT_ID = "bot_44a50e8c4146"
WORKFLOW_ID = "wf_9685ed07e312"
INTENTS_FILE = Path(__file__).with_name("intents_multilingual.json")
BACKUP_DIR = ROOT / "jeeves" / "backups"

YES, NO = "affirm", "refusal"

# (option id, what the answer means, target node, platform signal, intents of that branch)
_GOOD_TIME = (
    ("yes", "agrees to talk now: yes, go ahead, tell me, has time",
     "n_read_locality", YES, ("affirm", "proceed_now")),
    ("busy", "not a good time: busy, cannot talk now, call later, or a plain no",
     "n_ask_callback", NO, ("refusal", "busy_call_later")),
    ("today", "asks for the visit or pickup today",
     "n_today_capture", None, ("visit_today",)),
    ("address_wrong", "says the address is wrong or changed, or that they moved or no longer live there",
     "n_mark_address_changed", None, ("address_wrong",)),
    ("already_picked", "says the router or device was already collected, picked up or returned",
     "n_mark_already_picked", None, ("already_picked_up",)),
    ("refund", "asks for a refund or about getting money back",
     "n_refund_info", None, ("refund_request",)),
    ("refund_first", "will hand over the device only after the refund is paid first",
     "n_mark_refund_first", None, ("refund_first",)),
)
_ADDRESS_INSTEAD = (
    ("dont_know", "does not know or remember the address, cannot or will not give it now, "
                  "will tell it later, or wants to talk to support instead",
     "n_mark_address_mismatch", None, ("address_unknown",)),
    ("same_address", "says the registered address that was read out earlier is the correct one after all",
     "n_mark_address_ok", None, ("same_address",)),
)
HUBS: dict[str, dict] = {
    "n_good_time": {"flags": ("answerAgreementWords", "answerGoAheadWords"), "options": _GOOD_TIME},
    "n_refund_info": {
        "flags": ("answerAgreementWords", "answerGoAheadWords"),
        "options": tuple(o for o in _GOOD_TIME if o[0] != "refund"),
    },
    "n_confirm_address": {
        "flags": ("answerAgreementWords",),
        "options": (
            ("yes", "confirms the registered address is correct",
             "n_mark_address_ok", YES, ("affirm", "address_correct")),
            ("address_wrong", "the address is wrong or changed, they moved, shifted or no longer "
                              "live there, or a plain no",
             "n_mark_address_changed", NO, ("refusal", "address_wrong")),
            ("today", "asks for the visit or pickup today",
             "n_today_day_known", None, ("visit_today",)),
            ("already_picked", "says the router or device was already collected, picked up or returned",
             "n_mark_already_picked", None, ("already_picked_up",)),
        ),
    },
    "n_final_confirm": {
        "flags": ("answerAgreementWords",),
        "options": (
            ("yes", "agrees to the visit as read back",
             "n_mark_booked", YES, ("affirm", "visit_ok")),
            ("change", "does not agree: wants another date or time, wants to change something, or a plain no",
             "n_reset_visit", NO, ("refusal", "change_date")),
        ),
    },
    "n_final_confirm_2": {
        "flags": ("answerAgreementWords",),
        "options": (
            ("yes", "agrees to the visit as read back",
             "n_mark_booked", YES, ("affirm", "visit_ok")),
            ("change", "does not agree: wants another date or time, wants to change something, or a plain no",
             "n_mark_date_pending", NO, ("refusal", "change_date")),
        ),
    },
    "n_today_ack": {
        "flags": ("answerAgreementWords", "answerGoAheadWords"),
        "options": (
            ("yes", "accepts: okay, fine, thanks",
             "n_today_read_locality", YES, ("affirm", "acknowledge")),
            ("not_today", "not today: not available, do not send anyone today, or a plain no",
             "n_ask_callback", NO, ("refusal", "not_today")),
        ),
    },
    "n_today_ack_2": {
        "flags": ("answerAgreementWords", "answerGoAheadWords"),
        "options": (
            ("yes", "accepts: okay, fine, thanks",
             "n_final_confirm", YES, ("affirm", "acknowledge")),
            ("not_today", "not today: not available, do not send anyone today, or a plain no",
             "n_ask_callback", NO, ("refusal", "not_today")),
        ),
    },
    # The address hubs expect an address (their else edge is the answer); the
    # options name only what a caller may say instead of one.
    "n_ask_address": {
        "flags": ("answerOptionsOptional",),
        "options": _ADDRESS_INSTEAD + (
            ("only_yes", "only says yes or okay and gives no address", "n_ask_address_2", YES, ()),
            ("only_no", "only says no and gives no address", "n_ask_address_2", NO, ()),
        ),
    },
    "n_ask_address_2": {
        "flags": ("answerOptionsOptional",),
        "options": _ADDRESS_INSTEAD + (
            ("only_yes", "only says yes or okay and gives no address", "n_mark_address_mismatch", YES, ()),
            ("only_no", "only says no and gives no address", "n_mark_address_mismatch", NO, ()),
        ),
    },
}
IDENTITY_GATE = "n_identity_gate"
IDENTITY_CONFIG = {"confirmationRole": "identity",
                   "confirmationValues": {"confirmed": "yes", "denied": "no"}}
# The gate's own "no" patterns are Hindi and English; the denial intent adds
# its phrases in every language, for the turn no decision model reads.
IDENTITY_INTENTS = {"no": ["identity_denied"]}


def referenced_intents() -> list[str]:
    """The intents the BRANCHES name (answer intents)."""
    codes: list[str] = []
    for hub in HUBS.values():
        for *_, intents in hub["options"]:
            for code in intents:
                if code not in codes:
                    codes.append(code)
    return codes


def _is_else(edge: dict) -> bool:
    return str(edge.get("label") or "").strip().lower() in ("else", "fallback")


def patch_definition(nodes: list[dict], edges: list[dict]) -> tuple[list[dict], list[dict], list[str]]:
    """The patched (nodes, edges) and a description of every change; raises
    ValueError when the flow lacks a hub or a target this stage expects."""
    nodes, edges = copy.deepcopy(nodes), copy.deepcopy(edges)
    by_id = {n.get("id"): n for n in nodes}
    changes: list[str] = []
    problems: list[str] = []
    for hub_id, spec in HUBS.items():
        hub = by_id.get(hub_id)
        if hub is None or hub.get("kind") != "intent":
            problems.append(f"{hub_id}: no such question hub")
            continue
        cfg = hub.setdefault("config", {})
        if "answerOptionsOptional" in spec["flags"] and cfg.get("elseIsAnswer") is not True:
            problems.append(f"{hub_id}: is no longer a free-answer (elseIsAnswer) hub")
            continue
        options = []
        for option_id, meaning, target, signal, intents in spec["options"]:
            if target not in by_id:
                problems.append(f"{hub_id}: option {option_id} targets a missing node {target}")
                continue
            options.append({"id": option_id, "meaning": meaning, "to": target,
                            **({"signal": signal} if signal else {})})
            if not intents:
                continue
            branch = [e for e in edges
                      if e.get("from") == hub_id and e.get("to") == target and not _is_else(e)]
            if not branch:
                # The option has no authored branch (the second address hub
                # has no "same address" edge): the branch is added, with no
                # words of its own. Its intents are its words.
                edge = {"id": f"e_{hub_id}__{target}__{option_id}", "from": hub_id, "to": target,
                        "label": "", "intents": list(intents)}
                edges.append(edge)
                changes.append(f"{hub_id} → {target}: branch added, intents {', '.join(intents)}")
                continue
            edge = branch[0]
            wanted = list(dict.fromkeys([*(edge.get("intents") or []), *intents]))
            if edge.get("intents") != wanted:
                edge["intents"] = wanted
                changes.append(f"{hub_id} → {target}: intents {', '.join(wanted)}")
        if cfg.get("answerOptions") != options:
            cfg["answerOptions"] = options
            changes.append(f"{hub_id}: answerOptions ({', '.join(o['id'] for o in options)})")
        for flag in spec["flags"]:
            if cfg.get(flag) is not True:
                cfg[flag] = True
                changes.append(f"{hub_id}: {flag}")
    gate = by_id.get(IDENTITY_GATE)
    if gate is None or gate.get("kind") != "ask" or not (gate.get("config") or {}).get("variable"):
        problems.append(f"{IDENTITY_GATE}: no such greeting check")
    else:
        cfg = gate["config"]
        for key, value in IDENTITY_CONFIG.items():
            if cfg.get(key) != value:
                cfg[key] = copy.deepcopy(value)
                changes.append(f"{IDENTITY_GATE}: {key}")
        entity = cfg.get("entity")
        if not isinstance(entity, dict) or "no" not in (entity.get("synonymPatterns") or {}):
            problems.append(f"{IDENTITY_GATE}: no longer reads a 'no' from the greeting answer")
        elif entity.get("synonymIntents") != IDENTITY_INTENTS:
            entity["synonymIntents"] = copy.deepcopy(IDENTITY_INTENTS)
            changes.append(f"{IDENTITY_GATE}: 'no' also from the intent identity_denied")
    if problems:
        raise ValueError("; ".join(problems))
    return nodes, edges, changes


def _client(base: str) -> requests.Session:
    email = os.environ.get("JEEVES_SETUP_EMAIL")
    password = os.environ.get("JEEVES_SETUP_PASSWORD")
    if not email or not password:
        sys.exit("set JEEVES_SETUP_EMAIL / JEEVES_SETUP_PASSWORD (a Jeeves tenant admin)")
    s = requests.Session()
    r = s.post(f"{base}/auth/login", json={"email": email, "password": password}, timeout=30)
    if r.status_code != 200:
        sys.exit(f"login failed: {r.status_code} {r.text[:300]}")
    s.headers["Authorization"] = "Bearer " + r.json()["data"]["token"]
    s.get, s.put, s.post = (
        lambda p, **k: requests.Session.get(s, base + p, timeout=60, **k),
        lambda p, **k: requests.Session.put(s, base + p, timeout=60, **k),
        lambda p, **k: requests.Session.post(s, base + p, timeout=60, **k),
    )
    return s


def _check(r, what: str):
    if r.status_code >= 300:
        sys.exit(f"FAIL {what}: {r.status_code} {r.text[:500]}")
    print(f"ok   {what}")
    return r.json().get("data")


def _backup(name: str, payload) -> Path:
    folder = BACKUP_DIR / f"05_multilingual_answers_{datetime.now():%Y%m%d_%H%M%S}"
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / name
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    print(f"     backup: {path}")
    return path


def _import_intents(client, apply: bool) -> None:
    content = INTENTS_FILE.read_text(encoding="utf-8")
    package = json.loads(content)
    codes = {entry["code"] for entry in package["intents"]}
    missing = [code for code in referenced_intents() if code not in codes]
    if missing:
        sys.exit(f"refusing: {INTENTS_FILE.name} lacks the intents the branches name: {', '.join(missing)}")
    body = {"format": "json", "content": content, "duplicates": "update"}
    preview = _check(client.post(f"/bots/{BOT_ID}/intents/import/preview", json=body),
                     f"validate {INTENTS_FILE.name} ({len(package['intents'])} intents)")
    totals = preview.get("totals") or {}
    print(f"     would create {totals.get('create', 0)}, update {totals.get('update', 0)}, "
          f"skip {totals.get('skip', 0)}, errors {totals.get('error', 0)}")
    bad = [item for item in preview.get("items") or [] if item.get("action") == "error"]
    for item in bad:
        print(f"     ERROR {item.get('code')}: {item.get('errors')}")
    if bad:
        sys.exit("refusing: the intents file has errors")
    current = _check(client.get(f"/bots/{BOT_ID}/intents/export"), "export the bot's intents")
    stored = {entry.get("code"): entry for entry in current.get("intents") or []}
    differing = [entry["code"] for entry in package["intents"]
                 if any(stored.get(entry["code"], {}).get(key) != value for key, value in entry.items())]
    if not differing:
        print("     the bot already carries these intents — nothing to import")
        return
    print(f"     differ from the file: {', '.join(differing)}")
    if not apply:
        return
    _backup("intents_before.json", current)
    result = _check(client.post(f"/bots/{BOT_ID}/intents/import", json=body), "import intents")
    print(f"     {result.get('totals')}")
    if (result.get("totals") or {}).get("failed"):
        sys.exit(f"FAIL some intents were not imported: {result.get('failed')}")


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--apply", action="store_true", help="import the intents and save the patched workflow (default: dry run)")
    parser.add_argument("--base", default=os.environ.get("ECHOSPHERE_API_BASE", "http://127.0.0.1:9001/api/v1"))
    parser.add_argument("--definition", type=Path, help="offline: a saved {nodes, edges} JSON to patch")
    parser.add_argument("--dump", type=Path, help="write the patched definition here")
    args = parser.parse_args(argv)

    client = None
    if args.definition:
        saved = json.loads(args.definition.read_text(encoding="utf-8"))
    else:
        client = _client(args.base)
        _import_intents(client, args.apply)
        saved = _check(client.get(f"/bots/{BOT_ID}/workflow"), f"read workflow of {BOT_ID}")
        if saved.get("id") != WORKFLOW_ID:
            sys.exit(f"unexpected workflow id {saved.get('id')!r}")
        print(f"     {saved.get('id')} v{saved.get('version')} status={saved.get('status')} "
              f"({len(saved.get('nodes') or [])} nodes / {len(saved.get('edges') or [])} edges)")
    nodes, edges = saved.get("nodes") or [], saved.get("edges") or []
    try:
        new_nodes, new_edges, changes = patch_definition(nodes, edges)
    except ValueError as exc:
        sys.exit(f"refusing: {exc}")
    if args.dump:
        args.dump.write_text(json.dumps({"nodes": new_nodes, "edges": new_edges}, ensure_ascii=False, indent=1) + "\n",
                             encoding="utf-8")
        print(f"wrote {args.dump}")
    if not changes:
        print("     workflow already carries the multilingual answers — nothing to change")
        return
    for line in changes:
        print("    ", line)
    if client is None or not args.apply:
        print("dry run — re-run with --apply to import the intents and save a new workflow version")
        return
    _backup(f"workflow_v{saved.get('version')}_before.json", saved)
    result = _check(client.put(f"/bots/{BOT_ID}/workflow", json={
        "nodes": new_nodes, "edges": new_edges, "status": saved.get("status") or "approved",
    }), "save patched workflow")
    print(f"     now v{result.get('version')} status={result.get('status')} issues={result.get('issues')}")
    print("     NOT live yet: publish a release that pins this version (Studio → Publish).")


if __name__ == "__main__":
    main()
