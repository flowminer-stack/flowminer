/**
 * Every route in App.tsx that navigation can reach has a Ctrl K entry, and
 * the catalogue and the palette come from one taxonomy.
 */
import { readFileSync } from 'node:fs';
import { resolve } from 'node:path';
import { describe, expect, it } from 'vitest';
import { ANALYSIS_CATALOGUE, HUB_ANALYSES, LOG_PAGES, OCPM_ANALYSES, catalogueHref, filedHubIds } from '@/components/AnalysisHub/catalogue';
import { ANALYSIS_PALETTE_GROUPS, analysisPath } from '@/components/Layout/paletteRegistry';
import { NAV_SECTIONS } from '@/components/Layout/navConfig';
import { PROJECT_TOOLS } from '@/components/Project/projectTools';
import { buildCommands } from '@/components/Layout/paletteCommands';

const app = readFileSync(resolve(__dirname, '../App.tsx'), 'utf8');

/** Routes that are not reached through navigation, with the reason. */
const NOT_NAVIGATION: Record<string, string> = {
  '/login': 'public',
  '/register': 'public',
  '/forgot-password': 'public, linked from sign-in',
  '/activate': 'email link',
  '/reset-password': 'email link',
  '/verify-email': 'email link',
  '/dashboards/shared/:shareToken': 'public share link',
  '/projects/:projectId/connect/:type': 'a step of the connect flow',
  '/projects/:projectId/connect/:type/:connectorId': 'a step of the connect flow',
  '/projects/:projectId/connect/:type/:connectorId/pick': 'a step of the connect flow',
  '/projects/:projectId/connect/:type/:connectorId/map': 'a step of the connect flow',
  '/projects/:projectId/connect/:type/:connectorId/sync': 'a step of the connect flow',
  '/projects/:projectId/discover/:runId': 'one run, listed on the Find my process page',
  '/projects/:projectId': 'a project opens from Projects or by name in Ctrl K search',
  '/dashboards/:dashboardId': 'a dashboard opens from Dashboards or by name in Ctrl K search',
  '/ocpm/:eventLogId': 'an OCEL log opens from its project or recent logs',
};

/** Old URLs that only redirect. */
function isRedirect(path: string): boolean {
  const line = app.split('\n').find((l) => l.includes(`path="${path}"`)) ?? '';
  return /Moved|Redirect/.test(line);
}

const routes = [...app.matchAll(/<Route\s+path="([^"]+)"/g)].map((m) => m[1]).filter((p) => p !== '*' && p !== '/');

/** Concrete hrefs every palette entry opens, with ids filled in. */
function paletteHrefs(): string[] {
  const out: string[] = [];
  for (const g of ANALYSIS_PALETTE_GROUPS) for (const i of g.items) out.push(analysisPath(i, 'ID').split('?')[0]);
  for (const s of NAV_SECTIONS) for (const i of s.items) out.push(i.path);
  const commands = buildCommands({
    go: () => {},
    goTo: () => {},
    theme: 'light',
    toggleTheme: () => {},
    signOut: () => {},
    projectId: 'ID',
    slaLogs: [],
    pickSlaLog: () => {},
  });
  for (const c of commands) if (c.path) out.push(c.path.split('?')[0]);
  return out;
}

function matchesRoute(route: string, href: string): boolean {
  const re = new RegExp(`^${route.replace(/:[A-Za-z]+/g, '[^/]+')}$`);
  return re.test(href);
}

describe('navigation coverage', () => {
  it('gives every navigable route in App.tsx a Ctrl K entry', () => {
    const hrefs = paletteHrefs();
    const missing = routes.filter(
      (r) => !(r in NOT_NAVIGATION) && !isRedirect(r) && !hrefs.some((h) => matchesRoute(r, h)),
    );
    expect(missing).toEqual([]);
  });

  it('files every hub analysis exactly once in the taxonomy', () => {
    const filed = filedHubIds();
    expect([...filed].sort()).toEqual(HUB_ANALYSES.map((h) => h.id).sort());
    expect(new Set(filed).size).toBe(filed.length);
  });

  it('builds the palette groups from the catalogue groups, in order', () => {
    const catalogueTitles = ANALYSIS_CATALOGUE.map((g) => g.title);
    expect(ANALYSIS_CATALOGUE).toHaveLength(9);
    expect(ANALYSIS_PALETTE_GROUPS.slice(0, 9).map((g) => g.label)).toEqual(catalogueTitles);
    for (const [i, g] of ANALYSIS_CATALOGUE.entries()) {
      expect(ANALYSIS_PALETTE_GROUPS[i].items.map((x) => x.label)).toEqual(g.entries.map((e) => e.name));
    }
  });

  it('lists every log page, object-centric analysis and project tool in the palette', () => {
    const labels = new Set(ANALYSIS_PALETTE_GROUPS.flatMap((g) => g.items.map((i) => i.label)));
    for (const e of [...LOG_PAGES, ...OCPM_ANALYSES]) expect(labels).toContain(e.name);
    for (const t of PROJECT_TOOLS) expect(labels).toContain(t.label);
  });

  it('points catalogue entries at routes that exist', () => {
    for (const e of [...ANALYSIS_CATALOGUE.flatMap((g) => g.entries), ...LOG_PAGES, ...OCPM_ANALYSES]) {
      const href = catalogueHref(e, 'ID').split('?')[0];
      expect(routes.some((r) => matchesRoute(r, href)), `${e.name} -> ${href}`).toBe(true);
    }
  });
});

describe('active context', () => {
  it('resolves the log or project on every route that takes one', async () => {
    const { LOG_ID_PARAM_ROUTES, PROJECT_ID_PARAM_ROUTES } = await import('@/utils/activeLog');
    const seg = (r: string) => r.split('/').filter(Boolean)[0];
    const logRoutes = routes.filter((r) => r.endsWith('/:eventLogId') && !isRedirect(r)).map(seg);
    const projectRoutes = routes.filter((r) => /^\/[a-z-]+\/:projectId$/.test(r) && !isRedirect(r)).map(seg);
    expect(logRoutes.filter((s) => !LOG_ID_PARAM_ROUTES.has(s))).toEqual([]);
    expect(projectRoutes.filter((s) => !PROJECT_ID_PARAM_ROUTES.has(s))).toEqual([]);
  });
});
