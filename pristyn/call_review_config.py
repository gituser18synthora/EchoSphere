"""The workflow and bot settings proposed by the 2026-12-23 call review, as
code that can be run and tested locally.

    env/bin/python pristyn/call_review_config.py EXPORTED_WORKFLOW.json -o PROPOSED.json

reads a workflow definition exported from any environment (LOCAL, DEMO or
PRODUCTION: ``{"nodes": [...], "edges": [...]}``), writes the proposed
definition next to it and prints what changed. **It applies nothing**: no
database, no API, no server is touched. The proposed file is what an operator
saves as a new workflow version after approval
(``pristyn/proposals/2026-12-23_call_review_config.md``).

What it changes, and nothing else:

1. Opening. The greeting no longer names the treatment. It says who is
   calling and asks whether the person made an enquiry (or, when the dialer
   sends the lead's name, whether it is that person). A new first hub reads
   the answer; the treatment line of the dialer is spoken only after a yes.
2. City questions. Every hub that records a free reply as the city gets the
   ``elseAnswerGuard`` with ``expects: place``: a reply that names no place
   is not recorded and not transferred.
3. Transfer. The handover asks the switch for a ring limit.

``tests/unit/test_call_review_workflow_config.py`` runs the result through
the workflow engine on a sanitized copy of the live structure.
"""
from __future__ import annotations

import argparse
import copy
import zlib
import json
import sys
from pathlib import Path

# ── 1. opening ──────────────────────────────────────────────────────────────

# About 4 s at the bot's pace. No treatment, no category: only who is calling
# and the question that decides whether the right person is on the line.
GREETING = {
    "hi-IN": "नमस्कार, मैं Pristyn Care से Priya बोल रही हूँ। क्या आपने हमारे यहाँ enquiry की थी?",
    "en-IN": "Hello, this is Priya from Pristyn Care. Did you recently make an enquiry with us?",
}
# For when the dialer sends the lead's name (``customerName``): the platform's
# identity confirmation then applies (standard / strict mode of the bot).
GREETING_WITH_NAME = {
    "hi-IN": "नमस्कार, मैं Pristyn Care से Priya बोल रही हूँ। क्या मेरी बात [customerName] जी से हो रही है?",
    "en-IN": "Hello, this is Priya from Pristyn Care. Am I speaking with [customerName]?",
}

IDENTITY_HUB = "n_hub_identity"
CONTEXT_HUB = "n_hub_context"
IDENTITY_SLOT = "enquiry_confirmed"

_IDENTITY_AGAIN = {
    "hi": "जी, क्या आपने Pristyn Care में enquiry की थी?",
    "en": "Did you recently make an enquiry with Pristyn Care?",
}
# A yes to "did you make an enquiry?". Deliberately without "boliye" and
# "bol raha hoon": "go ahead" is permission to talk, not an answer, and
# "main unka bhai bol raha hoon" is somebody else.
_YES = (
    "haan/ji haan/haan ji/ji/bilkul/yes/yeah/correct/right/sahi hai/ki thi/kiya tha/kari thi/"
    "maine ki thi/haan ki thi/maine hi ki thi/main hi hoon/"
    "हाँ/हां/जी हाँ/जी हां/बिल्कुल/की थी/किया था/करी थी/मैंने की थी/मैंने ही की थी"
)
# Permission to talk, or a question back: the identity question is asked
# again in its plain form. Longer than a bare "haan", so "haan boliye" lands
# here and not on the yes edge.
_GO_AHEAD = (
    "haan boliye/ji boliye/haan ji boliye/boliye/haan bolo/bolo/bataiye/haan bataiye/batao/"
    "kahiye/haan kahiye/kaun/kaun bol raha/kahan se/go ahead/tell me/who is this/speaking/"
    "हाँ बोलिए/हां बोलिए/जी बोलिए/बोलिए/बोलो/बताइए/हाँ बताइए/बताओ/कहिए/कौन/कौन बोल रहा/कहाँ से/कहां से"
)
_NOT_ME = (
    "nahi/nahin/no/nahi ki/enquiry nahi ki/maine nahi ki/koi enquiry nahi/galat number/wrong number/"
    "kisi aur ka number/wo nahi hain/woh nahi hain/ghar par nahi/unka bhai/unki wife/unka beta/"
    "unki beti/unke papa/unki mummy/unka pati/unki patni/unki behen/main unka/main unki/"
    "unka phone/unki taraf se/not me/someone else/his brother/her brother/his wife/her husband/"
    "his son/her son/his father/her father/on behalf/"
    "नहीं/नहीं की/एन्क्वायरी नहीं की/मैंने नहीं की/गलत नंबर/वो नहीं हैं/घर पर नहीं/उनका भाई/उनकी पत्नी/"
    "उनका बेटा/उनकी बेटी/उनके पापा/मैं उनका/मैं उनकी/उनका फोन"
)

# ── 2. city questions ───────────────────────────────────────────────────────

GUARD = {
    "expects": "place",
    "maxWords": 4,
    "notValues": [
        "karwana", "karvana", "करवाना", "treatment", "ट्रीटमेंट", "ilaj", "ilaaj", "इलाज",
        "consultation", "doctor", "डॉक्टर", "appointment", "hello", "हेलो", "हैलो",
    ],
    "rejectReplyByLanguage": {
        "hi": "जी, कृपया सिर्फ़ अपने शहर का नाम बताइए।",
        "en": "Please tell me just the name of your city.",
    },
    "maxRejects": 2,
    "fallbackTo": "n_end_no_city",
    "routes": {"callback": "n_end_callback", "busy": "n_end_callback"},
}
_FALLBACK_LABEL = "city not given"
_ROUTE_LABEL = "call another time"

# ── 3. transfer ─────────────────────────────────────────────────────────────

RING_TIMEOUT_SECONDS = 25

# ── bot settings that go with the workflow (voice_bot_settings.stt_settings) ─

STT_SETTINGS = {"keyterms_auto_scope": "names"}


def _config(node: dict) -> dict:
    return node.setdefault("config", {})


def _edges_from(definition: dict, node_id: str) -> list[dict]:
    return [edge for edge in definition["edges"] if edge.get("from") == node_id]


def _label_of_edge_to(definition: dict, hub: str, target: str, holding: str) -> str:
    """The label of ``hub``'s edge to ``target`` that holds the token
    ``holding``: the bot's own, already tuned phrase list is reused."""
    for edge in _edges_from(definition, hub):
        tokens = [token.strip().casefold() for token in str(edge.get("label") or "").split("/")]
        if edge.get("to") == target and holding in tokens:
            return str(edge["label"])
    raise ValueError(f"{hub} has no edge to {target} holding {holding!r}")


def _add_edge(definition: dict, source: str, target: str, label: str, *, before_else: bool = True) -> None:
    edge = {"id": f"e_{source}__{target}__{zlib.crc32(f"{source}|{target}|{label}".encode()) % 10_000:04d}",
            "from": source, "to": target, "label": label}
    edges = definition["edges"]
    position = len(edges)
    if before_else:
        for index, existing in enumerate(edges):
            if existing.get("from") == source and str(existing.get("label") or "").strip().casefold() == "else":
                position = index
                break
    edges.insert(position, edge)


def apply(definition: dict) -> dict:
    """The proposed workflow for ``definition`` (which is left untouched)."""
    proposed = copy.deepcopy(definition)
    nodes = {node["id"]: node for node in proposed["nodes"]}
    start = next(node["id"] for node in proposed["nodes"] if node.get("kind") == "start")
    first_edges = _edges_from(proposed, start)
    if len(first_edges) != 1:
        raise ValueError("the start node must have exactly one edge")
    first_hub = str(first_edges[0]["to"])
    if first_hub == IDENTITY_HUB:
        raise ValueError("this workflow already has the identity step")
    handover = next(node["id"] for node in proposed["nodes"] if node.get("kind") == "handover")
    for needed in (GUARD["fallbackTo"], *GUARD["routes"].values()):
        if needed not in nodes:
            raise ValueError(f"the workflow has no node {needed}")

    # 2. the city hubs: every hub that records a free reply
    guarded = [
        node for node in proposed["nodes"]
        if node.get("kind") == "intent" and _config(node).get("elseIsAnswer") is True
        and str(_config(node).get("captureVariable") or "").strip()
    ]
    for node in guarded:
        _config(node)["elseAnswerGuard"] = copy.deepcopy(GUARD)
        targets = {edge.get("to") for edge in _edges_from(proposed, node["id"])}
        if GUARD["fallbackTo"] not in targets:
            _add_edge(proposed, node["id"], GUARD["fallbackTo"], _FALLBACK_LABEL)
        for target in set(GUARD["routes"].values()) - targets:
            _add_edge(proposed, node["id"], target, _ROUTE_LABEL)

    # 3. the ring limit
    _config(nodes[handover])["ringTimeoutSeconds"] = RING_TIMEOUT_SECONDS

    # 1. the opening: identity first, the treatment line only after a yes
    polite = _label_of_edge_to(proposed, first_hub, "n_end_polite", "not interested")
    callback = _label_of_edge_to(proposed, first_hub, "n_end_callback", "call back")
    agent = _label_of_edge_to(proposed, first_hub, handover, "agent")
    proposed["nodes"].extend([
        {
            "id": IDENTITY_HUB, "kind": "intent", "label": "Did this person make the enquiry?",
            "config": {
                # The greeting asks this hub's question: the first reply of the
                # call is its answer. The prompt is only what is said again.
                "answersOpening": True,
                "prompt": _IDENTITY_AGAIN["hi"], "textByLanguage": dict(_IDENTITY_AGAIN),
                "responseMode": "fixed",
            },
        },
        {
            "id": CONTEXT_HUB, "kind": "intent", "label": "Reason for the call (after identity)",
            "config": {
                "prompt": "[contextLine]", "textByLanguage": {"hi": "[contextLine]", "en": "[contextLine]"},
                "responseMode": "fixed",
                "alsoCapture": [{"variable": IDENTITY_SLOT, "entity": {"synonymPatterns": {"yes": ["\\S"]}}}],
            },
        },
    ])
    first_edges[0]["to"] = IDENTITY_HUB
    # No else edge on purpose: a reply that is neither a yes nor a no stays
    # with the conversation, and the treatment line stays unsaid.
    _add_edge(proposed, IDENTITY_HUB, CONTEXT_HUB, _YES)
    _add_edge(proposed, IDENTITY_HUB, IDENTITY_HUB, _GO_AHEAD)
    _add_edge(proposed, IDENTITY_HUB, "n_end_polite", polite)
    _add_edge(proposed, IDENTITY_HUB, "n_end_polite", _NOT_ME)
    _add_edge(proposed, IDENTITY_HUB, "n_end_callback", callback)
    _add_edge(proposed, CONTEXT_HUB, first_hub, _YES)
    _add_edge(proposed, CONTEXT_HUB, "n_end_polite", polite)
    _add_edge(proposed, CONTEXT_HUB, "n_end_callback", callback)
    _add_edge(proposed, CONTEXT_HUB, handover, agent)
    _add_edge(proposed, CONTEXT_HUB, first_hub, "else", before_else=False)
    return proposed


def summary(before: dict, after: dict) -> list[str]:
    old_nodes = {node["id"]: node for node in before["nodes"]}
    lines = []
    for node in after["nodes"]:
        if node["id"] not in old_nodes:
            lines.append(f"new node    {node['id']} ({node['kind']})")
        elif node.get("config") != old_nodes[node["id"]].get("config"):
            added = sorted(set(node.get("config") or {}) - set(old_nodes[node["id"]].get("config") or {}))
            lines.append(f"node option {node['id']}: {', '.join(added)}")
    old_edges = {(edge.get("from"), edge.get("to"), edge.get("label")) for edge in before["edges"]}
    for edge in after["edges"]:
        key = (edge.get("from"), edge.get("to"), edge.get("label"))
        if key not in old_edges:
            label = str(edge.get("label") or "")
            lines.append(f"new edge    {edge['from']} -> {edge['to']}  [{label[:48]}{'...' if len(label) > 48 else ''}]")
    removed = old_edges - {(edge.get("from"), edge.get("to"), edge.get("label")) for edge in after["edges"]}
    lines.extend(f"moved edge  {source} -> {target}" for source, target, _ in sorted(removed, key=str))
    return lines


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("workflow", type=Path, help="exported workflow definition (JSON)")
    parser.add_argument("-o", "--output", type=Path, help="where to write the proposed definition")
    args = parser.parse_args(argv)
    before = json.loads(args.workflow.read_text(encoding="utf-8"))
    after = apply(before)
    output = args.output or args.workflow.with_name(args.workflow.stem + ".proposed.json")
    output.write_text(json.dumps(after, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    print("\n".join(summary(before, after)))
    print(f"\nwritten to {output}; nothing was applied anywhere")
    return 0


if __name__ == "__main__":
    sys.exit(main())
