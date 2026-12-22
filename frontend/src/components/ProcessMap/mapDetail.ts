import type { ProcessEdge, ProcessNode } from '@/types';
import { pickFlow, shownEdges, type FlowSelection, type PickOptions } from './flowLayout';

/**
 * What the process map shows at a detail level. The page uses the same
 * function for its counts and the "hidden at this detail" line, so they
 * always match the canvas.
 */
export function graphAtDetail(
  nodes: ProcessNode[],
  edges: ProcessEdge[],
  level: number,
  options?: PickOptions,
): { nodes: ProcessNode[]; edges: ProcessEdge[]; selection: FlowSelection } {
  const selection = pickFlow(nodes, edges, level, options);
  return { nodes: selection.nodes, edges: shownEdges(selection, edges), selection };
}
