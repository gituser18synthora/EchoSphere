"""Environment-driven settings. All credentials come from .env — never hardcode."""

import logging
import os
import re
from functools import lru_cache
from urllib.parse import quote_plus

from dotenv import load_dotenv
from pydantic_settings import BaseSettings, SettingsConfigDict

_PROJECT_ROOT = os.path.normpath(os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))

# Secret *references* (env:VAR) resolve against os.environ, so the root .env
# must be loaded into the process environment too — not only into the pydantic
# Settings fields. Real environment variables always win (override=False).
load_dotenv(os.path.join(_PROJECT_ROOT, ".env"), override=False)

logger = logging.getLogger(__name__)

# Env vars whose value already triggered a sanitization warning (warn once).
_SANITIZED_SECRET_WARNED: set[str] = set()


def _sanitize_env_secret(name: str, value: str) -> str:
    """Normalize a secret read from the process environment.

    Loaders disagree on `.env` syntax: python-dotenv strips inline
    ` # comment` text after an unquoted value, but systemd EnvironmentFile
    and plain `export` keep it — the comment then becomes part of the secret
    and the provider rejects it (observed live: Sarvam 403 on every call
    because the key ended in " #paid key"). Secrets here are API keys/tokens
    that never contain whitespace, so anything from the first whitespace-#
    onward is a comment, and surrounding quotes are loader artifacts.
    The value itself is never logged.
    """
    cleaned = value.strip()
    if len(cleaned) >= 2 and cleaned[0] == cleaned[-1] and cleaned[0] in ("'", '"'):
        cleaned = cleaned[1:-1].strip()
    trailing_comment = re.search(r"\s+#", cleaned)
    if trailing_comment:
        cleaned = cleaned[: trailing_comment.start()].rstrip()
    if cleaned != value and name not in _SANITIZED_SECRET_WARNED:
        _SANITIZED_SECRET_WARNED.add(name)
        logger.warning(
            "secret %s contained surrounding whitespace/quotes or an inline "
            "'#' comment (loader kept it in the value); sanitized %d -> %d "
            "chars. Fix the .env/unit file entry.",
            name, len(value), len(cleaned),
        )
    return cleaned


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=os.path.join(_PROJECT_ROOT, ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    app_env: str = "development"
    app_name: str = "EchoSphere"
    api_host: str = "0.0.0.0"
    api_port: int = 9001
    frontend_port: int = 5199
    cors_origins: str = "http://localhost:5199"

    jwt_secret: str = ""
    jwt_algorithm: str = "HS256"
    audit_trusted_proxy_cidrs: str = "127.0.0.1/32,::1/128"
    access_token_expire_minutes: int = 720

    mysql_host: str = "localhost"
    mysql_port: int = 3306
    mysql_database: str = "voice_bot"
    mysql_user: str = ""
    mysql_password: str = ""

    mongodb_uri: str = "mongodb://localhost:27017"
    mongodb_database: str = "voice_bot"

    redis_url: str = "redis://localhost:6379"

    allow_hard_delete: bool = False
    auto_run_migrations: bool = False
    enable_database_seed: bool = True

    # One collector lease coordinates embedded API workers or a dedicated worker.
    monitoring_worker_embedded: bool = True
    monitoring_poll_seconds: float = 30.0
    monitoring_retention_hours: int = 48
    monitoring_failure_threshold: int = 2
    monitoring_ai_llm_warning_ms: float = 1500
    monitoring_ai_llm_critical_ms: float = 3000
    monitoring_ai_stt_warning_ms: float = 1000
    monitoring_ai_stt_critical_ms: float = 2000
    monitoring_ai_tts_warning_ms: float = 800
    monitoring_ai_tts_critical_ms: float = 1600

    superadmin_email: str = "admin@aurexion.com"
    superadmin_name: str = "Platform Admin"
    superadmin_password: str = ""

    # ── PostgreSQL + pgvector (knowledge plane) ──────────────────
    postgres_host: str = "localhost"
    postgres_port: int = 5432
    postgres_database: str = "echosphere_knowledge"
    postgres_user: str = ""
    postgres_password: str = ""
    postgres_pool_size: int = 10
    postgres_max_overflow: int = 20

    pgvector_distance_metric: str = "cosine"
    pgvector_hnsw_m: int = 16
    pgvector_hnsw_ef_construction: int = 64
    pgvector_hnsw_ef_search: int = 100

    # ── Knowledge / RAG ──────────────────────────────────────────
    embedding_provider: str = "openai"
    embedding_api_key_reference: str = "env:OPENAI_API_KEY"
    embedding_model: str = "text-embedding-3-small"
    embedding_dimension: int = 1536
    embedding_batch_size: int = 64

    knowledge_upload_dir: str = "storage/knowledge"
    knowledge_max_file_mb: int = 25
    retrieval_top_k: int = 6
    retrieval_candidate_k: int = 24
    retrieval_rerank_k: int = 12
    retrieval_min_score: float = 0.35
    # Score fusion: "weighted" = normalized weighted-sum of semantic + BM25
    # scores; "rrf" = weighted reciprocal-rank fusion (rank-only, use when the
    # two score distributions cannot be compared reliably).
    retrieval_fusion_method: str = "weighted"
    retrieval_semantic_weight: float = 0.65
    retrieval_bm25_weight: float = 0.35
    # ts_rank_cd is unbounded — saturate to (0,1) via rank/(rank+k) before fusing.
    retrieval_bm25_saturation: float = 1.0
    # A keyword hit counts as relevant on its own once its raw ts_rank_cd
    # clears this floor (protects exact terms/codes/names from the vector gate).
    retrieval_min_keyword_rank: float = 0.02
    # Fused-score bonus when a chunk contains the whole query as a phrase.
    retrieval_phrase_boost: float = 0.1
    # RRF-mode weights (legacy names kept so existing .env files keep working).
    retrieval_hybrid_vector_weight: float = 0.6
    retrieval_hybrid_keyword_weight: float = 0.4
    retrieval_use_reranker: bool = False
    retrieval_ts_config: str = "english"
    enable_ocr_fallback: bool = True
    ocr_min_page_chars: int = 120
    ingestion_worker_poll_seconds: float = 2.0
    ingestion_max_attempts: int = 3
    # Run the ingestion worker inside the API process (dev/single-node default).
    # Disable when running dedicated `python -m backend.workers.ingestion` workers.
    ingestion_worker_embedded: bool = True

    # ── Post-call intelligence (summary / outcome / Next Best Action) ─
    # The processor runs embedded in the voice worker/gateway processes (the
    # rows are durable; SKIP-LOCKED-style claims make multiple pollers safe).
    post_call_worker_embedded: bool = True
    post_call_poll_seconds: float = 3.0
    post_call_max_attempts: int = 3
    # A 'processing' row older than this is presumed orphaned by a process
    # restart and is reclaimed.
    post_call_stale_processing_seconds: float = 600.0
    post_call_llm_timeout_seconds: float = 25.0

    # ── Providers (platform defaults; tenant/bot overrides in DB) ─
    # Defaults must stay inside the governed provider matrix:
    # STT=Sarvam, TTS=Sarvam/ElevenLabs, LLM=OpenAI, Embedding=OpenAI.
    stt_provider: str = "sarvam"
    stt_api_key_reference: str = "env:SARVAM_API_KEY"
    # saaras:v4 since 2026-10-23 (Phase 3): with automatic content key terms it
    # replaced every non-Hindi-script final on two replayed live calls
    # (docs/VOICE_PROVIDERS.md). Bots with an explicit stt_model keep theirs.
    stt_model: str = "saaras:v4"
    # Sarvam realtime STT (voice_runtime.sarvam_realtime_stt): route Sarvam
    # STT over ``/speech-to-text-realtime/ws`` (true partial transcripts,
    # client- or server-side endpointing) instead of the legacy streaming
    # socket. Evaluation flag, OFF by default — see docs/VOICE_PROVIDERS.md.
    sarvam_realtime_stt: bool = False
    # "manual": our VAD + turn policy set the boundaries (speech_start /
    # speech_end); "vad": Sarvam's server VAD proposes them and the user
    # aggregator runs ExternalUserTurnStrategies (no word-confirmed barge-in).
    sarvam_realtime_endpointing: str = "manual"
    # Server cadence for partials: "balanced" (Sarvam's default, first partial
    # ~1.1 s into speech) or "fast" (~0.6 s; same final latency, measured
    # 2026-10-06).
    sarvam_realtime_stream_type: str = "balanced"
    # Smart Turn end-of-turn model (voice_runtime.smart_turn): process-wide
    # kill switch over the tenant ``turn_detection.smart_turn`` mode. False
    # keeps every call on the fixed pause window regardless of tenant config.
    smart_turn_enabled: bool = True
    # Call admission accepts legacy (default) and shadow.
    turn_policy: str = "legacy"
    tts_provider: str = "sarvam"
    tts_api_key_reference: str = "env:SARVAM_API_KEY"
    # bulbul:v3 stays the platform default; bulbul:v4-flash is selectable per
    # bot (persona voices in the catalog, shared.providers.tts.sarvam_voices).
    tts_model: str = "bulbul:v3"
    tts_voice: str = "shubh"
    llm_provider: str = "openai"
    llm_api_key_reference: str = "env:OPENAI_API_KEY"
    llm_model: str = "gpt-4o-mini"
    # Goal Engine decision engine for every bot that does not set its own
    # llm_settings.orchestration_model (shared.bot_config). gpt-6-luna on the
    # fast tier — 2026-10-23 bench, 116 labelled live turns x 2: routing 69 %
    # vs 54 % for the per-bot models it replaces (mostly gpt-4o-mini), harmful
    # mislabels 5 vs 36, latency equal (p50 ~1.3 s); OpenAI's named
    # replacement for gpt-4o-mini / gpt-4.1 / gpt-4.1-mini (shutdown
    # 2027-01-14). Its standard tier is ~2x slower (p50 2.7 s), so the tier
    # is part of the default; it applies to decision calls only, never to
    # replies. Needs the catalog row (migration d3f5b7c9e1a2): without it the
    # bot's conversation model decides, still on this tier.
    orchestration_provider: str = "openai"
    orchestration_model: str = "gpt-6-luna"
    orchestration_service_tier: str = "fast"

    # ── Outbound API connections (SSRF guard) ───────────────────
    # Private/loopback targets are blocked unless explicitly allowed (dev/test).
    api_connect_allow_private: bool = False
    # Comma-separated host allowlist; empty = any public host.
    api_connect_allowed_hosts: str = ""
    api_connect_max_response_kb: int = 64

    # ── MCP server ───────────────────────────────────────────────
    mcp_enabled: bool = True
    mcp_host: str = "0.0.0.0"
    mcp_port: int = 9003

    # ── Voice runtime ────────────────────────────────────────────
    voice_worker_host: str = "0.0.0.0"
    voice_worker_port: int = 9002
    # Public ws://|wss:// base browsers use to reach the worker. Needed when
    # the app is served over HTTPS: a secure page may not open a ws:// socket
    # and the worker port carries no TLS, so the socket has to go through the
    # TLS proxy. Empty = same origin on HTTPS, host:voice_worker_port on HTTP.
    voice_public_ws_base: str = ""
    voice_worker_concurrency: int = 20
    voice_session_timeout: int = 900
    max_call_duration: int = 3600
    default_silence_timeout: int = 12
    # Platform no-response policy (all tenants; see voice_runtime.silence_policy):
    # quiet seconds before the first "can you hear me?" prompt, seconds between
    # retries, total prompts before the call is closed politely, and the extra
    # quiet a caller gets after asking the bot to hold.
    silence_prompt_seconds: float = 15.0
    silence_retry_seconds: float = 15.0
    silence_max_prompts: int = 3
    silence_hold_grace_seconds: float = 45.0
    # Reply recovery bounds (all tenants; see voice_runtime.reply_guard).
    # Consecutive times a reply that has produced no audio may be taken back
    # because the caller was heard again, before it is spoken regardless
    # (0 = no bound), and the longest a recognised utterance waits for voice
    # activity that never stops (0 = wait for ever).
    voice_late_merge_max_rewinds: int = 2
    voice_stuck_speech_dispatch_seconds: float = 6.0
    # A greeting cut before the caller heard any of it is spoken once more
    # in reply to their first words, unless those words carry a request of
    # their own (voice_runtime.brain._opening_never_played).
    voice_unheard_opening_recovery_enabled: bool = True
    # An utterance that stops mid-sentence ("no, but I..."): seconds of extra
    # wait for the rest before it is handled, after which the caller is
    # invited to finish instead of the half being read as a refusal
    # (shared.orchestration.unfinished). 0 disables both.
    voice_unfinished_utterance_wait_seconds: float = 2.0
    # How many times the same question may be asked again when the reply
    # could not be placed, before the call is closed politely (0 = no bound).
    voice_max_question_reasks: int = 3
    # A caller who asks by name for a language the bot does not speak hears
    # which languages it does speak this many times; the next such request
    # closes the call politely (0 = never close on it).
    voice_unsupported_language_max_requests: int = 2
    # Automated speech on the caller's leg (all tenants; see
    # voice_runtime.automated_line): voicemail, call screening and carrier
    # notices end the call with their own disposition; a network hold notice
    # is waited through, for at most this many seconds with no person heard.
    automated_line_detection_enabled: bool = True
    automated_hold_max_seconds: float = 120.0
    # Per-call audio recording (stereo WAV: caller left, bot right). Written by
    # the voice worker, served by /conversations/{id}/recording.
    voice_call_recording_enabled: bool = True
    voice_recordings_dir: str = "storage/recordings"
    # Source audio that tenant voice clones were built from (uploaded files or
    # in-browser recordings). Written by /voice-clones, served back by
    # /voice-clones/{id}/audio/{audio_id}.
    voice_clone_audio_dir: str = "storage/voice_clones"
    # Optional operator-recorded latency-filler clips (human_speech
    # "latency_fillers", see voice_runtime.latency_filler): 16-bit PCM WAV
    # files whose name carries a gender token — filler_male_1.wav,
    # breath_female.wav, filler_neutral.wav. A gender with no file gets the
    # runtime's synthesized breath instead.
    filler_audio_dir: str = "storage/filler_audio"

    # ── WhatsApp (Pinbot / Pinnacle partner API) ─────────────────
    # A platform setting, not a channel field: the channel's API key is sent
    # to this host, so a tenant must not be able to point it elsewhere.
    pinbot_api_base_url: str = "https://partnersv1.pinbot.ai"
    # A WhatsApp chat with no message for this long ends; the next message
    # starts a new conversation.
    whatsapp_chat_idle_seconds: int = 1800
    # Sends a channel's no-reply reminder and closing message when they are
    # due (channel fields noReplyReminderSeconds / noReplyCloseSeconds). Runs
    # inside the API process; the due list is in Redis, so several API
    # processes share it and a restart loses nothing.
    whatsapp_no_reply_worker_embedded: bool = True
    whatsapp_no_reply_poll_seconds: float = 10.0

    # ── Telephony ────────────────────────────────────────────────
    freeswitch_host: str = "127.0.0.1"
    freeswitch_port: int = 9004
    freeswitch_password_reference: str = "env:FREESWITCH_PASSWORD"
    # Which of the two interleaved 16-bit streams in the mod_audio_stream
    # binary feed carries the CALLER's voice. "auto" (default) starts on the
    # first stream (FreeSWITCH's standard read/caller position) and locks or
    # switches based on which stream actually shows voice while the bot is
    # silent; "first"/"second" (aliases "left"/"right") pin it explicitly.
    freeswitch_caller_channel: str = "auto"
    # Upper bound for the adaptive inbound gain applied to the caller stream
    # before VAD/STT. The QA dialer delivers caller speech at ~-32 dBFS
    # (peak ≈ 800), far below the VAD volume threshold; the effective gain is
    # min(this, target/observed_peak) and never clips already-loud speech.
    # (Per-channel raw captures: set ECHOSPHERE_FS_AUDIO_DEBUG_DIR.)
    freeswitch_input_gain: float = 12.0
    # On barge-in, tell mod_audio_stream to stop playing audio it already
    # buffered (JSON {"type": "killAudio"}). Without it, up to ~2 s of
    # already-shipped bot audio keeps playing over the caller. Disable only
    # if the installed module build logs errors on unknown message types.
    freeswitch_send_kill_audio: bool = True
    # Transfer lifecycle monitoring over the FreeSWITCH event socket (per
    # transferred call). If no agent bridge appears within the ring window a
    # `transfer_unconfirmed` event is recorded (the monitor keeps watching —
    # queue hold can take longer); the max window bounds the monitor's
    # lifetime for calls whose hangup event never arrives.
    freeswitch_transfer_ring_seconds: float = 120.0
    # A transfer the switch takes up closes the media socket at once. If it
    # stays open this long with no switch report, withdraw the request. 0 disables the check.
    freeswitch_transfer_take_up_seconds: float = 5.0
    freeswitch_transfer_monitor_max_seconds: float = 7200.0
    # Hangup lifecycle monitoring over the FreeSWITCH event socket (one
    # monitor per FreeSWITCH call, started at call start). Bounds the
    # monitor's lifetime for channels whose hangup events never arrive —
    # generous because it must outlast the longest allowed call.
    freeswitch_hangup_monitor_max_seconds: float = 14400.0
    # Real test calls from the Studio (backend/routers/real_calls.py): the
    # dial string the `bgapi originate` targets — `{number}` is the dialed
    # number, any other `{name}` is an effective channel variable — and the
    # application that receives the answered leg (the project's dialplan
    # bridge script by default). The defaults JSON object pre-fills the
    # dialer's mandatory channel variables (sip_route_uri, domain_name,
    # kamailioHost, …); every value stays editable per test call.
    freeswitch_originate_dial_template: str = "sofia/external/0{number}@{domain_name}"
    freeswitch_originate_application: str = "{cli} XML voicebot_calling"
    freeswitch_originate_defaults: str = ""
    # Longest the backend watches a background originate for its result
    # (ring time is bounded by the dialer's dialTimeout, this by the wait).
    freeswitch_originate_max_wait_seconds: float = 90.0
    telephony_webhook_secret_reference: str = "env:TELEPHONY_WEBHOOK_SECRET"
    # Public base URL (ws:// or wss://) telephony providers use to reach the
    # VOICE WORKER's media WebSocket. Set it whenever the worker is not
    # reachable on the same host:port that served the webhook (separate
    # process/port, or a different public hostname). Empty = derive from the
    # webhook request's own base URL (single-host proxy deployments).
    telephony_public_ws_base: str = ""
    # Caller speaker-consistency prototype (voice_runtime.speaker_consistency):
    # ONNX GE2E encoder + mel filterbank; missing file → evidence disabled.
    speaker_model_path: str = "storage/models/speaker/ge2e_lstm.onnx"
    # The telephony gateway (`python -m voice_runtime.gateway`) is a second
    # voice-worker instance bound to the public dialer port so external
    # dialers reach ONE host:port for both the signed webhook and the media
    # WebSocket. TELEPHONY_PUBLIC_WS_BASE should point at this instance.
    telephony_gateway_host: str = "0.0.0.0"
    telephony_gateway_port: int = 9011

    @property
    def postgres_url(self) -> str:
        user = quote_plus(self.postgres_user)
        password = quote_plus(self.postgres_password)
        return (
            f"postgresql+asyncpg://{user}:{password}"
            f"@{self.postgres_host}:{self.postgres_port}/{self.postgres_database}"
        )

    @property
    def postgres_sync_url(self) -> str:
        """psycopg-free sync URL for Alembic (uses pg8000-style asyncpg run_sync instead)."""
        return self.postgres_url

    def resolve_secret(self, reference: str) -> str:
        """Resolve a `env:VAR_NAME` secret reference. Raw values are never stored in DB rows."""
        if not reference:
            return ""
        if reference.startswith("env:"):
            name = reference[4:]
            return _sanitize_env_secret(name, os.environ.get(name, ""))
        return reference

    @property
    def is_production(self) -> bool:
        return self.app_env == "production"

    @property
    def startup_seed_enabled(self) -> bool:
        """Whether the Platform API seeds the database at startup.

        Never in production: there the database is initialised once,
        explicitly, with ``python -m backend.cli init-production``.
        """
        return self.enable_database_seed and not self.is_production

    @property
    def mysql_url(self) -> str:
        return (
            f"mysql+pymysql://{self.mysql_user}:{self.mysql_password}"
            f"@{self.mysql_host}:{self.mysql_port}/{self.mysql_database}?charset=utf8mb4"
        )

    @property
    def cors_origin_list(self) -> list[str]:
        return [o.strip() for o in self.cors_origins.split(",") if o.strip()]


@lru_cache
def get_settings() -> Settings:
    return Settings()


class ConfigurationError(RuntimeError):
    """Raised at startup when mandatory environment variables are missing."""


def validate_settings(service: str) -> None:
    """Fail fast with a clear error when mandatory settings are missing.

    ``service`` is one of ``"api"``, ``"voice-runtime"`` or
    ``"ingestion-worker"``. Infrastructure settings every process needs
    (MySQL, MongoDB, Redis) are always checked; service-specific ones only
    for the service that uses them. Optional provider API keys never block
    startup unless that provider is actually selected — and even then a
    missing key is only fatal in production (development logs a warning so
    mock-provider setups keep working).
    """
    settings = get_settings()
    missing: list[str] = []
    warnings: list[str] = []

    def require(value: str, name: str, hint: str) -> None:
        if not value:
            missing.append(f"{name} — {hint}")

    # Every service talks to these backing stores.
    require(settings.mysql_user, "MYSQL_USER", "MySQL account for the control-plane database")
    require(settings.mysql_password, "MYSQL_PASSWORD", "password for MYSQL_USER")
    require(settings.mongodb_uri, "MONGODB_URI", "MongoDB connection string (transcripts/events)")
    require(settings.redis_url, "REDIS_URL", "Redis connection string (voice sessions, caches)")

    if service == "api":
        require(settings.jwt_secret, "JWT_SECRET",
                'generate with: python -c "import secrets; print(secrets.token_urlsafe(48))"')
        if settings.startup_seed_enabled:
            require(settings.superadmin_password, "SUPERADMIN_PASSWORD",
                    "initial super-admin password (required while ENABLE_DATABASE_SEED=true "
                    "outside production; production creates the account once with "
                    "`python -m backend.cli init-production`)")

    if service in ("api", "ingestion-worker"):
        # The knowledge plane (pgvector) backs knowledge APIs and ingestion.
        require(settings.postgres_user, "POSTGRES_USER", "PostgreSQL account (knowledge plane)")
        require(settings.postgres_password, "POSTGRES_PASSWORD", "password for POSTGRES_USER")
        if settings.embedding_provider != "mock":
            key = settings.resolve_secret(settings.embedding_api_key_reference)
            if not key:
                warnings.append(
                    f"EMBEDDING_PROVIDER={settings.embedding_provider} but "
                    f"{settings.embedding_api_key_reference!r} resolves empty — "
                    "document ingestion and retrieval will fail"
                )

    if service == "voice-runtime":
        for kind, provider, reference in (
            ("STT", settings.stt_provider, settings.stt_api_key_reference),
            ("TTS", settings.tts_provider, settings.tts_api_key_reference),
            ("LLM", settings.llm_provider, settings.llm_api_key_reference),
        ):
            if provider != "mock" and not settings.resolve_secret(reference):
                warnings.append(
                    f"default {kind} provider '{provider}' has no API key "
                    f"({reference!r} resolves empty) — calls using the platform "
                    "default will fail; per-bot provider overrides still work"
                )

    logger = logging.getLogger(f"{service}.config")
    if missing:
        detail = "\n  - ".join(missing)
        message = (
            f"{service}: missing mandatory environment variables "
            f"(set them in the project root .env):\n  - {detail}"
        )
        raise ConfigurationError(message)
    for warning in warnings:
        if settings.app_env == "production":
            raise ConfigurationError(f"{service}: {warning}")
        logger.warning("%s", warning)
