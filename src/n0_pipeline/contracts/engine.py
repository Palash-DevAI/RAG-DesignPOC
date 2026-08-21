"""FastAPI request/response contracts for the Prompt Engine.

The response is the *hydrated context payload* handed off to the downstream
Router. Every pipeline stage contributes a strongly-typed, observable section so
the Router (and our traces) can reason about exactly what the engine did.
"""

from __future__ import annotations

from enum import Enum

from pydantic import BaseModel, ConfigDict, Field

from n0_pipeline.contracts.clarify import ClarificationAnswer, ClarificationPayload
from n0_pipeline.contracts.message import ChatMessage, FileAttachment


class Intent(str, Enum):
    """Micro-intents the engine routes to dedicated backend pathways."""

    BUILD = "BUILD"          # create a new schema / page / app
    MODIFY = "MODIFY"        # change existing code
    QUESTION = "QUESTION"    # general Q&A / explanation
    DEBUG = "DEBUG"          # diagnose / fix an error
    DEPLOY = "DEPLOY"        # ship / publish
    UNDO = "UNDO"            # revert last change
    CHAT = "CHAT"            # small talk / unclassified conversational
    UNKNOWN = "UNKNOWN"


class ClassifierTier(str, Enum):
    """Which cascade tier produced the intent."""

    HEURISTIC = "heuristic"      # tier 1 — regex / slash commands
    VECTOR = "vector"            # tier 2 — pgvector similarity
    GENERATIVE = "generative"    # tier 3 — gpt-4o-mini fallback


class SafetyVerdict(str, Enum):
    SAFE = "safe"
    BLOCKED = "blocked"


class Variant(str, Enum):
    """Visual design variant selected from the prompt's tone signals (UX Rule 2)."""

    WARM = "warm"
    BOLD = "bold"
    MINIMAL = "minimal"
    PLAYFUL = "playful"
    PROFESSIONAL = "professional"


class BusinessScale(str, Enum):
    SOLO = "solo"          # solo maker / first-time seller — simpler layout
    SMALL = "small"        # small business — standard section set
    GROWING = "growing"    # growing brand — richer layout, more social proof


class DesignSignals(BaseModel):
    """The five signals extracted from a build prompt (UX Rule Set 1).

    Drives variant selection, copy, and section assembly downstream. ``variant``
    is pre-resolved from the tone words here so the Router doesn't have to guess.
    """

    business_type: str = Field(
        description="Detected business category, e.g. 'restaurant', 'ecommerce', "
        "'portfolio'. Use 'unclear' when it cannot be determined."
    )
    sector: str | None = Field(
        default=None,
        description="Canonical sector key from SECTOR_SPECS (crm, portfolio, "
        "landing_page, …). Extracted by the same LLM call that reads tone, so it is "
        "multilingual by construction — this replaces the keyword map the knowledge "
        "layer used to fall back on. Null when the model cannot place the request.",
    )
    variant: Variant = Field(
        default=Variant.MINIMAL, description="Chosen visual variant (defaults minimal)."
    )
    tone_words: list[str] = Field(
        default_factory=list, description="Tone adjectives detected in the prompt."
    )
    audience: str | None = Field(default=None, description="Intended end customer.")
    scale: BusinessScale | None = None
    business_name: str | None = None
    location: str | None = None
    tagline: str | None = Field(default=None, description="Use verbatim in the hero.")
    products: list[str] = Field(default_factory=list)
    accent_color: str | None = Field(
        default=None, description="Specific color the user asked for (overrides variant)."
    )
    needs_clarification: bool = Field(
        default=False,
        description="True when the prompt is too thin to generate well and one "
        "follow-up question should be asked first (UX Rule 1).",
    )
    clarifying_question: str | None = Field(
        default=None,
        description="The single follow-up question, in the user's language, if needed.",
    )


# ── Request ───────────────────────────────────────────────────────────────────
class EngineRequest(BaseModel):
    """Inbound request to the Prompt Engine."""

    model_config = ConfigDict(
        extra="forbid",
        # Clean, valid example so Swagger's "Try it out" pre-fills a working body
        # instead of auto-generating a dummy history entry that fails validation.
        json_schema_extra={
            "examples": [
                {
                    "user_input": "hi",
                    "session_id": "demo-1",
                    "history": [],
                    "files": [],
                },
                {
                    "user_input": "add a logout button to the navbar",
                    "session_id": "demo-1",
                    "history": [
                        {"role": "user", "content": "build me a navbar"},
                        {"role": "assistant", "content": "Done — created Nav.tsx."},
                    ],
                    "files": [
                        {
                            "path": "src/Nav.tsx",
                            "language": "tsx",
                            "content": "export function Nav(){ return <nav/>; }",
                        }
                    ],
                },
            ]
        },
    )

    user_input: str = Field(..., min_length=1, max_length=100_000)
    history: list[ChatMessage] = Field(default_factory=list)
    files: list[FileAttachment] = Field(default_factory=list)
    session_id: str | None = Field(
        default=None,
        description="Client session id; scopes the secure secret vault.",
    )
    target_model: str | None = Field(
        default=None,
        description="Override for the downstream model used in token budgeting.",
    )
    max_context_tokens: int | None = Field(
        default=None,
        gt=0,
        description="Override for the total active context budget.",
    )
    has_existing_app: bool | None = Field(
        default=None,
        description="Whether this session already has a built app. Used to gate "
        "intents: MODIFY/DEPLOY/UNDO require an existing app, so on a fresh build "
        "they are treated as BUILD. Falls back to presence of files when omitted.",
    )


# ── Response sections ───────────────────────────────────────────────────────────
class IngestResult(BaseModel):
    normalized_prompt: str
    prompt_hash: str = Field(..., description="SHA-256 cache key of the normalized prompt.")
    cache_hit: bool = False
    repaired: bool = Field(
        default=False, description="True if ftfy/NFKC altered the raw input."
    )


class MaskedEntity(BaseModel):
    entity_type: str
    placeholder: str
    start: int
    end: int


class GuardrailResult(BaseModel):
    verdict: SafetyVerdict
    injection_score: float = Field(ge=0.0, le=1.0)
    prompt_guard_engine: str = Field(
        description="Engine that produced the injection verdict (model name or 'heuristic')."
    )
    masked_entities: list[MaskedEntity] = Field(default_factory=list)
    vault_id: str | None = Field(
        default=None, description="Handle to re-inject secrets in the sandbox layer."
    )
    moderation_flagged: bool = Field(
        default=False, description="Semantic content moderation tripped (abuse/hate/…)."
    )
    flagged_categories: list[str] = Field(
        default_factory=list,
        description="Moderation categories that fired, e.g. ['harassment'].",
    )
    moderation_engine: str = Field(
        default="none", description="Moderation engine used (model name or 'none')."
    )
    content_concern: str = Field(
        default="none",
        description="Soft content advisory category (none|profanity|inappropriate|"
        "hate_or_harassment|illegal|other). Does NOT block; signals the downstream "
        "model to decline that part politely.",
    )
    content_advisory: str | None = Field(
        default=None,
        description="Human-readable note on the content concern, for the downstream.",
    )
    block_reason: str | None = None


class ClassificationResult(BaseModel):
    intent: Intent
    confidence: float = Field(ge=0.0, le=1.0)
    tier: ClassifierTier
    distance: float | None = Field(
        default=None, description="Cosine distance for vector-tier matches."
    )
    persona_prompt_ref: str | None = None
    language: str | None = Field(
        default=None, description="Language reported by the tier-3 LLM, if it ran."
    )


class EnrichmentResult(BaseModel):
    context_map: str = Field(description="AST symbol map with elided bodies (⋮).")
    system_prompt_ref: str = Field(description="Versioned ref of the system prompt used.")
    system_prompt_source: str = Field(description="'langfuse' or 'local'.")
    files_indexed: int = 0
    symbols_extracted: int = 0


class TokenAccounting(BaseModel):
    system_tokens: int
    context_tokens: int
    history_tokens: int
    user_tokens: int
    total_tokens: int
    budget: int
    within_budget: bool
    messages_trimmed: int = 0


class HydratedPayload(BaseModel):
    """The final artifact handed to the Router."""

    system_prompt: str
    context_map: str
    messages: list[ChatMessage] = Field(
        description="Budget-trimmed conversation incl. the (masked) user turn."
    )
    intent: Intent
    target_model: str


class EngineResponse(BaseModel):
    """Full, observable result of one pipeline run."""

    model_config = ConfigDict(extra="forbid")

    request_id: str
    language: str = Field(
        default="unknown", description="Detected input language (script-based + LLM)."
    )
    cache_hit: bool = Field(default=False, description="Served from the result cache.")
    ingest: IngestResult
    guardrails: GuardrailResult
    classification: ClassificationResult | None = None
    design_signals: DesignSignals | None = Field(
        default=None,
        description="Extracted brief for build intents (variant, business, copy hooks).",
    )
    enrichment: EnrichmentResult | None = None
    tokens: TokenAccounting | None = None
    payload: HydratedPayload | None = None
    latency_ms: float


# ── Router / build (downstream generation) ──────────────────────────────────────
class BuildRequest(EngineRequest):
    """A /build request: an engine request plus a provider choice for the Router."""

    provider: str | None = Field(
        default=None, description="'openai' or 'gemini'. Defaults to config."
    )


class ResumeRequest(BaseModel):
    """Continue a paused clarification thread with the user's answers, then build."""

    model_config = ConfigDict(extra="forbid")

    thread_id: str = Field(description="The thread_id returned in the clarification payload.")
    session_id: str | None = Field(default=None, description="Project/session id.")
    answers: list[ClarificationAnswer] = Field(
        default_factory=list,
        description="Selected answers. Empty list = 'Skip & build' from the original prompt.",
    )
    original_prompt: str | None = Field(
        default=None,
        description="The user's original prompt — a fallback used to build if the paused "
        "graph state can't be recovered.",
    )
    history: list[ChatMessage] = Field(default_factory=list)
    files: list[FileAttachment] = Field(default_factory=list)
    provider: str | None = Field(default=None, description="'openai' or 'gemini'.")
    target_model: str | None = None
    max_context_tokens: int | None = Field(default=None, gt=0)


class RouterResult(BaseModel):
    """What the Router generated from the engine's payload."""

    provider: str
    model: str
    output_kind: str = Field(
        description="'website' | 'answer' | 'error' | 'clarification'"
    )
    html: str | None = Field(default=None, description="Self-contained HTML, if a website.")
    summary: str | None = Field(
        default=None, description="One-line natural description of what was built."
    )
    answer: str | None = Field(default=None, description="Conversational answer, if not code.")
    error: str | None = None
    generation_ms: float = 0.0


class BuildResponse(BaseModel):
    """End-to-end result: the engine's analysis + the Router's generation."""

    model_config = ConfigDict(extra="forbid")

    request_id: str
    intent: Intent
    language: str
    engine: EngineResponse
    router: RouterResult
    clarification: ClarificationPayload | None = Field(
        default=None,
        description="Present when the agent paused to ask the user questions "
        "(router.output_kind == 'clarification').",
    )
    latency_ms: float


# ── Error envelope ──────────────────────────────────────────────────────────────
class ErrorDetail(BaseModel):
    field: str | None = None
    message: str


class ErrorResponse(BaseModel):
    """Unified, machine-parseable error payload."""

    model_config = ConfigDict(extra="forbid")

    error: str = Field(description="Stable error code, e.g. 'validation_error'.")
    message: str
    details: list[ErrorDetail] = Field(default_factory=list)
    request_id: str | None = None
