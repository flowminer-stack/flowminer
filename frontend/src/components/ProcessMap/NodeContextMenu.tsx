import { useEffect, useRef } from 'react';
import { Filter, FilterX, Target, Info, Grid3x3 } from 'lucide-react';
import type { ProcessNode } from '@/types';
import { plural } from '@/utils/format';

// Right-click context menu (Signavio / UiPath). Rendered as a floating
// overlay positioned at the click pixel coordinates. The parent hands
// it `node` and dismisses it by setting state to null.

interface NodeContextMenuProps {
  node: ProcessNode;
  pos: { x: number; y: number };
  onClose: () => void;
  onIncludeActivity: (activity: string) => void;
  onExcludeActivity: (activity: string) => void;
  onFocusActivity: (activity: string) => void;
  onShowDetails: (node: ProcessNode) => void;
  onShowTreemap?: (activity: string) => void;
}

export default function NodeContextMenu({
  node,
  pos,
  onClose,
  onIncludeActivity,
  onExcludeActivity,
  onFocusActivity,
  onShowDetails,
  onShowTreemap,
}: NodeContextMenuProps) {
  const ref = useRef<HTMLDivElement>(null);

  // Close on outside click / Escape.
  useEffect(() => {
    const handleClick = (e: MouseEvent) => {
      if (ref.current && !ref.current.contains(e.target as Node)) onClose();
    };
    const handleKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape') onClose();
    };
    document.addEventListener('mousedown', handleClick);
    document.addEventListener('keydown', handleKey);
    return () => {
      document.removeEventListener('mousedown', handleClick);
      document.removeEventListener('keydown', handleKey);
    };
  }, [onClose]);

  const item = (
    icon: React.ReactNode,
    label: string,
    onClick: () => void,
    danger = false,
  ) => (
    <button
      type="button"
      onClick={() => {
        onClick();
        onClose();
      }}
      role="menuitem"
      className={`flex w-full items-center gap-2 px-3 py-1.5 text-left text-[13px] transition-colors hover:bg-tint ${
        danger ? 'text-danger hover:text-danger' : 'text-fg hover:text-fg'
      }`}
    >
      <span className="text-fg-muted">{icon}</span>
      {label}
    </button>
  );

  return (
    <div
      ref={ref}
      role="menu"
      aria-label={`Actions for ${node.label}`}
      className="fixed z-50 w-64 overflow-hidden rounded-xl border border-line bg-surface-2 shadow-lg"
      style={{ left: pos.x, top: pos.y }}
    >
      <div className="border-b border-line-divider px-3 py-2">
        <p className="truncate text-[13px] font-medium text-fg" title={node.label}>
          {node.label}
        </p>
        <p className="text-[12px] text-fg-muted">
          {plural(node.frequency, 'event')}
        </p>
      </div>
      <div className="py-1">
        {item(
          <Filter size={13} />,
          'Include cases with this activity',
          () => onIncludeActivity(node.label),
        )}
        {item(
          <FilterX size={13} />,
          'Exclude cases with this activity',
          () => onExcludeActivity(node.label),
        )}
        {item(
          <Target size={13} />,
          'Make this the start of analysis',
          () => onFocusActivity(node.label),
        )}
        {onShowTreemap &&
          item(
            <Grid3x3 size={13} />,
            'Break down by attribute',
            () => onShowTreemap(node.label),
          )}
        {item(<Info size={13} />, 'View activity details', () => onShowDetails(node))}
      </div>
    </div>
  );
}
