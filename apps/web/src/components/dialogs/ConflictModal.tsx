// apps/web/src/components/dialogs/ConflictModal.tsx
import React from 'react'
import type { AnyResult } from '../../lib/contracts'
import { useDraftStore } from '../../lib/stores/draftStore'
import '../review/review.css'

interface ConflictModalProps {
  serverResult: AnyResult
  onOverwrite: () => void
  onReloadServer: () => void
  onCancel: () => void
}

export const ConflictModal: React.FC<ConflictModalProps> = ({
  serverResult,
  onOverwrite,
  onReloadServer,
  onCancel,
}) => {
  const workingJson = useDraftStore((s) => s.workingJson)
  const baseVersion = useDraftStore((s) => s.baseVersion)

  return (
    <div className="conflict-modal-overlay">
      <div className="conflict-modal">
        <div className="conflict-header">
          <h3>Version Conflict Detected</h3>
          <span className="conflict-tag">HTTP 409</span>
        </div>
        <p className="conflict-notice">
          This document was modified concurrently. Your edits started from <b>v{baseVersion}</b>, but
          the server is now at <b>v{serverResult.version}</b>.
        </p>

        <div className="diff-preview-container">
          <div className="diff-column">
            <h4>Your Local Edits</h4>
            <pre>{JSON.stringify(workingJson, null, 2)}</pre>
          </div>
          <div className="diff-column">
            <h4>Latest Server Version (v{serverResult.version})</h4>
            <pre>{JSON.stringify(serverResult.extraction, null, 2)}</pre>
          </div>
        </div>

        <div className="conflict-actions">
          <button type="button" className="btn-secondary" onClick={onCancel}>
            Cancel
          </button>
          <button type="button" className="btn-reload" onClick={onReloadServer}>
            Reload Server Version
          </button>
          <button type="button" className="btn-overwrite" onClick={onOverwrite}>
            Overwrite with My Edits
          </button>
        </div>
      </div>
    </div>
  )
}