"""Assemble the retrieved knowledge into the DESIGN DIRECTION block.

This REPLACES the purely-random ``_design_direction()`` when retrieval succeeds:
the template sets whatever it pins, and the skill pack's pools fill the rest. That
is the "template sets the frame, randomness fills gaps" rule from the spec.

The CRM fix lives here. ``web_apps.md`` declares ``scene_treatments: []``, so for a
CRM there is no pool to sample and **no scene line is emitted at all** — the axis
does not exist for that family rather than being sampled and then contradicted.
"""

from __future__ import annotations

import logging
import random
from typing import Any

from n0_pipeline.config import get_settings
from n0_pipeline.knowledge.schema import SkillPack, Structure, Template
from n0_pipeline.knowledge.store import knowledge_store

logger = logging.getLogger("prompt_engine.knowledge")

# Accent directions stay GLOBAL: a brand hue is agnostic to site type, so a CRM
# and a storefront draw from the same pool (see Q11 in the architecture doc).
_PALETTES = [
    "acid chartreuse on near-black", "terracotta on warm cream", "cobalt on bone white",
    "deep burgundy with champagne gold", "forest green on soft sand",
    "electric violet on charcoal", "tomato red on paper white",
    "teal with amber on off-black", "dusty rose on espresso brown",
    "sunflower yellow on ink navy", "mint on graphite", "copper on midnight blue",
]


def _pick(pinned: str | None, pool: list[str]) -> str | None:
    """Pinned value wins; otherwise sample the pool. An EMPTY pool yields None,
    which is how a family opts out of an axis entirely."""
    if pinned:
        return pinned
    return random.choice(pool) if pool else None


def _order_sections(structure: Structure, template: Template | None) -> list:
    """Template may reorder and drop OPTIONAL sections. It may never drop a
    required one, nor invent a section the structure does not define."""
    by_id = {s.id: s for s in structure.sections}
    if not template or not template.section_order:
        return sorted(structure.sections, key=lambda s: s.priority)

    ordered = [by_id[sid] for sid in template.section_order if sid in by_id]
    kept = {s.id for s in ordered}
    # Re-add any required section the template's order omitted.
    missing = [s for s in structure.sections if s.required and s.id not in kept]
    return ordered + sorted(missing, key=lambda s: s.priority)


def _sections_block(structure: Structure, template: Template | None) -> str:
    lines = [
        f"APP STRUCTURE (sector: {structure.sector}) — build these sections, in this order.",
        "Sections are WHAT the page must contain. How each one looks is yours to invent.",
        "",
    ]
    for i, s in enumerate(_order_sections(structure, template), 1):
        flag = "REQUIRED" if s.required else "optional"
        lines.append(f"{i}. {s.label} [{flag}] — {s.intent}")
        for name, slot in s.content.items():
            fields = ", ".join(slot.fields)
            if slot.max:
                lines.append(f"   · {name}: {slot.min}-{slot.max} items ({fields})")
            elif fields:
                lines.append(f"   · {name}: {fields}")
        if s.avoid:
            lines.append(f"   · avoid: {'; '.join(s.avoid)}")
    return "\n".join(lines)


def _direction_block(skill: SkillPack | None, template: Template | None) -> str:
    pinned = (template.pinned if template else {}) or {}
    archetypes = skill.archetypes if skill else []
    motions = skill.motion_signatures if skill else []
    scenes = skill.scene_treatments if skill else []

    structure_axis = _pick(pinned.get("archetype"), archetypes)
    palette_axis = _pick(pinned.get("palette"), _PALETTES)
    motion_axis = _pick(pinned.get("motion"), motions)
    scene_axis = _pick(pinned.get("scene"), scenes)

    lines = [
        "DESIGN DIRECTION (REQUIRED art direction for THIS build — follow every axis "
        "unless it directly conflicts with the user's explicit request):"
    ]
    if template:
        lines.append(f"- Frame: {template.name} — {template.vibe}.")
        if template.notes:
            lines.append(f"  {template.notes}")
    if structure_axis:
        lines.append(f"- Structure: {structure_axis}.")
    if palette_axis:
        lines.append(
            f"- Palette: {palette_axis} — realize it by overriding --brand/--brand-2 "
            "(and background tint if the ground colour calls for it) in styles.css."
        )
    if motion_axis:
        lines.append(f"- Signature motion: {motion_axis}.")
    if scene_axis:
        lines.append(f"- Scene treatment: {scene_axis}.")
        lines.append(
            "- The scene's object/media must BE the site's subject — never a generic "
            "placeholder shape."
        )
    return "\n".join(lines)


async def _embed_query(text: str) -> list[float] | None:
    """Embed the request for semantic template matching. Fail-open: on any error this
    returns None and matching falls back to BM25 alone."""
    if not get_settings().enable_knowledge_embeddings:
        return None
    # Nothing to compare against: skip the call rather than pay for a vector we would
    # then discard. This is also what keeps the test suite network-free when the
    # on-disk cache is absent.
    if not knowledge_store._vectors:
        return None
    try:
        from n0_pipeline.gateway.model_gateway import embed_text

        return await embed_text(text)
    except Exception as exc:  # noqa: BLE001
        logger.warning("query embedding failed (BM25 only): %s", exc)
        return None


async def compose_direction(
    brief: str,
    design_signals: dict[str, Any] | None = None,
    sector: str | None = None,
) -> tuple[str, dict[str, Any]] | None:
    """Build the knowledge block for this build.

    Returns ``(text, trace)`` or ``None`` when the store is unavailable, in which
    case the caller keeps today's purely-random behaviour.
    """
    store = knowledge_store
    if not store.available:
        return None

    resolved = sector or store.resolve_sector(brief, design_signals)
    structure = store.structure(resolved)
    if structure is None:
        return None

    # NOT structure.parent: for an unauthored sector, structure() falls back to the
    # other.json object, whose OWN .parent field is "other" — reading it here would
    # silently re-introduce the parent-loss bug parent_of() exists to avoid (it falls
    # back to category_of(resolved), the taxonomy's real parent, not other.json's).
    parent = store.parent_of(resolved)
    skill = store.skill(parent)
    signals = design_signals or {}
    variant = signals.get("variant")
    tone_words = signals.get("tone_words") or []
    query_vec = await _embed_query(" ".join(tone_words) + " " + brief)
    template = store.match_template(resolved, brief, variant, tone_words, query_vec)

    parts = [_direction_block(skill, template), "", _sections_block(structure, template)]
    if skill and skill.body:
        parts += ["", f"HOUSE RULES FOR {parent.upper().replace('_', ' ')}", "", skill.body]

    trace = {
        "sector": resolved,
        "parent": parent,
        "structure": structure.sector,
        "skill": parent if skill else None,
        "template": template.id if template else None,
        "variant": variant,
        "semantic": query_vec is not None,
        "scene_pool_size": len(skill.scene_treatments) if skill else 0,
        "sections": [s.id for s in _order_sections(structure, template)],
    }
    return "\n\n" + "\n".join(parts), trace
