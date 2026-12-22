#!/usr/bin/env node
/**
 * Checks that each major page scrolls as one document.
 *
 * For every page and viewport it
 *   1. lists elements that scroll on their own and fails on any that trap
 *      page content (tall, outside a dialog, the sidebar or a small widget),
 *   2. wheels to the bottom and checks the last control in <main> is fully
 *      on screen and not clipped by an ancestor,
 *   3. wheels back to the top and checks the log tabs (or the h1) show.
 *
 * Local tool, not wired into CI. It needs Playwright, which the frontend does
 * not depend on, so point PW_DIR at a folder where `npm i playwright` ran.
 *
 *   PW_DIR=/path/to/pw node scripts/check-single-scroll.mjs \
 *     --base http://localhost:5173 --api http://localhost:3100 \
 *     [--shots ../.playwright-mcp --tag after] [--only city,map] [--dark]
 *
 * The API must serve the demo (POST /api/v1/auth/demo). Page ids come from
 * the demo projects, looked up by log file name.
 */
import { createRequire } from 'node:module';
import path from 'node:path';

const args = Object.fromEntries(
  process.argv.slice(2).reduce((acc, a, i, all) => {
    if (a.startsWith('--')) acc.push([a.slice(2), all[i + 1] && !all[i + 1].startsWith('--') ? all[i + 1] : true]);
    return acc;
  }, []),
);
const BASE = args.base ?? 'http://localhost:5173';
const API = args.api ?? 'http://localhost:3100';
const SHOTS = args.shots ?? null;
const TAG = args.tag ?? 'check';
const ONLY = typeof args.only === 'string' ? args.only.split(',') : null;
const DARK = !!args.dark;

const req = createRequire(path.join(process.env.PW_DIR ?? process.cwd(), 'noop.js'));
const { chromium } = req('playwright');

async function api(token, p) {
  const r = await fetch(`${API}/api/v1${p}`, { headers: { Authorization: `Bearer ${token}` } });
  return r.json();
}

const token = (await (await fetch(`${API}/api/v1/auth/demo`, { method: 'POST' })).json()).access_token;
const projects = await api(token, '/projects');
const logs = {};
for (const p of Array.isArray(projects) ? projects : projects.items ?? []) {
  const list = await api(token, `/event-logs?project_id=${p.id}`);
  for (const l of Array.isArray(list) ? list : list.items ?? []) logs[l.name] = { ...l, project_id: p.id };
}
const id = (prefix) => Object.values(logs).find((l) => l.name.startsWith(prefix));
const bpic = id('bpic2019');
const sepsis = id('sepsis');
const ocel = id('container_logistics');
const dashboards = await api(token, '/dashboards');
const dash = Array.isArray(dashboards) ? dashboards[0] : null;

const PAGES = [
  ['city', `/process/${bpic.id}?tab=city`, 'log'],
  ['map', `/process/${sepsis.id}?tab=map`, 'log'],
  ['bpmn', `/process/${sepsis.id}?tab=bpmn`, 'log'],
  ['happy', `/process/${sepsis.id}?tab=happy_path`, 'log'],
  ['cases', `/process/${sepsis.id}?tab=cases`, 'log'],
  ['analyses', `/process/${sepsis.id}?tab=analysis`, 'log'],
  ['blueprint', `/process/${sepsis.id}?tab=analysis&analysis=blueprint`, 'log'],
  ['bottlenecks', `/bottlenecks/${sepsis.id}`, 'log'],
  ['variants', `/variants/${sepsis.id}`, 'log'],
  ['conformance', `/conformance/${sepsis.id}`, 'log'],
  ['rework', `/rework/${sepsis.id}`, 'log'],
  ['ocpm', `/ocpm/${ocel.id}`, 'page'],
  ['inbox', '/inbox', 'page'],
  ['dashboards', '/dashboards', 'page'],
  ...(dash ? [['dashboard', `/dashboards/${dash.id}`, 'page']] : []),
  ['connect', `/projects/${sepsis.project_id}/connect`, 'page'],
  ['settings', '/settings', 'page'],
].filter(([name]) => !ONLY || ONLY.includes(name));

const VIEWPORTS = (args.viewports ?? '1440x900,1440x1320,390x844').split(',').map((v) => {
  const [width, height] = v.split('x').map(Number);
  return { width, height };
});

/* Runs in the page. Lists scrollers and marks the ones that trap content. */
function scanScrollers() {
  const vh = window.innerHeight;
  const out = [];
  for (const el of document.querySelectorAll('body *')) {
    const cs = getComputedStyle(el);
    if (!/(auto|scroll)/.test(cs.overflowY)) continue;
    if (el.scrollHeight <= el.clientHeight + 1 || el.clientHeight === 0) continue;
    const allowed =
      el.closest('#app-sidebar, [role="dialog"], [role="listbox"], [role="menu"], [data-scroll-ok]') ||
      // A bounded widget: short next to the viewport, so the page is still
      // what moves when you scroll past it.
      el.clientHeight < vh * 0.6;
    const label =
      el.tagName.toLowerCase() +
      (el.id ? `#${el.id}` : '') +
      (el.getAttribute('aria-label') ? `[${el.getAttribute('aria-label')}]` : '') +
      ` .${String(el.className).split(' ').slice(0, 6).join('.')}`;
    out.push({ label: label.slice(0, 140), h: el.clientHeight, sh: el.scrollHeight, allowed: !!allowed });
  }
  return out;
}

/* Runs in the page. The bottom-most visible control in <main>, outside
   allowed inner scrollers. Returns its document-space bottom. */
function markLastControl() {
  document.querySelectorAll('[data-last-control]').forEach((e) => e.removeAttribute('data-last-control'));
  const main = document.querySelector('main') ?? document.body;
  let best = null;
  let bestBottom = -1;
  for (const el of main.querySelectorAll('a[href], button, input, select, textarea, [tabindex="0"]')) {
    const r = el.getBoundingClientRect();
    if (r.width === 0 || r.height === 0) continue;
    // checkVisibility skips the body of a closed <details>, which still has
    // a box in Chromium.
    if (el.checkVisibility ? !el.checkVisibility({ visibilityProperty: true, contentVisibilityAuto: true }) : getComputedStyle(el).visibility === 'hidden') continue;
    let p = el.parentElement;
    let skip = false;
    while (p && p !== main) {
      const o = getComputedStyle(p).overflowY;
      if (/(auto|scroll)/.test(o) && p.scrollHeight > p.clientHeight + 1) skip = true;
      // Hidden on purpose, such as a collapsed section that clips its body.
      if (o !== 'visible') {
        const pr = p.getBoundingClientRect();
        if (r.bottom <= pr.top || r.top >= pr.bottom) skip = true;
      }
      p = p.parentElement;
    }
    if (skip) continue;
    const bottom = r.bottom + window.scrollY;
    if (bottom > bestBottom) {
      bestBottom = bottom;
      best = el;
    }
  }
  if (!best) return null;
  best.setAttribute('data-last-control', '1');
  return { text: (best.textContent || best.getAttribute('aria-label') || best.tagName).trim().slice(0, 40), bottom: bestBottom };
}

/* Runs in the page. Is the marked control fully on screen and unclipped? */
function lastControlVisible() {
  const el = document.querySelector('[data-last-control]');
  if (!el) return { ok: false, why: 'gone' };
  // The page ends in charts or text with no control, so the last control is
  // above the fold by now. Bring it back with a document scroll and check it.
  if (el.getBoundingClientRect().bottom < 0) window.scrollBy(0, el.getBoundingClientRect().top - 120);
  const r = el.getBoundingClientRect();
  let top = 0;
  let bottom = window.innerHeight;
  let p = el.parentElement;
  while (p) {
    const cs = getComputedStyle(p);
    if (cs.overflowY !== 'visible' && p !== document.body && p !== document.documentElement) {
      const pr = p.getBoundingClientRect();
      top = Math.max(top, pr.top);
      bottom = Math.min(bottom, pr.bottom);
    }
    p = p.parentElement;
  }
  const ok = r.top >= top - 1 && r.bottom <= bottom + 1;
  return { ok, why: ok ? '' : `rect ${Math.round(r.top)}-${Math.round(r.bottom)} vs box ${Math.round(top)}-${Math.round(bottom)}` };
}

function headVisible(kind) {
  const el =
    kind === 'log'
      ? document.querySelector('nav[aria-label="Log views"]') ?? document.querySelector('main h1')
      : document.querySelector('main h1') ?? document.querySelector('main h2');
  if (!el) return { ok: false, why: 'no tabs or heading' };
  const r = el.getBoundingClientRect();
  const ok = r.top >= 0 && r.bottom <= window.innerHeight && r.height > 0;
  return { ok, why: ok ? '' : `top ${Math.round(r.top)}` };
}

/* Wheel at a neutral spot: the main column's left gutter, away from any
   canvas that zooms on wheel. */
async function wheelTo(page, dir) {
  const vp = page.viewportSize();
  const x = vp.width >= 768 ? 232 + 8 : 4;
  const y = Math.round(vp.height / 2);
  await page.mouse.move(x, y);
  let last = -1;
  let still = 0;
  for (let i = 0; i < 120 && still < 4; i += 1) {
    await page.mouse.wheel(0, dir * 600);
    await page.waitForTimeout(80);
    const now = await page.evaluate(() => window.scrollY);
    still = now === last ? still + 1 : 0;
    last = now;
  }
}

// PW_CHROMIUM picks a browser binary when the installed Playwright wants a
// newer one than the cache holds.
const browser = await chromium.launch(process.env.PW_CHROMIUM ? { executablePath: process.env.PW_CHROMIUM } : {});
let failures = 0;
const results = [];
for (const vp of VIEWPORTS) {
  const ctx = await browser.newContext({ viewport: vp });
  await ctx.addInitScript(
    ({ token, dark }) => {
      localStorage.setItem('flowminer_token', token);
      localStorage.setItem('flowminer-auth', JSON.stringify({ state: { token, demoMode: true }, version: 0 }));
      localStorage.setItem('flowminer-tours-off', '1');
      localStorage.setItem('flowminer-demo-welcome-dismissed', '1');
      if (dark) localStorage.setItem('flowminer-theme', 'dark');
    },
    { token, dark: DARK },
  );
  const page = await ctx.newPage();
  for (const [name, url, kind] of PAGES) {
    await page.goto(BASE + url, { waitUntil: 'domcontentloaded' });
    await page.waitForTimeout(name === 'city' ? 9000 : 4500);
    await page.keyboard.press('Escape').catch(() => {});
    const scrollers = await page.evaluate(scanScrollers);
    const trapping = scrollers.filter((s) => !s.allowed);
    const docScrolls = await page.evaluate(() => document.documentElement.scrollHeight > window.innerHeight + 1);
    const vpTag = `${vp.width}x${vp.height}`;
    if (SHOTS) await page.screenshot({ path: path.join(SHOTS, `scroll-${TAG}-${name}-${vpTag}${DARK ? '-dark' : ''}.png`) });
    // Wheel down twice, as lazy sections can grow the page on the way, then
    // find the last control from where the page ended up.
    await wheelTo(page, 1);
    await page.waitForTimeout(800);
    await wheelTo(page, 1);
    // Let entrance animations settle before measuring.
    await page.waitForTimeout(1200);
    const last = await page.evaluate(markLastControl);
    if (SHOTS) await page.screenshot({ path: path.join(SHOTS, `scroll-${TAG}-${name}-${vpTag}-bottom${DARK ? '-dark' : ''}.png`) });
    const bottom = last ? await page.evaluate(lastControlVisible) : { ok: false, why: 'no control' };
    await wheelTo(page, -1);
    const top = await page.evaluate(headVisible, kind);
    const ok = trapping.length === 0 && bottom.ok && top.ok;
    if (!ok) failures += 1;
    results.push({ ok, name, vp: vpTag, docScrolls, trapping, inner: scrollers.filter((s) => s.allowed).length, last: last?.text, bottom, top });
    console.log(
      `${ok ? 'PASS' : 'FAIL'} ${name.padEnd(12)} ${vpTag.padEnd(9)} doc-scrolls=${docScrolls} inner-ok=${scrollers.length - trapping.length}` +
        ` trapping=${trapping.length} last="${last?.text ?? ''}" bottom=${bottom.ok ? 'ok' : bottom.why} top=${top.ok ? 'ok' : top.why}`,
    );
    for (const t of trapping) console.log(`     trap ${t.h}/${t.sh}px ${t.label}`);
  }
  await ctx.close();
}
await browser.close();
console.log(`\n${results.length - failures}/${results.length} passed`);
process.exit(failures ? 1 : 0);
