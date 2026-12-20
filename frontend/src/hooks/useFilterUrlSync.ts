import { useEffect } from 'react';
import { useFilterStore } from '@/store/filterStore';
import { logTabFor } from '@/components/Layout/LogFrame';

// Two-way sync between the filter store and the URL `?filters=...`
// query parameter, giving us "saved views as shareable URLs" (UiPath)
// for free. On mount we read the URL once and hydrate the store; on
// every chip change we update the URL without adding history entries.
export function useFilterUrlSync(eventLogId?: string | null) {
  const deserialise = useFilterStore((s) => s.deserialise);
  const setEventLog = useFilterStore((s) => s.setEventLog);
  const serialise = useFilterStore((s) => s.serialise);
  const chips = useFilterStore((s) => s.chips);
  const disabled = useFilterStore((s) => s.disabled);

  // Hydrate on first mount / when the event log changes.
  useEffect(() => {
    if (eventLogId !== undefined) setEventLog(eventLogId ?? null);
    const params = new URLSearchParams(window.location.search);
    const raw = params.get('filters');
    if (raw) {
      try {
        deserialise(decodeURIComponent(raw));
      } catch {
        // Ignore — the URL had a malformed payload.
      }
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [eventLogId]);

  // Push chip changes back to the URL. A chip scoped to another tab (see
  // FilterChip.scope) stays out of this page's URL, so Back or a reload
  // doesn't bring it here.
  useEffect(() => {
    const params = new URLSearchParams(window.location.search);
    const { tab } = logTabFor(window.location.pathname, params);
    const here = chips.filter((c) => !c.scope || c.scope === tab);
    if (here.length === 0) {
      params.delete('filters');
    } else if (here.length === chips.length) {
      params.set('filters', encodeURIComponent(serialise()));
    } else {
      const { eventLogId: logId } = useFilterStore.getState();
      params.set('filters', encodeURIComponent(JSON.stringify({ eventLogId: logId, chips: here, disabled })));
    }
    const qs = params.toString();
    // No bare "?" when there is nothing to put after it.
    const newUrl = `${window.location.pathname}${qs ? `?${qs}` : ''}${window.location.hash}`;
    if (newUrl === `${window.location.pathname}${window.location.search}${window.location.hash}`) return;
    // replaceState, so chip tweaks don't add history entries. Keep the
    // router's own history state.
    window.history.replaceState(window.history.state, '', newUrl);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [chips, disabled]);
}
