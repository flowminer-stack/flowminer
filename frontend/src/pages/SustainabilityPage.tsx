import { useEffect, useState, useCallback } from 'react';
import { useParams } from 'react-router-dom';
import { Leaf } from 'lucide-react';
import {
  BarChart,
  Bar,
  XAxis,
  YAxis,
  CartesianGrid,
  Tooltip,
  ResponsiveContainer,
  LineChart,
  Line,
} from 'recharts';
import { analytics as analyticsApi } from '@/api/client';
import { PageLoading, PageError } from '@/components/common/PageStates';
import FilterScopeNotice from '@/components/common/FilterScopeNotice';
import { VizPageHeader } from '@/components/viz/vizKit';
import { Callout } from '@/components/patterns';
import { Card, CardHeader, EmptyState, Page, StatCard, Table, num } from '@/components/ui';
import { describeApiError } from '@/utils/apiError';

// Recharts draws SVG, so CSS variables work straight in stroke and fill.
const C = {
  bar: 'rgb(var(--c-success))',
  grid: 'var(--chart-grid)',
  tick: 'var(--chart-tick)',
};
const TOOLTIP = {
  background: 'var(--chart-tooltip-bg)',
  border: '1px solid var(--chart-tooltip-border)',
  color: 'var(--chart-tooltip-text)',
  borderRadius: 8,
  fontSize: 12,
};
const TICK = { fontSize: 11, fill: C.tick };

/** CO2 in grams as kg or tonnes, whichever reads better. */
function co2(grams: number): { value: string; unit: string } {
  const kg = grams / 1000;
  if (kg >= 1000) return { value: (kg / 1000).toLocaleString('en-US', { maximumFractionDigits: 1 }), unit: 't' };
  return { value: kg.toLocaleString('en-US', { maximumFractionDigits: 1 }), unit: 'kg' };
}

const fmt = (n: number, digits = 0) => n.toLocaleString('en-US', { maximumFractionDigits: digits });

export default function SustainabilityPage() {
  const { eventLogId } = useParams<{ eventLogId: string }>();

  const [data, setData] = useState<any>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [retryCount, setRetryCount] = useState(0);

  const retry = useCallback(() => {
    setError(null);
    setLoading(true);
    setRetryCount((c) => c + 1);
  }, []);

  useEffect(() => {
    if (!eventLogId) return;
    setLoading(true);
    setError(null);
    analyticsApi
      .sustainability({ event_log_id: eventLogId })
      .then((r) => setData(r))
      .catch((e) => setError(describeApiError(e, 'Failed to load sustainability metrics').message))
      .finally(() => setLoading(false));
  }, [eventLogId, retryCount]); // eslint-disable-line react-hooks/exhaustive-deps

  if (loading) return <PageLoading title="Sustainability" icon={Leaf} what="emissions" />;
  if (error) return <PageError title="Sustainability" icon={Leaf} message={error} onRetry={retry} />;

  const header = (
    <>
      <VizPageHeader
        eventLogId={eventLogId ?? ''}
        title="Sustainability"
        subtitle="Estimated CO₂, energy and water for this process, worked out from the time between events. Find the steps that weigh most."
      />
      <FilterScopeNotice eventLogId={eventLogId} applied={false} className="mt-0" />
    </>
  );

  // An empty or columnless log returns totals as {}, so check a required
  // field and not only data.totals before drawing anything.
  if (!data || !data.totals || data.totals.co2_kg == null) {
    return (
      <Page width="narrow" gap="md">
        {header}
        <EmptyState icon={Leaf} title="No estimate for this log" description="The log has no events with times to work from." />
      </Page>
    );
  }

  const { totals, by_activity, trend, high_impact } = data;
  // Charts use tonnes once the biggest bar passes 10 t, so axes stay short.
  const maxG = Math.max(0, ...(by_activity || []).map((a: any) => a.co2_g), ...(trend || []).map((t: any) => t.co2_g));
  const chartUnit = maxG >= 10_000_000 ? 't' : 'kg';
  const toUnit = (g: number) => +(g / (chartUnit === 't' ? 1_000_000 : 1000)).toFixed(1);
  const top10 = (by_activity || []).slice(0, 10).map((a: any) => ({ ...a, co2_kg: toUnit(a.co2_g) }));
  const trendKg = (trend || []).map((t: any) => ({ ...t, co2_kg: toUnit(t.co2_g) }));
  const total = co2(totals.co2_g ?? totals.co2_kg * 1000);
  const perCase = co2(totals.co2_per_case_g);

  return (
    <Page width="narrow" gap="md">
      {header}

      <div className="grid grid-cols-[repeat(auto-fit,minmax(160px,1fr))] gap-3.5">
        <StatCard
          label="Total CO₂"
          value={total.value}
          unit={total.unit}
          footnote={
            <>
              <span className="font-mono">
                {perCase.value} {perCase.unit}
              </span>{' '}
              per case
            </>
          }
        />
        <StatCard label="Energy" value={fmt(totals.energy_kwh)} unit="kWh" />
        <StatCard label="Water" value={fmt(totals.water_l)} unit="L" footnote="A rough proxy." />
        <StatCard label="Energy cost" value={`$${fmt(totals.energy_cost)}`} />
      </div>

      {data.methodology && (
        <Callout tone="warning">
          <p className="m-0">{data.methodology.disclaimer}</p>
          {data.methodology.basis && <p className="m-0 mt-1.5">{data.methodology.basis}</p>}
          {Array.isArray(data.methodology.sources) && data.methodology.sources.length > 0 && (
            <p className="m-0 mt-1.5">Reference factors from {data.methodology.sources.join('; ')}.</p>
          )}
        </Callout>
      )}

      <Card aria-labelledby="sus-act-h">
        <CardHeader id="sus-act-h" title="CO₂ by activity" subtitle={`The 10 heaviest steps, in ${chartUnit === 't' ? 'tonnes' : 'kg'}.`} />
        {top10.length === 0 ? (
          <EmptyState variant="inline" title="No activities" />
        ) : (
          <div className="h-[340px] px-3 py-3">
            <ResponsiveContainer width="100%" height="100%">
              <BarChart data={top10} layout="vertical" margin={{ top: 4, right: 24, left: 8, bottom: 4 }}>
                <CartesianGrid stroke={C.grid} horizontal={false} />
                <XAxis type="number" tick={TICK} stroke={C.grid} tickFormatter={(v: number) => fmt(v)} />
                <YAxis type="category" dataKey="activity" tick={TICK} width={130} stroke={C.grid} interval={0} />
                <Tooltip
                  contentStyle={TOOLTIP}
                  cursor={{ fill: 'rgb(var(--c-tint))' }}
                  formatter={(v: number) => [`${fmt(v, 1)} ${chartUnit}`, 'CO₂']}
                />
                <Bar dataKey="co2_kg" fill={C.bar} radius={[0, 3, 3, 0]} barSize={16} />
              </BarChart>
            </ResponsiveContainer>
          </div>
        )}
      </Card>

      {trendKg.length > 1 && (
        <Card aria-labelledby="sus-trend-h">
          <CardHeader id="sus-trend-h" title="CO₂ by month" subtitle={`In ${chartUnit === 't' ? 'tonnes' : 'kg'}. Months with more cases weigh more.`} />
          <div className="h-[240px] px-3 py-3">
            <ResponsiveContainer width="100%" height="100%">
              <LineChart data={trendKg} margin={{ top: 4, right: 16, left: 0, bottom: 4 }}>
                <CartesianGrid stroke={C.grid} vertical={false} />
                <XAxis dataKey="month" tick={TICK} stroke={C.grid} />
                <YAxis tick={TICK} stroke={C.grid} tickFormatter={(v: number) => fmt(v)} width={52} />
                <Tooltip contentStyle={TOOLTIP} formatter={(v: number) => [`${fmt(v, 1)} ${chartUnit}`, 'CO₂']} />
                <Line type="monotone" dataKey="co2_kg" stroke={C.bar} strokeWidth={2} dot={false} />
              </LineChart>
            </ResponsiveContainer>
          </div>
        </Card>
      )}

      {high_impact && high_impact.length > 0 && (
        <Card aria-labelledby="sus-high-h">
          <CardHeader
            id="sus-high-h"
            title="High-impact activities"
            subtitle="Each one makes up more than 10% of the total. Start here to cut emissions."
          />
          <Table minWidth={320}>
            <thead>
              <tr>
                <th scope="col">Activity</th>
                <th scope="col" className="!text-right">
                  CO₂
                </th>
                <th scope="col" className="!text-right">
                  Share
                </th>
              </tr>
            </thead>
            <tbody>
              {high_impact.map((a: any) => {
                const v = co2(a.co2_g);
                return (
                  <tr key={a.activity}>
                    <th scope="row">{a.activity}</th>
                    <td className={num}>
                      {v.value} {v.unit}
                    </td>
                    <td className={`${num} font-semibold text-accent-strong`}>{a.share_pct}%</td>
                  </tr>
                );
              })}
            </tbody>
          </Table>
        </Card>
      )}
    </Page>
  );
}
