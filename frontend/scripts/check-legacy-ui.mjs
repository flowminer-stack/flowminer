#!/usr/bin/env node
/**
 * Keeps the old design from creeping back. Fails when a .tsx file under src
 * does any of these:
 *
 *   recharts   imports recharts (charts use the shared EChart wrapper)
 *   select     draws a raw <select> outside components/ui (use ui Select)
 *   class      uses a legacy class: btn, btn-*, card, card-interactive,
 *              badge, badge-*, input, select (use Button, Card, Pill, Input,
 *              Select)
 *   hex        has a literal hex colour (use tokens, useChartTheme or mapTheme)
 *
 * A line that really needs one (a colour written into an exported file, say)
 * can end with the comment `legacy-ui-allow` and a reason.
 *
 * Usage: node scripts/check-legacy-ui.mjs [file ...]
 * With no files it scans all of src.
 */

import { readFileSync, readdirSync, statSync } from 'node:fs';
import { join, relative, resolve } from 'node:path';

const ROOT = resolve(new URL('..', import.meta.url).pathname, 'src');

// Other work owns these right now. They are reported but don't fail.
const EXEMPT = process.env.NO_EXEMPT ? [] : [
  'components/AI/',
  'components/OCPM/',
  'pages/OCPMPage.tsx',
  'components/AnalysisHub/AskAI.tsx',
];
// The one place allowed to import recharts until it moves to ECharts.
const RECHARTS_ALLOWED = ['components/AI/ChatCharts.tsx'];

const LEGACY_CLASSES = new Set([
  'btn', 'btn-primary', 'btn-secondary', 'btn-danger', 'btn-ghost',
  'card', 'card-interactive',
  'badge', 'badge-accent', 'badge-indigo', 'badge-emerald', 'badge-amber', 'badge-rose', 'badge-slate',
  'input', 'select',
]);

function walk(dir) {
  const out = [];
  for (const entry of readdirSync(dir)) {
    const p = join(dir, entry);
    if (statSync(p).isDirectory()) out.push(...walk(p));
    else if (p.endsWith('.tsx')) out.push(p);
  }
  return out;
}

const args = process.argv.slice(2);
const files = args.length ? args.map((a) => resolve(a)).filter((f) => f.endsWith('.tsx')) : walk(ROOT);

// Class strings: className="...", className={`...`}, and the string
// literals inside className={clsx(...)} or a ternary.
const CLASS_ATTR = /className\s*=\s*(?:"([^"]*)"|'([^']*)'|\{([^{}]*(?:\{[^{}]*\}[^{}]*)*)\})/g;
const STRING = /(["'`])((?:\\.|(?!\1)[^\\])*)\1/g;
const HEX = /(^|[^\w&/])#(?:[0-9a-fA-F]{8}|[0-9a-fA-F]{6}|[0-9a-fA-F]{3,4})(?![\w-])/;

const failures = [];
const exempted = new Map();

function report(file, line, kind, detail) {
  const rel = relative(ROOT, file);
  if (EXEMPT.some((e) => rel.startsWith(e))) {
    exempted.set(rel, (exempted.get(rel) ?? 0) + 1);
    return;
  }
  failures.push({ rel, line, kind, detail });
}

function classTokens(attrBody) {
  const out = [];
  let m;
  STRING.lastIndex = 0;
  if (!/["'`]/.test(attrBody)) return attrBody.split(/\s+/);
  // A string compared against (variant === 'card') is a value, not a class.
  attrBody = attrBody.replace(/(?:===|!==|==|!=)\s*(["'`])(?:(?!\1).)*\1/g, ' ');
  attrBody = attrBody.replace(/(["'`])(?:(?!\1).)*\1\s*(?:===|!==|==|!=)/g, ' ');
  while ((m = STRING.exec(attrBody)) !== null) {
    // Drop ${...} parts of template strings.
    out.push(...m[2].replace(/\$\{[^}]*\}/g, ' ').split(/\s+/));
  }
  return out;
}

for (const file of files) {
  const rel = relative(ROOT, file);
  const text = readFileSync(file, 'utf8');
  const lines = text.split('\n');
  const inUi = rel.startsWith('components/ui/');

  lines.forEach((line, i) => {
    if (line.includes('legacy-ui-allow')) return;
    const trimmed = line.trim();
    const isComment = trimmed.startsWith('//') || trimmed.startsWith('*') || trimmed.startsWith('/*');
    if (/from\s+['"]recharts['"]/.test(line) && !RECHARTS_ALLOWED.includes(rel)) {
      report(file, i + 1, 'recharts', 'import from recharts');
    }
    if (!inUi && !isComment && /<select(\s|>|$)/.test(line)) {
      report(file, i + 1, 'select', 'raw <select>');
    }
    if (!isComment && HEX.test(line.replace(/\/\/.*$/, ''))) {
      report(file, i + 1, 'hex', trimmed.slice(0, 90));
    }
  });

  let m;
  CLASS_ATTR.lastIndex = 0;
  while ((m = CLASS_ATTR.exec(text)) !== null) {
    const body = m[1] ?? m[2] ?? m[3] ?? '';
    const line = text.slice(0, m.index).split('\n').length;
    if (lines[line - 1]?.includes('legacy-ui-allow')) continue;
    const hits = [...new Set(classTokens(body).filter((t) => LEGACY_CLASSES.has(t)))];
    if (hits.length) report(file, line, 'class', hits.join(' '));
  }
}

if (exempted.size) {
  console.log(`Skipped ${[...exempted.values()].reduce((a, b) => a + b, 0)} findings in exempt files: ${[...exempted.keys()].join(', ')}`);
}

if (failures.length === 0) {
  console.log(`✔ No legacy UI found in ${files.length} files.`);
  process.exit(0);
}

const byFile = new Map();
for (const f of failures) {
  if (!byFile.has(f.rel)) byFile.set(f.rel, []);
  byFile.get(f.rel).push(f);
}
console.error(`✖ ${failures.length} legacy UI findings in ${byFile.size} files:\n`);
for (const [rel, list] of byFile) {
  console.error(`  ${rel}`);
  for (const f of list) console.error(`    ${f.line}: [${f.kind}] ${f.detail}`);
}
console.error(
  '\nUse components/ui (Button, Card, Pill, Input, Select, Dialog), EChart with useChartTheme, and theme tokens.' +
    '\nSee docs/design/redesign-foundation.md. Add `legacy-ui-allow` to a line only with a reason.',
);
process.exit(1);
