import { useId } from 'react';
import clsx from 'clsx';
import type { Diagram } from './treeLayout';

/**
 * Draws a laid-out process tree (see treeLayout.ts): lines and arrows in one
 * SVG, tasks, gateways and events as positioned HTML so labels wrap and stay
 * crisp. `hit` marks search matches; `dimOthers` greys the rest out.
 */
export function TreeDiagram({
  diagram,
  hit,
  dimOthers = false,
  className,
}: {
  diagram: Diagram;
  hit?: (label: string) => boolean;
  dimOthers?: boolean;
  className?: string;
}) {
  const marker = useId().replace(/:/g, '');
  return (
    <div className={clsx('relative shrink-0', className)} style={{ width: diagram.w, height: diagram.h }}>
      <svg
        width={diagram.w}
        height={diagram.h}
        viewBox={`0 0 ${diagram.w} ${diagram.h}`}
        aria-hidden
        className="absolute inset-0 overflow-visible"
        fill="none"
        strokeWidth={1.6}
        style={{ stroke: 'rgb(var(--c-fgf))' }}
      >
        <defs>
          <marker id={marker} viewBox="0 0 8 8" refX="7" refY="4" markerWidth="8" markerHeight="8" markerUnits="userSpaceOnUse" orient="auto">
            <path d="M0 0L8 4L0 8z" style={{ fill: 'rgb(var(--c-fgf))' }} stroke="none" />
          </marker>
        </defs>
        {diagram.prims.map((p, i) =>
          p.t === 'path' ? (
            <path
              key={i}
              d={p.d}
              strokeDasharray={p.dashed ? '4 4' : undefined}
              strokeLinejoin="round"
              markerEnd={p.arrow ? `url(#${marker})` : undefined}
            />
          ) : null,
        )}
      </svg>
      {diagram.prims.map((p, i) => {
        if (p.t === 'task') {
          const isHit = hit?.(p.label) ?? false;
          return (
            <div
              key={i}
              className={clsx(
                'absolute flex items-center justify-center gap-1.5 rounded-[10px] px-2 text-center text-[13px] font-medium leading-[17px]',
                isHit
                  ? 'border-[1.5px] border-accent bg-accent-soft text-accent-strong'
                  : p.repeat
                    ? 'border-[1.5px] border-info bg-info/10 text-fg'
                    : 'border-[1.5px] border-fg-secondary bg-surface-2 text-fg',
                dimOthers && hit && !isHit && 'opacity-40',
              )}
              style={{ left: p.x, top: p.y, width: p.w, height: p.h }}
            >
              <span className="min-w-0 break-words">{p.label}</span>
              {p.repeat && (
                <span title="Can repeat" aria-label="can repeat" className="shrink-0 text-info">
                  ↻
                </span>
              )}
            </div>
          );
        }
        if (p.t === 'gw')
          return (
            <div
              key={i}
              role="img"
              aria-label={
                p.kind === 'and'
                  ? p.role === 'split'
                    ? 'Parallel split'
                    : 'Parallel join'
                  : p.role === 'split'
                    ? 'Choice'
                    : 'Choice join'
              }
              className={clsx(
                'absolute flex h-8 w-8 items-center justify-center font-semibold text-ink-fg',
                p.kind === 'and' ? 'bg-ink text-[18px]' : 'bg-fg-secondary text-[15px]',
              )}
              style={{ left: p.x - 16, top: p.y - 16, clipPath: 'polygon(50% 0, 100% 50%, 50% 100%, 0 50%)' }}
            >
              {p.kind === 'and' ? '+' : '×'}
            </div>
          );
        if (p.t === 'event')
          return (
            <div
              key={i}
              role="img"
              aria-label={p.end ? 'End' : 'Start'}
              className={clsx('absolute h-[30px] w-[30px] rounded-full border-fg bg-surface-2', p.end ? 'border-4' : 'border-2')}
              style={{ left: p.x - 15, top: p.y - 15 }}
            />
          );
        if (p.t === 'mark')
          return (
            <span
              key={i}
              title="Repeats"
              className="absolute -translate-x-1/2 -translate-y-1/2 rounded bg-surface-1 px-1 text-[14px] leading-none text-info"
              style={{ left: p.x, top: p.y }}
            >
              {p.text}
            </span>
          );
        return null;
      })}
    </div>
  );
}
