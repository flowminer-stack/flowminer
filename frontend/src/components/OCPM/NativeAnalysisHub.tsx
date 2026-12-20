import { useEffect, useState } from 'react';
import clsx from 'clsx';
import { Card, CardBody, CardHeader } from '@/components/ui';
import { OCPM_ANALYSES } from '@/components/AnalysisHub/catalogue';
import OCPetriNetPanel from './OCPetriNetPanel';
import OPeraPerformancePanel from './OPeraPerformancePanel';
import StateAwarePanel from './StateAwarePanel';
import ObjectGraphPanel from './ObjectGraphPanel';
import ObjectFeaturesPanel from './ObjectFeaturesPanel';
import TemporalSummaryPanel from './TemporalSummaryPanel';
import ConnectedComponentsPanel from './ConnectedComponentsPanel';

// The list and its copy come from the shared analysis taxonomy, so Ctrl K
// finds these by the same names.
const NATIVE_ANALYSIS_ITEMS = OCPM_ANALYSES.map((e) => ({ id: e.key, label: e.name, icon: e.icon, description: e.description, term: e.term }));

export default function NativeAnalysisHub({
  ocelId,
  objectTypes,
  initialId,
}: {
  ocelId: string;
  objectTypes: string[];
  /** The analysis to open first, from ?analysis=. */
  initialId?: string;
}) {
  const known = (id?: string) => !!id && NATIVE_ANALYSIS_ITEMS.some((a) => a.id === id);
  const [selected, setSelected] = useState(known(initialId) ? initialId! : NATIVE_ANALYSIS_ITEMS[0].id);
  useEffect(() => {
    if (known(initialId)) setSelected(initialId!);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [initialId]);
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
        <CardHeader id="ocpm-tool-h" title={active.label} subtitle={active.term ? `${active.description} Also known as ${active.term}.` : active.description} />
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
