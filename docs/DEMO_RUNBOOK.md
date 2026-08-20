# Demo Runbook

Everything needed to run the POC, plus what broke today and how it was fixed.

---

## 1. What was broken on this machine (fixed 2026-08-20)

Three environment problems, all from files being **copied between machines** rather
than installed locally. None were code bugs.

| Problem | Cause | Fix applied |
|---|---|---|
| Nothing ran at all | `.venv` pointed at Homebrew **Python 3.13, which is not installed**; it was built under `/Users/unico-092/…` | Rebuilt on Python 3.12 (old one kept at `.venv-broken-py313`) |
| Node backend crashed on boot | **3,616 files in `backend/node_modules` were quarantined by macOS Gatekeeper**, tagged source `Slack`. The esbuild binary was SIGKILLed (exit 137) | `xattr -dr com.apple.quarantine node_modules` |
| API degraded, clarifier off | `DATABASE_URL` expects user `postgres` / db `prompt_engine`, but the running container serves `n0`/`n0` **and has no pgvector** | Started a real `pgvector/pgvector:pg16` on **port 5433** |

**The proper fix for the quarantine issue** is `npm ci` in `backend/`, which fetches
verified packages from npm instead of trusting a Slack transfer. The `xattr` command
gets you running now; do the reinstall when there is time.

---

## 2. Start the stack

Four things must be up. **Run each in its own terminal** so you can see the logs.

```bash
# 0. Infra (already running in docker; only if they are down)
docker start n0-ai-dev-redis-1
docker start n0-pgvector          # pgvector on :5433 — created today

# 1. Node backend  → :3000   (owns Modal sandbox provisioning)
cd backend && npm run dev

# 2. Python engine → :8000   (prompt engine + clarifier + codegen agent)
cd "/Users/palash/PromptEngine 2"
ENABLE_KNOWLEDGE_RETRIEVAL=true \
DATABASE_URL='postgresql+asyncpg://postgres:<PASSWORD>@localhost:5433/prompt_engine' \
PYTHONPATH=src .venv/bin/python -m uvicorn --app-dir src n0_pipeline.api.main:app \
  --host 0.0.0.0 --port 8000
```

`<PASSWORD>` is the one already in `.env`; only the **port changes, 5432 → 5433**.

### Health check — do this before presenting

```bash
curl -s localhost:8000/api/v1/engine/health | python3 -m json.tool
```

You want `"status": "ok"`, `"database": true`, `"clarification": true`.
If `database` is false the clarifier is silently off.

---

## 3. The demo

### 3a. The knowledge layer, no sandbox, no cost, instant

This is the safest thing to show and it makes the point on its own.

```bash
PYTHONPATH=src .venv/bin/python -m scripts.rag_demo --compare \
  "a CRM for a solar installer to track leads and deals"
```

**What to point at:** the two blocks at the bottom, side by side.

- **Without RAG**, the CRM is told to build *"orbit the camera slowly around the
  subject"* and a *"scroll-scrubbed full-bleed image zoom"*. Scroll cinema. In an
  admin tool.
- **With RAG**, there is **no scene axis at all**, motion is *"sub-200ms state
  transitions"*, and the house rules say **NO scroll cinema** in bold.

The reason it cannot regress: `web_apps.md` declares `scene_treatments: []`. There is
no pool to sample from, so that family can never be handed a scene. It is structural,
not a rule the model is asked to remember.

### 3b. The inverse, to prove it is not just "motion off"

```bash
PYTHONPATH=src .venv/bin/python -m scripts.rag_demo --variant minimal \
  "a portfolio for a wedding photographer in Goa"
```

Same system, `websites` parent: scene pool of 6, cinema present, and the
`minimal` variant pulls the **Editorial Portfolio** template via the variant boost.

### 3c. Live build (needs the full stack)

```bash
ENABLE_KNOWLEDGE_RETRIEVAL=true PYTHONPATH=src \
  .venv/bin/python -m scripts.codegen_smoke "<prompt>" --provision --intent BUILD
```

~20s provisioning, ~2min build, ends with a live preview URL.

### 3d. Prove it with tests

```bash
.venv/bin/python -m pytest tests/ -q                    # 68 passing
.venv/bin/python -m pytest tests/test_knowledge.py -v   # the regression gate
```

`test_crm_build_gets_no_scroll_cinema` is the one to name out loud: it asserts a CRM
build's direction contains none of *scrub, pinned, three.js, parallax, cinematic,
lenis*. `test_landing_page_control_still_gets_cinema` is the control.

---

## 4. The switch

`ENABLE_KNOWLEDGE_RETRIEVAL` is **off by default**. Off means the codegen path is
byte-identical to before today. Retrieval is also **fail-open**: if the knowledge
files are missing or malformed, the build falls back to the random pools rather than
failing.

So if anything misbehaves mid-demo, drop the env var and you are back to the build
that has been working all along.

---

## 5. If something breaks live

| Symptom | Do this |
|---|---|
| Build hangs or errors | Drop `ENABLE_KNOWLEDGE_RETRIEVAL`, rerun. Rules out the new code instantly |
| `database: false` | pgvector container is down: `docker start n0-pgvector` |
| Node backend won't boot | Re-run the `xattr -dr` command from §1 |
| Sandbox provisioning fails | Check `backend` terminal; Modal credentials live in `backend/.env` |
| Anything Python | `.venv` may have been replaced. Rebuild: `/opt/homebrew/bin/python3.12 -m venv .venv && .venv/bin/pip install -r requirements.txt && .venv/bin/pip install pytest pytest-asyncio` |

**Have 3a ready as the fallback demo.** It needs no sandbox, no network, no model
call, and it makes the argument by itself.

---

## 6. What is actually new today

```
src/n0_pipeline/knowledge/
├── schema.py       Structure · Section · SkillPack · Template
├── loader.py       read + validate the authored files
├── seeder.py       SQLite + FTS5 index, plus the validator
├── store.py        retrieval: category filter → FTS5 → variant boost
├── compose.py      assembles the DESIGN DIRECTION block
└── data/
    ├── structures/  6 sectors   crm · internal_admin_crud · landing_page
    │                            portfolio · ecommerce_india · other
    ├── skills/      3 parents   websites · web_apps · ecommerce
    └── templates/   6 descriptors

scripts/rag_demo.py        the demo
tests/test_knowledge.py    20 tests incl. the CRM gate
```

Touched outside that: `config.py` (one flag) and `agents/codegen/service.py`
(one fail-open branch that swaps the random direction for the retrieved one).

**Not built yet:** the 4 remaining sectors, the motion-primitive library, and the
design-measurement harness. Both remaining specs are in `docs/superpowers/specs/`.
