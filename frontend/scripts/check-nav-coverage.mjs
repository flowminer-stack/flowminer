#!/usr/bin/env node
/**
 * Navigation coverage check. Fails when a route in App.tsx can't be reached
 * from the command palette or the sidebar, so a new page can't ship without
 * a way to find it.
 *
 * A route counts as reachable when its first path segment appears in
 *   - components/Layout/navConfig.ts (sidebar and "Go to" in the palette),
 *   - components/AnalysisHub/catalogue.ts (the analysis taxonomy the palette
 *     and the catalogue both read),
 *   - components/Project/projectTools.ts (project tools), or
 *   - components/Layout/paletteCommands.ts (settings pages and actions).
 * Routes that are reached another way (login, a shared link, a deep link from
 * a list) or only redirect are in EXEMPT with the reason.
 * src/test/navCoverage.test.ts runs the same check against the real modules.
 */
import { readFileSync } from 'node:fs';
import { resolve } from 'node:path';

const SRC = resolve(new URL('..', import.meta.url).pathname, 'src');
const read = (p) => readFileSync(resolve(SRC, p), 'utf8');

const app = read('App.tsx');
const nav = read('components/Layout/navConfig.ts');
const catalogue = read('components/AnalysisHub/catalogue.ts');
const tools = read('components/Project/projectTools.ts');
const commands = read('components/Layout/paletteCommands.ts');

const EXEMPT = {
  login: 'public page',
  register: 'public page',
  activate: 'opened from an email link',
  'forgot-password': 'public page, linked from the login page',
  'reset-password': 'opened from an email link',
  'verify-email': 'opened from an email link',
  projects: 'the Projects page is in the sidebar; a project opens from its list',
  overview: 'in the sidebar',
  upload: 'Ctrl K "Add a log" and the project page "Add a log" menu',
  // Old URLs that only redirect.
  'process-city': 'redirects to the City view of the process map',
  'compare-logs': 'redirects to Compare logs, two logs mode',
  benchmark: 'redirects to /compare',
  'action-rules': 'redirects to /automations',
  'capability-map': 'redirects to /landscape',
  connectors: 'redirects to the Settings Connectors tab',
  admin: 'redirects to the Settings admin tabs',
};

const routes = new Set();
for (const m of app.matchAll(/<Route\s+path="\/([a-z0-9-]+)/g)) routes.add(m[1]);

const reachable = new Set();
for (const m of nav.matchAll(/path:\s*'\/([a-z0-9-]+)/g)) reachable.add(m[1]);
for (const m of catalogue.matchAll(/\bpage\(\s*'([a-z0-9-]+)'/g)) reachable.add(m[1]);
for (const m of catalogue.matchAll(/kind: '(?:link|page)', path: '([a-z0-9-]+)'/g)) reachable.add(m[1]);
if (/kind: 'ocel'/.test(catalogue)) reachable.add('ocpm');
for (const m of tools.matchAll(/segment:\s*'([a-z0-9-]+)'/g)) reachable.add(m[1]);
for (const m of commands.matchAll(/path:\s*[`']\/([a-z0-9-]+)/g)) reachable.add(m[1]);

const missing = [...routes].filter((r) => !reachable.has(r) && !(r in EXEMPT)).sort();

if (missing.length === 0) {
  console.log(`Navigation coverage clean: ${routes.size} routes, all reachable.`);
  process.exit(0);
}
console.error('These routes in App.tsx are not in navConfig.ts, the analysis catalogue, the project tools or the palette commands:');
for (const r of missing) console.error(`  /${r}`);
console.error('Add each one to a sidebar section, ANALYSIS_CATALOGUE, LOG_PAGES, PROJECT_TOOLS or buildCommands, or list it in EXEMPT with a reason.');
process.exit(1);
