import { useEffect, useState } from 'react';
import Modal from './Modal';
import { PALETTE_SHORTCUT_LABEL } from '@/components/Layout/paletteShortcut';

const shortcuts = [
  { keys: ['/', PALETTE_SHORTCUT_LABEL], description: 'Search pages, projects, logs and analyses' },
  { keys: ['Esc'], description: 'Close the open dialog or panel' },
  { keys: ['?'], description: 'Show this help' },
];

export default function ShortcutsModal() {
  const [open, setOpen] = useState(false);

  useEffect(() => {
    const handler = () => setOpen(true);
    document.addEventListener('show-shortcuts', handler);
    return () => document.removeEventListener('show-shortcuts', handler);
  }, []);

  return (
    <Modal isOpen={open} onClose={() => setOpen(false)} title="Keyboard shortcuts" size="sm">
      <table className="w-full">
        <caption className="sr-only">Keyboard shortcuts</caption>
        <tbody>
          {shortcuts.map((s, i) => (
            <tr key={s.description} className={i > 0 ? 'border-t border-line/40' : ''}>
              <td className="py-2 pr-4">
                <div className="flex items-center gap-1">
                  {s.keys.map((k) => (
                    <kbd
                      key={k}
                      className="rounded border border-line bg-surface-3 px-1.5 py-0.5 text-[11px] font-medium text-fg-secondary"
                    >
                      {k}
                    </kbd>
                  ))}
                </div>
              </td>
              <td className="py-2 text-[12px] text-fg-muted">{s.description}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </Modal>
  );
}
