"""Retrieval over the seeded knowledge index.

Three mechanisms only, in this order:

1. **Category hard-filter** — the template must claim this sector (or ``any``).
2. **FTS5** over tone_keywords / vibe / best_for, using the user's own words.
3. **Variant boost** — a tone match on DesignSignals.variant outranks a plain hit.

Ties break on ``priority``, then randomly among equals so a vague prompt does not
return the same template on every build.

No embeddings: the signal we retrieve on (category, variant, tone) is already
structured metadata, so vector search would be a worse WHERE clause.
"""

from __future__ import annotations

import json
import logging
import random
import re
import sqlite3
from typing import Any

from n0_pipeline.knowledge.loader import load_skills, load_structures, load_templates
# sectors.py is a leaf module (no n0_pipeline imports), so this cannot cycle.
from n0_pipeline.prompt_engine.clarify.sectors import SECTOR_SPECS
from n0_pipeline.knowledge.schema import SkillPack, Structure, Template
from n0_pipeline.knowledge.embeddings import cosine, vectors_for
from n0_pipeline.knowledge.seeder import seed

logger = logging.getLogger("prompt_engine.knowledge")

# How much a tone-variant match is worth, in BM25 units. Observed BM25 relevance on this
# corpus spans roughly 0.5 (one weak keyword) to 9 (a brief echoing most of a template's
# tone words). 3.0 lets a variant match beat a weak text hit without letting it override a
# strong one, which is the intent: variant is a tie-breaker, not the primary signal.
_VARIANT_BOOST = 3.0

# Weight on semantic similarity when blending with BM25. Sized so a strong pure-semantic
# match (cosine ~0.85 → ~5) can rescue a template that shares no keywords, while a strong
# lexical match (BM25 ~8.7) still outranks it. Cosine is mean-centred across the candidate
# set before weighting — see _semantic_scores.
_COSINE_WEIGHT = 6.0

# Keyword → sector. Deliberately small and high-precision: this is the FAST-PATH
# fallback for when the clarifier was skipped and no sector was computed upstream.
_SECTOR_KEYWORDS: dict[str, tuple[str, ...]] = {
    "crm": ("crm", "pipeline", "leads", "deals", "sales tracker", "customer relationship"),
    "internal_admin_crud": ("admin", "dashboard", "internal tool", "crud", "back office",
                            "backoffice", "management system", "inventory system"),
    "booking_scheduling": ("booking", "appointment", "scheduling", "reservation", "calendar",
                           "slots", "book a table"),
    "ecommerce_india": ("shop", "store", "storefront", "ecommerce", "e-commerce", "products",
                        "cart", "checkout", "sell online", "boutique"),
    # "gallery"/"photo" land here rather than in a sector of their own: a photo gallery is
    # a visual-work showcase, which is what the portfolio structure already describes.
    "portfolio": ("portfolio", "my work", "showcase", "case studies", "photographer",
                  "designer portfolio", "gallery", "photo gallery", "photography",
                  "photos", "lookbook"),
    "personal_brand": ("personal brand", "about me", "coach", "consultant", "speaker"),
    "blog_content_hub": ("blog", "newsletter", "articles", "content hub", "magazine",
                         "publication"),
    "startup_homepage": ("startup", "company homepage", "our company", "saas homepage"),
    "landing_page": ("landing page", "landing", "waitlist", "coming soon", "launch page",
                     "product page"),
}


class KnowledgeStore:
    """Process-wide singleton. Loads and seeds lazily on first use."""

    def __init__(self) -> None:
        self._conn: sqlite3.Connection | None = None
        self._structures: dict[str, Structure] = {}
        self._skills: dict[str, SkillPack] = {}
        self._templates: dict[str, Template] = {}
        self._vectors: dict[str, list[float]] = {}
        self._loaded = False

    # ── lifecycle ────────────────────────────────────────────────────────────
    def load(self) -> None:
        """Idempotent. Any failure leaves the store empty, and empty means the
        caller falls back to today's behaviour (fail-open)."""
        if self._loaded:
            return
        try:
            self._structures = load_structures()
            self._skills = load_skills()
            templates = load_templates()
            self._templates = {t.id: t for t in templates}
            self._conn = sqlite3.connect(":memory:", check_same_thread=False)
            seed(self._conn, templates)
            # Cached on disk; absent or stale entries simply drop out and those
            # templates rank on BM25 alone.
            self._vectors = vectors_for(templates)
            logger.info(
                "knowledge loaded: %d structures, %d skills, %d templates",
                len(self._structures), len(self._skills), len(self._templates),
            )
        except Exception as exc:  # noqa: BLE001 — never block a build
            logger.warning("knowledge load failed (falling back): %s", exc)
            self._structures, self._skills, self._templates, self._conn = {}, {}, {}, None
            self._vectors = {}
        finally:
            self._loaded = True

    @property
    def available(self) -> bool:
        self.load()
        return bool(self._structures and self._skills)

    # ── resolution ───────────────────────────────────────────────────────────
    def resolve_sector(self, brief: str, design_signals: dict[str, Any] | None = None) -> str:
        """Sector for this brief: explicit signal → keyword map → 'other'."""
        self.load()
        signals = design_signals or {}

        # 1. An upstream classification wins. DesignSignals.sector comes from the same
        # LLM call that reads tone, so it is multilingual and already constrained to the
        # taxonomy. Return it even when no structures/<sector>.json exists yet — collapsing
        # to "other" here would also collapse the PARENT (a startup_homepage request would
        # lose its correct "websites" parent and get "other"'s instead), discarding
        # information parent_of()/category_of() already has for free. structure() below
        # still falls back to other.json for the SECTION LIST; only that is unauthored,
        # not the sector's identity or its parent.
        for key in ("sector", "category"):
            val = signals.get(key)
            if isinstance(val, str) and val in SECTOR_SPECS:
                return val

        # 2. Keyword map over the brief plus the extracted business type.
        haystack = f"{brief} {signals.get('business_type') or ''}".lower()
        best, best_pos = "other", len(haystack) + 1
        for sector, words in _SECTOR_KEYWORDS.items():
            if sector not in self._structures:
                continue
            for w in words:
                pos = haystack.find(w)
                # Earliest match wins: the subject usually leads the sentence.
                if pos != -1 and pos < best_pos:
                    best, best_pos = sector, pos
        return best

    def parent_of(self, sector: str) -> str:
        st = self._structures.get(sector)
        if st:
            return st.parent
        try:
            from n0_pipeline.prompt_engine.clarify.sectors import category_of

            return category_of(sector)
        except Exception:  # noqa: BLE001
            return "other"

    def structure(self, sector: str) -> Structure | None:
        self.load()
        return self._structures.get(sector) or self._structures.get("other")

    def skill(self, parent: str) -> SkillPack | None:
        self.load()
        return self._skills.get(parent)

    # ── template retrieval ───────────────────────────────────────────────────
    def match_template(
        self,
        sector: str,
        brief: str,
        variant: str | None = None,
        tone_words: list[str] | None = None,
        query_embedding: list[float] | None = None,
    ) -> Template | None:
        """Category filter → FTS5 over tone + brief → variant boost.

        ``tone_words`` comes from DesignSignals, i.e. the LLM has already read the
        request (in any language) and normalised it to English adjectives. Searching
        those as well as the raw brief is what lets a Hinglish request match an
        English-tagged template: FTS5 is lexical, so without them a request written as
        "warm aur ghar jaisa" shares no tokens with `warm, homely` and scores nothing.
        """
        self.load()
        if self._conn is None:
            return None

        candidates = [t for t in self._templates.values() if t.matches_category(sector)]
        if not candidates:
            return None

        # Tone words first: repeated terms raise BM25 term frequency, so the normalised
        # signal outweighs incidental words in the raw brief.
        query_text = " ".join(tone_words or []) + " " + brief
        hits = self._fts_hits(query_text)
        semantic = self._semantic_scores(query_embedding, candidates)
        if not hits:
            logger.debug("no FTS hit for %r — falling back to priority", sector)

        def score(t: Template) -> tuple[float, int, int]:
            relevance = hits.get(t.id, 0.0)
            meaning = semantic.get(t.id, 0.0) * _COSINE_WEIGHT
            variant_boost = _VARIANT_BOOST if (variant and t.variant == variant) else 0.0
            # Specific beats generic when scores tie: an "any" template is a fallback.
            specific = 0 if "any" in t.categories else 1
            return (relevance + meaning + variant_boost, specific, -t.priority)

        best = max(score(t) for t in candidates)
        top = [t for t in candidates if score(t) == best]
        # Random among equals: a vague prompt must not always yield the same frame.
        return random.choice(top)

    def _semantic_scores(
        self, query_embedding: list[float] | None, candidates: list[Template]
    ) -> dict[str, float]:
        """``{template_id: 0..1}`` by semantic closeness, spread across the candidates.

        Raw cosine is min-max normalised over this candidate set rather than used
        directly. Embedding models put most unrelated English text in a narrow band
        (often 0.6-0.8), so absolute cosine barely separates anything; what carries
        signal is which candidate is *relatively* closer. Normalising also keeps the
        blended term bounded, so semantic evidence can never swamp BM25 outright.

        Returns empty when there is no query vector, fewer than two vectors to compare,
        or every candidate scores identically.
        """
        if not query_embedding or not self._vectors:
            return {}
        raw = {
            t.id: cosine(query_embedding, self._vectors[t.id])
            for t in candidates
            if t.id in self._vectors
        }
        if len(raw) < 2:
            return {}
        lo, hi = min(raw.values()), max(raw.values())
        if hi - lo < 1e-9:
            return {}
        return {tid: (v - lo) / (hi - lo) for tid, v in raw.items()}

    def _fts_hits(self, brief: str) -> dict[str, float]:
        """``{template_id: relevance}`` for the brief's meaningful words, higher is better.

        Uses FTS5's built-in **BM25** ranking. An earlier version counted result rows,
        which was useless: the index holds exactly one row per template, so every match
        scored 1 and a template hitting six of the user's words ranked identically to one
        hitting a single word. ``bm25()`` returns a negative score where more negative is
        a better match, so it is negated here to make "higher is better".
        """
        if self._conn is None:
            return {}
        words = [w for w in re.findall(r"[a-zA-Z]{4,}", brief.lower())][:24]
        if not words:
            return {}
        query = " OR ".join(sorted(set(words)))
        try:
            rows = self._conn.execute(
                "SELECT id, -bm25(templates_fts) FROM templates_fts "
                "WHERE templates_fts MATCH ?",
                (query,),
            ).fetchall()
        except sqlite3.Error as exc:
            logger.debug("fts query failed: %s", exc)
            return {}
        return {tid: float(rank) for tid, rank in rows}

    def debug_snapshot(self) -> dict[str, Any]:
        """Counts for the demo script and health checks."""
        self.load()
        return {
            "structures": sorted(self._structures),
            "skills": sorted(self._skills),
            "templates": sorted(self._templates),
        }


knowledge_store = KnowledgeStore()


def _json(v: str) -> Any:
    try:
        return json.loads(v)
    except Exception:  # noqa: BLE001
        return None
