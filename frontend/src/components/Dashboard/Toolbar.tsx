import { useEffect, useRef, useState } from 'react';
import type { ReactNode } from 'react';
import clsx from 'clsx';
import { format as fmtDate } from 'date-fns';
import { ChevronDown, RotateCw } from 'lucide-react';

export type RefreshInterval = 0 | 60 | 300 | 900;

export const REFRESH_OPTIONS: Array<{ value: RefreshInterval; label: string }> = [
  { value: 0, label: 'Off' },
  { value: 60, label: 'Every minute' },
  { value: 300, label: 'Every 5 minutes' },
  { value: 900, label: 'Every 15 minutes' },
];

export function asRefreshInterval(v: unknown): RefreshInterval {
  return v === 60 || v === 300 || v === 900 ? v : 0;
}

function useNow(intervalMs: number) {
  const [now, setNow] = useState(() => Date.now());
  useEffect(() => {
    const t = window.setInterval(() => setNow(Date.now()), intervalMs);
    return () => window.clearInterval(t);
  }, [intervalMs]);
  return now;
}

function updatedText(at: number | null, now: number): string {
  if (!at) return 'Not loaded yet';
  const s = Math.max(0, Math.round((now - at) / 1000));
  if (s < 10) return 'Updated just now';
  if (s < 60) return `Updated ${s}s ago`;
  const m = Math.round(s / 60);
  if (m < 60) return `Updated ${m} min ago`;
  return `Updated ${fmtDate(at, 'HH:mm')}`;
}

/** Manual refresh, the auto-refresh interval and the last update time. */
export function RefreshControl({
  interval,
  onIntervalChange,
  onRefresh,
  lastUpdated,
  busy,
  canEdit = true,
}: {
  interval: RefreshInterval;
  onIntervalChange: (v: RefreshInterval) => void;
  onRefresh: () => void;
  lastUpdated: number | null;
  busy?: boolean;
  canEdit?: boolean;
}) {
  const now = useNow(15_000);
  return (
    <div className="flex items-center gap-1.5" data-export-hide>
      <span
        className="hidden text-[12px] tabular-nums text-fg-muted md:inline"
        title={lastUpdated ? fmtDate(lastUpdated, 'd MMM yyyy HH:mm:ss') : undefined}
      >
        {updatedText(lastUpdated, now)}
      </span>
      <div className="flex h-8 items-stretch overflow-hidden rounded-lg border border-line bg-surface-2">
        <button
          type="button"
          onClick={onRefresh}
          className="flex items-center px-2 text-fg-muted transition-colors hover:bg-surface-3 hover:text-fg"
          title="Refresh every widget"
          aria-label="Refresh every widget"
        >
          <RotateCw className={clsx('h-3.5 w-3.5', busy && 'animate-spin')} />
        </button>
        <label className="flex items-center border-l border-line">
          <span className="sr-only">Auto-refresh</span>
          <select
            value={interval}
            disabled={!canEdit}
            onChange={(e) => onIntervalChange(asRefreshInterval(Number(e.target.value)))}
            className="h-full cursor-pointer appearance-none bg-transparent pl-2 pr-6 text-[12px] font-medium text-fg-secondary focus:outline-none"
            title="Auto-refresh"
            style={{
              backgroundImage:
                'linear-gradient(45deg, transparent 50%, currentColor 50%), linear-gradient(135deg, currentColor 50%, transparent 50%)',
              backgroundPosition: 'calc(100% - 11px) 50%, calc(100% - 7px) 50%',
              backgroundSize: '4px 4px, 4px 4px',
              backgroundRepeat: 'no-repeat',
            }}
          >
            {REFRESH_OPTIONS.map((o) => (
              <option key={o.value} value={o.value}>
                {o.value === 0 ? 'Auto-refresh off' : o.label}
              </option>
            ))}
          </select>
        </label>
      </div>
    </div>
  );
}

/** A button with a small dropdown menu. */
/**
 * Which edge of the trigger a popover should line up with. The toolbar wraps
 * under long dashboard titles, so a trigger can sit near either edge of the
 * page; a popover anchored to the wrong edge slides under the sidebar or off
 * screen.
 */
export function popoverAlign(anchor: HTMLElement | null, width: number): 'left' | 'right' {
  if (!anchor) return 'right';
  const rect = anchor.getBoundingClientRect();
  return rect.left + width <= window.innerWidth - 8 ? 'left' : 'right';
}

export function MenuButton({
  label,
  icon,
  items,
}: {
  label: string;
  icon: ReactNode;
  items: Array<{ label: string; hint?: string; icon: ReactNode; onSelect: () => void; disabled?: boolean }>;
}) {
  const [open, setOpen] = useState(false);
  const [align, setAlign] = useState<'left' | 'right'>('right');
  const ref = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (!open) return;
    setAlign(popoverAlign(ref.current, 240));
    const onDown = (e: MouseEvent) => {
      if (ref.current && !ref.current.contains(e.target as Node)) setOpen(false);
    };
    const onKey = (e: KeyboardEvent) => e.key === 'Escape' && setOpen(false);
    document.addEventListener('mousedown', onDown);
    document.addEventListener('keydown', onKey);
    return () => {
      document.removeEventListener('mousedown', onDown);
      document.removeEventListener('keydown', onKey);
    };
  }, [open]);
  return (
    <div ref={ref} className="relative">
      <button
        type="button"
        onClick={() => setOpen((o) => !o)}
        aria-expanded={open}
        aria-haspopup="menu"
        className="btn-secondary h-8 px-2.5 py-0 text-[12px]"
      >
        {icon}
        {label}
        <ChevronDown className="h-3 w-3 text-fg-faint" />
      </button>
      {open && (
        <div
          role="menu"
          className={`absolute ${align === 'left' ? 'left-0' : 'right-0'} top-full z-40 mt-1.5 w-60 rounded-xl border border-line bg-surface-2 p-1`}
          style={{ boxShadow: 'var(--shadow-lg)' }}
        >
          {items.map((it) => (
            <button
              key={it.label}
              type="button"
              role="menuitem"
              disabled={it.disabled}
              onClick={() => {
                setOpen(false);
                it.onSelect();
              }}
              className="flex w-full items-start gap-2.5 rounded-lg px-2.5 py-2 text-left hover:bg-tint disabled:opacity-50"
            >
              <span className="mt-0.5 text-fg-faint">{it.icon}</span>
              <span>
                <span className="block text-[12px] font-medium text-fg">{it.label}</span>
                {it.hint && <span className="block text-[11px] text-fg-muted">{it.hint}</span>}
              </span>
            </button>
          ))}
        </div>
      )}
    </div>
  );
}

// ── Export ───────────────────────────────────────────────────────────────────

function cssRgb(varName: string, fallback: string): string {
  const raw = getComputedStyle(document.documentElement).getPropertyValue(varName).trim();
  return raw ? `rgb(${raw.split(/\s+/).join(', ')})` : fallback;
}

function safeFileName(name: string): string {
  return name.replace(/[^\w.-]+/g, '-').replace(/-+/g, '-').replace(/^-|-$/g, '').slice(0, 80) || 'dashboard';
}

/** Render the dashboard node to a PNG and download it. */
export async function exportPng(node: HTMLElement, name: string): Promise<void> {
  const { toPng } = await import('html-to-image');
  node.setAttribute('data-exporting', 'true');
  try {
    // Let the export-only heading lay out before measuring.
    await new Promise((r) => requestAnimationFrame(() => r(null)));
    const width = node.offsetWidth;
    const height = node.offsetHeight;
    const pad = 24;
    const url = await toPng(node, {
      pixelRatio: 2,
      width: width + pad * 2,
      height: height + pad * 2,
      style: {
        padding: `${pad}px`,
        width: `${width}px`,
        height: `${height}px`,
        boxSizing: 'content-box',
        margin: '0',
      },
      backgroundColor: cssRgb('--c-s0', '#f8f9fb'),
      filter: (el) => !(el instanceof HTMLElement && el.dataset.exportHide !== undefined),
      // Fonts are embedded by fetching their stylesheets. The browser blocks
      // reading rules of the cross-origin font sheet and html-to-image logs
      // that, but it still fetches the font files, so the export keeps them.
      onImageErrorHandler: () => undefined,
    });
    const a = document.createElement('a');
    a.href = url;
    a.download = `${safeFileName(name)}-${fmtDate(new Date(), 'yyyy-MM-dd')}.png`;
    document.body.appendChild(a);
    a.click();
    a.remove();
  } finally {
    node.removeAttribute('data-exporting');
  }
}

// A4 landscape at 96 dpi minus 10mm margins on each side.
const PRINT_WIDTH_PX = 1046;

/**
 * Print the dashboard through the browser, which offers "Save as PDF". The
 * print stylesheet in index.css hides the app chrome; this scales the grid
 * down to fit the page width.
 */
export function printDashboard(node: HTMLElement) {
  const width = node.getBoundingClientRect().width;
  const zoom = width > PRINT_WIDTH_PX ? PRINT_WIDTH_PX / width : 1;
  node.style.setProperty('--fm-print-zoom', zoom.toFixed(3));
  node.style.setProperty('--fm-print-width', `${Math.round(width)}px`);
  document.body.classList.add('fm-printing-dashboard');
  const cleanup = () => {
    document.body.classList.remove('fm-printing-dashboard');
    node.style.removeProperty('--fm-print-zoom');
    node.style.removeProperty('--fm-print-width');
    window.removeEventListener('afterprint', cleanup);
  };
  window.addEventListener('afterprint', cleanup);
  window.print();
}

