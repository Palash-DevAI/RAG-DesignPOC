# Demo Runbook

Every command you need to run this live from a terminal. Copy-paste ready.
Rewritten 2026-08-21 — the previous version was stale (motion library listed as
"not built" when it's used in every build, test count was wrong).

---

## 0. The one thing to remember: RAG is OFF unless you turn it on

`ENABLE_KNOWLEDGE_RETRIEVAL` is **not set in `.env`** and defaults to `False` in
`config.py`. So:

```bash
# OFF (RAG disabled) — just don't set the env var:
PYTHONPATH=src .venv/bin/python -m scripts.codegen_smoke "<prompt>" --provision --intent BUILD

# ON (RAG enabled) — set it inline for that one command:
ENABLE_KNOWLEDGE_RETRIEVAL=true PYTHONPATH=src .venv/bin/python -m scripts.codegen_smoke "<prompt>" --provision --intent BUILD
```

It only applies to *that* command — it's not a persistent toggle, there's nothing
to "turn back off" afterward. Next command you run without the env var is off again.

**If asked live "how do you turn it off":** say this sentence — *"it's off by
default; you have to explicitly opt in with an environment variable, and that
opt-in only lasts for the one command."* Then show a build without the flag.

---

## 1. Start the stack (if not already running)

Four things, each in its own terminal so you can see the logs.

```bash
# Infra (usually already running in Docker)
docker start n0-ai-dev-redis-1
docker start n0-pgvector              # pgvector on :5433, NOT 5432

# Node backend → :3000 (owns Modal sandbox provisioning)
cd backend && npm run dev

# Python engine → :8000
cd "/Users/palash/PromptEngine 2"
DATABASE_URL='postgresql+asyncpg://postgres:<PASSWORD>@localhost:5433/prompt_engine' \
PYTHONPATH=src .venv/bin/python -m uvicorn --app-dir src n0_pipeline.api.main:app --host 0.0.0.0 --port 8000
```

`<PASSWORD>` is the one already in `.env`. Only the port differs from the default (5433, not 5432).

**Health check before presenting anything:**
```bash
curl -s localhost:8000/api/v1/engine/health | python3 -m json.tool
```
Want `"status": "ok"`, `"database": true`, `"clarification": true"`.

**For the scripts below (`rag_demo.py`, `codegen_smoke.py`), you do NOT need the
Python API running on :8000.** They call the knowledge layer and the sandbox
gateway directly. You only need :8000 up if demoing the full WebSocket/product
flow through the frontend.

---

## 2. Retrieval only — free, instant, no sandbox

The safest thing to show. Makes the argument on its own with zero cost.

```bash
PYTHONPATH=src .venv/bin/python -m scripts.rag_demo --compare "a CRM for a solar installer to track leads and deals"
```

Prints two blocks side by side: what the random pool would have produced
("orbit the camera slowly around the subject," scroll cinema in an admin tool),
versus what retrieval produces ("no scene axis at all" — structurally impossible,
`web_apps.md` declares an empty scene pool, there's nothing to sample).

Drop `--compare` for just the retrieved side. Other useful flags:

```bash
--variant minimal          # override the design variant (warm/bold/minimal/playful/professional)
--business-type "bakery"   # override the business type signal
--list                     # just print the knowledge base inventory (structures/skills/templates), no prompt needed
```

---

## 3. Live build — costs a sandbox, takes 1–15 minutes

```bash
ENABLE_KNOWLEDGE_RETRIEVAL=true \
CODEGEN_BUILD_MODEL=global.anthropic.claude-sonnet-5 \
PYTHONPATH=src .venv/bin/python -u -m scripts.codegen_smoke "<prompt>" --provision --intent BUILD
```

**Always override `CODEGEN_BUILD_MODEL` to Sonnet 5 for a live demo.** The
`.env` default is `global.anthropic.claude-opus-5`, which timed out on us on
this exact kind of build (large context + a big first-generation call exceeded
the old 180s SDK timeout). Sonnet 5 has been reliable across every test today.

The `-u` flag before `-m` matters — it disables Python's output buffering, so
you see progress live instead of a long silence followed by everything at once.

**What you'll see, in order:** sandbox provisioning (~3s), the agent reading
files (project structure, styles, motion components), then `write_file`/
`edit_file` calls, then a `run_cmd` (the real build check), then `finish`. Final
line is a `Preview:` URL.

**Confirm it's actually live before showing anyone:**
```bash
curl -s -o /dev/null -w "HTTP %{http_code}\n" "<the preview URL>"
```
Want `200`.

---

## 4. Terminate the sandbox — do this after every build

Sandboxes bill while they're up and have a 5-hour lifetime; don't leave one running.

```bash
# Get the sandbox id from the build's own output (printed near the top, "sandbox=sb-...")
# or grep it out of a saved log:
grep -oE "sb-[A-Za-z0-9]+" <logfile> | head -1

KEY=$(grep '^SANDBOX_API_KEY=' .env | cut -d= -f2- | tr -d '"')
curl -s -X DELETE -H "authorization: Bearer $KEY" "http://localhost:3000/api/sandboxes/<sandbox-id>" -w "\nHTTP %{http_code}\n"
```

Want `204`. Then confirm nothing is left running:
```bash
curl -s -H "authorization: Bearer $KEY" "http://localhost:3000/api/sandboxes"
```
Want `[]`.

---

## 5. Tests — prove it with the suite

```bash
.venv/bin/python -m pytest tests/ -q                    # 73 passing (verify: this changes as work continues)
.venv/bin/python -m pytest tests/test_knowledge.py -v   # just the knowledge-layer tests, 25 of them
```

**The two tests worth naming out loud:**
- `test_crm_build_gets_no_scroll_cinema` — asserts a CRM build's composed
  direction contains none of *scrub, pinned, three.js, parallax, cinematic,
  lenis*.
- `test_landing_page_control_still_gets_cinema` — the control: proves the
  mandate still applies where it's supposed to, so the CRM test isn't just
  "motion is broken everywhere."

**Validate the authored data (structures/skills/templates) independently of pytest:**
```bash
PYTHONPATH=src .venv/bin/python -m n0_pipeline.knowledge.seeder
```
Want `validation : clean`.

---

## 6. Semantic matching — the embedding sub-flag

Separate from the main RAG flag. Blends embedding-based similarity into template
matching (catches cases with zero keyword overlap, e.g. "feels like a village
market stall" → `warm-storefront`, which pure keyword search misses).

```bash
# Default is ON, but only takes effect when the outer flag is also on:
ENABLE_KNOWLEDGE_RETRIEVAL=true ENABLE_KNOWLEDGE_EMBEDDINGS=true   ...   # both on = full retrieval
ENABLE_KNOWLEDGE_RETRIEVAL=true ENABLE_KNOWLEDGE_EMBEDDINGS=false  ...   # keyword-only, no semantic
```

**If asked "how does semantic matching get its data":** the template vectors
are pre-computed and cached to disk — `knowledge/data/template_embeddings.json`
(gitignored). Rebuild it after editing any template's tone/vibe/best-for text:
```bash
PYTHONPATH=src .venv/bin/python -m n0_pipeline.knowledge.seeder --embed
```
If that cache is missing or stale, matching silently falls back to keyword-only
— this never breaks a build, it just quietly loses the semantic boost.

---

## 7. If something breaks live

| Symptom | Do this |
|---|---|
| Build hangs or errors | Drop `ENABLE_KNOWLEDGE_RETRIEVAL`, rerun. Instantly rules out the new code |
| `finish` returns `ok=True` with `files_changed: []` | A real, known gap — the model can call `finish` without ever writing a file and the harness accepts it. Rare (seen once in ~8 live builds), but if it happens, just retry the same prompt |
| `database: false` on health check | `docker start n0-pgvector` |
| Node backend won't boot | `xattr -dr com.apple.quarantine backend/node_modules` (Gatekeeper quarantine from a prior file transfer) |
| Sandbox provisioning fails | Check the `backend` terminal; Modal credentials live in `backend/.env` |
| Anything Python-environment-shaped | `.venv` may be broken. Rebuild: `/opt/homebrew/bin/python3.12 -m venv .venv && .venv/bin/pip install -r requirements.txt && .venv/bin/pip install pytest pytest-asyncio` |

**Have §2 ready as the fallback.** No sandbox, no network beyond one embedding
call, no risk, and it makes the whole argument by itself.

---

## 8. What's actually in the system right now

```
src/n0_pipeline/knowledge/
├── schema.py       Structure · Section · SkillPack · Template
├── loader.py        read + validate the authored files
├── seeder.py         SQLite + FTS5 index, validator, --embed cache builder
├── store.py          retrieval: category filter → BM25 → semantic blend → variant boost
├── compose.py        assembles the DESIGN DIRECTION block (now async — embeds the query)
├── embeddings.py      template vector cache, cosine similarity
└── data/
    ├── structures/    6 of 10 sectors: crm · internal_admin_crud · landing_page
    │                  portfolio · ecommerce_india · other
    ├── skills/        3 parents: websites · web_apps · ecommerce
    │                  (websites.md's archetype pool rewritten today — real
    │                   placement mechanics + explicit nav variation per entry)
    └── templates/      6 descriptors

boilerplate/apps/web/src/components/motion/   8 SSR-safe animation components,
                                               used in every live build tested
                                               (mirrored to motion-library/ for
                                               the public repo)

scripts/rag_demo.py         retrieval-only demo (§2)
scripts/probes/             2 typography-variance probes (research, not demo)
tests/test_knowledge.py     25 tests incl. the CRM regression gate
```

**Config flags (check `config.py` for the live source of truth):**
```python
enable_knowledge_retrieval: bool = False    # outer gate — everything requires this
enable_knowledge_embeddings: bool = True    # semantic sub-flag, only matters if the above is on
```

**Not built yet:** typography capsules (fully designed, see
`docs/superpowers/specs/2026-08-21-typography-capsules-addendum.md`), the
design-measurement harness, 4 of 10 sectors, exclude-recently-used.

**Not committed yet:** most of the current working tree — see
`PROJECT_JOURNEY.md` §10 for exactly what.
