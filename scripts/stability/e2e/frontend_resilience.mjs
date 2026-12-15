// Frontend failure behaviour: what a signed-in user sees when things break.
//
// Scenarios (each prints what is on screen and saves a screenshot):
//   chunk    A new release replaced the JS chunks while the tab was open:
//            page chunks that weren't loaded yet now 404. Navigate, then
//            press "Try Again".
//   sticky   A page crashes (an API answer the page can't render). Then
//            navigate elsewhere with the sidebar: does the error stay?
//   apidown  Every /api call fails with 502 (backend down behind nginx).
//            Load the dashboard and the projects page, then let the API come
//            back and see whether the page recovers without a reload.
//   offline  The browser goes offline for 15 s on an open dashboard.
//   jwt      The session token expires while a dashboard is open (needs
//            SHORT_TOKEN, a token for the same user that expires within
//            ~15 s). Refresh, then sign in again: where does the user land?
//   ws       The dashboard's collaboration WebSocket drops (needs
//            RESTART_CMD, a shell command that restarts the backend). Does
//            the page open a new socket afterwards?
//
//   BASE_URL=http://localhost:3100 EMAIL=... PASSWORD=... DASHBOARD_ID=... \
//   LOG_ID=... OUT_DIR=/tmp/fe node frontend_resilience.mjs chunk sticky apidown offline

import { chromium } from 'playwright';
import { mkdirSync } from 'node:fs';
import { execSync } from 'node:child_process';

const BASE = (process.env.BASE_URL || 'http://localhost:3000').replace(/\/$/, '');
const { EMAIL, PASSWORD, DASHBOARD_ID, LOG_ID } = process.env;
const OUT = process.env.OUT_DIR || '/tmp/flowminer-fe';
mkdirSync(OUT, { recursive: true });
const wanted = process.argv.slice(2);

const browser = await chromium.launch();

async function signedIn() {
  const context = await browser.newContext({ viewport: { width: 1440, height: 900 } });
  const page = await context.newPage();
  await page.goto(`${BASE}/login?tours=off`);
  await page.fill('#email', EMAIL);
  await page.fill('#password', PASSWORD);
  await page.click('button[type=submit]');
  await page.waitForURL((u) => !u.pathname.startsWith('/login'));
  return { context, page };
}

async function report(page, label) {
  await page.waitForTimeout(1500);
  await page.screenshot({ path: `${OUT}/${label}.png` });
  const text = (await page.locator('body').innerText()).replace(/\s+/g, ' ').slice(0, 400);
  console.log(`[${label}] url=${new URL(page.url()).pathname} text="${text}"`);
}

if (wanted.includes('chunk')) {
  const { context, page } = await signedIn();
  await page.goto(`${BASE}/projects?tours=off`);
  await page.waitForLoadState('networkidle');
  // Simulate a deploy: every JS chunk not loaded yet is gone.
  await context.route('**/assets/*.js', (route) => route.fulfill({ status: 404, body: 'Not Found' }));
  await page.getByRole('link', { name: 'Alerts' }).click();
  await report(page, 'chunk-after-navigate');
  const retry = page.getByRole('button', { name: /try again/i });
  if (await retry.count()) {
    await context.unroute('**/assets/*.js');
    await retry.click();
    await report(page, 'chunk-after-try-again-with-chunks-back');
  }
  await context.close();
}

if (wanted.includes('sticky')) {
  const { context, page } = await signedIn();
  // Make one page crash: the variants endpoint returns a shape it can't render.
  await context.route('**/api/v1/mining/variants/**', (route) =>
    route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify({ variants: 'oops', total: null }) }),
  );
  await page.goto(`${BASE}/variants/${LOG_ID}?tours=off`);
  await report(page, 'sticky-crashed-page');
  await page.getByRole('link', { name: 'Projects' }).first().click();
  await report(page, 'sticky-after-sidebar-nav');
  await context.close();
}

if (wanted.includes('apidown')) {
  const { context, page } = await signedIn();
  let down = true;
  await context.route('**/api/v1/**', (route) =>
    down ? route.fulfill({ status: 502, contentType: 'text/html', body: '<html><body>502 Bad Gateway</body></html>' }) : route.continue(),
  );
  await page.goto(`${BASE}/dashboards/${DASHBOARD_ID}?tours=off`);
  await report(page, 'apidown-dashboard');
  await page.goto(`${BASE}/projects?tours=off`);
  await report(page, 'apidown-projects');
  down = false;
  await page.waitForTimeout(65_000); // one auto-refresh tick, if any
  await report(page, 'apidown-projects-65s-after-recovery');
  await page.goto(`${BASE}/dashboards/${DASHBOARD_ID}?tours=off`);
  await report(page, 'apidown-dashboard-after-recovery');
  await context.close();
}

if (wanted.includes('offline')) {
  const { context, page } = await signedIn();
  await page.goto(`${BASE}/dashboards/${DASHBOARD_ID}?tours=off`);
  await page.waitForLoadState('networkidle');
  await context.setOffline(true);
  await page.getByRole('button', { name: 'Refresh every widget' }).click().catch(() => {});
  await report(page, 'offline-refresh');
  await context.setOffline(false);
  await page.getByRole('button', { name: 'Refresh every widget' }).click().catch(() => {});
  await report(page, 'offline-back-online-refresh');
  await context.close();
}

if (wanted.includes('jwt')) {
  const { context, page } = await signedIn();
  await page.goto(`${BASE}/dashboards/${DASHBOARD_ID}?tours=off`);
  await page.waitForLoadState('networkidle');
  // The token lives in two places: the axios key and the persisted auth store.
  await page.evaluate((t) => {
    localStorage.setItem('flowminer_token', t);
    localStorage.setItem('flowminer-auth', JSON.stringify({ state: { token: t, demoMode: false }, version: 0 }));
  }, process.env.SHORT_TOKEN);
  await page.reload();
  await page.waitForLoadState('networkidle');
  await report(page, 'jwt-before-expiry');
  await page.waitForTimeout(16_000);
  await page.getByRole('button', { name: 'Refresh every widget' }).click().catch(() => {});
  await report(page, 'jwt-after-expiry-refresh');
  if (new URL(page.url()).pathname.startsWith('/login')) {
    await page.fill('#email', EMAIL);
    await page.fill('#password', PASSWORD);
    await page.click('button[type=submit]');
    await page.waitForURL((u) => !u.pathname.startsWith('/login'));
    await report(page, 'jwt-after-sign-in-again');
  }
  await context.close();
}

if (wanted.includes('ws')) {
  const { context, page } = await signedIn();
  const events = [];
  const t0 = Date.now();
  page.on('websocket', (ws) => {
    events.push(`${((Date.now() - t0) / 1000).toFixed(1)}s open ${new URL(ws.url()).pathname}`);
    ws.on('close', () => events.push(`${((Date.now() - t0) / 1000).toFixed(1)}s close`));
  });
  await page.goto(`${BASE}/dashboards/${DASHBOARD_ID}?tours=off`);
  await page.waitForLoadState('networkidle');
  await page.waitForTimeout(2000);
  events.push(`${((Date.now() - t0) / 1000).toFixed(1)}s restarting backend`);
  execSync(process.env.RESTART_CMD, { stdio: 'ignore' });
  events.push(`${((Date.now() - t0) / 1000).toFixed(1)}s backend restarted`);
  await page.waitForTimeout(90_000);
  await report(page, 'ws-90s-after-backend-restart');
  console.log('[ws] socket events: ' + events.join(' | '));
  await context.close();
}

await browser.close();
