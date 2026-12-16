import { useState } from 'react';
import { ChevronDown, FileSpreadsheet, FileText } from 'lucide-react';
import { Button } from '@/components/ui';
import { mining } from '@/api/client';
import { useUIStore } from '@/store';
import { useEscapeKey } from '@/hooks/useEscapeKey';
import type { ProcessFilter } from '@/types';

/**
 * Export (CSV or Excel of one analysis) and Share (copy a link to the page)
 * for the log header on the Variants and Performance tabs.
 */
export default function LogExportShare({
  eventLogId,
  analysis,
  filters,
}: {
  eventLogId: string;
  /** Analysis name the export endpoint knows, e.g. "variants". */
  analysis: string;
  filters?: ProcessFilter;
}) {
  const addNotification = useUIStore((s) => s.addNotification);
  const [open, setOpen] = useState(false);
  const [busy, setBusy] = useState(false);
  const [copied, setCopied] = useState(false);
  useEscapeKey(() => setOpen(false), open);

  const run = async (format: 'csv' | 'excel') => {
    setOpen(false);
    setBusy(true);
    try {
      if (format === 'csv') await mining.exportCsv(eventLogId, analysis, filters);
      else await mining.exportExcel(eventLogId, analysis, filters);
    } catch (err) {
      addNotification({
        type: 'error',
        title: `${format === 'csv' ? 'CSV' : 'Excel'} export failed`,
        message: err instanceof Error ? err.message : 'The download could not be generated. Try again.',
      });
    } finally {
      setBusy(false);
    }
  };

  const share = async () => {
    try {
      await navigator.clipboard.writeText(window.location.href);
      setCopied(true);
      setTimeout(() => setCopied(false), 2000);
    } catch {
      addNotification({ type: 'error', title: 'Could not copy the link' });
    }
  };

  return (
    <>
      <div className="relative">
        <Button onClick={() => setOpen((o) => !o)} aria-expanded={open} aria-haspopup="menu" className="gap-1.5">
          {busy ? 'Exporting…' : 'Export'}
          <ChevronDown size={13} aria-hidden className="text-fg-muted" />
        </Button>
        {open && (
          <>
            <div className="fixed inset-0 z-20" onClick={() => setOpen(false)} aria-hidden="true" />
            <div
              role="menu"
              className="absolute right-0 top-full z-30 mt-1 w-48 overflow-hidden rounded-lg border border-line bg-surface-2 py-1 shadow-lg"
            >
              {[
                { label: 'CSV file', icon: FileText, f: 'csv' as const },
                { label: 'Excel file', icon: FileSpreadsheet, f: 'excel' as const },
              ].map((item) => (
                <button
                  key={item.f}
                  type="button"
                  role="menuitem"
                  onClick={() => run(item.f)}
                  className="flex w-full items-center gap-2.5 px-3 py-2 text-left text-[13px] text-fg hover:bg-surface-3"
                >
                  <item.icon size={14} aria-hidden className="text-fg-muted" />
                  {item.label}
                </button>
              ))}
            </div>
          </>
        )}
      </div>
      <Button onClick={share} title="Copy a link to this page, filters included">
        {copied ? 'Link copied' : 'Share'}
      </Button>
    </>
  );
}
