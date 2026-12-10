// Skeleton loaders. Skeleton: a shimmering block (size it with className; .mr-skeleton, flat under reduced
// motion). SkeletonText: `lines` text bars. SkeletonTable: `rows` x `cols` placeholder table. These are
// aria-hidden; pair with an sr-only "Loading" if needed.
// MapLoading({ height, label }): the map's loading state (role="status", shimmer, a map icon and the label). It
// never draws placeholder dots, because their positions would be fake.
import { MapPinned } from 'lucide-react'
import { cn } from '@/lib/utils'

export function Skeleton({ className }: { className?: string }) {
  return <div aria-hidden className={cn('mr-skeleton rounded-md', className)} />
}

export function MapLoading({
  height,
  label,
  className,
}: {
  height: number | string
  label: string
  className?: string
}) {
  return (
    <div
      role="status"
      className={cn('mr-skeleton flex flex-col items-center justify-center gap-2 rounded-xl', className)}
      style={{ height }}
    >
      <MapPinned className="size-6 text-subtle" aria-hidden />
      <span className="text-sm text-muted">{label}</span>
    </div>
  )
}

export function SkeletonText({ lines = 3, className }: { lines?: number; className?: string }) {
  return (
    <div aria-hidden className={cn('space-y-2', className)}>
      {Array.from({ length: lines }, (_, i) => (
        <Skeleton key={i} className={cn('h-3.5', i === lines - 1 ? 'w-2/3' : 'w-full')} />
      ))}
    </div>
  )
}

export function SkeletonTable({ rows = 6, cols = 5, className }: { rows?: number; cols?: number; className?: string }) {
  return (
    <div aria-hidden className={cn('space-y-3 p-4', className)}>
      {Array.from({ length: rows }, (_, r) => (
        <div key={r} className="flex gap-4">
          {Array.from({ length: cols }, (_, c) => (
            <Skeleton key={c} className={cn('h-4 flex-1', c === 0 && 'flex-[2]')} />
          ))}
        </div>
      ))}
    </div>
  )
}
