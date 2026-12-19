import { useEffect, useId, useRef, useState } from 'react';
import { userScopedKey } from '@/utils/onboarding';
import { useLocation } from 'react-router-dom';
import { X, ChevronRight, Sparkles } from 'lucide-react';
import { TOURS, type TourStep } from './tours.config';
import { useEscapeKey } from '@/hooks/useEscapeKey';
import { useDialogFocus } from '@/hooks/useDialogFocus';
import { Button } from '@/components/ui';
import { useAuthStore } from '@/store/authStore';
import { demoWelcomeDismissed } from './DemoWelcome';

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

export function ProductTour() {
  const location = useLocation();
  const demoMode = useAuthStore((s) => s.demoMode);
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
    // The demo has its own welcome panel on Projects; don't stack a tour
    // on top of it until it is closed.
    if (demoMode && location.pathname === '/projects' && !demoWelcomeDismissed()) return;
    const mode = demoMode ? 'demo' : 'full';
    const candidates = TOURS.filter(
      (t) => location.pathname.startsWith(t.routePrefix) && (!t.mode || t.mode === mode),
    ).sort((a, b) => b.routePrefix.length - a.routePrefix.length);
    const tour = candidates[0];
    if (!tour) return;
    const key = userScopedKey(`flowminer-tour-done::${tour.id}`);
    if (localStorage.getItem(key) === '1') return;
    // Delay so the page has a chance to mount its target elements.
    const t = setTimeout(() => {
      setTourId(tour.id);
      setSteps(tour.steps);
      setIdx(0);
    }, 800);
    return () => clearTimeout(t);
  }, [location.pathname, demoMode]);

  useEffect(() => {
    if (idx === null) return;
    const step = steps[idx];
    if (!step) return;
    const el = document.querySelector(step.selector) as HTMLElement | null;
    if (!el) {
      // Dev-time guard: a step pointing at a selector that no longer
      // exists in the DOM means the tour silently highlights nothing.
      // Warn loudly during development so this drift is caught the
      // moment a target element is renamed or removed.
      if (import.meta.env.DEV) {
        // eslint-disable-next-line no-console
        console.warn(
          `[ProductTour] step ${idx + 1} selector "${step.selector}" matched no element — the tour will show no spotlight. Add the matching data-tour attribute or fix the selector.`,
        );
      }
      setSpotlight(null);
      return;
    }
    setSpotlight(el.getBoundingClientRect());
    const update = () => setSpotlight(el.getBoundingClientRect());
    window.addEventListener('resize', update);
    window.addEventListener('scroll', update, true);
    return () => {
      window.removeEventListener('resize', update);
      window.removeEventListener('scroll', update, true);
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

  const touring = idx !== null && !!steps[idx];
  // Escape ends the tour like the close button, and focus stays inside the
  // card while it is open.
  useEscapeKey(skip, touring);
  useDialogFocus(cardRef, touring);

  if (idx === null) return null;
  const step = steps[idx];
  if (!step) return null;

  return (
    <div className="pointer-events-none fixed inset-0 z-[100]">
      {/* Dark backdrop with a cut-out around the target, plus the
          tour card floating next to it. */}
      <div className="absolute inset-0 bg-black/60" onClick={skip} />
      {spotlight && (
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
      )}
      <div
        ref={cardRef}
        role="dialog"
        aria-modal="true"
        aria-labelledby={titleId}
        className="pointer-events-auto absolute max-w-sm rounded-xl border border-line bg-surface-2 p-4 shadow-lg"
        style={{
          top: spotlight
            ? Math.min(window.innerHeight - 200, (spotlight.bottom ?? 0) + 12)
            : window.innerHeight / 2 - 80,
          left: spotlight
            ? Math.max(16, Math.min(window.innerWidth - 360, spotlight.left))
            : window.innerWidth / 2 - 160,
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
