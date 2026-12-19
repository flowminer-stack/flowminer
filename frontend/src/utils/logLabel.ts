// Pickers list logs by name, and two uploads of the same file share one.
// A name that appears more than once gets its case count and upload date,
// and the project when the picker spans projects (P2-2).

export interface LabelledLog {
  id: string;
  name: string;
  total_cases?: number | null;
  created_at?: string | null;
  project_name?: string | null;
}

function shortDate(iso: string | null | undefined): string | null {
  if (!iso) return null;
  const d = new Date(iso.includes('T') ? iso : iso.replace(' ', 'T'));
  if (Number.isNaN(d.getTime())) return null;
  return d.toLocaleDateString('en-US', { month: 'short', day: 'numeric', year: 'numeric' });
}

export function logOptionLabel(log: LabelledLog, all: LabelledLog[], opts: { withProject?: boolean } = {}): string {
  const parts = [log.name];
  if (opts.withProject && log.project_name) parts.push(log.project_name);
  const twins = all.filter((l) => l.name === log.name).length > 1;
  if (twins) {
    if (log.total_cases != null) parts.push(`${log.total_cases.toLocaleString('en-US')} ${log.total_cases === 1 ? 'case' : 'cases'}`);
    const date = shortDate(log.created_at);
    if (date) parts.push(`uploaded ${date}`);
  }
  return parts.join(' · ');
}
