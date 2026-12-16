import { useEffect } from 'react';
import { useUIStore } from '@/store/uiStore';

/**
 * Tells the shell that this page draws its own header. While any header is
 * mounted, the shell hides its fallback route breadcrumb. PageHeader and
 * LogPageHeader call this; a page with a hand-made header can call it too.
 */
export function usePageHeader() {
  const register = useUIStore((s) => s.registerPageHeader);
  useEffect(() => register(), [register]);
}
