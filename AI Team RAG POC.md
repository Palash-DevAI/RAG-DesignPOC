# PART A — Experiment / POC Report

**Track:** RAG Experiment · **Date:** 20 Aug 2026 · **Branch:** `codegen-agent` (uncommitted)

### 1. Objective

Can retrieving curated design knowledge at build time make a generated app correct **for the kind of app it is**, instead of one look being applied to every request? Concretely: does it stop the builder putting cinematic scroll effects into a CRM?

### 2. What "done" means for this POC

One runnable path, reproducible, behind an off-by-default switch, with old behaviour untouched when the switch is off. Not a production feature.

- **Runnable artifact:** a knowledge module (~960 lines), a demo script, 10 authored knowledge files, a library of 8 reusable animation components
- **Input used:** a plain build request, e.g. *"a CRM for a solar installer to track leads and deals"*, *"a portfolio website for an AI engineer showcasing selected projects and case studies"*
- **Expected output:** a design brief plus an ordered list of sections, handed to the builder in place of the random style-picker; and a working app in a cloud sandbox
- **Repro:** one command prints the old and new briefs side by side. No sandbox or model call needed.

### 3. Approach

- **Four layers of knowledge:** what sections this kind of app needs → how this family should look → which visual frame to use → random choices fill whatever the frame leaves open.
- **Storage:** a small local database with full-text search, rebuilt from plain files in the repo. **No embeddings**: what we search on (category, tone, style) is already structured, so filters beat vector search.
- **Delivery:** one switch, off by default. If the knowledge layer fails, the build falls back to the old behaviour.
- **Second lever, added late on a senior's suggestion:** an animation component library the model can read, plus a prompt section saying they exist. Hypothesis: reading working code beats rebuilding it from a description.
- **Models, libraries, versions:** Claude Opus 5 and Claude Sonnet 5 via AWS Bedrock (Mumbai); Gemini for the lighter engine calls; Python 3.12, Pydantic 2.10.4, SQLite 3.53.3 with full-text search.
- **Key parameters:** category filter first; tone match weighted double; text search over the request's own words; ties broken by priority then at random; step cap 40; output cap 16k tokens; per-call timeout raised from 180s to 360s.
- **Hardware:** a laptop for the engine, cloud sandboxes for the builds.

### 4. What we tried

| # | Architecture decision | Result | Verdict |
|---|---|---|---|
| 1 | Store **descriptions** of designs, not design code | Nothing to embed. Removed the vector-database question entirely | Worked |
| 2 | **No vector search.** Filter on category and tone | Returned the intended frame in every test | Worked |
| 3 | Store **page sections**, not UI components | CRM build produced 4 files matching our 4 written sections | Worked |
| 4 | Separate **what to build** (per app type) from **how it looks** (per family) | 13 files to author instead of 20, no duplication | Worked |
| 5 | Make the wrong choice **impossible, not forbidden**: admin tools get an empty pool of cinematic options | Cinematic directives from the knowledge layer 2 → **0**. The base instruction file still demands one, so this is not yet airtight (see §6) | Partly |
| 6 | Ship behind an **off-by-default switch that fails open** | Switch off, output identical to before. Cannot break a build | Worked |
| 7 | **Give the model a component library to read** | Portfolio used 4 of 8, wrote its own for the gap | Worked |
| 8 | **Describe components in the prompt** so it need not open them | Opened all 8 anyway | **Failed** |
| 9 | Run the heaviest build on the **largest model** | Timed out, 0 files. A faster model did it in 10 steps | **Failed** |

### 5. Results

- **Primary metric:** how many cinematic-scroll directives get issued when someone asks for an admin tool. Terms counted: *scrub, pinned, three.js, parallax, scroll-scrubbed, scene treatment, cinematic, lenis*.
- **Baseline compared against:** the same request with the switch off, where four style choices are picked at random.
- **Number:** baseline issues a cinematic scene and a scroll-scrubbed motion instruction on every CRM request. With retrieval on: **0 cinematic terms, and no scene instruction is issued at all**. Scope: this measures the brief the knowledge layer produces, not the whole instruction set the builder receives (see §6).
- **Delta vs baseline:** 2 wrong instructions → 0.
- **How the metric was measured:** the automated test `test_crm_build_gets_no_scroll_cinema` (in `tests/test_knowledge.py`). It generates the brief for a CRM request and checks each of the eight terms above is absent. A paired control test, `test_landing_page_control_still_gets_cinema`, confirms the cinematic instruction still appears for marketing sites, so the result is not simply "motion switched off everywhere".
- **Secondary metric:** live build success **2 of 3**.
- **Test suite:** 68 tests passing, 20 of them covering this work. Knowledge files validate clean.
- **Evidence, CRM build:** produced a pipeline board, summary row, contacts table and record detail view, matching the four sections we wrote for a CRM. Its own summary cites per-stage totals and full empty, loading and error states, both of which we had written as requirements.
- **Evidence, portfolio build:** 10 steps, 4 files, preview returned HTTP 200. Used 4 of the 8 animation components, mounted smooth scrolling once, and wrote its own scroll-driven case-study scene for the effect the library did not cover. Chose a dark copper-on-midnight theme traceable to an entry in our colour pool. Its build check passed for both browser and server rendering, which is what makes "success" mean the app compiles.

### 6. What did not work

- **The largest model timed out.** After reading a dozen files, its first writing step ran past the 180-second limit and the run was cancelled having produced nothing. Raising the limit to 360 seconds and moving to a faster model fixed it. **The faster model was never retested at the old limit, so model and timeout are confounded and we cannot say which mattered.**
- **Describing the components in the prompt did not stop it reading them.** The prompt said explicitly that opening the files was unnecessary. It opened all eight. That fix failed; the timeout increase is what rescued the run.
- **The step budget was misread mid-run** as nearly exhausted when it was at a quarter. Individual tool calls are not the same as build steps, because the model batches many reads into one step.
- **The builder deleted our reference examples** without being asked, on the first build. The prompt now forbids this. Untested.
- **Our own validator caught a real authoring mistake** on its first run: one frame claimed to support an app type while leaving out two of its required sections.
- **"Cannot regress" was overstated, found on review after submission.** The knowledge layer genuinely cannot offer a cinematic instruction to an admin tool: the pool is empty and an empty list cannot be sampled. But **the shared instruction file still tells every build it must include a scroll-scrubbed scene.** The CRM came out calm because the family's house rules won that contradiction, which is the model choosing a side, not an impossibility. Moving that demand out of the shared file and into the marketing-site rules is designed but not done.
- **Text search was not ranking anything.** The relevance score counted result rows, but the index holds one row per frame, so every match scored 1 and a request echoing six of a frame's tone words ranked the same as one echoing a single word. Now fixed to use proper relevance ranking: the same pair now scores 8.67 against 0.60. Found while explaining the system, not by a test.
- **No design-quality measurement was built.** It is designed and written up, but not implemented.

### 7. Limitations and known gaps

- **Three live builds.** No statistical claim is supported.
- **Visual quality is unmeasured.** This proves output is *appropriate to the app type*, not that anything looks better. "Sites look samey", the problem that started this, remains unmeasured.
- **6 of 10 app types authored.** The other four fall back to a generic default.
- **App type is detected with a hand-written keyword list**, untested on the Hinglish and romanised-Hindi requests the product supports.
- **The question-asking agent is not connected.** We wrote the questions each section needs; they sit unused, so two sources of questions will drift.
- **The index is rebuilt in memory each run.** Fine for 6 frames, unproven beyond.
- **The machine was broken before any of this ran**: the Python environment pointed at an uninstalled version, ~31,000 files were blocked by macOS security after a Slack transfer, and the database credentials matched nothing running. Fixed, but setup is not reproducible.

### 8. Recommendation

**Take forward.**

- **Effort to production-ready: 3 to 4 weeks.** Author the 4 missing app types and 15-20 more frames (1 wk); build the quality measurement (1 wk); connect the question-asking agent (3 d); widen the test set from 5 marketing prompts to 15+ across all app types (3 d); fix the machine setup properly (2 d).
- **What is needed:** a decision on the default build model (the large one timed out, the faster one succeeded); budget for a 15-build benchmark; and an owner for authoring frames, which is design work rather than engineering.

### 9. Open risks and questions

1. **Does this improve quality, or only correctness?** We can prove a CRM no longer gets cinematic scrolling. We cannot prove any site looks better. Quality measurement should come before further investment.
2. **Sameness is still unquantified.** Storing structure could make output converge. We built three safeguards and measured none.
3. **Which model do we standardise on?** The largest failed this request; a faster one finished in 10 steps. No cost or quality comparison run.
4. **Who authors the frames at scale?** Wix ships 800+, Framer 1,000+, aura.build 1,700 templates and 1,400 components. We have 6. That gap is design headcount, not model capability.
5. **Splitting the main instruction file** into a shared core plus per-type additions is designed, not done. Risks dropping a rule that keeps builds working, in a way our 5-prompt test set would not catch.
