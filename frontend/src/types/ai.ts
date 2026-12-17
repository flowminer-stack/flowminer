// ─── AI (LLM chat, agent, text-to-bpmn, narrate) ─────────────────────────────

// Render specs come from the chat tools (backend/app/services/ai/chat_render.py),
// built from the numbers the tool computed, never from text the model wrote.

export type ChatValueUnit = 'seconds' | 'percent' | 'count';

export interface ChatRenderChart {
  type: 'chart';
  kind: 'bar' | 'line';
  title: string;
  x_key: string;
  y_key: string;
  unit: ChatValueUnit;
  y_label: string;
  orientation: 'horizontal' | 'vertical';
  data: Array<Record<string, string | number | null>>;
  /** Category value to an app path, so a bar opens its evidence. */
  links: Record<string, string>;
}

export interface ChatRenderTable {
  type: 'table';
  title: string;
  columns: Array<{ key: string; label: string; unit: ChatValueUnit | null }>;
  rows: Array<Record<string, string | number | null>>;
  link_key: string | null;
  links: Record<string, string>;
}

export interface ChatRenderKpis {
  type: 'kpis';
  title: string;
  items: Array<{ label: string; value: string; hint: string | null }>;
}

export interface ChatRenderPath {
  type: 'path';
  title: string;
  steps: Array<{ activity: string; wait: string | null; at: string | null }>;
  more: number;
}

export interface ChatToolRenderFilterProposal {
  type: 'filter_proposal';
  title: string;
  chips: Array<{
    type: string;
    label: string;
    payload: Record<string, unknown>;
  }>;
}

export type ChatToolRender =
  | ChatRenderChart
  | ChatRenderTable
  | ChatRenderKpis
  | ChatRenderPath
  | ChatToolRenderFilterProposal;

/** An evidence link under an answer: an app path built by the server. */
export interface ChatSource {
  label: string;
  href: string;
}

export interface ChatToolResult {
  data?: unknown;
  render?: ChatToolRender | null;
  summary?: string;
  error?: string;
  sources?: ChatSource[];
  case_links?: Record<string, string>;
}

export interface ChatToolStartEvent {
  id: string;
  name: string;
  /** What the tool does, in plain words ("Checking waiting times"). */
  label?: string;
  args: Record<string, unknown>;
}

export interface ChatToolResultEvent {
  id: string;
  name: string;
  result: ChatToolResult;
}

/** One earlier turn, sent with a question so follow-ups have context. */
export interface ChatHistoryTurn {
  role: 'user' | 'assistant';
  content: string;
}

/** Why the AI gave no answer: no provider configured, or the provider
 *  failed. `message` is a sentence to show as is. */
export interface LlmUnavailable {
  reason: 'not_configured' | 'provider_error';
  message: string;
}

export interface ChatStreamHandlers {
  onChunk: (text: string) => void;
  onToolStart?: (event: ChatToolStartEvent) => void;
  onToolResult?: (event: ChatToolResultEvent) => void;
  onWarning?: (message: string) => void;
  /** The AI could not answer; the stream ends after this. */
  onUnavailable?: (info: LlmUnavailable) => void;
  /** Evidence links for the whole answer and {case id: path}. */
  onSources?: (sources: ChatSource[], caseLinks: Record<string, string>) => void;
  /** Suggested next questions. */
  onFollowUps?: (questions: string[]) => void;
  /** What the server is doing now, in plain words ("Checking waiting times"). */
  onStatus?: (label: string) => void;
  /** Any line arrived; the panel's stall timer restarts. */
  onAnyEvent?: () => void;
}

export interface ChatStreamMessage {
  type?: string;
  text?: string;
  message?: string;
  reason?: LlmUnavailable['reason'];
  id?: string;
  name?: string;
  label?: string;
  args?: Record<string, unknown>;
  result?: ChatToolResult;
  items?: unknown[];
  case_links?: Record<string, string>;
}

// Response shape for /ai/explain-variant — structured delta stats
// computed by the backend plus the LLM's plain-English paragraph.
export interface VariantExplanation {
  explanation: string;
  llm_configured: boolean;
  stats: {
    variant_case_count: number;
    other_case_count: number;
    variant_avg_duration_seconds: number;
    other_avg_duration_seconds: number;
    duration_ratio: number | null;
    activities: string[];
    longest_step: { activity: string; avg_seconds: number } | null;
    top_resources_in_variant: Array<{ name: string; share: number }>;
    top_resources_in_other: Array<{ name: string; share: number }>;
    root_cause_factor: {
      attribute: string;
      value: string;
      avg_duration_affected: number;
      avg_duration_normal: number;
      overlap_pct: number;
    } | null;
    happy_path: {
      activities: string[];
      case_count: number;
      avg_duration: number;
    } | null;
  };
}
