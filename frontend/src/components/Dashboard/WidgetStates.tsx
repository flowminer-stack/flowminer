import { Component, type ErrorInfo, type ReactNode } from 'react';
import { AlertCircle, FilterX, Link2Off } from 'lucide-react';
import type { WidgetDataEnvelope } from '@/types/dashboardData';
import type { WidgetDataState } from './runtime';
import { plural } from '@/utils/format';

export function WidgetMessage({
  icon,
  title,
  children,
  action,
}: {
  icon?: ReactNode;
  title: string;
  children?: ReactNode;
  action?: ReactNode;
}) {
  return (
    <div className="flex h-full flex-col items-center justify-center gap-1.5 px-4 py-3 text-center">
      {icon}
      <p className="text-[12px] font-medium text-fg-secondary">{title}</p>
      {children && <p className="max-w-[28rem] text-[11px] leading-snug text-fg-muted">{children}</p>}
      {action}
    </div>
  );
}

export function WidgetSkeleton({ variant = 'chart' }: { variant?: 'chart' | 'rows' | 'kpi' }) {
  if (variant === 'kpi') {
    return (
      <div className="flex h-full flex-col justify-center gap-2 px-4" aria-busy="true" aria-label="Loading">
        <div className="skeleton h-7 w-28" />
        <div className="skeleton h-3 w-36" />
      </div>
    );
  }
  if (variant === 'rows') {
    return (
      <div className="flex h-full flex-col gap-2 p-4" aria-busy="true" aria-label="Loading">
        {[0, 1, 2, 3].map((i) => (
          <div key={i} className="skeleton h-5" style={{ width: `${92 - i * 12}%` }} />
        ))}
      </div>
    );
  }
  return (
    <div className="flex h-full items-end gap-2 p-4 pb-6" aria-busy="true" aria-label="Loading">
      {[40, 65, 50, 80, 55, 70, 45].map((h, i) => (
        <div key={i} className="skeleton flex-1" style={{ height: `${h}%` }} />
      ))}
    </div>
  );
}

/**
 * Renders the loading, error, unbound, empty and filtered-to-zero states for
 * a data widget, and the widget itself once data is in.
 */
export function DataGate<T>({
  state,
  skeleton = 'chart',
  isEmpty,
  emptyTitle = 'No data',
  emptyText,
  children,
}: {
  state: WidgetDataState<T>;
  skeleton?: 'chart' | 'rows' | 'kpi';
  isEmpty?: (data: T) => boolean;
  emptyTitle?: string;
  emptyText?: string;
  children: (data: T, envelope: WidgetDataEnvelope<T>) => ReactNode;
}) {
  if (state.unbound) {
    return (
      <WidgetMessage
        icon={<Link2Off className="h-4 w-4 text-fg-faint" />}
        title="No event log selected"
      >
        Open this widget's settings and pick the event log it should read.
      </WidgetMessage>
    );
  }
  if (state.loading) return <WidgetSkeleton variant={skeleton} />;
  if (state.error && !state.envelope) {
    return (
      <WidgetMessage
        icon={<AlertCircle className="h-4 w-4 text-danger" />}
        title="Could not load this widget"
        action={
          <button
            type="button"
            onClick={state.retry}
            className="mt-1 text-[11px] font-semibold text-accent hover:text-accent-hover"
          >
            Try again
          </button>
        }
      >
        {state.error}
      </WidgetMessage>
    );
  }
  const env = state.envelope;
  if (!env) return <WidgetSkeleton variant={skeleton} />;
  if (env.filtered_cases === 0 && env.total_cases > 0) {
    return (
      <WidgetMessage
        icon={<FilterX className="h-4 w-4 text-fg-faint" />}
        title="No cases match the filters"
      >
        The dashboard filters leave 0 of {plural(env.total_cases, 'case')} in{' '}
        {env.event_log_name}.
      </WidgetMessage>
    );
  }
  if (env.total_cases === 0) {
    return <WidgetMessage title="This event log has no cases" />;
  }
  if (isEmpty?.(env.data)) {
    return <WidgetMessage title={emptyTitle}>{emptyText}</WidgetMessage>;
  }
  return <>{children(env.data, env)}</>;
}

/**
 * Catches a widget that throws while rendering, so one broken widget shows a
 * message with a retry in its own frame and the rest of the board stays up
 * (S-027). The boundary clears when the widget's settings change.
 */
export class WidgetBoundary extends Component<
  { children: ReactNode; resetKey?: string },
  { failed: boolean }
> {
  state = { failed: false };

  static getDerivedStateFromError() {
    return { failed: true };
  }

  componentDidCatch(error: Error, info: ErrorInfo) {
    console.error('Dashboard widget crashed:', error, info);
  }

  componentDidUpdate(prev: { resetKey?: string }) {
    if (this.state.failed && prev.resetKey !== this.props.resetKey) this.setState({ failed: false });
  }

  render() {
    if (!this.state.failed) return this.props.children;
    return (
      <WidgetMessage
        icon={<AlertCircle className="h-4 w-4 text-danger" />}
        title="This widget could not be shown"
        action={
          <button
            type="button"
            onClick={() => this.setState({ failed: false })}
            className="mt-1 text-[11px] font-semibold text-accent hover:text-accent-hover"
          >
            Try again
          </button>
        }
      >
        The rest of the dashboard is not affected. Check the widget's settings, or delete it if this keeps happening.
      </WidgetMessage>
    );
  }
}
