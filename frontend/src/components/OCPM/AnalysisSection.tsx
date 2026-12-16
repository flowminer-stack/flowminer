import { useEffect, useState } from 'react';
import { Card, CardBody, CardHeader } from '@/components/ui';
import { Callout } from '@/components/patterns';
import { ocel } from '@/api/client';
import LoadingSpinner from '@/components/common/LoadingSpinner';
import { getCached, setCached } from '@/store/analysisCache';
import type {
  ObjectInteractionsResponse,
  ObjectLifecycleResponse,
  ActivityObjectTypesResponse,
} from '@/types';
import ObjectInteractionsPanel from './ObjectInteractionsPanel';
import ObjectLifecyclePanel from './ObjectLifecyclePanel';
import ActivityObjectTypesPanel from './ActivityObjectTypesPanel';

// ─── Analysis Section ─────────────────────────────────────────────────────────

export default function AnalysisSection({
  ocelId,
  objectTypes,
}: {
  ocelId: string;
  objectTypes: string[];
}) {
  const cachedInt = getCached<ObjectInteractionsResponse>(ocelId, 'ocel_interactions');
  const cachedLc = getCached<ObjectLifecycleResponse>(ocelId, 'ocel_lifecycle');
  const cachedAct = getCached<ActivityObjectTypesResponse>(ocelId, 'ocel_activity_types');
  const allCached = !!(cachedInt && cachedLc && cachedAct);

  const [interactions, setInteractions] = useState<ObjectInteractionsResponse | null>(cachedInt);
  const [lifecycle, setLifecycle] = useState<ObjectLifecycleResponse | null>(cachedLc);
  const [activityTypes, setActivityTypes] = useState<ActivityObjectTypesResponse | null>(cachedAct);
  const [loading, setLoading] = useState(!allCached);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    const ci = getCached<ObjectInteractionsResponse>(ocelId, 'ocel_interactions');
    const cl = getCached<ObjectLifecycleResponse>(ocelId, 'ocel_lifecycle');
    const ca = getCached<ActivityObjectTypesResponse>(ocelId, 'ocel_activity_types');
    if (ci && cl && ca) {
      setInteractions(ci); setLifecycle(cl); setActivityTypes(ca);
      setLoading(false);
      return;
    }
    setLoading(true);
    setError(null);
    Promise.allSettled([
      ocel.getObjectInteractions(ocelId),
      ocel.getObjectLifecycle(ocelId),
      ocel.getActivityObjectTypes(ocelId),
    ]).then(([intRes, lcRes, actRes]) => {
      if (intRes.status === 'fulfilled') { setCached(ocelId, 'ocel_interactions', intRes.value); setInteractions(intRes.value); }
      if (lcRes.status === 'fulfilled') { setCached(ocelId, 'ocel_lifecycle', lcRes.value); setLifecycle(lcRes.value); }
      if (actRes.status === 'fulfilled') { setCached(ocelId, 'ocel_activity_types', actRes.value); setActivityTypes(actRes.value); }
      const anyFailed = [intRes, lcRes, actRes].some((r) => r.status === 'rejected');
      if (anyFailed && !interactions && !lifecycle && !activityTypes) {
        setError("Some of these analyses didn't load, so parts may be missing.");
      }
      setLoading(false);
    });
  }, [ocelId]); // eslint-disable-line react-hooks/exhaustive-deps

  if (loading) {
    return (
      <div className="flex items-center justify-center py-10">
        <LoadingSpinner size="md" text="Working out how objects relate…" />
      </div>
    );
  }

  return (
    <div className="flex flex-col gap-3.5">
      {error && <Callout tone="warning">{error}</Callout>}

      <Card aria-labelledby="ocpm-int-h">
        <CardHeader
          id="ocpm-int-h"
          title="Object interactions"
          subtitle="How often objects of two types take part in the same event."
        />
        <CardBody>
          {interactions ? (
            <ObjectInteractionsPanel data={interactions} objectTypes={objectTypes} />
          ) : (
            <p className="m-0 text-[13px] text-fg-muted">This analysis didn't load.</p>
          )}
        </CardBody>
      </Card>

      <Card aria-labelledby="ocpm-lc-h">
        <CardHeader
          id="ocpm-lc-h"
          title="Object lifecycles"
          subtitle="Per object type: how many there are, how long one lives, and the activities it goes through."
        />
        <CardBody>
          {lifecycle ? (
            <ObjectLifecyclePanel data={lifecycle} objectTypes={objectTypes} />
          ) : (
            <p className="m-0 text-[13px] text-fg-muted">This analysis didn't load.</p>
          )}
        </CardBody>
      </Card>

      <Card aria-labelledby="ocpm-act-h">
        <CardHeader
          id="ocpm-act-h"
          title="Objects per activity"
          subtitle="Average number of objects of each type in one event of the activity."
        />
        <CardBody>
          {activityTypes ? (
            <ActivityObjectTypesPanel data={activityTypes} objectTypes={objectTypes} />
          ) : (
            <p className="m-0 text-[13px] text-fg-muted">This analysis didn't load.</p>
          )}
        </CardBody>
      </Card>
    </div>
  );
}
