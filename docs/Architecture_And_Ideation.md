# N0: Architecture & Ideation (Team Review)

**Status:** working POC, moving toward productization
**Audience:** the team. I want your feedback, especially on §7 (open questions).
**How to give feedback:** the open questions in §7 are numbered `Q1` to `Q11`.
Reply inline, or drop a comment referencing the number. Disagreement on the
*bets* in §2 is more valuable to me than nitpicks on the code.

---

## 1. TL;DR

N0 turns a sentence like *"a portfolio site for an AI engineer"* into a live,
running, multi-page web app in about two minutes.

We built it as **three separable layers**, deliberately, rather than one big
agent:

| Layer | Job | Where it lives |
|---|---|---|
| **Prompt Engine** | Make untrusted text safe, understood, and cheap to act on | `src/n0_pipeline/prompt_engine/` (L1 to L5) |
| **Clarifier** | Decide whether we know enough to build, and ask if not | `src/n0_pipeline/prompt_engine/clarify/` (LangGraph) |
| **Codegen agent** | Actually write the app, in a real sandbox, and prove it compiles | `src/n0_pipeline/agents/codegen/` |

The central idea: **an agent should be the last resort, not the first move.**
Everything upstream of the codegen agent exists to make the expensive part
shorter, safer, and better-specified.

---

## 2. The ideation: five bets we're making

These are the load-bearing beliefs. If one of them is wrong, a big chunk of the
architecture is wrong with it. **This is the section I most want challenged.**

### Bet 1: Cheap tiers absorb most of the traffic

Intent classification runs a **three-tier cascade**: regex heuristics (<1 ms),
then pgvector cosine match (~5-15 ms), then `gpt-4o-mini` with a strict JSON
schema (~200-500 ms). Each tier only runs if the previous one abstains.

*Why:* roughly 80-90% of prompts settle at tier 1 or 2 for near-zero cost. At
scale this is the single biggest cost and latency lever we have. The same shape
recurs everywhere in the system: do the free deterministic thing first, and
escalate only on abstention.

*Risk:* the cheap tiers are confidently wrong sometimes. We already patch this
with a **state-aware re-check** (`engine.py:194`). If an app already exists and a
cheap tier says `BUILD`, we force the reasoning tier to confirm, because "make
the hero bigger" is an edit, not a new build.

### Bet 2: Asking one good question beats guessing five times

The **clarifier** is a LangGraph state machine with a Postgres checkpointer, so it
can genuinely pause mid-graph for a human and resume later.

```
analyze ──(gate)──▶ plan_questions ──▶ ask (interrupt) ──▶ merge ──▶ build
   └──────────────────────────────────────────────────────────────▶ build   (don't ask)
```

*Why:* a vague prompt produces a generic site, and the user's fix is to iterate,
which costs a full agent run each time. One round of 2 to 7 sharp, typed
questions (single-select, multi-select, colour palette, free text) is cheaper
than three rebuild cycles.

*Why it's safe:* the gate is **fail-open**. If any model call or the graph itself
fails, it returns "no questions" and the build proceeds. A questionnaire bug can
never block a build.

*Measured:* 100% recall on the ask/don't-ask decision. It **never** builds on a
vague prompt. Precision is 0.71, so it does over-ask sometimes. See Q3.

### Bet 3: The build isn't done until it compiles

The codegen agent is a **manual async tool-calling loop**: no LangChain, no
LangGraph, just Claude plus 9 fixed tools against a live Modal sandbox. It
**cannot call `finish` until it has run the real build and it passed.**

*Why:* `ok = true` should mean "a compiling app", not "files were written". Tool
errors are returned to the model as `ERROR: …` strings rather than raised, so the
model self-corrects instead of the run aborting.

*Why hand-rolled:* the loop is ~640 lines and we control caching, parallel
tool-use, per-provider routing, and the step cap directly. A framework would hide
exactly the parts we tune. **This is a real trade-off. See Q6.**

### Bet 4: Hide setup latency behind human think-time

The Node backend provisions the Modal sandbox **in parallel** with the clarifier
Q&A. `ws.py` caches an early-arriving `sandbox` message while still waiting for
`answers`, so the two flows can't deadlock and the id is never lost.

*Result:* ~3.7 s of provisioning is fully invisible. The user-facing cost is the
~2 min of codegen.

### Bet 5: Untrusted input gets defense-in-depth, not one filter

Guardrails run on **every** request, HTTP and WebSocket alike, before any routing,
embedding, or codegen. Three independent checks, each with a fallback:

- **Injection and jailbreak:** the max() of three signals (regex, a `gpt-4o-mini`
  multilingual screen, an optional local Prompt Guard). Any hit at or above 0.5
  triggers a **hard block**.
- **Moderation:** OpenAI omni-moderation, **fail-open** (log only if the API is
  down).
- **Secret and PII masking:** Presidio plus custom credential regex, replaced with
  placeholders. Real values go into a 15-minute TTL vault and are re-injected only
  inside the sandbox.

*Why max() and not a vote:* a security gate should favour **recall**. The regex is
English-only but works offline forever. The LLM screen generalizes and handles
Hinglish and romanized Hindi, which our users actually write. Neither alone is
enough.

---

## 3. System at a glance

```mermaid
flowchart LR
    U([👤 User]) --> WEB[Browser<br/>web/]
    WEB <-->|WS /api/ws/build| NODE[Node backend :3000<br/>build-bridge.ts]
    NODE <-->|WS /api/v1/engine/ws| PY[Python AI engine :8000<br/>ws.py]
    NODE -->|provisions in parallel| MODAL[[Modal sandbox<br/>TanStack + Vite]]
    PY -->|HTTP file/exec API| MODAL
    MODAL -->|tunnel URL| WEB

    PY <--> OAI[(OpenAI, Gemini)]
    PY <--> ANT[(Anthropic / Bedrock)]
    PY <--> PG[(Postgres + pgvector)]

    classDef ext fill:#1f2937,stroke:#60a5fa,color:#e5e7eb;
    class OAI,ANT,PG,MODAL ext;
```

Two channels, deliberately separate:

- **WebSocket** carries control plus the live event stream (`status`, `tool`,
  `tool_result`, `clarification`, `assistant`, `done`, `error`).
- **HTTP REST** carries the actual file writes: Python, then Node's Modal API,
  then the sandbox filesystem.

**The browser never talks to Python. Python never provisions sandboxes.** That
boundary is the thing that lets the three layers be worked on independently.

---

## 4. Layer by layer

### 4.1 Prompt Engine: five stages (`engine.py`)

```
L1 normalize → L2 guardrails → L3 classify → (3b design signals) → L4 enrich → L5 assemble
```

| Stage | What it does | Notable choice |
|---|---|---|
| **L1** `l1_normalize` | `ftfy` repair, NFKC normalize, SHA-256 hash | NFKC defeats homoglyph smuggling. The hash is the exact-match cache key |
| **L2** `l2_guardrails` | Injection, moderation, PII and secret masking | Only stage that can stop the pipeline. Local CPU checks run inline, network checks concurrently |
| **L3** `l3_classify` | 3-tier cascade into one of 8 intents | State-aware: `MODIFY`, `DEPLOY` and `UNDO` are coerced to `BUILD` when no app exists yet |
| **L3b** `signals` | Extract a design brief (business type, tone to variant, audience, scale, name, products, colours) | Feeds both the clarifier *and* the codegen agent, so neither re-derives it |
| **L4** `l4_context` | Tree-sitter AST map (bodies elided with `⋮`) plus versioned persona prompt | About 70% token saving versus dumping files |
| **L5** `l5_assemble` | tiktoken budget and sliding-window trim | **Never splits a tool_call/tool_response pair.** Splitting breaks the chat state machine downstream |

**Concurrency detail worth noting** (`engine.py:112-144`): the pure-CPU work
(regex injection, masking, tier-1 heuristic) runs inline, then moderation, the
LLM safety screen, the vault write, and the tier-2 embedding all fire as
concurrent tasks. The multilingual injection check therefore costs close to zero
additional latency.

**Caching:** an exact-match result cache keyed by normalized-prompt hash. But we
**never cache a response that masked secrets**, because its `vault_id` would
dangle once the 15-minute TTL expires.

### 4.2 Clarifier (`prompt_engine/clarify/`)

Runs **only for fresh BUILD** requests, never for edits.

| Node | What it does |
|---|---|
| `analyze` | One `gpt-4o-mini` call detects the sector, the missing required slots, and a first ask/don't-ask judgment |
| `gate` | **Pure code, no model.** Safety rules applied over the LLM's judgment |
| `plan_questions` | One call produces 2 to 7 typed questions. Colour swatches come from curated code, not the LLM |
| `ask` | `interrupt()` persists state and returns the questions to the UI |
| `merge` | Folds answers into an enriched brief |

Ten sector specs (`landing_page`, `portfolio`, `crm`, `booking_scheduling`,
`ecommerce_india`, and others) define which slots are *required*, grouped into
three parent categories (websites, web_apps, ecommerce).

### 4.3 Codegen agent (`agents/codegen/`)

Nine tools, all anchored under `/workspace/repo`: `list_tree`, `read_file`,
`write_file`, `edit_file`, `delete_file`, `search`, `glob`, `run_cmd`, `finish`.

Key mechanisms:

| Mechanism | Effect |
|---|---|
| **Model tiering** | `claude-sonnet-4-6` for the first BUILD, `claude-haiku-4-5` for edits, routed automatically by model name |
| **Prompt caching** | About 80% of input tokens served from cache. A build re-sends the same big prefix 20+ times |
| **Parallel tool-use** | Read-only tools batched into one turn via `asyncio.gather` |
| **Bounded** | 40-step cap, temperature 0.3, 180 s per call, 16k max output tokens |
| **Provider routing** | `claude*` goes to Anthropic or Bedrock, `gemini*` to Gemini, everything else to OpenAI |

Every tool call and result is streamed to the browser, so the build is fully
auditable in the chat. This is a product feature, not just debugging.

---

## 5. What's actually measured

Honest numbers, with their sample sizes attached.

**Intent and clarifier** (43 labeled cases, scikit-learn plus an LLM judge):

| Metric | Result |
|---|---|
| Intent accuracy | **100%** (macro-F1 0.875) across English, Hindi, Hinglish |
| Question quality | **0.91 / 1.0**, 91% pass (independent LLM judge, 66 questions) |
| Ask/don't-ask | 80% accuracy, **100% recall**, precision 0.71, kappa 0.61 |

**Codegen** (5 live Modal builds, `claude-sonnet-4-6`):

| Metric | Result |
|---|---|
| Build-success rate | **5/5.** Every run ended on a green build |
| Total time (prompt to running app) | **~119 s** mean (p50 115 s, range 78 to 153 s) |
| Steps per build | 10 mean (range 8 to 12, of a 40 cap) |
| Provisioning | 3.7 s, fully hidden behind Q&A |
| Input tokens from cache | **~80%** |
| Versus the Gemini baseline (n=1) | 2.5x faster, half the steps |
| Regression tests | 33/33 passing |

**Scope caveat, stated plainly:** n = 5, all MVP-class marketing and landing
prompts. Build success is partly true *by construction*, because the agent can't
finish on a red build. It's a strong reproducible signal, not a guarantee over
complex briefs.

And it has a blind spot we can now name: because every benchmark prompt was a
landing page, **the benchmark could never have surfaced the CRM bug in §6b**.
Five of ten sectors have never been measured at all.

---

## 6. What's in flight right now (uncommitted)

So you know what's moving under your feet. About 1,170 lines across 13 files:

- **Annotated-image input** (`annotate.py`): the user draws on a reference image,
  and a vision "interpreter" turns the markup into a numbered change-spec. The
  **builder only ever sees the clean image**, so it can't reproduce the drawn
  circles and arrows. Fails open to a text summary.
- **Per-build token accounting and cost** (`TokenUsage`): input, output, cache
  read and write, total, calls, plus USD when `MODEL_PRICES` is configured. Empty
  by default so we never report a guessed price.
- **AWS Bedrock routing** for Claude, behind one env var
  (`AWS_BEARER_TOKEN_BEDROCK`).
- **`ENGINE_CHAT_PROVIDER`** moves all four internal LLM call sites (tier-3
  classify, injection screen, design signals, clarify plan) off a dead key with
  one env var. It works because all four use OpenAI-compatible `chat.completions`
  with `json_schema`, which Gemini's endpoint supports.
- **Randomized art direction** (`_design_direction()`): multi-axis variation so
  successive builds in the same category don't look identical.

## 6b. Next up: the knowledge layer (design approved 2026-08-20)

**Start with the bug that motivates it, because it's live in what we ship today.**

`codegen.tanstack.v1.md` line ~185 reads:

> Every build MUST include at least ONE scrubbed scroll-scene

Two of our ten sectors are `internal_admin_crud` and `crm`. **Asking N0 for a CRM
today instructs the agent to build scroll cinema into an admin tool**, and the
random `_SCENE_TREATMENTS` and `_MOTION_SIGNATURES` pools get sampled for it too.

That is a correctness bug, not a taste bug, and no amount of prompt tuning fixes
it: the rule is *right* for `landing_page` and *wrong* for `crm`. It is also
invisible in our benchmark, because all five prompts were landing pages. That is
the strongest argument yet for widening the eval set (Q7).

The fix is a layered knowledge base. Full spec:
[`docs/superpowers/specs/2026-08-20-rag-structure-skills-design.md`](superpowers/specs/2026-08-20-rag-structure-skills-design.md).

| Layer | Answers | Granularity | Count |
|---|---|---|---|
| **Structure JSON** | Which sections exist? | sector | 10 |
| **Skill pack** | What aesthetic laws apply? | parent | 3 |
| **Template descriptor** | What arrangement and frame? | cross-category | N |
| **Random pools** | What fills the unpinned axes? | parent | n/a |

Skills sit at the **parent** level and structures at the **sector** level because
the two diverge at different altitudes. Aesthetic policy splits three ways
(cinema, density, trust), while page anatomy splits ten ways: a portfolio needs
selected-work, a blog needs a post feed. That's 13 hand-authored files, not 20,
with no duplication between siblings.

**The decisions worth arguing with:**

- **We store sections, never components.** A *section* is a semantic slot
  (`pipeline-board`, `testimonials`). A *component* is the UI primitive that
  renders it (`Table`, `Card`), and 24 of those already live in the boilerplate.
  Storing components would duplicate the boilerplate and pull every site toward
  one look.
- **A section is a content contract, with no layout and no styling.** It carries
  `id`, `intent`, `required`, `content` slots, and `avoid`. The agent invents all
  composition. Fixing anatomy is exactly what converges every pricing page onto
  the same pricing page.
- **The monolith gets carved once** into an always-loaded invariant core (routing,
  the `#/` alias, SSR rules, build-breakers) and per-parent aesthetic packs. The
  test for core membership: *is this rule wrong for any of the ten sectors?*
- **Assembly order is load-bearing**: core, then skill, then structure, then
  template, then random, then brief. Most-static first, because that's what
  protects the ~80% cache-read rate.
- **No embeddings.** The retrieval signal (category, variant, tone) is already
  structured metadata, so vector search over it would be a worse `WHERE` clause.
  No template *code* is stored to embed.
- **Fail-open, and v1 touches the codegen agent only.** The clarifier keeps its
  `key_slots` untouched so its 100%-recall gate stays comparable.

**The test that matters:** assert a `crm` build's composed prompt contains zero
scroll-cinema directives, with a `landing_page` control asserting the mandate
survives where it belongs.

---

## 7. Open questions: this is where I want your feedback

> **Q1. Is the three-layer split right?**
> Prompt Engine, clarifier and codegen agent are separable and separately
> testable. The cost is three hops and three failure modes. Would you collapse
> any two of them?

> **Q2. Fail-open versus fail-closed.**
> Moderation and the clarifier fail *open*. Injection detection fails *closed*.
> Is that the right split? The argument for open moderation is availability. The
> argument against is that an outage silently removes a safety layer.

> **Q3. Clarifier precision is 0.71.**
> It never builds on a vague prompt (recall 1.0) but over-asks roughly 3 times in
> 10. Is an unnecessary questionnaire worse than an unnecessary rebuild? I've
> assumed no. Push back if you think the friction costs us more than it saves.

> **Q4. Is the 0.5 injection threshold defensible?**
> One clear regex signature scores 0.7 and blocks on its own. Has anyone hit a
> false positive on a legitimate build prompt?

> **Q5. The vector tier's 0.35 cosine distance.**
> Tuned by hand. Nobody has swept it against the eval set. Worth doing?

> **Q6. Hand-rolled agent loop versus a framework.**
> About 640 lines we fully control (caching, parallel tools, provider routing,
> step cap) against maintenance burden and a bus factor of one. At what team size
> does this flip?

> **Q7. n = 5 is not a benchmark.**
> What would make you actually trust the build-success number? My instinct is 30+
> prompts spanning complexity tiers, including deliberately hard ones. What should
> be in that set?

> **Q8. The 40-step cap.**
> Builds average 10 steps, so the cap has never bound. Is it a real safety net, or
> a number that will silently truncate our first genuinely complex build?

> **Q9. Does the knowledge layer (§6b) help, or homogenize?**
> Retrieval should raise the floor on quality. It may also make every site look
> like a template. The design hedges three ways: we store sections not components,
> section contracts carry no layout or styling, and random pools still fill every
> axis a template leaves unpinned. Is three hedges enough, or does any stored
> structure inevitably converge the output?

> **Q10. Is carving the 459-line prompt worth the risk?**
> It currently produces 5/5 green builds. Splitting it into an invariant core plus
> three aesthetic packs means that if the carve drops one invariant (an SSR rule,
> the import alias) builds break in a way the benchmark may not catch. Is the CRM
> bug worth that exposure, or should the packs be additive-only until we have a
> wider eval set?

> **Q11. Where do the design pools belong?**
> The plan moves `_ARCHETYPES`, `_MOTION_SIGNATURES` and `_SCENE_TREATMENTS` out
> of `service.py` into skill-pack YAML frontmatter, so `web_apps` can declare
> `scene_treatments: []` and make the CRM bug structurally impossible. But
> `_PALETTES` stays global, on the theory that a brand hue is agnostic to site
> type. Should a CRM really have the same palette range as a fashion storefront?

---

## 8. How to look at it yourself

```bash
# Python engine, :8000, /docs for the API
uvicorn --app-dir src n0_pipeline.api.main:app --reload

# Accuracy harness, writes eval/report.md
python -m eval.run_eval

# Tests
pytest tests/
```

**Reading order if you have 20 minutes:**

1. `src/n0_pipeline/prompt_engine/engine.py`, the whole pipeline in 292 lines
2. `src/n0_pipeline/api/routes/ws.py`, the flow including the parallel-provisioning dance
3. `src/n0_pipeline/agents/codegen/service.py`, the agent loop

**Deeper docs:**

- [`ARCHITECTURE.md`](../ARCHITECTURE.md), diagrams for L1 to L5
- [`GUARDRAILS.md`](GUARDRAILS.md), threat model and component rationale
- [`MODAL_CODEGEN_AGENT.md`](MODAL_CODEGEN_AGENT.md), build layer and benchmarks
- [`Clarification_Agent_and_Intent_Flow.md`](Clarification_Agent_and_Intent_Flow.md), the clarifier
- [`superpowers/specs/2026-08-20-rag-structure-skills-design.md`](superpowers/specs/2026-08-20-rag-structure-skills-design.md), the knowledge layer in full

---

## 9. The one-paragraph version, if you only read one thing

We're betting that a good app builder is mostly *not* an agent. It's a cheap,
deterministic gateway that makes input safe and understood, then a small state
machine that asks one round of sharp questions instead of guessing, and only then
a bounded, self-verifying agent that can't declare success until the code
compiles. The measured result so far is about 2 minutes from sentence to running
app, 100% intent accuracy on 43 cases, and 5/5 green builds, on a deliberately
small sample. **Tell me which of the five bets in §2 you think is wrong.**
