/**
 * Infinite marquee whose skew reacts to scroll velocity.
 *
 * The velocity skew is what separates this from a CSS ticker: scroll fast and the
 * strip leans and speeds up, then settles. Good for a services strip, client names,
 * or a repeated statement between sections.
 *
 * Content is rendered twice so the loop has no seam.
 */
import { useRef } from 'react'
import { gsap } from 'gsap'
import { ScrollTrigger } from 'gsap/ScrollTrigger'
import { useGSAP } from '@gsap/react'
import { cn } from '#/lib/utils'

export function Marquee({
  children,
  className,
  /** Seconds for one full pass. Higher is slower. */
  duration = 24,
  reverse = false,
}: {
  children: React.ReactNode
  className?: string
  duration?: number
  reverse?: boolean
}) {
  const scope = useRef<HTMLDivElement>(null)

  useGSAP(
    () => {
      if (window.matchMedia('(prefers-reduced-motion: reduce)').matches) return
      gsap.registerPlugin(ScrollTrigger)

      const track = scope.current!.querySelector('[data-track]') as HTMLElement
      const loop = gsap.to(track, {
        xPercent: reverse ? 50 : -50,
        duration,
        ease: 'none',
        repeat: -1,
      })

      const st = ScrollTrigger.create({
        trigger: scope.current!,
        onUpdate: (self) => {
          const v = gsap.utils.clamp(-12, 12, self.getVelocity() / 220)
          gsap.to(track, { skewX: v, duration: 0.4, ease: 'power2.out', overwrite: 'auto' })
          // Nudge playback rate with scroll direction so it feels driven, not decorative.
          loop.timeScale(gsap.utils.clamp(0.4, 3, 1 + Math.abs(v) / 8))
        },
      })

      return () => {
        st.kill()
        loop.kill()
      }
    },
    { scope, dependencies: [duration, reverse] },
  )

  return (
    <div ref={scope} className={cn('overflow-hidden', className)}>
      <div data-track className="flex w-max will-change-transform">
        <div className="flex shrink-0 items-center">{children}</div>
        <div className="flex shrink-0 items-center" aria-hidden="true">
          {children}
        </div>
      </div>
    </div>
  )
}
