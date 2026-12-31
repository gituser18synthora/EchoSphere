"""Workflow branches that name the bot's intents.

An edge label is a word list in the languages its author wrote it in. An edge
of an intent hub may instead (or also) carry ``intents``: codes of intents of
the same bot. Their training phrases, in every language the intent has them
in, then count as words of that edge, exactly as if they had been typed into
its label:

    {"from": "n_confirm_address", "to": "n_mark_address_changed",
     "label": "wrong address / galat hai",
     "intents": ["refusal", "address_wrong"]}

One intent ("the address is wrong", with Hindi, English, Tamil … phrases) is
then written once, managed where intents are managed, and reused by every
branch that means it.

The phrases are WORDS of the branch: a reply that holds one takes it. On
their own they do not say what kind of reply the branch stands for (a yes, a
no, a question, a request to wait …): a reply of that kind that holds none
of the branch's words takes it only when the label its author wrote says so.
That label is kept beside the extended one as ``labelAuthored``. A refund
intent has phrases that are questions ("how long does the refund take");
counted like the author's words they made the refund branch the branch of
EVERY question, and on a turn the decision model was late for, "my address
has changed, can you send them there?" was answered with the refund line
(LOCAL probe, 2026-12-31). An edge without ``intents`` is read as before, and a
definition in which no edge names an intent is returned untouched.

A question that reads its answer into a value (an ``ask`` whose entity has
``synonymPatterns``: {"no": [regex, …]}) can name intents the same way:

    "entity": {"synonymPatterns": {"no": ["wrong\\s*number", …]},
               "synonymIntents": {"no": ["identity_denied"]}}

Each named intent's phrases then also give that value: a phrase that is
nothing but yes / no words only as the whole reply, any other phrase wherever
it starts a word in the reply.

Only intents of the SAME bot are read, by code, and only active ones: a code
that names nothing adds no words. An intent whose ``route`` is ``answer``
exists only to be named by branches; the turn router never sees it
(:func:`routing_intents`).
"""

import hashlib
import re

from shared.orchestration import lang as _lang

ANSWER_ROUTE = "answer"
EDGE_KEY = "intents"
ASK_KEY = "synonymIntents"
REVISION_KEY = "intentsRev"
# On an edge whose label was extended: the label as its author wrote it.
AUTHORED_LABEL_KEY = "labelAuthored"

# The separators an edge label is split on: inside a phrase they would cut it
# into words of their own ("ok, tell me" -> "ok" and "tell me").
_LABEL_SEPARATORS = re.compile(r"[/,|]+")
_PHRASE_ENDS = " \t\r\n.?!" + _lang.sentence_terminators()
_MIN_PHRASE_CHARS = 2


def is_answer_intent(route) -> bool:
    return str(route or "").strip().lower() == ANSWER_ROUTE


def routing_intents(intents: list[dict]) -> list[dict]:
    """The intents the turn router and the intent classifier may choose from:
    every intent except those that exist only as the meaning of a branch."""
    return [intent for intent in intents or [] if not is_answer_intent(intent.get("route"))]


def routing_clause():
    """SQL condition selecting the intents the turn router may choose from."""
    from sqlalchemy import or_

    from shared.models import Intent

    return or_(Intent.route.is_(None), Intent.route != ANSWER_ROUTE)


def edge_codes(edge: dict) -> list[str]:
    """Intent codes an edge names, lower-cased, in authored order."""
    raw = edge.get(EDGE_KEY) if isinstance(edge, dict) else None
    if isinstance(raw, str):
        raw = [raw]
    if not isinstance(raw, (list, tuple)):
        return []
    codes: list[str] = []
    for item in raw:
        code = str(item or "").strip().lower()
        if code and code not in codes:
            codes.append(code)
    return codes


def _codes(raw) -> list[str]:
    return edge_codes({EDGE_KEY: raw})


def ask_codes(node: dict) -> dict[str, list[str]]:
    """``{value: [intent codes]}`` an ask node's entity names; {} when none."""
    config = node.get("config") if isinstance(node, dict) else None
    entity = config.get("entity") if isinstance(config, dict) else None
    raw = entity.get(ASK_KEY) if isinstance(entity, dict) else None
    if not isinstance(raw, dict):
        return {}
    named = {str(value): _codes(codes) for value, codes in raw.items() if str(value).strip()}
    return {value: codes for value, codes in named.items() if codes}


def referenced_codes(definition: dict | None) -> set[str]:
    definition = definition or {}
    codes = {code for edge in definition.get("edges") or [] for code in edge_codes(edge)}
    for node in definition.get("nodes") or []:
        for named in ask_codes(node).values():
            codes.update(named)
    return codes


# A phrase may not start inside a word: letters, digits, the Indic blocks
# (whose vowel signs are not ``\w``) and the joiners inside conjuncts.
_NOT_IN_WORD = r"(?<![\w\u0900-\u0DFF\u200c\u200d])"
_REPLY_EDGE = r"[\s.,!?;:\u0964\u0965]*"


def phrase_patterns(samples) -> list[str]:
    """At most two regular expressions for the given phrases: the ones that
    are nothing but yes / no words match only as the whole reply ("no" inside
    "no problem, go on" answers nothing), every other one wherever it starts a
    word. Longer phrases are tried first."""
    from shared.orchestration.deterministic_answers import bare_yes_no_token

    whole: list[str] = []
    inside: list[str] = []
    for sample in samples or ():
        phrase = label_phrase(sample)
        if not phrase:
            continue
        pattern = r"\s+".join(re.escape(word) for word in phrase.split())
        group = whole if bare_yes_no_token(phrase, allow_short=True) else inside
        if pattern not in group:
            group.append(pattern)
    patterns = []
    if whole:
        patterns.append(f"^{_REPLY_EDGE}(?:{'|'.join(sorted(whole, key=len, reverse=True))}){_REPLY_EDGE}$")
    if inside:
        patterns.append(f"{_NOT_IN_WORD}(?:{'|'.join(sorted(inside, key=len, reverse=True))})")
    return patterns


def label_phrase(sample) -> str:
    """A training phrase as one edge-label word: lower-cased, without the
    separators a label is split on and without sentence punctuation at its
    ends; "" when nothing usable is left."""
    text = _LABEL_SEPARATORS.sub(" ", str(sample or ""))
    text = " ".join(text.split()).strip(_PHRASE_ENDS).lower()
    return text if len(text) >= _MIN_PHRASE_CHARS else ""


def load(session, tenant_id: str, bot_id: str, codes: set[str]) -> dict[str, list[str]]:
    """``{code: [phrases]}`` of the bot's active intents among ``codes``."""
    from sqlalchemy import select

    from shared.models import Intent

    if not codes:
        return {}
    rows = session.execute(
        select(Intent.code, Intent.samples).where(
            Intent.tenant_id == tenant_id,
            Intent.bot_id == bot_id,
            Intent.is_deleted.is_(False),
            Intent.status == "active",
        )
    ).all()
    found: dict[str, list[str]] = {}
    for code, samples in rows:
        key = str(code or "").strip().lower()
        if key in codes and key not in found:
            found[key] = [str(sample) for sample in (samples or []) if sample]
    return found


def apply(definition: dict | None, phrases_by_code: dict[str, list[str]]) -> dict | None:
    """``definition`` with the phrases of each named intent added to the label
    of the edge, or the value patterns of the ask, that names it; the same
    object when nothing names an intent.

    The result carries ``intentsRev``, a short digest of the labels that were
    built: a compiled graph is reused until the phrases behind it change.
    """
    if not definition or not referenced_codes(definition):
        return definition
    edges = []
    digest = hashlib.sha1()
    for edge in definition.get("edges") or []:
        codes = edge_codes(edge)
        if not codes:
            edges.append(edge)
            continue
        own = [token.strip() for token in _LABEL_SEPARATORS.split(str(edge.get("label") or "")) if token.strip()]
        seen = {token.lower() for token in own}
        merged = list(own)
        for code in codes:
            for sample in phrases_by_code.get(code) or ():
                phrase = label_phrase(sample)
                if phrase and phrase not in seen:
                    seen.add(phrase)
                    merged.append(phrase)
        label = " / ".join(merged)
        digest.update(f"{edge.get('from')}>{edge.get('to')}:{label}\n".encode("utf-8"))
        edges.append({**edge, "label": label, AUTHORED_LABEL_KEY: str(edge.get("label") or "")})
    nodes = []
    for node in definition.get("nodes") or []:
        named = ask_codes(node)
        if not named:
            nodes.append(node)
            continue
        entity = node["config"]["entity"]
        authored = entity.get("synonymPatterns")
        patterns = {value: ([own] if isinstance(own, str) else list(own or []))
                    for value, own in (authored if isinstance(authored, dict) else {}).items()}
        for value, codes in named.items():
            samples = [sample for code in codes for sample in phrases_by_code.get(code) or ()]
            added = [p for p in phrase_patterns(samples) if p not in patterns.get(value, [])]
            # A value the author gave patterns keeps its place in their order:
            # the first value with a match wins.
            patterns[value] = [*patterns.get(value, []), *added]
            digest.update(f"{node.get('id')}={value}:{added}\n".encode("utf-8"))
        nodes.append({**node, "config": {**node["config"], "entity": {**entity, "synonymPatterns": patterns}}})
    return {**definition, "nodes": nodes, "edges": edges, REVISION_KEY: digest.hexdigest()[:12]}
