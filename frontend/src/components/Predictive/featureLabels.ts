import { formatDuration } from '@/utils/format';

// The risk model's feature names (backend services/predictive.py) in words.
const LABELS: Record<string, string> = {
  prefix_length: 'Steps so far',
  elapsed_seconds: 'Time elapsed',
  unique_activities_so_far: 'Different steps',
  rework_count: 'Repeated steps',
  hour_of_day: 'Hour of day',
  day_of_week: 'Day of week',
};

const DAYS = ['Monday', 'Tuesday', 'Wednesday', 'Thursday', 'Friday', 'Saturday', 'Sunday'];

/** "elapsed_seconds" → "Time elapsed", "last_activity=CRP" → "Last step: CRP". */
export function featureLabel(feature: string): string {
  if (feature.startsWith('last_activity=')) return `Last step: ${feature.slice('last_activity='.length)}`;
  return LABELS[feature] ?? feature.replace(/_/g, ' ').replace(/^./, (c) => c.toUpperCase());
}

/** The feature's value for this case, in the same words. */
export function featureValue(feature: string, v: number | string | boolean | null | undefined): string {
  if (v === null || v === undefined) return '-';
  if (feature.startsWith('last_activity=')) return v === 1 || v === true ? 'yes' : 'no';
  if (typeof v === 'boolean') return v ? 'yes' : 'no';
  if (typeof v === 'number') {
    if (feature === 'elapsed_seconds') return formatDuration(v);
    if (feature === 'hour_of_day') return `${String(Math.round(v)).padStart(2, '0')}:00`;
    if (feature === 'day_of_week') return DAYS[Math.round(v)] ?? String(v);
    return Number.isInteger(v) ? v.toLocaleString() : v.toFixed(2);
  }
  return String(v);
}
