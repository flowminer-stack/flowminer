import { useEffect, useMemo, useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { Download, RefreshCw, ScrollText, Search } from 'lucide-react';
import { format } from 'date-fns';
import api from '@/api/client';
import { useAuthStore } from '@/store';
import LoadingSpinner from '@/components/common/LoadingSpinner';
import { csvCell } from '@/utils/csv';
import { Button, Card, CardHeader, EmptyState, Input, Page, PageHeader, Pill, Select, StatCard, Table, mono, num } from '@/components/ui';

const label = (v: string) => (v ? (v.charAt(0).toUpperCase() + v.slice(1)).replace(/_/g, ' ') : '');

interface AuditEntry {
  id: string;
  user_id: string | null;
  user_email: string | null;
  ip_address: string | null;
  user_agent: string | null;
  method: string;
  path: string;
  status_code: number | null;
  resource_type: string | null;
  resource_id: string | null;
  action: string | null;
  payload_snapshot: any;
  created_at: string | null;
}

interface AuditSummary {
  total: number;
  by_action: { action: string; count: number }[];
  by_resource: { resource_type: string; count: number }[];
  top_users: { user_email: string; count: number }[];
}

const RESOURCE_OPTIONS = [
  '', 'project', 'event_log', 'dashboard', 'alert', 'connector', 'template',
  'annotation', 'ocel', 'custom_kpi', 'case_tag', 'scheduled_report',
  'initiative', 'action_rule', 'etl_pipeline', 'privacy_config', 'version_history', 'user',
];

const ACTION_OPTIONS = ['', 'create', 'update', 'delete'];

export default function AuditLogPage({ embedded = false }: { embedded?: boolean } = {}) {
  const navigate = useNavigate();
  const currentUser = useAuthStore((s) => s.user);

  // Admin guard — redirect non-admins immediately (defense-in-depth; the
  // backend also enforces admin on these endpoints). Mirrors UsageAdminPage /
  // UserManagementPage so all three /admin pages behave consistently.
  useEffect(() => {
    if (currentUser && currentUser.role !== 'admin') navigate('/projects');
  }, [currentUser, navigate]);

  const [entries, setEntries] = useState<AuditEntry[]>([]);
  const [summary, setSummary] = useState<AuditSummary | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [filters, setFilters] = useState({
    resource_type: '',
    action: '',
    user_email: '',
  });

  const load = async () => {
    setLoading(true);
    setError(null);
    try {
      const params: any = { limit: 200 };
      if (filters.resource_type) params.resource_type = filters.resource_type;
      if (filters.action) params.action = filters.action;

      const [list, sum] = await Promise.all([
        api.get<AuditEntry[]>('/audit-logs', { params }).then((r) => r.data),
        api.get<AuditSummary>('/audit-logs/summary').then((r) => r.data),
      ]);

      setEntries(list);
      setSummary(sum);
    } catch (e: any) {
      setError(e?.response?.status === 403 ? 'Only admins can see the audit log.' : "Couldn't load the audit log. Try Refresh.");
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    load();
  }, [filters.resource_type, filters.action]); // eslint-disable-line

  const filtered = useMemo(() => {
    if (!filters.user_email) return entries;
    const needle = filters.user_email.toLowerCase();
    return entries.filter((e) => (e.user_email || '').toLowerCase().includes(needle));
  }, [entries, filters.user_email]);

  const downloadCsv = () => {
    const headers = ['created_at', 'user_email', 'ip_address', 'method', 'path', 'status_code', 'resource_type', 'resource_id', 'action'];
    const rows = filtered.map((e) => [
      e.created_at, e.user_email, e.ip_address, e.method, e.path, e.status_code,
      e.resource_type, e.resource_id, e.action,
    ].map(csvCell).join(','));
    const csv = [headers.join(','), ...rows].join('\n');
    const blob = new Blob([csv], { type: 'text/csv' });
    const url = URL.createObjectURL(blob);
    const link = document.createElement('a');
    link.href = url;
    link.download = `audit-log-${format(new Date(), 'yyyy-MM-dd-HHmm')}.csv`;
    link.click();
    URL.revokeObjectURL(url);
  };

  const refreshButton = (
    <Button size={embedded ? 'md' : 'lg'} onClick={load} icon={<RefreshCw size={15} />}>
      Refresh
    </Button>
  );
  const exportButton = (
    <Button size={embedded ? 'md' : 'lg'} onClick={downloadCsv} disabled={filtered.length === 0} icon={<Download size={15} />}>
      Export CSV
    </Button>
  );
  const intro = 'Every change made through the API: who, what and when.';

  const content = (
    <>
      {embedded ? (
        <div className="flex flex-wrap items-center justify-between gap-3">
          <p className="m-0 text-[14px] text-fg-secondary">{intro}</p>
          <div className="flex flex-wrap items-center gap-2.5">
            {refreshButton}
            {exportButton}
          </div>
        </div>
      ) : (
        <PageHeader
          breadcrumb={[{ label: 'Settings', to: '/settings?tab=audit' }, { label: 'Audit log' }]}
          title="Audit log"
          subtitle={intro}
          actions={
            <>
              {refreshButton}
              {exportButton}
            </>
          }
        />
      )}

      {summary && (
        <div className="grid grid-cols-[repeat(auto-fit,minmax(200px,1fr))] gap-3.5">
          <StatCard label="Events" value={<span className="tabular-nums">{summary.total.toLocaleString()}</span>} />
          <StatCard label="Kinds of action" value={<span className="tabular-nums">{summary.by_action.length}</span>} />
          <StatCard label="Kinds of record" value={<span className="tabular-nums">{summary.by_resource.length}</span>} />
          <StatCard label="People" value={<span className="tabular-nums">{summary.top_users.length}</span>} footnote="Who made at least one change." />
        </div>
      )}

      <Card aria-labelledby="audit-h">
        <CardHeader
          id="audit-h"
          title="Entries"
          subtitle={
            <>
              <span className="font-mono">{filtered.length}</span> of <span className="font-mono">{entries.length}</span> shown, newest first
            </>
          }
        />
        <div className="grid gap-3 border-b border-line-divider bg-surface-1 px-5 py-3.5 sm:grid-cols-3">
          <Select
            label="Record type"
            value={filters.resource_type}
            onChange={(e) => setFilters({ ...filters, resource_type: e.target.value })}
          >
            {RESOURCE_OPTIONS.map((r) => (
              <option key={r || 'all'} value={r}>{r ? label(r) : 'All records'}</option>
            ))}
          </Select>
          <Select
            label="Action"
            value={filters.action}
            onChange={(e) => setFilters({ ...filters, action: e.target.value })}
          >
            {ACTION_OPTIONS.map((a) => (
              <option key={a || 'all'} value={a}>{a ? label(a) : 'All actions'}</option>
            ))}
          </Select>
          <label className="flex flex-col gap-1.5 text-[13px] font-medium text-fg-secondary">
            Person
            <span className="relative">
              <Search size={14} aria-hidden className="pointer-events-none absolute left-3 top-1/2 z-10 -translate-y-1/2 text-fg-muted" />
              <Input
                controlClassName="pl-8"
                placeholder="Filter by email"
                value={filters.user_email}
                onChange={(e) => setFilters({ ...filters, user_email: e.target.value })}
              />
            </span>
          </label>
        </div>

        {loading ? (
          <div className="py-10">
            <LoadingSpinner size="md" text="Loading the audit log..." />
          </div>
        ) : error ? (
          <p className="px-5 py-4 text-[13px] text-danger" role="alert">{error}</p>
        ) : filtered.length === 0 ? (
          <EmptyState variant="inline" icon={ScrollText} title="No entries match" description="Clear a filter to see more." />
        ) : (
          <Table minWidth={900}>
            <thead>
              <tr>
                <th scope="col">Time</th>
                <th scope="col">Person</th>
                <th scope="col">Action</th>
                <th scope="col">Record</th>
                <th scope="col">Path</th>
                <th scope="col">IP</th>
                <th scope="col" className="!text-right">Status</th>
              </tr>
            </thead>
            <tbody>
              {filtered.map((e) => (
                <tr key={e.id}>
                  <td className={`${mono} whitespace-nowrap text-fg-secondary`}>
                    {e.created_at ? format(new Date(e.created_at), 'MMM d HH:mm:ss') : '-'}
                  </td>
                  <th scope="row" className="font-normal">{e.user_email || <span className="text-fg-muted">Anonymous</span>}</th>
                  <td>
                    <Pill shape="tag" tone={e.action === 'delete' ? 'accent' : e.action === 'create' ? 'success' : 'neutral'}>
                      {label(e.action || e.method.toLowerCase())}
                    </Pill>
                  </td>
                  <td className="text-fg-secondary">
                    {e.resource_type ? label(e.resource_type) : '-'}
                    {e.resource_id && <span className="ml-1.5 font-mono text-[12px] text-fg-muted">{e.resource_id.slice(0, 8)}</span>}
                  </td>
                  <td className={`${mono} max-w-[320px] truncate text-[12px] text-fg-muted`} title={e.path}>{e.path}</td>
                  <td className={`${mono} text-[12px] text-fg-muted`}>{e.ip_address || '-'}</td>
                  <td className={num}>{e.status_code ?? '-'}</td>
                </tr>
              ))}
            </tbody>
          </Table>
        )}
      </Card>
    </>
  );

  return embedded ? <div className="flex w-full flex-col gap-6">{content}</div> : <Page gap="lg">{content}</Page>;
}
