"""Telephony gateway — the voice-worker app bound to the public dialer port.

Run alongside the regular worker (``python -m voice_runtime.app``, port 9002):

    env/bin/python -m voice_runtime.gateway    # TELEPHONY_GATEWAY_PORT (9011)

Dialers (Vaani) then reach ONE public host:port for both surfaces:

    POST http://<host>:9011/telephony/webhook/vaani
    ws://<host>:9011/ws/telephony/vaani/{session_id}

Voice sessions are handed off through Redis, so the gateway serves its own
webhook-minted sessions while browser sessions keep using the 9002 worker.
Set TELEPHONY_PUBLIC_WS_BASE to this instance's public base (e.g.
``ws://192.168.60.123:9011``) so the webhook answers with a URL the dialer
can actually reach.
"""

import importlib
import logging

from voice_runtime.app import app  # noqa: F401  (uvicorn factory target)

logger = logging.getLogger(__name__)

# Modules a call imports lazily, the first time a process needs them. An
# import runs on the event loop, so the first call after every restart froze
# all calls of its process while it happened: 2.9 s for the OpenAI SDK, 0.3 s
# for the PostgreSQL checkpointer stack, 0.4 s for the post-call analysis
# modules (stall recorder, 2026-12-03). With eight gateway processes behind
# the balancer that is eight "first calls" per deployment. Loaded here they
# cost start-up time instead, before the process accepts a socket.
_FIRST_CALL_MODULES = (
    # third-party stacks first used inside a call
    "scipy.signal",                      # 1.1 s: the first resampled frame
    "openai.resources.chat.completions",
    "openai.lib.streaming.chat",
    "sarvamai",
    "sarvamai.speech_to_text_streaming",
    "pipecat.services.sarvam.stt",
    "pipecat.audio.turn.smart_turn.local_smart_turn_v3",
    "langgraph.checkpoint.postgres.aio",
    "psycopg.rows",
    "psycopg_pool",
    "asyncpg",
    "websockets.legacy.client",
    # the call pipeline's own lazily imported parts
    "voice_runtime.ambience",
    "voice_runtime.closing",
    "voice_runtime.echo_reference",
    "voice_runtime.filler_transport",
    "voice_runtime.freeswitch",
    "voice_runtime.latency_breakdown",
    "voice_runtime.sarvam_realtime_stt",
    "voice_runtime.sarvam_stt",
    "voice_runtime.smart_turn",
    "voice_runtime.speaker_consistency",
    "voice_runtime.transcript_playout",
    "voice_runtime.transcript_timing",
    "voice_runtime.turn_stop",
    "shared.billing.metering",
    "shared.billing.pricing",
    "shared.compliance.calling_hours",
    "shared.compliance.contact_limits",
    "shared.compliance.policy",
    "shared.compliance.wording",
    "shared.db.schema_features",
    "shared.telephony",
    "shared.orchestration.entity_extractor",
    "shared.orchestration.identifier_confirmation",
    "shared.orchestration.spoken_numbers",
    "shared.orchestration.visit_datetime",
    # post-call analysis starts when the first call ends
    "shared.post_call.processor",
    "shared.post_call.analyzer",
    "shared.post_call.schema",
    "shared.post_call.nba",
    "shared.post_call.recall",
    "shared.post_call.structured",
    "shared.post_call.tenant_flags",
)


def _preload_first_call_modules() -> None:
    """Import what the first call would import; a missing optional SDK is
    skipped (its provider reports that itself when a bot selects it)."""
    from shared.providers.factory import _REGISTRY

    names = list(_FIRST_CALL_MODULES)
    names += sorted({path.split(":", 1)[0] for path in _REGISTRY.values()})
    for name in names:
        try:
            importlib.import_module(name)
        except ImportError as exc:
            logger.info("preload: %s not loaded (%s)", name, exc)
        except Exception:  # noqa: BLE001 — a preload must never stop the service
            logger.warning("preload: %s failed", name, exc_info=True)
    # The two ONNX sessions every call shares (voice activity, end of turn):
    # building one holds the interpreter lock for 0.1-0.2 s.
    try:
        from voice_runtime.vad_confidence import warm_silero_session

        warm_silero_session()
    except Exception:  # noqa: BLE001 — the first call builds it instead
        logger.warning("preload: Silero session not built", exc_info=True)
    try:
        from voice_runtime.smart_turn import shared_session

        shared_session()
    except Exception:  # noqa: BLE001 — the first call builds it instead
        logger.warning("preload: smart-turn session not built", exc_info=True)


def _preload_call_runtime() -> None:
    """Load heavy call-path modules before accepting telephony sockets.

    ``mod_audio_stream`` has a short connection tolerance. Importing Pipecat,
    provider factories and the transport stack lazily on the first call can
    block the event loop for several seconds and make that socket disconnect.
    """
    from pipecat.workers.runner import WorkerRunner  # noqa: F401
    from pipecat.transports.websocket.fastapi import (  # noqa: F401
        FastAPIWebsocketParams,
        FastAPIWebsocketTransport,
    )

    from shared.knowledge.service import get_knowledge_service  # noqa: F401
    from shared.orchestration.workflow_engine import get_workflow_engine  # noqa: F401
    from voice_runtime.pipeline import build_voice_pipeline  # noqa: F401
    from voice_runtime.serializer import RawPCMSerializer  # noqa: F401
    from voice_runtime.telephony import build_media_serializer  # noqa: F401

    _preload_first_call_modules()


def main() -> None:
    import uvicorn

    from shared.config import get_settings

    _preload_call_runtime()
    settings = get_settings()
    uvicorn.run(
        app,
        host=settings.telephony_gateway_host,
        port=settings.telephony_gateway_port,
        log_level="info",
    )


if __name__ == "__main__":
    main()
