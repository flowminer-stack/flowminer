// Findings for the workspace pages come from /mining/insights, one request
// per log. The answers are cached here for the session so the Overview and a
// project page share them.
import { useEffect, useState } from 'react';
import { mining } from '@/api/client';
import type { Insight, InsightCounts } from '@/types';
import type { PillTone } from '@/components/ui';

const cache = new Map<string, Insight[]>();
const countCache = new Map<string, InsightCounts>();
const pending = new Map<string, Promise<Insight[]>>();

/** The counts the API sent with a log's findings, the same numbers the log
 *  page shows. Undefined until the findings have loaded. */
export function findingCounts(logId: string): InsightCounts | undefined {
  return countCache.get(logId);
}

function fetchInsights(logId: string): Promise<Insight[]> {
  const hit = cache.get(logId);
  if (hit) return Promise.resolve(hit);
  let p = pending.get(logId);
  if (!p) {
    p = mining
      .getInsights(logId)
      .then((r) => {
        if (r.counts) countCache.set(logId, r.counts);
        cache.set(logId, r.insights);
        return r.insights;
      })
      .finally(() => pending.delete(logId));
    pending.set(logId, p);
  }
  return p;
}

export type FindingsState = Record<string, Insight[] | 'loading' | 'error'>;

/** Insights for each log id. Entries are 'loading' until they arrive. */
export function useLogInsights(logIds: string[]): FindingsState {
  const key = logIds.join(',');
  const [state, setState] = useState<FindingsState>({});

  useEffect(() => {
    let live = true;
    const ids = key ? key.split(',') : [];
    setState(Object.fromEntries(ids.map((id) => [id, cache.get(id) ?? 'loading'])));
    for (const id of ids) {
      if (cache.has(id)) continue;
      fetchInsights(id)
        .then((list) => live && setState((s) => ({ ...s, [id]: list })))
        .catch(() => live && setState((s) => ({ ...s, [id]: 'error' })));
    }
    return () => {
      live = false;
    };
  }, [key]);

  return state;
}

const SEVERITY_RANK: Record<Insight['severity'], number> = { critical: 0, warning: 1, info: 2 };

/** Critical first, then warnings. Info-level notes are left out. */
export function rankFindings(list: Insight[]): Insight[] {
  return list
    .filter((i) => i.severity !== 'info')
    .sort((a, b) => SEVERITY_RANK[a.severity] - SEVERITY_RANK[b.severity]);
}

/** Where a finding is explained in full. */
export function findingPath(logId: string, f: Insight): string {
  switch (f.category) {
    case 'bottleneck':
    case 'waiting_time':
    case 'return_visit':
    case 'timing_anomaly':
    case 'duration':
      return `/bottlenecks/${logId}`;
    case 'rework':
    case 'routine_repeat':
      return `/rework/${logId}`;
    case 'variant':
      return `/variants/${logId}`;
    case 'conformance':
      return `/conformance/${logId}`;
    default:
      return `/process/${logId}?tab=analysis`;
  }
}

const CATEGORY_LABEL: Record<string, string> = {
  bottleneck: 'Bottleneck',
  waiting_time: 'Waiting',
  return_visit: 'Between visits',
  rework: 'Rework',
  routine_repeat: 'By design',
  variant: 'Variants',
  duration: 'Duration',
  timing_anomaly: 'Timing',
  conformance: 'Conformance',
};

/** The tag before a finding: "Critical" when critical, else its category. */
export function findingTag(f: Insight): { label: string; tone: PillTone } {
  if (f.severity === 'critical') return { label: 'Critical', tone: 'critical' };
  const label = CATEGORY_LABEL[f.category] ?? f.category.charAt(0).toUpperCase() + f.category.slice(1).replace(/_/g, ' ');
  return { label, tone: 'accent' };
}

/** Findings that belong on the Performance tab, for its badge count. */
export function isPerformanceFinding(f: Insight): boolean {
  return f.category === 'bottleneck' || f.category === 'waiting_time';
}
