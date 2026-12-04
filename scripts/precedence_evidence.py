"""Render offline evidence from a JSONL export of call transcripts and understanding events."""

from __future__ import annotations

import argparse
from collections import Counter, defaultdict
from dataclasses import dataclass
from datetime import datetime
from hashlib import sha256
import json
import re
import unicodedata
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
    names: tuple[str, ...]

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
    names = call_names(turns)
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
        cases.append(Case(call, trace, readings, route, orch, index, names))
    return cases, Counter(turns[i]["route"] for i in available)


def overrules(case):
    return [(o["stage"], o["by"], o["what"]) for o in case.trace["overruled"]]


def engine_action(case):
    action = case.readings["orchestration_decision"].get("next_action") or "not recorded"
    reason = re.sub(r":wf_[\w-]+$", "", case.route["reason"])
    return action, case.route["route"], reason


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
    elif stage == "decision_engine":
        action, route, reason = engine_action(case)
        if (action, route) != ("continue_workflow", "workflow"):
            yield f"engine action / {action} / {reason}"


def sample(cases):
    groups = defaultdict(list)
    for case in cases:
        for kind in kinds(case):
            if case.index is not None:
                groups[kind].append(case)
            else:
                groups.setdefault(kind, [])
    selected = {}
    # The original kinds retain their published sample IDs.
    for kind in sorted(groups, key=lambda k: (k.startswith("engine action / "), k)):
        group = groups[kind]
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


def count_table(columns, entries, bots):
    counts = Counter((key, c.bot) for key, c in entries)
    withdrawn = Counter((key, c.bot) for key, c in entries if c.index is None)
    rows = []
    for key in sorted({key for key, bot in counts}):
        total = sum(counts[key, bot] for bot in bots)
        missing = sum(withdrawn[key, bot] for bot in bots)
        rows.append([*key, total, missing, *[f"{counts[key, b]}/{withdrawn[key, b]}" for b in bots]])
    return table([*columns, "All", "Withdrawn", *bots], rows)


def overrides(cases, bots):
    replaced = [(key, c) for c in cases for key in overrules(c)]
    actions = [(engine_action(c), c) for c in cases if c.trace["understood_by"] == "decision_engine"]
    sampled = [c for (action, route, _), c in actions if (action, route) != ("continue_workflow", "workflow")]
    joined = sum(c.index is not None for c in sampled)
    return "\n\n".join(["## 3. Overrules",
        f"{len(replaced)} entries across {sum(bool(c.trace['overruled']) for c in cases)} "
        f"traces. Maximum per trace: {max((len(c.trace['overruled']) for c in cases), default=0)}. "
        "Bot columns give all/withdrawn. A route overrule records a change to kind, action "
        "or reason. The former route values are not recorded.",
        count_table(["Stage", "By", "What"], replaced, bots),
        "### Decision-engine requests and final routes",
        f"{len(actions)} model decisions across {len({key for key, c in actions})} combinations. "
        "Only a trailing workflow ID is removed from the reason. The final route can stand "
        "even when the model requested a different action. The spoken response is in section 4.",
        count_table(["Requested action", "Final route", "Final reason"], actions, bots),
        f"Excluding continue_workflow on a workflow route leaves {len(sampled)} events "
        f"({joined} joined, {len(sampled) - joined} withdrawn) for the new sample kinds."])


def describe(case):
    parts = []
    if any(what == "route" for _, _, what in overrules(case)):
        parts.append("initial route: not recorded")
    for kind, event in case.readings.items():
        fields = []
        for key in READING_FIELDS[kind]:
            value = event.get(key)
            if isinstance(value, str):
                value = excerpt(value, case.names)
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
    lookup = []
    for n, (kind, group) in enumerate(groups.items(), 1):
        rows = []
        for j, c in enumerate(group, 1):
            before, caller, replies, after = c.context()
            sample_id = f"S{n:02}-{j:02}"
            lookup.append([sample_id, c.call["session_id"], c.trace["at"]])
            rows.append([sample_id, c.bot, excerpt(before, c.names), excerpt(caller, c.names), describe(c),
                         c.route["route"], c.route["reason"], c.route["signal"] or "null",
                         "<br>".join(excerpt(t, c.names) for t in replies) or "—", excerpt(after, c.names)])
        blocks.extend([f"### {kind} ({len(rows)} of {joined[kind]} joined)",
                       table(["ID", "Bot", "Previous bot turn", "Caller", "Recorded readings",
                              "Final route", "Reason", "Signal", "Bot reply", "Next caller turn"], rows)])
    return "\n\n".join(blocks), table(["Sample ID", "Session ID", "Event time (UTC)"], lookup)


# Mask the entire identifier, including a number dictated in more than one script.
DIGIT_WORDS = (
    "zero one two three four five six seven eight nine "
    "शून्य शुन्य एक दो तीन चार पाँच पांच छह छः छे सात आठ नौ "
    "ज़ीरो जीरो ज़ीरो जेरो ज़ेरो वन टू टु थ्री फ़ोर फोर फ़ाइव फाइव सिक्स सेवन सेवेन एट नाइन नाईन"
).split()
NUMBER_TOKEN = r"(?:\d+|" + "|".join(sorted(set(DIGIT_WORDS), key=lambda w: (-len(w), w))) + ")"
WORD_CHARS = r"\w\u0900-\u0963"
NUMBER_SEQUENCE = re.compile(rf"(?<![{WORD_CHARS}]){NUMBER_TOKEN}(?:[ ,.-]+{NUMBER_TOKEN}){{2,}}"
                             rf"(?![{WORD_CHARS}])", re.I)
REDACTIONS = [
    (r"(phone number as )[^.?!]+", r"\1[phone]"),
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


# Capture the addressee or the speaker at an introduction. Match whole name
# words, including Devanagari vowel signs (which Python's \w excludes).
NAME_WORD = r"[A-Za-z\u0904-\u0939\u0958-\u0961][A-Za-z\u0900-\u0963'’-]*"
FULL_NAME = rf"({NAME_WORD}(?:[ \t]+{NAME_WORD}){{0,3}}?)"
NAME_PATTERNS = [
    re.compile(prefix + FULL_NAME + suffix, re.I)
    for prefix, suffix in [
        (r"(?:मेरी बात|आप ही)\s+", r"\s+(?:जी|से हो रही)"),
        (r"(?<!\w)(?:नमस्ते|नमस्कार|hi|hello|dear|good morning|good afternoon)\s+", r"(?:\s+जी)?\s*[,!]"),
        (r"से\s+", r"\s+बोल (?:रहा|रही)"),
        (r"मैं\s+", r"\s+बोल (?:रहा|रही)"),
        (r"(?:नमस्ते|नमस्कार)[^।.!?]*?,\s*मैं\s+", r","),
        (r"\bthis is\s+", r"(?:,|\s+from\b)"),
        (r"\b(?:speaking (?:to|with)|am I talking to|may I speak (?:to|with)|is this)\s+", r"[?.!,]"),
    ]
]
GENERIC_ADDRESSEES = {"sir", "madam", "ma'am", "there", "team", "caller", "जी", "सर", "मैडम"}


def call_names(turns):
    words = set()
    for turn in turns:
        if turn["role"] == "bot":
            for pattern in NAME_PATTERNS:
                for match in pattern.finditer(turn["text"]):
                    parts = match[1].casefold().split()
                    if not set(parts).intersection({"good", "this", "is", "a", "से", "बोल"}):
                        words.update(parts)
    return tuple(sorted(words - GENERIC_ADDRESSEES))


def name_key(word):
    # Compare a name across scripts. Unicode letter names provide the Roman
    # consonants; drop the implicit schwa and fold common vowel spellings.
    chars = []
    for ch in unicodedata.normalize("NFD", word.casefold()):
        label = unicodedata.name(ch, "")
        if label.startswith("DEVANAGARI LETTER "):
            chars.append(label.rsplit(" ", 1)[1].lower().removesuffix("a"))
        elif label.startswith("DEVANAGARI VOWEL SIGN "):
            chars.append(label.rsplit(" ", 1)[1].lower())
        elif ch in "ंँ":
            chars.append("n")
        elif ch.isascii() and ch.isalpha():
            chars.append(ch)
    key = "".join(chars).replace("ee", "i").replace("oo", "u").replace("w", "v")
    return re.sub(r"(.)\1+", r"\1", key.replace("a", ""))


def excerpt(value, names=()):
    if not value:
        return "—"
    if names:
        keys = {name_key(w) for w in names}

        def mask_word(match):
            word = match[0]
            key = name_key(word)
            if word.casefold() in names or (len(key) >= 2 and key in keys):
                return "[name]"
            return word

        value = re.sub(NAME_WORD, mask_word, value)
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
    samples, lookup = sample_tables(cases)
    return "\n\n".join([
        f"Call languages: {frequencies(c['language'] for c in calls)}.",
        f"Joined by route and character count: {length}. Joined by route and time: {time}. "
        f"Withdrawn: {withdrawn}. Unmatched caller turns: {sum(unmatched.values())} ({unused}).",
        table(["Bot ID", "Bot name", "Calls", "Events", *READERS], rows),
        stages(cases), overrides(cases, [r[0] for r in rows[:-1]]), samples,
        "## Appendix. Sample call lookup", lookup,
    ])


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("export", type=Path)
    print(render(*load(parser.parse_args().export)))
