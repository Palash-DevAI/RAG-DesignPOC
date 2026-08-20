# Motion Library

Eight animation components written for the RAG Design POC. They are **mirrored here**;
they run inside the TanStack Start boilerplate, which is a separate repository.

## What they are for

The codegen agent used to rebuild scroll and motion wiring from prose in its system
prompt, and burned steps on SSR crashes and missing cleanup. These give it working code
to read and adapt instead. In the portfolio build, the agent imported four of them and
wrote its own component only for the effect the library does not cover.

| Component | Purpose |
|---|---|
| `smooth-scroll` | Lenis root driven off the GSAP ticker, so scrub and scroll share one clock. Mount once |
| `split-lines` | Masked line-by-line headline reveal. For the one hero headline |
| `pinned-scene` | Pins a section for ~3 screen-heights while scroll scrubs media and cross-fades captions |
| `reveal` | Baseline scroll entrance, optional child stagger |
| `parallax` | Multi-speed depth, distance derived from element height |
| `marquee` | Infinite ticker that skews with scroll velocity |
| `magnetic` | Cursor-attracted element, via one reused tween rather than one per mousemove |
| `hover-reveal-list` | Big-type list with a spring-tracked image on hover. For project lists |

## Requirements

They are not standalone. Each expects:

- **React 19** with **TanStack Start** (server-side rendering)
- `gsap` + `@gsap/react`, `lenis`, `motion`, and `three` for the 3D reference route
- **Tailwind CSS v4** with the boilerplate's design tokens (`brand`, `font-display`,
  `shadow-elevated`, and the rest)
- The `#/` import alias mapping to `apps/web/src/`. `cn` is imported from `#/lib/utils`

Dropping these into a project without that setup will not compile. To use them, copy into
`apps/web/src/components/motion/` in the boilerplate.

## Conventions they follow

- **SSR-safe.** Nothing touches `window` at module scope; every instance is created inside
  an effect, because TanStack Start renders on the server first.
- **Reduced motion respected.** Each checks `prefers-reduced-motion` and skips the
  animation rather than hiding the content.
- **Automatic teardown.** GSAP work runs inside `useGSAP` with a scope ref. `split-lines`
  additionally calls `revert()`, without which navigation leaves the headline as orphaned
  spans.

## Status

Typechecked clean. Exercised in one live build (`ok=true`, 10 steps, build green for
client and SSR). Not otherwise tested; no unit tests cover them.
