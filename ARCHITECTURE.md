# Prompt Engine — Architecture

The Prompt Engine is the intelligent gateway of an AI app builder. It takes raw,
untrusted user input and produces a **clean, secure, intent-tagged, context-
hydrated, token-budgeted payload** for the downstream Router. It does **not**
generate application code.

> All diagrams below are [Mermaid](https://mermaid.js.org/) and render natively
> on GitHub / VS Code (Markdown Preview Mermaid) / most Markdown viewers.

---

## 1. System context

Where the Prompt Engine sits in the overall product.

```mermaid
flowchart LR
    U([👤 User]) -->|prompt + history + files| PE[["🧠 Prompt Engine<br/>(this service)"]]
    PE -->|HydratedPayload| RT[Router]
    RT --> LP[Live Preview]
    LP --> SB[Sandbox VM]
    SB --> DP[Deploy]

    PE <-->|embeddings · gpt-4o-mini · moderation| OAI[(OpenAI API)]
    PE <-->|vectors · cache| DB[(Postgres + pgvector)]
    PE <-.->|versioned prompts| LF[(Langfuse*)]
    SB <-.->|reinject secrets by vault_id| V[[Secure Vault]]
    PE -.-> V

    classDef ext fill:#1f2937,stroke:#60a5fa,color:#e5e7eb;
    classDef self fill:#0b3d2e,stroke:#34d399,color:#d1fae5;
    class OAI,DB,LF,RT,LP,SB,DP ext;
    class PE,V self;
```

`*` Langfuse is optional — falls back to local prompt files.

---

## 2. End-to-end pipeline (every block)

The full request lifecycle through all five layers. Diamonds are decision/branch
points; dashed arrows are graceful fallbacks; cylinders/rounded-rects are
external services.

```mermaid
flowchart TD
    REQ[/"POST /api/v1/engine/process<br/>EngineRequest"/] --> VAL{Pydantic v2<br/>schema valid?}
    VAL -- no --> ERR422[/"422 validation_error<br/>ErrorResponse"/]
    VAL -- yes --> I1

    %% ---------- LAYER 1 ----------
    subgraph L1["1 · INGEST (ingest.py)"]
        direction TB
        I1["ftfy.fix_text()<br/>repair mojibake / encodings"] --> I2["unicodedata NFKC<br/>defeat homoglyph smuggling"]
        I2 --> I3["build canonical prompt<br/>history + user turn"]
        I3 --> I4["SHA-256 → prompt_hash<br/>cache key"]
    end

    %% ---------- LAYER 2 ----------
    I4 --> G1
    subgraph L2["2 · GUARDRAILS (guardrails.py) — screen()"]
        direction TB
        G1["A. Injection detection"] --> GD{"blocked?<br/>injection ≥ 0.5<br/>OR moderation flag"}
        G2["B. Content moderation"] --> GD
        G3["C. Sandwich masking"] --> GD
    end
    GD -- yes --> BLK[/"422 guardrail_blocked<br/>polite user message<br/>technical reason → logs"/]
    GD -- no --> T1

    %% ---------- LAYER 3 ----------
    subgraph L3["3 · CLASSIFY (classifier.py) — 3-tier cascade"]
        direction TB
        T1{"Tier 1: Heuristics<br/>slash cmds + verb regex"}
        T1 -- match --> DONE3["intent + persona ref"]
        T1 -- miss --> T2{"Tier 2: pgvector<br/>cosine ≤ 0.35?"}
        T2 -- match --> DONE3
        T2 -- miss --> T3["Tier 3: gpt-4o-mini<br/>strict JSON schema"]
        T3 --> DONE3
    end

    %% ---------- LAYER 4 ----------
    DONE3 --> E1
    subgraph L4["4 · ENRICH (enrichment.py) — Hydration Pattern"]
        direction TB
        E1["Tree-sitter parse files<br/>extract symbols, elide bodies ⋮"] --> E3["compose system prompt<br/>persona + base rules"]
        E2["fetch versioned prompts<br/>Langfuse → local files"] --> E3
    end

    %% ---------- LAYER 5 ----------
    E3 --> TR1
    subgraph L5["5 · TRIM (trimmer.py) — token gatekeeper"]
        direction TB
        TR1["tiktoken count<br/>system · context · history · user"] --> TR2["group atomic units<br/>tool_call ⇄ tool_response"]
        TR2 --> TR3["sliding-window trim<br/>drop oldest, never split pairs"]
        TR3 --> TR4["assemble messages<br/>+ TokenAccounting"]
    end
    TR4 --> OUT[/"200 EngineResponse<br/>+ HydratedPayload → Router"/]

    %% external touchpoints
    G2 -. moderation API .-> OAI[(OpenAI)]
    G3 -. store secrets .-> VAULT[[Secure Vault]]
    T2 -. embed + cosine .-> DBV[(pgvector)]
    T3 -. classify .-> OAI
    E2 -. optional .-> LFEXT[(Langfuse)]

    classDef ext fill:#1f2937,stroke:#60a5fa,color:#e5e7eb;
    classDef stop fill:#3f1d1d,stroke:#f87171,color:#fecaca;
    classDef ok fill:#0b3d2e,stroke:#34d399,color:#d1fae5;
    class OAI,DBV,LFEXT,VAULT ext;
    class ERR422,BLK stop;
    class OUT ok;
```

---

## 3. Layer 2 zoom — Guardrails & Sandwich Shield

The only layer that can stop the pipeline. Three independent checks.

```mermaid
flowchart TD
    IN["normalized user text"] --> A1 & B1 & C1

    subgraph A["A · Injection / jailbreak"]
        A1{"Llama-Prompt-Guard-2-86M<br/>loaded?"}
        A1 -- yes --> A2["transformers pipeline<br/>→ malicious score"]
        A1 -- "no (fallback)" --> A3["regex signatures<br/>ignore previous… · DAN…"]
    end

    subgraph B["B · Content moderation"]
        B1["OpenAI Moderation API<br/>omni-moderation-latest"]
        B1 --> B2["category flags:<br/>harassment, hate, sexual,<br/>violence, self-harm…"]
        B1 -. "API down (fail-open)" .-> B3["not blocked + log"]
    end

    subgraph C["C · Sandwich masking"]
        C1{"Presidio available?"}
        C1 -- yes --> C2["Presidio Analyzer<br/>EMAIL, PHONE"]
        C1 -- "no (fallback)" --> C3["regex PII"]
        C4["custom credential regex<br/>sk-… · service_role JWT ·<br/>JDBC · AWS · Bearer"]
        C2 --> C5["replace → MASKED placeholders"]
        C3 --> C5
        C4 --> C5
        C5 --> C6[("Secure Vault<br/>placeholder→secret<br/>TTL 15min, vault_id")]
    end

    A2 --> DEC
    A3 --> DEC
    B2 --> DEC
    DEC{"BLOCK if<br/>injection ≥ 0.5<br/>OR flagged category"}
    DEC -- block --> STOP["raise GuardrailBlockedError<br/>→ polite 422"]
    DEC -- pass --> MASKED["masked safe text →<br/>continues to Classify"]
    C5 --> MASKED

    classDef ext fill:#1f2937,stroke:#60a5fa,color:#e5e7eb;
    classDef stop fill:#3f1d1d,stroke:#f87171,color:#fecaca;
    class B1,C6 ext;
    class STOP stop;
```

---

## 4. Layer 3 zoom — Intent classification cascade

Cheapest tier first; only escalate when a tier abstains.

```mermaid
flowchart TD
    Q["query text"] --> H1

    subgraph H["Tier 1 · Heuristics (under 1ms)"]
        H1{"slash cmd or<br/>leading-verb regex<br/>match?"}
    end
    H1 -- yes --> RES["ClassificationResult<br/>intent · tier · confidence<br/>· persona_prompt_ref"]
    H1 -- no --> V1

    subgraph V["Tier 2 · pgvector (5–15ms)"]
        V1["embed query<br/>text-embedding-3-small"] --> V2[("cosine search<br/>labeled_utterances<br/>HNSW index")]
        V2 --> V3{"distance ≤ 0.35?"}
    end
    V3 -- yes --> RES
    V3 -- no --> G1

    subgraph G["Tier 3 · Generative (200–500ms)"]
        G1["gpt-4o-mini<br/>response_format = json_schema"]
    end
    G1 --> RES

    RES --> PERSONA["intent → persona ref<br/>persona.build.v1 …"]

    classDef ext fill:#1f2937,stroke:#60a5fa,color:#e5e7eb;
    class V1,V2,G1 ext;
```

Intents: `BUILD · MODIFY · DEBUG · DEPLOY · UNDO · QUESTION · CHAT · UNKNOWN`.

---

## 5. Layer 4 zoom — AST enrichment (Hydration Pattern)

```mermaid
flowchart TD
    F["uploaded files[]"] --> D{"language<br/>detected?"}
    D -- "yes + tree-sitter ok" --> TS["Tree-sitter AST walk"]
    D -- "no / unavailable" --> RX["regex signature extractor"]
    TS --> SYM["keep: classes, method sigs,<br/>imports, exports, types"]
    RX --> SYM
    SYM --> ELIDE["elide bodies with ⋮<br/>(~70% token savings)"]
    ELIDE --> CMAP["context_map"]

    P["persona_prompt_ref"] --> FETCH{"Langfuse<br/>enabled?"}
    FETCH -- yes --> LF[("Langfuse<br/>get_prompt")]
    FETCH -- no (fallback) --> LOCAL["src/n0_pipeline/prompt_engine/prompts/*.md"]
    LF --> COMPOSE
    LOCAL --> COMPOSE
    RULES["base rules ref<br/>react-ts.v12"] --> COMPOSE["compose system prompt<br/>persona + rules"]

    CMAP --> RESULT["EnrichmentResult"]
    COMPOSE --> RESULT

    classDef ext fill:#1f2937,stroke:#60a5fa,color:#e5e7eb;
    class LF ext;
```

Example output:

```
# Nav.tsx (tsx)
import React from "react";
export function Nav() ⋮
export class Panel ⋮
  render() ⋮
```

---

## 6. Layer 5 zoom — Token trimmer (tool-pair safety)

```mermaid
flowchart TD
    IN["system + context + history + user"] --> CNT["tiktoken: count each section"]
    CNT --> FIX["fixed cost = system + context + user"]
    FIX --> AVAIL["available = budget − fixed<br/>budget = MAX − RESPONSE_RESERVE"]
    AVAIL --> GRP["group history into ATOMIC UNITS"]

    subgraph SAFE["⚠ tool-pair safety rule"]
        GRP --> U1["assistant(tool_calls) + its tool(responses)<br/>= ONE unit (never split)"]
        U1 --> KEEP["keep newest units<br/>until budget exhausted"]
    end

    KEEP --> ASM["assemble final messages[]<br/>system(+context) → history → user"]
    ASM --> ACC["TokenAccounting<br/>totals · within_budget · trimmed count"]

    classDef warn fill:#3a2f0b,stroke:#d29922,color:#f6e7b8;
    class SAFE warn;
```

---

## 7. Repository layout (`src/n0_pipeline/`)

The codebase adopts the **N0 AI Pipeline** package layout — one package, with the
prompt engine's five stages as `l1…l5`. Production-future modules (worker,
orchestrator, harness, …) are present as documented stubs.

```text
src/n0_pipeline/
├── api/                     # FastAPI seam (HTTP intake)
│   ├── main.py              # app factory · CORS · lifespan · /ui /docs
│   └── routes/engine.py     # /process /build /clarify/resume /seed /health
├── contracts/               # Pydantic models — single source of truth
│   └── message.py · engine.py · clarify.py
├── prompt_engine/           # L1–L5 + engine + clarifier
│   ├── l1_normalize.py      # ingest: ftfy + NFKC + hash + language
│   ├── l2_guardrails.py     # injection · PII/secret mask · moderation
│   ├── l3_classify.py       # 3-tier intent cascade (CoT, state-aware)
│   ├── l4_context.py        # AST hydration + system-prompt compose
│   ├── l5_assemble.py       # tiktoken budget → HydratedPayload
│   ├── engine.py            # PromptEnginePipeline.run (wires L1–L5)
│   ├── signals.py           # design-brief extraction
│   ├── exits.py             # ExitKind: pass / block / clarify
│   ├── prompts/             # versioned persona / router / rules .md
│   └── clarify/             # LangGraph clarifier (graph·nodes·sectors·service·state)
├── agents/router.py         # generation step (gpt-4o / gemini-2.5-pro)
├── gateway/                 # model gateway (model_gateway.py + client.py)
├── infra/                   # db.py (pgvector) · redis.py (cache) · vault.py
├── config.py · logging.py · exceptions.py
└── worker/ orchestrator/ harness/ tools/ knowledge/ memory/ observability/ routing/   ← stubs
```

`eval/` (accuracy harness), `scripts/` (seed), `tests/` (mirror), and `web/` +
`frontend/` (UI) live at the repo root. Run: `uvicorn --app-dir src n0_pipeline.api.main:app`.

### Component map (what depends on what)

```mermaid
flowchart TD
    subgraph API["api/ — FastAPI seam"]
        MAIN["main.py<br/>CORS · lifespan · /ui /docs"]
        ROUTER["routes/engine.py<br/>/process /build /clarify/resume /seed /health"]
    end

    subgraph PE["prompt_engine/ — L1–L5 + engine"]
        PIPE["engine.py<br/>wires L1–L5"]
        ING["l1_normalize.py"]
        GRD["l2_guardrails.py"]
        CLS["l3_classify.py"]
        ENR["l4_context.py"]
        TRM["l5_assemble.py"]
        SIG["signals.py"]
        CLAR["clarify/ (LangGraph)"]
    end

    subgraph AGT["agents/ + gateway/"]
        RTR["router.py<br/>generation"]
        OAC["gateway/model_gateway.py"]
    end

    subgraph INFRA["infra/ — swappable I/O"]
        DBC["db.py<br/>SQLAlchemy + pgvector"]
        RDS["redis.py<br/>cache"]
        VLT["vault.py"]
    end

    subgraph CON["contracts/ — Pydantic models"]
        MSG["message.py"]
        ENG["engine.py"]
        CLF["clarify.py"]
    end

    CFG["config.py"]

    MAIN --> ROUTER --> PIPE
    PIPE --> ING & GRD & CLS & ENR & TRM & SIG
    PIPE --> CLAR
    ROUTER --> RTR
    GRD --> VLT & OAC
    CLS --> OAC & DBC
    CLAR --> OAC
    RTR --> OAC
    PIPE --> RDS
    ROUTER --> ENG & MSG
    CLAR --> CLF
    ING --> CFG
    CLS -.-> DBV[(pgvector)]
    GRD -.-> OAIX[(OpenAI)]
    OAC -.-> GEMX[(Gemini)]

    classDef ext fill:#1f2937,stroke:#60a5fa,color:#e5e7eb;
    class DBV,OAIX,GEMX ext;
```

---

## 8. Data model (Postgres + pgvector)

```mermaid
erDiagram
    LABELED_UTTERANCES {
        int      id PK
        text     utterance
        string   intent "indexed"
        string   persona_prompt_ref
        vector   embedding "Vector(1536), HNSW cosine"
        datetime created_at
    }
    PROMPT_CACHE {
        int      id PK
        string   prompt_hash "unique, indexed (SHA-256)"
        string   intent
        text     payload
        vector   embedding "Vector(1536), HNSW cosine"
        datetime created_at
    }
```

Both embedding columns use an **HNSW** index (`vector_cosine_ops`,
`m=16, ef_construction=64`) for fast approximate nearest-neighbor search.
`init_db()` runs `CREATE EXTENSION vector` + creates tables/indexes on startup.

---

## 9. Request sequence (happy path)

```mermaid
sequenceDiagram
    autonumber
    participant FE as Frontend
    participant API as FastAPI /process
    participant PIPE as Pipeline
    participant GRD as Guardrails
    participant OAI as OpenAI
    participant DB as pgvector
    participant TRM as Trimmer

    FE->>API: POST EngineRequest
    API->>PIPE: run()
    PIPE->>PIPE: 1. ingest (ftfy + NFKC + sha256)
    PIPE->>GRD: 2. screen(text)
    GRD->>OAI: moderation
    OAI-->>GRD: categories
    GRD-->>PIPE: verdict=safe + masked text
    PIPE->>OAI: 3a. embed (tier-2)
    PIPE->>DB: 3b. cosine search
    DB-->>PIPE: nearest intent (or miss → gpt-4o-mini)
    PIPE->>PIPE: 4. enrich (tree-sitter + prompts)
    PIPE->>TRM: 5. trim to budget
    TRM-->>PIPE: messages + accounting
    PIPE-->>API: EngineResponse
    API-->>FE: 200 + HydratedPayload
```

When guardrails block (step 5–6), the pipeline raises immediately and the API
returns a polite `422 guardrail_blocked` — steps 7+ never run.

---

## 10. Deployment topology (current POC)

```mermaid
flowchart LR
    subgraph DEV["Backend host (your laptop)"]
        UV["uvicorn :8000<br/>--host 0.0.0.0"]
        PG[(Postgres + pgvector :5432)]
        ENVF[".env<br/>OPENAI_API_KEY (secret)"]
        UV --- PG
        UV --- ENVF
    end

    FEDEV["Frontend dev laptop"] -->|LAN 192.168.29.204:8000<br/>or ngrok https URL| UV
    UV -->|HTTPS| OAI[(OpenAI API)]

    classDef ext fill:#1f2937,stroke:#60a5fa,color:#e5e7eb;
    class OAI ext;
```

Secrets and DB stay on the backend host; the frontend only needs the base URL.

---

## Tech stack at a glance

| Concern | Tech | Fallback |
|---------|------|----------|
| Web / async | FastAPI + Uvicorn | — |
| Validation | Pydantic v2 / pydantic-settings | — |
| DB + vectors | SQLAlchemy 2.0 async + asyncpg + pgvector (HNSW) | — |
| Text repair | ftfy + unicodedata | — |
| Injection guard | transformers · Llama-Prompt-Guard-2-86M | regex heuristics |
| Moderation | OpenAI Moderation API | fail-open (log only) |
| PII / secrets | Presidio + custom regex + in-memory vault | regex |
| Embeddings | OpenAI text-embedding-3-small | — |
| Intent fallback | OpenAI gpt-4o-mini (JSON schema) | — |
| AST mapping | Tree-sitter + language-pack | regex extractor |
| Versioned prompts | Langfuse SDK | local prompt files |
| Token budget | tiktoken | — |
