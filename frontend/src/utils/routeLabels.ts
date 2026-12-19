// Header breadcrumb labels for route segments. A segment that is not here
// falls back to its slug in sentence case ("scheduled-reports" becomes
// "Scheduled reports"). Add an entry when the slug reads badly, such as
// "ocpm" or an acronym (U-056).
const ROUTE_LABELS: Record<string, string> = {
  ocpm: 'Object-centric mining',
  'automation-roi': 'Automation ROI',
  'cases-at-risk': 'Cases at risk',
  kpis: 'KPIs',
  'action-rules': 'Automations',
  'causal-map': 'Causal influence map',
  'dotted-chart': 'Case timelines',
  'social-network': 'Resource handover network',
  'root-cause': 'Root cause',
  'process-city': 'Process city',
  'mission-control': 'Mission control',
  'task-mining': 'Task mining',
  'capability-map': 'Process landscape',
  governance: 'Process governance',
  templates: 'Process templates',
  'scheduled-reports': 'Scheduled reports',
  simulate: 'Simulation',
  health: 'Process health',
  pulse: 'Live process pulse',
  builder: 'Event log builder',
  journeys: 'Journey maps',
  animation: 'Replay',
  lineage: 'Lineage and impact',
  admin: 'Admin',
  audit: 'Audit log',
};

export function routeSegmentLabel(segment: string): string {
  const known = ROUTE_LABELS[segment];
  if (known) return known;
  const words = segment.replace(/-/g, ' ');
  return words.charAt(0).toUpperCase() + words.slice(1);
}
