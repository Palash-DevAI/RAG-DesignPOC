"""Generate a detailed visual architecture-diagram PDF for the Prompt Engine.

Pure-Python (reportlab graphics) — draws real boxes/arrows, no system deps:
    python -m scripts.generate_diagram_pdf
Output: docs/PromptEngine_Diagram.pdf
"""

from __future__ import annotations

import math
from pathlib import Path

from reportlab.graphics.shapes import Drawing, Line, Polygon, Rect, String
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4, landscape
from reportlab.platypus import PageBreak, SimpleDocTemplate

# ── Palette ───────────────────────────────────────────────────────────────────
INK = colors.HexColor("#0f172a")
ACCENT = colors.HexColor("#2563eb")
GREEN = colors.HexColor("#15803d")
GREENBG = colors.HexColor("#dcfce7")
AMBER = colors.HexColor("#b45309")
AMBERBG = colors.HexColor("#fef3c7")
RED = colors.HexColor("#b91c1c")
REDBG = colors.HexColor("#fee2e2")
MUTED = colors.HexColor("#64748b")
GREENTX = colors.HexColor("#166534")
LIGHT = colors.HexColor("#eef2ff")
BLUEBG = colors.HexColor("#dbeafe")
GREY = colors.HexColor("#e2e8f0")
GREYTX = colors.HexColor("#475569")
WHITE = colors.white

DW, DH = 800.0, 540.0  # drawing canvas (landscape A4 minus margins)


def _y(top: float, h: float = 0.0) -> float:
    """Convert a top-down 'top' coordinate to reportlab bottom-up y."""
    return DH - top - h


def box(d, x, top, w, h, title, subs=None, fill=LIGHT, stroke=ACCENT,
        tcol=INK, scol=GREYTX, ts=9, ss=6.8, center=False, bold=True):
    y = _y(top, h)
    d.add(Rect(x, y, w, h, rx=5, ry=5, fillColor=fill, strokeColor=stroke, strokeWidth=1.1))
    anchor = "middle" if center else "start"
    tx = x + w / 2 if center else x + 7
    d.add(String(tx, y + h - ts - 4, title, fontName="Helvetica-Bold" if bold else "Helvetica",
                 fontSize=ts, fillColor=tcol, textAnchor=anchor))
    if subs:
        sy = y + h - ts - 4 - (ss + 7)  # first sub sits a clear gap below the title
        for i, s in enumerate(subs):
            d.add(String(tx, sy - i * (ss + 3.6), s,
                         fontName="Helvetica", fontSize=ss, fillColor=scol, textAnchor=anchor))


def label(d, x, top, text, size=14, col=INK, bold=True, center=False):
    d.add(String(x, _y(top), text, fontName="Helvetica-Bold" if bold else "Helvetica",
                 fontSize=size, fillColor=col, textAnchor="middle" if center else "start"))


def arrow(d, x1, top1, x2, top2, color=ACCENT, dashed=False, width=1.2, head=6, text=None):
    y1, y2 = _y(top1), _y(top2)
    ln = Line(x1, y1, x2, y2, strokeColor=color, strokeWidth=width)
    if dashed:
        ln.strokeDashArray = [3, 2]
    d.add(ln)
    ang = math.atan2(y2 - y1, x2 - x1)
    lx = x2 - head * math.cos(ang - math.radians(26))
    ly = y2 - head * math.sin(ang - math.radians(26))
    rx = x2 - head * math.cos(ang + math.radians(26))
    ry = y2 - head * math.sin(ang + math.radians(26))
    d.add(Polygon([x2, y2, lx, ly, rx, ry], fillColor=color, strokeColor=color))
    if text:
        d.add(String((x1 + x2) / 2 + 4, (y1 + y2) / 2 + 3, text, fontSize=6.5,
                     fillColor=color, textAnchor="start"))


# ════════════════════════════════════════════════════════════════════════════
# PAGE 1 — System context
# ════════════════════════════════════════════════════════════════════════════
def page_context() -> Drawing:
    d = Drawing(DW, DH)
    label(d, DW / 2, 16, "Prompt Engine — System Context", 16, INK, center=True)
    label(d, DW / 2, 34, "User → Prompt Engine → Router → Live Preview → Sandbox → Deploy",
          9, MUTED, bold=False, center=True)

    cx = 300.0          # centre column x-left
    cw = 250.0          # centre column width
    ccx = cx + cw / 2   # centre column centre

    # Centre vertical flow
    box(d, cx, 55, cw, 48, "CLIENT",
        ["Test console (/ui) · Swagger (/docs) · curl / frontend app"],
        fill=GREY, stroke=MUTED, center=True)
    arrow(d, ccx, 103, ccx, 120)

    box(d, cx, 120, cw, 64, "FastAPI API Gateway",
        ["POST /process · /seed · /health · /ui",
         "CORS · unified exception handlers",
         "Pydantic v2 request/response validation"], fill=BLUEBG, center=True)
    arrow(d, ccx, 184, ccx, 201)

    box(d, cx, 201, cw, 78, "PROMPT ENGINE  —  async pipeline",
        ["5 stages (detail on page 2):",
         "ingest → guardrails → classify",
         "→ enrich → trim",
         "orchestrated by pipeline.py"], fill=LIGHT, stroke=ACCENT, center=True)

    # guardrail block branch (to the left)
    box(d, 70, 214, 150, 52, "BLOCKED → 422",
        ["polite user message", "(injection / abuse)"], fill=REDBG, stroke=RED,
        tcol=RED, center=True)
    arrow(d, cx, 235, 220, 240, color=RED, text="guardrail")

    arrow(d, ccx, 279, ccx, 296)
    box(d, cx, 296, cw, 50, "HYDRATED PAYLOAD",
        ["system prompt + context map + messages + intent"], fill=GREENBG,
        stroke=GREEN, tcol=GREEN, center=True)
    arrow(d, ccx, 346, ccx, 363, color=GREEN)
    box(d, cx, 363, cw, 46, "ROUTER  (downstream — out of scope)",
        ["picks frontier model → generates app code"], fill=GREY, stroke=MUTED,
        tcol=GREYTX, center=True)

    # Right column — external dependencies (dashed connectors to pipeline)
    ex, ew = 600.0, 185.0
    label(d, ex, 200, "External services & stores", 9, MUTED, bold=True)
    deps = [
        ("OpenAI", ["Moderation API (free)", "gpt-4o-mini (tier-3)"], 214),
        ("Gemini", ["gemini-embedding-001", "(multilingual tier-2)"], 256),
        ("Postgres + pgvector", ["labeled_utterances + cache", "HNSW cosine index"], 298),
        ("Redis", ["result + embedding cache", "secure secret vault"], 340),
        ("Langfuse", ["versioned system prompts", "(local-file fallback)"], 382),
    ]
    for name, subs, top in deps:
        box(d, ex, top, ew, 36, name, subs, fill=WHITE, stroke=ACCENT, ts=8, ss=6.2)
        arrow(d, cx + cw, 240, ex, top + 18, color=ACCENT, dashed=True, width=0.9, head=5)

    # Left column — cross-cutting
    box(d, 70, 296, 150, 64, "Cross-cutting",
        ["config (pydantic-settings)", "graceful fallbacks", "SHA-256 cache key",
         "language detection"], fill=WHITE, stroke=MUTED, ts=8, ss=6.2)

    label(d, 70, 470, "Solid arrows = request flow   ·   Dashed = calls to external services   ·   "
          "Red = blocked path", 7.5, MUTED, bold=False)
    return d


# ════════════════════════════════════════════════════════════════════════════
# PAGE 2 — Detailed pipeline
# ════════════════════════════════════════════════════════════════════════════
def page_pipeline() -> Drawing:
    d = Drawing(DW, DH)
    label(d, DW / 2, 16, "Prompt Engine — Detailed Pipeline (5 stages)", 16, INK, center=True)

    sx, sw = 70.0, 430.0      # stage column
    tx, tw = 540.0, 245.0     # tech/external column
    scx = sx + sw / 2

    stages = [
        ("1 · INGEST  (ingest.py)",
         ["ftfy.fix_text — repair encoding/mojibake",
          "unicodedata NFKC — block homoglyph smuggling",
          "SHA-256 → prompt_hash (cache key) · language detect"],
         "ftfy · unicodedata · hashlib", LIGHT, 46),
        ("2 · GUARDRAILS  (guardrails.py)  — can BLOCK",
         ["A. injection / jailbreak detection",
          "B. content moderation (semantic, multilingual)",
          "C. mask PII + secrets → secure vault"],
         "OpenAI Moderation · Presidio + regex · Redis vault", BLUEBG, 142),
        ("3 · CLASSIFY  (classifier.py)  — 3-tier cascade",
         ["T1 heuristics (slash + verb regex, <1ms)",
          "T2 pgvector cosine ≤ 0.35 (5–15ms)",
          "T3 gpt-4o-mini strict JSON (200–500ms)"],
         "Gemini/OpenAI embeddings · pgvector · gpt-4o-mini · Redis", LIGHT, 238),
        ("4 · ENRICH  (enrichment.py)  — Hydration Pattern",
         ["Tree-sitter AST → class/fn signatures",
          "elide bodies (...) — ~70% fewer tokens",
          "compose system prompt: persona + rules"],
         "Tree-sitter · Langfuse (local fallback)", LIGHT, 334),
        ("5 · TRIM  (trimmer.py)  — token gatekeeper",
         ["tiktoken counts system/context/history/user",
          "keep tool-call + tool-response as one unit",
          "sliding window: drop oldest, never split pairs"],
         "tiktoken", LIGHT, 430),
    ]
    for title, subs, tech, fill, top in stages:
        stroke = RED if title.startswith("2") else ACCENT
        box(d, sx, top, sw, 78, title, subs, fill=(REDBG if title.startswith("2") else fill),
            stroke=stroke, ts=9, ss=6.9)
        # tech / external box on the right, aligned with stage
        box(d, tx, top + 16, tw, 46, "uses", [tech], fill=WHITE, stroke=MUTED,
            ts=7.5, scol=GREENTX, ss=6.6)
        arrow(d, sx + sw, top + 39, tx, top + 39, color=MUTED, dashed=True, width=0.8, head=5)

    # down arrows between stages
    for top in (124, 220, 316, 412):
        arrow(d, scx, top, scx, top + 18)

    # output
    arrow(d, scx, 508, scx, 524, color=GREEN)
    label(d, scx, 534, "→ Hydrated payload to Router", 9, GREEN, bold=True, center=True)
    return d


# ════════════════════════════════════════════════════════════════════════════
# PAGE 3 — Data stores & deployment
# ════════════════════════════════════════════════════════════════════════════
def page_deploy() -> Drawing:
    d = Drawing(DW, DH)
    label(d, DW / 2, 16, "Prompt Engine — Data Stores & Scaling Topology", 16, INK, center=True)

    # Deployment topology (left)
    label(d, 60, 50, "Deployment / scaling", 10, ACCENT, bold=True)
    box(d, 60, 64, 200, 36, "Frontend / clients", None, fill=GREY, stroke=MUTED, center=True)
    arrow(d, 160, 100, 160, 116)
    box(d, 60, 116, 200, 36, "Load balancer (Cloudflare)", None, fill=BLUEBG, center=True)
    arrow(d, 160, 152, 160, 168)
    box(d, 30, 168, 120, 44, "API worker 1", ["FastAPI (stateless)"], fill=LIGHT, ts=8, ss=6.2, center=True)
    box(d, 170, 168, 120, 44, "API worker N", ["horizontal autoscale"], fill=LIGHT, ts=8, ss=6.2, center=True)
    arrow(d, 90, 212, 150, 250, dashed=True, width=0.9, head=5)
    arrow(d, 230, 212, 200, 250, dashed=True, width=0.9, head=5)
    box(d, 90, 250, 180, 40, "Shared backends", ["Postgres+pgvector · Redis"], fill=GREENBG,
        stroke=GREEN, ts=8, ss=6.4, center=True)
    label(d, 60, 320, "Stateless workers + shared Redis/Postgres →", 7.5, MUTED, bold=False)
    label(d, 60, 332, "scales horizontally to ~10–50k concurrent.", 7.5, MUTED, bold=False)

    # Data stores (right)
    label(d, 430, 50, "Data model & cache", 10, ACCENT, bold=True)
    box(d, 430, 64, 330, 86, "Postgres + pgvector",
        ["labeled_utterances(id, utterance, intent, persona_ref, embedding[1536])",
         "prompt_cache(id, prompt_hash, intent, payload, embedding[1536])",
         "HNSW cosine index (m=16, ef_construction=64)",
         "init_db(): CREATE EXTENSION vector + tables + indexes"],
        fill=WHITE, stroke=ACCENT, ts=9, ss=6.6)
    box(d, 430, 170, 330, 70, "Redis  (optional → in-process fallback)",
        ["result cache:  prompt_hash → EngineResponse",
         "embedding cache:  text-hash → vector",
         "secure vault:  vault_id → {placeholder: secret} (TTL)"],
        fill=WHITE, stroke=RED, tcol=RED, ts=9, ss=6.6)
    box(d, 430, 260, 330, 64, "Token & cost levers",
        ["AST elision shrinks downstream context ~70%",
         "cache turns repeat prompts into ~0ms / $0",
         "cheap cascade keeps LLM calls to ~10–15% of requests"],
        fill=AMBERBG, stroke=AMBER, tcol=AMBER, ts=9, ss=6.6)

    label(d, 60, 470, "Gateway ≈ <1% of total LLM spend; it exists to shrink the EXPENSIVE "
          "downstream generation bill.", 8, MUTED, bold=False)
    return d


def build():
    out = Path(__file__).resolve().parent.parent / "docs" / "PromptEngine_Diagram.pdf"
    out.parent.mkdir(exist_ok=True)
    doc = SimpleDocTemplate(
        str(out), pagesize=landscape(A4),
        leftMargin=20, rightMargin=20, topMargin=20, bottomMargin=20,
        title="Prompt Engine — Architecture Diagram",
    )
    story = []
    for i, page in enumerate((page_context(), page_pipeline(), page_deploy())):
        page.hAlign = "CENTER"
        story.append(page)
        if i < 2:
            story.append(PageBreak())
    doc.build(story)
    print(f"Wrote {out}")


if __name__ == "__main__":
    build()
