import { useEffect, useRef, useState } from 'react';
import { controlClasses } from '@/components/ui';
import { ChevronDown, Check } from 'lucide-react';
import clsx from 'clsx';

// ─── Multi-select dropdown ────────────────────────────────────────────────────

export default function MultiSelect({
  options,
  selected,
  onChange,
  placeholder,
  disabled,
}: {
  options: string[];
  selected: string[];
  onChange: (vals: string[]) => void;
  placeholder: string;
  disabled?: boolean;
}) {
  const [open, setOpen] = useState(false);
  const ref = useRef<HTMLDivElement>(null);

  useEffect(() => {
    const handler = (e: MouseEvent) => {
      if (ref.current && !ref.current.contains(e.target as Node)) setOpen(false);
    };
    document.addEventListener('mousedown', handler);
    return () => document.removeEventListener('mousedown', handler);
  }, []);

  const toggle = (val: string) => {
    onChange(
      selected.includes(val)
        ? selected.filter((v) => v !== val)
        : [...selected, val],
    );
  };

  return (
    <div className="relative" ref={ref}>
      <button
        type="button"
        onClick={() => setOpen((o) => !o)}
        className={controlClasses({ className: 'flex items-center justify-between text-left' })}
        disabled={disabled}
        aria-expanded={open}
      >
        <span className={clsx('truncate', selected.length === 0 ? 'text-fg-muted' : 'text-fg')}>
          {selected.length === 0
            ? placeholder
            : `${selected.length} column${selected.length > 1 ? 's' : ''} selected`}
        </span>
        <ChevronDown size={13} className={clsx('ml-2 shrink-0 text-fg-muted transition-transform', open && 'rotate-180')} />
      </button>
      {open && (
        <div className="absolute left-0 top-full z-50 mt-1 max-h-60 w-full animate-fade-in overflow-y-auto rounded-[10px] border border-line bg-surface-1 py-1 shadow-lg">
          {options.length === 0 ? (
            <p className="px-3 py-2 text-[12px] text-fg-muted">This log has no columns to pick.</p>
          ) : (
            options.map((opt) => (
              <button
                key={opt}
                type="button"
                onClick={() => toggle(opt)}
                role="menuitemcheckbox"
                aria-checked={selected.includes(opt)}
                className="flex w-full items-center gap-2 px-3 py-1.5 text-[13px] text-fg-secondary hover:bg-surface-3 hover:text-fg"
              >
                <div className={clsx(
                  'flex h-3.5 w-3.5 shrink-0 items-center justify-center rounded border',
                  selected.includes(opt) ? 'border-ink bg-ink' : 'border-line-strong',
                )}>
                  {selected.includes(opt) && <Check size={9} className="text-ink-fg" />}
                </div>
                {opt}
              </button>
            ))
          )}
        </div>
      )}
    </div>
  );
}
