import { useRef, useState } from 'react';
import { Check, Copy } from 'lucide-react';

/**
 * A read-only value with a copy button: invitation and reset links, a new
 * API key, an MFA secret. When the browser blocks the clipboard (plain http
 * on a non-local host), the value is selected so the user can copy it.
 */
export default function CopyField({ value, label, mono = true }: { value: string; label: string; mono?: boolean }) {
  const [copied, setCopied] = useState(false);
  const inputRef = useRef<HTMLInputElement>(null);

  const copy = async () => {
    try {
      await navigator.clipboard.writeText(value);
      setCopied(true);
      setTimeout(() => setCopied(false), 2000);
    } catch {
      inputRef.current?.select();
    }
  };

  return (
    <div className="flex items-center gap-2">
      <input
        ref={inputRef}
        readOnly
        value={value}
        aria-label={label}
        onFocus={(e) => e.currentTarget.select()}
        className={`input min-w-0 flex-1 text-[12px] ${mono ? 'font-mono' : ''}`}
      />
      <button type="button" onClick={copy} className="btn-secondary shrink-0" aria-label={`Copy ${label}`}>
        {copied ? <Check size={13} className="text-success" /> : <Copy size={13} />}
        {copied ? 'Copied' : 'Copy'}
      </button>
    </div>
  );
}
