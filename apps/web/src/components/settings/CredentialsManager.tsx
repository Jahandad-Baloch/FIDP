// apps/web/src/components/settings/CredentialsManager.tsx
import React, { useCallback, useEffect, useState } from 'react'
import { createCredential, deleteCredential, listCredentials } from '../../lib/api'
import type { LlmProvider, ProviderCredentialCreate, ProviderCredentialView } from '../../lib/contracts'
import { credentialFormSchema } from '../../lib/schemas'
import './settings.css'

interface CredentialsManagerProps {
  credentials?: ProviderCredentialView[]
  onRefresh?: () => void
}

// Fetch credentials via GET /api/v1/settings/credentials
export const CredentialsManager: React.FC<CredentialsManagerProps> = ({
  credentials: initialCredentials,
  onRefresh,
}) => {
  const [credentials, setCredentials] = useState<ProviderCredentialView[]>(
    Array.isArray(initialCredentials) ? initialCredentials : []
  )
  const [isModalOpen, setIsModalOpen] = useState(false)
  const [provider, setProvider] = useState<LlmProvider>('openai')
  const [label, setLabel] = useState('')
  const [apiKey, setApiKey] = useState('')
  const [formError, setFormError] = useState<string | null>(null)
  const [isSubmitting, setIsSubmitting] = useState(false)

  const fetchCredentials = useCallback(async () => {
    try {
      const data = await listCredentials()
      if (Array.isArray(data)) {
        setCredentials(data)
      }
    } catch (err) {
      console.error('Failed to load credentials:', err)
    }
  }, [])

  useEffect(() => {
    fetchCredentials()
  }, [fetchCredentials])

  useEffect(() => {
    if (Array.isArray(initialCredentials) && initialCredentials.length > 0) {
      setCredentials(initialCredentials)
    }
  }, [initialCredentials])

  const handleCreateCredential = async (e: React.SyntheticEvent<HTMLFormElement>) => {
    e.preventDefault()
    setFormError(null)

    const result = credentialFormSchema.safeParse({
      provider,
      label,
      api_key: apiKey,
    })

    if (!result.success) {
      setFormError(result.error.issues[0]?.message || 'Invalid credential form data.')
      return
    }

    try {
      setIsSubmitting(true)
      const created = await createCredential({
        provider,
        label,
        api_key: apiKey,
      } as ProviderCredentialCreate)

      // Immediately display the newly created credential
      setCredentials((prev) => [created, ...(Array.isArray(prev) ? prev : [])])
      setLabel('')
      setApiKey('')
      setIsModalOpen(false)

      // Notify parent without destroying local state
      onRefresh?.()
    } catch (err) {
      setFormError((err as Error).message)
    } finally {
      setIsSubmitting(false)
    }
  }

  const handleDelete = async (credentialId: string) => {
    if (confirm('Revoke this API credential?')) {
      try {
        await deleteCredential(credentialId)
        setCredentials((prev) =>
          Array.isArray(prev) ? prev.filter((c) => c.credential_id !== credentialId) : []
        )
        await fetchCredentials()
        onRefresh?.()
      } catch (err) {
        alert((err as Error).message)
      }
    }
  }

  const credList = Array.isArray(credentials) ? credentials : []

  return (
    <section className="settings-section">
      <div className="section-title">
        <div>
          <h3>Provider Credentials Vault</h3>
          <span className="form-hint">Encrypted using Fernet at-rest. Keys are write-only.</span>
        </div>
        <button
          type="button"
          className="btn-primary"
          onClick={() => setIsModalOpen(true)}
        >
          Add Credential
        </button>
      </div>

      <table className="credentials-table">
        <thead>
          <tr>
            <th>Provider</th>
            <th>Label</th>
            <th>Masked Key</th>
            <th>Status</th>
            <th>Actions</th>
          </tr>
        </thead>
        <tbody>
          {credList.length === 0 ? (
            <tr>
              <td colSpan={5} style={{ textAlign: 'center', color: '#9ca3af', padding: '1rem' }}>
                No active provider credentials configured.
              </td>
            </tr>
          ) : (
            credList.map((c) => (
              <tr key={c.credential_id} className="credential-row">
                <td><span className="type-badge">{c.provider}</span></td>
                <td><b>{c.label}</b></td>
                <td>
                  <span className="credential-mask">&bull;&bull;&bull;&bull; &bull;&bull;&bull;&bull; {c.last4}</span>
                </td>
                <td><span className="review-chip clean">{c.status}</span></td>
                <td>
                  <button
                    type="button"
                    className="btn-danger-outline"
                    onClick={() => handleDelete(c.credential_id)}
                  >
                    Revoke
                  </button>
                </td>
              </tr>
            ))
          )}
        </tbody>
      </table>

      {/* Add Credential Modal */}
      {isModalOpen && (
        <div className="upload-modal-overlay">
          <div className="upload-modal">
            <div className="upload-modal-header">
              <h3>Add Provider Credential</h3>
              <button type="button" className="btn-secondary" onClick={() => setIsModalOpen(false)}>
                &times;
              </button>
            </div>

            {formError && <div className="error-banner">{formError}</div>}

            <form onSubmit={handleCreateCredential} style={{ display: 'flex', flexDirection: 'column', gap: '1rem' }}>
              <div className="form-group">
                <label htmlFor="provider-select">Provider</label>
                <select
                  id="provider-select"
                  value={provider}
                  onChange={(e) => setProvider(e.target.value as LlmProvider)}
                >
                  <option value="openai">OpenAI</option>
                  <option value="anthropic">Anthropic</option>
                  <option value="google">Google Gemini</option>
                  <option value="openai_compatible">OpenAI-Compatible (Ollama, vLLM)</option>
                  <option value="openrouter">OpenRouter</option>
                </select>
              </div>

              <div className="form-group">
                <label htmlFor="cred-label">Label</label>
                <input
                  id="cred-label"
                  type="text"
                  placeholder="e.g. Production OpenAI"
                  value={label}
                  onChange={(e) => setLabel(e.target.value)}
                  required
                />
              </div>

              <div className="form-group">
                <label htmlFor="cred-key">API Key</label>
                <input
                  id="cred-key"
                  type="password"
                  placeholder="sk-..."
                  value={apiKey}
                  onChange={(e) => setApiKey(e.target.value)}
                  required
                />
              </div>

              <div className="upload-modal-actions">
                <button
                  type="button"
                  className="btn-secondary"
                  onClick={() => setIsModalOpen(false)}
                  disabled={isSubmitting}
                >
                  Cancel
                </button>
                <button
                  type="submit"
                  className="btn-primary"
                  disabled={isSubmitting}
                >
                  {isSubmitting ? 'Encrypting...' : 'Save Key'}
                </button>
              </div>
            </form>
          </div>
        </div>
      )}
    </section>
  )
}