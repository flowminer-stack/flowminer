import { useEffect, useState, type FormEvent } from 'react';
import { KeyRound, Trash2 } from 'lucide-react';
import { Button, Card, CardHeader, EmptyState, Pill } from '@/components/ui';
import { Field, useSelfServiceLock } from './fields';
import { apiKeys as apiKeysApi } from '@/api/client';
import type { ApiKeyRecord, ApiKeyScope, NewApiKey } from '@/types';
import { useUIStore } from '@/store';
import { apiErrorMessage } from '@/utils/apiError';
import { confirmDialog } from '@/components/common/ConfirmDialog';
import CopyField from '@/components/common/CopyField';

const EXPIRY_OPTIONS: { label: string; days: number | null }[] = [
  { label: '30 days', days: 30 },
  { label: '90 days', days: 90 },
  { label: '1 year', days: 365 },
  { label: 'No expiry', days: null },
];

const shortDate = (iso: string) =>
  new Date(iso).toLocaleDateString('en-US', { year: 'numeric', month: 'short', day: 'numeric' });

/** Settings > Security: the signed-in user's API keys, with scope and expiry. */
export default function ApiKeysCard() {
  const addNotification = useUIStore((s) => s.addNotification);
  const [keys, setKeys] = useState<ApiKeyRecord[]>([]);
  const [loading, setLoading] = useState(true);
  const [name, setName] = useState('');
  const [scope, setScope] = useState<ApiKeyScope>('read');
  const [expiry, setExpiry] = useState<number | null>(90);
  const [creating, setCreating] = useState(false);
  const [created, setCreated] = useState<NewApiKey | null>(null);
  const [error, setError] = useState<string | null>(null);
  const lock = useSelfServiceLock();

  const load = async () => {
    try {
      setKeys((await apiKeysApi.list()).filter((k) => !k.revoked_at));
    } catch (err) {
      setError(apiErrorMessage(err, 'Could not load your API keys.'));
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    void load();
  }, []);

  const create = async (e: FormEvent) => {
    e.preventDefault();
    setError(null);
    setCreating(true);
    try {
      const key = await apiKeysApi.create({ name: name.trim(), scope, expires_in_days: expiry });
      setCreated(key);
      setName('');
      await load();
    } catch (err) {
      setError(apiErrorMessage(err, 'Could not create the key.'));
    } finally {
      setCreating(false);
    }
  };

  const revoke = async (key: ApiKeyRecord) => {
    const ok = await confirmDialog({
      title: `Revoke the key "${key.name}"?`,
      message: "Anything that uses this key stops working at once. This can't be undone.",
      confirmLabel: 'Revoke key',
      danger: true,
    });
    if (!ok) return;
    try {
      await apiKeysApi.revoke(key.id);
      setKeys((prev) => prev.filter((k) => k.id !== key.id));
      if (created?.id === key.id) setCreated(null);
      addNotification({ type: 'success', title: 'Key revoked' });
    } catch (err) {
      addNotification({ type: 'error', title: 'Could not revoke the key', message: apiErrorMessage(err, '') });
    }
  };

  return (
    <Card aria-labelledby="keys-h">
      <CardHeader
        id="keys-h"
        title="API keys"
        subtitle="For scripts, the SDK and BI tools. A key acts as you. Read-only keys view data and run analyses, read and write keys can change data too."
      />

      {error && (
        <p className="px-5 pt-4 text-[12px] text-danger" role="alert">
          {error}
        </p>
      )}

      {created && (
        <div className="mx-5 mt-4 rounded-[10px] border border-warning-line bg-warning-soft p-4 text-warning-strong">
          <p className="text-[13px] font-semibold">Copy the key for {created.name} now. We won't show it again.</p>
          <div className="mt-2">
            <CopyField value={created.key} label="API key" />
          </div>
        </div>
      )}

      {loading ? (
        <p className="px-5 py-4 text-[13px] text-fg-muted">Loading keys...</p>
      ) : keys.length > 0 ? (
        <ul className="divide-y divide-line-divider">
          {keys.map((k) => (
            <li key={k.id} className="flex items-center justify-between gap-3 px-5 py-3">
              <div className="min-w-0">
                <p className="flex flex-wrap items-center gap-2 text-[14px] font-medium text-fg">
                  {k.name}
                  <Pill tone={k.scope === 'read_write' ? 'warning' : 'neutral'} shape="tag">
                    {k.scope === 'read_write' ? 'Read and write' : 'Read only'}
                  </Pill>
                  {k.expired && (
                    <Pill tone="accent" shape="tag">
                      Expired
                    </Pill>
                  )}
                </p>
                <p className="mt-0.5 font-mono text-[12px] text-fg-muted">
                  {k.key_prefix}...
                  {' · '}
                  {k.expires_at ? `${k.expired ? 'expired' : 'expires'} ${shortDate(k.expires_at)}` : 'no expiry'}
                  {' · '}
                  {k.last_used_at ? `last used ${shortDate(k.last_used_at)}` : 'never used'}
                </p>
              </div>
              <Button
                variant="ghost"
                size="sm"
                iconOnly
                icon={<Trash2 size={14} />}
                onClick={() => revoke(k)}
                disabled={!!lock}
                aria-label={`Revoke ${k.name}`}
                title={lock ?? 'Revoke key'}
              />
            </li>
          ))}
        </ul>
      ) : (
        <EmptyState
          variant="inline"
          icon={KeyRound}
          title="No API keys"
          description="Create one below when a script or BI tool needs to read FlowMiner."
        />
      )}

      <form
        onSubmit={create}
        className="grid gap-3 border-t border-line-divider bg-surface-1 px-5 py-4 sm:grid-cols-[1fr,auto,auto,auto] sm:items-end"
      >
        <Field id="key-name" label="Name">
          <input
            value={name}
            onChange={(e) => setName(e.target.value)}
            placeholder="Nightly export script"
            maxLength={100}
            disabled={!!lock}
            className="input disabled:opacity-60"
          />
        </Field>
        <Field id="key-scope" label="Access">
          <select
            value={scope}
            onChange={(e) => setScope(e.target.value as ApiKeyScope)}
            disabled={!!lock}
            className="select disabled:opacity-60"
          >
            <option value="read">Read only</option>
            <option value="read_write">Read and write</option>
          </select>
        </Field>
        <Field id="key-expiry" label="Expires after">
          <select
            value={expiry ?? ''}
            onChange={(e) => setExpiry(e.target.value ? Number(e.target.value) : null)}
            disabled={!!lock}
            className="select disabled:opacity-60"
          >
            {EXPIRY_OPTIONS.map((o) => (
              <option key={o.label} value={o.days ?? ''}>
                {o.label}
              </option>
            ))}
          </select>
        </Field>
        <Button type="submit" variant="secondary" disabled={!!lock || creating || !name.trim()} title={lock ?? undefined} className="h-[38px]">
          {creating ? 'Creating...' : 'Create key'}
        </Button>
      </form>
    </Card>
  );
}
