// ─── Scheduled Reports ───────────────────────────────────────────────────────

export type ReportFrequency = 'daily' | 'weekly' | 'monthly';
export type ReportFormat = 'html' | 'csv';

export interface ScheduledReport {
  id: string;
  // null for a report on a cross-project dashboard.
  project_id: string | null;
  // null for a dashboard report (it reads the dashboard's widgets instead).
  event_log_id: string | null;
  name: string;
  frequency: ReportFrequency;
  report_format: ReportFormat;
  email_recipients: string[];
  include_sections: string[];
  is_active: boolean;
  last_sent_at: string | null;
  send_count: number;
  created_at: string;
  // Set when the report renders a dashboard instead of one event log.
  dashboard_id?: string | null;
}

export interface ScheduledReportCreate {
  // null for a report on a cross-project dashboard.
  project_id: string | null;
  // Required for an event-log report. A dashboard report leaves it out.
  event_log_id?: string;
  // When set, the report renders this dashboard's widgets.
  dashboard_id?: string;
  name: string;
  frequency: ReportFrequency;
  report_format: ReportFormat;
  email_recipients: string[];
  include_sections: string[];
}

export interface ScheduledReportUpdate {
  name?: string;
  frequency?: ReportFrequency;
  email_recipients?: string[];
  include_sections?: string[];
  is_active?: boolean;
}
