import clsx from 'clsx';
import { AlertCircle, Plus } from 'lucide-react';
import type { DashboardTemplate } from '@/types/dashboardData';
import { getWidgetDef } from './registry';

/** Miniature of a template's grid: one tile per widget, at its position. */
function LayoutThumb({ widgets }: { widgets: DashboardTemplate['widgets'] }) {
  const rows = Math.max(...widgets.map((w) => w.position.y + w.position.h), 4);
  return (
    <div
      className="relative w-full overflow-hidden rounded-md bg-surface-1"
      style={{ aspectRatio: `12 / ${Math.min(rows, 12) * 0.9}` }}
      aria-hidden="true"
    >
      {widgets.map((w, i) => {
        const Icon = getWidgetDef(w.type).icon;
        return (
          <div
            key={i}
            className="absolute flex items-center justify-center rounded-[3px] border border-line bg-surface-2"
            style={{
              left: `calc(${(w.position.x / 12) * 100}% + 2px)`,
              top: `calc(${(w.position.y / rows) * 100}% + 2px)`,
              width: `calc(${(w.position.w / 12) * 100}% - 4px)`,
              height: `calc(${(w.position.h / rows) * 100}% - 4px)`,
            }}
          >
            <Icon className="h-3 w-3 text-fg-ghost" />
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
}: {
  templates: DashboardTemplate[];
  loading: boolean;
  error: string | null;
  /** null picks a blank dashboard. */
  onPick: (template: DashboardTemplate | null) => void;
  selectedId?: string | null;
  compact?: boolean;
}) {
  const cardBase =
    'group flex flex-col rounded-xl border p-3 text-left transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent/30';
  return (
    <div className={clsx('grid gap-3', compact ? 'grid-cols-2' : 'sm:grid-cols-2 lg:grid-cols-3 xl:grid-cols-4')}>
      <button
        type="button"
        onClick={() => onPick(null)}
        className={clsx(
          cardBase,
          'items-center justify-center border-dashed',
          selectedId === null
            ? 'border-accent bg-accent/10'
            : 'border-line-strong bg-surface-2 hover:border-accent/50 hover:bg-surface-3',
        )}
      >
        <span className="flex h-9 w-9 items-center justify-center rounded-lg bg-tint">
          <Plus className="h-4 w-4 text-fg-muted" />
        </span>
        <span className="mt-2 text-[13px] font-semibold text-fg">Blank dashboard</span>
        <span className="mt-0.5 text-center text-[11px] text-fg-muted">Start empty and add widgets yourself</span>
      </button>

      {loading &&
        [0, 1, 2].map((i) => (
          <div key={i} className="rounded-xl border border-line bg-surface-2 p-3" aria-busy="true">
            <div className="skeleton aspect-[12/5] w-full" />
            <div className="skeleton mt-3 h-3.5 w-2/3" />
            <div className="skeleton mt-2 h-3 w-full" />
          </div>
        ))}

      {!loading && error && (
        <div className="flex items-center gap-2 rounded-xl border border-line bg-surface-2 p-3 text-[12px] text-fg-muted">
          <AlertCircle className="h-4 w-4 shrink-0 text-danger" />
          {error}
        </div>
      )}

      {!loading &&
        templates.map((t) => (
          <button
            key={t.id}
            type="button"
            onClick={() => onPick(t)}
            className={clsx(
              cardBase,
              selectedId === t.id
                ? 'border-accent bg-accent/10'
                : 'border-line bg-surface-2 hover:border-line-strong hover:bg-surface-3',
            )}
          >
            <LayoutThumb widgets={t.widgets} />
            <span className="mt-3 flex items-center gap-2">
              <span className="text-[13px] font-semibold text-fg">{t.name}</span>
              {t.category && <span className="badge badge-slate text-[10px]">{t.category}</span>}
            </span>
            <span className="mt-1 line-clamp-2 text-[11px] leading-snug text-fg-muted">{t.description}</span>
            <span className="mt-2 text-[11px] text-fg-faint">{t.widgets.length} widgets</span>
          </button>
        ))}
    </div>
  );
}
