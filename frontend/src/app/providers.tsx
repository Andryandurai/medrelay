// App providers: TanStack QueryClient, theme (class on <html>), i18n, toasts.
// The query cache is cleared whenever the signed-in identity changes (login, logout, demo quick-switch).
import { useEffect, type ReactNode } from 'react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { I18nextProvider } from 'react-i18next'
import { isApiError } from '@/api/client'
import i18n from '@/i18n'
import { onIdentityChange } from '@/stores/auth'
import { applyTheme, useUi } from '@/stores/ui'
import { Toaster } from '@/components/ui/toast'

export function makeQueryClient() {
  return new QueryClient({
    defaultOptions: {
      queries: {
        staleTime: 30_000,
        refetchOnWindowFocus: false,
        retry: (count, err) => {
          if (isApiError(err) && err.status >= 400 && err.status < 500) return false
          return count < 2
        },
      },
      mutations: { retry: false },
    },
  })
}

export const queryClient = makeQueryClient()

function ThemeSync() {
  const theme = useUi((s) => s.theme)
  useEffect(() => applyTheme(theme), [theme])
  return null
}

export function Providers({ children, client = queryClient }: { children: ReactNode; client?: QueryClient }) {
  useEffect(() => onIdentityChange(() => client.clear()), [client])
  return (
    <QueryClientProvider client={client}>
      <I18nextProvider i18n={i18n}>
        <ThemeSync />
        {children}
        <Toaster />
      </I18nextProvider>
    </QueryClientProvider>
  )
}
