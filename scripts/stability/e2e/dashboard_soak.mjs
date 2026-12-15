// Leave a dashboard open with auto-refresh on and record the page's memory.
//
// Logs in, opens the dashboard, sets auto-refresh to every minute, then
// every SAMPLE_S seconds forces a garbage collection and records the JS heap,
// DOM node count and event listener count, plus how many widget-data
// requests went out since the last sample. Prints one JSON line per sample
// and a summary at the end.
//
//   BASE_URL=http://localhost:3100 EMAIL=... PASSWORD=... DASHBOARD_ID=... \
//   MINUTES=20 node dashboard_soak.mjs > soak.jsonl

import { chromium } from 'playwright';

const BASE = (process.env.BASE_URL || 'http://localhost:3000').replace(/\/$/, '');
const MINUTES = Number(process.env.MINUTES || 20);
const SAMPLE_S = Number(process.env.SAMPLE_S || 60);
const { EMAIL, PASSWORD, DASHBOARD_ID } = process.env;

const browser = await chromium.launch();
const context = await browser.newContext({ viewport: { width: 1440, height: 900 } });
const page = await context.newPage();
let widgetCalls = 0;
let failed = 0;
page.on('request', (r) => { if (r.url().includes('/dashboard-data/widget')) widgetCalls += 1; });
page.on('requestfailed', () => { failed += 1; });

await page.goto(`${BASE}/login?tours=off`);
await page.fill('#email', EMAIL);
await page.fill('#password', PASSWORD);
await page.click('button[type=submit]');
await page.waitForURL((u) => !u.pathname.startsWith('/login'));
await page.goto(`${BASE}/dashboards/${DASHBOARD_ID}?tours=off`);
await page.waitForLoadState('networkidle');
await page.locator('select[title="Auto-refresh"]').selectOption('60');

const cdp = await context.newCDPSession(page);
await cdp.send('Performance.enable');

async function sample(t) {
  await cdp.send('HeapProfiler.collectGarbage');
  const { metrics } = await cdp.send('Performance.getMetrics');
  const m = Object.fromEntries(metrics.map((x) => [x.name, x.value]));
  const row = {
    t_min: Math.round(t / 6) / 10,
    heap_mb: Math.round((m.JSHeapUsedSize / 1048576) * 10) / 10,
    nodes: m.Nodes,
    listeners: m.JSEventListeners,
    documents: m.Documents,
    widget_calls: widgetCalls,
    failed_requests: failed,
  };
  console.log(JSON.stringify(row));
  return row;
}

const start = Date.now();
const rows = [await sample(0)];
while (Date.now() - start < MINUTES * 60_000) {
  await page.waitForTimeout(SAMPLE_S * 1000);
  rows.push(await sample((Date.now() - start) / 1000));
}
await browser.close();

const first = rows[1] || rows[0];
const last = rows[rows.length - 1];
console.log(JSON.stringify({
  summary: true,
  minutes: MINUTES,
  heap_mb_first_minute: first.heap_mb,
  heap_mb_end: last.heap_mb,
  heap_growth_mb: Math.round((last.heap_mb - first.heap_mb) * 10) / 10,
  nodes_first_minute: first.nodes,
  nodes_end: last.nodes,
  listeners_first_minute: first.listeners,
  listeners_end: last.listeners,
  widget_calls: last.widget_calls,
  failed_requests: last.failed_requests,
}));
