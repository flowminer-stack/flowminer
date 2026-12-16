import { useState } from 'react';
import { ChevronDown, Code2, FileCode2, FileDown } from 'lucide-react';
import { Button } from '@/components/ui';
import { mining as miningApi } from '@/api/client';
import { useUIStore } from '@/store';
import { useEscapeKey } from '@/hooks/useEscapeKey';
import { downloadHtmlReport } from '@/utils/htmlReport';
import ExportWorkflowModal from '@/components/Scorecards/ExportWorkflowModal';
import type { ViewHeader } from '@/components/MapViz/ViewSlots';

/**
 * Export and Share for the log header on the process view. Export holds the
 * occasional outputs (HTML report, workflow code, DMN); Share copies a link
 * to this view with its filters.
 */
export default function MapHeaderActions({
  eventLogId,
  hasFilters,
  view,
}: {
  eventLogId: string;
  hasFilters: boolean;
  /** What the current map view adds (BPMN: its downloads and a button). */
  view?: ViewHeader | null;
}) {
  const addNotification = useUIStore((s) => s.addNotification);
  const [open, setOpen] = useState(false);
  const [busy, setBusy] = useState<'report' | 'dmn' | null>(null);
  const [codeOpen, setCodeOpen] = useState(false);
  const [copied, setCopied] = useState(false);
  useEscapeKey(() => setOpen(false), open);

  const exportReport = async () => {
    setBusy('report');
    try {
      const result = await miningApi.getReport(eventLogId);
      // Saved as a file, not opened in a blob: URL tab. A blob document has
      // the app's origin and could read the JWT in localStorage (X-020).
      downloadHtmlReport(result.html, result.event_log_name || eventLogId);
    } catch {
      addNotification({ type: 'error', title: 'Failed to generate report' });
    } finally {
      setBusy(null);
    }
  };

  const exportDmn = async () => {
    setBusy('dmn');
    try {
      await miningApi.downloadDecisionRulesDmn(eventLogId);
    } catch {
      addNotification({ type: 'error', title: 'Failed to export DMN' });
    } finally {
      setBusy(null);
    }
  };

  const share = async () => {
    try {
      // The filters are already in the URL (useFilterUrlSync).
      await navigator.clipboard.writeText(window.location.href);
      setCopied(true);
      setTimeout(() => setCopied(false), 2000);
    } catch {
      addNotification({ type: 'error', title: 'Could not copy the link' });
    }
  };

  const items = [
    ...(view?.exports ?? []),
    {
      icon: FileCode2,
      label: 'HTML report',
      detail: hasFilters ? 'Report of the full log, filters not applied' : 'Printable report, saved as a file',
      run: exportReport,
      disabled: busy === 'report',
    },
    { icon: Code2, label: 'Workflow code', detail: 'Happy path as Temporal, n8n or Airflow', run: () => setCodeOpen(true), disabled: false },
    { icon: FileDown, label: 'Decision rules (DMN)', detail: 'DMN 1.4 XML for Camunda or Trisotech', run: exportDmn, disabled: busy === 'dmn' },
  ];

  return (
    <>
      {view?.actions}
      <div className="relative">
        <Button
          onClick={() => setOpen((o) => !o)}
          aria-expanded={open}
          aria-haspopup="menu"
          className="gap-1.5"
        >
          {busy ? 'Exporting…' : 'Export'}
          <ChevronDown size={13} aria-hidden className="text-fg-muted" />
        </Button>
        {open && (
          <>
            <div className="fixed inset-0 z-20" onClick={() => setOpen(false)} aria-hidden="true" />
            <div
              role="menu"
              className="absolute right-0 top-full z-30 mt-1 w-64 overflow-hidden rounded-lg border border-line bg-surface-2 py-1 shadow-lg"
            >
              {items.map((item) => (
                <button
                  key={item.label}
                  type="button"
                  role="menuitem"
                  disabled={item.disabled}
                  onClick={() => {
                    setOpen(false);
                    item.run();
                  }}
                  className="flex w-full items-start gap-2.5 px-3 py-2 text-left transition-colors hover:bg-surface-3 disabled:opacity-50"
                >
                  <item.icon size={14} className="mt-0.5 shrink-0 text-fg-muted" aria-hidden />
                  <span className="min-w-0 flex-1">
                    <span className="block text-[13px] text-fg">{item.label}</span>
                    <span className="block text-[12px] text-fg-muted">{item.detail}</span>
                  </span>
                </button>
              ))}
            </div>
          </>
        )}
      </div>
      <Button onClick={share} title="Copy a link to this view, filters included">
        {copied ? 'Link copied' : 'Share'}
      </Button>
      {codeOpen && <ExportWorkflowModal eventLogId={eventLogId} isOpen={codeOpen} onClose={() => setCodeOpen(false)} />}
    </>
  );
}
