import type { ReactNode } from 'react';
import { Activity, AlertCircle, CheckCircle2, Info } from 'lucide-react';

/** The centred one-column layout of the account pages (reset, verify). */
export function AuthCard({ title, subtitle, children }: { title: string; subtitle?: ReactNode; children: ReactNode }) {
  return (
    <div className="flex min-h-screen items-center justify-center bg-surface-0 px-6">
      <div className="w-full max-w-sm">
        <div className="mb-8 flex items-center gap-2.5">
          <div className="flex h-8 w-8 items-center justify-center rounded-md bg-accent">
            <Activity className="text-surface-0" size={16} />
          </div>
          <span className="text-[15px] font-bold tracking-tight text-fg">FlowMiner</span>
        </div>
        <h2 className="text-xl font-bold tracking-tight text-fg">{title}</h2>
        {subtitle && <p className="mt-1 text-[13px] text-fg-muted">{subtitle}</p>}
        {children}
      </div>
    </div>
  );
}

type Tone = 'error' | 'info' | 'success';

const toneClass: Record<Tone, string> = {
  error: 'border-danger/20 bg-danger/5 text-danger',
  info: 'border-line bg-tint text-fg-secondary',
  success: 'border-success/20 bg-success/5 text-success',
};

/** A one-line notice above a form. */
export function AuthNotice({ tone, children }: { tone: Tone; children: ReactNode }) {
  const Icon = tone === 'error' ? AlertCircle : tone === 'success' ? CheckCircle2 : Info;
  return (
    <div
      className={`mt-5 flex items-start gap-2.5 rounded-xl border px-3.5 py-3 ${toneClass[tone]}`}
      role={tone === 'error' ? 'alert' : 'status'}
    >
      <Icon size={14} className="mt-0.5 shrink-0" />
      <div className="text-[13px]">{children}</div>
    </div>
  );
}

export function apiErrorStatus(err: unknown): number | undefined {
  return (err as { response?: { status?: number } })?.response?.status;
}
