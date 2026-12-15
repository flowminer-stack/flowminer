import { triggerDownload } from './processMapExport';

/**
 * Save a server-rendered HTML report as a file instead of opening it.
 *
 * A blob: URL document has the app's origin, so script in a report opened that
 * way could read the JWT in localStorage (X-020). A downloaded file opens from
 * disk under its own file:// origin, where it can't reach the app. The backend
 * escapes log data too; this is the second layer.
 */
export function downloadHtmlReport(html: string, name: string): void {
  const safe = name.replace(/[^A-Za-z0-9._-]+/g, '_').replace(/^[._]+|[._]+$/g, '') || 'report';
  triggerDownload(html, `flowminer-report-${safe}.html`, 'text/html;charset=utf-8');
}
