// Lightweight, client-only onboarding activation tracking.
//
// A self-hosted instance has no telemetry backend, so the getting-started
// checklist tracks completion via four localStorage flags. Any surface that
// represents a real activation milestone calls markOnboardingStep(); the
// OnboardingWizard reads the flags and listens for the change event so it can
// re-render its progress without a full reload.

import { useAuthStore } from '@/store/authStore';

/**
 * A localStorage key that belongs to the signed-in user. Two people who share
 * one browser each get their own progress, so a new account does not open on
 * "You're all set" (U-031).
 */
export function userScopedKey(base: string): string {
  const id = useAuthStore.getState().user?.id;
  return id ? `${base}::${id}` : base;
}

export type OnboardingStep = 'sample' | 'upload' | 'map' | 'analysis';

export const ONBOARDING_STEP_ORDER: OnboardingStep[] = [
  'sample',
  'upload',
  'map',
  'analysis',
];

const STEP_KEYS: Record<OnboardingStep, string> = {
  sample: 'fm-onb-sample',
  upload: 'fm-onb-upload',
  map: 'fm-onb-map',
  analysis: 'fm-onb-analysis',
};

/** Event fired (same-tab) whenever a step flag flips, so React can re-read. */
export const ONBOARDING_EVENT = 'flowminer-onboarding-progress';

export function markOnboardingStep(step: OnboardingStep): void {
  if (typeof window === 'undefined') return;
  if (localStorage.getItem(userScopedKey(STEP_KEYS[step])) === '1') return;
  localStorage.setItem(userScopedKey(STEP_KEYS[step]), '1');
  window.dispatchEvent(new CustomEvent(ONBOARDING_EVENT));
}

export function getOnboardingProgress(): Record<OnboardingStep, boolean> {
  if (typeof window === 'undefined') {
    return { sample: false, upload: false, map: false, analysis: false };
  }
  return {
    sample: localStorage.getItem(userScopedKey(STEP_KEYS.sample)) === '1',
    upload: localStorage.getItem(userScopedKey(STEP_KEYS.upload)) === '1',
    map: localStorage.getItem(userScopedKey(STEP_KEYS.map)) === '1',
    analysis: localStorage.getItem(userScopedKey(STEP_KEYS.analysis)) === '1',
  };
}
