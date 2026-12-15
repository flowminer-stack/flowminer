// A small markdown subset for text-note widgets: headings (#, ##, ###),
// **bold**, *italic*, unordered (-, *) and ordered (1.) lists, and
// [links](https://...). Everything renders as React elements, so no HTML in
// the note is ever injected into the page. Links open in a new tab with
// rel="noopener noreferrer" and only http(s) and mailto targets are allowed.

import type { ReactNode } from 'react';

type Block =
  | { kind: 'heading'; level: 1 | 2 | 3; text: string }
  | { kind: 'ul'; items: string[] }
  | { kind: 'ol'; items: string[] }
  | { kind: 'p'; lines: string[] };

function parseBlocks(src: string): Block[] {
  const blocks: Block[] = [];
  const lines = src.replace(/\r\n?/g, '\n').split('\n');
  let para: string[] = [];
  let list: { kind: 'ul' | 'ol'; items: string[] } | null = null;

  const flushPara = () => {
    if (para.length) blocks.push({ kind: 'p', lines: para });
    para = [];
  };
  const flushList = () => {
    if (list) blocks.push(list);
    list = null;
  };

  for (const raw of lines) {
    const line = raw.trimEnd();
    const heading = /^(#{1,3})\s+(.*)$/.exec(line);
    const bullet = /^\s*[-*]\s+(.*)$/.exec(line);
    const numbered = /^\s*\d+[.)]\s+(.*)$/.exec(line);
    if (!line.trim()) {
      flushPara();
      flushList();
    } else if (heading) {
      flushPara();
      flushList();
      blocks.push({
        kind: 'heading',
        level: heading[1].length as 1 | 2 | 3,
        text: heading[2],
      });
    } else if (bullet || numbered) {
      flushPara();
      const kind = bullet ? 'ul' : 'ol';
      const text = (bullet ?? numbered)![1];
      if (!list || list.kind !== kind) {
        flushList();
        list = { kind, items: [] };
      }
      list.items.push(text);
    } else {
      flushList();
      para.push(line);
    }
  }
  flushPara();
  flushList();
  return blocks;
}

function safeHref(href: string): string | null {
  const trimmed = href.trim();
  if (/^(https?:\/\/|mailto:)/i.test(trimmed)) return trimmed;
  // Same-site paths such as /process/<id>.
  if (/^\/(?!\/)/.test(trimmed)) return trimmed;
  return null;
}

const INLINE = /(\*\*([^*]+)\*\*|\*([^*\s][^*]*)\*|_([^_\s][^_]*)_|\[([^\]]+)\]\(([^)\s]+)\))/g;

function renderInline(text: string, keyPrefix: string): ReactNode[] {
  const out: ReactNode[] = [];
  let last = 0;
  let i = 0;
  for (const m of text.matchAll(INLINE)) {
    const start = m.index ?? 0;
    if (start > last) out.push(text.slice(last, start));
    const key = `${keyPrefix}-${i++}`;
    if (m[2] != null) {
      out.push(
        <strong key={key} className="font-semibold text-fg">
          {m[2]}
        </strong>,
      );
    } else if (m[3] != null || m[4] != null) {
      out.push(<em key={key}>{m[3] ?? m[4]}</em>);
    } else if (m[5] != null && m[6] != null) {
      const href = safeHref(m[6]);
      out.push(
        href ? (
          <a
            key={key}
            href={href}
            target="_blank"
            rel="noopener noreferrer"
            className="font-medium text-accent underline decoration-accent/40 underline-offset-2 hover:decoration-accent"
          >
            {m[5]}
          </a>
        ) : (
          <span key={key}>{m[5]}</span>
        ),
      );
    }
    last = start + m[0].length;
  }
  if (last < text.length) out.push(text.slice(last));
  return out;
}

export default function SafeMarkdown({ text }: { text: string }) {
  const blocks = parseBlocks(text);
  return (
    <div className="space-y-2 text-[13px] leading-relaxed text-fg-secondary">
      {blocks.map((b, bi) => {
        const k = `b${bi}`;
        switch (b.kind) {
          case 'heading': {
            const cls =
              b.level === 1
                ? 'text-[16px] font-semibold text-fg'
                : b.level === 2
                  ? 'text-[14px] font-semibold text-fg'
                  : 'text-[13px] font-semibold text-fg-secondary';
            return (
              <p key={k} className={cls} role="heading" aria-level={b.level + 2}>
                {renderInline(b.text, k)}
              </p>
            );
          }
          case 'ul':
            return (
              <ul key={k} className="list-disc space-y-0.5 pl-5 marker:text-fg-faint">
                {b.items.map((it, ii) => (
                  <li key={ii}>{renderInline(it, `${k}-${ii}`)}</li>
                ))}
              </ul>
            );
          case 'ol':
            return (
              <ol key={k} className="list-decimal space-y-0.5 pl-5 marker:text-fg-faint">
                {b.items.map((it, ii) => (
                  <li key={ii}>{renderInline(it, `${k}-${ii}`)}</li>
                ))}
              </ol>
            );
          default:
            return (
              <p key={k}>
                {b.lines.map((line, li) => (
                  <span key={li}>
                    {li > 0 && <br />}
                    {renderInline(line, `${k}-${li}`)}
                  </span>
                ))}
              </p>
            );
        }
      })}
    </div>
  );
}
