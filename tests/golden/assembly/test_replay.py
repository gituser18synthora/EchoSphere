"""One independent golden per timed scenario, with the first changed observation in pytest."""
import json
from functools import cache

import pytest

from .cases import CASES
from .record import RECORDING, encode
from .harness import replay


@cache
def recordings():
    result = {}
    for line in RECORDING.read_text(encoding="utf-8").splitlines():
        if line.startswith("{"):
            name = json.loads(line)["case"]
            assert name not in result
            result[name] = []
        else:
            result[name].append(line)
    assert list(result) == [case.name for case in CASES]
    return result


@pytest.mark.parametrize("case", CASES, ids=lambda case: case.name)
def test_assembly_replay(case):
    actual = [encode(row) for row in replay(case)]
    expected = recordings()[case.name]
    for index, (observed, frozen) in enumerate(zip(actual, expected)):
        assert observed == frozen, f"{case.name}, observation {index}"
    assert len(actual) == len(expected)
