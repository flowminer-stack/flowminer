// Header breadcrumb labels for route segments. A segment that is not here
// falls back to its slug in sentence case ("scheduled-reports" becomes
// "Scheduled reports"). Add an entry when the slug reads badly, such as
// "ocpm" or an acronym (U-056).
const ROUTE_LABELS: Record<string, string> = {
  ocpm: 'Object-centric logs',
  'automation-roi': 'Automation ROI',
  'cases-at-risk': 'Cases at risk',
  kpis: 'KPIs',
  'action-rules': 'Automations',
  automations: 'Automations',
  landscape: 'Process landscape',
  drift: 'Process changes over time',
  'step-roles': 'Step roles',
  compare: 'Compare logs',
  'causal-map': 'Causal influence map',
  'dotted-chart': 'Case timelines',
  'social-network': 'Handover network',
  'root-cause': 'Root cause',
  'process-city': 'City view',
  'mission-control': 'Priorities',
  'task-mining': 'Task mining',
  'capability-map': 'Process landscape',
  governance: 'Process governance',
  templates: 'Process templates',
  'scheduled-reports': 'Scheduled reports',
  simulate: 'Simulation',
  health: 'Process health',
  pulse: 'Live view',
  builder: 'Log builder',
  journeys: 'Journeys',
  animation: 'Replay',
  lineage: 'What uses this log',
  admin: 'Admin',
  audit: 'Audit log',
};

export function routeSegmentLabel(segment: string): string {
  const known = ROUTE_LABELS[segment];
  if (known) return known;
  const words = segment.replace(/-/g, ' ');
  return words.charAt(0).toUpperCase() + words.slice(1);
}
