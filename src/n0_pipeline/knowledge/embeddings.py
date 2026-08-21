"""Semantic matching for templates, to cover what lexical search cannot.

BM25 needs shared tokens. A brief saying *"understated, lots of white space, let the
work speak"* has none in common with a template tagged `minimal, editorial, quiet`,
even though they mean the same thing. Cosine similarity over embeddings closes that
gap, and the two are blended rather than swapped: exact keyword hits stay valuable.

**Template vectors are cached on disk**, keyed by a hash of the exact text embedded.
The store loads synchronously, so it cannot await an embedding call; and template text
changes rarely, so paying per process would be waste. Only the *query* is embedded at
request time. A stale or missing entry simply drops out and that template falls back to
its BM25 score, which keeps a cache miss cheap instead of fatal.

Warm the cache with:  python -m n0_pipeline.knowledge.seeder --embed
"""

from __future__ import annotations

import hashlib
import json
import logging
import math
from pathlib import Path

from n0_pipeline.knowledge.schema import Template

logger = logging.getLogger("prompt_engine.knowledge")

CACHE_PATH = Path(__file__).resolve().parent / "data" / "template_embeddings.json"


def embedding_text(t: Template) -> str:
    """The text a template is represented by. Tone leads because it carries the
    design intent; the name and best-for add the little context tone alone lacks."""
    return " · ".join(
        part
        for part in (
            " ".join(t.tone_keywords),
            t.vibe,
            t.best_for,
            t.name,
        )
        if part
    )


def _hash(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:16]


def load_cache() -> dict[str, dict]:
    """``{template_id: {"hash": str, "vector": [float, …]}}``. Missing/corrupt → empty."""
    if not CACHE_PATH.exists():
        return {}
    try:
        data = json.loads(CACHE_PATH.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except Exception as exc:  # noqa: BLE001
        logger.warning("template embedding cache unreadable (%s); ignoring", exc)
        return {}


def vectors_for(templates: list[Template]) -> dict[str, list[float]]:
    """Cached vectors whose hash still matches the template's current text.

    A template whose tone words were edited since the cache was written is dropped
    rather than matched against a stale vector.
    """
    cache = load_cache()
    out: dict[str, list[float]] = {}
    stale: list[str] = []
    for t in templates:
        entry = cache.get(t.id)
        if not entry:
            continue
        if entry.get("hash") != _hash(embedding_text(t)):
            stale.append(t.id)
            continue
        vec = entry.get("vector")
        if isinstance(vec, list) and vec:
            out[t.id] = vec
    if stale:
        logger.info("stale template embeddings (re-run --embed): %s", ", ".join(stale))
    return out


async def build_cache(templates: list[Template]) -> int:
    """Embed every template and write the cache. Returns the number written."""
    from n0_pipeline.gateway.model_gateway import embed_batch

    texts = [embedding_text(t) for t in templates]
    vectors = await embed_batch(texts)
    payload = {
        t.id: {"hash": _hash(txt), "vector": vec}
        for t, txt, vec in zip(templates, texts, vectors)
    }
    CACHE_PATH.parent.mkdir(parents=True, exist_ok=True)
    CACHE_PATH.write_text(json.dumps(payload), encoding="utf-8")
    return len(payload)


def cosine(a: list[float], b: list[float]) -> float:
    """Cosine similarity, clamped to [0, 1]. Returns 0.0 on any degenerate input.

    Negative similarity is clamped away: for ranking it means "unrelated", and a
    negative contribution would let a bad semantic match *subtract* from a genuine
    keyword hit, which is not what a blend should do.
    """
    if not a or not b or len(a) != len(b):
        return 0.0
    dot = sum(x * y for x, y in zip(a, b))
    na = math.sqrt(sum(x * x for x in a))
    nb = math.sqrt(sum(y * y for y in b))
    if na == 0.0 or nb == 0.0:
        return 0.0
    return max(0.0, min(1.0, dot / (na * nb)))
