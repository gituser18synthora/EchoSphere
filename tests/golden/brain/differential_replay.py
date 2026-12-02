"""Differential replay for a code move (reviewer's tool, not part of the test run).

The goldens say that a fixed list of turns still behaves as recorded. For a pure
move there is a stronger question: does ANY turn behave differently? This tool
builds thousands of random turns from the golden cases (other words, other
pending question, other decision, state that changes while the turn waits) and
replays them through the harness. Run it on the commit before the move and on
the commit after it; the two result files must be identical.

It is not collected by a normal test run (the file name does not start with
``test_``). Give the file to pytest explicitly, in two linked worktrees, with
the workspace interpreter::

    git worktree add --detach /tmp/diff-old <commit before>
    git worktree add --detach /tmp/diff-new HEAD
    cp tests/golden/brain/differential_replay.py /tmp/diff-old/tests/golden/brain/
    for side in old new; do
      (cd /tmp/diff-$side && DIFF_OUT=/tmp/diff-$side.tsv PYTHONHASHSEED=0 \\
         /path/to/workspace/env/bin/python -m pytest \\
         tests/golden/brain/differential_replay.py -q -p no:cacheprovider)
    done
    cmp /tmp/diff-old.tsv /tmp/diff-new.tsv && echo identical
    git worktree remove --force /tmp/diff-old; git worktree remove --force /tmp/diff-new

Run the old side twice first: two runs of the same commit must already be
identical, otherwise a difference between commits proves nothing.

Environment:
  DIFF_OUT          result file; without it the test does nothing
  DIFF_COUNT        number of random turns (default 6000, about 10 ms each)
  DIFF_SEED         seed for the random turns (default 20261202); the reviewer picks another
  DIFF_DROP_EVENTS  comma-separated event kinds removed from every result before it is
                    compared, for a step whose only permitted change is a new event
  DIFF_FULL         comma-separated turn numbers whose case and full result are also written
  DIFF_CASES        build the turns from the first N golden cases only, for a step that adds
                    cases: both sides must draw from the same cases

Both sides must use the same harness and the same cases, which is true for a
step that freezes first and moves afterwards. The startup settings the
application needs (see ``mutation_check.STARTUP_NAMES``) must be present in the
environment or in ``.env``.
"""
import hashlib
import json
import os
import random
from copy import deepcopy

from tests.golden.brain.cases import CASES
from tests.golden.brain.harness import _PENDING, replay_case

FRAME = {
    "original_question": "Where did it happen?",
    "clarification_question": "Do you mean the technician's visit or the complaint rejection?",
    "business_question": "Did a technician call or visit?",
}
SIGNALS = [None, "complaint", "clarify", "already_paid", "wrong_person", "agent_request", "hardship",
           "hold", "callback", "question", "refusal", "payment_intent", "affirm", "stop"]


def _pools(cases):
    decision, classifier, texts = {}, {}, []
    for case in cases:
        texts.extend(case.get("turns", [case["text"]]))
        for pool, key in ((decision, "decision"), (classifier, "classifier")):
            for name, value in (case.get(key) or {}).items():
                bucket = pool.setdefault(name, [])
                if value not in bucket:
                    bucket.append(value)
    return decision, classifier, texts


def _variant(rng, cases, decision_pool, classifier_pool, texts):
    case = deepcopy(rng.choice(cases))
    case.pop("turns", None)
    if rng.random() < .5:
        case["text"] = rng.choice(texts)
    if rng.random() < .3:
        case["active"] = not case["active"]
    if rng.random() < .3:
        case["pending"] = rng.choice(sorted(_PENDING))
    if rng.random() < .2:
        case["language"] = rng.choice(["hi-IN", "en-IN", "ta-IN"])
    if rng.random() < .2:
        case["policy"] = not case["policy"]
        if not case["policy"]:
            case.pop("policy_state", None)
    if rng.random() < .35:
        case["engine"] = rng.choice(["decision", "disabled", "failed"])
    if case["engine"] == "disabled" and "classifier" not in case:
        case["classifier"] = {"signal": rng.choice(SIGNALS), "confidence": rng.choice([.5, .61, .89, .95])}
    if rng.random() < .55 and isinstance(case.get("decision"), dict):
        for name in rng.sample(sorted(decision_pool), k=min(len(decision_pool), rng.randint(1, 3))):
            case["decision"][name] = deepcopy(rng.choice(decision_pool[name]))
        if rng.random() < .4:
            case["decision"]["signal"] = rng.choice(SIGNALS)
        if rng.random() < .4:
            case["decision"]["confidence"] = rng.choice([.3, .599, .601, .849, .851, .899, .901, .99])
    if rng.random() < .3 and isinstance(case.get("classifier"), dict):
        case["classifier"]["signal"] = rng.choice(SIGNALS)
        case["classifier"]["confidence"] = rng.choice([.3, .599, .601, .899, .901, .99])
    state = case.setdefault("state", {})
    if rng.random() < .3:
        state["pending_context_clarification"] = deepcopy(FRAME)
        state["last_bot_reply"] = FRAME["clarification_question"]
    if rng.random() < .15:
        state["hold_trust_decision"] = rng.random() < .5
    if rng.random() < .1:
        state["workflow_ever_routed"] = rng.random() < .5
    if not state:
        case.pop("state")

    def wait_state(names):
        values = {
            "_active_workflow": [None, "wf-x", "wf-y"],
            "_conversation_language": ["hi-IN", "en-IN", "ta-IN"],
            "_last_turn_detected_language": [None, "hi-IN", "en-IN"],
            "_pending_context_clarification": [None, deepcopy(FRAME)],
            "_workflow_ever_routed": [True, False],
        }
        return {name: deepcopy(rng.choice(values[name]))
                for name in rng.sample(names, k=rng.randint(1, len(names)))}

    if rng.random() < .4:
        case["decision_wait_state"] = wait_state([
            "_active_workflow", "_conversation_language", "_last_turn_detected_language",
            "_pending_context_clarification", "_workflow_ever_routed"])
    if rng.random() < .3:
        case["classifier_wait_state"] = wait_state([
            "_active_workflow", "_pending_context_clarification", "_workflow_ever_routed"])
    if rng.random() < .3:
        case["record_say_entry"] = True
    return case


def _without_events(result, kinds):
    if not kinds:
        return result
    for turn in result.get("turns", [result]):
        turn["events"] = [event for event in turn.get("events", []) if event.get("event") not in kinds]
    return result


async def test_differential_replay():
    out_path = os.environ.get("DIFF_OUT")
    if not out_path:
        return
    count = int(os.environ.get("DIFF_COUNT", "6000"))
    full = {int(x) for x in os.environ.get("DIFF_FULL", "").split(",") if x}
    dropped = {x for x in os.environ.get("DIFF_DROP_EVENTS", "").split(",") if x}
    rng = random.Random(int(os.environ.get("DIFF_SEED", "20261202")))
    cases = CASES[:int(os.environ.get("DIFF_CASES", len(CASES)))]
    decision_pool, classifier_pool, texts = _pools(cases)
    with open(out_path, "w", encoding="utf-8") as handle:
        for index in range(count):
            case = _variant(rng, cases, decision_pool, classifier_pool, texts)
            case["name"] = f"diff_{index}"
            try:
                result = json.dumps(_without_events(await replay_case(case), dropped),
                                    sort_keys=True, ensure_ascii=False, default=repr)
            except Exception as error:  # noqa: BLE001 - an error is an outcome to compare
                result = f"EXC {type(error).__name__}: {str(error)[:400]}"
            digest = hashlib.sha256(result.encode("utf-8")).hexdigest()[:16]
            kind = "EXC" if result.startswith("EXC ") else "ok"
            handle.write(f"{index}\t{kind}\t{digest}\t{result[:160] if kind == 'EXC' else ''}\n")
            if index in full:
                handle.write("FULL\t" + json.dumps(case, sort_keys=True, ensure_ascii=False, default=repr) + "\n")
                handle.write("FULL\t" + result + "\n")
