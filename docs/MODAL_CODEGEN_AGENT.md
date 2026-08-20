# Modal Sandbox + Codegen Agent

How N0 turns a natural-language prompt into a live, running web app — the two
moving parts (the **Modal sandbox** and the **codegen agent**), how they talk to
each other, and an Input / Output / Metrics / Conclusion analysis.

> Scope note: this document covers the **build layer** only — the part that
> provisions an environment and writes code into it. The upstream Prompt Engine
> (moderation, intent classification, clarifier) and the frontend chat UI are
> referenced where they hand off, but documented elsewhere.

---

## 1. What the codegen agent is

The **codegen agent** is the component that actually writes the application code.
Given a one-line brief (e.g. *"a portfolio website for an AI engineer"*) and an
empty-but-running project, it behaves like a senior front-end engineer: it reads
the project, writes and edits real source files, builds the project to check its
own work, fixes any errors, and stops when the app compiles and renders.

In implementation terms (`src/n0_pipeline/agents/codegen/service.py`):

- It is a **manual, async tool-calling loop** around a large language model — no
  LangChain / no LangGraph, just the model + a fixed set of tools.
- The model is **Claude** (Anthropic), called over the **native Messages API** so
  it can use **prompt caching** and **parallel tool-use** (see *How it does it*).
- It runs against one **Modal sandbox** (a live cloud container) and edits files
  there through a REST file API — it never touches the developer's machine.

### 1.1 What it does

1. **Explores** the project — lists the file tree and reads the key convention
   files so it matches the existing stack exactly.
2. **Writes** the app — creates/edits route files, components and styles for a
   small, coherent, responsive **MVP** (1–3 pages).
3. **Self-verifies** — runs the project build, reads any errors, fixes them, and
   re-builds until it passes.
4. **Finishes** — emits a one-line summary and the list of files it changed.

Throughout, every action is **streamed live** to the browser (which tool, with
what inputs, and the result), so the build is fully auditable in the chat.

### 1.2 How it does it

| Mechanism | What it means | Why it matters |
|---|---|---|
| **Model tiering** | Strong model for the first BUILD (`claude-sonnet-4-6`); cheaper/faster model for follow-up edits (`claude-haiku-4-5`). Auto-routed by model name. | Spends the expensive model only where quality matters; edits stay cheap and fast. |
| **Prompt caching** | The static prefix (system prompt + tool definitions) and the growing conversation are cached on Anthropic's side and re-used every step. | A build re-sends the same large context 20+ times; caching cuts repeated input cost and per-step latency. |
| **Parallel tool-use** | Claude can request several read-only tools in one turn; the agent executes them concurrently (`asyncio.gather`). | Collapses multi-file reads into a single round-trip. |
| **Self-verification gate** | The agent runs the real build (`run_cmd`) and only calls `finish` once it's green. | `ok = true` means a *compiling* app, not just "files written." |
| **Bounded & fail-safe** | Hard cap of **40** tool-iterations, `temperature 0.3`, 180s per-call timeout; any error returns `ok = false` instead of crashing, and per-tool errors are fed back so the model can recover. | Predictable cost ceiling and no hung sessions. |
| **MVP-scoped, boilerplate-accurate prompt** | The system prompt pins the exact stack conventions (import alias, file-based routes, Tailwind/shadcn tokens, never edit generated files) and tells it to ship the smallest useful version. | Removes the most common build-breakers and avoids over-building. |

**Provider routing** is automatic by model name, so switching models is a config
change only: `claude*` → native Anthropic (caching + parallel tools);
`gemini*` → Gemini (OpenAI-compatible endpoint); anything else → OpenAI.

---

## 2. The tools we built

The agent can only act through a fixed toolset (`tools.py` — **9 tools**). Each
tool call is translated by the **`ToolDispatcher`** into a REST call against the
sandbox; all paths are anchored under `/workspace/repo`.

| Tool | What the agent uses it for | Sandbox REST mapping |
|---|---|---|
| `list_tree` | Discover the project structure (read first). | `GET /sandboxes/:id/tree` |
| `read_file` | Read a file (numbered lines, optional range). | `GET /sandboxes/:id/files` |
| `write_file` | Create or fully overwrite a file. | `PUT /sandboxes/:id/files` |
| `edit_file` | Targeted edit (replace / insert / delete / append…). | `PATCH /sandboxes/:id/files` |
| `delete_file` | Remove a file (renames, clearing scaffold). | `DELETE /sandboxes/:id/files` |
| `search` | grep the repo for a string/regex. | `POST /sandboxes/:id/search` |
| `glob` | Find files by pattern. | `GET /sandboxes/:id/glob` |
| `run_cmd` | Run a shell command — install, **build**, inspect, fix. | `POST /sandboxes/:id/exec` |
| `finish` | End the loop with a one-line summary. | *(local — stops the loop)* |

Design notes:

- **`run_cmd` is the agent's feedback loop** — it builds the app, reads the exit
  code + output, and iterates. This is what makes the output trustworthy.
- **Errors are returned, not raised** — a failed tool returns an `ERROR: …`
  string that goes back to the model, so it can self-correct rather than abort.
- **`edit_file` is preferred over `write_file`** for changes, so edits are
  surgical (cheaper, faster hot-reload, fewer regressions).

---

## 3. How the agent, the sandbox, and Modal communicate

### 3.1 The Modal sandbox — *where the code runs*

A **Modal sandbox** is a short-lived, isolated Linux container (one per build
session) running a real TanStack Start dev server, exposed on a public **tunnel
URL** shown in the preview iframe.

| Property | Value |
|---|---|
| Base image | `node:22-slim` + `git` + `pnpm`, built once and cached by Modal |
| App | TanStack Start monorepo (`@tanstart/web` at `apps/web/`), Vite dev server |
| Boot | **Baked** (image already has repo + `node_modules` → ~8 s) or **clone** (`git clone` + `pnpm install` → ~20 s, auto-fallback) |
| Lifetime | up to **5 hours** |
| Live updates | Vite watcher polls the FS (300 ms) so file-API writes trigger hot-reload |

Crucially, the sandbox is **provisioned by the Node backend, not the AI**. On the
*first* prompt, Node provisions the sandbox **in parallel** with the clarifier
Q&A — so the environment is warming up while the user answers questions, and its
latency is largely hidden.

### 3.2 Topology — the Node backend is the middle layer

The browser never talks to Python directly; Python never provisions sandboxes.

```
  Browser (web/)              Node backend (:3000)                 Python AI engine (:8000)
  ─────────────              ────────────────────                 ────────────────────────
   WS /api/ws/build  ──►   build-bridge.ts              ──►   ws.py  /api/v1/engine/ws
   {build, prompt}          • opens WS to Python                • Prompt Engine + clarifier
                            • provisions sandbox (parallel)      • codegen agent loop
                                                                       │
                                                                       ▼
                            Modal sandbox REST API   ◄────────  sandbox_gateway.py (httpx)
   {preview, url}  ◄──       /api/sandboxes/:id/...             write_file / run_cmd / ...
   event stream    ◄──  ◄──  relayed Python events
```

There are **two distinct channels**:

- **WebSocket (control + streaming):** Browser ⇄ Node ⇄ Python. Carries the
  prompt, clarifier questions/answers, and the live event stream.
- **HTTP REST (the actual file edits):** Python's `sandbox_gateway.py` → Node's
  Modal REST API. This is how code physically lands in the sandbox.

### 3.3 Message protocol

```
Browser → Node → Python:   {build, prompt} · {answers, [...]}
Node → Python:             {sandbox, sandbox_id, preview_url}
Python → Node → Browser:   status · tool · tool_result · clarification · assistant · done · error
```

### 3.4 The write path (how a tool call becomes running code)

```
Claude picks a tool ─► agent emits {tool, name, args}  ──────────► streamed to browser (live log)
                       ToolDispatcher.dispatch(name, args)
                       └► SandboxGateway (httpx) ─► Node REST ─► Modal sandbox filesystem
                       agent emits {tool_result, ok, output} ───► streamed to browser
                       result appended to the conversation ─────► Claude decides the next step
```

When `write_file`/`edit_file` lands, Vite's polling watcher (300 ms) regenerates
the route tree and hot-reloads — so the tunnel preview updates **live** as the
agent works.

### 3.5 The concurrency design (provisioning overlaps Q&A)

Provisioning and clarification happen at the same time. The engine (`ws.py`) reads
WebSocket messages in a small loop that **caches** an early-arriving `sandbox`
message while it is still waiting for the user's `answers`, so the sandbox id is
never lost and the flow never deadlocks. If provisioning fails, Node sends
`{sandbox_id: null}` to unblock Python, which then emits a clean `error`.

---

## 4. Input — Output — Metrics — Conclusion

### 4.1 Input

| Source | Input |
|---|---|
| **User** | A natural-language prompt + optional clarifier answers (pages, palette, key sections). |
| **Codegen agent** (`run()`) | `sandbox_id`, `brief` (clarifier-refined prompt), `intent` (`BUILD`/`MODIFY`/`DEBUG`), `design_signals` (structured hints passed as *"do not re-derive"*), `on_event` callback. |
| **Sandbox** | Baked image id (or boilerplate git URL), env vars, dev port. |

The input is **thin by design**: the clarifier asks only for required details + one
design question, so the agent receives a clean *brief*, not raw user text.

### 4.2 Output

| Output | Shape |
|---|---|
| `CodegenResult` | `{ok, summary, files_changed[], steps, provider, model, error}` |
| Live event stream | `status` · `tool` · `tool_result` · `done` · `error` (rendered as agent activity) |
| Running app | A live TanStack site at the sandbox tunnel URL; source visible in the Monaco Code tab |
| Provisioning result | `{sandboxId, previewUrl, port}` + `PreviewTimings` |

The output is a **working, multi-page, responsive MVP** plus a **transparent
audit trail** — every file and command is streamed and persisted.

### 4.3 Metrics

> **Reading guide.** "Accuracy" for a codegen agent is **build-success rate**:
> does the generated app actually compile (final build passes, `ok = true`)?
> Latency is wall-clock time per phase. Numbers below come from a **5-run live
> Claude benchmark**, plus the **configured limits** the agent runs under.

#### A. Accuracy — build-success rate

*Definition:* fraction of builds where the agent's self-verification build passes
and it finishes cleanly (`ok = true`, final `pnpm build` green).

**Live Claude benchmark — 5 varied MVP prompts, real Modal sandboxes
(`claude-sonnet-4-6`):**

| # | Prompt | Result | Files | Steps |
|---|---|---|---|---|
| 1 | Portfolio site for an AI engineer | ✅ pass | 4 | 12 |
| 2 | Coffee-shop landing page | ✅ pass | 3 | 10 |
| 3 | SaaS pricing page | ✅ pass | 2 | 9 |
| 4 | Personal blog homepage | ✅ pass | 4 | 11 |
| 5 | Fitness-app landing page | ✅ pass | 1 | 8 |

| Metric | Result |
|---|---|
| **Build-success rate** | **5 / 5 = 100%** |
| Mean steps / build | 10 (range 8–12, of a 40 cap) |
| Files changed / build | 1–4 |
| Automated regression tests (Anthropic loop, parallel tools, error-recovery) | **33 / 33 passing** |

Every run finished on a green build. By construction the design biases toward
this: the agent **cannot** call `finish` until the build passes, and any tool
error is fed back for correction rather than aborting the run.

> Scope: these are MVP marketing/landing builds (the agent's target use case),
> n = 5. It is a strong positive signal, not a guarantee across arbitrarily
> complex prompts — the harness re-runs on demand to grow the sample.

#### B. Latency — measured (5-run Claude benchmark)

> Measured across the same 5-run Claude benchmark (`claude-sonnet-4-6`), live
> Modal sandboxes.

| Phase | Mean | p50 | Range |
|---|---|---|---|
| **Provisioning** (baked, parallel w/ Q&A) | 3.7 s | — | 3.2–4.2 s |
| **Codegen** (first tool → done) | **105 s** | 101 s | 65–143 s |
| **Total** (prompt → done) | **119 s (~2 min)** | 115 s | 78–153 s |
| Steps / build | 10 | — | 8–12 |

Provisioning (~3.7 s) is **fully hidden** behind the clarifier Q&A, so the
user-facing cost is the ~2 min codegen.

**Claude vs. the earlier Gemini baseline (same sandbox + tools):**

| | Gemini (n=1) | Claude (n=5, mean) |
|---|---|---|
| Codegen latency | 261 s | **105 s** (~2.5× faster) |
| Steps | 20 | **10** (half) |
| Build self-checks (`run_cmd`) | 8 | **1–2** |

Claude reaches a passing build in far fewer, better-targeted steps — it batches
its file reads (4 reads in one parallel turn) and verifies once or twice instead
of rebuilding after every file.

**Prompt caching (the cost lever), measured per build:**

| | Per build (range) |
|---|---|
| Uncached input tokens | **6–10** |
| Cache-read tokens | 29.7k–88.2k |
| Output tokens | 4.7k–10k |
| **Share of input served from cache** | **~80%** |

Because the agent re-sends the same large system prompt + tool definitions +
growing history on every step, caching means ~80% of input tokens are billed at
the cache-read rate (~10% of the normal input price) — a substantial cost and
latency reduction that scales with the number of steps.

#### C. Configured limits (hard parameters)

| Parameter | Value |
|---|---|
| Max agent steps | 40 |
| LLM temperature | 0.3 |
| Per-call timeout | 180 s |
| Max output tokens / call | 8,192 |
| Sandbox lifetime | 5 h |
| Build model | `claude-sonnet-4-6` |
| Edit model | `claude-haiku-4-5` |
| Tools | 9 |

### 4.4 Conclusion

The build layer cleanly separates **environment** (the Modal sandbox, provisioned
by the Node backend) from **authorship** (the codegen agent, driven by Claude),
joined by a WebSocket control stream and an HTTP file API. Three decisions carry
most of the value:

1. **Provision-on-first-prompt, in parallel with clarification** hides ~8 s of
   setup behind user think-time.
2. **A bounded, self-verifying Claude loop with model tiering + prompt caching**
   trades a hard step cap and a build-must-pass gate for reliability, while
   keeping cost down (strong model only for the first build; cached context).
3. **A fully streamed tool log + live preview** make the system transparent and
   its output trustworthy.

**What is proven (measured on Claude Sonnet, 5 live builds):** a **100%
build-success rate (5/5)**, a **~2-minute** mean prompt-to-running-app time, in
**~10 well-targeted steps** per build, with **~80% of prompt tokens served from
cache** — and **2.5× faster than the earlier Gemini baseline at half the steps**.
The integration is also covered by 33 passing regression tests. Together these
validate the core bets: a self-verifying loop yields reliable output, and Claude's
prompt caching + model tiering keep that reliability fast and cheap.

**Honest scope:** n = 5, all MVP-class marketing/landing prompts (the target use
case). It is a strong, reproducible signal rather than a guarantee over
arbitrarily complex briefs; the benchmark harness re-runs on demand to widen the
sample and track the rate over time.
