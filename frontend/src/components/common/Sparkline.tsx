import { useId } from 'react';

interface SparklineProps {
  values: Array<number | null>;
  width?: number;
  height?: number;
  /** Text color class; the line and dot use currentColor. */
  className?: string;
  /** Accessible description, e.g. "Completed cases per week". */
  label: string;
}

/**
 * Tiny inline SVG trend line. Null values break the line instead of being
 * drawn as zero. The last point gets a dot so the current value is easy to
 * find. Draws nothing but a flat placeholder when there are fewer than two
 * numeric points.
 */
export default function Sparkline({
  values,
  width = 96,
  height = 24,
  className = 'text-accent',
  label,
}: SparklineProps) {
  // useId values contain colons, which break url(#id) references in some browsers.
  const gradientId = `spark${useId().replace(/:/g, '')}`;
  const numeric = values.filter((v): v is number => v !== null && Number.isFinite(v));
  const pad = 2;

  if (numeric.length < 2) {
    return (
      <svg width={width} height={height} role="img" aria-label={`${label}: not enough data`} className="text-fg-ghost">
        <line x1={pad} x2={width - pad} y1={height / 2} y2={height / 2} stroke="currentColor" strokeDasharray="2 3" />
      </svg>
    );
  }

  const min = Math.min(...numeric);
  const max = Math.max(...numeric);
  const span = max - min || 1;
  const step = (width - pad * 2) / Math.max(values.length - 1, 1);
  const x = (i: number) => pad + i * step;
  const y = (v: number) => height - pad - ((v - min) / span) * (height - pad * 2);

  // Split into runs of consecutive numeric points so nulls leave gaps.
  const runs: Array<Array<[number, number]>> = [];
  let current: Array<[number, number]> = [];
  values.forEach((v, i) => {
    if (v === null || !Number.isFinite(v)) {
      if (current.length) runs.push(current);
      current = [];
    } else {
      current.push([x(i), y(v)]);
    }
  });
  if (current.length) runs.push(current);

  let lastIdx = values.length - 1;
  while (lastIdx >= 0 && (values[lastIdx] === null || !Number.isFinite(values[lastIdx] as number))) lastIdx--;
  const last = values[lastIdx] as number;
  const first = numeric[0];

  return (
    <svg
      width={width}
      height={height}
      viewBox={`0 0 ${width} ${height}`}
      role="img"
      aria-label={`${label}: from ${first.toLocaleString()} to ${last.toLocaleString()}, range ${min.toLocaleString()} to ${max.toLocaleString()}`}
      className={className}
    >
      <defs>
        <linearGradient id={gradientId} x1="0" x2="0" y1="0" y2="1">
          <stop offset="0%" stopColor="currentColor" stopOpacity="0.18" />
          <stop offset="100%" stopColor="currentColor" stopOpacity="0" />
        </linearGradient>
      </defs>
      {runs.map((run, i) =>
        run.length > 1 ? (
          <g key={i}>
            <path
              d={`M${run[0][0]},${height - pad} ${run.map(([px, py]) => `L${px},${py}`).join(' ')} L${run[run.length - 1][0]},${height - pad} Z`}
              fill={`url(#${gradientId})`}
            />
            <polyline
              points={run.map(([px, py]) => `${px},${py}`).join(' ')}
              fill="none"
              stroke="currentColor"
              strokeWidth={1.5}
              strokeLinejoin="round"
              strokeLinecap="round"
            />
          </g>
        ) : (
          <circle key={i} cx={run[0][0]} cy={run[0][1]} r={1.25} fill="currentColor" />
        ),
      )}
      <circle cx={x(lastIdx)} cy={y(last)} r={2.25} fill="currentColor" />
    </svg>
  );
}
