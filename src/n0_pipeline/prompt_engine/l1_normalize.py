"""Module 1 — Ingestion & Normalization.

Standardizes raw user text, chat history, and attachments into a clean,
text-only payload:

  1. ``ftfy.fix_text``  — repair mojibake / bad escapes / mixed-mode encodings.
  2. ``unicodedata.normalize("NFKC", …)`` — collapse homoglyphs & smuggled
     characters into canonical form (defeats Unicode-based prompt smuggling).
  3. SHA-256 of the normalized prompt — an exact cache key for downstream caching.
"""

from __future__ import annotations

import hashlib
import unicodedata

import ftfy

from n0_pipeline.contracts.engine import IngestResult
from n0_pipeline.contracts.message import ChatMessage, FileAttachment, Role


def _normalize_text(raw: str) -> str:
    """Repair encoding anomalies, then apply NFKC canonicalization."""
    repaired = ftfy.fix_text(raw)
    return unicodedata.normalize("NFKC", repaired)


class IngestionService:
    """Pure, dependency-light normalization stage (no I/O)."""

    def normalize_message(self, message: ChatMessage) -> ChatMessage:
        """Return a copy of ``message`` with normalized textual content."""
        if message.content is None:
            return message
        return message.model_copy(update={"content": _normalize_text(message.content)})

    def normalize_history(self, history: list[ChatMessage]) -> list[ChatMessage]:
        return [self.normalize_message(m) for m in history]

    def normalize_files(self, files: list[FileAttachment]) -> list[FileAttachment]:
        # File *contents* are normalized for encoding safety, but NOT folded into
        # the cache key — enrichment maps them structurally, not verbatim.
        return [
            f.model_copy(update={"content": _normalize_text(f.content)}) for f in files
        ]

    def build_normalized_prompt(
        self,
        user_input: str,
        history: list[ChatMessage],
    ) -> str:
        """Compose the canonical text used for hashing / cache lookup.

        Includes the most recent conversational context so semantically distinct
        turns with identical user text don't collide on the cache key.
        """
        parts: list[str] = []
        for msg in history:
            if msg.role in (Role.USER, Role.ASSISTANT) and msg.content:
                parts.append(f"{msg.role.value}: {msg.content.strip()}")
        parts.append(f"{Role.USER.value}: {user_input.strip()}")
        return "\n".join(parts)

    def ingest(
        self,
        user_input: str,
        history: list[ChatMessage],
    ) -> tuple[IngestResult, str, list[ChatMessage]]:
        """Run the full ingestion stage.

        Returns ``(result, normalized_user_input, normalized_history)``.
        """
        normalized_user = _normalize_text(user_input)
        normalized_history = self.normalize_history(history)

        canonical = self.build_normalized_prompt(normalized_user, normalized_history)
        prompt_hash = hashlib.sha256(canonical.encode("utf-8")).hexdigest()

        result = IngestResult(
            normalized_prompt=canonical,
            prompt_hash=prompt_hash,
            repaired=(normalized_user != user_input),
        )
        return result, normalized_user, normalized_history
