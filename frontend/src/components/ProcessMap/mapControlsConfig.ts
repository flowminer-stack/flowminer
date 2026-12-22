export type Algorithm = 'dfg' | 'alpha' | 'heuristic' | 'inductive' | 'split_miner';

// ``help`` is a short "when to use this" hint surfaced as the button
// tooltip so users aren't left guessing which discovery algorithm fits
// their question (finding #15: spaghetti guidance).
export const algorithmOptions: { value: Algorithm; label: string; short: string; help: string }[] = [
  {
    value: 'dfg',
    label: 'Directly-Follows Graph',
    short: 'DFG',
    help: 'DFG — fastest, most literal. Shows every observed hand-off as a frequency/performance graph. Best for a first look and for spotting the busiest paths, but can look like spaghetti on noisy logs.',
  },
  {
    value: 'alpha',
    label: 'Alpha Miner',
    short: 'Alpha',
    help: 'Alpha Miner, classic Petri-net discovery. Good for clean, well-structured logs; struggles with noise, loops, and short cases. Dashed edges join activities the model runs in parallel.',
  },
  {
    value: 'heuristic',
    label: 'Heuristic Miner',
    short: 'Heuristic',
    help: 'Heuristics net (dependency threshold 0.5) drawn as activity-to-activity edges with their log counts. This is the same engine as the Split Miner option. The Noise slider hides edges below that share of the busiest edge; at 0% nothing is hidden.',
  },
  {
    value: 'inductive',
    label: 'Inductive Miner',
    short: 'Inductive',
    help: 'Inductive Miner, always returns a sound, block-structured model. Use the Noise slider to control how much infrequent behaviour is filtered. Dashed edges join activities the model runs in parallel.',
  },
  {
    value: 'split_miner',
    label: 'Split Miner',
    short: 'Split',
    help: 'Split Miner approximation. With start and end timestamps it marks overlapping activities as parallel; without them it is the heuristics net, with edges below 20% of the busiest one hidden.',
  },
];

/**
 * The map's detail slider. Each level keeps the busiest share of paths, up
 * to a cap so a large log stays readable, and drops activities that run far
 * less often than the busiest one. On a log with 16 activities and 115
 * paths, Medium shows about 12 activities and 18 paths, like the design.
 *
 * `value` is the old 0-100 complexity, kept for callers that still pass it.
 */
export interface DetailLevel {
  label: string;
  value: number;
  /** Share of paths to keep, ranked by how many cases take them. */
  edgeShare: number;
  /** Most paths to keep, whatever the share. */
  maxEdges: number;
  /** Drop activities that run less than this share of the busiest one. */
  minNodeShare: number;
}

export const detailLevels: DetailLevel[] = [
  { label: 'Simple', value: 20, edgeShare: 0.08, maxEdges: 14, minNodeShare: 0.1 },
  { label: 'Low', value: 40, edgeShare: 0.12, maxEdges: 22, minNodeShare: 0.07 },
  { label: 'Medium', value: 60, edgeShare: 0.16, maxEdges: 32, minNodeShare: 0.05 },
  { label: 'High', value: 80, edgeShare: 0.35, maxEdges: 70, minNodeShare: 0.02 },
  { label: 'Full', value: 100, edgeShare: 1, maxEdges: Infinity, minNodeShare: 0 },
];

/** The level the map opens on. */
export const DEFAULT_DETAIL = 2;
