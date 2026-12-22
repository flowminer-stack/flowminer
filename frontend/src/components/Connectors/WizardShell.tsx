import { type ReactNode } from 'react';
import { useDocumentTitle } from '@/components/ui/documentTitle';
import { Link } from 'react-router-dom';
import clsx from 'clsx';
import { Check } from 'lucide-react';
import { STEP_LABEL, type StepId, MARK_CLASS, markTone } from './catalog';

// The full-screen frame of the connection flow (ConnChoose to ConnSync):
// a white top bar with the title, the step list and Cancel, the page, and a
// sticky footer with Back, a note and the next step.

export function FlowLogo({ size = 22 }: { size?: number }) {
  return (
    <svg width={size} height={size} viewBox="0 0 26 26" fill="none" aria-hidden="true">
      <path d="M5 19L13 7L21 19" className="stroke-fg" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" />
      <circle cx="5" cy="19" r="3.2" className="fill-fg" />
      <circle cx="13" cy="7" r="3.2" className="fill-fg" />
      <circle cx="21" cy="19" r="3.2" className="fill-accent" />
    </svg>
  );
}

const CIRCLE = 'flex h-[22px] w-[22px] shrink-0 items-center justify-center rounded-full box-border';

export function StepList({
  steps,
  current,
  allDone = false,
  more = false,
}: {
  steps: StepId[];
  current: StepId;
  /** The last step finished: every circle shows a tick. */
  allDone?: boolean;
  /** Add "… Depends on the source" after the steps (the chooser). */
  more?: boolean;
}) {
  const at = steps.indexOf(current);
  const items: ReactNode[] = [];
  steps.forEach((s, i) => {
    const done = allDone || i < at;
    const isCurrent = i === at && !allDone;
    if (i > 0) items.push(<li key={`sep-${s}`} aria-hidden className="h-px w-5 bg-fg-faint/60 max-sm:hidden" />);
    items.push(
      <li
        key={s}
        aria-current={i === at ? 'step' : undefined}
        className={clsx(
          'flex items-center gap-1.5',
          isCurrent ? 'font-semibold text-fg' : done ? 'text-fg-secondary' : 'text-fg-muted',
          // On a phone only the current step keeps its label.
          !isCurrent && 'max-sm:[&>span.lbl]:sr-only',
        )}
      >
        <span
          className={clsx(
            CIRCLE,
            done && 'bg-success/10 text-success',
            isCurrent && 'bg-ink font-mono text-[11px] text-ink-fg',
            !done && !isCurrent && 'border-[1.5px] border-fg-faint font-mono text-[11px]',
          )}
        >
          {done ? <Check size={12} strokeWidth={2.4} aria-hidden /> : i + 1}
          {done && <span className="sr-only">Done: </span>}
        </span>
        <span className="lbl">{STEP_LABEL[s]}</span>
      </li>,
    );
  });
  if (more) {
    items.push(<li key="sep-more" aria-hidden className="h-px w-6 bg-fg-faint/60 max-sm:hidden" />);
    items.push(
      <li key="more" className="flex items-center gap-1.5 text-fg-muted max-sm:[&>span.lbl]:sr-only">
        <span className={clsx(CIRCLE, 'border-[1.5px] border-dashed border-fg-faint font-mono text-[11px]')}>…</span>
        <span className="lbl">Depends on the source</span>
      </li>,
    );
  }
  return (
    <ol aria-label="Steps" className="order-3 m-0 flex w-full list-none items-center justify-center gap-2 p-0 text-[13px] md:order-none md:mx-auto md:w-auto">
      {items}
    </ol>
  );
}

export interface WizardShellProps {
  projectName?: string;
  stepList: ReactNode;
  closeTo: string;
  closeLabel?: string;
  footer?: ReactNode;
  children: ReactNode;
}

export function WizardShell({ projectName, stepList, closeTo, closeLabel = 'Cancel', footer, children }: WizardShellProps) {
  useDocumentTitle(['Connect a system', projectName]);
  return (
    <div className="flex min-h-screen flex-col bg-surface-0 text-fg antialiased">
      <div className="flex flex-wrap items-center gap-x-6 gap-y-3 border-b border-line bg-surface-2 px-[clamp(16px,3vw,32px)] py-3.5">
        <div className="flex min-w-0 items-center gap-2.5">
          <FlowLogo />
          <span className="text-[15px] font-semibold">Connect a system</span>
          {projectName && <span className="truncate text-[14px] text-fg-muted">to {projectName}</span>}
        </div>
        {stepList}
        <Link to={closeTo} className="ml-auto text-[14px] text-fg-secondary no-underline hover:text-accent-strong md:ml-0">
          {closeLabel}
        </Link>
      </div>
      <main className="box-border flex-1 px-[clamp(16px,3vw,32px)] pb-8 pt-7">{children}</main>
      {footer}
    </div>
  );
}

export function WizardFooter({ back, note, children }: { back?: ReactNode; note?: ReactNode; children?: ReactNode }) {
  return (
    <footer className="sticky bottom-0 z-10 flex flex-wrap items-center gap-3 border-t border-line bg-surface-2 px-[clamp(16px,3vw,32px)] py-3.5">
      {back}
      {note && <span className="ml-auto text-[13px] text-fg-muted max-sm:order-first max-sm:ml-0 max-sm:w-full">{note}</span>}
      <div className={clsx('flex items-center gap-3', !note && 'ml-auto')}>{children}</div>
    </footer>
  );
}

// Footer buttons are 40px in the artboards.
export const FOOT_BTN = 'h-10 px-4 text-[14px] rounded-[9px]';

/** The coloured square with the source's first letter. */
export function SourceMark({ type, label, size = 30 }: { type: string; label: string; size?: 30 | 36 | 40 }) {
  return (
    <span
      aria-hidden
      className={clsx(
        'flex shrink-0 items-center justify-center font-bold',
        size === 30 && 'h-[30px] w-[30px] rounded-lg text-[13px]',
        size === 36 && 'h-9 w-9 rounded-[9px] text-[15px]',
        size === 40 && 'h-10 w-10 rounded-[10px] text-[16px]',
        MARK_CLASS[markTone(type)],
      )}
    >
      {label.charAt(0).toUpperCase()}
    </span>
  );
}
