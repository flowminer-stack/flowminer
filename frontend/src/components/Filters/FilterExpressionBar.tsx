import { useState } from 'react';
import { Terminal, Play } from 'lucide-react';
import { useFilterStore } from '@/store/filterStore';

// Apromore-style filter expression input. Users type a tiny DSL:
//
//   case.duration > 3d and activity = "Approve" and resource != "Bot"
//
// We POST it to /competitive/filter-expression and push the matching
// case_ids back into the shared filter store as a single 'case' chip,
// so every analysis page picks it up automatically.

export default function FilterExpressionBar({ eventLogId }: { eventLogId: string }) {
  const [expr, setExpr] = useState('');
  const [running, setRunning] = useState(false);
  const [warnings, setWarnings] = useState<string[]>([]);
  const [matched, setMatched] = useState<number | null>(null);
  const addChip = useFilterStore((s) => s.addChip);

  const run = async () => {
    if (!expr.trim()) return;
    setRunning(true);
    setWarnings([]);
    try {
      const res = (await (
        await fetch('/api/v1/competitive/filter-expression', {
          method: 'POST',
          headers: {
            'Content-Type': 'application/json',
            Authorization: `Bearer ${localStorage.getItem('flowminer_token') ?? ''}`,
          },
          body: JSON.stringify({ event_log_id: eventLogId, expression: expr }),
        })
      ).json()) as {
        case_ids: string[];
        total_matched: number;
        warnings: string[];
      };
      setMatched(res.total_matched);
      setWarnings(res.warnings ?? []);
      if (res.case_ids && res.case_ids.length > 0) {
        addChip({
          type: 'case',
          label: `expr: ${expr.slice(0, 40)}${expr.length > 40 ? '…' : ''} (${res.total_matched})`,
          payload: { case_ids: res.case_ids, expression: expr },
        });
      }
    } finally {
      setRunning(false);
    }
  };

  return (
    <div className="flex flex-col gap-1.5">
      <label htmlFor={`expr-${eventLogId}`} className="text-[13px] text-fg-secondary">
        Expression
      </label>
      <div className="flex items-center gap-2 rounded-lg border border-line-strong bg-surface-2 py-1 pl-2.5 pr-1 focus-within:border-fg-faint">
        <Terminal size={13} className="shrink-0 text-fg-muted" aria-hidden />
        <input
          id={`expr-${eventLogId}`}
          type="text"
          value={expr}
          onChange={(e) => setExpr(e.target.value)}
          onKeyDown={(e) => {
            if (e.key === 'Enter') run();
          }}
          placeholder='case.duration > 3d and activity = "Approve"'
          title="Running an expression adds a filter chip, so it scopes the map and every analysis"
          className="min-w-0 flex-1 bg-transparent font-mono text-[12px] text-fg outline-none placeholder:text-fg-muted"
        />
        <button
          type="button"
          onClick={run}
          disabled={running || !expr.trim()}
          className="inline-flex h-7 shrink-0 items-center gap-1 rounded-md border border-line-strong bg-surface-2 px-2 text-[12px] text-fg hover:bg-surface-3 disabled:opacity-40"
        >
          <Play size={11} aria-hidden />
          {running ? 'Running…' : 'Run'}
        </button>
      </div>
      {matched !== null && (
        <p className="text-[12px] text-fg-muted">
          Matched <span className="font-mono">{matched.toLocaleString()}</span> {matched === 1 ? 'case' : 'cases'}. A filter chip now scopes the map
          and every analysis to them.
        </p>
      )}
      {warnings.length > 0 && (
        <ul className="text-[12px] text-warning">
          {warnings.map((w, i) => (
            <li key={i}>{w}</li>
          ))}
        </ul>
      )}
    </div>
  );
}
