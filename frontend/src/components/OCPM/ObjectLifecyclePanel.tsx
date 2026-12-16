import type { ObjectLifecycleResponse } from '@/types';
import { formatDuration } from '@/utils/format';
import { formatNumber } from './shared';
import { TypeLabel } from './TypeLabel';

// ─── Object Lifecycle Panel ───────────────────────────────────────────────────

export default function ObjectLifecyclePanel({
  data,
  objectTypes,
}: {
  data: ObjectLifecycleResponse;
  objectTypes: string[];
}) {
  if (data.lifecycles.length === 0) {
    return <p className="m-0 py-4 text-center text-[13px] text-fg-muted">No lifecycles to show.</p>;
  }

  return (
    <div className="grid grid-cols-[repeat(auto-fill,minmax(260px,1fr))] gap-2.5">
      {data.lifecycles.map((lc) => (
        <div key={lc.object_type} className="rounded-[10px] border border-line bg-surface-1 p-3.5">
          <TypeLabel types={objectTypes} type={lc.object_type} maxWidth={220} className="text-[13px] font-medium text-fg" />
          <dl className="m-0 mt-2.5 grid grid-cols-3 gap-2">
            <Fact label="Objects" value={formatNumber(lc.object_count)} />
            <Fact
              label="Average life"
              value={lc.avg_lifecycle_duration == null ? '-' : formatDuration(lc.avg_lifecycle_duration)}
            />
            <Fact
              label="Events each"
              value={lc.avg_events_per_object > 0 ? lc.avg_events_per_object.toFixed(1) : '-'}
            />
          </dl>
          {lc.activities.length > 0 && (
            <div className="mt-3 flex flex-wrap gap-1">
              {lc.activities.slice(0, 8).map((act) => (
                <span
                  key={act}
                  className="max-w-[120px] truncate rounded-[5px] bg-tint px-1.5 py-0.5 text-[11px] text-fg-secondary"
                  title={act}
                >
                  {act}
                </span>
              ))}
              {lc.activities.length > 8 && (
                <span className="rounded-[5px] bg-tint px-1.5 py-0.5 text-[11px] text-fg-muted">
                  +{lc.activities.length - 8} more
                </span>
              )}
            </div>
          )}
        </div>
      ))}
    </div>
  );
}

function Fact({ label, value }: { label: string; value: string }) {
  return (
    <div className="min-w-0">
      <dt className="text-[11px] text-fg-muted">{label}</dt>
      <dd className="m-0 truncate font-mono text-[15px] font-medium tabular-nums text-fg">{value}</dd>
    </div>
  );
}
