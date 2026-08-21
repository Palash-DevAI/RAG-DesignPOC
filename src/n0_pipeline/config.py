"""Centralized configuration: API keys, database, model parameters.

All settings are sourced from the environment (or a local ``.env`` file) and
validated by Pydantic v2. Optional integrations (Prompt Guard, Langfuse) are
gated behind explicit flags / presence of credentials so the engine boots and
runs end-to-end with nothing but an OpenAI key + Postgres.
"""

from __future__ import annotations

from functools import lru_cache

from pydantic import Field, computed_field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Strongly-typed runtime configuration."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
    )

    # ── OpenAI ────────────────────────────────────────────────────────────────
    openai_api_key: str = Field(..., description="OpenAI API key (required).")
    openai_chat_model: str = Field(
        default="gpt-4o-mini",
        description="Generative fallback model for tier-3 intent classification.",
    )
    model_prices: dict[str, dict[str, float]] = Field(
        default_factory=dict,
        description="Optional USD price per 1M tokens, keyed by model id: "
        '{"global.anthropic.claude-opus-5": {"input": 5.0, "output": 25.0}}. '
        "Used ONLY to annotate build token reports with an estimated cost — empty by "
        "default so no stale/guessed price is ever reported. `cache_read` defaults to "
        "10% of input and `cache_write` to 125% when not given. Set MODEL_PRICES as "
        "JSON in .env with the rates from your provider's current pricing page.",
    )
    engine_chat_provider: str = Field(
        default="openai",
        description="Provider for the engine's INTERNAL LLM calls (tier-3 intent "
        "classifier, guardrails injection screen, design-signal extraction, clarify "
        "plan). 'openai' or 'gemini'. Set ENGINE_CHAT_PROVIDER=gemini when the "
        "OpenAI key is unavailable — all four call sites use OpenAI-compatible "
        "chat.completions with json_schema, which Gemini's endpoint supports.",
    )
    openai_embedding_model: str = Field(
        default="text-embedding-3-small",
        description="OpenAI embedding model (used when Gemini is not configured).",
    )
    embedding_dim: int = Field(
        default=1536,
        ge=1,
        description="Dimensionality stored in pgvector. Embeddings longer than this "
        "are truncated + renormalized (safe for MRL models like Gemini).",
    )
    openai_timeout_seconds: float = Field(default=30.0, gt=0)
    generation_timeout_seconds: float = Field(
        default=360.0,
        gt=0,
        description="Per-request timeout for a code-generation call. Applies to the "
        "Router and to every codegen-agent step, for both providers. Raised from 180s "
        "after a real timeout: a big model (Opus-class) writing up to 16k output tokens "
        "on a large context routinely needs more than three minutes, and the SDK abort "
        "kills the whole run with steps=0. This is a ceiling, not a target — a fast call "
        "still returns fast, so a generous value only changes when we give up.",
    )

    # ── Gemini (multilingual embeddings via OpenAI-compatible endpoint) ──────────
    gemini_api_key: str | None = Field(
        default=None,
        description="If set, tier-2 embeddings use Gemini (multilingual). Else OpenAI.",
    )
    gemini_base_url: str = Field(
        default="https://generativelanguage.googleapis.com/v1beta/openai/",
    )
    gemini_embedding_model: str = Field(default="gemini-embedding-001")
    gemini_chat_model: str = Field(
        default="gemini-3.5-flash",
        description="Gemini chat model the Router uses to generate apps (via the "
        "OpenAI-compat endpoint). Flash = fast, cheap code generation. Override with "
        "GEMINI_CHAT_MODEL if your key exposes a different id (e.g. gemini-2.5-flash).",
    )

    # ── Router / generation (downstream code builder) ───────────────────────────
    # Stronger model here than the Prompt Engine — generation quality is the product.
    # The engine's own tiers (classifier, injection check) stay on gpt-4o-mini.
    openai_generation_model: str = Field(
        default="gpt-4o",
        description="OpenAI model the Router uses to generate apps/answers (stronger).",
    )
    default_build_provider: str = Field(
        default="gemini", description="Default Router provider: 'openai' or 'gemini'."
    )
    router_system_prompt_ref: str = Field(
        default="router.system.v1",
        description="Versioned Router base system prompt (app/prompts/<ref>.md). "
        "Provider-agnostic; layered before the engine's per-request prompt.",
    )
    router_uxrules_ref: str = Field(
        default="router.uxrules.v1",
        description="Versioned design/UX rule set (app/prompts/<ref>.md) layered into "
        "the Router for code builds — variants, copy, sections, spacing, a11y.",
    )
    generation_max_tokens: int = Field(
        default=16000, gt=0,
        description="Max output tokens for generation. Too low truncates the HTML "
        "mid-tag and the preview renders broken.",
    )
    build_temperature: float = Field(
        default=0.7, ge=0.0, le=2.0,
        description="Sampling temperature for code/website generation. Higher than the "
        "engine's 0.0 so the Router produces varied, non-generic layouts (UX Rule 4).",
    )

    # ── Anthropic (codegen agent — native Messages API) ─────────────────────────
    anthropic_api_key: str | None = Field(
        default=None,
        description="Anthropic API key. Required for the codegen agent's Claude "
        "models (the default build/edit tiers). Set ANTHROPIC_API_KEY in .env.",
    )
    aws_bearer_token_bedrock: str | None = Field(
        default=None,
        description="AWS Bedrock API key (bearer token). Enables Claude models via "
        "Bedrock: set CODEGEN_*_MODEL to a Bedrock inference-profile id (e.g. "
        "global.anthropic.claude-sonnet-5) and the codegen agent routes to the "
        "AnthropicBedrock client automatically.",
    )
    aws_region: str = Field(
        default="us-east-1",
        description="AWS region for the Bedrock endpoint. `global.*` inference "
        "profiles are invocable from any commercial-region endpoint.",
    )

    # ── Sandbox (modal-express) + codegen agent ─────────────────────────────────
    # The codegen agent generates a TanStack app by calling the modal-express file/exec
    # API on a provisioned sandbox. Paths live under sandbox_repo_root; the app is an
    # npm-workspace monorepo (@tanstart/web) the agent discovers by reading the tree.
    sandbox_api_base_url: str = Field(
        default="http://localhost:3000/api",
        description="Base URL of the modal-express sandbox service.",
    )
    sandbox_api_key: str | None = Field(
        default=None,
        description="Bearer key for the sandbox API. None ⇒ no auth header (matches a "
        "modal-express with empty API_KEY).",
    )
    sandbox_repo_root: str = Field(
        default="/workspace/repo",
        description="Clone root inside the sandbox; all file paths are anchored here.",
    )
    sandbox_dev_port: int = Field(
        default=3000, gt=0,
        description="Dev-server port the sandbox tunnels (tanstack-starter: vite --port 3000).",
    )
    sandbox_http_timeout: float = Field(default=60.0, gt=0)
    # The codegen client is auto-routed by the model NAME: "claude*" → native
    # Anthropic Messages API (prompt caching + parallel tool-use); "gemini*" →
    # Gemini OpenAI-compatible endpoint; anything else → OpenAI. So switching a
    # tier to gpt-5.4 / gemini-3.5-pro / claude-* "just works" with no code change.
    codegen_build_model: str = Field(
        default="claude-sonnet-4-6",
        description="STRONG model for first BUILD (multi-file agentic codegen). "
        "Default is Claude Sonnet (native Anthropic path). Override CODEGEN_BUILD_MODEL.",
    )
    codegen_edit_model: str = Field(
        default="claude-haiku-4-5-20251001",
        description="Cheaper/faster model for MODIFY/incremental edits (Claude Haiku).",
    )
    codegen_max_tokens: int = Field(
        default=16384, gt=0,
        description="Max OUTPUT tokens per codegen LLM call (Anthropic requires it "
        "explicitly). Scroll-cinema pages (pinned scenes + a three.js stage) make "
        "single-file writes big — 16k keeps a rich index.tsx from truncating.",
    )
    codegen_max_steps: int = Field(
        default=40, ge=1, le=100,
        description="Hard cap on agent tool-call iterations (safety net). Multi-page "
        "builds need headroom: discover workspace + read + write N pages + verify.",
    )
    codegen_run_cmd_allowlist: list[str] = Field(
        default_factory=list,
        description="Command prefixes the agent's run_cmd may execute; EMPTY = no filter "
        "(any command allowed). Set prefixes to restrict. Legacy note: anything else "
        "is refused (the agent self-verifies, it does not run arbitrary commands).",
    )

    # ── Redis cache (optional; in-process TTL fallback if unset) ────────────────
    redis_url: str | None = Field(
        default=None,
        description="redis:// URL. Backs the result/embedding cache AND the secret "
        "vault so they survive across horizontally-scaled instances.",
    )
    cache_ttl_seconds: int = Field(default=3600, gt=0)

    # ── Database (Postgres + pgvector) ─────────────────────────────────────────
    database_url: str = Field(
        default="postgresql+asyncpg://postgres:postgres@localhost:5432/prompt_engine",
        description="Async SQLAlchemy URL (must use the asyncpg driver).",
    )
    db_echo: bool = Field(default=False)

    # ── Clarification agent (LangGraph human-in-the-loop) ───────────────────────
    enable_clarification: bool = Field(
        default=True,
        description="Ask typed follow-up questions on thin BUILD prompts. Fails open: "
        "if LangGraph/checkpointer is unavailable, builds proceed without asking.",
    )
    clarification_model: str = Field(
        default="gpt-4o-mini",
        description="Small model for the agent's question WORDING (plan_questions).",
    )
    clarification_gate_model: str = Field(
        default="gpt-4o",
        description="STRONGER model for the analyze/required-slot judgment — it must "
        "infer implicit details ('product grid' ⇒ multi-product store) so detailed "
        "prompts skip questions. Override with CLARIFICATION_GATE_MODEL.",
    )
    clarification_gate_provider: str = Field(
        default="openai",
        description="Provider for the gate model: 'openai' or 'gemini'.",
    )
    clarification_max_generated: int = Field(
        default=6, ge=1, le=10,
        description="UPPER bound on agent-generated questions; the fixed 'anything "
        "else' open question is always appended. Quality-gated: the agent asks only "
        "questions that pass its rubric (decision-relevant, not already answered, "
        "domain-specific options), so it may ask fewer than this.",
    )

    # ── Knowledge layer (structures + skill packs + templates) ──────────────────
    enable_knowledge_retrieval: bool = Field(
        default=False,
        description="Retrieve a sector structure, a per-parent skill pack and a "
        "template descriptor, and compose them into the build's DESIGN DIRECTION "
        "instead of sampling the random pools. OFF by default: with the flag off "
        "the codegen path is byte-identical to before. Fail-open — if the knowledge "
        "files are missing or malformed, the build falls back to the random pools.",
    )

    enable_knowledge_embeddings: bool = Field(
        default=True,
        description="Blend semantic similarity into template matching, on top of BM25. "
        "Costs ONE embedding call per build and only applies when "
        "enable_knowledge_retrieval is also on, so the outer flag still gates everything. "
        "Fail-open: if the call errors or the on-disk vector cache is missing/stale, "
        "matching silently falls back to BM25 alone. Warm the cache with "
        "`python -m n0_pipeline.knowledge.seeder --embed`.",
    )

    # ── Token budgeting ─────────────────────────────────────────────────────────
    max_context_tokens: int = Field(default=128_000, gt=0)
    response_reserve_tokens: int = Field(default=4_096, ge=0)

    # ── Classifier cascade ──────────────────────────────────────────────────────
    intent_distance_threshold: float = Field(
        default=0.35,
        ge=0.0,
        le=2.0,
        description="Cosine DISTANCE ceiling for tier-2 dispatch (<=0.35 ⇒ sim >=0.85).",
    )

    # ── Prompt Guard (optional / gated HF model) ───────────────────────────────
    enable_prompt_guard: bool = Field(default=False)
    prompt_guard_model: str = Field(default="meta-llama/Llama-Prompt-Guard-2-86M")
    prompt_guard_injection_threshold: float = Field(default=0.5, ge=0.0, le=1.0)

    # ── Multilingual injection check (LLM-based) ────────────────────────────────
    # The regex signatures are English-only; this gpt-4o-mini classifier catches
    # jailbreaks in any language. It runs CONCURRENTLY with moderation, so it adds
    # no extra latency — only a small per-request cost. Disable to save that cost.
    enable_llm_injection_check: bool = Field(default=True)

    # ── Content moderation (abuse/hate/sexual/violence) ─────────────────────────
    # Semantic — uses the OpenAI Moderation API, NOT a banned-word list.
    enable_moderation: bool = Field(default=True)
    moderation_model: str = Field(default="omni-moderation-latest")
    # Categories whose flag triggers a hard block. Empty list ⇒ block on ANY flag.
    moderation_block_categories: list[str] = Field(
        default_factory=lambda: [
            "harassment",
            "harassment/threatening",
            "hate",
            "hate/threatening",
            "sexual",
            "sexual/minors",
            "violence",
            "violence/graphic",
            "self-harm",
            "self-harm/intent",
            "self-harm/instructions",
        ]
    )

    # ── Langfuse (optional) ─────────────────────────────────────────────────────
    langfuse_public_key: str | None = Field(default=None)
    langfuse_secret_key: str | None = Field(default=None)
    langfuse_host: str = Field(default="https://cloud.langfuse.com")

    # ── Secure session vault ────────────────────────────────────────────────────
    vault_ttl_seconds: int = Field(
        default=900,
        gt=0,
        description="Lifetime of masked-secret mappings before eviction.",
    )

    @computed_field  # type: ignore[prop-decorator]
    @property
    def langfuse_enabled(self) -> bool:
        return bool(self.langfuse_public_key and self.langfuse_secret_key)

    @computed_field  # type: ignore[prop-decorator]
    @property
    def embedding_provider(self) -> str:
        """'gemini' when a Gemini key is configured, else 'openai'."""
        return "gemini" if self.gemini_api_key else "openai"

    @computed_field  # type: ignore[prop-decorator]
    @property
    def active_embedding_model(self) -> str:
        return (
            self.gemini_embedding_model
            if self.gemini_api_key
            else self.openai_embedding_model
        )

    @computed_field  # type: ignore[prop-decorator]
    @property
    def checkpoint_dsn(self) -> str:
        """``database_url`` as a plain libpq DSN for psycopg3 (LangGraph checkpointer).

        The SQLAlchemy engine uses the ``+asyncpg`` driver; psycopg3 needs the bare
        ``postgresql://`` scheme, so strip the driver suffix.
        """
        return self.database_url.replace("+asyncpg", "").replace("+psycopg", "")

    @computed_field  # type: ignore[prop-decorator]
    @property
    def usable_context_tokens(self) -> int:
        """Context budget left after reserving room for the model's reply."""
        return max(0, self.max_context_tokens - self.response_reserve_tokens)


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Singleton accessor (cached for the process lifetime)."""
    return Settings()  # type: ignore[call-arg]
