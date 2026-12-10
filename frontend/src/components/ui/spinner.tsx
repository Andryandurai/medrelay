// Spinner: props size (px, default 20), label (screen-reader text, default common.loading), className.
import { useTranslation } from 'react-i18next'
import { cn } from '@/lib/utils'

export function Spinner({ size = 20, label, className }: { size?: number; label?: string; className?: string }) {
  const { t } = useTranslation()
  return (
    <span role="status" className={cn('inline-flex items-center text-brand', className)}>
      <svg width={size} height={size} viewBox="0 0 24 24" fill="none" className="animate-spin" aria-hidden="true">
        <circle cx="12" cy="12" r="9" stroke="currentColor" strokeOpacity="0.25" strokeWidth="3" />
        <path d="M21 12a9 9 0 0 0-9-9" stroke="currentColor" strokeWidth="3" strokeLinecap="round" />
      </svg>
      <span className="sr-only">{label ?? t('common.loading')}</span>
    </span>
  )
}
