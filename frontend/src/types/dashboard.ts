// ─── Dashboard ───────────────────────────────────────────────────────────────

export interface Dashboard {
  id: string;
  // null = cross-project dashboard (widgets may read logs from any
  // project the viewer can access).
  project_id: string | null;
  name: string;
  description: string | null;
  layout: Record<string, unknown>;
  widgets: WidgetConfig[];
  is_shared: boolean;
  share_token: string | null;
  /** When the public link stops working; null when it never does. */
  share_expires_at?: string | null;
  created_by: string;
  created_at: string;
  updated_at: string;
}

/** How long a public dashboard link works. */
export type ShareExpiry = '7d' | '30d' | 'never';

/** A dashboard change: any field, plus the expiry of its public link. */
export type DashboardPatch = Partial<Dashboard> & { share_expiry?: ShareExpiry };

export interface WidgetConfig {
  id: string;
  type: string;
  title: string;
  config: Record<string, unknown>;
  position: { x: number; y: number; w: number; h: number };
}

export interface DashboardCreate {
  project_id: string | null;
  name: string;
  description?: string;
}
