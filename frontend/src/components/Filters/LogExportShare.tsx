import { useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { ChevronDown, FileDown, FileSpreadsheet, FileText, type LucideIcon } from 'lucide-react';
import { Button } from '@/components/ui';
import { mining } from '@/api/client';
import { useUIStore } from '@/store';
import { useEscapeKey } from '@/hooks/useEscapeKey';
import type { ProcessFilter } from '@/types';

export interface ExportMenuItem {
  label: string;
  icon?: LucideIcon;
  /** Runs when the item is picked. The menu closes first. */
  onSelect: () => void | Promise<void>;
  disabled?: boolean;
  /** Shown as the button label while true, e.g. "Generating…". */
  busy?: boolean;
}

/**
 * The log header's Export menu and Share button (copy a link to the page).
 * Every log tab shows them, before "Ask about this log".
 *
 * `analysis` adds CSV and Excel downloads of that analysis; `items` adds the
 * page's own downloads (a PDF report, a CSV built on the page). With neither,
 * the menu offers the event log itself.
 *
 *   <LogExportShare eventLogId={id} analysis="variants" filters={filters} />
 *   <LogExportShare eventLogId={id} items={[{ label: 'PDF report', icon: Download, onSelect: exportPdf }]} />
 */
export default function LogExportShare({
  eventLogId,
  analysis,
  filters,
  items = [],
}: {
  eventLogId: string;
  /** Analysis name the export endpoint knows, e.g. "variants". */
  analysis?: string;
  filters?: ProcessFilter;
  items?: ExportMenuItem[];
}) {
  const navigate = useNavigate();
  const addNotification = useUIStore((s) => s.addNotification);
  const [open, setOpen] = useState(false);
  const [busy, setBusy] = useState(false);
  const [copied, setCopied] = useState(false);
  useEscapeKey(() => setOpen(false), open);

  const run = async (format: 'csv' | 'excel') => {
    if (!analysis) return;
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

  const menu: ExportMenuItem[] = [
    ...(analysis
      ? [
          { label: 'CSV file', icon: FileText, onSelect: () => run('csv') },
          { label: 'Excel file', icon: FileSpreadsheet, onSelect: () => run('excel') },
        ]
      : []),
    ...items,
  ];
  if (menu.length === 0) {
    menu.push({
      label: 'Event log file',
      icon: FileDown,
      onSelect: () => navigate(`/process/${eventLogId}?tab=analysis&analysis=export-log`),
    });
  }
  const working = busy || items.some((i) => i.busy);

  return (
    <>
      <div className="relative">
        <Button onClick={() => setOpen((o) => !o)} aria-expanded={open} aria-haspopup="menu" className="gap-1.5">
          {working ? 'Exporting…' : 'Export'}
          <ChevronDown size={13} aria-hidden className="text-fg-muted" />
        </Button>
        {open && (
          <>
            <div className="fixed inset-0 z-20" onClick={() => setOpen(false)} aria-hidden="true" />
            <div
              role="menu"
              className="absolute right-0 top-full z-30 mt-1 w-48 overflow-hidden rounded-xl border border-line bg-surface-2 py-1 shadow-lg"
            >
              {menu.map((item) => (
                <button
                  key={item.label}
                  type="button"
                  role="menuitem"
                  disabled={item.disabled}
                  onClick={() => {
                    setOpen(false);
                    void item.onSelect();
                  }}
                  className="flex w-full items-center gap-2.5 px-3 py-2 text-left text-[13px] text-fg hover:bg-surface-3 disabled:opacity-50"
                >
                  {item.icon && <item.icon size={14} aria-hidden className="text-fg-muted" />}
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
