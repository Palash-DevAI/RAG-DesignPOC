"""Codegen agent — a manual async tool-calling loop over the sandbox file/exec API.

Given a provisioned ``sandbox_id`` and a brief, the agent drives an LLM that calls the
tools in ``tools.py`` to write/edit a TanStack app, self-verifies with a guarded
``run_cmd``, and stops on ``finish``. No LangChain/LangGraph — just the OpenAI SDK
tool-calling protocol (works for OpenAI and the Gemini OpenAI-compatible endpoint).

Model tiering: a STRONG model for first BUILD, a cheaper FLASH model for MODIFY/edits.
The provider is auto-routed by the model name. Fail-safe: any error returns
``ok=False`` instead of raising, and per-tool errors are fed back so the model can fix.
"""

from __future__ import annotations

import asyncio
import inspect
import json
import logging
import random
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable

from n0_pipeline.agents.codegen.tools import TOOL_SCHEMAS, ToolDispatcher
from n0_pipeline.config import get_settings
from n0_pipeline.gateway.model_gateway import (
    get_anthropic_bedrock_client,
    get_anthropic_client,
    get_chat_client,
)
from n0_pipeline.gateway.sandbox_gateway import sandbox_gateway

logger = logging.getLogger("prompt_engine.codegen")

_PROMPTS_DIR = Path(__file__).resolve().parent / "prompts"
_SYSTEM_PROMPT_REF = "codegen.tanstack.v1"
_CODE_INTENTS_BUILD = {"BUILD"}  # everything else (MODIFY/DEBUG) uses the edit tier

EventCb = Callable[[dict[str, Any]], Any] | None


@dataclass
class TokenUsage:
    """Token accounting for ONE build (summed across every step of the agent loop).

    Mutated in place by the loops so a run that fails or hits the step cap still
    reports what it spent. ``cache_read``/``cache_write`` are Anthropic prompt-cache
    counters (cache reads are billed at a fraction of input, which is why the agent
    loop re-sending a growing prompt 20+ times stays affordable).
    """

    input: int = 0
    output: int = 0
    cache_read: int = 0
    cache_write: int = 0
    calls: int = 0

    @property
    def total(self) -> int:
        return self.input + self.output + self.cache_read + self.cache_write

    def cost_usd(self, model: str) -> float | None:
        """Approximate USD cost, or None when no rates are configured for ``model``.

        Rates come from ``settings.model_prices`` (USD per 1M tokens) — nothing is
        hard-coded, so a stale price list can never silently invent a number.
        """
        rates = get_settings().model_prices.get(model)
        if not rates:
            return None
        rd = rates.get("input", 0.0)
        return round(
            (self.input * rd
             + self.output * rates.get("output", 0.0)
             + self.cache_read * rates.get("cache_read", rd * 0.1)
             + self.cache_write * rates.get("cache_write", rd * 1.25)) / 1_000_000,
            4,
        )

    def to_dict(self, model: str = "") -> dict[str, Any]:
        out: dict[str, Any] = {
            "input": self.input, "output": self.output,
            "cache_read": self.cache_read, "cache_write": self.cache_write,
            "total": self.total, "calls": self.calls,
        }
        if (cost := self.cost_usd(model)) is not None:
            out["cost_usd"] = cost
        return out


@dataclass
class CodegenResult:
    ok: bool
    summary: str = ""
    files_changed: list[str] = field(default_factory=list)
    steps: int = 0
    provider: str = ""
    model: str = ""
    error: str | None = None
    usage: TokenUsage = field(default_factory=TokenUsage)


def _load_system_prompt() -> str:
    path = _PROMPTS_DIR / f"{_SYSTEM_PROMPT_REF}.md"
    try:
        return path.read_text(encoding="utf-8")
    except OSError as exc:  # noqa: BLE001 — degrade to a minimal instruction
        logger.warning("codegen system prompt missing (%s); using fallback", exc)
        return ("You build a TanStack Router (Vite) SPA in a sandbox using the provided "
                "tools. Read the tree first, write minimal correct files, then finish.")


# Bedrock inference-profile ids for Claude (e.g. global.anthropic.claude-sonnet-5,
# us.anthropic.claude-haiku-4-5-…). Routed to the AnthropicBedrock client — same
# Messages API surface as native Anthropic, so the whole _loop_anthropic path
# (prompt caching, parallel tool-use, vision blocks) is reused unchanged.
_BEDROCK_CLAUDE_PREFIXES = (
    "anthropic.", "us.anthropic.", "eu.anthropic.", "apac.anthropic.", "global.anthropic.",
)


def _select_model(intent: str) -> tuple[Any, str, str]:
    """Pick (client, model, provider) by tier; route the client by model name.

    ``claude*`` → native Anthropic; ``*.anthropic.claude*`` → Claude via AWS
    Bedrock; ``gemini*`` → Gemini OpenAI-compat; else OpenAI.
    """
    settings = get_settings()
    model = (settings.codegen_build_model if intent in _CODE_INTENTS_BUILD
             else settings.codegen_edit_model)
    low = model.lower()
    if low.startswith(_BEDROCK_CLAUDE_PREFIXES):
        client = get_anthropic_bedrock_client()
        if client is not None:
            return client, model, "anthropic"
        logger.warning(
            "codegen model %s needs AWS_BEARER_TOKEN_BEDROCK; falling back to OpenAI", model)
        oai, default_model, _ = get_chat_client("openai")
        return oai, default_model, "openai"
    if low.startswith("claude"):
        client = get_anthropic_client()
        if client is not None:
            return client, model, "anthropic"
        # No Anthropic key configured — degrade to OpenAI so builds still run.
        logger.warning("codegen model %s needs ANTHROPIC_API_KEY; falling back to OpenAI", model)
        oai, default_model, _ = get_chat_client("openai")
        return oai, default_model, "openai"
    provider = "gemini" if low.startswith("gemini") else "openai"
    client, _default_model, resolved = get_chat_client(provider)
    return client, model, resolved


def _anthropic_tools() -> list[dict[str, Any]]:
    """Translate the OpenAI tool schemas to Anthropic's tool format.

    Marking the LAST tool with ``cache_control`` caches the whole static
    system+tools prefix, so it is re-used (not re-billed/re-processed) on every
    step of the agent loop — the single biggest cost/latency lever for a loop
    that re-sends the same prompt 20+ times.
    """
    tools: list[dict[str, Any]] = []
    for t in TOOL_SCHEMAS:
        fn = t["function"]
        tools.append({
            "name": fn["name"],
            "description": fn["description"],
            "input_schema": fn.get("parameters", {"type": "object", "properties": {}}),
        })
    if tools:
        tools[-1]["cache_control"] = {"type": "ephemeral"}
    return tools


def _set_rolling_cache(messages: list[dict[str, Any]]) -> None:
    """Keep ONE rolling cache breakpoint at the end of the conversation.

    Anthropic caches the longest prefix ending at a breakpoint, so marking the
    last block of the latest message caches the entire growing history; next turn
    re-uses it. We strip prior breakpoints first to stay within the 4-breakpoint
    limit (system + tools + this one)."""
    for m in messages:
        c = m.get("content")
        if isinstance(c, list):
            for blk in c:
                if isinstance(blk, dict):
                    blk.pop("cache_control", None)
    if not messages:
        return
    last = messages[-1]
    c = last.get("content")
    if isinstance(c, str):
        last["content"] = [{"type": "text", "text": c, "cache_control": {"type": "ephemeral"}}]
    elif isinstance(c, list) and c and isinstance(c[-1], dict):
        c[-1]["cache_control"] = {"type": "ephemeral"}


def _region_of(a: dict[str, Any]) -> str:
    """Turn normalized x/y (0..1) into a human region like 'upper-right'."""
    x, y = a.get("x"), a.get("y")
    if not isinstance(x, (int, float)) or not isinstance(y, (int, float)):
        return ""
    vert = "top" if y < 0.34 else ("middle" if y < 0.67 else "bottom")
    horiz = "left" if x < 0.34 else ("center" if x < 0.67 else "right")
    return f" ({vert}-{horiz})"


def _annotation_summary(attachments: list[dict[str, Any]] | None) -> str:
    """Fold any user-drawn annotations on the attached images into a text hint WITH
    locations, so the marked regions/notes read as explicit, localizable instructions
    (used by the interpreter and as the text-only fallback). '' when no annotations."""
    lines: list[str] = []
    for i, att in enumerate(attachments or [], 1):
        anns = att.get("annotations") or []
        if not anns:
            continue
        notes = "; ".join(
            f"{a.get('type', 'mark')}{_region_of(a)}"
            + (f" — “{a['text']}”" if a.get("text") else "")
            for a in anns
        )
        lines.append(f"Image {i} ({att.get('name', 'image')}) — annotations: {notes}")
    if not lines:
        return ""
    return (
        "\n\nThe user marked the reference image(s). Each mark points at a region to CHANGE "
        "(the mark itself is a pointer, not part of the design):\n" + "\n".join(lines)
    )


# Rotating design-direction pools — injected into a first BUILD's brief (only when the user
# gave NO reference image) so successive builds diverge instead of collapsing onto one "safe"
# template. The prompt treats the DESIGN DIRECTION block as AUTHORITATIVE art direction, so
# these axes (structure, palette, motion, scene treatment) directly drive per-build variety.
_ARCHETYPES = [
    "an asymmetric split-screen layout",
    "an editorial, magazine-style grid",
    "a centered big-type minimal layout",
    "a bento-box modular grid",
    "a full-bleed cinematic hero with layered sections",
    "a horizontal-scroll / sideways-panning section",
    "overlapping, layered cards with real depth",
    "an oversized-typography, brutalist-leaning layout",
    "a sidebar-anchored layout with a sticky rail",
    "diagonal / skewed section dividers",
]
# Accent-palette directions ("brand hue on ground") — the prompt tells the model to realize
# the palette by overriding --brand/--brand-2 (HSL triplets) at the end of styles.css.
_PALETTES = [
    "acid chartreuse on near-black",
    "terracotta on warm cream",
    "cobalt on bone white",
    "deep burgundy with champagne gold",
    "forest green on soft sand",
    "electric violet on charcoal",
    "tomato red on paper white",
    "teal with amber on off-black",
    "dusty rose on espresso brown",
    "sunflower yellow on ink navy",
    "mint on graphite",
    "copper on midnight blue",
]
# How the signature scene frames the SUBJECT (the thing the site is about).
_SCENE_TREATMENTS = [
    "center the subject OBJECT in the viewport with text columns flanking left and right that swap as scroll chapters",
    "let the subject object travel across the viewport between text blocks as the user scrolls",
    "pin the subject full-bleed with frosted-glass copy panels sliding over it",
    "open on an extreme close-up of the subject, pulling back to reveal the full scene on scroll",
    "have the subject assemble from parts (or split apart into an exploded view) across scroll chapters",
    "orbit the camera slowly around the subject while spec callouts fade in at anchor points",
]
# Speak the same vocabulary as the prompt's motion menu (§8b) so the hint slots straight in.
# Scrubbed scroll-cinema entries dominate the pool on purpose — that's the centerpiece.
_MOTION_SIGNATURES = [
    "a pinned hero scene where scroll scrubs through 3 caption chapters over full-bleed media",
    "a pinned chapter scene where the media pans and zooms under scroll control",
    "a three.js stage whose SUBJECT-shaped object rotates/transforms with scroll progress",
    "a three.js particle field that drifts and forms around the subject as you scroll",
    "a scroll-scrubbed full-bleed image zoom (scale 1.15 → 1 under scrub)",
    "sticky stacked cards that scale and dim as they pile",
    "multi-speed parallax layers on scroll",
    "a full-bleed clip-path expansion on scroll",
    "a section-boundary theme inversion (colors flip as you cross)",
    "a marquee/ticker with scroll-velocity skew",
]


def _design_direction() -> str:
    """Randomized, multi-axis art direction appended to a first BUILD's brief so successive
    builds don't converge on one template. Only used when no reference image is attached (an
    image IS the target, so a random archetype would fight it). The prompt makes this block
    REQUIRED, so every axis below actively differentiates the output."""
    return (
        "\n\nDESIGN DIRECTION (REQUIRED art direction for THIS build — follow every axis unless "
        "it directly conflicts with the user's explicit request):\n"
        f"- Structure: {random.choice(_ARCHETYPES)}.\n"
        f"- Palette: {random.choice(_PALETTES)} — realize it by overriding --brand/--brand-2 "
        "(and background tint if the ground color calls for it) in styles.css.\n"
        f"- Signature motion: {random.choice(_MOTION_SIGNATURES)}.\n"
        f"- Scene treatment: {random.choice(_SCENE_TREATMENTS)}.\n"
        "- The scene's object/media must BE the site's subject — never a generic placeholder shape."
    )


def _openai_image_parts(
    attachments: list[dict[str, Any]] | None, key: str = "data_url"
) -> list[dict[str, Any]]:
    """OpenAI/Gemini multimodal content parts (image_url data URLs). ``key`` selects
    which image to send — ``data_url`` (clean, for the builder) or ``annotated_url``
    (marked, for the interpreter only)."""
    parts: list[dict[str, Any]] = []
    for att in attachments or []:
        url = att.get(key) or att.get("data_url")
        if url:
            parts.append({"type": "image_url", "image_url": {"url": url}})
    return parts


def _anthropic_image_blocks(
    attachments: list[dict[str, Any]] | None, key: str = "data_url"
) -> list[dict[str, Any]]:
    """Anthropic image content blocks (base64 source, no ``data:`` prefix). ``key`` as
    in ``_openai_image_parts``."""
    blocks: list[dict[str, Any]] = []
    for att in attachments or []:
        url = att.get(key) or att.get("data_url") or ""
        media_type = att.get("media_type") or "image/png"
        b64 = url.split(",", 1)[1] if url.startswith("data:") and "," in url else url
        if b64:
            blocks.append(
                {"type": "image",
                 "source": {"type": "base64", "media_type": media_type, "data": b64}}
            )
    return blocks


def _assistant_dump(msg: Any) -> dict[str, Any]:
    """Serialize the assistant message back into a messages entry, PRESERVING any
    provider-specific extras on the tool calls.

    Critical for Gemini: its thinking models attach a ``thought_signature`` to each
    function call and REQUIRE it echoed back on the next turn, or the API 400s
    ("Function call is missing a thought_signature"). Hand-rebuilding the message
    drops it, so we dump the full model (extras included) via ``model_dump``.
    """
    try:
        dumped = msg.model_dump(exclude_none=True)  # openai SDK keeps vendor extras
        dumped["role"] = "assistant"
        # content may be omitted for tool-call turns; keep the key for strict backends.
        dumped.setdefault("content", msg.content or "")
        return dumped
    except Exception:  # noqa: BLE001 — fall back to the minimal shape
        out: dict[str, Any] = {"role": "assistant", "content": getattr(msg, "content", "") or ""}
        if getattr(msg, "tool_calls", None):
            out["tool_calls"] = [
                {"id": tc.id, "type": "function",
                 "function": {"name": tc.function.name, "arguments": tc.function.arguments or "{}"}}
                for tc in msg.tool_calls
            ]
        return out


def _safe_args(args: dict[str, Any], cap: int = 24000) -> dict[str, Any]:
    """Copy tool args for streaming, truncating very large string fields (e.g. file
    content) so the UI sees the inputs without flooding the socket. The cap is generous
    so the Code tab can show full generated files."""
    out: dict[str, Any] = {}
    for k, v in args.items():
        if isinstance(v, str) and len(v) > cap:
            out[k] = v[:cap] + f"\n…(+{len(v) - cap} more chars)"
        else:
            out[k] = v
    return out


async def _emit(cb: EventCb, event: dict[str, Any]) -> None:
    if cb is None:
        return
    try:
        r = cb(event)
        if inspect.isawaitable(r):
            await r  # type: ignore[func-returns-value]
    except Exception:  # noqa: BLE001 — a bad listener must not break codegen
        logger.debug("codegen event listener error", exc_info=True)


class CodegenAgentService:
    """Runs the codegen tool loop against a sandbox. Process-wide singleton."""

    async def run(
        self,
        sandbox_id: str,
        brief: str,
        intent: str = "BUILD",
        design_signals: dict[str, Any] | None = None,
        on_event: EventCb = None,
        attachments: list[dict[str, Any]] | None = None,
    ) -> CodegenResult:
        settings = get_settings()
        client, model, provider = _select_model(intent)
        dispatcher = ToolDispatcher(sandbox_gateway, sandbox_id)

        user = f"Build request (intent={intent}):\n{brief.strip()}\n"
        if design_signals:
            user += f"\nKnown details (do not re-derive): {json.dumps(design_signals)}"
        # Push each fresh build toward a distinct design (see DESIGN DIRECTION in the prompt).
        # Skip when an image is attached — that image is the target, not a random archetype.
        kb_trace: dict[str, Any] | None = None
        if intent in _CODE_INTENTS_BUILD and not attachments:
            block: str | None = None
            if settings.enable_knowledge_retrieval:
                # Retrieved knowledge REPLACES the random pools: the template pins what
                # it pins, the sector's skill pack fills the rest. Strictly fail-open —
                # any problem here drops through to the random direction below, so a
                # knowledge bug can never fail a build.
                try:
                    from n0_pipeline.knowledge.compose import compose_direction

                    composed = await compose_direction(brief, design_signals)
                    if composed is not None:
                        block, kb_trace = composed
                except Exception as exc:  # noqa: BLE001
                    logger.warning("knowledge retrieval failed (falling back): %s", exc)
            user += block or _design_direction()
        if kb_trace:
            logger.info("knowledge: %s", kb_trace)
            await _emit(on_event, {"type": "knowledge", **kb_trace})
        system = _load_system_prompt()

        # First BUILD samples hotter (varied, non-generic layouts — the config's build_temperature);
        # edits stay precise so incremental changes don't drift.
        temperature = settings.build_temperature if intent in _CODE_INTENTS_BUILD else 0.3

        # Created BEFORE the try so a failed/capped run still reports its spend.
        usage = TokenUsage()
        steps = 0
        try:
            # If the user drew on a reference image, interpret the MARKUP into a precise
            # change-spec first (a vision pass over the annotated image). The builder then
            # gets the CLEAN image + that spec and never sees the marks → can't reproduce
            # them. Fail-open to a plain text summary (still clean-image-only).
            if any((a.get("annotations") or a.get("annotated_url")) for a in (attachments or [])):
                await _emit(on_event, {"type": "status", "stage": "interpreting"})
                from n0_pipeline.agents.codegen.annotate import interpret_annotations
                spec = await interpret_annotations(client, model, provider, attachments, brief)
                if spec:
                    user += ("\n\nUSER'S REQUESTED CHANGES (interpreted from the user's marked "
                             "reference — apply these PRECISELY to the referenced elements; the "
                             "drawn marks were only pointers, do NOT reproduce them):\n" + spec)
                    await _emit(on_event, {"type": "assistant",
                                           "text": "Understood your markup — applying:\n" + spec})
                else:
                    user += _annotation_summary(attachments)

            await _emit(on_event, {"type": "status", "stage": "codegen_start",
                                   "model": model, "provider": provider,
                                   "attachments": len(attachments or [])})
            if provider == "anthropic":
                steps = await self._loop_anthropic(
                    client, model, system, user, dispatcher, on_event, settings, attachments,
                    temperature, usage)
            else:
                steps = await self._loop_openai(
                    client, model, system, user, dispatcher, on_event, settings, attachments,
                    temperature, usage)

            # Restart the sandbox dev server so the preview serves the fresh build.
            # (Dev servers in the sandbox can stop watching files after tunnel
            # browser traffic — a fresh process always serves current disk state.)
            # Fail-open: a restart hiccup must not fail an otherwise good build.
            if dispatcher.files_changed:
                await _emit(on_event, {"type": "status", "stage": "refreshing_preview"})
                try:
                    await sandbox_gateway.restart_dev(sandbox_id)
                except Exception as exc:  # noqa: BLE001
                    logger.warning("dev server restart failed (preview may be stale): %s", exc)

            summary = dispatcher.summary or "Done."
            self._log_usage(usage, model, provider, steps)
            await _emit(on_event, {"type": "done", "summary": summary,
                                   "files_changed": dispatcher.files_changed,
                                   "usage": usage.to_dict(model)})
            return CodegenResult(
                ok=True, summary=summary, files_changed=dispatcher.files_changed,
                steps=steps, provider=provider, model=model, usage=usage,
            )
        except Exception as exc:  # noqa: BLE001 — never crash the caller
            logger.warning("codegen run failed (%s): %s", provider, exc)
            self._log_usage(usage, model, provider, steps)  # report partial spend
            await _emit(on_event, {"type": "error", "error": str(exc),
                                   "usage": usage.to_dict(model)})
            return CodegenResult(
                ok=False, summary="", files_changed=dispatcher.files_changed,
                steps=steps, provider=provider, model=model, error=str(exc), usage=usage,
            )

    @staticmethod
    def _log_usage(usage: TokenUsage, model: str, provider: str, steps: int) -> None:
        cost = usage.cost_usd(model)
        logger.info(
            "codegen tokens [%s %s] steps=%d calls=%d in=%d out=%d "
            "cache_read=%d cache_write=%d TOTAL=%d%s",
            provider, model, steps, usage.calls, usage.input, usage.output,
            usage.cache_read, usage.cache_write, usage.total,
            f" (~${cost})" if cost is not None else "",
        )

    async def _run_tool(
        self, on_event: EventCb, dispatcher: ToolDispatcher, name: str, args: dict[str, Any]
    ) -> str:
        """Stream a tool call WITH its inputs, execute it, stream the result."""
        await _emit(on_event, {"type": "tool", "name": name, "path": args.get("path"),
                               "args": _safe_args(args)})
        result = await dispatcher.dispatch(name, args)
        await _emit(on_event, {"type": "tool_result", "name": name,
                               "ok": not result.startswith(("ERROR", "REFUSED")),
                               "result": result[:2000]})
        return result

    # ── OpenAI / Gemini (chat-completions tool-calling) ──────────────────────────
    async def _loop_openai(self, client, model, system, user, dispatcher, on_event, settings,
                           attachments=None, temperature: float | None = 0.3,
                           usage: TokenUsage | None = None) -> int:
        # With attachments, the first user turn becomes a content-parts list (text + images).
        img_parts = _openai_image_parts(attachments)
        user_content: Any = ([{"type": "text", "text": user}, *img_parts] if img_parts else user)
        messages: list[dict[str, Any]] = [
            {"role": "system", "content": system},
            {"role": "user", "content": user_content},
        ]
        steps = 0
        for steps in range(1, settings.codegen_max_steps + 1):
            async def _create():
                kwargs: dict[str, Any] = dict(
                    model=model, messages=messages, tools=TOOL_SCHEMAS, tool_choice="auto")
                if temperature is not None:
                    kwargs["temperature"] = temperature
                return await client.with_options(
                    timeout=settings.generation_timeout_seconds
                ).chat.completions.create(**kwargs)  # type: ignore[call-overload]

            try:
                resp = await _create()
            except Exception as exc:  # noqa: BLE001 — newer models deprecate temperature
                if temperature is not None and "temperature" in str(exc).lower():
                    logger.info("model %s rejects temperature — retrying without it", model)
                    temperature = None
                    resp = await _create()
                else:
                    raise

            if usage is not None and (u := getattr(resp, "usage", None)) is not None:
                usage.calls += 1
                usage.input += getattr(u, "prompt_tokens", 0) or 0
                usage.output += getattr(u, "completion_tokens", 0) or 0
                # OpenAI/Gemini report cached prompt tokens as a subset of prompt_tokens.
                details = getattr(u, "prompt_tokens_details", None)
                cached = getattr(details, "cached_tokens", 0) or 0 if details else 0
                usage.cache_read += cached
                usage.input -= cached          # keep buckets disjoint (total stays right)

            msg = resp.choices[0].message
            messages.append(_assistant_dump(msg))

            if not getattr(msg, "tool_calls", None):
                dispatcher.summary = dispatcher.summary or (msg.content or "Done.")
                break

            for tc in msg.tool_calls:
                try:
                    args = json.loads(tc.function.arguments or "{}")
                except json.JSONDecodeError:
                    args = {}
                result = await self._run_tool(on_event, dispatcher, tc.function.name, args)
                messages.append({"role": "tool", "tool_call_id": tc.id, "content": result})

            if dispatcher.finished:
                break
        else:
            logger.info("codegen hit max steps (%d)", settings.codegen_max_steps)
        return steps

    # ── Anthropic (native Messages API: prompt caching + parallel tool-use) ──────
    async def _loop_anthropic(self, client, model, system, user, dispatcher, on_event, settings,
                              attachments=None, temperature: float | None = 0.3,
                              usage: TokenUsage | None = None) -> int:
        system_blocks = [{"type": "text", "text": system, "cache_control": {"type": "ephemeral"}}]
        tools = _anthropic_tools()
        # Images FIRST, text block LAST so _set_rolling_cache tags the text block (not an image).
        img_blocks = _anthropic_image_blocks(attachments)
        user_content: Any = ([*img_blocks, {"type": "text", "text": user}] if img_blocks else user)
        messages: list[dict[str, Any]] = [{"role": "user", "content": user_content}]

        steps = 0
        for steps in range(1, settings.codegen_max_steps + 1):
            _set_rolling_cache(messages)

            async def _create():
                kwargs: dict[str, Any] = dict(
                    model=model, max_tokens=settings.codegen_max_tokens,
                    system=system_blocks, tools=tools, messages=messages)
                if temperature is not None:
                    kwargs["temperature"] = temperature
                return await client.with_options(
                    timeout=settings.generation_timeout_seconds
                ).messages.create(**kwargs)

            try:
                resp = await _create()
            except Exception as exc:  # noqa: BLE001 — Claude 5 deprecates temperature (400)
                if temperature is not None and "temperature" in str(exc).lower():
                    logger.info("model %s rejects temperature — retrying without it", model)
                    temperature = None
                    resp = await _create()
                else:
                    raise
            u = getattr(resp, "usage", None)
            if usage is not None and u is not None:
                usage.calls += 1
                usage.input += getattr(u, "input_tokens", 0) or 0
                usage.output += getattr(u, "output_tokens", 0) or 0
                usage.cache_read += getattr(u, "cache_read_input_tokens", 0) or 0
                usage.cache_write += getattr(u, "cache_creation_input_tokens", 0) or 0

            assistant_content: list[dict[str, Any]] = []
            tool_uses: list[Any] = []
            text_parts: list[str] = []
            for b in resp.content:
                if b.type == "text":
                    assistant_content.append({"type": "text", "text": b.text})
                    text_parts.append(b.text)
                elif b.type == "tool_use":
                    assistant_content.append(
                        {"type": "tool_use", "id": b.id, "name": b.name, "input": b.input})
                    tool_uses.append(b)
            messages.append({"role": "assistant", "content": assistant_content})

            if resp.stop_reason != "tool_use" or not tool_uses:
                dispatcher.summary = dispatcher.summary or (" ".join(text_parts).strip() or "Done.")
                break

            # Claude can request several tools in one turn → run them concurrently.
            async def _one(tu: Any) -> dict[str, Any]:
                args = tu.input if isinstance(tu.input, dict) else {}
                result = await self._run_tool(on_event, dispatcher, tu.name, args)
                return {"type": "tool_result", "tool_use_id": tu.id, "content": result,
                        "is_error": result.startswith(("ERROR", "REFUSED"))}

            results = await asyncio.gather(*(_one(tu) for tu in tool_uses))
            messages.append({"role": "user", "content": list(results)})

            if dispatcher.finished:
                break
        else:
            logger.info("codegen hit max steps (%d)", settings.codegen_max_steps)

        return steps


# Process-wide singleton.
codegen_agent = CodegenAgentService()
