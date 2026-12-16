import { AlertCircle } from 'lucide-react';

/** A plain error line inside the connection flow. */
export function FlowError({ message, title }: { message: string; title?: string }) {
  return (
    <div role="alert" className="flex items-start gap-2.5 rounded-xl border border-accent/30 bg-accent-soft px-4 py-3 text-[13.5px] leading-normal text-accent-strong">
      <AlertCircle size={16} className="mt-0.5 shrink-0" aria-hidden />
      <span>
        {title && <b className="font-semibold">{title} </b>}
        {message}
      </span>
    </div>
  );
}
