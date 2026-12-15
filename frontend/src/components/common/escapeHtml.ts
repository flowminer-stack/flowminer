/**
 * HTML escaping for chart tooltips.
 *
 * ECharts inserts whatever a tooltip `formatter` function returns as HTML.
 * Activity names, feature names and case attributes come from uploaded logs,
 * so a formatter that interpolates them raw runs attacker markup in the page
 * that holds the JWT (X-036). Build tooltip HTML with `safeHtml`, which escapes
 * every interpolated value:
 *
 *   formatter: (p) => safeHtml`<b>${p.name}</b><br/>${count} cases`
 *
 * `scripts/check-chart-html.mjs` fails the build when a tooltip formatter
 * returns anything else.
 */

const ENTITIES: Record<string, string> = {
  '&': '&amp;',
  '<': '&lt;',
  '>': '&gt;',
  '"': '&quot;',
  "'": '&#39;',
};

/** Escape a value for use as HTML text or a quoted attribute value. */
export function escapeHtml(value: unknown): string {
  return String(value ?? '').replace(/[&<>"']/g, (c) => ENTITIES[c]);
}

/** Template tag that HTML-escapes every `${...}` value and keeps the literal markup. */
export function safeHtml(strings: TemplateStringsArray, ...values: unknown[]): string {
  let out = strings[0];
  for (let i = 0; i < values.length; i += 1) {
    out += escapeHtml(values[i]) + strings[i + 1];
  }
  return out;
}
