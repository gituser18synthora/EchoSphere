# Testing

Run these commands from the repository root. Use Python 3.14.4, matching the
project environment and [CI workflow](../.github/workflows/tests.yml).

## Regression checks

```bash
# Fast: golden behavior coverage
env/bin/python -m pytest tests/golden -q

# Fast: routing, hold/wait, pending asks, intents and core purity
env/bin/python -m pytest tests/unit/test_brain_workflow_routing.py \
  tests/unit/test_hold_wait_handling.py tests/unit/test_pending_ask.py \
  tests/unit/test_brain_hybrid_intents.py tests/unit/test_core_purity.py -q

# Full unit and golden check: allow 15–22 minutes and wait for completion
env/bin/python -m pytest tests/unit tests/golden -q
```

CI runs on pull requests and pushes to `main`, `voice-improvements` and
`brain-refactor`. It installs `requirements.txt` with pip caching. A newer run
cancels an older run for the same workflow/ref; the job timeout is 45 minutes.
Two sequential phases gate the job. The equivalent shell commands are:

```bash
set -e

# Phase 1: every unit/golden case without the timing marker must pass
python -m pytest tests/unit tests/golden -m "not timing" -q

# Phase 2: retry the complete timing suite at most three times
for attempt in 1 2 3; do
  echo "Timing test attempt ${attempt}/3"
  if python -m pytest tests/unit tests/golden -m timing -q; then
    exit 0
  else
    status=$?
  fi
done
exit "$status"
```

These are separate workflow steps: phase two runs only after phase one passes.
The first completely passing timing attempt ends phase two successfully; three
failed attempts fail the job. The ordinary local full check above remains
unfiltered and does not retry automatically.

The `timing` marker means "asserts on real elapsed time; can fail on a busy
machine". It applies to all cases in `tests/unit/test_latency_filler.py`,
`tests/unit/test_breathing_filler_matrix.py` and
`tests/unit/test_call_recording_wire.py`, all cases in `TestTransportOn` in
`tests/unit/test_background_ambience.py`, and all parameters of
`test_websocket_reply_priority_without_filler_tail_in_server_queues` in
`tests/unit/test_filler_websocket_cleanup.py`. It also applies to
`test_adaptive_deadline_through_brain_tts_and_paced_output` in
`tests/unit/test_adaptive_latency_cues.py`. The parameter-level marker on
`test_playable_readiness_across_slow_tts_turns_and_threshold_edges[True]` in
`tests/unit/test_latency_filler_readiness.py` remains; its `[False]` variant stays
in the ordinary phase. Step 7 moves the complete recording file and adaptive
deadline scenario to the timing phase after the review of F10–F12.
This selects 192 timing and 10,879 ordinary cases (11,071 total), including 232 whole-conversation dialog replays
and six offline precedence-evidence tests with synthetic calls. The opening identity re-ask has 15 understanding
cases and a separate comparison that replays all 300 original cases with the setting enabled.
Test assertions keep their existing limits. Follow the refactor plan's rule 9
procedure before marking another intermittent test, and list the marker edit
in the step report.

Unit tests use an autouse fixture in `tests/unit/conftest.py` that returns no tool
connection from `_load_connection_sync`, so mocked tools do not read MySQL
connection metadata. Tests can supply their own scoped loader monkeypatch.
`real_tool_connection_loader` opts out of that default only to exercise the
actual connection cache with synthetic sessions; the existing cache tests carry
this marker. It does not enable a real database for the CI job.

Collection imports the API and voice-worker startup validators. They require
nonempty `MYSQL_USER`, `MYSQL_PASSWORD`, `POSTGRES_USER`, `POSTGRES_PASSWORD`,
`JWT_SECRET` and `SUPERADMIN_PASSWORD`. The workflow generates disposable values
for those names at runtime. No root `.env` value or provider credential is
committed or supplied to the job. The initial Step 3 evidence and its resolution
are recorded in the [timing investigation](architecture/filler-timing-investigation.md).

For the requirements-only check, use a clean tracked-file checkout without a
root `.env`. Create its virtual environment outside the repository. The example
supplies only the six generated application settings to both gating phases:

```bash
python3.14 -m venv /tmp/echosphere-test-env
/tmp/echosphere-test-env/bin/python -m pip install -r requirements.txt
/tmp/echosphere-test-env/bin/python - <<'PY'
import os
import secrets
import subprocess
import sys

env = {
    key: os.environ[key]
    for key in ("HOME", "PATH", "LANG", "LC_ALL", "TZ", "TMPDIR")
    if key in os.environ
}
for name in (
    "MYSQL_USER", "MYSQL_PASSWORD", "POSTGRES_USER", "POSTGRES_PASSWORD",
    "JWT_SECRET", "SUPERADMIN_PASSWORD",
):
    env[name] = secrets.token_hex(16)
command = [sys.executable, "-m", "pytest", "tests/unit", "tests/golden"]
status = subprocess.call(command + ["-m", "not timing", "-q"], env=env)
if status:
    raise SystemExit(status)
for attempt in range(1, 4):
    print(f"Timing test attempt {attempt}/3", flush=True)
    status = subprocess.call(command + ["-m", "timing", "-q"], env=env)
    if status == 0:
        break
raise SystemExit(status)
PY
```

## Recorded review results

| Review | Total | Passed | Failed | Skipped | Duration |
|---|---:|---:|---:|---:|---|
| Step 0, before accepted fixes | 9,755 | 9,689 | 62 | 4 | Historical baseline |
| Approved Step 2 review, 2026-12-01 | 9,760 | 9,756 | 0 | 4 | 1,289 seconds |

The Step 0 failures and accepted changes are recorded in
[golden triage](architecture/golden-triage.md) and the
[refactor plan](architecture/brain-refactor-steps.md). Step 1 repaired the
accepted expectations and added three cases; Step 2 added two ratchet checks.
The golden suite contains 1,439 tests at the Step 2 review.

These are recorded results, not a promise about later checkouts. Use the explicit
paths above for the review suite. Bare `pytest` also collects integration and
performance tests through `testpaths = tests`.

A clean checkout skips 20 optional private-recording integrity checks when the
local audio files under `storage/tmp/background_replay/` are absent. Their
recorded-evidence replays still run. The reviewed local counts above included
those private files; CI does not require or upload them. The Step 3 fresh run also
skipped four optional PostgreSQL checkpoint tests. Alongside three opt-in model
tests and one unavailable local model asset, this accounts for its 28 skips.

## Other checks

```bash
env/bin/python -m pytest tests/unit -q
env/bin/python -m pytest tests/integration -m integration -q
env/bin/python -m pytest tests/perf -m perf -s
npm run typecheck
npm run build
```

Integration and performance commands require local test datastore configuration.
They are separate from the unit and golden CI job.

`pytest.ini` sets `asyncio_mode = auto`, session-scoped default fixture and test
event loops, and the `integration`, `perf`, `timing` and
`real_tool_connection_loader` markers. `requirements.txt` includes
pytest 9.1.1 and pytest-asyncio 1.4.0.

The [filler timing investigation](architecture/filler-timing-investigation.md)
preserves the original wall-clock evidence and records the Step 3 resolution.
An injected scheduler/clock remains deferred in the refactor plan. Follow its
isolated-rerun procedure when an unrelated intermittent test fails.

## Philosophy

- **Integration tests run against the real local services** (MySQL, PostgreSQL,
  Redis, MongoDB) but only ever create and delete their **own uniquely-prefixed
  rows** (`tn_test_*`, `ks_test_*`, …) — no truncation, no resets, safe to run
  against a dev database (`tests/conftest.py`, `ControlPlaneFactory`).
- **No external keys needed**: embeddings use the deterministic mock provider
  (`EMBEDDING_PROVIDER=mock` semantics via `MockEmbeddingProvider(dimension=1536)`),
  and voice tests use mock STT/TTS/LLM providers.
- `conftest.py` sets `ECHOSPHERE_TEST_NULLPOOL=1` so asyncpg connections are not
  pooled across the multiple event loops pytest + TestClient create
  (see `shared/db/postgres.py`).

## Suite layout

- `tests/unit/`: routing, state and workflow logic, provider/audio behavior,
  security, retrieval, storage, API isolation with fakes, and architecture guards.
- `tests/golden/`: recorded router signals and workflow conversation replays.
- `tests/integration/`: real local datastore and control-plane behavior.
- `tests/perf/`: explicitly selected performance measurements.

## Performance suite

`tests/perf/test_performance.py` (5 tests) seeds a 5,000-chunk KB once and
prints real latencies; assertions are only generous sanity ceilings so CI noise does
not flap. Measured 2026-07-17 on local dev (WSL2):

| Measurement | Result |
|---|---|
| pgvector dense search, warm, pooled (5,000 chunks) | p50 = 40.0 ms, p95 = 77.5 ms |
| Hybrid retrieval | p50 ≈ 305 ms (includes mock-embedding overhead) |
| 20 concurrent dense searches | ≈ 884 ms wall |
| 5-page PDF upload → ready | ≈ 3.0 s |
| Mock-provider transcription → first TTS audio | 3 ms |

Treat these as local reference points, not SLOs; re-run on your hardware.

## Earlier history

Before this branch the backend had **no tests**, and the legacy `VoiceBot/` suite
failed collection outright (11 import errors from the `voicebot`/`VoiceBot` case
mismatch — see [MIGRATION_FROM_VOICEBOT.md](MIGRATION_FROM_VOICEBOT.md)).

## Writing new tests

- Put pure-logic tests in `unit/`; anything touching a datastore in `integration/`
  with the `integration` marker (`pytestmark = pytest.mark.integration`).
- Use `ControlPlaneFactory` for MySQL rows and the `store` / `knowledge_service` /
  `mock_embedder` fixtures from `conftest.py`; clean up exactly what you created.
- Never assert on other tenants' data or global state — suites must be runnable
  concurrently against a shared dev database.
