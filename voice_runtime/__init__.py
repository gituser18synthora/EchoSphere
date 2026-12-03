"""Realtime voice worker — a separate service from the platform API.

Owns everything that happens *during* a call: WebSocket audio transport,
the Pipecat pipeline (VAD → turn taking → STT → brain → TTS), barge-in and
cancellation, telephony media serializers, call recording and FreeSWITCH
call control. It holds no authority over authentication or tenancy — it
only accepts session ids the API has already written to Redis.

Run: env/bin/python -m voice_runtime.app
"""
import os as _os

# OpenBLAS (bundled in numpy and in scipy) starts one worker thread per CPU
# core when it loads, and after every threaded call those workers busy-wait
# for about 0.1 s before they sleep. The only BLAS work on the call path is
# tiny (the 80x201 mel projection before each smart-turn inference), so the
# pool never makes anything faster, and on a 32-core host its idle spinning
# was 78 % of the gateway's CPU under load: about 4 CPU-seconds per
# inference (production load test, 2026-12-03). One thread removes the pool.
#
# The variable is read once, when the library loads, so it has to be set
# before numpy is first imported; that is why it lives in the package init,
# which runs before any voice_runtime module. A value already present in the
# process environment (for example in the systemd unit) is left alone.
# OMP_NUM_THREADS / MKL_NUM_THREADS are deliberately not touched: nothing on
# the call path uses them, and the knowledge reranker may.
_os.environ.setdefault("OPENBLAS_NUM_THREADS", "1")
