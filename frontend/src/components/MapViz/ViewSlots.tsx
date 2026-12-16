import { useEffect, type ReactNode } from 'react';
import type { LucideIcon } from 'lucide-react';
import { createPortal } from 'react-dom';

/**
 * The four map views (Map, City, BPMN, Happy path) share one frame on the
 * process page: a card whose toolbar row holds the view switcher in a fixed
 * spot, and a 320px column on the right. The page owns that frame and hands
 * each view two DOM nodes; the view portals its own controls into the
 * toolbar and its side panel into the column, so switching views never
 * moves the switcher.
 */
export interface ViewSlots {
  /** Left part of the card's toolbar row. */
  toolbar: HTMLElement | null;
  /** The column to the right of the card. */
  aside: HTMLElement | null;
  /** Lets the view add to the log header: Export menu items and buttons
   *  before Export (BPMN's downloads and "Use as reference model"). */
  setHeader?: (header: ViewHeader | null) => void;
}

/** What a map view adds to the log header while it is shown. */
export interface ViewHeader {
  /** Extra entries at the top of the Export menu. */
  exports?: { icon: LucideIcon; label: string; detail: string; run: () => void; disabled?: boolean }[];
  /** Buttons before Export. */
  actions?: ReactNode;
}

/**
 * Put a view's exports and actions in the log header while it is mounted.
 * Pass `deps` like a useEffect list. Does nothing when the view is used on
 * its own.
 */
export function useViewHeader(slots: ViewSlots | undefined, header: ViewHeader, deps: unknown[]) {
  const set = slots?.setHeader;
  useEffect(() => {
    if (!set) return;
    set(header);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [set, ...deps]);
  useEffect(() => {
    if (!set) return;
    return () => set(null);
  }, [set]);
}

/**
 * Render children into a slot when the view is mounted in the frame, or in
 * place when it is used on its own (no slots given). While the frame's node
 * is not attached yet, render nothing rather than flash in the wrong place.
 */
export function InSlot({ slots, name, children }: { slots?: ViewSlots; name: 'toolbar' | 'aside'; children: ReactNode }) {
  if (!slots) return <>{children}</>;
  const target = slots[name];
  return target ? createPortal(children, target) : null;
}
