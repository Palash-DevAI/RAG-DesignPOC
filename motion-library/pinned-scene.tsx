/**
 * Scroll-scrubbed pinned chapter scene — the signature moment of a page.
 *
 * The section pins for a few screen-heights while scroll position DRIVES the
 * timeline 1:1 (`scrub`), instead of merely triggering it. Media scales and pans
 * while caption "chapters" cross-fade through in sequence.
 *
 * This is the difference between a good site and a memorable one. Ship exactly one.
 *
 *   <PinnedScene
 *     media={<img src={hero} className="h-full w-full object-cover" />}
 *     chapters={[
 *       { title: 'Shot on location', body: 'Available light, no rig.' },
 *       { title: 'Two hundred frames', body: 'Twelve made the cut.' },
 *     ]}
 *   />
 *
 * The media should BE the subject of the page. A generic gradient here is a miss.
 */
import { useRef } from 'react'
import { gsap } from 'gsap'
import { ScrollTrigger } from 'gsap/ScrollTrigger'
import { useGSAP } from '@gsap/react'
import { cn } from '#/lib/utils'

export type Chapter = { title: string; body?: string }

type PinnedSceneProps = {
  media: React.ReactNode
  chapters: Chapter[]
  className?: string
  /** Scroll distance the pin lasts. 300% ≈ three screen-heights. */
  distance?: string
}

export function PinnedScene({
  media,
  chapters,
  className,
  distance = '+=300%',
}: PinnedSceneProps) {
  const scope = useRef<HTMLElement>(null)

  useGSAP(
    () => {
      // Reduced motion: no pin, no scrub. The section still reads top to bottom
      // because the chapters are in the DOM — we only drop the choreography.
      if (window.matchMedia('(prefers-reduced-motion: reduce)').matches) return
      gsap.registerPlugin(ScrollTrigger)

      const root = scope.current!
      const caps = gsap.utils.toArray<HTMLElement>('[data-chapter]', root)

      const tl = gsap.timeline({
        scrollTrigger: {
          trigger: root,
          start: 'top top',
          end: distance,
          scrub: 1,
          pin: true,
          anticipatePin: 1,
        },
      })

      // ease 'none' on scrubbed tweens: the scroll IS the easing.
      tl.fromTo(
        '[data-scene-media]',
        { scale: 1.18 },
        { scale: 1, ease: 'none', duration: caps.length || 1 },
        0,
      )

      caps.forEach((cap, i) => {
        tl.fromTo(cap, { autoAlpha: 0, y: 24 }, { autoAlpha: 1, y: 0, duration: 0.4 }, i)
        if (i < caps.length - 1) {
          tl.to(cap, { autoAlpha: 0, y: -24, duration: 0.4 }, i + 0.6)
        }
      })
    },
    { scope, dependencies: [chapters.length, distance] },
  )

  return (
    <section ref={scope} className={cn('relative h-dvh overflow-hidden', className)}>
      <div data-scene-media className="absolute inset-0">
        {media}
      </div>
      {/* Scrim keeps caption text legible over any media. */}
      <div className="absolute inset-0 bg-gradient-to-t from-background/85 via-background/30 to-transparent" />

      <div className="relative z-10 flex h-full items-end p-8 sm:p-16">
        <div className="relative h-40 w-full max-w-xl">
          {chapters.map((c, i) => (
            <div key={i} data-chapter className="absolute inset-0 invisible">
              <h3 className="font-display text-3xl sm:text-5xl">{c.title}</h3>
              {c.body ? (
                <p className="mt-3 text-lg text-muted-foreground leading-relaxed">{c.body}</p>
              ) : null}
            </div>
          ))}
        </div>
      </div>
    </section>
  )
}
