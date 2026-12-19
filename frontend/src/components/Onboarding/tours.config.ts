import { PALETTE_SHORTCUT_LABEL } from '@/components/Layout/paletteShortcut';
// Per-route product tours. Each entry declares a ``routePrefix`` and
// a list of steps. The ProductTour component picks the tour with the
// longest matching prefix for the current path, so page-specific
// tours supersede the global welcome.
//
// Adding a tour = append a new entry. No code changes in the
// component itself.

export interface TourStep {
  selector: string;
  title: string;
  body: string;
}

export interface Tour {
  id: string;
  routePrefix: string;
  steps: TourStep[];
  /** Only in the public demo, or only outside it. Unset: both. */
  mode?: 'demo' | 'full';
}

export const TOURS: Tour[] = [
  {
    // The public demo is read-only: this tour only points at what works
    // there (P1-3). Uploads, alerts and settings are left out.
    id: 'welcome-demo',
    routePrefix: '/',
    mode: 'demo',
    steps: [
      {
        selector: 'aside nav a[href="/projects"]',
        title: 'Five sample processes',
        body: 'Each demo project holds a log that is ready to open. Open one to see its process map, its variants and where cases wait.',
      },
      {
        selector: 'aside nav a[href="/overview"]',
        title: 'Overview',
        body: 'Health, cycle times and the top findings across all the sample processes on one page.',
      },
      {
        selector: '[data-tour="sidebar-ask-ai"]',
        title: 'Ask AI',
        body: `Ask about any log in plain words. Answers come with charts and links to the evidence. Press ${PALETTE_SHORTCUT_LABEL} to jump to any page or analysis.`,
      },
    ],
  },
  {
    id: 'welcome',
    routePrefix: '/',
    mode: 'full',
    steps: [
      {
        selector: 'aside nav',
        title: 'Welcome to FlowMiner',
        body: `Projects, dashboards, alerts and your recent logs live in this sidebar. Settings and connectors are at the bottom. Press ${PALETTE_SHORTCUT_LABEL} to search anywhere or "?" to see shortcuts.`,
      },
      {
        selector: 'aside nav a[href="/projects"]',
        title: 'Projects hold your event logs',
        body: 'Each project groups related event logs. Create one, upload a log, and FlowMiner will auto-detect the case / activity / timestamp columns with a confidence score.',
      },
      {
        selector: 'aside nav a[href="/overview"]',
        title: 'Overview shows what needs attention',
        body: 'A summary across your projects, with Mission control, the task inbox and AI-written briefings one click away.',
      },
      {
        selector: 'aside nav a[href="/inbox"]',
        title: 'Turn findings into alerts',
        body: 'Thresholds on any metric trigger email, webhook, Slack, or Teams notifications. Pair with Initiatives to track fixes through to completion.',
      },
    ],
  },
  {
    id: 'process-view',
    routePrefix: '/process/',
    steps: [
      {
        selector: '[data-tour="process-map-toolbar"]',
        title: 'Toolbar controls',
        body: 'Swap absolute / percentage labels, highlight slow activities, or hide individual steps. Every change re-renders without losing your viewport.',
      },
      {
        selector: '[data-tour="filter-chip-bar"]',
        title: 'Filter chips drive everything',
        body: 'Click a node on the map, right-click for scoped filters, or type a filter expression. Every analysis tab re-scopes automatically.',
      },
      {
        selector: '[data-tour="ask-ai"]',
        title: 'Ask AI about this log',
        body: 'Chat mode answers questions about the discovered process — it automatically picks up any active filter chips so "how does this compare to last week" just works.',
      },
    ],
  },
  {
    id: 'variants',
    routePrefix: '/variants/',
    steps: [
      {
        selector: '[data-tour="variant-focus"]',
        title: 'Focus on a single variant',
        body: 'Hit Focus to re-scope every downstream analysis (bottlenecks, conformance, temporal profile) to only the cases of that variant. Hit Why to get an AI explanation of what makes it slow.',
      },
      {
        selector: '[data-tour="variant-evolution"]',
        title: 'Watch the process drift',
        body: 'Variant mix plotted over time reveals concept drift — if the stacked bars shift colour, the current process is no longer the process you modelled.',
      },
    ],
  },
  {
    id: 'ocpm',
    routePrefix: '/ocpm',
    steps: [
      {
        selector: '[data-tour="ocpm-improvements"]',
        title: 'Unified improvement report',
        body: 'OCEL-level findings + every object-type perspective + cross-object patterns in one place. AI writes the exec summary, and each finding has an Explain button for a plain-English walkthrough with 3 concrete next steps.',
      },
    ],
  },
];
