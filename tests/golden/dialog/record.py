"""Record whole conversations, verify their bytes or list the first case entering each method."""
import argparse
from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
from pathlib import Path

from tests.golden.assembly.record import encode
from .cases import CASES

HERE = Path(__file__).resolve().parent
RECORDING = HERE / "dialog.jsonl"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--check", action="store_true")
    mode.add_argument("--entered", action="store_true")
    parser.add_argument("--output", type=Path, default=RECORDING)
    args = parser.parse_args()
    lines, examples = [], {}
    with redirect_stderr(StringIO()), redirect_stdout(StringIO()):
        from .harness import replay
        for case in CASES:
            seen = set() if args.entered else None
            rows = replay(case, seen)
            if seen is not None:
                for name in seen:
                    examples.setdefault(name, case.name)
            else:
                lines.append(encode({"case": case.name}))
                lines.extend(map(encode, rows))
    if args.entered:
        for name in (HERE / "corridor_methods.txt").read_text().splitlines():
            print(f"{name}\t{examples.get(name, '—')}")
        return
    data = ("\n".join(lines) + "\n").encode()
    if args.check:
        if data != args.output.read_bytes():
            parser.exit(1, "dialog recording differs\n")
    else:
        args.output.write_bytes(data)
    print(f"{len(CASES)} cases, {len(data)} bytes")


if __name__ == "__main__":
    main()
