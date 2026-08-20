"""Detailed end-to-end flowchart of the POC (engine + Router) as a single-page PDF.

    python -m scripts.generate_flowchart_pdf
Output: docs/PromptEngine_Flowchart.pdf
"""

from __future__ import annotations

import math
from pathlib import Path

from reportlab.graphics.shapes import Drawing, Line, Polygon, Rect, String
from reportlab.lib import colors
from reportlab.platypus import SimpleDocTemplate

# ── Palette ───────────────────────────────────────────────────────────────────
INK = colors.HexColor("#0f172a")
ACCENT = colors.HexColor("#2563eb")
PURPLE = colors.HexColor("#6d5efc")
GREEN = colors.HexColor("#15803d")
GREENBG = colors.HexColor("#dcfce7")
AMBER = colors.HexColor("#b45309")
AMBERBG = colors.HexColor("#fef3c7")
RED = colors.HexColor("#b91c1c")
REDBG = colors.HexColor("#fee2e2")
MUTED = colors.HexColor("#64748b")
GREYTX = colors.HexColor("#475569")
LIGHT = colors.HexColor("#eef2ff")
BLUEBG = colors.HexColor("#dbeafe")
PURPBG = colors.HexColor("#ede9fe")
GREY = colors.HexColor("#e5e7eb")
WHITE = colors.white

DW, DH = 840.0, 1330.0
SX, SW = 150.0, 360.0          # spine column
SCX = SX + SW / 2              # spine centre
RX, RW = 560.0, 250.0          # right outcome column


def _y(top, h=0.0):
    return DH - top - h


def box(d, x, top, w, h, title, subs=None, fill=LIGHT, stroke=ACCENT,
        tcol=INK, scol=GREYTX, ts=10, ss=7.2, center=True):
    y = _y(top, h)
    d.add(Rect(x, y, w, h, rx=6, ry=6, fillColor=fill, strokeColor=stroke, strokeWidth=1.2))
    anchor = "middle" if center else "start"
    tx = x + w / 2 if center else x + 8
    d.add(String(tx, y + h - ts - 5, title, fontName="Helvetica-Bold", fontSize=ts,
                 fillColor=tcol, textAnchor=anchor))
    if subs:
        sy = y + h - ts - 5 - (ss + 6)
        for i, s in enumerate(subs):
            d.add(String(tx, sy - i * (ss + 3.4), s, fontName="Helvetica", fontSize=ss,
                         fillColor=scol, textAnchor=anchor))


def diamond(d, cx, top, w, h, title, sub=None, fill=AMBERBG, stroke=AMBER, tcol=INK, ts=9):
    yt, ym, yb = _y(top), _y(top + h / 2), _y(top + h)
    d.add(Polygon([cx, yt, cx + w / 2, ym, cx, yb, cx - w / 2, ym],
                  fillColor=fill, strokeColor=stroke, strokeWidth=1.2))
    d.add(String(cx, ym + (4 if sub else -3), title, fontName="Helvetica-Bold",
                 fontSize=ts, fillColor=tcol, textAnchor="middle"))
    if sub:
        d.add(String(cx, ym - ts + 1, sub, fontName="Helvetica", fontSize=7,
                     fillColor=GREYTX, textAnchor="middle"))


def arrow(d, x1, top1, x2, top2, color=ACCENT, dashed=False, width=1.3, head=6.5, text=None, tcol=None):
    y1, y2 = _y(top1), _y(top2)
    ln = Line(x1, y1, x2, y2, strokeColor=color, strokeWidth=width)
    if dashed:
        ln.strokeDashArray = [3, 2]
    d.add(ln)
    ang = math.atan2(y2 - y1, x2 - x1)
    lx, ly = x2 - head * math.cos(ang - math.radians(26)), y2 - head * math.sin(ang - math.radians(26))
    rx, ry = x2 - head * math.cos(ang + math.radians(26)), y2 - head * math.sin(ang + math.radians(26))
    d.add(Polygon([x2, y2, lx, ly, rx, ry], fillColor=color, strokeColor=color))
    if text:
        d.add(String((x1 + x2) / 2 + 4, (y1 + y2) / 2 + 3, text, fontName="Helvetica-Bold",
                     fontSize=7, fillColor=tcol or color, textAnchor="start"))


def label(d, x, top, text, size=15, col=INK, bold=True, center=False):
    d.add(String(x, _y(top), text, fontName="Helvetica-Bold" if bold else "Helvetica",
                 fontSize=size, fillColor=col, textAnchor="middle" if center else "start"))


def build_drawing() -> Drawing:
    d = Drawing(DW, DH)
    label(d, DW / 2, 22, "Prompt Engine + Router — End-to-End POC Flow", 17, INK, center=True)
    label(d, DW / 2, 40, "User → Prompt Engine (5 stages) → Router (generation) → Live Preview",
          9.5, MUTED, bold=False, center=True)

    # ── Spine nodes ────────────────────────────────────────────────────────────
    box(d, SX, 58, SW, 50, "① USER / FRONTEND  (/ui)",
        ["types prompt + picks provider →  POST /api/v1/engine/build"], fill=GREY, stroke=MUTED)
    arrow(d, SCX, 108, SCX, 122)

    diamond(d, SCX, 122, 240, 52, "Pydantic v2 valid?", "request schema")
    arrow(d, SCX + 120, 148, RX, 150, color=RED, text="no")
    box(d, RX, 128, RW, 44, "422 validation_error", ["field-level JSON diagnostics"],
        fill=REDBG, stroke=RED, tcol=RED, ts=9, ss=6.8)
    arrow(d, SCX, 174, SCX, 188, text="yes", tcol=GREEN)

    box(d, SX, 188, SW, 64, "②  INGEST  (ingest.py)",
        ["ftfy repair · unicodedata NFKC (anti-homoglyph)",
         "SHA-256 → prompt_hash · language detection"], fill=LIGHT)
    arrow(d, SCX, 252, SCX, 266)

    diamond(d, SCX, 266, 240, 52, "Cache hit?", "Redis prompt_hash")
    arrow(d, SCX + 120, 292, RX, 294, color=GREEN, text="yes")
    box(d, RX, 272, RW, 44, "Return cached response", ["served in ~0 ms (skip pipeline)"],
        fill=GREENBG, stroke=GREEN, tcol=GREEN, ts=9, ss=6.8)
    arrow(d, SCX, 318, SCX, 332, text="miss", tcol=MUTED)

    box(d, SX, 332, SW, 60, "③a  GUARDRAILS — local (sync)",
        ["injection regex (English) · mask PII + secrets",
         "Aadhaar/PAN/+91 · sk-…/JWT/JDBC → secure vault"], fill=REDBG, stroke=RED)
    arrow(d, SCX, 392, SCX, 406)

    box(d, SX, 406, SW, 70, "③b  GUARDRAILS — concurrent (async gather)",
        ["moderation (OpenAI) || safety screen (gpt-4o-mini)",
         "|| embedding (Gemini) || vault store (Redis)",
         "→ injection score · content advisory (soft)"], fill=REDBG, stroke=RED)
    arrow(d, SCX, 476, SCX, 490)

    diamond(d, SCX, 490, 300, 58, "BLOCKED?", "injection ≥ 0.5  OR  moderation flag")
    arrow(d, SCX + 150, 519, RX, 520, color=RED, text="yes")
    box(d, RX, 496, RW, 50, "422 guardrail_blocked", ["polite user message", "technical reason → logs"],
        fill=REDBG, stroke=RED, tcol=RED, ts=9, ss=6.8)
    arrow(d, SCX, 548, SCX, 562, text="safe (advisory carried on)", tcol=GREEN)

    box(d, SX, 562, SW, 80, "④  CLASSIFY — 3-tier cascade (classifier.py)",
        ["T1 heuristics: slash + verb regex  (<1 ms)",
         "↓ miss → T2 pgvector cosine ≤ 0.35  (HNSW, 5–15 ms)",
         "↓ miss → T3 gpt-4o-mini strict JSON  (multilingual)",
         "⇒ intent + confidence + language"], fill=PURPBG, stroke=PURPLE)
    arrow(d, SCX, 642, SCX, 656)

    box(d, SX, 656, SW, 66, "⑤  ENRICH — Hydration (enrichment.py)",
        ["Tree-sitter AST: signatures kept, bodies elided (...)",
         "compose system prompt: persona + rules + safety + advisory"], fill=LIGHT)
    arrow(d, SCX, 722, SCX, 736)

    box(d, SX, 736, SW, 62, "⑥  TRIM — token gatekeeper (trimmer.py)",
        ["tiktoken budget · never split tool-call + response pair",
         "⇒ HydratedPayload (system · context · messages · intent)"], fill=LIGHT)
    arrow(d, SCX, 798, SCX, 814, color=GREEN, width=1.6, text="payload → Router", tcol=GREEN)

    # ── Router ───────────────────────────────────────────────────────────────
    box(d, SX, 814, SW, 70, "⑦  ROUTER  (router_service.py)",
        ["pick provider: OpenAI gpt-4o  /  Gemini 2.5-flash",
         "system = N0 base + engine prompt + build directive",
         "(provider-agnostic, versioned prompt file)"], fill=BLUEBG, stroke=ACCENT)
    arrow(d, SCX, 884, SCX, 898)

    diamond(d, SCX, 898, 280, 56, "Code intent?", "BUILD / MODIFY / DEBUG")
    arrow(d, SCX + 140, 926, RX, 928, color=AMBER, text="no")
    box(d, RX, 904, RW, 48, "Conversational answer", ["QUESTION / CHAT → text reply"],
        fill=AMBERBG, stroke=AMBER, tcol=AMBER, ts=9, ss=6.8)
    arrow(d, SCX, 954, SCX, 968, text="yes", tcol=GREEN)

    box(d, SX, 968, SW, 60, "⑧  GENERATE  (gpt-4o / gemini-2.5-flash)",
        ["single self-contained index.html (Tailwind CDN, SEO)",
         "extract largest html block + one-line summary"], fill=BLUEBG, stroke=ACCENT)
    arrow(d, SCX, 1028, SCX, 1042)

    box(d, SX, 1042, SW, 50, "⑨  BuildResponse",
        ["engine analysis + Router output (html / answer)"], fill=GREY, stroke=MUTED)
    arrow(d, SCX, 1092, SCX, 1106, color=GREEN, width=1.6)

    box(d, SX, 1106, SW, 64, "⑩  FRONTEND",
        ["live preview iframe (Preview / Code · device toggle)",
         "thinking indicator while building · project saved (localStorage)"],
        fill=GREENBG, stroke=GREEN, tcol=GREEN)

    # ── Legends ────────────────────────────────────────────────────────────────
    box(d, RX, 600, RW, 150, "Models & Infrastructure",
        ["ENGINE (small / cheap):",
         "· gpt-4o-mini — classify T3 + injection",
         "· gemini-embedding-001 — tier-2",
         "· omni-moderation-latest (free)",
         "",
         "ROUTER (stronger):",
         "· gpt-4o  /  gemini-2.5-flash",
         "",
         "INFRA: Postgres+pgvector (HNSW),",
         "Redis (cache+vault), Tree-sitter,",
         "tiktoken, Langfuse→local prompts"],
        fill=WHITE, stroke=MUTED, tcol=INK, scol=GREYTX, ts=10, ss=7.4, center=False)

    box(d, RX, 770, RW, 120, "Legend",
        ["rounded box = process stage",
         "diamond = decision / branch",
         "red    = guardrail / stop path",
         "purple = classification",
         "blue   = Router / generation",
         "green  = success / output",
         "dashed = (calls run concurrently)"],
        fill=WHITE, stroke=MUTED, tcol=INK, scol=GREYTX, ts=10, ss=7.4, center=False)

    return d


def build():
    out = Path(__file__).resolve().parent.parent / "docs" / "PromptEngine_Flowchart.pdf"
    out.parent.mkdir(exist_ok=True)
    doc = SimpleDocTemplate(
        str(out), pagesize=(DW + 64, DH + 64),
        leftMargin=18, rightMargin=18, topMargin=18, bottomMargin=18,
        title="Prompt Engine — End-to-End Flowchart",
    )
    dr = build_drawing()
    dr.hAlign = "CENTER"
    doc.build([dr])
    print(f"Wrote {out}")


if __name__ == "__main__":
    build()
