"""Jeeves extension: the ``jeeves_address_v1`` semantic-slots provider.

The Airtel Broadband uninstallation flow (bot_44a50e8c4146) asks for the
customer's correct address when the registered one is wrong. Its two address
hubs are ``elseIsAnswer`` intent nodes with ``captureVariable: new_address``:
without this provider the engine stores the WHOLE utterance, and the final
readback repeated the caller's filler as the address — "हमारे इंजीनियर कल
आपके नए पते, मेरा इस समय करंट एड्रेस है। थाने सेक्टर 16। पिन कोड है। 404041,
पर …" (cv_21df0c56facf, 2026-10-29).

With ``semanticSlots: "jeeves_address_v1"`` on the start node and
``semanticCapture: true`` on the address hubs, the engine hands each address
answer to :meth:`extract` (started at dispatch, in parallel with the Goal
Engine decision, so it adds no latency on the usual turn). The model's only
job is to COPY the address components out of the utterance; the code then
proves every component is a verbatim span of what the customer said, orders
the spans as spoken and stores the cleaned value — so nothing can be
invented, translated or "corrected", only left out. An answer with no
place in it (filler only, a bare PIN, a refusal) is reported as decided-
empty, and the engine asks again instead of accepting the raw utterance.

An address said in pieces is read as one address (cv_040c214f1414,
2026-12-31: "मेरा एड्रेस है। Sector 21C …", the question was asked again,
"हरियाणा। PIN code hai 121001" — the visit was booked for "हरियाणा, 121001";
sector and PIN are changed here):

* while the address question is still the pending one, the customer's
  earlier replies to that same question are read together with the latest
  one (:func:`earlier_fragments`);
* once an address is stored, the customer's very next reply is read as a
  possible continuation wherever the flow now waits, and again after each
  reply that added something (:func:`follows_address_reply`): a PIN or a
  city said in a second breath ("pin code 404041") is appended.

Every stored word is still one the customer said, in the reply it was said
in.
The decision entities the Goal Engine emits were considered and not used:
their key names are not configured anywhere (the model picked "address"/
"pincode" itself), they are absent whenever the decision times out (two of
six turns in that call), and the decision prompt does not promise verbatim
values. One small dedicated reader with a verbatim check is simpler to
trust.
"""
from __future__ import annotations

import asyncio
import json
import logging
import re
import unicodedata
from dataclasses import asdict, dataclass, field
from typing import Any

from shared.orchestration.extensions import register_semantic_provider

logger = logging.getLogger(__name__)

KEY = "jeeves_address_v1"
CAPTURE_VARIABLE = "new_address"
RAW_VARIABLE = "new_address_raw"
#: Asks answered right after the address where a trailing PIN/landmark may
#: still arrive (the flow moves to the visit-day ask the moment an address
#: is stored).
CONTINUATION_PENDING = frozenset({"visit_day"})
TIMEOUT_SECONDS = 4.0
MAX_ADDRESS_CHARS = 300
#: Earlier replies to the same address question read with the latest one.
MAX_EARLIER_REPLIES = 3
MAX_REPLY_CHARS = 400
_QUOTE_WRAPPERS = "\"'“”‘’«»`"
_EDGE_PUNCTUATION = " \t.,;:!?।॥-–—()"
_LETTER = re.compile(r"[^\W\d_]", re.UNICODE)

_SYSTEM = """You are a reading-comprehension extractor, not a speaking assistant.
An Airtel Broadband agent asked the customer for the address where an engineer should come to uninstall and collect the broadband device. You read the LATEST customer utterance (Hindi, English or Hinglish, often transcribed with Devanagari script and sentence marks) and copy out ONLY the address components.

Address components: house/flat/plot number, building or society name, floor, street/road/lane, area/locality/colony/sector/phase/block, landmark ("near …", "ke paas"), village/town/city/district, state, PIN code.
Not address components (never include): conversational filler and framing ("mera address hai", "is samay", "current address", "pin code hai", "bata raha hoon", "ji", "haan", "yahi hai"), the words "address"/"pata"/"pin code" themselves when they only introduce a value, a visit day or time, a phone number, names of people.

Rules:
1. Copy each component EXACTLY as it appears in the utterance — same script, same spelling, same digits. Never translate (Devanagari stays Devanagari), never fix a spelling or a PIN, never add a city, state or number that was not said, never reorder words inside a component.
2. Return the components as a list of verbatim spans in the order spoken. A span may be several adjacent components ("Thane Sector 16") or one ("404041"). A 6-digit PIN code is ALWAYS a component: copy the digits even when the customer introduces them with "pin code hai" / "pincode" — the introducing words are left out, the digits are kept.
3. If the utterance contains NO address component at all — only filler, a refusal ("baad mein bataunga"), a yes/no, a question, a day or a time — return an empty list.
4. If the customer says the registered/earlier address is actually correct ("wahi sahi hai", "same address"), return an empty list and "same_as_registered": true.
5. When an "already_captured_address" is given, the customer may be ADDING to it (a PIN, a landmark) or answering a different question (a visit day). Return only NEW address components; an empty list when there are none.
6. When "earlier_replies_to_this_question" is given, the agent had to ask the same address question again and the customer is giving ONE address in pieces: those earlier replies, then the latest utterance. Copy the address components out of the earlier replies as well, each exactly as it appears in its own reply, earlier replies first, then those of the latest utterance. Never join words of two different replies into one span.
7. Write every word once, as often as it was said: never repeat a word or a name inside a span.

Examples (utterance → spans):
- "मेरा इस समय करंट एड्रेस है। थाने सेक्टर 16। पिन कोड है। 404041." → ["थाने सेक्टर 16", "404041"]
- "mera naya address hai Flat 21 Lotus Apartments Sector 62 Noida, pin 201301." → ["Flat 21 Lotus Apartments Sector 62 Noida", "201301"]
- "ji, abhi main Powai mein rehta hoon, Hiranandani Gardens, Mumbai 400076 — wahan bhej dijiye." → ["Powai", "Hiranandani Gardens", "Mumbai 400076"]
- "पिन कोड 404041" → ["404041"]
- "404041" → ["404041"]
- "मेरा एड्रेस है ना... वो क्या है, एक मिनट" → []
- "nahi, wahi sahi hai jo aapne bola" → [] with "same_as_registered": true
- "कल शाम 5 बजे आ जाइए" → []
- earlier replies ["मेरा एड्रेस है। Sector 21C"], latest "हरियाणा। PIN code hai 121001" → ["Sector 21C", "हरियाणा", "121001"]

Output ONLY this JSON object, no prose, no fences:
{"spans": [<verbatim span>, ...], "same_as_registered": <true|false>}"""


@dataclass
class AddressExtraction:
    """What the provider decided for one turn (a plain dict in the state)."""

    mode: str = ""                       # "capture" | "continue" | ""
    raw_text: str = ""
    earlier: list[str] = field(default_factory=list)   # earlier replies read with it
    spans: list[str] = field(default_factory=list)
    address: str | None = None           # the cleaned value, when usable
    same_as_registered: bool = False
    patch: dict[str, str] = field(default_factory=dict)
    evidence: dict[str, str] = field(default_factory=dict)
    failed: bool = False
    failure_reason: str | None = None
    input_tokens: int = 0
    output_tokens: int = 0
    requests: int = 0
    # What those tokens are priced by (see MDNDExtraction).
    cached_tokens: int = 0
    cache_write_tokens: int = 0
    service_tiers: dict[str, int] = field(default_factory=dict)


def _normalized(text: str) -> str:
    return " ".join(unicodedata.normalize("NFC", str(text or "")).casefold().split())


def verbatim_span(value: Any, text: str) -> tuple[int, str] | None:
    """``(position, span)`` when ``value`` occurs verbatim in ``text`` (up to
    case, Unicode form, whitespace and quote/punctuation at the edges); the
    span is returned as it reads in the utterance."""
    if not isinstance(value, str):
        return None
    wanted = _normalized(value.strip().strip(_QUOTE_WRAPPERS).strip(_EDGE_PUNCTUATION))
    if not wanted:
        return None
    collapsed = " ".join(str(text or "").split())
    folded = _normalized(collapsed)
    if len(folded) != len(collapsed):
        return (0, collapsed) if wanted == folded else None
    start = folded.find(wanted)
    if start < 0:
        return None
    return start, collapsed[start:start + len(wanted)]


def _collapsed(text: Any) -> str:
    return " ".join(str(text or "").split())


def _verbatim_pieces(value: Any, text: str) -> list[tuple[int, str]]:
    """The longest runs of at least two words of ``value`` that are verbatim
    in ``text``, for a span the model did not copy exactly: a word written
    twice ("Shanti Society Model Colony Model Colony Pune West" for "Shanti
    Society Model Colony Pune West" lost the whole middle of an address) or
    a sentence mark left out. A single word is never taken this way."""
    if not isinstance(value, str):
        return []
    words = value.split()
    pieces: list[tuple[int, str]] = []
    start = 0
    while start < len(words):
        for end in range(len(words), start + 1, -1):
            hit = verbatim_span(" ".join(words[start:end]), text)
            if hit is not None:
                pieces.append(hit)
                start = end
                break
        else:
            start += 1
    return pieces


def _located(value: Any, sources: list[str]) -> list[tuple[int, int, str]]:
    """``(reply index, position, span)`` of ``value`` in the first reply that
    holds it verbatim; failing that, its verbatim pieces in the reply that
    holds the most of it."""
    for index, source in enumerate(sources):
        hit = verbatim_span(value, source)
        if hit is not None:
            return [(index, *hit)]
    best: list[tuple[int, int, str]] = []
    for index, source in enumerate(sources):
        pieces = [(index, *piece) for piece in _verbatim_pieces(value, source)]
        if sum(len(span) for _, _, span in pieces) > sum(len(span) for _, _, span in best):
            best = pieces
    return best


def clean_address(spans: list, text: str, *, require_place: bool = True,
                  earlier: list[str] | tuple[str, ...] = ()) -> tuple[list[str], str | None]:
    """Validate the model's spans against what the customer said and compose
    the value.

    Keeps a span only when it is verbatim in ``text`` or in one of the
    ``earlier`` replies to the same question (a span that is not is reduced
    to its verbatim pieces, :func:`_verbatim_pieces`); orders by reply, then
    by position; drops a span already covered by another and joins two that
    overlap in the same reply. With ``require_place`` (the capture turn) the
    result is usable only when at least one span names a place (contains a
    letter), so a bare PIN or a list of nothing never becomes the address — a
    continuation turn may add a PIN alone.
    """
    sources = [*(_collapsed(reply) for reply in earlier or ()), _collapsed(text)]
    found: list[tuple[int, int, str]] = []
    for item in spans if isinstance(spans, list) else []:
        for hit in _located(item, sources):
            if any(_normalized(hit[2]) in _normalized(other) for _, _, other in found):
                continue
            found = [entry for entry in found if _normalized(entry[2]) not in _normalized(hit[2])]
            found.append(hit)
    found.sort(key=lambda entry: entry[:2])
    joined: list[tuple[int, int, str]] = []
    for index, position, span in found:
        if joined and joined[-1][0] == index and position < joined[-1][1] + len(joined[-1][2]):
            first = joined[-1][1]
            end = max(first + len(joined[-1][2]), position + len(span))
            joined[-1] = (index, first, sources[index][first:end])
        else:
            joined.append((index, position, span))
    kept = [span.strip(_EDGE_PUNCTUATION) for _, _, span in joined]
    kept = [span for span in kept if span]
    if not kept or (require_place and not any(_LETTER.search(span) for span in kept)):
        return kept, None
    address = ", ".join(kept)
    return kept, address[:MAX_ADDRESS_CHARS].rstrip(" ,") or None


_SENTENCE_MARKS = re.compile(r"[.?!।॥]+")


def _last_sentence(text: Any) -> str:
    parts = [part.strip() for part in _SENTENCE_MARKS.split(_normalized(text)) if part.strip()]
    return parts[-1] if parts else ""


def _before_latest(history: Any, text: str) -> list[dict]:
    """The conversation before the latest customer utterance (``history`` may
    or may not already end with it)."""
    items = [item for item in (history or [])
             if isinstance(item, dict) and item.get("role") in {"assistant", "user"}]
    if items and items[-1]["role"] == "user" and _normalized(items[-1].get("content")) == _normalized(text):
        items = items[:-1]
    return items


def earlier_fragments(history: Any, text: str) -> list[str]:
    """The customer's earlier replies to the question the latest utterance
    answers, oldest first: each one answered a bot turn that ends in the same
    sentence as the bot's last turn, so the same question was asked again and
    nothing else was said in between. Empty when the question was asked once."""
    items = _before_latest(history, text)
    if not items or items[-1]["role"] != "assistant":
        return []
    asked = _last_sentence(items[-1].get("content"))
    if not asked:
        return []
    replies: list[str] = []
    index = len(items) - 2
    while index >= 1 and len(replies) < MAX_EARLIER_REPLIES:
        while index >= 1 and items[index]["role"] == "assistant":
            index -= 1          # a turn the bot spoke in two parts
        if (index < 1 or items[index - 1]["role"] != "assistant"
                or _last_sentence(items[index - 1].get("content")) != asked):
            break
        reply = _collapsed(items[index].get("content"))[:MAX_REPLY_CHARS]
        if reply:
            replies.append(reply)
        index -= 2
    return replies[::-1]


def follows_address_reply(history: Any, text: str, slots: dict) -> bool:
    """True when the customer's previous utterance was (the last part of) the
    address reply that is stored: the latest one may carry on with it."""
    raw = _normalized(slots.get(RAW_VARIABLE))
    if not raw:
        return False
    previous = next((item for item in reversed(_before_latest(history, text))
                     if item["role"] == "user"), None)
    said = _normalized(_collapsed(previous.get("content"))[:MAX_ADDRESS_CHARS]) if previous else ""
    return bool(said) and (raw.endswith(said) or said.endswith(raw))


def _parse(raw: str) -> dict | None:
    content = (raw or "").strip()
    fenced = re.fullmatch(r"```(?:json)?\s*(.*?)\s*```", content, flags=re.DOTALL | re.IGNORECASE)
    try:
        data = json.loads(fenced.group(1) if fenced else content)
    except (ValueError, AttributeError):
        match = re.search(r"\{.*\}", content, re.S)
        if match is None:
            return None
        try:
            data = json.loads(match.group(0))
        except ValueError:
            return None
    return data if isinstance(data, dict) else None


async def extract_address(llm: Any, *, text: str, mode: str, captured: str = "",
                          pending_question: str = "", history: Any = None,
                          earlier: list[str] | None = None,
                          timeout_seconds: float = TIMEOUT_SECONDS) -> AddressExtraction:
    """One bounded reader call; a failure never changes state (``failed``).
    ``earlier``: the customer's earlier replies to the same address question
    (capture turns only), read together with ``text``."""
    if not text or not text.strip():
        return AddressExtraction(mode=mode, raw_text=text or "")
    earlier = [reply for reply in (earlier or []) if reply and reply.strip()] if mode == "capture" else []
    recent = [
        {"role": item["role"], "content": str(item.get("content") or "")[-400:]}
        for item in (history or [])[-4:]
        if isinstance(item, dict) and item.get("role") in {"assistant", "user"}
    ]
    payload = {
        "bot_question": pending_question or "",
        "recent_history": recent,
        "latest_customer_utterance": text,
    }
    if mode == "continue" and captured:
        payload["already_captured_address"] = captured
    if earlier:
        payload["earlier_replies_to_this_question"] = earlier
    try:
        result = await asyncio.wait_for(
            llm.generate(
                [{"role": "user", "content": json.dumps(payload, ensure_ascii=False)}],
                system=_SYSTEM, temperature=0.0, max_tokens=200,
            ),
            timeout=max(0.001, min(float(timeout_seconds), 15.0)),
        )
    except TimeoutError:
        return AddressExtraction(mode=mode, raw_text=text, earlier=earlier, failed=True,
                                 failure_reason="timeout", requests=1)
    except Exception:  # noqa: BLE001 — the turn keeps its existing capture path
        logger.exception("jeeves address extraction failed")
        return AddressExtraction(mode=mode, raw_text=text, earlier=earlier, failed=True,
                                 failure_reason="provider_error", requests=1)
    usage = {
        "input_tokens": int(getattr(result, "input_tokens", 0) or 0),
        "output_tokens": int(getattr(result, "output_tokens", 0) or 0),
        "requests": 1,
        "cached_tokens": int(getattr(result, "cached_tokens", 0) or 0),
        "cache_write_tokens": int(getattr(result, "cache_write_tokens", 0) or 0),
        "service_tiers": {str(getattr(result, "service_tier", None) or "unreported"): 1},
    }
    data = _parse(getattr(result, "text", "") or "")
    if data is None:
        return AddressExtraction(mode=mode, raw_text=text, earlier=earlier, failed=True,
                                 failure_reason="invalid_response", **usage)
    spans, address = clean_address(data.get("spans"), text, require_place=(mode != "continue"), earlier=earlier)
    same = data.get("same_as_registered") is True
    if same:
        address = None
    extraction = AddressExtraction(
        mode=mode, raw_text=text, earlier=earlier, spans=spans, address=address,
        same_as_registered=same, **usage,
    )
    if address and mode == "capture":
        extraction.patch = {CAPTURE_VARIABLE: address}
        extraction.evidence = {CAPTURE_VARIABLE: address}
    return extraction


class JeevesAddressSlots:
    """SemanticSlotsProvider for the one free-text address of the Jeeves flow."""

    key = KEY
    fields = {CAPTURE_VARIABLE: CAPTURE_VARIABLE}

    def llm_extraction_enabled(self, definition: dict, language: str = "") -> bool:
        return any((node.get("config") or {}).get("semanticSlots") == KEY
                   for node in (definition or {}).get("nodes") or [])

    def canonical_slots(self, slots: dict) -> dict:
        return {name: slots[name] for name in (CAPTURE_VARIABLE, RAW_VARIABLE)
                if isinstance(slots.get(name), str)}

    def pending_fields(self, slots: dict) -> tuple[str, ...]:
        return ()

    def merge_extraction(self, slots: dict, result: dict, audit: list, node: str | None) -> set[str]:
        """Store the cleaned address; report the capture variable as DECIDED
        whenever the reader ran in capture mode (also when it found nothing —
        the engine then asks again rather than storing the utterance). A
        failed reader decides nothing here, and the engine treats the answer
        as unverified all the same (clarification, retries, fallback): on a
        ``semanticCapture`` hub the utterance is never the value."""
        if not isinstance(result, dict) or result.get("failed"):
            return set()
        mode = result.get("mode")
        address = result.get("address")
        raw_text = str(result.get("raw_text") or "")
        if mode == "capture":
            if address:
                before = slots.get(CAPTURE_VARIABLE)
                slots[CAPTURE_VARIABLE] = address
                said = " ".join([*(str(reply) for reply in result.get("earlier") or []), raw_text])
                # The END is kept: the customer's next reply is matched against it.
                slots[RAW_VARIABLE] = " ".join(said.split())[-MAX_ADDRESS_CHARS:]
                audit.append({"action": "also_updated" if before else "also_captured",
                              "node": node, "variable": CAPTURE_VARIABLE,
                              "source": KEY, "evidence": address})
            else:
                audit.append({"action": "capture_empty", "node": node,
                              "variable": CAPTURE_VARIABLE, "source": KEY,
                              "same_as_registered": bool(result.get("same_as_registered"))})
            return {CAPTURE_VARIABLE}
        if mode == "continue" and address:
            existing = str(slots.get(CAPTURE_VARIABLE) or "").strip()
            extra = [span for span in (result.get("spans") or [])
                     if span and _normalized(span) not in _normalized(existing)]
            if existing and extra:
                combined = ", ".join([existing, *extra])[:MAX_ADDRESS_CHARS].rstrip(" ,")
                slots[CAPTURE_VARIABLE] = combined
                slots[RAW_VARIABLE] = (
                    " ".join(f"{slots.get(RAW_VARIABLE) or ''} {raw_text}".split())[-MAX_ADDRESS_CHARS:]
                )
                audit.append({"action": "also_updated", "node": node, "variable": CAPTURE_VARIABLE,
                              "source": KEY, "evidence": ", ".join(extra), "continuation": True})
                return {CAPTURE_VARIABLE}
        return set()

    def semantic_node(self, node: dict, decided: set[str] | None = None) -> dict:
        return node

    def summary_fallback(self, slots: dict, language: str) -> str:
        return ""

    def owns_variable(self, variable: str) -> bool:
        return False   # the asks of the flow keep their deterministic resolution

    def is_summary_hub(self, node: dict) -> bool:
        return False

    def is_narrative_ask(self, node: dict, variable: str) -> bool:
        return False

    async def extract(self, llm: Any, *, text: str, slots: dict, pending_question: str,
                      pending_variable: str, joint_variables: list[str], history: Any,
                      language: str = "") -> dict:
        captured = str(slots.get(CAPTURE_VARIABLE) or "").strip()
        earlier: list[str] = []
        if pending_variable == CAPTURE_VARIABLE:
            mode = "capture"
            earlier = earlier_fragments(history, text)
        elif captured and (pending_variable in CONTINUATION_PENDING
                           or follows_address_reply(history, text, slots)):
            mode = "continue"
        else:
            return asdict(AddressExtraction())   # not an address turn: no model call
        extraction = await extract_address(
            llm, text=text, mode=mode, captured=captured,
            pending_question=pending_question, history=history, earlier=earlier,
        )
        return asdict(extraction)


PROVIDER = JeevesAddressSlots()
register_semantic_provider(PROVIDER)
