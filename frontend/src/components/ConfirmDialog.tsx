// ConfirmDialog: confirm an action, optionally with a REQUIRED reason (e.g. Reject proposal).
// Props: open, onClose, title, description?, confirmLabel?, cancelLabel?, tone? ('default'|'danger'),
// requireReason? (shows a textarea; confirm is refused with an inline error until non-empty), reasonLabel?, reasonPlaceholder?,
// onConfirm(reason?: string) (may return a Promise; the dialog shows a spinner and closes on success),
// loading? (external pending state), children? (extra body content).
import { useEffect, useId, useState, type ReactNode } from 'react'
import { useTranslation } from 'react-i18next'
import { Button } from './ui/button'
import { Dialog } from './ui/dialog'
import { Label, Textarea } from './ui/input'

export function ConfirmDialog({
  open,
  onClose,
  title,
  description,
  confirmLabel,
  cancelLabel,
  tone = 'default',
  requireReason,
  reasonLabel,
  reasonPlaceholder,
  onConfirm,
  loading,
  children,
}: {
  open: boolean
  onClose: () => void
  title: ReactNode
  description?: ReactNode
  confirmLabel?: string
  cancelLabel?: string
  tone?: 'default' | 'danger'
  requireReason?: boolean
  reasonLabel?: string
  reasonPlaceholder?: string
  onConfirm: (reason?: string) => unknown | Promise<unknown>
  loading?: boolean
  children?: ReactNode
}) {
  const { t } = useTranslation()
  const [reason, setReason] = useState('')
  const [busy, setBusy] = useState(false)
  const [touched, setTouched] = useState(false)
  const reasonId = useId()
  useEffect(() => {
    if (open) {
      setReason('')
      setTouched(false)
      setBusy(false)
    }
  }, [open])
  const missing = requireReason && reason.trim().length === 0
  const pending = busy || !!loading
  const submit = async () => {
    setTouched(true)
    if (missing) return
    setBusy(true)
    try {
      await onConfirm(requireReason ? reason.trim() : undefined)
      onClose()
    } catch {
      // The caller shows the error (toast); keep the dialog open so the user can retry.
    } finally {
      setBusy(false)
    }
  }
  return (
    <Dialog
      open={open}
      onClose={pending ? () => {} : onClose}
      title={title}
      description={description}
      size="sm"
      footer={
        <>
          <Button variant="outline" onClick={onClose} disabled={pending}>
            {cancelLabel ?? t('common.cancel')}
          </Button>
          <Button
            variant={tone === 'danger' ? 'danger' : 'primary'}
            onClick={submit}
            loading={pending}
            disabled={!!missing && touched}
          >
            {confirmLabel ?? t('common.confirm')}
          </Button>
        </>
      }
    >
      {children}
      {requireReason && (
        <div className={children ? 'mt-3' : undefined}>
          <Label htmlFor={reasonId}>{reasonLabel ?? t('common.reason')}</Label>
          <Textarea
            id={reasonId}
            data-autofocus
            value={reason}
            required
            invalid={touched && !!missing}
            aria-describedby={touched && missing ? `${reasonId}-err` : undefined}
            placeholder={reasonPlaceholder}
            onChange={(e) => setReason(e.target.value)}
            onBlur={() => setTouched(true)}
          />
          {touched && missing && (
            <p id={`${reasonId}-err`} className="mt-1 text-xs text-critical-fg" role="alert">
              {t('common.reasonRequired')}
            </p>
          )}
        </div>
      )}
    </Dialog>
  )
}
