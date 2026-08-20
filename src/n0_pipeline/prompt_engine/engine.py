"""Prompt Engine orchestrator — wires the five stages into one async pipeline.

    ingest → guardrails → classify → enrich → trim → hydrated payload

Guardrails are evaluated up front; a BLOCKED verdict short-circuits the pipeline
before any vector routing or LLM workflow (defense first). Stages that touch the
network (embeddings, classification) are awaited; pure-CPU stages run inline.
"""

from __future__ import annotations

import asyncio
import logging

from sqlalchemy.ext.asyncio import AsyncSession

from n0_pipeline.exceptions import GuardrailBlockedError
from n0_pipeline.contracts.engine import (
    ClassifierTier,
    DesignSignals,
    EngineRequest,
    EngineResponse,
    HydratedPayload,
    Intent,
    SafetyVerdict,
)
from n0_pipeline.contracts.message import ChatMessage, Role
from n0_pipeline.infra.redis import cache
from n0_pipeline.prompt_engine.l3_classify import PERSONA_BY_INTENT, ClassifierService
from n0_pipeline.prompt_engine.l4_context import EnrichmentService
from n0_pipeline.prompt_engine.l2_guardrails import GuardrailsService
from n0_pipeline.prompt_engine.l1_normalize import IngestionService
from n0_pipeline.prompt_engine.language import detect_language
from n0_pipeline.prompt_engine.signals import SignalExtractionService
from n0_pipeline.prompt_engine.l5_assemble import TrimmerService
from n0_pipeline.infra.vault import vault

# Intents that benefit from a design brief (variant, copy, sections).
_DESIGN_INTENTS = {Intent.BUILD, Intent.MODIFY}

# Intents that only make sense when an app ALREADY exists. On a fresh session
# (no built app yet) they are misclassifications of a creation request → BUILD.
_REQUIRES_EXISTING_APP = {Intent.MODIFY, Intent.DEPLOY, Intent.UNDO}

logger = logging.getLogger("prompt_engine.pipeline")


def _friendly_block_message(guard_result) -> str:  # noqa: ANN001
    """Translate an internal block reason into a calm, user-facing message.

    Never exposes raw category names or internal jargon to the end user.
    """
    if guard_result.moderation_flagged:
        return (
            "I'm not able to help with this message because it seems to include "
            "language that goes against our content guidelines. Could you rephrase "
            "it respectfully and try again?"
        )
    # Otherwise it was an injection / jailbreak block.
    return (
        "I can't process this request because it looks like it may be trying to "
        "change how the assistant is supposed to work. Please rephrase what you'd "
        "like to build or ask, and I'll be happy to help."
    )


class PromptEnginePipeline:
    """Stateless orchestrator holding the (stateful) service singletons."""

    def __init__(self) -> None:
        self.ingest = IngestionService()
        self.guardrails = GuardrailsService()
        self.classifier = ClassifierService()
        self.enrichment = EnrichmentService()
        self.signals = SignalExtractionService()

    @staticmethod
    def _history_summary(history: list[ChatMessage], limit: int = 4) -> str | None:
        recent = [m for m in history if m.content][-limit:]
        if not recent:
            return None
        return "\n".join(f"{m.role.value}: {m.content}" for m in recent)

    async def run(
        self,
        request: EngineRequest,
        session: AsyncSession,
        request_id: str,
        started_at: float,
        now: float,
    ) -> EngineResponse:
        """Execute the full pipeline. ``now``/``started_at`` are injected clocks."""
        # ── Stage 1: Ingestion & normalization ──────────────────────────────────
        ingest_result, normalized_user, normalized_history = self.ingest.ingest(
            request.user_input, request.history
        )
        language = detect_language(normalized_user)

        # ── Result cache (exact-match by normalized-prompt hash) ─────────────────
        cache_key = f"res:{ingest_result.prompt_hash}"
        cached = await cache.get_json(cache_key)
        if cached is not None:
            cached["request_id"] = request_id
            cached["cache_hit"] = True
            cached["latency_ms"] = round((now - started_at) * 1000.0, 2)
            return EngineResponse.model_validate(cached)

        # ── Stage 2: Guardrails — local checks first, then concurrent network ────
        # Injection (regex) + masking are pure-CPU; run them inline. Moderation,
        # vault storage, and the tier-2 embedding are independent network calls,
        # so fire them concurrently to collapse their latency into one round-trip.
        (
            injection_score,
            inj_engine,
            safe_user_text,
            entities,
            mappings,
        ) = self.guardrails.assess_local(normalized_user)

        # Tier-1 heuristic is free + local; if it hits we skip the embedding call.
        heuristic = self.classifier.classify_heuristic(safe_user_text)

        # Start the independent network calls concurrently (they run as soon as
        # the tasks are created); await them right after. The multilingual LLM
        # injection check runs alongside moderation, so it adds no extra latency.
        moderation_task = asyncio.ensure_future(self.guardrails.moderate(normalized_user))
        safety_task = asyncio.ensure_future(
            self.guardrails.safety_screen_llm(normalized_user)
        )
        vault_task = (
            asyncio.ensure_future(vault.store(mappings, request.session_id))
            if mappings
            else None
        )
        vector_task = (
            asyncio.ensure_future(self.classifier.classify_vector(safe_user_text, session))
            if heuristic is None
            else None
        )

        mod_blocked, categories, mod_engine = await moderation_task
        llm_injection, content_concern, content_note = await safety_task
        vault_id = await vault_task if vault_task is not None else None
        vector_result = await vector_task if vector_task is not None else None

        # Combine the English regex score with the multilingual LLM score.
        combined_injection = max(injection_score, llm_injection)
        combined_engine = (
            inj_engine if injection_score >= llm_injection else f"{inj_engine}+llm"
        )
        guard_result = self.guardrails.build_result(
            combined_injection, combined_engine, entities, vault_id,
            mod_blocked, categories, mod_engine,
            content_concern=content_concern, content_note=content_note,
        )

        if guard_result.verdict is SafetyVerdict.BLOCKED:
            # Keep the technical reason in the logs (observability) but return a
            # calm, human message the end user can actually act on.
            logger.warning(
                "Blocked request %s — %s (categories=%s, injection_score=%.2f)",
                request_id,
                guard_result.block_reason,
                guard_result.flagged_categories,
                guard_result.injection_score,
            )
            raise GuardrailBlockedError(_friendly_block_message(guard_result))

        # ── Stage 3: Intent classification (cascade) ─────────────────────────────
        # Heuristic and vector tiers already ran (concurrently above); only the
        # generative fallback may remain.
        # Does an app already exist in this session? Prefer the explicit client
        # signal; fall back to the presence of attached files.
        app_exists = (
            request.has_existing_app
            if request.has_existing_app is not None
            else bool(request.files)
        )

        classification = (
            heuristic
            or vector_result
            or await self.classifier.classify_generative(
                safe_user_text,
                history_summary=self._history_summary(normalized_history),
                app_exists=app_exists,
            )
        )

        # State-aware re-check: when an app ALREADY exists, BUILD vs. MODIFY is the
        # ambiguous call. A cheap tier (tier-1 verb "make…", tier-2 vector) often
        # guesses BUILD for an edit like "make the hero bigger" / "add a contact form".
        # Confirm any cheap-tier BUILD with the state-aware reasoning tier.
        if (
            app_exists
            and classification.intent is Intent.BUILD
            and classification.tier is not ClassifierTier.GENERATIVE
        ):
            logger.info(
                "Re-checking cheap-tier BUILD with state-aware tier-3 for %s.", request_id
            )
            classification = await self.classifier.classify_generative(
                safe_user_text,
                history_summary=self._history_summary(normalized_history),
                app_exists=True,
            )

        if classification.language:
            language = classification.language

        # State-aware guard: MODIFY/DEPLOY/UNDO require an existing app. On a fresh
        # build, a creation request that merely *mentions* a change ("...and make it
        # blue") can match a MODIFY example in tier-2 — coerce it back to BUILD so it
        # gets the full clarify + build flow instead of a silent edit.
        if not app_exists and classification.intent in _REQUIRES_EXISTING_APP:
            logger.info(
                "Coercing %s→BUILD for %s (no existing app yet).",
                classification.intent.value, request_id,
            )
            classification = classification.model_copy(
                update={
                    "intent": Intent.BUILD,
                    "persona_prompt_ref": PERSONA_BY_INTENT[Intent.BUILD],
                }
            )

        # ── Stage 3b: Design-brief extraction (build intents only) ───────────────
        # Pulls the five UX signals (business type, tone→variant, audience, scale,
        # concrete details) so the Router builds a specific, on-brand page.
        design_signals: DesignSignals | None = None
        if classification.intent in _DESIGN_INTENTS:
            design_signals = await self.signals.extract(safe_user_text)

        # ── Stage 4: AST enrichment + versioned system prompt ────────────────────
        normalized_files = self.ingest.normalize_files(request.files)
        enrichment_result, system_prompt = self.enrichment.enrich(
            normalized_files,
            persona_ref=classification.persona_prompt_ref or "persona.chat.v1",
        )
        # Inject the design brief so the Router applies the right variant + details.
        if design_signals is not None:
            system_prompt += "\n\n" + self.signals.to_brief(design_signals)
        # Surface the soft content advisory for THIS request so the downstream
        # model knows exactly what to decline (the standing policy is already in
        # the system prompt; this adds the specifics).
        if guard_result.content_advisory:
            system_prompt += (
                f"\n\n## Note on this request\n{guard_result.content_advisory}"
            )

        # ── Stage 5: Token budgeting + pair-safe trimming ────────────────────────
        target_model = request.target_model or self.classifier._settings.openai_chat_model
        trimmer = TrimmerService(
            model=target_model,
            max_context_tokens=request.max_context_tokens,
        )
        user_message = ChatMessage(role=Role.USER, content=safe_user_text)
        messages, accounting = trimmer.build_and_validate(
            system_prompt=system_prompt,
            context_map=enrichment_result.context_map,
            history=normalized_history,
            user_message=user_message,
        )

        payload = HydratedPayload(
            system_prompt=system_prompt,
            context_map=enrichment_result.context_map,
            messages=messages,
            intent=classification.intent,
            target_model=target_model,
        )

        response = EngineResponse(
            request_id=request_id,
            language=language,
            cache_hit=False,
            ingest=ingest_result,
            guardrails=guard_result,
            classification=classification,
            design_signals=design_signals,
            enrichment=enrichment_result,
            tokens=accounting,
            payload=payload,
            latency_ms=round((now - started_at) * 1000.0, 2),
        )

        # Cache the result for exact-match reuse — but never cache responses that
        # masked secrets (their vault_id would dangle once the vault entry expires).
        if not guard_result.masked_entities:
            await cache.set_json(cache_key, response.model_dump(mode="json"))

        return response
