"""LLM-as-a-judge: score the quality of clarification questions.

Each question is rated 0-1 against a rubric (decision-relevance, specificity,
non-redundancy, domain-fit). Used by run_eval for the "question quality" metric.
Fail-open: any error returns an empty list so the eval still finishes.
"""

from __future__ import annotations

import json
import logging

from n0_pipeline.config import get_settings
from n0_pipeline.gateway.model_gateway import get_openai_client

logger = logging.getLogger("prompt_engine.eval.judge")

_JUDGE_SCHEMA = {
    "name": "question_quality",
    "strict": True,
    "schema": {
        "type": "object",
        "additionalProperties": False,
        "properties": {
            "scores": {
                "type": "array",
                "items": {
                    "type": "object",
                    "additionalProperties": False,
                    "properties": {
                        "question": {"type": "string"},
                        "score": {"type": "number", "minimum": 0.0, "maximum": 1.0},
                        "reason": {"type": "string"},
                    },
                    "required": ["question", "score", "reason"],
                },
            }
        },
        "required": ["scores"],
    },
}

_SYSTEM = (
    "You are a strict reviewer of clarifying questions an AI website/app builder asks a "
    "user. For the given user prompt and the questions, rate EACH question 0.0-1.0 on this "
    "rubric (average the four):\n"
    "1. Decision-relevance: does the answer materially change what gets built?\n"
    "2. Specificity: are the options concrete and tailored to THIS business (not generic)?\n"
    "3. Non-redundancy: is it NOT already answered by the prompt?\n"
    "4. Domain-fit: is it appropriate for this kind of product?\n"
    "1.0 = excellent, on-point. 0.0 = generic/redundant/useless. Return strict JSON."
)


async def judge_questions(prompt: str, questions: list[dict]) -> list[float]:
    """Return a 0-1 quality score per question (excludes the fixed 'anything else')."""
    rated = [
        q for q in questions
        if q.get("type") != "open_text" or "anything else" not in q.get("question", "").lower()
    ]
    if not rated:
        return []
    settings = get_settings()
    listing = "\n".join(
        f"- ({q.get('type')}) {q.get('question')} "
        f"options={[o.get('label') for o in q.get('options', [])]}"
        for q in rated
    )
    try:
        resp = await get_openai_client().chat.completions.create(
            model=settings.clarification_model,
            messages=[
                {"role": "system", "content": _SYSTEM},
                {"role": "user", "content": f"User prompt: {prompt}\n\nQuestions:\n{listing}"},
            ],
            response_format={"type": "json_schema", "json_schema": _JUDGE_SCHEMA},
            temperature=0.0,
        )
        data = json.loads(resp.choices[0].message.content or "{}")
        return [max(0.0, min(1.0, float(s.get("score", 0.0)))) for s in data.get("scores", [])]
    except Exception as exc:  # noqa: BLE001 — fail-open
        logger.warning("Question-quality judge failed: %s", exc)
        return []
