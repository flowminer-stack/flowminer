import clsx from 'clsx';
import { AlertCircle, Plus } from 'lucide-react';
import type { DashboardTemplate } from '@/types/dashboardData';
import { Pill, useLockProps } from '@/components/ui';
import { getWidgetDef } from './registry';
import { plural } from '@/utils/format';

type ThumbWidget = { type: string; position: { x: number; y: number; w: number; h: number } };

/** Miniature of a dashboard grid: one tile per widget, at its position. */
export function LayoutThumb({ widgets, className }: { widgets: ThumbWidget[]; className?: string }) {
  const rows = Math.max(4, ...widgets.map((w) => w.position.y + w.position.h));
  return (
    <div
      className={clsx(
        'relative aspect-[12/6] w-full overflow-hidden rounded-lg bg-surface-1',
        className,
      )}
      aria-hidden="true"
    >
      {widgets.map((w, i) => {
        const Icon = getWidgetDef(w.type).icon;
        return (
          <div
            key={i}
            className="absolute flex items-center justify-center rounded-[4px] border border-line bg-surface-2"
            style={{
              left: `calc(${(w.position.x / 12) * 100}% + 2px)`,
              top: `calc(${(w.position.y / rows) * 100}% + 2px)`,
              width: `calc(${(w.position.w / 12) * 100}% - 4px)`,
              height: `calc(${(w.position.h / rows) * 100}% - 4px)`,
            }}
          >
            {w.type.includes('kpi') ? (
              <span className="flex w-3/5 flex-col gap-1">
                <span className="h-[3px] w-1/2 rounded-full bg-line-strong" />
                <span className="h-[5px] w-full rounded-full bg-fg-faint" />
              </span>
            ) : (
              <Icon className="h-3 w-3 text-fg-muted" />
            )}
          </div>
        );
      })}
    </div>
  );
}

export default function TemplateGallery({
  templates,
  loading,
  error,
  onPick,
  selectedId,
  compact = false,
  disabledReason,
}: {
  templates: DashboardTemplate[];
  loading: boolean;
  error: string | null;
  /** null picks a blank dashboard. */
  onPick: (template: DashboardTemplate | null) => void;
  selectedId?: string | null;
  compact?: boolean;
  /** When set, the cards are shown but can't be picked, and this is their explanation. */
  disabledReason?: string | null;
}) {
  const off = !!disabledReason;
  const locked = useLockProps(disabledReason);
  const cardBase = clsx(
    'group flex flex-col rounded-xl border p-3 text-left transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent/30',
    off && 'cursor-not-allowed',
  );
  return (
    <div className={clsx('grid gap-3', compact ? 'grid-cols-1 sm:grid-cols-2' : 'sm:grid-cols-2 lg:grid-cols-3 xl:grid-cols-4')}>
      {locked.description}
      {!off && (
      <button
        type="button"
        onClick={() => onPick(null)}
        className={clsx(
          cardBase,
          'items-center justify-center border-dashed',
          selectedId === null ? 'border-ink bg-tint' : 'border-line-strong bg-surface-2 hover:bg-surface-3',
        )}
      >
        <span className="flex h-9 w-9 items-center justify-center rounded-lg bg-tint">
          <Plus className="h-4 w-4 text-fg-secondary" aria-hidden />
        </span>
        <span className="mt-2 text-[14px] font-semibold text-fg">Blank dashboard</span>
        <span className="mt-0.5 text-center text-[12px] text-fg-muted">Start empty and add widgets yourself</span>
      </button>
      )}

      {loading &&
        [0, 1, 2].map((i) => (
          <div key={i} className="rounded-xl border border-line bg-surface-2 p-3" aria-busy="true">
            <div className="skeleton aspect-[12/5] w-full" />
            <div className="skeleton mt-3 h-3.5 w-2/3" />
            <div className="skeleton mt-2 h-3 w-full" />
          </div>
        ))}

      {!loading && error && (
        <div className="flex items-center gap-2 rounded-xl border border-line bg-surface-2 p-3 text-[13px] text-fg-secondary">
          <AlertCircle className="h-4 w-4 shrink-0 text-accent-strong" aria-hidden />
          {error}
        </div>
      )}

      {!loading &&
        templates.map((t) => (
          <button
            key={t.id}
            type="button"
            onClick={() => !off && onPick(t)}
            {...locked.props}
            className={clsx(
              cardBase,
              selectedId === t.id
                ? 'border-ink bg-tint'
                : clsx('border-line bg-surface-2', !off && 'hover:border-line-strong hover:bg-row-hover'),
            )}
          >
            <LayoutThumb widgets={t.widgets} />
            <span className="mt-3 flex flex-wrap items-center gap-2">
              <span className="text-[14px] font-semibold text-fg">{t.name}</span>
              {t.category && <Pill shape="tag">{t.category}</Pill>}
            </span>
            <span className="mt-1 line-clamp-2 text-[12px] leading-snug text-fg-secondary">{t.description}</span>
            <span className="mt-2 font-mono text-[12px] text-fg-muted">{plural(t.widgets.length, 'widget')}</span>
          </button>
        ))}
    </div>
  );
}
