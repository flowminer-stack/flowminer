import { createContext, useContext, useEffect, type ReactNode } from 'react';
import { createPortal } from 'react-dom';

// The header row of one hub analysis has a slot on the right of the title.
// A module puts its controls there with <AnalysisHeaderActions>. The
// controls stay part of the module's React tree (state, handlers, context),
// and a portal draws them in the header.
//
// `undefined` means no header is listening (the module is rendered outside
// the hub), so the controls render in place. `null` means the header exists
// but its slot element is not attached yet.
const SlotContext = createContext<HTMLElement | null | undefined>(undefined);

// Lets a module replace the header subtitle with a line worked out from its
// data ("846 variants is too many to read..."). `null` means no override.
const SubtitleContext = createContext<((text: string | null) => void) | undefined>(undefined);

export function AnalysisHeaderSlotProvider({
  target,
  onSubtitle,
  children,
}: {
  target: HTMLElement | null;
  onSubtitle?: (text: string | null) => void;
  children: ReactNode;
}) {
  return (
    <SlotContext.Provider value={target}>
      <SubtitleContext.Provider value={onSubtitle}>{children}</SubtitleContext.Provider>
    </SlotContext.Provider>
  );
}

/**
 * Replace the analysis header's subtitle while the module is mounted. Pass
 * null (for example while the data loads) to keep the catalogue subtitle.
 * Does nothing outside the hub.
 */
export function useAnalysisSubtitle(text: string | null) {
  const set = useContext(SubtitleContext);
  useEffect(() => {
    if (!set) return;
    set(text);
    return () => set(null);
  }, [set, text]);
}

/**
 * Controls for the analysis header, right of the title.
 *
 *   <AnalysisHeaderActions>
 *     <SegmentedControl label="Clock" ... />
 *   </AnalysisHeaderActions>
 *
 * Outside the hub it renders the controls as a right-aligned row instead.
 */
export function AnalysisHeaderActions({ children }: { children: ReactNode }) {
  const target = useContext(SlotContext);
  if (target === undefined) return <div className="flex flex-wrap items-center justify-end gap-3">{children}</div>;
  if (target === null) return null;
  return createPortal(children, target);
}
