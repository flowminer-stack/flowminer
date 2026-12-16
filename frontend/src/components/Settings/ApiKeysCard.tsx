import { useEffect, useState, type FormEvent } from 'react';
import { KeyRound, Trash2 } from 'lucide-react';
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
    <div className="card mt-6 p-6">
      <h2 className="flex items-center gap-2 text-[14px] font-semibold text-fg">
        <KeyRound size={15} />
        API keys
      </h2>
      <p className="mt-1 max-w-xl text-[12px] text-fg-muted">
        For scripts, the SDK and BI tools. A key acts as you. A read-only key can view data and run
        analyses; a read and write key can also change data. No key can create other keys or change
        your password.
      </p>

      {error && <p className="mt-4 text-[12px] text-danger" role="alert">{error}</p>}

      {created && (
        <div className="mt-4 rounded-lg border border-warning/30 bg-warning/5 p-4">
          <p className="text-[12px] font-semibold text-fg">Copy the key for {created.name} now. It won't be shown again.</p>
          <div className="mt-2">
            <CopyField value={created.key} label="API key" />
          </div>
        </div>
      )}

      {loading ? (
        <p className="mt-4 text-[12px] text-fg-muted">Loading keys...</p>
      ) : keys.length > 0 ? (
        <div className="mt-4 divide-y divide-line rounded-lg border border-line">
          {keys.map((k) => (
            <div key={k.id} className="flex items-center justify-between gap-3 px-4 py-3">
              <div className="min-w-0">
                <p className="flex flex-wrap items-center gap-2 text-[12px] font-semibold text-fg">
                  {k.name}
                  <span className={k.scope === 'read_write' ? 'badge badge-amber' : 'badge badge-slate'}>
                    {k.scope === 'read_write' ? 'Read and write' : 'Read only'}
                  </span>
                  {k.expired && <span className="badge badge-rose">Expired</span>}
                </p>
                <p className="mt-0.5 text-[11px] text-fg-faint">
                  <span className="font-mono">{k.key_prefix}...</span>
                  {' · '}
                  {k.expires_at ? `${k.expired ? 'Expired' : 'Expires'} ${shortDate(k.expires_at)}` : 'No expiry'}
                  {' · '}
                  {k.last_used_at ? `Last used ${shortDate(k.last_used_at)}` : 'Never used'}
                </p>
              </div>
              <button
                onClick={() => revoke(k)}
                className="btn-ghost p-1.5 text-danger hover:bg-danger/10 hover:text-danger"
                aria-label={`Revoke ${k.name}`}
                title="Revoke key"
              >
                <Trash2 size={13} />
              </button>
            </div>
          ))}
        </div>
      ) : (
        <p className="mt-4 text-[12px] text-fg-muted">You have no API keys.</p>
      )}

      <form onSubmit={create} className="mt-5 grid gap-3 border-t border-line pt-5 sm:grid-cols-[1fr,auto,auto,auto] sm:items-end">
        <div>
          <label htmlFor="key-name" className="block text-[12px] font-medium text-fg-muted">Name</label>
          <input
            id="key-name"
            value={name}
            onChange={(e) => setName(e.target.value)}
            placeholder="e.g. Nightly export script"
            maxLength={100}
            className="input mt-1.5 text-[12px]"
          />
        </div>
        <div>
          <label htmlFor="key-scope" className="block text-[12px] font-medium text-fg-muted">Access</label>
          <select
            id="key-scope"
            value={scope}
            onChange={(e) => setScope(e.target.value as ApiKeyScope)}
            className="input mt-1.5 text-[12px]"
          >
            <option value="read">Read only</option>
            <option value="read_write">Read and write</option>
          </select>
        </div>
        <div>
          <label htmlFor="key-expiry" className="block text-[12px] font-medium text-fg-muted">Expires after</label>
          <select
            id="key-expiry"
            value={expiry ?? ''}
            onChange={(e) => setExpiry(e.target.value ? Number(e.target.value) : null)}
            className="input mt-1.5 text-[12px]"
          >
            {EXPIRY_OPTIONS.map((o) => (
              <option key={o.label} value={o.days ?? ''}>{o.label}</option>
            ))}
          </select>
        </div>
        <button type="submit" disabled={creating || !name.trim()} className="btn-primary">
          {creating ? 'Creating...' : 'Create key'}
        </button>
      </form>
    </div>
  );
}
