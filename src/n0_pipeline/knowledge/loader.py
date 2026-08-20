"""Read the authored knowledge files off disk into validated models.

Data lives in ``knowledge/data/``:

    structures/<sector>.json   one per sector   — WHICH sections exist
    skills/<parent>.md         one per parent   — HOW this family should look
    templates/*.json           one file per template, OR a single array file

Every loader is fail-soft: a malformed file is logged and skipped rather than
taking down the build. The caller decides what to do with an empty result.
"""

from __future__ import annotations

import json
import logging
from pathlib import Path

import yaml

from n0_pipeline.knowledge.schema import SkillPack, Structure, Template

logger = logging.getLogger("prompt_engine.knowledge")

DATA_DIR = Path(__file__).resolve().parent / "data"
_STRUCTURES = DATA_DIR / "structures"
_SKILLS = DATA_DIR / "skills"
_TEMPLATES = DATA_DIR / "templates"


def _split_frontmatter(text: str) -> tuple[dict, str]:
    """Split a ``---`` YAML frontmatter block from the markdown body."""
    if not text.startswith("---"):
        return {}, text
    parts = text.split("---", 2)
    if len(parts) < 3:
        return {}, text
    try:
        meta = yaml.safe_load(parts[1]) or {}
    except yaml.YAMLError as exc:
        logger.warning("bad frontmatter: %s", exc)
        return {}, parts[2].strip()
    return (meta if isinstance(meta, dict) else {}), parts[2].strip()


def load_structures() -> dict[str, Structure]:
    """``{sector: Structure}`` for every readable structures/*.json."""
    out: dict[str, Structure] = {}
    if not _STRUCTURES.is_dir():
        return out
    for path in sorted(_STRUCTURES.glob("*.json")):
        try:
            model = Structure.model_validate_json(path.read_text(encoding="utf-8"))
        except Exception as exc:  # noqa: BLE001 — one bad file must not kill the set
            logger.warning("skipping structure %s: %s", path.name, exc)
            continue
        out[model.sector] = model
    return out


def load_skills() -> dict[str, SkillPack]:
    """``{parent: SkillPack}`` for every readable skills/*.md."""
    out: dict[str, SkillPack] = {}
    if not _SKILLS.is_dir():
        return out
    for path in sorted(_SKILLS.glob("*.md")):
        try:
            meta, body = _split_frontmatter(path.read_text(encoding="utf-8"))
            model = SkillPack(
                parent=str(meta.get("parent") or path.stem),
                archetypes=list(meta.get("archetypes") or []),
                motion_signatures=list(meta.get("motion_signatures") or []),
                # NOTE: an EMPTY list is meaningful, not missing — web_apps declares
                # `scene_treatments: []` so a CRM can never be given scroll cinema.
                scene_treatments=list(meta.get("scene_treatments") or []),
                body=body,
            )
        except Exception as exc:  # noqa: BLE001
            logger.warning("skipping skill %s: %s", path.name, exc)
            continue
        out[model.parent] = model
    return out


def load_templates() -> list[Template]:
    """Every readable template. Accepts one-file-per-template and array files."""
    out: list[Template] = []
    if not _TEMPLATES.is_dir():
        return out
    seen: set[str] = set()
    for path in sorted(_TEMPLATES.glob("*.json")):
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
        except Exception as exc:  # noqa: BLE001
            logger.warning("skipping template file %s: %s", path.name, exc)
            continue
        records = raw if isinstance(raw, list) else [raw]
        for rec in records:
            try:
                model = Template.model_validate(rec)
            except Exception as exc:  # noqa: BLE001
                logger.warning("skipping template in %s: %s", path.name, exc)
                continue
            if model.id in seen:
                logger.warning("duplicate template id %r — keeping the first", model.id)
                continue
            seen.add(model.id)
            out.append(model)
    return out
