// RelayMotif (UI-POLISH D2): the login panel's one-shot illustration of the idea. Five facility nodes, four faint
// network links, and one relay arc drawn from a donor node to a receiver node (mr-draw, 1400 ms from 200 ms); nodes
// pop in at 300 / 700 / 1100 ms and a ring pops on the receiver at 1600 ms. It plays once, never loops, carries no
// numbers and no risk colours, and is aria-hidden (pure decoration). Under reduced motion it renders the final frame
// with no animation classes (read once at mount). Props: className.
import { useState, type CSSProperties } from 'react'
import { cn, prefersReducedMotion } from '@/lib/utils'

type Pt = { x: number; y: number; delay: number }

const DONOR: Pt = { x: 48, y: 128, delay: 300 }
const RECEIVER: Pt = { x: 316, y: 112, delay: 1100 }
const NODES: Pt[] = [
  DONOR,
  { x: 122, y: 58, delay: 300 },
  { x: 196, y: 142, delay: 700 },
  { x: 262, y: 44, delay: 700 },
  RECEIVER,
]
const LINKS: [number, number][] = [
  [0, 2],
  [1, 2],
  [1, 3],
  [2, 4],
]
const ARC = `M${DONOR.x} ${DONOR.y} Q ${(DONOR.x + RECEIVER.x) / 2} -8 ${RECEIVER.x} ${RECEIVER.y}`

/** SVG transforms scale around the shape's own centre, not the viewBox origin. */
const popStyle = (delay: number): CSSProperties => ({
  animationDelay: `${delay}ms`,
  transformBox: 'fill-box',
  transformOrigin: 'center',
})

export function RelayMotif({ className }: { className?: string }) {
  const [still] = useState(() => prefersReducedMotion())
  return (
    <svg
      viewBox="0 0 360 180"
      aria-hidden
      focusable="false"
      className={cn('w-full max-w-sm text-white', className)}
      fill="none"
    >
      {LINKS.map(([a, b]) => (
        <line
          key={`${a}-${b}`}
          x1={NODES[a].x}
          y1={NODES[a].y}
          x2={NODES[b].x}
          y2={NODES[b].y}
          stroke="currentColor"
          strokeOpacity={0.18}
          strokeWidth={1}
        />
      ))}
      <path
        d={ARC}
        pathLength={1}
        stroke="currentColor"
        strokeOpacity={0.7}
        strokeWidth={2}
        strokeLinecap="round"
        className={still ? undefined : 'mr-draw'}
        style={{ '--mr-draw-dur': '1400ms', '--mr-draw-delay': '200ms' } as CSSProperties}
      />
      {NODES.map((n) => (
        <circle
          key={`${n.x}-${n.y}`}
          cx={n.x}
          cy={n.y}
          r={5}
          fill="currentColor"
          fillOpacity={0.85}
          className={still ? undefined : 'animate-pop'}
          style={still ? undefined : popStyle(n.delay)}
        />
      ))}
      <circle
        cx={RECEIVER.x}
        cy={RECEIVER.y}
        r={11}
        stroke="currentColor"
        strokeOpacity={0.6}
        strokeWidth={1.5}
        className={still ? undefined : 'animate-pop'}
        style={still ? undefined : popStyle(1600)}
      />
    </svg>
  )
}
