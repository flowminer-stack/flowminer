// Route crawl for the UX audit. See lib.cjs for setup and environment.
//
//   node frontend/e2e-audit/crawl.cjs main     every route as admin, 4 viewports x 2 themes, axe
//   node frontend/e2e-audit/crawl.cjs states   data states: small, zero filter, error, slow, empty
//   node frontend/e2e-audit/crawl.cjs large    every log route on bpic2019, one at a time
//   node frontend/e2e-audit/crawl.cjs mobile   signed-in routes at 390 px with the drawer closed
//   node frontend/e2e-audit/crawl.cjs roles    a sample of routes as viewer and analyst
//
// Optional: CONCURRENCY (default 3), SETTLE_MS (default 45000), ONLY (substring filter on route paths).
// Output: $AUDIT_OUT/shots/<suite>/*.png and $AUDIT_OUT/results-<suite>.json.

const fs = require('fs');
const path = require('path');
const { chromium } = require('playwright');
const L = require('./lib.cjs');

const VIEWPORTS = {
  '1440': { width: 1440, height: 900 },
  '1280': { width: 1280, height: 800 },
  '1024': { width: 1024, height: 768 },
  '390': { width: 390, height: 844 },
};

// Every UI route in docs/audits/2026-12-15/inventory.md, with ids filled in.
// `log` and `project` are the defaults for :eventLogId and :projectId.
function routes(env, ids) {
  const log = ids.log;
  const project = ids.project;
  return [
    { path: '/login', auth: false },
    { path: '/register', auth: false },
    { path: '/activate', auth: false },
    { path: `/dashboards/shared/${env.share_token_sepsis_dashboard}`, auth: false, name: '/dashboards/shared/:shareToken' },
    { path: '/overview' },
    { path: '/inbox' },
    { path: '/projects' },
    { path: `/projects/${project}`, name: '/projects/:projectId', kind: 'project' },
    { path: `/upload/${project}`, name: '/upload/:projectId', kind: 'project' },
    { path: `/process/${log}`, name: '/process/:eventLogId', kind: 'log' },
    { path: `/variants/${log}`, name: '/variants/:eventLogId', kind: 'log' },
    { path: `/bottlenecks/${log}`, name: '/bottlenecks/:eventLogId', kind: 'log' },
    { path: `/drift/${log}`, name: '/drift/:eventLogId', kind: 'log' },
    { path: `/conformance/${ids.alignLog || log}`, name: '/conformance/:eventLogId', kind: 'log' },
    { path: `/root-cause/${log}`, name: '/root-cause/:eventLogId', kind: 'log' },
    { path: '/dashboards' },
    { path: `/dashboards/${ids.dashboard}`, name: '/dashboards/:dashboardId' },
    { path: `/dotted-chart/${log}`, name: '/dotted-chart/:eventLogId', kind: 'log' },
    { path: `/social-network/${log}`, name: '/social-network/:eventLogId', kind: 'log' },
    { path: `/rework/${log}`, name: '/rework/:eventLogId', kind: 'log' },
    { path: `/comparison/${ids.compareLog || log}`, name: '/comparison/:eventLogId', kind: 'log' },
    { path: `/simulate/${log}`, name: '/simulate/:eventLogId', kind: 'log' },
    { path: '/initiatives' },
    { path: `/initiatives/${project}`, name: '/initiatives/:projectId', kind: 'project' },
    { path: `/sustainability/${log}`, name: '/sustainability/:eventLogId', kind: 'log' },
    { path: `/automation-roi/${log}`, name: '/automation-roi/:eventLogId', kind: 'log' },
    { path: `/health/${ids.alignLog || log}`, name: '/health/:eventLogId', kind: 'log' },
    { path: `/cases-at-risk/${log}`, name: '/cases-at-risk/:eventLogId', kind: 'log' },
    { path: `/causal-map/${log}`, name: '/causal-map/:eventLogId', kind: 'log' },
    { path: `/pulse/${log}`, name: '/pulse/:eventLogId', kind: 'log' },
    { path: `/process-city/${log}`, name: '/process-city/:eventLogId', kind: 'log' },
    { path: '/benchmark' },
    { path: `/benchmark/${project}`, name: '/benchmark/:projectId', kind: 'project' },
    { path: `/builder/${project}`, name: '/builder/:projectId', kind: 'project' },
    { path: `/animation/${log}`, name: '/animation/:eventLogId', kind: 'log' },
    { path: `/task-mining/${project}`, name: '/task-mining/:projectId', kind: 'project' },
    { path: `/mission-control/${log}`, name: '/mission-control/:eventLogId', kind: 'log' },
    { path: '/governance' },
    { path: '/capability-map' },
    { path: '/ocpm' },
    { path: `/ocpm/${ids.ocelLog}`, name: '/ocpm/:eventLogId', kind: 'ocel' },
    { path: '/alerts' },
    { path: '/action-rules' },
    { path: '/connectors' },
    { path: '/templates' },
    { path: '/settings' },
    { path: '/admin/users' },
    { path: '/admin/audit' },
    { path: '/admin/usage' },
    { path: `/lineage/${log}`, name: '/lineage/:eventLogId', kind: 'log' },
    { path: '/kpis' },
    { path: `/kpis/${project}`, name: '/kpis/:projectId', kind: 'project' },
    { path: `/journeys/${project}`, name: '/journeys/:projectId', kind: 'project' },
    { path: `/scheduled-reports/${project}`, name: '/scheduled-reports/:projectId', kind: 'project' },
    { path: '/', name: '/' },
    { path: '/this-route-does-not-exist', name: '*' },
  ];
}

// audit-env.json lists the sepsis log but not its project, so look it up.
async function projectOfLog(env, logId) {
  const tok = await L.getToken(env, 'admin');
  const r = await L.api(env, tok, 'GET', `/event-logs/${logId}`);
  return r.json && r.json.project_id;
}

function defaultIds(env) {
  return {
    log: env.logs.sepsis,
    project: env.projects.sepsis,
    dashboard: env.dashboards.process_overview_sepsis_shared,
    compareLog: env.logs.hr1,
    ocelLog: env.logs.ocel_orders,
    // /conformance and /health call GET /mining/conformance with method=auto,
    // which runs a full alignment in the API process for logs under 50k
    // events. On sepsis that takes minutes per request and requests stack up
    // (finding U-001). The sweep uses the 6-case log for these two routes so
    // it does not freeze the stack. Set ALIGN_LOG=sepsis to override.
    alignLog: process.env.ALIGN_LOG ? env.logs[process.env.ALIGN_LOG] : env.logs.running_example,
  };
}

async function visit(browser, job, env) {
  const { route, role, theme, vp, suite, tag = '', setup, maxMs = Number(process.env.SETTLE_MS || 45000) } = job;
  const token = route.auth === false ? null : await L.getToken(env, role, job.creds);
  const ctx = await L.newContext(browser, { token, theme, viewport: VIEWPORTS[vp] });
  const page = await ctx.newPage();
  const rec = L.attachRecorders(page);
  if (setup) await setup(page, ctx);
  const url = env.base_url + route.path + (route.query || '');
  const t0 = Date.now();
  let navError = null;
  try {
    await page.goto(url, { waitUntil: 'domcontentloaded', timeout: 60000 });
  } catch (e) {
    navError = String(e.message).slice(0, 200);
  }
  let shotEarly = null;
  if (job.earlyShotMs) {
    await page.waitForTimeout(job.earlyShotMs);
    shotEarly = path.join(L.outDir(`shots/${suite}`), `${L.slug(route.name || route.path)}${tag}__${vp}__${theme}__early.png`);
    await page.screenshot({ path: shotEarly }).catch(() => {});
  }
  const settle = await L.waitSettled(page, maxMs);
  // Below 1024 px the sidebar starts open as a drawer over the page (U-010).
  // Record that, then close it so the screenshot and checks see the page.
  let drawerOpenOnLoad = null;
  if (VIEWPORTS[vp].width < 1024 && route.auth !== false) {
    const backdrop = page.locator('div.fixed.inset-0.z-40');
    drawerOpenOnLoad = (await backdrop.count()) > 0 && (await backdrop.first().isVisible().catch(() => false));
    if (drawerOpenOnLoad) {
      await backdrop.first().click({ position: { x: VIEWPORTS[vp].width - 10, y: 400 } }).catch(() => {});
      await page.waitForTimeout(500);
    }
  }
  let extra = null;
  if (job.after) extra = await job.after(page).catch((e) => rec.pageErrors.push('after: ' + e.message));
  const loadMs = Date.now() - t0;
  const checks = await L.layoutChecks(page).catch((e) => ({ error: String(e) }));
  const darkApplied = await page.evaluate(() => document.documentElement.classList.contains('dark')).catch(() => null);
  const finalUrl = page.url().replace(env.base_url, '');
  const shot = path.join(L.outDir(`shots/${suite}`), `${L.slug(route.name || route.path)}${tag}__${vp}__${theme}.png`);
  await page.screenshot({ path: shot }).catch(() => {});
  let axe = null;
  if (job.axe) axe = await L.runAxe(page);
  await ctx.close();
  return {
    suite,
    route: route.name || route.path,
    path: route.path,
    tag,
    role,
    theme,
    vp,
    finalUrl,
    navError,
    loadMs,
    settleTimedOut: settle.timedOut,
    darkApplied,
    drawerOpenOnLoad,
    shot,
    shotEarly,
    console: [...new Set(rec.console)].slice(0, 10),
    pageErrors: rec.pageErrors.slice(0, 5),
    failed: rec.failed.slice(0, 10),
    httpErrors: [...new Set(rec.httpErrors)].slice(0, 15),
    slowApi: rec.apiTimes.filter((a) => a.ms > 3000).slice(0, 10),
    checks,
    axe,
    extra: extra || null,
  };
}

async function runPool(jobs, n, fn, sink) {
  const results = [];
  let i = 0;
  let done = 0;
  async function worker() {
    while (i < jobs.length) {
      const job = jobs[i++];
      let r;
      try {
        r = await fn(job);
      } catch (e) {
        r = { route: job.route.name || job.route.path, vp: job.vp, theme: job.theme, tag: job.tag, error: String(e.message).slice(0, 300) };
      }
      results.push(r);
      if (sink) fs.appendFileSync(sink, JSON.stringify(r) + '\n');
      done++;
      if (done % 10 === 0 || done === jobs.length) {
        process.stdout.write(`  ${done}/${jobs.length}\n`);
      }
    }
  }
  await Promise.all(Array.from({ length: n }, worker));
  return results;
}

function zeroFilterQuery(logId) {
  const blob = JSON.stringify({
    eventLogId: logId,
    chips: [
      {
        id: 'audit-zero',
        type: 'activity',
        label: 'Activity: no such activity',
        payload: { activity: 'zz-audit-no-such-activity' },
      },
    ],
    disabled: {},
  });
  return '?filters=' + encodeURIComponent(encodeURIComponent(blob));
}

async function main() {
  const suite = process.argv[2] || 'main';
  const env = L.loadEnv();
  const conc = Number(process.env.CONCURRENCY || 3);
  const only = process.env.ONLY;
  const ids = defaultIds(env);
  if (!ids.project) ids.project = await projectOfLog(env, env.logs.sepsis);
  if (!ids.project) throw new Error('Could not find the sepsis project');
  const all = routes(env, ids).filter((r) => !only || (r.name || r.path).includes(only));
  const jobs = [];

  if (suite === 'main') {
    for (const route of all) {
      for (const vp of Object.keys(VIEWPORTS)) {
        for (const theme of ['light', 'dark']) {
          jobs.push({ suite, route, role: 'admin', theme, vp, axe: vp === '1440' });
        }
      }
    }
  } else if (suite === 'mobile') {
    // Signed-in routes at 390 px with the drawer closed, both themes.
    for (const route of all.filter((r) => r.auth !== false)) {
      for (const theme of ['light', 'dark']) jobs.push({ suite, route, role: 'admin', theme, vp: '390' });
    }
  } else if (suite === 'roles') {
    const sample = [
      '/overview', '/projects', `/projects/:projectId`, '/dashboards', '/dashboards/:dashboardId',
      '/process/:eventLogId', '/connectors', '/alerts', '/action-rules', '/settings', '/admin/users',
      '/scheduled-reports/:projectId', '/upload/:projectId', '/templates', '/kpis/:projectId',
    ];
    const hr = routes(env, { ...ids, log: env.logs.hr1, project: env.projects.hr_team });
    for (const role of ['viewer', 'analyst']) {
      for (const route of hr.filter((r) => sample.includes(r.name || r.path))) {
        jobs.push({
          suite, route, role, theme: 'light', vp: '1440', tag: `__${role}`,
          after: async (page) => {
            // Record the write controls a viewer can see. The backend should refuse them.
            const labels = await page.evaluate(() => {
              const re = /^(new|create|add|upload|delete|remove|edit|save|invite|share|schedule|connect|import|run)\b/i;
              return Array.from(document.querySelectorAll('main button, main a[role=button], main a.btn-primary'))
                .filter((b) => b.offsetParent && !b.disabled)
                .map((b) => (b.innerText || b.getAttribute('aria-label') || '').trim())
                .filter((t) => re.test(t)).slice(0, 20);
            });
            return { writeControls: labels };
          },
        });
      }
    }
  } else if (suite === 'large') {
    // Large log: bpic2019 (1.6M events), one page at a time.
    const large = routes(env, { ...ids, log: env.logs.bpic2019, compareLog: env.logs.bpic2019, alignLog: env.logs.bpic2019 })
      .filter((r) => r.kind === 'log');
    for (const route of large) {
      jobs.push({ suite, route, role: 'admin', theme: 'light', vp: '1440', tag: '__large', maxMs: 90000, large: true, earlyShotMs: 4000 });
    }
  } else if (suite === 'states') {
    const logRoutes = (logId, compare) =>
      routes(env, {
        ...ids,
        log: logId,
        compareLog: compare || logId,
        alignLog: logId === env.logs.sepsis ? ids.alignLog : logId,
      }).filter((r) => r.kind === 'log');
    // Small log: running_example (6 cases).
    for (const route of logRoutes(env.logs.running_example)) {
      for (const theme of ['light', 'dark']) jobs.push({ suite, route, role: 'admin', theme, vp: '1440', tag: '__small' });
    }
    // Filtered to zero: the filter URL param hydrates on the process view.
    // Other pages read the same filter store, so navigate inside the SPA.
    const zeroQ = zeroFilterQuery(env.logs.sepsis);
    jobs.push({ suite, route: { path: `/process/${env.logs.sepsis}`, query: zeroQ, name: '/process/:eventLogId' }, role: 'admin', theme: 'light', vp: '1440', tag: '__zero' });
    for (const target of ['variants', 'bottlenecks', 'rework', 'dotted-chart', 'conformance', 'social-network', 'root-cause', 'cases-at-risk', 'health', 'drift']) {
      jobs.push({
        suite,
        route: { path: `/process/${env.logs.sepsis}`, query: zeroQ, name: `/${target}/:eventLogId` },
        role: 'admin', theme: 'light', vp: '1440', tag: '__zero',
        after: async (page) => {
          await page.evaluate((p) => {
            window.history.pushState({}, '', p);
            window.dispatchEvent(new PopStateEvent('popstate'));
          }, `/${target}/${env.logs.sepsis}`);
          await L.waitSettled(page, 20000);
        },
      });
    }
    // Error: bogus ids (the API returns 404).
    const bogus = '00000000-0000-4000-8000-00000000dead';
    for (const route of routes(env, { ...ids, log: bogus, project: bogus, dashboard: bogus, compareLog: bogus, ocelLog: bogus, alignLog: bogus }).filter((r) => r.kind || r.name === '/dashboards/:dashboardId')) {
      jobs.push({ suite, route, role: 'admin', theme: 'light', vp: '1440', tag: '__bogus' });
    }
    jobs.push({ suite, route: { path: '/dashboards/shared/not-a-real-token', auth: false, name: '/dashboards/shared/:shareToken' }, role: 'admin', theme: 'light', vp: '1440', tag: '__bogus' });
    // Error: the API answers 500 for every analysis call on a real log.
    for (const route of logRoutes(env.logs.sepsis).slice(0, 30)) {
      jobs.push({
        suite, route, role: 'admin', theme: 'light', vp: '1440', tag: '__500',
        setup: async (page) => {
          await page.route('**/api/v1/**', (r) => {
            const u = r.request().url();
            if (/\/(auth|projects|users|me|notifications|teams|settings|event-logs\/[^/]+$)/.test(u) && !/mining|analytics|discover/.test(u)) {
              return r.continue();
            }
            return r.fulfill({ status: 500, contentType: 'application/json', body: '{"detail":"Internal Server Error"}' });
          });
        },
      });
    }
    // Slow network: 600 ms latency and 1 Mbit/s, via the Chrome DevTools protocol.
    for (const name of ['/projects', '/overview', '/dashboards/:dashboardId', '/process/:eventLogId', '/variants/:eventLogId', '/bottlenecks/:eventLogId', '/projects/:projectId', '/conformance/:eventLogId']) {
      const route = routes(env, ids).find((r) => (r.name || r.path) === name);
      jobs.push({
        suite, route, role: 'admin', theme: 'light', vp: '1440', tag: '__slow', earlyShotMs: 2500, maxMs: 60000,
        setup: async (page, ctx) => {
          const cdp = await ctx.newCDPSession(page);
          await cdp.send('Network.enable');
          await cdp.send('Network.emulateNetworkConditions', {
            offline: false, latency: 600, downloadThroughput: 125000, uploadThroughput: 60000,
          });
        },
      });
    }
    // Empty project: created by flows.cjs (EMPTY_PROJECT) or created here.
    let empty = process.env.EMPTY_PROJECT;
    if (!empty) {
      const tok = await L.getToken(env, 'admin');
      const r = await L.api(env, tok, 'POST', '/projects', { name: 'UX audit empty project', description: 'Created by the UX audit crawl' });
      empty = r.json && r.json.id;
      console.log('created empty project', empty);
    }
    for (const route of routes(env, { ...ids, project: empty }).filter((r) => r.kind === 'project')) {
      for (const theme of ['light', 'dark']) jobs.push({ suite, route, role: 'admin', theme, vp: '1440', tag: '__empty' });
    }
  } else {
    throw new Error(`Unknown suite ${suite}`);
  }

  console.log(`${suite}: ${jobs.length} page loads, concurrency ${conc}`);
  const browser = await chromium.launch();
  const fn = async (job) => {
    const r = await visit(browser, job, env);
    return r;
  };
  const large = jobs.filter((j) => j.large);
  const rest = jobs.filter((j) => !j.large);
  const stem = `results-${suite}${only ? '-' + L.slug(only) : ''}`;
  // One JSON line per page load as it finishes, so a long run that dies keeps its results.
  const sink = path.join(L.outDir(), `${stem}.jsonl`);
  fs.writeFileSync(sink, '');
  const results = await runPool(rest, conc, fn, sink);
  if (large.length) results.push(...(await runPool(large, 1, fn, sink)));
  await browser.close();
  const outFile = path.join(L.outDir(), `${stem}.json`);
  fs.writeFileSync(outFile, JSON.stringify(results, null, 1));
  console.log('wrote', outFile);
}

main().catch((e) => {
  console.error(e);
  process.exit(1);
});
