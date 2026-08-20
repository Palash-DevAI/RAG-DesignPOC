"""Graph nodes for the clarification agent.

Pipeline: analyze (sector + gate, 1 LLM call) → gate (pure routing) →
plan_questions (1 LLM call) → ask (interrupt — the human pause) → merge.

All LLM calls reuse the shared AsyncOpenAI client + strict JSON schema, same as
the rest of the engine, and stay on the small ``clarification_model``. Every node
is defensive: on any failure it degrades to "don't ask" so a build never breaks.
"""

from __future__ import annotations

import json
import logging
from typing import Any

from n0_pipeline.prompt_engine.clarify.sectors import (
    SECTOR_SPECS,
    category_of,
    exemplar_for,
    get_spec,
    palettes_for,
    required_slots_for,
    sector_catalog,
)
from n0_pipeline.prompt_engine.clarify.state import ClarifyState
from n0_pipeline.config import get_settings
from n0_pipeline.gateway.model_gateway import get_chat_client, get_engine_chat
from n0_pipeline.contracts.clarify import (
    ClarificationQuestion,
    QuestionOption,
    QuestionTopic,
    QuestionType,
)

logger = logging.getLogger("prompt_engine.clarify")

FIXED_OPEN_QUESTION = "Anything else you'd like to add or describe?"

_SECTOR_KEYS = list(SECTOR_SPECS.keys())

# ``reasoning`` is FIRST → Chain-of-Thought (model reasons before it decides;
# structured outputs are generated in property order).
_ANALYZE_SCHEMA = {
    "name": "clarify_analyze",
    "strict": True,
    "schema": {
        "type": "object",
        "additionalProperties": False,
        "properties": {
            "reasoning": {
                "type": "string",
                "description": "Think step by step: what is the user building? which "
                "category + sector? Then, for EACH required slot, is it answered "
                "EXPLICITLY or by reasonable IMPLICATION? Cite the evidence.",
            },
            "sector": {"type": "string", "enum": _SECTOR_KEYS},
            "ambiguous_core": {
                "type": "boolean",
                "description": "True ONLY if you cannot even tell WHAT is being built "
                "(no clear product/app/site purpose), regardless of prompt length.",
            },
            "just_build": {
                "type": "boolean",
                "description": "True ONLY if the user explicitly said to just build it / "
                "surprise me / you decide / keep it simple.",
            },
            "colour_known": {
                "type": "boolean",
                "description": "True if the prompt already states a colour/style direction.",
            },
            "required_status": {
                "type": "array",
                "description": "One entry per REQUIRED slot you were given, judging each.",
                "items": {
                    "type": "object",
                    "additionalProperties": False,
                    "properties": {
                        "slot": {"type": "string"},
                        "satisfied": {
                            "type": "boolean",
                            "description": "True if the prompt answers this slot explicitly "
                            "OR by clear implication.",
                        },
                        "evidence": {
                            "type": "string",
                            "description": "Short quote/paraphrase that satisfies it, or why "
                            "it is missing.",
                        },
                    },
                    "required": ["slot", "satisfied", "evidence"],
                },
            },
        },
        "required": [
            "reasoning", "sector", "ambiguous_core", "just_build",
            "colour_known", "required_status",
        ],
    },
}

_PLAN_SCHEMA = {
    "name": "clarify_questions",
    "strict": True,
    "schema": {
        "type": "object",
        "additionalProperties": False,
        "properties": {
            # CoT: reason about the gaps FIRST, then emit the questions.
            "plan": {
                "type": "string",
                "description": "Think first: the biggest unknowns and which use-case + "
                "design dimensions are highest-value (skip what's already known).",
            },
            "questions": {
                "type": "array",
                "items": {
                    "type": "object",
                    "additionalProperties": False,
                    "properties": {
                        "type": {
                            "type": "string",
                            "enum": ["single_select", "multi_select", "color_palette", "open_text"],
                        },
                        "topic": {
                            "type": "string",
                            "enum": [t.value for t in QuestionTopic],
                        },
                        "question": {"type": "string"},
                        "options": {
                            "type": "array",
                            "items": {"type": "string"},
                        },
                        "allow_custom": {"type": "boolean"},
                    },
                    "required": ["type", "topic", "question", "options", "allow_custom"],
                },
            },
        },
        "required": ["plan", "questions"],
    },
}


# ── Node: analyze (semantic required-slot judgment on the strong gate model) ─────
async def analyze(state: ClarifyState) -> dict[str, Any]:
    settings = get_settings()
    signals = state.get("design_signals") or {}
    prompt = state.get("prompt", "")

    # We pick a likely sector first from the prompt? No — let the model pick the sector
    # AND judge slots in one pass. To list the right required slots we cover the union
    # the model might choose; the model evaluates the slots for the sector it picks.
    system = (
        "You are the gate for an AI website/app builder. Decide whether we must ask the "
        "user anything BEFORE building, by judging whether the REQUIRED facts are present.\n\n"
        "Pick the best `sector` from this catalog (use 'other' if none fit):\n"
        f"{sector_catalog()}\n\n"
        "RULES (follow exactly):\n"
        "1. Only REQUIRED slots can force a question. Optional details (audience, colour, "
        "payment, brand name) NEVER block a build — ignore them here.\n"
        "2. A required slot is SATISFIED if the prompt answers it EXPLICITLY or by "
        "reasonable IMPLICATION. Mentions of UI, sections, or features are evidence — e.g. "
        "'product grid' + category cards ⇒ a multi-product store (catalog scope satisfied); "
        "'cart' + 'checkout' ⇒ storefront flow satisfied; listing the field of work ⇒ "
        "profession satisfied.\n"
        "3. Prompt LENGTH is irrelevant. A long prompt missing a required slot still needs "
        "it; a short prompt that covers every required slot is complete.\n"
        "4. If you cannot even tell WHAT is being built, set `ambiguous_core` = true.\n"
        "5. `just_build` = true ONLY if the user explicitly said just build it / surprise "
        "me / you decide / keep it simple.\n\n"
        "For the sector you choose, judge EACH of its required slots in `required_status` "
        "with an honest `satisfied` + short `evidence`. Be generous about implication but "
        "do not invent facts the prompt never implies. Reason step by step FIRST in "
        "`reasoning`. The prompt may be in any language (incl. Hinglish). Return strict JSON."
    )
    # Show the model the required slots for EVERY sector so whichever it picks, it knows
    # exactly what to judge (keeps the single-call design).
    slot_guide = "\n".join(
        f"- {key}: {'; '.join(required_slots_for(key))}" for key in _SECTOR_KEYS
    )
    user = (
        f"User prompt:\n{prompt}\n\n"
        f"REQUIRED slots per sector (judge the ones for the sector you choose):\n{slot_guide}\n\n"
        f"Extractor hints (may be empty/incomplete — the PROMPT above is authoritative): "
        f"business_type={signals.get('business_type')}, products={signals.get('products')}, "
        f"audience={signals.get('audience')}, accent_color={signals.get('accent_color')}."
    )

    sector = "other"
    ambiguous_core = False
    just_build = False
    colour_known = bool(signals.get("accent_color"))
    required_status: list[dict[str, Any]] = []
    try:
        client, model, provider = get_chat_client(settings.clarification_gate_provider)
        # Honor the per-component model override ONLY when it belongs to the resolved
        # provider — otherwise a leftover OpenAI id (e.g. gpt-4o) gets sent to the
        # Gemini endpoint and 404s ("models/gpt-4o is not found").
        override = settings.clarification_gate_model
        if override and (provider == "openai" or override.lower().startswith(provider)):
            gate_model = override
        else:
            gate_model = model
        resp = await client.chat.completions.create(  # type: ignore[call-overload]
            model=gate_model,
            messages=[
                {"role": "system", "content": system},
                {"role": "user", "content": user},
            ],
            response_format={"type": "json_schema", "json_schema": _ANALYZE_SCHEMA},
            temperature=0.0,
        )
        data = json.loads(resp.choices[0].message.content or "{}")
        if data.get("reasoning"):
            logger.info("Clarify gate CoT: %s", data["reasoning"])
        sector = data.get("sector") or "other"
        ambiguous_core = bool(data.get("ambiguous_core"))
        just_build = bool(data.get("just_build"))
        colour_known = colour_known or bool(data.get("colour_known"))
        required_status = data.get("required_status") or []
    except Exception as exc:  # noqa: BLE001 — fail-open: don't ask
        logger.warning("Clarify analyze failed (fail-open, no questions): %s", exc)
        return {"sector": "other", "category": "other", "should_ask": False,
                "required_missing": [], "required_status": [], "colour_known": True}

    if sector not in SECTOR_SPECS:
        sector = "other"

    # Derive the genuinely-missing required slots from the per-slot judgment.
    required_missing = [
        str(s.get("slot")) for s in required_status
        if isinstance(s, dict) and not s.get("satisfied") and s.get("slot")
    ]

    # Gate (semantic slot-filling), in priority order:
    #   1. just_build       → never ask (honor the user fully).
    #   2. ambiguous_core   → ask (we don't even know what it is).
    #   3. required_missing → ask ONLY those (+ one colour question in plan).
    #   4. otherwise        → all required satisfied → build, ask nothing.
    if just_build:
        should_ask = False
    elif ambiguous_core or required_missing:
        should_ask = True
    else:
        should_ask = False

    logger.info(
        "Clarify gate: sector=%s should_ask=%s ambiguous=%s just_build=%s missing=%s",
        sector, should_ask, ambiguous_core, just_build, required_missing,
    )
    return {
        "sector": sector,
        "category": category_of(sector),
        "ambiguous_core": ambiguous_core,
        "should_ask": should_ask,
        "required_missing": required_missing,
        "required_status": required_status,
        "colour_known": colour_known,
        "missing_slots": required_missing,
    }


# ── Gate: pure routing (no LLM) ─────────────────────────────────────────────────
def gate(state: ClarifyState) -> str:
    """Conditional edge target: 'plan' to ask, 'end' to skip."""
    return "plan" if state.get("should_ask") else "end"


# ── Node: plan_questions ────────────────────────────────────────────────────────
async def plan_questions(state: ClarifyState) -> dict[str, Any]:
    settings = get_settings()
    spec = get_spec(state.get("sector"))
    signals = state.get("design_signals") or {}
    required_missing = state.get("required_missing") or spec.key_slots[:1]
    colour_known = bool(state.get("colour_known"))
    ambiguous = bool(state.get("ambiguous_core"))

    # Minimal set: one question per genuinely-missing required slot, plus exactly ONE
    # colour question (only if colour is still unknown). Hard cap as a safety net.
    want_colour = not colour_known
    max_gen = min(len(required_missing) + (1 if want_colour else 0),
                  settings.clarification_max_generated)
    colour_line = (
        "Include EXACTLY ONE colour direction question of type 'color_palette' (leave its "
        "options empty — swatches are added automatically) as the LAST question.\n"
        if want_colour else
        "The user already gave a colour/style direction — do NOT ask about colour.\n"
    )
    missing_line = (
        "; ".join(required_missing) if required_missing
        else "what is being built and its single most important feature"
    )

    system = (
        "You are the question planner for an AI website/app builder. The gate already "
        f"decided WHICH facts are missing for a '{spec.label}' ({spec.key}). {spec.hint}\n\n"
        "Ask ONE sharp question for EACH of these missing required slots ONLY:\n"
        f"  {missing_line}\n"
        f"{colour_line}"
        "Do NOT ask about anything else — no audience, payment, or extras unless it IS one "
        "of the missing slots above. Do NOT re-ask anything the prompt already states or "
        "implies.\n\n"
        "Every question MUST: materially change what gets built; have CONCRETE options "
        "specific to THIS domain (e.g. a saree store → [Sarees, Jewellery, Home décor], "
        "not generic 'Services/Blog'); reference the user's actual words where possible.\n\n"
        "Types: single_select (3-6 options) · multi_select (3-7) · color_palette (options "
        "EMPTY) · open_text (short typed answer, use sparingly). Set allow_custom=true when "
        "an 'Other' makes sense. Do NOT add an 'anything else' or 'Decide for me' question "
        "— both are appended automatically.\n\n"
        "Example of strong, specific phrasing for this sector (adapt to the actual prompt):\n"
        f"{exemplar_for(state.get('sector'))}\n\n"
        "Write in the user's language. Think step by step FIRST in `plan`, then emit only "
        "those questions. Return strict JSON."
    )
    user = (
        f"Prompt: {state.get('prompt')}\n"
        f"Missing required slots to ask about: {missing_line}\n"
        f"Colour already specified: {colour_known}\n"
        f"Cannot tell what's being built: {ambiguous}\n"
        f"Already known (do NOT re-ask): business_type={signals.get('business_type')}, "
        f"products={signals.get('products')}, audience={signals.get('audience')}, "
        f"accent_color={signals.get('accent_color')}."
    )

    generated: list[dict[str, Any]] = []
    try:
        client, plan_model = get_engine_chat()
        resp = await client.chat.completions.create(  # type: ignore[call-overload]
            model=plan_model,
            messages=[
                {"role": "system", "content": system},
                {"role": "user", "content": user},
            ],
            response_format={"type": "json_schema", "json_schema": _PLAN_SCHEMA},
            temperature=0.3,
        )
        data = json.loads(resp.choices[0].message.content or "{}")
        if data.get("plan"):
            logger.info("Clarify plan CoT: %s", data["plan"])
        generated = data.get("questions") or []
    except Exception as exc:  # noqa: BLE001
        logger.warning("Clarify plan failed: %s", exc)
        generated = []

    questions = _normalize_questions(generated, max_gen, state.get("sector"))
    # Always append the fixed open-text catch-all as the last question.
    questions.append(
        ClarificationQuestion(
            id=f"q{len(questions) + 1}",
            type=QuestionType.OPEN_TEXT,
            topic=QuestionTopic.OTHER,
            question=FIXED_OPEN_QUESTION,
            options=[],
            allow_custom=False,
            required=False,
        ).model_dump(mode="json")  # plain strings → clean checkpoint serialization
    )
    return {"questions": questions}


def _normalize_questions(
    raw: list[dict[str, Any]], max_gen: int, sector: str | None
) -> list[dict[str, Any]]:
    """Validate, id, cap, and enrich the model-generated questions.

    For ``color_palette`` questions the swatches are supplied by code
    (``palettes_for``) — the model only decides to ask and writes the prompt text.
    """
    out: list[dict[str, Any]] = []
    palette_used = False
    for i, q in enumerate(raw[:max_gen], start=1):
        try:
            qtype = QuestionType(q.get("type", "single_select"))
            try:
                topic = QuestionTopic(q.get("topic", "other"))
            except ValueError:
                topic = QuestionTopic.OTHER
            question = str(q.get("question", "")).strip() or "Could you clarify?"

            if qtype is QuestionType.COLOR_PALETTE:
                if palette_used:
                    continue  # at most one palette question
                opts = [
                    QuestionOption(id=f"q{i}_opt{j}", label=p["label"], colors=p["colors"])
                    for j, p in enumerate(palettes_for(sector), start=1)
                ]
                palette_used = True
                out.append(ClarificationQuestion(
                    id=f"q{i}", type=qtype, topic=QuestionTopic.DESIGN,
                    question=question, options=opts, allow_custom=False, required=False,
                ).model_dump(mode="json"))
                continue

            if qtype is QuestionType.OPEN_TEXT:
                out.append(ClarificationQuestion(
                    id=f"q{i}", type=qtype, topic=topic, question=question,
                    options=[], allow_custom=False, required=False,
                ).model_dump(mode="json"))
                continue

            # single_select / multi_select need options.
            opts = [
                QuestionOption(id=f"q{i}_opt{j}", label=str(lbl))
                for j, lbl in enumerate(q.get("options") or [], start=1)
                if str(lbl).strip()
            ]
            if not opts:
                continue
            out.append(ClarificationQuestion(
                id=f"q{i}", type=qtype, topic=topic, question=question,
                options=opts, allow_custom=bool(q.get("allow_custom")), required=False,
            ).model_dump(mode="json"))
        except Exception as exc:  # noqa: BLE001
            logger.warning("Skipping malformed clarify question: %s", exc)
    return out


# ── Node: ask (the human-in-the-loop pause) ─────────────────────────────────────
async def ask(state: ClarifyState) -> dict[str, Any]:
    # Lazy import so the rest of the module is usable without langgraph installed.
    from langgraph.types import interrupt

    answers = interrupt(
        {"sector": state.get("sector"), "questions": state.get("questions", [])}
    )
    # On resume, ``answers`` is whatever /clarify/resume passed via Command(resume=...).
    return {"answers": answers or []}


# ── Node: merge (fold answers into an enriched prompt) ──────────────────────────
async def merge(state: ClarifyState) -> dict[str, Any]:
    prompt = state.get("prompt", "")
    questions = {q["id"]: q for q in state.get("questions", [])}
    answers = state.get("answers") or []

    lines: list[str] = []
    for ans in answers:
        q = questions.get(ans.get("question_id"))
        if not q:
            continue
        label = q.get("question", "")
        opt_by_id = {o["id"]: o for o in q.get("options", [])}
        selected = [opt_by_id[oid] for oid in ans.get("selected_option_ids", []) if oid in opt_by_id]
        chosen = [o["label"] for o in selected]
        # Surface exact hex codes for a chosen color palette so the build uses them.
        colors = [c for o in selected for c in (o.get("colors") or [])]
        text = (ans.get("text") or "").strip()
        value = ", ".join(filter(None, [", ".join(chosen), text])).strip(", ").strip()
        if colors:
            value += f" — use exactly these colors (background, text, accent): {', '.join(colors)}"
        if value:
            lines.append(f"- {label} {value}")

    if not lines:
        return {"enriched_prompt": prompt}  # skipped / empty → build from original
    enriched = (
        f"{prompt}\n\n[Additional details from the user's answers]\n" + "\n".join(lines)
    )
    return {"enriched_prompt": enriched}
