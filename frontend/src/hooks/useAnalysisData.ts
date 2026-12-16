import { useState, useEffect, useCallback, useRef } from 'react';
import { getCached, setCached } from '@/store/analysisCache';
import { filterKey, useActiveProcessFilter } from '@/store/filterStore';
import { describeApiError } from '@/utils/apiError';
import type { ProcessFilter } from '@/types';

interface AnalysisDataResult<T> {
  data: T | null;
  loading: boolean;
  error: string | null;
  retry: () => void;
  /** Seconds elapsed since the current fetch started. Useful for UI
   *  components that want to show progress feedback on slow analyses. */
  elapsedSec: number;
  /** The filter the data was fetched with (undefined when unfiltered). */
  filters: ProcessFilter | undefined;
}

interface AnalysisDataOptions {
  /** The endpoint takes the ``filters`` parameter: pass the active chips to
   *  fetchFn and refetch when they change. Without it the chips are not
   *  sent, and the view shows the "doesn't apply filters" notice. */
  applyFilters?: boolean;
  /** Hold the request until this turns true. Default true. A page can use it
   *  to ask for a header number only after its main view has loaded, so the
   *  two don't compete on the server. */
  enabled?: boolean;
}

/**
 * Shared hook for analysis components that fetch data on mount.
 * Checks the module-level cache first; only calls the API on a miss.
 */
export function useAnalysisData<T>(
  eventLogId: string,
  analysisType: string,
  fetchFn: (eventLogId: string, filters?: ProcessFilter) => Promise<T>,
  errorMessage = `Failed to load ${analysisType}`,
  options: AnalysisDataOptions = {},
): AnalysisDataResult<T> {
  // The active chips as a ProcessFilter, only for endpoints that take it.
  // The cache key folds it in, so two filter sets don't clobber each other.
  const activeFilter = useActiveProcessFilter(eventLogId);
  const filters = options.applyFilters ? activeFilter : undefined;
  const fKey = filterKey(filters);
  const cacheKey = fKey ? `${analysisType}::${fKey}` : analysisType;

  const enabled = options.enabled ?? true;

  const cached = getCached<T>(eventLogId, cacheKey);
  const [data, setData] = useState<T | null>(cached);
  const [loading, setLoading] = useState(!cached && enabled);
  const [error, setError] = useState<string | null>(null);
  const [version, setVersion] = useState(0);
  const [elapsedSec, setElapsedSec] = useState(0);
  const startTimeRef = useRef<number | null>(null);

  const retry = useCallback(() => setVersion((v) => v + 1), []);

  useEffect(() => {
    let ignore = false;

    // On an explicit retry, skip the cache and force a fresh fetch.
    if (version === 0) {
      const existing = getCached<T>(eventLogId, cacheKey);
      if (existing) {
        setData(existing);
        setLoading(false);
        setError(null);
        setElapsedSec(0);
        return;
      }
    }
    if (!enabled) {
      setLoading(false);
      return;
    }

    setLoading(true);
    setError(null);
    setElapsedSec(0);
    startTimeRef.current = Date.now();

    // Tick elapsed seconds while loading so slow analyses can show progress.
    const tick = setInterval(() => {
      if (!ignore && startTimeRef.current) {
        setElapsedSec(Math.round((Date.now() - startTimeRef.current) / 1000));
      }
    }, 1000);

    fetchFn(eventLogId, filters)
      .then((result) => {
        setCached(eventLogId, cacheKey, result);
        if (!ignore) setData(result);
      })
      .catch((err) => {
        if (ignore) return;
        // A plain sentence, using the backend's own explanation when it gave
        // one (e.g. timeout diagnostics), so users see why an analysis failed.
        setError(describeApiError(err, errorMessage).message || errorMessage);
      })
      .finally(() => {
        if (!ignore) setLoading(false);
        clearInterval(tick);
      });

    return () => {
      ignore = true;
      clearInterval(tick);
    };
  }, [eventLogId, cacheKey, version, enabled]); // eslint-disable-line react-hooks/exhaustive-deps

  return { data, loading, error, retry, elapsedSec, filters };
}
