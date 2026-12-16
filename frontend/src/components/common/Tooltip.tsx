import { useId } from 'react';

interface TooltipProps {
  text: string;
  children: React.ReactNode;
}

export default function Tooltip({ text, children }: TooltipProps) {
  const id = useId();
  return (
    <span className="relative group inline-flex items-center gap-1 cursor-help" aria-describedby={id}>
      {children}
      {/* Not in the layout until it shows. A hidden tooltip that is only
          transparent still counts toward the page width, and on a phone it
          made the page scroll sideways. */}
      <span
        id={id}
        role="tooltip"
        className="pointer-events-none absolute bottom-full left-1/2 z-50 mb-1.5 hidden w-max max-w-[250px] -translate-x-1/2 rounded-md bg-surface-4 px-2.5 py-1.5 text-[10px] text-fg-secondary shadow-lg group-hover:block group-focus-within:block"
      >
        {text}
      </span>
    </span>
  );
}
