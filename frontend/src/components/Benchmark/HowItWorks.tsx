import { type ReactNode } from 'react';
import { ChevronDown } from 'lucide-react';
import clsx from 'clsx';

/**
 * A closed "How it works" line that opens into a short explanation and
 * numbered steps. Takes the place of the old coral FeatureGuide banner on
 * the comparison and insight pages.
 *
 *   <HowItWorks lead="..." steps={['Pick logs', 'Read the table']} />
 */
export function HowItWorks({
  lead,
  steps,
  className,
}: {
  lead?: ReactNode;
  steps?: ReactNode[];
  className?: string;
}) {
  return (
    <details className={clsx('group rounded-xl border border-line bg-surface-2', className)}>
      <summary className="flex cursor-pointer list-none items-center gap-1.5 px-4 py-2.5 text-[13px] text-fg-secondary hover:text-fg [&::-webkit-details-marker]:hidden">
        <ChevronDown size={14} aria-hidden className="-rotate-90 transition-transform group-open:rotate-0" />
        How it works
      </summary>
      <div className="border-t border-line-divider px-4 py-3 text-[13px] leading-relaxed text-fg-secondary">
        {lead && <p className="m-0">{lead}</p>}
        {steps && steps.length > 0 && (
          <ol className={clsx('m-0 list-decimal space-y-1 pl-5', lead && 'mt-2')}>
            {steps.map((s, i) => (
              <li key={i}>{s}</li>
            ))}
          </ol>
        )}
      </div>
    </details>
  );
}
