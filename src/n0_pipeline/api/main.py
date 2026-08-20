"""FastAPI application: lifespan wiring + unified exception mapping.

All errors return the ``ErrorResponse`` JSON contract so the downstream Router
can parse failures deterministically.
"""

from __future__ import annotations

import logging
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, Request, status
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from n0_pipeline.api.routes.engine import router as v1_router
from n0_pipeline.config import get_settings
from n0_pipeline.infra.db import dispose_db, init_db
from n0_pipeline.exceptions import EngineError
from n0_pipeline.contracts.engine import ErrorDetail, ErrorResponse

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(name)s :: %(message)s",
)
logger = logging.getLogger("prompt_engine")


@asynccontextmanager
async def lifespan(app: FastAPI):
    settings = get_settings()
    from n0_pipeline.infra.redis import cache  # local import avoids load-order coupling

    logger.info(
        "Starting Prompt Engine | chat=%s | embed=%s (%s) | cache=%s | "
        "moderation=%s | langfuse=%s | prompt_guard=%s",
        settings.openai_chat_model,
        settings.active_embedding_model,
        settings.embedding_provider,
        cache.backend,
        settings.enable_moderation,
        settings.langfuse_enabled,
        settings.enable_prompt_guard,
    )
    try:
        await init_db()
    except Exception as exc:  # noqa: BLE001 - surface but don't crash boot for POC
        logger.error("Database init failed (vector routing degraded): %s", exc)

    # ── Clarification agent: compile the graph with a Postgres checkpointer ───────
    # Fail-open: any problem here just disables clarification; builds still work.
    app.state.clarify_pool = None
    if settings.enable_clarification:
        try:
            from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver
            from psycopg.rows import dict_row
            from psycopg_pool import AsyncConnectionPool

            from n0_pipeline.prompt_engine.clarify.graph import build_graph
            from n0_pipeline.prompt_engine.clarify.service import clarification_agent

            pool = AsyncConnectionPool(
                conninfo=settings.checkpoint_dsn,
                max_size=10,
                open=False,
                kwargs={"autocommit": True, "prepare_threshold": 0, "row_factory": dict_row},
            )
            await pool.open()
            saver = AsyncPostgresSaver(pool)  # type: ignore[arg-type]
            await saver.setup()  # idempotent: creates checkpoint tables
            clarification_agent.set_graph(build_graph(saver))
            app.state.clarify_pool = pool
            logger.info("Clarification agent ready (LangGraph + Postgres checkpointer).")
        except Exception as exc:  # noqa: BLE001
            logger.warning("Clarification agent disabled (%s)", exc)

    yield

    if getattr(app.state, "clarify_pool", None) is not None:
        await app.state.clarify_pool.close()
    await dispose_db()


app = FastAPI(
    title="Prompt Engine",
    version="1.0.0",
    description="Intelligent gateway: normalize, secure, classify, enrich, budget.",
    lifespan=lifespan,
)

# Permissive CORS for the POC test console / any external frontend.
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)

_ROOT = Path(__file__).resolve().parents[3]
_FRONTEND = _ROOT / "frontend" / "index.html"          # legacy single-file console
_WEB_DIST = _ROOT / "web" / "dist"                     # built React app (npm run build)

# (The built React app is served by a catch-all StaticFiles mount registered at the
#  END of this module, after the API routes, so /assets/* AND public files like
#  /input-bg.png are all served same-origin. In dev you run `npm run dev` instead.)


# ── Unified exception handlers ─────────────────────────────────────────────────
@app.exception_handler(RequestValidationError)
async def _validation_handler(
    request: Request, exc: RequestValidationError
) -> JSONResponse:
    details = [
        ErrorDetail(
            field=".".join(str(p) for p in err.get("loc", []) if p != "body"),
            message=err.get("msg", "invalid"),
        )
        for err in exc.errors()
    ]
    payload = ErrorResponse(
        error="validation_error",
        message="Request payload failed validation.",
        details=details,
    )
    return JSONResponse(
        status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
        content=payload.model_dump(),
    )


@app.exception_handler(EngineError)
async def _engine_error_handler(request: Request, exc: EngineError) -> JSONResponse:
    payload = ErrorResponse(error=exc.error_code, message=exc.message)
    return JSONResponse(status_code=exc.status_code, content=payload.model_dump())


@app.exception_handler(Exception)
async def _unhandled_handler(request: Request, exc: Exception) -> JSONResponse:
    logger.exception("Unhandled error: %s", exc)
    payload = ErrorResponse(
        error="internal_error",
        message="An unexpected error occurred.",
    )
    return JSONResponse(
        status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
        content=payload.model_dump(),
    )


app.include_router(v1_router)

from n0_pipeline.api.routes.ws import router as ws_router  # noqa: E402

app.include_router(ws_router)


@app.get("/")
async def root() -> dict:
    return {
        "service": "prompt-engine",
        "version": app.version,
        "docs": "/docs",
        "test_console": "/ui",
    }


@app.get("/ui", include_in_schema=False)
async def ui() -> FileResponse:
    """Serve the frontend same-origin (no CORS needed).

    Prefers the built React app (``web/dist``); falls back to the legacy
    single-file console if the app hasn't been built yet.
    """
    dist_index = _WEB_DIST / "index.html"
    return FileResponse(dist_index if dist_index.exists() else _FRONTEND)


# Catch-all static mount for the built React app. Registered LAST so it never
# shadows the API routes or the explicit "/" and "/ui" handlers above. Serves the
# hashed bundle (/assets/*) AND public files copied to the dist root (e.g.
# /input-bg.png). html=True returns index.html for unknown deep links (SPA routing).
if (_WEB_DIST / "index.html").exists():
    app.mount("/", StaticFiles(directory=_WEB_DIST, html=True), name="spa")
