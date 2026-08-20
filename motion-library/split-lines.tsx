/**
 * Masked line-by-line headline reveal (GSAP SplitText).
 *
 * The highest-craft-signal text treatment there is: each line rises out from behind
 * a clipping mask rather than simply fading. Use it on the ONE hero headline, not on
 * every heading — repeated, it stops reading as craft and starts reading as a tic.
 *
 * `revert()` in the cleanup is required: SplitText rewrites the DOM, and without it
 * a client-side route change leaves the headline shredded into orphaned spans.
 */
import { useRef } from 'react'
import { gsap } from 'gsap'
import { SplitText } from 'gsap/SplitText'
import { useGSAP } from '@gsap/react'
import { cn } from '#/lib/utils'

type SplitLinesProps = {
  children: React.ReactNode
  className?: string
  /** Delay in seconds — stagger the hero's headline, subhead and CTA with this. */
  delay?: number
  /** 'lines' for headlines, 'words' for short punchy phrases. */
  by?: 'lines' | 'words'
}

export function SplitLines({ children, className, delay = 0, by = 'lines' }: SplitLinesProps) {
  const scope = useRef<HTMLDivElement>(null)

  useGSAP(
    () => {
      if (window.matchMedia('(prefers-reduced-motion: reduce)').matches) return
      gsap.registerPlugin(SplitText)

      const split = new SplitText(scope.current!, {
        type: by,
        linesClass: 'overflow-hidden',
      })
      const targets = by === 'lines' ? split.lines : split.words

      gsap.from(targets, {
        yPercent: 110,
        duration: 1.2,
        delay,
        ease: 'expo.out',
        stagger: 0.06,
      })

      // MUST revert, or the split spans survive navigation and break the layout.
      return () => split.revert()
    },
    { scope, dependencies: [by] },
  )

  return (
    <div ref={scope} className={cn(className)}>
      {children}
    </div>
  )
}
