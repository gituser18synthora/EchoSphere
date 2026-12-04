"""A voice process loads what its first call needs before it accepts a call.

2026-12-03 (stall recorder on the deployed code): the first call after a
restart imported the OpenAI SDK (2.9 s), SciPy's resampler (1.1 s), the
PostgreSQL checkpointer stack (0.3 s) and the post-call modules (0.4 s) on
the event loop, and built two ONNX sessions there. With eight gateway
processes behind the balancer, eight callers per deployment got those
pauses, together with everyone else on the same process. Each case runs in a
fresh interpreter: imports are per process.
"""
import json
import os
import subprocess
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]

EXPECTED = [
    "openai", "openai.resources.chat.completions", "shared.providers.llm.openai_llm",
    "scipy.signal", "sarvamai", "pipecat.services.sarvam.stt",
    "langgraph.checkpoint.postgres.aio", "psycopg_pool", "asyncpg",
    "voice_runtime.sarvam_stt", "voice_runtime.smart_turn", "voice_runtime.filler_transport",
    "shared.post_call.analyzer", "shared.post_call.nba", "shared.post_call.schema",
    "shared.billing.metering", "shared.orchestration.visit_datetime",
]


def _run(code: str, **env_overrides: str) -> str:
    env = {k: v for k, v in os.environ.items() if k != "VOICE_GIL_SWITCH_INTERVAL_MS"}
    env.update(env_overrides)
    out = subprocess.run(
        [sys.executable, "-c", code], cwd=REPO_ROOT, env=env,
        capture_output=True, text=True, timeout=240,
    )
    assert out.returncode == 0, out.stderr[-2000:]
    return out.stdout.strip().splitlines()[-1]


def test_the_gateway_preload_leaves_nothing_for_the_first_call():
    code = (
        "import sys, json, voice_runtime.gateway as g, voice_runtime.vad_confidence as v, "
        "voice_runtime.smart_turn as s;"
        "g._preload_call_runtime();"
        f"print(json.dumps({{'missing': [m for m in {EXPECTED!r} if m not in sys.modules],"
        "'silero': len(v._session_templates), 'smart_turn': s._SESSION is not None}))"
    )
    result = json.loads(_run(code))
    assert result == {"missing": [], "silero": 1, "smart_turn": True}


def test_every_registered_provider_module_is_attempted_and_a_missing_sdk_is_not_fatal():
    code = (
        "import sys, json, importlib, voice_runtime.gateway as g;"
        "from shared.providers import factory;"
        "factory._REGISTRY[('tts', 'not-installed')] = 'shared.providers.tts.no_such_sdk_module:X';"
        "g._preload_first_call_modules();"
        "mods = sorted({p.split(':')[0] for p in factory._REGISTRY.values()});"
        "loaded = [m for m in mods if m in sys.modules];"
        "print(json.dumps({'loaded': len(loaded), 'total': len(mods),"
        " 'sarvam': 'shared.providers.tts.sarvam' in sys.modules,"
        " 'bogus': 'shared.providers.tts.no_such_sdk_module' in sys.modules}))"
    )
    result = json.loads(_run(code))
    assert result["sarvam"] is True and result["bogus"] is False
    assert result["loaded"] >= result["total"] - 4            # optional SDKs may be absent


def test_the_voice_worker_runs_the_same_preload():
    source = (REPO_ROOT / "voice_runtime" / "app.py").read_text()
    main = source[source.index("def main() -> None:"):]
    assert main.index("_preload_call_runtime()") < main.index("uvicorn.run(")


def test_the_interpreter_lock_changes_hands_every_millisecond():
    assert _run("import sys, voice_runtime; print(sys.getswitchinterval())") == "0.001"


def test_the_switch_interval_can_be_set_and_is_never_raised():
    assert _run("import sys, voice_runtime; print(sys.getswitchinterval())",
                VOICE_GIL_SWITCH_INTERVAL_MS="0.5") == "0.0005"
    # a larger or unusable value leaves the interpreter's own setting alone
    for bad in ("50", "0", "-1", "abc"):
        got = float(_run("import sys, voice_runtime; print(sys.getswitchinterval())",
                         VOICE_GIL_SWITCH_INTERVAL_MS=bad))
        assert got == (0.001 if bad == "abc" else 0.005), (bad, got)
