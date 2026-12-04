"""Freeze the opt-in opening decision and compare it against the original corpus."""
import pytest

from .harness import REASK_RECORDING, load_recordings, replay_case
from .reask_before_entry_cases import CASES


REASK_ROWS = {row["input"]["name"]: row for row in load_recordings(REASK_RECORDING)["cases"]}


@pytest.mark.parametrize("case", CASES, ids=lambda case: case["name"])
async def test_reask_before_entry(case):
    assert len(CASES) == len(REASK_ROWS) == 15
    row = REASK_ROWS[case["name"]]
    assert row["input"] == case
    assert await replay_case(case) == row["expected"]


@pytest.mark.parametrize("row", load_recordings()["cases"], ids=lambda row: row["input"]["name"])
async def test_existing_case_with_opt_in(row):
    case = row["input"]
    result = await replay_case({**case, "state": {**case.get("state", {}), "reask_before_entry": True}})
    for turn in result.get("turns", [result]):
        assert turn["state"].pop("entry_reask_used") is False
        trace = next(event for event in turn["events"] if event["event"] == "turn_understanding")
        stages = trace["stages"]
        new_stage = [stage for stage in stages if stage["stage"] == "identity_reask_before_entry"]
        if turn["understanding"] is None:  # the guardrail returned before the new stage
            assert not new_stage
        else:
            assert new_stage == [{"stage": "identity_reask_before_entry", "outcome": "passed",
                                  "source": "decision_engine", "reason": "not_requested"}]
            stages.remove(new_stage[0])
    assert result == row["expected"]
