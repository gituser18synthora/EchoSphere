"""EchoSphere platform API.

Run: env/bin/python -m backend.main

The module entry point reads API_HOST/API_PORT from .env and passes them
explicitly to Uvicorn.
"""

import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from shared.config import get_settings
from shared.errors import install_error_handlers
from backend.core.responses import ok
from shared.db.mongo import Mongo, create_indexes

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(name)s — %(message)s",
)
# Mandatory secret-leakage guardrail at the logging boundary: no handler can
# write a provider credential, whichever library raised.
from shared.logging_utils import install_log_redaction  # noqa: E402

install_log_redaction()
logger = logging.getLogger("backend")


def _run_migrations() -> None:
    import os

    from alembic import command
    from alembic.config import Config

    ini = os.path.join(os.path.dirname(os.path.abspath(__file__)), "alembic.ini")
    command.upgrade(Config(ini), "head")


@asynccontextmanager
async def lifespan(app: FastAPI):
    import asyncio
    import os

    settings = get_settings()
    if settings.auto_run_migrations:
        logger.info("AUTO_RUN_MIGRATIONS=true — applying migrations")
        _run_migrations()
    await Mongo.connect()
    await create_indexes()
    if settings.startup_seed_enabled:
        # Idempotent base seed only (roles, permissions, super admin, catalogs).
        from backend.seeds.base_seed import run_base_seed

        run_base_seed()
    elif settings.enable_database_seed:
        logger.info(
            "ENABLE_DATABASE_SEED is ignored in production — initialise the database "
            "explicitly with `python -m backend.cli init-production`"
        )

    # Knowledge ingestion is a Postgres poll queue — without a running worker
    # every upload stays "queued" forever. Embed the worker here unless a
    # dedicated worker process is used (INGESTION_WORKER_EMBEDDED=false).
    worker_task: asyncio.Task | None = None
    worker_stop: asyncio.Event | None = None
    if settings.ingestion_worker_embedded and not os.environ.get("ECHOSPHERE_TEST_NULLPOOL"):
        from backend.workers.ingestion import run_worker

        worker_stop = asyncio.Event()
        worker_task = asyncio.create_task(run_worker(worker_stop))
        logger.info("Embedded ingestion worker started")
    monitor_task: asyncio.Task | None = None
    monitor_stop: asyncio.Event | None = None
    if settings.monitoring_worker_embedded and not os.environ.get("ECHOSPHERE_TEST_NULLPOOL"):
        from backend.workers.monitoring import run_worker as run_monitor

        monitor_stop = asyncio.Event()
        monitor_task = asyncio.create_task(run_monitor(monitor_stop))
        logger.info("Embedded monitoring collector started")
    no_reply_task: asyncio.Task | None = None
    no_reply_stop: asyncio.Event | None = None
    if settings.whatsapp_no_reply_worker_embedded and not os.environ.get("ECHOSPHERE_TEST_NULLPOOL"):
        from backend.workers.whatsapp_no_reply import run_worker as run_no_reply

        no_reply_stop = asyncio.Event()
        no_reply_task = asyncio.create_task(run_no_reply(no_reply_stop))
        logger.info("Embedded WhatsApp no-reply worker started")
    try:
        yield
    finally:
        for stop in (worker_stop, monitor_stop, no_reply_stop):
            if stop:
                stop.set()
        for task in (worker_task, monitor_task, no_reply_task):
            if task:
                try:
                    await asyncio.wait_for(task, timeout=30)
                except (TimeoutError, asyncio.CancelledError):
                    task.cancel()
                    await asyncio.gather(task, return_exceptions=True)
        await Mongo.disconnect()


def create_app() -> FastAPI:
    from shared.config import validate_settings

    validate_settings("api")
    settings = get_settings()
    app = FastAPI(
        title="EchoSphere Platform API",
        version="1.0.0",
        lifespan=lifespan,
        docs_url="/api/docs",
        openapi_url="/api/openapi.json",
    )
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origin_list,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )
    install_error_handlers(app)

    from backend.routers import (
        analytics,
        apis,
        audit,
        auth,
        billing,
        bot_transfer,
        bots,
        catalog,
        channels,
        compliance,
        conversations,
        customer_context,
        exports,
        integrations,
        intents,
        knowledge,
        knowledge_documents,
        knowledge_review,
        master_data,
        natural_conversation,
        platform,
        prompts,
        pronunciation,
        providers,
        real_calls,
        releases,
        reports,
        runtime_context,
        telephony,
        tenants,
        testing,
        usage,
        users,
        voice_clones,
        voice_sessions,
        workflows,
    )

    prefix = "/api/v1"
    for module in (
        auth, users, tenants, billing, bot_transfer, bots, catalog, knowledge, knowledge_documents,
        knowledge_review, prompts, intents, apis, workflows, channels, testing, releases,
        conversations, customer_context, runtime_context, exports, platform, compliance, integrations,
        audit, analytics, reports,
        voice_sessions, telephony, master_data, providers, usage, voice_clones,
        pronunciation, natural_conversation, real_calls,
    ):
        app.include_router(module.router, prefix=prefix)

    @app.get("/api/health")
    def health():
        return ok({"status": "up", "env": settings.app_env})

    @app.get("/api/health/ready")
    async def readiness():
        """Readiness: checks every backing service the API depends on."""
        from shared.db.health import check_backing_services

        checks = await check_backing_services()
        healthy = all(c.get("ok") for c in checks.values())
        return ok({"ready": healthy, "checks": checks})

    return app


app = create_app()


def main() -> None:
    import uvicorn

    settings = get_settings()
    uvicorn.run(app, host=settings.api_host, port=settings.api_port, log_level="info")


if __name__ == "__main__":
    main()
