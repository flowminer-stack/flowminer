import { useEffect, useMemo, useState } from 'react';
import { Link, useLocation, useNavigate, useParams } from 'react-router-dom';
import clsx from 'clsx';
import { connectors as connectorsApi } from '@/api/client';
import type { ConnectorTypeId, PreviewResult } from '@/types';
import { Button, ButtonLink, LockNote } from '@/components/ui';
import { Callout } from '@/components/patterns';
import LoadingSpinner from '@/components/common/LoadingSpinner';
import { useCanWrite } from '@/store';
import { apiErrorMessage } from '@/utils/apiError';
import ColumnMapper, {
  EMPTY_MAPPING,
  MAPPING_NOTE_BAD,
  MAPPING_NOTE_OK,
  ReviewWord,
  fromMappingKeys,
  mappingProblem,
  toMappingKeys,
  valueFromGuesses,
  type MapperValue,
} from '@/components/ColumnMapper/ColumnMapper';
import { FOOT_BTN, StepList, WizardFooter, WizardShell } from '../WizardShell';
import { dataPath, nextStep, prevStep, stepPath, useFlowData } from './useFlowData';
import { FlowError } from './FlowError';
import { ReplaceLogNotice, type SourceChange } from './ReplaceLogNotice';
import { useWriteLock } from '@/store/authStore';

// Step 4, ConnMap: the shared column mapper, fed by the backend's preview
// and role guesses. The mapping is saved as the connector's column_mapping.

export function previewRecords(p: PreviewResult | null): Record<string, unknown>[] {
  if (!p) return [];
  const names = p.columns.map((c) => c.name);
  return p.rows.map((r) => Object.fromEntries(names.map((n, i) => [n, r[i]])));
}

export default function MapStep() {
  const { projectId = '', type = '', connectorId = '' } = useParams();
  const location = useLocation();
  const navigate = useNavigate();
  const canWrite = useCanWrite();
  const writeLock = useWriteLock();
  const flow = useFlowData(projectId, type, connectorId);
  const { project, connector, steps } = flow;
  const ctype = type as ConnectorTypeId;

  const navState = location.state as { preview?: PreviewResult; change?: SourceChange | null } | null;
  const passed = navState?.preview ?? null;
  const [preview, setPreview] = useState<PreviewResult | null>(passed);
  const [value, setValue] = useState<MapperValue>(EMPTY_MAPPING);
  const [error, setError] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);
  const [ready, setReady] = useState(false);

  // Read the first rows again unless the pick step handed them over.
  useEffect(() => {
    if (!connector || ready) return;
    const start = (p: PreviewResult) => {
      const cols = p.columns.map((c) => c.name);
      const saved = fromMappingKeys(connector.column_mapping);
      const savedOk = !mappingProblem(saved) && [saved.case, saved.activity, saved.timestamp].every((c) => cols.includes(c));
      setValue(savedOk ? saved : valueFromGuesses(p.roles, cols));
      setReady(true);
    };
    if (passed) {
      start(passed);
      return;
    }
    const table = typeof connector.config.table === 'string' ? connector.config.table : null;
    const query = typeof connector.config.query === 'string' ? connector.config.query : null;
    connectorsApi
      .preview({ project_id: projectId, connector_type: ctype, config: {}, connector_id: connector.id, table: query ? null : table, query, limit: 20 })
      .then((p) => {
        setPreview(p);
        if (p.error) setError(p.error);
        start(p);
      })
      .catch((e) => setError(apiErrorMessage(e, 'Could not read the first rows.')));
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [connector]);

  const columns = useMemo(() => preview?.columns.map((c) => c.name) ?? [], [preview]);
  const rows = useMemo(() => previewRecords(preview), [preview]);
  const problem = mappingProblem(value);
  const resync = !!connector?.last_sync;

  // Changing the table, query or mapping of a source that already filled a
  // log makes the next sync start over (the backend clears last_sync), so
  // the log's rows are replaced. Say so, and say it on the button.
  const hasLog = (connector?.event_log?.total_cases ?? 0) > 0;
  const savedMapping = fromMappingKeys(connector?.column_mapping);
  const mappingChanged = ready && (Object.keys(savedMapping) as (keyof MapperValue)[]).some((k) => savedMapping[k] !== value[k]);
  let change: SourceChange | null = null;
  if (hasLog) {
    if (navState?.change) change = navState.change;
    else if (mappingChanged) change = 'mapping';
    else if (!resync) change = 'settings';
  }

  const save = async () => {
    if (!connector || problem) return;
    setSaving(true);
    try {
      await connectorsApi.update(connector.id, { column_mapping: toMappingKeys(value) });
      navigate(stepPath(projectId, ctype, connector.id, nextStep(steps, 'map')));
    } catch (e) {
      setError(apiErrorMessage(e, 'Could not save the mapping.'));
      setSaving(false);
    }
  };

  return (
    <WizardShell
      projectName={project?.name}
      closeTo={dataPath(projectId)}
      stepList={<StepList steps={steps} current="map" />}
      footer={
        <WizardFooter
          back={
            <Link
              to={stepPath(projectId, ctype, connectorId, prevStep(steps, 'map'))}
              className={clsx('inline-flex items-center border border-line-strong bg-surface-2 text-fg no-underline hover:bg-surface-3', FOOT_BTN)}
            >
              Back
            </Link>
          }
          note={problem ? MAPPING_NOTE_BAD : MAPPING_NOTE_OK}
        >
          <Button variant="primary" className={FOOT_BTN} lockReason={writeLock} disabled={!canWrite || !ready || !!problem || saving} onClick={save}>
            {saving ? 'Saving…' : change ? 'Replace the log and sync' : resync ? 'Save and sync again' : 'Start first sync'}
          </Button>
        </WizardFooter>
      }
    >
      <div className="mx-auto flex max-w-[1160px] flex-col gap-4">
        <div className="flex flex-col gap-1">
          <h1 className="m-0 text-[24px] font-semibold tracking-[-0.02em]">Tell us what each column means</h1>
          <span className="text-[14px] text-fg-secondary">
            We've guessed from the data. Check anything marked <ReviewWord />; the preview updates as you change it.
          </span>
        </div>
        <LockNote reason={writeLock} />
        {flow.entry?.supports_discovery && canWrite && (
          <Callout action={<ButtonLink size="sm" variant="secondary" to={`/projects/${projectId}/discover?connector=${connectorId}`}>Find my process</ButtonLink>}>
            Is the process spread over several tables? AI can put them together for you.
          </Callout>
        )}
        {connector && change && <ReplaceLogNotice connector={connector} change={change} />}
        {(flow.error || error) && <FlowError message={(flow.error || error)!} />}
        {!ready && !error ? (
          <LoadingSpinner text="Reading the first rows…" />
        ) : ready ? (
          <ColumnMapper columns={columns} rows={rows} value={value} onChange={setValue} guesses={preview?.roles} />
        ) : null}
      </div>
    </WizardShell>
  );
}
