#!/usr/bin/env python
"""Measure assembled legacy/shadow workers on a local real event loop with synthetic input."""

import argparse
import asyncio
import json
import math
import multiprocessing
import resource
import sys
import time
from array import array
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from loguru import logger as sdk_logger
from pipecat.frames import frames
from pipecat.pipeline.pipeline import Pipeline
from pipecat.workers.runner import WorkerRunner

from shared.config import get_settings
from tests.unit.test_turn_shadow import Wire, _config
from voice_runtime.pipeline import build_voice_pipeline
from voice_runtime.recording import SessionRecorder
from voice_runtime.services import EchoSTTService
from voice_runtime.turn_shadow import ShadowTurnObserver


def percentiles(values):
    """Nearest-rank percentiles; use null for an empty population."""
    ordered = sorted(values)
    return {name: ordered[math.ceil(len(ordered) * fraction) - 1] if ordered else None
            for name, fraction in (("p50", .50), ("p95", .95), ("p99", .99), ("max", 1))}


class Output(Wire):
    def __init__(self):
        super().__init__()
        self.speech = asyncio.Queue()
        self.interruption = asyncio.Event()

    async def process_frame(self, frame, direction):
        if isinstance(frame, frames.TTSAudioRawFrame):
            self.speech.put_nowait(frame.audio)
        if isinstance(frame, frames.InterruptionFrame):
            self.interruption.set()
        await super().process_frame(frame, direction)

    async def wait_audio(self, needle):
        async with asyncio.timeout(12):
            while needle not in await self.speech.get():
                pass


class Call:
    def __init__(self, index, policy):
        config = _config()
        config.tenant_id = f"synthetic-{index % 2}"
        config.stt["extra"] = {"transcripts": [""]}
        self.recorder = SessionRecorder(f"loop-{index}", config)
        source, self.output = Wire(), Output()
        self.worker, self.brain = build_voice_pipeline(
            config=config, transport=SimpleNamespace(input=lambda: source, output=lambda: self.output),
            recorder=self.recorder, use_vad=True, tts_sample_rate=16000,
        )
        inner, = (processor for processor in self.worker.pipeline.processors if isinstance(processor, Pipeline))
        self.stt, = (processor for processor in inner.processors if isinstance(processor, EchoSTTService))
        self.brain._naturalness._rng.seed(42 + index)
        self.ready = asyncio.Event()

        @self.worker.event_handler("on_pipeline_started")
        async def started(worker, frame):
            self.ready.set()

        self.observer = next((o for o in self.worker._observer._observers if isinstance(o, ShadowTurnObserver)), None)
        if (self.observer is not None) != (policy == "shadow"):
            raise RuntimeError("unexpected admitted policy")
        self.frames = self.late_slots = self.exchanges = 0
        self.max_media_gap_ms = 0.
        self.response_ms = []

    async def exchange(self, start):
        loop = asyncio.get_running_loop()
        await asyncio.sleep(max(0, start - loop.time()))
        await self.brain.speak_greeting()
        await self.output.wait_audio(b"Hello!")
        await self.output.broadcast_frame(frames.BotStartedSpeakingFrame)
        await asyncio.sleep(.3)
        await self.output.broadcast_frame(frames.BotStoppedSpeakingFrame)
        await asyncio.sleep(.2)
        await self.worker.queue_frame(frames.VADUserStartedSpeakingFrame(timestamp=time.time()))
        await asyncio.sleep(.2)
        # Provider callbacks enter at the assembled STT's output boundary.
        # Sending ordinary transcript frames through the PCM source instead
        # puts them behind higher-priority audio in every upstream processor.
        text = "Please explain the renewal process"
        await self.stt.push_frame(frames.InterimTranscriptionFrame("Please explain", "caller", "1"))
        await asyncio.sleep(.1)
        await self.stt.push_frame(frames.TranscriptionFrame(text, "caller", "2", finalized=True))
        await asyncio.sleep(.1)
        stopped = loop.time()
        await self.worker.queue_frame(frames.VADUserStoppedSpeakingFrame(timestamp=time.time()))
        await self.output.wait_audio(text.encode())
        self.response_ms.append((loop.time() - stopped) * 1000)
        await self.output.broadcast_frame(frames.BotStartedSpeakingFrame)
        await asyncio.sleep(.02)
        self.output.interruption.clear()
        await self.worker.queue_frame(frames.VADUserStartedSpeakingFrame(timestamp=time.time()))
        await asyncio.sleep(.04)
        await self.stt.push_frame(frames.TranscriptionFrame("Please stop right there", "caller", "3", finalized=True))
        await asyncio.sleep(.2)
        await asyncio.wait_for(self.output.interruption.wait(), timeout=5)
        await self.output.broadcast_frame(frames.BotStoppedSpeakingFrame)
        await self.worker.queue_frame(frames.VADUserStoppedSpeakingFrame(timestamp=time.time()))
        self.exchanges += 1

    async def media(self, start, end, pcm):
        loop = asyncio.get_running_loop()
        tick, last = 0, None
        while (due := start + tick * .020) < end:
            wait = due - loop.time()
            if wait > 0:
                await asyncio.sleep(wait)
            now = loop.time()
            # Keep every PCM frame on the original media timeline, including
            # buffered arrivals after a loop stall. Count late slots explicitly.
            self.late_slots += now - due >= .020
            tick += 1
            if last is not None:
                self.max_media_gap_ms = max(self.max_media_gap_ms, (now - last) * 1000)
            last = now
            await self.worker.queue_frame(frames.InputAudioRawFrame(pcm, 16000, 1))
            self.frames += 1


async def measure(policy, n, seconds):
    loop = asyncio.get_running_loop()
    calls = [Call(i, policy) for i in range(n)]
    runner = WorkerRunner(handle_sigint=False)
    await runner.add_workers(*(c.worker for c in calls))
    running = asyncio.create_task(runner.run())
    tasks = []
    try:
        await asyncio.wait_for(asyncio.gather(*(c.ready.wait() for c in calls)), timeout=30)
        queues = [c.worker._observer._proxies[c.observer].queue for c in calls if c.observer]
        # Low-level, continuous synthetic mono PCM. Speech edges and STT are scripted separately.
        pcm = array("h", (round(40 * math.sin(2 * math.pi * i / 40)) for i in range(320))).tobytes()
        # Warm the same PCM path in every worker before the timed interval.
        await asyncio.gather(*(c.media(loop.time(), loop.time() + .4, pcm) for c in calls))
        start = loop.time() + .03
        end = start + seconds
        for i, c in enumerate(calls):
            c.frames = c.late_slots = 0
            c.max_media_gap_ms = 0.
            offset = .02 * i / n
            tasks.extend([asyncio.create_task(c.media(start + offset, end, pcm)),
                          asyncio.create_task(c.exchange(start + i * .04))])
        baseline = resource.getrusage(resource.RUSAGE_SELF)
        lags, depths = [], [0] * len(queues)
        samples = math.floor(seconds * 100)
        finished = asyncio.Event()

        def sample(due, last):
            lags.append(max(0., (loop.time() - due) * 1000))
            for j, queue in enumerate(queues):
                depths[j] = max(depths[j], queue.qsize())
            if last:
                finished.set()

        # Arm deadlines independently. One delayed callback must not shift the
        # subsequent deadlines or extend a 60-second trial to collect 6000 ticks.
        for i in range(1, samples + 1):
            due = start + i / 100
            loop.call_at(due, sample, due, i == samples)
        await finished.wait()
        usage = resource.getrusage(resource.RUSAGE_SELF)
        # Finish the scripted exchange even when a smoke window is shorter
        # than a full reply. CPU and lag above cover the requested interval.
        await asyncio.gather(*tasks)
    finally:
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        await asyncio.gather(*(c.worker.queue_frame(frames.EndWorkerFrame(reason="benchmark")) for c in calls))
        await asyncio.wait_for(running, timeout=120)
    sinks = [c.recorder.turn_shadow for c in calls if c.recorder.turn_shadow is not None]
    return dict(policy=policy, calls=n, seconds=seconds, samples=len(lags), lag_ms=percentiles(lags), samples_ms=lags,
                cpu_seconds=usage.ru_utime + usage.ru_stime - baseline.ru_utime - baseline.ru_stime,
                max_rss_kib=usage.ru_maxrss, max_queue_depth=max(depths, default=None), queue_max_by_call=depths,
                sink_drops=sum(s.dropped for s in sinks), sink_errors=sum(s.errors for s in sinks),
                pcm_frames=sum(c.frames for c in calls), media_slots_late_by_20ms=sum(c.late_slots for c in calls),
                max_media_gap_ms=max(c.max_media_gap_ms for c in calls), exchanges_by_call=[c.exchanges for c in calls],
                response_ms=percentiles([v for c in calls for v in c.response_ms]))


def trial(policy, n, seconds):
    sdk_logger.disable("pipecat")
    settings = get_settings()
    with (patch.object(settings, "turn_policy", policy), patch.object(settings, "voice_call_recording_enabled", False),
          patch.object(SessionRecorder, "_persist_event", new=AsyncMock())):
        return asyncio.run(measure(policy, n, seconds))


def comparison(runs):
    p99 = {policy: [r["lag_ms"]["p99"] for r in runs if r["policy"] == policy] for policy in ("legacy", "shadow")}
    spread = {k: abs(a - b) for k, (a, b) in p99.items()}
    policies = {}
    for policy in p99:
        pair = [r for r in runs if r["policy"] == policy]
        combined = [value for r in pair for value in r.pop("samples_ms")]
        queues = [r["max_queue_depth"] for r in pair if r["max_queue_depth"] is not None]
        policies[policy] = dict(samples=len(combined), lag_ms=percentiles(combined),
                                cpu_seconds=sum(r["cpu_seconds"] for r in pair),
                                max_rss_kib=max(r["max_rss_kib"] for r in pair),
                                max_queue_depth=max(queues, default=None), sink_drops=sum(r["sink_drops"] for r in pair),
                                sink_errors=sum(r["sink_errors"] for r in pair))
    threshold = policies["legacy"]["lag_ms"]["p99"] + max(spread.values())
    verdict = "no_worse" if policies["shadow"]["lag_ms"]["p99"] <= threshold else "worse"
    if min(r["samples"] for r in runs) < 1000:
        verdict = "inconclusive"
    return dict(calls=runs[0]["calls"], policies=policies, p99_spread_ms=spread,
                p99_threshold_ms=threshold, verdict=verdict)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--seconds", type=float, default=60)
    parser.add_argument("--calls", type=int, nargs="+", default=[1, 5, 8])
    parser.add_argument("--output-dir", type=Path, default=ROOT / "docs/turn_shadow")
    args = parser.parse_args()
    if not math.isfinite(args.seconds) or args.seconds < .01 or min(args.calls) < 1:
        parser.error("positive concurrency and at least 10 ms are required")
    runs, comparisons = [], []
    for n in args.calls:
        batch = []
        for policy in ("legacy", "shadow", "shadow", "legacy"):
            # A fresh process resets ru_maxrss; all N workers in it share one loop.
            with multiprocessing.get_context("spawn").Pool(1) as pool:
                run = pool.apply(trial, (policy, n, args.seconds))
            batch.append(run)
            print(f'{n} calls {policy}: {run["samples"]} samples, p99 {run["lag_ms"]["p99"]:.3f} ms', flush=True)
        runs.extend(batch)
        comparisons.append(comparison(batch))
    args.output_dir.mkdir(parents=True, exist_ok=True)
    data = dict(runs=runs, comparisons=comparisons)
    (args.output_dir / "loop_lag.json").write_text(json.dumps(data, indent=2, allow_nan=False) + "\n")
    lines = ["# Local event-loop gate", "",
             "Synthetic 16 kHz mono PCM every 20 ms with scripted speech edges, mock services and staggered calls. "
             "Each call runs one greeting, question, reply and confirmed interruption. PCM continues throughout the trial. "
             "Transcript callbacks enter at the mock STT output. Each trial measures one warmed event loop in a fresh Linux process. No real calls were observed.", "",
             "| Calls | Policy | Samples | Lag p50 / p95 / p99 / max (ms) | CPU s | Peak RSS KiB | Max shadow queue | Sink drops / errors |",
             "| ---: | --- | ---: | --- | ---: | ---: | ---: | --- |"]
    for r in runs:
        lag = " / ".join(f"{v:.3f}" for v in r["lag_ms"].values())
        depth = r["max_queue_depth"] if r["max_queue_depth"] is not None else "n/a"
        lines.append(f'| {r["calls"]} | {r["policy"]} | {r["samples"]} | {lag} | {r["cpu_seconds"]:.2f} | '
                     f'{r["max_rss_kib"]} | {depth} | {r["sink_drops"]} / {r["sink_errors"]} |')
    lines.extend(["", "The comparison uses the pooled p99 of both runs for each policy. "
                  "The allowance is the larger absolute difference between same-policy p99s. "
                  "Fewer than 1,000 samples in any trial gives an inconclusive verdict.", "",
                  "| Calls | Pooled p99 legacy / shadow (ms) | Legacy spread (ms) | Shadow spread (ms) | Verdict |", "| ---: | ---: | ---: | ---: | --- |"])
    for c in comparisons:
        pooled = c["policies"]
        lines.append(f'| {c["calls"]} | {pooled["legacy"]["lag_ms"]["p99"]:.3f} / {pooled["shadow"]["lag_ms"]["p99"]:.3f} '
                     f'| {c["p99_spread_ms"]["legacy"]:.3f} | {c["p99_spread_ms"]["shadow"]:.3f} | {c["verdict"]} |')
    (args.output_dir / "loop_lag.md").write_text("\n".join(lines) + "\n")


if __name__ == "__main__":
    main()
