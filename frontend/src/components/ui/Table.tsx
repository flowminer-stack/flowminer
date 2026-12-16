import { useEffect, useRef, useState, type ReactNode, type TableHTMLAttributes } from 'react';
import clsx from 'clsx';
import { ScrollFade, useScrollEdges } from './ScrollFade';

export interface TableProps extends TableHTMLAttributes<HTMLTableElement> {
  /** Below this width the table scrolls sideways instead of squashing. */
  minWidth?: number;
  /**
   * Keep the first column (the row's name) in view while the rest scrolls
   * sideways. On by default; turn it off for a table whose first column is
   * not a name.
   */
  pinFirst?: boolean;
  children: ReactNode;
}

/**
 * Redesign table: 12px muted header, 1px row rules, row hover, 20px outer
 * padding. The styles live in the .fm-table class (index.css), so a table
 * built elsewhere can use the class directly.
 *
 * Put it straight inside a <Card padding="none">, under a CardHeader.
 * Mark the row's name cell <th scope="row">, and use `num` on number cells.
 *
 * When the box is narrower than `minWidth` the table scrolls sideways, the
 * first column stays put (if it takes less than half the box), and a fade on
 * the right edge shows there is more.
 *
 *   <Table minWidth={660}><thead>...</thead><tbody>...</tbody></Table>
 */
export function Table({ minWidth, pinFirst = true, className, children, style, ...rest }: TableProps) {
  const scroller = useRef<HTMLDivElement>(null);
  const table = useRef<HTMLTableElement>(null);
  const edges = useScrollEdges(scroller);
  const overflows = edges.left || edges.right;
  // A pinned column as wide as the box would hide every other column.
  const [narrowFirst, setNarrowFirst] = useState(false);
  useEffect(() => {
    if (!pinFirst || !overflows) return;
    const first = table.current?.rows[0]?.cells[0];
    const box = scroller.current?.clientWidth ?? 0;
    setNarrowFirst(!!first && box > 0 && first.offsetWidth <= box * 0.5);
  }, [pinFirst, overflows, edges]);
  const pinned = pinFirst && overflows && narrowFirst;
  return (
    <div className="relative">
      <div ref={scroller} className="overflow-x-auto">
        <table
          ref={table}
          className={clsx('fm-table', pinned && 'fm-table-pin', className)}
          style={{ minWidth, ...style }}
          {...rest}
        >
          {children}
        </table>
      </div>
      <ScrollFade left={!pinned && edges.left} right={edges.right} />
    </div>
  );
}

/** Classes for a right-aligned mono number cell: <td className={num}>1,050</td>. */
export const num = 'text-right font-mono tabular-nums';

/** Classes for a mono cell that is not right-aligned (file names, ids). */
export const mono = 'font-mono';
