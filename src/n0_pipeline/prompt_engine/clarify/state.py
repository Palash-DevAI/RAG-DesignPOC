"""Shared state for the clarification StateGraph."""

from __future__ import annotations

from typing import Any, TypedDict


class ClarifyState(TypedDict, total=False):
    """Flows through analyze → gate → plan_questions → ask → merge.

    ``design_signals`` is the already-extracted brief from the pipeline (so the
    graph reuses it instead of re-calling the LLM). ``answers`` is injected by the
    human-in-the-loop resume (the value returned from ``interrupt``).
    """

    prompt: str                      # original user prompt
    intent: str                      # classified intent (expected BUILD)
    design_signals: dict[str, Any]   # DesignSignals.model_dump() from the pipeline
    category: str                    # top-level category (websites/web_apps/ecommerce/other)
    sector: str                      # detected sector (subcategory) key
    ambiguous_core: bool             # true if we can't even tell WHAT is being built
    required_status: list[dict[str, Any]]  # [{slot, satisfied, evidence}] per required slot
    colour_known: bool               # prompt already specifies a colour/style direction
    missing_slots: list[str]         # high-value info the prompt is missing
    required_missing: list[str]      # REQUIRED must-haves still unanswered (ask only these)
    should_ask: bool                 # gate decision
    questions: list[dict[str, Any]]  # planned ClarificationQuestion dicts
    answers: list[dict[str, Any]]    # ClarificationAnswer dicts (from resume)
    enriched_prompt: str             # original + folded-in answers (graph output)
