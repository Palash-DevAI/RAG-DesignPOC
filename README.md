# RAG Design POC

**Can retrieving curated design knowledge at build time make a generated app
correct for the kind of app it is** — instead of one look being applied to
every request? Concretely: does it stop the builder putting cinematic scroll
effects into a CRM?

This repo is a proof of concept for that question, built on top of an
existing AI app-builder pipeline (the **Prompt Engine**, described at the
bottom). The POC adds a retrieval layer in front of the code-generation step:
instead of picking a random layout/motion/palette combination for every
build, it looks up what this *kind* of app actually needs and composes that
into the build instructions — off by default, fail-open if anything about it
breaks.

## The approach

Four layers, applied in order, each one narrowing what's left to randomness:

1. **What sections this kind of app needs** — a **structure**: page anatomy,
   required sections, min/max content per section (e.g. a CRM needs a
   pipeline board, a contacts table, record detail — a portfolio doesn't).
2. **How this family should look** — a **skill pack**: the house rules for
   the structure's parent category (`web_apps`, `websites`, `ecommerce`).
   This is where "no scroll cinema on an admin tool" actually lives — the
   `web_apps` skill pack declares an *empty* scene-treatment pool, so a
   cinematic scene isn't discouraged, it's structurally impossible to sample.
3. **Which visual frame to use** — a **template**: a pre-authored archetype
   (e.g. "Operator Console" for CRM/admin tools, "Cinematic Launch" for a
   flagship landing page), matched by category, keyword search, and
   (optionally) semantic similarity to the request.
4. **Random choices fill whatever the frame leaves open** — anything a
   template doesn't pin (palette, secondary motion, etc.) still comes from
   the original random pools, so output stays varied rather than converging
   to one look.

**Delivery:** one switch (`ENABLE_KNOWLEDGE_RETRIEVAL`), off by default. If
the knowledge layer fails or the files are missing/malformed, the build
silently falls back to the old random-pool behavior — the switch cannot
break a build.

**Storage:** plain authored files in the repo (JSON structures, Markdown
skill packs, a JSON template catalogue), indexed into an in-memory SQLite
database with full-text search (FTS5) at process start. Retrieval is
category filter → BM25 keyword search → optional semantic blend → variant
boost. The semantic blend (`ENABLE_KNOWLEDGE_EMBEDDINGS`, on by default once
the outer flag is on) uses a pre-computed cosine-similarity cache over
template descriptions, and exists to catch requests with zero keyword
overlap with a template's text (e.g. "feels like a village market stall" →
a template about handmade/artisan goods).

## What's measured

- **Primary result:** a CRM build request, with retrieval on, produces **0**
  cinematic-scroll terms (*scrub, pinned, three.js, parallax,
  scroll-scrubbed, scene treatment, cinematic, lenis*) versus 2 issued by the
  random baseline. Automated as `test_crm_build_gets_no_scroll_cinema`, with
  a paired control `test_landing_page_control_still_gets_cinema` proving the
  cinematic instruction still fires where it should — so this isn't "motion
  switched off everywhere."
- **Test suite:** 73 tests passing, 25 of them in `tests/test_knowledge.py`
  covering the knowledge layer.
- **Live builds:** 2 of 3 tested end-to-end sandbox builds succeeded fully;
  see limitations below.

**Known gaps:** visual quality / "sameness" is unmeasured — this proves
output is *appropriate to the app type*, not that it looks better. 6 of 10
target app types are authored (rest fall back to a generic default). App
type detection is a hand-written keyword list. The question-asking agent
isn't wired to the section-level questions the structures define.

## How to run it

Everything below works with **no sandbox and no API key beyond what
`rag_demo.py` needs** for the optional semantic step — the retrieval-only
path is free and instant.

```bash
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
```

### 1. Retrieval only (safest — no sandbox, no build cost)

Prints the composed design direction for a request. `--compare` prints the
old random-pool output alongside it.

```bash
PYTHONPATH=src .venv/bin/python -m scripts.rag_demo --compare \
  "a CRM for a solar installer to track leads and deals"

# Useful flags:
--variant minimal          # override the design variant (warm/bold/minimal/playful/professional)
--business-type "bakery"   # override the business-type signal
--list                     # print the knowledge base inventory, no prompt needed
```

### 2. Live build (spins up a cloud sandbox, 1–15 min, costs money)

```bash
ENABLE_KNOWLEDGE_RETRIEVAL=true \
CODEGEN_BUILD_MODEL=global.anthropic.claude-sonnet-5 \
PYTHONPATH=src .venv/bin/python -u -m scripts.codegen_smoke \
  "<prompt>" --provision --intent BUILD
```

`ENABLE_KNOWLEDGE_RETRIEVAL` only applies to the one command it's set on —
there's nothing to toggle back off. Final output line is a `Preview:` URL;
confirm it's live with `curl -s -o /dev/null -w "%{http_code}\n" "<url>"`
(want `200`).

**Terminate the sandbox when done** — sandboxes bill while running:

```bash
KEY=$(grep '^SANDBOX_API_KEY=' .env | cut -d= -f2- | tr -d '"')
curl -s -X DELETE -H "authorization: Bearer $KEY" \
  "http://localhost:3000/api/sandboxes/<sandbox-id>" -w "\nHTTP %{http_code}\n"   # want 204
```

### 3. Tests

```bash
.venv/bin/python -m pytest tests/ -q                    # 73 passing
.venv/bin/python -m pytest tests/test_knowledge.py -v   # 25 knowledge-layer tests

# Validate the authored knowledge data independently of pytest:
PYTHONPATH=src .venv/bin/python -m n0_pipeline.knowledge.seeder    # want "validation : clean"
```

### 4. Semantic embeddings

```bash
# Rebuild the template vector cache after editing any template's tone/vibe/best-for text:
PYTHONPATH=src .venv/bin/python -m n0_pipeline.knowledge.seeder --embed
```
If the cache is missing or stale, matching silently falls back to keyword-only — this never
breaks a build, it just quietly loses the semantic boost.

## Knowledge layer — what's on disk

```
data/structures/*.json   6 sector definitions (crm, ecommerce_india, internal_admin_crud,
                          landing_page, portfolio, other) — pages, sections, content bounds
data/skills/*.md         3 parent skill packs (web_apps, websites, ecommerce) — archetype/
                          motion/scene pools and aesthetic house rules per structure family
data/templates/          6 pre-authored visual templates, matched by category + BM25 +
templates.json           optional semantic similarity, with an optional pinned archetype/
                          palette/motion/scene per template
```

Relevant modules: `knowledge/loader.py` (read + validate authored files),
`knowledge/seeder.py` (SQLite + FTS5 index, `--embed` to build the template
vector cache), `knowledge/store.py` (retrieval pipeline), `knowledge/compose.py`
(assembles the DESIGN DIRECTION block, async — embeds the query),
`knowledge/embeddings.py` (template vector cache, cosine similarity).

Config flags (see `config.py` for the live source of truth):

```python
enable_knowledge_retrieval: bool = False    # outer gate — everything above requires this
enable_knowledge_embeddings: bool = True    # semantic sub-flag, only matters if the above is on
```

---

## The underlying engine (Prompt Engine)

The knowledge layer sits in front of the codegen step of a larger pipeline
that normalizes unstructured user input, secures it against injection and
credential leaks, identifies micro-intent, retrieves modular codebase
context deterministically, and validates the token budget before handing a
hydrated context payload to the downstream Router.

```
User ──▶ [ Prompt Engine ] ──▶ Router ──▶ Live Preview ──▶ Sandbox ──▶ Deploy
```

| # | Stage | Module | What it does |
|---|-------|--------|--------------|
| 1 | Ingestion & Normalization | `services/ingest.py` | `ftfy` repair → NFKC normalize → SHA-256 cache key |
| 2 | Guardrails & Sandwich Shield | `services/guardrails.py` | Prompt-injection detection + semantic content moderation (abuse/hate/sexual/violence) + PII/credential masking into a secure vault |
| 3 | Intent Classification | `services/classifier.py` | Heuristics → pgvector similarity → `gpt-4o-mini` fallback |
| 4 | AST Context Enrichment | `services/enrichment.py` | Tree-sitter symbol map (bodies elided `⋮`) + versioned system prompts |
| 5 | Validation & Trimming | `services/trimmer.py` | `tiktoken` budget + pair-safe sliding-window trim |

### Graceful degradation

The engine boots and runs end-to-end with **only an OpenAI key + Postgres**.
Optional production integrations degrade cleanly when absent:

| Capability | Production path | Fallback when unavailable |
|------------|-----------------|---------------------------|
| Injection detection | `meta-llama/Llama-Prompt-Guard-2-86M` (transformers) | Deterministic regex heuristic |
| Content moderation | OpenAI Moderation API (`omni-moderation-latest`) | Disabled (fail-open) if API unreachable |
| PII masking | Microsoft Presidio | Regex (email / phone) |
| Credential masking | Custom regex (always on) | — |
| AST mapping | Tree-sitter language pack | Regex signature extractor |
| Versioned prompts | Langfuse SDK | Local files in `src/n0_pipeline/prompt_engine/prompts/` |

`GET /api/v1/engine/health` reports which paths are active.

### Quick start (engine API, local)

Requires Python 3.11+ and a reachable Postgres with the `pgvector` extension
available (the app runs `CREATE EXTENSION vector` automatically on startup).

```bash
cp .env.example .env          # set OPENAI_API_KEY + DATABASE_URL

uvicorn --app-dir src n0_pipeline.api.main:app --reload   # API + test console on :8000
python -m scripts.seed          # one-time: seed tier-2 intent utterances
```

Then open the test console at <http://localhost:8000/ui> or the interactive
API docs at <http://localhost:8000/docs>.

> **Presidio note:** to enable the production PII path also run
> `python -m spacy download en_core_web_lg`. Without it, the regex fallback is used.

**Optional: multilingual embeddings (Gemini) + Redis cache**

- Set `GEMINI_API_KEY` in `.env` to switch tier-2 embeddings to the multilingual
  `gemini-embedding-001` (via Google's OpenAI-compatible endpoint). **Re-seed after
  switching** — embeddings from different models aren't comparable: `python -m scripts.seed`.
- Set `REDIS_URL` to back the result cache, embedding cache, and secret vault with
  Redis (required for horizontal scaling — the in-process fallback is single-node).
- `GET /api/v1/engine/health` reports the active embedding provider and cache backend.

### API

**`POST /api/v1/engine/process`**

```bash
curl -s http://localhost:8000/api/v1/engine/process \
  -H 'content-type: application/json' \
  -d '{
    "user_input": "change the navbar color and deploy",
    "session_id": "demo-1",
    "history": [],
    "files": [
      {"path": "src/Nav.tsx", "language": "tsx",
       "content": "export function Nav(){ return <nav/> }"}
    ]
  }' | jq
```

Returns an `EngineResponse` with: `ingest` (hash, repaired flag), `guardrails`
(verdict, injection score, masked entities, vault id), `classification` (intent,
tier, confidence), `enrichment` (symbol map, prompt refs), `tokens` (budget
accounting), and the `payload` handed to the Router.

**`POST /api/v1/engine/seed`** — embed + persist labeled utterances for
tier-2 routing (see `scripts/default_utterances.json`).

**`GET /api/v1/engine/health`** — liveness + capability report.

### Secret re-injection (downstream contract)

Masked secrets are stored in a short-lived, session-scoped vault keyed by the
`vault_id` returned in `guardrails`. **Only the secure sandbox VM** should call
`vault.reinject(vault_id, text)` to restore originals at execution time.
Mappings expire after `VAULT_TTL_SECONDS` (default 900s).

### Token budget & the tool-pair safety rule

The trimmer drops the oldest history first to fit
`MAX_CONTEXT_TOKENS - RESPONSE_RESERVE_TOKENS`. It groups each assistant
`tool_calls` message with its answering `tool` messages into one atomic unit and
**never** splits the pair — splitting corrupts the chat state machine and crashes
downstream agents.

### Engine tests

```bash
export OPENAI_API_KEY=sk-dummy   # config requires it; offline tests don't call out
pytest -q                        # network-free smoke tests for deterministic stages
```

### Configuration

All settings come from the environment / `.env` — see `.env.example` for the full
list (OpenAI models, `DATABASE_URL`, token budget, intent distance threshold,
optional Prompt Guard / Langfuse credentials, and the two knowledge-layer flags above).
