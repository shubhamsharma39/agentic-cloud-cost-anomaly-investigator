"""Application entry point: `uvicorn backend.main:app`."""

import asyncio
import contextlib
import logging
from collections.abc import AsyncIterator
from time import perf_counter
from urllib.parse import urlsplit

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

from backend.api.auth import router as auth_router
from backend.api.routes import router
from backend.auth.oidc import IdentityProvider
from backend.config import Settings, get_settings
from backend.safety.policy import RecoveryPolicy
from backend.services.coordination import Busy, create_coordinator
from backend.services.database import create_engine, create_tables
from backend.services.kafka_consumer import consume_forever
from backend.services.llm import create_reasoner
from backend.services.operations import Operations
from backend.services.repository import Repository
from backend.services.telemetry import HTTP_LATENCY, HTTP_REQUESTS, configure_tracing

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
logger = logging.getLogger(__name__)


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or get_settings()

    @contextlib.asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        tracing = configure_tracing(settings)
        engine = create_engine(settings.database_url)
        await create_tables(engine)
        coordinator = create_coordinator(settings.redis_url)
        reasoner = create_reasoner(settings)
        operations = Operations(
            repository=Repository(engine),
            coordinator=coordinator,
            policy=RecoveryPolicy.load(settings.policy_path),
            reasoner=reasoner,
            engine=settings.workflow_engine,
        )
        app.state.operations = operations
        app.state.settings = settings
        app.state.identity_provider = provider = IdentityProvider(settings) if settings.oidc_issuer else None
        if settings.demo_accounts:
            logger.warning("Test accounts are on: anyone on this machine can sign in with any role")
        elif provider is None:
            logger.warning("Nobody can sign in. Set OIDC_ISSUER, or DEMO_ACCOUNTS=true for a local demo")
        logger.info("Investigating with %s", settings.workflow_engine)
        logger.info("Reasoning with %s", settings.gemini_model if reasoner else "rules (no GEMINI_API_KEY)")

        if settings.auto_seed and await operations.repository.count_events() == 0:
            await operations.load_synthetic_dataset(settings.synthetic_seed, actor="system")
        else:
            await operations.rebuild()  # Deadlines may have passed since the last run.

        consumer = asyncio.create_task(consume_forever(settings, operations)) if settings.kafka_bootstrap_servers else None
        try:
            yield
        finally:
            await operations.live.stop()
            if consumer:
                consumer.cancel()
                with contextlib.suppress(asyncio.CancelledError):
                    await consumer
            if reasoner:
                await reasoner.close()
            if provider:
                await provider.close()
            await coordinator.close()
            await engine.dispose()
            if tracing:
                tracing.shutdown()

    app = FastAPI(
        title="Agentic Cloud Cost Anomaly Investigator",
        description="Investigates synthetic payment failures. It never executes payments, refunds or ledger entries.",
        version="0.2.0",
        lifespan=lifespan,
    )
    app.include_router(auth_router)
    app.include_router(router)

    @app.exception_handler(Busy)
    async def busy(_: Request, __: Busy) -> JSONResponse:
        return JSONResponse({"detail": "Another request is already working on this. Try again shortly."}, 409)

    @app.middleware("http")
    async def refuse_other_sites(request: Request, call_next):
        """A page on another site must not be able to act with this person's session."""
        origin = request.headers.get("origin")
        if origin and request.method not in ("GET", "HEAD", "OPTIONS") and urlsplit(origin).netloc != request.headers.get("host"):
            return JSONResponse({"detail": "Cross-site requests are not allowed."}, 403)
        return await call_next(request)

    @app.middleware("http")
    async def record_metrics(request: Request, call_next):
        started = perf_counter()
        response = await call_next(request)
        # The route template, not the raw path, so IDs do not create endless label values.
        route = getattr(request.scope.get("route"), "path", "unmatched")
        HTTP_REQUESTS.labels(request.method, route, response.status_code).inc()
        HTTP_LATENCY.labels(request.method, route).observe(perf_counter() - started)
        return response

    return app


app = create_app()
