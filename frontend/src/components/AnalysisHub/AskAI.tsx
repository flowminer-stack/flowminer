import { useRef, useState, useEffect, useMemo } from 'react';
import { useSearchParams } from 'react-router-dom';
import { Send, Sparkles, Zap, User as UserIcon, Bot } from 'lucide-react';
import Markdown from '@/components/common/Markdown';
import clsx from 'clsx';
import { Button, SegmentedControl } from '@/components/ui';
import { AnalysisHeaderActions } from './analysisHeader';
import { ai as aiApi } from '@/api/client';
import type { ChatToolStartEvent, ChatToolResultEvent } from '@/api/client';
import { useFilterStore } from '@/store/filterStore';
import { useEventLogData } from '@/hooks/useProcessMining';
import {
  ToolResultRender,
  type ToolCallState,
} from '@/components/AI/ChatCharts';

interface Props {
  eventLogId: string;
}

type Role = 'user' | 'assistant';

interface Message {
  id: number;
  role: Role;
  text: string;
  streaming?: boolean;
  toolCalls?: ToolCallState[];
}

type Mode = 'chat' | 'agent';

let _msgCounter = 0;

export default function AskAI({ eventLogId }: Props) {
  const [mode, setMode] = useState<Mode>('chat');
  const [question, setQuestion] = useState('');
  const [messages, setMessages] = useState<Message[]>([]);
  const [loading, setLoading] = useState(false);
  const threadRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    threadRef.current?.scrollTo({ top: threadRef.current.scrollHeight, behavior: 'smooth' });
  }, [messages]);

  // Example questions + autocomplete seeded from the log's REAL activity and
  // resource metadata (ThoughtSpot pattern) — generic prompts teach nothing;
  // a question naming the user's own activities shows what Ask can do.
  const { eventLog } = useEventLogData(eventLogId);
  const suggestions = useMemo(() => {
    const acts = eventLog?.activities_list ?? [];
    const s: string[] = [];
    if (acts[0]) s.push(`Why do cases spend so long at "${acts[0]}"?`);
    s.push('Which activities are the biggest bottleneck and why?');
    s.push('What are the top 3 variants, and how different are they?');
    if (acts[1]) s.push(`How often is "${acts[1]}" repeated or skipped?`);
    if (eventLog?.resource_column) {
      s.push('Who handles the most cases, and where does work pile up between people?');
    }
    s.push('Where should we focus automation first?');
    s.push('Summarize the health of this process in 3 bullets.');
    return s.slice(0, 6);
  }, [eventLog]);
  const autocomplete = useMemo(() => {
    const acts = (eventLog?.activities_list ?? []).slice(0, 10);
    return [
      ...suggestions,
      ...acts.map((a) => `How long does "${a}" take on average?`),
      ...acts.map((a) => `Which cases pass through "${a}"?`),
    ];
  }, [eventLog, suggestions]);

  // Hand-off from the global ⌘K palette / deep links: ?q=<question> asks
  // immediately, then strips the param so refresh/remount can't re-ask it.
  const [searchParams, setSearchParams] = useSearchParams();
  const handledQ = useRef<string | null>(null);
  useEffect(() => {
    const q = searchParams.get('q');
    if (!q || handledQ.current === q) return;
    handledQ.current = q;
    setSearchParams(
      (prev) => {
        const next = new URLSearchParams(prev);
        next.delete('q');
        return next;
      },
      { replace: true },
    );
    ask(q);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [searchParams]);

  const ask = async (q: string) => {
    const text = q.trim();
    if (!text || loading) return;
    setQuestion('');

    const userMsg: Message = { id: ++_msgCounter, role: 'user', text };
    const assistantMsg: Message = {
      id: ++_msgCounter,
      role: 'assistant',
      text: '',
      streaming: true,
      toolCalls: [],
    };
    setMessages((m) => [...m, userMsg, assistantMsg]);
    setLoading(true);

    const filterChips = useFilterStore.getState().chips;
    const disabled = useFilterStore.getState().disabled;
    const active = filterChips.filter((c) => !disabled[c.id]);
    const filterPreamble =
      active.length > 0
        ? `Current analysis filters: ${active.map((c) => c.label).join(' · ')}. Take these into account.\n\n`
        : '';
    const enrichedText = filterPreamble + text;

    try {
      if (mode === 'chat') {
        await aiApi.chatStream(eventLogId, enrichedText, {
          onChunk: (chunk: string) => {
            setMessages((m) =>
              m.map((msg) =>
                msg.id === assistantMsg.id
                  ? { ...msg, text: msg.text + chunk }
                  : msg,
              ),
            );
          },
          onToolStart: (event: ChatToolStartEvent) => {
            setMessages((m) =>
              m.map((msg) => {
                if (msg.id !== assistantMsg.id) return msg;
                const existing = msg.toolCalls ?? [];
                if (existing.some((tc) => tc.id === event.id)) return msg;
                return {
                  ...msg,
                  toolCalls: [
                    ...existing,
                    { id: event.id, name: event.name, args: event.args, result: null },
                  ],
                };
              }),
            );
          },
          onToolResult: (event: ChatToolResultEvent) => {
            setMessages((m) =>
              m.map((msg) => {
                if (msg.id !== assistantMsg.id) return msg;
                const existing = msg.toolCalls ?? [];
                return {
                  ...msg,
                  toolCalls: existing.map((tc) =>
                    tc.id === event.id ? { ...tc, result: event.result } : tc,
                  ),
                };
              }),
            );
          },
        });
        setMessages((m) =>
          m.map((msg) =>
            msg.id === assistantMsg.id ? { ...msg, streaming: false } : msg,
          ),
        );
      } else {
        const result = await aiApi.agentRun(eventLogId, enrichedText);
        setMessages((m) =>
          m.map((msg) =>
            msg.id === assistantMsg.id
              ? {
                  ...msg,
                  text: result.text || '(no response)',
                  streaming: false,
                  toolCalls: result.tool_calls?.map((tc) => ({
                    id: tc.name + Math.random(),
                    name: tc.name,
                    args: tc.args,
                    result: null,
                  })),
                }
              : msg,
          ),
        );
      }
    } catch (err) {
      setMessages((m) =>
        m.map((msg) =>
          msg.id === assistantMsg.id
            ? {
                ...msg,
                text: `Request failed: ${err instanceof Error ? err.message : 'unknown error'}`,
                streaming: false,
              }
            : msg,
        ),
      );
    } finally {
      setLoading(false);
    }
  };

  return (
    <div className="flex flex-col gap-3.5">
      <AnalysisHeaderActions>
        <SegmentedControl
          label="Mode"
          variant="muted"
          value={mode}
          onChange={setMode}
          options={[
            { value: 'chat', label: <><Sparkles size={13} aria-hidden /> Chat</>, title: 'Single-turn chat with the log context loaded' },
            { value: 'agent', label: <><Zap size={13} aria-hidden /> Agent</>, title: 'Agent mode, the model calls analysis tools as needed' },
          ]}
        />
      </AnalysisHeaderActions>
      <p className="text-[13px] leading-normal text-fg-secondary">
        Ask a question in plain English. The model sees this log&apos;s summary, variants, bottlenecks and insights.
        In agent mode it can also run analyses as tools.
      </p>

      <section className="flex flex-col overflow-hidden rounded-xl border border-line bg-surface-2">
        {messages.length === 0 ? (
          <div className="flex flex-col gap-2.5 px-[18px] py-4">
            <span className="text-[12px] text-fg-muted">Try one of these</span>
            <div className="flex flex-wrap gap-1.5">
              {suggestions.map((s) => (
                <button
                  type="button"
                  key={s}
                  onClick={() => ask(s)}
                  className="h-8 rounded-full border border-line-strong bg-surface-2 px-3 text-[13px] text-fg-secondary hover:bg-surface-3 hover:text-fg"
                >
                  {s}
                </button>
              ))}
            </div>
          </div>
        ) : (
          <div
            ref={threadRef}
            aria-live="polite"
            className="flex max-h-[520px] min-h-[240px] flex-col gap-3 overflow-y-auto px-[18px] py-4"
          >
            {messages.map((m) => (
              <MessageBubble key={m.id} message={m} eventLogId={eventLogId} />
            ))}
          </div>
        )}

        <div className="flex flex-wrap gap-2 border-t border-line-divider bg-surface-1 px-[18px] py-3">
          {/* Native autocomplete seeded with questions built from the log's own
              activity names: start typing and real, runnable questions appear. */}
          <datalist id={`ask-autocomplete-${eventLogId}`}>
            {autocomplete.map((s) => (
              <option key={s} value={s} />
            ))}
          </datalist>
          <input
            type="text"
            aria-label="Question"
            list={`ask-autocomplete-${eventLogId}`}
            value={question}
            onChange={(e) => setQuestion(e.target.value)}
            onKeyDown={(e) => e.key === 'Enter' && ask(question)}
            placeholder={
              mode === 'chat'
                ? 'e.g. What are the top bottlenecks and why?'
                : 'e.g. Call the tools needed to rank automation candidates.'
            }
            disabled={loading}
            className="input h-9 min-w-[200px] flex-1 py-0 text-[14px]"
          />
          <Button variant="primary" icon={<Send size={14} />} onClick={() => ask(question)} disabled={loading || !question.trim()}>
            {loading ? 'Asking…' : 'Ask'}
          </Button>
          {messages.length > 0 && (
            <Button onClick={() => setMessages([])} disabled={loading} title="Clear conversation">
              Clear
            </Button>
          )}
        </div>
      </section>
    </div>
  );
}

function MessageBubble({ message, eventLogId }: { message: Message; eventLogId: string }) {
  const isUser = message.role === 'user';
  return (
    <div className={clsx('flex gap-2', isUser && 'flex-row-reverse')}>
      <div
        className={clsx(
          'flex h-7 w-7 flex-shrink-0 items-center justify-center rounded-full',
          isUser ? 'bg-ink text-ink-fg' : 'bg-tint text-fg-secondary',
        )}
      >
        {isUser ? <UserIcon size={13} aria-hidden /> : <Bot size={13} aria-hidden />}
      </div>
      <div className={clsx('flex-1 space-y-1.5', isUser && 'text-right')}>
        {/* Inline chart / tool results */}
        {message.toolCalls && message.toolCalls.length > 0 && (
          <div className="mb-1 space-y-1">
            {message.toolCalls.map((tc) => (
              <ToolResultRender key={tc.id} tc={tc} eventLogId={eventLogId} />
            ))}
          </div>
        )}
        <div
          className={clsx(
            'inline-block max-w-full rounded-[10px] px-3.5 py-2.5 text-[13.5px] leading-relaxed',
            isUser ? 'bg-tint text-fg' : 'bg-surface-0 text-fg-secondary',
          )}
        >
          {message.text ? (
            isUser ? (
              <span className="whitespace-pre-wrap">{message.text}</span>
            ) : (
              <Markdown text={message.text} variant="compact" />
            )
          ) : message.streaming ? (
            <span>▊</span>
          ) : null}
          {message.streaming && message.text && (
            <span className="ml-0.5 inline-block animate-pulse">▊</span>
          )}
        </div>
      </div>
    </div>
  );
}
