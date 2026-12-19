import { useEffect, useState } from 'react';
import { useEscapeKey } from '@/hooks/useEscapeKey';
import { Markdown } from '@/components/common/Markdown';
import {
  Lightbulb,
  TrendingDown,
  ChevronDown,
  ChevronRight,
  Sparkles,
  Layers,
  Network,
  MessageSquare,
  X,
  FileDown,
  RotateCcw,
} from 'lucide-react';
import { Button, Card, CardBody, CardHeader, Pill, StatCard } from '@/components/ui';
import { Callout } from '@/components/patterns';
import { ocel as ocelApi } from '@/api/client';
import type {
  OCPMImprovementFinding,
  OCPMImprovementReport,
  OCPMImprovementReportJob,
  OCPMObjectTypeSection,
} from '@/api/client';
import LoadingSpinner from '@/components/common/LoadingSpinner';
import { downloadHtmlReport } from '@/utils/htmlReport';
import { formatRelativeTime, plural } from '@/utils/format';

const REPORT_POLL_MS = 3000;

// ── Presentation helpers ──────────────────────────────────────────────

const SEVERITY = {
  critical: { tone: 'critical', label: 'Critical' },
  warning: { tone: 'warning', label: 'Warning' },
  info: { tone: 'neutral', label: 'Info' },
} as const;

function SeverityTag({ severity }: { severity: OCPMImprovementFinding['severity'] }) {
  const s = SEVERITY[severity as keyof typeof SEVERITY] ?? SEVERITY.info;
  return (
    <Pill tone={s.tone} shape="tag" className="mt-[3px]">
      {s.label}
    </Pill>
  );
}

function FindingCard({
  finding,
  onExplain,
}: {
  finding: OCPMImprovementFinding;
  onExplain?: (finding: OCPMImprovementFinding) => void;
}) {
  return (
    <div className="flex items-start gap-3 border-b border-line-divider py-3 last:border-b-0">
      <SeverityTag severity={finding.severity} />
      <div className="min-w-0 flex-1">
        <div className="flex items-start justify-between gap-2">
          <p className="m-0 text-[14px] font-medium leading-snug text-fg">
            {finding.title}
          </p>
          {onExplain && (
            <Button
              variant="ghost"
              size="sm"
              onClick={() => onExplain(finding)}
              icon={<Sparkles size={13} />}
              title="Explain this with AI"
              className="shrink-0"
            >
              Explain
            </Button>
          )}
        </div>
        <p className="m-0 mt-0.5 text-[12px] text-fg-muted">{finding.description}</p>
        {finding.recommendation && (
          <p className="m-0 mt-1.5 flex items-start gap-1.5 text-[12px] text-fg-secondary">
            <Lightbulb size={12} className="mt-0.5 shrink-0 text-fg-muted" aria-hidden />
            {finding.recommendation}
          </p>
        )}
        {finding.impact_estimate && (
          <p className="m-0 mt-1 flex items-start gap-1.5 text-[12px] font-medium text-accent-strong">
            <TrendingDown size={12} className="mt-0.5 shrink-0" aria-hidden />
            {finding.impact_estimate}
          </p>
        )}
        {finding.related_activities && finding.related_activities.length > 0 && (
          <div className="mt-1.5 flex flex-wrap gap-1">
            {finding.related_activities.slice(0, 4).map((a) => (
              <span
                key={a}
                className="rounded-[5px] bg-tint px-1.5 py-0.5 text-[11px] text-fg-secondary"
              >
                {a}
              </span>
            ))}
          </div>
        )}
      </div>
    </div>
  );
}

// ── AI narrative block ────────────────────────────────────────────────

function NarrativeBlock({ ocelId }: { ocelId: string }) {
  const [narrative, setNarrative] = useState<string | null>(null);
  const [available, setAvailable] = useState(true);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let cancelled = false;
    setLoading(true);
    setError(null);
    ocelApi
      .narrateImprovementReport(ocelId)
      .then((r) => {
        if (cancelled) return;
        setNarrative(r.narrative);
        setAvailable(r.available ?? r.llm_configured);
      })
      .catch((e) => {
        if (cancelled) return;
        setError(e instanceof Error ? e.message : 'Failed to load narrative');
      })
      .finally(() => {
        if (!cancelled) setLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, [ocelId]);

  if (loading) {
    return (
      <Card padding="md">
        <p className="m-0 flex items-center gap-2 text-[13px] text-fg-muted">
          <span className="h-3 w-3 animate-spin rounded-full border-2 border-line border-t-fg-muted" aria-hidden />
          Writing the summary…
        </p>
      </Card>
    );
  }

  if (error || !narrative) {
    return null;
  }

  // No model wrote this text: say so in one quiet line instead of an
  // "AI summary" card.
  if (!available) {
    return (
      <p className="m-0 flex items-center gap-2 rounded-[10px] border border-line bg-surface-1 px-3 py-2 text-[12px] text-fg-muted">
        <Sparkles size={13} className="shrink-0" aria-hidden />
        {narrative}
      </p>
    );
  }

  return (
    <Card aria-labelledby="ocpm-sum-h">
      <CardHeader
        id="ocpm-sum-h"
        title={
          <span className="inline-flex items-center gap-2">
            <Sparkles size={15} className="text-fg-muted" aria-hidden />
            Summary
          </span>
        }
        subtitle="Written by the AI from the findings below."
      />
      <CardBody className="text-[13px] leading-relaxed text-fg-secondary">
        <Markdown text={narrative} />
      </CardBody>
    </Card>
  );
}

// ── Explain-this drawer ───────────────────────────────────────────────

function ExplainDrawer({
  ocelId,
  finding,
  onClose,
}: {
  ocelId: string;
  finding: OCPMImprovementFinding;
  onClose: () => void;
}) {
  const [explanation, setExplanation] = useState<string | null>(null);
  const [llmConfigured, setLlmConfigured] = useState<boolean | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  useEscapeKey(onClose);

  useEffect(() => {
    let cancelled = false;
    setLoading(true);
    setError(null);
    ocelApi
      .explainImprovementFinding(ocelId, finding)
      .then((r) => {
        if (cancelled) return;
        setExplanation(r.explanation);
        setLlmConfigured(r.llm_configured);
      })
      .catch((e) => {
        if (cancelled) return;
        setError(e instanceof Error ? e.message : 'Failed to load explanation');
      })
      .finally(() => {
        if (!cancelled) setLoading(false);
      });
    return () => {
      cancelled = true;
    };
    // finding is left out of the deps on purpose. We fetch only
    // once per open. The parent unmounts the drawer when the user
    // picks a different finding.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [ocelId]);

  return (
    <div
      className="fixed inset-0 z-50 flex items-stretch justify-end bg-black/40"
      onClick={onClose}
    >
      <div
        role="dialog"
        aria-modal="true"
        aria-label="Improvement finding explanation"
        className="flex h-full w-full max-w-md flex-col border-l border-line bg-surface-2 shadow-2xl"
        onClick={(e) => e.stopPropagation()}
      >
        <div className="flex items-start justify-between gap-3 border-b border-line-divider px-5 py-4">
          <div className="min-w-0 flex-1">
            <p className="m-0 flex items-center gap-1.5 text-[12px] font-medium text-fg-muted">
              <Sparkles size={13} aria-hidden />
              AI explanation
            </p>
            <p className="m-0 mt-1 text-[16px] font-semibold leading-snug text-fg">
              {finding.title}
            </p>
          </div>
          <Button variant="ghost" size="sm" iconOnly aria-label="Close" onClick={onClose} icon={<X size={15} />} />
        </div>
        <div className="flex-1 overflow-y-auto px-5 py-4">
          {loading ? (
            <p className="m-0 flex items-center gap-2 text-[13px] text-fg-muted">
              <span className="h-3 w-3 animate-spin rounded-full border-2 border-line border-t-fg-muted" aria-hidden />
              Thinking…
            </p>
          ) : error ? (
            <Callout tone="warning">{error}</Callout>
          ) : (
            <>
              {llmConfigured === false && (
                <Callout tone="warning" className="mb-3">
                  No AI model is set up, so this is the context the model would have read. Set{' '}
                  <code className="font-mono">OPENROUTER_API_KEY</code> on the backend to get real explanations.
                </Callout>
              )}
              <div className="whitespace-pre-wrap text-[13px] leading-relaxed text-fg-secondary">
                {explanation}
              </div>
            </>
          )}
        </div>
      </div>
    </div>
  );
}

function ObjectTypeSection({
  section,
  defaultOpen,
  onExplain,
}: {
  section: OCPMObjectTypeSection;
  defaultOpen: boolean;
  onExplain: (finding: OCPMImprovementFinding) => void;
}) {
  const [open, setOpen] = useState(defaultOpen);
  const hasIssues = section.critical_count > 0 || section.warning_count > 0;

  return (
    <Card>
      <button
        type="button"
        onClick={() => setOpen((v) => !v)}
        aria-expanded={open}
        className="flex w-full flex-wrap items-center justify-between gap-2 px-5 py-3.5 text-left transition-colors hover:bg-row-hover"
      >
        <div className="flex min-w-0 items-center gap-2.5">
          {open ? (
            <ChevronDown size={14} className="shrink-0 text-fg-muted" aria-hidden />
          ) : (
            <ChevronRight size={14} className="shrink-0 text-fg-muted" aria-hidden />
          )}
          <span className="truncate text-[14px] font-medium text-fg">
            {section.object_type}
          </span>
          <span className="font-mono text-[12px] text-fg-muted max-sm:hidden">
            {plural(section.total_cases, 'case')} · {plural(section.total_events, 'event')} · {plural(section.total_activities, 'activity', 'activities')}
          </span>
        </div>
        <div className="flex shrink-0 items-center gap-1.5">
          {section.critical_count > 0 && <Pill tone="critical">{section.critical_count} critical</Pill>}
          {section.warning_count > 0 && <Pill tone="warning">{section.warning_count} warning{section.warning_count > 1 ? 's' : ''}</Pill>}
          {!hasIssues && !section.error && <Pill tone="success">Clean</Pill>}
        </div>
      </button>
      {open && (
        <div className="border-t border-line-divider px-5 pb-1">
          {section.error ? (
            <p className="m-0 py-3 text-[13px] text-fg-muted">{section.error}</p>
          ) : section.findings.length === 0 ? (
            <p className="m-0 py-3 text-[13px] text-fg-muted">Nothing to fix for this object type.</p>
          ) : (
            <div>
              {section.findings.map((f, i) => (
                <FindingCard key={i} finding={f} onExplain={onExplain} />
              ))}
            </div>
          )}
        </div>
      )}
    </Card>
  );
}

// ── Page component ───────────────────────────────────────────────────

export default function ImprovementReport({ ocelId }: { ocelId: string }) {
  const [report, setReport] = useState<OCPMImprovementReport | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [explainTarget, setExplainTarget] = useState<OCPMImprovementFinding | null>(null);
  const [exportingReport, setExportingReport] = useState(false);
  const [job, setJob] = useState<OCPMImprovementReportJob | null>(null);
  const [attempt, setAttempt] = useState(0);

  // Save the printable HTML report as a file. Opening it in a blob: URL tab
  // would give it the app's origin, and the LLM narrative in it could then
  // read the JWT in localStorage (X-020).
  const handleExportReport = async () => {
    setExportingReport(true);
    try {
      const result = await ocelApi.getReport(ocelId);
      downloadHtmlReport(result.html, result.event_log_name || ocelId);
    } finally {
      setExportingReport(false);
    }
  };

  // The report runs as a background job: start it (or join the one that is
  // running, or get the finished report) and poll until it is done.
  useEffect(() => {
    let cancelled = false;
    let timer: number | undefined;
    setLoading(true);
    setError(null);
    setReport(null);
    setJob(null);

    const finish = (r: OCPMImprovementReport) => {
      if (cancelled) return;
      setReport(r);
      setLoading(false);
    };
    const fail = (message: string) => {
      if (cancelled) return;
      setError(message);
      setLoading(false);
    };
    const poll = () => {
      ocelApi
        .getImprovementReportJob(ocelId)
        .then(apply)
        .catch(() => {
          // Keep the last known state and try again.
          if (!cancelled) timer = window.setTimeout(poll, REPORT_POLL_MS);
        });
    };
    function apply(next: OCPMImprovementReportJob) {
      if (cancelled) return;
      setJob(next);
      if (next.status === 'done' && next.result) {
        finish(next.result);
      } else if (next.status === 'failed') {
        fail(next.error ?? 'The report did not finish.');
      } else {
        timer = window.setTimeout(poll, REPORT_POLL_MS);
      }
    }

    ocelApi
      .startImprovementReportJob(ocelId)
      .then(apply)
      .catch((e) => {
        const status = (e as { response?: { status?: number } })?.response?.status;
        if (status === 403) {
          // A read-only demo session can't queue jobs. Ask for the report
          // directly instead; the server builds it while the request waits.
          ocelApi
            .getImprovementReport(ocelId)
            .then(finish)
            .catch(() => fail('The report could not be built. Try again in a minute.'));
          return;
        }
        fail('The report could not be started. Try again in a minute.');
      });
    return () => {
      cancelled = true;
      window.clearTimeout(timer);
    };
  }, [ocelId, attempt]);

  if (loading) {
    const since = job?.started_at ?? job?.queued_at;
    const text =
      job?.status === 'running'
        ? `Building the report for every object type, started ${since ? formatRelativeTime(since) : 'just now'}. A large log can take a minute or more. You can leave this page; the report is kept for 12 hours.`
        : job?.status === 'queued'
          ? 'The report is waiting for a background worker to pick it up.'
          : 'Loading the report.';
    return (
      <div className="flex h-64 items-center justify-center">
        <LoadingSpinner size="lg" text={text} />
      </div>
    );
  }

  if (error) {
    return (
      <Callout
        tone="warning"
        action={
          <Button variant="secondary" size="sm" onClick={() => setAttempt((n) => n + 1)} icon={<RotateCcw size={13} />}>
            Try again
          </Button>
        }
      >
        {error}
      </Callout>
    );
  }

  if (!report) return null;

  return (
    <div className="flex flex-col gap-3.5">
      <div className="flex flex-wrap items-end justify-between gap-3">
        <div className="min-w-0">
          <h2 className="m-0 text-[20px] font-semibold tracking-[-0.02em] text-fg">What to improve</h2>
          <p className="m-0 mt-1 max-w-[720px] text-[13px] text-fg-secondary">{report.summary}</p>
        </div>
        <Button
          variant="secondary"
          size="sm"
          onClick={handleExportReport}
          disabled={exportingReport}
          icon={<FileDown size={13} />}
          title="Download a printable HTML report with every finding"
        >
          {exportingReport ? 'Building…' : 'Download report'}
        </Button>
      </div>
      <div className="grid grid-cols-[repeat(auto-fit,minmax(150px,1fr))] gap-3.5">
        <StatCard label="Findings" value={report.total_findings} />
        <StatCard label="Critical" value={report.critical_count} emphasis={report.critical_count > 0} />
        <StatCard label="Warnings" value={report.warning_count} />
        <StatCard label="Object types checked" value={report.per_object_type.length} />
      </div>

      <NarrativeBlock ocelId={ocelId} />

      {report.cross_object_findings.length > 0 && (
        <Card aria-labelledby="ocpm-cross-h" className="px-5 pb-1 pt-4">
          <h3 id="ocpm-cross-h" className="m-0 flex items-center gap-2 text-[16px] font-semibold text-fg">
            <Network size={15} className="text-fg-muted" aria-hidden />
            Across object types
            <Pill shape="count">{report.cross_object_findings.length}</Pill>
          </h3>
          <p className="m-0 mt-0.5 text-[12px] text-fg-muted">
            These show up in more than one object type, so one fix pays off in every view. Start here.
          </p>
          <div className="mt-1">
            {report.cross_object_findings.map((f, i) => (
              <FindingCard key={i} finding={f} onExplain={setExplainTarget} />
            ))}
          </div>
        </Card>
      )}

      {report.ocel_findings.length > 0 && (
        <Card aria-labelledby="ocpm-struct-h" className="px-5 pb-1 pt-4">
          <h3 id="ocpm-struct-h" className="m-0 flex items-center gap-2 text-[16px] font-semibold text-fg">
            <Layers size={15} className="text-fg-muted" aria-hidden />
            Log structure
            <Pill shape="count">{report.ocel_findings.length}</Pill>
          </h3>
          <p className="m-0 mt-0.5 text-[12px] text-fg-muted">
            Things only visible in the OCEL log as a whole, like how balanced the object types are and which objects
            take part in everything.
          </p>
          <div className="mt-1">
            {report.ocel_findings.map((f, i) => (
              <FindingCard key={i} finding={f} onExplain={setExplainTarget} />
            ))}
          </div>
        </Card>
      )}

      {/* ── Per-object-type sections ───────────────────────────────── */}
      <div>
        <h3 className="m-0 text-[16px] font-semibold text-fg">Per object type</h3>
        <p className="m-0 mb-2.5 mt-0.5 text-[12px] text-fg-muted">
          FlowMiner flattens the log for each object type and runs the usual checks on it: bottlenecks, variants, rework,
          conformance and more. Types with critical findings start open.
        </p>
        <div className="flex flex-col gap-2">
          {report.per_object_type.map((section, i) => (
            <ObjectTypeSection
              key={section.object_type}
              section={section}
              defaultOpen={section.critical_count > 0 || i === 0}
              onExplain={setExplainTarget}
            />
          ))}
        </div>
      </div>

      {/* ── Ask AI hint ────────────────────────────────────────────── */}
      <Callout icon={<MessageSquare size={16} />}>
        Want to dig further? Click Explain on a finding for a plain-English breakdown with next steps. Or open one object
        type from the Overview tab and ask the AI about its process.
      </Callout>

      {/* ── Explain drawer (conditional, z-50) ─────────────────────── */}
      {explainTarget && (
        <ExplainDrawer
          ocelId={ocelId}
          finding={explainTarget}
          onClose={() => setExplainTarget(null)}
        />
      )}
    </div>
  );
}
