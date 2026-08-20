"""Generate the Prompt Engine architecture & design PDF.

Pure-Python (reportlab) so it runs anywhere with no system dependencies:
    python -m scripts.generate_pdf
Output: docs/PromptEngine_Architecture.pdf
"""

from __future__ import annotations

from pathlib import Path

from reportlab.lib import colors
from reportlab.lib.enums import TA_CENTER, TA_LEFT
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import cm, mm
from reportlab.platypus import (
    HRFlowable,
    ListFlowable,
    ListItem,
    PageBreak,
    Paragraph,
    SimpleDocTemplate,
    Spacer,
    Table,
    TableStyle,
)

# ── Palette ───────────────────────────────────────────────────────────────────
INK = colors.HexColor("#0f172a")
ACCENT = colors.HexColor("#2563eb")
ACCENT2 = colors.HexColor("#0b3d2e")
GREEN = colors.HexColor("#15803d")
AMBER = colors.HexColor("#b45309")
RED = colors.HexColor("#b91c1c")
MUTED = colors.HexColor("#475569")
LIGHT = colors.HexColor("#eef2ff")
ROW = colors.HexColor("#f1f5f9")
HEADER_BG = colors.HexColor("#1e293b")

styles = getSampleStyleSheet()


def _style(name, **kw):
    base = kw.pop("parent", styles["Normal"])
    return ParagraphStyle(name, parent=base, **kw)


BODY = _style("body", fontSize=9.5, leading=14, textColor=INK, spaceAfter=6)
BODY_MUTED = _style("bodym", parent=BODY, textColor=MUTED)
H1 = _style("h1", fontSize=20, leading=24, textColor=INK, spaceAfter=4, fontName="Helvetica-Bold")
H2 = _style(
    "h2", fontSize=13.5, leading=17, textColor=colors.white, fontName="Helvetica-Bold",
    backColor=ACCENT, borderPadding=(6, 8, 6, 8), spaceBefore=14, spaceAfter=10,
)
H3 = _style("h3", fontSize=11.5, leading=15, textColor=ACCENT, fontName="Helvetica-Bold",
            spaceBefore=8, spaceAfter=4)
SMALL = _style("small", fontSize=8, leading=11, textColor=MUTED)
CELL = _style("cell", fontSize=8.5, leading=12, textColor=INK)
CELL_B = _style("cellb", parent=CELL, fontName="Helvetica-Bold")
CELL_W = _style("cellw", parent=CELL, textColor=colors.white, fontName="Helvetica-Bold")
CODE = _style("code", fontSize=8.5, leading=12, textColor=colors.HexColor("#0b3d2e"),
              fontName="Courier", backColor=colors.HexColor("#f8fafc"),
              borderPadding=(6, 6, 6, 6))

story: list = []


def p(text, style=BODY):
    story.append(Paragraph(text, style))


def h2(text):
    story.append(Paragraph(text, H2))


def h3(text):
    story.append(Paragraph(text, H3))


def spacer(h=6):
    story.append(Spacer(1, h))


def bullets(items):
    story.append(
        ListFlowable(
            [ListItem(Paragraph(i, BODY), leftIndent=6) for i in items],
            bulletType="bullet", bulletColor=ACCENT, leftIndent=12, bulletFontSize=7,
        )
    )


def table(rows, col_widths, header=True, font=CELL):
    data = []
    for r in rows:
        data.append([Paragraph(str(c), font) for c in r])
    t = Table(data, colWidths=col_widths, repeatRows=1 if header else 0)
    ts = [
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("GRID", (0, 0), (-1, -1), 0.5, colors.HexColor("#cbd5e1")),
        ("TOPPADDING", (0, 0), (-1, -1), 5),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
        ("LEFTPADDING", (0, 0), (-1, -1), 6),
        ("RIGHTPADDING", (0, 0), (-1, -1), 6),
        ("ROWBACKGROUNDS", (0, 1 if header else 0), (-1, -1), [colors.white, ROW]),
    ]
    if header:
        ts += [
            ("BACKGROUND", (0, 0), (-1, 0), HEADER_BG),
            ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
            ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
        ]
        # re-render header cells white/bold
        for j in range(len(rows[0])):
            data[0][j] = Paragraph(str(rows[0][j]), CELL_W)
    story.append(Table(data, colWidths=col_widths, repeatRows=1 if header else 0, style=TableStyle(ts)))
    spacer(8)


def flow(boxes):
    """A vertical flow diagram of labeled boxes joined by arrows."""
    cells = []
    for i, (label, sub) in enumerate(boxes):
        txt = f"<b>{label}</b>"
        if sub:
            txt += f"<br/><font size=7 color='#475569'>{sub}</font>"
        cells.append([Paragraph(txt, CELL)])
        if i < len(boxes) - 1:
            cells.append([Paragraph("&#8595;", _style("arrow", alignment=TA_CENTER,
                          fontSize=11, textColor=ACCENT))])
    t = Table(cells, colWidths=[14 * cm])
    sty = [("ALIGN", (0, 0), (-1, -1), "CENTER"), ("VALIGN", (0, 0), (-1, -1), "MIDDLE")]
    for i in range(len(cells)):
        if i % 2 == 0:
            sty += [
                ("BACKGROUND", (0, i), (0, i), LIGHT),
                ("BOX", (0, i), (0, i), 0.7, ACCENT),
                ("TOPPADDING", (0, i), (0, i), 7),
                ("BOTTOMPADDING", (0, i), (0, i), 7),
            ]
    story.append(Table(cells, colWidths=[14 * cm], style=TableStyle(sty)))
    spacer(8)


# ════════════════════════════════════════════════════════════════════════════
# CONTENT
# ════════════════════════════════════════════════════════════════════════════

# Cover
spacer(40)
p("Prompt Engine", _style("cover", fontSize=30, leading=34, textColor=INK,
                          fontName="Helvetica-Bold", alignment=TA_CENTER))
p("The intelligent gateway for an AI app builder", _style("sub", fontSize=13,
  leading=18, textColor=ACCENT, alignment=TA_CENTER))
spacer(10)
p("What we built, how, what we use, why — the approach &amp; architecture",
  _style("sub2", fontSize=10, textColor=MUTED, alignment=TA_CENTER))
spacer(20)
story.append(HRFlowable(width="60%", thickness=1, color=colors.HexColor("#cbd5e1"),
                        spaceBefore=6, spaceAfter=6, hAlign="CENTER"))
spacer(10)
p("Architecture boundary: <b>User &#8594; Prompt Engine &#8594; Router &#8594; "
  "Live Preview &#8594; Sandbox &#8594; Deploy</b>",
  _style("b", fontSize=10, alignment=TA_CENTER, textColor=INK))
spacer(6)
p("Target: a Lovable.dev-style code/app builder for multilingual (incl. Indian "
  "language) users.", _style("b2", fontSize=9, alignment=TA_CENTER, textColor=MUTED))
story.append(PageBreak())

# 1. What it is
h2("1 &nbsp; What the Prompt Engine is")
p("The Prompt Engine is the <b>intelligent gateway</b> of an AI-powered application "
  "builder. It does <b>not</b> generate application code itself. Its job is to take "
  "raw, untrusted, possibly multilingual user input and turn it into a clean, secure, "
  "intent-tagged, context-hydrated, token-budgeted <b>payload</b> that is handed off to "
  "a downstream Router, which then calls a frontier code-generation model.")
p("<b>The core design principle:</b> the Prompt Engine is the <i>cheap, fast gateway</i>; "
  "the expensive part is the downstream code generation. So the gateway is built to be "
  "inexpensive and low-latency, and to <i>reduce</i> what the expensive model must do "
  "(by trimming context, caching, and routing trivial requests cheaply).")

h3("The two-layer mental model")
flow([
    ("CHEAP GATEWAY  (the Prompt Engine — this project)",
     "normalize &#183; secure &#183; classify intent &#183; hydrate context &#183; budget tokens"),
    ("EXPENSIVE GENERATION  (downstream Router + frontier model)",
     "Claude / GPT generates the actual application code"),
])
p("This separation is exactly how Lovable, v0 (Vercel), Cursor and Bolt are built: a "
  "cheap routing/context layer in front of a frontier generation model. We validated "
  "this against their public architectures.", BODY_MUTED)

# 2. Architecture / pipeline
h2("2 &nbsp; Architecture &amp; approach (the pipeline)")
p("Every request flows through five stages. Guardrails can stop the pipeline; the rest "
  "always run. Everything is asynchronous (FastAPI), and every input/output is a strict "
  "Pydantic v2 model so the contract is type-checked end to end.")
flow([
    ("1 &#183; INGEST", "repair encoding &#183; NFKC normalize &#183; SHA-256 cache key &#183; detect language"),
    ("2 &#183; GUARDRAILS", "injection check + content moderation + PII/secret masking  (can BLOCK here)"),
    ("3 &#183; CLASSIFY", "heuristics &#8594; pgvector similarity &#8594; gpt-4o-mini fallback"),
    ("4 &#183; ENRICH", "Tree-sitter AST symbol map (bodies elided) + versioned system prompts"),
    ("5 &#183; TRIM", "tiktoken budget + sliding window that never splits tool-call pairs"),
    ("HYDRATED PAYLOAD &#8594; Router", "system prompt + context map + trimmed messages + intent"),
])

# 3. Layer by layer
h2("3 &nbsp; Layer by layer — what, how, what we use, and why")

h3("Layer 1 — Ingestion &amp; Normalization")
table([
    ["Aspect", "Detail"],
    ["What", "Turn messy raw input into one clean canonical string + a cache key."],
    ["How", "ftfy repairs broken encoding &#8594; Unicode NFKC normalization &#8594; SHA-256 hash &#8594; script-based language detection."],
    ["We use", "ftfy, Python unicodedata, hashlib"],
    ["Why", "NFKC defeats homoglyph / character-smuggling attacks (e.g. a Cyrillic &#8216;a&#8217; hiding an injection). You must normalize <i>before</i> guarding, or attackers slip past filters. The hash powers exact-match caching."],
], [3 * cm, 13.2 * cm])

h3("Layer 2 — Guardrails &amp; Sandwich Shield")
table([
    ["Aspect", "Detail"],
    ["What", "The security gate. The only stage that can stop the pipeline."],
    ["How", "(A) Injection/jailbreak detection, (B) semantic content moderation, (C) &#8216;sandwich&#8217; masking of PII &amp; secrets into a vault for later re-injection in the sandbox."],
    ["We use", "Regex heuristics (Llama-Prompt-Guard optional) &#183; OpenAI Moderation API (free, multilingual) &#183; Microsoft Presidio + custom regex &#183; Redis-backed vault"],
    ["Why", "We execute and deploy generated code and handle secrets, so a separate, hard guard matters. Moderation is semantic (no banned-word list) so it catches abuse in any language &amp; obfuscation. Secrets are stripped before the model ever sees them and re-injected only inside the secure sandbox."],
], [3 * cm, 13.2 * cm])

h3("Layer 3 — Intent Classification (3-tier cascade)")
table([
    ["Tier", "Speed", "How / Why"],
    ["1. Heuristics", "&lt;1 ms", "Regex on slash commands &amp; verbs. Free; catches the easy ~40-50%."],
    ["2. pgvector", "5-15 ms", "Embed query, cosine-search labeled utterances (HNSW index). Dispatch instantly when distance &#8804; 0.35. Avoids an LLM call for known intents."],
    ["3. gpt-4o-mini", "200-500 ms", "Strict JSON-schema classification for ambiguous / multilingual / compound queries. The safety net."],
], [3 * cm, 2.3 * cm, 10.9 * cm])
p("<b>Why a cascade:</b> use the cheapest tool that works and escalate only when "
  "unsure. This keeps cost and latency low while the LLM tier guarantees we can handle "
  "<i>any</i> query, including ones we&#8217;ve never seen.", BODY_MUTED)

h3("Layer 4 — AST-Driven Context Enrichment (Hydration Pattern)")
table([
    ["Aspect", "Detail"],
    ["What", "Build a focused code-context map instead of dumping whole files."],
    ["How", "Tree-sitter parses uploaded files; we keep class/function signatures, imports, exports and <b>elide bodies</b> with a &#8216;&#8942;&#8217; marker. System rules fetched from Langfuse (or local versioned files)."],
    ["We use", "Tree-sitter + language pack, Langfuse SDK (local-file fallback)"],
    ["Why", "Dumping full source degrades model quality and wastes tokens. Eliding bodies saves up to ~70% of context tokens &#8212; the single biggest lever on downstream cost."],
], [3 * cm, 13.2 * cm])

h3("Layer 5 — Validation, Trimming &amp; Token Gatekeeper")
table([
    ["Aspect", "Detail"],
    ["What", "Guarantee the final bundle fits the model&#8217;s context window."],
    ["How", "tiktoken counts every section; a sliding window drops the oldest history first &#8212; but groups each assistant tool-call with its tool responses as an atomic unit."],
    ["We use", "tiktoken"],
    ["Why", "Overflowing the window fails the call. And splitting a tool-call from its response corrupts the LLM&#8217;s chat state machine and crashes downstream agents &#8212; so pairs are never split."],
], [3 * cm, 13.2 * cm])

# 4. Phase 0 enhancements
h2("4 &nbsp; Performance, scale &amp; multilingual upgrades (Phase 0)")
p("On top of the core pipeline we added the optimizations that matter for cost, latency "
  "and scale &#8212; the gateway is where these levers live.")
table([
    ["Upgrade", "What it does &amp; why"],
    ["Parallelized network calls", "Moderation, embedding and vault-storage run concurrently (asyncio) instead of in series &#8212; cuts gateway latency ~40%."],
    ["Result + embedding cache", "Identical prompts are served from cache. Measured: <b>5897 ms &#8594; 0.25 ms</b> on a repeat. Redis backend, with an in-process fallback for single-node dev."],
    ["Vault &#8594; Redis", "Masked secrets moved from in-process memory to a shared store, so they survive across horizontally-scaled instances (an in-memory vault breaks the moment you add a second server)."],
    ["Gemini embeddings (hybrid)", "Tier-2 embeddings can use Gemini gemini-embedding-001 (#1 on MTEB multilingual, 100+ languages) via Google&#8217;s OpenAI-compatible endpoint; OpenAI stays for the free moderation + gpt-4o-mini. Best multilingual quality at low effort."],
    ["Language detection", "Every request is tagged with its language (Unicode-script detection + LLM refinement) &#8212; supports Hindi, Tamil, Telugu, Bengali and other Indian languages."],
], [4 * cm, 12.2 * cm])

# 5. Tech stack
h2("5 &nbsp; Technology stack &amp; why each was chosen")
table([
    ["Concern", "Technology", "Why"],
    ["Web / async", "FastAPI + Uvicorn", "High-throughput async ASGI; auto OpenAPI docs."],
    ["Validation", "Pydantic v2", "Strict typed request/response contracts; fail fast."],
    ["DB + vectors", "PostgreSQL + pgvector (HNSW)", "Cosine similarity at scale for intent matching + caching."],
    ["Text repair", "ftfy + unicodedata", "Fix mojibake; NFKC blocks Unicode smuggling."],
    ["Injection guard", "Regex / Llama-Prompt-Guard", "Block jailbreaks before any model runs."],
    ["Moderation", "OpenAI Moderation API", "Free, semantic, multilingual &#8212; no word lists."],
    ["PII / secrets", "Presidio + regex + vault", "Detect &amp; reversibly mask Aadhaar/PAN/keys."],
    ["Embeddings", "Gemini / OpenAI", "Multilingual tier-2 routing; provider-swappable."],
    ["Intent fallback", "OpenAI gpt-4o-mini", "Cheap, multilingual, strict JSON output."],
    ["AST mapping", "Tree-sitter", "Deterministic symbol extraction; ~70% token saving."],
    ["Versioned prompts", "Langfuse (local fallback)", "Update styling rules without a redeploy."],
    ["Token budget", "tiktoken", "Exact, model-specific token accounting."],
    ["Cache / vault", "Redis (in-proc fallback)", "Cost + latency + multi-instance safety."],
], [3.2 * cm, 4.8 * cm, 8.2 * cm])
p("<b>Design theme:</b> every heavy or external dependency has a graceful fallback, so "
  "the whole system runs on just an OpenAI key + Postgres, and production-grade pieces "
  "(Gemini, Langfuse, Redis, Presidio model) can be switched in without touching the "
  "pipeline.", BODY_MUTED)

# 6. Cost & scale
h2("6 &nbsp; Cost &amp; scalability approach")
p("The gateway is a tiny fraction of total spend; the cost lives in downstream code "
  "generation. A good gateway is therefore a <b>cost-saver</b>, not a cost-center.")
table([
    ["At ~10M requests/day", "Estimated cost"],
    ["Prompt Engine (embeddings + occasional LLM + free moderation)", "~$2,500 / month"],
    ["Downstream code generation (frontier model)", "~$1.5M&#8211;3M / month"],
], [10.5 * cm, 5.7 * cm])
p("So we optimize the <b>generation</b> layer (via the gateway&#8217;s caching, context "
  "trimming and cheap routing), not the gateway&#8217;s own model cost. For 1M+ users "
  "(realistically ~10&#8211;50k concurrent), scaling is achieved with stateless "
  "horizontal workers, a load balancer, Postgres pooling, Redis, rate limiting and an "
  "LLM-provider load-balancer.", BODY_MUTED)

# 7. Status & roadmap
h2("7 &nbsp; Current status &amp; roadmap")
table([
    ["Status", "Item"],
    ["&#10003; Done", "Full 5-stage pipeline; guardrails (injection + moderation + PII vault); 3-tier classifier; AST hydration; token trimmer; FastAPI API + test console; Phase 0 (caching, parallelism, Gemini embeddings, language detection, vault&#8594;Redis)."],
    ["&#9203; Phase 1", "Multilingual injection detection (current gap); multilingual + Hinglish intent seeds; India PII recognizers (Aadhaar / PAN / +91)."],
    ["&#9203; Phase 2", "Horizontal scaling infra: load balancer, autoscaling, Postgres pooling, rate limiting, observability, LLM-provider load-balancer."],
], [2.6 * cm, 13.6 * cm])
p("<b>Honest status:</b> robust and correct for English today, with multilingual "
  "<i>routing</i> already working; multilingual <i>safety</i> and full 1M-scale infra "
  "are the next phases.", BODY_MUTED)

spacer(10)
story.append(HRFlowable(width="100%", thickness=0.5, color=colors.HexColor("#cbd5e1")))
p("Prompt Engine &#8212; architecture &amp; design overview. Generated from the project "
  "codebase.", SMALL)


def build():
    out = Path(__file__).resolve().parent.parent / "docs" / "PromptEngine_Architecture.pdf"
    out.parent.mkdir(exist_ok=True)
    doc = SimpleDocTemplate(
        str(out), pagesize=A4,
        leftMargin=2 * cm, rightMargin=2 * cm, topMargin=1.6 * cm, bottomMargin=1.6 * cm,
        title="Prompt Engine — Architecture & Design", author="Prompt Engine",
    )
    doc.build(story)
    print(f"Wrote {out}")


if __name__ == "__main__":
    build()
