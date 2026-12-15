import { useEffect } from 'react';

export function useKeyboardShortcuts() {
  useEffect(() => {
    function handler(e: KeyboardEvent) {
      // Skip if typing in an input
      const tag = (e.target as HTMLElement).tagName;
      if (tag === 'INPUT' || tag === 'TEXTAREA' || tag === 'SELECT') return;

      // "/" and Cmd/Ctrl+K are bound by CommandPalette, which owns search.
      if (e.key === '?' && !e.ctrlKey && !e.metaKey) {
        document.dispatchEvent(new CustomEvent('show-shortcuts'));
      }
    }
    document.addEventListener('keydown', handler);
    return () => document.removeEventListener('keydown', handler);
  }, []);
}
