Act as a Principal Systems Architect and Staff Backend Engineer specializing in high-throughput AI pipelines and LLMOps.
Your task is to build the "Prompt Engine" module for an AI-powered application builder (similar to Lovable.dev). The Prompt Engine is the intelligent gateway of our system. It does not generate application code itself; instead, it is responsible for normalizing unstructured user input, securing the prompt against injection and credential leaks, identifying the user's micro-intent, retrieving modular codebase context deterministically, and validating the final token budget before handing off a hydrated context payload to our downstream Router.
The architectural boundary for the entire project is: User --> --> Router --> Live Preview --> Sandbox --> Deploy

1. Technology Stack Requirements
You must implement the system in Python 3.11+ using the following strict library stack:
Web Framework: FastAPI (asynchronous, ASGI, using Uvicorn)
Schema Validation: Pydantic v2 (strict type checking)
Database/Vector Storage: SQLAlchemy 2.0 (async pgaccess) + pgvector (for vector similarity)
Text Ingestion & Sanitization: ftfy (repair mojibake) + unicodedata (NFKC normalization)
PII & Key Masking: Microsoft Presidio Analyzer & Anonymizer
Codebase Mapping: Tree-sitter (for deterministic AST symbol mapping)
Prompt Ops & Versioning: Langfuse SDK (tracing, prompt fetching, and system prompt storage)
Token Management: tiktoken (model-specific token budgeting)

2. Project Directory Structure
Create and organize the codebase exactly as specified below:text
prompt_engine/
├── app/
│   ├── init.py
│   ├── main.py                 # FastAPI application and exception mapping
│   ├── core/
│   │   ├── init.py
│   │   ├── config.py           # Keys, database, and model parameters
│   │   └── database.py         # SQLAlchemy async session and pgvector setup
│   ├── schemas/
│   │   ├── init.py
│   │   ├── message.py          # Unified structures for ChatMessage, History, and Files
│   │   └── engine.py           # Request and response FastAPI contract validation
│   ├── api/
│   │   ├── init.py
│   │   └── v1/
│   │       ├── init.py
│   │       └── router.py       # Async POST route handler for prompt engine requests
│   └── services/
│       ├── init.py
│       ├── ingest.py           # Ingestion, ftfy repair, and normalization
│       ├── guardrails.py       # Presidio PII/API mask and Llama Prompt Guard
│       ├── classifier.py       # Heuristics -> pgvector -> LLM fallback cascade
│       ├── enrichment.py       # Tree-sitter AST repo mapping & Langfuse rules
│       └── trimmer.py          # tiktoken context window budget controller
├── requirements.txt            # Production dependencies
├── Dockerfile                  # Multi-stage production build
└── README.md                   # Operational runbook

---

## 3. Technical Module Specifications

### Module 1: Ingestion & Normalization (`ingest.py`)
- Standardize all raw input (user text, chat history, attachments) into a clean, text-only payload.
- Apply `ftfy.fix_text` to repair encoding anomalies, bad unicode escapes, and mixed-mode encodings.
- Execute `unicodedata.normalize("NFKC", text)` to prevent Unicode homoglyph attacks or character-smuggling attempts.
- Compute a SHA-256 hash of the normalized prompt to act as an exact cache key for downstream caching.

### Module 2: Guardrails & Sandwich Shield (`guardrails.py`)
- Evaluate safety posture before executing any logical vector routing or downstream LLM workflows.
- Initialize a local `transformers` classification pipeline using `meta-llama/Llama-Prompt-Guard-2-86M` to block jailbreak attempts and prompt injections in sub-15ms.
- Implement the "Sandwich Pattern": use Microsoft `Presidio` to identify sensitive fields (Email, Phone) and custom regular expressions to parse out credentials (OpenAI `sk-...`, Supabase `service_role` keys, JDBC strings).
- Replace matches with stable placeholder tokens (e.g., `{{MASKED_API_KEY}}`). Save the key-to-placeholder mappings in a local, short-lived secure session vault so they can be re-injected only inside the secure downstream sandboxVM execution layer.

### Module 3: Intent Classification & Persona Engine (`classifier.py`)
- Categorize user inputs to direct requests to dedicated backend pathways (e.g., `BUILD` a schema, `MODIFY` a page, or ask a general `QUESTION`).
- Implement a three-tier cascading routing mechanism to maximize performance:
  1. **Heuristics (<1ms):** Match pre-compiled regex patterns against slash commands (e.g., `/undo`, `/deploy`).
  2. **pgvector Similarity (5-15ms):** Generate query embeddings with `text-embedding-3-small`. Execute a cosine similarity query against a database of labeled utterances. If the cosine distance is $\le 0.35$ (similarity $\ge 0.85$), dispatch that intent and dynamic persona system prompt instantly.
  3. **Generative Flash Model (200-500ms):** Fall back to a lightweight model (e.g., `gpt-4o-mini`) using a strict Pydantic JSON schema to parse ambiguous, compound, or multi-turn conversational queries.

### Module 4: AST-Driven Context Enrichment (`enrichment.py`)
- Do not dump entire source files into the LLM context, as doing so degrades model performance.[2] Implement the "Hydration Pattern" to compile a focused context map.[2]
- Use `Tree-sitter` to parse project workspace files. Extract symbol metadata (Class definitions, method signatures, exports, imports) and elide execution bodies with "⋮" markers to save up to 70% in token overhead.
- Use the `langfuse` SDK to fetch centrally managed, versioned system rules (e.g., Tailwind & shadcn guidelines like `react-ts.v12`) so that styling constraints can be updated instantly without making server code deployments.

### Module 5: Validation, Trimming & Parsing Gatekeeper (`trimmer.py`)
- Enforce strict token budgets across the entire active context window.
- Use `tiktoken` to calculate the precise token footprints of your system prompt, codebase context, and user query.
- Implement an automated, sliding window memory trimmer.
- **CRITICAL SAFETY RULE:** When trimming old messages, inspect the structural array and NEVER split an active tool-call and its corresponding tool-response pair. Splitting pairs breaks the LLM's chat state machine and crashes downstream agents.

---

## 4. Coding & Security Directives
- **Zero Placeholders:** Write full, clean, modular code for every file specified. Do not use generic "TODO" comments or dummy functions.
- **Asynchronous Everywhere:** Utilize FastAPI's asynchronous `async/await` paradigm for all database transactions, file indexing, and OpenAI/Anthropic/Langfuse network requests.
- **Strict Pydantic Validation:** Define strict types and constraint validators for all request and response payloads. Capture errors using unified exception handler middleware that responds with compliant JSON diagnostic payloads.
- **pgvector Optimization:** Configure Hierarchical Navigable Small World (HNSW) indexing on your vector search and caching columns to guarantee microsecond latency at scale.

