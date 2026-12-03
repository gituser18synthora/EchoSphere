"""Write the turn assembly recording or compare a replay against the saved bytes."""
import argparse
from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
import json
from pathlib import Path

from .cases import CASES


RECORDING = Path(__file__).with_name("assembly.jsonl")


def encode(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)


def lines():
    from .harness import replay

    for case in CASES:
        yield encode({"case": case.name})
        for row in replay(case):
            yield encode(row)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true")
    parser.add_argument("--output", type=Path, default=RECORDING)
    args = parser.parse_args()
    with redirect_stdout(StringIO()), redirect_stderr(StringIO()):
        recorded = ("\n".join(lines()) + "\n").encode()
    if args.check:
        if recorded != args.output.read_bytes():
            parser.exit(1, "turn assembly recording differs\n")
    else:
        args.output.write_bytes(recorded)
    print(f"{len(CASES)} cases, {len(recorded)} bytes")


if __name__ == "__main__":
    main()
