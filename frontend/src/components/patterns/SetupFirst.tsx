import { type ReactNode } from 'react';
import clsx from 'clsx';

export interface SetupStep {
  /** Bold step title, e.g. "What counts as late?". */
  title: ReactNode;
  /** One line under the title saying why the setting matters. */
  hint?: ReactNode;
  /** The control(s) for this step. */
  children?: ReactNode;
  /** `running` turns the number blue (work in progress), `done` green. */
  state?: 'todo' | 'running' | 'done';
}

/**
 * Pattern B from the redesign (CasesAtRisk.dc.html): an analysis that needs
 * a few settings and a run before it has anything to show. A card with a
 * heading, a sentence and numbered steps on the left; what the user will get
 * on the right.
 *
 *   <SetupFirst
 *     title="Spot cases before they breach the SLA"
 *     description="FlowMiner learns from finished cases, then ..."
 *     steps={[{ title: 'What counts as late?', hint: '...', children: <input /> }, ...]}
 *     aside={<SetupAsideCard title="Models">...</SetupAsideCard>}
 *   />
 */
export function SetupFirst({
  title,
  description,
  steps,
  aside,
  id = 'setup-h',
  className,
}: {
  title: ReactNode;
  description?: ReactNode;
  steps: SetupStep[];
  aside?: ReactNode;
  id?: string;
  className?: string;
}) {
  return (
    <div className={clsx('flex flex-wrap items-start gap-3.5', className)}>
      <section
        aria-labelledby={id}
        className="flex min-w-0 flex-[1_1_560px] flex-col overflow-hidden rounded-xl border border-line bg-surface-2"
      >
        <div className="flex flex-col gap-1.5 border-b border-line-divider px-6 pb-[18px] pt-[22px] max-sm:px-4">
          <h2 id={id} className="m-0 text-[20px] font-semibold tracking-[-0.02em] text-fg">
            {title}
          </h2>
          {description && (
            <p className="m-0 max-w-[640px] text-[14px] leading-normal text-fg-secondary [text-wrap:pretty]">
              {description}
            </p>
          )}
        </div>
        <ol className="m-0 list-none p-0">
          {steps.map((step, i) => (
            <li
              key={i}
              className="flex gap-4 border-b border-line-divider px-6 py-5 last:border-b-0 max-sm:gap-3 max-sm:px-4"
            >
              <span
                aria-hidden
                className={clsx(
                  'flex h-7 w-7 shrink-0 items-center justify-center rounded-full font-mono text-[12px]',
                  step.state === 'running'
                    ? 'bg-info text-white dark:text-surface-0'
                    : step.state === 'done'
                      ? 'bg-success text-white dark:text-surface-0'
                      : 'bg-ink text-ink-fg',
                )}
              >
                {i + 1}
              </span>
              <div className="flex min-w-0 flex-1 flex-col gap-3">
                <div className="flex flex-col gap-0.5">
                  <span className="text-[15px] font-semibold text-fg">{step.title}</span>
                  {step.hint && <span className="text-[13px] text-fg-secondary">{step.hint}</span>}
                </div>
                {step.children}
              </div>
            </li>
          ))}
        </ol>
      </section>
      {aside && (
        <aside aria-label="What you will get" className="box-border flex min-w-[280px] flex-[0_1_340px] flex-col gap-3.5">
          {aside}
        </aside>
      )}
    </div>
  );
}

/** A white card in the setup aside with a 15px heading. */
export function SetupAsideCard({ title, children }: { title: ReactNode; children: ReactNode }) {
  return (
    <div className="flex flex-col gap-3 rounded-xl border border-line bg-surface-2 p-[18px]">
      <h2 className="m-0 text-[15px] font-semibold text-fg">{title}</h2>
      {children}
    </div>
  );
}

/** Grey placeholder rows that hint at the result's shape. Decorative. */
export function SetupPreview({ rows = 3 }: { rows?: number }) {
  return (
    <div aria-hidden className="flex flex-col gap-2">
      {Array.from({ length: rows }, (_, i) => (
        <div key={i} className="flex items-center gap-2.5">
          <span className="h-2.5 w-9 rounded-[3px] bg-surface-4" />
          <span className="h-2.5 flex-1 rounded-[3px] bg-tint" />
          <span className={clsx('h-[18px] w-10 rounded-[5px]', i < rows - 1 ? 'bg-accent-soft' : 'bg-tint')} />
        </div>
      ))}
    </div>
  );
}

/** A bulleted "you'll see" list for the setup aside. */
export function SetupBullets({ items, footnote }: { items: ReactNode[]; footnote?: ReactNode }) {
  return (
    <>
      <ul className="m-0 flex list-disc flex-col gap-1.5 pl-[18px] text-[13px] leading-[1.45] text-fg-secondary">
        {items.map((it, i) => (
          <li key={i}>{it}</li>
        ))}
      </ul>
      {footnote && <span className="text-[12px] leading-[1.45] text-fg-muted">{footnote}</span>}
    </>
  );
}
