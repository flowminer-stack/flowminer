import { useEffect, useState } from 'react';
import { create } from 'zustand';
import { Button, Dialog, Input, Textarea } from '@/components/ui';

/* ── Imperative confirm/prompt dialogs ────────────────────────────────────
 * Drop-in replacement for window.confirm / window.prompt: styled, themed,
 * Esc/Enter-aware, and awaitable from any event handler:
 *
 *   if (!(await confirmDialog({ title: 'Delete project?', danger: true }))) return;
 *
 *   const v = await promptDialog({ title: 'Snapshot', fields: [{ key: 'name', label: 'Name', required: true }] });
 *   if (!v) return;            // cancelled
 *   createSnapshot(v.name);
 *
 * The host component is mounted once by Layout; calls from anywhere resolve
 * through a tiny zustand store.
 */

export interface PromptField {
  key: string;
  label: string;
  placeholder?: string;
  required?: boolean;
  initialValue?: string;
  multiline?: boolean;
}

interface DialogOptions {
  title: string;
  message?: string;
  confirmLabel?: string;
  cancelLabel?: string;
  /** Destructive styling: the soft red confirm button. */
  danger?: boolean;
  fields?: PromptField[];
}

interface PendingDialog {
  opts: DialogOptions;
  resolve: (result: Record<string, string> | null) => void;
}

interface ConfirmStore {
  pending: PendingDialog | null;
  open: (p: PendingDialog) => void;
  settle: (result: Record<string, string> | null) => void;
}

const useConfirmStore = create<ConfirmStore>((set, get) => ({
  pending: null,
  open: (p) => {
    // A second dialog while one is open cancels the first (shouldn't happen
    // in practice, but never leave a promise hanging).
    get().pending?.resolve(null);
    set({ pending: p });
  },
  settle: (result) => {
    get().pending?.resolve(result);
    set({ pending: null });
  },
}));

/** window.confirm replacement. Resolves true when the user confirms. */
export function confirmDialog(opts: Omit<DialogOptions, 'fields'>): Promise<boolean> {
  return new Promise((resolve) =>
    useConfirmStore.getState().open({ opts, resolve: (r) => resolve(r !== null) }),
  );
}

/** window.prompt replacement. Resolves the field values, or null on cancel. */
export function promptDialog(
  opts: DialogOptions & { fields: PromptField[] },
): Promise<Record<string, string> | null> {
  return new Promise((resolve) => useConfirmStore.getState().open({ opts, resolve }));
}

export default function ConfirmDialogHost() {
  const pending = useConfirmStore((s) => s.pending);
  const settle = useConfirmStore((s) => s.settle);
  const [values, setValues] = useState<Record<string, string>>({});
  const opts = pending?.opts;

  useEffect(() => {
    if (!pending) return;
    const init: Record<string, string> = {};
    for (const f of pending.opts.fields ?? []) init[f.key] = f.initialValue ?? '';
    setValues(init);
  }, [pending]);

  const fields = opts?.fields ?? [];
  const requiredMissing = fields.some((f) => f.required && !(values[f.key] ?? '').trim());
  const submit = () => {
    if (requiredMissing) return;
    settle(fields.length > 0 ? values : {});
  };
  const set = (key: string, v: string) => setValues((prev) => ({ ...prev, [key]: v }));

  return (
    <Dialog
      open={!!pending}
      onClose={() => settle(null)}
      title={opts?.title}
      description={opts?.message}
      size="sm"
      footer={
        <>
          <Button onClick={() => settle(null)}>{opts?.cancelLabel ?? 'Cancel'}</Button>
          <Button
            variant={opts?.danger ? 'danger' : 'primary'}
            onClick={submit}
            disabled={requiredMissing}
            title={requiredMissing ? 'Fill in the required fields first' : undefined}
            // With no fields the confirm button is the natural first focus.
            autoFocus={fields.length === 0}
          >
            {opts?.confirmLabel ?? (opts?.danger ? 'Delete' : 'Confirm')}
          </Button>
        </>
      }
    >
      {fields.length > 0 && (
        <form
          className="flex flex-col gap-3"
          onSubmit={(e) => {
            e.preventDefault();
            submit();
          }}
        >
          {fields.map((f) =>
            f.multiline ? (
              <Textarea
                key={f.key}
                label={f.label}
                required={f.required}
                value={values[f.key] ?? ''}
                onChange={(e) => set(f.key, e.target.value)}
                placeholder={f.placeholder}
              />
            ) : (
              <Input
                key={f.key}
                label={f.label}
                required={f.required}
                value={values[f.key] ?? ''}
                onChange={(e) => set(f.key, e.target.value)}
                placeholder={f.placeholder}
              />
            ),
          )}
          {/* Enter in a single-line field submits. */}
          <button type="submit" hidden />
        </form>
      )}
    </Dialog>
  );
}
