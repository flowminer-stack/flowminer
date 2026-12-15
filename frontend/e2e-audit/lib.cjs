// Shared helpers for the UX audit crawl and flow scripts.
//
// These scripts drive a running FlowMiner stack with Playwright. They are not
// part of the app build. Install the two dependencies anywhere and point
// NODE_PATH at that node_modules folder:
//
//   mkdir -p /tmp/fm-audit && cd /tmp/fm-audit && npm i playwright @axe-core/playwright
//   npx playwright install chromium
//   NODE_PATH=/tmp/fm-audit/node_modules AUDIT_ENV=/path/to/audit-env.json \
//     node frontend/e2e-audit/crawl.cjs
//
// Environment:
//   AUDIT_ENV        path to the audit-env.json file (users, project and log ids).
//                    Required. Passwords are read from it, never from this repo.
//   BASE_URL         overrides audit-env.json's base_url (default http://localhost:3000).
//   AUDIT_OUT        output folder for screenshots and JSON results.
//   AUDIT_TOKEN_CACHE  where to cache JWTs between runs, because login is rate
//                    limited to 10 per minute per IP. Defaults to a file next to
//                    AUDIT_ENV.

const fs = require('fs');
const path = require('path');

function loadEnv() {
  const envPath = process.env.AUDIT_ENV;
  if (!envPath) {
    throw new Error('Set AUDIT_ENV to the path of audit-env.json');
  }
  const env = JSON.parse(fs.readFileSync(envPath, 'utf8'));
  env.base_url = process.env.BASE_URL || env.base_url || 'http://localhost:3000';
  env._path = envPath;
  return env;
}

function outDir(sub) {
  const base = process.env.AUDIT_OUT || path.join(process.cwd(), 'audit-out');
  const dir = sub ? path.join(base, sub) : base;
  fs.mkdirSync(dir, { recursive: true });
  return dir;
}

function tokenCachePath(env) {
  return (
    process.env.AUDIT_TOKEN_CACHE ||
    path.join(path.dirname(env._path), 'ux-token-cache.json')
  );
}

function jwtExp(token) {
  try {
    const payload = JSON.parse(Buffer.from(token.split('.')[1], 'base64url').toString());
    return payload.exp ? payload.exp * 1000 : 0;
  } catch {
    return 0;
  }
}

// Log in once per user and reuse the JWT until it is within an hour of expiry.
async function getToken(env, role, creds) {
  const cachePath = tokenCachePath(env);
  let cache = {};
  try {
    cache = JSON.parse(fs.readFileSync(cachePath, 'utf8'));
  } catch {
    /* no cache yet */
  }
  const user = creds || env.users[role];
  if (!user) throw new Error(`No credentials for role ${role}`);
  const key = user.email;
  const cached = cache[key];
  if (cached && jwtExp(cached) - Date.now() > 3600 * 1000) return cached;

  const res = await fetch(`${env.base_url}/api/v1/auth/login/json`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ email: user.email, password: user.password }),
  });
  if (!res.ok) {
    throw new Error(`Login failed for ${role}: ${res.status} ${await res.text()}`);
  }
  const body = await res.json();
  cache[key] = body.access_token;
  fs.writeFileSync(cachePath, JSON.stringify(cache, null, 1), { mode: 0o600 });
  return body.access_token;
}

async function api(env, token, method, urlPath, body) {
  const res = await fetch(`${env.base_url}/api/v1${urlPath}`, {
    method,
    headers: {
      Authorization: `Bearer ${token}`,
      ...(body ? { 'Content-Type': 'application/json' } : {}),
    },
    body: body ? JSON.stringify(body) : undefined,
  });
  const text = await res.text();
  let json = null;
  try {
    json = JSON.parse(text);
  } catch {
    /* not JSON */
  }
  return { status: res.status, json, text };
}

// A browser context that is already signed in, with the theme preset and the
// onboarding tours switched off. The app reads these localStorage keys on boot
// (store/authStore.ts, store/uiStore.ts, components/Onboarding/ProductTour.tsx).
async function newContext(browser, { token, theme = 'light', viewport, tours = false } = {}) {
  const ctx = await browser.newContext({
    viewport: viewport || { width: 1440, height: 900 },
    deviceScaleFactor: 1,
  });
  await ctx.addInitScript(
    ({ token, theme, tours }) => {
      try {
        if (token) {
          localStorage.setItem('flowminer_token', token);
          localStorage.setItem(
            'flowminer-auth',
            JSON.stringify({ state: { token, demoMode: false }, version: 0 }),
          );
        }
        localStorage.setItem('flowminer-theme', theme);
        if (!tours) localStorage.setItem('flowminer-tours-off', '1');
      } catch {
        /* storage blocked */
      }
    },
    { token, theme, tours },
  );
  return ctx;
}

// Collect console errors, page errors and failed or 4xx/5xx requests.
function attachRecorders(page) {
  const rec = { console: [], pageErrors: [], failed: [], httpErrors: [], apiTimes: [] };
  page.on('console', (m) => {
    if (m.type() === 'error') rec.console.push(m.text().slice(0, 400));
  });
  page.on('pageerror', (e) => rec.pageErrors.push(String(e.message || e).slice(0, 400)));
  page.on('requestfailed', (r) => {
    const f = r.failure();
    const err = f ? f.errorText : 'failed';
    // Navigations abort in-flight requests. Those are noise, not bugs.
    if (err.includes('ERR_ABORTED')) return;
    rec.failed.push(`${r.method()} ${r.url()} ${err}`);
  });
  page.on('response', (r) => {
    const s = r.status();
    const u = r.url();
    if (s >= 400) rec.httpErrors.push(`${s} ${r.request().method()} ${u}`);
    if (u.includes('/api/v1/')) {
      const t = r.request().timing();
      rec.apiTimes.push({ url: u, status: s, ms: Math.round(t.responseEnd) });
    }
  });
  return rec;
}

// Wait until no spinner, skeleton or aria-busy region is visible for two
// checks in a row, or until maxMs passes. Returns the time it took.
async function waitSettled(page, maxMs = 20000) {
  const start = Date.now();
  await page.waitForLoadState('domcontentloaded').catch(() => {});
  let quiet = 0;
  while (Date.now() - start < maxMs) {
    const busy = await page
      .evaluate(() => {
        const sel = '.animate-spin, .skeleton, [aria-busy="true"]';
        return Array.from(document.querySelectorAll(sel)).some((el) => {
          const r = el.getBoundingClientRect();
          return r.width > 0 && r.height > 0;
        });
      })
      .catch(() => true);
    quiet = busy ? 0 : quiet + 1;
    if (quiet >= 2) break;
    await page.waitForTimeout(300);
  }
  await page.waitForLoadState('networkidle', { timeout: 3000 }).catch(() => {});
  await page.waitForTimeout(400);
  return { ms: Date.now() - start, timedOut: Date.now() - start >= maxMs };
}

// In-page layout checks: horizontal overflow and text cut off with no tooltip.
async function layoutChecks(page) {
  return page.evaluate(() => {
    const vw = document.documentElement.clientWidth;
    const out = {
      docOverflowPx: Math.max(0, document.documentElement.scrollWidth - vw),
      overflow: [],
      truncated: [],
      errorText: [],
      h1: (document.querySelector('h1') || {}).textContent || '',
      title: document.title,
      mainTextLen: 0,
    };
    const describe = (el) => {
      let s = el.tagName.toLowerCase();
      if (el.id) s += `#${el.id}`;
      const cls = (el.getAttribute('class') || '').split(/\s+/).filter(Boolean).slice(0, 3);
      if (cls.length) s += '.' + cls.join('.');
      return s;
    };
    const visible = (el) => {
      const r = el.getBoundingClientRect();
      if (r.width === 0 || r.height === 0) return false;
      const cs = getComputedStyle(el);
      return cs.visibility !== 'hidden' && cs.display !== 'none' && cs.opacity !== '0';
    };
    const clippedByAncestor = (el) => {
      let p = el.parentElement;
      while (p && p !== document.body) {
        const cs = getComputedStyle(p);
        if (['hidden', 'auto', 'scroll', 'clip'].includes(cs.overflowX)) {
          const pr = p.getBoundingClientRect();
          if (pr.right <= vw + 1) return true;
        }
        p = p.parentElement;
      }
      return false;
    };
    const flagged = new Set();
    const all = document.querySelectorAll('body *');
    for (const el of all) {
      if (out.overflow.length >= 8) break;
      if (el.closest('svg, canvas')) continue;
      const r = el.getBoundingClientRect();
      if (r.width === 0 || r.height === 0) continue;
      if (r.right > vw + 1 && r.left < vw && !clippedByAncestor(el)) {
        if (el.parentElement && flagged.has(el.parentElement)) {
          flagged.add(el);
          continue;
        }
        flagged.add(el);
        if (!visible(el)) continue;
        out.overflow.push({
          el: describe(el),
          right: Math.round(r.right),
          text: (el.textContent || '').trim().slice(0, 60),
        });
      }
    }
    for (const el of all) {
      if (out.truncated.length >= 12) break;
      if (el.children.length > 0 && el.textContent.trim().length === 0) continue;
      if (el.closest('svg, canvas')) continue;
      if (!el.textContent || !el.textContent.trim()) continue;
      const cs = getComputedStyle(el);
      const clipsX = el.scrollWidth > el.clientWidth + 1 &&
        (cs.textOverflow === 'ellipsis' || cs.overflowX === 'hidden' || cs.overflow === 'hidden');
      const clamp = cs.webkitLineClamp && cs.webkitLineClamp !== 'none' &&
        el.scrollHeight > el.clientHeight + 1;
      if (!clipsX && !clamp) continue;
      if (!visible(el)) continue;
      // A title or aria-label on the element or a close ancestor counts as a tooltip.
      let hasTip = false;
      let p = el;
      for (let i = 0; i < 4 && p; i++, p = p.parentElement) {
        if (p.getAttribute('title') || p.getAttribute('aria-label') || p.getAttribute('data-tooltip')) {
          hasTip = true;
          break;
        }
      }
      if (hasTip) continue;
      out.truncated.push({ el: describe(el), text: el.textContent.trim().slice(0, 80) });
    }
    const body = document.body.innerText || '';
    out.mainTextLen = ((document.querySelector('main') || document.body).innerText || '').length;
    const errRe = /(something went wrong|failed to [a-z ]+|error loading|internal server error|not found|unexpected error|could not [a-z ]+|request failed|status code \d{3})/gi;
    const seen = new Set();
    let m;
    while ((m = errRe.exec(body)) && seen.size < 6) {
      const line = body.slice(Math.max(0, m.index - 30), m.index + 90).replace(/\s+/g, ' ').trim();
      if (!seen.has(line)) seen.add(line);
    }
    out.errorText = Array.from(seen);
    return out;
  });
}

async function runAxe(page) {
  const { AxeBuilder } = require('@axe-core/playwright');
  try {
    const res = await new AxeBuilder({ page })
      .withTags(['wcag2a', 'wcag2aa', 'wcag21a', 'wcag21aa'])
      .analyze();
    return res.violations.map((v) => ({
      id: v.id,
      impact: v.impact,
      help: v.help,
      count: v.nodes.length,
      targets: v.nodes.slice(0, 4).map((n) => n.target.join(' ')),
      summary: (v.nodes[0] && v.nodes[0].failureSummary || '').slice(0, 240),
    }));
  } catch (e) {
    return [{ id: 'axe-error', impact: 'n/a', help: String(e.message).slice(0, 200), count: 0, targets: [] }];
  }
}

function slug(s) {
  return s.replace(/^\//, '').replace(/[^a-zA-Z0-9]+/g, '_').replace(/_+$/, '').slice(0, 60) || 'root';
}

module.exports = {
  loadEnv,
  outDir,
  getToken,
  api,
  newContext,
  attachRecorders,
  waitSettled,
  layoutChecks,
  runAxe,
  slug,
};
