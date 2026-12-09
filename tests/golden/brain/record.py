"""Record current understanding: python -m tests.golden.brain.record [--check]."""
from __future__ import annotations

import argparse
import asyncio
import hashlib
import json

from tests.golden.brain.cases import cases
from tests.golden.brain.harness import REASK_RECORDING, RECORDING, UNHEARD_RECORDING, replay_case
from tests.golden.brain.opening_unheard_cases import CASES as UNHEARD_CASES
from tests.golden.brain.reask_before_entry_cases import CASES as REASK_CASES


async def recording(inputs=None):
    if inputs is None:
        inputs = cases()
    return {"schema_version": 2, "cases": [
        {"input": case, "expected": await replay_case(case)} for case in inputs
    ]}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true", help="Compare without writing")
    args = parser.parse_args()
    for path, inputs in ((RECORDING, cases()), (REASK_RECORDING, REASK_CASES), (UNHEARD_RECORDING, UNHEARD_CASES)):
        document = asyncio.run(recording(inputs))
        encoded = json.dumps(document, ensure_ascii=False, indent=2) + "\n"
        if args.check:
            assert encoded == path.read_text(encoding="utf-8"), f"{path.name} changed"
        else:
            path.write_text(encoded, encoding="utf-8")
        print(f"{path.name}: {len(inputs)} cases; sha256={hashlib.sha256(encoded.encode()).hexdigest()}")


if __name__ == "__main__":
    main()
