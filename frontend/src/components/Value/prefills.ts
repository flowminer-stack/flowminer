import { formatDuration } from '@/utils/format';
import type { InitiativePrefill } from './InitiativeDialog';

// "Track as initiative" prefills. Each one picks the metric that measures
// what its page shows, so the baseline and "Measure again" agree (P1-1).

/** A step's wait, from the Bottlenecks page or the map inspector. */
export function bottleneckPrefill(
  b: { activity: string; avg_duration: number; median_duration?: number | null; frequency?: number | null },
  eventLogId: string | undefined,
): InitiativePrefill {
  const avg = b.avg_duration;
  const median = b.median_duration ?? null;
  // Halve the average wait, but don't aim below the median: a wait that is
  // usually short and sometimes very long is fixed by cutting the long tail.
  const target = Math.max(avg / 2, median ?? 0);
  const runs = b.frequency ? ` over ${b.frequency.toLocaleString('en-US')} runs` : '';
  return {
    name: `Reduce the wait before "${b.activity}"`,
    description:
      `Cases wait ${formatDuration(avg)} on average before "${b.activity}"` +
      (median != null ? ` (median ${formatDuration(median)})` : '') +
      `${runs}. ` +
      (median != null && median > avg / 2 ? 'The target brings the average down to the median.' : 'The target halves the average wait.'),
    metric: 'activity_wait',
    baseline_value: avg,
    target_value: target,
    event_log_id: eventLogId,
    scope: { activity: b.activity },
  };
}
