"""Every wait-time assignment has an observable effect on the real turn."""
from copy import deepcopy

import pytest

from tests.golden.brain.cases import _case
from tests.golden.brain.harness import replay_case
from tests.golden.brain.wait_cases import build_cases


WAIT_CASES = [
    case for case in build_cases(_case)
    if "decision_wait_state" in case or "classifier_wait_state" in case
]


@pytest.mark.parametrize("case", WAIT_CASES, ids=lambda case: case["name"])
async def test_wait_assignment_changes_observed_turn(case):
    counterfactual = deepcopy(case)
    counterfactual.pop("decision_wait_state", None)
    counterfactual.pop("classifier_wait_state", None)

    changed = await replay_case(case)
    unchanged = await replay_case(counterfactual)

    boundary = "decision_llm" if "decision_wait_state" in case else "fallback_classifier"
    assert changed[boundary] and unchanged[boundary], "Both turns must exercise the awaited boundary"
    assert changed != unchanged, "Wait-time assignment must change observable turn behavior"
