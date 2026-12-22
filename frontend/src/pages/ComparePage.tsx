import { Suspense, lazy, useEffect, useState } from 'react';
import { useNavigate, useParams, useSearchParams } from 'react-router-dom';
import LoadingSpinner from '@/components/common/LoadingSpinner';
import { Page, PageHeader, SegmentedControl } from '@/components/ui';
import ProjectSubnav from '@/components/Project/ProjectSubnav';
import { projects as projectsApi } from '@/api/projects';
import { eventLogs as eventLogsApi } from '@/api/eventLogs';
import { BenchmarkView } from '@/pages/BenchmarkPage';

// The two-log view carries the map library, so it loads only when needed.
const LogComparisonView = lazy(() =>
  import('@/pages/LogComparisonPage').then((m) => ({ default: m.LogComparisonView })),
);

type CompareMode = 'table' | 'logs';

const SUBTITLE: Record<CompareMode, string> = {
  table:
    'The same numbers for each log, side by side. Each log is summed up on its own, so no raw events are shared between them.',
  logs: 'Their numbers, their variants and one map with the paths of both. Paths are compared by share of cases, since two logs rarely hold the same number.',
};

/**
 * One page for comparing logs, in two modes. The URL carries the state.
 *
 *   /compare/:projectId?mode=table
 *   /compare/:projectId?mode=logs&a=<logId>&b=<logId>
 *
 * `/compare` without a project works too. In logs mode, a log A from another
 * project moves the page into that project.
 */
export default function ComparePage() {
  const { projectId } = useParams<{ projectId: string }>();
  const [params, setParams] = useSearchParams();
  const navigate = useNavigate();

  const mode: CompareMode = params.get('mode') === 'logs' ? 'logs' : 'table';
  const logA = params.get('a') ?? '';
  const logB = params.get('b') ?? '';

  const [projectName, setProjectName] = useState<string | null>(null);

  useEffect(() => {
    setProjectName(null);
    if (!projectId) return;
    let cancelled = false;
    projectsApi
      .get(projectId)
      .then((p) => {
        if (!cancelled) setProjectName(p.name);
      })
      .catch(() => {
        /* The crumb falls back to a plain label. */
      });
    return () => {
      cancelled = true;
    };
  }, [projectId]);

  // No project in the path but log A is known. Move to its project so the
  // breadcrumb and the project tabs show.
  useEffect(() => {
    if (projectId || mode !== 'logs' || !logA) return;
    let cancelled = false;
    eventLogsApi
      .get(logA)
      .then((log) => {
        if (cancelled || !log.project_id) return;
        navigate(`/compare/${log.project_id}?${params.toString()}`, { replace: true });
      })
      .catch(() => {
        /* Stay on /compare. The page works without a project. */
      });
    return () => {
      cancelled = true;
    };
  }, [projectId, mode, logA, params, navigate]);

  const setMode = (next: CompareMode) => {
    const q = new URLSearchParams(params);
    if (next === 'logs') q.set('mode', 'logs');
    else q.delete('mode');
    setParams(q, { replace: true });
  };

  const setPair = (a: string, b: string) => {
    const q = new URLSearchParams(params);
    q.set('mode', 'logs');
    if (a) q.set('a', a);
    else q.delete('a');
    if (b) q.set('b', b);
    else q.delete('b');
    setParams(q, { replace: true });
  };

  return (
    <Page>
      <div>
        <PageHeader
          title="Compare logs"
          subtitle={SUBTITLE[mode]}
          breadcrumb={
            projectId
              ? [
                  { label: 'Projects', to: '/projects' },
                  { label: projectName ?? 'Project', to: `/projects/${projectId}` },
                ]
              : undefined
          }
        />
        {projectId && <ProjectSubnav projectId={projectId} active="compare" />}
      </div>

      <div>
        <SegmentedControl
          label="Compare as"
          value={mode}
          onChange={setMode}
          options={[
            { value: 'table', label: 'Side by side table' },
            { value: 'logs', label: 'Two logs in detail' },
          ]}
        />
      </div>

      {mode === 'table' ? (
        <BenchmarkView projectId={projectId} />
      ) : (
        <Suspense fallback={<LoadingSpinner size="md" text="Loading the comparison…" />}>
          <LogComparisonView logA={logA} logB={logB} projectId={projectId} onChange={setPair} />
        </Suspense>
      )}
    </Page>
  );
}
