// Shortcut label for the command palette, shown in the header trigger and
// the sidebar. CommandPalette binds both Cmd+K and Ctrl+K; this only picks
// the label that matches the user's platform.
const isMac = typeof navigator !== 'undefined' && /Mac|iPhone|iPad|iPod/.test(navigator.platform);

export const PALETTE_SHORTCUT_LABEL = isMac ? '⌘K' : 'Ctrl K';
