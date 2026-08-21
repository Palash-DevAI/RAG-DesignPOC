"""Probe: does TYPOGRAPHY vary ACROSS different business types?

The first probe showed zero within-prompt variance (8/8 identical for one photo-
gallery prompt). This asks the real question: if a bakery, a law firm and a fintech
all ask for a site, do they land on different presets — or does the whole catalogue
collapse onto one or two identities regardless of what's being built?

Same method as font_probe_within_prompt.py: real prompt -> real retrieval -> real
build model, asked only "which preset + fonts?", nothing else to think about. A
proxy, and an optimistic upper bound on variety for the reasons noted there.

Result logged 2026-08-21: 15/15 calls agreed with their own repeat; the 8 requests
collapsed onto 4 presets, 3 display fonts, and 1 body font (structurally forced —
there is only one --font-body definition in styles.css). See
docs/superpowers/findings/2026-08-21-typography-ceiling.md.

Usage:
    PYTHONPATH=src python -m scripts.probes.font_probe_cross_sector
"""

from __future__ import annotations

import asyncio
import collections
import json

from n0_pipeline.gateway.model_gateway import get_anthropic_bedrock_client
from n0_pipeline.knowledge.compose import compose_direction

MODEL = "global.anthropic.claude-sonnet-5"
RUNS_PER_PROMPT = 2  # within-prompt variance already shown ~0; this just confirms it holds

# Deliberately spans distinct sectors AND tones, so this measures whether the model
# uses the whole catalogue, not just re-tests the gallery prompt.
CASES = [
    ("photo gallery", "Make me a beautiful photo gallery website with parallax and animations",
     {"sector": "portfolio", "variant": "minimal", "tone_words": ["beautiful", "animated"]}),
    ("law firm", "A landing page for a corporate law firm, serious and trustworthy",
     {"sector": "landing_page", "variant": "professional", "tone_words": ["serious", "formal", "corporate"]}),
    ("fintech SaaS", "A homepage for a fintech SaaS product for startup founders",
     {"sector": "startup_homepage", "variant": "professional", "tone_words": ["modern", "clean", "trustworthy"]}),
    ("artisan bakery", "A landing page for a cozy artisan bakery, warm and handmade",
     {"sector": "landing_page", "variant": "warm", "tone_words": ["warm", "handmade", "cozy", "rustic"]}),
    ("streetwear brand", "An online store for a bold streetwear clothing brand",
     {"sector": "ecommerce_india", "variant": "bold", "tone_words": ["bold", "edgy", "urban", "loud"]}),
    ("yoga studio", "A calm minimal landing page for a yoga and wellness studio",
     {"sector": "landing_page", "variant": "minimal", "tone_words": ["calm", "minimal", "serene", "gentle"]}),
    ("solar CRM", "A CRM for a solar installer to track leads and deals",
     {"sector": "crm", "variant": "professional", "tone_words": ["efficient", "clean", "organized"]}),
    ("kids education", "A playful colorful platform for a kids' education app",
     {"sector": "landing_page", "variant": "playful", "tone_words": ["playful", "fun", "colorful", "friendly"]}),
]

SYSTEM = """You are a senior design engineer choosing the visual identity for a website
build in a TanStack Start + Tailwind v4 boilerplate.

Theme presets available on <html> (each binds --font-display):
  theme-saas       -> Space Grotesk
  theme-midnight   -> Space Grotesk
  theme-editorial  -> Fraunces
  theme-organic    -> Fraunces
  theme-mono       -> Syne
Add `dark` for dark mode. --font-body is 'Plus Jakarta Sans' globally.
Fonts loaded: Space Grotesk, Plus Jakarta Sans, Fraunces, Instrument Serif, Syne,
JetBrains Mono.

Given the build request and its art direction, choose the identity you would ship.
Return STRICT JSON only:
{"preset": "...", "dark": true|false, "display_font": "...", "body_font": "..."}"""


async def one(client, prompt: str, direction: str) -> dict | None:
    resp = await client.messages.create(
        model=MODEL, max_tokens=300,
        system=[{"type": "text", "text": SYSTEM}],
        messages=[{"role": "user",
                   "content": f"BUILD REQUEST:\n{prompt}\n\nART DIRECTION:\n{direction}"}],
    )
    txt = "".join(getattr(b, "text", "") for b in resp.content).strip()
    txt = txt[txt.find("{"): txt.rfind("}") + 1]
    try:
        return json.loads(txt)
    except Exception:
        return None


async def main() -> None:
    client = get_anthropic_bedrock_client()
    rows = []
    for label, prompt, signals in CASES:
        for _ in range(RUNS_PER_PROMPT):
            composed = await compose_direction(prompt, signals)
            direction = composed[0].split("APP STRUCTURE")[0].strip() if composed else "(none)"
            r = await one(client, prompt, direction)
            if r:
                rows.append((label, r))
                print(f"  {label:<18} preset={r['preset']:<16} dark={str(r['dark']):<6} "
                      f"display={r['display_font']:<16} body={r['body_font']}")

    print(f"\n{'=' * 70}\nPER-CASE preset (both runs)")
    for label, prompt, signals in CASES:
        presets = [r["preset"] for lbl, r in rows if lbl == label]
        agree = "consistent" if len(set(presets)) == 1 else "DISAGREES between its own 2 runs"
        print(f"  {label:<18} {presets}  ({agree})")

    print(f"\n{'=' * 70}\nACROSS-PROMPT distribution over {len(rows)} calls, {len(CASES)} distinct requests")
    for field in ("preset", "display_font"):
        counts = collections.Counter(r[field] for _, r in rows)
        print(f"  {field:<13} {len(counts)} distinct  {dict(counts)}")
    body = collections.Counter(r["body_font"] for _, r in rows)
    print(f"  {'body_font':<13} {len(body)} distinct  {dict(body)}")


asyncio.run(main())
