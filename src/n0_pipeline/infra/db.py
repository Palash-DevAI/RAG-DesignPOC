"""Async SQLAlchemy 2.0 engine, session factory, and pgvector ORM models.

Holds the catalog of labeled intent utterances (tier-2 of the classifier) and
an exact-match prompt cache, both indexed with HNSW for vector-similarity at
scale. ``init_db`` is idempotent: it ensures the ``vector`` extension, creates
tables, and builds the HNSW indexes.
"""

from __future__ import annotations

import logging
from collections.abc import AsyncGenerator
from datetime import datetime

from pgvector.sqlalchemy import Vector
from sqlalchemy import DateTime, Index, String, Text, func, text
from sqlalchemy.ext.asyncio import (
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

from n0_pipeline.config import get_settings

logger = logging.getLogger("prompt_engine.database")

_settings = get_settings()

engine = create_async_engine(
    _settings.database_url,
    echo=_settings.db_echo,
    pool_pre_ping=True,
)

AsyncSessionLocal = async_sessionmaker(
    bind=engine,
    class_=AsyncSession,
    expire_on_commit=False,
    autoflush=False,
)


class Base(DeclarativeBase):
    """Declarative base for all ORM models."""


class LabeledUtterance(Base):
    """A labeled example utterance backing tier-2 (pgvector) intent routing.

    ``persona_prompt`` is the dynamic system prompt dispatched instantly when an
    incoming query matches this utterance within the distance threshold.
    """

    __tablename__ = "labeled_utterances"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    utterance: Mapped[str] = mapped_column(Text, nullable=False)
    intent: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    persona_prompt_ref: Mapped[str | None] = mapped_column(String(128), nullable=True)
    embedding: Mapped[list[float]] = mapped_column(
        Vector(_settings.embedding_dim), nullable=False
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )

    __table_args__ = (
        # HNSW index over cosine distance for microsecond ANN search at scale.
        Index(
            "ix_labeled_utterances_embedding_hnsw",
            "embedding",
            postgresql_using="hnsw",
            postgresql_with={"m": 16, "ef_construction": 64},
            postgresql_ops={"embedding": "vector_cosine_ops"},
        ),
    )


class PromptCache(Base):
    """Exact-match cache keyed by the SHA-256 of the normalized prompt.

    The optional ``embedding`` column (also HNSW-indexed) leaves the door open
    for semantic cache lookups; exact hits are served from ``prompt_hash``.
    """

    __tablename__ = "prompt_cache"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    prompt_hash: Mapped[str] = mapped_column(
        String(64), nullable=False, unique=True, index=True
    )
    intent: Mapped[str | None] = mapped_column(String(64), nullable=True)
    payload: Mapped[str | None] = mapped_column(Text, nullable=True)
    embedding: Mapped[list[float] | None] = mapped_column(
        Vector(_settings.embedding_dim), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )

    __table_args__ = (
        Index(
            "ix_prompt_cache_embedding_hnsw",
            "embedding",
            postgresql_using="hnsw",
            postgresql_with={"m": 16, "ef_construction": 64},
            postgresql_ops={"embedding": "vector_cosine_ops"},
        ),
    )


async def init_db() -> None:
    """Idempotently ensure the pgvector extension, tables, and HNSW indexes."""
    async with engine.begin() as conn:
        await conn.execute(text("CREATE EXTENSION IF NOT EXISTS vector"))
        await conn.run_sync(Base.metadata.create_all)
    logger.info("Database initialized (vector extension + tables + HNSW indexes).")


async def dispose_db() -> None:
    """Dispose the engine connection pool on shutdown."""
    await engine.dispose()


async def get_session() -> AsyncGenerator[AsyncSession, None]:
    """FastAPI dependency yielding a transactional async session."""
    async with AsyncSessionLocal() as session:
        try:
            yield session
            await session.commit()
        except Exception:
            await session.rollback()
            raise
