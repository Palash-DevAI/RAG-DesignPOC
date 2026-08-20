# RAG Structure + Skill Packs — Design

> **Status:** Approved design, ready for implementation planning
> **Date:** 2026-08-20
> **Supersedes:** the open questions in *RAG-Based Boilerplate Code Generator — Proposal* (PJ)
> **Scope:** v1 touches the codegen agent only. The clarifier is not modified.

---

## 1. Problem

Four pains, confirmed with the team:

1. **Sites look samey.** Different briefs converge on recognizably similar pages.
2. **Coverage per site type.** One prompt cannot serve portfolios, storefronts, and internal tools equally.
3. **Prompt size & maintenance.** `codegen.tanstack.v1.md` is 459 lines and grew 435 in one unreleased change. Everything loads for every build.
4. **Build reliability.** Stack misuse (SSR, imports, GSAP/Motion conflicts) isn't fixed by adding more rules.

These do **not** share a solution. (1) wants variance, (2) and (3) want conditional loading, and (4) wants always-on invariants. Treating them as one problem is what produced the monolith.

### 1.1 The concrete bug that motivates the split

`codegen.tanstack.v1.md` line ~185:

> **Every build MUST include at least ONE scrubbed scroll-scene**

`internal_admin_crud` and `crm` are two of the ten sectors. **Today, a CRM request instructs the agent to build scroll cinema into an admin tool**, and `_SCENE_TREATMENTS` / `_MOTION_SIGNATURES` are sampled for it too.

This is a correctness bug, not a taste bug. It cannot be tuned away, because the rule is correct for `landing_page` and wrong for `crm`. It is the reference test case for this design.

---

## 2. What already exists (do not rebuild)

| Asset | Location | Reuse as |
|---|---|---|
| 10-sector taxonomy + 3 parents | `prompt_engine/clarify/sectors.py` — `SECTOR_SPECS`, `category_of()` | The canonical taxonomy |
| Vibe signal | `DesignSignals.variant` (warm/bold/minimal/playful/professional) + `tone_words` | Template ranking input |
| Random design pools | `agents/codegen/service.py:234-284` | Moves into skill packs (§4.2) |
| UI primitives | `boilerplate/apps/web/src/components/ui/` — 24 shadcn + `Container`/`Section`/`Eyebrow` | Already available to the agent |
| Reference routes | `boilerplate/.../routes/zzmotion.tsx`, `zzbottle.tsx` | Unchanged |

**Genuinely missing:** the structure layer. Nothing in the repo describes what pages/sections a given app type contains. `knowledge/` is an empty stub.

### 2.1 Terminology — "component" resolved

The proposal used *component* ambiguously. It is two things:

| Term | Meaning | Status |
|---|---|---|
| **Section** | A semantic slot in a page — `testimonials`, `pricing`, `pipeline-board` | **Missing.** This spec adds it |
| **Component** | The UI primitive rendering it — `Card`, `Table`, `Accordion` | Already in the boilerplate |

**The knowledge base stores sections, never components.** Storing components would duplicate the boilerplate and drive every site toward the same look.

---

## 3. Architecture

```
user prompt
     │
     ▼  category resolve: clarifier sector → keyword map → "other"
   sector ───────────────┬──────────────────────┐
                         ▼                      ▼
              structure JSON (10)          skill pack (3)
              per sector                   per parent
              WHICH sections exist         HOW this type looks
                         │                      │
                         └───────────┬──────────┘
                                     ▼
                          template descriptor
                    (SQLite: category filter + variant
                     boost + FTS5 over tone keywords)
                                     │
                                     ▼
                       random pools fill unpinned axes
                                     │
                                     ▼
                          composed prompt → codegen agent
```

Each layer answers exactly one question:

| Layer | Question | Granularity | Count |
|---|---|---|---|
| Structure JSON | Which sections exist? | sector | 10 |
| Skill pack | What aesthetic laws apply? | parent | 3 |
| Template descriptor | What arrangement and frame? | cross-category | N |
| Random pools | What fills the unpinned axes? | parent | — |

**Why skills are per-parent and structures per-sector:** aesthetic policy diverges at the parent level (cinema vs density vs trust), while page anatomy diverges at the sector level (a portfolio needs selected-work, a blog needs a post feed). Authoring each layer at the altitude its variance actually lives at gives 13 files instead of 20, with no duplication between siblings.

---

## 4. Data model

### 4.1 Structure JSON — one per sector

`src/n0_pipeline/knowledge/data/structures/<sector>.json`

```json
{
  "sector": "portfolio",
  "label": "Portfolio",
  "parent": "websites",
  "pages": [
    { "route": "/", "purpose": "everything above the fold to contact" }
  ],
  "sections": [ /* section content contracts, see 4.1.1 */ ]
}
```

#### 4.1.1 Section content contract

A section carries **identity, purpose, and content needs**. It carries **no layout and no styling** — the agent invents all of that.

```json
{
  "id": "testimonials",
  "label": "Testimonials",
  "intent": "social proof, placed before the final CTA",
  "required": false,
  "priority": 3,
  "content": {
    "quotes": {
      "min": 2,
      "max": 5,
      "fields": ["quote", "name", "role"]
    }
  },
  "ask": "who are 2-3 happy customers?",
  "avoid": ["stock avatars", "fake company logos"]
}
```

| Field | Type | Purpose |
|---|---|---|
| `id` | string, kebab-case, unique per structure | Stable reference; used by template `section_order` |
| `label` | string | Human-facing name |
| `intent` | string | *Why* the section exists. Injected into the brief so the agent designs for a goal, not a shape |
| `required` | bool | A template may not drop a required section |
| `priority` | int | Ordering hint when no template pins an order; lower = earlier |
| `content` | object | Named content slots with cardinality and fields. Drives "fill with real, specific copy" |
| `ask` | string \| null | The clarifier question that would fill this section. **Authored in v1, dormant until v2** |
| `avoid` | string[] | Section-specific anti-patterns |

**No `anatomy`, `layout`, or `className` fields.** This is deliberate: fixing composition is what converges every pricing page onto the same pricing page.

#### 4.1.2 Worked example — `crm.json` (abridged)

```json
{
  "sector": "crm",
  "label": "CRM",
  "parent": "web_apps",
  "pages": [
    { "route": "/", "purpose": "pipeline overview" },
    { "route": "/contacts", "purpose": "record list + detail" }
  ],
  "sections": [
    {
      "id": "pipeline-board",
      "label": "Pipeline board",
      "intent": "see every deal by stage at a glance and move them",
      "required": true,
      "priority": 1,
      "content": {
        "stages": { "min": 3, "max": 7, "fields": ["name", "deal_count"] },
        "deals": { "min": 6, "max": 24,
                   "fields": ["title", "value", "owner", "stage"] }
      },
      "ask": "what are your pipeline stages?",
      "avoid": ["decorative motion on drag", "hiding stage totals"]
    },
    {
      "id": "record-table",
      "label": "Contacts table",
      "intent": "scan and filter many records quickly",
      "required": true,
      "priority": 2,
      "content": {
        "columns": { "min": 4, "max": 8, "fields": ["header", "type"] }
      },
      "ask": "what fields matter most per contact?",
      "avoid": ["card grids instead of a table", "truncating without a detail view"]
    },
    {
      "id": "empty-states",
      "label": "Empty states",
      "intent": "a new workspace must not look broken",
      "required": true,
      "priority": 9,
      "content": {},
      "ask": null,
      "avoid": ["blank panels", "spinners that never resolve"]
    }
  ]
}
```

Note what this encodes that today's system cannot: a CRM needs a table, not a card grid, and needs empty states. Neither is expressible in `SECTOR_SPECS`, which only lists what to *ask*.

### 4.2 Skill pack — one per parent

`src/n0_pipeline/knowledge/data/skills/<parent>.md`

YAML frontmatter carries the sampling pools (machine-read); the body carries prose injected verbatim into the prompt.

```markdown
---
parent: web_apps
archetypes:
  - "a sidebar-anchored layout with a sticky rail"
  - "a dense two-pane list/detail split"
  - "a toolbar-over-table layout with inline filters"
motion_signatures:
  - "sub-200ms state transitions; no scroll-driven motion"
  - "optimistic row updates with a subtle settle"
scene_treatments: []          # web_apps get none — this is the CRM fix
---

# Web apps — aesthetic policy

Density and legibility over spectacle. This is a tool someone uses for hours.

- **No scroll cinema.** No pinned scenes, no scrubbed timelines, no three.js.
  Motion is confined to state feedback.
- **Tables, not card grids**, for anything countable or sortable.
- Every interactive element needs a **keyboard path** and a visible focus ring.
- Every list needs three states: **empty, loading, error**.
- Numbers use `tabular`. Money is right-aligned.
- One accent, used for primary action and active state only.
```

`websites.md` keeps today's cinema-forward policy; `ecommerce.md` centers trust signals, ₹ pricing, and UPI/COD.

**Pools that move out of `service.py`:** `_ARCHETYPES`, `_MOTION_SIGNATURES`, `_SCENE_TREATMENTS` become per-parent frontmatter. **`_PALETTES` stays global** — a brand hue is agnostic to site type.

### 4.3 Template descriptor

`src/n0_pipeline/knowledge/data/templates/<id>.json`, seeded to SQLite + FTS5. Schema as previously specified (14 fields: `id`, `name`, `categories`, `variant`, `vibe`, `tone_keywords`, `best_for`, `pinned{archetype,palette,motion,scene}`, `section_order`, `notes`, `priority`, `status`).

**`section_order` semantics are constrained by §5.1.**

---

## 5. Resolved conflicts

### 5.1 Structure vs template — who owns sections

**Structure owns the set. Template owns the arrangement.**

| Template may | Template may not |
|---|---|
| Reorder sections | Drop a `required: true` section |
| Drop `required: false` sections | Invent a section the structure doesn't define |
| Emphasize one section as the hero | Change a section's `intent` or `content` |

Rationale: this is what keeps proposal §2.4 Option B honest. Templates are decoupled from categories **precisely because they carry no semantics** — they describe design frames, not what an app *is*. A template that could invent sections would be a category in disguise.

Unknown ids in `section_order` are dropped with a warning at seed time, not at build time.

### 5.2 Random pools become per-parent

Covered in §4.2. `web_apps` declares an empty `scene_treatments` pool, so the sampler cannot produce a scroll treatment for a CRM.

### 5.3 Category resolution on the fast path

The clarifier computes the sector in its `analyze` node, then `service.py` discards it when the prompt is clear enough to skip questions. v1 needs it on **every** build.

Resolution order:

1. Clarifier's sector, when the clarifier ran
2. Keyword map over the prompt (handles the skipped-clarifier fast path)
3. `"other"`

Because v1 does not modify the clarifier, this is **reading** existing output, not changing behavior. Hinglish/romanized-Hindi prompts resolve through (1) when available; the keyword map is a lossy fallback, which is acceptable given (3) is always safe.

---

## 6. Prompt composition

Assembly order is load-bearing:

```
[ CORE invariants     ]   static, always     → cache prefix
[ SKILL pack          ]   3 variants
[ STRUCTURE sections  ]   10 variants
[ TEMPLATE frame      ]   N variants
[ DESIGN DIRECTION    ]   random fill
[ BRIEF               ]   user
```

Most-static to most-variable. The measured ~80% cache-read rate depends on the invariant core sitting first and never varying; inverting any two fragments the prefix across site types.

### 6.1 Carving the monolith

`codegen.tanstack.v1.md` splits once:

| Stays in CORE (always loads) | Moves to skill packs |
|---|---|
| Project facts, the stack | Design system & taste (§ "DESIGN SYSTEM") |
| Routing rules (TanStack file-based) | Theme presets and palette policy |
| `#/` import alias | Motion system, scroll-cinema mandate |
| SSR constraints (client-only libs) | Banned layouts, art-direction axes |
| GSAP/Motion division of labor | |
| Tool workflow | |
| Common build-breakers | |

The test for CORE membership: **is this rule wrong for any of the ten sectors?** If yes, it is aesthetic policy and moves out.

---

## 7. Retrieval

1. **Hard filter** — `status = 'published'` AND (`categories` contains sector OR contains `"any"`)
2. **Variant boost** — rank match on `DesignSignals.variant`
3. **FTS5** — prompt tokens against `tone_keywords`, `vibe`, `best_for`
4. **Tie-break** — `priority`, then **random among the top N** so vague prompts vary between builds (proposal §3.5)

**No embeddings.** Settled in the prior session: the retrieval signal (category, variant, tone) is already structured metadata. Vector search over descriptors would be a worse `WHERE` clause, and vectorizing template *code* has no value because no code is stored.

---

## 8. Configuration

Following the existing `enable_clarification` pattern in `config.py`:

- `enable_knowledge_retrieval: bool = False` — global flag, off by default
- Per-request override as an optional `use_knowledge: bool | None` field on the WebSocket `build` message, threaded to `codegen_agent.run()`. `None` means "defer to the global flag". This lets one build opt in or out without a redeploy, and lets an A/B harness alternate between arms in a single session.

Note: `priority` appears on both a section (ordering hint within a structure) and a template (retrieval tie-break). They are unrelated fields on unrelated records.

---

## 9. Failure behavior

**Fail-open**, matching the house pattern (guardrail moderation, clarifier).

| Condition | Behavior |
|---|---|
| Flag off | Today's behavior exactly |
| No template match | Structure + skill still apply; random fills all axes |
| Malformed JSON / missing DB | Log, fall back to today's behavior |
| Unknown sector | `other.json` |

The knowledge layer must never block or fail a build.

---

## 10. Testing

Seeder and composition are pure-CPU and network-free, matching the existing test-suite constraint.

| Test | Asserts |
|---|---|
| **CRM regression** | A `crm` build's composed prompt contains **zero** scroll-cinema directives. This is the §1.1 bug turned into a gate |
| **Landing-page control** | A `landing_page` build still contains the cinema mandate |
| Schema validation | All 10 structures parse; every `parent` maps to a real parent; every sector exists in `SECTOR_SPECS` |
| Section id uniqueness | Per structure |
| Template `section_order` | References only ids defined in some structure; unknown ids warn at seed |
| Required sections | No template can drop one |
| Fail-open × 4 | Each §9 condition produces byte-identical output to flag-off |
| Cache prefix | The CORE block is identical across two builds of different sectors |

**Baseline to preserve:** 5/5 build success, ~119 s mean, ~10 steps, ~80% cache read.

---

## 11. Out of scope for v1

- **Embeddings / vector search** — settled, §7
- **Storing template code** — descriptors only
- **Clarifier changes** — `ask` is authored but dormant; `SECTOR_SPECS.key_slots` is untouched so the 100%-recall gate and 0.91 question quality stay comparable
- **A second taxonomy** — `SECTOR_SPECS` remains canonical
- **Per-sector skill packs** — parent-level only until the 3 prove insufficient

### v2 candidates

- Clarifier derives questions from section `ask`, retiring `key_slots`
- Per-sector skill overlays where a parent proves too coarse
- Template authoring UI

---

## 12. File layout

```
src/n0_pipeline/knowledge/
├── __init__.py
├── schema.py         # pydantic: Structure, Section, SkillPack, TemplateRecord
├── seeder.py         # JSON + MD → SQLite + FTS5, with validation
├── store.py          # retrieval queries
├── compose.py        # assemble the prompt block
└── data/
    ├── structures/   # 10 × <sector>.json
    ├── skills/       # 3 × <parent>.md
    └── templates/    # N × <id>.json
```

Touched outside `knowledge/`: `agents/codegen/service.py` (compose + pools removal), `agents/codegen/prompts/` (the carve), `config.py` (flag).
