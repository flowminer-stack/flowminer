import type { ReactNode } from 'react';

/** A row of small numbers at the top of an OCPM analysis panel. */
export function MiniStats({ items }: { items: { label: string; value: ReactNode }[] }) {
  return (
    <dl className="m-0 grid grid-cols-[repeat(auto-fit,minmax(130px,1fr))] gap-2.5">
      {items.map((it) => (
        <div key={it.label} className="rounded-[10px] border border-line bg-surface-1 px-3.5 py-2.5">
          <dt className="text-[12px] text-fg-muted">{it.label}</dt>
          <dd className="m-0 mt-0.5 font-mono text-[18px] font-medium tabular-nums text-fg">{it.value}</dd>
        </div>
      ))}
    </dl>
  );
}
