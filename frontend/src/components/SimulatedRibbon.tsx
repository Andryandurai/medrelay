// SimulatedRibbon: the fixed "SIMULATED DATA" ribbon shown on EVERY page (simulated data only).
// No props. Height is var(--mr-ribbon-h); layouts add that much top padding.
import { useTranslation } from 'react-i18next'
import { FlaskConical } from 'lucide-react'

export function SimulatedRibbon() {
  const { t } = useTranslation()
  return (
    <div
      role="region"
      aria-label={`${t('app.simulated')}. ${t('app.simulatedLong')}`}
      className="mr-ribbon fixed inset-x-0 top-0 z-[70] flex h-[var(--mr-ribbon-h)] items-center justify-center gap-2 px-3 text-[11px] font-semibold tracking-[0.12em] uppercase"
    >
      <FlaskConical className="size-3.5 shrink-0" aria-hidden />
      <span>{t('app.simulated')}</span>
      <span className="hidden font-normal tracking-normal normal-case opacity-80 sm:inline">
        · {t('app.simulatedLong')}
      </span>
    </div>
  )
}
