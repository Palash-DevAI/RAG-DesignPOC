"""Service wrapper around the clarification graph.

Holds the compiled LangGraph (injected at startup once the Postgres checkpointer
is ready) and exposes two calls the API uses:

  * ``start``  — run the graph; if it pauses at ``interrupt`` return the questions,
                 otherwise return None (the prompt was clear → build normally).
  * ``resume`` — continue the paused thread with the user's answers and return the
                 enriched prompt to build from.

Everything is fail-open: if the graph isn't available or errors, ``start`` returns
None and ``resume`` returns the original prompt, so a build never breaks.
"""

from __future__ import annotations

import logging
from typing import Any

from n0_pipeline.contracts.clarify import ClarificationAnswer, ClarificationPayload

logger = logging.getLogger("prompt_engine.clarify")


class ClarificationAgentService:
    """Thin async facade over the compiled clarification StateGraph."""

    def __init__(self) -> None:
        self._graph: Any | None = None

    def set_graph(self, graph: Any | None) -> None:
        self._graph = graph

    @property
    def available(self) -> bool:
        return self._graph is not None

    @staticmethod
    def _config(thread_id: str) -> dict[str, Any]:
        return {"configurable": {"thread_id": thread_id}}

    @staticmethod
    def _extract_interrupt(result: Any) -> dict[str, Any] | None:
        """Pull the interrupt payload from an ainvoke result, if the graph paused."""
        if not isinstance(result, dict):
            return None
        interrupts = result.get("__interrupt__")
        if not interrupts:
            return None
        first = interrupts[0]
        value = getattr(first, "value", None)
        if value is None and isinstance(first, (list, tuple)) and first:
            value = first[0]
        return value if isinstance(value, dict) else None

    async def start(
        self,
        thread_id: str,
        prompt: str,
        intent: str,
        design_signals: dict[str, Any],
    ) -> ClarificationPayload | None:
        """Run the graph. Returns questions if it decided to ask, else None."""
        if not self.available:
            return None
        initial = {
            "prompt": prompt,
            "intent": intent,
            "design_signals": design_signals or {},
        }
        try:
            result = await self._graph.ainvoke(initial, self._config(thread_id))  # type: ignore[union-attr]
        except Exception as exc:  # noqa: BLE001 — fail-open: no questions
            logger.warning("Clarify start failed (fail-open): %s", exc)
            return None

        value = self._extract_interrupt(result)
        if not value or not value.get("questions"):
            return None
        try:
            return ClarificationPayload(
                thread_id=thread_id,
                sector=value.get("sector") or "other",
                questions=value["questions"],
            )
        except Exception as exc:  # noqa: BLE001
            logger.warning("Clarify payload build failed (fail-open): %s", exc)
            return None

    async def resume(
        self,
        thread_id: str,
        answers: list[ClarificationAnswer],
        fallback_prompt: str,
    ) -> str:
        """Resume the paused thread with answers; return the enriched prompt.

        Falls back to ``fallback_prompt`` if the graph is unavailable or errors.
        """
        if not self.available:
            return fallback_prompt
        from langgraph.types import Command

        payload = [a.model_dump() for a in answers]
        try:
            result = await self._graph.ainvoke(  # type: ignore[union-attr]
                Command(resume=payload), self._config(thread_id)
            )
        except Exception as exc:  # noqa: BLE001
            logger.warning("Clarify resume failed (fall back to original): %s", exc)
            return fallback_prompt
        enriched = result.get("enriched_prompt") if isinstance(result, dict) else None
        return enriched or fallback_prompt


# Process-wide singleton; the graph is injected by the app lifespan.
clarification_agent = ClarificationAgentService()
