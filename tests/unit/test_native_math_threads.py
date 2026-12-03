"""The voice runtime must not start an OpenBLAS worker pool.

OpenBLAS creates one worker per CPU core at import and the workers busy-wait
after every threaded call; on the 32-core production host that idle spinning
was most of the gateway's CPU under load (2026-12-03). ``voice_runtime``
limits the library to one thread before numpy loads. The limit is read once
at library load, so each case runs in a fresh interpreter.
"""
import os
import subprocess
import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]


def _run(code: str, **env_overrides: str) -> str:
    # OpenBLAS also falls back to these two, so a CI-wide OMP_NUM_THREADS=1
    # would hide the pool in the control case below.
    ignored = {"OPENBLAS_NUM_THREADS", "GOTO_NUM_THREADS", "OMP_NUM_THREADS"}
    env = {k: v for k, v in os.environ.items() if k not in ignored}
    env.update(env_overrides)
    out = subprocess.run(
        [sys.executable, "-c", code], cwd=REPO_ROOT, env=env,
        capture_output=True, text=True, timeout=120,
    )
    assert out.returncode == 0, out.stderr
    return out.stdout.strip()


def test_package_import_limits_openblas_before_numpy_loads():
    out = _run(
        "import sys, os, voice_runtime;"
        "print('numpy' in sys.modules, os.environ.get('OPENBLAS_NUM_THREADS'))"
    )
    # numpy must not be loaded yet, otherwise the setting arrives too late.
    assert out == "False 1"


def test_explicit_environment_value_is_kept():
    out = _run(
        "import os, voice_runtime; print(os.environ['OPENBLAS_NUM_THREADS'])",
        OPENBLAS_NUM_THREADS="3",
    )
    assert out == "3"


@pytest.mark.skipif(not os.path.isdir("/proc/self/task"), reason="needs Linux /proc")
@pytest.mark.skipif((os.cpu_count() or 1) < 2, reason="one core never starts a pool")
def test_no_worker_pool_after_blas_work():
    code = (
        "import os, voice_runtime, numpy as np;"
        "a = np.ones((400, 400)); (a @ a).sum();"  # large enough to be threaded
        "print(len(os.listdir('/proc/self/task')))"
    )
    assert _run(code) == "1"
    # Control: without the limit the same work runs on a pool, so the check
    # above really observes the pool and not an accident of this machine.
    control = code.replace("voice_runtime, ", "")
    assert int(_run(control)) > 1
