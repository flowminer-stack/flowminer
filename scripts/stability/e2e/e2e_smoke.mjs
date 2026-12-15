// End-to-end smoke test: the client path through the real UI.
//
// Registers a user, creates a project, uploads running-example.csv through
// the project's Upload button, maps the columns, starts mining, opens the
// process map, and creates and opens a dashboard from the "Process overview"
// template. Fails on any step that doesn't happen, on any 5xx from /api, and
// on any error-boundary screen.
//
//   cd scripts/stability/e2e && npm ci && npx playwright install chromium
//   BASE_URL=http://localhost:3000 node e2e_smoke.mjs
//
// Env:
//   BASE_URL   stack to test (default http://localhost:3000)
//   CSV        log to upload (default docs/examples/running-example.csv)
//   OUT_DIR    where screenshots go (default $TMPDIR/flowminer-e2e)
//   EMAIL      user to register (default a fresh e2e-<time>@example.com)

import { chromium } from 'playwright';
import { mkdirSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { dirname, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';

const here = dirname(fileURLToPath(import.meta.url));
const BASE = (process.env.BASE_URL || 'http://localhost:3000').replace(/\/$/, '');
const CSV = process.env.CSV || resolve(here, '../../../docs/examples/running-example.csv');
const OUT = process.env.OUT_DIR || resolve(tmpdir(), 'flowminer-e2e');
const EMAIL = process.env.EMAIL || `e2e-${Date.now()}@example.com`;
const PASSWORD = `E2e-${Math.random().toString(36).slice(2)}-pass`;
const STEP_TIMEOUT = 60_000;

mkdirSync(OUT, { recursive: true });

const serverErrors = [];
const pageErrors = [];
let stepNo = 0;

async function step(page, name, fn) {
  stepNo += 1;
  const t0 = Date.now();
  try {
    await fn();
  } catch (err) {
    await page.screenshot({ path: `${OUT}/fail-${stepNo}.png` }).catch(() => {});
    console.error(`FAIL step ${stepNo} (${name}) after ${Date.now() - t0} ms: ${err.message.split('\n')[0]}`);
    throw err;
  }
  await page.screenshot({ path: `${OUT}/${String(stepNo).padStart(2, '0')}-${name.replace(/\W+/g, '-')}.png` });
  console.log(`ok   step ${stepNo} ${name} (${Date.now() - t0} ms)`);
}

async function noErrorBoundary(page) {
  const crashed = page.getByText(/something went wrong|unexpected application error/i);
  if (await crashed.count()) throw new Error('error boundary is showing');
}

const browser = await chromium.launch();
const context = await browser.newContext({ viewport: { width: 1440, height: 900 } });
const page = await context.newPage();
page.setDefaultTimeout(STEP_TIMEOUT);
page.on('response', (r) => {
  if (r.url().includes('/api/') && r.status() >= 500) serverErrors.push(`${r.status()} ${r.request().method()} ${r.url()}`);
});
page.on('pageerror', (e) => pageErrors.push(String(e)));

let projectId;
let logId;
let exitCode = 0;
try {
  await step(page, 'register', async () => {
    await page.goto(`${BASE}/register?tours=off`);
    await page.fill('#fullName', 'E2E Smoke');
    await page.fill('#email', EMAIL);
    await page.fill('#password', PASSWORD);
    await page.fill('#confirmPassword', PASSWORD);
    await page.getByRole('button', { name: 'Create account' }).click();
    await page.waitForURL(/\/(projects|overview)/);
  });

  await step(page, 'create-project', async () => {
    await page.goto(`${BASE}/projects?tours=off`);
    await page.getByRole('button', { name: 'New Project', exact: true }).click();
    const dialog = page.getByRole('dialog');
    await dialog.getByPlaceholder('e.g., Order-to-Cash Process').fill('E2E smoke project');
    await dialog.getByRole('button', { name: 'Create Project' }).click();
    await page.waitForURL(/\/projects\/[0-9a-f-]{36}/);
    projectId = page.url().match(/projects\/([0-9a-f-]{36})/)[1];
  });

  await step(page, 'upload', async () => {
    await page.getByRole('button', { name: 'Upload Log' }).click();
    await page.waitForURL(/\/upload\//);
    await page.locator('input[type=file]').first().setInputFiles(CSV);
    await page.getByRole('button', { name: 'Upload File' }).click();
    await page.getByRole('heading', { name: 'Map Your Event Log Columns' }).waitFor();
  });

  await step(page, 'map-columns', async () => {
    // The three required selects, in page order: case id, activity, timestamp.
    // Set them explicitly so the test doesn't depend on auto-detection.
    const selects = page.locator('main select');
    await selects.nth(0).selectOption('case:concept:name');
    await selects.nth(1).selectOption('Activity');
    await selects.nth(2).selectOption('time:timestamp');
  });

  await step(page, 'start-mining', async () => {
    await page.getByRole('button', { name: 'Start Mining' }).click();
    await page.waitForURL(/\/(mission-control|process)\/[0-9a-f-]{36}/);
    logId = page.url().match(/\/([0-9a-f-]{36})/)[1];
    await noErrorBoundary(page);
  });

  await step(page, 'process-map', async () => {
    await page.goto(`${BASE}/process/${logId}?tours=off`);
    await page.getByRole('heading', { name: 'Process Summary' }).waitFor();
    await page.locator('canvas').first().waitFor();
    await noErrorBoundary(page);
  });

  await step(page, 'dashboard-from-template', async () => {
    // Stats are computed by the worker. Reload until the log shows its 6 cases.
    const deadline = Date.now() + STEP_TIMEOUT;
    let radio;
    for (;;) {
      await page.goto(`${BASE}/dashboards?tours=off`);
      await page.getByRole('button', { name: /^Process overview/ }).click();
      // The dialog loads the ready logs once, when it opens. Until the worker
      // has marked the upload ready it says the project has no logs.
      const dialog = page.getByRole('dialog');
      await dialog.getByRole('radio').or(dialog.getByText(/has no event logs yet/).first()).first().waitFor();
      radio = dialog.getByRole('radio', { name: /6 cases/ });
      if (await radio.count()) break;
      if (Date.now() > deadline) throw new Error('log never showed 6 cases in the template dialog');
      await page.waitForTimeout(2000);
    }
    await radio.first().check();
    await page.getByRole('dialog').getByRole('button', { name: 'Create dashboard' }).click();
    await page.waitForURL(/\/dashboards\/[0-9a-f-]{36}/);
  });

  await step(page, 'dashboard-renders', async () => {
    // Wait for the widget data calls to settle, then look for real content.
    await page.waitForLoadState('networkidle');
    await noErrorBoundary(page);
    const text = await page.locator('main').innerText();
    if (!/register request|decide|check ticket/i.test(text)) {
      throw new Error('dashboard shows none of the running example activities');
    }
  });
} catch {
  exitCode = 1;
} finally {
  await browser.close();
}

if (serverErrors.length) {
  console.error('5xx responses from the API:\n  ' + serverErrors.join('\n  '));
  exitCode = 1;
}
if (pageErrors.length) {
  console.error('uncaught page errors:\n  ' + pageErrors.slice(0, 10).join('\n  '));
  exitCode = 1;
}
console.log(JSON.stringify({ email: EMAIL, projectId, logId, ok: exitCode === 0 }));
process.exit(exitCode);
