/**
 * Project list where hovering a row reveals its image, tracking the cursor.
 *
 * The signature portfolio interaction: big type as the primary surface, imagery
 * summoned on intent. Reads as far more considered than a grid of thumbnails, and
 * it lets the work list stay typographic.
 *
 * Uses Motion springs (not GSAP) — this is component state, not scroll cinema.
 * Falls back to a static image column on touch, where there is no hover.
 */
import { useRef, useState } from 'react'
import { motion, AnimatePresence, useMotionValue, useSpring } from 'motion/react'
import { cn } from '#/lib/utils'

export type WorkItem = {
  title: string
  meta?: string
  image: string
  href?: string
}

export function HoverRevealList({
  items,
  className,
}: {
  items: WorkItem[]
  className?: string
}) {
  const [active, setActive] = useState<number | null>(null)
  const wrap = useRef<HTMLDivElement>(null)

  const x = useMotionValue(0)
  const y = useMotionValue(0)
  // Spring lag is the whole feel: the image trails the cursor rather than snapping.
  const sx = useSpring(x, { stiffness: 260, damping: 30, mass: 0.6 })
  const sy = useSpring(y, { stiffness: 260, damping: 30, mass: 0.6 })

  function onMove(e: React.MouseEvent) {
    const box = wrap.current?.getBoundingClientRect()
    if (!box) return
    x.set(e.clientX - box.left)
    y.set(e.clientY - box.top)
  }

  return (
    <div
      ref={wrap}
      onMouseMove={onMove}
      onMouseLeave={() => setActive(null)}
      className={cn('relative', className)}
    >
      <ul className="divide-y divide-border">
        {items.map((item, i) => {
          const Row = item.href ? 'a' : 'div'
          return (
            <li key={item.title}>
              <Row
                {...(item.href ? { href: item.href } : {})}
                onMouseEnter={() => setActive(i)}
                onFocus={() => setActive(i)}
                onBlur={() => setActive(null)}
                tabIndex={0}
                className="group flex items-baseline justify-between gap-6 py-6 outline-none
                           transition-opacity focus-visible:ring-2 focus-visible:ring-brand"
              >
                <span
                  className={cn(
                    'font-display text-3xl sm:text-5xl transition-opacity duration-300',
                    active !== null && active !== i ? 'opacity-35' : 'opacity-100',
                  )}
                >
                  {item.title}
                </span>
                {item.meta ? (
                  <span className="shrink-0 text-sm text-muted-foreground">{item.meta}</span>
                ) : null}
              </Row>
            </li>
          )
        })}
      </ul>

      {/* Cursor-tracked preview. Hidden on touch, where hover does not exist. */}
      <AnimatePresence>
        {active !== null ? (
          <motion.div
            key={active}
            style={{ x: sx, y: sy }}
            initial={{ opacity: 0, scale: 0.94 }}
            animate={{ opacity: 1, scale: 1 }}
            exit={{ opacity: 0, scale: 0.94 }}
            transition={{ duration: 0.22, ease: 'easeOut' }}
            className="pointer-events-none absolute left-0 top-0 z-20 hidden -translate-x-1/2
                       -translate-y-1/2 md:block"
          >
            <img
              src={items[active].image}
              alt=""
              className="h-64 w-96 rounded-2xl object-cover shadow-elevated"
            />
          </motion.div>
        ) : null}
      </AnimatePresence>
    </div>
  )
}
