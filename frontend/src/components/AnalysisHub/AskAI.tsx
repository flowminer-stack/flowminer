import { useCallback, useRef, useState, useEffect, useMemo } from 'react';
import { useSearchParams } from 'react-router-dom';
import { Send, Sparkles, Zap, User as UserIcon, Bot } from 'lucide-react';
import clsx from 'clsx';
import { Button, SegmentedControl, controlClasses } from '@/components/ui';
import { AnalysisHeaderActions } from './analysisHeader';
import { ai as aiApi } from '@/api/client';
import { useFilterStore } from '@/store/filterStore';
import { useEventLogData } from '@/hooks/useProcessMining';
import { AssistantTurn, useAskAiChat, type AskMessage } from '@/components/AI/askAiThread';

interface Props {
  eventLogId: string;
}

type Mode = 'chat' | 'agent';

let _agentCounter = 1_000_000;

export default function AskAI({ eventLogId }: Props) {
  const [mode, setMode] = useState<Mode>('chat');
  const [question, setQuestion] = useState('');
  const threadRef = useRef<HTMLDivElement>(null);
  const preamble = useCallback(() => {
    const { chips, disabled } = useFilterStore.getState();
    const on = chips.filter((c) => !disabled[c.id]);
    return on.length ? `(Filters on the page: ${on.map((c) => c.label).join(', ')}. The tools see the whole log.) ` : '';
  }, []);
  const chat = useAskAiChat(eventLogId, preamble);
  const { messages, setMessages, clear } = chat;
  const [agentBusy, setAgentBusy] = useState(false);
  const loading = chat.loading || agentBusy;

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
    if (mode === 'chat') {
      chat.ask(text);
      return;
    }
    // Agent mode: one non-streaming run that reports its tool calls.
    const userId = ++_agentCounter;
    const id = ++_agentCounter;
    setMessages((m) => [
      ...m,
      { id: userId, role: 'user', text },
      { id, role: 'assistant', text: '', question: text, streaming: true, status: 'Running the agent', startedAt: Date.now(), lastEventAt: Date.now() },
    ]);
    setAgentBusy(true);
    try {
      const result = await aiApi.agentRun(eventLogId, preamble() + text);
      setMessages((m) =>
        m.map((msg) => (msg.id === id ? { ...msg, text: result.text || '(no response)', streaming: false } : msg)),
      );
    } catch (err) {
      setMessages((m) =>
        m.map((msg) =>
          msg.id === id
            ? { ...msg, streaming: false, error: `The request failed${err instanceof Error ? ` (${err.message})` : ''}.` }
            : msg,
        ),
      );
    } finally {
      setAgentBusy(false);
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
            { value: 'chat', label: <><Sparkles size={13} aria-hidden /> Chat</>, title: 'Answers with charts and evidence links' },
            { value: 'agent', label: <><Zap size={13} aria-hidden /> Agent</>, title: 'Agent mode, the model calls analysis tools as needed' },
          ]}
        />
      </AnalysisHeaderActions>
      <p className="text-[13px] leading-normal text-fg-secondary">
        Ask a question in plain English. Chat runs analyses on this log as it answers and links each number to
        the page that shows it. Agent mode runs a longer tool loop and reports what it called.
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
              <MessageBubble key={m.id} message={m} onAsk={ask} onRetry={chat.retry} busy={loading} />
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
            className={controlClasses({ size: 'sm', className: 'h-9 min-w-[200px] flex-1' })}
          />
          <Button variant="primary" icon={<Send size={14} />} onClick={() => ask(question)} disabled={loading || !question.trim()}>
            {loading ? 'Asking…' : 'Ask'}
          </Button>
          {messages.length > 0 && (
            <Button onClick={clear} disabled={loading} title="Clear conversation">
              Clear
            </Button>
          )}
        </div>
      </section>
    </div>
  );
}

function MessageBubble({
  message,
  onAsk,
  onRetry,
  busy,
}: {
  message: AskMessage;
  onAsk: (q: string) => void;
  onRetry: (id: number) => void;
  busy: boolean;
}) {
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
      {isUser ? (
        <div className="flex-1 text-right">
          <span className="inline-block max-w-full whitespace-pre-wrap rounded-[10px] bg-tint px-3.5 py-2.5 text-[13.5px] leading-relaxed text-fg">
            {message.text}
          </span>
        </div>
      ) : (
        <AssistantTurn msg={message} onAsk={onAsk} onRetry={onRetry} busy={busy} />
      )}
    </div>
  );
}
