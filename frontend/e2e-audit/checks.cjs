// Browser checks for the UX audit findings (docs/audits/2026-12-15/ux-findings.md).
//
//   NODE_PATH=... AUDIT_ENV=... node frontend/e2e-audit/checks.cjs [id-substring]
//
// Each check carries a finding id. `xfail: true` means the check documents a
// confirmed bug and is expected to fail; it works like
// pytest.mark.xfail(strict=True). The run exits non-zero when a plain check
// fails or an xfail check passes. Whoever fixes a finding removes its xfail flag.
//
// The checks need audit-env.json with logs.sepsis, logs.running_example,
// dashboards.process_overview_sepsis_shared and share_token_sepsis_dashboard.
// They create nothing that persists, except a connector if U-002 is fixed
// (deleted again at the end of that check).

const { chromium } = require('playwright');
const L = require('./lib.cjs');

function filterQuery(logId, activity) {
  const blob = JSON.stringify({
    eventLogId: logId,
    chips: [{ id: 'audit', type: 'activity', label: `Activity: ${activity}`, payload: { activity } }],
    disabled: {},
  });
  return '?filters=' + encodeURIComponent(encodeURIComponent(blob));
}

// The modal body that scrolls, and its scrollTop right after opening.
async function modalScrollTop(page) {
  return page.evaluate(() => {
    const d = document.querySelector('[role=dialog]');
    if (!d) return null;
    const s = [d, ...d.querySelectorAll('*')].find(
      (e) => e.scrollHeight > e.clientHeight + 5 && ['auto', 'scroll'].includes(getComputedStyle(e).overflowY),
    );
    return s ? s.scrollTop : 0;
  });
}

const CHECKS = [
  {
    id: 'U-002',
    xfail: true,
    name: 'Creating a connector from /connectors succeeds',
    async run({ page, env, token }) {
      await page.goto(`${env.base_url}/connectors`);
      await L.waitSettled(page, 20000);
      await page.click('main button:has-text("New Connector")');
      const dlg = page.locator('[role=dialog]').last();
      await dlg.locator('text=Jira').first().click();
      await dlg.locator('button:has-text("Next")').click();
      await dlg.locator('input[placeholder="https://company.atlassian.net"]').fill('https://example.atlassian.net');
      await dlg.locator('input[placeholder="you@company.com"]').fill('audit@example.com');
      await dlg.locator('input[placeholder="Atlassian API token"]').fill('not-a-real-token');
      await dlg.locator('input[placeholder="PROJ"]').fill('AUD');
      await dlg.locator('button:has-text("Next")').click();
      const resp = page.waitForResponse((r) => r.url().endsWith('/api/v1/connectors') && r.request().method() === 'POST');
      await dlg.locator('button:has-text("Create Connector")').click();
      const r = await resp;
      if (r.status() < 300) {
        const body = await r.json();
        await L.api(env, token, 'DELETE', `/connectors/${body.id}`);
      }
      if (r.status() >= 300) throw new Error(`POST /connectors returned ${r.status()}: ${(await r.text()).slice(0, 160)}`);
    },
  },
  {
    id: 'U-012',
    xfail: true,
    name: 'Add widget dialog opens scrolled to the top',
    async run({ page, env }) {
      await page.goto(`${env.base_url}/dashboards/${env.dashboards.process_overview_sepsis_shared}`);
      await L.waitSettled(page, 30000);
      await page.click('main button:has-text("Add widget")');
      await page.waitForTimeout(800);
      const top = await modalScrollTop(page);
      if (top !== 0) throw new Error(`modal body scrollTop is ${top}, expected 0`);
    },
  },
  {
    id: 'U-012',
    xfail: true,
    name: 'Connector step 2 opens scrolled to the top',
    async run({ page, env }) {
      await page.goto(`${env.base_url}/connectors`);
      await L.waitSettled(page, 20000);
      await page.click('main button:has-text("New Connector")');
      const dlg = page.locator('[role=dialog]').last();
      await dlg.locator('text=Jira').first().click();
      await dlg.locator('button:has-text("Next")').click();
      await page.waitForTimeout(800);
      const top = await modalScrollTop(page);
      if (top !== 0) throw new Error(`modal body scrollTop is ${top}, expected 0`);
    },
  },
  {
    id: 'U-005',
    xfail: true,
    name: 'Process view header cards reflect an active filter',
    async run({ page, env }) {
      await page.goto(`${env.base_url}/process/${env.logs.sepsis}${filterQuery(env.logs.sepsis, 'Release B')}`);
      await L.waitSettled(page, 45000);
      // The header card whose rendered label is exactly "CASES".
      const cases = await page.evaluate(() => {
        const label = [...document.querySelectorAll('main *')].find(
          (e) => e.children.length === 0 && e.innerText && e.innerText.trim() === 'CASES',
        );
        return label ? label.parentElement.innerText : null;
      });
      if (!cases) throw new Error('could not find the CASES header card');
      if (/1,050/.test(cases)) throw new Error(`header still shows the unfiltered count: ${cases.replace(/\s+/g, ' ')}`);
    },
  },
  {
    id: 'U-006',
    xfail: true,
    name: 'Cases tab lists only cases that match the active filter',
    async run({ page, env }) {
      await page.goto(`${env.base_url}/process/${env.logs.sepsis}${filterQuery(env.logs.sepsis, 'Release B')}`);
      await L.waitSettled(page, 45000);
      await page.click('button:has-text("Cases")');
      await L.waitSettled(page, 30000);
      const rows = await page.locator('table tbody tr').allInnerTexts();
      const bad = rows.filter((t) => t.trim() && !t.includes('Release B'));
      if (bad.length) throw new Error(`${bad.length} of ${rows.length} listed cases never reach Release B`);
    },
  },
  {
    id: 'U-003',
    xfail: true,
    name: 'Mission Control does not print the raw LLM prompt when no LLM is configured',
    async run({ page, env }) {
      await page.goto(`${env.base_url}/mission-control/${env.logs.running_example}`);
      await L.waitSettled(page, 45000);
      const body = await page.innerText('main');
      if (/here's what the model would have received/i.test(body)) {
        throw new Error('the executive briefing shows the null-provider prompt dump');
      }
    },
  },
  {
    id: 'U-010',
    xfail: true,
    name: 'At 390 px the navigation drawer starts closed',
    viewport: { width: 390, height: 844 },
    async run({ page, env }) {
      await page.goto(`${env.base_url}/projects`);
      await L.waitSettled(page, 20000);
      const open = await page.locator('div.fixed.inset-0.z-40').isVisible().catch(() => false);
      if (open) throw new Error('the drawer and its backdrop cover the page on load');
    },
  },
  {
    id: 'U-021',
    xfail: true,
    name: 'Escape closes the product tour',
    tours: true,
    async run({ page, env }) {
      await page.goto(`${env.base_url}/projects`);
      await L.waitSettled(page, 30000);
      await page.waitForSelector('text=/tour ·/i', { timeout: 15000 });
      await page.keyboard.press('Escape');
      await page.waitForTimeout(500);
      if (await page.locator('text=/tour ·/i').count()) throw new Error('tour is still open after Escape');
    },
  },
  {
    id: 'U-022',
    xfail: true,
    name: 'The keyboard shortcuts overlay is a labelled dialog',
    async run({ page, env }) {
      await page.goto(`${env.base_url}/projects`);
      await L.waitSettled(page, 20000);
      await page.evaluate(() => document.activeElement && document.activeElement.blur());
      await page.keyboard.press('?');
      await page.waitForTimeout(500);
      const ok = await page.evaluate(() => {
        const d = document.querySelector('[role=dialog][aria-modal=true]');
        return !!d && /keyboard shortcuts/i.test(d.textContent);
      });
      if (!ok) throw new Error('no role=dialog aria-modal=true element holds the shortcuts');
    },
  },
  {
    id: 'U-008',
    xfail: true,
    name: 'Schedule email says when the server cannot send mail',
    async run({ page, env }) {
      const health = await page.request.get(`${env.base_url}/api/v1/system/health`).catch(() => null);
      await page.goto(`${env.base_url}/dashboards/${env.dashboards.process_overview_sepsis_shared}`);
      await L.waitSettled(page, 30000);
      await page.click('main button:has-text("Schedule email")');
      await page.waitForTimeout(800);
      const text = await page.locator('[role=dialog]').last().innerText();
      if (!/smtp|not configured|cannot send|can't send/i.test(text)) {
        throw new Error('dialog has no warning about mail delivery' + (health ? '' : ' (health endpoint not reachable)'));
      }
    },
  },
  {
    id: 'U-014',
    xfail: true,
    name: 'Drift with the default window finds windows on sepsis (1,050 cases, 19 months)',
    async run({ env, token }) {
      const r = await L.api(env, token, 'GET', `/mining/drift/${env.logs.sepsis}`);
      const n = r.json && r.json.summary && r.json.summary.total_windows;
      if (!n) throw new Error(`total_windows is ${n}`);
    },
  },
  // Regression checks: these pass today and should keep passing.
  {
    id: 'REG-1',
    name: 'The header theme button switches to dark mode and persists it',
    async run({ page, env }) {
      await page.goto(`${env.base_url}/projects`);
      await L.waitSettled(page, 20000);
      await page.click('button[aria-label="Switch to dark mode"]');
      const dark = await page.evaluate(() => document.documentElement.classList.contains('dark') && localStorage.getItem('flowminer-theme') === 'dark');
      if (!dark) throw new Error('html.dark not set after clicking the theme button');
    },
  },
  {
    id: 'REG-2',
    name: 'Ctrl+K opens the command palette and "/" focuses its search',
    async run({ page, env }) {
      await page.goto(`${env.base_url}/projects`);
      await L.waitSettled(page, 20000);
      await page.keyboard.press('Control+k');
      await page.waitForSelector('[role=dialog] >> text=Search FlowMiner', { timeout: 5000 });
      await page.keyboard.press('Escape');
      await page.waitForTimeout(400);
      await page.keyboard.press('/');
      await page.waitForTimeout(400);
      const ph = await page.evaluate(() => document.activeElement && document.activeElement.getAttribute('placeholder'));
      if (!ph || !/search/i.test(ph)) throw new Error(`focused element placeholder: ${ph}`);
    },
  },
  {
    id: 'REG-3',
    name: 'A public share link renders the dashboard without signing in',
    anonymous: true,
    async run({ page, env }) {
      await page.goto(`${env.base_url}/dashboards/shared/${env.share_token_sepsis_dashboard}`);
      await L.waitSettled(page, 30000);
      const t = await page.innerText('body');
      if (!/1,050/.test(t)) throw new Error('shared dashboard did not render the sepsis case count');
    },
  },
];

(async () => {
  const env = L.loadEnv();
  const filter = process.argv[2];
  const token = await L.getToken(env, 'admin');
  const browser = await chromium.launch();
  let bad = 0;
  for (const c of CHECKS.filter((c) => !filter || c.id.includes(filter) || c.name.includes(filter))) {
    const ctx = await L.newContext(browser, {
      token: c.anonymous ? null : token,
      viewport: c.viewport,
      tours: !!c.tours,
    });
    const page = await ctx.newPage();
    page.setDefaultTimeout(15000);
    let err = null;
    try {
      await c.run({ page, env, token });
    } catch (e) {
      err = e;
    }
    await ctx.close();
    let status;
    if (c.xfail) {
      status = err ? 'XFAIL' : 'XPASS';
      if (!err) bad++;
    } else {
      status = err ? 'FAIL' : 'PASS';
      if (err) bad++;
    }
    console.log(`${status.padEnd(5)} ${c.id} ${c.name}${err ? ' -- ' + String(err.message).split('\n')[0].slice(0, 200) : ''}`);
  }
  await browser.close();
  process.exit(bad ? 1 : 0);
})().catch((e) => {
  console.error(e);
  process.exit(2);
});
