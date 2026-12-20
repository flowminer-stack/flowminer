import { useEffect, useId, useRef, useState } from 'react';
import { userScopedKey } from '@/utils/onboarding';
import { useLocation } from 'react-router-dom';
import { X, ChevronRight, Sparkles } from 'lucide-react';
import { TOURS, type TourStep } from './tours.config';
import { useEscapeKey } from '@/hooks/useEscapeKey';
import { useDialogFocus } from '@/hooks/useDialogFocus';
import { Button } from '@/components/ui';
import { useAuthStore } from '@/store/authStore';
import { useUIStore } from '@/store';

// Guided product tour (Signavio / most enterprise tools).
// A tour is an ordered list of steps, each pointing at a DOM element
// via query selector. Tours are loaded from ``tours.config.ts`` and
// keyed by route prefix so the right tour runs on the right page.
// Completion is stored per-tour-id in localStorage, so the first-time
// experience never repeats but users who navigate to a new area of
// the app still get its dedicated intro.

// Master kill-switch for tours — used by automated tests, screenshots,
// and live demos. Pass ``?tours=off`` once (it persists to localStorage so
// SPA navigation stays tour-free) or set the flag directly. Checked
// synchronously on mount, before any tour is scheduled, so even the first
// page never flashes a tour.
function toursDisabled(): boolean {
  try {
    if (localStorage.getItem('flowminer-tours-off') === '1') return true;
    if (new URLSearchParams(window.location.search).get('tours') === 'off') {
      localStorage.setItem('flowminer-tours-off', '1');
      return true;
    }
  } catch {
    /* localStorage unavailable — fall through */
  }
  return false;
}

// A step's target counts only when it is on screen with a real size, so the
// spotlight never points at empty space.
function visibleTarget(selector: string): HTMLElement | null {
  const el = document.querySelector(selector) as HTMLElement | null;
  if (!el) return null;
  const r = el.getBoundingClientRect();
  if (r.width < 4 || r.height < 4) return null;
  const cs = getComputedStyle(el);
  if (cs.visibility === 'hidden' || cs.display === 'none' || Number(cs.opacity) === 0) return null;
  return el;
}

// The demo welcome panel is open: the tour waits for as long as it stays.
function welcomeOpen(): boolean {
  return !!document.querySelector('[data-demo-welcome]');
}

// The page's main content is still loading. Spinners and the map (until its
// layout is placed) mark themselves aria-busy.
function mainBusy(): boolean {
  return !!document.querySelector('main [aria-busy="true"]');
}

const POLL_MS = 300;
// How long a page may take to show the first step's target before the tour
// gives up for this visit (it tries again on the next one).
const START_TIMEOUT_MS = 20000;
// How long a later step waits for its target before it is skipped.
const STEP_TIMEOUT_MS = 3000;

export function ProductTour() {
  const location = useLocation();
  const demoMode = useAuthStore((s) => s.demoMode);
  const aiChatOpen = useUIStore((s) => s.aiChatOpen);
  const aiOpenRef = useRef(aiChatOpen);
  aiOpenRef.current = aiChatOpen;
  const [tourId, setTourId] = useState<string | null>(null);
  const [steps, setSteps] = useState<TourStep[]>([]);
  const [idx, setIdx] = useState<number | null>(null);
  const [spotlight, setSpotlight] = useState<DOMRect | null>(null);
  const cardRef = useRef<HTMLDivElement>(null);
  const titleId = useId();

  // Pick the best tour for the current route. A tour declares a
  // ``routePrefix`` (default '/') and the longest matching prefix
  // wins, so '/process/:id' gets the process-view tour instead of
  // the generic welcome one.
  useEffect(() => {
    if (toursDisabled()) return;
    const mode = demoMode ? 'demo' : 'full';
    const candidates = TOURS.filter(
      (t) => location.pathname.startsWith(t.routePrefix) && (!t.mode || t.mode === mode),
    ).sort((a, b) => b.routePrefix.length - a.routePrefix.length);
    const tour = candidates[0];
    if (!tour) return;
    const key = userScopedKey(`flowminer-tour-done::${tour.id}`);
    if (localStorage.getItem(key) === '1') return;
    // Wait until the page is ready: no welcome panel or Ask AI panel open, no
    // main content still loading, and a step's target on screen. Ready must
    // hold for two polls in a row, so a layout that is still settling
    // doesn't get a spotlight that then drifts.
    let readyPolls = 0;
    let waited = 0;
    const timer = setInterval(() => {
      if (aiOpenRef.current || welcomeOpen()) {
        readyPolls = 0;
        return;
      }
      waited += POLL_MS;
      const first = mainBusy() ? -1 : tour.steps.findIndex((st) => visibleTarget(st.selector));
      if (first < 0) {
        readyPolls = 0;
        if (waited >= START_TIMEOUT_MS) clearInterval(timer);
        return;
      }
      readyPolls += 1;
      if (readyPolls < 2) return;
      clearInterval(timer);
      setTourId(tour.id);
      setSteps(tour.steps);
      setIdx(first);
    }, POLL_MS);
    return () => clearInterval(timer);
  }, [location.pathname, demoMode]);

  // A route change ends a tour that belongs to the page being left.
  useEffect(() => {
    return () => {
      setTourId(null);
      setSteps([]);
      setIdx(null);
      setSpotlight(null);
    };
  }, [location.pathname]);

  // Point the current step at its target. A step whose target doesn't show
  // within a few seconds is skipped rather than drawn over empty space.
  const [waitingForTarget, setWaitingForTarget] = useState(false);
  useEffect(() => {
    if (idx === null) return;
    const step = steps[idx];
    if (!step) return;
    let el = visibleTarget(step.selector);
    let detach: (() => void) | null = null;
    const attach = (target: HTMLElement) => {
      target.scrollIntoView({ block: 'nearest', inline: 'nearest' });
      setSpotlight(target.getBoundingClientRect());
      setWaitingForTarget(false);
      const update = () => setSpotlight(target.getBoundingClientRect());
      window.addEventListener('resize', update);
      window.addEventListener('scroll', update, true);
      detach = () => {
        window.removeEventListener('resize', update);
        window.removeEventListener('scroll', update, true);
      };
    };
    if (el) {
      attach(el);
      return () => detach?.();
    }
    setSpotlight(null);
    setWaitingForTarget(true);
    let waited = 0;
    const timer = setInterval(() => {
      waited += POLL_MS;
      el = visibleTarget(step.selector);
      if (el) {
        clearInterval(timer);
        attach(el);
        return;
      }
      if (waited >= STEP_TIMEOUT_MS) {
        clearInterval(timer);
        if (import.meta.env.DEV) {
          // eslint-disable-next-line no-console
          console.warn(
            `[ProductTour] step ${idx + 1} selector "${step.selector}" matched no visible element, so the step was skipped. Add the matching data-tour attribute or fix the selector.`,
          );
        }
        setWaitingForTarget(false);
        setIdx((i) => (i === null ? null : i + 1));
      }
    }, POLL_MS);
    return () => {
      clearInterval(timer);
      detach?.();
    };
  }, [idx, steps]);

  const skip = () => {
    if (tourId) {
      localStorage.setItem(userScopedKey(`flowminer-tour-done::${tourId}`), '1');
    }
    setTourId(null);
    setSteps([]);
    setIdx(null);
  };
  const next = () => {
    if (idx === null) return;
    if (idx >= steps.length - 1) {
      skip();
    } else {
      setIdx(idx + 1);
    }
  };

  // Past the last step (the last targets were skipped): the tour is over.
  useEffect(() => {
    if (idx !== null && steps.length > 0 && idx >= steps.length) skip();
  }); // eslint-disable-line react-hooks/exhaustive-deps

  // The Ask AI panel pauses the tour: it never draws on top of the panel.
  const touring = idx !== null && !!steps[idx] && !aiChatOpen && !waitingForTarget && !!spotlight;
  // Escape ends the tour like the close button, and focus stays inside the
  // card while it is open.
  useEscapeKey(skip, touring);
  useDialogFocus(cardRef, touring);

  if (idx === null || !touring) return null;
  const step = steps[idx];
  if (!step || !spotlight) return null;

  return (
    <div className="pointer-events-none fixed inset-0 z-[100]">
      {/* A click-catcher (clicking outside ends the tour), the cut-out
          around the target whose shadow dims the rest of the page, and the
          tour card next to it. The catcher itself is clear: a dark layer
          here would dim the target too and hide the spotlight. */}
      <div className="pointer-events-auto absolute inset-0" onClick={skip} />
      <div
        className="pointer-events-none absolute rounded-lg ring-2 ring-white/70"
        style={{
          top: spotlight.top - 4,
          left: spotlight.left - 4,
          width: spotlight.width + 8,
          height: spotlight.height + 8,
          boxShadow: '0 0 0 9999px rgba(0,0,0,0.55)',
        }}
      />
      <div
        ref={cardRef}
        role="dialog"
        aria-modal="true"
        aria-labelledby={titleId}
        className="pointer-events-auto absolute max-w-sm rounded-xl border border-line bg-surface-2 p-4 shadow-lg"
        style={{
          // Under the target when there is room, otherwise above it.
          top:
            spotlight.bottom + 12 <= window.innerHeight - 200
              ? spotlight.bottom + 12
              : Math.max(16, spotlight.top - 212),
          left: Math.max(16, Math.min(window.innerWidth - 16 - Math.min(384, window.innerWidth - 32), spotlight.left)),
          width: Math.min(384, window.innerWidth - 32),
        }}
      >
        <div className="mb-2 flex items-center justify-between">
          <div className="flex items-center gap-2">
            <Sparkles size={13} className="text-fg-muted" aria-hidden />
            <span className="text-[12px] font-medium text-fg-secondary">
              Tour, step {idx + 1} of {steps.length}
            </span>
          </div>
          <button
            type="button"
            onClick={skip}
            aria-label="Close tour"
            className="rounded-md p-1 text-fg-muted hover:bg-tint hover:text-fg"
          >
            <X size={12} aria-hidden />
          </button>
        </div>
        <p id={titleId} className="m-0 text-[14px] font-semibold text-fg">{step.title}</p>
        <p className="m-0 mt-1 text-[13px] text-fg-muted">{step.body}</p>
        <div className="mt-3 flex justify-end">
          <Button variant="primary" size="sm" onClick={next} data-autofocus>
            {idx >= steps.length - 1 ? 'Finish' : 'Next'}
            <ChevronRight size={12} aria-hidden />
          </Button>
        </div>
      </div>
    </div>
  );
}
