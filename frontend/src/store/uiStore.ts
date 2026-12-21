import { create } from 'zustand';
import type { Notification } from '@/types';

// ─── UI Slice ────────────────────────────────────────────────────────────────

type Theme = 'light' | 'dark';

const THEME_KEY = 'flowminer-theme';
const DARK_QUERY = '(prefers-color-scheme: dark)';

/** The theme someone picked in the app, or null to follow the system. */
function storedTheme(): Theme | null {
  try {
    const stored = localStorage.getItem(THEME_KEY);
    return stored === 'dark' || stored === 'light' ? stored : null;
  } catch {
    return null;
  }
}

function systemTheme(): Theme {
  if (typeof window === 'undefined' || !window.matchMedia) return 'light';
  return window.matchMedia(DARK_QUERY).matches ? 'dark' : 'light';
}

// The app follows the system setting until someone picks a theme in the app.
function getInitialTheme(): Theme {
  if (typeof window === 'undefined') return 'light';
  return storedTheme() ?? systemTheme();
}

// Below the md breakpoint the sidebar is a drawer over the page, so it has to
// start closed. On wide screens it starts open as the full sidebar.
// The redesign stacks the sidebar under 760px; md (768px) is the nearest
// Tailwind breakpoint, so the shell switches there.
export const DESKTOP_QUERY = '(min-width: 768px)';

function getInitialSidebarOpen(): boolean {
  if (typeof window === 'undefined' || !window.matchMedia) return true;
  return window.matchMedia(DESKTOP_QUERY).matches;
}

function applyTheme(theme: Theme, remember = true) {
  const root = document.documentElement;
  if (theme === 'dark') {
    root.classList.add('dark');
  } else {
    root.classList.remove('dark');
  }
  if (!remember) return;
  try {
    localStorage.setItem(THEME_KEY, theme);
  } catch {
    /* localStorage unavailable */
  }
}

interface UISlice {
  sidebarOpen: boolean;
  theme: Theme;
  notifications: Notification[];
  // Floating Ask-AI chat panel. The trigger lives in Header so it is
  // always visible; the panel body is mounted by Layout and slides in
  // from the right when this flag is true.
  aiChatOpen: boolean;
  // One-shot input prefill signal. Any component can set this +
  // open the chat to drop a question into the input ready to edit.
  // FloatingAIChat watches it, copies the value into its local
  // input state on mount, then clears it.
  aiChatPrefill: string | null;
  setAiChatOpen: (open: boolean) => void;
  toggleAiChat: () => void;
  askAI: (prefilledQuestion: string) => void;
  setAiChatPrefill: (value: string | null) => void;
  // Global analysis palette (⌘K). The modal body is mounted once by Layout
  // and opened from anywhere — the sidebar trigger, the process-view toolbar,
  // the active-log quick links — via openPalette(). Mirrors aiChatOpen.
  paletteOpen: boolean;
  // The most recently active event log, so ⌘K still works after the user
  // navigates away from a log-scoped route (e.g. to Overview). Persisted.
  lastEventLogId: string | null;
  // The most recently active project (set whenever a project- or log-scoped
  // route resolves). Lets project-scoped destinations (Benchmark, Initiatives)
  // skip the "pick a project" interstitial when context already exists.
  lastProjectId: string | null;
  openPalette: () => void;
  closePalette: () => void;
  togglePalette: () => void;
  setLastEventLogId: (id: string | null) => void;
  setLastProjectId: (id: string | null) => void;
  // How many page headers (ui/PageHeader, LogPageHeader)
  // are mounted. The shell shows its own route breadcrumb only when the page
  // draws no header of its own.
  pageHeaders: number;
  registerPageHeader: () => () => void;
  // Event logs the user opened, newest first, for the sidebar's "Recent logs".
  recentLogs: RecentLog[];
  rememberLog: (log: RecentLog) => void;
  forgetLog: (id: string) => void;
  toggleSidebar: () => void;
  setSidebarOpen: (open: boolean) => void;
  setTheme: (theme: Theme) => void;
  toggleTheme: () => void;
  addNotification: (
    notification: Omit<Notification, 'id'>,
  ) => void;
  removeNotification: (id: string) => void;
}

export interface RecentLog {
  id: string;
  name: string;
  /** Object-centric logs open on /ocpm instead of the process map. */
  ocel?: boolean;
}

const RECENT_LOGS_KEY = 'flowminer-recent-logs';
const RECENT_LOGS_MAX = 5;

function getInitialRecentLogs(): RecentLog[] {
  if (typeof window === 'undefined') return [];
  try {
    const parsed: unknown = JSON.parse(localStorage.getItem(RECENT_LOGS_KEY) ?? '[]');
    if (!Array.isArray(parsed)) return [];
    return parsed
      .filter((v): v is RecentLog => !!v && typeof v.id === 'string' && typeof v.name === 'string')
      .slice(0, RECENT_LOGS_MAX);
  } catch {
    return [];
  }
}

function saveRecentLogs(logs: RecentLog[]) {
  try {
    localStorage.setItem(RECENT_LOGS_KEY, JSON.stringify(logs));
  } catch {
    /* localStorage unavailable */
  }
}

let notificationCounter = 0;

const initialTheme = getInitialTheme();
applyTheme(initialTheme, false);

const LAST_LOG_KEY = 'flowminer-last-event-log';
const LAST_PROJECT_KEY = 'flowminer-last-project';
function getInitialLastLog(): string | null {
  if (typeof window === 'undefined') return null;
  return localStorage.getItem(LAST_LOG_KEY);
}
function getInitialLastProject(): string | null {
  if (typeof window === 'undefined') return null;
  return localStorage.getItem(LAST_PROJECT_KEY);
}

export const useUIStore = create<UISlice>()((set, get) => ({
  sidebarOpen: getInitialSidebarOpen(),
  theme: initialTheme,
  notifications: [],
  aiChatOpen: false,
  aiChatPrefill: null,
  paletteOpen: false,
  lastEventLogId: getInitialLastLog(),
  lastProjectId: getInitialLastProject(),
  pageHeaders: 0,
  recentLogs: getInitialRecentLogs(),

  registerPageHeader: () => {
    set({ pageHeaders: get().pageHeaders + 1 });
    return () => set({ pageHeaders: Math.max(0, get().pageHeaders - 1) });
  },
  rememberLog: (log: RecentLog) => {
    const current = get().recentLogs;
    if (current[0]?.id === log.id && current[0]?.name === log.name) return;
    const next = [log, ...current.filter((l) => l.id !== log.id)].slice(0, RECENT_LOGS_MAX);
    saveRecentLogs(next);
    set({ recentLogs: next });
  },
  forgetLog: (id: string) => {
    const next = get().recentLogs.filter((l) => l.id !== id);
    saveRecentLogs(next);
    set({ recentLogs: next });
  },

  setAiChatOpen: (open: boolean) => set({ aiChatOpen: open }),
  toggleAiChat: () => set({ aiChatOpen: !get().aiChatOpen }),
  setAiChatPrefill: (value: string | null) => set({ aiChatPrefill: value }),
  askAI: (prefilledQuestion: string) =>
    set({ aiChatPrefill: prefilledQuestion, aiChatOpen: true }),

  openPalette: () => set({ paletteOpen: true }),
  closePalette: () => set({ paletteOpen: false }),
  togglePalette: () => set({ paletteOpen: !get().paletteOpen }),
  setLastEventLogId: (id: string | null) => {
    if (id === get().lastEventLogId) return;
    if (typeof window !== 'undefined') {
      if (id) localStorage.setItem(LAST_LOG_KEY, id);
      else localStorage.removeItem(LAST_LOG_KEY);
    }
    set({ lastEventLogId: id });
  },
  setLastProjectId: (id: string | null) => {
    if (id === get().lastProjectId) return;
    if (typeof window !== 'undefined') {
      if (id) localStorage.setItem(LAST_PROJECT_KEY, id);
      else localStorage.removeItem(LAST_PROJECT_KEY);
    }
    set({ lastProjectId: id });
  },

  toggleSidebar: () => set({ sidebarOpen: !get().sidebarOpen }),

  setSidebarOpen: (open: boolean) => set({ sidebarOpen: open }),

  setTheme: (theme: Theme) => {
    applyTheme(theme);
    set({ theme });
  },

  toggleTheme: () => {
    const next = get().theme === 'light' ? 'dark' : 'light';
    applyTheme(next);
    set({ theme: next });
  },

  addNotification: (notification) => {
    const id = `notification-${++notificationCounter}-${Date.now()}`;
    const newNotification: Notification = { ...notification, id };
    set({ notifications: [...get().notifications, newNotification] });

    const duration = notification.duration ?? 5000;
    if (duration > 0) {
      setTimeout(() => {
        get().removeNotification(id);
      }, duration);
    }
  },

  removeNotification: (id: string) => {
    set({
      notifications: get().notifications.filter((n) => n.id !== id),
    });
  },
}));

// Follow a change of the system setting while nobody has picked a theme here.
if (typeof window !== 'undefined' && window.matchMedia) {
  const query = window.matchMedia(DARK_QUERY);
  const follow = () => {
    if (storedTheme()) return;
    const next = systemTheme();
    applyTheme(next, false);
    useUIStore.setState({ theme: next });
  };
  if (query.addEventListener) query.addEventListener('change', follow);
  else if (query.addListener) query.addListener(follow);
}
