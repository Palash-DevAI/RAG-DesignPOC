"""RAG knowledge-layer demo: prompt in, retrieved design direction out.

Shows the whole retrieval path without touching a sandbox or spending a token:

    prompt → sector → structure + skill pack + template → composed DESIGN DIRECTION

Usage:
    PYTHONPATH=src python -m scripts.rag_demo "a CRM for a solar installer"
    PYTHONPATH=src python -m scripts.rag_demo "a portfolio for a wedding photographer"
    PYTHONPATH=src python -m scripts.rag_demo --compare "a CRM for a solar installer"
    PYTHONPATH=src python -m scripts.rag_demo --list

``--compare`` prints today's random direction next to the retrieved one, which is
the clearest way to see the CRM fix: the random path offers scroll cinema to an
admin tool, the retrieved path has no scene axis at all.
"""

from __future__ import annotations

import argparse
import asyncio
import json

from n0_pipeline.knowledge.compose import compose_direction
from n0_pipeline.knowledge.store import knowledge_store

BOLD, DIM, CYAN, YEL, GRN, RED, RST = (
    "\033[1m", "\033[2m", "\033[36m", "\033[33m", "\033[32m", "\033[31m", "\033[0m",
)


def rule(title: str = "", ch: str = "─", width: int = 78) -> str:
    if not title:
        return DIM + ch * width + RST
    pad = width - len(title) - 3
    return f"{DIM}{ch * 2} {RST}{BOLD}{title}{RST} {DIM}{ch * max(pad, 0)}{RST}"


def show_inventory() -> None:
    snap = knowledge_store.debug_snapshot()
    print(rule("KNOWLEDGE BASE"))
    for key in ("structures", "skills", "templates"):
        items = snap[key]
        print(f"  {BOLD}{key:<11}{RST} {len(items):>2}  {DIM}{', '.join(items)}{RST}")
    print()


def run(prompt: str, signals: dict, compare: bool) -> int:
    if not knowledge_store.available:
        print(f"{RED}knowledge store unavailable — a build would fall back to random.{RST}")
        return 1

    sector = knowledge_store.resolve_sector(prompt, signals)
    parent = knowledge_store.parent_of(sector)
    skill = knowledge_store.skill(parent)

    print(rule("INPUT"))
    print(f"  prompt   {BOLD}{prompt}{RST}")
    if signals:
        print(f"  signals  {DIM}{json.dumps(signals)}{RST}")
    print()

    print(rule("RETRIEVAL"))
    print(f"  sector          {CYAN}{sector}{RST}")
    print(f"  parent          {CYAN}{parent}{RST}")
    pool = len(skill.scene_treatments) if skill else 0
    colour = GRN if pool == 0 and parent == "web_apps" else YEL
    print(f"  scene pool      {colour}{pool}{RST}"
          f"{DIM}  ← 0 means this family can never be given scroll cinema{RST}"
          if pool == 0 else f"  scene pool      {colour}{pool}{RST}")

    composed = asyncio.run(compose_direction(prompt, signals, sector=sector))
    if composed is None:
        print(f"{RED}  compose returned None — build would fall back to random.{RST}")
        return 1
    text, trace = composed
    print(f"  structure       {CYAN}{trace['structure']}{RST}")
    print(f"  skill pack      {CYAN}{trace['skill']}{RST}")
    print(f"  template        {CYAN}{trace['template']}{RST}")
    print(f"  sections        {DIM}{' → '.join(trace['sections'])}{RST}")
    print()

    print(rule("COMPOSED DESIGN DIRECTION (goes into the build prompt)"))
    print(text.strip())
    print()

    if compare:
        from n0_pipeline.agents.codegen.service import _design_direction

        print(rule("WITHOUT RAG — today's random direction", ch="═"))
        print(_design_direction().strip())
        print()
        print(rule())
        if parent == "web_apps":
            print(f"{YEL}Note the contrast:{RST} the random path offers a scene treatment and "
                  f"scroll-scrubbed\nmotion to an admin tool. The retrieved path has "
                  f"{BOLD}no scene axis at all{RST}.")
    return 0


def main() -> None:
    ap = argparse.ArgumentParser(description="Demo the knowledge-layer retrieval path.")
    ap.add_argument("prompt", nargs="?", default="", help="the build brief")
    ap.add_argument("--variant", default=None, help="design variant (warm/bold/minimal/…)")
    ap.add_argument("--business-type", default=None)
    ap.add_argument("--compare", action="store_true", help="also print the random direction")
    ap.add_argument("--list", action="store_true", help="show the knowledge base inventory")
    args = ap.parse_args()

    show_inventory()
    if args.list and not args.prompt:
        raise SystemExit(0)
    if not args.prompt:
        ap.error("give a prompt, or use --list")

    signals = {}
    if args.variant:
        signals["variant"] = args.variant
    if args.business_type:
        signals["business_type"] = args.business_type

    raise SystemExit(run(args.prompt, signals, args.compare))


if __name__ == "__main__":
    main()
