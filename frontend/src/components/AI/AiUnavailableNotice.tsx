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
        'flex items-start gap-2 rounded-[10px] border border-line bg-surface-1 text-fg-secondary',
        compact ? 'px-3 py-2 text-[12px]' : 'px-3.5 py-3 text-[13px]',
      )}
    >
      <AlertCircle
        size={compact ? 12 : 14}
        className={clsx(
          'mt-0.5 shrink-0',
          info.reason === 'provider_error' ? 'text-warning' : 'text-fg-muted',
        )}
      />
      <div className="min-w-0 leading-relaxed">
        <p className="m-0">{info.message}</p>
        {isAdmin && (
          <Link
            to="/settings"
            className="mt-1 inline-flex items-center gap-1 font-medium text-accent-strong hover:underline"
          >
            <Settings size={compact ? 10 : 12} />
            Open AI settings
          </Link>
        )}
      </div>
    </div>
  );
}
