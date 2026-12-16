import { type ReactNode, type TableHTMLAttributes } from 'react';
import clsx from 'clsx';

export interface TableProps extends TableHTMLAttributes<HTMLTableElement> {
  /** Below this width the table scrolls sideways instead of squashing. */
  minWidth?: number;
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
 *   <Table minWidth={660}><thead>...</thead><tbody>...</tbody></Table>
 */
export function Table({ minWidth, className, children, style, ...rest }: TableProps) {
  return (
    <div className="overflow-x-auto">
      <table className={clsx('fm-table', className)} style={{ minWidth, ...style }} {...rest}>
        {children}
      </table>
    </div>
  );
}

/** Classes for a right-aligned mono number cell: <td className={num}>1,050</td>. */
export const num = 'text-right font-mono tabular-nums';

/** Classes for a mono cell that is not right-aligned (file names, ids). */
export const mono = 'font-mono';
