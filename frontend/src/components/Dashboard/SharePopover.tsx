import { useEffect, useRef, useState } from 'react';
import { Check, Copy, Share2 } from 'lucide-react';
import type { Dashboard } from '@/types';
import { popoverAlign } from './Toolbar';

/** Turn the public link on or off and copy it. */
export default function SharePopover({
  dashboard,
  onToggle,
  disabledReason,
}: {
  dashboard: Dashboard;
  onToggle: (shared: boolean) => Promise<void>;
  /** Shown as the tooltip of a disabled Share button (demo, viewers). */
  disabledReason?: string | null;
}) {
  const [open, setOpen] = useState(false);
  const [busy, setBusy] = useState(false);
  const [copied, setCopied] = useState(false);
  const ref = useRef<HTMLDivElement>(null);
  const [align, setAlign] = useState<'left' | 'right'>('right');

  useEffect(() => {
    if (!open) return;
    setAlign(popoverAlign(ref.current, 320));
    const onDown = (e: MouseEvent) => {
      if (ref.current && !ref.current.contains(e.target as Node)) setOpen(false);
    };
    const onKey = (e: KeyboardEvent) => e.key === 'Escape' && setOpen(false);
    document.addEventListener('mousedown', onDown);
    document.addEventListener('keydown', onKey);
    return () => {
      document.removeEventListener('mousedown', onDown);
      document.removeEventListener('keydown', onKey);
    };
  }, [open]);

  const link = dashboard.share_token
    ? `${window.location.origin}/dashboards/shared/${dashboard.share_token}`
    : '';

  const toggle = async () => {
    setBusy(true);
    try {
      await onToggle(!dashboard.is_shared);
    } finally {
      setBusy(false);
    }
  };

  const copy = async () => {
    if (!link) return;
    try {
      await navigator.clipboard.writeText(link);
      setCopied(true);
      window.setTimeout(() => setCopied(false), 1500);
    } catch {
      // Clipboard can be blocked; the field stays selectable.
    }
  };

  return (
    <div ref={ref} className="relative" data-export-hide>
      <button
        type="button"
        onClick={() => setOpen((o) => !o)}
        aria-expanded={open}
        disabled={!!disabledReason}
        title={disabledReason ?? undefined}
        className="btn-secondary h-8 px-2.5 py-0 text-[13px]"
      >
        <Share2 className="h-3.5 w-3.5" />
        Share
        {dashboard.is_shared && <span className="h-1.5 w-1.5 rounded-full bg-success" aria-label="Link is on" />}
      </button>
      {open && (
        <div
          className={`absolute ${align === 'left' ? 'left-0' : 'right-0'} top-full z-40 mt-1.5 w-80 rounded-xl border border-line bg-surface-2 p-3`}
          style={{ boxShadow: 'var(--shadow-lg)' }}
          role="dialog"
          aria-label="Share dashboard"
        >
          <label className="flex cursor-pointer items-start gap-2.5">
            <input
              type="checkbox"
              checked={dashboard.is_shared}
              disabled={busy}
              onChange={toggle}
              className="mt-0.5 h-4 w-4 accent-[rgb(var(--c-accent))]"
            />
            <span>
              <span className="block text-[12px] font-semibold text-fg">Anyone with the link can view</span>
              <span className="block text-[11px] text-fg-muted">
                Read-only, no sign-in. Viewers see the widgets with this dashboard's saved filters and cannot
                drill into the data.
              </span>
            </span>
          </label>
          {dashboard.is_shared && link && (
            <div className="mt-3 flex gap-1.5">
              <input
                readOnly
                value={link}
                onFocus={(e) => e.currentTarget.select()}
                className="input h-8 py-1 text-[11px]"
                aria-label="Share link"
              />
              <button type="button" onClick={copy} className="btn-secondary h-8 shrink-0 px-2.5 py-0 text-[12px]">
                {copied ? <Check className="h-3.5 w-3.5 text-success" /> : <Copy className="h-3.5 w-3.5" />}
                {copied ? 'Copied' : 'Copy'}
              </button>
            </div>
          )}
        </div>
      )}
    </div>
  );
}
