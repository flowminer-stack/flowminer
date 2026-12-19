import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { controlClasses } from '@/components/ui';
import { useLocation } from 'react-router-dom';
import {
  Sparkles,
  Send,
  X,
  User as UserIcon,
  Bot,
  AlertCircle,
  AlertTriangle,
  Info,
  Copy,
  Check,
  ChevronDown,
  Search,
  Layers,
} from 'lucide-react';
import clsx from 'clsx';
import { ai as aiApi, dashboards as dashboardsApi } from '@/api/client';
import { useFilterStore } from '@/store/filterStore';
import { useUIStore } from '@/store';
import { useEscapeKey } from '@/hooks/useEscapeKey';
import { useDialogFocus } from '@/hooks/useDialogFocus';
import { AssistantTurn, useAskAiChat } from './askAiThread';

// Global Ask AI panel. It slides in from the right over any authenticated
// page; the trigger lives in the header (useUIStore.aiChatOpen).
//
// Scope: a picker at the top chooses one log or "All logs". It defaults to
// the log of the current page, the log a dashboard reads when opened from a
// dashboard, and "All logs" anywhere else. In "All logs" the agent compares
// logs and can drill into any log the user can see.

interface TopFinding {
  severity: string;
  title: string;
  description: string;
}

interface ScopeLog {
  id: string;
  name: string;
  project_id: string;
  project: string;
  log_type: string;
}

const LOG_SUGGESTIONS = [
  'Summarise the health of this process in three bullets.',
  'Where do cases wait the longest?',
  'What should we fix first?',
];

const ALL_LOGS_SUGGESTIONS = [
  'Which process is the slowest?',
  'Where is the most rework across my logs?',
  'What should we fix first across all processes?',
];

const UUID = '[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}';
// Routes whose first param is an event-log id. ``task-mining`` is left out:
// its param is a project id.
const LOG_ROUTE = new RegExp(
  '^/(?:process|variants|bottlenecks|conformance|root-cause|dotted-chart|social-network|rework|comparison|' +
    'compare-logs|simulate|animation|sustainability|mission-control|ocpm|cases-at-risk|health|drift|' +
    `automation-roi|causal-map|pulse)/(${UUID})`,
);
const DASHBOARD_ROUTE = new RegExp(`^/dashboards/(${UUID})`);

const PAGE_LABELS: Record<string, string> = {
  process: 'Process map',
  variants: 'Variants',
  bottlenecks: 'Bottlenecks',
  conformance: 'Conformance',
  'root-cause': 'Root cause',
  rework: 'Rework',
  'cases-at-risk': 'Cases at risk',
  health: 'Process health',
};

/** The log a dashboard reads, when all its widgets read the same one. */
async function dashboardLog(id: string): Promise<string | null> {
  try {
    const d = await dashboardsApi.get(id);
    const ids = new Set(
      (d.widgets ?? [])
        .map((w) => (w.config as { eventLogId?: unknown })?.eventLogId)
        .filter((v): v is string => typeof v === 'string' && !!v),
    );
    return ids.size === 1 ? [...ids][0] : null;
  } catch {
    return null;
  }
}

function ScopePicker({
  logs,
  scope,
  onChange,
}: {
  logs: ScopeLog[];
  scope: string | null;
  onChange: (id: string | null) => void;
}) {
  const [open, setOpen] = useState(false);
  const [query, setQuery] = useState('');
  const current = logs.find((l) => l.id === scope);
  const label = scope === null ? 'All logs' : current?.name ?? 'This log';
  const q = query.trim().toLowerCase();
  const groups = useMemo(() => {
    const out = new Map<string, ScopeLog[]>();
    for (const l of logs) {
      if (q && !`${l.name} ${l.project}`.toLowerCase().includes(q)) continue;
      out.set(l.project, [...(out.get(l.project) ?? []), l]);
    }
    return [...out.entries()];
  }, [logs, q]);
  const pick = (id: string | null) => {
    onChange(id);
    setOpen(false);
    setQuery('');
  };
  return (
    <div className="relative min-w-0">
      <button
        type="button"
        onClick={() => setOpen((o) => !o)}
        aria-haspopup="listbox"
        aria-expanded={open}
        aria-label={`Scope: ${label}. Change`}
        className="flex max-w-[15rem] items-center gap-1 rounded-full bg-tint px-2.5 py-1 text-[12px] font-medium text-fg-secondary hover:text-fg"
      >
        {scope === null && <Layers size={12} aria-hidden />}
        <span className="truncate">{label}</span>
        <ChevronDown size={12} className="shrink-0" aria-hidden />
      </button>
      {open && (
        <div className="absolute left-0 top-full z-10 mt-1 w-[min(20rem,calc(100vw-2.5rem))] rounded-xl border border-line bg-surface-1 p-1.5 shadow-xl">
          <label className="mb-1 flex items-center gap-1.5 rounded-lg border border-line bg-surface-2 px-2">
            <Search size={12} className="text-fg-muted" aria-hidden />
            <input
              autoFocus
              value={query}
              onChange={(e) => setQuery(e.target.value)}
              placeholder="Find a log"
              aria-label="Find a log"
              className="h-8 min-w-0 flex-1 bg-transparent text-[13px] text-fg outline-none placeholder:text-fg-faint"
            />
          </label>
          <ul role="listbox" aria-label="Chat scope" className="m-0 max-h-72 list-none overflow-y-auto p-0">
            {!q && (
              <li>
                <button
                  type="button"
                  role="option"
                  aria-selected={scope === null}
                  onClick={() => pick(null)}
                  className={clsx(
                    'flex w-full items-center gap-2 rounded-lg px-2 py-1.5 text-left text-[13px] hover:bg-surface-3',
                    scope === null ? 'font-semibold text-fg' : 'text-fg-secondary',
                  )}
                >
                  <Layers size={13} aria-hidden /> All logs
                </button>
              </li>
            )}
            {groups.map(([project, items]) => (
              <li key={project}>
                <p className="m-0 px-2 pb-0.5 pt-2 text-[11px] font-medium uppercase tracking-wide text-fg-faint">{project}</p>
                <ul className="m-0 list-none p-0">
                  {items.map((l) => (
                    <li key={l.id}>
                      <button
                        type="button"
                        role="option"
                        aria-selected={scope === l.id}
                        onClick={() => pick(l.id)}
                        className={clsx(
                          'w-full truncate rounded-lg px-2 py-1.5 text-left text-[13px] hover:bg-surface-3',
                          scope === l.id ? 'font-semibold text-fg' : 'text-fg-secondary',
                        )}
                      >
                        {l.name}
                      </button>
                    </li>
                  ))}
                </ul>
              </li>
            ))}
            {groups.length === 0 && q && <li className="px-2 py-2 text-[12px] text-fg-muted">No log matches.</li>}
          </ul>
        </div>
      )}
    </div>
  );
}

export default function FloatingAIChat() {
  const location = useLocation();
  const open = useUIStore((s) => s.aiChatOpen);
  const setOpen = useUIStore((s) => s.setAiChatOpen);
  const prefill = useUIStore((s) => s.aiChatPrefill);
  const clearPrefill = useUIStore((s) => s.setAiChatPrefill);

  const routeLog = useMemo(() => location.pathname.match(LOG_ROUTE)?.[1] ?? null, [location.pathname]);
  const routeDashboard = useMemo(() => location.pathname.match(DASHBOARD_ROUTE)?.[1] ?? null, [location.pathname]);

  // Scope: undefined until the default is known for this page.
  const [scope, setScope] = useState<string | null | undefined>(undefined);
  useEffect(() => {
    if (!open) return;
    let ignore = false;
    if (routeLog) setScope(routeLog);
    else if (routeDashboard) {
      setScope(null);
      dashboardLog(routeDashboard).then((id) => !ignore && id && setScope(id));
    } else setScope(null);
    return () => {
      ignore = true;
    };
  }, [open, routeLog, routeDashboard]);

  const [logs, setLogs] = useState<ScopeLog[]>([]);
  useEffect(() => {
    if (!open) return;
    let ignore = false;
    aiApi
      .chatScopes()
      .then((l) => !ignore && setLogs(l))
      .catch(() => undefined);
    return () => {
      ignore = true;
    };
  }, [open]);

  const active = scope ?? null;
  const onLogPage = !!routeLog && active === routeLog;

  // Page and filter context, only when the chat is about the log on screen.
  const preamble = useCallback(() => {
    if (!onLogPage) return '';
    const seg = location.pathname.split('/')[1] ?? '';
    const page = PAGE_LABELS[seg];
    const { chips, disabled } = useFilterStore.getState();
    const on = chips.filter((c) => !disabled[c.id]);
    return (
      (page ? `(The user is on the ${page} page.) ` : '') +
      (on.length ? `(Filters on the page: ${on.map((c) => c.label).join(', ')}. The tools see the whole log.) ` : '')
    );
  }, [onLogPage, location.pathname]);

  const { messages, loading, ask, retry, clear } = useAskAiChat(active, preamble);

  const [question, setQuestion] = useState('');
  const [suggestions, setSuggestions] = useState<string[]>(LOG_SUGGESTIONS);
  const [topFindings, setTopFindings] = useState<TopFinding[]>([]);
  const [copiedMsgId, setCopiedMsgId] = useState<number | null>(null);
  const threadRef = useRef<HTMLDivElement>(null);
  const inputRef = useRef<HTMLInputElement>(null);
  const panelRef = useRef<HTMLDivElement>(null);

  const closePanel = useCallback(() => setOpen(false), [setOpen]);
  useEscapeKey(closePanel, open);
  useDialogFocus(panelRef, open);

  useEffect(() => {
    threadRef.current?.scrollTo({ top: threadRef.current.scrollHeight, behavior: 'smooth' });
  }, [messages]);

  useEffect(() => {
    if (!open) return;
    const id = setTimeout(() => inputRef.current?.focus(), 50);
    return () => clearTimeout(id);
  }, [open]);

  // External components open the chat with a question filled in.
  useEffect(() => {
    if (open && prefill) {
      setQuestion(prefill);
      clearPrefill(null);
      setTimeout(() => {
        const el = inputRef.current;
        el?.focus();
        if (el) el.setSelectionRange(el.value.length, el.value.length);
      }, 60);
    }
  }, [open, prefill, clearPrefill]);

  // Data-anchored suggestions for one log; fixed ones for all logs.
  useEffect(() => {
    if (!open) return;
    if (!active) {
      setSuggestions(ALL_LOGS_SUGGESTIONS);
      setTopFindings([]);
      return;
    }
    let cancelled = false;
    setSuggestions(LOG_SUGGESTIONS);
    setTopFindings([]);
    aiApi
      .chatSuggestions(active)
      .then((r) => {
        if (cancelled) return;
        if (Array.isArray(r.suggestions) && r.suggestions.length) setSuggestions(r.suggestions);
        setTopFindings(r.top_findings ?? []);
      })
      .catch(() => undefined);
    return () => {
      cancelled = true;
    };
  }, [open, active]);

  if (!open) return null;

  const send = (q: string) => {
    if (!q.trim() || loading) return;
    setQuestion('');
    ask(q);
  };

  const severityIcon = (sev: string) => {
    if (sev === 'critical') return <AlertCircle size={14} className="shrink-0 text-accent-strong" aria-label="Critical" />;
    if (sev === 'warning') return <AlertTriangle size={14} className="shrink-0 text-warning" aria-label="Warning" />;
    return <Info size={14} className="shrink-0 text-fg-muted" aria-label="Info" />;
  };

  const copyMessage = (id: number, text: string) => {
    navigator.clipboard.writeText(text).then(
      () => {
        setCopiedMsgId(id);
        setTimeout(() => setCopiedMsgId(null), 1500);
      },
      () => {},
    );
  };

  return (
    <div className="fixed inset-0 z-[60] flex items-stretch justify-end bg-black/40">
      <div className="absolute inset-0" onClick={() => setOpen(false)} aria-hidden="true" />
      <div
        ref={panelRef}
        role="dialog"
        aria-modal="true"
        aria-label="Ask AI"
        className="relative flex h-full w-full max-w-md flex-col border-l border-line bg-surface-2 shadow-2xl"
      >
        <div className="flex items-center justify-between gap-2 border-b border-line-divider px-4 py-3">
          <div className="flex min-w-0 items-center gap-2">
            <Sparkles size={15} className="shrink-0 text-fg-muted" aria-hidden />
            <span className="shrink-0 text-[15px] font-semibold text-fg">Ask AI</span>
            <ScopePicker logs={logs} scope={active} onChange={(id) => setScope(id)} />
          </div>
          <div className="flex shrink-0 items-center gap-1">
            {messages.length > 0 && (
              <button
                type="button"
                onClick={clear}
                className="rounded-lg px-2 py-1 text-[12px] text-fg-muted hover:bg-surface-3 hover:text-fg"
              >
                New chat
              </button>
            )}
            <button
              type="button"
              onClick={() => setOpen(false)}
              className="flex h-8 w-8 items-center justify-center rounded-lg text-fg-muted hover:bg-surface-3 hover:text-fg"
              aria-label="Close Ask AI"
            >
              <X size={16} aria-hidden />
            </button>
          </div>
        </div>

        <div ref={threadRef} className="flex-1 overflow-y-auto px-4 py-4">
          {messages.length === 0 ? (
            <div className="space-y-4">
              <p className="m-0 text-[13px] leading-relaxed text-fg-secondary">
                {active
                  ? 'Ask anything about this log. Answers come with charts and links to the evidence.'
                  : 'Ask across all the logs you can see: which process is slowest, where the rework is, what to fix first. Pick a log above to go deeper.'}
              </p>
              {topFindings.length > 0 && (
                <div>
                  <p className="m-0 mb-1.5 text-[12px] font-medium text-fg-muted">Top findings in this log</p>
                  <div className="space-y-1.5">
                    {topFindings.map((f, i) => (
                      <button
                        key={`${f.title}-${i}`}
                        type="button"
                        onClick={() => send(`Explain this finding: ${f.title}`)}
                        className="flex w-full items-start gap-2.5 rounded-[10px] border border-line bg-surface-1 px-3 py-2.5 text-left transition-colors hover:border-line-strong hover:bg-surface-3"
                      >
                        <div className="mt-0.5">{severityIcon(f.severity)}</div>
                        <div className="min-w-0 flex-1">
                          <p className="m-0 truncate text-[13px] font-medium text-fg">{f.title}</p>
                          <p className="m-0 mt-0.5 line-clamp-2 text-[12px] text-fg-muted">{f.description}</p>
                        </div>
                      </button>
                    ))}
                  </div>
                </div>
              )}
              <div>
                <p className="m-0 mb-1.5 text-[12px] font-medium text-fg-muted">
                  {topFindings.length > 0 ? 'Or ask' : 'Try asking'}
                </p>
                <div className="flex flex-col items-start gap-1.5">
                  {suggestions.map((s) => (
                    <button
                      key={s}
                      type="button"
                      onClick={() => send(s)}
                      className="max-w-full rounded-lg border border-line-strong bg-surface-2 px-3 py-1 text-left text-[12px] text-fg-secondary transition-colors hover:bg-surface-3 hover:text-fg"
                    >
                      {s}
                    </button>
                  ))}
                </div>
              </div>
            </div>
          ) : (
            <div className="space-y-4" aria-live="polite">
              {messages.map((m) => (
                <div key={m.id} className="group flex items-start gap-2">
                  <div
                    className={clsx(
                      'mt-0.5 flex h-6 w-6 shrink-0 items-center justify-center rounded-full',
                      m.role === 'user' ? 'bg-tint text-fg-muted' : 'bg-ink text-ink-fg',
                    )}
                    aria-hidden
                  >
                    {m.role === 'user' ? <UserIcon size={12} /> : <Bot size={12} />}
                  </div>
                  {m.role === 'user' ? (
                    <p className="m-0 min-w-0 flex-1 whitespace-pre-wrap pt-0.5 text-[13px] font-medium text-fg">{m.text}</p>
                  ) : (
                    <div className="min-w-0 flex-1">
                      <AssistantTurn msg={m} onAsk={send} onRetry={retry} busy={loading} />
                      {!m.streaming && m.text && (
                        <button
                          type="button"
                          onClick={() => copyMessage(m.id, m.text)}
                          className="mt-1 flex items-center gap-1 rounded-md px-1.5 py-0.5 text-[12px] text-fg-muted opacity-0 transition-opacity hover:bg-surface-3 hover:text-fg focus:opacity-100 group-hover:opacity-100"
                          aria-label="Copy answer"
                        >
                          {copiedMsgId === m.id ? (
                            <>
                              <Check size={12} className="text-success" /> Copied
                            </>
                          ) : (
                            <>
                              <Copy size={12} /> Copy
                            </>
                          )}
                        </button>
                      )}
                    </div>
                  )}
                </div>
              ))}
            </div>
          )}
        </div>

        <div className="border-t border-line-divider px-4 py-3">
          <div className="flex items-center gap-2">
            <input
              ref={inputRef}
              type="text"
              value={question}
              onChange={(e) => setQuestion(e.target.value)}
              onKeyDown={(e) => {
                if (e.key === 'Enter' && !e.shiftKey) {
                  e.preventDefault();
                  send(question);
                }
              }}
              placeholder={active ? 'Ask about this log…' : 'Ask across all your logs…'}
              aria-label={active ? 'Question about this log' : 'Question about all logs'}
              disabled={loading}
              data-autofocus
              autoFocus
              className={controlClasses({ size: 'sm', className: 'h-9 flex-1' })}
            />
            <button
              type="button"
              onClick={() => send(question)}
              disabled={!question.trim() || loading}
              className="flex h-9 w-9 shrink-0 items-center justify-center rounded-lg bg-ink text-ink-fg transition-opacity hover:opacity-90 disabled:opacity-40"
              aria-label="Send"
            >
              <Send size={14} />
            </button>
          </div>
        </div>
      </div>
    </div>
  );
}
