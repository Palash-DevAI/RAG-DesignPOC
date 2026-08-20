# Design Improvement via Retrieval (RAG) — Research Report

**Status:** research only — no code changed.
**Date:** 2026-08-20
**Question:** our boilerplate-component approach produces the same-looking site every time. Can a RAG/retrieval layer fix it — what do we store, what do we retrieve, how much data do we need, and how do we get genuine uniqueness?

---

## 0. Executive summary

**The diagnosis is correct, and it has a name.** Anything baked into the boilerplate becomes the statistical *centre* of every generation. This is a documented industry-wide failure ("Sea of Sameness" / "beige internet") with three named causes: LLMs emit the median of their training distribution, every tool funnels into the same shadcn/Radix primitives, and AI output re-entering training narrows the distribution further. Prompt-side randomisation (our current DESIGN DIRECTION seed) can shuffle what the model already knows, but **cannot add design knowledge that isn't there**.

**Retrieval is the validated fix — but not the naive version.** Key findings:

1. **It works, with published numbers.** SpecifyUI (arXiv 2509.07334) built a 2,000-item spec↔code library and got **+22.5% design fidelity** over direct prompting, plus significantly higher style/layout consistency in user studies. v0's own engineering blog confirms production RAG over "documentation, **UI examples**, project sources".
2. **Naive RAG would make our problem WORSE.** Retrieving the top-3 nearest exemplars for every "restaurant website" returns the *same three every time* — mode collapse with extra steps. Diversity selection (MMR + sampled top-N + exclude-recently-used) is not an optimisation, it is a **hard requirement**.
3. **Full code exemplars cause verbatim copying.** Copying rises with example-similarity (arXiv 2508.06414; "copy bias", arXiv 2410.01288). The counter-intuitive but evidence-backed answer: **retrieve compressed *specs*, not code**, for the main path.
4. **We need less data than expected.** Published systems work at **900–2,000 curated items**; optimal injection is only **k=2–5** exemplars. Beyond ~2k you buy niche coverage, not per-query quality.
5. **Nobody in the market has a fine-tuned design model.** Every competitor's quality comes from *curation, constraints, and prompt/context engineering* on frontier models. This is a level playing field we can compete on.

**Recommended architecture: "Style Capsules + Spec Cards" (tiered hybrid).** Retrieve compact design *specifications* (palette, type pairing, layout archetype, section order, motion signature) rather than component code, selected with diversity-aware sampling, with optional single code exemplar for hard section types. Detailed in §5.

**Critical implementation constraint discovered:** Claude prompt caching is **prefix-matching**, so per-build-varying retrieved content is **uncacheable** and always bills at full input price. This makes compact spec cards ~5–20× cheaper than code exemplars in practice — a bigger gap than raw token counts suggest. Retrieved content must sit *after* the last cache breakpoint. (We currently cache system+tools, so this fits cleanly.)

---

## 1. Why the current approach plateaus (problem restated precisely)

| Layer | What it does | Ceiling |
|---|---|---|
| Boilerplate components (28 shadcn + section helpers) | Guarantees a quality *floor* | Becomes every site's DNA → structural convergence |
| System prompt design rules (§8 motion, anti-slop bans, category languages) | Encodes taste, bans known slop | Model still resolves to *its* median within the allowed space |
| DESIGN DIRECTION random seed (5 axes) | Forces per-build variation | Shuffles a small fixed vocabulary; adds no new design knowledge |

Anthropic's own model-migration guidance for frontend work makes the mechanism explicit: generic "don't be generic" instructions just move the model to *a different fixed palette*. The documented reliable levers are (a) supply a **concrete alternative specification**, or (b) propose-N-directions-then-pick. Retrieval is how you supply (a) at scale, from a library far larger than any prompt.

**The precise gap:** we have taste *rules* but no taste *examples*, and no library of concrete design specifications to draw from.

---

## 2. Competitor teardown — what actually drives their design quality

Sources are first-party (docs, source code, leaked system prompts, engineering blogs) unless marked.

### 2.1 v0 (Vercel) — the closest to a blueprint

- **Confirmed production RAG.** Vercel's composite-model blog: *"we retrieve additional context based on your query from our own dataset, pulling from documentation, **UI examples**, your uploaded project sources, internal Vercel knowledge"* — injected in pre-processing before the base model.
- **Leaked system prompt has a full Design Guidelines section:** 3–5 colours max, no purple unless asked, max 2 fonts, token-only theming, no decorative blobs, *"Ship something interesting rather than boring, but never ugly."*
- **A dedicated `GenerateDesignInspiration` tool** that produces a **binding design brief before any code is written**. This is the single most transferable idea in the whole teardown — it is a design-decision stage, separate from the build stage.
- Curated high-quality example components injected into a read-only context directory; "Design Systems 2.0" for grounding in a customer's design system.
- **Post-generation AutoFix/lint model** — quality is not left to retrieval alone.

**Architecture: RAG (docs + UI examples) → design-brief tool → frontier model → error-fix pass.**

### 2.2 Lovable — "the design system is everything"

- Leaked prompt forces *all* styling through `index.css` / `tailwind.config` tokens and **requires customising shadcn variants** rather than using defaults.
- First-message protocol: the model must **name its design inspirations and propose palette/fonts/animations before coding**.
- Docs reveal a "Design guidance" feature offering **three design previews** — variety exposed as user choice.

### 2.3 Bolt — design layer is closed

- The open-source `prompts.ts` contains **zero design instructions**; bolt.diy carries the "beautiful, not cookie cutter" line plus a `<design_instructions>` block and a **user-supplied design scheme** (font/palette/features). Their production design layer is not public.

### 2.4 aura.build — curated-corpus moat (the one you asked me to study earlier)

- Meng To (Design+Code) **hand-built 740+ UI templates**; third-party counts now cite ~1,000–1,700 templates and ~1,400 components plus 15k curated stock images.
- **Remix-first UX**: users fork from distinctive hand-made starting points rather than prompting from zero. `@`-syntax pulls components (`@navbar + @footer`) into generations.
- Founder, explicitly: *"a prompt is not enough to produce great designs. You also need to share examples, templates and other assets."* (His podcast episode is literally titled "Use AI to Create Beautiful Designs (Not Generic Slop)".)
- Multi-model (Gemini 3.1 Pro / GPT-5 / Claude), **no fine-tuning**. Global font panel + colour system + light/dark per project.

**Their uniqueness comes from corpus breadth + human taste in the corpus, not from the model.**

### 2.5 Magic Patterns — the most engineered "design system as AI context"

Six-part Design System product: **Components · Typography&Icons · Colors (tokens, dark mode) · Rules · Skills · Access**.
- **Rules** = always-on style prompt ("Define it once, and every design follows your brand rules").
- **Skills** = *conditional retrieval of expertise* — SKILL.md packages "pulled in only when they're relevant", matched **by description against the user's request**. This is retrieval-of-instructions rather than retrieval-of-code, and it is directly applicable to us.
- **URL → brand extraction**: paste a website, auto-extract colours/fonts/styles.
- Model-agnostic picker; they publicly credit *frontier models* for "stronger design taste" — no fine-tuning.

### 2.6 Subframe — constrained generation

- ~47 hand-crafted core components on Radix+Tailwind; *"The AI generates within your defined design system... It does not pull from a generic style library and hope the results approximate your product."*
- Hard constraints (auto-layout only, fixed canvas) + **many distinct variants per prompt**, user picks direction.
- Reviewer trade-off worth noting: *"limited design exploration features; works best when you already know how things should look"* — constraint buys consistency, costs exploration.

### 2.7 Onlook — pure prompt taste (open source, fully verifiable)

- Their **entire variety mechanism is one line** in `create.ts`: *"Try to use a distinct style and infer it from the prompt."*
- System prompt: *"expert React, Next.js and Tailwind **design-engineer**... written by an expert design-engineer with **great taste**."*
- No curated library, no retrieval, no screenshot loop. Quality rests on frontier models + human visual editing.

**This is essentially where we are today** — which confirms our next step is the corpus/retrieval layer.

### 2.8 Others

- **Polymet**: 8 variations per prompt; BYO design system via Figma/npm/Storybook/GitHub; Claude Sonnet 5; no template library.
- **Orchids.app**: two-stage `generate_design_system` → coding agent with injected design-system reference.
- **Same.dev**: forces editing every shadcn component before building; bans purple/indigo/blue defaults.
- **Relume**: 1k+ marketing components; its **public section taxonomy is the best free schema seed** (taxonomies aren't copyrightable).

### 2.9 Cross-cutting: the six industry strategies

| # | Strategy | Who | Drives QUALITY | Drives UNIQUENESS |
|---|---|---|---|---|
| 1 | **Curated human corpus** | aura (740+), Subframe (47 primitives), Relume | ★★★ | ★★★ (if corpus is broad + diverse) |
| 2 | **Design-system constraints / tokens** | Lovable, Magic Patterns, Subframe, Polymet, Orchids | ★★★ | ★☆☆ (consistency ≠ variety) |
| 3 | **Exemplar/example retrieval (RAG)** | **v0 (confirmed)**, Magic Patterns (Skills) | ★★☆ | ★★★ (only if diversity-selected) |
| 4 | **Prompt-encoded taste rules** | v0, Lovable, Onlook, Same.dev, **us today** | ★★☆ | ★☆☆ |
| 5 | **Design-decision stage before coding** | **v0 (`GenerateDesignInspiration`)**, Lovable, Orchids | ★★★ | ★★★ |
| 6 | **Variant fan-out + human pick** | Polymet (8), Subframe, Lovable (3 previews) | ★★☆ | ★★★ (offloads choice to user) |

**Two conclusions that shape our design:**
- **Quality and uniqueness are different problems with different solutions.** Constraints/tokens buy quality but actively *reduce* variety. Corpus breadth + diversity-selection + a decision stage buy uniqueness. We need both halves, deliberately.
- **Nobody has a fine-tuned design model.** Every vendor's "taste" is curation + context engineering on the same frontier models we already use (Opus 5 via Bedrock). Our achievable ceiling is the same as theirs.

---

## 3. RAG technique landscape — what the research says

### 3.1 Retrieval granularity and count

- **k = 3–5 retrieved snippets is optimal**, then plateau/degradation (RACG empirical study, TOSEM). Repo-level Solidity work found k=2 peak. Diminishing returns after ~3–5 is the consistent finding.
- **Retrieval can actively hurt**: a mismatched dense retriever caused an **81% BLEU decline** in the same study. Bad exemplars are worse than none — quality gating is mandatory.
- **"Sketch Filling" beat raw concatenation by +14.8%**: convert retrieved code into a *template/sketch* that "filters out potentially irrelevant details and preserves the most useful". **Models benefit from structural guidance more than from raw duplication.** This is the empirical backbone for our spec-card recommendation.
- BM25 (lexical) beat dense retrievers for code→code — but that's for code-similarity queries. Our query is a *natural-language brief*, which shares no vocabulary with TSX/Tailwind class soup → **we must retrieve against text descriptions, not raw code**.

### 3.2 The verbatim-copying problem (critical for us)

- LLMs **reproduce in-context examples verbatim when they closely match the target task**, and copying **increases with example similarity** (arXiv 2508.06414). "Copy bias" is a named ICL phenomenon (arXiv 2410.01288).
- Documented mitigations, in order of practicality for us:
  1. **Compress the exemplar** so there is nothing to copy (spec cards, sketches) ← primary
  2. **Retrieve style-similar but domain-different** exemplars (a fashion hero as reference for a law firm) ← forces adaptation
  3. **k ≥ 2 deliberately dissimilar** exemplars so no single template dominates
  4. Explicit "style reference — adapt, do not copy structure or content" framing
  5. Generate as **diff/patch** against a draft rather than free generation

### 3.3 Direct precedents (the two most relevant papers)

**SpecifyUI (arXiv 2509.07334)** — the closest blueprint to what we'd build:
- Defines an intermediate **SPEC representation**: global layer ⟨Layout (parameterised grid, e.g. `Grid(col=12, spacing=8px)`), Color (hex + semantic roles), Shape (radius + labels), Usage scenario⟩ + per-section schemas.
- Built **2,000 validated SPEC↔React pairs** (from 2,500 professional screenshots; code generated by Claude, then human-filtered — note the ~20% rejection rate).
- At inference: embed the input SPEC → retrieve similar pairs → inject as few-shot.
- **Result: 0.860 CLIP similarity, +22.5% over direct prompting**; users got significantly higher style consistency (5.52 vs 4.18/7) and layout consistency.

**MMRAG "retrieve and remix" (arXiv 2601.18759)**:
- ~**900 real screenshots**, retrieved via a UI-tuned CLIP (GUIClip) at two granularities; generation emits **diff-patch edits** to avoid wholesale copying.
- **Result: participants explored significantly more alternatives (p<.001) and hit design goals better (p=.02); final quality was on par.** i.e. **retrieval bought diversity and goal-fit, not raw quality.** That is precisely the axis we're short on.

### 3.4 Embedding strategy — "describe-then-embed" wins

| Strategy | Verdict for us |
|---|---|
| Embed the **code** | ✗ Brief ("warm editorial bakery") shares no vocabulary with TSX |
| Embed an **LLM-written description** | ✅ **The workhorse.** Caption quality = retrieval quality; captions can encode exactly our axes (industry, mood, density, palette family, layout pattern). This is how 21st.dev and Storybook manifests search in production |
| Embed **screenshots** (CLIP-family) | Later — enables "upload inspiration" UX; generic CLIP is weak on UI, needs UI-tuned encoders |
| Embed a **structured spec** | ✅ Best when the query side is also structured (brief → spec → spec-match). SpecifyUI's +22.5% |

**Recipe:** store each item with (spec, description, optional code, optional screenshot); **embed the description/spec**; retrieve by brief; rerank by quality score + structural fit.

### 3.5 Diversity — the make-or-break mechanism

- **MMR (Maximal Marginal Relevance)** is the standard relevance-vs-redundancy reranker; λ≈0.6–0.7. Redundant top-k is a *named RAG failure mode*.
- Set-level selection formalisms exist (k-DPP, submodular Sub-SA, coverage-based selection) — for k=2–3, **greedy MMR is a fine approximation**.
- **Sampled top-N** ("retrieval temperature") instead of argmax, plus **exclude-recently-used** state per user/project.
- **Midjourney `--sref random`** is the clearest shipped precedent for *style-capsule rotation*: a random style-reference code per prompt, revealed afterwards so users can pin/reuse it. Whole marketplaces of sref codes exist — proof that "style capsules" are a real, valuable artifact type.

---

## 4. What data to store — concrete specification

### 4.1 The four candidate artifact types

| Type | Content | Tokens injected | Copy risk | Variety | Verdict |
|---|---|---|---|---|---|
| **A. Full section code** | 100–300 line TSX | 1–3k each (3–9k total) | **High** | Medium | Precision layer only |
| **B. Design spec card** | Palette + type + layout + section order + details | 150–400 each | **Low** | High (composable) | ✅ **Backbone** |
| **C. Style capsule** | Palette + type + density + one twist | 50–150 | ~Zero | **Maximal** | ✅ **Diversity floor** |
| **D. Screenshot** | Image | 1.6–4.8k **per image** | Moderate (visual cloning) + licensing | Good | Defer |

### 4.2 Proposed schema (what we'd actually store)

**Style Capsule** (~40–60 items to start):
```yaml
id: editorial-warm-01
name: "Warm editorial"
palette: {bg: "40 40% 97%", fg: "24 20% 12%", brand: "18 84% 54%", brand2: "36 88% 56%"}
type: {display: "Fraunces", body: "Inter", scale: "1.25", mood: "editorial serif"}
density: generous          # tight | balanced | generous
radius: "0.75rem"
motion: subtle             # subtle | expressive | cinematic
signature: "asymmetric text-image alternation with oversized drop caps"
industries: [restaurant, wellness, blog, portfolio]
mood_tags: [warm, crafted, human, slow]
```

**Design Spec Card** (~30–60 per category × 10 categories):
```yaml
id: restaurant-cinematic-02
category: restaurant
archetype: "full-bleed cinematic"
section_order: [nav-transparent, hero-fullbleed-video, story-split,
                menu-editorial-grid, gallery-masonry, reservation-inline, footer-minimal]
hero: "full-viewport dish photography, bottom-left copy stack, reservation CTA inline"
palette_ref: dark-moody-01
type_ref: serif-display-clean-body
motion_signature: "scroll-scrubbed dish zoom (scale 1.15→1), pinned menu chapters"
imagery: "close-up food photography, shallow depth of field, warm grade"
avoid: ["3-column icon cards", "centered hero", "stock smiling staff"]
```

**Section Exemplar** (code, retrieved rarely — the precision layer):
```yaml
id: hero-split-asymmetric-07
section_type: hero
description: "Asymmetric split hero: 60/40 grid, oversized display type left,
              full-bleed image right bleeding off canvas, thin rule accents"
industries: [fashion, portfolio, agency]
style_tags: [editorial, minimal, high-contrast]
code: "<full TSX>"
license: MIT / self-generated
quality_score: 0.87
```

### 4.3 Per-category conventions (the taste layer — 10 categories)

Research produced a full cheat sheet; condensed:

| Category | Section order | Palette | Type | Imagery/motion |
|---|---|---|---|---|
| **SaaS** | Nav → hero(1 CTA + proof) → logo bar → problem/benefit → bento features → evidence → pricing → FAQ → CTA | Blue/violet + neutral, or dark + neon | Geometric grotesque, tight | Product screenshots in frames, scroll-reveal |
| **Restaurant/food** | Hero(full-bleed dish + hours + Reserve) → menu → order/reserve → gallery(8–15) → story → reviews → location/map | Warm reds/orange/cream, or dark moody | Serif display / script accent + clean sans | Real photography mandatory; minimal motion |
| **Portfolio/agency** | Oversized-type hero → work grid → services → about → contact | Muted + one sharp accent; b&w common | Oversized/kinetic display **is** the design | Case studies as stories; WebGL, hover reveals |
| **Fashion/beauty** | Campaign hero → collections → lookbook → bestsellers → story → UGC → newsletter | Muted luxury (warm neutral, sage, dusty rose); b&w high fashion | **Serif display + sans body** | Magazine full-bleed photography |
| **E-commerce** | Hero → USP bar → category grid → bestsellers → reviews → urgency → email | Neutral chrome; brand colour on CTAs only | Legible sans | Large product visuals, 360°, ratings |
| **Wellness/health** | Calm hero → services → practitioners+credentials → booking → testimonials → FAQ | Soft greens, muted blues, earth tones | Humanist sans/gentle serif, whitespace | Tranquil imagery; slow fades |
| **Real estate** | Hero **with search bar** → listings grid → map → neighbourhoods → agent+testimonials → stats → contact | Trust navy + white, gold for luxury | Confident serif or clean sans | Emotive home imagery, virtual tours, sticky search |
| **Automotive/product** | Full-viewport cinematic hero → spec strip → scroll-driven story → gallery → configurator CTA | Dark-first, metallic/neon accent | Wide technical grotesque, oversized numerals | Cinematic video, sticky-scroll, parallax |
| **Events** | Hero(date/venue/countdown/Register) → speakers → agenda tabs → ticket tiers → past proof → sponsors → FAQ → venue | Bold, high-saturation, gradient-friendly | Display + oversized numerals | Countdown tied to price rise |
| **Education/nonprofit** | Hero(mission + impact stat) → programs → impact numbers → stories → partners → transparency → persistent Donate | Accessible WCAG-first warm | Friendly humanist | Warm diverse imagery, video (57% of video viewers donate); specific CTAs beat "Donate Now" |

Cross-category 2025–26 trend overlay: bento grids, dark-mode-first for tech/luxury, oversized/kinetic/variable type, glassmorphism + subtle 3D, muted-luxury counter-palettes, brutalist/monospace as deliberate counter-trend.

### 4.4 Where the data comes from

**Tier A — MIT/permissive, safe to ingest:**

| Source | Content | Volume | License |
|---|---|---|---|
| **Tailark** | Marketing blocks + full pages, 4 cohesive themes | ~300+ | **MIT**, TW v4, shadcn registry |
| **Magic UI** | Animated landing components + templates | 150+ | MIT |
| **Page UI / Shipixen** | Landing sections | dozens | MIT (TW v3) |
| **Launch UI** | Landing kit, hero variants | dozens free | permissive |
| **MVPBlocks** | Blocks/sections/templates | hundreds | BSD-3 |
| **HyperUI** | Marketing + **ecommerce** (rare) | 226 | MIT (HTML→JSX conversion needed) |
| **shadcn/ui official** | Primitives + blocks | ~50 + blocks | MIT |
| **ibelick background-snippets** | Hero background effects | 30–50 | MIT |
| **Motion-Primitives / Cult / Eldora / Kokonut** | Animation primitives | ~250 combined | MIT |
| **21st.dev** | 2,000+ marketing blocks | 12k total | claims MIT per component — **verify individually** |

**⛔ Legally excluded (do NOT ingest — these are the ones that would sink us):**
- **shadcnblocks.com** — license *explicitly prohibits* website builders, tools letting end users generate sites, **and AI training/generation**. Applies to free blocks too.
- **Tailwind Plus** — prohibits end products "that allow an End User to build their own End Products" (the classic builder-killer clause).
- **Float UI** — custom license bans website-builder use despite "open source" README.
- **Aceternity UI / Preline / Flowbite Blocks** — reference only; reimplement effects ourselves.
- **Mobbin** — ToS prohibits crawling; but their **official MCP server** (620k screens) is the sanctioned path if we ever want agent-time visual reference.

**Taste/metadata sources (curate facts by hand — facts aren't copyrightable):** saaspages.xyz (1,200+ screenshots organised **by section type** — best free section ontology), Landingfolio (32+ industries, filterable by colour), Lapa Ninja (7,300+ landing pages), Awwwards (fonts + hex palettes per site), Fontpair (1,000+ pairings), Kaggle emotion-labelled brand palettes.

**Synthetic generation — the scalable option.** Prior art: **UICoder** (Apple+CMU, NAACL 2024) — LLM self-generates ~1M UI programs → filter with **compiler checks + CLIP quality scoring** → dedupe → keep high scorers. **WebSight** (HuggingFace, CC-BY-4.0) — **2M synthetic sites as HTML+Tailwind+screenshots**. **UIClip** (UIST 2024) — a CLIP fine-tuned to *score UI design quality*, weights public on HF; usable as our automated quality gate.

Recipe: ~18 section types × 10 industries × ~8 style packs, N=5–10 variants each → ~7–10k candidates → mechanical filter (`tsc` + ESLint + Playwright render at 390/768/1440 + axe-core; expect 30–50% cut) → visual filter (UIClip + MLLM **pairwise** judge — absolute aesthetic scores are unreliable, pairwise is not) → keep top ~25% → metadata + embed.

---

## 5. Recommended architecture

### 5.1 The design (tiered hybrid)

```
User brief ─→ [existing] signals + sector classification
                    │
                    ▼
        ┌───────────────────────────────┐
        │  DESIGN DECISION STAGE (new)  │   ← v0's GenerateDesignInspiration pattern
        │  retrieve → compose → commit  │
        └───────────────────────────────┘
                    │
     ┌──────────────┼──────────────┬─────────────────┐
     ▼              ▼              ▼                 ▼
 Style Capsule  Spec Card    (optional) Section   Category
 (diversity     (structure   Exemplar code        conventions
  floor)         + palette)  (precision)          (static)
     └──────────────┴──────────────┴─────────────────┘
                    │
                    ▼
          Binding DESIGN BRIEF (~600–1200 tokens)
                    │
                    ▼
        [existing codegen agent + prompt]
                    │
                    ▼
        [existing] build verify → dev restart
```

**Retrieval selection (the anti-sameness core):**
1. Embed the brief (Gemini embeddings — **already wired**, `embed_text()` + pgvector + HNSW).
2. Fetch **top-N = 20** candidates filtered by category.
3. **MMR rerank** (λ≈0.65) → diverse subset.
4. **Sample k=2–3 from top-N** by softmax over similarity (retrieval temperature), *not* argmax.
5. **Exclude-recently-used**: skip capsules/cards used in this user's last M builds (M≈10).
6. Compose the brief; **record which items were used** (both for exclusion and for a future "pin this style" feature, à la Midjourney sref).

### 5.2 Why this shape

- **Spec cards as backbone** — best evidence (SpecifyUI +22.5%), near-zero copy risk, cheap, composable (palette from one, layout from another = combinatorial variety).
- **Style capsules as diversity floor** — guarantee variation even when retrieval confidence is low; trivially cheap; proven pattern (Midjourney sref).
- **Code exemplars only when a section-type match is strong**, and deliberately retrieved **cross-domain** to suppress copying.
- **Screenshots deferred** — image tokens cost as much as code, add licensing risk, and need UI-tuned encoders.

### 5.3 Fit with our existing stack (unusually good)

| Need | Status |
|---|---|
| Vector DB | ✅ **pgvector + HNSW already running** (`labeled_utterances` pattern to mirror) |
| Embeddings | ✅ **`embed_text()` already provider-aware** (Gemini, Redis-cached by content hash) |
| Category classification | ✅ **10 sector keys already exist** in `clarify/sectors.py` |
| Palette-per-sector | ✅ **already exists** (`palettes_for(sector)`) — capsules are a richer version |
| Design signals | ✅ `DesignSignals` (business_type, variant, tone_words) = ready-made retrieval query |
| Cache-safe injection point | ✅ we already cache system+tools; retrieved content appends after the breakpoint |

**We would be adding a table + a retrieval function + a brief-composition step — not a new subsystem.**

### 5.4 Cost

| Item | Tokens | Cost/build (Opus 5 @ $5/MTok in) |
|---|---|---|
| 1 style capsule | ~100 | $0.0005 |
| 2–3 spec cards | 400–1,200 | $0.002–0.006 |
| optional 1 code exemplar | 1–3k | $0.005–0.015 |
| **Typical total** | **~600–1,500** | **~$0.003–0.008** |

Negligible against a build that already runs ~400k tokens. **But all of it is uncacheable** (prefix-matching) — which is exactly why the compact-spec design beats injecting code.

---

## 6. "How much data do we need?" — the volume answer

### 6.1 Evidence

- **900 screenshots** → measurable diversity/goal-fit gains (MMRAG user study).
- **2,000 spec↔code pairs** → +22.5% design fidelity (SpecifyUI); note 2,500 → 2,000 after human validation (**~20% rejection is part of the budget**).
- **k = 2–5** injected regardless of library size.
- Consensus: **low hundreds works; ~1–2k curated is the published sweet spot**; beyond that buys niche coverage, not per-query quality.

### 6.2 What matters more than raw count: *coverage of the brief space*

Our brief space ≈ **10 categories × ~6 moods × ~8 layout archetypes ≈ 480 cells**. Uniqueness comes from **combinatorial composition**, not from having a unique item per build:

> With **40 style capsules × 50 spec cards**, drawing k=3 with diversity selection yields **>10⁴ distinct combinations per category** — far beyond what any user will notice repeating.

### 6.3 Recommended volumes

| Phase | Capsules | Spec cards | Code exemplars | Effort | Expected effect |
|---|---|---|---|---|---|
| **Phase 0 — proof** | 20 (hand-written) | 0 | 0 | **~1 day** | Prove variety lift with zero infra (capsules can live in a Python list first) |
| **Phase 1 — MVP** | 40 | 100 (10/category) | 0 | ~1 week | Real retrieval, pgvector, MMR |
| **Phase 2 — depth** | 60 | 300 (30/category) | 200–400 (MIT ingest) | ~3 weeks | Matches published sweet spot |
| **Phase 3 — scale** | 80 | 600 | 1–3k (synthetic + filtered) | ~4–6 weeks | Full corpus with quality gate |

**Phase 0 is the honest recommendation to start:** 20 hand-written style capsules, injected in place of the current random DESIGN DIRECTION seed, needs no database at all — and would tell us within a day whether spec-level guidance actually moves output diversity. If it does, the rest is justified; if it doesn't, we've spent one day instead of six weeks.

---

## 7. How we achieve genuine uniqueness

Uniqueness is **not** a retrieval side-effect — it must be engineered. Five stacked mechanisms:

1. **Combinatorial composition** — palette from capsule A + layout archetype from card B + motion signature from C. 40×50×8 ≈ 16k combinations before any model creativity.
2. **Diversity-aware selection** — MMR + softmax-sampled top-N + exclude-recently-used. *Without this, RAG makes sameness worse.* Non-negotiable.
3. **Bespoke palette derivation** — we already require `--brand` overrides derived from the brief; capsules supply the *starting* hue so it isn't always the model's favourite indigo.
4. **A design-decision stage before coding** (v0's pattern) — commit to a design brief first, then build to it. Separating *deciding* from *writing* is what stops the model defaulting mid-generation.
5. **Cross-domain exemplar retrieval** — when injecting code, deliberately pull from a *different* industry with a matching style, forcing adaptation instead of copying.

Plus, from the research, two things to avoid:
- **Don't inject highly-similar full code** — copying scales with similarity.
- **Don't use argmax retrieval** — it's a mode-collapse machine.

---

## 8. Risks

| Risk | Severity | Mitigation |
|---|---|---|
| **Retrieval makes sameness worse** (same top-k every time) | 🔴 High | MMR + sampled top-N + exclude-recently-used from day one |
| **Verbatim copying** of exemplars | 🔴 High | Spec cards over code; cross-domain retrieval; k≥2 dissimilar; adapt-don't-copy framing |
| **License contamination** (shadcnblocks/Tailwind Plus explicitly ban builder use + AI generation) | 🔴 High | Tier-A MIT only; per-block SPDX + provenance metadata; legal review before any Tier-B |
| **Bad exemplars degrade output** (81% BLEU decline precedent) | 🟠 Medium | Quality gate: build-check + UIClip + pairwise MLLM judge; curate down ~20% |
| **Corpus becomes the new house style** | 🟠 Medium | Breadth over depth; rotation; periodic corpus refresh |
| **Cost/latency creep** | 🟢 Low | ~$0.005/build; compact by design |
| **Maintenance burden** (a corpus is a living asset) | 🟠 Medium | Start at Phase 0/1; only scale if measured lift |

---

## 9. Open questions for the team

1. **Do we measure before we build?** I'd propose a baseline: generate 10 sites across 10 categories today, score pairwise visual similarity (CLIP) → that number is our "sameness score" and the thing Phase 0 must move.
2. **Curated vs synthetic corpus** — hand-authored capsules give taste, synthetic gives volume. Phase 0/1 favour hand-authored; Phase 3 needs the synthetic pipeline.
3. **Do we want a user-facing "style picker"?** Lovable shows 3 design previews; Polymet shows 8 variants. Our clarifier already asks questions — showing 3 capsule previews would be a natural extension and offloads uniqueness to user choice.
4. **Screenshot/vision retrieval** — worth it only if we want "upload an inspiration site" UX. Our annotation feature already proves the vision path works.

---

## 10. Appendix — primary sources

**RAG/technique:** RepoCoder (arXiv 2303.12570) · RACG survey (2510.04905) · RACG empirical study (2501.13742, TOSEM) · Effective ICL examples for code (2508.06414) · ICL copy bias (2410.01288) · **SpecifyUI (2509.07334)** · **MMRAG retrieve-and-remix (2601.18759)** · UIClip (2404.12500, UIST) · UISearch (2511.19380) · Design2Code (2403.03163, NAACL) · WebSight (HF, CC-BY-4.0) · UICoder (2406.07739, NAACL) · Screen2Vec (2101.11103) · Rico · MMR (Full Stack Retrieval) · Sub-SA (2407.05693) · k-DPP (ICML 2011) · coverage-based ICL selection (2305.14907)

**Industry:** **Vercel v0 composite model family blog** · v0 + Lovable + Bolt leaked system prompts (x1xhlol/system-prompts-and-models-of-ai-tools, YeeKal/leaked-system-prompts) · Magic Patterns docs (Design Systems / Rules / Skills) + changelog · Subframe docs + design skill · **Onlook source** (`packages/ai/src/prompt/constants/`) · aura.build + Design+Code course + Meng To interview · Polymet docs + YC launch · Mobbin MCP · 21st.dev · Storybook manifests · Midjourney `--sref random` docs

**Design conventions/sourcing:** saaspages.xyz · Landingfolio · Lapa Ninja · Awwwards · Fontpair · Tailark/Magic UI/HyperUI/MVPBlocks/Page UI (MIT) · shadcnblocks license (exclusion) · Tailwind Plus license (exclusion)

**Sameness critiques:** "Why Do AI-Generated Websites All Look Identical?" · "Blame Tailwind's Indigo-500" · Kyle Chayka, "The generic style of AI web design" · "We Don't Want a Beige Internet"
