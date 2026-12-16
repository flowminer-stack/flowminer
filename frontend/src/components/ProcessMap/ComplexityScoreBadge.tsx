import React from 'react';
import HintTooltip from '@/components/common/Tooltip';

export interface ComplexityScoreBadgeProps {
  activityCount: number;
  edgeCount: number;
  gatewayCount?: number;
}

function computeScore(nodes: number, edges: number, gateways: number): number {
  const activityPenalty = Math.max(0, (nodes - 30) * 1.5);
  const edgePenalty = Math.max(0, (edges - 50) * 0.8);
  const gatewayPenalty = Math.max(0, (gateways - 10) * 2);
  return Math.max(0, Math.round(100 - activityPenalty - edgePenalty - gatewayPenalty));
}

const TOOLTIP_TEXT =
  'Comprehensibility score (0-100) derived from activity count, edge density, and gateway count. Process models above ~30 activities, ~50 edges, or ~10 gateways become harder to read (Reijers and Mendling, process model comprehensibility research). Lower the detail level to simplify the map.';

const ComplexityScoreBadge: React.FC<ComplexityScoreBadgeProps> = ({
  activityCount,
  edgeCount,
  gatewayCount,
}) => {
  // If gatewayCount is not provided, skip gateway penalty (treat as 0)
  const gateways = gatewayCount ?? 0;
  const score = computeScore(activityCount, edgeCount, gateways);
  // An empty map has nothing to read, so it gets no grade.
  if (activityCount === 0) return null;

  // A neutral chip. Grading the user's own map in red on a normal log reads as
  // an error. The tooltip says what would raise the number (U-072).
  return (
    <HintTooltip text={TOOLTIP_TEXT}>
      <span className="inline-flex items-center gap-1 rounded-full border border-line bg-tint px-2 py-1 text-fg-secondary">
        <span className="text-[11px] font-semibold tabular-nums">
          Readability {score}/100
        </span>
      </span>
    </HintTooltip>
  );
};

export default ComplexityScoreBadge;
