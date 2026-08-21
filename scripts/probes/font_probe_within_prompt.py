"""Probe: how much does TYPOGRAPHY vary across repeated builds of one prompt?

Typography is never specified in our design brief — the model picks a theme preset
while writing code, and the preset binds --font-display. This isolates that single
decision: real prompt → real retrieval → real build model → "which preset + fonts?".

It is a PROXY. In a real build the model chooses a theme while juggling imports, SSR
and component APIs; here it chooses with nothing else to think about. Treat the spread
as an optimistic upper bound on variety: if it is narrow here, it will not be wider in
a real build.

Result logged 2026-08-21: 8/8 runs identical (theme-editorial / Fraunces / Plus Jakarta
Sans). See docs/superpowers/findings/2026-08-21-typography-ceiling.md.

Usage:
    PYTHONPATH=src python -m scripts.probes.font_probe_within_prompt
"""

from __future__ import annotations

import asyncio
import collections
import json

from n0_pipeline.gateway.model_gateway import get_anthropic_bedrock_client
from n0_pipeline.knowledge.compose import compose_direction

PROMPT = (
    "Make me a beautiful photo gallery website that has state of the art animations, "
    "text and gallery effects and also some parallax and animations"
)
SIGNALS = {"sector": "portfolio", "variant": "minimal",
           "tone_words": ["beautiful", "animated", "state of the art"]}
MODEL = "global.anthropic.claude-sonnet-5"
N = 8

# Exactly what the boilerplate offers today.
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


async def one(client, direction: str) -> dict | None:
    resp = await client.messages.create(
        model=MODEL, max_tokens=300,
        system=[{"type": "text", "text": SYSTEM}],
        messages=[{"role": "user",
                   "content": f"BUILD REQUEST:\n{PROMPT}\n\nART DIRECTION:\n{direction}"}],
    )
    txt = "".join(getattr(b, "text", "") for b in resp.content).strip()
    txt = txt[txt.find("{"): txt.rfind("}") + 1]
    try:
        return json.loads(txt)
    except Exception:
        return None


async def main() -> None:
    client = get_anthropic_bedrock_client()
    results = []
    for i in range(N):
        # Recomposed each time: the random axes genuinely differ per run.
        composed = await compose_direction(PROMPT, SIGNALS)
        direction = composed[0].split("APP STRUCTURE")[0].strip() if composed else "(none)"
        r = await one(client, direction)
        if r:
            results.append(r)
            print(f"  run {i+1}: {r['preset']:<16} dark={str(r['dark']):<6} "
                  f"display={r['display_font']:<16} body={r['body_font']}")

    print(f"\n{'=' * 62}\nDISTRIBUTION over {len(results)} runs")
    for field in ("preset", "display_font", "body_font"):
        counts = collections.Counter(r[field] for r in results)
        uniq = len(counts)
        print(f"  {field:<13} {uniq} distinct  {dict(counts)}")
    combos = collections.Counter(
        (r["preset"], r["dark"], r["display_font"], r["body_font"]) for r in results
    )
    print(f"  {'full identity':<13} {len(combos)} distinct out of {len(results)} runs")


asyncio.run(main())
