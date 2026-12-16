import { useEffect, useState } from 'react';
import axios from 'axios';
import { Eye, EyeOff } from 'lucide-react';
import { Button, Card, CardBody, CardHeader, Pill } from '@/components/ui';
import { CardActions, Field } from './fields';
import { systemSettings } from '@/api/client';
import type { LLMConfigResponse } from '@/api/client';
import { useAuthStore, useUIStore } from '@/store';
import { confirmDialog } from '@/components/common/ConfirmDialog';

export default function AISettingsTab() {
  const user = useAuthStore((s) => s.user);
  const addNotification = useUIStore((s) => s.addNotification);

  const canEditLLM = user?.role === 'admin';

  const [llmConfig, setLLMConfig] = useState<LLMConfigResponse | null>(null);
  const [llmLoading, setLLMLoading] = useState(false);
  const [llmProvider, setLLMProvider] = useState<string>('null');
  const [llmModel, setLLMModel] = useState<string>('');
  const [llmApiKey, setLLMApiKey] = useState<string>('');
  const [showApiKey, setShowApiKey] = useState(false);
  const [saving, setSaving] = useState(false);

  // Fetch the current LLM config when the AI tab opens — admins only.
  useEffect(() => {
    if (!canEditLLM) return;
    let cancelled = false;
    setLLMLoading(true);
    systemSettings
      .getLLMConfig()
      .then((cfg) => {
        if (cancelled) return;
        setLLMConfig(cfg);
        setLLMProvider(cfg.provider);
        setLLMModel(cfg.model);
        // Never prefill the api key field — the backend doesn't
        // return it and we want the user to explicitly re-enter it
        // if they want to rotate it.
        setLLMApiKey('');
      })
      .catch(() => {
        if (!cancelled) setLLMConfig(null);
      })
      .finally(() => {
        if (!cancelled) setLLMLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, [canEditLLM]);

  const handleSaveLLMConfig = async () => {
    if (!canEditLLM) return;
    setSaving(true);
    try {
      // Only send fields that actually changed. Sending an empty
      // string for api_key CLEARS the stored key; we only want to
      // do that when the user explicitly asked to.
      const body: {
        provider?: string;
        model?: string;
        api_key?: string;
      } = {};
      if (llmConfig && llmProvider !== llmConfig.provider) {
        body.provider = llmProvider;
      }
      if (llmConfig && llmModel !== llmConfig.model) {
        body.model = llmModel;
      }
      if (llmApiKey.trim()) {
        body.api_key = llmApiKey.trim();
      }
      if (Object.keys(body).length === 0) {
        addNotification({
          type: 'info',
          title: 'No changes',
          message: 'Nothing to save.',
        });
        return;
      }
      const next = await systemSettings.updateLLMConfig(body);
      setLLMConfig(next);
      setLLMProvider(next.provider);
      setLLMModel(next.model);
      setLLMApiKey('');
      addNotification({
        type: 'success',
        title: 'AI settings saved',
        message: next.is_configured
          ? `Using ${next.provider} (${next.model})`
          : 'Settings saved, but no API key is configured yet.',
      });
    } catch (error) {
      let message = 'Failed to save AI settings.';
      if (axios.isAxiosError(error) && error.response?.data?.detail) {
        message = error.response.data.detail;
      }
      addNotification({ type: 'error', title: 'Save failed', message });
    } finally {
      setSaving(false);
    }
  };

  const handleClearApiKey = async () => {
    if (!canEditLLM) return;
    const ok = await confirmDialog({ title: 'Clear the stored API key?', message: 'The server then uses the key from its environment, if it has one.', confirmLabel: 'Clear key' });
    if (!ok) return;
    setSaving(true);
    try {
      const next = await systemSettings.updateLLMConfig({ api_key: '' });
      setLLMConfig(next);
      setLLMApiKey('');
      addNotification({
        type: 'success',
        title: 'API key cleared',
        message: 'The server now uses the key from its environment, if it has one.',
      });
    } catch {
      addNotification({
        type: 'error',
        title: "Couldn't clear the key",
        message: 'Try again in a moment.',
      });
    } finally {
      setSaving(false);
    }
  };

  const sourceNote = (src: string) =>
    src === 'db' ? 'Set on this page.' : src === 'env' ? 'From the server environment.' : 'Not set yet.';

  return (
    <Card aria-labelledby="ai-h">
      <CardHeader
        id="ai-h"
        title="AI provider"
        subtitle="The language model behind Ask AI, narration and the other AI features. Keys are stored encrypted and never sent back to the browser."
        action={
          llmConfig && (
            <Pill tone={llmConfig.is_configured ? 'success' : 'warning'} dot>
              {llmConfig.is_configured ? 'Configured' : 'Not configured'}
            </Pill>
          )
        }
      />

      {llmLoading && !llmConfig && <p className="px-5 py-4 text-[13px] text-fg-muted">Loading the current settings...</p>}

      {llmConfig && (
        <>
          <CardBody className="grid gap-4 sm:grid-cols-2">
            <Field
              id="ai-provider"
              label="Provider"
              help={
sourceNote(llmConfig.provider_source)
              }
            >
              <select value={llmProvider} onChange={(e) => setLLMProvider(e.target.value)} className="select">
                <option value="null">None (canned answers, no model)</option>
                <option value="openrouter">OpenRouter (many models, one key)</option>
                <option value="anthropic">Anthropic (Claude)</option>
                <option value="openai">OpenAI (GPT)</option>
                <option value="ollama">Ollama (local, no key needed)</option>
              </select>
            </Field>

            <Field
              id="ai-model"
              label="Model"
              help={
sourceNote(llmConfig.model_source)
              }
            >
              <input
                type="text"
                value={llmModel}
                onChange={(e) => setLLMModel(e.target.value)}
                placeholder={
                  llmProvider === 'openrouter'
                    ? 'anthropic/claude-haiku-4-5'
                    : llmProvider === 'anthropic'
                      ? 'claude-sonnet-4-6'
                      : llmProvider === 'openai'
                        ? 'gpt-4o-mini'
                        : 'llama3.1'
                }
                className="input font-mono"
              />
            </Field>

            {llmProvider !== 'null' && llmProvider !== 'ollama' && (
              <div className="sm:col-span-2">
                <Field
                  id="ai-key"
                  label="API key"
                  help={
`Stored encrypted with the server key. ${sourceNote(llmConfig.api_key_source)}`
                  }
                >
                  <div className="relative">
                    <input
                      type={showApiKey ? 'text' : 'password'}
                      value={llmApiKey}
                      onChange={(e) => setLLMApiKey(e.target.value)}
                      placeholder={
                        llmConfig.has_api_key
                          ? `Leave blank to keep the current key (${llmConfig.api_key_preview ?? '...'})`
                          : 'Paste your API key'
                      }
                      className="input pr-10 font-mono"
                      autoComplete="off"
                    />
                    <button
                      type="button"
                      onClick={() => setShowApiKey((v) => !v)}
                      className="absolute right-3 top-1/2 -translate-y-1/2 text-fg-muted hover:text-fg"
                      aria-label={showApiKey ? 'Hide key' : 'Show key'}
                    >
                      {showApiKey ? <EyeOff size={15} /> : <Eye size={15} />}
                    </button>
                  </div>
                </Field>
                {llmConfig.has_api_key && llmConfig.api_key_source === 'db' && (
                  <button
                    type="button"
                    onClick={handleClearApiKey}
                    className="mt-2 text-[12px] font-medium text-danger hover:underline"
                  >
                    Clear stored key
                  </button>
                )}
              </div>
            )}

            {llmProvider === 'ollama' && (
              <p className="rounded-[10px] bg-tint px-3.5 py-2.5 text-[13px] text-fg-secondary sm:col-span-2">
                Ollama runs on your own machine and needs no key. Point <span className="font-mono">OLLAMA_HOST</span>{' '}
                at an Ollama server the backend can reach.
              </p>
            )}

            {llmProvider === 'null' && (
              <p className="rounded-[10px] bg-tint px-3.5 py-2.5 text-[13px] text-fg-secondary sm:col-span-2">
                With no provider, AI features answer with fixed text so the app still works. Handy for tests.
              </p>
            )}
          </CardBody>
          <CardActions>
            <Button variant="primary" onClick={handleSaveLLMConfig} disabled={saving}>
              {saving ? 'Saving...' : 'Save AI settings'}
            </Button>
          </CardActions>
        </>
      )}
    </Card>
  );
}
