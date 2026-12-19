import { type ReactNode } from 'react';
import clsx from 'clsx';

/**
 * Pattern A from the redesign (Rework.dc.html): a summary strip, a ranked
 * list in a card on the left and a detail panel for the selected row on the
 * right. The two columns wrap, so on a phone the detail sits under the list.
 *
 *   <RankedListDetail
 *     summary={<SummaryStrip value="70.9%" label="of cases repeat a step" sub="744 of 1,050">...</SummaryStrip>}
 *     list={<RankedListCard title="Steps that repeat" subtitle="...">{table}</RankedListCard>}
 *     detail={<>...</>}
 *     detailLabel="Selected activity"
 *   />
 */
export function RankedListDetail({
  summary,
  list,
  detail,
  detailLabel,
  detailWidth = 340,
  className,
}: {
  summary?: ReactNode;
  list: ReactNode;
  /** Contents of the detail panel. Leave out to show the list alone. */
  detail?: ReactNode;
  /** Accessible name of the detail panel. */
  detailLabel: string;
  /** Preferred width of the detail panel in px (340 on Rework, 320 on Cases). */
  detailWidth?: 320 | 340;
  className?: string;
}) {
  return (
    <div className={clsx('flex flex-col gap-3.5', className)}>
      {summary}
      <div className="flex flex-wrap items-start gap-3.5">
        <div className="min-w-0 flex-[1_1_560px]">{list}</div>
        {detail && (
          <aside
            aria-label={detailLabel}
            className={clsx(
              'box-border flex min-w-[280px] flex-col gap-4 rounded-xl border border-line bg-surface-2 p-[18px]',
              detailWidth === 320 ? 'flex-[0_1_320px]' : 'flex-[0_1_340px]',
            )}
          >
            {detail}
          </aside>
        )}
      </div>
    </div>
  );
}

/** The headline strip above the list: a big number, what it counts and a sentence of context. */
export function SummaryStrip({
  value,
  label,
  sub,
  emphasis = true,
  children,
  ariaLabel = 'Summary',
}: {
  value: ReactNode;
  label: ReactNode;
  /** Mono line under the label, e.g. "744 of 1,050". */
  sub?: ReactNode;
  /** Colour the number with the accent: it is a finding. */
  emphasis?: boolean;
  /** The explanatory paragraph on the right. */
  children?: ReactNode;
  ariaLabel?: string;
}) {
  return (
    <section
      aria-label={ariaLabel}
      className="flex flex-wrap items-center gap-x-10 gap-y-4 rounded-xl border border-line bg-surface-2 px-5 py-[18px]"
    >
      <div className="flex items-baseline gap-2.5">
        <span
          className={clsx(
            'text-[34px] font-semibold tabular-nums tracking-[-0.03em]',
            emphasis ? 'text-accent-strong' : 'text-fg',
          )}
        >
          {value}
        </span>
        <span className="text-[14px] text-fg-secondary">
          {label}
          {sub != null && (
            <>
              <br />
              <span className="font-mono text-[13px]">{sub}</span>
            </>
          )}
        </span>
      </div>
      {children && (
        <div className="m-0 flex-[1_1_360px] text-[14px] leading-normal text-fg-secondary [text-wrap:pretty]">
          {children}
        </div>
      )}
    </section>
  );
}

/** The list card: h2, a 12px hint, the body (usually a table) and an optional footer line. */
export function RankedListCard({
  id,
  title,
  subtitle,
  toolbar,
  footer,
  children,
}: {
  id?: string;
  title: ReactNode;
  subtitle?: ReactNode;
  /** Controls on the right of the title (filters, search). */
  toolbar?: ReactNode;
  footer?: ReactNode;
  children: ReactNode;
}) {
  return (
    <section aria-labelledby={id} className="min-w-0 overflow-hidden rounded-xl border border-line bg-surface-2">
      <div className="flex flex-wrap items-start justify-between gap-2.5 px-4 pb-3 pt-4">
        <div className="flex min-w-0 flex-col gap-[3px]">
          <h2 id={id} className="m-0 text-[16px] font-semibold text-fg">
            {title}
          </h2>
          {subtitle && <span className="text-[12px] text-fg-muted">{subtitle}</span>}
        </div>
        {toolbar && <div className="flex flex-wrap items-center gap-2">{toolbar}</div>}
      </div>
      {children}
      {footer && (
        <div className="border-t border-line-divider px-4 py-2.5 text-[12px] text-fg-muted">{footer}</div>
      )}
    </section>
  );
}

/**
 * The first cell of a ranked row: a full-width button that selects the row.
 * Pair it with `rankedRowClass(selected)` on the <tr>.
 */
export function RowSelectButton({
  selected,
  onSelect,
  children,
  mono = false,
  className,
}: {
  selected: boolean;
  onSelect: () => void;
  children: ReactNode;
  mono?: boolean;
  className?: string;
}) {
  return (
    <button
      type="button"
      onClick={onSelect}
      aria-pressed={selected}
      className={clsx(
        'min-h-[36px] w-full rounded-md px-1.5 text-left text-fg hover:text-accent-strong',
        mono ? 'font-mono text-[13px] font-medium' : 'text-[14px] font-medium',
        className,
      )}
    >
      {children}
    </button>
  );
}

/** Row background for the selected row: the soft accent, like the design. */
export function rankedRowClass(selected: boolean): string {
  return selected ? '[&>td]:!bg-accent-soft [&>th]:!bg-accent-soft' : '';
}

/** An 8px meter with a tinted track. `share` is 0 to 1. */
export function RankBar({
  share,
  tone = 'accent',
  className,
}: {
  share: number;
  /** accent for a finding, muted for something marked as fine, ink for neutral data. */
  tone?: 'accent' | 'muted' | 'ink' | 'info';
  className?: string;
}) {
  const w = Math.max(0, Math.min(1, share)) * 100;
  return (
    <span aria-hidden className={clsx('block h-2 flex-1 overflow-hidden rounded-[3px] bg-tint', className)}>
      <span
        className={clsx(
          'block h-2',
          tone === 'accent' && 'bg-accent/70',
          tone === 'muted' && 'bg-fg-faint',
          tone === 'ink' && 'bg-ink',
          tone === 'info' && 'bg-info',
        )}
        style={{ width: `${Math.max(w > 0 ? 1 : 0, w)}%` }}
      />
    </span>
  );
}

/** Top of the detail panel: a muted eyebrow, the 20px name and a sentence. */
export function DetailHeader({
  eyebrow,
  title,
  mono = false,
  children,
}: {
  eyebrow: ReactNode;
  title: ReactNode;
  mono?: boolean;
  children?: ReactNode;
}) {
  return (
    <div className="flex flex-col gap-1.5">
      <span className="text-[12px] text-fg-muted">{eyebrow}</span>
      <h2
        className={clsx(
          'm-0 break-words text-[20px] text-fg',
          mono ? 'font-mono font-medium' : 'font-semibold tracking-[-0.02em]',
        )}
      >
        {title}
      </h2>
      {children && <div className="text-[13px] leading-normal text-fg-secondary">{children}</div>}
    </div>
  );
}

/** A grey inset box inside the detail panel (a question, a setting). */
export function DetailInset({ title, children }: { title?: ReactNode; children: ReactNode }) {
  return (
    <div className="flex flex-col gap-2.5 rounded-[10px] bg-surface-0 p-3.5">
      {title && <span className="text-[13px] font-semibold text-fg">{title}</span>}
      {children}
    </div>
  );
}

/** Two small facts side by side (Duration, Events). */
export function DetailFacts({ facts }: { facts: { label: string; value: ReactNode }[] }) {
  return (
    <div className="grid grid-cols-2 gap-2">
      {facts.map((f) => (
        <div key={f.label} className="flex flex-col gap-0.5 rounded-lg bg-surface-0 p-2.5">
          <span className="text-[11px] text-fg-muted">{f.label}</span>
          <span className="font-mono text-[14px] font-medium text-fg">{f.value}</span>
        </div>
      ))}
    </div>
  );
}

/** The action stack at the bottom of the detail panel: one primary, then up to two secondaries side by side. */
export function DetailActions({ primary, secondary, note }: { primary?: ReactNode; secondary?: ReactNode[]; note?: ReactNode }) {
  return (
    <div className="mt-auto flex flex-col gap-2 [&_a]:h-[38px] [&_button]:h-[38px]">
      {primary}
      {secondary && secondary.length > 0 && (
        <div className="flex gap-2 [&>*]:flex-1 [&>*]:justify-center">{secondary}</div>
      )}
      {note}
    </div>
  );
}
