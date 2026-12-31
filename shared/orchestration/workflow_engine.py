"""LangGraph workflow engine — stateful multi-step business flows.

LangGraph is used ONLY here: for flows that genuinely need persistent state,
branching, retries and resume-after-restart (slot-filling forms, booking,
escalation). Audio never touches this layer (Pipecat owns audio); simple
FAQ/KB turns never enter it.

State is checkpointed to PostgreSQL (langgraph AsyncPostgresSaver), so an
in-progress workflow survives a voice-worker restart: the next turn for the
same session resumes from the last checkpoint.
"""

import asyncio
from collections import Counter
from functools import lru_cache
import json
import logging
import re
import threading
import time
import unicodedata
from dataclasses import dataclass
from typing import Any
from urllib.parse import quote

from langgraph.checkpoint.memory import MemorySaver
from langgraph.graph import END, StateGraph

from shared.config import get_settings
from shared.transcript_text import normalize_config_text
from shared.orchestration.async_tools import to_thread_abandonable
from shared.orchestration.phrases import canned
from shared.orchestration.response_modes import (
    RESPONSE_MODE_EXACT,
    RESPONSE_MODE_FIXED,
    RESPONSE_MODE_GROUNDED,
    aggregate_response_mode,
    node_response_mode,
    resolve_response_directive,
    resolve_response_must_include,
)
from shared.orchestration.router import classify_user_signal, looks_like_question
from shared.orchestration.deterministic_answers import (
    attention_only, bare_yes_no_token as _bare_yes_no_token, go_ahead_only, leans_yes, thanks_only,
    yes_beside_hello,
    yes_no_polarity,
)
from shared.orchestration.value_readback import configured_readback, retain_readback_values
from shared.orchestration.behavior import WorkflowBehavior, resolve_behavior
from shared.orchestration import lang as _lang
from shared.orchestration import signals as _signals
from shared.orchestration import extensions as _extensions
from shared.orchestration.workflow_state import WorkflowState
from shared.orchestration import ask_resolution as _ask
from shared.orchestration import consent_gate as _consent
from shared.orchestration import answer_intents as _answer_intents
from shared.orchestration import visit_calendar as _visit_calendar
from shared.orchestration.ask_resolution import (  # noqa: F401 — shared ask helpers
    ask_answer_shape,
    _BARE_NO,
    _BARE_YES,
    _CORRECTION_ACTIONS,
    _HUB_CAPTURE_ACTIONS,
    _MAX_PENDING_DIGITS,
    _YES_NO_SIGNALS,
    _apply_also_capture,
    _ask_entity,
    _ask_expects_digits,
    _ask_is_free_text,
    _bare_yes_no,
    _captures_other_field,
    _digits_readback_reply,
    _extract_ask_value,
    _joint_entity,
    _joint_yes_no_variables,
    _node_config,
    _strip_bare_words,
    _without_bare_surfaces,
    _yes_no_canonicals,
    _yes_no_from_signal,
)
logger = logging.getLogger(__name__)


def __getattr__(name: str):
    """Backwards-compatible access to names that moved into extensions
    (``_GRAPH_BUILDERS``, ``build_appointment_graph``,
    ``build_payment_collection_graph``). Prefer the extensions registry."""
    if name == "_GRAPH_BUILDERS":
        return dict(_extensions.graph_builders())
    if name in ("build_appointment_graph", "build_payment_collection_graph"):
        _extensions.load_builtin_extensions()
        for builder in _extensions.graph_builders().values():
            if builder.__name__ == name:
                return builder
    raise AttributeError(name)


# ── generic definition interpreter: DB-authored node/edge graphs ─────────────
#
# Workflows designed in the Studio builder (Workflow.nodes/edges JSON) execute
# here. An intent route "workflow:<name>" is resolved against the bot's saved
# workflows first (by id, slugified name, or exact name); graph builders
# registered by extensions (reference flows, tenant-specific graphs) remain
# as fallbacks so those flows keep working.
#
# Node kinds: start, message (speak & continue), ask (collect a variable via
# entity extraction), intent (branch on the caller's next utterance using edge
# labels), condition (branch on a collected variable), api (audited action —
# executed via the configured connection where wired, otherwise recorded and
# routed through its success edge), knowledge (answer from the tenant KB),
# handover (escalate & finish), end (finish). Unknown kinds pass through.

_MAX_NODE_STEPS = 30
_MAX_ASK_RETRIES = 2
_ELSE_LABELS = ("else", "other", "default", "fallback", "no match", "otherwise")


def slugify_workflow_name(name: str) -> str:
    """"Payment plan journey" → payment_plan_journey (route-string form)."""
    return re.sub(r"_+", "_", re.sub(r"[^a-z0-9]+", "_", (name or "").lower())).strip("_")


# Definition lookups run on EVERY workflow turn (via to_thread) — a short
# in-process TTL cache keeps the per-turn cost at a dict hit instead of a
# control-plane query. Staleness is bounded by the TTL only (a saved edit
# shows up within 30 s); no cross-process invalidation by design.
_DEFINITION_CACHE_TTL_SECONDS = 30.0
_definition_cache: dict[tuple, tuple[float, dict | None]] = {}
_definition_cache_lock = threading.Lock()


def invalidate_workflow_definitions(
    tenant_id: str | None = None, bot_id: str | None = None,
) -> int:
    """Drop cached definitions for a bot (or a tenant, or everything).

    Same-process only: the control-plane API calls this after a workflow
    save so its own chat tester runs the new definition on the next turn
    instead of up to 30 s later. Other processes (the voice runtime) still
    rely on the TTL. Returns the number of entries removed.
    """
    with _definition_cache_lock:
        doomed = [
            key for key in _definition_cache
            if (tenant_id is None or key[0] == tenant_id)
            and (bot_id is None or key[1] == bot_id)
        ]
        for key in doomed:
            del _definition_cache[key]
    return len(doomed)


def pinned_version_for(
    workflow_id: str, current_version: int, pinned_versions: dict | None,
) -> int | None:
    """The revision a release pins for ``workflow_id`` when it differs from
    the latest save; None when the latest save IS the pinned one (or nothing
    is pinned). Invalid pins are ignored — a bad value must never fail a call."""
    if not pinned_versions:
        return None
    try:
        pinned = int(pinned_versions.get(workflow_id))  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return None
    if pinned <= 0 or pinned == int(current_version or 0):
        return None
    return pinned


def _pinned_snapshot(session, workflow_id: str, version: int) -> dict | None:
    """The stored revision snapshot, when the revisions table exists."""
    from sqlalchemy import select

    from shared.db.schema_features import table_exists
    from shared.models import WorkflowRevision

    if not table_exists("workflow_revisions"):
        return None
    row = session.execute(
        select(WorkflowRevision).where(
            WorkflowRevision.workflow_id == workflow_id,
            WorkflowRevision.version == version,
        )
    ).scalars().first()
    if row is None or not row.nodes:
        return None
    return {"id": row.workflow_id, "version": row.version, "name": row.name,
            "nodes": row.nodes or [], "edges": row.edges or [], "pinned": True}


def _with_named_intents(session, tenant_id: str, bot_id: str, definition: dict | None) -> dict | None:
    """``definition`` with the phrases of the intents its edges name
    (``answer_intents``); unchanged when no edge names one. A failed lookup
    leaves the authored labels: it must never fail a call."""
    try:
        codes = _answer_intents.referenced_codes(definition)
        if not codes:
            return definition
        return _answer_intents.apply(
            definition, _answer_intents.load(session, tenant_id, bot_id, codes))
    except Exception:  # noqa: BLE001 — control-plane trouble ≠ dead call
        logger.exception("intent phrases for workflow %s could not be read", (definition or {}).get("id"))
        return definition


def _graph_key(definition: dict) -> str:
    """Identity of a definition's compiled graph: its id and version, and the
    revision of the intent phrases its edges name, when any do."""
    key = f"def:{definition.get('id')}:v{definition.get('version')}"
    revision = definition.get(_answer_intents.REVISION_KEY)
    return f"{key}:i{revision}" if revision else key


def load_workflow_definition(
    tenant_id: str, bot_id: str, workflow_name: str,
    pinned_versions: dict | None = None,
) -> dict | None:
    """Saved workflow for the bot whose id/name matches the route name.

    ``pinned_versions`` ({workflow_id: version}) comes from the bot's
    published release: the pinned revision is executed when it differs from
    the latest save and its snapshot exists; otherwise the latest save runs
    (with ``pinMissing`` set so the event trail shows the drift). Sync
    (called via to_thread). Returns None when no stored workflow matches —
    the caller then falls back to the registered graph builders.
    """
    from sqlalchemy import select

    from shared.db.mysql import get_sessionmaker
    from shared.models import Workflow

    target = (workflow_name or "").strip().lower()
    if not target:
        return None

    pins_key = tuple(sorted((str(k), str(v)) for k, v in (pinned_versions or {}).items()))
    cache_key = (tenant_id, bot_id, workflow_name, pins_key)
    now = time.monotonic()
    with _definition_cache_lock:
        cached = _definition_cache.get(cache_key)
        if cached is not None and now - cached[0] < _DEFINITION_CACHE_TTL_SECONDS:
            return cached[1]

    session = get_sessionmaker()()
    try:
        # Two-phase lookup: match on the cheap id/version/name projection
        # first, then load ONLY the matching row's full definition — never
        # every version's nodes/edges JSON.
        rows = session.execute(
            select(Workflow.id, Workflow.version, Workflow.name)
            .where(
                Workflow.tenant_id == tenant_id,
                Workflow.bot_id == bot_id,
                Workflow.is_deleted.is_(False),
            )
            .order_by(Workflow.version.desc())
        ).all()
        definition: dict | None = None
        for row_id, _version, name in rows:
            if not (
                row_id == workflow_name
                or slugify_workflow_name(name) == target
                or (name or "").strip().lower() == target
            ):
                continue
            w = (
                session.execute(select(Workflow).where(Workflow.id == row_id))
                .scalars()
                .first()
            )
            if w is None or not w.nodes:
                continue  # empty definition — keep looking, as before
            definition = {
                "id": w.id,
                "version": w.version,
                "name": w.name,
                "nodes": w.nodes or [],
                "edges": w.edges or [],
            }
            pinned = pinned_version_for(w.id, w.version, pinned_versions)
            if pinned is not None:
                snapshot = _pinned_snapshot(session, w.id, pinned)
                if snapshot is not None:
                    definition = snapshot
                else:
                    logger.warning(
                        "workflow %s: release pins v%s but no revision snapshot exists — "
                        "running latest v%s", w.id, pinned, w.version,
                    )
                    definition["pinMissing"] = pinned
            break
        definition = _with_named_intents(session, tenant_id, bot_id, definition)
        definition = normalize_config_text(definition)
        with _definition_cache_lock:
            _definition_cache[cache_key] = (time.monotonic(), definition)
        return definition
    finally:
        session.close()




def _awaiting_ask_shape(node: dict | None) -> dict | None:
    """``awaitingAsk`` for the result payload: the paused ask node's expected
    answer kind and spoken options, None when the flow waits elsewhere."""
    if not isinstance(node, dict) or node.get("kind") != "ask":
        return None
    variable = str(_node_config(node).get("variable") or node.get("id"))
    shape = ask_answer_shape(node, variable)
    if _identity_confirmation_values(node) is not None:
        return {**shape, "kind": "yes_no", "options": ["yes", "no"],
                "confirmationRole": "identity"}
    return shape


def _identity_confirmation_values(node: dict | None) -> dict | None:
    """Only an explicitly authored identity ask accepts a semantic outcome."""
    if not isinstance(node, dict) or node.get("kind") != "ask":
        return None
    config = _node_config(node)
    values = config.get("confirmationValues")
    if (config.get("confirmationRole") != "identity"
            or not str(config.get("variable") or "").strip()
            or not isinstance(values, dict)):
        return None
    if any(not isinstance(values.get(key), str) or not values[key].strip()
           for key in ("confirmed", "denied")):
        return None
    return ({key: values[key] for key in ("confirmed", "denied")}
            if values["confirmed"] != values["denied"] else None)


def _awaiting_edges(definition: dict | None, node: dict | None) -> list[dict] | None:
    """``awaitingEdges`` for the result payload: the paused INTENT hub's
    non-else edges as ``{"tokens": [...], "signals": [...]}`` in authored
    order, None when the flow waits elsewhere. The brain's deterministic short
    answers read them: a yes/no needs an edge carrying that signal, an
    option-like reply ("aaj", "wireline") must equal one edge's token."""
    if not isinstance(node, dict) or node.get("kind") != "intent":
        return None
    node_id = str(node.get("id"))
    ids = {str(n.get("id")) for n in (definition or {}).get("nodes") or []}
    edges = [
        e for e in (definition or {}).get("edges") or []
        if str(e.get("from") or "") == node_id and str(e.get("to") or "") in ids
    ]
    return [
        {"tokens": list(tokens), "signals": sorted(signals)}
        for _edge, tokens, signals in _edge_meta(edges) if tokens
    ]


def _awaiting_edge_signals(definition: dict | None, node: dict | None) -> list[str] | None:
    """``awaitingSignals`` for the result payload: the semantic signals the
    outgoing edges of the paused INTENT hub carry (sorted), None when the
    flow waits elsewhere. The brain reads a hub with an affirm and a refusal
    edge as a yes/no question for its deterministic short answers."""
    if not isinstance(node, dict) or node.get("kind") != "intent":
        return None
    node_id = str(node.get("id"))
    ids = {str(n.get("id")) for n in (definition or {}).get("nodes") or []}
    edges = [
        e for e in (definition or {}).get("edges") or []
        if str(e.get("from") or "") == node_id and str(e.get("to") or "") in ids
    ]
    return sorted({s for _edge, _tokens, signals in _edge_meta(edges) for s in signals})


# ── semantic answer options of an intent hub ────────────────────────────────
# Edge labels and capture patterns are word lists: they recognise the answers
# their author thought of. ``answerOptions`` (opt-in per intent node) names
# what each possible answer MEANS instead:
#
#     "answerOptions": [
#         {"id": "yes", "meaning": "wants the visit", "to": "n_redispatch",
#          "signal": "affirm"},
#         {"id": "no", "meaning": "does not want service", "to": "m_end_no",
#          "signal": "refusal"},
#         {"id": "later", "meaning": "wants it at a later date", "to": "n_when"}
#     ]
#
# The engine routes a plain yes or no to the first option with the matching
# ``signal``, with or without a decision. For other answers the decision model
# can name the option by meaning (``option_override``). Authored labels and
# captures stay as the fallback for a turn the model did not judge.
_OPTION_SIGNALS = {"affirm": "yes", "refusal": "no"}
_MAX_OPTION_MEANING_CHARS = 200
# Reactions ("hello", "thank you") a hub with ``answerOptions`` answers by
# asking again before it takes its authored else edge.
_MAX_UNANSWERED_OPTION_TURNS = 2
# Replies the decision judged to be no answer that such a hub hands to the
# brain (it answers them in context and the question is asked once more)
# before the hub's else edge takes over. ``answerMaxMisses`` on the node
# overrides it: a clarification hub that is already the second wording of a
# question declares 0.
_DEFAULT_OPTION_MISSES = 1
# Replies up to this many words keep the authored labels as their reader when
# the decision chose no option.
_SHORT_REPLY_WORDS = 3


def _option_misses_allowed(node: dict | None) -> int:
    value = _node_config(node or {}).get("answerMaxMisses")
    if isinstance(value, bool) or not isinstance(value, int):
        return _DEFAULT_OPTION_MISSES
    return max(0, min(value, 3))


def _answer_options(node: dict | None, node_ids) -> dict[str, dict]:
    """``{id: {"id", "meaning", "to", "signal"}}`` of an intent hub's valid
    ``answerOptions`` in authored order; {} when it declares none. An entry
    without an id, a meaning or an existing target is ignored."""
    if not isinstance(node, dict) or node.get("kind") != "intent":
        return {}
    raw = _node_config(node).get("answerOptions")
    if not isinstance(raw, list):
        return {}
    options: dict[str, dict] = {}
    for entry in raw:
        if not isinstance(entry, dict):
            continue
        option_id = str(entry.get("id") or "").strip()
        meaning = " ".join(str(entry.get("meaning") or "").split())
        target = str(entry.get("to") or "").strip()
        if not option_id or not meaning or target not in node_ids or option_id in options:
            continue
        signal = str(entry.get("signal") or "").strip().lower()
        options[option_id] = {
            "id": option_id, "meaning": meaning[:_MAX_OPTION_MEANING_CHARS],
            "to": target, "signal": signal if signal in _OPTION_SIGNALS else None,
            # ``notOnQuestion``: never taken on a reply that is itself a
            # question ("why do you keep calling?" asks; it does not tell the
            # bot to stop). The question is answered and the hub keeps waiting.
            "not_on_question": entry.get("notOnQuestion") is True,
        }
    return options


# Labels are word lists in the languages their author wrote them in (Hindi
# and English, say). A reply in another of the bot's languages matches none
# of them and took the else edge: on DEMO (2026-12-21) a Telugu "no, the
# address is not correct" at an address check went on to ask for the visit
# date, though the decision model had read it right. For a caller whose
# script a hub's labels are not written in, each edge is an answer option
# whose meaning is its own label's words, so the decision model can name it
# in any language, as for a hub that declares ``answerOptions``. A hub that
# declares options, or whose labels are written in the caller's script, is
# read exactly as before.

def _caller_letters(lang: str) -> str:
    """Regex class body of the letters ``lang`` is written in; "" for a
    language written in Latin letters or one without a pack."""
    pack = _lang.get((lang or "").split("-")[0].lower())
    if pack is None:
        return ""
    if pack.letters:
        return pack.letters
    written_in = _lang.get(pack.script) if pack.script else None
    return written_in.letters if written_in is not None else ""


_OFFER_LANGS = ("te", "kn", "ta", "ml", "gu")
_MAX_INFERRED_OPTIONS = 16


def _edge_options(node, edges, node_ids, lang):
    if not node or _answer_options(node, node_ids):
        return {}
    return _infer_options(node, _edge_meta(edges), node_ids, lang.split("-")[0].lower())


def _infer_options(node, meta, ids, code, blocked=None):
    config = _node_config(node)
    if (node.get("kind") != "intent" or code not in _OFFER_LANGS
            or config.get("elseIsAnswer") or config.get("semanticCapture")):
        return {}
    rows = [(edge, tokens, signals) for edge, tokens, signals in meta
            if tokens and edge.get("to") in ids]
    # Fall back to the complete literal matcher, never a partial menu.
    if not rows or len(rows) > _MAX_INFERRED_OPTIONS:
        return {}
    local = re.compile(f"[{_caller_letters(code)}]+")
    local_words = [
        (edge["to"], {word for token in tokens for word in local.findall(token)
                      if any(c.isalpha() for c in word)})
        for edge, tokens, _ in rows
    ]
    word_owners = {}
    for target, words in local_words:
        for word in words:
            word_owners.setdefault(word, set()).add(target)
    if all(any(len(word_owners[word]) == 1 for word in words) for _, words in local_words):
        return {}
    owners = {}
    for edge, tokens, _ in rows:
        for token in tokens:
            owners.setdefault(token.casefold(), set()).add(edge["to"])
    keys = [str(edge.get("id") or "").strip() for edge, _, _ in rows]
    counts = Counter(k.casefold() for k in keys)
    options = {}
    meanings = {}
    vocabularies = {}
    ambiguous = _ambiguous(meta) if blocked is None else blocked
    for index, (edge, tokens, signals) in enumerate(rows):
        key = keys[index]
        if (not re.fullmatch(r"[A-Za-z0-9_-]{1,32}", key)
                or key.lower() in ("null", "none") or counts[key.casefold()] > 1):
            key = f"pick_{index}"
            while key in counts:
                key += "_"
        vocabulary = frozenset(t.casefold() for t in tokens)
        if vocabularies.setdefault(vocabulary, edge["to"]) != edge["to"]:
            return {}
        words = sorted(dict.fromkeys(tokens), key=lambda t: len(owners[t.casefold()]))
        meaning = ("says: " + "; ".join(words[:10]))[:_MAX_OPTION_MEANING_CHARS]
        if meanings.setdefault(meaning.casefold(), edge["to"]) != edge["to"]:
            return {}
        unique = [name for name in _OPTION_SIGNALS if name in signals and name not in ambiguous]
        options[key] = dict(id=key, meaning=meaning, to=edge["to"], edge=edge, signals=unique,
                            signal=next(iter(unique), None), not_on_question=True)
    return options


def _ambiguous(meta):
    return {name for name in _OPTION_SIGNALS
            if len({e["to"] for e, _, signals in meta if name in signals}) > 1}


def _hub_edges(definition: dict | None, node: dict | None) -> tuple[list[dict], set[str]]:
    node_id = str((node or {}).get("id"))
    ids = {str(n.get("id")) for n in (definition or {}).get("nodes") or []}
    edges = [
        e for e in (definition or {}).get("edges") or []
        if str(e.get("from") or "") == node_id and str(e.get("to") or "") in ids
    ]
    return edges, ids


def _hub_fields(graph, node, language):
    if node and node.get("kind") == "intent" and hasattr(graph, "hub_fields"):
        return graph.hub_fields(str(node["id"]), (language or "").split("-")[0].lower())
    return dict(awaitingSignals=None, awaitingEdges=None, awaitingOptions=None, awaitingPlainYes=None)


def _awaiting_plain_yes(definition: dict | None, node: dict | None, lang: str = "") -> str | None:
    """``awaitingPlainYes`` for the result payload: how a hub with answer
    options reads a plain yes — "agreement" (it proposes something, so "ठीक
    है" / "ok" agree) or "explicit" (only yes / haan / ji do); None when the
    hub declares no options."""
    if _awaiting_options(definition, node, lang) is None:
        return None
    return "agreement" if _node_config(node or {}).get("answerAgreementWords") is True else "explicit"


def _closing_followups(definition: dict | None) -> int | None:
    """``closingFollowups`` of the definition's start node: how many replies
    the delivery layer may give after this flow's closing line before it ends
    the call. None (not declared) leaves the delivery layer's default."""
    start = next(
        (n for n in (definition or {}).get("nodes") or [] if n.get("kind") == "start"), None)
    value = _node_config(start or {}).get("closingFollowups")
    if isinstance(value, bool) or not isinstance(value, int):
        return None
    return max(0, value)


def _consent_declarations(definition: dict | None) -> dict:
    """``consentGate`` (a handover step declares ``consent``) and
    ``closeFinal`` (the start node declares ``finalClose``) for the result
    payload: {} for a flow that declares neither, so every other flow's
    result is what it was.

    ``closeFinal`` carries the words with which a caller asks for the
    transfer in this flow (the specific words of every connection into a
    consent handover): after a final closing line only such a request may
    bring the call back, and it is confirmed before anything is transferred.
    """
    nodes = (definition or {}).get("nodes") or []
    ids = {str(node.get("id")) for node in nodes}
    gated = {
        str(node.get("id")) for node in nodes
        if node.get("kind") == "handover" and _consent.rule(_node_config(node), ids)
    }
    found: dict = {"consentGate": True} if gated else {}
    confirming: set[str] = set()

    def request_words(*, with_confirming: bool) -> list[str]:
        return sorted({
            token
            for edge, tokens, _ in _edge_meta([
                e for e in (definition or {}).get("edges") or []
                if str(e.get("to")) in gated and (with_confirming or str(e.get("from")) not in confirming)])
            for token in tokens
            if _specific_answer_token(token) and not _bare_yes_no_token(token, allow_short=True)
        })

    if gated:
        confirming = {
            _consent.rule(_node_config(node), ids)["confirm"] for node in nodes if str(node.get("id")) in gated
        }
        # ``consentConfirm``: the steps that ask the confirming question.
        # ``consentWords``: every word with which a caller asks for the
        # transfer or tells the bot to go ahead with it.
        found["consentConfirm"] = sorted(confirming)
        found["consentWords"] = request_words(with_confirming=True)
    start = next((node for node in nodes if node.get("kind") == "start"), None)
    if _node_config(start or {}).get("finalClose") is True:
        # Not the words of the confirming question's own connections: its
        # one-word go-ahead ("करो") answers that question and nothing else,
        # and after a goodbye it is part of any sentence ("बाद में कॉल करो").
        found["closeFinal"] = {"requestWords": request_words(with_confirming=False)}
    return found


# Call-control requests a flow may answer with its own closing, and the start
# node key that names where: a "do not call me again" then ends on the flow's
# authored line and outcome instead of the delivery layer's generic one.
_CALL_CONTROL_KEYS = {"do_not_call": "doNotCallNode"}


def _call_control_target(definition: dict | None, control: str | None) -> str | None:
    """The node at which this flow itself answers the call-control request
    ``control`` (opt-in, start node config); None when it declares none or
    names a node that does not exist."""
    key = _CALL_CONTROL_KEYS.get(str(control or ""))
    if key is None:
        return None
    nodes = (definition or {}).get("nodes") or []
    start = next((n for n in nodes if n.get("kind") == "start"), None)
    target = str(_node_config(start or {}).get(key) or "").strip()
    return target if target and any(str(n.get("id")) == target for n in nodes) else None


def _awaiting_options(definition: dict | None, node: dict | None, lang: str = "") -> list[dict] | None:
    """``awaitingOptions`` for the result payload: the paused intent hub's
    answer options as ``{"id", "meaning"}`` in authored order (read from its
    edges for a caller of another script, ``_edge_options``), None when it
    has none or the flow waits elsewhere. The brain offers them to the
    decision model and returns the chosen id with the next turn."""
    edges, ids = _hub_edges(definition, node)
    options = _answer_options(node, ids) or _edge_options(node, edges, ids, lang)
    if not options:
        return None
    return [{"id": o["id"], "meaning": o["meaning"]} for o in options.values()]


# Nodes that pause the flow for the caller: the walk below stops at them.
_PAUSING_KINDS = frozenset({"ask", "intent", "end", "handover"})
_EXACT_AHEAD_MAX_NODES = 12


def _exact_wording_ahead(definition: dict | None, node: dict | None) -> bool:
    """``awaitingExactAhead`` for the result payload: whether a node the flow
    can speak next — from the paused node's edges through any chain of
    non-pausing nodes up to the next pause — is an exact-wording line
    (response mode ``exact``) or carries an approved compliance wording
    (``{{…}}``). The brain plays no early acknowledgement in front of one."""
    if not isinstance(node, dict) or not definition:
        return False
    nodes = {str(n.get("id")): n for n in definition.get("nodes") or [] if n.get("id")}
    edges_from: dict[str, list[str]] = {}
    for edge in definition.get("edges") or []:
        edges_from.setdefault(str(edge.get("from") or ""), []).append(str(edge.get("to") or ""))
    frontier, seen = list(edges_from.get(str(node.get("id")), [])), set()
    while frontier and len(seen) < _EXACT_AHEAD_MAX_NODES:
        node_id = frontier.pop(0)
        if node_id in seen or node_id not in nodes:
            continue
        seen.add(node_id)
        nxt = nodes[node_id]
        config = _node_config(nxt)
        if str(config.get("responseMode") or "").lower() == RESPONSE_MODE_EXACT:
            return True
        texts = [config.get(key) for key in ("question", "prompt", "text")]
        texts += list((config.get("textByLanguage") or {}).values()) if isinstance(config.get("textByLanguage"), dict) else []
        if any(isinstance(t, str) and "{{" in t for t in texts):
            return True
        if nxt.get("kind") not in _PAUSING_KINDS:
            frontier.extend(edges_from.get(node_id, []))
    return False


@dataclass(frozen=True)
class PreparedExtraction:
    """A semantic extraction started before the turn reached the workflow:
    the key of its inputs and the task computing it."""

    key: str
    task: asyncio.Task


def _semantic_extraction_kwargs(
    definition: dict | None, provider, previous: dict, *, reset_state: bool,
    initial_slots: dict | None, user_text: str, history, language: str | None,
) -> dict | None:
    """The semantic provider's ``extract`` arguments for one turn, or None
    when the definition runs no LLM extraction for this language."""
    if provider is None or not provider.llm_extraction_enabled(definition, language or ""):
        return None
    prior = {} if reset_state else previous
    pending = next((n for n in definition.get("nodes") or []
                    if n.get("id") == prior.get("awaiting")), {})
    return {
        "text": user_text,
        "slots": provider.canonical_slots(dict(initial_slots or prior.get("slots") or {})),
        "pending_question": _node_text(pending, "question", "prompt", "text", fallback_label=False),
        "pending_variable": _pending_variable(pending),
        "joint_variables": [str(v) for v in (_node_config(pending).get("jointYesNo") or [])],
        "history": history,
        "language": language or "",
    }


def _extraction_key(kwargs: dict) -> str:
    return json.dumps(kwargs, ensure_ascii=False, sort_keys=True, default=str)


def _pending_variable(node: dict) -> str:
    """The slot the pending node collects: an ask's ``variable``, or — for an
    ``elseIsAnswer`` hub that opted into ``semanticCapture`` — its
    ``captureVariable``, so the semantic-slots provider knows which free-text
    answer this turn is."""
    config = _node_config(node)
    variable = str(config.get("variable") or "").strip()
    if not variable and config.get("semanticCapture"):
        variable = str(config.get("captureVariable") or "").strip()
    return variable


def _capture_max_retries(config: dict) -> int:
    """How many times a ``semanticCapture`` hub asks again when the provider
    finds no usable value in the answer (``captureMaxRetries``, default 2)."""
    try:
        return max(0, min(int(config.get("captureMaxRetries", 2)), 5))
    except (TypeError, ValueError):
        return 2


# ── ``elseAnswerGuard``: which words an else-is-answer hub does NOT take ────
#
# An ``elseIsAnswer`` hub reads any unrecognised reply as the free-form value
# it asked for (a city, a name) and takes its else edge. That is right for
# "Meerut" and wrong for "hmm, I really don't know", for a sentence about
# something else, and for words the flow's author knows are not a value at
# this step: each of those was recorded as the city and, where the else edge
# leads to a handover, transferred to a person (production 2026-12-23).
# A hub opts in with ``elseAnswerGuard: true`` or a mapping:
#   expects         "place": the reply must NAME a place. The place is read
#                   from the sentence ("I am from New Delhi" -> New Delhi,
#                   "Delhi se nahi, Jaipur se" -> Jaipur) and only that is
#                   recorded; a reply that names none is not an answer
#                   (shared.orchestration.lang.place_answers)
#   maxWords        longest reply that can be a value (default 6); with
#                   ``expects`` the longest value (default 3)
#   notValues       words or phrases that are not a value at this step
#   rejectReply / rejectReplyByLanguage   the fixed re-ask for such a reply
#   maxRejects      how many times that re-ask is spoken (default 2)
#   fallbackTo      the node taken after that (one of the hub's own edges)
#   routes          {reason: node}: where a reply said INSTEAD of an answer
#                   goes ("callback", "busy", "refusal", "cannot_hear"); the
#                   node must be the target of one of the hub's own edges
# Whatever the options, a request to be called another time, "I am busy",
# "I cannot hear you" and a refusal to say are never the value and never
# take the else edge. A hub without the option behaves exactly as before.
_GUARD_DEFAULT_MAX_WORDS = 6
_GUARD_EXPECTS_PLACE = "place"
_NON_ANSWER_REASONS = frozenset({"callback", "busy", "refusal", "cannot_hear"})


def _else_answer_guard(config: dict) -> dict | None:
    raw = config.get("elseAnswerGuard")
    if raw is True:
        return {}
    return raw if isinstance(raw, dict) else None


def _guard_words(text: str) -> list[str]:
    return _lang.spoken_words(text)


def _guard_expects_place(guard: dict) -> bool:
    return str(guard.get("expects") or "").strip().lower() == _GUARD_EXPECTS_PLACE


def _guard_limit(guard: dict, default: int) -> int:
    try:
        return int(guard.get("maxWords", default))
    except (TypeError, ValueError):
        return default


def _guard_not_a_value(guard: dict, text: str) -> bool:
    spoken = " " + " ".join(_guard_words(text)) + " "
    for entry in guard.get("notValues") or ():
        phrase = " ".join(_guard_words(str(entry)))
        if phrase and f" {phrase} " in spoken:
            return True
    return False


def _else_answer_reading(config: dict, text: str) -> tuple[str, str | None]:
    """``(value, reason)``: the value this hub's else edge records for
    ``text``, or why ``text`` is not one. A hub without the guard records
    the words as they were said."""
    guard = _else_answer_guard(config)
    if guard is None:
        return text, None
    from shared.orchestration.lang import place_answers
    from shared.orchestration.unfinished import unsure_only

    if not _guard_words(text):
        return "", "empty"
    if unsure_only(text):
        return "", "unsure"
    instead = place_answers.non_answer(text)
    if instead:
        return "", instead
    if _guard_expects_place(guard):
        limit = _guard_limit(guard, place_answers.DEFAULT_MAX_PLACE_WORDS)
        reading = place_answers.read_place(
            text, max_words=limit if limit > 0 else place_answers.DEFAULT_MAX_PLACE_WORDS)
        if not reading.value:
            return "", reading.reason
        if _guard_not_a_value(guard, reading.value):
            return "", "not_a_value"
        return reading.value, None
    limit = _guard_limit(guard, _GUARD_DEFAULT_MAX_WORDS)
    if limit > 0 and len(_guard_words(text)) > limit:
        return "", "too_long"
    if _guard_not_a_value(guard, text):
        return "", "not_a_value"
    return text, None


def _else_answer_rejected(config: dict, text: str) -> str | None:
    """Why ``text`` is not a value for this hub's else edge, or None."""
    return _else_answer_reading(config, text)[1]


def _guard_route(guard: dict, reason: str, out_edges: list[dict]) -> dict | None:
    """The hub's own edge to the node authored for ``reason``, if any."""
    routes = guard.get("routes")
    target = str(routes.get(reason) or "").strip() if isinstance(routes, dict) else ""
    if not target:
        return None
    return next((edge for edge in out_edges if str(edge.get("to")) == target), None)


def _capture_named_place(node: dict, text: str, slots: dict, audit: list, node_id: str,
                         why: str, chosen: dict, else_edge: dict | None) -> None:
    """A hub that expects a place records the place the caller named also
    when one of its listed edges took the reply ("Nahi, Delhi se nahi Jaipur
    se" on an edge that lists Jaipur): the else edge is not the only way a
    place is said. Only on the way the else edge leads, so that a request for
    a callback or a person records nothing."""
    config = _node_config(node)
    guard = _else_answer_guard(config)
    capture = str(config.get("captureVariable") or "").strip()
    if guard is None or not capture or not _guard_expects_place(guard) or why.startswith("else_answer"):
        return
    if else_edge is None or str(chosen.get("to")) != str(else_edge.get("to")):
        return
    from shared.orchestration.lang import place_answers

    if place_answers.non_answer(text):
        return
    reading = place_answers.read_place(
        text, max_words=_guard_limit(guard, place_answers.DEFAULT_MAX_PLACE_WORDS) or 0)
    if reading.value and not _guard_not_a_value(guard, reading.value):
        slots[capture] = reading.value
        audit.append({"action": "place_captured", "node": node_id, "variable": capture,
                      "target": str(chosen.get("to"))})


def _hub_answering_the_opening(start: str | None, nodes_by_id: dict, edges_from: dict) -> str | None:
    """The intent hub directly after the start node, when its author said
    that the call's opening line asks its question (``answersOpening``)."""
    edges = edges_from.get(start, []) if start else []
    if len(edges) != 1:
        return None
    hub = nodes_by_id.get(str(edges[0].get("to")))
    if hub and hub.get("kind") == "intent" and _node_config(hub).get("answersOpening") is True:
        return str(hub.get("id"))
    return None


def _opening_questions_enter(definition: dict | None) -> bool:
    """The flow's first hub answers the call's opening line (``answersOpening``)
    and its author also said ``answersOpeningQuestions``: a question about the
    call asked as the first reply ("who is this?", "where are you calling
    from?") is to be read by that hub's edges, like any other first reply,
    instead of being answered before the flow has started. Absent or anything
    but True: False, and nothing changes for the flow."""
    nodes = [n for n in (definition or {}).get("nodes") or [] if isinstance(n, dict)]
    start = next((n for n in nodes if n.get("kind") == "start"), None) or next(iter(nodes), None)
    if start is None:
        return False
    nodes_by_id = {str(n.get("id")): n for n in nodes}
    edges_from: dict[str, list[dict]] = {}
    for edge in (definition or {}).get("edges") or []:
        if isinstance(edge, dict):
            edges_from.setdefault(str(edge.get("from")), []).append(edge)
    hub = _hub_answering_the_opening(str(start.get("id")), nodes_by_id, edges_from)
    return hub is not None and _node_config(nodes_by_id[hub]).get("answersOpeningQuestions") is True


def _guard_max_rejects(guard: dict) -> int:
    try:
        return max(0, min(int(guard.get("maxRejects", 2)), 5))
    except (TypeError, ValueError):
        return 2


def _guard_reply(guard: dict, lang: str) -> str:
    by_language = guard.get("rejectReplyByLanguage")
    base = (lang or "").split("-")[0].lower()
    if isinstance(by_language, dict):
        for key in (lang, base):
            value = by_language.get(key) if key else None
            if isinstance(value, str) and value.strip():
                return value.strip()
    value = guard.get("rejectReply")
    return value.strip() if isinstance(value, str) and value.strip() else ""


def _capture_clarification(config: dict, lang: str) -> str:
    """The re-ask spoken when a ``semanticCapture`` hub's answer carried no
    usable value: ``captureClarificationByLanguage[<base language>]`` or the
    plain ``captureClarification``; '' when neither is authored."""
    by_language = config.get("captureClarificationByLanguage")
    base = (lang or "").split("-")[0].lower()
    if isinstance(by_language, dict):
        for key in (lang, base):
            value = by_language.get(key) if key else None
            if isinstance(value, str) and value.strip():
                return value.strip()
    value = config.get("captureClarification")
    return value.strip() if isinstance(value, str) and value.strip() else ""


def _node_text(node: dict, *keys: str, fallback_label: bool = True) -> str:
    config = _node_config(node)
    for key in keys:
        value = config.get(key)
        if isinstance(value, str) and value.strip():
            return value.strip()
    return str(node.get("label") or "").strip() if fallback_label else ""


def _localized_node_prompt(node: dict, language: str) -> str | None:
    """Keep a paused workflow question in the caller's conversation language."""
    locale = (language or "en").split("-")[0].lower()
    translated = (_node_config(node).get("textByLanguage") or {}).get(locale)
    if isinstance(translated, str) and translated.strip():
        return translated.strip()
    return _node_text(node, "question", "prompt", "text", fallback_label=False) or None


def _exact_prompt(node: dict | None) -> bool:
    """Whether the step itself must be spoken exactly as authored (the reply
    of a turn can hold other steps, with other rules)."""
    mode = _node_config(node or {}).get("responseMode")
    return str(mode or "").strip().lower() == RESPONSE_MODE_EXACT


def _prompt_by_language(
    node: dict | None, given: str | None, language: str, confirming: str | None = None,
) -> dict[str, dict[str, str]]:
    """The waiting step's question as it is authored per language, for a
    call whose language changes while the step waits: ``short`` (the forms
    it is asked again in) and ``text`` (its full texts), each by language
    and under "" for a language the step has nothing for. Empty when
    ``given`` is not the step's own question for ``language``.

    While a value read back is being confirmed, ``confirming`` is that
    question: it stands for the step's full texts, which ask for the value."""
    if not node:
        return {}
    config = _node_config(node)

    def authored(key: str) -> dict[str, str]:
        # A key the engine reaches is a bare lower-case language.
        values = config.get(key) if isinstance(config.get(key), dict) else {}
        return {
            locale: text.strip() for locale, text in values.items()
            if isinstance(locale, str) and locale.isalpha() and locale.islower()
            and isinstance(text, str) and text.strip()
        }

    short, text = authored("resumePromptByLanguage"), authored("textByLanguage")
    if confirming:
        text = {}
    general = {
        "short": _localized_resume_prompt(node, "zxx", None),
        "text": confirming or _localized_node_prompt(node, "zxx"),
    }
    own = _localized_resume_prompt(node, language, confirming or _localized_node_prompt(node, language))
    if own != given:
        return {}
    return {
        "short": {**short, **({"": general["short"]} if general["short"] else {})},
        "text": {**text, **({"": general["text"]} if general["text"] else {})},
    }


def _localized_resume_prompt(node: dict, language: str, fallback: str | None) -> str | None:
    """An authored short pending question; initial speech remains unchanged."""
    config = _node_config(node)
    translations = config.get("resumePromptByLanguage")
    locale = (language or "en").split("-")[0].lower()
    translated = translations.get(locale) if isinstance(translations, dict) else None
    if isinstance(translated, str) and translated.strip():
        return translated.strip()
    authored = config.get("resumePrompt")
    return authored.strip() if isinstance(authored, str) and authored.strip() else fallback


_AUTHORED_BY_LANGUAGE = ("textByLanguage", "resumePromptByLanguage", "unmatchedReplyByLanguage")


def _authored_for_language(definition: dict | None, reply: str, language: str) -> dict[str, list[str]]:
    """The parts of ``reply`` that are a step's own wording for ``language``,
    under that language: an entry the step authors for it (its text, the
    question of that text as it is asked again, its short form, its reply to
    an answer it could not place). They are the author's words for this
    caller, with the loan words and brand names the author chose, and are
    spoken as written. Longest first; empty when the reply holds none."""
    locale = (language or "").split("-")[0].lower()
    if not reply or not locale:
        return {}
    found: set[str] = set()
    for node in (definition or {}).get("nodes") or []:
        config = _node_config(node)
        for key in _AUTHORED_BY_LANGUAGE:
            entries = config.get(key)
            entry = entries.get(locale) if isinstance(entries, dict) else None
            if not isinstance(entry, str) or not entry.strip():
                continue
            found.add(entry.strip())
            if key == "textByLanguage":
                # Asked again, a step is its last question sentence.
                question = _short_question(entry, language)
                if question in entry:
                    found.add(question)
    parts = sorted((part for part in found if part in reply), key=len, reverse=True)
    return {locale: parts} if parts else {}


def _drop_extraction_ahead(ahead: "asyncio.Future | None") -> None:
    """An extraction started ahead for a turn the graph will not read."""
    if ahead is None:
        return

    def cancel_prepared(task: asyncio.Future) -> None:
        if not task.cancelled() and task.exception() is None and task.result() is not None:
            task.result().task.cancel()

    ahead.add_done_callback(cancel_prepared)
    ahead.cancel()


def _edge_tokens(label: str) -> list[str]:
    return [t.strip().lower() for t in re.split(r"[/,|]", label or "") if t.strip()]


_SENTENCE_SPLIT = re.compile(r"(?<=[" + re.escape(_lang.sentence_terminators()) + r"])\s+")
_MAX_REASK_CHARS = 160


def _short_question(base: str, lang: str = "") -> str:
    """The re-askable core of a node's text: its last question sentence."""
    sentences = [s.strip() for s in _SENTENCE_SPLIT.split(base or "") if s.strip()]
    if not sentences:
        return canned("wf_more_detail", lang)
    question = next(
        (s for s in reversed(sentences) if s.endswith("?")), sentences[-1]
    )
    if len(question) > _MAX_REASK_CHARS:
        return canned("wf_more_detail", lang)
    return question


# ── semantic edge selection for intent nodes ────────────────────────────────
# A user turn advances an intent node ONLY when the node actually supports
# what the caller said: an edge whose label carries the same semantic signal
# (hardship edge for a hardship statement), or a literal token match. A
# complaint/question/hardship the node has NO edge for never advances the
# graph — the turn is reported as off-script so the caller gets a grounded
# contextual reply while the workflow stays at the same node. The old
# behavior (retry once, then blindly follow the FIRST edge) is gone: it made
# every unrecognized utterance walk the script sequentially.

# Signals that talk ABOUT the conversation (or ask something) rather than
# answering the pending question — never advanced by literal keyword luck.
# hold ("ek minute ruko") is off-script everywhere: a free-text ask must not
# store it as the answer, a hub must not advance on it, and it is never an
# entry signal — the node simply waits for the caller to come back.
# Flow-answer signals that may still advance via literal tokens when no edge
# declares the signal explicitly (the author spelled the words out instead).
_LITERAL_FALLBACK_SIGNALS = _signals.names_where("literal_fallback")
# Signals meaningful enough that the utterance which TRIGGERED the workflow
# should be consumed by its first intent node instead of being ignored (a
# bare confirmation is not — it answered the greeting, not the first rung).
_ENTRY_SIGNALS = _signals.names_where("entry")
_COMPATIBLE_SIGNALS = _signals.compatible_map()


# token → signal for the classifier table it was computed with. A token's
# signal depends on the token and that table alone; registering a signal pack
# replaces the table (``signals.register`` clears its cache), and the memo is
# dropped with it, so a pack registered later is honoured.
_TOKEN_SIGNALS: dict[str, str | None] = {}
_TOKEN_SIGNALS_TABLE: object = None
_TOKEN_SIGNALS_MAX = 200_000


def _token_signals() -> dict[str, str | None]:
    """The process-wide token → signal memo for the current classifier table.

    Filled from the event loop and from graph-build threads: single dict
    reads and writes only, so the worst a race does is classify one token
    twice."""
    global _TOKEN_SIGNALS, _TOKEN_SIGNALS_TABLE
    table = _signals.compiled()
    if table is not _TOKEN_SIGNALS_TABLE or len(_TOKEN_SIGNALS) > _TOKEN_SIGNALS_MAX:
        _TOKEN_SIGNALS = {}
        _TOKEN_SIGNALS_TABLE = table
    return _TOKEN_SIGNALS


def _edge_meta(
    edges: list[dict], signal_of: dict[str, str | None] | None = None,
) -> list[tuple[dict, list[str], set[str]]]:
    """(edge, non-else tokens, semantic signals its tokens carry) per edge.

    ``signal_of`` memoises the classification per distinct token; left out,
    the process-wide memo is used (:func:`_token_signals`). A token's signal
    depends on the token alone, and edge labels repeat the same answer
    tokens heavily: a 1,059-edge workflow carries ~51,750 tokens of which
    ~2,870 are distinct. Classifying each occurrence ran ~600k regex
    searches ON the event loop the first time a process used a workflow
    version (2.5-3.4 s on the first call after every restart or workflow
    save, 2026-11): every call in that process froze for that long — audio
    stopped mid-word. The result is identical, token for token.

    The memo has to outlive one graph build: every workflow turn that pauses
    at an intent hub reports that hub's edges (:func:`_awaiting_edges`), and
    classifying them afresh held the event loop for 160-600 ms per turn on a
    hub with many option tokens (2026-12-03, every other call in the process
    lost that much audio).
    """
    if signal_of is None:
        signal_of = _token_signals()
    meta = []
    for edge in edges:
        tokens = [t for t in _edge_tokens(edge.get("label", ""))
                  if t not in _ELSE_LABELS]
        signals = set()
        for token in tokens:
            if token not in signal_of:
                signal_of[token] = classify_user_signal(token)
            signal = signal_of[token]
            if signal:
                signals.add(signal)
        meta.append((edge, tokens, signals))
    return meta


# Combining marks — Devanagari vowel signs (matras), anusvara, candrabindu,
# nukta and virama. Python's ``\w`` (and therefore ``\b``) excludes them, so
# a regex word boundary "forms" in the middle of a Hindi word: "हाँ" matched
# inside "कहाँ" and "बाद में" inside "अहमदाबाद में", sending a caller who said
# their city to the callback close.
_MARK_CATEGORIES = ("Mn", "Mc", "Me")


def _is_word_char(ch: str) -> bool:
    """Unicode-aware word character: letters, digits, underscore, combining
    marks and the zero-width joiners used inside Indic conjuncts."""
    return (
        ch.isalnum()
        or ch == "_"
        or unicodedata.category(ch) in _MARK_CATEGORIES
        or ch in "\u200c\u200d"
    )


def _token_in(token: str, lowered: str) -> bool:
    """Whether the edge token occurs in the utterance starting at a word start.

    Edge tokens are authored as stems on purpose ("complet" → complete /
    completed, "chal rah" → chal raha / rahi), so the END of a match may sit
    mid-word — but its START never may: "बाद में" inside "अहमदाबाद में" is not
    the caller saying "later", and "हाँ" inside "कहाँ" is not a yes.
    """
    if not token:
        return False
    if not _is_word_char(token[0]):
        return token in lowered
    start = lowered.find(token)
    while start != -1:
        if start == 0 or not _is_word_char(lowered[start - 1]):
            return True
        start = lowered.find(token, start + 1)
    return False


def _best_token(tokens: list[str], lowered: str) -> str:
    """Longest edge token present in the utterance ("" = none). Longer tokens
    are more specific: "पैसे नहीं" (hardship) must beat "नहीं"."""
    return max((t for t in tokens if _token_in(t, lowered)), key=len, default="")


def _authored_kind(edge: dict, wanted: tuple[str, ...]) -> bool:
    """Whether the label the edge's AUTHOR wrote says it stands for one of
    the ``wanted`` kinds of reply. True for a label that was not extended
    with intent phrases (``answer_intents``): it is all the author's."""
    authored = edge.get(_answer_intents.AUTHORED_LABEL_KEY)
    if not isinstance(authored, str):
        return True
    signal_of = _token_signals()
    for token in _edge_tokens(authored):
        if token in _ELSE_LABELS:
            continue
        if token not in signal_of:
            signal_of[token] = classify_user_signal(token)
        if signal_of[token] in wanted:
            return True
    return False


def _distinct_literal(meta, lowered):
    """Rank destination-specific hits first. A shared term alone cannot confirm a guess."""
    hits = [(edge, token) for edge, tokens, _ in meta for token in tokens
            if _token_in(token, lowered)]
    owners = {}
    for edge, token in hits:
        owners.setdefault(token, set()).add(edge["to"])
    distinct = [(edge, token) for edge, token in hits if len(owners[token]) == 1]
    if distinct:
        chosen, matched = max(distinct, key=lambda hit: len(hit[1]))
        tied = len({edge["to"] for edge, t in distinct if len(t) == len(matched)}) > 1
        return chosen, matched, tied
    # Additional words may support an explicit choice or count as an unanswered statement.
    for token in sorted(owners, key=len, reverse=True):
        lowered = lowered.replace(token, " ")
    return None, "", not any(c.isalnum() for c in lowered)


def _token_score(tokens: list[str], lowered: str) -> int:
    """Length of the longest edge token present in the utterance (0 = none)."""
    return len(_best_token(tokens, lowered))


def _choose_intent_edge_detailed(
    meta: list[tuple[dict, list[str], set[str]]], text: str, signal: str | None,
    behavior: WorkflowBehavior | None = None, *, option_hub: bool = False,
) -> tuple[dict | None, str, str]:
    """Pick the outgoing edge the utterance actually supports.

    Returns (edge, reason, matched token); edge None means nothing matched
    and reason says why: "off_script" (a signal the node has no edge for —
    do not advance, let the brain answer it) or "no_match" (no signal, no
    literal match — the caller may retry or take an authored else/fallback
    edge). The matched token is "" for signal-only matches without a literal
    hit.

    ``option_hub`` (intent node config ``optionHub: true``, opt-in): the hub
    asks the caller to pick one of several options whose nodes EXPLAIN that
    option ("SMS, IVR, or shall I raise it — which would you like to know
    about?").  There, naming an option is the answer even when it is worded
    as a request or a question, and an option named in the same breath as a
    generic yes/no is the real answer:

    * a ``question`` label takes the edge of a SPECIFIC literal option token
      even when the words have a question shape — "Tell me the IVR process"
      (labelled question 0.98; "tell"/"batao" are question markers) was
      answered by the LLM from the knowledge base instead of the hub's IVR
      step (DEMO cv_cb68cbdc84a0, 2026-11-10).  A question naming no option
      ("who is the contact person?") stays off-script as before;
    * a generic ``refusal`` / ``affirm`` label that some edge supports never
      overrides a specific option token of another edge in the same
      utterance ("nahi, IVR batao" → IVR, not the decline edge); against a
      specific token of the supporting edge itself the longer token wins.
    Without the flag the behaviour is unchanged.
    """
    lowered = (text or "").lower()
    best, best_token = None, ""
    for edge, tokens, _signals in meta:
        token = _best_token(tokens, lowered)
        if len(token) > len(best_token):
            best, best_token = edge, token
    if signal:
        wanted = (signal, *_COMPATIBLE_SIGNALS.get(signal, ()))
        # An edge supports a kind of reply through its words. Words its
        # author wrote say what the edge stands for: such an edge takes a
        # reply of that kind even when none of its words is in it. Phrases
        # of the intents the edge names (``answer_intents``) are words only:
        # the kind of one of them counts when the reply holds a word of the
        # edge. A refund intent has phrases that are questions ("how long
        # does the refund take"); counted like the author's words they made
        # the refund step the answer to EVERY question the decision model
        # was late for ("my address has changed, can you send them there?",
        # LOCAL probe 2026-12-31).
        supporting = [
            (edge, token)
            for edge, tokens, signals in meta
            if any(w in signals for w in wanted)
            for token in (_best_token(tokens, lowered),)
            if token or _authored_kind(edge, wanted)
        ]
        if supporting:
            edge, token = max(supporting, key=lambda pair: len(pair[1]))
            if option_hub and signal in _GENERIC_ANSWER_SIGNALS:
                # The option the caller NAMED beats the yes/no the label
                # heard: "nahi, IVR batao" (refusal) is the IVR option, not
                # the decline edge — even though "nahi" is the longer token.
                # Against a specific token of the supporting edge itself
                # ("no, that's all"), the longer specific token wins.
                backing = {id(e) for e, _t in supporting}
                other, other_token = None, ""
                for candidate, tokens, _signals in meta:
                    if id(candidate) in backing:
                        continue
                    candidate_token = _best_token(tokens, lowered)
                    if len(candidate_token) > len(other_token):
                        other, other_token = candidate, candidate_token
                if other is not None and _specific_answer_token(other_token) and (
                    not _specific_answer_token(token) or len(other_token) > len(token)
                ):
                    return other, "token", other_token
            return edge, "signal", token
    if signal and signal not in _LITERAL_FALLBACK_SIGNALS:
        # The classifier called this a non-flow signal. Two labels yield to a
        # SPECIFIC literal edge token: 'clarify' ("हाँ, नाम पूछा था तो guard
        # बोला…" was labelled clarify by the LLM, yet "नाम पूछा" is
        # unmistakably this hub's yes), and 'question' when the words do NOT
        # read as a question — the LLM labelled "मैं टैली यूज़ करता हूँ।",
        # "I use Tally" and a bare "Tally" as questions (confidence 0.0) and
        # the caller was re-asked which software they use six times in one
        # call (live vs_o9Th_dw7qZgJjimwMOhdYtdx, 2026-09-16). A real
        # question that merely names an option ("Tally mein kya hota hai?")
        # keeps its question shape and stays off-script. Every other label
        # (complaint, hardship, hold…) keeps the turn off-script — "nahi bas,
        # refund kab tak aayega?" is a question to answer, not the hub's
        # "no" — and generic yes/no tokens never override a label at all.
        if (
            best is not None
            and _specific_answer_token(best_token)
            and (
                signal == "clarify"
                or (signal == "question"
                    and (behavior or WorkflowBehavior()).question_label_yields_hub
                    and (option_hub or not looks_like_question(text)))
            )
        ):
            return best, "token", best_token
        return None, "off_script", ""
    if best is not None:
        return best, "token", best_token
    return None, "no_match", ""


def _choose_intent_edge(
    meta: list[tuple[dict, list[str], set[str]]], text: str, signal: str | None,
    behavior: WorkflowBehavior | None = None, *, option_hub: bool = False,
) -> tuple[dict | None, str]:
    """(edge, reason) form of :func:`_choose_intent_edge_detailed`."""
    edge, why, _token = _choose_intent_edge_detailed(
        meta, text, signal, behavior, option_hub=option_hub)
    return edge, why


# ── answers to UPCOMING hubs ────────────────────────────────────────────────
# Callers regularly answer a question the flow has not asked yet: the LLM's
# off-script reply already asked it, or they volunteered it ("graduation
# complete ho gayi" at the reason-of-call hub). Walking the authored
# else-chain hub → else → hub and speaking each hub's prompt in turn re-asks
# exactly what was just said — the repeat-question loop callers complain
# about. When a hub cannot place an utterance, the engine looks down its
# else-chain (intent hubs only, bounded) for a hub whose edge LITERALLY
# matches; a match means the caller is ahead of the script, so the flow jumps
# there. Generic yes/no answers never qualify — "haan" only answers the
# question that was actually asked.
_MAX_LOOKAHEAD_HUBS = 3
_GENERIC_ANSWER_SIGNALS = _signals.names_where("generic_answer")
_GENERIC_ANSWER_TOKENS = _lang.union("generic_answer_tokens")


def _waiting_answer(token, text):
    if len(token) >= 3:
        return _specific_answer_token(token)
    if not token or token in _GENERIC_ANSWER_TOKENS or _bare_yes_no_token(token, allow_short=True):
        return False
    if classify_user_signal(token) in _GENERIC_ANSWER_SIGNALS:
        return False
    for hit in re.finditer(re.escape(token), text):
        start, end = hit.span()
        if ((not start or not _is_word_char(text[start - 1]))
                and (end == len(text) or not _is_word_char(text[end]))):
            return True
    return False


def _specific_answer_token(token: str) -> bool:
    """A lookahead match must be a CONTENT answer, never a generic yes/no/ok."""
    if not token or len(token) < 3 or token in _GENERIC_ANSWER_TOKENS:
        return False
    memo = _token_signals()
    if token not in memo:
        memo[token] = classify_user_signal(token)
    return memo[token] not in _GENERIC_ANSWER_SIGNALS


def _pick_edge_by_flag(out_edges: list[dict], result: bool) -> dict | None:
    """condition branching: true/yes edge vs false/no edge, positional fallback."""
    truthy, falsy = ("true", "yes"), ("false", "no")
    wanted = truthy if result else falsy
    for edge in out_edges:
        if any(t in wanted for t in _edge_tokens(edge.get("label", ""))):
            return edge
    if len(out_edges) >= 2:
        return out_edges[0] if result else out_edges[1]
    return out_edges[0] if out_edges else None


def _evaluate_condition(config: dict, slots: dict) -> bool:
    variable = str(config.get("variable") or "")
    operator = str(config.get("operator") or "exists").lower()
    expected = (slots.get(config["valueVariable"]) if config.get("valueVariable")
                else config.get("value"))
    actual = slots.get(variable)
    if operator in ("exists", "filled"):
        return actual is not None and str(actual).strip() != ""
    if actual is None:
        return False
    actual_s, expected_s = str(actual).strip().lower(), str(expected or "").strip().lower()
    if operator in ("equals", "eq", "is"):
        return actual_s == expected_s
    if operator in ("not_equals", "ne", "not"):
        return actual_s != expected_s
    if operator == "contains":
        return expected_s in actual_s
    try:
        actual_n, expected_n = float(actual_s), float(expected_s)
    except (TypeError, ValueError):
        return False
    if operator in ("gte", ">="):
        return actual_n >= expected_n
    if operator in ("lte", "<="):
        return actual_n <= expected_n
    if operator in ("gt", ">"):
        return actual_n > expected_n
    if operator in ("lt", "<"):
        return actual_n < expected_n
    if operator == "numeric_ne":
        return actual_n != expected_n
    if operator == "numeric_eq":
        return actual_n == expected_n
    return False


async def _knowledge_answer(state: WorkflowState, node: dict, slots: dict) -> str | None:
    """Answer a knowledge node from the tenant's KB; None when unanswerable."""
    config = _node_config(node)
    query = str(config.get("query") or "").strip()
    if query:
        try:
            query = query.format_map({**slots})
        except (KeyError, ValueError):
            pass
    query = query or (state.get("user_text") or "").strip()
    if not query:
        return None
    try:
        from shared.knowledge.schemas import RetrievalRequest
        from shared.knowledge.service import get_knowledge_service

        result = await get_knowledge_service().search(
            RetrievalRequest(
                tenant_id=state.get("tenant_id", ""),
                bot_id=state.get("bot_id"),
                query=query,
            )
        )
        if result.answerable and result.sources:
            return result.sources[0].text[:400]
    except Exception:  # noqa: BLE001 — a KB hiccup must not kill the flow
        logger.exception("workflow knowledge node retrieval failed")
    return None


# ── deterministic readbacks ─────────────────────────────────────────────────
# A ``readback`` config renders the collected slots without an LLM. Per
# locale: ``intro``, an ordered list of ``groups`` (one natural sentence for
# several related facts, used when all its ``requires`` slots are present and
# its ``equals`` / ``absent`` conditions hold — the group CONSUMES those slots),
# then ``fields`` (one phrase per remaining slot: ``values`` map or
# ``template`` with ``{value}``), then ``question``. Templates may reference
# any slot as ``{name}`` and the derived ``{diff:a,b}`` — the absolute numeric
# difference of two slots, so "₹100 ka difference" is spoken without a stored
# field. cv_2c60d51f61fb: one phrase per field read like a form ("बताया गया था"
# three times in a row); groups combine them into a sentence.
_READBACK_PLACEHOLDER = re.compile(r"\{(diff:)?([A-Za-z0-9_]+)(?:,([A-Za-z0-9_]+))?\}")


def _readback_number(value) -> float | None:
    try:
        return float(str(value).replace(",", "").strip())
    except (TypeError, ValueError):
        return None


def _format_amount(number: float) -> str:
    return str(int(number)) if float(number).is_integer() else f"{number:g}"


def _fill_readback_template(template: str, slots: dict) -> str | None:
    """Substitute ``{slot}`` / ``{diff:a,b}``; None when a referenced slot is missing."""
    missing = False

    def _sub(match):
        nonlocal missing
        if match.group(1):
            a, b = _readback_number(slots.get(match.group(2))), _readback_number(slots.get(match.group(3)))
            if a is None or b is None:
                missing = True
                return ""
            return _format_amount(abs(a - b))
        value = slots.get(match.group(2))
        if value in (None, ""):
            missing = True
            return ""
        return str(value)

    rendered = _READBACK_PLACEHOLDER.sub(_sub, template or "")
    return None if missing else " ".join(rendered.split())


def _group_applies(group: dict, slots: dict) -> bool:
    for name in group.get("requires") or []:
        if slots.get(name) in (None, ""):
            return False
    for name in group.get("absent") or []:
        if slots.get(name) not in (None, ""):
            return False
    for name, expected in (group.get("equals") or {}).items():
        if str(slots.get(name)) != str(expected):
            return False
    if group.get("differ"):
        a, b = (_readback_number(slots.get(n)) for n in group["differ"])
        if a is None or b is None or a == b:
            return False
    if group.get("same"):
        a, b = (_readback_number(slots.get(n)) for n in group["same"])
        if a is None or b is None or a != b:
            return False
    return True


def _readback_speech_slots(localized: dict, slots: dict) -> dict:
    """Format only explicitly typed presentation slots, leaving raw state intact."""
    from shared.orchestration.spoken_numbers import english_identifier_readback

    formats = dict(localized.get("formats") or {})
    for field in localized.get("fields") or []:
        if field.get("format") in {"identifier", "phone"}:
            formats[field.get("variable")] = field["format"]
    return {**slots, **{
        name: english_identifier_readback(str(slots[name]))
        for name, style in formats.items()
        if style in {"identifier", "phone"} and slots.get(name) not in (None, "")
    }}


def render_readback_fields(localized: dict, slots: dict, only=None) -> list[str]:
    """Per-slot phrases (``fields``) for the given slots — optionally only some."""
    phrases: list[str] = []
    speech_slots = _readback_speech_slots(localized, slots)
    for field in localized.get("fields") or []:
        variable = field.get("variable")
        if only is not None and variable not in only:
            continue
        value = slots.get(variable)
        if value in (None, "") or value in (field.get("omitValues") or []):
            continue
        phrase = (field.get("values") or {}).get(str(value))
        style = field.get("format") or (localized.get("formats") or {}).get(variable)
        if style in {"identifier", "phone"} and field.get("template"):
            phrase = _fill_readback_template(
                field["template"].replace("{value}", "{" + str(variable) + "}"), speech_slots,
            )
        if phrase is None and field.get("template"):
            phrase = _fill_readback_template(
                field["template"].replace("{value}", "{" + str(variable) + "}"), speech_slots
            )
        if phrase:
            phrases.append(phrase)
    return phrases


def render_readback(localized: dict, slots: dict) -> str:
    """The full deterministic readback: intro, grouped sentences, remaining
    per-slot phrases, closing question."""
    parts = [localized.get("intro", "")]
    speech_slots = _readback_speech_slots(localized, slots)
    consumed: set[str] = set()
    for group in localized.get("groups") or []:
        if not isinstance(group, dict) or not _group_applies(group, slots):
            continue
        if any(name in consumed for name in group.get("requires") or []):
            continue  # an earlier group already spoke these slots
        rendered = _fill_readback_template(str(group.get("template") or ""), speech_slots)
        if not rendered:
            continue
        parts.append(rendered)
        consumed.update(group.get("requires") or [])
        consumed.update(group.get("consumes") or [])
    remaining = [
        f.get("variable") for f in (localized.get("fields") or [])
        if f.get("variable") not in consumed
    ]
    parts.extend(render_readback_fields(localized, slots, only=remaining))
    parts.append(localized.get("question", ""))
    return " ".join(p for p in parts if p)


# ── api node: opt-in payload passthroughs ───────────────────────────────────
# Runtime metadata an api node may add to its payload (``includeMetadata``:
# ``true`` for all, or a list of these names). Each value comes from the
# engine's own state — never from the caller's words or the LLM.
_API_METADATA_KEYS = ("bot_id", "tenant_id", "session_id", "workflow",
                      "conversation_language")


def _api_context_args(config: dict) -> list[str]:
    """Call-context keys an api node forwards verbatim (``contextArgs``)."""
    raw = config.get("contextArgs") or config.get("context_args") or []
    if isinstance(raw, str):
        raw = [raw]
    if not isinstance(raw, (list, tuple)):
        return []
    return [str(k).strip() for k in raw if str(k or "").strip()]


# Keys the transfer control message owns on the wire; a handover node's
# ``contextArgs`` can never shadow them.
_HANDOVER_RESERVED_KEYS = frozenset(
    {"type", "event", "reason", "transfer_queue", "agent_id", "ring_timeout_seconds"}
)
_HANDOVER_WIRE_KEY = re.compile(r"^[A-Za-z0-9_.-]{1,40}$")
_HANDOVER_VALUE_CHARS = 200


def _handover_context(config: dict, context_values: dict | None) -> dict[str, str]:
    """Call-context values a handover node sends along with the transfer.

    Opt-in via the node's ``contextArgs``: a list forwards each named
    call-context value under its own name (``["bdList"]``); a mapping renames
    it for the telephony side (``{"number": "bdList"}`` sends ``number``).
    Same trust model as the api node passthrough — only values the dialer or
    the runtime context supplied for THIS call, never slots and never invented:
    absent, blank and non-scalar values are simply not sent.
    """
    raw = config.get("contextArgs") or config.get("context_args") or []
    if isinstance(raw, str):
        raw = [raw]
    if isinstance(raw, dict):
        pairs = [(str(wire).strip(), str(source or "").strip())
                 for wire, source in raw.items()]
    elif isinstance(raw, (list, tuple)):
        pairs = [(str(key or "").strip(), str(key or "").strip()) for key in raw]
    else:
        return {}
    out: dict[str, str] = {}
    for wire, source in pairs:
        if (not source or not _HANDOVER_WIRE_KEY.match(wire)
                or wire in _HANDOVER_RESERVED_KEYS):
            continue
        value = (context_values or {}).get(source)
        if value is None or isinstance(value, (dict, list)):
            continue
        text = str(value).strip()
        if text:
            out[wire] = text[:_HANDOVER_VALUE_CHARS]
    ring = _handover_ring_timeout(config)
    if ring is not None:
        out[_HANDOVER_RING_KEY] = str(ring)
    return out


# How long the telephony side should ring the agent before it gives up, as
# the handover node asks for it (``ringTimeoutSeconds``). Sent with the
# transfer for the switch dialplan to apply; the bot's media socket is closed
# by then, so the bot itself cannot enforce it.
_HANDOVER_RING_KEY = "ring_timeout_seconds"
_HANDOVER_RING_RANGE = (5, 180)


def _handover_ring_timeout(config: dict) -> int | None:
    raw = config.get("ringTimeoutSeconds", config.get("ring_timeout_seconds"))
    if raw is None or isinstance(raw, bool):
        return None
    try:
        seconds = int(float(raw))
    except (TypeError, ValueError):
        return None
    low, high = _HANDOVER_RING_RANGE
    return seconds if low <= seconds <= high else None


def _api_metadata(config: dict, state: dict) -> dict[str, str]:
    """Runtime ids for the payload, per the node's ``includeMetadata`` opt-in."""
    wanted = config.get("includeMetadata")
    if wanted is None:
        wanted = config.get("include_metadata")
    if wanted is True:
        keys = list(_API_METADATA_KEYS)
    elif isinstance(wanted, (list, tuple)):
        keys = [str(k).strip() for k in wanted if str(k).strip() in _API_METADATA_KEYS]
    else:
        return {}
    values = {
        "bot_id": state.get("bot_id"),
        "tenant_id": state.get("tenant_id"),
        "session_id": state.get("session_id"),
        "workflow": state.get("workflow"),
        # "" means the bot's authoring default (English) in engine state;
        # report it explicitly so the payload never carries an empty value.
        "conversation_language": state.get("language") or "en",
    }
    return {k: str(values[k]) for k in keys if values.get(k) not in (None, "")}


def build_definition_graph(definition: dict, checkpointer) -> Any:
    """Compile a saved node/edge document into a single-step LangGraph.

    One LangGraph node advances the interpreter until the flow needs caller
    input (ask/intent) or terminates — LangGraph supplies the per-thread
    checkpointing so slots and the current position survive across turns
    (and across worker restarts when Postgres is available).
    """
    nodes_by_id: dict[str, dict] = {
        str(n.get("id")): n for n in definition.get("nodes") or [] if n.get("id")
    }
    for node_id, node in list(nodes_by_id.items()):
        config = _node_config(node)
        if "_externalIdentifierConfirmation" in config:
            nodes_by_id[node_id] = {**node, "config": {
                k: v for k, v in config.items() if k != "_externalIdentifierConfirmation"}}
    # An intent hub's corrected reference must use the same ASK gate before
    # its verification target. Stable internal nodes also survive reloads.
    correction_nodes: dict[str, dict] = {}
    for node_id, node in list(nodes_by_id.items()):
        correction = _node_config(node).get("identifierCorrection")
        if node.get("kind") != "intent" or not isinstance(correction, dict):
            continue
        variable = str(correction.get("variable") or "").strip()
        target = str(correction.get("target") or "").strip()
        correction_id = f"{node_id}__identifier_correction"
        if not variable or target not in nodes_by_id or correction_id in nodes_by_id:
            continue
        correction_node = {"id": correction_id, "kind": "ask", "config": {
            "variable": variable, "question": "Please repeat the complete ID.",
            "entity": correction.get("entity"),
            "entityType": correction.get("entityType") or "text",
            "pattern": correction.get("pattern"),
            "allowedValues": correction.get("allowedValues"),
            "synonyms": correction.get("synonyms"),
            "requireConfirmation": True,
        }}
        correction_nodes[node_id] = correction_node
        nodes_by_id[correction_id] = correction_node
    # Existing, explicitly wired confirmation asks replace the automatic gate.
    # This lets configuration-only rollouts keep one confirmation after the
    # platform implementation is installed later.
    for node_id, node in list(nodes_by_id.items()):
        config = _node_config(node)
        confirm_id = config.get("identifierConfirmationNode")
        confirmation = nodes_by_id.get(str(confirm_id), {})
        if (node.get("kind") == "ask" and confirmation.get("kind") == "ask"
                and _node_config(confirmation).get("confirmsIdentifier") == config.get("variable")
                and any(
                    e.get("from") == node_id and (
                        e.get("to") == confirm_id
                        or (nodes_by_id.get(str(e.get("to")), {}).get("kind") == "condition"
                            and any(hop.get("from") == e.get("to") and hop.get("to") == confirm_id
                                    for hop in definition.get("edges") or [])))
                    for e in definition.get("edges") or [])):
            nodes_by_id[node_id] = {**node, "config": {**config, "_externalIdentifierConfirmation": True}}
    edges_from: dict[str, list[dict]] = {}
    for edge in definition.get("edges") or []:
        src = str(edge.get("from") or "")
        if src and str(edge.get("to") or "") in nodes_by_id:
            edges_from.setdefault(src, []).append(edge)
    for node_id, correction_node in correction_nodes.items():
        edges_from[correction_node["id"]] = [{"from": correction_node["id"],
            "to": str(_node_config(nodes_by_id[node_id])["identifierCorrection"]["target"])}]
    # (edge, tokens, semantic signals) per source node, computed once — and
    # each distinct token classified once per process (see _edge_meta), so
    # the turns that follow find every token of this graph already known.
    edge_meta_from: dict[str, list[tuple[dict, list[str], set[str]]]] = {
        src: _edge_meta(edges) for src, edges in edges_from.items()
    }

    # Semantic answer options per intent hub ({} for a hub declaring none).
    options_from: dict[str, dict[str, dict]] = {
        node_id: options for node_id, node in nodes_by_id.items()
        if (options := _answer_options(node, nodes_by_id))
    }

    end_nodes = frozenset(node_id for node_id, node in nodes_by_id.items() if node.get("kind") == "end")
    # Handover steps that ask for the caller's consent (``consent``), by id.
    consent_rules: dict[str, dict] = {
        node_id: found for node_id, node in nodes_by_id.items()
        if node.get("kind") == "handover" and (found := _consent.rule(_node_config(node), nodes_by_id))
    }

    graph_key = _graph_key(definition)

    @lru_cache(maxsize=512)
    def hub_offer(hub, code):
        node = nodes_by_id[hub]
        meta = edge_meta_from.get(hub, [])
        authored = options_from.get(hub)
        blocked = _ambiguous(meta) if not authored and code in _OFFER_LANGS else set()
        options = authored or _infer_options(node, meta, nodes_by_id, code, blocked)
        plain = "agreement" if _node_config(node).get("answerAgreementWords") is True else "explicit"
        return options, blocked, plain if options else None

    def hub_fields(hub, code):
        options, blocked, plain = hub_offer(hub, code)
        meta = edge_meta_from.get(hub, [])
        return {
            "awaitingSignals": sorted({s for _, _, signals in meta for s in signals}),
            "awaitingEdges": [dict(tokens=list(t), signals=sorted(signals), to=edge.get("to"))
                              for edge, t, signals in meta if t],
            "awaitingOptions": [dict(id=o["id"], meaning=o["meaning"])
                                for o in options.values()] or None,
            "awaitingPlainYes": plain,
            # Shared by ordinary and paused returns from this compiled graph.
            # Any semantic capture (a free answer such as an address) is treated as sensitive;
            # the platform never names a tenant's extension here.
            "hubSensitive": semantic_enabled and bool(_node_config(nodes_by_id[hub]).get("semanticCapture")),
            "hubNode": hub if hub in options_from else None,
            "hubContext": None if hub in options_from else {
                "key": (graph_key, hub, code), "blocked": sorted(blocked), "inferred": bool(options),
            },
        }

    start_node = next(
        (n for n in (definition.get("nodes") or []) if n.get("kind") == "start"), None
    ) or next(iter((definition.get("nodes") or [])), None)
    # Definition-level slot semantics (an extension the definition opts into
    # with ``semanticSlots``); None for ordinary definitions.
    provider = _extensions.semantic_provider_for(definition)
    semantic_enabled = provider is not None
    # Frozen semantics this definition was authored against (see behavior.py).
    behavior = resolve_behavior(definition)

    def _next_of(node_id: str) -> str | None:
        out = edges_from.get(node_id) or []
        return str(out[0].get("to")) if out else None

    def _fallback_target_of(node_id: str) -> str | None:
        """Target of the node's authored fallback/handoff edge, if any."""
        fallback = next(
            (e for e in edges_from.get(node_id, [])
             if any(t in ("fallback", "handoff") for t in _edge_tokens(e.get("label", "")))),
            None,
        )
        return str(fallback.get("to")) if fallback is not None else None

    def _else_edge_of(node_id: str) -> dict | None:
        """The node's authored else/fallback edge, if any."""
        return next(
            (e for e in edges_from.get(node_id, [])
             if any(t in _ELSE_LABELS for t in _edge_tokens(e.get("label", "")))),
            None,
        )

    def _lookahead_answer(
        node_id: str, text: str, signal: str | None
    ) -> tuple[list[dict], dict, str] | None:
        """Does the utterance answer an UPCOMING intent hub on the else-chain?

        Follows else edges hub → hub (intent nodes only, bounded) and returns
        (else edges walked, matched edge, hub id) for the first hub whose
        edge literally matches a specific content token — or None. Generic
        yes/no answers and signal-only matches never jump: they only answer
        the question that was actually asked.
        """
        if not text or signal in _GENERIC_ANSWER_SIGNALS:
            return None
        walked: list[dict] = []
        seen = {node_id}
        cursor = node_id
        for _ in range(behavior.max_lookahead_hubs):
            else_edge = _else_edge_of(cursor)
            if else_edge is None:
                return None
            hub_id = str(else_edge.get("to") or "")
            hub = nodes_by_id.get(hub_id)
            if hub_id in seen or hub is None or hub.get("kind") != "intent":
                return None
            seen.add(hub_id)
            walked.append(else_edge)
            chosen, why, token = _choose_intent_edge_detailed(
                edge_meta_from.get(hub_id, []), text, signal, behavior
            )
            if chosen is not None and why == "token" and _specific_answer_token(token):
                return walked, chosen, hub_id
            cursor = hub_id
        return None

    def _question(node: dict, retrying: bool, lang: str = "") -> str:
        base = _node_text(node, "question", "prompt", "text")
        # The per-language authored text applies to the RE-ASK as well: a
        # retry used to re-read the Hindi question to an English caller
        # after "Sorry, I didn't catch that." (cv_fda07423bdda) because only
        # _speak localized. `_speak` skips an already-localized text.
        config = _node_config(node)
        locale = (lang or "").split("-")[0].lower()
        if retrying and config.get("unmatchedReply"):
            return str((config.get("unmatchedReplyByLanguage") or {}).get(locale)
                       or config["unmatchedReply"])
        translated = (config.get("textByLanguage") or {}).get(locale) if locale else None
        if translated and base in [config.get(k) for k in
                                   ("text", "message", "prompt", "question")]:
            base = translated
        if not base:
            return canned("wf_more_detail", lang)
        if not retrying:
            return base
        # A retry must never re-read the node's full scripted text — callers
        # heard it seconds ago, and long pitch nodes turned every retry into
        # the same monologue again. Re-ask with just the node's actual
        # QUESTION (its last interrogative sentence), or a generic short
        # re-prompt when the node text has no question to extract.
        return canned("wf_retry_prefix", lang) + _short_question(base, lang)

    def _resolved_option(
        hub: str | None, chosen_id: str | None, walked: list[str], now_awaiting, options: dict,
    ) -> str | None:
        """The option an answered hub's reply resolved to this turn: the one
        chosen, else the one whose target the authored labels reached first.
        None when the hub is still waiting or declares no options."""
        if not options or now_awaiting == hub:
            return None
        if chosen_id:
            return chosen_id
        after = walked[walked.index(hub) + 1:] if hub in walked else walked
        landing = next(
            (n for n in after if (nodes_by_id.get(n) or {}).get("kind") != "condition"), None)
        matches = [o["id"] for o in options.values() if o["to"] == landing]
        return matches[0] if len(matches) == 1 else None

    def _reask_text(node: dict, lang: str = "") -> str:
        """The hub's own question, for a caller who reacted without
        answering: its authored resume prompt, else its last question
        sentence in the caller's language. No apology, no new wording."""
        config = _node_config(node)
        locale = (lang or "").split("-")[0].lower()
        base = _node_text(node, "question", "prompt", "text")
        translated = (config.get("textByLanguage") or {}).get(locale) if locale else None
        if translated:
            base = translated
        return _localized_resume_prompt(node, lang, None) or _short_question(base, lang)

    def _unmatched_reply(node: dict, signal: str | None = None, lang: str = "") -> str:
        """Fixed, workflow-authored reply for fail-closed collection nodes.

        Most workflows deliberately delegate an off-script turn to the LLM.
        Identity/verification gates can opt out with ``unmatchedReply`` so an
        unconsumed question or ambiguous answer can never be answered from
        unverified context or drift into an authored catch-all branch.

        A node that is itself ``llm_grounded`` already trusts the model with
        this context, so its fixed reply only guards AMBIGUOUS turns (a
        'clarify', a no-match): a genuine caller ``question`` there goes
        off-script for an answer — "हाँ सही है, CX support क्या है?" was met
        three times with "बस confirm करना है" (cv_3fc5b4c31fe0).
        """
        config = _node_config(node)
        value = ((config.get("unmatchedReplyByLanguage") or {}).get(lang.split("-")[0])
                 or config.get("unmatchedReply"))
        if not isinstance(value, str) or not value.strip():
            return ""
        if signal == "question" and str(
            config.get("responseMode") or ""
        ).strip().lower() == "llm_grounded":
            return ""
        return value.strip()

    def _intent_correction(node: dict, text: str) -> tuple[str, str, str] | None:
        """Extract an explicitly configured identifier correction.

        This is intentionally definition-driven rather than tied to orders:
        an intent node may accept a corrected identifier and confirm it before
        routing back to its verification API. Invalid or stale
        configuration is ignored safely.
        """
        correction = _node_config(node).get("identifierCorrection")
        if not isinstance(correction, dict):
            return None
        variable = str(correction.get("variable") or "").strip()
        target = str(correction.get("target") or "").strip()
        if not variable or target not in nodes_by_id:
            return None
        correction_node = correction_nodes.get(str(node.get("id")))
        if correction_node is None:
            return None
        value = _extract_ask_value(correction_node, variable, text)
        return (variable, value, target) if value is not None else None

    async def _step(state: WorkflowState) -> WorkflowState:
        with _visit_calendar.workflow_languages(state.get("language")):
            return await _advance(state)

    async def _advance(state: WorkflowState) -> WorkflowState:
        # Generic engine strings follow the caller's conversation language —
        # workflow-authored node text is spoken as authored.
        lang = state.get("language") or ""
        slots = dict(state.get("slots") or {})
        context_values = dict(state.get("context_values") or {})
        node_retries = dict(state.get("node_retries") or {})
        pending_digits = dict(state.get("pending_digits") or {})
        pending_confirmations = {k: dict(v) for k, v in
                                 (state.get("pending_identifier_confirmations") or {}).items()}
        audit = list(state.get("audit") or [])
        # Entries appended from here on belong to THIS turn (the audit itself
        # is checkpointed and accumulates across turns).
        turn_audit_start = len(audit)
        trace: list[str] = []
        replies: list[str] = []
        terminal_set_slots: list[str] = []
        identity_confirmation = None
        identity_resolution = state.get("identity_resolution")
        # Delivery contract of THIS turn's reply. Engine-generated strings
        # (retries, canned fallbacks) append to `replies` directly and stay
        # fixed; only node-authored speech carries the node's declared mode.
        segment_modes: list[str] = []
        response_directives: list[str] = []
        response_must_include: list[str] = []
        spoken_nodes = list(state.get("spoken_nodes") or [])
        spoken_this_turn: list[str] = []
        # What the caller has actually heard so far: the channel's report when
        # it can observe delivery, else everything spoken on earlier turns.
        heard_input = state.get("heard_nodes")
        heard_nodes = (
            set(str(item) for item in heard_input)
            if isinstance(heard_input, list) else set(spoken_nodes)
        )

        def _speak(node: dict, spoken: str) -> None:
            """Speak node-authored text under the node's response mode."""
            if not spoken:
                return
            config = _node_config(node)
            locale = (lang or "en").split("-")[0].lower()
            translated = (config.get("textByLanguage") or {}).get(locale)
            if translated and spoken in [config.get(k) for k in
                                         ("text", "message", "prompt", "question")]:
                spoken = translated
            # Authored slot readbacks remain deterministic in both channels.
            readback = config.get("readback")
            if isinstance(readback, dict):
                localized = readback.get(locale) or readback.get("hi") or {}
                confirmed_variable = config.get("confirmsIdentifier")
                if confirmed_variable:
                    localized = {**localized, "fields": [
                        {**field, "format": "identifier"}
                        if field.get("variable") == confirmed_variable else field
                        for field in localized.get("fields") or []
                    ]}
                spoken = render_readback(localized, slots)
            replies.append(spoken)
            node_id = str(node.get("id") or "")
            if node_id:
                if node_id not in spoken_this_turn:
                    spoken_this_turn.append(node_id)
                if node_id not in spoken_nodes:
                    spoken_nodes.append(node_id)
            config = _node_config(node)
            mode = node_response_mode(config)
            segment_modes.append(mode)
            if mode == RESPONSE_MODE_GROUNDED:
                directive = resolve_response_directive(config, heard_nodes)
                if directive:
                    response_directives.append(directive)
                response_must_include.extend(
                    resolve_response_must_include(config, lang)
                )

        status = "collecting"
        handoff_queue: str | None = None
        handoff_data: dict[str, str] = {}
        # The option hub this turn answered and the option it resolved to.
        answer_hub: str | None = None
        effective_options = {}
        answered_literal = None
        answered_option: str | None = None
        text = (state.get("user_text") or "").strip()
        key = state.get("offer_key")
        stale = key and tuple(key[:2]) != (graph_key, state.get("awaiting"))
        if stale:
            # Re-present the current question via the empty-input path.
            text = ""
        # Semantic signal: the Goal Engine's validated decision (passed per
        # turn) is primary; the regex classifier is the deterministic
        # fallback when no decision reached this turn. An authoritative null
        # is a completed decision with no generic signal, not a missing
        # decision: reclassifying it can invent an unrelated domain intent.
        signal = (state.get("signal_override") or None) if text else None
        if signal is None and text and not state.get("signal_authoritative", False):
            signal = classify_user_signal(text)
        off_script = False
        context_response = False
        current = state.get("current_node")
        awaiting = state.get("awaiting")

        if current not in nodes_by_id:
            current = str(start_node.get("id")) if start_node else None
            awaiting = None
            # ``answersOpening`` on the first hub: the call's opening line
            # asked this hub's question, so the reply that starts the flow is
            # its answer and is read by the hub's own edges, exactly as if
            # the hub had asked. (Without it a first reply only takes an edge
            # that names its signal, and the hub's prompt is spoken next.)
            opened = _hub_answering_the_opening(current, nodes_by_id, edges_from) if text else None
            if opened is not None:
                audit.append({"action": "opening_answer", "node": opened})
                current = awaiting = opened

        # A call-control request this flow answers itself (``doNotCallNode``):
        # wherever the flow stands — before its first step, at a question or
        # after its closing line — the walk continues at that node. The
        # utterance answers no question, and an outcome the flow has already
        # recorded stays: a caller who agreed to a visit and then asks not to
        # be called again still gets that visit.
        control = str(state.get("call_control") or "")
        control_target = _call_control_target(definition, control) if control else None
        kept_slots: frozenset[str] = frozenset()
        if control_target is not None:
            audit.append({"action": "call_control", "control": control,
                          "from": awaiting or current, "target": control_target})
            if state.get("status") == "done":
                kept_slots = frozenset(
                    name for name, value in slots.items() if value not in (None, ""))
            awaiting = None
            current = control_target

        readback = configured_readback(
            list(nodes_by_id.values()), text, slots, audit, lang,
            state.get("readback_values"),
        ) if awaiting and awaiting not in pending_confirmations else None
        if readback is not None:
            variable, reply = readback
            audit.append({"action": "value_readback", "node": awaiting, "variable": variable})
            # A clarification consumes neither an answer nor a retry. Preserve
            # the pending node, digit buffer and caller's existing values.
            return {
                **state, "reply": reply, "audit": audit, "trace": [],
                "off_script": False, "context_response": False,
                "semantic_extraction": None, "signal_override": None,
                "signal_authoritative": False, "option_override": None, "consent_evidence": None,
                "option_judged": False, "call_control": None, "call_control_handled": None,
                "identity_resolution": None, "identity_confirmation": None,
                "terminal_set_slots": [],
                "signal": "question", "status": "collecting",
                "response_mode": RESPONSE_MODE_FIXED,
                "response_directives": [], "response_must_include": [],
                "spoken_this_turn": [],
            }

        semantic = (state.get("semantic_extraction") if semantic_enabled and not stale
                    and awaiting not in pending_confirmations else None)
        semantic_active = isinstance(semantic, dict)
        semantic_answers = bool(semantic_active and semantic.get("patch"))
        # Slots the semantic extractor DECIDED this turn: only those are shielded
        # from the authored keyword captures; every other field still gets the
        # deterministic matchers (the extractor may miss, fail or time out).
        semantic_decided: set[str] = set()
        if semantic_active:
            semantic_decided = provider.merge_extraction(
                slots, semantic, audit, awaiting or current)
            audit.append({"action": "semantic_extraction", "provider": provider.key,
                          "node": awaiting or current,
                          "failed": bool(semantic.get("failed")),
                          "fields": list((semantic.get("patch") or {}).keys()),
                          "input_tokens": semantic.get("input_tokens", 0),
                          "output_tokens": semantic.get("output_tokens", 0)})

        def turn_node(node):
            effective = (provider.semantic_node(node, semantic_decided)
                         if semantic_active else node)
            if semantic_enabled and provider.is_summary_hub(node):
                summary = provider.summary_fallback(slots, lang)
                if summary:
                    effective = {**effective, "config": {**_node_config(effective), "prompt": summary}}
            return effective

        # The utterance that STARTED the workflow (no node was awaiting it)
        # may be consumed by the first intent node the walk reaches — a
        # caller entering the flow with "paise nahi hain" must land on the
        # hardship branch, not hear rung one's pitch. Single use.
        entry_text = text if (not awaiting and text) else ""
        # The utterance that ADVANCED an intent hub this turn. An ask node
        # that opts in (``consumePrecedingUtterance``) is offered it exactly
        # like a workflow-entry utterance — "haan, ek aur baat: is hafte bhi
        # ek deduction dikh raha hai" at an anything-else hub already IS the
        # answer to the "what should we check?" ask that follows (a bare
        # "haan" carries no capture evidence and the question is asked).
        # Opt-in per ask: a yes/no ask after a hub must never swallow the
        # hub's own "haan".
        hub_text = ""

        def accept_identity(node: dict, offered: str) -> bool:
            nonlocal identity_confirmation, identity_resolution
            values = _identity_confirmation_values(node)
            if (not offered or values is None
                    or identity_resolution not in ("confirmed", "denied")):
                return False
            variable = str(_node_config(node)["variable"])
            # Protected authored answers (for example a service opt-out)
            # remain their own branch, rather than becoming identity denial.
            authored = _extract_ask_value(node, variable, offered)
            if (_ask.answer_is_rejected(node, offered)
                    or (authored is not None and authored not in values.values())):
                return False
            # A literal authored denial is stronger than a conflicting model
            # confirmation. A leading yes must never erase "not me".
            resolved = "denied" if authored == values["denied"] else identity_resolution
            node_id = str(node["id"])
            slots[variable] = values[resolved]
            node_retries.pop(node_id, None)
            identity_confirmation = {
                "outcome": resolved, "node": node_id,
                "variable": variable,
            }
            audit.append({"action": "identity_confirmation", **identity_confirmation})
            identity_resolution = None  # single use; never another gate's answer
            return True

        def confirm_entry(node: dict, value, offered: str) -> bool:
            from shared.orchestration.identifier_confirmation import start_confirmation
            ctx = _ask.AskContext(
                node=node, node_id=str(node["id"]), text=offered, signal=signal, lang=lang,
                slots=slots, audit=audit, pending_digits=pending_digits,
                node_retries=node_retries, replies=replies, behavior=behavior,
                ask_question=lambda n, r, l: _question(n, retrying=r, lang=l),
                unmatched_reply=lambda n, s, l: _unmatched_reply(n, s, l),
                next_of=_next_of, fallback_target=_fallback_target_of,
                pending_confirmations=pending_confirmations,
            )
            ctx.value = value
            return start_confirmation(ctx, offered=offered)

        # 1. Feed the caller's utterance to the node that was waiting for it.
        if awaiting and awaiting in nodes_by_id:
            node = turn_node(nodes_by_id[awaiting])
            kind = node.get("kind")
            trace.append(awaiting)
            if not text and awaiting not in pending_confirmations:
                replies.append(_question(node, retrying=False, lang=lang))
                current = None  # stay awaiting
            elif kind == "ask":
                # Answer resolution is a configurable pipeline (see
                # ask_resolution.py): pre-handlers → value resolvers →
                # outcome rules. The engine only supplies the definition
                # closures and applies the decision.
                if accept_identity(node, text):
                    current, awaiting = _next_of(awaiting), None
                else:
                    ask = _ask.resolve_ask(_ask.AskContext(
                        node=node, node_id=awaiting, text=text, signal=signal, lang=lang,
                        slots=slots, audit=audit, pending_digits=pending_digits,
                        node_retries=node_retries, replies=replies, behavior=behavior,
                        ask_question=lambda n, retrying, language: _question(n, retrying=retrying, lang=language),
                        unmatched_reply=lambda n, sig, language: _unmatched_reply(n, sig, language),
                        next_of=_next_of,
                        fallback_target=_fallback_target_of,
                        provider=provider, semantic=semantic,
                        pending_confirmations=pending_confirmations,
                    ))
                    current, awaiting = ask.current, ask.awaiting
                    if ask.off_script:
                        off_script = True
                    if ask.status is not None:
                        status = ask.status
            elif kind == "intent":
                out_edges = edges_from.get(awaiting, [])
                chosen, why, matched = _choose_intent_edge_detailed(
                    edge_meta_from.get(awaiting, []), text, signal, behavior,
                    option_hub=_node_config(node).get("optionHub") is True,
                )
                code = lang.split("-")[0].lower()
                if key:
                    code = key[2]
                if state.get("disable_inference"):
                    code = ""
                options, blocked, _ = hub_offer(awaiting, code)
                effective_options = options
                inferred = bool(options and awaiting not in options_from)
                bare = yes_no_polarity(text, with_thanks=True) if blocked else None
                ambiguous = any(_OPTION_SIGNALS[name] == bare for name in blocked)
                if signal in blocked and why == "signal":
                    chosen, why, matched = _choose_intent_edge_detailed(
                        edge_meta_from[awaiting], text, None, behavior)
                    if not _specific_answer_token(matched):
                        chosen, why = None, "no_option"
                requested = str(state.get("option_override") or "").strip()
                # Equal best literals identify a destination only if all
                # matching edges lead there. Preserve authored precedence.
                tie = False
                if code in _OFFER_LANGS and awaiting not in options_from and why == "token" and matched:
                    chosen, matched, tie = _distinct_literal(edge_meta_from[awaiting], text.lower())
                    if chosen is None:
                        why = "no_option"
                    elif (inferred and requested in options and _waiting_answer(matched, text.lower())
                          and options[requested]["to"] != chosen["to"]):
                        tie = True
                literal = inferred and why == "token" and not tie and _waiting_answer(matched, text.lower())
                named = (literal and _node_config(node).get("optionHub") is True
                         and (not requested or options.get(requested, {}).get("edge") is chosen))
                question = inferred and (signal == "question" or "?" in text or looks_like_question(text))
                parked = ambiguous or tie or (inferred and (
                    signal in ("hold", "clarify") or (question and not named)))
                if parked:
                    chosen, why = None, "no_option"
                option_pick = None
                reaction_reply = ""
                reaction = ""
                consent_text = text
                if options and text and not parked:
                    # A hub that PROPOSES something ("may I forward it?")
                    # declares ``answerAgreementWords``: there "ठीक है" / "ok"
                    # is agreement. At any other question such a word may
                    # describe a state and is left to the decision.
                    polarity = (
                        yes_no_polarity(
                            text,
                            agreement=_node_config(node).get("answerAgreementWords") is True,
                            with_thanks=True,
                        ) if "?" not in text else None
                    )
                    reaction = ("attention" if attention_only(text)
                                else "thanks" if thanks_only(text) else "")
                    plain_option = None
                    if polarity is not None:
                        plain_option = next(
                            (option for option in options.values()
                             if any(_OPTION_SIGNALS.get(name) == polarity
                                    for name in option.get("signals", [option["signal"]]))), None)
                    elif (reaction == "attention" and go_ahead_only(text)
                          and _node_config(node).get("answerGoAheadWords") is True):
                        # A hub that asks whether to go on ("is now a good time
                        # to talk?") declares ``answerGoAheadWords``: there
                        # "हाँ बोलिए" / "okay, tell me" is the yes, in whichever
                        # language it is said. Elsewhere it stays a reaction.
                        plain_option = next(
                            (option for option in options.values()
                             if any(_OPTION_SIGNALS.get(name) == "yes"
                                    for name in option.get("signals", [option["signal"]]))), None)
                        if plain_option is not None:
                            reaction = ""
                            audit.append({"action": "go_ahead_is_yes", "node": awaiting})
                    # A flow whose handover asks for consent has one short
                    # confirming question. Two kinds of reply are worth it
                    # where the question would otherwise only be repeated or
                    # the reply left unread: a contact check with a yes in it
                    # ("हेलो। हाँ।", "हाँ। हेलो।"), and a reply that agrees to
                    # something while no decision read the turn (the model
                    # failed or ran out of time: "जी, डॉक्टर।"). The consent
                    # rule then judges it: a plain yes is carried out, the
                    # rest gets the confirming question. Never at that
                    # confirming question itself, which is asked once.
                    leaning = ""
                    unplaced = chosen is None or (
                        # ... or placed only by a bare yes word inside a longer
                        # reply, which the rule below ignores.
                        why == "token" and polarity is None
                        and _bare_yes_no_token(matched, allow_short=literal))
                    consent_option = None if plain_option is not None else next(
                        (option for option in options.values()
                         if option["to"] in consent_rules
                         and consent_rules[option["to"]]["confirm"] != awaiting
                         and any(_OPTION_SIGNALS.get(name) == "yes"
                                 for name in option.get("signals", [option["signal"]]))), None)
                    evidence_ = state.get("consent_evidence")
                    # Only a question the caller heard to its end has an
                    # answer in such a reply; before that the question is
                    # what they are missing, and it is asked again.
                    heard_ = isinstance(evidence_, dict) and evidence_.get("heard") is True
                    yes_part = yes_beside_hello(text) if heard_ and plain_option is None else ""
                    confirm_yes = None
                    if consent_option is not None:
                        if yes_part:
                            leaning = "hello_and_yes"
                        elif (not reaction and unplaced and heard_
                              and evidence_.get("decided") is False
                              and requested not in options and leans_yes(text)
                              and not looks_like_question(text)):
                            leaning = "no_decision"
                    elif yes_part:
                        # At the confirming question itself the caller has
                        # already been asked twice: the yes is the answer and
                        # the hello beside it only "are you there?". The
                        # consent rule reads the yes as it reads any other.
                        confirm_yes = next(
                            (option for option in options.values()
                             if consent_rules.get(option["to"], {}).get("confirm") == awaiting
                             and any(_OPTION_SIGNALS.get(name) == "yes"
                                     for name in option.get("signals", [option["signal"]]))), None)
                    if leaning:
                        reaction = ""
                        option_pick, why = consent_option, "option_lean"
                        audit.append({"action": "leaning_yes", "node": awaiting, "kind": leaning})
                    elif confirm_yes is not None:
                        reaction = ""
                        option_pick, why, consent_text = confirm_yes, "option_signal", yes_part
                        audit.append({"action": "yes_beside_hello", "node": awaiting})
                    elif reaction:
                        # "hello", "hmm", "haan boliye", "thank you": the
                        # caller reacted, they did not answer. The question is
                        # asked again — nothing is agreed, refused or routed.
                        misses = node_retries.get(awaiting, 0) + 1
                        node_retries[awaiting] = misses
                        audit.append({"action": "reaction_not_answer", "node": awaiting,
                                      "reaction": reaction, "attempt": misses})
                        gave_up = (_else_edge_of(awaiting)
                                   if misses > _MAX_UNANSWERED_OPTION_TURNS else None)
                        if gave_up is not None:
                            chosen, why = gave_up, "unanswered_else"
                        else:
                            chosen, why = None, "reaction"
                            reaction_reply = _reask_text(node, lang)
                    elif plain_option is not None:
                        option_pick, why = plain_option, "option_signal"
                        if requested in options and requested != plain_option["id"]:
                            audit.append({"action": "option_overruled_by_plain_answer", "node": awaiting,
                                          "option": requested, "taken": plain_option["id"]})
                    elif requested in options and not (
                        options[requested]["not_on_question"]
                        and ("?" in text or looks_like_question(text))
                    ):
                        option_pick, why = options[requested], "option"
                    # ``answerOptionsOptional`` (opt-in, with ``elseIsAnswer``):
                    # the hub's else edge IS the expected free answer (an
                    # address, a name) and its options only name what may be
                    # said INSTEAD of that answer ("I do not know it", "the
                    # one you have is right"). The decision naming none of
                    # them is the ordinary case there: the words are the
                    # answer, and the answer's own reader takes them.
                    free_answer = (
                        _node_config(node).get("answerOptionsOptional") is True
                        and _node_config(node).get("elseIsAnswer") is True
                        and signal not in ("question", "clarify", "hold", "complaint"))
                    if (not reaction and option_pick is None and not free_answer
                            and not literal and state.get("option_judged") is True
                            and (signal in ("question", "clarify", "hold", "complaint")
                                 or len(text.split()) > _SHORT_REPLY_WORDS)):
                        # The decision read the whole reply against every
                        # option and found none: the caller has not answered
                        # yet (a question, "please repeat", a remark). No
                        # label or capture may guess an answer from its words.
                        # A reply of a word or two stays with the authored
                        # labels: they were written for exactly those ("हो
                        # गया", "आया था"), and a bare yes/no word alone in
                        # them is still ignored below.
                        chosen, why = None, "no_option"
                    answer_hub = awaiting
                    if option_pick is not None:
                        answered_option = option_pick["id"]
                        chosen = {
                            "id": f"option:{option_pick['id']}",
                            "label": f"option:{option_pick['id']}",
                            "to": option_pick["to"],
                        }
                    elif (not reaction and why != "no_option" and chosen is not None
                          and why == "token" and polarity is None):
                        if _bare_yes_no_token(matched, allow_short=literal):
                            # The token itself is only a yes/no/courtesy word.
                            audit.append({"action": "generic_token_ignored",
                                          "node": awaiting, "token": matched})
                            chosen, why = None, "no_match"
                # Apply captures only after validating the reply, before
                # checking whether a declared correction supersedes it.
                # A judged non-answer may mention an unwanted attribute. Only an
                # explicit change request can supply a replacement in that case.
                capture_text = text
                capture_blocked = parked or bool(inferred and (
                    reaction or _lang.hub_answers.rejected_attribute(text, _node_config(node))))
                if inferred and why == "no_option" and not capture_blocked:
                    capture_text = _lang.hub_answers.replacement_value(text, code)
                    capture_blocked = signal == "complaint" or not capture_text
                captured_here = False
                if not capture_blocked and _node_config(node).get("alsoCapture"):
                    _apply_also_capture(node, capture_text, slots, audit, awaiting)
                    captured_here = True
                correction_variable = str(
                    _node_config(node).get("correctionCaptureVariable") or ""
                ).strip()

                def captured_correction() -> bool:
                    # An authored router may also collect contextual facts.
                    # Only a fresh match of its designated routing variable
                    # may override the selected intent; a stored route or an
                    # unrelated status capture is not a new routing decision.
                    return any(
                        entry.get("action") in _HUB_CAPTURE_ACTIONS
                        and (not correction_variable or (
                            entry.get("node") == awaiting
                            and entry.get("variable") == correction_variable
                        ))
                        for entry in audit[turn_audit_start:]
                    )

                # An explicitly supported answer (especially a human-agent
                # request) wins over incidental digits in the same sentence.
                # Treat digits as a correction only when no normal intent
                # branch consumed the utterance.
                correction = _intent_correction(node, capture_text) if chosen is None and not capture_blocked else None
                if correction is not None:
                    variable, value, target = correction
                    node_retries.pop(awaiting, None)
                    audit.append({"action": "identifier_corrected",
                                  "node": awaiting, "variable": variable,
                                  "target": target})
                    correction_node = correction_nodes[str(node["id"])]
                    if confirm_entry(correction_node, value, text):
                        current, awaiting = None, str(correction_node["id"])
                    else:
                        slots[variable] = value
                        current, awaiting = target, None
                    chosen, why = None, "identifier_correction"
                if correction is None and chosen is None and why in ("off_script", "no_match"):
                    # The signal said "not an answer" (an LLM 'clarify' on a
                    # correction such as "नहीं, माँ को नहीं दिया — guard को"),
                    # yet the words may still change an earlier answer. Apply
                    # the hub's captures/clears; when one fired, the caller
                    # DID answer this hub — take the literally matching edge
                    # ("नहीं" → the correction branch) instead of parking the
                    # turn behind a fixed re-ask that loses the correction.
                    if not captured_here and not capture_blocked:
                        _apply_also_capture(node, capture_text, slots, audit, awaiting)
                        captured_here = True
                    if captured_correction():
                        # An edge labelled "correction" is the author's
                        # declared destination for a changed answer at THIS
                        # hub (cv_ee8fe14ab6d3: "इन्वर्टर पर नहीं रखा था, गार्ड
                        # को दिया था" AFTER registration — the decline edge's
                        # own "नहीं" token must not close the call instead).
                        declared = next(
                            (e for e in edges_from.get(awaiting, [])
                             if "correction" in _edge_tokens(e.get("label", ""))),
                            None,
                        )
                        if declared is not None:
                            chosen, why = declared, "correction_edge"
                        else:
                            literal, literal_why, _tok = _choose_intent_edge_detailed(
                                edge_meta_from.get(awaiting, []), text, None, behavior
                            )
                            if literal is not None and literal_why == "token":
                                chosen, why = literal, "correction_literal"
                if correction is None and ((inferred and not parked and not reaction) or why not in (
                    "correction_edge", "option", "option_signal", "reaction",
                    "unanswered_else", "no_option",
                )):
                    # A hub with a declared "correction" edge: whatever edge the
                    # signal picked (a "नहीं" that also matches the decline edge),
                    # a changed answer in the same breath takes the correction
                    # edge — the caller is correcting, not declining
                    # (cv_ee8fe14ab6d3: "नहीं रखा था, गार्ड को दिया था" after
                    # registration closed the call in simulation).
                    declared = next(
                        (e for e in edges_from.get(awaiting, [])
                         if "correction" in _edge_tokens(e.get("label", ""))),
                        None,
                    )
                    if declared is not None:
                        if not captured_here and not capture_blocked:
                            _apply_also_capture(node, capture_text, slots, audit, awaiting)
                            captured_here = True
                        if captured_correction():
                            chosen, why, answered_option = declared, "correction_edge", None
                fixed_reply = (
                    _unmatched_reply(node, signal if why == "off_script" else None, lang)
                    if chosen is None else ""
                )
                if why == "reaction" and reaction_reply:
                    fixed_reply = reaction_reply
                if correction is None and why not in (
                    "correction_edge", "option", "option_signal", "reaction",
                    "unanswered_else", "no_option",
                ):
                    # The utterance changed/restated an answer ("nahi, Sunday
                    # nahi, Monday ko hua tha" at the readback) — whether or
                    # not a yes/no token also matched: say the updated value
                    # back and ask only for the rest. Never the generic "बस
                    # confirm करना है" and never the whole readback again
                    # (cv_2c60d51f61fb). A field named as wrong WITHOUT a new
                    # value (a clear) still takes the NO edge so the flow
                    # re-asks exactly that field.
                    changed = [
                        str(entry.get("variable")) for entry in audit[turn_audit_start:]
                        if entry.get("action") in ("also_updated", "also_captured")
                        and entry.get("variable")
                    ]
                    cleared = any(
                        entry.get("action") in ("also_cleared", "also_invalidated")
                        for entry in audit[turn_audit_start:]
                    )
                    ack_config = _node_config(node).get("correctionAck")
                    # ``variables`` (optional) limits the light acknowledgement
                    # to leaf facts (a date, a payment mode); a change to a fact
                    # that steers the flow (explained? informed?) or invalidates
                    # a derived one walks the flow again instead.
                    ack_vars = ack_config.get("variables") if isinstance(ack_config, dict) else None
                    eligible = not ack_vars or all(v in ack_vars for v in changed)
                    if changed and not cleared and eligible and isinstance(ack_config, dict):
                        ack_locale = lang.split("-")[0].lower()
                        template = str(ack_config.get(ack_locale) or ack_config.get("hi") or "")
                        readback_cfg = _node_config(node).get("readback") or {}
                        localized = readback_cfg.get(ack_locale) or readback_cfg.get("hi") or {}
                        phrases = render_readback_fields(localized, slots, only=set(changed))
                        if template and phrases:
                            fixed_reply = template.replace("{changes}", " ".join(phrases))
                            chosen, why = None, "correction_ack"
                            audit.append({"action": "correction_acknowledged",
                                          "node": awaiting, "variables": changed})
                if (
                    correction is None and chosen is None and not fixed_reply
                    and why == "no_match"
                ):
                    config = _node_config(node)
                    if config.get("elseIsAnswer") is True:
                        # The author declared this hub's else edge to be the
                        # expected free-form answer (a city, a name…), not a
                        # fallback: an unrecognised, signal-less utterance IS
                        # the answer — take the edge now instead of spending
                        # a retry on an LLM turn and re-asking next time.
                        else_edge = _else_edge_of(awaiting)
                        if else_edge is not None:
                            capture = str(config.get("captureVariable") or "").strip()
                            if capture and config.get("semanticCapture"):
                                # The semantic-slots provider owns this answer
                                # (``semanticCapture``). Only a value IT verified
                                # and stored this turn is the answer. Everything
                                # else — the reader found no place, timed out,
                                # answered unreadably or never ran — leaves the
                                # slot untouched: the raw utterance is never the
                                # value (a readback repeated the caller's filler
                                # as the address, cv_21df0c56facf). The hub asks
                                # again (bounded), then takes its authored
                                # fallback with the address still unresolved.
                                if capture in semantic_decided and str(slots.get(capture) or "").strip():
                                    audit.append({"action": "else_answer", "node": awaiting,
                                                  "variable": capture, "source": "semantic"})
                                    chosen, why = else_edge, "else_answer"
                                else:
                                    reason = (
                                        "reader_empty" if capture in semantic_decided
                                        else "reader_failed"
                                        if semantic_active and semantic.get("failed")
                                        else "no_reader"
                                    )
                                    # The spoken words are kept for audit only,
                                    # under their own name; nothing reads them
                                    # as the address.
                                    slots[f"{capture}_raw"] = " ".join(text.split())[:300]
                                    attempts = node_retries.get(awaiting, 0) + 1
                                    node_retries[awaiting] = attempts
                                    audit.append({"action": "capture_unverified", "node": awaiting,
                                                  "variable": capture, "reason": reason,
                                                  "attempt": attempts})
                                    clarification = _capture_clarification(config, lang)
                                    # The hub names its own fallback target
                                    # (``captureFallbackTo``): an edge label
                                    # token would read as an else edge here.
                                    fallback_to = str(config.get("captureFallbackTo") or "").strip()
                                    fallback_edge = next(
                                        (e for e in out_edges if str(e.get("to")) == fallback_to),
                                        None,
                                    ) if fallback_to else None
                                    if attempts <= _capture_max_retries(config) and clarification:
                                        fixed_reply = clarification
                                    elif fallback_edge is not None:
                                        audit.append({"action": "capture_fallback", "node": awaiting,
                                                      "variable": capture, "attempt": attempts,
                                                      "target": str(fallback_edge.get("to"))})
                                        chosen, why = fallback_edge, "capture_fallback"
                                    else:
                                        # Nothing authored to say or to take:
                                        # the brain answers the words in
                                        # context and the hub keeps waiting.
                                        # The slot stays empty.
                                        why = "off_script"
                            else:
                                value, rejected = _else_answer_reading(config, text)
                                guard = _else_answer_guard(config) or {}
                                routed = _guard_route(guard, rejected, out_edges) if rejected else None
                                if routed is not None:
                                    # Said instead of an answer, and the author
                                    # named where that goes (a callback ending
                                    # for "call me tomorrow").
                                    audit.append({"action": "else_answer_routed", "node": awaiting,
                                                  "reason": rejected,
                                                  "target": str(routed.get("to"))})
                                    chosen, why = routed, "else_answer_routed"
                                elif rejected in _NON_ANSWER_REASONS:
                                    # ... and nothing is authored for it: it is
                                    # still no value and no reason to take the
                                    # else edge. "I cannot hear you" gets the
                                    # hub's own question again (bounded); the
                                    # rest is answered by the conversation,
                                    # and the hub keeps waiting.
                                    attempts = node_retries.get(awaiting, 0) + 1
                                    node_retries[awaiting] = attempts
                                    audit.append({"action": "else_answer_rejected", "node": awaiting,
                                                  "reason": rejected, "attempt": attempts})
                                    again = (
                                        _localized_node_prompt(node, lang)
                                        if rejected == "cannot_hear"
                                        and attempts <= _guard_max_rejects(guard) else None
                                    )
                                    if again:
                                        fixed_reply = again
                                    else:
                                        why = "off_script"
                                elif rejected:
                                    # The hub opted into ``elseAnswerGuard``
                                    # and these words are not a value for it
                                    # ("I don't know", a sentence that names
                                    # no place, a word the author listed):
                                    # nothing is captured and the else edge is
                                    # not taken. The hub asks again (bounded),
                                    # then takes its authored fallback; with
                                    # neither authored, the brain answers the
                                    # words in context.
                                    attempts = node_retries.get(awaiting, 0) + 1
                                    node_retries[awaiting] = attempts
                                    audit.append({"action": "else_answer_rejected", "node": awaiting,
                                                  "reason": rejected, "attempt": attempts})
                                    reply = _guard_reply(guard, lang)
                                    fallback_to = str(guard.get("fallbackTo") or "").strip()
                                    fallback_edge = next(
                                        (e for e in out_edges if str(e.get("to")) == fallback_to),
                                        None,
                                    ) if fallback_to else None
                                    if attempts <= _guard_max_rejects(guard) and reply:
                                        fixed_reply = reply
                                    elif attempts > _guard_max_rejects(guard) and fallback_edge is not None:
                                        audit.append({"action": "else_answer_fallback", "node": awaiting,
                                                      "attempt": attempts,
                                                      "target": str(fallback_edge.get("to"))})
                                        chosen, why = fallback_edge, "else_answer_fallback"
                                    else:
                                        why = "off_script"
                                else:
                                    if capture and _guard_expects_place(guard):
                                        # The place that was read is what the
                                        # caller says now: it replaces a value
                                        # an earlier turn left here.
                                        slots[capture] = value
                                    elif capture and not str(slots.get(capture) or "").strip():
                                        slots[capture] = text
                                    audit.append({"action": "else_answer", "node": awaiting,
                                                  "variable": capture or None})
                                    chosen, why = else_edge, "else_answer"
                    if chosen is None and not fixed_reply and why == "no_match":
                        lookahead = _lookahead_answer(awaiting, text, signal)
                        if lookahead is not None:
                            walked, chosen, hub_id = lookahead
                            for walked_edge in walked:
                                trace.append(str(walked_edge.get("to")))
                            audit.append({
                                "action": "intent_lookahead", "node": awaiting,
                                "hub": hub_id,
                                "edge": chosen.get("label") or chosen.get("id"),
                                "skipped": [str(e.get("to")) for e in walked],
                            })
                            why = "lookahead"
                if correction is None and chosen is None and fixed_reply:
                    # Verification/identity gates may remain deterministic:
                    # keep waiting, do not call the LLM, consume retry budget,
                    # or follow an ambiguous catch-all edge.
                    audit.append({"action": "unmatched_fixed", "node": awaiting,
                                  "signal": signal, "reason": why})
                    replies.append(fixed_reply)
                    current = None
                elif correction is None and chosen is None and why in ("off_script", "no_option"):
                    audit.append({"action": "off_script", "node": awaiting,
                                  "signal": signal,
                                  **({"reason": "no_option"} if why == "no_option" else {})})
                    # An option hub hears a statement it cannot place only so
                    # often before its authored else edge takes over: the same
                    # question a third time helps nobody. Questions, requests
                    # to repeat and "one moment" are conversation, not misses.
                    unanswered_else = None
                    if options and not parked and signal not in ("question", "clarify", "hold"):
                        misses = node_retries.get(awaiting, 0) + 1
                        node_retries[awaiting] = misses
                        if misses > _option_misses_allowed(node):
                            unanswered_else = _else_edge_of(awaiting)
                    if unanswered_else is not None:
                        audit.append({"action": "unanswered_else", "node": awaiting,
                                      "target": str(unanswered_else.get("to"))})
                        chosen, why = unanswered_else, "unanswered_else"
                    else:
                        off_script = True
                        current = None  # stay awaiting
                elif correction is None and chosen is None:  # no signal, no literal match
                    retries = node_retries.get(awaiting, 0) + 1
                    node_retries[awaiting] = retries
                    if retries > 1:
                        # Only an AUTHORED fallback advances an unmatched
                        # turn — never the positional first edge.
                        chosen = next(
                            (e for e in out_edges
                             if any(t in _ELSE_LABELS
                                    for t in _edge_tokens(e.get("label", "")))),
                            None,
                        )
                    if chosen is None:
                        # First unmatched turn (and any later one with no
                        # authored else edge): the caller said something the
                        # node does not understand — a canned "didn't catch
                        # that" + re-read of the pitch is exactly the repeat
                        # loop callers complain about. Report off-script so
                        # the brain answers the actual message in context;
                        # the node stays and can still advance next turn.
                        audit.append({"action": "off_script",
                                      "node": awaiting, "signal": signal,
                                      "reason": "no_match"})
                        off_script = True
                        current = None
                    else:
                        why = "else"
                gate = consent_rules.get(str(chosen.get("to"))) if correction is None and chosen is not None else None
                if gate is not None:
                    lowered_reply = text.lower()
                    verdict = _consent.judge(
                        text=consent_text, hub=awaiting, target=str(chosen.get("to")), gate=gate,
                        hits=[
                            (token, str(edge.get("to")))
                            for edge, tokens, _ in edge_meta_from.get(awaiting, []) for token in tokens
                            if _specific_answer_token(token) and not _bare_yes_no_token(token, allow_short=True)
                            and _token_in(token, lowered_reply)
                        ],
                        requested_to=options[requested]["to"] if requested in options else None,
                        signal=signal, evidence=state.get("consent_evidence"), ends=end_nodes,
                        leaning=why == "option_lean",
                    )
                    held_to = verdict.to or str((_else_edge_of(awaiting) or {}).get("to") or "")
                    audit.append({"action": "consent_gate", "node": awaiting, "clear": verdict.clear,
                                  "reason": verdict.reason,
                                  **({"to": held_to} if not verdict.clear and held_to else {})})
                    if not verdict.clear and held_to:
                        # Not carried out on this turn: the caller is asked,
                        # answered, or taken where their own words lead.
                        chosen = {"id": f"consent:{verdict.reason}", "label": f"consent:{verdict.reason}",
                                  "to": held_to}
                        why, answered_option, matched = "consent", None, ""
                if correction is None and chosen is not None:
                    # An intent answer can also carry an upcoming answer
                    # (for example "haan, summary sahi hai aur onboarding
                    # deduction bhi sahi tha"). Capture it before walking to
                    # the next node so that completed ask is skipped.
                    if not captured_here and not capture_blocked:
                        _apply_also_capture(node, capture_text, slots, audit, awaiting)
                    if inferred and answered_option is None:
                        answered_option = next((o["id"] for o in options.values()
                                                if o["edge"] is chosen), None)
                    elif options and answered_option is None and why == "token":
                        answered_literal = (matched, chosen["to"])
                        aliases = [o["id"] for o in options.values()
                                   if o["to"] == chosen["to"] and (
                                       o["id"] == str(chosen.get("id") or "")
                                       or o["meaning"].casefold() == matched.casefold())]
                        if len(aliases) == 1:
                            answered_option = aliases[0]
                    _capture_named_place(node, text, slots, audit, awaiting, why, chosen,
                                         _else_edge_of(awaiting))
                    audit.append({"action": "intent_branch", "node": awaiting,
                                  "edge": chosen.get("label") or chosen.get("id"),
                                  "matched": why, "signal": signal})
                    node_retries.pop(awaiting, None)
                    hub_text = text
                    current, awaiting = str(chosen.get("to")), None
            else:  # a stale awaiting pointer — resume from that node
                awaiting = None

        # 2. Walk the graph until we need input or the flow terminates.
        steps = 0
        while current and current in nodes_by_id and steps < behavior.max_node_steps:
            steps += 1
            if semantic_enabled and provider.is_summary_hub(nodes_by_id[current]) and any(
                value == "unknown" for value in provider.canonical_slots(slots).values()
            ):
                # A correction may retract an EARLIER fact while a later
                # question is pending. Never summarize incomplete slots.
                current = "n_cond_reached"
                continue
            node = turn_node(nodes_by_id[current])
            kind = node.get("kind")
            if not trace or trace[-1] != current:
                trace.append(current)

            if kind == "message":
                if _node_config(node).get("respondFromContext") is True:
                    # The authored flow deliberately hands this turn to the
                    # response model, which can state the exact requested
                    # workflow-verified fact instead of playing a fixed menu.
                    # The graph still advances normally (usually to end).
                    audit.append({"action": "respond_from_context", "node": current})
                    off_script = True
                    context_response = True
                elif _node_config(node).get("silent") is True:
                    # A bookkeeping step (``silent``): records its setSlots
                    # without speaking anything — e.g. "amount_matches" derived
                    # from two known figures, so the flow never asks it.
                    audit.append({"action": "silent_step", "node": current})
                else:
                    _speak(node, _node_text(node, "text", "message"))
                # Opt-in constant assignments (``setSlots: {var: value}``):
                # a branch's terminal message records the OUTCOME the graph
                # just decided ("verification_status": "consistent") so the
                # registration payload and the structured summary carry it.
                # Constants only — never derived from the caller's words.
                set_slots = _node_config(node).get("setSlots")
                if isinstance(set_slots, dict):
                    for key, value in set_slots.items():
                        name = str(key or "").strip()
                        if not name or isinstance(value, (dict, list)):
                            continue
                        if name in kept_slots:
                            continue
                        slots[name] = value
                        audit.append({"action": "slot_set", "node": current,
                                      "variable": name})
                        if (_node_config(node).get("terminalOutcome") is True
                                and name not in terminal_set_slots):
                            terminal_set_slots.append(name)
                current = _next_of(current)
            elif kind == "ask":
                config = _node_config(node)
                variable = str(config.get("variable") or node.get("id"))
                offered_from_hub = (
                    not entry_text and bool(hub_text)
                    and config.get("consumePrecedingUtterance") is True
                )
                offered = hub_text if offered_from_hub else entry_text
                if offered and (_ask.answer_is_rejected(node, offered)
                                or _ask.unsafe_visit_answer(config, offered, lang, slots)):
                    # Entry/hub consumption must obey the same exclusion as
                    # answers to an already waiting ask (including partials).
                    audit.append({"action": "answer_rejected", "node": current})
                    offered = ""
                    entry_text = hub_text = ""
                if accept_identity(node, offered):
                    entry_text = hub_text = ""
                    current = _next_of(current)
                    continue
                if config.get("skipIfCorrectedThisTurn") is True and any(
                    entry.get("action") in _CORRECTION_ACTIONS
                    for entry in audit[turn_audit_start:]
                ):
                    # "Which part is wrong?" is pointless when the utterance
                    # that rejected the summary already carried the fix
                    # ("nahi, guard ko nahi — customer ko diya tha"): the
                    # corrected slots are in place, so walk on and let the
                    # flow re-verify instead of asking the caller to repeat.
                    audit.append({"action": "correction_skipped",
                                  "node": current, "variable": variable})
                    current = _next_of(current)
                    continue
                existing = slots.get(variable)
                context_key = str(config.get("prefillFromContext") or "").strip()
                if (
                    (existing is None or not str(existing).strip())
                    and context_key
                    and context_key in context_values
                    and context_values[context_key] is not None
                    and str(context_values[context_key]).strip()
                ):
                    existing = context_values[context_key]
                    slots[variable] = existing
                    audit.append({"action": "slot_prefilled", "node": current,
                                  "variable": variable,
                                  "context_key": context_key})
                if existing is not None and str(existing).strip() != "":
                    # A secondary capture is still caller-provided data. It
                    # must not bypass confirmation merely because its slot
                    # was filled before this ask was reached.
                    from shared.orchestration.identifier_confirmation import identifier_kind
                    captures = [e for e in audit if e.get("variable") == variable
                                and e.get("action") in ("slot_filled", "entry_slot_filled",
                                                        "also_captured", "also_updated", "identifier_corrected")]
                    if (identifier_kind(node, variable) and captures
                            and not captures[-1].get("confirmed")
                            and not config.get("_externalIdentifierConfirmation")):
                        if confirm_entry(node, existing, text or str(existing)):
                            awaiting, current = current, None
                            continue
                        # A masked secondary value cannot be reconstructed
                        # safely: ask for it instead of guessing its digits.
                        slots.pop(variable, None)
                        _speak(node, _question(node, retrying=False, lang=lang))
                        awaiting, current = current, None
                        continue
                    # A related journey or the node's explicitly selected
                    # call-context fact already supplied the value. Reuse it
                    # without asking again; downstream APIs still revalidate.
                    audit.append({"action": "slot_reused", "node": current,
                                  "variable": variable})
                    current = _next_of(current)
                elif config.get("prefillOnly") is True:
                    # Optional ticket metadata is read from context only;
                    # it must not add questions to the incident collector.
                    current = _next_of(current)
                elif offered and _ask_is_free_text(node, variable):
                    # A free-text first ask ("बताइए — क्या हुआ था?") and the
                    # utterance that ROUTED here may already BE the answer: a
                    # partner who tells the whole story in reply to the
                    # greeting (cv_c64a7de63300 — the flow then asked "what
                    # happened?", got "I just told you", and re-asked answers
                    # already given). An opener is never swallowed blindly:
                    # the proof is the same capture_evidence rule the awaiting
                    # path uses — the narrative must fill at least one
                    # downstream answer. Then the story is stored, the node's
                    # optional ``consumedReply`` (e.g. the ticket facts
                    # WITHOUT the question, under the node's response mode /
                    # ``consumedDirective``) is spoken and the flow moves on.
                    before = len(audit)
                    _apply_also_capture(node, offered, slots, audit, current)
                    if semantic_answers or _ask._understood_narrative(node, semantic, signal) or any(
                        entry.get("action") in _HUB_CAPTURE_ACTIONS
                        for entry in audit[before:]
                    ):
                        slots[variable] = offered.strip()
                        audit.append({"action": "capture_evidence", "node": current,
                                      "from_entry": not offered_from_hub,
                                      "from_hub": offered_from_hub})
                        audit.append({"action": "entry_slot_filled",
                                      "node": current, "variable": variable})
                        entry_text = hub_text = ""
                        consumed = str(config.get("consumedReply") or "").strip()
                        if consumed and current in heard_nodes:
                            # The caller already heard this node's reply
                            # (the ticket readout) earlier in the call — a
                            # re-entry must not read the same facts again.
                            audit.append({"action": "consumed_reply_skipped",
                                          "node": current, "reason": "already_heard"})
                            consumed = ""
                        if consumed:
                            consumed_config = {
                                **config,
                                "responseDirective": str(
                                    config.get("consumedDirective")
                                    or config.get("responseDirective") or ""
                                ),
                                "responseDirectiveVariants": [],
                                # The consumed reply carries no question: the
                                # node's question literals must not apply.
                                "responseMustInclude": [],
                                "responseMustIncludeByLanguage": {},
                            }
                            _speak({**node, "config": consumed_config}, consumed)
                        current = _next_of(current)
                    else:
                        _speak(node, _question(node, retrying=False, lang=lang))
                        awaiting, current = current, None
                elif offered and not _ask_is_free_text(node, variable):
                    # The utterance that ROUTED into this workflow may already
                    # contain the requested value (often a bare booking/order
                    # ID). Consume it here instead of asking the caller to say
                    # the same number again. A partial dictated identifier is
                    # held exactly like a later answer and gets a short,
                    # non-apologetic continuation prompt.
                    entry_value = _extract_ask_value(node, variable, offered)
                    if entry_value is not None:
                        if confirm_entry(node, entry_value, offered):
                            entry_text = hub_text = ""
                            awaiting, current = current, None
                            continue
                        slots[variable] = entry_value
                        audit.append({"action": "entry_slot_filled",
                                      "node": current, "variable": variable})
                        _apply_also_capture(node, offered, slots, audit,
                                            current)
                        entry_text = hub_text = ""
                        if _ask.reject_invalid_answer(node, current, slots, audit, lang,
                                                      replies, node_retries):
                            # The consumed utterance carried an impossible or
                            # past day/time (node config ``validation``): the
                            # rejection reply is spoken and the ask stays open
                            # for a corrected answer.
                            awaiting, current = current, None
                        else:
                            current = _next_of(current)
                    else:
                        from shared.orchestration.spoken_numbers import (
                            digits_dominant,
                            spoken_digit_sequence,
                        )

                        entry_digits = (
                            spoken_digit_sequence(offered)
                            if _ask_expects_digits(node, variable)
                            and digits_dominant(offered)
                            else ""
                        )
                        if entry_digits:
                            held = entry_digits[:_MAX_PENDING_DIGITS]
                            pending_digits[current] = held
                            audit.append({"action": "digits_partial", "node": current,
                                          "held_digits": len(held),
                                          "from_entry": True})
                            replies.append(
                                canned("wf_digits_partial_count", lang)
                                .replace("{count}", str(len(held)))
                            )
                            entry_text = hub_text = ""
                            awaiting, current = current, None
                        else:
                            _speak(node, _question(node, retrying=False, lang=lang))
                            awaiting, current = current, None
                else:
                    _speak(node, _question(node, retrying=False, lang=lang))
                    awaiting, current = current, None
            elif kind == "intent":
                if entry_text:
                    # First intent node after a workflow entry: the utterance
                    # that triggered the flow carries meaning of its own —
                    # consume it when an edge explicitly supports its signal.
                    # entry_text IS this turn's text, so the (decision-first)
                    # signal computed above applies to it directly.
                    entry_signal = signal
                    entry_text = ""  # single use, matched or not
                    reuse_verified_subject = slots.get("customer_verified") is True
                    if entry_signal in _ENTRY_SIGNALS or reuse_verified_subject:
                        chosen, why = _choose_intent_edge(
                            edge_meta_from.get(current, []), text, entry_signal, behavior
                        )
                        if chosen is not None and (
                            why == "signal"
                            or (reuse_verified_subject and why == "token")
                        ):
                            audit.append({"action": "intent_entry_branch",
                                          "node": current,
                                          "edge": chosen.get("label") or chosen.get("id"),
                                          "signal": entry_signal})
                            current = str(chosen.get("to"))
                            continue
                    if not _unmatched_reply(node):
                        # The entry utterance may answer a LATER hub outright
                        # ("I am a graduate" after the LLM already asked the
                        # qualification off-workflow) — jump there instead of
                        # restarting the pitch. The first hub's own literal
                        # edges are deliberately not consulted: a bare "haan"
                        # answered the greeting, not this rung.
                        lookahead = _lookahead_answer(current, text, entry_signal)
                        if lookahead is not None:
                            walked, chosen, hub_id = lookahead
                            for walked_edge in walked:
                                trace.append(str(walked_edge.get("to")))
                            audit.append({
                                "action": "intent_lookahead", "node": current,
                                "hub": hub_id,
                                "edge": chosen.get("label") or chosen.get("id"),
                                "skipped": [str(e.get("to")) for e in walked],
                                "from_entry": True,
                            })
                            _apply_also_capture(nodes_by_id[hub_id], text, slots,
                                                audit, hub_id)
                            current = str(chosen.get("to"))
                            continue
                prompt = _node_text(node, "prompt", "question", "text",
                                    fallback_label=False)
                _speak(node, prompt or canned("wf_how_help", lang))
                awaiting, current = current, None
            elif kind == "condition":
                result = _evaluate_condition(_node_config(node), slots)
                edge = _pick_edge_by_flag(edges_from.get(current, []), result)
                audit.append({"action": "condition", "node": current,
                              "result": result,
                              "edge": (edge or {}).get("label") or (edge or {}).get("id")})
                current = str(edge.get("to")) if edge else None
            elif kind == "api":
                config = _node_config(node)
                tool = str(
                    config.get("connection") or config.get("connectionId")
                    or config.get("name") or node.get("label") or ""
                ).strip()
                succeeded = False
                if tool:
                    # Live execution through the backend-validated executor:
                    # tenant/bot scoping, schema, idempotency, timeout/retry
                    # and masking are enforced there, not here.
                    from shared.orchestration.tool_executor import get_tool_executor

                    args = {k: v for k, v in slots.items()
                            if not isinstance(v, (dict, list))
                            and v not in (config.get("omitSlotValues") or [])}
                    # Opt-in call-context passthrough (``contextArgs``): named
                    # call-context values (a dialer-supplied ticket id, the
                    # partner id) ride along in the payload WITHOUT becoming
                    # workflow slots — the runtime-context trust model stays
                    # intact (slots come only from the caller's answers).
                    # Absent/empty keys are simply not sent, never invented.
                    for key in _api_context_args(config):
                        value = context_values.get(key)
                        if value is None or isinstance(value, (dict, list)):
                            continue
                        if str(value).strip() == "":
                            continue
                        args.setdefault(key, value)
                    # Opt-in runtime metadata (``includeMetadata``): the ids a
                    # ticketing system needs to correlate the call.
                    for key, value in _api_metadata(config, state).items():
                        args.setdefault(key, value)
                    tool_started_at = time.time() * 1000
                    result = await get_tool_executor().execute(
                        tenant_id=state.get("tenant_id", ""),
                        bot_id=state.get("bot_id", ""),
                        tool=tool,
                        args=args,
                        workflow=state.get("workflow"),
                        session_id=str(state.get("session_id") or ""),
                        customer_verified=bool(slots.get("customer_verified")),
                        context_values=context_values,
                        mock_results=state.get("mock_tool_results"),
                    )
                    succeeded = result.ok
                    # Mapped response fields become slots for later condition
                    # nodes ("payment_status equals completed" etc.).
                    for key, value in (result.mapped or {}).items():
                        slots.setdefault(str(key), value)
                    audit_event = getattr(result, "audit_event", None)
                    # Older extension executors may expose only the original
                    # result contract; retain their status without inventing I/O.
                    tool_event = audit_event() if callable(audit_event) else {
                        "ok": result.ok, "status": result.status, "mocked": result.mocked,
                    }
                    audit.append({"action": "api_call", "node": current,
                                  "name": tool, **tool_event,
                                  "started_at": tool_started_at,
                                  "completed_at": time.time() * 1000})
                else:
                    audit.append({"action": "api_call_skipped", "node": current,
                                  "reason": "no connection configured"})
                _speak(node, _node_text(node, "text", fallback_label=False))
                out_edges = edges_from.get(current, [])
                wanted = (
                    ("success", "ok", "done") if succeeded
                    else ("failure", "failed", "error", "fallback")
                )
                edge = next(
                    (e for e in out_edges
                     if any(t in wanted for t in _edge_tokens(e.get("label", "")))),
                    out_edges[0] if out_edges else None,
                )
                current = str(edge.get("to")) if edge else None
            elif kind == "knowledge":
                answer = await _knowledge_answer(state, node, slots)
                answered = answer is not None
                replies.append(
                    answer
                    or _node_text(node, "fallbackText", fallback_label=False)
                    or canned("wf_kb_miss", lang)
                )
                audit.append({"action": "knowledge", "node": current,
                              "answered": answered})
                out_edges = edges_from.get(current, [])
                wanted = ("answered", "found") if answered else ("no answer", "not found", "fallback")
                edge = next(
                    (e for e in out_edges
                     if any(t in wanted for t in _edge_tokens(e.get("label", "")))),
                    out_edges[0] if out_edges else None,
                )
                current = str(edge.get("to")) if edge else None
            elif kind == "handover":
                # Handoff/call-control confirmations are always deterministic:
                # a handover node's text is spoken as authored regardless of
                # any configured response mode.
                spoken = _node_text(node, "text", fallback_label=False) or canned(
                    "wf_handover", lang
                )
                replies.append(spoken)
                queue = _node_config(node).get("queue")
                handoff_data = _handover_context(_node_config(node), context_values)
                # Names only — the forwarded values never reach the audit.
                audit.append({"action": "handover", "node": current,
                              "queue": queue,
                              **({"data_keys": sorted(handoff_data)}
                                 if handoff_data else {})})
                handoff_queue = str(queue) if queue else None
                status = "handoff"
                current = None
            elif kind == "end":
                _speak(node, _node_text(node, "text", fallback_label=False))
                status = "done"
                current = None
            else:  # start / unknown kinds pass through
                current = _next_of(current)
                if current is None and kind not in ("start",):
                    status = "done"

            if current is None and awaiting is None and status == "collecting":
                status = "done"

        if steps >= behavior.max_node_steps:
            logger.warning("workflow definition %s exceeded step budget", definition.get("id"))
            status = "error"
            replies.append(canned("wf_error", lang))

        if semantic_enabled:
            slots.update(provider.canonical_slots(slots))
        reply_text = " ".join(r for r in replies if r).strip()
        if not reply_text and not off_script:
            reply_text = canned("wf_anything_else", lang)
        awaiting_prompt = (
            _localized_node_prompt(nodes_by_id[awaiting], lang)
            if awaiting and awaiting in nodes_by_id else None
        )
        awaiting_identifier = None
        if awaiting and awaiting in nodes_by_id:
            paused_node = nodes_by_id[awaiting]
            if paused_node.get("kind") == "ask":
                paused_variable = str(
                    _node_config(paused_node).get("variable")
                    or paused_node.get("id")
                )
                if (_ask_expects_digits(paused_node, paused_variable)
                        and awaiting not in pending_confirmations):
                    awaiting_identifier = {
                        "node": awaiting,
                        "variable": paused_variable,
                        "entity": _ask_entity(paused_node, paused_variable),
                        "held_digits": pending_digits.get(awaiting, ""),
                    }
        # Existing matchers may accept a tagged gate even without a semantic
        # override (for example during provider failure). Synchronize from
        # that actual fresh capture too, never a reused/prefilled old slot.
        if identity_confirmation is None:
            for entry in audit[turn_audit_start:]:
                if entry.get("action") not in ("slot_filled", "entry_slot_filled"):
                    continue
                accepted_node = nodes_by_id.get(str(entry.get("node")))
                accepted_values = _identity_confirmation_values(accepted_node)
                if accepted_values is None:
                    continue
                variable = str(_node_config(accepted_node)["variable"])
                if entry.get("variable") != variable:
                    continue
                outcome = next((name for name, value in accepted_values.items()
                                if name in ("confirmed", "denied")
                                and slots.get(variable) == value), None)
                if outcome is not None:
                    identity_confirmation = {
                        "outcome": outcome, "node": str(accepted_node["id"]),
                        "variable": variable,
                    }
                    audit.append({"action": "identity_confirmation", **identity_confirmation})
                    break
        return {
            **state,
            "slots": slots,
            "readback_values": retain_readback_values(
                list(nodes_by_id.values()), slots, audit[turn_audit_start:], text,
                state.get("pending_digits") or {}, state.get("readback_values") or {},
                confirmed_values={
                    str(value["variable"]): value["raw"]
                    for value in (state.get("pending_identifier_confirmations") or {}).values()
                    if any(e.get("action") == "identifier_confirmed"
                           and e.get("variable") == value["variable"]
                           for e in audit[turn_audit_start:])
                },
            ),
            "semantic_extraction": None,
            "node_retries": node_retries,
            "pending_digits": pending_digits,
            "pending_identifier_confirmations": pending_confirmations,
            "audit": audit,
            "trace": trace,
            "current_node": awaiting or current,
            "awaiting": awaiting,
            "handoff_queue": handoff_queue,
            "handoff_data": handoff_data or None,
            "off_script": off_script,
            "context_response": context_response,
            "awaiting_prompt": ("Please confirm the identifier just read back, or repeat the correct one."
                                if awaiting in pending_confirmations else awaiting_prompt),
            "awaiting_identifier": awaiting_identifier,
            "signal": signal,
            "signal_override": None,  # input-only; never survives the turn
            "signal_authoritative": False,
            "offer_key": None, "option_override": None, "consent_evidence": None,
            "option_judged": False,
            "call_control": None,
            "call_control_handled": control if control_target is not None else None,
            "answered_literal": answered_literal,
            "answered_option": _resolved_option(
                answer_hub, answered_option, trace, awaiting, effective_options),
            "turn_side_effects": any(
                entry.get("action") in ("api_call", "handover")
                for entry in audit[turn_audit_start:]
            ),
            "identity_resolution": None,
            "identity_confirmation": identity_confirmation,
            "terminal_set_slots": (
                terminal_set_slots if status == "done" and not awaiting else []
            ),
            "status": status if not awaiting else "collecting",
            "reply": reply_text,
            "response_mode": aggregate_response_mode(segment_modes),
            "response_directives": response_directives,
            "response_must_include": response_must_include,
            "spoken_nodes": spoken_nodes,
            "spoken_this_turn": spoken_this_turn,
        }

    graph = StateGraph(WorkflowState)
    graph.add_node("step", _step)
    graph.set_entry_point("step")
    graph.add_edge("step", END)
    compiled = graph.compile(checkpointer=checkpointer)
    compiled.hub_fields = hub_fields
    return compiled


# Checkpoint connections. The saver serialises its own operations, so one
# connection carries the load; the second lets a replacement come up while a
# dead one is being discarded.
_CHECKPOINT_POOL_MAX = 2
# How long a turn waits for a usable connection before it fails. Kept well
# under the workflow turn timeout so a database outage is reported as an
# error on that turn instead of ending the workflow as timed out.
_CHECKPOINT_POOL_TIMEOUT_S = 3.0
_CHECKPOINT_POOL_OPEN_TIMEOUT_S = 10.0


async def _open_postgres_checkpointer(conninfo: str):
    """Open the PostgreSQL checkpointer on a self-healing connection pool.

    The saver used to hold ONE connection for the life of the process. When
    the server dropped it (PostgreSQL crash recovery on a full disk, a
    pooler restart, an admin kill), every later workflow turn of every call
    failed with ``OperationalError: the connection is closed`` until the
    service was restarted. The pool verifies a connection when a turn takes
    it and replaces a dead one, so the next turn works as soon as the
    database accepts connections again.

    Connection options are the ones ``AsyncPostgresSaver.from_conn_string``
    uses, so queries behave exactly as before.
    """
    from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver
    from psycopg.rows import dict_row
    from psycopg_pool import AsyncConnectionPool

    pool = AsyncConnectionPool(
        conninfo,
        min_size=1,
        max_size=_CHECKPOINT_POOL_MAX,
        timeout=_CHECKPOINT_POOL_TIMEOUT_S,
        open=False,
        check=AsyncConnectionPool.check_connection,
        kwargs={"autocommit": True, "prepare_threshold": 0, "row_factory": dict_row},
        name="workflow-checkpoints",
    )
    try:
        await pool.open(wait=True, timeout=_CHECKPOINT_POOL_OPEN_TIMEOUT_S)
        saver = AsyncPostgresSaver(pool)
        await saver.setup()
    except BaseException:
        await pool.close()
        raise
    return pool, saver


# A definition at or above any of these sizes is prepared in a worker thread;
# a smaller one is built where it is asked for, as always. Building costs
# about 0.25 ms per node or edge plus the classification of its edge-label
# tokens, and compiling entity patterns about 5 µs per character of regex, so
# a flow under these sizes takes a few milliseconds — less than one audio
# frame and less than a thread hand-over is worth — while the 755-node,
# 2,530-edge flow that prompted this takes 0.6-0.9 s to build and 5 s to
# compile its 1 MB of patterns.
_THREAD_BUILD_MIN_ELEMENTS = 150        # nodes + edges
_THREAD_BUILD_MIN_LABEL_CHARS = 4_000   # all edge labels together
_THREAD_BUILD_MIN_PATTERN_CHARS = 4_000  # all entity patterns together


def _builds_in_thread(definition: dict) -> bool:
    """Whether a definition is heavy enough to prepare off the event loop."""
    edges = definition.get("edges") or []
    if len(definition.get("nodes") or []) + len(edges) >= _THREAD_BUILD_MIN_ELEMENTS:
        return True
    labels = 0
    for edge in edges:
        label = edge.get("label") if isinstance(edge, dict) else None
        if isinstance(label, str):
            labels += len(label)
    if labels >= _THREAD_BUILD_MIN_LABEL_CHARS:
        return True
    from shared.orchestration import entity_extractor

    return sum(map(len, entity_extractor.patterns_in(definition))) >= _THREAD_BUILD_MIN_PATTERN_CHARS


def _build_ready_graph(definition: dict, checkpointer) -> Any:
    """The worker-thread job for a large definition: its graph, with every
    entity pattern it carries already compiled.

    Patterns are compiled on first use, and first use is a caller's turn on
    the event loop. One large flow carries 228 patterns (1 MB of regex); its
    first turn needs 35 of them and compiling those stopped the audio of
    every call in the process for 0.8 s on a fast machine and 2.2 s on the
    demo server (2026-12-04), even though the graph itself was built in a
    thread. So the graph is handed out only once its patterns are compiled:
    a turn that arrives earlier waits for this job with the loop free."""
    graph = build_definition_graph(definition, checkpointer)
    from shared.orchestration import entity_extractor

    try:
        entity_extractor.precompile_patterns(definition)
    except Exception:  # noqa: BLE001 — a turn compiles what it needs, as before
        logger.warning("pattern precompile failed for workflow %s", definition.get("id"), exc_info=True)
    return graph


class WorkflowEngine:
    """Runs LangGraph workflows with PostgreSQL-backed checkpoints."""

    def __init__(self) -> None:
        self._checkpointer = None
        self._graphs: dict[str, Any] = {}
        self._lock = asyncio.Lock()
        self._checkpoint_pool = None
        # thread_id → (graph, state values BEFORE the last turn). A late
        # transcript merge rewinds the brain's turn; the checkpointed
        # workflow state must rewind with it (cv_30327c49bb47: the cancelled
        # first turn had already consumed the readout ask, so the merged
        # utterance was stored as the "story" and the readout never played).
        self._pre_turn: dict[str, tuple[Any, dict]] = {}
        # Graph builds in flight (key → future of the worker-thread job) and
        # the background tasks that started one before any turn asked (held
        # so they are not collected).
        self._graph_builds: dict[str, asyncio.Future] = {}
        self._background: set[asyncio.Future] = set()

    async def _get_checkpointer(self):
        if self._checkpointer is not None:
            return self._checkpointer
        async with self._lock:
            if self._checkpointer is not None:
                return self._checkpointer
            settings = get_settings()
            try:
                pg_user = quote(str(settings.postgres_user), safe="")
                pg_password = quote(str(settings.postgres_password), safe="")
                conninfo = (
                    f"postgresql://{pg_user}:{pg_password}"
                    f"@{settings.postgres_host}:{settings.postgres_port}"
                    f"/{settings.postgres_database}"
                )
                self._checkpoint_pool, self._checkpointer = (
                    await _open_postgres_checkpointer(conninfo)
                )
                logger.info("workflow checkpoints: PostgreSQL")
            except Exception:  # noqa: BLE001 - degrade, never block calls
                logger.exception("Postgres checkpointer unavailable; using in-memory saver")
                self._checkpointer = MemorySaver()
        return self._checkpointer

    async def _get_builder_graph(self, workflow_name: str):
        builder = _extensions.graph_builders()[workflow_name]
        key = builder.__name__
        if key not in self._graphs:
            self._graphs[key] = builder(await self._get_checkpointer())
        return self._graphs[key]

    def refresh_hub(self, graph_key, hub, code):
        """Use the same compiled version that produced the pending menu."""
        graph = self._graphs.get(graph_key)
        return graph.hub_fields(hub, code) if graph is not None else None

    async def _get_definition_graph(self, definition: dict):
        """The compiled graph of a saved definition, built once per version.

        Keyed by id+version: a saved edit compiles a fresh graph immediately.
        A large definition (:func:`_builds_in_thread`) is prepared in a
        worker thread (:func:`_build_ready_graph`). Building it is pure CPU
        (0.6-0.9 s for a 755-node flow, then 5 s of pattern compiling) and
        used to run on the event loop, where it froze every call of the
        process for that long the first time a process saw a workflow
        version. Callers that arrive while a job is running wait for that
        one job; a caller that is cancelled (barge-in, turn timeout) leaves
        it running for the others. A small definition is built right here,
        in a few milliseconds, exactly as before.
        """
        key = _graph_key(definition)
        graph = self._graphs.get(key)
        if graph is not None:
            return graph
        checkpointer = await self._get_checkpointer()
        graph = self._graphs.get(key)
        if graph is not None:
            return graph
        build = self._graph_builds.get(key)
        if build is not None and build.get_loop() is not asyncio.get_running_loop():
            build = None  # left behind by a loop that is gone: build again
        if build is None:
            if not _builds_in_thread(definition):
                graph = self._graphs[key] = build_definition_graph(definition, checkpointer)
                return graph
            build = asyncio.ensure_future(
                asyncio.to_thread(_build_ready_graph, definition, checkpointer)
            )
            self._graph_builds[key] = build

            def _built(done: asyncio.Future, key: str = key) -> None:
                if self._graph_builds.get(key) is done:
                    del self._graph_builds[key]
                if done.cancelled() or done.exception() is not None:
                    return  # the next caller builds again and sees the error
                self._graphs.setdefault(key, done.result())

            build.add_done_callback(_built)
        return await asyncio.shield(build)

    def prewarm_definition(self, definition: dict | None) -> None:
        """Start building a large definition's graph in the background (no-op
        when it is built or building, and for a small one, which its first
        turn builds in a few milliseconds). Never raises and never waits: the
        first workflow turn finds the graph ready, or waits for this build."""
        if not isinstance(definition, dict) or "id" not in definition or "version" not in definition:
            return
        key = _graph_key(definition)
        if key in self._graphs or key in self._graph_builds or not _builds_in_thread(definition):
            return
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:  # no running loop: nothing to warm
            return
        task = loop.create_task(self._get_definition_graph(definition))
        self._background.add(task)

        def _done(done: asyncio.Future) -> None:
            self._background.discard(done)
            if not done.cancelled() and done.exception() is not None:
                logger.warning("workflow graph prewarm failed for %s: %r", key, done.exception())

        task.add_done_callback(_done)

    async def warm_flow(
        self, *, tenant_id: str, bot_id: str, workflow_name: str,
        pinned_versions: dict | None = None,
    ) -> bool:
        """Load the named flow and wait until its graph is ready, patterns
        included, opening the checkpointer on the way. For process start-up,
        before the process takes a call: done during a call, the same work
        competes with that call's audio. True when a saved definition was
        prepared; False when the name matches none. Errors propagate."""
        definition = await to_thread_abandonable(
            load_workflow_definition, tenant_id, bot_id, workflow_name,
            *((pinned_versions,) if pinned_versions else ()),
        )
        if not isinstance(definition, dict) or "id" not in definition or "version" not in definition:
            return False
        await self._get_definition_graph(definition)
        if not _builds_in_thread(definition):
            # A large flow's job compiled its patterns; a small one's first
            # turns would, a few at a time. Nothing waits on this here.
            from shared.orchestration import entity_extractor

            await asyncio.to_thread(entity_extractor.precompile_patterns, definition)
        return True

    def prewarm_flow(
        self, *, tenant_id: str, bot_id: str, workflow_name: str,
        pinned_versions: dict | None = None,
    ) -> None:
        """Start preparing the named flow in the background, for a call that
        has just connected and will enter it. Never raises and never waits;
        without a running loop it does nothing. The lookup is the one
        :meth:`flow_declarations` makes, which starts the build."""
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            return
        task = loop.create_task(self.flow_declarations(
            tenant_id=tenant_id, bot_id=bot_id, workflow_name=workflow_name,
            pinned_versions=pinned_versions,
        ))
        self._background.add(task)
        task.add_done_callback(self._background.discard)

    async def handle_turn(
        self,
        *,
        session_id: str,
        tenant_id: str,
        bot_id: str,
        workflow_name: str,
        user_text: str,
        timeout_seconds: float = 10.0,
        signal: str | None = None,
        signal_authoritative: bool = False,
        identity_resolution: str | None = None,
    ) -> tuple[str, bool]:
        """Advance the workflow one turn. Returns (reply, finished)."""
        result = await self.handle_turn_detailed(
            session_id=session_id,
            tenant_id=tenant_id,
            bot_id=bot_id,
            workflow_name=workflow_name,
            user_text=user_text,
            timeout_seconds=timeout_seconds,
            signal=signal,
            signal_authoritative=signal_authoritative,
            identity_resolution=identity_resolution,
        )
        return result["reply"], result["done"]

    async def start_extraction(
        self,
        *,
        session_id: str,
        tenant_id: str,
        bot_id: str,
        workflow_name: str,
        user_text: str,
        language: str | None = None,
        initial_slots: dict | None = None,
        reset_state: bool = False,
        history: list[dict] | None = None,
        llm=None,
        pinned_versions: dict | None = None,
    ) -> PreparedExtraction | None:
        """Start this turn's semantic extraction now, before the turn is
        known to reach the workflow (the voice brain calls it at dispatch, in
        parallel with the decision). Same definition, checkpointed state and
        inputs :meth:`handle_turn_detailed` would use; None when the flow runs
        no LLM extraction. Read-only: the graph state is not touched."""
        if llm is None:
            return None
        try:
            definition = await to_thread_abandonable(
                load_workflow_definition, tenant_id, bot_id, workflow_name,
                *((pinned_versions,) if pinned_versions else ()),
            )
        except Exception:  # noqa: BLE001 — the turn extracts as before
            logger.exception("workflow definition lookup failed for %s", workflow_name)
            return None
        provider = _extensions.semantic_provider_for(definition)
        if definition is None or provider is None:
            return None
        graph = await self._get_definition_graph(definition)
        thread = {"configurable": {"thread_id": f"{session_id}:{workflow_name}"}}
        try:
            snapshot = await graph.aget_state(thread)
            previous = dict(getattr(snapshot, "values", None) or {})
        except Exception:  # noqa: BLE001 — the turn extracts as before
            return None
        kwargs = _semantic_extraction_kwargs(
            definition, provider, previous, reset_state=reset_state,
            initial_slots=initial_slots, user_text=user_text,
            history=history, language=language,
        )
        if kwargs is None:
            return None
        return PreparedExtraction(
            _extraction_key(kwargs),
            asyncio.ensure_future(provider.extract(llm, **kwargs)),
        )

    async def handle_turn_detailed(
        self,
        *,
        session_id: str,
        tenant_id: str,
        bot_id: str,
        workflow_name: str,
        user_text: str,
        timeout_seconds: float = 10.0,
        language: str | None = None,
        mock_tool_results: dict | None = None,
        signal: str | None = None,
        signal_authoritative: bool = False,
        answer_option: str | None = None,
        answer_option_judged: bool = False,
        offer_key: tuple | None = None,
        disable_inference: bool = False,
        call_control: str | None = None,
        identity_resolution: str | None = None,
        initial_slots: dict | None = None,
        context_values: dict | None = None,
        reset_state: bool = False,
        heard_nodes: list[str] | None = None,
        llm=None,
        history: list[dict] | None = None,
        pause_for_context: bool = False,
        pinned_versions: dict | None = None,
        extraction_ahead: "asyncio.Future[PreparedExtraction | None] | None" = None,
        consent_evidence: dict | None = None,
    ) -> dict:
        """Advance one turn and return the full execution detail.

        Resolution order: the bot's SAVED workflow definitions (matched by id,
        slugified name or exact name) run first; the hardcoded reference
        builders remain as fallbacks; an unknown name ends the flow with a
        clear reply instead of silently running an unrelated graph.

        ``signal`` is the semantic signal of the utterance as decided by the
        Goal Engine (validated). When provided, intent-node edge selection
        routes on it instead of re-deriving meaning from regex patterns.
        Set ``signal_authoritative=True`` when a validated decision supplied
        it: an explicit None then stays None rather than triggering regex
        fallback. The default preserves legacy callers without a decision.

        ``identity_resolution`` is a validated current reply (confirmed or
        denied), consumed only at an opt-in identity ask. Its authored
        confirmationValues choose the captured value; it cannot write an
        arbitrary slot and never survives this turn.

        ``heard_nodes`` is the delivery channel's report of which nodes'
        replies the caller heard to completion (see ``WorkflowState``).
        Leave it None for text channels, where everything spoken is heard.

        ``extraction_ahead`` is :meth:`start_extraction` for this turn, started
        before the caller knew the turn would reach the workflow: its semantic
        extraction is used only when its inputs equal this turn's, else it is
        cancelled and the extraction runs here as before.
        """
        definition: dict | None = None
        try:
            definition = await to_thread_abandonable(
                load_workflow_definition, tenant_id, bot_id, workflow_name,
                # Pins are passed only when present: the three-argument form
                # stays valid for every existing loader override.
                *((pinned_versions,) if pinned_versions else ()),
            )
        except Exception:  # noqa: BLE001 — control-plane DB down ≠ dead call
            logger.exception("workflow definition lookup failed for %s", workflow_name)

        if definition is not None:
            graph = await self._get_definition_graph(definition)
            source = "definition"
        elif workflow_name in _extensions.graph_builders():
            graph = await self._get_builder_graph(workflow_name)
            source = "builtin"
        else:
            logger.warning(
                "unknown workflow '%s' for bot %s — no saved definition or builder",
                workflow_name, bot_id,
            )
            return {
                "reply": canned("wf_missing", language),
                "done": True, "status": "error", "source": "missing",
                "workflowId": None, "trace": [], "slots": {},
            }

        if call_control and _call_control_target(definition, call_control) is None:
            # The flow declares no closing of its own for this request: nothing
            # is read, run or changed, and the delivery layer handles it.
            return {
                "reply": "", "done": False, "status": "unhandled", "source": source,
                "workflowId": (definition or {}).get("id"), "trace": [], "slots": {},
                "callControlHandled": None,
            }

        thread = {"configurable": {"thread_id": f"{session_id}:{workflow_name}"}}
        previous = {}
        try:
            snapshot = await graph.aget_state(thread)
            previous = dict(getattr(snapshot, "values", None) or {})
            self._pre_turn[thread["configurable"]["thread_id"]] = (
                graph, previous, user_text
            )
        except Exception:  # noqa: BLE001 — rollback is best-effort bookkeeping
            self._pre_turn.pop(thread["configurable"]["thread_id"], None)
        readback_pending = configured_readback(
            (definition or {}).get("nodes") or [], user_text,
            previous.get("slots") or {}, previous.get("audit") or [],
            language or "en", previous.get("readback_values"),
        ) if previous.get("awaiting") and not reset_state else None
        partial_identifier_readback = bool(
            previous.get("awaiting_identifier")
            and _ask.identifier_readback_request(user_text)
        )
        if (pause_for_context and previous.get("awaiting") and not reset_state
                and readback_pending is None and not partial_identifier_readback):
            # A standalone question about this call must not fill a free-text
            # slot, match a yes/no edge, burn retries or execute an action.
            # Read the pending step without invoking or updating its graph.
            pending = next((n for n in (definition or {}).get("nodes") or []
                            if n.get("id") == previous["awaiting"]), {})
            _drop_extraction_ahead(extraction_ahead)
            # While an identifier that was read back waits to be confirmed,
            # that confirmation is the question, with its yes/no answer.
            confirming = previous["awaiting"] in (previous.get("pending_identifier_confirmations") or {})
            identifier_confirmation = bool(
                confirming or _node_config(pending).get("confirmsIdentifier")
            )
            prompt = (
                previous.get("awaiting_prompt") if confirming
                else _localized_node_prompt(pending, language) or previous.get("awaiting_prompt")
            )
            resume = _localized_resume_prompt(pending, language, prompt)
            return {
                "reply": "", "done": False,
                "status": previous.get("status", "collecting"),
                "source": source, "workflowId": (definition or {}).get("id"),
                "trace": [previous["awaiting"]],
                "slots": dict(previous.get("slots") or {}),
                "handoffQueue": None, "offScript": True,
                "contextResponse": False, "contextQuestion": True,
                "nodePrompt": prompt,
                "nodeResumePrompt": resume,
                "nodePromptExact": _exact_prompt(pending),
                "nodePromptByLanguage": _prompt_by_language(
                    pending, resume, language, prompt if confirming else None,
                ),
                "awaitingIdentifier": previous.get("awaiting_identifier"),
                "awaitingKind": "ask" if confirming else pending.get("kind"), "signal": signal,
                "awaitingAsk": ({"kind": "yes_no", "options": ["yes", "no"]}
                                if identifier_confirmation else _awaiting_ask_shape(pending)),
                "awaitingIdentifierConfirmation": identifier_confirmation,
                **_hub_fields(graph, pending, "" if disable_inference else language),
                "awaitingExactAhead": _exact_wording_ahead(definition, pending),
                "spokenNodes": [],
                "identityGateEncountered": _node_config(pending).get("confirmationRole") == "identity",
                "capturedAsks": [],
            }
        invocation = {
            "tenant_id": tenant_id,
            "bot_id": bot_id,
            "session_id": session_id,
            "workflow": workflow_name,
            "user_text": user_text,
            "language": language or "",
            "mock_tool_results": mock_tool_results,
            "signal_override": signal,
            "signal_authoritative": bool(signal_authoritative),
            "offer_key": offer_key, "disable_inference": disable_inference,
            "option_override": str(answer_option).strip() if answer_option else None,
            # True when a model decision judged this reply against the hub's
            # options (whatever it chose); False for a deterministic or
            # fallback turn, which leaves the authored labels in charge.
            "option_judged": bool(answer_option_judged),
            # What the delivery layer knows about this turn's audio, for a
            # handover that asks for consent (see consent_gate); input-only.
            "consent_evidence": dict(consent_evidence) if isinstance(consent_evidence, dict) else None,
            "call_control": str(call_control) if call_control else None,
            "identity_resolution": identity_resolution,
            "identity_confirmation": None,
            "semantic_extraction": None,
        }
        provider = _extensions.semantic_provider_for(definition)
        extraction = (
            _semantic_extraction_kwargs(
                definition, provider, previous, reset_state=reset_state,
                initial_slots=initial_slots, user_text=user_text,
                history=history, language=language,
            ) if llm is not None else None
        )
        ahead_outcome = None
        prepared = None
        if extraction_ahead is not None:
            try:
                prepared = await extraction_ahead
            except asyncio.CancelledError:
                if asyncio.current_task().cancelling():
                    raise
            except Exception:  # noqa: BLE001 — the ahead start failed: extract here
                logger.exception("workflow extraction ahead failed to start")
        if extraction is not None:
            if prepared is not None and prepared.key == _extraction_key(extraction):
                ahead_outcome = "used"
                try:
                    invocation["semantic_extraction"] = await prepared.task
                except asyncio.CancelledError:
                    if asyncio.current_task().cancelling():
                        raise
                    ahead_outcome = "cancelled"
                except Exception:  # noqa: BLE001 — provider errors are handled inside extract
                    logger.exception("workflow extraction ahead failed")
                    ahead_outcome = "failed"
            elif prepared is not None:
                ahead_outcome = "mismatch"
            if invocation["semantic_extraction"] is None:
                invocation["semantic_extraction"] = await provider.extract(llm, **extraction)
        if prepared is not None and ahead_outcome != "used":
            prepared.task.cancel()
            ahead_outcome = ahead_outcome or "unused"
        if context_values is not None:
            invocation["context_values"] = dict(context_values)
        if initial_slots is not None:
            invocation["slots"] = dict(initial_slots)
        if heard_nodes is not None:
            invocation["heard_nodes"] = [str(item) for item in heard_nodes]
        if reset_state:
            invocation.update({
                "slots": dict(initial_slots or {}),
                "current_node": None,
                "awaiting": None,
                "node_retries": {},
                "pending_digits": {},
                "pending_identifier_confirmations": {},
                "readback_values": {},
                "audit": [],
                "spoken_nodes": [],
            })
        try:
            state = await asyncio.wait_for(
                graph.ainvoke(invocation, config=thread),
                timeout=timeout_seconds,
            )
        except TimeoutError:
            logger.error("workflow %s timed out for %s", workflow_name, session_id)
            return {
                "reply": canned("wf_timeout", language),
                "done": True, "status": "error", "source": source,
                "workflowId": (definition or {}).get("id"), "trace": [], "slots": {},
            }
        status = state.get("status", "collecting")
        done = status in ("done", "handoff", "error")
        off_script = bool(state.get("off_script"))
        awaiting_node = (
            next((n for n in ((definition or {}).get("nodes") or [])
                  if str(n.get("id")) == str(state.get("awaiting"))), None)
            if state.get("awaiting") else None
        )
        identifier_confirmation = bool(
            state.get("awaiting") in (state.get("pending_identifier_confirmations") or {})
            or _node_config(awaiting_node or {}).get("confirmsIdentifier")
        )
        prior_audit_count = 0 if reset_state else len(previous.get("audit") or [])
        tool_events = [
            {key: value for key, value in entry.items() if key != "action"}
            for entry in (state.get("audit") or [])[prior_audit_count:]
            if entry.get("action") == "api_call"
        ]
        # What the consent rule of a handover made of this turn, when it ran.
        consent_verdicts = [
            {key: value for key, value in entry.items() if key != "action"}
            for entry in (state.get("audit") or [])[prior_audit_count:]
            if entry.get("action") == "consent_gate"
        ]
        nodes = {str(node.get("id")): node for node in (definition or {}).get("nodes") or []}
        captured_asks = []
        captured_nodes = set()
        for entry in (state.get("audit") or [])[prior_audit_count:]:
            if entry.get("action") not in ("slot_filled", "entry_slot_filled"):
                continue
            node_id = str(entry.get("node"))
            node = nodes.get(node_id) or {}
            variable = str(_node_config(node).get("variable") or node_id)
            if (node.get("kind") != "ask" or node_id in captured_nodes
                    or entry.get("variable") != variable
                    or variable not in (state.get("slots") or {})):
                continue
            captured_nodes.add(node_id)
            # No captured value: callers only need proof of WHICH question
            # actually accepted this utterance, never private answer contents.
            captured_asks.append({"node": node_id, "variable": variable,
                                  "prompt": _localized_node_prompt(node, language)})
        return {
            "reply": "" if off_script
                     else (state.get("reply") or canned("wf_repeat", language)),
            # The generic "please say that again" of the flow, not a reply of
            # its own: a repair the turn-quality shadow counts (plan Step 7).
            "genericRepeat": not off_script and not state.get("reply"),
            "done": done,
            "status": status,
            "source": source,
            "workflowId": (definition or {}).get("id"),
            "trace": list(state.get("trace") or []),
            "slots": dict(state.get("slots") or {}),
            # Only opt-in outcome annotations written during this completed
            # turn, never factual constants or an earlier turn's metadata.
            "terminalSetSlots": list(state.get("terminal_set_slots") or []),
            "identityConfirmation": state.get("identity_confirmation"),
            "identityGateEncountered": any(
                _node_config(nodes.get(str(node_id)) or {}).get("confirmationRole") == "identity"
                for node_id in (state.get("trace") or [])
            ),
            "capturedAsks": captured_asks,
            # Only this invocation's calls, never the accumulated checkpoint
            # history. Traces are bounded and masked by ToolResult.
            "toolEvents": tool_events,
            # How a semantic extraction started ahead of the decision was
            # used (used | mismatch | unused | failed | cancelled), None
            # when none was started.
            "extractionAhead": ahead_outcome,
            "extractionUsage": ({**{key: invocation["semantic_extraction"].get(key, 0)
                                    for key in ("input_tokens", "output_tokens", "requests",
                                                "cached_tokens", "cache_write_tokens", "reasoning_tokens")},
                                 "service_tiers": dict(invocation["semantic_extraction"].get("service_tiers") or {})}
                                if invocation.get("semantic_extraction") is not None else None),
            "handoffQueue": state.get("handoff_queue"),
            # Call-context values the handover node forwards with the
            # transfer (its opt-in ``contextArgs``); None when there are none.
            "handoffData": state.get("handoff_data") or None,
            # Off-script: the turn was NOT consumed — the workflow stays at
            # the same node and the caller (brain) must answer contextually.
            "offScript": off_script,
            "behaviorVersion": resolve_behavior(definition).version,
            "definitionVersion": (definition or {}).get("version"),
            "pinned": bool((definition or {}).get("pinned")),
            "pinMissing": (definition or {}).get("pinMissing"),
            "contextResponse": bool(state.get("context_response")),
            "nodePrompt": state.get("awaiting_prompt"),
            "nodeResumePrompt": (resume := _localized_resume_prompt(
                awaiting_node or {}, language, state.get("awaiting_prompt"),
            )),
            "nodePromptExact": _exact_prompt(awaiting_node),
            "nodePromptByLanguage": _prompt_by_language(
                awaiting_node, resume, language,
                state.get("awaiting_prompt")
                if state.get("awaiting") in (state.get("pending_identifier_confirmations") or {}) else None,
            ),
            # Set while the flow is paused at an ask collecting a numeric
            # identifier: {node, variable, entity, held_digits}. Drives the
            # brain's identifier-collection mode; held digit VALUES stay
            # in-memory only and are never logged.
            "awaitingIdentifier": state.get("awaiting_identifier"),
            "signal": state.get("signal"),
            # The answer option the paused hub's reply resolved to this turn
            # and whether the turn ran an api / handover node.
            "answeredLiteral": state.get("answered_literal"),
            "answeredOption": state.get("answered_option"),
            "turnSideEffects": bool(state.get("turn_side_effects")),
            # The call-control request this turn answered with the flow's own
            # closing (``doNotCallNode``); None on every ordinary turn.
            "callControlHandled": state.get("call_control_handled"),
            # The flow's own bound for replies after its closing line.
            "closingFollowups": _closing_followups(definition),
            # Present only for a flow that declares them: its handover asks
            # for consent, and its closing lines are final.
            **_consent_declarations(definition),
            **({"consentVerdict": consent_verdicts[-1]} if consent_verdicts else {}),
            # How this turn's reply must be delivered (fixed | exact |
            # llm_grounded). Builders and legacy definitions produce no mode
            # → fixed, so existing workflows keep their behavior.
            "responseMode": state.get("response_mode") or RESPONSE_MODE_FIXED,
            "responseDirectives": list(state.get("response_directives") or []),
            "responseMustInclude": list(state.get("response_must_include") or []),
            # What of this reply its steps author for the caller's language:
            # spoken as written, never checked or rewritten for language.
            "replyAuthoredByLanguage": (
                {} if off_script
                else _authored_for_language(definition, state.get("reply") or "", language)
            ),
            # Node ids whose authored text is part of THIS turn's reply. The
            # voice brain reports them back as heard (``heard_nodes``) once
            # the reply's audio has played to completion without a barge-in.
            "spokenNodes": list(state.get("spoken_this_turn") or []),
            # Kind of the node waiting for the caller ("ask" | "intent" | None):
            # the brain words an off-script reply differently at an
            # anything-else hub than at a pending question.
            "awaitingKind": (
                "ask" if state.get("awaiting") in (state.get("pending_identifier_confirmations") or {}) else
                (next((n for n in ((definition or {}).get("nodes") or [])
                       if str(n.get("id")) == str(state.get("awaiting"))), {}) or {}).get("kind")
                if state.get("awaiting") else None
            ),
            # Expected answer of a paused ask ({kind, options}) — the brain's
            # PendingAsk for its reply prompt, router and Goal Engine state.
            "awaitingAsk": ({"kind": "yes_no", "options": ["yes", "no"]}
                            if identifier_confirmation
                            else _awaiting_ask_shape(awaiting_node)),
            "awaitingIdentifierConfirmation": identifier_confirmation,
            # Signals the paused intent hub's edges carry (None elsewhere).
            **_hub_fields(graph, awaiting_node, "" if disable_inference else language),
            # An exact-wording / compliance line can follow the paused step.
            "awaitingExactAhead": _exact_wording_ahead(definition, awaiting_node),
            # A node spoken this turn that declares ``coversKnowledgeQuestion``
            # (the flow's own document explanation): the runtime must not add a
            # separate KB answer for the same question in the same turn.
            "knowledgeCovered": any(
                (nodes_by_id.get(str(n)) or {}).get("config", {}).get("coversKnowledgeQuestion") is True
                for n in (state.get("spoken_this_turn") or [])
            ) if (nodes_by_id := {
                str(node.get("id")): node
                for node in ((definition or {}).get("nodes") or [])
            }) else False,
        }

    async def call_control_target(
        self, *, tenant_id: str, bot_id: str, workflow_name: str, control: str,
        pinned_versions: dict | None = None,
    ) -> str | None:
        """The node at which the named flow answers the call-control request
        ``control`` itself (see ``_CALL_CONTROL_KEYS``); None when it declares
        none, is not a saved definition or cannot be loaded. Reads only."""
        try:
            definition = await to_thread_abandonable(
                load_workflow_definition, tenant_id, bot_id, workflow_name,
                *((pinned_versions,) if pinned_versions else ()),
            )
        except Exception:  # noqa: BLE001 — an unknown flow simply declares nothing
            return None
        return _call_control_target(definition, control)

    async def flow_declarations(
        self, *, tenant_id: str, bot_id: str, workflow_name: str,
        pinned_versions: dict | None = None,
    ) -> dict:
        """What the named flow declares for the delivery layer, read before
        its first turn: ``doNotCallNode`` (see :meth:`call_control_target`)
        and ``answerContract`` — True when the flow uses the answer contract
        (``closingFollowups`` on its start node, or ``answerOptions`` on a
        question), and ``openingQuestions`` — True when its first hub asked
        for questions about the call that come as the first reply (see
        :func:`_opening_questions_enter`). {} when it is not a saved
        definition. Reads only."""
        try:
            definition = await to_thread_abandonable(
                load_workflow_definition, tenant_id, bot_id, workflow_name,
                *((pinned_versions,) if pinned_versions else ()),
            )
        except Exception:  # noqa: BLE001 — an unknown flow declares nothing
            return {}
        if not isinstance(definition, dict):
            return {}
        # The delivery layer asks this in the call's first second, for the
        # flow the call will enter: build its graph now, off the event loop,
        # instead of inside the caller's first workflow turn.
        self.prewarm_definition(definition)
        return {
            "doNotCallNode": _call_control_target(definition, "do_not_call"),
            "answerContract": _closing_followups(definition) is not None or any(
                isinstance(_node_config(node).get("answerOptions"), list)
                and _node_config(node).get("answerOptions")
                for node in definition.get("nodes") or [] if node.get("kind") == "intent"
            ),
            # Present only for a flow that asked for it: what every other
            # flow declares is exactly what it declared before.
            **({"openingQuestions": True} if _opening_questions_enter(definition) else {}),
        }

    async def rollback_last_turn(self, *, session_id: str, workflow_name: str,
                                 user_text: str | None = None) -> bool:
        """Restore the workflow state from before the most recent turn.

        Used when the brain rewinds a turn whose reply never reached the caller
        (late transcript merge): the merged utterance will run as ONE turn
        against the state the flow was in before the fragment. Returns False
        when nothing is known about the thread.

        ``user_text`` — the text of the turn being rewound. The snapshot kept
        here is the one taken before the LAST turn that reached this thread;
        when the caller rewinds a different turn (a fragment cancelled before
        it reached the workflow), the snapshot is stale and restoring it would
        rewind the flow by whole turns — nothing is restored and the entry is
        kept for the turn it belongs to.
        """
        thread_id = f"{session_id}:{workflow_name}"
        entry = self._pre_turn.get(thread_id)
        if entry is None:
            return False
        graph, previous, snapshot_text = entry
        if user_text is not None and (snapshot_text or "").strip() != user_text.strip():
            logger.warning(
                "workflow rollback skipped for %s: snapshot belongs to another turn",
                thread_id,
            )
            return False
        self._pre_turn.pop(thread_id, None)
        thread = {"configurable": {"thread_id": thread_id}}
        try:
            current = await graph.aget_state(thread)
            current_values = dict(getattr(current, "values", None) or {})
        except Exception:  # noqa: BLE001
            current_values = {}
        restored: dict = {}
        for key in set(current_values) | set(previous):
            if key in previous:
                restored[key] = previous[key]
            else:
                value = current_values.get(key)
                restored[key] = [] if isinstance(value, list) else {} if isinstance(value, dict) else None
        if not restored:
            return True
        try:
            await graph.aupdate_state(thread, restored, as_node="step")
        except Exception:  # noqa: BLE001
            logger.exception("workflow rollback failed for %s", thread_id)
            return False
        return True

    async def aclose(self) -> None:
        if self._checkpoint_pool is not None:
            try:
                await self._checkpoint_pool.close()
            except Exception:  # noqa: BLE001
                pass
            self._checkpoint_pool = None
            self._checkpointer = None
            self._graphs.clear()


_engine: WorkflowEngine | None = None


def get_workflow_engine() -> WorkflowEngine:
    global _engine
    if _engine is None:
        _engine = WorkflowEngine()
    return _engine
