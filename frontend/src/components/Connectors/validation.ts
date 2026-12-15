import type { ConnectorRegistryEntry } from '@/types';

interface SchemaProperty {
  title?: string;
  type?: string;
  anyOf?: { type?: string }[];
}

interface ConfigSchema {
  required?: string[];
  properties?: Record<string, SchemaProperty>;
}

export interface ConfigProblem {
  key: string;
  message: string;
}

function isBlank(value: unknown): boolean {
  if (value === undefined || value === null) return true;
  if (typeof value === 'string') return value.trim() === '';
  if (typeof value === 'number') return Number.isNaN(value);
  return false;
}

function isNumeric(prop: SchemaProperty | undefined): boolean {
  if (!prop) return false;
  const types = [prop.type, ...(prop.anyOf ?? []).map((a) => a.type)];
  return types.includes('integer') || types.includes('number');
}

function labelFor(key: string, prop: SchemaProperty | undefined): string {
  return prop?.title || key.replace(/_/g, ' ').replace(/^\w/, (c) => c.toUpperCase());
}

/**
 * Check a connector config against the registry's JSON Schema before it is
 * sent. Covers what the schema says outright (required fields, numeric
 * fields). Whether a host is reachable or a file path is allowed is the
 * server's call, and its message is shown on save.
 *
 * Returns no problems when the registry entry is missing, so a registry that
 * failed to load never blocks the wizard.
 */
export function validateConfig(
  entry: ConnectorRegistryEntry | undefined,
  config: Record<string, unknown>,
): ConfigProblem[] {
  const schema = entry?.config_schema as ConfigSchema | undefined;
  if (!schema) return [];
  const props = schema.properties ?? {};
  const problems: ConfigProblem[] = [];

  for (const key of schema.required ?? []) {
    if (isBlank(config[key])) {
      problems.push({ key, message: `${labelFor(key, props[key])} is required.` });
    }
  }
  for (const [key, prop] of Object.entries(props)) {
    const value = config[key];
    if (isBlank(value) || !isNumeric(prop)) continue;
    if (typeof value !== 'number' && Number.isNaN(Number(value))) {
      problems.push({ key, message: `${labelFor(key, prop)} must be a number.` });
    }
  }
  return problems;
}
