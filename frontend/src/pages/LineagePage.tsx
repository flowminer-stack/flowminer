import { useEffect, useState, useMemo } from 'react';
import { useParams, Link } from 'react-router-dom';
import {
  GitBranch,
  LayoutDashboard,
  Bell,
  Workflow,
  Target,
  Zap,
  Gauge,
  CalendarClock,
  Database,
  AlertTriangle,
  ShieldCheck,
  ArrowRight,
  type LucideIcon,
} from 'lucide-react';
import clsx from 'clsx';
import { lineage as lineageApi } from '@/api/lineage';
import type { EventLogLineage, LineageRef } from '@/types/lineage';
import { Card, CardHeader, EmptyState, Page, PageHeader, Pill, StatCard } from '@/components/ui';
import { Callout } from '@/components/patterns';
import { PageLoading, PageError } from '@/components/common/PageStates';
import { formatNumber, formatDate } from '@/utils/format';

// ─── Dependency group descriptor ─────────────────────────────────────────────

interface DepGroup {
  key: string;
  label: string;
  singular: string;
  icon: LucideIcon;
  items: { id: string; name: string; meta?: string; muted?: boolean }[];
  /** Builds an in-app link for an item, when one exists. */
  href?: (id: string) => string;
  /** Why deleting the log affects these resources. */
  impact: string;
}

export default function LineagePage() {
  const { eventLogId } = useParams<{ eventLogId: string }>();

  const [data, setData] = useState<EventLogLineage | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const fetchLineage = () => {
    if (!eventLogId) return;
    setLoading(true);
    setError(null);
    lineageApi
      .get(eventLogId)
      .then((res) => setData(res))
      .catch((e) =>
        setError(
          e?.response?.data?.detail ||
            e?.message ||
            "Lineage for this log didn't load.",
        ),
      )
      .finally(() => setLoading(false));
  };

  useEffect(fetchLineage, [eventLogId]);

  const groups = useMemo<DepGroup[]>(() => {
    if (!data) return [];
    return [
      {
        key: 'dashboards',
        label: 'Dashboards',
        singular: 'dashboard',
        icon: LayoutDashboard,
        items: data.dashboards.map((d: LineageRef) => ({ id: d.id, name: d.name })),
        href: (id) => `/dashboards/${id}`,
        impact: 'Widgets that read this log would go blank.',
      },
      {
        key: 'alerts',
        label: 'Alerts',
        singular: 'alert',
        icon: Bell,
        items: data.alerts.map((a) => ({
          id: a.id,
          name: a.name,
          meta: a.is_active ? 'active' : 'paused',
          muted: !a.is_active,
        })),
        href: () => '/alerts',
        impact: 'Monitors evaluating this log would stop firing.',
      },
      {
        key: 'custom_kpis',
        label: 'Custom KPIs',
        singular: 'KPI',
        icon: Gauge,
        items: data.custom_kpis.map((k) => ({ id: k.id, name: k.name, meta: k.metric })),
        impact: 'Derived metrics would lose their data source.',
      },
      {
        key: 'initiatives',
        label: 'Initiatives',
        singular: 'initiative',
        icon: Target,
        items: data.initiatives.map((i) => ({
          id: i.id,
          name: i.name,
          meta: `${i.status} · ${i.metric}`,
        })),
        impact: 'Their baselines and targets come from this log.',
      },
      {
        key: 'action_rules',
        label: 'Action rules',
        singular: 'rule',
        icon: Zap,
        items: data.action_rules.map((r) => ({
          id: r.id,
          name: r.name,
          meta: `${r.enabled ? 'enabled' : 'disabled'} · fired ${formatNumber(r.trigger_count)}×`,
          muted: !r.enabled,
        })),
        href: () => '/action-rules',
        impact: 'Automation triggered by this log would stop running.',
      },
      {
        key: 'scheduled_reports',
        label: 'Scheduled reports',
        singular: 'report',
        icon: CalendarClock,
        items: data.scheduled_reports.map((s) => ({ id: s.id, name: s.name, meta: s.frequency })),
        impact: 'Recurring exports built on this log would fail.',
      },
      {
        key: 'etl_pipelines',
        label: 'ETL pipelines',
        singular: 'pipeline',
        icon: Workflow,
        items: data.etl_pipelines.map((e) => ({ id: e.id, name: e.name })),
        href: () => '/connectors',
        impact: 'Imports into this project would have nowhere to write.',
      },
      {
        key: 'derived_logs',
        label: 'Derived logs',
        singular: 'derived log',
        icon: Database,
        items: data.derived_logs.map((d) => ({
          id: d.id,
          name: d.name,
          meta: d.created_at ? formatDate(d.created_at) : undefined,
        })),
        impact: 'Flattened OCEL logs and builder outputs made from this log.',
      },
    ];
  }, [data]);

  // ─── Loading / error / empty ────────────────────────────────────────────
  if (loading) {
    return <PageLoading title="Lineage and impact" icon={GitBranch} what="data lineage" />;
  }

  if (error) {
    return (
      <PageError title="Lineage and impact" icon={GitBranch} message={error} onRetry={fetchLineage} />
    );
  }

  if (!data) return null;

  // ─── Impact summary ──────────────────────────────────────────────────────
  const directDeps = groups.reduce((sum, g) => sum + g.items.length, 0);
  const totalImpacted = directDeps + data.annotations_count;
  const hasImpact = totalImpacted > 0;
  const populatedGroups = groups.filter((g) => g.items.length > 0);

  const log = data.event_log;
  const breadcrumb = [
    { label: log.name, to: `/process/${log.id ?? eventLogId}`, mono: true },
    { label: 'All analyses', to: `/process/${log.id ?? eventLogId}?tab=analysis` },
  ];

  return (
    <Page width="narrow">
      <PageHeader
        level="sub"
        breadcrumb={breadcrumb}
        title="Lineage and impact"
        subtitle={
          <>
            What depends on this log. Check it before you delete, re-import or remap it.{' '}
            <span className="font-mono text-[13px]">{formatNumber(log.total_cases ?? 0)}</span> cases ·{' '}
            <span className="font-mono text-[13px]">{formatNumber(log.total_events ?? 0)}</span> events
            {log.created_at && <> · added {formatDate(log.created_at)}</>}
          </>
        }
      />

      {hasImpact ? (
        <Callout tone="warning" icon={<AlertTriangle size={16} />}>
          <strong className="font-semibold">
            Deleting this log would affect {totalImpacted} item{totalImpacted !== 1 ? 's' : ''}.
          </strong>{' '}
          They read this log directly or through its project. Re-point or remove them first.
        </Callout>
      ) : (
        <Callout icon={<ShieldCheck size={16} />}>
          Nothing depends on this log. You can delete or re-import it without breaking a dashboard, alert, KPI or
          automation.
        </Callout>
      )}

      <div className="grid grid-cols-[repeat(auto-fit,minmax(200px,1fr))] gap-3.5">
        <StatCard label="Direct dependents" value={formatNumber(directDeps)} emphasis={directDeps > 0} footnote="Dashboards, alerts, KPIs, rules and more." />
        <StatCard label="Derived logs" value={formatNumber(data.derived_logs.length)} footnote="Built from this log." />
        <StatCard label="Annotations" value={formatNumber(data.annotations_count)} footnote="Notes on the map." />
        <StatCard label="Version records" value={formatNumber(data.version_history_count)} footnote="Kept in the history." />
      </div>

      {!hasImpact ? (
        <EmptyState
          icon={ShieldCheck}
          title="No dependents yet"
          description="Dashboards, alerts, KPIs and automations you build on this log will show up here."
        />
      ) : (
        <div className="grid grid-cols-1 gap-3.5 lg:grid-cols-2">
          {populatedGroups.map((group) => {
            const Icon = group.icon;
            return (
              <Card key={group.key} aria-labelledby={`lin-${group.key}`}>
                <CardHeader
                  id={`lin-${group.key}`}
                  title={
                    <span className="inline-flex items-center gap-2">
                      <Icon size={15} className="text-fg-muted" aria-hidden />
                      {group.label}
                      <Pill shape="count">{group.items.length}</Pill>
                    </span>
                  }
                  subtitle={group.impact}
                />
                <ul className="px-5 pb-1">
                  {group.items.map((item) => {
                    const inner = (
                      <>
                        <span className={clsx('truncate text-[14px]', item.muted ? 'text-fg-muted' : 'text-fg')}>
                          {item.name}
                        </span>
                        <span className="ml-auto flex shrink-0 items-center gap-2">
                          {item.meta && <span className="font-mono text-[12px] text-fg-muted">{item.meta}</span>}
                          {group.href && (
                            <ArrowRight size={13} className="text-fg-muted group-hover:text-accent-strong" aria-hidden />
                          )}
                        </span>
                      </>
                    );
                    return (
                      <li key={item.id} className="border-b border-line-divider last:border-b-0">
                        {group.href ? (
                          <Link to={group.href(item.id)} className="group flex items-center gap-2 py-2.5 hover:text-accent-strong">
                            {inner}
                          </Link>
                        ) : (
                          <div className="flex items-center gap-2 py-2.5">{inner}</div>
                        )}
                      </li>
                    );
                  })}
                </ul>
              </Card>
            );
          })}
        </div>
      )}

      <p className="m-0 text-[12px] text-fg-muted">
        Lineage covers direct references (initiatives, action rules, annotations) and project items that can read this
        log (dashboards, alerts, KPIs, reports, pipelines).
      </p>
    </Page>
  );
}
