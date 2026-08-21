"""Knowledge layer: retrieval, composition, and the CRM regression gate.

All network-free and fast — these run in the normal suite.
"""

from __future__ import annotations

import asyncio
import sqlite3

import pytest

from n0_pipeline.knowledge.compose import compose_direction
from n0_pipeline.knowledge.loader import load_skills, load_structures, load_templates
from n0_pipeline.knowledge.schema import Template
from n0_pipeline.knowledge.seeder import seed, validate
from n0_pipeline.knowledge.store import knowledge_store

# Words that mean "scroll cinema". None of these may reach a web_apps build.
_CINEMA = ("scrub", "pinned", "three.js", "parallax", "scroll-scrubbed",
           "scene treatment", "cinematic", "lenis")

async def _no_embedding(_text: str) -> None:
    return None


@pytest.fixture(autouse=True)
def _keep_suite_offline(monkeypatch):
    """Stop compose_direction embedding the query.

    Once the on-disk vector cache exists, compose_direction makes a real embedding call
    per invocation — 12 network round-trips and ~13s across this file. The semantic path
    is covered directly by the _semantic_scores tests using synthetic vectors, so the
    composition tests do not need it and must not pay for it.
    """
    monkeypatch.setattr(
        "n0_pipeline.knowledge.compose._embed_query", _no_embedding
    )


def compose(*args, **kwargs):
    """Sync wrapper: compose_direction is async because it may embed the query."""
    return asyncio.run(compose_direction(*args, **kwargs))


CRM_PROMPT = "a CRM for a solar installer to track leads and deals"
LANDING_PROMPT = "a landing page for a new espresso machine, bold and dramatic"


# ── data integrity ───────────────────────────────────────────────────────────
def test_authored_data_loads():
    structures, skills, templates = load_structures(), load_skills(), load_templates()
    assert structures, "no structures loaded"
    assert set(skills) >= {"websites", "web_apps", "ecommerce"}
    assert templates, "no templates loaded"


def test_authored_data_is_valid():
    problems = validate(load_templates(), load_structures())
    assert problems == [], f"validation problems: {problems}"


def test_every_structure_parent_is_known():
    for sector, st in load_structures().items():
        assert st.parent in ("websites", "web_apps", "ecommerce", "other"), sector


def test_section_ids_unique_per_structure():
    for sector, st in load_structures().items():
        ids = [s.id for s in st.sections]
        assert len(ids) == len(set(ids)), f"duplicate section id in {sector}"


def test_validator_rejects_dropping_a_required_section():
    structures = load_structures()
    bad = Template(
        id="bad", name="Bad", categories=["crm"],
        tone_keywords=["dense"], section_order=["record-detail"],
    )
    problems = validate([bad], structures)
    assert any("required section" in p for p in problems)


def test_validator_rejects_empty_tone_keywords():
    problems = validate([Template(id="x", name="X", tone_keywords=[])], {})
    assert any("tone_keywords" in p for p in problems)


def test_seed_indexes_only_published():
    conn = sqlite3.connect(":memory:")
    rows = seed(conn, [
        Template(id="a", name="A", tone_keywords=["x"], status="published"),
        Template(id="b", name="B", tone_keywords=["y"], status="draft"),
    ])
    assert rows == 1


# ── routing ──────────────────────────────────────────────────────────────────
@pytest.mark.parametrize(
    "prompt,expected",
    [
        (CRM_PROMPT, "crm"),
        ("an internal admin dashboard for managing inventory", "internal_admin_crud"),
        ("a portfolio for a wedding photographer", "portfolio"),
        ("an online store selling handmade candles", "ecommerce_india"),
        ("something entirely unlike anything else", "other"),
    ],
)
def test_sector_resolution(prompt, expected):
    assert knowledge_store.resolve_sector(prompt) == expected


def test_explicit_signal_beats_keywords():
    # An upstream sector (from the clarifier) wins over the keyword map.
    got = knowledge_store.resolve_sector("a portfolio site", {"sector": "crm"})
    assert got == "crm"


# ── the regression gate ──────────────────────────────────────────────────────
def test_crm_build_gets_no_scroll_cinema():
    """THE bug this layer exists to fix: a CRM must never be told to build
    scroll cinema. See docs/superpowers/specs/…rag-structure-skills-design.md §1.1."""
    composed = compose(CRM_PROMPT)
    assert composed is not None
    text, trace = composed
    assert trace["parent"] == "web_apps"
    assert trace["scene_pool_size"] == 0, "web_apps must have an empty scene pool"

    direction = text.split("APP STRUCTURE")[0].lower()
    for word in _CINEMA:
        assert word not in direction, f"scroll-cinema term {word!r} leaked into a CRM build"
    assert "scene treatment:" not in direction


def test_landing_page_control_still_gets_cinema():
    """The control: the mandate must survive where it belongs."""
    composed = compose(LANDING_PROMPT)
    assert composed is not None
    text, trace = composed
    assert trace["parent"] == "websites"
    assert trace["scene_pool_size"] > 0
    assert "signature motion:" in text.lower()


def test_web_apps_house_rules_forbid_cinema_explicitly():
    text, _ = compose(CRM_PROMPT)
    assert "NO scroll cinema" in text


# ── composition invariants ───────────────────────────────────────────────────
def test_required_sections_always_present():
    """A template may reorder and drop optional sections, never a required one."""
    structures = load_structures()
    for sector, st in structures.items():
        composed = compose("x", sector=sector)
        assert composed is not None, sector
        text, trace = composed
        for sid in st.required_ids():
            assert sid in trace["sections"], f"{sector}: dropped required {sid}"


def test_unknown_sector_falls_back_to_other():
    composed = compose("x", sector="does_not_exist")
    assert composed is not None
    assert composed[1]["structure"] == "other"


def test_fts_ranks_by_relevance_not_just_presence():
    """Guards a real regression: an earlier version counted result rows, but the index
    holds one row per template, so every match scored 1 and a brief echoing six of a
    template's tone words ranked identically to one echoing a single word."""
    strong = knowledge_store._fts_hits(
        "a minimal editorial clean typographic quiet gallery portfolio"
    )
    weak = knowledge_store._fts_hits("a portfolio with a gallery")
    tid = "editorial-portfolio"
    assert tid in strong and tid in weak
    assert strong[tid] > weak[tid] * 2, (
        f"relevance should scale with match quality, got {strong[tid]} vs {weak[tid]}"
    )


# ── semantic matching (network-free: synthetic vectors, no embedding calls) ──
def test_cosine_is_clamped_and_degenerate_safe():
    from n0_pipeline.knowledge.embeddings import cosine

    assert cosine([1.0, 0.0], [1.0, 0.0]) == pytest.approx(1.0)
    assert cosine([1.0, 0.0], [0.0, 1.0]) == pytest.approx(0.0)
    # Opposed vectors clamp to 0 rather than going negative: a bad semantic match must
    # never subtract from a genuine keyword hit.
    assert cosine([1.0, 0.0], [-1.0, 0.0]) == pytest.approx(0.0)
    for bad in ([], [0.0, 0.0]):
        assert cosine(bad, [1.0, 0.0]) == 0.0
    assert cosine([1.0, 0.0], [1.0, 0.0, 0.0]) == 0.0, "length mismatch must not raise"


def test_semantic_scores_are_normalised_across_candidates(monkeypatch):
    """Raw cosine sits in a narrow band, so scores are min-max spread over the
    candidate set. Nearest must land on 1.0, furthest on 0.0."""
    knowledge_store.load()
    cands = [t for t in knowledge_store._templates.values() if t.matches_category("portfolio")]
    assert len(cands) >= 2
    fake = {cands[0].id: [1.0, 0.0], cands[1].id: [0.0, 1.0]}
    monkeypatch.setattr(knowledge_store, "_vectors", fake)

    scores = knowledge_store._semantic_scores([1.0, 0.0], cands)
    assert scores[cands[0].id] == pytest.approx(1.0)
    assert scores[cands[1].id] == pytest.approx(0.0)


def test_semantic_scores_empty_without_a_query_vector():
    knowledge_store.load()
    cands = list(knowledge_store._templates.values())
    assert knowledge_store._semantic_scores(None, cands) == {}


def test_stale_cached_vectors_are_dropped():
    """A template whose tone words changed since the cache was written must not be
    matched against its old vector."""
    from n0_pipeline.knowledge import embeddings as emb

    t = Template(id="t1", name="T", tone_keywords=["warm"], vibe="cosy")
    fresh = {"t1": {"hash": emb._hash(emb.embedding_text(t)), "vector": [0.1, 0.2]}}
    stale = {"t1": {"hash": "0" * 16, "vector": [0.1, 0.2]}}

    import unittest.mock as m

    with m.patch.object(emb, "load_cache", return_value=fresh):
        assert "t1" in emb.vectors_for([t])
    with m.patch.object(emb, "load_cache", return_value=stale):
        assert emb.vectors_for([t]) == {}


def test_variant_boost_selects_matching_template():
    _, trace = compose(
        "a portfolio for a photographer", {"variant": "minimal"}, sector="portfolio"
    )
    assert trace["template"] == "editorial-portfolio"


def test_trace_reports_what_was_retrieved():
    _, trace = compose(CRM_PROMPT)
    assert set(trace) >= {"sector", "parent", "structure", "skill", "template", "sections"}
