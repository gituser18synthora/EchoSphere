"""Check the full history bound that the recording's bounded tail cannot show."""

from tests.golden.brain import harness
from tests.golden.brain.cases import CASES


async def test_guardrail_block_discards_history_before_the_retained_window(monkeypatch):
    case = next(row for row in CASES
                if row["name"] == "review_guardrail_trims_long_history")
    constructed = []
    original_builder = harness.make_agentic_brain

    def retain_brain(**kwargs):
        brain = original_builder(**kwargs)
        constructed.append(brain)
        return brain

    monkeypatch.setattr(harness, "make_agentic_brain", retain_brain)
    result = await harness.replay_case(case)

    assert len(constructed) == 1
    assert result["caller_route"] == "guardrail"
    history = constructed[0]._history
    limit = harness.brain_module._HISTORY_MAX_TURNS
    # The caller append is capped first, then the safe bot reply is appended.
    assert len(history) == limit + 1
    assert history[:-2] == case["state"]["history"][-(limit - 1):]
    assert history[-2]["role"] == "user"
    assert history[-1]["role"] == "assistant"
