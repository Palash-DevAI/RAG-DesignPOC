# Intent Classification & Clarifier Agent — Deep Dive

A detailed walkthrough of how the Prompt Engine understands a prompt: the end-to-end
flow, how the 3-tier intent classifier and the LangGraph clarifier agent are built and
called, how Chain-of-Thought (CoT) is implemented, the edge cases handled, and Mermaid
diagrams of the full system.

---

## 1. Flow of the Prompt Engine + Intent Classifier

A request flows through the engine as a single async pipeline
([`src/n0_pipeline/prompt_engine/engine.py`](../src/n0_pipeline/prompt_engine/engine.py) → `PromptEnginePipeline.run`):

1. **Ingest** ([`ingest.py`](../src/n0_pipeline/prompt_engine/l1_normalize.py)) — `ftfy` + Unicode NFKC
   normalization (anti-homoglyph), SHA-256 `prompt_hash`, language detection.
2. **Result cache** — exact-match by `prompt_hash` (Redis or in-process). A hit returns
   instantly, skipping the rest.
3. **Guardrails** ([`guardrails.py`](../src/n0_pipeline/prompt_engine/l2_guardrails.py)) — local (sync)
   injection regex + PII/secret masking, then **concurrent** moderation + multilingual
   LLM safety screen + tier-2 embedding + vault store. A BLOCKED verdict short-circuits.
4. **Classify** ([`classifier.py`](../src/n0_pipeline/prompt_engine/l3_classify.py)) — the **3-tier
   cascade** produces `intent + confidence + tier + language`.
5. **State-aware coercion** — MODIFY/DEPLOY/UNDO require an existing app; on a fresh
   session they're coerced to **BUILD** (see §3).
6. **Design-brief extraction** ([`signals.py`](../src/n0_pipeline/prompt_engine/signals.py)) — for
   BUILD/MODIFY, `gpt-4o-mini` extracts `DesignSignals` (business type, tone→variant,
   audience, products, colors…).
7. **Clarifier agent** ([`src/n0_pipeline/prompt_engine/clarify/`](../src/n0_pipeline/prompt_engine/clarify/)) —
   for first **BUILD**, decides whether to ask, and if so pauses with typed questions
   (see §2).
8. **Enrich** ([`enrichment.py`](../src/n0_pipeline/prompt_engine/l4_context.py)) — Tree-sitter AST symbol
   map (bodies elided) + composed system prompt (persona + rules + design brief + safety).
9. **Trim** ([`trimmer.py`](../src/n0_pipeline/prompt_engine/l5_assemble.py)) — `tiktoken` budget, never splits
   tool-call/response pairs → produces the `HydratedPayload`.
10. **Router** ([`router_service.py`](../src/n0_pipeline/agents/router.py)) — `gpt-4o` /
    `gemini-2.5-pro` turns the payload into a single-file site (or a conversational answer).

The engine is the **cheap gateway**; only the Router uses a frontier model. Intent
classification decides *which* path a prompt takes, so its accuracy is the lever for
both correctness and cost.

---

## 2. How the intent classifier + clarifier agent are built

### 2.1 The 3-tier intent classifier (cheapest first)

`ClassifierService` ([`classifier.py`](../src/n0_pipeline/prompt_engine/l3_classify.py)) runs tiers in
order; each only fires if the previous abstains. The pipeline runs tier-1 and tier-2
**concurrently** with the guardrail network calls, then falls back to tier-3.

| Tier | Method | Tech | Cost | When it fires |
|---|---|---|---|---|
| **1 — Heuristic** | `classify_heuristic` | precompiled regex: `SLASH_COMMANDS` (`/build`, `/fix`…) + `VERB_HEURISTICS` (leading verbs) | <1 ms, no model | clear slash/verb prompts |
| **2 — Vector** | `classify_vector` | `gemini-embedding-001` → pgvector cosine over `labeled_utterances` (HNSW), dispatch if distance ≤ `intent_distance_threshold` (0.35) | ~5–15 ms | anything resembling a seeded example, any language |
| **3 — Generative** | `classify_generative` | `gpt-4o-mini`, strict `json_schema`, **CoT reasoning-first**, **state-aware** | ~200–500 ms | ambiguous / compound / novel prompts |

**How it's called** (in `pipeline.run`):
```python
heuristic   = self.classifier.classify_heuristic(safe_user_text)        # sync, instant
vector_task = ensure_future(self.classifier.classify_vector(text, session))  # concurrent
...
classification = (
    heuristic
    or vector_result
    or await self.classifier.classify_generative(text, history_summary, app_exists=app_exists)
)
```

Each result carries a `persona_prompt_ref` used downstream by enrichment. Tier-2 vectors
come from `scripts/seed.py` → `default_utterances.json` (multilingual labeled examples).

### 2.2 The clarifier agent (LangGraph, human-in-the-loop)

[`src/n0_pipeline/prompt_engine/clarify/`](../src/n0_pipeline/prompt_engine/clarify/) — a `StateGraph` compiled
with an **AsyncPostgresSaver** checkpointer so it can pause and resume:

```
analyze ──(gate)──▶ plan_questions ──▶ ask ──(interrupt)──▶ merge ──▶ END
   └──────────────────────────────────────────────────────────────▶ END  (don't ask)
```

- **analyze** ([`nodes.py`](../src/n0_pipeline/prompt_engine/clarify/nodes.py)) — one `gpt-4o-mini`
  call (CoT): detect `sector`, fill `required_missing` (must-have slots not answered),
  `just_build`, `should_ask`, `missing_slots`. Reuses the already-extracted `DesignSignals`.
- **gate** — pure routing using slot-filling logic (see §3).
- **plan_questions** — one call producing ≤6 quality-gated, typed questions
  (single/multi-select, **color_palette** with code-supplied hex swatches, open_text),
  guided by a **per-sector few-shot exemplar** + **quality rubric**, asking the
  `required_missing` slots first. Appends the fixed "Anything else?" question.
- **ask** — calls `interrupt({questions})`; the graph pauses, state is checkpointed,
  questions are returned via `/api/v1/engine/build` (`output_kind="clarification"`).
- **merge** — on `/clarify/resume`, folds the answers (incl. exact palette hex) into an
  **enriched prompt** that the engine + Router then build from.

Sector knowledge lives in [`sectors.py`](../src/n0_pipeline/prompt_engine/clarify/sectors.py):
`SECTOR_SPECS`, `_SECTOR_REQUIRED` (must-haves), `PALETTE_LIBRARY`, dimension menus and
few-shot exemplars. Everything is **fail-open**: any LLM/graph error → "don't ask", build
proceeds.

---

## 3. Chain-of-Thought + edge-case handling (in detail)

### 3.1 How CoT is implemented
CoT = the model writes its reasoning **before** the answer. The mechanism: OpenAI
**structured outputs are generated in schema property order**, so a `reasoning` field
placed **first** makes the decision conditioned on the reasoning (true CoT); placed last
it's just post-hoc text. We made `reasoning`/`plan` the **first** property in all three
judgment schemas and added a "think step by step first" instruction:

| Schema | File | Reasoning field | Then decides |
|---|---|---|---|
| `_INTENT_JSON_SCHEMA` | classifier.py | `reasoning` (first) | intent, confidence, language |
| `_ANALYZE_SCHEMA` | nodes.py | `reasoning` (first) | sector, required_missing, just_build, should_ask |
| `_PLAN_SCHEMA` | nodes.py | `plan` (first) | questions[] |

The reasoning is **logged only** (`Intent CoT: …`, `Clarify gate CoT: …`, `Clarify plan
CoT: …`) — never added to the API/UI. Single pass, no self-consistency, ~free.

### 3.2 Edge cases handled

| Edge case | Symptom | Fix |
|---|---|---|
| **Create-with-detail misrouted** — *"create a website, theme blue"* → MODIFY | tier-2 matched the "change color" phrasing | **state-aware tier-3 CoT** (reason: no app exists + dominant action = create) + **MODIFY/DEPLOY/UNDO→BUILD coercion** when no app |
| **Missing required info** — *"shop for GenZ, black & white"* (no product) → built anyway | old floor counted any 2 details as "specific enough" | **required-slot gating**: ask when any required slot is unfilled (regardless of optional details), + **deterministic backstop** (ecommerce w/ empty `products` → force the product question) |
| **"Just build it / surprise me"** | should not be interrogated | `just_build` flag → honored fully (no questions even if a required slot is missing) |
| **Generic questions** — "what type of website?", "Home/About/Services" | low-signal intake | **few-shot exemplars** per sector + **quality rubric** (decision-relevant, non-redundant, domain-specific options) + **grounding** in the user's extracted entities |
| **Multilingual / Hinglish** — *"muze website banani hai"* | non-English prompts | tier-2 multilingual embeddings + tier-3 multilingual few-shot; reply in the user's language |
| **Any LLM/infra failure** | could block a build | **fail-open** at every node — degrade to "don't ask" / lower tier, never crash |

### 3.3 Known gaps (from `eval/report.md`) + how to close them
- **MODIFY recall 0.50** — edit verbs ("make X bigger", "add to the Y page") fire tier-1
  BUILD before state reasoning. **Fix:** demote tier-1 BUILD heuristics when
  `has_existing_app` (defer to CoT tier-3), or add a symmetric BUILD→MODIFY coercion.
- **Gate kappa 0.25 (over-asking)** — add a completeness check so rich, required-filled
  prompts skip asking; grow the labeled set (small n makes kappa unstable).
- **Coverage** — grow `eval/dataset.jsonl` and the tier-2 seed with real traffic;
  borderline vector matches → defer to tier-3.

---

## 4. Mermaid diagrams

### 4.1 Full Prompt Engine flow

```mermaid
flowchart TD
    A["User prompt (/api/v1/engine/build)"] --> B{"Pydantic valid?"}
    B -- no --> B1["422 validation_error"]
    B -- yes --> C["Ingest: ftfy + NFKC + hash + language"]
    C --> D{"Cache hit (prompt_hash)?"}
    D -- yes --> D1["Return cached response"]
    D -- miss --> E["Guardrails local: injection regex + PII/secret mask"]
    E --> F["Guardrails concurrent: moderation || safety screen || embedding || vault"]
    F --> G{"BLOCKED?"}
    G -- yes --> G1["422 guardrail_blocked (polite message)"]
    G -- safe --> H["CLASSIFY: 3-tier cascade"]
    H --> I{"app exists?"}
    I -- "no & intent in MODIFY/DEPLOY/UNDO" --> I1["Coerce to BUILD"]
    I --> J{"intent == BUILD or MODIFY?"}
    I1 --> J
    J -- yes --> K["Extract DesignSignals (gpt-4o-mini)"]
    J -- no --> L
    K --> M{"first BUILD and clarification on?"}
    M -- yes --> N["Clarifier agent (LangGraph)"]
    N --> N1{"gate: should_ask?"}
    N1 -- yes --> N2["Return clarification questions (pause)"]
    N1 -- no --> L["Enrich: AST map + system prompt"]
    M -- no --> L
    L --> O["Trim: tiktoken budget -> HydratedPayload"]
    O --> P["Router: gpt-4o / gemini-2.5-pro"]
    P --> Q["Website or answer -> Live Preview"]
    N2 -. "/clarify/resume with answers" .-> R["merge -> enriched prompt"]
    R --> H
```

### 4.2 Intent classifier — 3-tier cascade

```mermaid
flowchart TD
    A["normalized prompt"] --> T1["Tier 1: regex heuristics (slash + verbs)"]
    T1 --> T1Q{"match?"}
    T1Q -- yes --> OUT["intent + tier"]
    T1Q -- no --> T2["Tier 2: gemini embedding -> pgvector cosine (HNSW)"]
    T2 --> T2Q{"distance <= 0.35?"}
    T2Q -- yes --> OUT
    T2Q -- no --> T3["Tier 3: gpt-4o-mini, CoT reasoning-first, state-aware"]
    T3 --> OUT
    OUT --> SG{"app exists?"}
    SG -- "no & MODIFY/DEPLOY/UNDO" --> COE["coerce -> BUILD"]
    SG -- otherwise --> FIN["final intent"]
    COE --> FIN
```

### 4.3 Clarifier agent — LangGraph state machine

```mermaid
flowchart TD
    S["start(prompt, design_signals)"] --> AN["analyze: sector + required_missing + just_build + should_ask (CoT)"]
    AN --> GT{"gate"}
    GT -- "just_build" --> END1["END: build directly"]
    GT -- "required_missing or unclear" --> PL["plan_questions (rubric + few-shot, required first)"]
    GT -- "else / LLM says no" --> END1
    PL --> ASK["ask: interrupt(questions)"]
    ASK -. "pause + checkpoint (Postgres)" .-> UI["frontend renders questions"]
    UI -. "answers via /clarify/resume" .-> MG["merge: enriched prompt"]
    MG --> END2["END: build from enriched prompt"]
```

---

## File reference

| Concern | File |
|---|---|
| Pipeline orchestration | `src/n0_pipeline/prompt_engine/engine.py` |
| Intent cascade (3 tiers, CoT, state-aware) | `src/n0_pipeline/prompt_engine/l3_classify.py` |
| Design-brief extraction | `src/n0_pipeline/prompt_engine/signals.py` |
| Clarifier graph / nodes / sectors | `src/n0_pipeline/prompt_engine/clarify/` |
| Question/answer schemas | `src/n0_pipeline/contracts/clarify.py` |
| API endpoints (`/build`, `/clarify/resume`) | `src/n0_pipeline/api/routes/engine.py` |
| Tier-2 seed data | `scripts/seed.py`, `default_utterances.json` |
| Accuracy harness | `eval/` (run `python -m eval.run_eval`) |
