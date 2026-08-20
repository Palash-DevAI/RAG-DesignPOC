# Design Measurement Harness (Design)

> **Status:** Approved design, ready for implementation planning
> **Date:** 2026-08-20
> **Sequence:** ships **before** [the knowledge layer](2026-08-20-rag-structure-skills-design.md). Measure first, then change, so the change is attributable.
> **Scope:** a new `eval/` harness plus one new dependency. No production code paths change.

---

## 1. Problem

**We have no design-quality metric at all.**

`eval/report.md` measures intent accuracy, question quality, and the clarification gate. `docs/MODAL_CODEGEN_AGENT.md` measures build success, latency, steps, and cache rate. Nothing measures whether the generated site **looks good**, and nothing measures whether two sites **look like each other**.

That matters because the top pain in the knowledge-layer spec is "sites look samey," and we are about to spend weeks on a knowledge layer to fix it. Without an instrument we will ship it and genuinely not know whether it helped.

### 1.1 Two blind spots this closes

1. **Quality is unmeasured.** We are tuning a 459-line taste prompt against nobody's opinion but our own.
2. **The benchmark is five landing pages.** That is why the CRM scroll-cinema bug (knowledge-layer spec §1.1) was invisible. Five of ten sectors have never been built in anger. This harness widens the set to fifteen across all three parents, which closes open question **Q7** as a side effect.

---

## 2. What already exists (do not rebuild)

| Asset | Location | Reuse as |
|---|---|---|
| LLM-judge pattern | `eval/judge.py`, strict JSON schema, fail-open | The shape for the design judge |
| Runner pattern | `eval/run_eval.py`, JSONL to `report.md`, argparse | The shape for `design_bench.py` |
| Live site to capture | `scripts/codegen_smoke.py`, returns `preview_url` | The screenshot target |
| Vision plumbing | `_anthropic_image_blocks()` in `agents/codegen/service.py` | Feeding screenshots to Claude |
| Embeddings | `gateway/model_gateway.py` | The sameness metric |
| Metrics | `scikit-learn` (already a dependency) | Aggregation |

**One new dependency: `playwright`.** Everything else reuses what ships today.

### 2.1 Why a Claude vision judge and not UIClip

[UIClip](https://arxiv.org/abs/2404.12500) is the more rigorous instrument and had the highest agreement with 12 human designers. But `torch` and `transformers` are **commented out** in `requirements.txt` (lines 55-56, kept optional for Prompt Guard). Adding torch plus a model download to measure something we have never measured at all is the wrong first step.

v1 uses a Claude vision judge, which reuses the `anthropic` client and image helpers we already ship. UIClip becomes a v2 calibration option if the judge proves too noisy.

---

## 3. Architecture

```
eval/design_bench.py

  1. PROMPT SET      eval/design_prompts.jsonl  (15 prompts, all 3 parents)
                              │
  2. BUILD           codegen agent → real Modal sandbox → preview_url
                              │
  3. CAPTURE         Playwright, TWO strips per site:
                       normal   (motion on)
                       control  (prefers-reduced-motion: reduce)
                     each = 5 frames at 0 / 25 / 50 / 75 / 100 % scroll
                              │
  4. SCORE           motion    = distance(normal strip, control strip)
                     quality   = Claude vision judge, 0-1 rubric
                     sameness  = describe → embed → pairwise cosine
                              │
  5. REPORT          eval/design_report.md
```

---

## 4. The prompt set

`eval/design_prompts.jsonl`, mirroring `eval/dataset.jsonl`.

Fifteen prompts, distributed to match where traffic actually lands **and** to cover the sectors that have never been measured:

| Parent | Count | Sectors covered |
|---|---|---|
| `websites` | 9 | `landing_page` ×3, `startup_homepage` ×1, `portfolio` ×2, `personal_brand` ×1, `blog_content_hub` ×2 |
| `web_apps` | 4 | `internal_admin_crud` ×1, `crm` ×2, `booking_scheduling` ×1 |
| `ecommerce` | 2 | `ecommerce_india` ×2 |

Nine of the ten sectors are covered. `other` is excluded deliberately: it is the catch-all, so it has no stable expectation to measure against.

Each record:

```json
{
  "id": "portfolio-photographer",
  "prompt": "a portfolio site for a wedding photographer in Goa",
  "sector": "portfolio",
  "parent": "websites",
  "expect_motion": "high",
  "pair_group": "portfolio"
}
```

- `expect_motion` is `high` for `websites` and `ecommerce`, **`low` for `web_apps`**. This is the CRM bug encoded as an expectation.
- `pair_group` marks prompts that share a sector but have deliberately **different briefs** (a wedding photographer and a data scientist are both portfolios). Sameness is only meaningful across genuinely different briefs; two near-identical prompts *should* produce similar sites.

Three pair groups minimum: `portfolio`, `crm`, `ecommerce_india`.

---

## 5. Capture

Playwright, Chromium, deterministic settle.

| Parameter | Value | Why |
|---|---|---|
| Viewport | 1440 × 900 | Desktop is where the motion work shows |
| Scroll positions | 0, 25, 50, 75, 100 % | The strip |
| Load wait | `networkidle`, then 2000 ms | Fonts, images, and the hero entrance timeline all need to finish |
| Per-scroll settle | 1200 ms | **Lenis lerps.** Scroll position is not final the instant we set it |
| Control strip | context option `reducedMotion: "reduce"` | See §6.1 |
| Output | PNG per frame, plus one full-page PNG for the judge | |

**The Lenis settle is not optional.** The boilerplate drives smooth scroll through GSAP's ticker, so a screenshot taken immediately after a scroll command captures a mid-lerp frame and the strip becomes noise.

### 5.1 Determinism: seed the art direction

`_design_direction()` in `agents/codegen/service.py:287` samples four axes with `random.choice()` on every fresh BUILD. **Two runs of the same prompt therefore produce different sites by design.** That is correct for production and fatal for a baseline.

**Add an optional seed** threaded from the benchmark into the sampler. Benchmark runs pass a fixed seed; production passes none and keeps today's behavior. Without this, every metric moves run to run and no before/after comparison means anything.

---

## 6. The three metrics

### 6.1 Motion presence

**Primary definition:**

```
motion_score = mean_frame_distance(strip_normal, strip_reduced)
```

Capture the same five scroll positions twice, once normally and once with `prefers-reduced-motion: reduce`. The boilerplate honors that flag: `zzbottle.tsx` and the Lenis root both bail out early on it. So the control strip is the same page with animation removed, and the difference between the strips is **motion attributable to animation**.

**Why not just measure change within one strip:** a tall page with different content at each scroll depth shows a large within-strip delta while animating nothing at all. That would score a static long page as highly animated. The control strip is what separates content change from motion.

**Frame distance:** downscale each frame to 256 px wide, greyscale, mean absolute pixel difference, normalized to 0-1. Downscaling suppresses antialiasing and image-decode noise.

**Expectations:**

| Parent | Expected | Meaning |
|---|---|---|
| `websites`, `ecommerce` | high | The scroll-cinema mandate actually fired |
| `web_apps` | **low** | A CRM should be calm. **This is the regression test for the bug.** |

### 6.2 Design quality

Claude vision judge over the full-page screenshot plus the original prompt. Strict JSON schema and fail-open, exactly like `eval/judge.py`.

Rubric, each scored 0.0 to 1.0:

| Dimension | Asks |
|---|---|
| `typography` | Real hierarchy, considered scale, display face used with intent |
| `palette` | One accent, disciplined, derived from the brief, semantic tokens |
| `composition` | Varied section types, deliberate spacing, not stacked identical rows |
| `motion_craft` | One timing language, restraint over volume (judged from the strip) |
| `copy` | Specific and real, not lorem, not generic filler |

Plus a **slop checklist** returning booleans, mirrored from the banned list already in `codegen.tanstack.v1.md` so the metric measures what the prompt actually asks for: indigo-to-purple AI gradient, three identical icon cards as the whole page, everything centered, uniform radius everywhere, hard-coded colors, banned display fonts.

**Report this as a delta, never as an absolute.** An LLM scoring aesthetics is defensible for tracking change over time and weak as an external claim.

### 6.3 Sameness

For each site: the VLM writes a structured description (layout archetype, palette, section sequence, motion signature). Embed the descriptions with the existing embedding model. Within each `pair_group`, take pairwise cosine similarity.

```
sameness(group) = mean pairwise cosine similarity of descriptions
```

**High similarity means converging**, which is the pain we are trying to fix. This is the single number the knowledge layer has to move.

Describing then embedding, rather than embedding pixels with CLIP, avoids torch entirely, reuses the gateway, and leaves a human-auditable text trail. That last property matters for a number the team is going to argue about.

---

## 7. Report

`eval/design_report.md`, same shape as `eval/report.md`.

```markdown
# N0 Design Report
Runs: 15  ·  seed: 1337  ·  model: claude-sonnet-4-6  ·  date

## Motion presence
| sector | expect | motion | verdict |
| crm    | low    | 0.41   | ⚠ FAIL  |

## Design quality (mean 0-1)
typography 0.00 · palette 0.00 · composition 0.00 · motion_craft 0.00 · copy 0.00
Slop tells found: N of 15

## Sameness (lower is better)
| group | pairs | mean cosine |
```

The `crm` row failing on day one is the point. It documents the bug with a number before we fix it.

---

## 8. Failure behavior

Fail-open, matching the house pattern.

| Condition | Behavior |
|---|---|
| Build fails | Record `ok: false`, skip capture, continue |
| Screenshot times out | Record null metrics for that site, continue |
| Judge errors | Empty scores for that site, continue (as `judge.py` does today) |
| Playwright not installed | Clear message with the install command, exit non-zero |

The harness must always produce a report, even a partial one.

---

## 9. Cost

| Item | Estimate |
|---|---|
| 15 live builds at ~2 min | ~30 min wall clock |
| Sandboxes | 15 provisions, terminated after capture |
| Screenshots | 15 × 2 strips × 5 frames + 15 full-page = 165 PNGs |
| Judge calls | 15 vision calls, plus 15 description calls |

**This is a weekly baseline, not a per-commit gate.** It is far too slow and too expensive for CI.

---

## 10. Testing

The harness itself needs tests that do not hit the network, matching the existing suite constraint.

| Test | Asserts |
|---|---|
| Frame distance | Two identical images score 0.0; an image against its inverse scores near 1.0 |
| Strip comparison | A synthetic pair of strips produces the expected motion score |
| Prompt set schema | All 15 records parse; every `sector` exists in `SECTOR_SPECS`; every `parent` matches `category_of(sector)` |
| Pair groups | Every `pair_group` has at least 2 members |
| Seed determinism | `_design_direction(seed=N)` returns identical output across calls |
| Judge fail-open | A raised exception yields empty scores, not a crash |
| Report renders | A fixture of results produces valid markdown with no missing sections |

---

## 11. Out of scope for v1

- **UIClip.** Deferred until the judge proves too noisy. Would require uncommenting torch.
- **Mobile viewport capture.** Desktop only for the baseline.
- **Per-commit CI.** Too slow and too expensive.
- **Accessibility scoring.** Real and worth doing, but a separate instrument.
- **Video capture.** The strip is a cheap proxy; true motion-quality assessment is a v2 problem.
- **Any production code change** except the `_design_direction()` seed parameter, which is additive and defaults to today's behavior.

### v2 candidates

- UIClip for calibration against human designers
- Widen to 30+ prompts if the number needs to be externally defensible
- Mobile strips
- Per-section scoring rather than whole-page

---

## 12. File layout

```
eval/
├── design_bench.py        # runner: build → capture → score → report
├── design_prompts.jsonl   # the 15-prompt set
├── design_judge.py        # Claude vision judge (mirrors judge.py)
├── capture.py             # Playwright strips + frame distance
└── design_report.md       # generated output

tests/
└── test_design_bench.py   # network-free unit tests per §10
```

Touched outside `eval/`: `agents/codegen/service.py` for the seed parameter only, and `requirements.txt` for `playwright`.

---

## 13. Sequencing

1. **This harness.** Capture a baseline on today's output.
2. **Vendor 15-25 motion primitives** from MIT-licensed libraries (Magic UI, Motion Primitives, Aceternity) into the boilerplate as reference routes, extending the `zzmotion.tsx` / `zzbottle.tsx` pattern. Re-measure.
3. **The knowledge layer** (structure JSON, skill packs, templates). Re-measure.

Each step is then attributable to a number rather than an impression.
