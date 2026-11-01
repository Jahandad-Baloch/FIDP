// apps/web/src/components/settings/HitlPolicyForm.tsx
import React, { useState } from 'react'
import { patchUserSettings } from '../../lib/api'
import type { HitlPolicy, UserSettings } from '../../lib/contracts'
import { hitlPolicySchema, isValidPointerPattern } from '../../lib/schemas'
import './settings.css'

interface HitlPolicyFormProps {
  settings: UserSettings
  onRefresh: () => void
}

export const HitlPolicyForm: React.FC<HitlPolicyFormProps> = ({ settings, onRefresh }) => {
  const [policy, setPolicy] = useState<HitlPolicy>(settings.hitl || {})
  const [newPattern, setNewPattern] = useState('')
  const [newThreshold, setNewThreshold] = useState(0.95)
  const [saving, setSaving] = useState(false)
  const [errorMsg, setErrorMsg] = useState<string | null>(null)

  const handleToggle = (key: keyof HitlPolicy) => {
    setPolicy((prev) => ({
      ...prev,
      [key]: !prev[key],
    }))
  }

  const handleAddOverride = () => {
    setErrorMsg(null)
    if (!isValidPointerPattern(newPattern)) {
      setErrorMsg('Pattern must look like /transactions/*/balance')
      return
    }

    setPolicy((prev) => ({
      ...prev,
      per_field_thresholds: {
        ...(prev.per_field_thresholds || {}),
        [newPattern]: newThreshold,
      },
    }))
    setNewPattern('')
  }

  const handleRemoveOverride = (pattern: string) => {
    setPolicy((prev) => {
      const copy = { ...(prev.per_field_thresholds || {}) }
      delete copy[pattern]
      return { ...prev, per_field_thresholds: copy }
    })
  }

  const handleSave = async (e: React.SyntheticEvent<HTMLFormElement>) => {
    e.preventDefault()
    setErrorMsg(null)

    const validation = hitlPolicySchema.safeParse(policy)
    if (!validation.success) {
      setErrorMsg(validation.error.issues[0]?.message || 'Invalid HITL policy.')
      return
    }

    try {
      setSaving(true)
      await patchUserSettings({ hitl: policy as any })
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
          <h3>Human-In-The-Loop (HITL) Review Policy</h3>
          <span className="form-hint">Governs when documents and fields require manual verification.</span>
        </div>
      </div>

      {errorMsg && <div className="error-banner">{errorMsg}</div>}

      <form onSubmit={handleSave} style={{ display: 'flex', flexDirection: 'column', gap: '1.25rem' }}>
        {/* Global Confidence Threshold */}
        <div className="form-group">
          <label htmlFor="hitl-conf-slider">
            Global Confidence Threshold: {Math.round((policy.confidence_threshold ?? 0.85) * 100)}%
          </label>
          <input
            id="hitl-conf-slider"
            type="range"
            min="0"
            max="1"
            step="0.01"
            value={policy.confidence_threshold ?? 0.85}
            onChange={(e) =>
              setPolicy((prev) => ({
                ...prev,
                confidence_threshold: parseFloat(e.target.value),
              }))
            }
          />
          <span className="form-hint">
            Extractions scoring below this threshold are routed to human review.
          </span>
        </div>

        {/* Policy Flag Toggles */}
        <div style={{ display: 'flex', flexDirection: 'column', gap: '0.25rem' }}>
          <div className="toggle-group">
            <label htmlFor="toggle-unlinked">Review Unlinked Fields</label>
            <input
              id="toggle-unlinked"
              type="checkbox"
              className="toggle-input"
              checked={policy.review_unlinked ?? true}
              onChange={() => handleToggle('review_unlinked')}
            />
          </div>

          <div className="toggle-group">
            <label htmlFor="toggle-ambiguous">Review Ambiguous Candidates</label>
            <input
              id="toggle-ambiguous"
              type="checkbox"
              className="toggle-input"
              checked={policy.review_ambiguous ?? true}
              onChange={() => handleToggle('review_ambiguous')}
            />
          </div>

          <div className="toggle-group">
            <label htmlFor="toggle-fuzzy">Review Fuzzy Matches</label>
            <input
              id="toggle-fuzzy"
              type="checkbox"
              className="toggle-input"
              checked={policy.review_fuzzy ?? false}
              onChange={() => handleToggle('review_fuzzy')}
            />
          </div>

          <div className="toggle-group">
            <label htmlFor="toggle-checks">Review Failed Arithmetic Checks</label>
            <input
              id="toggle-checks"
              type="checkbox"
              className="toggle-input"
              checked={policy.review_failed_checks ?? true}
              onChange={() => handleToggle('review_failed_checks')}
            />
          </div>

          <div className="toggle-group">
            <label htmlFor="toggle-autoapprove">Auto-Approve Clean Documents</label>
            <input
              id="toggle-autoapprove"
              type="checkbox"
              className="toggle-input"
              checked={policy.auto_approve_when_clean ?? false}
              onChange={() => handleToggle('auto_approve_when_clean')}
            />
          </div>
        </div>

        {/* Per-Field Threshold Overrides */}
        <div>
          <h4 style={{ margin: '0.5rem 0' }}>Per-Field Threshold Overrides</h4>
          <table className="threshold-table">
            <thead>
              <tr>
                <th>JSON Pointer Pattern</th>
                <th style={{ width: '120px' }}>Threshold</th>
                <th style={{ width: '80px' }}>Action</th>
              </tr>
            </thead>
            <tbody>
              {Object.entries(policy.per_field_thresholds ?? {}).map(([pat, thr]) => (
                <tr key={pat}>
                  <td><code>{pat}</code></td>
                  <td>{Math.round(thr * 100)}%</td>
                  <td>
                    <button
                      type="button"
                      className="btn-danger-outline"
                      onClick={() => handleRemoveOverride(pat)}
                    >
                      Delete
                    </button>
                  </td>
                </tr>
              ))}
              <tr>
                <td>
                  <input
                    type="text"
                    placeholder="/transactions/*/balance"
                    value={newPattern}
                    onChange={(e) => setNewPattern(e.target.value)}
                  />
                </td>
                <td>
                  <input
                    type="number"
                    min="0"
                    max="1"
                    step="0.01"
                    value={newThreshold}
                    onChange={(e) => setNewThreshold(parseFloat(e.target.value))}
                  />
                </td>
                <td>
                  <button type="button" className="btn-secondary" onClick={handleAddOverride}>
                    Add
                  </button>
                </td>
              </tr>
            </tbody>
          </table>
        </div>

        <div style={{ display: 'flex', justifyContent: 'flex-end' }}>
          <button type="submit" className="btn-primary" disabled={saving}>
            {saving ? 'Saving...' : 'Save HITL Policy'}
          </button>
        </div>
      </form>
    </section>
  )
}