#!/usr/bin/env node
/**
 * Chart tooltip HTML check. Fails when an ECharts tooltip `formatter` can
 * return unescaped data (X-036).
 *
 * ECharts inserts a formatter function's return value as HTML. Activity and
 * feature names come from uploaded logs, so `\`<b>${name}</b>\`` runs whatever
 * markup the log contains. Every value a checked formatter returns must be one
 * of:
 *
 *   - a string or number literal, or a template with no `${...}`;
 *   - a `safeHtml\`...\`` tagged template (src/components/common/escapeHtml.ts);
 *   - `escapeHtml(x)` or `echarts.format.encodeHTML(x)`;
 *   - a template whose every `${...}` is one of those escape calls;
 *   - `a ? b : c`, `a + b`, `a ?? b` or `a || b` built from the above;
 *   - `[...].join('<br/>')` over an array of the above.
 *
 * Anything else, such as returning a variable, fails. Build the string inline.
 *
 * Checked: every object-literal `formatter` in src, except those whose object
 * is the value of a canvas-text key (`label`, `axisLabel`, `legend`, ...).
 * ECharts draws those on the canvas as plain text, where escaping would show
 * up as literal `&lt;`. String-template formatters such as `'{b}: {c}'` pass:
 * ECharts escapes their values itself.
 *
 * Usage: node scripts/check-chart-html.mjs [file ...]   (default: all of src)
 */

import { readFileSync, readdirSync, statSync } from 'node:fs';
import { join, relative, resolve } from 'node:path';
import ts from 'typescript';

const FRONTEND = resolve(new URL('..', import.meta.url).pathname);
const ROOT = join(FRONTEND, 'src');

// Option keys whose `formatter` output ECharts renders as canvas text, not HTML.
const CANVAS_KEYS = new Set([
  'label',
  'axisLabel',
  'edgeLabel',
  'endLabel',
  'upperLabel',
  'legend',
  'visualMap',
  'title',
  'detail',
  'pageFormatter',
]);

const ESCAPE_FUNCTIONS = new Set(['escapeHtml', 'encodeHTML']);
const SAFE_TAGS = new Set(['safeHtml']);
const COMBINING_OPERATORS = new Set([
  ts.SyntaxKind.PlusToken,
  ts.SyntaxKind.QuestionQuestionToken,
  ts.SyntaxKind.BarBarToken,
]);

function walk(dir) {
  const out = [];
  for (const entry of readdirSync(dir)) {
    const p = join(dir, entry);
    if (statSync(p).isDirectory()) out.push(...walk(p));
    else if (/\.(ts|tsx)$/.test(entry) && !entry.endsWith('.d.ts')) out.push(p);
  }
  return out;
}

function propName(node) {
  const name = node.name;
  if (!name) return null;
  if (ts.isIdentifier(name) || ts.isStringLiteral(name)) return name.text;
  return null;
}

function calleeName(call) {
  const e = call.expression;
  if (ts.isIdentifier(e)) return e.text;
  if (ts.isPropertyAccessExpression(e)) return e.name.text;
  return null;
}

function isEscapeCall(node) {
  return ts.isCallExpression(node) && ESCAPE_FUNCTIONS.has(calleeName(node));
}

function unwrap(node) {
  while (
    ts.isParenthesizedExpression(node) ||
    ts.isAsExpression(node) ||
    ts.isNonNullExpression(node) ||
    ts.isTypeAssertionExpression(node) ||
    (ts.isSatisfiesExpression && ts.isSatisfiesExpression(node))
  ) {
    node = node.expression;
  }
  return node;
}

function isSafe(node) {
  node = unwrap(node);
  if (
    ts.isStringLiteral(node) ||
    ts.isNoSubstitutionTemplateLiteral(node) ||
    ts.isNumericLiteral(node)
  ) {
    return true;
  }
  if (ts.isTaggedTemplateExpression(node)) {
    return ts.isIdentifier(node.tag) && SAFE_TAGS.has(node.tag.text);
  }
  if (isEscapeCall(node)) return true;
  if (ts.isTemplateExpression(node)) {
    return node.templateSpans.every((span) => isEscapeCall(unwrap(span.expression)));
  }
  if (ts.isConditionalExpression(node)) {
    return isSafe(node.whenTrue) && isSafe(node.whenFalse);
  }
  if (ts.isBinaryExpression(node) && COMBINING_OPERATORS.has(node.operatorToken.kind)) {
    return isSafe(node.left) && isSafe(node.right);
  }
  if (
    ts.isCallExpression(node) &&
    ts.isPropertyAccessExpression(node.expression) &&
    node.expression.name.text === 'join'
  ) {
    const target = unwrap(node.expression.expression);
    const sepOk = node.arguments.length === 0 || node.arguments.every((a) => isSafe(a));
    return ts.isArrayLiteralExpression(target) && target.elements.every((el) => isSafe(el)) && sepOk;
  }
  return false;
}

/** Return expressions that belong to `fn` itself, not to functions nested in it. */
function returnedExpressions(fn) {
  if (!ts.isBlock(fn.body)) return [fn.body];
  const out = [];
  const visit = (node) => {
    if (node !== fn && ts.isFunctionLike(node)) return;
    if (ts.isReturnStatement(node) && node.expression) out.push(node.expression);
    ts.forEachChild(node, visit);
  };
  ts.forEachChild(fn.body, visit);
  return out;
}

function enclosingKey(objectLiteral) {
  let parent = objectLiteral.parent;
  if (parent && ts.isPropertyAssignment(parent)) return propName(parent);
  return null;
}

function checkFile(file) {
  const text = readFileSync(file, 'utf8');
  const kind = file.endsWith('.tsx') ? ts.ScriptKind.TSX : ts.ScriptKind.TS;
  const source = ts.createSourceFile(file, text, ts.ScriptTarget.Latest, true, kind);
  const problems = [];
  const report = (node, message) => {
    const { line } = source.getLineAndCharacterOfPosition(node.getStart(source));
    problems.push(`${relative(FRONTEND, file)}:${line + 1}  ${message}`);
  };

  const visit = (node) => {
    const isFormatterProp =
      (ts.isPropertyAssignment(node) || ts.isMethodDeclaration(node)) &&
      propName(node) === 'formatter' &&
      ts.isObjectLiteralExpression(node.parent);
    if (isFormatterProp && !CANVAS_KEYS.has(enclosingKey(node.parent))) {
      const fn = ts.isMethodDeclaration(node) ? node : unwrap(node.initializer);
      if (ts.isArrowFunction(fn) || ts.isFunctionExpression(fn) || ts.isMethodDeclaration(fn)) {
        for (const expr of returnedExpressions(fn)) {
          if (!isSafe(expr)) {
            report(expr, 'tooltip formatter returns unescaped HTML. Use safeHtml`...` or escapeHtml().');
          }
        }
      } else if (!ts.isStringLiteral(fn) && !ts.isNoSubstitutionTemplateLiteral(fn)) {
        report(node, 'tooltip formatter is not an inline function or string template, so it cannot be checked.');
      }
    }
    ts.forEachChild(node, visit);
  };
  visit(source);
  return problems;
}

const files = process.argv.length > 2 ? process.argv.slice(2).map((f) => resolve(f)) : walk(ROOT);
const problems = files.flatMap(checkFile);

if (problems.length) {
  console.error(`chart HTML check: ${problems.length} unescaped tooltip formatter return(s)\n`);
  for (const p of problems) console.error(`  ${p}`);
  console.error('\nSee src/components/common/escapeHtml.ts.');
  process.exit(1);
}
console.log(`chart HTML check: ${files.length} files, no unescaped tooltip formatters.`);
