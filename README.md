# Prompt Engine

The intelligent gateway for an AI-powered application builder. It does **not**
generate application code. It normalizes unstructured user input, secures it
against injection and credential leaks, identifies micro-intent, retrieves
modular codebase context deterministically, and validates the token budget
before handing a **hydrated context payload** to the downstream Router.

```
User ──▶ [ Prompt Engine ] ──▶ Router ──▶ Live Preview ──▶ Sandbox ──▶ Deploy
```

## Pipeline

| # | Stage | Module | What it does |
|---|-------|--------|--------------|
| 1 | Ingestion & Normalization | `services/ingest.py` | `ftfy` repair → NFKC normalize → SHA-256 cache key |
| 2 | Guardrails & Sandwich Shield | `services/guardrails.py` | Prompt-injection detection + **semantic content moderation** (abuse/hate/sexual/violence) + PII/credential masking into a secure vault |
| 3 | Intent Classification | `services/classifier.py` | Heuristics → pgvector similarity → `gpt-4o-mini` fallback |
| 4 | AST Context Enrichment | `services/enrichment.py` | Tree-sitter symbol map (bodies elided `⋮`) + versioned system prompts |
| 5 | Validation & Trimming | `services/trimmer.py` | `tiktoken` budget + pair-safe sliding-window trim |

## Knowledge layer (retrieval-augmented design direction)

An opt-in layer that replaces random-pool sampling with retrieval when composing
a build's design direction. Off by default — with the flag off, the codegen path
is byte-identical to before.

| Flag | Default | What it does |
|------|---------|--------------|
| `ENABLE_KNOWLEDGE_RETRIEVAL` | `False` | Outer gate. Retrieves a sector **structure** (page anatomy, required sections, min/max content), the structure's parent **skill pack** (house rules for motion/layout/archetypes, e.g. no scroll cinema on admin tools), and the best-matching **template** (pinned archetype/palette/motion), and composes them into the DESIGN DIRECTION block instead of sampling the random pools. Fail-open: missing or malformed knowledge files fall back to the random pools. |
| `ENABLE_KNOWLEDGE_EMBEDDINGS` | `True` | Sub-flag, only matters when the outer flag is on. Blends semantic similarity (cosine, on a pre-computed template vector cache) into template matching on top of BM25 keyword search — catches queries with zero keyword overlap. Costs one embedding call per build. Fail-open: if the call errors or the cache is missing/stale, matching silently falls back to BM25 alone. |

```
data/structures/*.json   6 sector definitions (crm, ecommerce_india, internal_admin_crud,
                          landing_page, portfolio, other) — pages, sections, content bounds
data/skills/*.md         3 parent skill packs (web_apps, websites, ecommerce) — archetype/
                          motion/scene pools and aesthetic house rules per structure family
data/templates/          6 pre-authored visual templates, matched by category + BM25 +
templates.json           optional semantic similarity, with an optional pinned archetype/
                          palette/motion/scene per template
```

Relevant modules: `knowledge/loader.py` (read + validate authored files), `knowledge/seeder.py`
(SQLite + FTS5 index, `--embed` to build the template vector cache), `knowledge/store.py`
(retrieval: category filter → BM25 → semantic blend → variant boost), `knowledge/compose.py`
(assembles the DESIGN DIRECTION block), `knowledge/embeddings.py` (template vector cache,
cosine similarity).

```bash
# Warm/rebuild the on-disk template embedding cache (after editing template tone/vibe text)
python -m n0_pipeline.knowledge.seeder --embed

# Validate authored knowledge data
python -m n0_pipeline.knowledge.seeder

# Retrieval-only demo — no sandbox, prints the composed direction (add --compare to see it
# against a random-pool bake for the same query)
python -m scripts.rag_demo --compare "a CRM for a solar installer to track leads and deals"
```

## Graceful degradation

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

## Quick start (local)

Requires Python 3.11+ and a reachable Postgres with the `pgvector` extension
available (the app runs `CREATE EXTENSION vector` automatically on startup).

```bash
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt

cp .env.example .env          # set OPENAI_API_KEY + DATABASE_URL

uvicorn --app-dir src n0_pipeline.api.main:app --reload   # API + test console on :8000
python -m scripts.seed          # one-time: seed tier-2 intent utterances
```

Then open the **test console** at <http://localhost:8000/ui> or the interactive
API docs at <http://localhost:8000/docs>.

> **Presidio note:** to enable the production PII path also run
> `python -m spacy download en_core_web_lg`. Without it, the regex fallback is used.

### Optional: multilingual embeddings (Gemini) + Redis cache

- Set `GEMINI_API_KEY` in `.env` to switch tier-2 embeddings to the multilingual
  `gemini-embedding-001` (via Google's OpenAI-compatible endpoint). **Re-seed after
  switching** — embeddings from different models aren't comparable: `python -m scripts.seed`.
- Set `REDIS_URL` to back the result cache, embedding cache, and secret vault with
  Redis (required for horizontal scaling — the in-process fallback is single-node).
- `GET /api/v1/engine/health` reports the active embedding provider and cache backend.

## API

### `POST /api/v1/engine/process`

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

### `POST /api/v1/engine/seed`

Embed + persist labeled utterances for tier-2 routing (see
`scripts/default_utterances.json`).

### `GET /api/v1/engine/health`

Liveness + capability report.

## Secret re-injection (downstream contract)

Masked secrets are stored in a short-lived, session-scoped vault keyed by the
`vault_id` returned in `guardrails`. **Only the secure sandbox VM** should call
`vault.reinject(vault_id, text)` to restore originals at execution time.
Mappings expire after `VAULT_TTL_SECONDS` (default 900s).

## Token budget & the tool-pair safety rule

The trimmer drops the oldest history first to fit
`MAX_CONTEXT_TOKENS - RESPONSE_RESERVE_TOKENS`. It groups each assistant
`tool_calls` message with its answering `tool` messages into one atomic unit and
**never** splits the pair — splitting corrupts the chat state machine and crashes
downstream agents.

## Tests

```bash
export OPENAI_API_KEY=sk-dummy   # config requires it; offline tests don't call out
pytest -q                        # network-free smoke tests for deterministic stages
```

## Configuration

All settings come from the environment / `.env` — see `.env.example` for the full
list (OpenAI models, `DATABASE_URL`, token budget, intent distance threshold,
optional Prompt Guard / Langfuse credentials).
