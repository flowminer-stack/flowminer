import { useCallback, useMemo } from 'react';
import { useFilterStore, useActiveProcessFilter } from '@/store/filterStore';
import type { ProcessFilter } from '@/types';

export interface UseProcessFiltersResult {
  /** The active chips as a ProcessFilter ({} when none). The side panel edits this. */
  filters: ProcessFilter;
  /** ``filters``, or undefined when empty; stable while the chips don't change. */
  stableFilters: ProcessFilter | undefined;
  /** Whether any filter is active. */
  hasFilters: boolean;
  /** Write the side panel's facets back to the chips (other chip kinds stay). */
  setPanelFilters: (next: ProcessFilter | ((prev: ProcessFilter) => ProcessFilter)) => void;
}

/**
 * The process view's filter state, with the chip bar as the one source of
 * truth (U-017). The side panel, the edge modal and dashboard drill-downs
 * all read and write the chips, so the toolbar count, the panel and the
 * chip bar can't disagree, and every chip reaches the map and the analysis
 * requests.
 */
export function useProcessFilters(eventLogId?: string): UseProcessFiltersResult {
  const stableFilters = useActiveProcessFilter(eventLogId);
  const applyPanelFilter = useFilterStore((s) => s.applyPanelFilter);
  const filters = useMemo(() => stableFilters ?? {}, [stableFilters]);

  const setPanelFilters = useCallback(
    (next: ProcessFilter | ((prev: ProcessFilter) => ProcessFilter)) => {
      const current = useFilterStore.getState().toProcessFilter();
      applyPanelFilter(typeof next === 'function' ? next(current) : next);
    },
    [applyPanelFilter],
  );

  return { filters, stableFilters, hasFilters: !!stableFilters, setPanelFilters };
}
