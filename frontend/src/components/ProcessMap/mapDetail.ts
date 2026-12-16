import { simplifyGraph } from '@/utils/simplifyGraph';
import type { ProcessEdge, ProcessNode } from '@/types';
import { detailLevels } from './mapControlsConfig';

/**
 * What the process map shows at a detail level: rare activities dropped,
 * then the busiest paths kept (see detailLevels). The page uses the same
 * function for its counts and the "hidden at this detail" line, so they
 * always match the canvas.
 */
export function graphAtDetail(
  nodes: ProcessNode[],
  edges: ProcessEdge[],
  level: number,
): { nodes: ProcessNode[]; edges: ProcessEdge[] } {
  const d = detailLevels[Math.max(0, Math.min(detailLevels.length - 1, level))];
  if (nodes.length === 0) return { nodes, edges };

  let keptNodes = nodes;
  if (d.minNodeShare > 0) {
    const maxFreq = Math.max(...nodes.map((n) => n.frequency));
    const cutoff = maxFreq * d.minNodeShare;
    keptNodes = nodes.filter((n) => n.frequency >= cutoff);
  }
  const ids = new Set(keptNodes.map((n) => n.id));
  const keptEdges = keptNodes.length === nodes.length ? edges : edges.filter((e) => ids.has(e.source) && ids.has(e.target));

  const maxEdges = Math.min(d.maxEdges, Math.max(1, Math.ceil(d.edgeShare * edges.length)));
  return simplifyGraph(keptNodes, keptEdges, { maxEdges });
}
