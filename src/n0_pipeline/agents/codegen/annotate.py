"""Annotation interpreter — turn a user's marked-up reference image into a precise,
element-referenced change-spec.

The point: the BUILDER (codegen loop) works from the CLEAN image + this spec and never
sees the drawn circles/arrows/notes, so it can't reproduce them. Only this interpreter
looks at the *annotated* image. Fail-open: returns None if it can't produce a spec, and
the caller falls back to a plain text summary (still clean-image-only).
"""

from __future__ import annotations

import logging
from typing import Any

from n0_pipeline.config import get_settings

logger = logging.getLogger("prompt_engine.codegen")

_SYSTEM = (
    "You are a design-change interpreter. The user attached a reference image and drew "
    "MARKUP on it (circles, arrows, boxes, and short text notes) to indicate what they "
    "want changed. Output a short, precise, NUMBERED list of the exact changes, each one "
    "referencing the actual UI ELEMENT/REGION being pointed at (e.g. 'the header sign-up "
    "button', 'the hero heading', 'the pricing card') and the concrete change (colour, "
    "size, copy, spacing, layout, add, or remove).\n"
    "RULES:\n"
    "1. Describe the INTENT only — NEVER mention the circles/arrows/boxes/marks themselves; "
    "they are pointers, not design.\n"
    "2. Attribute each note to the nearest real element (e.g. a 'make this red' note next to "
    "a button → change THAT button's colour to red).\n"
    "3. Be specific and unambiguous; if unsure which element, describe it by position.\n"
    "4. End with 'Leave everything else unchanged.'\n"
    "Output plain text only, no preamble."
)


async def interpret_annotations(
    client: Any, model: str, provider: str,
    attachments: list[dict[str, Any]] | None, user_prompt: str,
) -> str | None:
    """Vision call over the ANNOTATED image(s) → a plain-English change-spec, or None."""
    marked = [a for a in (attachments or []) if a.get("annotations") or a.get("annotated_url")]
    if not marked:
        return None

    # Imported lazily to avoid an import cycle (service imports this module).
    from n0_pipeline.agents.codegen.service import (
        _annotation_summary, _anthropic_image_blocks, _openai_image_parts,
    )

    settings = get_settings()
    text = (
        f"The user's request: {user_prompt.strip()}\n"
        f"{_annotation_summary(marked)}\n\n"
        "Now output the precise change list."
    )
    try:
        if provider == "anthropic":
            blocks = _anthropic_image_blocks(marked, key="annotated_url")
            resp = await client.with_options(
                timeout=settings.generation_timeout_seconds
            ).messages.create(
                model=model, max_tokens=2048,
                system=[{"type": "text", "text": _SYSTEM}],
                messages=[{"role": "user", "content": [*blocks, {"type": "text", "text": text}]}],
                # no temperature: newer Claude models reject the param (deprecated),
                # and this helper is fail-open — a 400 here would silently degrade.
            )
            spec = "".join(
                getattr(b, "text", "") for b in resp.content if getattr(b, "type", None) == "text"
            )
        else:
            parts = _openai_image_parts(marked, key="annotated_url")
            resp = await client.with_options(
                timeout=settings.generation_timeout_seconds
            ).chat.completions.create(
                model=model,
                messages=[
                    {"role": "system", "content": _SYSTEM},
                    {"role": "user", "content": [{"type": "text", "text": text}, *parts]},
                ],
                max_tokens=2048,
            )
            spec = resp.choices[0].message.content or ""
        spec = spec.strip()
        return spec or None
    except Exception as exc:  # noqa: BLE001 — fail-open; caller falls back to text summary
        logger.warning("annotation interpreter failed (fail-open): %s", exc)
        return None
