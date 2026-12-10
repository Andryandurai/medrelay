// DataTable: simple, keyboard-friendly sortable table.
// Props: columns: Column<T>[] ({key, header, cell(row), sortValue?(row), align?, className?, headerClassName?}),
// rows (T[] | undefined), rowKey(row), loading?, error? + onRetry?, empty? (node shown when rows is []),
// onRowClick?(row) (rows become focusable; Enter/Space activates), initialSort? {key, dir}, caption? (sr-only),
// rowClassName?(row), dense?, className, stickyHeader? (the wrapper becomes its own scroll box, max-h
// min(70vh, 42rem), so the opaque header sticks inside it), selectedKey? (that row gets a teal left edge and
// aria-selected), onRowHover?(row | null). Right-aligned cells are tabular-nums. No zebra stripes.
import { useMemo, useState, type ReactNode } from 'react'
import { useTranslation } from 'react-i18next'
import { ArrowDown, ArrowUp, ChevronsUpDown } from 'lucide-react'
import { cn } from '@/lib/utils'
import { SkeletonTable } from './ui/skeleton'
import { EmptyState, ErrorState } from './ui/states'

export type Column<T> = {
  key: string
  header: ReactNode
  cell: (row: T) => ReactNode
  sortValue?: (row: T) => string | number | null | undefined
  align?: 'left' | 'right' | 'center'
  className?: string
  headerClassName?: string
}

export type SortState = { key: string; dir: 'asc' | 'desc' }

export function DataTable<T>({
  columns,
  rows,
  rowKey,
  loading,
  error,
  onRetry,
  empty,
  onRowClick,
  initialSort,
  caption,
  rowClassName,
  dense,
  className,
  stickyHeader,
  selectedKey,
  onRowHover,
}: {
  columns: Column<T>[]
  rows: T[] | undefined
  rowKey: (row: T) => string | number
  loading?: boolean
  error?: unknown
  onRetry?: () => void
  empty?: ReactNode
  onRowClick?: (row: T) => void
  initialSort?: SortState
  caption?: string
  rowClassName?: (row: T) => string | undefined
  dense?: boolean
  className?: string
  stickyHeader?: boolean
  selectedKey?: string | number | null
  onRowHover?: (row: T | null) => void
}) {
  const { t } = useTranslation()
  const [sort, setSort] = useState<SortState | undefined>(initialSort)

  const sorted = useMemo(() => {
    if (!rows) return rows
    const col = sort && columns.find((c) => c.key === sort.key)
    if (!col?.sortValue) return rows
    const sv = col.sortValue
    const dir = sort!.dir === 'asc' ? 1 : -1
    return [...rows].sort((a, b) => {
      const va = sv(a)
      const vb = sv(b)
      if (va === vb) return 0
      if (va === null || va === undefined) return 1
      if (vb === null || vb === undefined) return -1
      if (typeof va === 'number' && typeof vb === 'number') return (va - vb) * dir
      return String(va).localeCompare(String(vb)) * dir
    })
  }, [rows, sort, columns])

  if (error) return <ErrorState error={error} onRetry={onRetry} compact />
  if (loading && !rows) return <SkeletonTable rows={6} cols={Math.min(columns.length, 6)} />
  if (!sorted || sorted.length === 0) return <>{empty ?? <EmptyState compact title={t('common.empty')} />}</>

  const pad = dense ? 'px-3 py-1.5' : 'px-3 py-2.5'
  const alignCls = (a?: string) => (a === 'right' ? 'text-right' : a === 'center' ? 'text-center' : 'text-left')

  return (
    // `relative` keeps absolutely positioned children (sr-only header text) inside the scroll box; without it they
    // escape it and widen the whole page on phones.
    <div
      className={cn(
        'relative w-full overflow-x-auto',
        stickyHeader && 'max-h-[min(70vh,42rem)] overflow-auto',
        className,
      )}
      onMouseLeave={onRowHover ? () => onRowHover(null) : undefined}
    >
      <table className="w-full border-collapse text-sm">
        {caption && <caption className="sr-only">{caption}</caption>}
        <thead
          className={cn(
            'border-b border-line-strong bg-surface-2 text-xs text-muted',
            stickyHeader && 'sticky top-0 z-10',
          )}
        >
          <tr>
            {columns.map((c) => {
              const active = sort?.key === c.key
              const ariaSort = active ? (sort!.dir === 'asc' ? 'ascending' : 'descending') : undefined
              return (
                <th
                  key={c.key}
                  scope="col"
                  aria-sort={c.sortValue ? (ariaSort ?? 'none') : undefined}
                  className={cn(
                    'h-10 bg-surface-2 text-xs font-semibold whitespace-nowrap text-muted shadow-[inset_0_-1px_0_var(--mr-border-strong)]',
                    pad,
                    alignCls(c.align),
                    c.headerClassName,
                  )}
                >
                  {c.sortValue ? (
                    <button
                      type="button"
                      className={cn(
                        'inline-flex min-h-8 pointer-coarse:min-h-11 items-center gap-1 rounded hover:text-ink',
                        c.align === 'right' && 'flex-row-reverse',
                        active && 'text-ink',
                      )}
                      onClick={() =>
                        setSort((s) =>
                          s?.key === c.key
                            ? { key: c.key, dir: s.dir === 'asc' ? 'desc' : 'asc' }
                            : { key: c.key, dir: 'asc' },
                        )
                      }
                    >
                      {c.header}
                      {active ? (
                        sort!.dir === 'asc' ? (
                          <ArrowUp className="size-3.5" aria-hidden />
                        ) : (
                          <ArrowDown className="size-3.5" aria-hidden />
                        )
                      ) : (
                        <ChevronsUpDown className="size-3.5 opacity-50" aria-hidden />
                      )}
                    </button>
                  ) : (
                    c.header
                  )}
                </th>
              )
            })}
          </tr>
        </thead>
        <tbody>
          {sorted.map((row) => {
            const k = rowKey(row)
            const selected = selectedKey !== undefined && selectedKey !== null && k === selectedKey
            return (
              <tr
                key={k}
                aria-selected={selectedKey !== undefined ? selected : undefined}
                onMouseEnter={onRowHover ? () => onRowHover(row) : undefined}
                tabIndex={onRowClick ? 0 : undefined}
                onClick={onRowClick ? () => onRowClick(row) : undefined}
                onKeyDown={
                  onRowClick
                    ? (e) => {
                        if ((e.key === 'Enter' || e.key === ' ') && e.target === e.currentTarget) {
                          e.preventDefault()
                          onRowClick(row)
                        }
                      }
                    : undefined
                }
                className={cn(
                  'border-t border-line transition-colors duration-150',
                  onRowClick && 'cursor-pointer hover:bg-surface-2/60 focus-visible:bg-surface-2/60',
                  selected && 'bg-brand-soft/60 shadow-[inset_3px_0_0_var(--mr-brand)] hover:bg-brand-soft/60',
                  rowClassName?.(row),
                )}
              >
                {columns.map((c) => (
                  <td
                    key={c.key}
                    className={cn(
                      'align-middle',
                      pad,
                      alignCls(c.align),
                      c.align === 'right' && 'tabular-nums',
                      c.className,
                    )}
                  >
                    {c.cell(row)}
                  </td>
                ))}
              </tr>
            )
          })}
        </tbody>
      </table>
    </div>
  )
}
