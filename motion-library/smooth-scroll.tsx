/**
 * Lenis smooth-scroll root. Mount ONCE in `__root.tsx`, wrapping the app.
 *
 * Driven from GSAP's ticker so Lenis and ScrollTrigger share one clock — without
 * this, scrubbed timelines drift from the scroll position and feel rubbery.
 *
 * CLIENT-ONLY: the Lenis instance is created inside an effect, never at module
 * scope, or TanStack Start's SSR pass crashes on `window`.
 */
import { useEffect, useRef } from 'react'
import { gsap } from 'gsap'
import { ScrollTrigger } from 'gsap/ScrollTrigger'
import { ReactLenis } from 'lenis/react'
import type { LenisRef } from 'lenis/react'

export function SmoothScroll({ children }: { children: React.ReactNode }) {
  const lenisRef = useRef<LenisRef>(null)

  useEffect(() => {
    if (window.matchMedia('(prefers-reduced-motion: reduce)').matches) return
    gsap.registerPlugin(ScrollTrigger)

    const update = (time: number) => lenisRef.current?.lenis?.raf(time * 1000)
    gsap.ticker.add(update)
    gsap.ticker.lagSmoothing(0)
    lenisRef.current?.lenis?.on('scroll', ScrollTrigger.update)

    return () => {
      gsap.ticker.remove(update)
    }
  }, [])

  return (
    <ReactLenis root options={{ autoRaf: false }} ref={lenisRef}>
      {children}
    </ReactLenis>
  )
}
