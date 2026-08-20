"""Shared async LLM clients (singletons).

Two clients, one connection pool each:
  * OpenAI  — chat completions (gpt-4o-mini) + the free Moderation API.
  * Gemini  — multilingual embeddings via Google's OpenAI-compatible endpoint.

When no Gemini key is configured, embeddings gracefully fall back to OpenAI.
"""

from __future__ import annotations

import math
import os
from functools import lru_cache

from openai import AsyncOpenAI

from n0_pipeline.config import get_settings


@lru_cache(maxsize=1)
def get_anthropic_client():  # -> AsyncAnthropic | None
    """Native Anthropic client for the codegen agent, or None if no key.

    Imported lazily so the `anthropic` package is only needed when a Claude model
    is actually used (the rest of the engine runs on the OpenAI SDK).
    """
    settings = get_settings()
    if not settings.anthropic_api_key:
        return None
    from anthropic import AsyncAnthropic

    return AsyncAnthropic(
        api_key=settings.anthropic_api_key,
        timeout=settings.generation_timeout_seconds,
    )


@lru_cache(maxsize=1)
def get_anthropic_bedrock_client():  # -> AsyncAnthropicBedrock | None
    """Claude via AWS Bedrock (API-key/bearer auth), or None if no token.

    The SDK reads the bearer token from the AWS_BEARER_TOKEN_BEDROCK env var at
    client construction (there is no constructor param), so export it from
    settings first — pydantic reads .env without populating os.environ.
    """
    settings = get_settings()
    if not settings.aws_bearer_token_bedrock:
        return None
    os.environ.setdefault("AWS_BEARER_TOKEN_BEDROCK", settings.aws_bearer_token_bedrock)
    from anthropic import AsyncAnthropicBedrock

    return AsyncAnthropicBedrock(
        aws_region=settings.aws_region,
        timeout=settings.generation_timeout_seconds,
    )


@lru_cache(maxsize=1)
def get_openai_client() -> AsyncOpenAI:
    """OpenAI client — chat (gpt-4o-mini) and moderation."""
    settings = get_settings()
    return AsyncOpenAI(
        api_key=settings.openai_api_key,
        timeout=settings.openai_timeout_seconds,
    )


@lru_cache(maxsize=1)
def get_embedding_client() -> AsyncOpenAI:
    """Embedding client — Gemini (OpenAI-compatible) if keyed, else OpenAI."""
    settings = get_settings()
    if settings.gemini_api_key:
        return AsyncOpenAI(
            api_key=settings.gemini_api_key,
            base_url=settings.gemini_base_url,
            timeout=settings.openai_timeout_seconds,
        )
    return get_openai_client()


@lru_cache(maxsize=1)
def get_gemini_chat_client() -> AsyncOpenAI | None:
    """Gemini chat client via the OpenAI-compatible endpoint, or None if no key."""
    settings = get_settings()
    if not settings.gemini_api_key:
        return None
    return AsyncOpenAI(
        api_key=settings.gemini_api_key,
        base_url=settings.gemini_base_url,
        timeout=settings.generation_timeout_seconds,
    )


def get_chat_client(provider: str) -> tuple[AsyncOpenAI, str, str]:
    """Resolve a chat client for the Router.

    Returns ``(client, model, resolved_provider)``. Falls back to OpenAI when
    'gemini' is requested but no Gemini key is configured.
    """
    settings = get_settings()
    if provider == "gemini":
        client = get_gemini_chat_client()
        if client is not None:
            return client, settings.gemini_chat_model, "gemini"
    return get_openai_client(), settings.openai_generation_model, "openai"


def get_engine_chat() -> tuple[AsyncOpenAI, str]:
    """(client, model) for the engine's INTERNAL LLM calls — tier-3 intent
    classification, the guardrails injection screen, design-signal extraction, and
    the clarify plan. Provider comes from ``settings.engine_chat_provider`` so the
    whole engine tier can move off a dead key with one env var (all call sites use
    OpenAI-compatible ``chat.completions`` + ``json_schema``, which Gemini's
    endpoint supports)."""
    settings = get_settings()
    if settings.engine_chat_provider == "gemini":
        client, model, _ = get_chat_client("gemini")
        return client, model
    return get_openai_client(), settings.openai_chat_model


def _truncate_normalize(vector: list[float], dim: int) -> list[float]:
    """Fit an embedding to the stored dimensionality.

    Matryoshka (MRL) models such as gemini-embedding-001 stay meaningful when
    truncated, so we slice to ``dim`` and L2-renormalize. Shorter vectors are
    returned unchanged (caller's column must match).
    """
    if len(vector) <= dim:
        return vector
    head = vector[:dim]
    norm = math.sqrt(sum(x * x for x in head)) or 1.0
    return [x / norm for x in head]


async def embed_text(text: str) -> list[float]:
    """Embed one string with the active provider, fit to the stored dimension."""
    settings = get_settings()
    client = get_embedding_client()
    kwargs: dict = {"model": settings.active_embedding_model, "input": text}
    # Both OpenAI text-embedding-3-* and Gemini honor an explicit dimensions hint.
    kwargs["dimensions"] = settings.embedding_dim
    try:
        resp = await client.embeddings.create(**kwargs)
    except TypeError:
        # Older clients without the dimensions kwarg.
        resp = await client.embeddings.create(
            model=settings.active_embedding_model, input=text
        )
    return _truncate_normalize(resp.data[0].embedding, settings.embedding_dim)


async def embed_batch(texts: list[str]) -> list[list[float]]:
    """Embed many strings (used by the seed flow)."""
    settings = get_settings()
    client = get_embedding_client()
    try:
        resp = await client.embeddings.create(
            model=settings.active_embedding_model,
            input=texts,
            dimensions=settings.embedding_dim,
        )
    except TypeError:
        resp = await client.embeddings.create(
            model=settings.active_embedding_model, input=texts
        )
    return [_truncate_normalize(d.embedding, settings.embedding_dim) for d in resp.data]
