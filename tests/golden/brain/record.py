"""Record current understanding: python -m tests.golden.brain.record [--check]."""
from __future__ import annotations

import argparse
import asyncio
import hashlib
import json

from tests.golden.brain.cases import cases
from tests.golden.brain.harness import RECORDING, replay_case


async def recording():
    return {"schema_version": 1, "cases": [
        {"input": case, "expected": await replay_case(case)} for case in cases()
    ]}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true", help="Compare without writing")
    args = parser.parse_args()
    document = asyncio.run(recording())
    encoded = json.dumps(document, ensure_ascii=False, indent=2) + "\n"
    if args.check:
        assert encoded == RECORDING.read_text(encoding="utf-8"), "Recording changed"
    else:
        RECORDING.write_text(encoded, encoding="utf-8")
    print(f"{len(document['cases'])} cases; sha256={hashlib.sha256(encoded.encode()).hexdigest()}")


if __name__ == "__main__":
    main()
