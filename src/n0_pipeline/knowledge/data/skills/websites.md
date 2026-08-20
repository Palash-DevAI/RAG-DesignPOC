---
parent: websites
archetypes:
  - "an asymmetric split-screen layout"
  - "an editorial, magazine-style grid"
  - "a centered big-type minimal layout"
  - "a bento-box modular grid"
  - "a full-bleed cinematic hero with layered sections"
  - "a horizontal-scroll / sideways-panning section"
  - "overlapping, layered cards with real depth"
  - "an oversized-typography, brutalist-leaning layout"
  - "a sidebar-anchored layout with a sticky rail"
  - "diagonal / skewed section dividers"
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
