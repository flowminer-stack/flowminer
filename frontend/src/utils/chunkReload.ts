// After an upgrade the open tab still points at JS chunks the new build no
// longer ships. The lazy import fails, React.lazy caches the failure, and
// "Try again" can't recover. A full reload fetches the new index.html and the
// new chunk names. This module detects that failure and reloads once.

const RELOAD_KEY = 'flowminer-chunk-reload-at';
// A second reload inside this window means the reload didn't help (the server
// is mid-deploy, or the chunk is really gone). Stop and show the error.
const LOOP_GUARD_MS = 60_000;

const CHUNK_ERROR_PATTERNS = [
  /Failed to fetch dynamically imported module/i,
  /error loading dynamically imported module/i,
  /Importing a module script failed/i,
  /Unable to preload CSS/i,
  /Loading chunk [\w-]+ failed/i,
  /Loading CSS chunk [\w-]+ failed/i,
  // The SPA fallback answers a missing chunk with index.html.
  /not a valid JavaScript MIME type/i,
  /Expected a JavaScript.*MIME type/i,
];

export function isChunkLoadError(err: unknown): boolean {
  if (!err) return false;
  const name = (err as { name?: string }).name;
  if (name === 'ChunkLoadError') return true;
  const message = err instanceof Error ? err.message : String((err as { message?: unknown }).message ?? err);
  return CHUNK_ERROR_PATTERNS.some((re) => re.test(message));
}

/** True when this tab already reloaded for a stale chunk a moment ago. */
function reloadedRecently(now: number): boolean {
  try {
    const last = Number(sessionStorage.getItem(RELOAD_KEY));
    return Number.isFinite(last) && last > 0 && now - last < LOOP_GUARD_MS;
  } catch {
    // Storage blocked. Without a guard a reload could loop, so don't reload.
    return true;
  }
}

/**
 * Reload the page once to pick up the new build. Returns true when a reload
 * started, false when one already ran in the last minute (the caller should
 * then show its error screen instead).
 */
export function reloadOnceForStaleChunk(): boolean {
  const now = Date.now();
  if (reloadedRecently(now)) return false;
  try {
    sessionStorage.setItem(RELOAD_KEY, String(now));
  } catch {
    return false;
  }
  window.location.reload();
  return true;
}

let installed = false;

/**
 * Vite fires `vite:preloadError` when a dynamic import's preload fails, before
 * the import itself rejects. Reload there so the user never sees the error.
 */
export function installChunkErrorReload(): void {
  if (installed || typeof window === 'undefined') return;
  installed = true;
  window.addEventListener('vite:preloadError', (event) => {
    if (reloadOnceForStaleChunk()) event.preventDefault();
  });
}
