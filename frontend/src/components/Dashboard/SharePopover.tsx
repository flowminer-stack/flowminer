import { useEffect, useRef, useState } from 'react';
import { Check, Copy, Globe, Share2 } from 'lucide-react';
import { Button, Input, SegmentedControl } from '@/components/ui';
import { confirmDialog } from '@/components/common/ConfirmDialog';
import type { Dashboard, ShareExpiry } from '@/types';
import { popoverAlign } from './Toolbar';

const EXPIRY_OPTIONS: { value: ShareExpiry; label: string }[] = [
  { value: '7d', label: '7 days' },
  { value: '30d', label: '30 days' },
  { value: 'never', label: 'Never' },
];

function parseServerDate(iso: string): Date {
  // The server sends UTC; SQLite drops the offset.
  const s = iso.includes('T') ? iso : iso.replace(' ', 'T');
  return new Date(/[zZ]|[+-]\d\d:?\d\d$/.test(s) ? s : `${s}Z`);
}

const longDate = (d: Date) => d.toLocaleDateString('en-US', { month: 'short', day: 'numeric', year: 'numeric' });

/** "live", "expired" or "off": what the public link does right now. */
export function shareState(d: Pick<Dashboard, 'is_shared' | 'share_expires_at'>): 'live' | 'expired' | 'off' {
  if (!d.is_shared) return 'off';
  if (d.share_expires_at && parseServerDate(d.share_expires_at).getTime() <= Date.now()) return 'expired';
  return 'live';
}

// The choice that matches a live link: 7 days or less left reads as "7 days".
function currentExpiry(d: Pick<Dashboard, 'share_expires_at'>): ShareExpiry {
  if (!d.share_expires_at) return 'never';
  const days = (parseServerDate(d.share_expires_at).getTime() - Date.now()) / 86_400_000;
  return days <= 7.01 ? '7d' : '30d';
}

export function shareExpiryText(d: Pick<Dashboard, 'share_expires_at'>, short = false): string {
  if (!d.share_expires_at) return short ? 'no expiry' : 'Never expires';
  const when = longDate(parseServerDate(d.share_expires_at));
  return short ? `until ${when}` : `Expires ${when}`;
}

/**
 * The public link of a dashboard (P2-8). Creating one is a separate,
 * explicit step that says who can see it and for how long (7 days, 30 days
 * or never; 30 by default). A live link shows its expiry, lets the owner
 * change it, and can be turned off, which kills the link for good.
 */
export default function SharePopover({
  dashboard,
  onShare,
  disabledReason,
}: {
  dashboard: Dashboard;
  /** Turn the link on or off, or change its expiry. */
  onShare: (change: { is_shared?: boolean; share_expiry?: ShareExpiry }) => Promise<void>;
  /** Shown as the tooltip of a disabled Share button (demo, viewers). */
  disabledReason?: string | null;
}) {
  const [open, setOpen] = useState(false);
  const [busy, setBusy] = useState(false);
  const [copied, setCopied] = useState(false);
  // The choice for a new link; 30 days unless the owner picks otherwise.
  const [expiry, setExpiry] = useState<ShareExpiry>('30d');
  const ref = useRef<HTMLDivElement>(null);
  const [align, setAlign] = useState<'left' | 'right'>('right');
  const state = shareState(dashboard);

  useEffect(() => {
    if (!open) return;
    setAlign(popoverAlign(ref.current, 340));
    const onDown = (e: MouseEvent) => {
      // The revoke confirmation renders outside the popover.
      if ((e.target as HTMLElement).closest?.('[role="dialog"][aria-modal="true"]')) return;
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

  const link = dashboard.share_token ? `${window.location.origin}/dashboards/shared/${dashboard.share_token}` : '';

  const run = async (change: { is_shared?: boolean; share_expiry?: ShareExpiry }) => {
    setBusy(true);
    try {
      await onShare(change);
    } finally {
      setBusy(false);
    }
  };

  const revoke = async () => {
    const ok = await confirmDialog({
      title: 'Turn off the public link?',
      message: 'Anyone who has the link loses access straight away. Sharing again makes a new link.',
      confirmLabel: 'Turn off link',
      danger: true,
    });
    if (ok) await run({ is_shared: false });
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

  const who = (
    <p className="m-0 text-[12.5px] leading-normal text-fg-secondary">
      Anyone with the link can view this dashboard without signing in, including people outside your team. They see
      every widget with its saved filters and can't open the underlying data.
    </p>
  );

  return (
    <div ref={ref} className="relative" data-export-hide>
      <Button
        size="sm"
        onClick={() => setOpen((o) => !o)}
        aria-expanded={open}
        disabled={!!disabledReason}
        title={disabledReason ?? undefined}
        icon={<Share2 size={14} />}
      >
        Share
      </Button>
      {open && (
        <div
          className={`absolute ${align === 'left' ? 'left-0' : 'right-0'} top-full z-40 mt-1.5 flex w-[340px] max-w-[calc(100vw-24px)] flex-col gap-3 rounded-xl border border-line bg-surface-2 p-3.5 shadow-lg`}
          role="dialog"
          aria-label="Share dashboard"
        >
          {state === 'live' ? (
            <>
              <div className="flex items-center gap-2">
                <Globe size={14} className="text-info" aria-hidden />
                <span className="text-[13px] font-semibold text-fg">Public link is on</span>
                <span className="ml-auto text-[12px] text-fg-muted">{shareExpiryText(dashboard)}</span>
              </div>
              {who}
              {link && (
                <div className="flex gap-1.5">
                  <Input
                    readOnly
                    size="sm"
                    value={link}
                    onFocus={(e) => e.currentTarget.select()}
                    aria-label="Share link"
                    className="flex-1"
                    controlClassName="text-[12px]"
                  />
                  <Button size="sm" onClick={copy} icon={copied ? <Check size={14} className="text-success" /> : <Copy size={14} />}>
                    {copied ? 'Copied' : 'Copy'}
                  </Button>
                </div>
              )}
              <span className="-mb-1.5 text-[12px] text-fg-muted">Link works for, counted from now</span>
              <SegmentedControl
                label="Link works for, counted from now"
                size="sm"
                options={EXPIRY_OPTIONS}
                value={currentExpiry(dashboard)}
                onChange={(v) => void run({ share_expiry: v })}
              />
              <div className="flex justify-end">
                <Button size="sm" variant="danger" disabled={busy} onClick={() => void revoke()}>
                  Turn off link
                </Button>
              </div>
            </>
          ) : (
            <>
              <span className="text-[13px] font-semibold text-fg">
                {state === 'expired' ? 'The public link has expired' : 'Share a public, read-only link'}
              </span>
              {state === 'expired' && dashboard.share_expires_at && (
                <p className="m-0 text-[12.5px] text-fg-secondary">
                  It stopped working on {longDate(parseServerDate(dashboard.share_expires_at))}. A new link is a new
                  address; the old one stays off.
                </p>
              )}
              {who}
              <span className="-mb-1.5 text-[12px] text-fg-muted">Link works for</span>
              <SegmentedControl
                label="Link works for"
                size="sm"
                options={EXPIRY_OPTIONS}
                value={expiry}
                onChange={setExpiry}
              />
              <div className="flex justify-end gap-2">
                <Button size="sm" onClick={() => setOpen(false)}>
                  Cancel
                </Button>
                <Button size="sm" variant="primary" disabled={busy} onClick={() => void run({ is_shared: true, share_expiry: expiry })}>
                  {busy ? 'Creating…' : state === 'expired' ? 'Create a new link' : 'Create public link'}
                </Button>
              </div>
            </>
          )}
        </div>
      )}
    </div>
  );
}
