import { type ReactNode } from 'react';
import clsx from 'clsx';
import { PageHeader } from '@/components/ui';
import { useActiveContextStore } from '@/components/Layout/useActiveContext';

// Shared pieces for the time and relationship views (timelines, calendar,
// workload, drift, timing variability, eventually-follows, clusters). They
// follow the viz artboards in .design-handoff and read every colour from the
// theme tokens in index.css, so light and dark both work.

// ─── Colours ────────────────────────────────────────────────────────────────

const TOKEN = (name: string, alpha?: number) =>
  alpha === undefined ? `rgb(var(${name}))` : `rgb(var(${name}) / ${alpha})`;

export const vizColor = {
  info: TOKEN('--c-info'),
  accent: TOKEN('--c-accent'),
  accentStrong: TOKEN('--c-accent-h'),
  fg: TOKEN('--c-fg'),
  fgSecondary: TOKEN('--c-fg2'),
  fgMuted: TOKEN('--c-fgm'),
  surface: TOKEN('--c-s2'),
  ground: TOKEN('--c-s0'),
  tint: TOKEN('--c-tint'),
  line: TOKEN('--c-line'),
  lineStrong: TOKEN('--c-lines'),
  divider: TOKEN('--c-divider'),
  onInk: TOKEN('--c-on-ink'),
};

/** The info blue mixed into the card colour. `share` is 0 to 100. */
export function infoTint(share: number): string {
  return `color-mix(in srgb, ${vizColor.info} ${Math.round(share)}%, ${vizColor.surface})`;
}

/**
 * Sequential ramp for heatmaps: card colour at 0, full info blue at 1, and a
 * deeper shade of it past that in the light theme. Theme aware through the
 * tokens, so it needs no dark variant of its own.
 */
export function heatFill(t: number): string {
  const v = Math.max(0, Math.min(1, t));
  if (v <= 0.75) return infoTint(6 + (v / 0.75) * 94);
  // The last quarter darkens the blue towards the text colour of the theme,
  // which is near black in light mode and near white in dark mode.
  const extra = ((v - 0.75) / 0.25) * 45;
  return `color-mix(in srgb, ${vizColor.info} ${100 - extra}%, ${vizColor.fg})`;
}

/** Text colour that stays readable on heatFill(t). */
export function heatText(t: number): string {
  return t > 0.55 ? vizColor.onInk : vizColor.fg;
}

/** "Fewer ... More" legend for a heat ramp. */
export function HeatLegend({ low, high, width = 120 }: { low: string; high: string; width?: number }) {
  const stops = [0, 0.25, 0.5, 0.75, 1].map((t) => heatFill(t)).join(', ');
  return (
    <span className="flex items-center gap-2 text-[12px] text-fg-secondary">
      {low}
      <span aria-hidden className="h-2.5 rounded-[3px]" style={{ width, background: `linear-gradient(90deg, ${stops})` }} />
      {high}
    </span>
  );
}

/**
 * Categorical colours for activities. Built from the theme tokens. The
 * accent is left out on purpose: it marks findings, not categories.
 */
export const CATEGORY_COLORS = [
  vizColor.info,
  TOKEN('--c-success'),
  `color-mix(in srgb, ${vizColor.info} 50%, ${TOKEN('--c-danger')})`,
  vizColor.fg,
  TOKEN('--c-warning'),
  `color-mix(in srgb, ${vizColor.info} 45%, ${TOKEN('--c-success')})`,
  vizColor.fgMuted,
];

/** Colour for activities outside the named categories. */
export const OTHER_COLOR = TOKEN('--c-fgg', 0.45);

// ─── Formatting ─────────────────────────────────────────────────────────────

/** Compact duration: 45s, 13m, 1.1h, 3.6d, 1.2y. */
export function shortDuration(seconds: number | null | undefined): string {
  if (seconds == null || !Number.isFinite(seconds)) return '-';
  const s = Math.abs(seconds);
  if (s < 60) return `${Math.round(s)}s`;
  if (s < 3600) return `${Math.round(s / 60)}m`;
  if (s < 86400) return `${(s / 3600).toFixed(s < 36000 ? 1 : 0)}h`;
  if (s < 86400 * 365) return `${(s / 86400).toFixed(s < 864000 ? 1 : 0)}d`;
  return `${(s / (86400 * 365)).toFixed(1)}y`;
}

export const fmtInt = (n: number) => Math.round(n).toLocaleString('en-US');

// ─── Log time scale ─────────────────────────────────────────────────────────

const MIN = 60;
const HOUR = 3600;
const DAY = 86400;

const LOG_TICKS: [number, string][] = [
  [MIN, '1 min'],
  [HOUR, '1 hour'],
  [DAY, '1 day'],
  [7 * DAY, '1 week'],
  [30 * DAY, '1 month'],
  [182 * DAY, '6 months'],
  [365 * DAY, '1 year'],
  [5 * 365 * DAY, '5 years'],
];

/**
 * A log10 scale for durations in seconds, from `lo` to `hi`. Returns the
 * position (0 to 100) of a duration and the ticks that fall inside.
 */
export function logTimeScale(lo: number, hi: number) {
  const a = Math.log10(Math.max(1, lo));
  const b = Math.max(a + 0.5, Math.log10(Math.max(1, hi)));
  const x = (sec: number) => ((Math.log10(Math.max(1, sec)) - a) / (b - a)) * 100;
  const ticks = LOG_TICKS.filter(([s]) => {
    const p = x(s);
    return p >= -0.5 && p <= 100.5;
  })
    .map(([s, label]) => ({ x: x(s), label }))
    // Keep labels at least 8% apart so they don't run into each other.
    .filter((t, i, all) => i === 0 || t.x - all[i - 1].x >= 8 || i === all.length - 1)
    .filter((t, i, all) => i === all.length - 1 || i === 0 || all[i + 1].x - t.x >= 8);
  return { x, ticks };
}

// ─── Layout pieces ──────────────────────────────────────────────────────────

/** The viz page header: breadcrumb "log name / All analyses", title, line. */
export function VizPageHeader({
  eventLogId,
  title,
  subtitle,
  actions,
}: {
  eventLogId: string;
  title: string;
  subtitle: ReactNode;
  actions?: ReactNode;
}) {
  const log = useActiveContextStore((s) => (s.log?.id === eventLogId ? s.log : null));
  return (
    <PageHeader
      level="sub"
      title={title}
      subtitle={subtitle}
      actions={actions}
      breadcrumb={[
        { label: log?.name ?? 'Event log', to: `/process/${eventLogId}`, mono: true },
        { label: 'All analyses', to: `/process/${eventLogId}?tab=analysis` },
      ]}
    />
  );
}

/** Right-aligned control row: a 13px label and its control. */
export function VizControl({ label, children, className }: { label?: string; children: ReactNode; className?: string }) {
  return (
    <div className={clsx('flex flex-wrap items-center gap-2.5', className)}>
      {label && <span className="text-[13px] text-fg-secondary">{label}</span>}
      {children}
    </div>
  );
}

/** Small headline tile from the viz artboards: label, value, optional line. */
export function VizStat({
  label,
  value,
  unit,
  note,
  size = 'md',
}: {
  label: ReactNode;
  value: ReactNode;
  unit?: ReactNode;
  note?: ReactNode;
  size?: 'md' | 'lg';
}) {
  return (
    <div className="flex min-w-0 flex-col gap-1 rounded-xl border border-line bg-surface-2 px-4 py-3.5">
      <span className="text-[12px] text-fg-muted">{label}</span>
      <span className={clsx('font-semibold tabular-nums text-fg', size === 'lg' ? 'text-[26px] leading-tight' : 'text-[22px] leading-tight')}>
        {value}
        {unit && <span className="ml-1.5 text-[14px] font-normal text-fg-secondary">{unit}</span>}
      </span>
      {note && <span className="text-[12px] text-fg-secondary">{note}</span>}
    </div>
  );
}

/** A plain or warning message box: bold title, then one or two sentences. */
export function VizNotice({
  title,
  children,
  tone = 'neutral',
  className,
}: {
  title?: ReactNode;
  children: ReactNode;
  tone?: 'neutral' | 'warning';
  className?: string;
}) {
  return (
    <div
      className={clsx(
        'flex flex-col gap-1 rounded-[10px] border px-4 py-3.5',
        tone === 'warning' ? 'border-warning-line bg-warning-soft text-warning-strong' : 'border-line bg-surface-2 text-fg-secondary',
        className,
      )}
    >
      {title && <span className={clsx('text-[14px] font-semibold', tone === 'neutral' && 'text-fg')}>{title}</span>}
      <span className="text-[13px] leading-normal">{children}</span>
    </div>
  );
}

/** White card used by every chart: 1px border, 12px radius. */
export function VizCard({
  children,
  className,
  label,
  labelledBy,
}: {
  children: ReactNode;
  className?: string;
  label?: string;
  labelledBy?: string;
}) {
  return (
    <section
      aria-label={label}
      aria-labelledby={labelledBy}
      className={clsx('min-w-0 rounded-xl border border-line bg-surface-2', className)}
    >
      {children}
    </section>
  );
}
