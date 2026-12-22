import { BarChart3, Command } from 'lucide-react';
import { buttonClasses } from '@/components/ui';
import { useUIStore } from '@/store';

// The palette registry is data only, in Layout/paletteRegistry.ts.
export {
  ANALYSIS_PALETTE_GROUPS,
  LOG_PAGES_GROUP,
  OCPM_GROUP,
  PROJECT_TOOLS_GROUP,
  analysisHintKey,
  analysisPath,
} from '@/components/Layout/paletteRegistry';
export type { AnalysisPaletteGroup, AnalysisPaletteItem } from '@/components/Layout/paletteRegistry';

/**
 * Visible trigger for the palette in the process-view toolbar. It opens the
 * one global command palette and does not render a modal itself.
 */
export function AnalysisPaletteButton({ className }: { className?: string }) {
  const openPalette = useUIStore((s) => s.openPalette);
  const isMac =
    typeof navigator !== 'undefined' && /Mac|iPhone|iPad|iPod/.test(navigator.platform);
  return (
    <button
      onClick={openPalette}
      className={buttonClasses({ size: 'sm', className })}
      title="Search analyses (/ or Ctrl+K, Cmd+K on Mac)"
      data-tour="analysis-palette"
    >
      <BarChart3 size={14} aria-hidden />
      Analyze
      <kbd className="ml-1 hidden items-center gap-0.5 rounded border border-line bg-surface-1 px-1 py-px text-[11px] font-medium text-fg-muted sm:inline-flex">
        {isMac ? <Command size={10} /> : 'Ctrl'}K
      </kbd>
    </button>
  );
}
