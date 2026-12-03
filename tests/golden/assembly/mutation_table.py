"""Print the README table from a merged mutation report and the assembly recording."""
import argparse
import csv
import json
from collections import Counter
from pathlib import Path

HERE = Path(__file__).resolve().parent


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("report", type=Path)
    args = parser.parse_args()
    names = (HERE / "corridor_methods.txt").read_text().splitlines()
    examples = {}
    for line in (HERE / "assembly.jsonl").read_text().splitlines():
        row = json.loads(line)
        if isinstance(row, dict):
            case = row["case"]
        elif row[1] == "call":
            examples.setdefault(row[2], case)
    counts = {name: Counter() for name in names}
    outcomes = ("caught", "accepted", "MISSED", "invalid")
    seen = set()
    with args.report.open(encoding="utf-8", newline="") as stream:
        for row in csv.DictReader(stream, delimiter="\t"):
            outcome = row["outcome"]
            if outcome == "caught (timeout)":
                outcome = "caught"
            if outcome not in outcomes or row["id"] in seen:
                raise ValueError(f"invalid or duplicate report row: {row}")
            seen.add(row["id"])
            counts[row["method"]][outcome] += 1
    print("| Method | Example replay | Generated | Caught | Accepted | MISSED | Invalid |")
    print("|---|---|---:|---:|---:|---:|---:|")
    for name, tally in counts.items():
        example = f"`{examples[name]}`" if name in examples else "—"
        values = " | ".join(str(tally[key]) for key in outcomes)
        print(f"| `{name}` | {example} | {tally.total()} | {values} |")
    total = sum(counts.values(), Counter())
    entered = len(set(names).intersection(examples))
    values = " | ".join(str(total[key]) for key in outcomes)
    print(f"| **Total** | {entered} of {len(names)} entered | {total.total()} | {values} |")


if __name__ == "__main__":
    main()
