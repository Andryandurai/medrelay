// Card primitives: Card (surface box), CardHeader, CardTitle, CardDescription, CardContent, CardFooter.
// All accept native div props + className.
import type { ComponentProps } from 'react'
import { cn } from '@/lib/utils'

export function Card({ className, ...rest }: ComponentProps<'div'>) {
  return <div className={cn('rounded-xl border border-line bg-surface text-ink shadow-card', className)} {...rest} />
}

export function CardHeader({ className, ...rest }: ComponentProps<'div'>) {
  return <div className={cn('flex flex-wrap items-start justify-between gap-3 px-5 pt-4 pb-2', className)} {...rest} />
}

export function CardTitle({ className, children, ...rest }: ComponentProps<'h2'>) {
  return (
    <h2 className={cn('text-base font-semibold leading-6', className)} {...rest}>
      {children}
    </h2>
  )
}

export function CardDescription({ className, ...rest }: ComponentProps<'p'>) {
  return <p className={cn('text-sm text-muted', className)} {...rest} />
}

export function CardContent({ className, ...rest }: ComponentProps<'div'>) {
  return <div className={cn('px-5 pb-5', className)} {...rest} />
}

export function CardFooter({ className, ...rest }: ComponentProps<'div'>) {
  return <div className={cn('flex items-center gap-2 border-t border-line px-5 py-3', className)} {...rest} />
}
