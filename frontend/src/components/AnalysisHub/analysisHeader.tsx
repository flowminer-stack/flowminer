import { createContext, useContext, type ReactNode } from 'react';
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

export function AnalysisHeaderSlotProvider({ target, children }: { target: HTMLElement | null; children: ReactNode }) {
  return <SlotContext.Provider value={target}>{children}</SlotContext.Provider>;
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
