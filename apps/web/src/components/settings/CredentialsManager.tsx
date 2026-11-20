// apps/web/src/components/settings/CredentialsManager.tsx

import React, { useCallback, useEffect, useState } from 'react'
import { createCredential, deleteCredential, listCredentials } from '../../lib/api'
import type { LlmProvider, ProviderCredentialCreate, ProviderCredentialView } from '../../lib/contracts'
import { credentialFormSchema } from '../../lib/schemas'
import { toast } from '../../lib/stores/toastStore'
import './settings.css'

interface CredentialsManagerProps {
  credentials?: ProviderCredentialView[]
  onRefresh?: () => void
}

export const CredentialsManager: React.FC<CredentialsManagerProps> = ({
  credentials: initialCredentials, onRefresh,
}) => {
  const [credentials, setCredentials] = useState<ProviderCredentialView[]>(
    Array.isArray(initialCredentials) ? initialCredentials : [],
  )
  const [prevInitial, setPrevInitial] = useState(initialCredentials)
  if (initialCredentials !== prevInitial) {
    setPrevInitial(initialCredentials)
    if (Array.isArray(initialCredentials)) {
      setCredentials(initialCredentials)
    }
  }

  const [isModalOpen, setIsModalOpen] = useState(false)
  const [provider, setProvider] = useState<LlmProvider>('openai')
  const [label, setLabel] = useState('')
  const [apiKey, setApiKey] = useState('')
  const [formError, setFormError] = useState<string | null>(null)
  const [isSubmitting, setIsSubmitting] = useState(false)

  const fetchCredentials = useCallback(async () => {
    try {
      const data = await listCredentials()
      if (Array.isArray(data)) setCredentials(data)
    } catch (err) {
      console.error('Failed to load credentials:', err)
    }
  }, [])

  useEffect(() => {
    if (!initialCredentials) {
      let ignore = false
      listCredentials()
        .then((data) => {
          if (!ignore && Array.isArray(data)) setCredentials(data)
        })
        .catch((err) => {
          console.error('Failed to load credentials:', err)
        })
      return () => {
        ignore = true
      }
    }
  }, [initialCredentials])

  const handleCreateCredential = async (e: React.SyntheticEvent<HTMLFormElement>) => {
    e.preventDefault()
    setFormError(null)
    const result = credentialFormSchema.safeParse({ provider, label, api_key: apiKey })
    if (!result.success) {
      setFormError(result.error.issues[0]?.message || 'Invalid credential form data.')
      return
    }
    try {
      setIsSubmitting(true)
      const created = await createCredential({ provider, label, api_key: apiKey } as ProviderCredentialCreate)
      setCredentials((prev) => [created, ...(Array.isArray(prev) ? prev : [])])
      setLabel('')
      setApiKey('')
      setIsModalOpen(false)
      toast.success('Credential encrypted & stored', `${created.label} · ends in ${created.last4}`)
      onRefresh?.()
    } catch (err) {
      setFormError((err as Error).message)
    } finally {
      setIsSubmitting(false)
    }
  }

  const handleDelete = async (credentialId: string, credLabel: string) => {
    if (!confirm(`Revoke credential "${credLabel}"? Runs using it will fail until reconfigured.`)) return
    try {
      await deleteCredential(credentialId)
      setCredentials((prev) => prev.filter((c) => c.credential_id !== credentialId))
      await fetchCredentials()
      onRefresh?.()
      toast.info('Credential revoked', credLabel)
    } catch (err) {
      toast.error('Revoke failed', (err as Error).message)
    }
  }

  return (
    <section className="settings-section">
      <div className="section-title">
        <div>
          <h3>Provider Credentials Vault</h3>
          <span className="form-hint">Encrypted using Fernet at rest. Keys are write-only and never returned by the API.</span>
        </div>
        <button type="button" className="btn-primary" onClick={() => setIsModalOpen(true)}>Add Credential</button>
      </div>

      <table className="credentials-table">
        <thead>
          <tr><th>Provider</th><th>Label</th><th>Masked Key</th><th>Status</th><th>Actions</th></tr>
        </thead>
        <tbody>
          {credentials.length === 0 ? (
            <tr><td colSpan={5} style={{ textAlign: 'center', color: 'var(--faint)', padding: 20 }}>No active provider credentials configured.</td></tr>
          ) : (
            credentials.map((c) => (
              <tr key={c.credential_id} className="credential-row">
                <td><span className="chip chip-type">{c.provider}</span></td>
                <td><b style={{ color: 'var(--hi)' }}>{c.label}</b></td>
                <td><span className="credential-mask">•••• •••• {c.last4}</span></td>
                <td><span className="chip chip-green">{c.status}</span></td>
                <td>
                  <button type="button" className="btn-danger-outline" onClick={() => handleDelete(c.credential_id, c.label)}>Revoke</button>
                </td>
              </tr>
            ))
          )}
        </tbody>
      </table>

      {isModalOpen && (
        <div className="upload-modal-overlay" onClick={() => !isSubmitting && setIsModalOpen(false)}>
          <div className="upload-modal" onClick={(e) => e.stopPropagation()} role="dialog" aria-modal="true" aria-label="Add provider credential">
            <div className="upload-modal-header">
              <h3>Add Provider Credential</h3>
              <button type="button" className="icon-btn" onClick={() => setIsModalOpen(false)} aria-label="Close">✕</button>
            </div>
            {formError && <div className="error-banner">{formError}</div>}
            <form onSubmit={handleCreateCredential} style={{ display: 'flex', flexDirection: 'column', gap: 14 }}>
              <div className="form-group">
                <label htmlFor="provider-select">Provider</label>
                <select id="provider-select" value={provider} onChange={(e) => setProvider(e.target.value as LlmProvider)}>
                  <option value="openai">OpenAI</option>
                  <option value="cohere">Cohere</option>
                  <option value="anthropic">Anthropic</option>
                  <option value="google">Google Gemini</option>
                  <option value="openai_compatible">OpenAI-Compatible (Ollama, vLLM)</option>
                  <option value="openrouter">OpenRouter</option>
                </select>
              </div>
              <div className="form-group">
                <label htmlFor="cred-label">Label</label>
                <input id="cred-label" type="text" placeholder="e.g. Production OpenAI" value={label} onChange={(e) => setLabel(e.target.value)} required />
              </div>
              <div className="form-group">
                <label htmlFor="cred-key">API Key</label>
                <input id="cred-key" type="password" placeholder="sk-…" value={apiKey} onChange={(e) => setApiKey(e.target.value)} required />
              </div>
              <div className="upload-modal-actions">
                <button type="button" className="btn" onClick={() => setIsModalOpen(false)} disabled={isSubmitting}>Cancel</button>
                <button type="submit" className="btn-primary" disabled={isSubmitting}>
                  {isSubmitting ? <span className="spinner" /> : null}
                  {isSubmitting ? 'Encrypting…' : 'Save Key'}
                </button>
              </div>
            </form>
          </div>
        </div>
      )}
    </section>
  )
}