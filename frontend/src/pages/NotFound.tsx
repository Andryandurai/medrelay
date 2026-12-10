// 404 inside the app shell.
import { useTranslation } from 'react-i18next'
import { Link } from 'react-router-dom'
import { Compass } from 'lucide-react'
import { buttonClasses } from '@/components/ui/button'
import { EmptyState } from '@/components/ui/states'

export default function NotFound() {
  const { t } = useTranslation()
  return (
    <>
      <h1 className="sr-only">{t('common.notFound')}</h1>
      <EmptyState
        icon={Compass}
        title={t('common.notFound')}
        action={
          <Link to="/" className={buttonClasses('outline')}>
            {t('common.backHome')}
          </Link>
        }
      />
    </>
  )
}
