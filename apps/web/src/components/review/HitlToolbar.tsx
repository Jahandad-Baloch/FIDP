// apps/web/src/components/review/HitlToolbar.tsx
import React, { useState } from 'react'
import { Download } from 'lucide-react'
import { resumeRun, saveDocumentResult, VersionConflictError, getDocumentResult } from '../../lib/api'
import type { AnyResult, DocumentRecord } from '../../lib/contracts'
import { useDraftStore } from '../../lib/stores/draftStore'
import { ConflictModal } from '../dialogs/ConflictModal'
import { ExportModal } from '../dialogs/ExportModal'
import './review.css'

interface HitlToolbarProps {
  record: DocumentRecord
  currentRunId?: string
  onRefresh: () => void
}

export const HitlToolbar: React.FC<HitlToolbarProps> = ({ record, currentRunId, onRefresh }) => {
  const { workingJson, baseVersion, fieldMeta, nodeIds, provenance, corrections, initDraft } = useDraftStore()
  const [saving, setSaving] = useState(false)
  const [conflictServerResult, setConflictServerResult] = useState<AnyResult | null>(null)
  const [rejectPrompt, setRejectPrompt] = useState(false)
  const [rejectComment, setRejectComment] = useState('')
  const [isExportOpen, setIsExportOpen] = useState(false)

  const handleSaveOnly = async (overrideBaseVersion?: number): Promise<AnyResult | null> => {
    setSaving(true)
    try {
      const saved = await saveDocumentResult(record.document_id, {
        base_version: overrideBaseVersion ?? baseVersion,
        extraction: workingJson as Record<string, unknown>,
        field_meta: fieldMeta,
        node_ids: nodeIds,
        provenance: provenance || undefined,
        corrections,
      })
      initDraft(saved)
      onRefresh()
      return saved
    } catch (err) {
      if (err instanceof VersionConflictError) {
        const latest = await getDocumentResult(record.document_id)
        setConflictServerResult(latest)
      } else {
        alert((err as Error).message)
      }
      return null
    } finally {
      setSaving(false)
    }
  }

  const handleApprove = async () => {
    if (!currentRunId) return
    try {
      await resumeRun(currentRunId, {
        action: 'approve',
        user_id: 'usr_current',
      })
      onRefresh()
    } catch (err) {
      alert((err as Error).message)
    }
  }

  const handleSaveAndApprove = async () => {
    const saved = await handleSaveOnly()
    if (!saved || !currentRunId) return
    try {
      await resumeRun(currentRunId, {
        action: 'edit_and_approve',
        user_id: 'usr_current',
        result_version: saved.version,
      })
      onRefresh()
    } catch (err) {
      alert((err as Error).message)
    }
  }

  const handleRejectSubmit = async () => {
    if (!currentRunId || !rejectComment.trim()) return
    try {
      await resumeRun(currentRunId, {
        action: 'reject',
        user_id: 'usr_current',
        comment: rejectComment,
      })
      setRejectPrompt(false)
      onRefresh()
    } catch (err) {
      alert((err as Error).message)
    }
  }

  const handleRerun = async () => {
    if (!currentRunId) return
    if (confirm('Re-run extraction from the beginning?')) {
      await resumeRun(currentRunId, {
        action: 'rerun',
        user_id: 'usr_current',
      })
      onRefresh()
    }
  }

  return (
    <header className="hitl-header-toolbar">
      <div className="doc-meta-badge">
        <span className="doc-name">{record.filename}</span>
        <span className={`status-tag status-${record.status}`}>{record.status}</span>
        <span className="version-tag">v{baseVersion}</span>
      </div>

      <div className="toolbar-actions">
        {/* Multi-Sheet Export Trigger */}
        <button
          type="button"
          className="btn-export flex items-center gap-1.5 px-3 py-1.5 rounded-lg border border-slate-700 bg-slate-800 hover:bg-slate-700 text-xs font-medium text-slate-200 transition-colors"
          onClick={() => setIsExportOpen(true)}
        >
          <Download className="w-3.5 h-3.5 text-indigo-400" />
          Export
        </button>

        <button
          type="button"
          className="btn-save"
          onClick={() => handleSaveOnly()}
          disabled={saving}
        >
          {saving ? 'Saving...' : 'Save Changes'}
        </button>

        <button
          type="button"
          className="btn-save-approve"
          onClick={handleSaveAndApprove}
          disabled={saving}
        >
          Save & Approve
        </button>

        <button type="button" className="btn-approve" onClick={handleApprove}>
          Approve
        </button>

        <button type="button" className="btn-rerun" onClick={handleRerun}>
          Rerun
        </button>

        <button
          type="button"
          className="btn-reject"
          onClick={() => setRejectPrompt(true)}
        >
          Reject
        </button>
      </div>

      {/* Export Modal Dialog */}
      <ExportModal
        documentId={record.document_id}
        currentVersion={baseVersion}
        documentFilename={record.filename}
        isOpen={isExportOpen}
        onClose={() => setIsExportOpen(false)}
      />

      {/* Reject comment modal */}
      {rejectPrompt && (
        <div className="conflict-modal-overlay">
          <div className="reject-modal">
            <h4>Reject Extraction</h4>
            <p>A reason is required before rejecting this document.</p>
            <textarea
              placeholder="State why this extraction was rejected..."
              value={rejectComment}
              onChange={(e) => setRejectComment(e.target.value)}
            />
            <div className="reject-modal-actions">
              <button type="button" onClick={() => setRejectPrompt(false)}>
                Cancel
              </button>
              <button
                type="button"
                className="btn-confirm-reject"
                disabled={!rejectComment.trim()}
                onClick={handleRejectSubmit}
              >
                Confirm Reject
              </button>
            </div>
          </div>
        </div>
      )}

      {/* Version Conflict Modal (HTTP 409) */}
      {conflictServerResult && (
        <ConflictModal
          serverResult={conflictServerResult}
          onOverwrite={() => {
            const nextBase = conflictServerResult.version
            setConflictServerResult(null)
            handleSaveOnly(nextBase)
          }}
          onReloadServer={() => {
            initDraft(conflictServerResult)
            setConflictServerResult(null)
          }}
          onCancel={() => setConflictServerResult(null)}
        />
      )}
    </header>
  )
}