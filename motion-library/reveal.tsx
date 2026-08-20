/**
 * Scroll-triggered entrance. Wrap any section: it fades and rises into place once,
 * when it enters the viewport.
 *
 * This is the BASELINE reveal — use it on ordinary sections. It is not the
 * "signature" motion of a page; a scrubbed scene (see pinned-scene.tsx) is.
 *
 * `stagger` animates direct children in sequence instead of the wrapper as a whole,
 * which is what you want for card grids and lists.
 */
import { useRef } from 'react'
import { gsap } from 'gsap'
import { ScrollTrigger } from 'gsap/ScrollTrigger'
import { useGSAP } from '@gsap/react'
import { cn } from '#/lib/utils'

type RevealProps = {
  children: React.ReactNode
  className?: string
  /** Animate direct children in sequence. 0.06 tight (text), 0.12 loose (cards). */
  stagger?: number
  /** Travel distance in px. Keep under ~100 — long throws read as cheap. */
  y?: number
  delay?: number
}

export function Reveal({ children, className, stagger, y = 32, delay = 0 }: RevealProps) {
  const scope = useRef<HTMLDivElement>(null)

  useGSAP(
    () => {
      // Reduced motion: show the content, skip the animation. Never hide it.
      if (window.matchMedia('(prefers-reduced-motion: reduce)').matches) return
      gsap.registerPlugin(ScrollTrigger)

      const targets = stagger ? scope.current!.children : scope.current!
      gsap.from(targets, {
        opacity: 0,
        y,
        duration: 0.8,
        delay,
        ease: 'power3.out',
        stagger: stagger ?? 0,
        scrollTrigger: { trigger: scope.current!, start: 'top 85%', once: true },
      })
    },
    { scope },
  )

  return (
    <div ref={scope} className={cn(className)}>
      {children}
    </div>
  )
}
