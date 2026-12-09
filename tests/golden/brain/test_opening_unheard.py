"""Replay the opening gate and verify which confirmations it withholds."""
import pytest

from .harness import UNHEARD_RECORDING, load_recordings, replay_case
from .opening_unheard_cases import CASES


ROWS = {row["input"]["name"]: row for row in load_recordings(UNHEARD_RECORDING)["cases"]}
HELD = {
    "unheard_leading_affirm", "unheard_confirmation_sample", "unheard_model_affirm",
    "unheard_model_confirmed", "unheard_reask_rewound", "unheard_reask_rewound_after_reply",
}


@pytest.mark.parametrize("case", CASES, ids=lambda case: case["name"])
async def test_opening_unheard(case):
    assert len(CASES) == len(ROWS) == 11
    row = ROWS[case["name"]]
    assert row["input"] == case
    turn = await replay_case(case)
    assert turn == row["expected"]
    if case["name"] in HELD:
        assert turn["understanding"]["reason"] == "entry_resume"
        assert turn["state"]["opening_reasked"] is True
        assert turn["downstream"]["workflow"] == []
        assert {"brain._handle_workflow", "goal_session.apply"}.isdisjoint(call["method"] for call in turn["calls"])
    else:
        assert turn["understanding"]["reason"] != "entry_resume"
