import { useEffect, useState } from 'react';
import api from '@/api/http';

// The web app's own version, baked in at build time from the image's
// VERSION build arg (frontend/Dockerfile). "dev" for builds without one.
const WEB_VERSION: string = import.meta.env.VITE_APP_VERSION || 'dev';

/**
 * One line at the foot of the Settings page: the version the server runs
 * (GET /system/version, public) and, when it differs, the version of the
 * web app loaded in this tab. They differ in a tab opened before an
 * upgrade, and a reload fixes it.
 */
export default function VersionNote() {
  const [serverVersion, setServerVersion] = useState<string | null>(null);
  const [failed, setFailed] = useState(false);

  useEffect(() => {
    let cancelled = false;
    api
      .get<{ version: string }>('/system/version')
      .then((r) => {
        if (!cancelled) setServerVersion(r.data.version);
      })
      .catch(() => {
        if (!cancelled) setFailed(true);
      });
    return () => {
      cancelled = true;
    };
  }, []);

  const mismatch = serverVersion !== null && serverVersion !== WEB_VERSION;

  return (
    <p className="mt-8 text-[11px] text-fg-faint" data-testid="version-note">
      {serverVersion !== null ? (
        <>
          FlowMiner <span className="font-mono">{serverVersion}</span>
          {mismatch && (
            <>
              {' '}
              (this page was loaded from web app{' '}
              <span className="font-mono">{WEB_VERSION}</span>; reload it to
              get the version the server runs)
            </>
          )}
        </>
      ) : failed ? (
        <>
          FlowMiner web app <span className="font-mono">{WEB_VERSION}</span>{' '}
          (server version unavailable)
        </>
      ) : null}
    </p>
  );
}
