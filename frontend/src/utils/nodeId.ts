/**
 * The process-map node id for an activity name. Must match
 * ``_sanitize_id`` in backend/app/services/discovery.py: keep lower-case
 * letters, digits and ".-~", turn a space into "_", and percent-encode every
 * other character as UTF-8. Ids are unique per name, so "Approve" and
 * "approve" stay two nodes (A-107).
 */
const SAFE = /^[a-z0-9.\-~]$/;
const encoder = new TextEncoder();

export function toNodeId(name: string): string {
  let out = '';
  for (const ch of name) {
    if (SAFE.test(ch)) out += ch;
    else if (ch === ' ') out += '_';
    else
      out += Array.from(encoder.encode(ch))
        .map((b) => `%${b.toString(16).toUpperCase().padStart(2, '0')}`)
        .join('');
  }
  return out;
}
