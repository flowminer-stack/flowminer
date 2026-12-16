import { memo, useEffect, useMemo, useRef, useState } from 'react';
import { WidgetBoundary } from './WidgetStates';
import type { CSSProperties, ReactNode, RefObject } from 'react';
import clsx from 'clsx';
import { Copy, GripVertical, Settings, Trash2 } from 'lucide-react';
import ReactGridLayout, { useContainerWidth, verticalCompactor } from 'react-grid-layout';
import type { Layout } from 'react-grid-layout';
import type { WidgetConfig } from '@/types';
import { confirmDialog } from '@/components/common/ConfirmDialog';
import { GRID_COLS, GRID_MARGIN, ROW_HEIGHT, applyLayout, readingOrder, toLayout } from './layout';
import { getWidgetDef, resolveWidget } from './registry';
import { useDashboardRuntime } from './runtime';
import { WidgetBody } from './widgets';

interface WidgetGridProps {
  widgets: WidgetConfig[];
  /** Layout edit mode: drag, resize and inline title editing. */
  editable: boolean;
  /** Shared view: no header actions at all. */
  readOnly?: boolean;
  /** Called once a drag or resize ends with the new positions. */
  onLayoutCommit?: (widgets: WidgetConfig[]) => void;
  onEdit?: (widget: WidgetConfig) => void;
  onDuplicate?: (widget: WidgetConfig) => void;
  onDelete?: (widget: WidgetConfig) => void;
  onRename?: (widget: WidgetConfig, title: string) => void;
}

// Below this width the 12-column grid gets too narrow to read, so widgets
// stack in one column in reading order.
const STACK_BELOW = 720;

export default function WidgetGrid({
  widgets,
  editable,
  readOnly = false,
  onLayoutCommit,
  onEdit,
  onDuplicate,
  onDelete,
  onRename,
}: WidgetGridProps) {
  const { width, containerRef, mounted } = useContainerWidth({ initialWidth: 1200 });
  const layout = useMemo(() => toLayout(widgets), [widgets]);
  // Compacted positions, used by the print stylesheet to lay the widgets out
  // as a CSS grid (see index.css).
  const printSpans = useMemo(() => {
    const spans = new Map<string, CSSProperties>();
    for (const l of verticalCompactor.compact(layout, GRID_COLS)) {
      spans.set(l.i, {
        ['--fm-gc' as string]: `${l.x + 1} / span ${l.w}`,
        ['--fm-gr' as string]: `${l.y + 1} / span ${l.h}`,
      });
    }
    return spans;
  }, [layout]);
  const widgetsRef = useRef(widgets);
  widgetsRef.current = widgets;

  const commit = (next: Layout) => {
    // Only a drag or resize in edit mode may move widgets.
    if (!editable) return;
    const changed = applyLayout(widgetsRef.current, next);
    if (changed) onLayoutCommit?.(changed);
  };

  const frame = (w: WidgetConfig) => (
    <WidgetFrame
      widget={w}
      editable={editable && !readOnly}
      readOnly={readOnly}
      onEdit={onEdit}
      onDuplicate={onDuplicate}
      onDelete={onDelete}
      onRename={onRename}
    />
  );

  const stacked = mounted && width < STACK_BELOW;

  return (
    <div ref={containerRef as RefObject<HTMLDivElement>} className="fm-dashboard-grid" data-editing={editable ? 'true' : undefined}>
      {stacked ? (
        <div className="flex flex-col gap-4">
          {readingOrder(widgets).map((w) => (
            <div key={w.id} style={{ height: Math.max(w.position?.h ?? 3, 2) * ROW_HEIGHT }}>
              {frame(w)}
            </div>
          ))}
        </div>
      ) : (
        mounted && (
          <ReactGridLayout
            width={width}
            layout={layout}
            gridConfig={{
              cols: GRID_COLS,
              rowHeight: ROW_HEIGHT,
              margin: GRID_MARGIN,
              containerPadding: [0, 0],
            }}
            dragConfig={{
              enabled: editable,
              handle: '.fm-widget-drag',
              cancel: '.fm-no-drag',
              enableUserSelectHack: false,
            }}
            resizeConfig={{ enabled: editable, handles: ['s', 'e', 'se'], enableUserSelectHack: false }}
            compactor={verticalCompactor}
            onDragStop={(next) => commit(next)}
            onResizeStop={(next) => commit(next)}
          >
            {widgets.map((w) => (
              <div key={w.id} style={printSpans.get(w.id)}>
                {frame(w)}
              </div>
            ))}
          </ReactGridLayout>
        )
      )}
    </div>
  );
}

interface WidgetFrameProps {
  widget: WidgetConfig;
  editable: boolean;
  readOnly: boolean;
  onEdit?: (widget: WidgetConfig) => void;
  onDuplicate?: (widget: WidgetConfig) => void;
  onDelete?: (widget: WidgetConfig) => void;
  onRename?: (widget: WidgetConfig, title: string) => void;
}

const WidgetFrame = memo(function WidgetFrame({
  widget,
  editable,
  readOnly,
  onEdit,
  onDuplicate,
  onDelete,
  onRename,
}: WidgetFrameProps) {
  const def = getWidgetDef(widget.type);
  const Icon = def.icon;
  const { showProjectNames, sources } = useDashboardRuntime();
  const { eventLogId } = resolveWidget(widget);
  const source = eventLogId ? sources.get(eventLogId) : undefined;
  const subtitle = showProjectNames && source ? source.project_name : null;

  const [editingTitle, setEditingTitle] = useState(false);
  const [draft, setDraft] = useState(widget.title);
  useEffect(() => {
    if (!editingTitle) setDraft(widget.title);
  }, [widget.title, editingTitle]);

  const finishRename = (save: boolean) => {
    setEditingTitle(false);
    const next = draft.trim();
    if (save && next && next !== widget.title) onRename?.(widget, next);
    else setDraft(widget.title);
  };

  const handleDelete = async () => {
    const ok = await confirmDialog({
      title: `Delete "${widget.title}"?`,
      message: 'The widget is removed from this dashboard. Its data source is not affected.',
      confirmLabel: 'Delete widget',
      danger: true,
    });
    if (ok) onDelete?.(widget);
  };

  return (
    <section
      className={clsx(
        'group/widget flex h-full flex-col overflow-hidden rounded-xl border bg-surface-2 transition-colors',
        editable ? 'border-dashed border-line-strong' : 'border-line',
      )}
      style={{ boxShadow: 'var(--shadow-xs)' }}
      aria-label={widget.title}
    >
      <header
        className={clsx(
          'relative flex min-h-9 shrink-0 items-center gap-2 border-b border-line/70 py-1 pl-3 pr-1.5',
          editable && 'fm-widget-drag cursor-grab active:cursor-grabbing',
        )}
      >
        {editable && <GripVertical className="h-3.5 w-3.5 shrink-0 text-fg-ghost" aria-hidden="true" />}
        <Icon className="h-3.5 w-3.5 shrink-0 text-fg-faint" aria-hidden="true" />
        <div className="flex min-w-0 flex-1 items-baseline gap-1.5">
          {editable && editingTitle ? (
            <input
              autoFocus
              value={draft}
              onChange={(e) => setDraft(e.target.value)}
              onBlur={() => finishRename(true)}
              onKeyDown={(e) => {
                if (e.key === 'Enter') finishRename(true);
                if (e.key === 'Escape') finishRename(false);
              }}
              className="fm-no-drag min-w-0 flex-1 rounded border border-accent/40 bg-surface-1 px-1.5 py-0.5 text-[12px] font-medium text-fg focus:outline-none focus:ring-2 focus:ring-accent/15"
              aria-label="Widget title"
              maxLength={120}
            />
          ) : editable && onRename ? (
            <h3
              onDoubleClick={() => setEditingTitle(true)}
              className="min-w-0 cursor-text line-clamp-2 break-words text-[12px] font-semibold leading-tight text-fg-secondary"
              title={`${widget.title} (double-click to rename)`}
            >
              {widget.title}
            </h3>
          ) : (
            <h3 className="min-w-0 line-clamp-2 break-words text-[12px] font-semibold leading-tight text-fg-secondary" title={widget.title}>
              {widget.title}
            </h3>
          )}
          {subtitle && (
            <span className="min-w-0 shrink-[8] truncate text-[11px] text-fg-faint" title={`Project: ${subtitle}`}>
              {subtitle}
            </span>
          )}
        </div>
        {!readOnly && (
          <div
            className={clsx(
              'fm-no-drag flex items-center gap-0.5 transition-opacity',
              // Outside edit mode the buttons float over the header's right
              // edge when shown, so a narrow tile keeps the room for its title.
              editable
                ? 'shrink-0 opacity-100'
                : 'absolute right-1 top-1/2 -translate-y-1/2 rounded-md bg-surface-2 pl-1 opacity-0 focus-within:opacity-100 group-hover/widget:opacity-100',
            )}
            data-export-hide
          >
            <IconButton label="Widget settings" onClick={() => onEdit?.(widget)}>
              <Settings className="h-3.5 w-3.5" />
            </IconButton>
            <IconButton label="Duplicate widget" onClick={() => onDuplicate?.(widget)}>
              <Copy className="h-3.5 w-3.5" />
            </IconButton>
            <IconButton label="Delete widget" onClick={handleDelete} danger>
              <Trash2 className="h-3.5 w-3.5" />
            </IconButton>
          </div>
        )}
      </header>
      <div className="min-h-0 flex-1">
        <WidgetBoundary resetKey={JSON.stringify(widget)}>
          <WidgetBody widget={widget} />
        </WidgetBoundary>
      </div>
    </section>
  );
});

function IconButton({
  label,
  onClick,
  danger,
  children,
}: {
  label: string;
  onClick: () => void;
  danger?: boolean;
  children: ReactNode;
}) {
  return (
    <button
      type="button"
      onClick={onClick}
      title={label}
      aria-label={label}
      className={clsx(
        'rounded p-1 text-fg-faint transition-colors',
        danger ? 'hover:bg-danger/10 hover:text-danger' : 'hover:bg-tint hover:text-fg-secondary',
      )}
    >
      {children}
    </button>
  );
}
