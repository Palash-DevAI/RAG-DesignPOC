# Typography Capsules — Spec Addendum

> **Status:** Approved design, ready for implementation planning
> **Date:** 2026-08-21
> **Extends:** [`2026-08-20-rag-structure-skills-design.md`](2026-08-20-rag-structure-skills-design.md) — same file layout, same fail-open house pattern, same skill-pack mechanism (an empty pool means "this family opts out of the axis").
> **Motivated by:** [`docs/superpowers/findings/2026-08-21-typography-ceiling.md`](../findings/2026-08-21-typography-ceiling.md)
> **Scope:** typography only. Palette is explicitly untouched — see §1.

---

## 1. Problem

The knowledge layer (previous spec) added variance to archetype, motion and scene. It never touched typography, and the codegen prompt itself calls typography "80% of the look."

The finding measured this directly. Same prompt, 8 runs, art direction recomposed fresh each time: **0 distinct typographic outcomes.** `theme-editorial` / `Fraunces` / `Plus Jakarta Sans`, every time. Across 8 different business types spanning distinct sectors: **4 buckets**, and two pairs of genuinely different businesses (fintech SaaS + a solar-installer CRM; an artisan bakery + a yoga studio) landed on byte-identical typographic identity.

Body text has **zero** possible variance, structurally — `styles.css` defines `--font-body` exactly once, in `:root`, and no preset overrides it.

**Why palette is out of scope here:** the spec's §5.3 (Q11) already decided the accent-palette pool stays global because a brand hue is agnostic to site type. This addendum does not reopen that. It also does not bundle palette into the new mechanism — see §2, "typography only" was chosen explicitly over a combined palette+type capsule.

---

## 2. What a capsule is

```
Capsule = { display: str, body: str }
```

Deliberately narrow. Two things considered and rejected:

- **`scale` (type-scale ratio).** No CSS hook exists — the codegen prompt hardcodes literal sizes (`text-5xl sm:text-7xl`) rather than reading a variable. Adding it would silently do nothing, the same failure shape as an unloaded font. Deferred until it has a mechanism.
- **Palette bundled in.** Rejected to keep this addendum isolated to one variable — the free-move font fix — rather than compounding it with reopening §5.3's palette decision in the same change.

## 3. Binding: `(parent, variant)`, not `parent` alone

The original spec scoped skill packs to the 3 parents. The finding showed that's the wrong granularity for typography specifically: within the single `websites` parent, four different requests (law firm, fintech SaaS, bakery, kids' education) produced four different theme presets — the classifier is tracking **tone**, not parent.

`DesignSignals.variant` is a 5-value enum (`warm/bold/minimal/playful/professional`) already computed for every build and already used for template matching. Reusing it costs nothing and matches the granularity the finding actually showed.

`parent × variant` = up to **15 cells**. Not all 15 need distinct content — see §5.

### 3.1 The `other` parent gets its own capsule pool

`other` has no archetype/motion/scene pool (it's the catch-all with no established taste identity), but it is **not rare** — 4 of the 10 sectors (`startup_homepage`, `personal_brand`, `blog_content_hub`, `booking_scheduling`) are unauthored and route through it today. Typography doesn't depend on knowing layout or motion, so it's decoupled: `skills/other.md` (new — doesn't exist today) carries capsules only, with `archetypes`/`motion_signatures`/`scene_treatments` left at their schema defaults (empty lists, already handled by the existing `_direction_block` None-safe pattern).

### 3.2 Bug found and fixed: `resolve_sector` was discarding correct parent info

```python
# today:
return val if val in self._structures else "other"
```

An LLM-extracted sector that is **valid** (`category_of()` knows its parent) but **unauthored** (no `structures/<sector>.json` file) was being collapsed all the way to `parent="other"` — losing information the taxonomy already has for free. Observed live: `sector="startup_homepage"` (parent `websites`) resolved to `parent="other"` purely because `startup_homepage.json` doesn't exist yet.

**Fix:** decouple "which structure to use" (still falls back to `other.json` when unauthored — the section list) from "which parent this sector belongs to" (should use `category_of(sector)` regardless of whether a structure file exists). This is a correctness fix to the whole knowledge layer, not capsule-specific — the 4 unauthored sectors immediately start getting their real parent's archetype/motion/scene pools too, not just capsules.

```python
def resolve_sector(self, brief, design_signals=None) -> str:
    ...  # unchanged: returns the sector key (may be "other" if unauthored)

def parent_of(self, sector: str) -> str:
    # unchanged logic, already correct — see spec §3, this addendum just
    # ensures capsule/skill lookups call THIS, not re-derive parent from
    # the (possibly "other"-collapsed) sector string.
```

---

## 4. Per-cell resolution: a sampled pool, not a fixed lookup

**Rejected:** one capsule per cell. Every `web_apps × professional` build (every CRM) would get the identical font pair, forever, by table lookup instead of by model inference. The finding showed the model's own inference is *already* deterministic per tone — replacing it with an equally deterministic table relocates the problem, it doesn't solve it.

**Chosen:** each cell resolves to a pool of **2–3 capsules**, sampled with `random.choice` — the same pattern `_PALETTES` already uses. This is the only version of the mechanism that adds variance rather than moving where the determinism comes from.

### 4.1 Pool overlap, to keep the authoring budget sane

2–3 per cell × 15 cells does not require 30–45 distinct capsules. Adjacent cells share overlapping slices of one shared pool:

```
shared pool (~8-10 capsules):
  A: Space Grotesk / IBM Plex Sans
  B: Fraunces / Instrument Serif
  C: Syne / JetBrains Mono
  D: Inter / Source Serif 4
  ...

web_apps × professional: [A, D]
web_apps × minimal:      [A, C]
```

Overlap is fine — the *average* differs across cells even when individual outcomes can coincide. This is what keeps the total budget near the original ~6–8 estimate (now ~8–10) rather than needing disjoint pools per cell.

---

## 5. Validation

Same failure class as the `operator-console` bug the original spec's seeder already catches (a template claiming a sector while omitting required sections). A capsule naming a font the boilerplate doesn't load fails **silently**: falls through the CSS font stack, `pnpm build` passes, the page renders in the wrong typeface with no error anywhere.

```python
# seeder.py validate() gains:
known_fonts = _loaded_fonts()  # see §5.1 — may be None
if known_fonts is not None:
    for capsule in all_capsules:
        for font in (capsule.display, capsule.body):
            if font not in known_fonts:
                problems.append(f"{capsule.id}: {font!r} is not a loaded font")
```

### 5.1 One source of truth: parse, don't duplicate

A hardcoded `known_fonts` set in `seeder.py` would be a second copy of information `styles.css`'s `@import` line already states — the same "duplicated knowledge that can silently drift" shape as two bugs already found this session (the FTS row-counting bug, §3.2 above). `_loaded_fonts()` parses the family names out of the actual `@import url(...)` line in the boilerplate's `styles.css`.

### 5.2 Fail-open on missing boilerplate

`styles.css` lives in a **separate git repository** (`boilerplate/` has its own `.git` — the same fact that caused the embedded-repo problem when this work was pushed to GitHub). It is not guaranteed to be checked out next to the Python engine on every machine, in CI, or for a fresh clone — the identical shape of bug that broke `BOILERPLATE_DIR` and the Python venv earlier this session (both hardcoded paths from a different machine).

```python
def _loaded_fonts() -> set[str] | None:
    if not STYLES_CSS_PATH.exists():
        logger.warning("boilerplate not found — skipping font validation")
        return None
    ...
```

`validate()` skips the font checks entirely when this returns `None` — does not report a problem. Matches the house fail-open pattern; the Python test suite must not depend on a sibling repo's presence.

---

## 6. Configuration

```python
enable_typography_capsules: bool = Field(default=False, ...)
```

A sub-flag under `enable_knowledge_retrieval`, following the precedent set by `enable_knowledge_embeddings` in the base spec. Reasoning: capsules introduce a genuinely new failure surface (CSS font override, the unloaded-font risk §5 exists to catch) distinct from structures/skills/templates. If a bad capsule ships, this can be switched off without losing the rest of the knowledge layer.

---

## 7. Explicitly deferred

**Exclude-recently-used.** The teammate's research doc (`DESIGN_RAG_RESEARCH.md`) names this the highest-severity risk: *"retrieval makes sameness worse... MMR + sampled top-N + exclude-recently-used from day one."* Neither template matching (base spec) nor capsule pools (this addendum) have any memory of what a session got last time. `session_id` is already threaded to the build path (`ws.py`) and Redis is already wired for exactly this shape of state, so this is not blocked by missing infrastructure — it's a scope decision.

**Named as a known gap, not solved this pass.** With only 6 templates and 2–3 capsules per cell, a user building three sites in a row has a real chance of repeat, purely by chance, and nothing today would notice. Candidate mechanism if picked up later: Redis, keyed by `session_id`, capping the last `M` picks and excluding them from `random.choice` when the remaining pool is non-empty.

---

## 8. Still open, not decided here

- **Where the ~8–10 capsules' actual font pairings come from** — hand-picked, or sourced from a pairing reference (Fontpair is named in the teammate's doc). Not resolved in this addendum.
- **Exact wording of the new prompt instruction** telling the codegen agent how to apply the override — mirrors the existing `--brand`/`--brand-2` instruction, mechanism confirmed working (§9), wording not drafted.

---

## 9. Mechanism verification

Confirmed against the boilerplate's actual CSS, not assumed:

```css
/* @theme inline block */
--font-sans: var(--font-body);
--color-brand: hsl(var(--brand));   /* the existing, working precedent */

/* base layer */
body { @apply bg-background text-foreground font-sans antialiased; }
```

`--font-body` uses the **identical indirection** as `--brand`: an override under `.theme-x { --font-body: '...' }` reaches `body` through the same custom-property cascade that already makes `--brand` overrides work today. No new CSS plumbing is required — the mechanism the base spec already relies on for palette extends directly to fonts.

---

## 10. Testing plan (this pass)

Live testing on real prompts, one at a time, **prompt chosen by the user each time** — not a fixed benchmark set. For each run:

1. `scripts/rag_demo.py` first (instant, free) — confirms sector/parent/capsule resolution before spending a sandbox.
2. Live build only on explicit go-ahead, `ENABLE_KNOWLEDGE_RETRIEVAL=true ENABLE_TYPOGRAPHY_CAPSULES=true`.
3. Sandbox terminated immediately after the result is captured.

No fixed test matrix for this pass — see the conversation this addendum came from for the live-testing protocol.
