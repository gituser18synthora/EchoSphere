"""Jeeves (bot_44a50e8c4146): workflow fixes from the call review of 2026-12-31.

Two PRODUCTION calls were reviewed (cv_040c214f1414, cv_9c571f81b5f5). This
stage changes only what the flow itself got wrong; the address reader and the
runtime fixes of the same review are code (see the commit of this file).

  1. The final read-back is asked again in the caller's language.
     ``n_final_confirm`` / ``n_final_confirm_2`` build their text from
     ``readback`` and carried no question of their own per language, only the
     English authoring ``prompt``. Every time the question had to be asked
     again (a quiet "हाँ", an unclear answer, "hello?") the Hindi caller heard
     "Confirm the pickup location, preferred day and any time preference for
     router uninstall and pickup. The engineer confirms the actual time. Does
     that work for you?", three times in cv_040c214f1414, and the yes said
     over that long English line was lost. Both hubs now carry
     ``resumePromptByLanguage``: the closing question of their own read-back
     ("क्या ये details सही हैं?"), in all seven languages.

  2. An answer said as a question or a request is still that answer.
     At the address check "my address has changed, can you send them to the
     changed address?" and "shall I tell you the new address?" were read as
     questions: answered, and the same address question asked again, three
     times in cv_9c571f81b5f5. At the day question "send them tomorrow na?
     eleven o'clock" and "I told you, tomorrow at 11" went the same way, four
     times. The meaning of those two options now says so in plain words, for
     the decision model. Targets, labels and every other option are untouched.

Dry run by default; ``--apply`` saves a new workflow version through the
normal API. The new version is NOT live until a release that pins it is
published. Idempotent: a second run changes nothing. Refuses a flow without
the expected hubs and options.

    env/bin/python jeeves/setup/06_call_review_2026_12_31.py            # dry run against local
    env/bin/python jeeves/setup/06_call_review_2026_12_31.py --apply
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
BACKUP_DIR = ROOT / "jeeves" / "backups"

# The hubs that read the visit back; their question per language is the
# ``question`` their own ``readback`` ends with.
READBACK_HUBS = ("n_final_confirm", "n_final_confirm_2")

# hub -> option id -> what the answer means (read by the decision model). The
# engine reads at most 200 characters of a meaning.
MAX_MEANING_CHARS = 200
OPTION_MEANINGS: dict[str, dict[str, str]] = {
    "n_confirm_address": {
        "refusal": (
            "Address is wrong or changed, customer moved, or wants pickup at a different or new address, "
            "even when said as a question or request (\"can you send to my new address?\"). Or a plain no."
        ),
    },
    "n_select_visit": {
        "visit_preference": (
            "Names or repeats a preferred day for this visit (tomorrow, a weekday, a date), with or without "
            "a time. Choose this whenever a day is named, even if the reply also complains or asks something."
        ),
    },
}
assert all(len(m) <= MAX_MEANING_CHARS for per_hub in OPTION_MEANINGS.values() for m in per_hub.values())


def patch_definition(nodes: list[dict], edges: list[dict]) -> tuple[list[dict], list[dict], list[str]]:
    """The patched (nodes, edges) and a description of every change; raises
    ValueError when the flow lacks a hub or an option this stage expects."""
    nodes, edges = copy.deepcopy(nodes), copy.deepcopy(edges)
    by_id = {n.get("id"): n for n in nodes}
    changes: list[str] = []
    problems: list[str] = []
    for hub_id in READBACK_HUBS:
        hub = by_id.get(hub_id)
        readback = (hub or {}).get("config", {}).get("readback")
        if hub is None or hub.get("kind") != "intent" or not isinstance(readback, dict):
            problems.append(f"{hub_id}: no such read-back hub")
            continue
        questions = {
            lang: str(entry.get("question") or "").strip()
            for lang, entry in readback.items()
            if isinstance(entry, dict) and str(entry.get("question") or "").strip()
        }
        if "hi" not in questions or "en" not in questions:
            problems.append(f"{hub_id}: its read-back has no Hindi / English question")
            continue
        cfg = hub["config"]
        wanted = {**(cfg.get("resumePromptByLanguage") or {}), **questions}
        if cfg.get("resumePromptByLanguage") != wanted:
            cfg["resumePromptByLanguage"] = wanted
            changes.append(f"{hub_id}: resumePromptByLanguage ({', '.join(sorted(wanted))})")
    for hub_id, meanings in OPTION_MEANINGS.items():
        hub = by_id.get(hub_id)
        options = (hub or {}).get("config", {}).get("answerOptions")
        if hub is None or hub.get("kind") != "intent" or not isinstance(options, list):
            problems.append(f"{hub_id}: no such question hub")
            continue
        for option_id, meaning in meanings.items():
            option = next((o for o in options if isinstance(o, dict) and o.get("id") == option_id), None)
            if option is None:
                problems.append(f"{hub_id}: no answer option {option_id}")
                continue
            if option.get("meaning") != meaning:
                option["meaning"] = meaning
                changes.append(f"{hub_id}: meaning of option {option_id}")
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
    folder = BACKUP_DIR / f"06_call_review_{datetime.now():%Y%m%d_%H%M%S}"
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / name
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    print(f"     backup: {path}")
    return path


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--apply", action="store_true", help="save the patched workflow (default: dry run)")
    parser.add_argument("--base", default=os.environ.get("ECHOSPHERE_API_BASE", "http://127.0.0.1:9001/api/v1"))
    parser.add_argument("--definition", type=Path, help="offline: a saved {nodes, edges} JSON to patch")
    parser.add_argument("--dump", type=Path, help="write the patched definition here")
    args = parser.parse_args(argv)

    client = None
    if args.definition:
        saved = json.loads(args.definition.read_text(encoding="utf-8"))
    else:
        client = _client(args.base)
        saved = _check(client.get(f"/bots/{BOT_ID}/workflow"), f"read workflow of {BOT_ID}")
        if saved.get("id") != WORKFLOW_ID:
            sys.exit(f"unexpected workflow id {saved.get('id')!r}")
        print(f"     {saved.get('id')} v{saved.get('version')} status={saved.get('status')} "
              f"({len(saved.get('nodes') or [])} nodes / {len(saved.get('edges') or [])} edges)")
    try:
        new_nodes, new_edges, changes = patch_definition(saved.get("nodes") or [], saved.get("edges") or [])
    except ValueError as exc:
        sys.exit(f"refusing: {exc}")
    if args.dump:
        args.dump.write_text(json.dumps({"nodes": new_nodes, "edges": new_edges}, ensure_ascii=False, indent=1) + "\n",
                             encoding="utf-8")
        print(f"wrote {args.dump}")
    if not changes:
        print("     workflow already carries these fixes — nothing to change")
        return
    for line in changes:
        print("    ", line)
    if client is None or not args.apply:
        print("dry run — re-run with --apply to save a new workflow version")
        return
    _backup(f"workflow_v{saved.get('version')}_before.json", saved)
    result = _check(client.put(f"/bots/{BOT_ID}/workflow", json={
        "nodes": new_nodes, "edges": new_edges, "status": saved.get("status") or "approved",
    }), "save patched workflow")
    print(f"     now v{result.get('version')} status={result.get('status')} issues={result.get('issues')}")
    print("     NOT live yet: publish a release that pins this version.")


if __name__ == "__main__":
    main()
