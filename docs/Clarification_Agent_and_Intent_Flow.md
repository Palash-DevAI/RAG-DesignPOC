# Intent Classification + Clarification Agent — Design & Flow

This document explains, end to end: how a prompt is **classified**, how the
**clarification agent** decides what to ask, how the **question types** work, how
the **frontend** renders them, and the reasoning behind the key choices (why 5–8
questions, why this flow over alternatives).

---

## 1. Where this sits in the pipeline

```
User prompt
   │
   ▼
Prompt Engine pipeline (cheap gateway)
   ingest → guardrails → CLASSIFY (intent) → design-signals → enrich → trim
   │
   ▼  (intent == BUILD)
CLARIFICATION AGENT  (LangGraph)        ← this doc
   analyze → gate → plan_questions → ask(interrupt) → merge
   │
   ▼  (enriched prompt with the user's answers)
Router (gpt-4o / gemini-2.5-pro) → single-file website
```

The engine stays cheap and deterministic; the clarification agent only runs for
**new BUILD requests** and only when asking will actually improve the result.

---

## 2. Intent classification flow (3-tier cascade)

File: `src/n0_pipeline/prompt_engine/l3_classify.py`. Cheapest tier first; each tier only runs if
the previous one abstains.

| Tier | Mechanism | Cost | Handles |
|------|-----------|------|---------|
| **1 — Heuristic** | Precompiled regex over slash-commands (`/build`) and leading verbs ("create…", "fix…", "deploy…") | <1 ms, no model | Obvious, well-phrased requests |
| **2 — Vector** | Embed the prompt (`gemini-embedding-001`), cosine-match against labeled utterances in pgvector (HNSW). Dispatch if distance ≤ 0.35 | ~5–15 ms | Anything resembling a known example, any language |
| **3 — Generative** | `gpt-4o-mini` with a strict JSON schema; goal-based, multilingual (Hinglish etc.) | ~200–500 ms | Ambiguous / compound / novel phrasings |

Output: `intent ∈ {BUILD, MODIFY, DEBUG, DEPLOY, UNDO, QUESTION, CHAT, UNKNOWN}`
plus `confidence`, `tier`, and detected `language`.

**Why a cascade?** ~80–90 % of prompts resolve at tier 1–2 for near-zero cost; the
expensive LLM only runs on the hard remainder. This is the core cost/latency lever
at scale. Full rationale lives in `docs/PromptEngine_Architecture.pdf`.

After classification, for BUILD/MODIFY the engine also extracts a **design brief**
(`src/n0_pipeline/prompt_engine/signals.py`, `DesignSignals`): business type, tone→variant,
audience, scale, name, products, colors. The clarification agent reuses this so it
never re-asks what the prompt already revealed.

---

## 3. Clarification agent — architecture

Built as a **LangGraph `StateGraph`** with a **Postgres checkpointer** so it can
pause mid-graph (human-in-the-loop) and resume later.

Files: `src/n0_pipeline/prompt_engine/clarify/` — `graph.py`, `nodes.py`, `sectors.py`,
`state.py`, `service.py`.

```
analyze ──(gate)──▶ plan_questions ──▶ ask ──(interrupt)──▶ merge ──▶ END
   └────────────────────────────────────────────────────────────▶ END   (don't ask)
```

| Node | What it does |
|------|--------------|
| **analyze** | One call on a **strong gate model** (`clarification_gate_model`, e.g. gpt-4o) → picks the **category + sector** and judges EACH required slot (`required_status`: satisfied? + evidence) by reading the full prompt, explicitly or by implication. Reuses `design_signals` as hints only. |
| **gate** | Pure routing (no model). `ask` iff `ambiguous_core` OR any required slot unsatisfied — and not `just_build` (see §4). Routes to `plan_questions` or `END`. |
| **plan_questions** | One `gpt-4o-mini` call → asks **only the missing required slots** (one each) + exactly one colour question (unless colour is already given). Code injects palette swatches. |
| **ask** | Calls `interrupt({questions})` — the graph **pauses**, state is checkpointed in Postgres, and the questions are returned to the API/frontend. |
| **merge** | On resume, folds the user's answers (option labels + exact palette hex codes + free text) into an **enriched prompt**. |

**Two HTTP calls** (true human-in-the-loop):
1. `POST /api/v1/engine/build` → runs the graph; if it interrupts, returns
   `output_kind:"clarification"` + `{thread_id, questions}` (no generation yet).
2. `POST /api/v1/engine/clarify/resume` → resumes the *same* `thread_id` with the
   answers → enriched prompt → pipeline + Router → website.

**Fail-open everywhere**: if LangGraph, the checkpointer, or any LLM call fails,
the agent returns "no clarification" and the build proceeds normally. A questionnaire
problem never blocks a build.

---

## 4. Gate logic — semantic required-slot filling

The agent must add signal, not friction. Each build maps to a **category → subcategory**
(`sectors.py` `CATEGORIES`), and each subcategory defines **~3 required slots** + optional
ones (`required_slots_for` / `optional_slots_for`). The strong gate model judges, for the
full prompt, whether each required slot is satisfied **explicitly or by implication**.

The gate (in `nodes.analyze` + `nodes.gate`) then applies, in order:

1. **`just_build`** (user said "just build it / surprise me / you decide") → **never ask**.
2. **`ambiguous_core`** (can't even tell *what* is being built) → **ask**.
3. **Any required slot unsatisfied** → **ask only those** (+ one colour question if colour
   is still unknown). Optional slots (audience, payment, colour-when-given, extras) **never**
   block a build — the build picks sensible defaults.
4. **All required slots satisfied** → **build immediately**, zero questions.

**Rules the model follows** (encoded in the analyze prompt): only required slots can force
a question; a slot is satisfied explicitly *or* by implication (UI/section/feature mentions
are evidence — "product grid" + category cards ⇒ a multi-product store); **prompt length is
irrelevant** (a long prompt missing a required slot still asks; a short complete one builds);
never re-ask anything the prompt already states or implies.

This replaced an earlier keyword-extraction floor that over-asked on long, detailed prompts
(e.g. a fully-specified e-commerce brief) because it counted extracted signals instead of
*understanding* the prompt.

---

## 5. Question types — generation & handling

Schemas: `src/n0_pipeline/contracts/clarify.py`.

| Type | Rendered as | Options come from |
|------|-------------|-------------------|
| `single_select` | pills, pick one | the LLM (3–6 realistic options) |
| `multi_select` | pills, pick several | the LLM (3–7 options) |
| `color_palette` | **swatch cards** (color blocks + name) | **code** — `palettes_for(sector)` in `sectors.py` supplies on-brand hex; the LLM only decides to ask + writes the prompt text |
| `open_text` | textarea | n/a (e.g. brand/store name) |

Always added by code (`nodes.plan_questions` / `_normalize_questions`):
- A **"Decide for me"** option on every select/palette question → the user can
  defer; on submit that question produces *no answer*, so the Router/variant default
  decides.
- An **"Other… (optional)"** free-text box where `allow_custom` is set.
- A **fixed final** `open_text`: *"Anything else you'd like to add or describe?"* —
  always the last question.

**Why colors are code-supplied:** LLM-invented hex is inconsistent and can fail
contrast. A curated `PALETTE_LIBRARY` (Black & white, Warm neutrals, Cool blues,
Earthy terracotta, Dark & gold, Soft pastel, Fresh & organic, Bold & modern,
Purple accent), filtered per sector, guarantees on-brand, valid swatches. The chosen
palette's exact hex codes are written into the enriched prompt so the build uses them.

**Balanced coverage (design *and* use-case):** `sectors.py` defines, per sector, a
menu of candidate **dimensions** split into:
- *USE-CASE / functional*: product/category, audience, sections, key feature, payment (UPI/COD for India e-commerce), records/stages (for CRUD/CRM), etc.
- *DESIGN*: overall vibe, color direction.

The planner must pick from both groups — so the user is asked about *what to build*
and *how it should look*, not just styling.

---

## 6. How the frontend shows it

Web app: `web/src/components/Clarification.jsx` (and `Message.jsx` dispatches to it).
Served single-file: same logic inside `frontend/index.html`.

- A `clarification` message renders the `.clar` card; it maps each question to a
  control by `type`:
  - `single_select` / `multi_select` → `.copt` pills (single picks one via `selOne`;
    multi toggles).
  - `color_palette` → `.cpal` swatch cards (a `.sw` row of `<i>` color blocks + label).
  - `open_text` → `.copen` textarea.
  - plus the "Decide for me" pill and the optional "Other…" input.
- Selections are held in **React component state** (not DOM scraping). **Continue**
  builds the `answers[]` array; **Skip & build** sends `[]`.
- The answers + `thread_id` go to `/clarify/resume`; the resulting website renders in
  the right-hand `Preview` pane. The Q&A turn is persisted in `localStorage` and the
  card switches to "Preferences captured ✓".

The chat/questions pane (`#chatpane`) is a fixed-height CSS grid
(`grid-template-rows: auto 1fr auto`) so the **header stays on top, the input stays
at the bottom, and the questions list (`#messages`) scrolls** in between.

---

## 7. Why 5–8 questions (not 3–4)

This was a deliberate, user-confirmed decision.

- **Reference model**: designer-style intake forms (e.g. Claude/Wix-ADI flows) ask a
  *fuller* set on one scrollable form, then build once. 3–4 questions can't cover
  business + audience + sections + key feature + vibe + color together — you'd lose
  either the functional or the design half.
- **One round, not many**: more questions *up front* means we gather a complete brief
  in a **single** interruption, instead of building something generic and forcing the
  user into multiple "actually, change…" iterations (each of which is a full
  frontier-model generation — far more expensive than one extra cheap question).
- **It's still gated and capped**: the agent asks **only when the prompt is thin**,
  asks the **most relevant** dimensions (skipping what's known), and is capped at
  `clarification_max_generated = 7` generated + the fixed "anything else" = **≤ 8**.
  Every question also has "Decide for me", so a fuller form is not more burdensome —
  the user can defer any question instantly.

Net: a richer brief → a more personalized first build → fewer expensive re-rolls.

---

## 8. Why this flow (and not the alternatives)

**State model — LangGraph `interrupt()` + Postgres checkpointer** (chosen) vs a
stateless "frontend holds everything and re-posts" approach:
- Chosen because it's true human-in-the-loop: the graph's own state is persisted and
  resumed by `thread_id`, which is the clean, auditable, multi-instance-safe way to
  pause for input. It also makes future multi-step agents trivial to extend.
- (The stateless variant is simpler but pushes orchestration into the client and
  doesn't generalize to richer agent graphs.)

**Questionnaire shape — one scrollable form, answered then built** vs one-question-
at-a-time chat:
- One form lets the user see and answer the whole brief at once (faster, less
  back-and-forth) and produces a single enriched prompt → one generation.

**Question planning — code ontology + LLM selection** vs pure-LLM "think of
questions" vs fully hardcoded templates:
- Pure-LLM drifts (asks irrelevant or duplicate questions, invents bad colors).
- Fully hardcoded can't adapt to the specific prompt.
- The hybrid — **code defines what's worth asking per sector; the LLM picks the
  relevant subset and writes the specifics; code supplies palettes** — is
  predictable *and* adaptive. That's the "smart but controllable" core.

**Gate — ask only when thin** vs always ask:
- Always-asking adds friction to already-detailed prompts. Gating respects the user's
  effort and keeps the fast path fast.

---

## 9. End-to-end sequence (happy path)

1. User: *"want to create a website"* → `/build`.
2. Engine: ingest → guardrails → classify = **BUILD** → design-signals
   (business_type = unclear).
3. Agent: analyze → sector = `other`/inferred, `should_ask = true` (unclear) →
   plan_questions → `ask` **interrupts**.
4. API returns `output_kind:"clarification"` + `thread_id` + ≤ 8 typed questions.
5. Frontend renders the form (pills, swatches, text, "Decide for me", "anything else").
6. User answers → **Continue** → `/clarify/resume` with `thread_id` + answers.
7. Agent: resume → `merge` → enriched prompt (incl. exact palette hex).
8. Engine + Router build the site → preview pane.

---

## 10. File reference

| Concern | File |
|---------|------|
| Intent cascade | `src/n0_pipeline/prompt_engine/l3_classify.py` |
| Design-brief extraction | `src/n0_pipeline/prompt_engine/signals.py` |
| Agent graph | `src/n0_pipeline/prompt_engine/clarify/graph.py` |
| Nodes (analyze/gate/plan/ask/merge) | `src/n0_pipeline/prompt_engine/clarify/nodes.py` |
| Sector ontology + palette library | `src/n0_pipeline/prompt_engine/clarify/sectors.py` |
| Agent service (start/resume, fail-open) | `src/n0_pipeline/prompt_engine/clarify/service.py` |
| Question/answer schemas | `src/n0_pipeline/contracts/clarify.py` |
| API endpoints (`/build`, `/clarify/resume`) | `src/n0_pipeline/api/routes/engine.py` |
| Checkpointer wiring | `src/n0_pipeline/api/main.py` (lifespan) |
| Frontend rendering (web) | `web/src/components/Clarification.jsx`, `Message.jsx` |
| Config (model, max questions, enable flag) | `src/n0_pipeline/config.py` |
