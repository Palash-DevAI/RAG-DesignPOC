/**
 * Multi-speed parallax. Wrap an image or block and give it a speed relative to
 * normal scroll: below 1 lags behind (feels distant), above 1 runs ahead.
 *
 * Layer two or three at different speeds to build depth. Keep speeds within roughly
 * 0.8-1.2 — anything stronger reads as a glitch rather than depth, and detaches the
 * element from the copy it belongs to.
 */
import { useRef } from 'react'
import { gsap } from 'gsap'
import { ScrollTrigger } from 'gsap/ScrollTrigger'
import { useGSAP } from '@gsap/react'
import { cn } from '#/lib/utils'

export function Parallax({
  children,
  className,
  speed = 0.85,
}: {
  children: React.ReactNode
  className?: string
  speed?: number
}) {
  const scope = useRef<HTMLDivElement>(null)

  useGSAP(
    () => {
      if (window.matchMedia('(prefers-reduced-motion: reduce)').matches) return
      gsap.registerPlugin(ScrollTrigger)

      // Distance is derived from the element's own height, so the effect is
      // consistent whether it wraps a thumbnail or a full-bleed image.
      const shift = scope.current!.offsetHeight * (1 - speed)

      gsap.fromTo(
        scope.current!,
        { y: -shift },
        {
          y: shift,
          ease: 'none',
          scrollTrigger: {
            trigger: scope.current!,
            start: 'top bottom',
            end: 'bottom top',
            scrub: true,
          },
        },
      )
    },
    { scope, dependencies: [speed] },
  )

  return (
    <div ref={scope} className={cn('will-change-transform', className)}>
      {children}
    </div>
  )
}
