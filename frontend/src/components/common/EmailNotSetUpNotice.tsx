import { Link } from 'react-router-dom';
import { MailWarning } from 'lucide-react';
import { useAuthStore } from '@/store';
import clsx from 'clsx';

/**
 * Warns that the server has no mail host, so a scheduled report is saved but
 * never delivered. An admin gets a link to Settings, Health, where the SMTP
 * line shows the same state (U-008).
 */
export default function EmailNotSetUpNotice({
  className,
  after = false,
  onNavigate,
}: {
  className?: string;
  /** Wording for a report that was just scheduled. */
  after?: boolean;
  onNavigate?: () => void;
}) {
  const isAdmin = useAuthStore((s) => s.user?.role === 'admin');
  return (
    <div
      role="status"
      className={clsx(
        'flex gap-2.5 rounded-lg border border-warning-line bg-warning-soft px-3 py-2.5 text-[12px] text-fg-secondary',
        className,
      )}
    >
      <MailWarning size={16} className="mt-0.5 shrink-0 text-warning" aria-hidden="true" />
      <div>
        <p className="font-medium text-fg">
          {after ? 'Nothing will be sent yet.' : 'Email is not set up on this server.'}
        </p>
        <p className="mt-0.5">
          {after
            ? 'This server has no mail host, so the report is saved but no email goes out. '
            : 'You can schedule a report, but it will not send until an admin sets a mail host (SMTP). '}
          {isAdmin ? (
            <Link to="/settings?tab=health" onClick={onNavigate} className="font-medium text-accent hover:text-accent-hover">
              Check Settings, Health
            </Link>
          ) : (
            'Ask an admin to set it up.'
          )}
        </p>
      </div>
    </div>
  );
}
