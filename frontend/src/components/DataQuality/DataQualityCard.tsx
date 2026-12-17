import { useState } from 'react';
import { AlertCircle, AlertTriangle, Info, ShieldCheck, Wrench, X } from 'lucide-react';
import clsx from 'clsx';
import { mining as miningApi, eventLogs as eventLogsApi } from '@/api/client';
import type { DataQualityResponse, DataQualityIssue, TimestampRepairResult } from '@/types';
import LoadingSpinner from '@/components/common/LoadingSpinner';
import { useAnalysisData } from '@/hooks/useAnalysisData';
import { useUIStore } from '@/store';
import { useWriteLock } from '@/store/authStore';
import { Button, Card, Pill, type PillTone } from '@/components/ui';

interface DataQualityCardProps {
  eventLogId: string;
  /** Spacing around the card. Defaults to a gap above it. */
  className?: string;
  /** Adds a Close button to the header. */
  onClose?: () => void;
}

function scoreColor(score: number): string {
  if (score >= 80) return 'text-success';
  if (score >= 50) return 'text-warning';
  return 'text-danger';
}

function scoreBg(score: number): string {
  if (score >= 80) return 'bg-success/10 border-success/20';
  if (score >= 50) return 'bg-warning/10 border-warning/20';
  return 'bg-danger/10 border-danger/20';
}

function scoreLabel(score: number): string {
  if (score >= 80) return 'Good';
  if (score >= 50) return 'Fair';
  return 'Poor';
}

const severityConfig: Record<
  DataQualityIssue['severity'],
  { icon: typeof AlertCircle; color: string; tone: PillTone }
> = {
  error: { icon: AlertCircle, color: 'text-danger', tone: 'critical' },
  warning: { icon: AlertTriangle, color: 'text-warning', tone: 'warning' },
  info: { icon: Info, color: 'text-info', tone: 'info' },
};

export default function DataQualityCard({ eventLogId, className = 'mt-6', onClose }: DataQualityCardProps) {
  const writeLock = useWriteLock();
  const { data, loading, error } = useAnalysisData<DataQualityResponse>(
    eventLogId, 'data_quality', miningApi.getQuality, 'Failed to load quality report.',
    // The checks run on the cases the filter chips keep (A-007).
    { applyFilters: true },
  );
  const addNotification = useUIStore((s) => s.addNotification);
  const [repairPreview, setRepairPreview] = useState<TimestampRepairResult | null>(null);
  const [repairing, setRepairing] = useState(false);

  const handlePreviewRepair = async () => {
    setRepairing(true);
    try {
      const preview = await eventLogsApi.previewTimestampRepair(eventLogId);
      setRepairPreview(preview);
    } catch {
      addNotification({ type: 'error', title: 'Could not preview timestamp repair' });
    } finally {
      setRepairing(false);
    }
  };

  const handleApplyRepair = async () => {
    setRepairing(true);
    try {
      const result = await eventLogsApi.applyTimestampRepair(eventLogId);
      setRepairPreview(null);
      addNotification({
        type: 'success',
        title: 'Timestamps repaired',
        message: `Fixed ${result.ties_fixed} tie${result.ties_fixed !== 1 ? 's' : ''} and ${result.inversions_fixed} inversion${result.inversions_fixed !== 1 ? 's' : ''}.`,
      });
    } catch {
      addNotification({ type: 'error', title: 'Timestamp repair failed' });
    } finally {
      setRepairing(false);
    }
  };

  if (loading) {
    return (
      <Card padding="md" className={clsx('py-6', className)}>
        <LoadingSpinner text="Checking data quality" />
      </Card>
    );
  }

  if (error || !data) {
    return (
      <Card padding="sm" className={clsx('text-[13px] text-fg-muted', className)}>
        {error ?? 'No quality data available.'}
      </Card>
    );
  }

  return (
    <Card padding="md" className={clsx('py-5', className)} aria-label="Data quality report">
      <div className="flex items-start justify-between gap-4">
        <div>
          <h2 className="text-[16px] font-semibold text-fg">Data quality report</h2>
          <p className="mt-0.5 text-[13px] text-fg-muted">
            {data.total_events.toLocaleString()} events checked
            {data.rows_read != null && data.rows_read !== data.total_events &&
              ` (of ${data.rows_read.toLocaleString()} rows in the file)`}
            . {data.issues.length} issue
            {data.issues.length !== 1 ? 's' : ''} found.
          </p>
        </div>

        <div className="flex items-start gap-2">
          {/* Score badge */}
          <div
            className={clsx(
              'flex min-w-[72px] flex-col items-center rounded-lg border px-4 py-2',
              scoreBg(data.overall_score),
            )}
          >
            <span className={clsx('text-2xl font-semibold tabular-nums', scoreColor(data.overall_score))}>
              {data.overall_score}
            </span>
            <span className={clsx('text-[12px] font-medium', scoreColor(data.overall_score))}>
              {scoreLabel(data.overall_score)}
            </span>
          </div>
          {onClose && (
            <Button variant="ghost" size="sm" iconOnly aria-label="Close data quality" icon={<X size={15} />} onClick={onClose} />
          )}
        </div>
      </div>

      {data.issues.length === 0 ? (
        <div className="mt-5 flex items-center gap-2 text-[13px] text-success">
          <ShieldCheck size={15} aria-hidden />
          No issues found. The log looks clean.
        </div>
      ) : (
        <div className="mt-5 divide-y divide-line-divider rounded-xl border border-line">
          {data.issues.map((issue, i) => {
            const cfg = severityConfig[issue.severity];
            const Icon = cfg.icon;
            return (
              <div key={i} className="flex items-start gap-3 px-3.5 py-3">
                <Icon size={14} className={clsx('mt-0.5 shrink-0', cfg.color)} aria-hidden />
                <div className="min-w-0 flex-1">
                  <div className="flex flex-wrap items-center gap-2">
                    <Pill tone={cfg.tone} shape="tag">
                      {issue.category}
                    </Pill>
                    <p className="text-[13px] text-fg">{issue.message}</p>
                  </div>
                  <p className="mt-0.5 text-[12px] text-fg-muted">
                    Affects {issue.affected_count.toLocaleString()} rows (
                    {issue.affected_percentage.toFixed(1)}%)
                    {issue.pattern && (
                      <span title="Event-log imperfection pattern (Suriadi et al. 2017)">
                        . Pattern: {issue.pattern}
                      </span>
                    )}
                  </p>
                  {issue.examples && issue.examples.length > 0 && (
                    <p className="mt-1 text-[12px] text-fg-muted">
                      For example: {issue.examples.join('; ')}
                    </p>
                  )}
                  {issue.fix && (
                    <p className="mt-1 text-[12px] text-fg-secondary">
                      <span className="font-medium">What to do. </span>
                      {issue.fix}
                    </p>
                  )}
                </div>
              </div>
            );
          })}
        </div>
      )}

      {/* Timestamp repair */}
      <div className="mt-5 border-t border-line-divider pt-4">
        {repairPreview ? (
          <div className="rounded-xl border border-line bg-surface-1 p-3">
            <p className="mb-1 text-[13px] font-medium text-fg">Repair preview</p>
            <div className="space-y-0.5 text-[12px] text-fg-muted">
              <p>Ties to fix: <span className="font-medium text-fg">{repairPreview.ties_fixed}</span></p>
              <p>Inversions to fix: <span className="font-medium text-fg">{repairPreview.inversions_fixed}</span></p>
              {repairPreview.outliers_found > 0 && (
                <p className="text-warning">Outliers detected: {repairPreview.outliers_found} (manual review recommended)</p>
              )}
              {repairPreview.ties_fixed === 0 && repairPreview.inversions_fixed === 0 && (
                <p className="text-success">No ties or inversions to repair.</p>
              )}
            </div>
            {(repairPreview.ties_fixed > 0 || repairPreview.inversions_fixed > 0) && (
              <div className="mt-3 flex gap-2">
                <Button
                  variant="primary"
                  size="sm"
                  onClick={handleApplyRepair}
                  disabled={repairing || !!writeLock}
                  title={writeLock ?? undefined}
                >
                  {repairing ? 'Repairing…' : 'Apply repair'}
                </Button>
                <Button variant="ghost" size="sm" onClick={() => setRepairPreview(null)}>
                  Cancel
                </Button>
              </div>
            )}
            {repairPreview.ties_fixed === 0 && repairPreview.inversions_fixed === 0 && (
              <Button variant="ghost" size="sm" className="mt-2" onClick={() => setRepairPreview(null)}>
                Dismiss
              </Button>
            )}
          </div>
        ) : (
          <Button variant="ghost" size="sm" icon={<Wrench size={14} />} onClick={handlePreviewRepair} disabled={repairing}>
            {repairing ? 'Checking…' : 'Repair timestamps'}
          </Button>
        )}
      </div>
    </Card>
  );
}
