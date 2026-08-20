/**
 * Magnetic hover — the element leans toward the cursor within its radius.
 *
 * Uses `gsap.quickTo` rather than a tween per mousemove: quickTo reuses one tween
 * and writes to it, so this stays smooth at 60fps instead of allocating on every
 * pointer event. Wrap a primary CTA. One or two per page, never every button.
 */
import { useRef } from 'react'
import { gsap } from 'gsap'
import { useGSAP } from '@gsap/react'
import { cn } from '#/lib/utils'

export function Magnetic({
  children,
  className,
  /** How far the element travels toward the cursor, in px. */
  strength = 0.35,
}: {
  children: React.ReactNode
  className?: string
  strength?: number
}) {
  const scope = useRef<HTMLDivElement>(null)

  useGSAP(
    () => {
      if (window.matchMedia('(prefers-reduced-motion: reduce)').matches) return
      const el = scope.current!
      const xTo = gsap.quickTo(el, 'x', { duration: 0.5, ease: 'power3.out' })
      const yTo = gsap.quickTo(el, 'y', { duration: 0.5, ease: 'power3.out' })

      function move(e: MouseEvent) {
        const r = el.getBoundingClientRect()
        xTo((e.clientX - (r.left + r.width / 2)) * strength)
        yTo((e.clientY - (r.top + r.height / 2)) * strength)
      }
      function reset() {
        xTo(0)
        yTo(0)
      }

      el.addEventListener('mousemove', move)
      el.addEventListener('mouseleave', reset)
      return () => {
        el.removeEventListener('mousemove', move)
        el.removeEventListener('mouseleave', reset)
      }
    },
    { scope, dependencies: [strength] },
  )

  return (
    <div ref={scope} className={cn('inline-block will-change-transform', className)}>
      {children}
    </div>
  )
}
