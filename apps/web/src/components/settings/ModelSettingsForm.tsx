// apps/web/src/components/settings/ModelSettingsForm.tsx

import React, { useEffect, useState } from 'react'
import { Check } from 'lucide-react'
import { patchUserSettings } from '../../lib/api'
import type { LlmProvider, ModelCatalogEntry, ProviderCredentialView, UserSettings } from '../../lib/contracts'
import { llmSelectionSchema, type ReasoningEffort } from '../../lib/schemas'
import { useAuthStore } from '../../lib/stores/authStore'
import { toast } from '../../lib/stores/toastStore'
import './settings.css'

interface ModelSettingsFormProps {
  settings: UserSettings
  models: ModelCatalogEntry[]
  credentials: ProviderCredentialView[]
  onRefresh: () => void
}

export const ModelSettingsForm: React.FC<ModelSettingsFormProps> = ({
  settings, models, credentials, onRefresh,
}) => {
  const [provider, setProvider] = useState<LlmProvider>(settings.llm.provider)
  const [model, setModel] = useState(settings.llm.model)
  const [temperature, setTemperature] = useState(settings.llm.temperature ?? 0.0)
  const [baseUrl, setBaseUrl] = useState(settings.llm.base_url || '')
  const [credentialId, setCredentialId] = useState(settings.llm.credential_id || '')
  const [reasoningEffort, setReasoningEffort] = useState<ReasoningEffort>(
    (settings.llm.reasoning_effort as ReasoningEffort) || 'none',
  )
  const [thinkingBudget, setThinkingBudget] = useState(
    settings.llm.thinking_budget ? String(settings.llm.thinking_budget) : '',
  )
  const [customModelMode, setCustomModelMode] = useState(
    !models.some((m) => m.provider === settings.llm.provider && m.model === settings.llm.model),
  )
  const [saving, setSaving] = useState(false)
  const [savedPulse, setSavedPulse] = useState(false)
  const [dirty, setDirty] = useState(false)
  const [errorMsg, setErrorMsg] = useState<string | null>(null)

  // Re-baseline only when the server actually persisted a new settings revision.
  useEffect(() => {
    setProvider(settings.llm.provider)
    setModel(settings.llm.model)
    setTemperature(settings.llm.temperature ?? 0.0)
    setBaseUrl(settings.llm.base_url || '')
    setCredentialId(settings.llm.credential_id || '')
    setReasoningEffort((settings.llm.reasoning_effort as ReasoningEffort) || 'none')
    setThinkingBudget(settings.llm.thinking_budget ? String(settings.llm.thinking_budget) : '')
    setDirty(false)
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [settings.updated_at])

  const touch = () => { setDirty(true); setSavedPulse(false) }

  const filteredModels = models.filter((m) => m.provider === provider)
  const isReasoningSelected =
    reasoningEffort !== 'none' ||
    ['o1', 'o3', 'o4', 'deepseek-r1', 'deepseek-reasoner', 'command-a-reasoning'].some((p) =>
      model.toLowerCase().includes(p),
    )
  useEffect(() => {
    if (credentialId && !credentials.find((c) => c.credential_id === credentialId && c.provider === provider)) {
      setCredentialId('')
    }
  }, [provider, credentialId, credentials])

  const handleSave = async (e: React.SyntheticEvent<HTMLFormElement>) => {
    e.preventDefault()
    setErrorMsg(null)
    const payload = {
      provider,
      model: model.trim(),
      temperature: isReasoningSelected ? 1.0 : temperature,
      base_url: baseUrl.trim() || null,
      credential_id: credentialId || null,
      max_output_tokens: settings.llm.max_output_tokens ?? null,
      reasoning_effort: reasoningEffort !== 'none' ? reasoningEffort : null,
      thinking_budget: thinkingBudget.trim() ? parseInt(thinkingBudget, 10) : null,
    }
    const validation = llmSelectionSchema.safeParse(payload)
    if (!validation.success) {
      setErrorMsg(validation.error.issues[0]?.message || 'Invalid LLM settings.')
      return
    }
    try {
      setSaving(true)
      const updated = await patchUserSettings({ llm: payload })
      // Server truth, already typed LlmSelection — no casting the local payload,
      // and the topbar pill updates immediately (before onRefresh round-trips).
      useAuthStore.getState().setActiveLlm(updated.llm)
      setSavedPulse(true)
      window.setTimeout(() => setSavedPulse(false), 2500)
      toast.success('LLM settings saved', `${provider} · ${payload.model}`)
      onRefresh()
    } catch (err) {
      const msg = (err as Error).message
      setErrorMsg(msg)
      toast.error('Failed to save LLM settings', msg)
    } finally {
      setSaving(false)
    }
  }

  return (
    <section className="settings-section">
      <div className="section-title">
        <div>
          <h3>LLM Model & Provider Selection</h3>
          <span className="form-hint">Configure primary models, reasoning levels, and custom endpoints.</span>
        </div>
        {savedPulse && <span className="save-note"><Check width={13} height={13} /> Saved</span>}
      </div>

      {errorMsg && <div className="error-banner">{errorMsg}</div>}

      <form onSubmit={handleSave} className="form-grid">
        <div className="form-group">
          <label htmlFor="llm-provider">Provider</label>
          <select
            id="llm-provider" value={provider}
            onChange={(e) => {
              const next = e.target.value as LlmProvider
              setProvider(next)
              const firstModel = models.find((m) => m.provider === next)
              if (firstModel) setModel(firstModel.model)
              setCredentialId('')
              touch()
            }}
          >
            <option value="openai">OpenAI</option>
            <option value="cohere">Cohere (Command A / Model Vault)</option>
            <option value="openrouter">OpenRouter Gateway</option>
            <option value="openai_compatible">OpenAI-Compatible (Ollama, vLLM, LM Studio)</option>
            <option value="anthropic">Anthropic</option>
            <option value="google">Google Gemini</option>
          </select>
        </div>

        <div className="form-group">
          <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
            <label htmlFor="llm-model">Model</label>
            <button type="button" className="linklike" onClick={() => setCustomModelMode(!customModelMode)}>
              {customModelMode ? 'Pick from catalog' : 'Type custom model'}
            </button>
          </div>
          {customModelMode ? (
            <input
              id="llm-model" type="text" list="catalog-models-list"
              placeholder="e.g. deepseek/deepseek-r1 or o3-mini"
              value={model} onChange={(e) => { setModel(e.target.value); touch() }} required
            />
          ) : (
            <select id="llm-model" value={model} onChange={(e) => { setModel(e.target.value); touch() }}>
              {filteredModels.map((m) => (
                <option key={m.model} value={m.model}>
                  {m.display_name} {m.input_cost_per_mtok != null ? `($${m.input_cost_per_mtok}/Mtok in)` : ''}
                </option>
              ))}
              <option value={model}>Custom: {model}</option>
            </select>
          )}
          <datalist id="catalog-models-list">
            {filteredModels.map((m) => <option key={m.model} value={m.model}>{m.display_name}</option>)}
          </datalist>
        </div>

        {(provider === 'openai_compatible' || provider === 'openrouter') && (
          <div className="form-group full-width">
            <label htmlFor="llm-base-url">Base URL {provider === 'openrouter' && '(optional override)'}</label>
            <input
              id="llm-base-url" type="url"
              placeholder={provider === 'openrouter' ? 'https://openrouter.ai/api/v1' : 'http://localhost:11434/v1'}
              value={baseUrl} onChange={(e) => { setBaseUrl(e.target.value); touch() }}
              required={provider === 'openai_compatible'}
            />
            <span className="form-hint">Target endpoint for OpenAI-compatible chat completion routing.</span>
          </div>
        )}

        <div className="form-group">
          <label htmlFor="llm-credential">Vault Credential</label>
          <select id="llm-credential" value={credentialId} onChange={(e) => { setCredentialId(e.target.value); touch() }}>
            <option value="">(None / environment variable)</option>
            {credentials.filter((c) => c.provider === provider).map((c) => (
              <option key={c.credential_id} value={c.credential_id}>{c.label} (ends in {c.last4})</option>
            ))}
          </select>
        </div>

        <div className="form-group">
          <label htmlFor="llm-temp">
            Temperature ({temperature.toFixed(2)})
            {isReasoningSelected && <span className="form-hint"> — ignored on reasoning models</span>}
          </label>
          <input
            id="llm-temp" type="range" min="0" max="1" step="0.05"
            disabled={isReasoningSelected} value={temperature}
            onChange={(e) => { setTemperature(parseFloat(e.target.value)); touch() }}
          />
        </div>

        <div className="form-group">
          <label htmlFor="llm-reasoning">Reasoning Effort</label>
          <select id="llm-reasoning" value={reasoningEffort} onChange={(e) => { setReasoningEffort(e.target.value as ReasoningEffort); touch() }}>
            <option value="none">Disabled / standard model</option>
            <option value="low">Low — faster, fewer thought tokens</option>
            <option value="medium">Medium — standard balance</option>
            <option value="high">High — deep chain-of-thought analysis</option>
            <option value="xhigh">X-High — maximum reasoning depth</option>
          </select>
          <span className="form-hint">Applies to OpenAI o-series, DeepSeek-R1, and compatible reasoning engines.</span>
        </div>

        <div className="form-group">
          <label htmlFor="llm-thinking-budget">Thinking Token Budget</label>
          <input
            id="llm-thinking-budget" type="number" min="0" step="1024"
            placeholder="e.g. 4096 (optional)"
            value={thinkingBudget} onChange={(e) => { setThinkingBudget(e.target.value); touch() }}
          />
          <span className="form-hint">Maximum thinking tokens for Anthropic Claude or Gemini thinking models.</span>
        </div>

        <div className="form-group full-width form-actions">
          {savedPulse && <span className="save-note"><Check width={13} height={13} /> Settings persisted</span>}
          <button
            type="submit"
            className={`btn-primary ${savedPulse ? 'is-saved' : ''}`}
            disabled={saving || (!dirty && !savedPulse)}
            title={!dirty ? 'No changes to save' : 'Persist LLM configuration'}
          >
            {saving ? <span className="spinner" /> : savedPulse ? <Check width={13} height={13} /> : null}
            {saving ? 'Saving…' : savedPulse ? 'Saved' : 'Save LLM Settings'}
          </button>
        </div>
      </form>
    </section>
  )
}