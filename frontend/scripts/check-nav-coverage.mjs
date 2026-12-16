#!/usr/bin/env node
/**
 * Navigation coverage check. Fails when a route in App.tsx can't be reached
 * from the command palette or the sidebar, so a new page can't ship without
 * a way to find it.
 *
 * A route counts as reachable when its first path segment appears in
 *   - components/Layout/navConfig.ts (sidebar and "Go to" in the palette), or
 *   - components/ProcessMap/AnalysisPalette.tsx (the palette's analyses).
 * Routes that are reached another way (login, a shared link, a deep link from
 * a list) are in EXEMPT with the reason.
 */
import { readFileSync } from 'node:fs';
import { resolve } from 'node:path';

const SRC = resolve(new URL('..', import.meta.url).pathname, 'src');
const read = (p) => readFileSync(resolve(SRC, p), 'utf8');

const app = read('App.tsx');
const nav = read('components/Layout/navConfig.ts');
const palette = read('components/ProcessMap/AnalysisPalette.tsx');

const EXEMPT = {
  login: 'public page',
  register: 'public page',
  activate: 'opened from an email link',
  'forgot-password': 'public page, linked from the login page',
  'reset-password': 'opened from an email link',
  'verify-email': 'opened from an email link',
  projects: 'the Projects page is in the sidebar; a project opens from its list',
  overview: 'in the sidebar',
};

const routes = new Set();
for (const m of app.matchAll(/<Route\s+path="\/([a-z0-9-]+)/g)) routes.add(m[1]);

const reachable = new Set();
for (const m of nav.matchAll(/path:\s*'\/([a-z0-9-]+)/g)) reachable.add(m[1]);
for (const m of palette.matchAll(/\b(?:page|projectTool)\(\s*'([a-z0-9-]+)'/g)) reachable.add(m[1]);

const missing = [...routes].filter((r) => !reachable.has(r) && !(r in EXEMPT)).sort();

if (missing.length === 0) {
  console.log(`Navigation coverage clean: ${routes.size} routes, all reachable.`);
  process.exit(0);
}
console.error('These routes in App.tsx are not in navConfig.ts or the analysis palette:');
for (const r of missing) console.error(`  /${r}`);
console.error('Add each one to a sidebar section or to ANALYSIS_PALETTE_GROUPS, or list it in EXEMPT with a reason.');
process.exit(1);
