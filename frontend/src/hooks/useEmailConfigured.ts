import { useEffect, useState } from 'react';
import { system } from '@/api/system';

let pending: Promise<boolean | null> | null = null;

function load(force = false): Promise<boolean | null> {
  if (!pending || force) {
    pending = system
      .capabilities()
      .then((c) => c.email_configured)
      // Unknown. The UI shows no warning rather than a wrong one.
      .catch(() => {
        pending = null;
        return null;
      });
  }
  return pending;
}

/**
 * Whether the server can send email. `null` while it loads or if the answer
 * can't be read. Pages that schedule email warn when this is `false` (U-008).
 */
export function useEmailConfigured(): boolean | null {
  const [value, setValue] = useState<boolean | null>(null);
  useEffect(() => {
    let ignore = false;
    load().then((v) => {
      if (!ignore) setValue(v);
    });
    return () => {
      ignore = true;
    };
  }, []);
  return value;
}
