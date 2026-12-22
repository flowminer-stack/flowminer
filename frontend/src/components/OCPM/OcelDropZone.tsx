import { useId, useRef, useState } from 'react';
import { UploadCloud, RefreshCw } from 'lucide-react';
import clsx from 'clsx';

// ─── File Drop Zone ───────────────────────────────────────────────────────────

export default function OcelDropZone({
  onFile,
  loading,
  lock,
}: {
  onFile: (file: File) => void;
  loading: boolean;
  /** Why uploads are off for this user, from useWriteLock. */
  lock?: string | null;
}) {
  const off = loading || !!lock;
  const lockId = useId();
  const [dragOver, setDragOver] = useState(false);
  const inputRef = useRef<HTMLInputElement>(null);

  const handleDrop = (e: React.DragEvent) => {
    e.preventDefault();
    setDragOver(false);
    if (off) return;
    const file = e.dataTransfer.files[0];
    if (file) onFile(file);
  };

  return (
    <div
      onDragOver={(e) => { e.preventDefault(); setDragOver(true); }}
      onDragLeave={() => setDragOver(false)}
      onDrop={handleDrop}
      onClick={() => !off && inputRef.current?.click()}
      onKeyDown={(e) => {
        if (!off && (e.key === 'Enter' || e.key === ' ')) {
          e.preventDefault();
          inputRef.current?.click();
        }
      }}
      role="button"
      // A locked zone stays focusable so keyboard users reach the reason below.
      tabIndex={loading ? -1 : 0}
      aria-disabled={off || undefined}
      aria-describedby={lock ? lockId : undefined}
      title={lock ?? undefined}
      className={clsx(
        'relative flex cursor-pointer flex-col items-center gap-3 rounded-[10px] border border-dashed p-8 text-center transition-colors',
        dragOver ? 'border-fg-muted bg-surface-3' : 'border-line-strong bg-surface-1 hover:bg-surface-3',
        off && 'cursor-not-allowed opacity-60 hover:bg-surface-1',
      )}
    >
      <input
        ref={inputRef}
        type="file"
        className="hidden"
        disabled={off}
        accept=".json,.jsonocel,.xml,.xmlocel,.sqlite,.db,.gz"
        onChange={(e) => {
          const file = e.target.files?.[0];
          if (file) onFile(file);
        }}
      />
      <div className="rounded-lg bg-tint p-2.5 text-fg-muted">
        {loading ? <RefreshCw size={22} className="animate-spin" /> : <UploadCloud size={22} />}
      </div>
      <div>
        <p className="m-0 text-[14px] font-medium text-fg">
          {loading ? 'Uploading the OCEL file…' : 'Drop an OCEL 2.0 file here'}
        </p>
        <p id={lockId} className="m-0 mt-1 text-[12px] text-fg-muted">
          {lock ?? 'or click to choose one'}
        </p>
      </div>
      <div className="flex flex-wrap justify-center gap-1.5">
        {['.json', '.jsonocel', '.xml', '.xmlocel', '.sqlite'].map((ext) => (
          <span key={ext} className="rounded-[5px] bg-tint px-1.5 py-0.5 font-mono text-[11px] text-fg-muted">
            {ext}
          </span>
        ))}
      </div>
    </div>
  );
}
