// apps/web/src/components/settings/ModelSettingsForm.tsx
import React, { useState } from 'react'
import { patchUserSettings } from '../../lib/api'
import type { ModelCatalogEntry, ProviderCredentialView, UserSettings } from '../../lib/contracts'
import { llmSelectionSchema } from '../../lib/schemas'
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
  const [provider, setProvider] = useState(settings.llm.provider)
  const [model, setModel] = useState(settings.llm.model)
  const [temperature, setTemperature] = useState(settings.llm.temperature ?? 0.0)
  const [baseUrl, setBaseUrl] = useState(settings.llm.base_url || '')
  const [credentialId, setCredentialId] = useState(settings.llm.credential_id || '')
  const [saving, setSaving] = useState(false)
  const [errorMsg, setErrorMsg] = useState<string | null>(null)

  const filteredModels = models.filter((m) => m.provider === provider)

  const handleSave = async (e: React.SyntheticEvent<HTMLFormElement>) => {
    e.preventDefault()
    setErrorMsg(null)

    const payload = {
      provider,
      model,
      temperature,
      base_url: baseUrl.trim() || null,
      credential_id: credentialId || null,
      max_output_tokens: settings.llm.max_output_tokens ?? null,
    }

    const validation = llmSelectionSchema.safeParse(payload)
    if (!validation.success) {
      setErrorMsg(validation.error.issues[0]?.message || 'Invalid LLM settings.')
      return
    }

    try {
      setSaving(true)
      await patchUserSettings({ llm: payload })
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
          <span className="form-hint">Configure primary models and endpoints for extractions.</span>
        </div>
      </div>

      {errorMsg && <div className="error-banner">{errorMsg}</div>}

      <form onSubmit={handleSave} className="form-grid">
        <div className="form-group">
          <label htmlFor="llm-provider">Provider</label>
          <select
            id="llm-provider"
            value={provider}
            onChange={(e) => {
              const next = e.target.value as any
              setProvider(next)
              const firstModel = models.find((m) => m.provider === next)
              if (firstModel) setModel(firstModel.model)
            }}
          >
            <option value="openai">OpenAI</option>
            <option value="anthropic">Anthropic</option>
            <option value="google">Google</option>
            <option value="openai_compatible">OpenAI-Compatible (Local)</option>
          </select>
        </div>

        <div className="form-group">
          <label htmlFor="llm-model">Model</label>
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
          </select>
        </div>

        {provider === 'openai_compatible' && (
          <div className="form-group full-width">
            <label htmlFor="llm-base-url">Base URL</label>
            <input
              id="llm-base-url"
              type="url"
              placeholder="http://localhost:11434/v1"
              value={baseUrl}
              onChange={(e) => setBaseUrl(e.target.value)}
              required
            />
            <span className="form-hint">Ollama, vLLM, or LM Studio OpenAI-compatible endpoint.</span>
          </div>
        )}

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

        <div className="form-group">
          <label htmlFor="llm-temp">Temperature ({temperature})</label>
          <input
            id="llm-temp"
            type="range"
            min="0"
            max="1"
            step="0.05"
            value={temperature}
            onChange={(e) => setTemperature(parseFloat(e.target.value))}
          />
        </div>

        <div className="form-group full-width" style={{ display: 'flex', justifyContent: 'flex-end' }}>
          <button type="submit" className="btn-primary" disabled={saving}>
            {saving ? 'Saving...' : 'Save LLM Settings'}
          </button>
        </div>
      </form>
    </section>
  )
}