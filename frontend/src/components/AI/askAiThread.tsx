/**
 * The Ask AI conversation, shared by the floating panel and the Analysis
 * Hub's Ask tab: the streaming state (useAskAiChat) and one assistant turn
 * (AssistantTurn).
 *
 * The panel never sits silent. The question and a "Thinking" line appear
 * the moment the user sends; the server's status lines ("Reading the log",
 * "Checking waiting times") replace it as they arrive, with the seconds
 * elapsed after 3 s. With no new line for 15 s it says the work is still
 * going, and after STALL_TIMEOUT_MS without any line it stops and offers
 * Retry.
 */

import { useCallback, useEffect, useRef, useState } from 'react';
import { Loader2, RotateCcw, AlertTriangle } from 'lucide-react';
import { ai as aiApi } from '@/api/client';
import type { ChatHistoryTurn, ChatSource, LlmUnavailable } from '@/api/client';
import { Markdown } from '@/components/common/Markdown';
import AiUnavailableNotice from './AiUnavailableNotice';
import { AnswerSources, FollowUps, ToolResultRender, type ToolCallState } from './ChatCharts';

export const STALL_TIMEOUT_MS = 150_000;
const QUIET_NOTE_MS = 15_000;

export interface AskMessage {
  id: number;
  role: 'user' | 'assistant';
  text: string;
  /** The question an assistant turn answers, for Retry. */
  question?: string;
  streaming?: boolean;
  status?: string;
  startedAt?: number;
  lastEventAt?: number;
  toolCalls?: ToolCallState[];
  sources?: ChatSource[];
  caseLinks?: Record<string, string>;
  followUps?: string[];
  unavailable?: LlmUnavailable;
  error?: string;
}

let counter = 0;

/**
 * ``scope`` is an event log id, or null for all logs. ``preamble`` adds
 * page context (current page, active filters) to the question sent.
 */
export function useAskAiChat(scope: string | null, preamble?: () => string) {
  const [messages, setMessages] = useState<AskMessage[]>([]);
  const [loading, setLoading] = useState(false);
  const abortRef = useRef<AbortController | null>(null);
  const messagesRef = useRef<AskMessage[]>([]);
  messagesRef.current = messages;

  // A new scope is a new conversation.
  useEffect(() => {
    abortRef.current?.abort();
    setMessages([]);
    setLoading(false);
  }, [scope]);
  useEffect(() => () => abortRef.current?.abort(), []);

  const patch = useCallback((id: number, fn: (m: AskMessage) => AskMessage) => {
    setMessages((all) => all.map((m) => (m.id === id ? fn(m) : m)));
  }, []);

  const run = useCallback(
    async (assistantId: number, question: string, history: ChatHistoryTurn[]) => {
      const controller = new AbortController();
      abortRef.current = controller;
      setLoading(true);
      let last = Date.now();
      let stalled = false;
      const watchdog = window.setInterval(() => {
        if (Date.now() - last > STALL_TIMEOUT_MS) {
          stalled = true;
          controller.abort();
        }
      }, 1000);
      const touch = () => {
        last = Date.now();
        patch(assistantId, (m) => ({ ...m, lastEventAt: last }));
      };
      try {
        await aiApi.chatStream(
          scope,
          (preamble?.() ?? '') + question,
          {
            onAnyEvent: touch,
            onStatus: (label) => patch(assistantId, (m) => ({ ...m, status: label })),
            onChunk: (chunk) => patch(assistantId, (m) => ({ ...m, text: m.text + chunk })),
            onToolStart: (ev) =>
              patch(assistantId, (m) =>
                (m.toolCalls ?? []).some((t) => t.id === ev.id)
                  ? m
                  : {
                      ...m,
                      status: ev.label ?? m.status,
                      toolCalls: [...(m.toolCalls ?? []), { id: ev.id, name: ev.name, label: ev.label, args: ev.args, result: null }],
                    },
              ),
            onToolResult: (ev) =>
              patch(assistantId, (m) => ({
                ...m,
                toolCalls: (m.toolCalls ?? []).map((t) => (t.id === ev.id ? { ...t, result: ev.result } : t)),
              })),
            onSources: (sources, caseLinks) => patch(assistantId, (m) => ({ ...m, sources, caseLinks })),
            onFollowUps: (followUps) => patch(assistantId, (m) => ({ ...m, followUps })),
            onUnavailable: (info) => patch(assistantId, (m) => ({ ...m, unavailable: info })),
            onWarning: (message) => console.warn('[Ask AI]', message),
          },
          history,
          controller.signal,
        );
        patch(assistantId, (m) => ({ ...m, streaming: false }));
      } catch (err) {
        if (controller.signal.aborted && !stalled) return; // closed or scope changed
        patch(assistantId, (m) => ({
          ...m,
          streaming: false,
          error: stalled
            ? 'No answer arrived for a while, so I stopped waiting. Retry, or ask a narrower question.'
            : `The request failed${err instanceof Error && err.message ? ` (${err.message})` : ''}.`,
        }));
      } finally {
        window.clearInterval(watchdog);
        if (abortRef.current === controller) abortRef.current = null;
        setLoading(false);
      }
    },
    [scope, preamble, patch],
  );

  const historyBefore = (list: AskMessage[]): ChatHistoryTurn[] =>
    list
      .filter((m) => !m.streaming && !m.error && m.text)
      .slice(-6)
      .map((m) => ({ role: m.role, content: m.text }));

  const ask = useCallback(
    (q: string) => {
      const question = q.trim();
      if (!question || loading) return;
      const now = Date.now();
      const user: AskMessage = { id: ++counter, role: 'user', text: question };
      const assistant: AskMessage = {
        id: ++counter, role: 'assistant', text: '', question, streaming: true, status: 'Thinking',
        startedAt: now, lastEventAt: now, toolCalls: [],
      };
      const history = historyBefore(messagesRef.current);
      setMessages((m) => [...m, user, assistant]);
      void run(assistant.id, question, history);
    },
    [loading, run],
  );

  const retry = useCallback(
    (assistantId: number) => {
      const msg = messagesRef.current.find((m) => m.id === assistantId);
      if (!msg?.question || loading) return;
      const now = Date.now();
      patch(assistantId, (m) => ({
        ...m, text: '', error: undefined, unavailable: undefined, streaming: true, status: 'Thinking',
        startedAt: now, lastEventAt: now, toolCalls: [], sources: undefined, followUps: undefined,
      }));
      const idx = messagesRef.current.findIndex((m) => m.id === assistantId);
      void run(assistantId, msg.question, historyBefore(messagesRef.current.slice(0, Math.max(0, idx - 1))));
    },
    [loading, run, patch],
  );

  const clear = useCallback(() => {
    abortRef.current?.abort();
    setMessages([]);
  }, []);

  return { messages, setMessages, loading, ask, retry, clear };
}

/** Re-render once a second while something is streaming. */
function useTick(active: boolean) {
  const [, setT] = useState(0);
  useEffect(() => {
    if (!active) return;
    const id = window.setInterval(() => setT((t) => t + 1), 1000);
    return () => window.clearInterval(id);
  }, [active]);
}

function StatusLine({ msg }: { msg: AskMessage }) {
  useTick(!!msg.streaming);
  const now = Date.now();
  const elapsed = msg.startedAt ? Math.floor((now - msg.startedAt) / 1000) : 0;
  const quiet = msg.lastEventAt ? now - msg.lastEventAt > QUIET_NOTE_MS : false;
  return (
    <div className="flex flex-col gap-0.5" role="status" aria-live="polite">
      <p className="m-0 flex items-center gap-1.5 text-[12px] text-fg-muted">
        <Loader2 size={12} className="animate-spin" aria-hidden />
        <span>{msg.status ?? 'Thinking'}…</span>
        {elapsed >= 3 && <span className="tabular-nums text-fg-faint">{elapsed}s</span>}
      </p>
      {quiet && <p className="m-0 pl-[18px] text-[12px] text-fg-faint">Still working. Large logs take longer.</p>}
    </div>
  );
}

export function AssistantTurn({
  msg,
  onAsk,
  onRetry,
  busy,
}: {
  msg: AskMessage;
  onAsk: (q: string) => void;
  onRetry: (id: number) => void;
  busy: boolean;
}) {
  const tools = msg.toolCalls ?? [];
  // KPI tiles from a supporting overview call add noise next to a chart.
  const hasMainVisual = tools.some((t) => t.result?.render && t.result.render.type !== 'kpis');
  const showStatus = msg.streaming && (!msg.text || tools.some((t) => t.result === null));
  return (
    <div className="min-w-0 flex-1">
      {tools.length > 0 && (
        <div className="mb-1 space-y-1">
          {tools.map((tc) =>
            tc.result === null || (hasMainVisual && tc.result.render?.type === 'kpis') ? null : (
              <ToolResultRender key={tc.id} tc={tc} />
            ),
          )}
        </div>
      )}
      {showStatus && <StatusLine msg={msg} />}
      {msg.text && (
        <div className="mt-1 text-[13px] leading-relaxed text-fg-secondary">
          <Markdown text={msg.text} variant="compact" links={msg.caseLinks} />
          {msg.streaming && <span className="ml-1 inline-block h-2.5 w-1.5 animate-pulse bg-fg-muted" aria-hidden />}
        </div>
      )}
      {msg.unavailable && (
        <div className="mt-1">
          <AiUnavailableNotice info={msg.unavailable} compact />
        </div>
      )}
      {msg.error && (
        <div className="mt-1 flex flex-wrap items-center gap-2 rounded-md border border-warning-line bg-warning-soft px-2 py-1.5 text-[12px] text-warning-strong">
          <AlertTriangle size={12} className="shrink-0" aria-hidden />
          <span className="min-w-0 flex-1">{msg.error}</span>
          <button
            type="button"
            onClick={() => onRetry(msg.id)}
            disabled={busy}
            className="inline-flex items-center gap-1 rounded-md border border-line-strong bg-surface-2 px-2 py-0.5 font-medium text-fg hover:bg-surface-3 disabled:opacity-50"
          >
            <RotateCcw size={11} aria-hidden /> Retry
          </button>
        </div>
      )}
      {!msg.streaming && <AnswerSources sources={msg.sources ?? []} />}
      {!msg.streaming && <FollowUps questions={msg.followUps ?? []} onAsk={onAsk} disabled={busy} />}
    </div>
  );
}
