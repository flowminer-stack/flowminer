import { Link } from 'react-router-dom';
import { AlertCircle, Settings } from 'lucide-react';
import clsx from 'clsx';
import { useAuthStore } from '@/store/authStore';
import type { LlmUnavailable } from '@/types';

/**
 * Shown where an AI answer would be when there is none: no provider is
 * configured, or the provider failed. The backend's message says which.
 * Admins get a link to the AI settings; everyone else is told who can fix it
 * by the message itself.
 */
export default function AiUnavailableNotice({
  info,
  compact = false,
}: {
  info: LlmUnavailable;
  compact?: boolean;
}) {
  const isAdmin = useAuthStore((s) => s.user?.role === 'admin' && !s.demoMode);
  return (
    <div
      role="status"
      className={clsx(
        'flex items-start gap-2 rounded-md border border-line bg-surface-1 text-fg-muted',
        compact ? 'px-3 py-2 text-[11px]' : 'p-3 text-[12px]',
      )}
    >
      <AlertCircle
        size={compact ? 12 : 14}
        className={clsx(
          'mt-0.5 shrink-0',
          info.reason === 'provider_error' ? 'text-warning' : 'text-fg-faint',
        )}
      />
      <div className="min-w-0 leading-relaxed">
        <p>{info.message}</p>
        {isAdmin && (
          <Link
            to="/settings"
            className="mt-1 inline-flex items-center gap-1 text-accent hover:underline"
          >
            <Settings size={compact ? 10 : 12} />
            Open AI settings
          </Link>
        )}
      </div>
    </div>
  );
}
