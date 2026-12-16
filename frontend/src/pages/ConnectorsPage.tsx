import { useCallback, useEffect, useMemo, useState } from 'react';
import { Link, useLocation, useNavigate } from 'react-router-dom';
import { Sparkles } from 'lucide-react';
import { connectors as connectorsApi, projects as projectsApi } from '@/api/client';
import type { Connector, Project } from '@/types';
import { Button, EmptyState, Page, PageHeader } from '@/components/ui';
import LoadingSpinner from '@/components/common/LoadingSpinner';
import ExtractionCopilot from '@/components/Connectors/ExtractionCopilot';
import BiExportCard from '@/components/BI/BiExportCard';
import { SourceCard } from '@/components/Connectors/SourceCard';
import { useRegistry } from '@/components/Connectors/flow/useFlowData';
import { useCanWrite, useUIStore } from '@/store';
import { describeApiError } from '@/utils/apiError';

// Every connected source across projects, grouped by project. Sources are set
// up from inside a project (Data, then "Connect a system"); this page is for
// admins who want the whole picture, plus BI export and the extraction copilot.

export default function ConnectorsPage() {
  const canWrite = useCanWrite();
  const navigate = useNavigate();
  const location = useLocation();
  const lastProjectId = useUIStore((s) => s.lastProjectId);
  const { registry } = useRegistry();
  const [list, setList] = useState<Connector[] | null>(null);
  const [projects, setProjects] = useState<Project[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [target, setTarget] = useState('');
  const [showCopilot, setShowCopilot] = useState(false);

  useEffect(() => {
    connectorsApi
      .list()
      .then(setList)
      .catch((e) => setError(describeApiError(e, 'Could not load the sources.').message));
    projectsApi
      .list()
      .then((ps) => {
        setProjects(ps);
        setTarget((t) => t || (ps.find((p) => p.id === lastProjectId)?.id ?? ps[0]?.id ?? ''));
      })
      .catch(() => undefined);
  }, [lastProjectId]);

  // Scroll to the BI card when linked from a project's data page.
  useEffect(() => {
    if (location.hash !== '#bi-export') return;
    const t = window.setTimeout(() => document.getElementById('bi-export')?.scrollIntoView({ behavior: 'smooth' }), 300);
    return () => window.clearTimeout(t);
  }, [location.hash, list]);

  const update = useCallback((c: Connector) => setList((l) => (l ?? []).map((x) => (x.id === c.id ? c : x))), []);
  const removed = useCallback((id: string) => setList((l) => (l ?? []).filter((x) => x.id !== id)), []);

  const byProject = useMemo(() => {
    const names = new Map(projects.map((p) => [p.id, p.name]));
    const groups = new Map<string, Connector[]>();
    for (const c of list ?? []) groups.set(c.project_id, [...(groups.get(c.project_id) ?? []), c]);
    return [...groups.entries()]
      .map(([id, cs]) => ({ id, name: names.get(id) ?? 'Project', items: cs }))
      .sort((a, b) => a.name.localeCompare(b.name));
  }, [list, projects]);

  const attention = (list ?? []).filter((c) => c.sync_status === 'failing').length;

  return (
    <Page width="narrow" gap="md">
      <PageHeader
        title="Connectors"
        subtitle={
          list
            ? `${list.length} ${list.length === 1 ? 'source' : 'sources'} across ${byProject.length} ${byProject.length === 1 ? 'project' : 'projects'}${attention ? ` · ${attention} ${attention === 1 ? 'needs' : 'need'} attention` : ''}`
            : undefined
        }
        actions={
          <>
            <Button variant="secondary" size="lg" icon={<Sparkles size={15} />} onClick={() => setShowCopilot(true)}>
              Extraction copilot
            </Button>
            {canWrite && projects.length > 0 && (
              <form
                className="flex items-center gap-2"
                onSubmit={(e) => {
                  e.preventDefault();
                  if (target) navigate(`/projects/${target}/connect`);
                }}
              >
                <label htmlFor="conn-project" className="sr-only">
                  Project to connect a system to
                </label>
                <select
                  id="conn-project"
                  value={target}
                  onChange={(e) => setTarget(e.target.value)}
                  className="h-[38px] max-w-[200px] rounded-[9px] border border-line-strong bg-surface-2 px-2.5 text-[14px] text-fg"
                >
                  {projects.map((p) => (
                    <option key={p.id} value={p.id}>
                      {p.name}
                    </option>
                  ))}
                </select>
                <Button type="submit" variant="primary" size="lg">
                  Connect a system
                </Button>
              </form>
            )}
          </>
        }
      />

      {error && <EmptyState title="Could not load the sources" description={error} />}
      {!list && !error && <LoadingSpinner text="Loading sources…" />}

      {list && list.length === 0 && (
        <EmptyState
          title="No sources yet"
          description="Connect a system from inside a project: open it, go to Data, then Connect a system."
          action={
            projects[0] ? (
              <Link to={`/projects/${target || projects[0].id}/data`} className="text-[14px] font-medium text-fg underline underline-offset-2">
                Open a project's data
              </Link>
            ) : undefined
          }
        />
      )}

      {byProject.map((g) => (
        <section key={g.id} aria-labelledby={`p-${g.id}`} className="flex flex-col gap-2.5">
          <div className="flex flex-wrap items-baseline justify-between gap-2">
            <h2 id={`p-${g.id}`} className="m-0 text-[16px] font-semibold">
              {g.name}
            </h2>
            <Link to={`/projects/${g.id}/data`} className="text-[13px] text-fg-secondary no-underline hover:text-accent-strong">
              Project data →
            </Link>
          </div>
          {g.items.map((c) => (
            <SourceCard key={c.id} connector={c} entry={registry?.find((r) => r.id === c.connector_type)} onChange={update} onDeleted={removed} />
          ))}
        </section>
      ))}

      <div id="bi-export" className="scroll-mt-6 pt-4">
        <BiExportCard />
      </div>

      <ExtractionCopilot isOpen={showCopilot} onClose={() => setShowCopilot(false)} />
    </Page>
  );
}
