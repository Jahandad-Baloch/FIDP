// apps/web/src/components/settings/HitlPolicyForm.tsx

import React, { useEffect, useState } from 'react'
import { Check } from 'lucide-react'
import { patchUserSettings } from '../../lib/api'
import type { HitlPolicy, PrivacyPolicy, UserSettings } from '../../lib/contracts'
import { hitlPolicySchema, isValidPointerPattern, privacyPolicySchema } from '../../lib/schemas'
import { toast } from '../../lib/stores/toastStore'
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
  const [savedPulse, setSavedPulse] = useState(false)
  const [dirty, setDirty] = useState(false)
  const [errorMsg, setErrorMsg] = useState<string | null>(null)
  const [privacy, setPrivacy] = useState<PrivacyPolicy>(
      settings.privacy || {
        mask_account_numbers: true,
        mask_account_holder: false,
        mask_last_name: false,
      },
    )

  useEffect(() => {
    setPolicy(settings.hitl || {})
    setPrivacy(
      settings.privacy || {
        mask_account_numbers: true,
        mask_account_holder: false,
        mask_last_name: false,
      },
    )
    setDirty(false)
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [settings.updated_at])

  const touch = () => { setDirty(true); setSavedPulse(false) }

  const handleToggle = (key: keyof HitlPolicy) => {
    setPolicy((prev) => ({ ...prev, [key]: !prev[key] }))
    touch()
  }

  const handleAddOverride = () => {
    setErrorMsg(null)
    if (!isValidPointerPattern(newPattern)) {
      setErrorMsg('Pattern must look like /transactions/*/balance')
      return
    }
    setPolicy((prev) => ({
      ...prev,
      per_field_thresholds: { ...(prev.per_field_thresholds || {}), [newPattern]: newThreshold },
    }))
    setNewPattern('')
    touch()
  }

  const handleRemoveOverride = (pattern: string) => {
    setPolicy((prev) => {
      const copy = { ...(prev.per_field_thresholds || {}) }
      delete copy[pattern]
      return { ...prev, per_field_thresholds: copy }
    })
    touch()
  }

  const handleSave = async (e: React.SyntheticEvent<HTMLFormElement>) => {
    e.preventDefault()
    setErrorMsg(null)
    const normalized: HitlPolicy = {
      confidence_threshold: policy.confidence_threshold ?? 0.85,
      per_field_thresholds: policy.per_field_thresholds ?? {},
      always_review: policy.always_review ?? [],
      review_unlinked: policy.review_unlinked ?? true,
      review_ambiguous: policy.review_ambiguous ?? true,
      review_fuzzy: policy.review_fuzzy ?? false,
      review_failed_checks: policy.review_failed_checks ?? true,
      auto_approve_when_clean: policy.auto_approve_when_clean ?? false,
    }
    const validation = hitlPolicySchema.safeParse(normalized)
    if (!validation.success) {
      setErrorMsg(validation.error.issues[0]?.message || 'Invalid HITL policy.')
      return
    }
    const normalizedPrivacy: PrivacyPolicy = {
      mask_account_numbers: privacy.mask_account_numbers ?? true,
      mask_account_holder: privacy.mask_account_holder ?? false,
      mask_last_name: privacy.mask_account_holder ? false : (privacy.mask_last_name ?? false),
    }
    const privacyValidation = privacyPolicySchema.safeParse(normalizedPrivacy)
    if (!privacyValidation.success) {
      setErrorMsg(privacyValidation.error.issues[0]?.message || 'Invalid privacy masking policy.')
      return
    }

    try {
      setSaving(true)
      await patchUserSettings({ hitl: normalized, privacy: normalizedPrivacy })
      setSavedPulse(true)
      window.setTimeout(() => setSavedPulse(false), 2500)
      toast.success('HITL policy saved', `Global threshold ${Math.round((normalized.confidence_threshold ?? 0.85) * 100)}%`)
      onRefresh()
    } catch (err) {
      const msg = (err as Error).message
      setErrorMsg(msg)
      toast.error('Failed to save HITL policy', msg)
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
        {savedPulse && <span className="save-note"><Check width={13} height={13} /> Saved</span>}
      </div>

      {errorMsg && <div className="error-banner">{errorMsg}</div>}

      <form onSubmit={handleSave} style={{ display: 'flex', flexDirection: 'column', gap: 18 }}>
        <div className="form-group">
          <label htmlFor="hitl-conf-slider">
            Global Confidence Threshold: <b className="mono">{Math.round((policy.confidence_threshold ?? 0.85) * 100)}%</b>
          </label>
          <input
            id="hitl-conf-slider" type="range" min="0" max="1" step="0.01"
            value={policy.confidence_threshold ?? 0.85}
            onChange={(e) => { setPolicy((prev) => ({ ...prev, confidence_threshold: parseFloat(e.target.value) })); touch() }}
          />
          <span className="form-hint">Extractions scoring below this threshold are routed to human review.</span>
        </div>

        <div>
          <div className="toggle-group">
            <label htmlFor="toggle-unlinked">Review unlinked fields</label>
            <input id="toggle-unlinked" type="checkbox" className="toggle-input" checked={policy.review_unlinked ?? true} onChange={() => handleToggle('review_unlinked')} />
          </div>
          <div className="toggle-group">
            <label htmlFor="toggle-ambiguous">Review ambiguous candidates</label>
            <input id="toggle-ambiguous" type="checkbox" className="toggle-input" checked={policy.review_ambiguous ?? true} onChange={() => handleToggle('review_ambiguous')} />
          </div>
          <div className="toggle-group">
            <label htmlFor="toggle-fuzzy">Review fuzzy matches</label>
            <input id="toggle-fuzzy" type="checkbox" className="toggle-input" checked={policy.review_fuzzy ?? false} onChange={() => handleToggle('review_fuzzy')} />
          </div>
          <div className="toggle-group">
            <label htmlFor="toggle-checks">Review failed arithmetic checks</label>
            <input id="toggle-checks" type="checkbox" className="toggle-input" checked={policy.review_failed_checks ?? true} onChange={() => handleToggle('review_failed_checks')} />
          </div>
          <div className="toggle-group">
            <label htmlFor="toggle-autoapprove">Auto-approve clean documents (straight-through processing)</label>
            <input id="toggle-autoapprove" type="checkbox" className="toggle-input" checked={policy.auto_approve_when_clean ?? false} onChange={() => handleToggle('auto_approve_when_clean')} />
          </div>
        </div>

        <div>
          <h4 style={{ fontSize: 12.5, marginBottom: 8 }}>Per-Field Threshold Overrides</h4>
          <table className="threshold-table">
            <thead>
              <tr>
                <th>JSON Pointer Pattern</th>
                <th style={{ width: 110 }}>Threshold</th>
                <th style={{ width: 80 }}>Action</th>
              </tr>
            </thead>
            <tbody>
              {Object.entries(policy.per_field_thresholds ?? {}).map(([pat, thr]) => (
                <tr key={pat}>
                  <td><code className="mono">{pat}</code></td>
                  <td className="mono">{Math.round(thr * 100)}%</td>
                  <td>
                    <button type="button" className="btn-danger-outline" onClick={() => handleRemoveOverride(pat)}>Delete</button>
                  </td>
                </tr>
              ))}
              <tr>
                <td>
                  <input type="text" placeholder="/transactions/*/balance" value={newPattern} onChange={(e) => setNewPattern(e.target.value)} />
                </td>
                <td>
                  <input type="number" min="0" max="1" step="0.01" value={newThreshold} onChange={(e) => setNewThreshold(parseFloat(e.target.value))} />
                </td>
                <td>
                  <button type="button" className="btn btn-xs" onClick={handleAddOverride}>Add</button>
                </td>
              </tr>
            </tbody>
          </table>
        </div>
        <div>
          <h4 style={{ fontSize: 12.5, marginBottom: 4 }}>Privacy &amp; PII Masking (Bank Statements)</h4>
          <span className="form-hint" style={{ display: 'block', marginBottom: 8 }}>
            Controls whether account identifiers and holder names are redacted during extraction.
          </span>
          <div className="toggle-group">
            <label htmlFor="toggle-mask-acct">
              Mask account numbers (keep last 4 digits only, e.g. <code>****4682</code>)
            </label>
            <input
              id="toggle-mask-acct"
              type="checkbox"
              className="toggle-input"
              checked={privacy.mask_account_numbers ?? true}
              onChange={() => {
                setPrivacy((p) => ({ ...p, mask_account_numbers: !(p.mask_account_numbers ?? true) }))
                touch()
              }}
            />
          </div>
          <div className="toggle-group">
            <label htmlFor="toggle-mask-holder">
              Mask full account holder name (e.g. <code>J*** A***</code>)
            </label>
            <input
              id="toggle-mask-holder"
              type="checkbox"
              className="toggle-input"
              checked={privacy.mask_account_holder ?? false}
              onChange={() => {
                setPrivacy((p) => {
                  const next = !(p.mask_account_holder ?? false)
                  return {
                    ...p,
                    mask_account_holder: next,
                    mask_last_name: next ? false : p.mask_last_name,
                  }
                })
                touch()
              }}
            />
          </div>
          <div className="toggle-group">
            <label htmlFor="toggle-mask-last-name">
              Mask last name only (e.g. <code>John A***</code>)
            </label>
            <input
              id="toggle-mask-last-name"
              type="checkbox"
              className="toggle-input"
              disabled={privacy.mask_account_holder ?? false}
              checked={!privacy.mask_account_holder && (privacy.mask_last_name ?? false)}
              onChange={() => {
                setPrivacy((p) => ({ ...p, mask_last_name: !(p.mask_last_name ?? false) }))
                touch()
              }}
            />
          </div>
        </div>
        <div className="form-actions">
          {savedPulse && <span className="save-note"><Check width={13} height={13} /> Policy persisted</span>}
          <button
            type="submit"
            className={`btn-primary ${savedPulse ? 'is-saved' : ''}`}
            disabled={saving || (!dirty && !savedPulse)}
            title={!dirty ? 'No changes to save' : 'Persist review policy'}
          >
            {saving ? <span className="spinner" /> : savedPulse ? <Check width={13} height={13} /> : null}
            {saving ? 'Saving…' : savedPulse ? 'Saved' : 'Save HITL Policy'}
          </button>
        </div>
      </form>
    </section>
  )
}