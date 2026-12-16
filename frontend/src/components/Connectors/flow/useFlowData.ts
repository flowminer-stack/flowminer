import { useCallback, useEffect, useState } from 'react';
import { connectors as connectorsApi, projects as projectsApi } from '@/api/client';
import type { Connector, ConnectorRegistryEntry, ConnectorTypeId, Project } from '@/types';
import { describeApiError } from '@/utils/apiError';
import { stepsFor, type StepId } from '../catalog';

// The registry rarely changes; one fetch per page load is enough.
let registryCache: Promise<ConnectorRegistryEntry[]> | null = null;

export function loadRegistry(): Promise<ConnectorRegistryEntry[]> {
  if (!registryCache) {
    registryCache = connectorsApi.getRegistry().catch((e) => {
      registryCache = null;
      throw e;
    });
  }
  return registryCache;
}

export function useRegistry() {
  const [registry, setRegistry] = useState<ConnectorRegistryEntry[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  useEffect(() => {
    let live = true;
    loadRegistry()
      .then((r) => live && setRegistry(r))
      .catch((e) => live && setError(describeApiError(e, 'Could not load the list of sources.').message));
    return () => {
      live = false;
    };
  }, []);
  return { registry, error };
}

/** What every step of the flow needs: the project, the registry entry for
 *  the type, the saved connector (once there is one) and the step list. */
export function useFlowData(projectId: string | undefined, type: string | undefined, connectorId?: string) {
  const { registry, error: registryError } = useRegistry();
  const [project, setProject] = useState<Project | null>(null);
  const [connector, setConnector] = useState<Connector | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (!projectId) return;
    let live = true;
    projectsApi
      .get(projectId)
      .then((p) => live && setProject(p))
      .catch((e) => live && setError(describeApiError(e, 'Could not load this project.').message));
    return () => {
      live = false;
    };
  }, [projectId]);

  const reloadConnector = useCallback(async () => {
    if (!connectorId) return null;
    try {
      const c = await connectorsApi.get(connectorId);
      setConnector(c);
      return c;
    } catch (e) {
      setError(describeApiError(e, 'Could not load this source.').message);
      return null;
    }
  }, [connectorId]);

  useEffect(() => {
    setConnector(null);
    void reloadConnector();
  }, [reloadConnector]);

  const ctype = (connector?.connector_type ?? type) as ConnectorTypeId | undefined;
  const entry = registry?.find((r) => r.id === ctype);
  const steps: StepId[] = ctype ? stepsFor(entry, ctype) : ['source', 'connect'];

  return {
    project,
    registry,
    entry,
    ctype,
    connector,
    setConnector,
    reloadConnector,
    steps,
    error: error ?? registryError,
    loading: !registry || !project || (!!connectorId && !connector),
  };
}

export function flowBase(projectId: string, type: string, connectorId?: string) {
  return connectorId ? `/projects/${projectId}/connect/${type}/${connectorId}` : `/projects/${projectId}/connect/${type}`;
}

/** The route of a step. Steps after "connect" need a saved connector. */
export function stepPath(projectId: string, type: string, connectorId: string, step: StepId) {
  const base = flowBase(projectId, type, connectorId);
  if (step === 'connect') return base;
  if (step === 'data') return `${base}/pick`;
  if (step === 'map') return `${base}/map`;
  if (step === 'sync') return `${base}/sync`;
  return `/projects/${projectId}/connect`;
}

export function nextStep(steps: StepId[], current: StepId): StepId {
  const i = steps.indexOf(current);
  return steps[Math.min(steps.length - 1, i + 1)];
}

export function prevStep(steps: StepId[], current: StepId): StepId {
  const i = steps.indexOf(current);
  return steps[Math.max(0, i - 1)];
}

export function dataPath(projectId: string) {
  return `/projects/${projectId}/data`;
}
