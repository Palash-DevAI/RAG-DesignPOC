---
parent: web_apps
archetypes:
  - "a sidebar-anchored layout with a sticky rail"
  - "a dense two-pane list/detail split"
  - "a toolbar-over-table layout with inline filters"
  - "a card-summary row above a primary data table"
  - "a kanban-style column board with a detail drawer"
motion_signatures:
  - "sub-200ms state transitions on hover, focus and selection"
  - "optimistic row updates that settle with a brief highlight"
  - "a detail drawer that slides in over the list, never a full page swap"
  - "skeleton rows on load, replaced in place without layout shift"
scene_treatments: []
---

# Web apps — aesthetic policy

This is a tool someone stares at for hours. Density and legibility beat spectacle.
A beautiful admin tool is one where the operator finds the number in one second.

## Motion

**NO scroll cinema.** No pinned scenes, no scrubbed timelines, no three.js stage,
no parallax, no Lenis smooth scroll. Scroll is for reading a list, nothing else.
Motion here exists only to explain a state change: what appeared, what updated,
what is loading. If an animation does not answer one of those questions, delete it.

Use Motion (`motion/react`) for component state. Do not import GSAP ScrollTrigger.

## Layout

- **Tables, not card grids**, for anything countable, sortable or comparable.
  A card grid for 200 records is a failure.
- Put the primary action in a consistent place and keep it there across views.
- Prefer a persistent sidebar or top rail for navigation over a hamburger.
- Information density is a feature. Tight vertical rhythm, `py-2`/`py-3` rows.

## Required states

Every list, table and panel needs all three, and they are part of the build:

1. **Empty** — a new workspace must not look broken. Say what goes here and how to add it.
2. **Loading** — skeleton rows matching final layout, no spinners that never resolve.
3. **Error** — what failed and what to do next.

## Type and colour

- Numbers use `tabular`. Money and counts right-align.
- One accent, reserved for the primary action and the active nav state. Everything
  else is `foreground` / `muted-foreground` / `border`.
- Status uses semantic colour (success/warning/danger) which is SEPARATE from the
  accent and does not count as a second accent hue.
- Base theme: `theme-saas` or `theme-mono`. Dark mode is a legitimate default here.

## Accessibility is not optional in a tool

Every interactive element needs a keyboard path and a visible focus ring. Rows are
navigable. Destructive actions confirm. This is a daily driver.
