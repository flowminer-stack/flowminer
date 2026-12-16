import { useEffect, useState } from 'react';
import { create } from 'zustand';
import { useLocation } from 'react-router-dom';
import { projects as projectsApi } from '@/api/projects';
import { eventLogs as eventLogsApi } from '@/api/eventLogs';
import type { EventLog, Project } from '@/types';
import { useEventLogsStore, useUIStore } from '@/store';
import { PROJECT_ID_PARAM_ROUTES, LOG_ID_PARAM_ROUTES, secondSegment } from '@/utils/activeLog';

export interface ActiveContext {
  /** Project of the current route, or the parent project of the current log. */
  projectId: string | null;
  project: Project | null;
  /** Event log of the current route, if it is a log page. */
  logId: string | null;
  log: EventLog | null;
}

/**
 * The resolved context, shared so page headers (LogPageHeader's breadcrumb)
 * can show the project name without fetching it again.
 */
export const useActiveContextStore = create<ActiveContext>()(() => ({
  projectId: null,
  project: null,
  logId: null,
  log: null,
}));

/**
 * Resolves the project and event log the current route is about. The shell
 * calls this once (in Sidebar) and passes the result down, so a log page
 * costs one request for the log and one for its project.
 *
 * Side effects: remembers the project for project-scoped pages that skip
 * their picker, and adds the log to the sidebar's recent logs.
 */
export function useActiveContext(): ActiveContext {
  const location = useLocation();
  const setLastProjectId = useUIStore((s) => s.setLastProjectId);
  const rememberLog = useUIStore((s) => s.rememberLog);
  const forgetLog = useUIStore((s) => s.forgetLog);
  const currentEventLog = useEventLogsStore((s) => s.currentEventLog);

  const directProjectId = secondSegment(location.pathname, PROJECT_ID_PARAM_ROUTES);
  const logId = secondSegment(location.pathname, LOG_ID_PARAM_ROUTES);

  const [project, setProject] = useState<Project | null>(null);
  const [log, setLog] = useState<EventLog | null>(null);
  const [logProjectId, setLogProjectId] = useState<string | null>(null);

  useEffect(() => {
    let cancelled = false;
    if (directProjectId) {
      setLog(null);
      setLogProjectId(null);
      projectsApi
        .get(directProjectId)
        .then((p) => !cancelled && setProject(p))
        .catch(() => !cancelled && setProject(null));
    } else if (logId) {
      // Use the log the page already loaded when it is the same one.
      const known = currentEventLog?.id === logId ? Promise.resolve(currentEventLog) : eventLogsApi.get(logId);
      known
        .then((el) => {
          if (cancelled) return null;
          setLog(el);
          setLogProjectId(el.project_id);
          return projectsApi.get(el.project_id);
        })
        .then((p) => {
          if (p && !cancelled) setProject(p);
        })
        .catch((err: unknown) => {
          if (cancelled) return;
          setLog(null);
          setProject(null);
          setLogProjectId(null);
          // A deleted log should not linger in "Recent logs".
          const status = (err as { response?: { status?: number } })?.response?.status;
          if (status === 404) forgetLog(logId);
        });
    } else {
      setProject(null);
      setLog(null);
      setLogProjectId(null);
    }
    return () => {
      cancelled = true;
    };
    // currentEventLog is read once per route change on purpose. A page that
    // updates the log object must not trigger a second fetch.
  }, [directProjectId, logId, forgetLog]);

  const projectId = directProjectId ?? logProjectId;

  useEffect(() => {
    if (projectId) setLastProjectId(projectId);
  }, [projectId, setLastProjectId]);

  useEffect(() => {
    if (log && log.id === logId) rememberLog({ id: log.id, name: log.name, ocel: log.log_type === 'ocel' });
  }, [log, logId, rememberLog]);

  const result: ActiveContext = {
    projectId,
    project: project && project.id === projectId ? project : null,
    logId,
    log: log?.id === logId ? log : null,
  };
  useEffect(() => {
    useActiveContextStore.setState(result);
    // The four fields are the whole state; compare them, not the object.
  }, [result.projectId, result.project, result.logId, result.log]);
  return result;
}
