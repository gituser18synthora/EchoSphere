"""Render offline evidence from a JSONL export of call transcripts and understanding events."""

from __future__ import annotations

import argparse
from collections import Counter, defaultdict
from dataclasses import dataclass
from datetime import datetime
from hashlib import sha256
import json
import re
from pathlib import Path
from statistics import median


READERS = ("Decision engine (model)", "Classifier (model)", "Classifier (word list)",
           "Rule before model", "Nobody")
RULES = {"deterministic_answer", "identity_rule", "identifier_capture", "deterministic_fast_path"}
READING_FIELDS = {
    "orchestration_decision": ("intent", "signal", "decision", "scope", "next_action",
                               "needs_clarification", "context_question", "confidence", "reason"),
    "orchestration_fallback": ("reason",),
    "decision_skipped_deterministic": ("resolver", "ask_kind", "signal", "value"),
    "deterministic_fast_path": ("rule",),
    "identity_rule": ("outcome", "mode", "explicit_asked"),
    "intent_classified": ("source", "intent", "signal", "confidence", "below_threshold"),
    "hold_label_rejected": ("source", "evidence", "counter", "would_trust"),
    "hold_label_corroborated": ("source", "evidence"),
    "workflow_answer_needs_clarification": (),
}


@dataclass
class Case:
    call: dict
    trace: dict
    readings: dict
    route: dict
    orchestration: dict | None
    index: int | None

    @property
    def bot(self):
        return self.call["bot_id"]

    @property
    def digest(self):
        key = self.call["session_id"] + "|" + self.trace["at"]
        return sha256(key.encode("utf-8")).hexdigest()

    @property
    def reader(self):
        stage = self.trace["understood_by"]
        if stage == "decision_engine":
            return READERS[0]
        if stage == "fallback_classifier":
            source = self.readings["intent_classified"]["source"]
            if source == "llm":
                return READERS[1]
            if source in {"phrase", "regex"}:
                return READERS[2]
        if stage in RULES:
            return READERS[3]
        if stage is None:
            return READERS[4]
        raise ValueError(f"Unrecognized reader: {stage}")

    def context(self):
        turns = self.call["turns"]
        before = next((t["text"] for t in reversed(turns[:self.index]) if t["role"] == "bot"), None)
        replies = []
        following = None
        for t in turns[self.index + 1:]:
            if t["role"] == "user":
                following = t["text"]
                break
            if t["role"] == "bot":
                replies.append(t["text"])
        return before, turns[self.index]["text"], replies, following


def join(call):
    events, turns = call["events"], call["turns"]
    positions = [i for i, e in enumerate(events) if e["kind"] == "turn_understanding"]
    available = {i for i, t in enumerate(turns) if t["role"] == "user"}
    cases = []
    start = 0
    for i, end in zip(positions, positions[1:] + [len(events)]):
        trace = events[i]
        readings = {e["kind"]: e for e in events[start:i] if e["kind"] in READING_FIELDS}
        route_index = next(j for j in range(i + 1, end) if events[j]["kind"] == "route_decision")
        orch_index = next((j for j in range(route_index + 1, end)
                           if events[j]["kind"] == "orchestration_turn"), None)
        route = events[route_index]
        orch = events[orch_index] if orch_index is not None else None
        start = (orch_index if orch_index is not None else route_index) + 1
        timestamp = datetime.fromisoformat(trace["at"]).timestamp()
        index = max((j for j in available if turns[j]["ts"] <= timestamp
                     and turns[j]["route"] == route["route"]
                     and (orch is None or len(turns[j]["text"]) == orch["transcript_chars"])),
                    default=None)
        if index is not None:
            available.remove(index)
        cases.append(Case(call, trace, readings, route, orch, index))
    return cases, Counter(turns[i]["route"] for i in available)


def overrules(case):
    return [(o["stage"], o["by"], o["what"]) for o in case.trace["overruled"]]


def kinds(case):
    for source, by, what in overrules(case):
        yield f"{source} → {by} ({what})"
    if "hold_label_corroborated" in case.readings:
        yield "hold_label_corroborated"
    stage = case.trace["understood_by"]
    if stage == "deterministic_answer":
        reading = case.readings["decision_skipped_deterministic"]
        yield f"{stage} / {reading['resolver']} / {reading['signal'] or 'null'}"
    elif stage in RULES:
        yield stage
    elif case.reader == READERS[2]:
        yield "classifier / " + case.readings["intent_classified"]["source"]
    elif stage is None:
        yield "nobody"


def sample(cases):
    groups = defaultdict(list)
    for case in cases:
        for kind in kinds(case):
            if case.index is not None:
                groups[kind].append(case)
            else:
                groups.setdefault(kind, [])
    selected = {}
    for kind, group in sorted(groups.items()):
        counts = Counter()
        result = []
        for case in sorted(group, key=lambda c: c.digest):
            session = case.call["session_id"]
            if len(group) > 10 and counts[session] == 3:
                continue
            counts[session] += 1
            result.append(case)
            if len(result) == 10:
                break
        selected[kind] = result
    return selected


def load(path):
    with path.open(encoding="utf-8") as stream:
        calls = [json.loads(line) for line in stream if line.strip()]
    cases = []
    unmatched = Counter()
    for call in calls:
        group, remaining = join(call)
        cases.extend(group)
        unmatched.update(remaining)
    return calls, cases, unmatched


def bot_rows(calls, cases):
    calls_by_bot = Counter(c["bot_id"] for c in calls)
    names = {c["bot_id"]: c["bot_name"] for c in calls}
    readers = Counter((c.bot, c.reader) for c in cases)
    for bot in sorted(names):
        counts = [readers[bot, reader] for reader in READERS]
        yield [bot, names[bot], calls_by_bot[bot], sum(counts), *counts]


def cell(value):
    return str(value).replace("|", r"\|").replace("\n", " ")


def table(columns, rows):
    def line(items):
        return "| " + " | ".join(map(cell, items)) + " |"
    return "\n".join([line(columns), line(["---"] * len(columns)), *map(line, rows)])


def frequencies(items):
    counts = Counter(items)
    return ", ".join(f"{k} {n}" for k, n in sorted(counts.items()))


def latency(cases, field):
    observed = sorted(c.trace[field] for c in cases if c.trace[field] is not None)
    if not observed:
        return [0, "—", "—"]
    rank = (9 * len(observed) + 9) // 10  # nearest rank, one-based
    return [len(observed), f"{median(observed):.2f}", f"{observed[rank - 1]:.2f}"]


def stages(cases):
    counts = Counter((s["stage"], s["reason"], s["outcome"]) for c in cases for s in c.trace["stages"])
    reasons = sorted({(stage, reason) for stage, reason, outcome in counts})
    stage_rows = [[stage, reason, counts[stage, reason, "decided"], counts[stage, reason, "passed"]]
                  for stage, reason in reasons]
    latency_rows = []
    for reader in READERS:
        group = [c for c in cases if c.reader == reader]
        latency_rows.append([reader, len(group), *latency(group, "decision_latency_ms"),
                             *latency(group, "classifier_latency_ms")])
    copies = Counter(c.trace["understood_by"] for c in cases
                     if c.readings.get("intent_classified", {}).get("source") == "goal_engine")
    return "\n\n".join([
        "## 2. Stages",
        "The reader breakdown per bot is in the table immediately above. Stage counts measure visits. "
        "A turn can visit several stages.",
        f"Final route owner (events): {frequencies(c.trace['route_decided_by'] for c in cases)}.",
        f"Recorded understanding stage (events): {frequencies(c.trace['understood_by'] or 'null' for c in cases)}.",
        f"intent_classified copies with source goal_engine: {sum(copies.values())}. "
        f"Their upstream stages were {frequencies(copies.elements())}.",
        table(["Stage", "Reason", "Decided", "Passed"], stage_rows),
        "Milliseconds as recorded on turn_understanding, including measured zeros. "
        "Each latency column uses only non-null values. The median averages the middle pair "
        "for even counts. P90 uses nearest rank. A blank measurement cannot establish the "
        "caller’s wait or the cost of a model request that never ran.",
        table(["Reader", "Events", "Decision n", "Decision median", "Decision P90",
               "Classifier n", "Classifier median", "Classifier P90"], latency_rows),
    ])


def overrides(cases, bots):
    counts = Counter()
    withdrawn = Counter()
    for c in cases:
        for kind in overrules(c):
            counts[kind, c.bot] += 1
            if c.index is None:
                withdrawn[kind, c.bot] += 1
    rows = []
    for kind in sorted({kind for kind, bot in counts}):
        total = sum(counts[kind, bot] for bot in bots)
        missing = sum(withdrawn[kind, bot] for bot in bots)
        rows.append([*kind, total, missing, *[f"{counts[kind, b]}/{withdrawn[kind, b]}" for b in bots]])
    return "\n\n".join(["## 3. Overrules",
        f"{sum(counts.values())} entries across {sum(bool(c.trace['overruled']) for c in cases)} "
        f"traces. Maximum per trace: {max((len(c.trace['overruled']) for c in cases), default=0)}. "
        "Bot columns give all/withdrawn. A route overrule records a change to kind, action "
        "or reason. The former route values are not recorded.",
        table(["Stage", "By", "What", "All", "Withdrawn", *bots], rows)])


def describe(case):
    parts = []
    if any(what == "route" for _, _, what in overrules(case)):
        parts.append("initial route: not recorded")
    for kind, event in case.readings.items():
        fields = []
        for key in READING_FIELDS[kind]:
            value = event.get(key)
            if isinstance(value, str):
                value = excerpt(value)
            else:
                value = json.dumps(value)
            fields.append(f"{key}={value}")
        parts.append(kind + (" " + ", ".join(fields) if fields else ""))
    if case.orchestration is not None:
        result = case.orchestration
        outcome = ", ".join(f"{k}={result.get(k) or 'null'}"
                            for k in ("intent", "decision", "signal", "action"))
        parts.append(f"orchestration_turn (downstream): {outcome}")
    if case.reader == READERS[3]:
        parts.append("model reading: not recorded")
    elif case.reader == READERS[4]:
        parts.append("reading: not recorded")
    elif case.reader == READERS[2]:
        parts.append("independent model reading: not recorded")
    return "<br>".join(parts)


def sample_tables(cases):
    groups = sample(cases)
    joined = Counter(k for c in cases if c.index is not None for k in kinds(c))
    blocks = ["## 4. Samples",
              "Sorted by SHA-256 of the session ID, a vertical bar and the stored trace timestamp "
              "(UTF-8). Kinds with over ten joined events contribute up to ten rows and at most "
              "three per call. A turn can occur in several kinds. Each reply fragment is a "
              "separate transcript turn. An em dash marks absent transcript context. "
              "goal_engine in intent_classified copies the upstream decision. "
              "Codex judgments assess the sampled stage in context. Owner cells are for review."]
    for n, (kind, group) in enumerate(groups.items(), 1):
        rows = []
        for j, c in enumerate(group, 1):
            before, caller, replies, after = c.context()
            rows.append([f"S{n:02}-{j:02}", c.bot, excerpt(before), excerpt(caller), describe(c),
                         c.route["route"], c.route["reason"], c.route["signal"] or "null",
                         "<br>".join(map(excerpt, replies)) or "—", excerpt(after)])
        blocks.extend([f"### {kind} ({len(rows)} of {joined[kind]} joined)",
                       table(["ID", "Bot", "Previous bot turn", "Caller", "Recorded readings",
                              "Final route", "Reason", "Signal", "Bot reply", "Next caller turn"], rows)])
    return "\n\n".join(blocks)


# Mask the entire identifier, including a number dictated in more than one script.
NUMBER_TOKEN = (r"(?:\d+|zero|one|two|three|four|five|six|seven|eight|nine|"
                r"नाइन|ज़ीरो|जीरो|टू|थ्री)")
NUMBER_SEQUENCE = re.compile(rf"(?<!\w){NUMBER_TOKEN}(?:[ ,.-]+{NUMBER_TOKEN}){{2,}}(?!\w)", re.I)
REDACTIONS = [
    (r"(phone number as )[^.?!]+", r"\1[phone]"),
    (r"(order |ऑर्डर के आखिरी चार अंक )नाइन\s+ज़ीरो\s+टू\s+थ्री", r"\1[order]"),
    (r"\bSector\s+\d+,?\s+[A-Za-z]+", "[address]"),
    (r"\b[A-Z]{2,}[- ]?\d{3,}\b", "[identifier]"),
    (r"\b\d{7,}\b", "[identifier]"),
    (r"[\w.+-]+@[\w.-]+\.[a-zA-Z]{2,}", "[email]"),
    (r"(?:[A-Z][a-z]+ ){1,3}(?=जी)", "[name] "),
    (r"(?<=Hi )[A-Za-z]+(?=,)", "[name]"),
    (r"(?<=नमस्ते )[A-Za-z]+(?=,)", "[name]"),
    (r"(?<=मैं )[A-Za-z]+(?=,| बोल)", "[name]"),
    (r"(?<=से )[A-Za-z]+(?= बोल)", "[name]"),
    (r"(?<=This is )[A-Z][a-z]+(?=,)", "[name]"),
    (r"(?<=हाँ )[^\s।,]+(?= बोल रहा हूँ)", "[name]"),
    (r"(?<=मैं )[^\s।,]+ [^\s।,]+(?= नहीं।)", "[name]"),
    (r"(?<=हाँ बोलिए, )[^\s।,]+(?= बात कर रहा)", "[name]"),
    (r"(?<=हाँ, )[^\s।,]+(?= से ही बात)", "[name]"),
    (r"(?<=हाय, )[^\s।,]+(?=, आपसे)", "[name]"),
    (r"(merchant name है |company name is )[^।.]+", r"\1[organization]"),
]


def excerpt(value):
    if not value:
        return "—"
    for pattern, replacement in REDACTIONS:
        value = re.sub(pattern, replacement, value)
    # Preserve currency punctuation while masking each digit in the amount.
    value = re.sub(r"(?:₹|Rs\.)[\d,]+", lambda m: re.sub(r"\d", "#", m[0]), value)
    value = NUMBER_SEQUENCE.sub("[identifier]", value)
    value = "".join("#" if ch.isdigit() else ch for ch in value)
    value = " ".join(value.split())
    return value[:159] + "…" if len(value) > 160 else value


def render(calls, cases, unmatched):
    rows = list(bot_rows(calls, cases))
    total_readers = Counter(c.reader for c in cases)
    rows.append(["Total", "", len(calls), len(cases), *[total_readers[r] for r in READERS]])
    length = sum(c.index is not None and c.orchestration is not None for c in cases)
    time = sum(c.index is not None and c.orchestration is None for c in cases)
    withdrawn = len(cases) - length - time
    unused = ", ".join(f"{route} {n}" for route, n in sorted(unmatched.items()))
    return "\n\n".join([
        f"Call languages: {frequencies(c['language'] for c in calls)}.",
        f"Joined by route and character count: {length}. Joined by route and time: {time}. "
        f"Withdrawn: {withdrawn}. Unmatched caller turns: {sum(unmatched.values())} ({unused}).",
        table(["Bot ID", "Bot name", "Calls", "Events", *READERS], rows),
        stages(cases), overrides(cases, [r[0] for r in rows[:-1]]), sample_tables(cases),
    ])


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("export", type=Path)
    print(render(*load(parser.parse_args().export)))
