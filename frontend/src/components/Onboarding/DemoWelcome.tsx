import { useEffect, useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { ArrowRight, Github, Map as MapIcon, Sparkles, Target, X } from 'lucide-react';
import { eventLogs as eventLogsApi } from '@/api/client';
import { Button } from '@/components/ui';
import { useAuthStore, useProjectsStore, useUIStore } from '@/store';
import type { Project } from '@/types';

// The public demo signs visitors in on its own, so they skip the login page
// and its one line about the product. This panel is the demo's front door
// (P1-3): what FlowMiner is, what the five sample processes are, and three
// places to start. It shows in demo mode until dismissed.

export const DEMO_WELCOME_KEY = 'flowminer-demo-welcome-dismissed';
export const REPO_URL = 'https://github.com/flowminer-stack/flowminer';

export function demoWelcomeDismissed(): boolean {
  try {
    return localStorage.getItem(DEMO_WELCOME_KEY) === '1';
  } catch {
    return false;
  }
}

const SAMPLES: { match: RegExp; text: string }[] = [
  { match: /running example/i, text: 'insurance claims, six cases, small enough to read every step' },
  { match: /farm payments/i, text: '1,500 EU farm payments in Germany, from the application to the payout' },
  { match: /order-to-cash|tpc-h/i, text: 'orders from placement to delivery, built by joining two tables' },
  { match: /p2p|procure/i, text: 'a real SAP purchasing process, 250,000 purchase orders' },
  { match: /container|ocel/i, text: 'container shipping, where trucks, containers and documents share events' },
];

function useFirstLog(project: Project | undefined): string | null {
  const [logId, setLogId] = useState<string | null>(null);
  useEffect(() => {
    if (!project) return;
    let cancelled = false;
    eventLogsApi
      .list(project.id)
      .then((logs) => {
        const log = logs.find((l) => l.status === 'ready' && l.log_type !== 'ocel') ?? null;
        if (!cancelled) setLogId(log?.id ?? null);
      })
      .catch(() => {});
    return () => {
      cancelled = true;
    };
  }, [project]);
  return logId;
}

export default function DemoWelcome({ projects, onDismiss }: { projects: Project[]; onDismiss: () => void }) {
  const navigate = useNavigate();
  const askAI = useUIStore((s) => s.askAI);
  const farm = projects.find((p) => /farm payments/i.test(p.name));
  const farmLog = useFirstLog(farm);

  const present = SAMPLES.filter((s) => projects.some((p) => s.match.test(p.name)));
  const fallback = farm ? `/projects/${farm.id}` : '/projects';

  const starts = [
    {
      icon: MapIcon,
      title: 'See a real process',
      body: 'The farm payments map, with the waits and loops FlowMiner found in it.',
      go: () => navigate(farmLog ? `/process/${farmLog}` : fallback),
    },
    {
      icon: Target,
      title: 'What to fix first',
      body: 'Blueprint ranks the fixes by hours saved, with the maths shown.',
      go: () => navigate(farmLog ? `/process/${farmLog}?tab=analysis&analysis=blueprint` : fallback),
    },
    {
      icon: Sparkles,
      title: 'Ask a question',
      body: 'Ask AI answers in plain words, with charts and links to the evidence.',
      go: () => {
        navigate(farmLog ? `/process/${farmLog}` : fallback);
        askAI('Which paths do the applications take most often, and where do they wait longest?');
      },
    },
  ];

  return (
    <section
      data-demo-welcome
      aria-labelledby="demo-welcome-h"
      className="relative flex flex-col gap-4 rounded-2xl border border-line bg-surface-2 p-6 max-sm:p-4"
    >
      <Button
        variant="ghost"
        size="sm"
        iconOnly
        aria-label="Close the welcome"
        onClick={onDismiss}
        icon={<X size={16} />}
        className="absolute right-3 top-3"
      />
      <div className="flex max-w-[760px] flex-col gap-2 pr-8">
        <h2 id="demo-welcome-h" className="m-0 text-[22px] font-semibold tracking-[-0.02em] text-fg">
          This is the FlowMiner demo
        </h2>
        <p className="m-0 text-[14px] leading-relaxed text-fg-secondary">
          FlowMiner reads the event logs your systems already keep and draws how the work really runs: every path a case
          takes, where it waits, where it loops back, and what that costs. This demo is read-only and holds{' '}
          {present.length > 0 ? `${present.length} sample processes` : 'sample processes'}
          {present.length > 0 ? ': ' : '.'}
          {present.map((s, i) => (
            <span key={s.text}>
              {s.text}
              {i < present.length - 1 ? '; ' : '.'}
            </span>
          ))}{' '}
          Nothing you do here is saved.
        </p>
      </div>
      <div className="grid gap-3 sm:grid-cols-3">
        {starts.map((s) => (
          <button
            key={s.title}
            type="button"
            onClick={s.go}
            className="group flex flex-col gap-1.5 rounded-xl border border-line bg-surface-1 p-4 text-left transition-colors hover:border-line-strong hover:bg-surface-2"
          >
            <span className="flex items-center gap-2 text-[14px] font-semibold text-fg">
              <s.icon size={16} aria-hidden className="text-accent" />
              {s.title}
              <ArrowRight size={14} aria-hidden className="ml-auto text-fg-muted transition-transform group-hover:translate-x-0.5" />
            </span>
            <span className="text-[13px] leading-normal text-fg-secondary">{s.body}</span>
          </button>
        ))}
      </div>
      <p className="m-0 flex flex-wrap items-center gap-x-1.5 text-[13px] text-fg-muted">
        Want it on your own data?
        <a
          href={REPO_URL}
          target="_blank"
          rel="noreferrer"
          className="inline-flex items-center gap-1 font-medium text-fg-secondary underline-offset-2 hover:text-fg hover:underline"
        >
          <Github size={13} aria-hidden /> Self-host it from GitHub
        </a>
        <span>It runs with one docker compose command.</span>
      </p>
    </section>
  );
}

/** The welcome panel where demo visitors land, with its own dismiss state. */
export function DemoWelcomeSlot() {
  const demoMode = useAuthStore((s) => s.demoMode);
  const projects = useProjectsStore((s) => s.projects);
  const fetchProjects = useProjectsStore((s) => s.fetchProjects);
  const [dismissed, setDismissed] = useState(demoWelcomeDismissed);
  useEffect(() => {
    if (demoMode && !dismissed && projects.length === 0) void fetchProjects();
  }, [demoMode, dismissed, projects.length, fetchProjects]);
  if (!demoMode || dismissed || projects.length === 0) return null;
  const dismiss = () => {
    setDismissed(true);
    try {
      localStorage.setItem(DEMO_WELCOME_KEY, '1');
    } catch {
      /* private mode: hidden for this visit */
    }
  };
  return <DemoWelcome projects={projects} onDismiss={dismiss} />;
}
