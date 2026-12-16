import { useEffect, useState } from 'react';
import axios from 'axios';
import { RefreshCw, Shield } from 'lucide-react';
import clsx from 'clsx';
import { Button, Card, CardHeader, EmptyState, Pill } from '@/components/ui';
import { systemSettings } from '@/api/client';
import type { SystemHealthResponse } from '@/api/client';
import { useAuthStore } from '@/store';

export default function HealthTab() {
  const user = useAuthStore((s) => s.user);
  const canViewHealth = user?.role === 'admin';

  const [health, setHealth] = useState<SystemHealthResponse | null>(null);
  const [healthLoading, setHealthLoading] = useState(false);
  const [healthError, setHealthError] = useState<string | null>(null);
  // Bumping this triggers the health-fetch effect — used by the
  // Refresh button so we re-run the same code path the tab uses on mount.
  const [healthReloadKey, setHealthReloadKey] = useState(0);

  // Fetch system health when the Health tab opens or the user clicks
  // Refresh (which bumps healthReloadKey).
  useEffect(() => {
    if (!canViewHealth) return;
    let cancelled = false;
    setHealthLoading(true);
    setHealthError(null);
    systemSettings
      .getSystemHealth()
      .then((res) => {
        if (cancelled) return;
        setHealth(res);
      })
      .catch((err) => {
        if (cancelled) return;
        let message = 'Failed to load system health.';
        if (axios.isAxiosError(err)) {
          const detail = err.response?.data?.detail;
          if (typeof detail === 'string') message = detail;
        }
        setHealth(null);
        setHealthError(message);
      })
      .finally(() => {
        if (!cancelled) setHealthLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, [canViewHealth, healthReloadKey]);

  if (!canViewHealth) {
    return <EmptyState icon={Shield} title="Admins only" description="Only admins can see the system health checks." />;
  }

  return (
    <Card aria-labelledby="health-h">
      <CardHeader
        id="health-h"
        title="System health"
        subtitle="The services this server depends on, checked now. No secret values are shown."
        action={
          <Button
            size="sm"
            onClick={() => setHealthReloadKey((k) => k + 1)}
            disabled={healthLoading}
            icon={<RefreshCw size={14} className={clsx(healthLoading && 'animate-spin')} />}
          >
            Check again
          </Button>
        }
      />

      {healthLoading && !health && <p className="px-5 py-4 text-[13px] text-fg-muted">Checking...</p>}

      {!healthLoading && healthError && !health && (
        <p className="px-5 py-4 text-[13px] text-danger" role="alert">
          {healthError}
        </p>
      )}

      {health && (
        <ul className="divide-y divide-line-divider">
          {(
            [
              { key: 'database', label: 'Database' },
              { key: 'redis', label: 'Redis' },
              { key: 'encryption', label: 'Encryption' },
              { key: 'llm_provider', label: 'AI provider' },
              { key: 'smtp', label: 'Email (SMTP)' },
              { key: 'upload_dir', label: 'Upload folder' },
            ] as const
          ).map(({ key, label }) => {
            const status = health[key];
            // SMTP without a host, the null AI provider and an encryption key
            // derived from SECRET_KEY all work, but deserve a look.
            const notice =
              status.ok &&
              ((key === 'smtp' && status.detail.startsWith('disabled')) ||
                (key === 'llm_provider' && status.detail.startsWith('null')) ||
                (key === 'encryption' && status.detail.startsWith('derived from SECRET_KEY')));
            return (
              <li key={key} className="flex items-start justify-between gap-4 px-5 py-3">
                <div className="min-w-0">
                  <p className="text-[14px] font-medium text-fg">{label}</p>
                  <p className="mt-0.5 break-words font-mono text-[12px] text-fg-muted">{status.detail}</p>
                </div>
                <Pill tone={!status.ok ? 'critical' : notice ? 'warning' : 'success'} dot={status.ok}>
                  {!status.ok ? 'Error' : notice ? 'Check' : 'OK'}
                </Pill>
              </li>
            );
          })}
        </ul>
      )}

      <p className="border-t border-line-divider px-5 py-3 text-[12px] text-fg-muted">
        Load balancers should probe <span className="font-mono">/health/ready</span> instead.
      </p>
    </Card>
  );
}
