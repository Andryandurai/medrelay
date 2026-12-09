// VedEditor: medicines with their VED class (GET /medicines); when `canEdit` (medicine:edit) each row has a V/E/D
// select that saves immediately with PATCH /medicines/{id}. Props: canEdit.
// UI-POLISH D5: VED names come from the shared common.ved.* keys (the same words as Medicine detail and the Studio);
// the read-only cell is the shared VedBadge (full variant).
import { useMemo, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { Pill } from 'lucide-react'
import { useMedicines, useUpdateMedicine } from '@/api/hooks'
import type { Medicine, MedicineRef } from '@/api/types'
import { DataTable, type Column } from '@/components/DataTable'
import { MedicineName, VedBadge } from '@/components/EntityName'
import { Badge } from '@/components/ui/badge'
import { Input } from '@/components/ui/input'
import { Select } from '@/components/ui/select'
import { Spinner } from '@/components/ui/spinner'
import { EmptyState } from '@/components/ui/states'
import { toast } from '@/components/ui/toast'

const VED: MedicineRef['ved_class'][] = ['V', 'E', 'D']

export function VedEditor({ canEdit }: { canEdit: boolean }) {
  const { t } = useTranslation()
  const vedLabel = (v: MedicineRef['ved_class']) => `${v} · ${t(`common.ved.${v}`)}`
  const q = useMedicines()
  const update = useUpdateMedicine()
  const [search, setSearch] = useState('')
  const [savingId, setSavingId] = useState<number | null>(null)

  const rows = useMemo(() => {
    const s = search.trim().toLowerCase()
    return (q.data ?? []).filter(
      (m) => !s || (m.display_name || m.name).toLowerCase().includes(s) || (m.generic_name ?? '').toLowerCase().includes(s),
    )
  }, [q.data, search])

  const onChange = async (m: Medicine, ved: MedicineRef['ved_class']) => {
    if (ved === m.ved_class) return
    setSavingId(m.id)
    try {
      await update.mutateAsync({ id: m.id, ved_class: ved })
      toast.success(t('settings.vedSaved', { name: m.display_name || m.name, ved: vedLabel(ved) }))
    } catch (e) {
      toast.error(e)
    } finally {
      setSavingId(null)
    }
  }

  const columns: Column<Medicine>[] = [
    {
      key: 'medicine',
      header: t('settings.medicine'),
      cell: (m) => <MedicineName medicine={m} showMeta />,
      sortValue: (m) => m.display_name || m.name,
      className: 'max-w-72',
    },
    { key: 'generic', header: t('settings.generic'), cell: (m) => m.generic_name, sortValue: (m) => m.generic_name },
    {
      key: 'abc',
      header: t('settings.abc'),
      cell: (m) => <Badge tone="outline">{m.abc_class}</Badge>,
      sortValue: (m) => m.abc_class,
      align: 'center',
    },
    {
      key: 'ved',
      header: t('settings.vedClass'),
      sortValue: (m) => VED.indexOf(m.ved_class),
      cell: (m) =>
        canEdit ? (
          <span className="inline-flex items-center gap-2">
            <Select
              aria-label={`${t('settings.vedClass')}: ${m.display_name || m.name}`}
              className="w-44"
              value={m.ved_class}
              disabled={savingId !== null}
              onChange={(e) => void onChange(m, e.target.value as MedicineRef['ved_class'])}
              options={VED.map((v) => ({ value: v, label: vedLabel(v) }))}
            />
            {savingId === m.id && <Spinner size={16} />}
          </span>
        ) : (
          <VedBadge ved={m.ved_class} variant="full" />
        ),
    },
  ]

  return (
    <div>
      <div className="flex flex-wrap items-center justify-between gap-2 border-b border-line px-4 py-3">
        {!canEdit ? <p className="text-sm text-muted">{t('settings.vedReadOnly')}</p> : <span />}
        <Input
          type="search"
          aria-label={t('settings.searchMedicine')}
          placeholder={t('settings.searchMedicine')}
          value={search}
          onChange={(e) => setSearch(e.target.value)}
          className="w-64"
        />
      </div>
      <div className="max-h-[32rem] overflow-y-auto">
        <DataTable
          columns={columns}
          rows={q.data ? rows : undefined}
          rowKey={(m) => m.id}
          loading={q.isLoading}
          error={q.isError ? q.error : undefined}
          onRetry={() => q.refetch()}
          initialSort={{ key: 'ved', dir: 'asc' }}
          caption={t('settings.ved')}
          stickyHeader
          dense
          empty={<EmptyState compact icon={Pill} title={t('settings.emptyMedicines')} />}
        />
      </div>
    </div>
  )
}
