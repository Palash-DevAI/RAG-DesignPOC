"""Network-free tests for the clarification agent's logic.

The graph's nodes get their LLM via ``get_engine_chat``; we monkeypatch
it with an async fake so these run offline. LangGraph itself is NOT required here
(``interrupt`` is imported lazily inside the ``ask`` node).
"""

from __future__ import annotations

import asyncio
import json
import os
from types import SimpleNamespace

os.environ.setdefault("OPENAI_API_KEY", "sk-test-dummy-key-for-offline-smoke")

from n0_pipeline.prompt_engine.clarify import nodes
from n0_pipeline.prompt_engine.clarify.nodes import FIXED_OPEN_QUESTION
from n0_pipeline.prompt_engine.clarify.service import ClarificationAgentService
from n0_pipeline.contracts.clarify import (
    ClarificationAnswer,
    ClarificationQuestion,
    QuestionType,
)


def _fake_client(payload: dict):
    async def fake_create(**_kwargs):
        msg = SimpleNamespace(content=json.dumps(payload))
        return SimpleNamespace(choices=[SimpleNamespace(message=msg)])

    return SimpleNamespace(
        chat=SimpleNamespace(completions=SimpleNamespace(create=fake_create))
    )


def _patch_gate(monkeypatch, payload: dict):
    """Patch the strong-model gate client used by `analyze` (returns a 3-tuple)."""
    monkeypatch.setattr(
        nodes, "get_chat_client",
        lambda provider: (_fake_client(payload), "gpt-4o", "openai"),
    )


def _slot(name, satisfied):
    return {"slot": name, "satisfied": satisfied, "evidence": "…"}


def test_analyze_skips_when_all_required_satisfied(monkeypatch):
    # Every required slot satisfied (explicitly or implied) → build, ask nothing.
    _patch_gate(monkeypatch, {
        "reasoning": "r", "sector": "ecommerce_india", "ambiguous_core": False,
        "just_build": False, "colour_known": True,
        "required_status": [
            _slot("what is sold", True), _slot("catalog scope", True),
            _slot("core storefront flow", True),
        ],
    })
    out = asyncio.run(nodes.analyze({"prompt": "big detailed store prompt",
                                     "design_signals": {}}))
    assert out["should_ask"] is False
    assert out["required_missing"] == []


def test_analyze_skips_long_implied_ecommerce(monkeypatch):
    # The reported bug: a long prompt that IMPLIES product/catalog/flow (grid, cart,
    # categories) → all required satisfied → no questions.
    _patch_gate(monkeypatch, {
        "reasoning": "product grid + categories ⇒ multi-product; cart/checkout ⇒ flow",
        "sector": "ecommerce_india", "ambiguous_core": False, "just_build": False,
        "colour_known": False,
        "required_status": [
            _slot("what is sold", True), _slot("catalog scope", True),
            _slot("core storefront flow", True),
        ],
    })
    out = asyncio.run(nodes.analyze({"prompt": "huge ecommerce spec with product grid, "
                                     "categories, cart, checkout", "design_signals": {}}))
    assert out["should_ask"] is False


def test_analyze_asks_when_core_ambiguous(monkeypatch):
    # Can't tell what's being built → ask, regardless of length.
    _patch_gate(monkeypatch, {
        "reasoning": "r", "sector": "other", "ambiguous_core": True,
        "just_build": False, "colour_known": False, "required_status": [],
    })
    out = asyncio.run(nodes.analyze({"prompt": "make me a website",
                                     "design_signals": {}}))
    assert out["should_ask"] is True


def test_analyze_asks_only_missing_required(monkeypatch):
    # GenZ shop: 'what is sold' missing, others fine → ask, and required_missing holds
    # ONLY the unsatisfied slot.
    _patch_gate(monkeypatch, {
        "reasoning": "r", "sector": "ecommerce_india", "ambiguous_core": False,
        "just_build": False, "colour_known": True,
        "required_status": [
            _slot("what is sold (product type / category)", False),
            _slot("catalog scope", True), _slot("core storefront flow", True),
        ],
    })
    out = asyncio.run(nodes.analyze({"prompt": "a website for my shop for GenZ, black & white",
                                     "design_signals": {"accent_color": "black & white"}}))
    assert out["should_ask"] is True
    assert out["required_missing"] == ["what is sold (product type / category)"]
    assert out["colour_known"] is True  # colour given → plan skips the colour question


def test_analyze_honors_just_build(monkeypatch):
    # Missing slot, but the user said "just build it" → honor it, no ask.
    _patch_gate(monkeypatch, {
        "reasoning": "r", "sector": "ecommerce_india", "ambiguous_core": False,
        "just_build": True, "colour_known": False,
        "required_status": [_slot("what is sold", False)],
    })
    out = asyncio.run(nodes.analyze({"prompt": "just build me a shop, surprise me",
                                     "design_signals": {}}))
    assert out["should_ask"] is False


def test_analyze_fails_open(monkeypatch):
    def boom(_provider):
        raise RuntimeError("no network")

    monkeypatch.setattr(nodes, "get_chat_client", boom)
    out = asyncio.run(nodes.analyze({"prompt": "x", "design_signals": {}}))
    assert out["should_ask"] is False  # never block a build


def test_plan_questions_caps_and_appends_fixed_open(monkeypatch):
    # Model returns 5 select questions; we cap to clarification_max_generated and
    # always append the fixed open-text question LAST.
    raw = {"plan": "reason about gaps", "questions": [
        {"type": "single_select", "topic": "scope", "question": f"Q{i}?",
         "options": ["A", "B", "C"], "allow_custom": False}
        for i in range(5)
    ]}
    monkeypatch.setattr(nodes, "get_engine_chat", lambda: (_fake_client(raw), "fake-model"))
    out = asyncio.run(nodes.plan_questions({"prompt": "p", "sector": "landing_page",
                                            "design_signals": {}, "missing_slots": []}))
    qs = out["questions"]
    from n0_pipeline.config import get_settings
    assert len(qs) <= get_settings().clarification_max_generated + 1
    assert qs[-1]["type"] == QuestionType.OPEN_TEXT.value
    assert qs[-1]["question"] == FIXED_OPEN_QUESTION
    # Options were assigned stable ids.
    assert qs[0]["options"][0]["id"].startswith("q1_opt")


def test_plan_drops_select_without_options(monkeypatch):
    raw = {"plan": "reason about gaps", "questions": [
        {"type": "single_select", "topic": "scope", "question": "no opts",
         "options": [], "allow_custom": False},
        {"type": "multi_select", "topic": "functional", "question": "good",
         "options": ["X", "Y"], "allow_custom": True},
    ]}
    monkeypatch.setattr(nodes, "get_engine_chat", lambda: (_fake_client(raw), "fake-model"))
    out = asyncio.run(nodes.plan_questions({"prompt": "p", "sector": "other",
                                            "design_signals": {}, "missing_slots": []}))
    # The empty-options question is dropped; only the valid one + fixed open remain.
    select = [q for q in out["questions"] if q["type"] != "open_text"]
    assert len(select) == 1
    assert select[0]["question"] == "good"


def test_plan_injects_palette_swatches(monkeypatch):
    # The model asks for a color_palette (empty options); code injects real swatches.
    raw = {"plan": "reason about gaps", "questions": [
        {"type": "color_palette", "topic": "design", "question": "Color direction?",
         "options": [], "allow_custom": False},
    ]}
    monkeypatch.setattr(nodes, "get_engine_chat", lambda: (_fake_client(raw), "fake-model"))
    out = asyncio.run(nodes.plan_questions({"prompt": "online saree store", "sector": "ecommerce_india",
                                            "design_signals": {}, "missing_slots": []}))
    pal = [q for q in out["questions"] if q["type"] == QuestionType.COLOR_PALETTE.value]
    assert len(pal) == 1
    opts = pal[0]["options"]
    assert len(opts) >= 4
    # Every palette option carries hex swatches.
    assert all(o["colors"] and o["colors"][0].startswith("#") for o in opts)


def test_merge_surfaces_palette_hex():
    questions = [
        ClarificationQuestion(
            id="q1", type=QuestionType.COLOR_PALETTE, question="Color direction?",
            options=[{"id": "q1_opt1", "label": "Dark & gold",
                      "colors": ["#111111", "#F5E9C8", "#C9A24A"]}],
        ).model_dump(mode="json"),
    ]
    answers = [{"question_id": "q1", "type": "color_palette",
                "selected_option_ids": ["q1_opt1"], "text": None}]
    out = asyncio.run(nodes.merge({"prompt": "jewelry store", "questions": questions, "answers": answers}))
    assert "#C9A24A" in out["enriched_prompt"] and "Dark & gold" in out["enriched_prompt"]


def test_merge_folds_answers_into_prompt():
    questions = [
        ClarificationQuestion(
            id="q1", type=QuestionType.SINGLE_SELECT, question="Primary goal?",
            options=[{"id": "q1_opt1", "label": "Collect signups"},
                     {"id": "q1_opt2", "label": "Sell products"}],
        ).model_dump(),
        ClarificationQuestion(
            id="q2", type=QuestionType.OPEN_TEXT, question=FIXED_OPEN_QUESTION,
        ).model_dump(),
    ]
    answers = [
        {"question_id": "q1", "type": "single_select",
         "selected_option_ids": ["q1_opt1"], "text": None},
        {"question_id": "q2", "type": "open_text",
         "selected_option_ids": [], "text": "make the hero video-based"},
    ]
    out = asyncio.run(nodes.merge({"prompt": "Build a startup site",
                                   "questions": questions, "answers": answers}))
    assert "Collect signups" in out["enriched_prompt"]
    assert "video-based" in out["enriched_prompt"]
    assert out["enriched_prompt"].startswith("Build a startup site")


def test_merge_empty_answers_returns_original():
    out = asyncio.run(nodes.merge({"prompt": "Build a portfolio",
                                   "questions": [], "answers": []}))
    assert out["enriched_prompt"] == "Build a portfolio"


def test_service_fails_open_without_graph():
    svc = ClarificationAgentService()  # no graph injected
    assert svc.available is False
    started = asyncio.run(svc.start("t1", "make a site", "BUILD", {}))
    assert started is None
    resumed = asyncio.run(
        svc.resume("t1", [ClarificationAnswer(question_id="q1", type=QuestionType.OPEN_TEXT,
                                              text="hi")], fallback_prompt="orig")
    )
    assert resumed == "orig"


if __name__ == "__main__":
    import pytest

    raise SystemExit(pytest.main([__file__, "-q"]))
