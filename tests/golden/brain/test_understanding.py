"""Freeze the understanding seam, caller route/signal and resulting speech."""
import pytest

from tests.golden.brain.cases import CASES
from tests.golden.brain.harness import load_recordings, replay_case

RECORDED = {entry["input"]["name"]: entry for entry in load_recordings()["cases"]}


@pytest.mark.parametrize("case", CASES, ids=lambda case: case["name"])
async def test_turn_understanding(case):
    assert len(CASES) >= 150
    assert len(RECORDED) == len(CASES) == len({row["name"] for row in CASES})
    frozen = RECORDED[case["name"]]
    assert frozen["input"] == case, "Case table changed; review and re-record deliberately"
    assert await replay_case(case) == frozen["expected"]
