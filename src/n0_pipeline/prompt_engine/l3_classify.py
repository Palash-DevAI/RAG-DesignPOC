"""Module 3 — Intent Classification & Persona Engine.

Three-tier cascade, fastest first; each tier only runs if the prior one abstains:

  1. Heuristics  (<1 ms)   — precompiled regex over slash commands & verbs.
  2. pgvector    (5-15 ms) — cosine similarity vs labeled utterances; dispatch
                             instantly when distance <= threshold (sim >= 0.85).
  3. gpt-4o-mini (200-500ms)— strict Pydantic/JSON-schema parse for ambiguous,
                             compound, or multi-turn queries.

Each result carries the persona system-prompt reference for the matched intent.
"""

from __future__ import annotations

import hashlib
import json
import logging
import re

from sqlalchemy import text as sql_text
from sqlalchemy.ext.asyncio import AsyncSession

from n0_pipeline.config import get_settings
from n0_pipeline.gateway.model_gateway import embed_text, get_engine_chat
from n0_pipeline.contracts.engine import ClassificationResult, ClassifierTier, Intent
from n0_pipeline.infra.redis import cache

logger = logging.getLogger("prompt_engine.classifier")

# ── Tier 1: slash commands & strong verb heuristics ─────────────────────────────
SLASH_COMMANDS: dict[str, Intent] = {
    "/undo": Intent.UNDO,
    "/revert": Intent.UNDO,
    "/deploy": Intent.DEPLOY,
    "/ship": Intent.DEPLOY,
    "/publish": Intent.DEPLOY,
    "/build": Intent.BUILD,
    "/new": Intent.BUILD,
    "/fix": Intent.DEBUG,
    "/debug": Intent.DEBUG,
    "/ask": Intent.QUESTION,
    "/explain": Intent.QUESTION,
}

VERB_HEURISTICS: list[tuple[re.Pattern[str], Intent]] = [
    (re.compile(r"^\s*(?:create|build|generate|scaffold|make|add a new)\b", re.I), Intent.BUILD),
    (re.compile(r"^\s*(?:change|modify|update|edit|rename|refactor|move)\b", re.I), Intent.MODIFY),
    (re.compile(r"^\s*(?:fix|debug|why (?:is|isn't|does|won't)|error|broken|crash)\b", re.I), Intent.DEBUG),
    (re.compile(r"^\s*(?:deploy|ship|publish|release|go live)\b", re.I), Intent.DEPLOY),
    (re.compile(r"^\s*(?:what|how|why|when|where|who|can you explain|tell me)\b", re.I), Intent.QUESTION),
    (re.compile(r"^\s*(?:undo|revert|roll ?back)\b", re.I), Intent.UNDO),
]

# Noun-phrase BUILD detection: on an app builder, a bare artifact phrase ("website
# for a racing team", "portfolio for a photographer") IS a build request even with
# no leading verb. Guarded so questions ("what is a website?") and problem reports
# ("the site is broken") never match — those fall through to the smarter tiers.
BUILD_NOUN_RE = re.compile(
    r"\b(?:web ?site|web ?page|webapp|web app|landing page|home ?page|site|app|"
    r"application|portfolio|dashboard|storefront|store|shop|blog|page)\b", re.I)
_QUESTIONISH_RE = re.compile(
    r"^\s*(?:what|how|why|when|where|who|which|is|are|can|could|does|do|should|would)\b", re.I)
_PROBLEMISH_RE = re.compile(r"\b(?:error|broken|crash|bug|not working|fails?|issue)\b", re.I)

# Persona system-prompt references resolved later by the enrichment stage.
PERSONA_BY_INTENT: dict[Intent, str] = {
    Intent.BUILD: "persona.build.v1",
    Intent.MODIFY: "persona.modify.v1",
    Intent.DEBUG: "persona.debug.v1",
    Intent.DEPLOY: "persona.deploy.v1",
    Intent.QUESTION: "persona.question.v1",
    Intent.UNDO: "persona.undo.v1",
    Intent.CHAT: "persona.chat.v1",
    Intent.UNKNOWN: "persona.chat.v1",
}

# JSON schema enforced on the tier-3 generative fallback.
# ``reasoning`` is FIRST so the model thinks before it commits (Chain-of-Thought):
# structured outputs are generated in property order, so reasoning-first = true CoT.
_INTENT_JSON_SCHEMA = {
    "name": "intent_classification",
    "strict": True,
    "schema": {
        "type": "object",
        "additionalProperties": False,
        "properties": {
            "reasoning": {
                "type": "string",
                "description": "Think step by step BEFORE deciding: the user's "
                "underlying goal, whether an app already exists (see SESSION STATE), "
                "and the dominant action vs. incidental details.",
            },
            "intent": {
                "type": "string",
                "enum": [i.value for i in Intent],
            },
            "confidence": {"type": "number", "minimum": 0.0, "maximum": 1.0},
            "language": {
                "type": "string",
                "description": "Detected language of the user's message, e.g. 'Hindi', "
                "'Tamil', 'English'. Use 'Hinglish' for romanized Hindi.",
            },
        },
        "required": ["reasoning", "intent", "confidence", "language"],
    },
}


class ClassifierService:
    """Cascading intent classifier with persona dispatch."""

    def __init__(self) -> None:
        self._settings = get_settings()
        self._client, self._chat_model = get_engine_chat()

    @staticmethod
    def _persona(intent: Intent) -> str:
        return PERSONA_BY_INTENT.get(intent, PERSONA_BY_INTENT[Intent.UNKNOWN])

    # ── Tier 1 ──────────────────────────────────────────────────────────────────
    def classify_heuristic(self, text: str) -> ClassificationResult | None:
        stripped = text.strip()
        first_token = stripped.split(maxsplit=1)[0].lower() if stripped else ""
        if first_token in SLASH_COMMANDS:
            intent = SLASH_COMMANDS[first_token]
            return ClassificationResult(
                intent=intent,
                confidence=1.0,
                tier=ClassifierTier.HEURISTIC,
                persona_prompt_ref=self._persona(intent),
            )
        for pattern, intent in VERB_HEURISTICS:
            if pattern.search(stripped):
                return ClassificationResult(
                    intent=intent,
                    confidence=0.9,
                    tier=ClassifierTier.HEURISTIC,
                    persona_prompt_ref=self._persona(intent),
                )
        # Bare artifact phrase ("website for a racing team") → BUILD, unless it
        # reads like a question or a problem report, or the noun is a definite/
        # possessive reference to an EXISTING thing ("my website…", "the site…") —
        # those need the smarter tiers.
        m = BUILD_NOUN_RE.search(stripped)
        if (m and not stripped.endswith("?")
                and not _QUESTIONISH_RE.search(stripped)
                and not _PROBLEMISH_RE.search(stripped)):
            words_before = stripped[: m.start()].strip().lower().split()
            prev = words_before[-1] if words_before else ""
            if prev not in {"the", "my", "our", "this", "that", "your", "his", "her", "their"}:
                return ClassificationResult(
                    intent=Intent.BUILD,
                    confidence=0.75,
                    tier=ClassifierTier.HEURISTIC,
                    persona_prompt_ref=self._persona(Intent.BUILD),
                )
        return None

    # ── Tier 2 ──────────────────────────────────────────────────────────────────
    async def _embed(self, text: str) -> list[float]:
        """Provider-aware embedding (Gemini or OpenAI), cached by content hash."""
        key = hashlib.sha256(
            f"{self._settings.active_embedding_model}:{text}".encode()
        ).hexdigest()
        cached = await cache.get_vector(key)
        if cached is not None:
            return cached
        vector = await embed_text(text)
        await cache.set_vector(key, vector)
        return vector

    async def classify_vector(
        self, text: str, session: AsyncSession
    ) -> ClassificationResult | None:
        """Nearest labeled utterance by cosine distance via the HNSW index."""
        try:
            embedding = await self._embed(text)
        except Exception as exc:  # noqa: BLE001
            logger.warning("Embedding failed; skipping vector tier: %s", exc)
            return None

        # pgvector cosine distance operator is `<=>`. Cast the bound param to vector.
        query = sql_text(
            """
            SELECT intent, persona_prompt_ref,
                   embedding <=> CAST(:embedding AS vector) AS distance
            FROM labeled_utterances
            ORDER BY embedding <=> CAST(:embedding AS vector)
            LIMIT 1
            """
        )
        row = (
            await session.execute(query, {"embedding": str(embedding)})
        ).first()
        if row is None:
            return None

        intent_str, persona_ref, distance = row
        if distance is None or distance > self._settings.intent_distance_threshold:
            return None

        try:
            intent = Intent(intent_str)
        except ValueError:
            intent = Intent.UNKNOWN

        # Map cosine distance [0, threshold] -> confidence [1, 0.85-ish].
        confidence = max(0.0, min(1.0, 1.0 - float(distance) / 2.0))
        return ClassificationResult(
            intent=intent,
            confidence=round(confidence, 4),
            tier=ClassifierTier.VECTOR,
            distance=round(float(distance), 4),
            persona_prompt_ref=persona_ref or self._persona(intent),
        )

    # ── Tier 3 ──────────────────────────────────────────────────────────────────
    async def classify_generative(
        self, text: str, history_summary: str | None = None, app_exists: bool = True
    ) -> ClassificationResult:
        state_note = (
            "\n\nSESSION STATE: an app already exists, so MODIFY/DEBUG/DEPLOY/UNDO are "
            "possible.\n"
            if app_exists
            else "\n\nSESSION STATE: NO app exists yet (this is the first request). You "
            "can only MODIFY/DEPLOY/UNDO an app that already exists — since none does, a "
            "request to create/change/style/launch something is BUILD. Use QUESTION/CHAT "
            "only for pure questions or small talk.\n"
        )
        system = (
            "You are an intent router for an AI app/code builder. Classify the user's "
            "LATEST message into exactly one intent, based on the user's underlying "
            "GOAL — not on surface keywords.\n\n"
            "The message may be in ANY language, including romanized Indian languages "
            "(Hinglish/Tanglish, e.g. 'banao', 'banani hai', 'kar do'). Understand the "
            "meaning regardless of script.\n\n"
            "Intents:\n"
            "- BUILD: create something NEW (app, website, page, schema, component, API). "
            "Verbs like make/create/build/'banao'/'banani hai'/'बनाओ'/'உருவாக்கு'.\n"
            "- MODIFY: change/edit something that ALREADY exists.\n"
            "- DEBUG: diagnose or fix an error/crash/bug.\n"
            "- DEPLOY: ship/publish/release an EXISTING app to production. Only when the "
            "user wants to go live, NOT when they want to create something.\n"
            "- UNDO: revert/roll back the last change.\n"
            "- QUESTION: an informational question (how/why/what).\n"
            "- CHAT: greeting or small talk.\n"
            "- UNKNOWN: genuinely cannot tell.\n\n"
            "Key distinction: 'I want to make/build a website' = BUILD (even though it "
            "mentions a website). 'deploy/publish my site' = DEPLOY.\n\n"
            "Examples:\n"
            "'muze ek website banani hai' -> BUILD (Hinglish: I want to build a website)\n"
            "'mere liye login page banao' -> BUILD\n"
            "'मेरा ऐप डिप्लॉय करो' -> DEPLOY\n"
            "'navbar ka color blue karo' -> MODIFY\n"
            "'login page 500 error de raha hai' -> DEBUG\n"
            "'props aur state me kya antar hai' -> QUESTION\n"
            "'build a website named <anything>' -> BUILD\n\n"
            "Think step by step FIRST in `reasoning` (the user's goal, whether an app "
            "already exists, the dominant action vs. incidental details), THEN choose the "
            "single best intent.\n"
            "Return strict JSON."
            + state_note
        )
        user_content = text if not history_summary else f"{history_summary}\n\nLatest: {text}"
        try:
            resp = await self._client.chat.completions.create(
                model=self._chat_model,
                messages=[
                    {"role": "system", "content": system},
                    {"role": "user", "content": user_content},
                ],
                response_format={"type": "json_schema", "json_schema": _INTENT_JSON_SCHEMA},
                temperature=0.0,
            )
            data = json.loads(resp.choices[0].message.content or "{}")
            if data.get("reasoning"):
                logger.info("Intent CoT: %s", data["reasoning"])
            intent = Intent(data.get("intent", Intent.UNKNOWN.value))
            confidence = float(data.get("confidence", 0.5))
            language = data.get("language") or None
        except Exception as exc:  # noqa: BLE001
            logger.warning("Generative classification failed: %s", exc)
            # Degraded mode (classifier LLM unreachable — e.g. quota exhausted): on an
            # app builder, a substantive non-question message is far more likely a
            # build/change request than "unknown". UNKNOWN here dead-ends the product.
            if (len(text.split()) >= 3 or BUILD_NOUN_RE.search(text)) \
                    and not text.strip().endswith("?"):
                intent = Intent.BUILD if not app_exists else Intent.MODIFY
                confidence, language = 0.3, None
                logger.warning("degraded intent fallback → %s (LLM tier unavailable)", intent)
            else:
                intent, confidence, language = Intent.UNKNOWN, 0.0, None

        return ClassificationResult(
            intent=intent,
            confidence=round(max(0.0, min(1.0, confidence)), 4),
            tier=ClassifierTier.GENERATIVE,
            persona_prompt_ref=self._persona(intent),
            language=language,
        )

    # ── Orchestration ────────────────────────────────────────────────────────────
    async def classify(
        self,
        text: str,
        session: AsyncSession,
        history_summary: str | None = None,
        app_exists: bool = True,
    ) -> ClassificationResult:
        if (result := self.classify_heuristic(text)) is not None:
            return result
        if (result := await self.classify_vector(text, session)) is not None:
            return result
        return await self.classify_generative(text, history_summary, app_exists=app_exists)
