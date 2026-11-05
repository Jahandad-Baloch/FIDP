// apps/web/src/components/settings/ModelSettingsForm.tsx
import React, { useState } from 'react'
import { patchUserSettings } from '../../lib/api'
import type {
  LlmProvider,
  ModelCatalogEntry,
  ProviderCredentialView,
  UserSettings,
} from '../../lib/contracts'
import { llmSelectionSchema, type ReasoningEffort } from '../../lib/schemas'
import './settings.css'

interface ModelSettingsFormProps {
  settings: UserSettings
  models: ModelCatalogEntry[]
  credentials: ProviderCredentialView[]
  onRefresh: () => void
}

export const ModelSettingsForm: React.FC<ModelSettingsFormProps> = ({
  settings,
  models,
  credentials,
  onRefresh,
}) => {
  const [provider, setProvider] = useState<LlmProvider>(settings.llm.provider)
  const [model, setModel] = useState<string>(settings.llm.model)
  const [temperature, setTemperature] = useState<number>(settings.llm.temperature ?? 0.0)
  const [baseUrl, setBaseUrl] = useState<string>(settings.llm.base_url || '')
  const [credentialId, setCredentialId] = useState<string>(settings.llm.credential_id || '')
  const [reasoningEffort, setReasoningEffort] = useState<ReasoningEffort | 'none'>(
    settings.llm.reasoning_effort || 'none'
  )
  const [thinkingBudget, setThinkingBudget] = useState<string>(
    settings.llm.thinking_budget ? String(settings.llm.thinking_budget) : ''
  )
  const [saving, setSaving] = useState(false)
  const [errorMsg, setErrorMsg] = useState<string | null>(null)
  const [customModelMode, setCustomModelMode] = useState<boolean>(
    !models.some((m) => m.provider === settings.llm.provider && m.model === settings.llm.model)
  )

  const filteredModels = models.filter((m) => m.provider === provider)

  const isReasoningSelected =
    reasoningEffort !== 'none' ||
    ['o1', 'o3', 'o4', 'deepseek-r1', 'deepseek-reasoner'].some((p) =>
      model.toLowerCase().includes(p)
    )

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
      await patchUserSettings({ llm: payload as any })
      onRefresh()
    } catch (err) {
      setErrorMsg((err as Error).message)
    } finally {
      setSaving(false)
    }
  }

  return (
    <section className="settings-section">
      <div className="section-title">
        <div>
          <h3>LLM Model & Provider Selection</h3>
          <span className="form-hint">
            Configure primary models, reasoning levels, and custom endpoints.
          </span>
        </div>
      </div>

      {errorMsg && <div className="error-banner">{errorMsg}</div>}

      <form onSubmit={handleSave} className="form-grid">
        {/* Provider Selection */}
        <div className="form-group">
          <label htmlFor="llm-provider">Provider</label>
          <select
            id="llm-provider"
            value={provider}
            onChange={(e) => {
              const next = e.target.value as LlmProvider
              setProvider(next)
              const firstModel = models.find((m) => m.provider === next)
              if (firstModel) setModel(firstModel.model)
            }}
          >
            <option value="openai">OpenAI</option>
            <option value="openrouter">OpenRouter Gateway</option>
            <option value="openai_compatible">OpenAI-Compatible (Ollama, vLLM, LM Studio)</option>
            <option value="anthropic">Anthropic</option>
            <option value="google">Google Gemini</option>
          </select>
        </div>

        {/* Model Selection with Custom Input Fallback */}
        <div className="form-group">
          <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
            <label htmlFor="llm-model">Model</label>
            <button
              type="button"
              className="text-xs text-indigo-400 hover:underline"
              onClick={() => setCustomModelMode(!customModelMode)}
              style={{ background: 'none', border: 'none', cursor: 'pointer', padding: 0 }}
            >
              {customModelMode ? 'Pick from catalog' : 'Type custom model'}
            </button>
          </div>

          {customModelMode ? (
            <input
              id="llm-model"
              type="text"
              list="catalog-models-list"
              placeholder="e.g. deepseek/deepseek-r1 or o3-mini"
              value={model}
              onChange={(e) => setModel(e.target.value)}
              required
            />
          ) : (
            <select
              id="llm-model"
              value={model}
              onChange={(e) => setModel(e.target.value)}
            >
              {filteredModels.map((m) => (
                <option key={m.model} value={m.model}>
                  {m.display_name} {m.input_cost_per_mtok ? `($${m.input_cost_per_mtok}/Mtok)` : ''}
                </option>
              ))}
              <option value={model}>Custom: {model}</option>
            </select>
          )}

          <datalist id="catalog-models-list">
            {filteredModels.map((m) => (
              <option key={m.model} value={m.model}>
                {m.display_name}
              </option>
            ))}
          </datalist>
        </div>

        {/* Base URL (Required for local/compatible, optional for OpenRouter) */}
        {(provider === 'openai_compatible' || provider === 'openrouter') && (
          <div className="form-group full-width">
            <label htmlFor="llm-base-url">
              Base URL {provider === 'openrouter' && '(Optional Override)'}
            </label>
            <input
              id="llm-base-url"
              type="url"
              placeholder={
                provider === 'openrouter'
                  ? 'https://openrouter.ai/api/v1'
                  : 'http://localhost:11434/v1'
              }
              value={baseUrl}
              onChange={(e) => setBaseUrl(e.target.value)}
              required={provider === 'openai_compatible'}
            />
            <span className="form-hint">
              Target endpoint for OpenAI-compatible chat completion routing.
            </span>
          </div>
        )}

        {/* Credential Selector */}
        <div className="form-group">
          <label htmlFor="llm-credential">Vault Credential</label>
          <select
            id="llm-credential"
            value={credentialId}
            onChange={(e) => setCredentialId(e.target.value)}
          >
            <option value="">(None / Environment Variable)</option>
            {credentials
              .filter((c) => c.provider === provider)
              .map((c) => (
                <option key={c.credential_id} value={c.credential_id}>
                  {c.label} (ends in {c.last4})
                </option>
              ))}
          </select>
        </div>

        {/* Temperature (Auto-suppressed for reasoning models) */}
        <div className="form-group">
          <label htmlFor="llm-temp">
            Temperature ({temperature})
            {isReasoningSelected && (
              <span className="text-amber-400 text-xs ml-2">
                (Ignored on reasoning models)
              </span>
            )}
          </label>
          <input
            id="llm-temp"
            type="range"
            min="0"
            max="1"
            step="0.05"
            disabled={isReasoningSelected}
            value={temperature}
            onChange={(e) => setTemperature(parseFloat(e.target.value))}
          />
        </div>

        {/* Reasoning Effort (OpenAI o1/o3/o4 and DeepSeek via OpenRouter) */}
        <div className="form-group">
          <label htmlFor="llm-reasoning">Reasoning Effort</label>
          <select
            id="llm-reasoning"
            value={reasoningEffort}
            onChange={(e) => setReasoningEffort(e.target.value as ReasoningEffort)}
          >
            <option value="none">Disabled / Standard Model</option>
            <option value="low">Low (Faster, fewer thought tokens)</option>
            <option value="medium">Medium (Standard balance)</option>
            <option value="high">High (Deep chain-of-thought analysis)</option>
            <option value="xhigh">X-High (Maximum reasoning depth)</option>
          </select>
          <span className="form-hint">
            Applies to OpenAI o-series, DeepSeek-R1, and compatible reasoning engines.
          </span>
        </div>

        {/* Thinking Budget (Anthropic / Gemini Thinking) */}
        <div className="form-group">
          <label htmlFor="llm-thinking-budget">Thinking Token Budget</label>
          <input
            id="llm-thinking-budget"
            type="number"
            min="0"
            step="1024"
            placeholder="e.g. 4096 (optional)"
            value={thinkingBudget}
            onChange={(e) => setThinkingBudget(e.target.value)}
          />
          <span className="form-hint">
            Specifies maximum thinking tokens for Anthropic Claude 3.7 or Gemini 2.0.
          </span>
        </div>

        {/* Form Submission */}
        <div
          className="form-group full-width"
          style={{ display: 'flex', justifyContent: 'flex-end', marginTop: '0.5rem' }}
        >
          <button type="submit" className="btn-primary" disabled={saving}>
            {saving ? 'Saving...' : 'Save LLM Settings'}
          </button>
        </div>
      </form>
    </section>
  )
}