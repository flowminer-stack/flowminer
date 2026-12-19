import { useCallback, useEffect, useState } from 'react';
import { Link } from 'react-router-dom';
import { RefreshCw, PackageOpen, Save, ArrowRight } from 'lucide-react';
import { Button, EmptyState, Table, mono } from '@/components/ui';
import { Callout } from '@/components/patterns';
import { MiniStats } from './MiniStats';
import { ocel } from '@/api/client';
import { useWriteLock } from '@/store/authStore';
import type { ObjectAttributesResponse, StateAwareResponse } from '@/types';

// ─── State-Aware OCPM Panel ───────────────────────────────────────────────────

export default function StateAwarePanel({ ocelId, objectTypes }: { ocelId: string; objectTypes: string[] }) {
  const [stateColumn, setStateColumn] = useState('');
  const [objectType, setObjectType] = useState('');
  const [data, setData] = useState<StateAwareResponse | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [unavailable, setUnavailable] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);
  const [savedId, setSavedId] = useState<string | null>(null);
  const lock = useWriteLock();
  const [attrs, setAttrs] = useState<ObjectAttributesResponse | null>(null);
  const [attrsLoading, setAttrsLoading] = useState(false);

  // The attributes of the chosen type, most state-like first. The first one
  // that changes over time is picked for the user.
  useEffect(() => {
    let live = true;
    setAttrsLoading(true);
    ocel.getObjectAttributes(ocelId, objectType || undefined)
      .then((d) => {
        if (!live) return;
        setAttrs(d);
        setStateColumn((cur) =>
          d.attributes.some((a) => a.name === cur) ? cur : (d.attributes.find((a) => a.changes > 0)?.name ?? ''),
        );
      })
      .catch(() => { if (live) setAttrs(null); })
      .finally(() => { if (live) setAttrsLoading(false); });
    return () => { live = false; };
  }, [ocelId, objectType]);
  const chosenAttr = attrs?.attributes.find((a) => a.name === stateColumn);

  // Computes the enrichment and shows it. Nothing is written.
  const run = useCallback(() => {
    const col = stateColumn.trim();
    if (!col) return;
    setLoading(true);
    setError(null);
    setUnavailable(null);
    setData(null);
    setSavedId(null);
    ocel.getStateAware(ocelId, col, objectType || undefined)
      .then((d) => setData(d))
      .catch((e) => {
        const status = e?.response?.status;
        const detail = e?.response?.data?.detail;
        if (status === 501) {
          setUnavailable(detail ?? 'State-aware OCPM is not available in this environment.');
        } else {
          setError(detail ?? e.message ?? 'Request failed');
        }
      })
      .finally(() => setLoading(false));
  }, [ocelId, stateColumn, objectType]);

  // Saves the enriched log as a separate OCEL log in the same project. The
  // log on this page stays as uploaded; saving again updates the same copy.
  const save = useCallback(() => {
    const col = stateColumn.trim();
    if (!col) return;
    setSaving(true);
    setError(null);
    ocel.getStateAware(ocelId, col, objectType || undefined, true)
      .then((d) => {
        setData(d);
        setSavedId(d.derived_ocel_id ?? null);
      })
      .catch((e) => setError(e?.response?.data?.detail ?? e.message ?? 'Request failed'))
      .finally(() => setSaving(false));
  }, [ocelId, stateColumn, objectType]);

  return (
    <div className="flex flex-col gap-4">
      <p className="m-0 text-[13px] text-fg-secondary">
        Turns every change of an object attribute into its own event, and tags each existing event with the state its
        objects were in. You can then follow an object's lifecycle on a standard OCEL 2.0 log. Method from Kretzschmann,
        Berti and van der Aalst (EDOC 2025).
      </p>

      <div className="flex flex-wrap items-end gap-3 rounded-[10px] border border-line bg-surface-1 p-3.5">
        <label className="flex min-w-[160px] flex-1 flex-col gap-1">
          <span className="text-[12px] font-medium text-fg-secondary">Object type</span>
          <select value={objectType} onChange={(e) => setObjectType(e.target.value)} className="input">
            <option value="">All object types</option>
            {objectTypes.map((t) => (
              <option key={t} value={t}>{t}</option>
            ))}
          </select>
          <span className="text-[11px] text-fg-muted">
            {attrs ? `${attrs.object_count.toLocaleString()} objects` : 'Whose states to follow.'}
          </span>
        </label>
        <label className="flex min-w-[200px] flex-1 flex-col gap-1">
          <span className="text-[12px] font-medium text-fg-secondary">State attribute</span>
          <select
            value={stateColumn}
            onChange={(e) => setStateColumn(e.target.value)}
            disabled={attrsLoading || !attrs?.attributes.length}
            className="input"
          >
            {!attrs?.attributes.length && <option value="">{attrsLoading ? 'Loading attributes…' : 'No object attributes'}</option>}
            {attrs?.attributes.map((a) => (
              <option key={a.name} value={a.name}>
                {a.name} ({a.distinct_values} {a.distinct_values === 1 ? 'value' : 'values'}
                {a.changes > 0 ? `, ${a.changes.toLocaleString()} changes` : ', never changes'})
              </option>
            ))}
          </select>
          <span className="truncate text-[11px] text-fg-muted" title={chosenAttr?.top_values.map((v) => `${v.value}: ${v.count}`).join(', ')}>
            {chosenAttr
              ? chosenAttr.top_values.slice(0, 4).map((v) => `${v.value} (${v.count.toLocaleString()})`).join(', ')
              : 'The object attribute that holds the state.'}
          </span>
        </label>
        <Button
          variant="primary"
          onClick={run}
          disabled={loading || !stateColumn.trim()}
          icon={loading ? <RefreshCw size={14} className="animate-spin" /> : undefined}
          className="mb-[18px]"
        >
          {loading ? 'Working…' : 'Preview states'}
        </Button>
      </div>
      <p className="-mt-2 m-0 text-[12px] text-fg-muted">
        The preview changes nothing. Saving writes the result as a new OCEL log in this project and leaves this log as
        it is.
      </p>

      {unavailable && <EmptyState icon={PackageOpen} title="Not available here" description={unavailable} />}
      {error && <Callout tone="warning">{error}</Callout>}

      {data && (
        <div className="flex flex-col gap-4">
          <MiniStats
            items={[
              { label: 'New events', value: data.new_events_count.toLocaleString() },
              { label: 'Tagged events', value: data.annotated_events.toLocaleString() },
              { label: 'Transitions', value: data.state_transitions.length.toLocaleString() },
              { label: 'Types with states', value: Object.keys(data.distinct_states).length.toLocaleString() },
            ]}
          />

          {data.note && <p className="m-0 text-[12px] text-fg-muted">{data.note}</p>}

          {data.new_events_count > 0 && (
            <div className="flex flex-wrap items-center gap-3">
              <Button
                variant="secondary"
                size="sm"
                onClick={save}
                disabled={saving || !!lock}
                title={lock ?? undefined}
                icon={saving ? <RefreshCw size={13} className="animate-spin" /> : <Save size={13} />}
              >
                {savedId ? 'Save again' : 'Save as a new OCEL log'}
              </Button>
              {savedId && (
                <Link to={`/ocpm/${savedId}`} className="flex items-center gap-1 text-[13px] font-medium text-accent-strong hover:underline">
                  Open the new log <ArrowRight size={13} aria-hidden />
                </Link>
              )}
            </div>
          )}

          {Object.keys(data.distinct_states).length > 0 && (
            <div>
              <h3 className="m-0 mb-2 text-[13px] font-medium text-fg">States per object type</h3>
              <div className="grid gap-2 sm:grid-cols-2">
                {Object.entries(data.distinct_states).map(([type, states]) => (
                  <div key={type} className="rounded-[10px] border border-line bg-surface-1 px-3 py-2.5">
                    <p className="m-0 truncate text-[13px] font-medium text-fg" title={type}>{type}</p>
                    <div className="mt-1.5 flex flex-wrap gap-1">
                      {states.map((st) => (
                        <span key={st} className="max-w-[140px] truncate rounded-[5px] bg-tint px-1.5 py-0.5 text-[11px] text-fg-secondary" title={st}>
                          {st}
                        </span>
                      ))}
                    </div>
                  </div>
                ))}
              </div>
            </div>
          )}

          {data.state_transitions.length > 0 && (
            <div>
              <h3 className="m-0 mb-2 text-[13px] font-medium text-fg">
                State changes
                {data.state_transitions.length > 50 && (
                  <span className="font-normal text-fg-muted"> · first 50 of {data.state_transitions.length.toLocaleString()}</span>
                )}
              </h3>
              <Table minWidth={720}>
                <thead>
                  <tr>
                    <th scope="col">Object</th>
                    <th scope="col">Type</th>
                    <th scope="col">From</th>
                    <th scope="col">To</th>
                    <th scope="col">Activity</th>
                    <th scope="col">Time</th>
                  </tr>
                </thead>
                <tbody>
                  {data.state_transitions.slice(0, 50).map((t, i) => (
                    <tr key={i}>
                      <th scope="row" className={`${mono} max-w-[140px] truncate`} title={t.oid}>{t.oid}</th>
                      <td className="whitespace-nowrap">{t.object_type}</td>
                      <td className="whitespace-nowrap text-fg-muted">{t.from_state ?? '-'}</td>
                      <td className="whitespace-nowrap font-medium text-fg">{t.to_state}</td>
                      <td className="whitespace-nowrap">{t.activity}</td>
                      <td className={`${mono} whitespace-nowrap`}>{t.timestamp.slice(0, 19).replace('T', ' ')}</td>
                    </tr>
                  ))}
                </tbody>
              </Table>
            </div>
          )}
        </div>
      )}
    </div>
  );
}
