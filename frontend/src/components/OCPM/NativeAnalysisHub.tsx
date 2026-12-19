import { useState } from 'react';
import {
  BarChart3,
  Network,
  Sparkles,
  Calendar,
  Share2,
  Timer,
  Workflow,
} from 'lucide-react';
import clsx from 'clsx';
import { Card, CardBody, CardHeader } from '@/components/ui';
import OCPetriNetPanel from './OCPetriNetPanel';
import OPeraPerformancePanel from './OPeraPerformancePanel';
import StateAwarePanel from './StateAwarePanel';
import ObjectGraphPanel from './ObjectGraphPanel';
import ObjectFeaturesPanel from './ObjectFeaturesPanel';
import TemporalSummaryPanel from './TemporalSummaryPanel';
import ConnectedComponentsPanel from './ConnectedComponentsPanel';

// ─── OCEL-Native Analysis Hub ─────────────────────────────────────────────────

interface NativeAnalysisItem {
  id: string;
  label: string;
  icon: React.ElementType;
  description: string;
}

const NATIVE_ANALYSIS_ITEMS: NativeAnalysisItem[] = [
  { id: 'oc-petri-net',  label: 'Activity coverage',    icon: Network,   description: 'Which activities each object type takes part in.' },
  { id: 'opera',         label: 'OPerA timing',         icon: Timer,     description: 'Where time goes at each activity: waiting for objects to arrive, and waiting for each other.' },
  { id: 'state-aware',   label: 'Object states',        icon: Workflow,  description: 'The states each object type moves through, and how often.' },
  { id: 'object-graph',  label: 'Object graph',         icon: Share2,    description: 'Which objects interact with or descend from which.' },
  { id: 'features',      label: 'Object features',      icon: Sparkles,  description: 'One row of numbers per object, with a CSV export.' },
  { id: 'temporal',      label: 'Over time',            icon: Calendar,  description: 'When events happen, by hour and by day.' },
  { id: 'components',    label: 'Connected components', icon: BarChart3, description: 'Groups of objects linked through shared events.' },
];

export default function NativeAnalysisHub({ ocelId, objectTypes }: { ocelId: string; objectTypes: string[] }) {
  const [selected, setSelected] = useState(NATIVE_ANALYSIS_ITEMS[0].id);
  const active = NATIVE_ANALYSIS_ITEMS.find((a) => a.id === selected) ?? NATIVE_ANALYSIS_ITEMS[0];

  return (
    <div className="flex flex-wrap items-start gap-3.5">
      <nav
        aria-label="Object-centric analyses"
        className="flex-[1_1_200px] overflow-hidden rounded-xl border border-line bg-surface-2 py-1.5 md:max-w-[220px]"
      >
        {NATIVE_ANALYSIS_ITEMS.map((item) => {
          const isActive = item.id === selected;
          return (
            <button
              key={item.id}
              type="button"
              onClick={() => setSelected(item.id)}
              aria-current={isActive ? 'page' : undefined}
              className={clsx(
                'flex w-full items-center gap-2.5 px-3.5 py-2 text-left text-[13px] transition-colors',
                isActive ? 'bg-tint font-medium text-fg' : 'text-fg-secondary hover:bg-surface-3 hover:text-fg',
              )}
            >
              <item.icon size={14} className={isActive ? 'text-fg' : 'text-fg-muted'} aria-hidden />
              {item.label}
            </button>
          );
        })}
      </nav>

      <Card aria-labelledby="ocpm-tool-h" className="min-h-[420px] min-w-0 flex-[4_1_560px]">
        <CardHeader id="ocpm-tool-h" title={active.label} subtitle={active.description} />
        <CardBody>
          {active.id === 'oc-petri-net'  && <OCPetriNetPanel key={ocelId} ocelId={ocelId} objectTypes={objectTypes} />}
          {active.id === 'opera'         && <OPeraPerformancePanel key={ocelId} ocelId={ocelId} />}
          {active.id === 'state-aware'   && <StateAwarePanel key={ocelId} ocelId={ocelId} objectTypes={objectTypes} />}
          {active.id === 'object-graph'  && <ObjectGraphPanel key={ocelId} ocelId={ocelId} objectTypes={objectTypes} />}
          {active.id === 'features'      && <ObjectFeaturesPanel key={ocelId} ocelId={ocelId} objectTypes={objectTypes} />}
          {active.id === 'temporal'      && <TemporalSummaryPanel key={ocelId} ocelId={ocelId} />}
          {active.id === 'components'    && <ConnectedComponentsPanel key={ocelId} ocelId={ocelId} />}
        </CardBody>
      </Card>
    </div>
  );
}
