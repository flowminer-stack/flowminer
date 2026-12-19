import { useEffect, useState } from 'react';
import { Navigate, useSearchParams } from 'react-router-dom';
import { Target as TargetIcon } from 'lucide-react';
import { initiatives as initiativesApi, projects as projectsApi } from '@/api/client';
import { firstProjectWith } from '@/utils/firstProjectWith';
import ProjectPickerPage from '@/pages/ProjectPickerPage';
import { PageLoading } from '@/components/common/PageStates';

/**
 * /initiatives opens the first project that has initiatives, so the page
 * shows real work instead of a project list. With none anywhere it falls back
 * to the project picker.
 */
export default function InitiativesLanding() {
  // ?pick=1 (the Overview's savings card when initiatives span projects)
  // shows the project list instead of jumping to one project.
  const [params] = useSearchParams();
  const pick = params.get('pick') === '1';
  const [target, setTarget] = useState<string | null | undefined>(pick ? null : undefined);

  useEffect(() => {
    if (pick) return;
    let live = true;
    (async () => {
      try {
        const projects = await projectsApi.list();
        const found = await firstProjectWith(projects, async (pid) => (await initiativesApi.list(pid)).length > 0);
        const hasAny = found ? (await initiativesApi.list(found)).length > 0 : false;
        if (live) setTarget(hasAny ? found : null);
      } catch {
        if (live) setTarget(null);
      }
    })();
    return () => {
      live = false;
    };
  }, [pick]);

  if (target === undefined) return <PageLoading title="Initiatives" icon={TargetIcon} what="initiatives" />;
  if (target) return <Navigate to={`/initiatives/${target}`} replace />;
  return (
    <ProjectPickerPage
      title="Initiatives"
      description="Track savings initiatives across your projects. Pick a project to view or create initiatives."
      icon={TargetIcon}
      nextPathTemplate="/initiatives/:projectId"
    />
  );
}
