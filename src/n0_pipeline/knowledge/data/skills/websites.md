---
parent: websites
archetypes:
  - "a 60/40 asymmetric split: a fixed text column beside a full-height image column bleeding off the viewport edge; nav sits inline within the text column, not floating"
  - "a 12-column magazine grid where images span irregular widths (5, 7, or 12 columns) per section, never a uniform 3-up grid, cropped to varied aspect ratios; nav is a plain inline text row at the top, no background or border"
  - "a single centered column capped near 65ch, oversized display type as the primary visual weight, images appear singly and full-width between text blocks rather than in a grid; nav is 2-3 plain text links, no background"
  - "a bento grid with deliberately mismatched cell sizes (2x2, 1x2, 2x1) so no two tiles share dimensions, each image fills its tile with object-cover; nav is a top-left wordmark plus one right-aligned CTA button, no link list"
  - "each section is full-viewport height with full-bleed background media, content overlaid and vertically centered; nav is a slim semi-transparent bar that only appears after the first scroll, hidden at the very top"
  - "at least one section scrolls horizontally with snap points instead of stacking vertically, images in a single scrolling row at consistent height but varied width; nav stays fixed top while that section pans sideways"
  - "cards physically overlap with z-index stacking and offset positioning, not a clean grid gap, each casting a distinct shadow to read as its own depth layer; nav is a rounded pill floating bottom-center, not top"
  - "type is the dominant element at 2-3x normal hero scale, images are small and secondary, laid out inline within text rather than as hero backgrounds; nav is plain underlined text links, deliberately unstyled"
  - "a persistent left sidebar (roughly 20% width) holds nav plus a portrait or logo, main content scrolls independently in the remaining space; this is the one archetype where nav is a vertical rail, not a horizontal bar"
  - "section boundaries are diagonal or skewed via clip-path instead of straight horizontal lines, images cropped to match the skewed boundary; nav is a standard horizontal bar sitting inside the first skewed section, not above it"
motion_signatures:
  - "a pinned hero scene where scroll scrubs through 3 caption chapters over full-bleed media"
  - "a pinned chapter scene where the media pans and zooms under scroll control"
  - "a three.js stage whose SUBJECT-shaped object rotates/transforms with scroll progress"
  - "a three.js particle field that drifts and forms around the subject as you scroll"
  - "a scroll-scrubbed full-bleed image zoom (scale 1.15 → 1 under scrub)"
  - "sticky stacked cards that scale and dim as they pile"
  - "multi-speed parallax layers on scroll"
  - "a full-bleed clip-path expansion on scroll"
  - "a section-boundary theme inversion (colors flip as you cross)"
  - "a marquee/ticker with scroll-velocity skew"
scene_treatments:
  - "center the subject OBJECT in the viewport with text columns flanking left and right that swap as scroll chapters"
  - "let the subject object travel across the viewport between text blocks as the user scrolls"
  - "pin the subject full-bleed with frosted-glass copy panels sliding over it"
  - "open on an extreme close-up of the subject, pulling back to reveal the full scene on scroll"
  - "have the subject assemble from parts (or split apart into an exploded view) across scroll chapters"
  - "orbit the camera slowly around the subject while spec callouts fade in at anchor points"
---

# Websites — aesthetic policy

This page has seconds to be memorable. A static page is a failure; so is a showreel
of twelve effects. The recurring winner is ~4 motion patterns, ONE timing language,
60fps everywhere.

## Motion

**Every build ships at least ONE scroll-scrubbed scene.** Scroll position drives the
animation 1:1 (`scrub`), rather than merely triggering it. Build it from a pinned
chapter scene or a three.js scroll stage.

**The scene stars the subject.** Whatever the site is about must BE the thing on
screen — never a generic floating shape. The test: could a viewer tell what the site
sells from the scene alone?

Supporting cast, pick 2 to 4: Lenis smooth scroll (almost always), GSAP SplitText
masked line reveals on the hero headline, multi-speed parallax, sticky stacked cards,
marquee with velocity skew, spring micro-interactions via Motion.

**Division of labour:** GSAP owns scroll cinema, timelines and text splitting. Motion
(`motion/react`) owns component state: springs, presence, layout morphs. Never animate
the same property with both.

## Timing system, defined before you animate

- **Easing** — one family: `power3.out` entrances, `power2.inOut` transitions, `expo.out` large travel.
- **Duration** — `0.4s` micro, `0.8s` reveals, `1.2s` hero.
- **Stagger** — `0.06s` tight (chars/lines), `0.12s` loose (cards).
- **Distance** — never translate more than ~100px on a reveal. Opacity always pairs with a transform.

## Layout and type

- Compose a complete page: refined nav, a strong hero, several DISTINCT section types, a footer.
- Vary section shapes. Never stack identical rows.
- `font-display` on every heading. Hero `text-5xl sm:text-7xl`. Sections `text-3xl sm:text-5xl`.
- One accent hue, derived from the brief. Semantic tokens only.

## Banned

Symmetric three-equal-icon-card rows as the whole page. Edge-to-edge sticky navbars.
Indigo→blue→purple AI gradients. Hard-coded colours. Inter/Roboto/Arial as display.
Fake preloaders. Uniform radius on everything.
