"""API v1 — async route handlers for the Prompt Engine.

Endpoints:
  POST /api/v1/engine/process   Run the full hydration pipeline.
  POST /api/v1/engine/seed      Seed labeled utterances for tier-2 routing.
  GET  /api/v1/engine/health    Liveness + dependency capability report.
"""

from __future__ import annotations

import time
import uuid

from fastapi import APIRouter, Depends, status
from pydantic import BaseModel, Field
from sqlalchemy import delete, text as sql_text
from sqlalchemy.ext.asyncio import AsyncSession

from n0_pipeline.prompt_engine.clarify.service import clarification_agent
from n0_pipeline.config import get_settings
from n0_pipeline.infra.db import LabeledUtterance, get_session
from n0_pipeline.exceptions import EngineError
from n0_pipeline.gateway.model_gateway import embed_batch
from n0_pipeline.contracts.engine import (
    BuildRequest,
    BuildResponse,
    EngineRequest,
    EngineResponse,
    Intent,
    ResumeRequest,
    RouterResult,
)
from n0_pipeline.prompt_engine.l3_classify import PERSONA_BY_INTENT
from n0_pipeline.prompt_engine.engine import PromptEnginePipeline
from n0_pipeline.agents.router import RouterService


def _last_user_text(engine: EngineResponse) -> str:
    """The (masked) user message the engine produced — what the agent should analyze."""
    if engine.payload is not None:
        for msg in reversed(engine.payload.messages):
            if msg.role.value == "user" and msg.content:
                return msg.content
    return ""

router = APIRouter(prefix="/api/v1/engine", tags=["engine"])

# Heavy services (model/analyzer init) are constructed once per process.
_pipeline = PromptEnginePipeline()
_router_service = RouterService()


@router.post("/process", response_model=EngineResponse, response_model_exclude_none=True)
async def process(
    request: EngineRequest,
    session: AsyncSession = Depends(get_session),
) -> EngineResponse:
    """Normalize → guard → classify → enrich → trim into a hydrated payload."""
    request_id = str(uuid.uuid4())
    started = time.perf_counter()
    response = await _pipeline.run(
        request=request,
        session=session,
        request_id=request_id,
        started_at=started,
        now=started,  # placeholder; overwritten below with true elapsed
    )
    # Stamp true latency (perf_counter is monotonic; safe to read post-run).
    response.latency_ms = round((time.perf_counter() - started) * 1000.0, 2)
    return response


@router.post("/build", response_model=BuildResponse, response_model_exclude_none=True)
async def build(
    request: BuildRequest,
    session: AsyncSession = Depends(get_session),
) -> BuildResponse:
    """End-to-end: run the engine, then hand the payload to the Router to generate.

    Lets you observe the engine's accuracy by seeing the actual website/answer the
    chosen provider builds from its output. A blocked prompt never reaches the
    Router (the guardrail 422 propagates).
    """
    request_id = str(uuid.uuid4())
    started = time.perf_counter()
    engine = await _pipeline.run(
        request=request, session=session, request_id=request_id,
        started_at=started, now=started,
    )
    engine.latency_ms = round((time.perf_counter() - started) * 1000.0, 2)

    settings = get_settings()
    intent = engine.classification.intent if engine.classification else Intent.UNKNOWN
    clarification = None
    router_result: RouterResult

    if engine.payload is None:
        router_result = RouterResult(
            provider="none", model="none", output_kind="error",
            error="Engine produced no payload.",
        )
    elif (
        settings.enable_clarification
        and clarification_agent.available
        and intent is Intent.BUILD  # first-build only; MODIFY/iteration never asks
    ):
        # Run the clarification agent. If it pauses with questions, return them and
        # DON'T generate yet; the frontend answers via /clarify/resume.
        thread_id = f"clarify:{request.session_id or 'anon'}:{request_id}"
        signals_dump = (
            engine.design_signals.model_dump(mode="json") if engine.design_signals else {}
        )
        clarification = await clarification_agent.start(
            thread_id=thread_id,
            prompt=_last_user_text(engine),
            intent=intent.value,
            design_signals=signals_dump,
        )
        if clarification is not None:
            router_result = RouterResult(
                provider="none", model="none", output_kind="clarification",
            )
        else:
            router_result = await _router_service.generate(
                engine.payload, request.provider
            )
    else:
        router_result = await _router_service.generate(engine.payload, request.provider)

    return BuildResponse(
        request_id=request_id,
        intent=intent,
        language=engine.language,
        engine=engine,
        router=router_result,
        clarification=clarification,
        latency_ms=round((time.perf_counter() - started) * 1000.0, 2),
    )


@router.post(
    "/clarify/resume", response_model=BuildResponse, response_model_exclude_none=True
)
async def clarify_resume(
    request: ResumeRequest,
    session: AsyncSession = Depends(get_session),
) -> BuildResponse:
    """Continue a paused clarification thread with the user's answers, then build.

    Empty ``answers`` = "Skip & build" → builds from the original prompt unchanged.
    """
    request_id = str(uuid.uuid4())
    started = time.perf_counter()

    enriched = await clarification_agent.resume(
        request.thread_id, request.answers, fallback_prompt=request.original_prompt or "",
    )
    if not enriched.strip():
        raise EngineError("Could not recover the prompt to build from.")

    eng_req = EngineRequest(
        user_input=enriched,
        session_id=request.session_id,
        history=request.history,
        files=request.files,
        target_model=request.target_model,
        max_context_tokens=request.max_context_tokens,
    )
    engine = await _pipeline.run(
        request=eng_req, session=session, request_id=request_id,
        started_at=started, now=started,
    )
    engine.latency_ms = round((time.perf_counter() - started) * 1000.0, 2)

    if engine.payload is None:
        router_result = RouterResult(
            provider="none", model="none", output_kind="error",
            error="Engine produced no payload.",
        )
    else:
        router_result = await _router_service.generate(engine.payload, request.provider)
    intent = engine.classification.intent if engine.classification else Intent.UNKNOWN
    return BuildResponse(
        request_id=request_id,
        intent=intent,
        language=engine.language,
        engine=engine,
        router=router_result,
        latency_ms=round((time.perf_counter() - started) * 1000.0, 2),
    )


# ── Seeding tier-2 utterances ─────────────────────────────────────────────────
class SeedItem(BaseModel):
    utterance: str = Field(..., min_length=1)
    intent: Intent
    persona_prompt_ref: str | None = None


class SeedRequest(BaseModel):
    items: list[SeedItem] = Field(..., min_length=1)
    replace: bool = Field(
        default=False, description="If true, clear existing utterances first."
    )


class SeedResponse(BaseModel):
    inserted: int
    total: int


@router.post("/seed", response_model=SeedResponse, status_code=status.HTTP_201_CREATED)
async def seed(
    body: SeedRequest,
    session: AsyncSession = Depends(get_session),
) -> SeedResponse:
    """Embed and persist labeled utterances backing pgvector intent routing.

    Uses the SAME provider/model/dimension as query-time (Gemini if configured,
    else OpenAI), so seeded vectors are comparable to incoming query embeddings.
    """
    if body.replace:
        await session.execute(delete(LabeledUtterance))

    texts = [item.utterance for item in body.items]
    vectors = await embed_batch(texts)

    for item, vector in zip(body.items, vectors):
        session.add(
            LabeledUtterance(
                utterance=item.utterance,
                intent=item.intent.value,
                persona_prompt_ref=item.persona_prompt_ref
                or PERSONA_BY_INTENT.get(item.intent),
                embedding=vector,
            )
        )
    await session.flush()

    total = (
        await session.execute(sql_text("SELECT COUNT(*) FROM labeled_utterances"))
    ).scalar_one()
    return SeedResponse(inserted=len(body.items), total=int(total))


# ── Health / capability report ─────────────────────────────────────────────────
@router.get("/health")
async def health(session: AsyncSession = Depends(get_session)) -> dict:
    from n0_pipeline.config import get_settings
    from n0_pipeline.prompt_engine import l4_context as enr
    from n0_pipeline.infra.redis import cache

    settings = get_settings()
    db_ok = True
    try:
        await session.execute(sql_text("SELECT 1"))
    except Exception:  # noqa: BLE001
        db_ok = False

    return {
        "status": "ok" if db_ok else "degraded",
        "database": db_ok,
        "embedding_provider": settings.embedding_provider,
        "embedding_model": settings.active_embedding_model,
        "cache_backend": cache.backend,
        "capabilities": {
            "prompt_guard_model": _pipeline.guardrails._guard_pipeline is not None,
            "presidio": _pipeline.guardrails._presidio is not None,
            "tree_sitter": enr._TREE_SITTER_AVAILABLE,
            "langfuse": _pipeline.enrichment._langfuse is not None,
            "moderation": settings.enable_moderation,
            "clarification": settings.enable_clarification and clarification_agent.available,
        },
    }
