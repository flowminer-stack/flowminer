import { useMemo, useState } from 'react';
import { Eye, EyeOff, Search, X } from 'lucide-react';
import clsx from 'clsx';
import { SegmentedControl } from '@/components/ui';
import type { ProcessNode } from '@/types';

// Display settings for the process map, shown in the map's options menu:
//
//   - Labels: case counts or percentages (Disco)
//   - Hidden steps: per-activity show/hide with search (Celonis)
//
// The old "slow" heat toggle is the map's Time mode now.

interface MapToolbarProps {
  nodes: ProcessNode[];
  labelMode: 'absolute' | 'relative';
  setLabelMode: (m: 'absolute' | 'relative') => void;
  hiddenActivities: Set<string>;
  setHiddenActivities: (s: Set<string>) => void;
}

export default function MapToolbar({
  nodes,
  labelMode,
  setLabelMode,
  hiddenActivities,
  setHiddenActivities,
}: MapToolbarProps) {
  const [listOpen, setListOpen] = useState(false);
  const [query, setQuery] = useState('');

  const sortedNodes = useMemo(() => [...nodes].sort((a, b) => b.frequency - a.frequency), [nodes]);
  const filtered = useMemo(() => {
    if (!query) return sortedNodes;
    const q = query.toLowerCase();
    return sortedNodes.filter((n) => n.label.toLowerCase().includes(q));
  }, [sortedNodes, query]);

  const toggleNode = (id: string) => {
    const next = new Set(hiddenActivities);
    if (next.has(id)) next.delete(id);
    else next.add(id);
    setHiddenActivities(next);
  };
  const hideAllVisible = () => {
    const next = new Set(hiddenActivities);
    for (const n of filtered) next.add(n.id);
    setHiddenActivities(next);
  };

  return (
    <div className="flex flex-col gap-3">
      <div className="flex items-center justify-between gap-3">
        <span className="text-[13px] text-fg-secondary">Labels</span>
        <SegmentedControl
          label="Map labels"
          variant="muted"
          size="sm"
          value={labelMode}
          onChange={setLabelMode}
          options={[
            { value: 'absolute', label: 'Counts', title: 'Show case counts' },
            { value: 'relative', label: 'Percent', title: 'Show shares of all cases' },
          ]}
        />
      </div>

      <div className="flex flex-col gap-2">
        <button
          type="button"
          onClick={() => setListOpen((v) => !v)}
          aria-expanded={listOpen}
          className="flex items-center justify-between gap-3 text-left text-[13px] text-fg-secondary hover:text-fg"
        >
          <span>Hidden steps</span>
          <span className="font-mono text-[12px] text-fg-muted">
            {hiddenActivities.size > 0 ? `${hiddenActivities.size} hidden` : 'None'}
          </span>
        </button>
        {listOpen && (
          <div className="overflow-hidden rounded-lg border border-line">
            <div className="flex items-center gap-2 border-b border-line-divider px-2.5 py-1.5">
              <Search size={13} className="shrink-0 text-fg-muted" aria-hidden />
              <input
                value={query}
                onChange={(e) => setQuery(e.target.value)}
                placeholder="Search activities…"
                aria-label="Search activities"
                className="min-w-0 flex-1 bg-transparent text-[13px] text-fg outline-none placeholder:text-fg-muted"
              />
              {query && (
                <button
                  type="button"
                  onClick={() => setQuery('')}
                  aria-label="Clear search"
                  className="text-fg-muted hover:text-fg"
                >
                  <X size={12} aria-hidden />
                </button>
              )}
            </div>
            <div className="flex items-center gap-1 border-b border-line-divider px-1.5 py-1 text-[12px]">
              <button
                type="button"
                onClick={hideAllVisible}
                className="rounded px-1.5 py-0.5 text-fg-secondary hover:bg-tint hover:text-fg"
              >
                Hide these
              </button>
              <button
                type="button"
                onClick={() => setHiddenActivities(new Set())}
                className="rounded px-1.5 py-0.5 text-fg-secondary hover:bg-tint hover:text-fg"
              >
                Show all
              </button>
              <span className="ml-auto pr-1 font-mono text-fg-muted">
                {filtered.length}/{nodes.length}
              </span>
            </div>
            <ul className="max-h-48 overflow-y-auto py-1">
              {filtered.map((n) => {
                const hidden = hiddenActivities.has(n.id);
                return (
                  <li key={n.id}>
                    <button
                      type="button"
                      onClick={() => toggleNode(n.id)}
                      aria-pressed={!hidden}
                      className="flex w-full items-center gap-2 px-2.5 py-1 text-left text-[12.5px] transition-colors hover:bg-tint"
                    >
                      {hidden ? (
                        <EyeOff size={12} className="shrink-0 text-fg-muted" aria-hidden />
                      ) : (
                        <Eye size={12} className="shrink-0 text-fg-secondary" aria-hidden />
                      )}
                      <span className={clsx('flex-1 truncate', hidden ? 'text-fg-muted line-through' : 'text-fg')}>
                        {n.label}
                      </span>
                      <span className="font-mono text-[11.5px] text-fg-muted">{n.frequency.toLocaleString()}</span>
                    </button>
                  </li>
                );
              })}
            </ul>
          </div>
        )}
      </div>
    </div>
  );
}
