// Summarise crawl results into markdown tables.
//
//   node frontend/e2e-audit/summarize.cjs <results.jsonl|results.json> [...more]
//
// Prints: per-route problems (console errors, HTTP errors, overflow, cut-off
// text, slow loads) and axe violations grouped by rule.

const fs = require('fs');

function load(file) {
  const raw = fs.readFileSync(file, 'utf8').trim();
  if (!raw) return [];
  if (file.endsWith('.jsonl')) return raw.split('\n').map((l) => JSON.parse(l));
  return JSON.parse(raw);
}

const rows = process.argv.slice(2).flatMap(load);
const byRoute = new Map();
for (const r of rows) {
  const key = r.route + (r.tag || '');
  if (!byRoute.has(key)) byRoute.set(key, []);
  byRoute.get(key).push(r);
}

const clip = (s, n = 90) => String(s).replace(/\|/g, '/').replace(/\s+/g, ' ').slice(0, n);
const uniq = (a) => [...new Set(a)];

console.log('## Per route\n');
console.log('| Route | Loads | Max load s | Timeouts | Console errors | HTTP errors | Overflow (viewport: px) | Cut-off text | Final URL |');
console.log('|---|---|---|---|---|---|---|---|---|');
for (const [route, rs] of byRoute) {
  const cons = uniq(rs.flatMap((r) => [...(r.console || []), ...(r.pageErrors || [])]).map((c) => clip(c, 70)));
  const http = uniq(rs.flatMap((r) => r.httpErrors || []).map((h) => clip(h.replace(/https?:\/\/[^/]+/, ''), 70)));
  const ovf = rs
    .filter((r) => r.checks && r.checks.docOverflowPx > 0)
    .map((r) => `${r.vp}${r.theme === 'dark' ? 'd' : ''}:${r.checks.docOverflowPx}`);
  const trunc = uniq(rs.flatMap((r) => (r.checks && r.checks.truncated) || []).map((t) => clip(t.text, 30)));
  const maxLoad = Math.max(...rs.map((r) => r.loadMs || 0)) / 1000;
  const timeouts = rs.filter((r) => r.settleTimedOut).length;
  const finals = uniq(rs.map((r) => (r.finalUrl || '').replace(/[0-9a-f-]{36}/g, ':id').split('?')[0]));
  const errs = rs.filter((r) => r.error).map((r) => clip(r.error, 60));
  console.log(
    `| ${route} | ${rs.length} | ${maxLoad.toFixed(1)} | ${timeouts} | ${clip(cons.slice(0, 3).join('; '), 200) || ''} | ${clip(http.slice(0, 3).join('; '), 200)} | ${uniq(ovf).slice(0, 6).join(' ')} | ${clip(trunc.slice(0, 4).join('; '), 120)} | ${finals.join(' ')}${errs.length ? ' ERR ' + errs[0] : ''} |`,
  );
}

const axeRows = rows.filter((r) => Array.isArray(r.axe));
if (axeRows.length) {
  const rules = new Map();
  for (const r of axeRows) {
    for (const v of r.axe) {
      if (!rules.has(v.id)) rules.set(v.id, { id: v.id, impact: v.impact, help: v.help, pages: new Set(), nodes: 0, themes: new Set(), samples: [] });
      const e = rules.get(v.id);
      e.pages.add(r.route);
      e.themes.add(r.theme);
      e.nodes += v.count;
      if (e.samples.length < 4) e.samples.push(`${r.route}: ${(v.targets || [])[0] || ''}`);
    }
  }
  console.log('\n## Axe violations by rule\n');
  console.log('| Rule | Impact | Pages | Nodes | Themes | Help | Examples |');
  console.log('|---|---|---|---|---|---|---|');
  const order = { critical: 0, serious: 1, moderate: 2, minor: 3 };
  for (const e of [...rules.values()].sort((a, b) => (order[a.impact] ?? 9) - (order[b.impact] ?? 9) || b.pages.size - a.pages.size)) {
    console.log(`| ${e.id} | ${e.impact} | ${e.pages.size} | ${e.nodes} | ${[...e.themes].join(', ')} | ${clip(e.help, 70)} | ${clip(e.samples.join('; '), 200)} |`);
  }
}
