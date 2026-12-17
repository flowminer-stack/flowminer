import type { InputHTMLAttributes, ReactNode } from 'react';
import { AlertCircle, CheckCircle2, Info } from 'lucide-react';
import clsx from 'clsx';
import { Logo } from '@/components/Layout/Logo';
import { controlClasses } from '@/components/ui';

function Brand() {
  return (
    <div className="flex items-center gap-2.5 text-fg">
      <Logo />
      <span className="text-[16px] font-semibold tracking-[-0.01em]">FlowMiner</span>
    </div>
  );
}

function FormHeading({ title, subtitle }: { title: string; subtitle?: ReactNode }) {
  return (
    <>
      <h1 className="m-0 text-[24px] font-semibold leading-tight tracking-[-0.02em] text-fg">{title}</h1>
      {subtitle && <p className="mt-1.5 text-[14px] leading-relaxed text-fg-secondary">{subtitle}</p>}
    </>
  );
}

/** The centred one-column layout of the account pages (reset, verify, activate). */
export function AuthCard({ title, subtitle, children }: { title: string; subtitle?: ReactNode; children: ReactNode }) {
  return (
    <div className="flex min-h-screen items-center justify-center bg-surface-0 px-4 py-10">
      <div className="w-full max-w-[400px]">
        <div className="mb-6 flex justify-center">
          <Brand />
        </div>
        <div className="rounded-xl border border-line bg-surface-2 px-6 py-7 sm:px-7">
          <FormHeading title={title} subtitle={subtitle} />
          {children}
        </div>
      </div>
    </div>
  );
}

/**
 * Sign in and sign up: a quiet brand column on wide screens, the form in a
 * card on the right. On phones only the card shows.
 */
export function AuthSplit({
  title,
  subtitle,
  headline,
  intro,
  points,
  children,
}: {
  title: string;
  subtitle?: ReactNode;
  headline: string;
  intro: string;
  points: string[];
  children: ReactNode;
}) {
  return (
    <div className="flex min-h-screen bg-surface-0">
      <aside className="hidden w-[46%] flex-col justify-between border-r border-line bg-surface-2 p-12 lg:flex">
        <Brand />
        <div className="max-w-md">
          <p className="m-0 text-[30px] font-semibold leading-[1.15] tracking-[-0.025em] text-fg">{headline}</p>
          <p className="mt-4 text-[15px] leading-relaxed text-fg-secondary">{intro}</p>
          <ul className="mt-8 flex flex-col gap-3 border-t border-line-divider pt-6">
            {points.map((p) => (
              <li key={p} className="flex items-center gap-3 text-[14px] text-fg-secondary">
                <span aria-hidden className="h-1.5 w-1.5 shrink-0 rounded-full bg-accent" />
                {p}
              </li>
            ))}
          </ul>
        </div>
        <p className="text-[12px] text-fg-muted">Open source, MIT licensed. Host it yourself.</p>
      </aside>

      <main className="flex w-full items-center justify-center px-4 py-10 lg:w-[54%]">
        <div className="w-full max-w-[400px]">
          <div className="mb-6 flex justify-center lg:hidden">
            <Brand />
          </div>
          <div className="rounded-xl border border-line bg-surface-2 px-6 py-7 sm:px-7">
            <FormHeading title={title} subtitle={subtitle} />
            {children}
          </div>
        </div>
      </main>
    </div>
  );
}

/** A labelled input with optional help text and an inline error. */
export function AuthField({
  id,
  label,
  help,
  error,
  labelAside,
  trailing,
  className,
  ...input
}: InputHTMLAttributes<HTMLInputElement> & {
  id: string;
  label: ReactNode;
  help?: ReactNode;
  error?: string | null;
  /** Right side of the label row, such as "Forgot password?". */
  labelAside?: ReactNode;
  /** A control inside the input on the right, such as show/hide. */
  trailing?: ReactNode;
}) {
  const describedBy = [help ? `${id}-help` : null, error ? `${id}-error` : null].filter(Boolean).join(' ') || undefined;
  return (
    <div>
      <div className="flex items-center justify-between gap-2">
        <label htmlFor={id} className="block text-[13px] font-medium text-fg-secondary">
          {label}
        </label>
        {labelAside}
      </div>
      <div className="relative mt-1.5">
        <input
          id={id}
          aria-invalid={error ? true : undefined}
          aria-describedby={describedBy}
          className={controlClasses({ invalid: !!error, className: clsx(trailing && 'pr-10', className) })}
          {...input}
        />
        {trailing && <div className="absolute right-3 top-1/2 flex -translate-y-1/2">{trailing}</div>}
      </div>
      {help && !error && (
        <p id={`${id}-help`} className="mt-1.5 text-[12px] text-fg-muted">
          {help}
        </p>
      )}
      {error && (
        <p id={`${id}-error`} className="mt-1.5 text-[12px] text-danger">
          {error}
        </p>
      )}
    </div>
  );
}

type Tone = 'error' | 'info' | 'success';

const toneClass: Record<Tone, string> = {
  error: 'border-danger/25 bg-danger/5 text-danger',
  info: 'border-line bg-tint text-fg-secondary',
  success: 'border-success/25 bg-success/10 text-success',
};

/** A short notice above a form. */
export function AuthNotice({ tone, children }: { tone: Tone; children: ReactNode }) {
  const Icon = tone === 'error' ? AlertCircle : tone === 'success' ? CheckCircle2 : Info;
  return (
    <div
      className={`mt-5 flex items-start gap-2.5 rounded-[10px] border px-3.5 py-3 ${toneClass[tone]}`}
      role={tone === 'error' ? 'alert' : 'status'}
    >
      <Icon size={14} className="mt-0.5 shrink-0" aria-hidden />
      <div className="text-[13px] leading-normal">{children}</div>
    </div>
  );
}

/** The link row under a form: "Remembered it? Back to sign in". */
export function AuthFooter({ children }: { children: ReactNode }) {
  return <p className="mt-6 border-t border-line-divider pt-5 text-center text-[13px] text-fg-muted">{children}</p>;
}

export const authLinkClass = 'font-medium text-fg underline decoration-line-strong underline-offset-2 hover:decoration-fg';

export function apiErrorStatus(err: unknown): number | undefined {
  return (err as { response?: { status?: number } })?.response?.status;
}
