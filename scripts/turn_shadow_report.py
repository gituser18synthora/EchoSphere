#!/usr/bin/env python
"""Replay local synthetic shadow scenarios and report their decision counts."""

import argparse
from collections import Counter, defaultdict
from contextlib import ExitStack
import json
from pathlib import Path
import sys
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import pytest

from scripts.turn_shadow_loop_lag import percentiles
from shared.config import get_settings
from tests.unit import test_turn_decisions as traces
from tests.unit.test_turn_shadow import _replay
from voice_runtime.turn_shadow import DECISION_KINDS, ShadowLedger, ShadowTurnObserver


COST = "legacy_redelivers_candidate_prompts"
COLUMNS = {
    "interrupt_decision": ("outcome",),
    "end_of_thought": ("relation", "reason"),
    "recovery_decision": ("outcome",),
    "guidance_opportunity": ("decision",),
}


class Scenarios:
    """Observe inputs and returned decisions without draining a fixture's sink or ledger."""
    def __init__(self):
        self.label = ""
        self.calls = {}
        self.sinks = {}
        self.modes = defaultdict(lambda: {k: Counter() for k in (
            "interrupt_decision.outcome", "end_of_thought.relation", "end_of_thought.reason",
            "recovery_decision.outcome", "guidance_opportunity.decision", "unknown_terms",
        )})

    def pytest_runtest_setup(self, item):
        self.label = item.name

    def record(self, ledger, events):
        mode = self.modes[ledger.turn_mode]
        for record in events:
            kind = record["kind"]
            if kind not in DECISION_KINDS:
                continue
            for field in COLUMNS[kind]:
                mode[f"{kind}.{field}"][record[field]] += 1
            terms = set(record.get("unknown", ()))
            terms.update(k for k, value in record.items() if value == "unknown" and k != "reason")
            if kind == "recovery_decision":
                terms.update(k for k in ("critical", "legacy_unheard", "ask_presented", "workflow_side_effects",
                                         "tool_executed_same_turn") if record[k] is None)
            mode["unknown_terms"].update(terms)

    def run(self, smoke=False):
        observe = ShadowLedger.observe
        drain = ShadowLedger.drain_decisions
        observer_init = ShadowTurnObserver.__init__

        def capture(ledger, obs, events=()):
            if ledger not in self.calls:
                self.calls[ledger] = (self.label, [])
            self.calls[ledger][1].append(obs.receipt_ns - obs.timestamp)
            return observe(ledger, obs, events)

        def capture_decisions(ledger):
            records = drain(ledger)
            self.record(ledger, records)
            return records

        def attach(observer, context_reader, ledger, sink, events_reader=None):
            observer_init(observer, context_reader, ledger, sink, events_reader)
            self.sinks[ledger] = sink

        with ExitStack() as stack:
            stack.enter_context(patch.object(ShadowLedger, "observe", capture))
            stack.enter_context(patch.object(ShadowLedger, "drain_decisions", capture_decisions))
            stack.enter_context(patch.object(ShadowTurnObserver, "__init__", attach))
            settings = get_settings()
            stack.enter_context(patch.object(settings, "voice_call_recording_enabled", False))
            for name, kwargs in (("exchange", {}), ("short_stop", {"second_utterance": "stop"}),
                                 ("missing_final", {"missing_final": True})):
                if smoke and name != "exchange":
                    continue
                self.label = "assembled_" + name
                _, _, sink = _replay("shadow", settings, **kwargs)
                if sink is None or sink.errors:
                    raise RuntimeError(f"shadow replay failed: {name}")
            # Pytest supplies the original parameter grids and runs their assertions.
            args = [str(traces.__file__), "-q", "--disable-warnings", "--tb=short"]
            if smoke:
                args.extend(["-k", "test_one_comparison_per_episode_even_with_multiple_finals"])
            status = pytest.main(args, plugins=[self])
            if status != pytest.ExitCode.OK:
                raise RuntimeError(f"ledger fixtures failed with exit {status}")
        calls = []
        for i, (ledger, (scenario, offsets)) in enumerate(self.calls.items(), 1):
            sink = self.sinks.get(ledger)
            minimum = min(offsets)
            distribution = percentiles([(x - minimum) / 1_000_000 for x in offsets])
            calls.append(dict(call=i, scenario=scenario, mode=ledger.turn_mode,
                              timing="scripted_observer" if sink is not None else "injected_ledger",
                              samples=len(offsets), relative_delay_ms={k: distribution[k] for k in ("p50", "p95", "max")},
                              sink_drops=sink.dropped if sink is not None else None,
                              sink_errors=sink.errors if sink is not None else None))
        for mode in self.modes.values():
            mode["recovery_decision.outcome"].setdefault(COST, 0)
        return dict(inputs="All inputs are scripted or synthetic. No real call was observed.",
                    by_mode=dict(self.modes), calls=calls,
                    sink_drops=sum(s.dropped for s in self.sinks.values()),
                    sink_errors=sum(s.errors for s in self.sinks.values()))


def write_report(data, folder):
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "report.json").write_text(json.dumps(data, indent=2, sort_keys=True, allow_nan=False) + "\n")
    lines = ["# Shadow scenario report", "", data["inputs"], "",
             "Each distinct assembled exchange runs once. Ledger scenarios use the existing parameterized fixtures. "
             "Counts include simulated counterexamples and are not estimates of call rates.", "",
             "| Turn mode | Measure | Value | Count |", "| --- | --- | --- | ---: |"]
    for mode, columns in sorted(data["by_mode"].items()):
        for measure, counts in columns.items():
            for value, count in sorted(counts.items(), key=lambda item: (-item[1], item[0])):
                lines.append(f"| {mode} | {measure} | {value} | {count} |")
    lines.extend(["", f'Observed sinks dropped {data["sink_drops"]} records and reported {data["sink_errors"]} errors.',
                  "", "## Relative queue delay per scripted call", "",
                  "Delay is receipt time minus push time, with each call's minimum subtracted, in ms. "
                  "The assembled exchanges use a virtual clock. Two unit observers receive scripted pushes. "
                  "Direct ledger fixtures inject receipt times and "
                  "have no observer queue or sink. No real-time queue latency can be inferred from those traces.", "",
                  "| Call | Scenario | Timing | Samples | p50 | p95 | Max | Drops / errors |",
                  "| ---: | --- | --- | ---: | ---: | ---: | ---: | --- |"])
    for call in data["calls"]:
        delay = call["relative_delay_ms"]
        sink = "n/a" if call["sink_drops"] is None else f'{call["sink_drops"]} / {call["sink_errors"]}'
        lines.append(f'| {call["call"]} | {call["scenario"]} | {call["timing"]} | {call["samples"]} | '
                     f'{delay["p50"]:.3f} | {delay["p95"]:.3f} | {delay["max"]:.3f} | {sink} |')
    (folder / "report.md").write_text("\n".join(lines) + "\n")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output-dir", type=Path, default=ROOT / "docs/turn_shadow")
    parser.add_argument("--smoke", action="store_true", help="Run one exchange and one ledger trace.")
    args = parser.parse_args()
    write_report(Scenarios().run(args.smoke), args.output_dir)


if __name__ == "__main__":
    main()
