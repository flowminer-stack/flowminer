/** The FlowMiner mark: three nodes, the last one in the accent. */
export function Logo({ size = 24 }: { size?: number }) {
  return (
    <svg width={size} height={size} viewBox="0 0 26 26" fill="none" aria-hidden className="shrink-0">
      <path d="M5 19L13 7L21 19" className="stroke-fg" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" />
      <circle cx="5" cy="19" r="3.2" className="fill-fg" />
      <circle cx="13" cy="7" r="3.2" className="fill-fg" />
      <circle cx="21" cy="19" r="3.2" className="fill-accent" />
    </svg>
  );
}
