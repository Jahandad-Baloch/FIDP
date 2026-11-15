// apps/web/src/components/dialogs/ConflictModal.tsx
import React, { useEffect, useMemo } from 'react'
import { AlertTriangle, RefreshCw, Save, X } from 'lucide-react'
import type { AnyResult } from '../../lib/contracts'
import { useDraftStore } from '../../lib/stores/draftStore'
import './dialogs.css'

interface ConflictModalProps {
  serverResult: AnyResult
  busy?: boolean
  error?: string | null
  onOverwrite: () => void
  onReloadServer: () => void
  onCancel: () => void
}

/** Flatten JSON into pointer → serialized leaf value for a precise field-level diff. */
function leafMap(value: unknown, base = '', out = new Map<string, string>()): Map<string, string> {
  if (value === null || typeof value !== 'object') {
    out.set(base, JSON.stringify(value ?? null))
    return out
  }
  if (Array.isArray(value)) {
    if (value.length === 0) out.set(base, '[]')
    value.forEach((v, i) => leafMap(v, `${base}/${i}`, out))
    return out
  }
  const entries = Object.entries(value as Record<string, unknown>)
  if (entries.length === 0) out.set(base, '{}')
  for (const [k, v] of entries) {
    leafMap(v, `${base}/${k.replace(/~/g, '~0').replace(/\//g, '~1')}`, out)
  }
  return out
}

export const ConflictModal: React.FC<ConflictModalProps> = ({
  serverResult, busy = false, error = null, onOverwrite, onReloadServer, onCancel,
}) => {
  const workingJson = useDraftStore((s) => s.workingJson)
  const baseVersion = useDraftStore((s) => s.baseVersion)
  const sameVersion = serverResult.version === baseVersion

  const diffPointers = useMemo(() => {
    const local = leafMap(workingJson)
    const server = leafMap(serverResult.extraction)
    const keys = new Set([...local.keys(), ...server.keys()])
    const changed: string[] = []
    for (const k of keys) {
      if (local.get(k) !== server.get(k)) changed.push(k || '/')
    }
    return changed.sort()
  }, [workingJson, serverResult.extraction])

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => { if (e.key === 'Escape' && !busy) onCancel() }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [busy, onCancel])

  return (
    <div className="conflict-modal-overlay" onClick={() => !busy && onCancel()}>
      <div
        className="conflict-modal"
        onClick={(e) => e.stopPropagation()}
        role="dialog"
        aria-modal="true"
        aria-label="Version conflict detected"
      >
        <div className="conflict-header">
          <h3><AlertTriangle width={15} height={15} /> Version Conflict Detected</h3>
          <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
            <span className="conflict-tag">HTTP 409</span>
            <button type="button" className="icon-btn" onClick={onCancel} disabled={busy} aria-label="Close conflict dialog">
              <X width={14} height={14} />
            </button>
          </div>
        </div>

        {sameVersion ? (
          <div className="conflict-same-note">
            The server reported a conflict but both sides are at <b>v{baseVersion}</b> — no concurrent
            version exists. Retrying will re-attempt the save against the current server state; if the
            rejection was caused by the payload itself, the exact server reason will be shown instead
            of this dialog.
          </div>
        ) : (
          <p className="conflict-notice">
            This document was modified concurrently. Your edits started from <b>v{baseVersion}</b>, but
            the server is now at <b>v{serverResult.version}</b>.
          </p>
        )}

        <div className="conflict-diff-summary">
          <span>
            <b style={{ color: 'var(--hi)' }}>{diffPointers.length}</b> field{diffPointers.length === 1 ? '' : 's'} differ
            between your edits and the server:
          </span>
          {diffPointers.slice(0, 6).map((p) => (
            <span key={p} className="conflict-chip" title={p}>{p}</span>
          ))}
          {diffPointers.length > 6 && <span className="conflict-chip">+{diffPointers.length - 6} more</span>}
          {diffPointers.length === 0 && <span className="conflict-chip">metadata / provenance only</span>}
        </div>

        <div className="diff-preview-container">
          <div className="diff-column">
            <h4>Your Local Edits (base v{baseVersion})</h4>
            <pre>{JSON.stringify(workingJson, null, 2)}</pre>
          </div>
          <div className="diff-column">
            <h4>Latest Server Version (v{serverResult.version})</h4>
            <pre>{JSON.stringify(serverResult.extraction, null, 2)}</pre>
          </div>
        </div>

        {error && <div className="error-banner conflict-error"><AlertTriangle width={14} height={14} /><span>{error}</span></div>}

        <div className="conflict-actions">
          <button type="button" className="btn-secondary" onClick={onCancel} disabled={busy}>
            Cancel
          </button>
          {!sameVersion && (
            <button type="button" className="btn-reload" onClick={onReloadServer} disabled={busy}>
              <RefreshCw width={12} height={12} /> Reload Server Version
            </button>
          )}
          <button type="button" className="btn-overwrite" onClick={onOverwrite} disabled={busy}>
            {busy ? <span className="spinner" /> : <Save width={12} height={12} />}
            {busy ? 'Saving…' : sameVersion ? 'Retry Save' : 'Overwrite with My Edits'}
          </button>
        </div>
      </div>
    </div>
  )
}