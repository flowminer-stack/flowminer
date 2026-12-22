import { useEffect, useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { BarChart2, Download, RefreshCw } from 'lucide-react';
import { usage as usageApi } from '@/api/usage';
import { useAuthStore, useUIStore } from '@/store';
import type { UsageSummary } from '@/types/usage';
import LoadingSpinner from '@/components/common/LoadingSpinner';
import { Button, Card, CardHeader, EmptyState, Page, PageHeader, SegmentedControl, StatBar, StatCard, Table, num } from '@/components/ui';
import { plural } from '@/utils/format';

const WINDOW_OPTIONS = [
  { label: '7d', value: '7' },
  { label: '30d', value: '30' },
  { label: '90d', value: '90' },
  { label: '1y', value: '365' },
];

// Readable names for the usage kinds the server records.
const KIND_LABEL: Record<string, string> = {
  llm_tokens: 'AI tokens',
  mining_minutes: 'Analysis minutes',
  connector_sync: 'Connector syncs',
  event_ingested: 'Events loaded',
  task_event: 'Task events',
  api_call: 'API calls',
};

function formatKind(kind: string): string {
  if (KIND_LABEL[kind]) return KIND_LABEL[kind];
  const words = kind.replace(/_/g, ' ');
  return words.charAt(0).toUpperCase() + words.slice(1);
}

function formatQuantity(value: number): string {
  if (value >= 1_000_000) return `${(value / 1_000_000).toFixed(1)}M`;
  if (value >= 1_000) return `${(value / 1_000).toFixed(1)}k`;
  return value.toLocaleString();
}

// ─── Page ─────────────────────────────────────────────────────────────────────

export default function UsageAdminPage({ embedded = false }: { embedded?: boolean } = {}) {
  const navigate = useNavigate();
  const currentUser = useAuthStore((s) => s.user);
  const addNotification = useUIStore((s) => s.addNotification);

  const [sinceDays, setSinceDays] = useState(30);
  const [summary, setSummary] = useState<UsageSummary | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [exporting, setExporting] = useState(false);

  // Admin guard
  useEffect(() => {
    if (currentUser && currentUser.role !== 'admin') {
      navigate('/projects');
    }
  }, [currentUser, navigate]);

  const load = async () => {
    setLoading(true);
    setError(null);
    try {
      const data = await usageApi.getSummary({ sinceDays });
      setSummary(data);
    } catch (e: any) {
      const status = e?.response?.status;
      setError(
        status === 403
          ? 'Only admins can see usage.'
          : "Couldn't load usage. Try Refresh.",
      );
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    load();
  }, [sinceDays]); // eslint-disable-line react-hooks/exhaustive-deps

  const handleExport = async () => {
    setExporting(true);
    try {
      await usageApi.exportCsv(sinceDays);
    } catch {
      addNotification({ type: 'error', title: "Couldn't export the CSV" });
    } finally {
      setExporting(false);
    }
  };

  // Derived chart data — sorted descending by total so the bars read largest → smallest
  const chartData = [...(summary?.by_kind ?? [])].sort((a, b) => b.total - a.total);
  const grandTotal = chartData.reduce((s, r) => s + r.total, 0);
  const sinceDate = summary?.since
    ? new Date(summary.since).toLocaleDateString('en-US', { month: 'short', day: 'numeric', year: 'numeric' })
    : null;

  const btn = embedded ? 'md' : 'lg';
  const subtitle = sinceDate ? (
    <>
      AI tokens, connector syncs and mining runs since <span className="font-mono">{sinceDate}</span>.
    </>
  ) : (
    'AI tokens, connector syncs and mining runs on this server.'
  );
  const controls = (
    <>
      <SegmentedControl
        label="Window"
        value={String(sinceDays)}
        onChange={(v) => setSinceDays(Number(v))}
        options={WINDOW_OPTIONS}
      />
      <Button size={btn} onClick={load} disabled={loading} icon={<RefreshCw size={15} className={loading ? 'animate-spin' : ''} />}>
        Refresh
      </Button>
      <Button size={btn} onClick={handleExport} disabled={exporting || loading} icon={<Download size={15} />}>
        {exporting ? 'Exporting...' : 'Export CSV'}
      </Button>
    </>
  );

  const content = (
    <>
      {embedded ? (
        <div className="flex flex-wrap items-center justify-between gap-3">
          <p className="m-0 text-[14px] text-fg-secondary">{subtitle}</p>
          <div className="flex flex-wrap items-center gap-2.5">{controls}</div>
        </div>
      ) : (
        <PageHeader
          breadcrumb={[{ label: 'Settings', to: '/settings?tab=usage' }, { label: 'Usage' }]}
          title="Usage"
          subtitle={subtitle}
          actions={controls}
        />
      )}

      {loading ? (
        <div className="py-16">
          <LoadingSpinner size="lg" text="Loading usage..." />
        </div>
      ) : error ? (
        <p className="text-[13px] text-danger" role="alert">{error}</p>
      ) : !summary || summary.by_kind.length === 0 ? (
        <EmptyState
          icon={BarChart2}
          title="No usage in this window"
          description="FlowMiner records usage when someone asks the AI, a connector syncs or a mining job runs."
        />
      ) : (
        <>
          <div className="grid grid-cols-[repeat(auto-fit,minmax(200px,1fr))] gap-3.5">
            <StatCard label="Units used" value={<span className="tabular-nums">{formatQuantity(grandTotal)}</span>} footnote={`Last ${plural(sinceDays, 'day')}.`} />
            <StatCard label="Kinds of usage" value={<span className="tabular-nums">{chartData.length}</span>} />
            <StatCard
              label="Largest"
              value={<span className="text-[26px]">{chartData[0] ? formatKind(chartData[0].kind) : '-'}</span>}
              footnote={chartData[0] ? `${((chartData[0].total / grandTotal) * 100).toFixed(0)}% of the total.` : undefined}
            />
          </div>

          <Card aria-labelledby="usage-h">
            <CardHeader id="usage-h" title="By kind" subtitle="Largest first." />
            <Table minWidth={560}>
              <thead>
                <tr>
                  <th scope="col">Kind</th>
                  <th scope="col" className="!text-right">Total</th>
                  <th scope="col" className="!text-right">Share</th>
                  <th scope="col" className="w-[30%]"><span className="sr-only">Share bar</span></th>
                </tr>
              </thead>
              <tbody>
                {chartData.map((row) => {
                  const share = grandTotal > 0 ? row.total / grandTotal : 0;
                  return (
                    <tr key={row.kind}>
                      <th scope="row">
                        <span className="font-medium text-fg" title={row.kind}>
                          {formatKind(row.kind)}
                        </span>
                      </th>
                      <td className={num}>{row.total.toLocaleString()}</td>
                      <td className={`${num} text-fg-secondary`}>{(share * 100).toFixed(1)}%</td>
                      <td>
                        <StatBar value={share} tone="ink" />
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </Table>
          </Card>
        </>
      )}
    </>
  );

  return embedded ? <div className="flex w-full flex-col gap-6">{content}</div> : <Page gap="lg">{content}</Page>;
}
