# Finding: Typography Has a 4-Bucket Ceiling, and Body Text Has None

> **Status:** measured finding, not yet acted on
> **Date:** 2026-08-21
> **Prompted by:** reviewing a teammate's independent RAG design research
> (`DESIGN_RAG_RESEARCH.md`), which argues the boilerplate's components become the
> statistical centre of every generation. Typography was the axis most likely to be
> dominant, since the codegen prompt itself calls it "80% of the look" — this is the
> test of that hypothesis.
> **Reproduce:** `PYTHONPATH=src python -m scripts.probes.font_probe_within_prompt` ·
> `PYTHONPATH=src python -m scripts.probes.font_probe_cross_sector`

---

## Question

Typography is never specified in our design brief (`compose_direction`) — the codegen
model infers a theme preset from the request while writing code. Two questions:

1. Given the *same* request, how much does the model's typographic choice vary?
2. Given *different* requests (different sector, different tone), how much of the
   catalogue actually gets used?

## Method

Both probes isolate the decision from the rest of a build: real prompt → real
retrieval (`compose_direction`, so the art direction genuinely varies per call) →
the real build model (`claude-sonnet-5`), asked only to pick a preset and fonts from
what the boilerplate actually offers, with nothing else to think about.

**This is a proxy, not a live build.** In a real build the model chooses a theme
while also juggling imports, SSR constraints and component APIs. Treat the spread
found here as an **optimistic upper bound** — a real build is not expected to be
more varied than this, only possibly less.

The boilerplate offers 5 presets and 6 loaded fonts:

```
theme-saas       -> Space Grotesk       theme-organic  -> Fraunces
theme-midnight   -> Space Grotesk       theme-mono     -> Syne
theme-editorial  -> Fraunces
--font-body is 'Plus Jakarta Sans' everywhere — no preset overrides it.
Instrument Serif and JetBrains Mono are loaded but bound to no preset's display slot.
```

## Result 1 — within one prompt: zero variance

8 runs of one prompt (*"a beautiful photo gallery website … parallax and
animations"*), art direction recomposed fresh each time:

| Run | Preset | Dark | Display | Body |
|---|---|---|---|---|
| 1–8 | `theme-editorial` (8/8) | 6 dark / 2 light | `Fraunces` (8/8) | `Plus Jakarta Sans` (8/8) |

The art direction block genuinely differed every run — archetype, palette, motion
and scene all rolled. **It made no difference to the typographic choice.** The
model is not sampling here; it is classifying, deterministically.

## Result 2 — across 8 different requests: 4 buckets, cleanly separated

8 distinct requests spanning sector and tone (law firm, fintech SaaS, artisan
bakery, streetwear brand, yoga studio, solar CRM, kids' education, plus the
original photo gallery), 2 runs each:

| Request | Preset | Display |
|---|---|---|
| photo gallery | `theme-editorial` | Fraunces |
| law firm | `theme-editorial` | Fraunces |
| fintech SaaS | `theme-saas` | Space Grotesk |
| **solar CRM** | `theme-saas` | Space Grotesk |
| **artisan bakery** | `theme-organic` | Fraunces |
| **yoga studio** | `theme-organic` | Fraunces |
| streetwear brand | `theme-mono` | Syne |
| kids' education | `theme-mono` | Syne |

Every one of the 16 calls agreed with its own repeat run (23/23 across both
probes). `theme-midnight` was never chosen by any of the 8 requests.

**Bolded pairs matter most:** fintech SaaS and a solar-installer CRM are different
businesses that landed on the identical identity — same preset, same display font,
same body font, only the light/dark bit differed. Same for the bakery and the yoga
studio. The classifier is coherent (it reads tone correctly — trustworthy → serif,
edgy → geometric) but coarser than the number of distinct businesses that will hit
it.

**Body font had zero variance across all 16 calls, for a structural reason**: there
is exactly one `--font-body` definition in `styles.css`. No amount of model
judgement can vary it, because there is nothing to select between.

## Interpretation

- **Not a "the model defaults to the median" problem in the usual sense.** The
  model is making a real, tone-appropriate classification each time — it just has
  only 4 effective buckets to land in (of 5 presets; `theme-midnight` never won),
  and more than 4 kinds of business will use this system.
- **This axis is untouched by the retrieval work done so far.** BM25/semantic
  template matching, the skill packs, and the random design-direction pools all
  operate on layout, motion, palette and scene — never on typography, which the
  model infers independently from the request text and appears to infer the same
  way every time for a given tone.
- **Body font is the sharper problem**: it is not merely low-variance, it is fixed.
  Every site this system has ever generated sets body copy in Plus Jakarta Sans.
- Given the codegen prompt's own claim that typography is "80% of the look," this
  is plausibly the single largest unaddressed sameness lever in the system —
  larger than anything the knowledge-layer work so far has touched.

## Caveats

- n = 15–23 calls, one model (`claude-sonnet-5`), one probe format. Not a live
  build; §"Method" above states why that likely doesn't change the *shape* of the
  finding but could shift specifics.
- Reasoning about "which axis dominates" (typography vs. layout vs. motion) is
  inference from the codegen prompt's own claim, not independently measured. The
  design-measurement harness (`docs/superpowers/specs/2026-08-20-design-measurement
  -harness-design.md`) would settle this rather than infer it.
- Bucket boundaries (which requests land where) were only sampled at 8 points;
  the *existence* of clean, narrow buckets is the robust part of this finding, the
  exact boundaries are not.

## Implication

Raises the question the team was about to design toward anyway: a typography (and
palette) **capsule** — a curated, bound `(display, body, scale)` pairing supplied as
an exact value in the brief, rather than left for the model to infer from tone.
This finding is the evidence that motivates prioritising that axis: unlike layout
or motion, which already have some retrieval-driven variance, typography currently
has almost none, and body text has none at all.

Not yet decided: whether capsules bind to sector (as skill packs do) or sit
orthogonal to it, how many fonts to add to the boilerplate vs. first fully exploit
the 6 already loaded, and who curates the pairings. See the capsule-set design
discussion following this finding.
