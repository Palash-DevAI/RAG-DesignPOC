"""Design-brief extraction (UX Rule Set 1).

For BUILD/MODIFY intents, read the user's prompt and extract the five generation
signals — business type, tone (→ variant), audience, scale, and any concrete
details — so the Router generates a specific, on-brand page instead of a generic
one. Pre-resolves the visual ``variant`` from the tone words here so the Router
doesn't have to guess.

Small/cheap: one gpt-4o-mini call with a strict JSON schema. Fail-open — on any
error it returns a minimal brief (variant=minimal, no clarification) so a build is
never blocked by this stage.
"""

from __future__ import annotations

import json
import logging

from n0_pipeline.config import get_settings
from n0_pipeline.gateway.model_gateway import get_engine_chat
from n0_pipeline.contracts.engine import BusinessScale, DesignSignals, Variant
from n0_pipeline.prompt_engine.clarify.sectors import SECTOR_SPECS, sector_catalog

logger = logging.getLogger("prompt_engine.signals")

_SIGNALS_SCHEMA = {
    "name": "design_signals",
    "strict": True,
    "schema": {
        "type": "object",
        "additionalProperties": False,
        "properties": {
            "business_type": {"type": "string"},
            # Sector rides along on a call we already make, so it costs no extra
            # latency or tokens and inherits this call's multilingual handling.
            "sector": {"type": ["string", "null"], "enum": [*SECTOR_SPECS, None]},
            "variant": {
                "type": "string",
                "enum": [v.value for v in Variant],
            },
            "tone_words": {"type": "array", "items": {"type": "string"}},
            "audience": {"type": ["string", "null"]},
            "scale": {"type": ["string", "null"], "enum": ["solo", "small", "growing", None]},
            "business_name": {"type": ["string", "null"]},
            "location": {"type": ["string", "null"]},
            "tagline": {"type": ["string", "null"]},
            "products": {"type": "array", "items": {"type": "string"}},
            "accent_color": {"type": ["string", "null"]},
            "needs_clarification": {"type": "boolean"},
            "clarifying_question": {"type": ["string", "null"]},
        },
        "required": [
            "business_type", "sector", "variant", "tone_words", "audience", "scale",
            "business_name", "location", "tagline", "products", "accent_color",
            "needs_clarification", "clarifying_question",
        ],
    },
}

_SYSTEM = (
    "You are the design-brief extractor for an AI website builder. Read the user's "
    "request (which may be in ANY language, including romanized Hindi/Tamil/Hinglish) "
    "and extract the signals that decide how the page should look and read.\n\n"
    "SECTOR — place the request in exactly one of these, by what is being BUILT, not by "
    "the industry it serves. A booking tool for a salon is 'booking_scheduling', not a "
    "salon website. A photo gallery is 'portfolio'. Use null only when the request gives "
    "no hint of what kind of thing to build:\n"
    + sector_catalog()
    + "\n\nVARIANT — pick the single best visual personality from the tone/adjectives:\n"
    "- warm: handmade, artisan, craft, natural, organic, cozy, heritage, story-led\n"
    "- bold: streetwear, drop, exclusive, hype, urban, fierce, statement\n"
    "- minimal: clean, luxury, premium, refined, elegant, timeless, understated\n"
    "- playful: kids, fun, colorful, cheerful, friendly, cute, whimsical, vibrant\n"
    "- professional: corporate, clinic, law, finance, medical, consulting, formal\n"
    "If no tone signal is present, use 'minimal'.\n\n"
    "SCALE — 'solo' (solo maker / first-time seller), 'small' (small business), "
    "'growing' (established/growing brand). Null if unstated.\n\n"
    "DETAILS — capture only what the user actually stated: business_name, location, "
    "tagline (verbatim), products, accent_color. Use null / empty arrays otherwise. "
    "Do NOT invent details.\n\n"
    "CLARIFICATION — set needs_clarification=true ONLY when the business type is "
    "genuinely unclear AND the prompt is too thin to build something specific (e.g. "
    "'make me a website' with no hint of what for). When true, write ONE short "
    "clarifying_question in the USER'S OWN LANGUAGE, e.g. 'What do you sell or offer, "
    "and who is it for?'. If you can reasonably infer the business type, set it false "
    "and ask nothing.\n\n"
    "Return strict JSON."
)


class SignalExtractionService:
    """Extracts a DesignSignals brief from a build prompt via gpt-4o-mini."""

    def __init__(self) -> None:
        self._settings = get_settings()
        self._client, self._chat_model = get_engine_chat()

    async def extract(self, text: str) -> DesignSignals:
        if not text.strip():
            return DesignSignals(business_type="unclear")
        try:
            resp = await self._client.chat.completions.create(
                model=self._chat_model,
                messages=[
                    {"role": "system", "content": _SYSTEM},
                    {"role": "user", "content": text},
                ],
                response_format={"type": "json_schema", "json_schema": _SIGNALS_SCHEMA},
                temperature=0.0,
            )
            data = json.loads(resp.choices[0].message.content or "{}")
        except Exception as exc:  # noqa: BLE001 — fail-open, never block a build
            logger.warning("Signal extraction failed (fail-open): %s", exc)
            return DesignSignals(business_type="unclear")

        try:
            variant = Variant(data.get("variant") or "minimal")
        except ValueError:
            variant = Variant.MINIMAL
        scale_raw = data.get("scale")
        try:
            scale = BusinessScale(scale_raw) if scale_raw else None
        except ValueError:
            scale = None
        concern = (data.get("clarifying_question") or "").strip() or None
        # Only accept a sector the taxonomy actually defines; a hallucinated key would
        # silently route the build to the wrong structure.
        sector_raw = data.get("sector")
        sector = sector_raw if sector_raw in SECTOR_SPECS else None
        return DesignSignals(
            business_type=data.get("business_type") or "unclear",
            sector=sector,
            variant=variant,
            tone_words=data.get("tone_words") or [],
            audience=(data.get("audience") or None),
            scale=scale,
            business_name=(data.get("business_name") or None),
            location=(data.get("location") or None),
            tagline=(data.get("tagline") or None),
            products=data.get("products") or [],
            accent_color=(data.get("accent_color") or None),
            needs_clarification=bool(data.get("needs_clarification")),
            clarifying_question=concern if data.get("needs_clarification") else None,
        )

    @staticmethod
    def to_brief(signals: DesignSignals) -> str:
        """Render the signals as a compact 'design brief' block for the system prompt."""
        lines: list[str] = [
            "## Design brief for THIS build (use it — do not generate generically)",
            f"- Business type: {signals.business_type}",
            f"- Variant (apply its full color/font/shape/copy rules): {signals.variant.value}",
        ]
        if signals.tone_words:
            lines.append(f"- Tone words detected: {', '.join(signals.tone_words)}")
        if signals.audience:
            lines.append(f"- Audience: {signals.audience}")
        if signals.scale:
            lines.append(f"- Scale: {signals.scale.value}")
        if signals.business_name:
            lines.append(f"- Business name (use in hero, nav, title, footer): {signals.business_name}")
        if signals.tagline:
            lines.append(f"- Tagline (use verbatim in hero): {signals.tagline}")
        if signals.products:
            lines.append(f"- Products (use real names in the grid): {', '.join(signals.products)}")
        if signals.location:
            lines.append(f"- Location (use in footer/about): {signals.location}")
        if signals.accent_color:
            lines.append(f"- Accent color (override variant default): {signals.accent_color}")
        return "\n".join(lines)
