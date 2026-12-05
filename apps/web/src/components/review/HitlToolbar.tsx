// apps/web/src/components/review/HitlToolbar.tsx
import React, { useEffect, useRef, useState } from 'react'
import {
  Download, Brain, MoreHorizontal, RotateCw, XCircle, Copy,
  Check, Save, CheckCircle2, AlertTriangle,
} from 'lucide-react'
import {
  resumeRun, saveDocumentResult, VersionConflictError, SchemaValidationError,
  getDocumentResult, type ValidationIssue,
} from '../../lib/api'
import type { AnyResult, DocumentRecord } from '../../lib/contracts'
import { toast } from '../../lib/stores/toastStore'
import { useDraftStore } from '../../lib/stores/draftStore'
import { ConflictModal } from '../dialogs/ConflictModal'
import { ExportModal } from '../dialogs/ExportModal'
import { ReasoningModal } from '../dialogs/ReasoningModal'
import { useAuthStore } from '../../lib/stores/authStore'
import './review.css'

interface HitlToolbarProps {
  record: DocumentRecord
  currentRunId?: string
  onRefresh: () => void
  dirty: boolean
  jsonValid: boolean
}

type BusyKind = null | 'save' | 'approve' | 'reject' | 'rerun'

export const HitlToolbar: React.FC<HitlToolbarProps> = ({
  record, currentRunId, onRefresh, dirty, jsonValid,
}) => {
  const {
    workingJson, baseVersion, fieldMeta, nodeIds, provenance, corrections,
    originalResult, initDraft,
  } = useDraftStore()
  const [busy, setBusy] = useState<BusyKind>(null)
  const [savedPulse, setSavedPulse] = useState(false)
  const [conflictServerResult, setConflictServerResult] = useState<AnyResult | null>(null)
  const [conflictBusy, setConflictBusy] = useState(false)
  const [conflictError, setConflictError] = useState<string | null>(null)
  const [validationIssues, setValidationIssues] = useState<ValidationIssue[] | null>(null)
  const [menuOpen, setMenuOpen] = useState(false)
  const [rejectOpen, setRejectOpen] = useState(false)
  const [rejectComment, setRejectComment] = useState('')
  const [rerunOpen, setRerunOpen] = useState(false)
  const [isReasoningOpen, setIsReasoningOpen] = useState(false)
  const [isExportOpen, setIsExportOpen] = useState(false)
  const menuRef = useRef<HTMLDivElement | null>(null)


  const authUser = useAuthStore((s) => s.user)
  const activeUserId = authUser?.user_id ?? 'usr_admin_default'
  const isViewer = authUser?.role === 'viewer'
  const isApproved = record.status === 'approved'
  const canApprove = !!currentRunId && !isApproved && record.status !== 'cancelled' && !isViewer
  const canSave = dirty && jsonValid && !busy && !isViewer
  const docType = record.detected_type?.type ?? (record.requested_type !== 'auto' ? record.requested_type : null)

  useEffect(() => {
    if (!menuOpen) return
    const onDown = (e: MouseEvent) => {
      if (menuRef.current && !menuRef.current.contains(e.target as Node)) setMenuOpen(false)
    }
    window.addEventListener('mousedown', onDown)
    return () => window.removeEventListener('mousedown', onDown)
  }, [menuOpen])

  useEffect(() => {
    if (!validationIssues) return
    const onKey = (e: KeyboardEvent) => { if (e.key === 'Escape') setValidationIssues(null) }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [validationIssues])

  /**
   * Corrections are append-only rows with globally unique ids. The draft carries the
   * corrections of the version it started from; re-sending those would collide with
   * the stored rows and abort the save, so only this session's corrections are sent.
   */
  const buildSaveRequest = (base: number) => {
    const persistedIds = new Set((originalResult?.corrections ?? []).map((c) => c.id))
    return {
      base_version: base,
      extraction: workingJson as Record<string, unknown>,
      field_meta: fieldMeta,
      node_ids: nodeIds,
      provenance: provenance || undefined,
      corrections: corrections.filter((c) => !persistedIds.has(c.id)),
    }
  }

  const reportSchemaFailure = (err: SchemaValidationError) => {
    setValidationIssues(err.issues.length > 0 ? err.issues : [{ path: '/', message: err.message }])
    toast.error(
      'Edited JSON failed schema validation',
      `${err.message}${err.issues.length > 0 ? ` (${err.issues.length} field issue${err.issues.length === 1 ? '' : 's'})` : ''}`,
    )
  }

  /**
   * Route a save failure to the right surface:
   *  - schema violation  → validation dialog (retrying identical bytes can never succeed)
   *  - real version move → conflict dialog with accurate versions
   *  - anything else     → plain error toast (no conflict dialog, no retry loop)
   */
  const routeSaveError = async (err: unknown, expectedBase: number) => {
    if (err instanceof SchemaValidationError) {
      reportSchemaFailure(err)
      return
    }
    if (err instanceof VersionConflictError) {
      let latest: AnyResult | null = null
      try { latest = await getDocumentResult(record.document_id) } catch { /* fall through */ }
      if (latest && latest.version !== expectedBase) {
        setConflictError(null)
        setConflictServerResult(latest)
      } else {
        toast.error('Save rejected by server', err.message)
      }
      return
    }
    toast.error('Save failed', (err as Error).message)
  }

  const saveOnly = async (overrideBaseVersion?: number): Promise<AnyResult | null> => {
    if (busy) return null
    setBusy('save')
    const base = overrideBaseVersion ?? baseVersion
    try {
      const saved = await saveDocumentResult(record.document_id, buildSaveRequest(base))
      initDraft(saved)
      onRefresh()
      setSavedPulse(true)
      window.setTimeout(() => setSavedPulse(false), 1800)
      toast.success(`Saved as v${saved.version}`, record.filename)
      return saved
    } catch (err) {
      await routeSaveError(err, base)
      return null
    } finally {
      setBusy(null)
    }
  }

  // ⌘/Ctrl+S saves the draft, IDE-style.
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === 's') {
        e.preventDefault()
        if (canSave) saveOnly()
      }
    }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [canSave, workingJson, baseVersion, fieldMeta, nodeIds, provenance, corrections, originalResult])

  const handleApprove = async () => {
    if (!canApprove || busy || !jsonValid) return
    setBusy('approve')
    try {
      let version = baseVersion
      let action: 'approve' | 'edit_and_approve' = 'approve'
      if (dirty) {
        const saved = await saveDocumentResult(record.document_id, buildSaveRequest(baseVersion))
        initDraft(saved)
        version = saved.version
        action = 'edit_and_approve'
      }
      await resumeRun(currentRunId!, {
        action,
        user_id: activeUserId,
        result_version: action === 'edit_and_approve' ? version : undefined,
      })
      toast.success('Document approved', `${record.filename} cleared the review gate.`)
      onRefresh()
    } catch (err) {
      if (err instanceof VersionConflictError || err instanceof SchemaValidationError) {
        await routeSaveError(err, baseVersion)
      } else {
        toast.error('Approval failed', (err as Error).message)
      }
    } finally {
      setBusy(null)
    }
  }

  /** Overwrite keeps the dialog open while saving, and never loops on non-conflict failures. */
  const handleOverwrite = async () => {
    if (!conflictServerResult || conflictBusy) return
    setConflictBusy(true)
    setConflictError(null)
    const base = conflictServerResult.version
    try {
      const saved = await saveDocumentResult(record.document_id, buildSaveRequest(base))
      initDraft(saved)
      setConflictServerResult(null)
      toast.success(`Saved as v${saved.version}`, 'Your edits were applied over the server version.')
      onRefresh()
    } catch (err) {
      if (err instanceof VersionConflictError) {
        try {
          const latest = await getDocumentResult(record.document_id)
          if (latest.version !== base) {
            setConflictServerResult(latest)
            setConflictError('The server version changed again. Review the latest version and retry.')
          } else {
            setConflictServerResult(null)
            toast.error('Save rejected by server', err.message)
          }
        } catch {
          setConflictError(err.message)
        }
      } else if (err instanceof SchemaValidationError) {
        setConflictServerResult(null)
        reportSchemaFailure(err)
      } else {
        setConflictError((err as Error).message)
      }
    } finally {
      setConflictBusy(false)
    }
  }

  const handleReject = async () => {
    if (!currentRunId || !rejectComment.trim() || busy) return
    setBusy('reject')
    try {
      await resumeRun(currentRunId, { action: 'reject', user_id: activeUserId, comment: rejectComment })
      setRejectOpen(false)
      setRejectComment('')
      toast.info('Document rejected', 'The rejection reason was recorded in the audit log.')
      onRefresh()
    } catch (err) {
      toast.error('Rejection failed', (err as Error).message)
    } finally {
      setBusy(null)
    }
  }

  const handleRerun = async () => {
    if (!currentRunId || busy) return
    setBusy('rerun')
    try {
      await resumeRun(currentRunId, { action: 'rerun', user_id: activeUserId })
      setRerunOpen(false)
      toast.info('Extraction restarted', 'A fresh pipeline run has been queued.')
      onRefresh()
    } catch (err) {
      toast.error('Rerun failed', (err as Error).message)
    } finally {
      setBusy(null)
    }
  }

  const copyDocId = async () => {
    setMenuOpen(false)
    try {
      await navigator.clipboard.writeText(record.document_id)
      toast.success('Document ID copied', record.document_id)
    } catch {
      toast.error('Copy failed', 'Clipboard access was denied by the browser.')
    }
  }

  return (
    <header className="docbar">
      <div className="docbar-meta">
        <span className="docbar-name" title={record.filename}>{record.filename}</span>
        {docType && <span className="chip chip-type">{docType.replace('_', ' ')}</span>}
        <span className={`chip st-${record.status}`}>{(record.status ?? 'unknown').replace('_', ' ')}</span>
        <span className="ver-chip" title="Loaded result version">v{baseVersion}</span>
        {record.llm && (
          <span className="chip" style={{ textTransform: 'none' }} title={`${record.llm.provider} · ${record.llm.model}`}>
            {record.llm.provider} · {record.llm.model.split('/').pop()}
          </span>
        )}
        {dirty && <span className="dirty-dot" title="Unsaved changes">● unsaved</span>}
      </div>

      <div className="docbar-actions">
        <button type="button" className="btn btn-ghost" onClick={() => setIsExportOpen(true)} title="Export extracted data">
          <Download width={13} height={13} /> Export
        </button>
        <button
          type="button" className="btn btn-ghost"
          onClick={() => setIsReasoningOpen(true)}
          disabled={!currentRunId}
          title={currentRunId ? 'Inspect the model reasoning trace' : 'No pipeline run yet'}
        >
          <Brain width={13} height={13} /> Reasoning
        </button>
        <span className="divider-v" />
        <button
          type="button"
          className={`btn ${savedPulse ? 'is-saved' : ''}`}
          onClick={() => saveOnly()}
          disabled={!canSave}
          title={!jsonValid ? 'Fix JSON syntax before saving' : dirty ? 'Save draft (⌘/Ctrl+S)' : 'No unsaved changes'}
        >
          {busy === 'save' ? <span className="spinner" /> : savedPulse ? <Check width={13} height={13} /> : <Save width={13} height={13} />}
          {busy === 'save' ? 'Saving…' : savedPulse ? 'Saved' : 'Save draft'}
        </button>
        {isApproved ? (
          <span className="chip chip-green approved-chip"><CheckCircle2 width={12} height={12} /> Approved</span>
        ) : (
          <button
            type="button"
            className="btn-primary"
            onClick={handleApprove}
            disabled={!canApprove || !!busy || !jsonValid}
            title={!jsonValid ? 'Fix JSON syntax before approving' : canApprove ? (dirty ? 'Save changes and approve' : 'Approve extraction') : 'Approval unavailable for this document state'}
          >
            {busy === 'approve' ? <span className="spinner" /> : <Check width={13} height={13} />}
            {busy === 'approve' ? 'Approving…' : dirty ? 'Save & Approve' : 'Approve'}
          </button>
        )}

        <div className="menu-anchor" ref={menuRef}>
          <button
            type="button" className={`icon-btn ${menuOpen ? 'on' : ''}`}
            onClick={() => setMenuOpen((v) => !v)}
            aria-haspopup="menu" aria-expanded={menuOpen} title="More actions"
          >
            <MoreHorizontal width={15} height={15} />
          </button>
          {menuOpen && (
            <div className="menu-pop" role="menu">
              <button
                type="button"
                role="menuitem"
                onClick={() => { setMenuOpen(false); setRerunOpen(true) }}
                disabled={!currentRunId || isViewer}
              >
                <RotateCw width={13} height={13} /> Rerun extraction
              </button>
              <button
                type="button"
                role="menuitem"
                className="menu-danger"
                onClick={() => { setMenuOpen(false); setRejectOpen(true) }}
                disabled={!currentRunId || isApproved || record.status === 'cancelled' || isViewer}
              >
                <XCircle width={13} height={13} /> Reject document…
              </button>
              <div className="menu-sep" />
              <button type="button" role="menuitem" onClick={copyDocId}>
                <Copy width={13} height={13} /> Copy document ID
              </button>
            </div>
          )}
        </div>
      </div>

      <ReasoningModal runId={currentRunId} isOpen={isReasoningOpen} onClose={() => setIsReasoningOpen(false)} />
      <ExportModal
        documentId={record.document_id}
        currentVersion={baseVersion}
        documentFilename={record.filename}
        isOpen={isExportOpen}
        onClose={() => setIsExportOpen(false)}
      />

      {rejectOpen && (
        <div className="scrim" onClick={() => setRejectOpen(false)}>
          <div className="modal" onClick={(e) => e.stopPropagation()} role="dialog" aria-modal="true" aria-label="Reject extraction">
            <div className="modal-head">
              <div className="modal-title"><XCircle width={15} height={15} /> Reject Extraction</div>
              <button type="button" className="icon-btn" onClick={() => setRejectOpen(false)} aria-label="Close">✕</button>
            </div>
            <div className="modal-body" style={{ display: 'flex', flexDirection: 'column', gap: 10 }}>
              <p className="hint">A reason is required and will be written to the immutable audit log.</p>
              <textarea
                className="input"
                placeholder="State why this extraction was rejected…"
                value={rejectComment}
                onChange={(e) => setRejectComment(e.target.value)}
                autoFocus
              />
            </div>
            <div className="modal-foot">
              <button type="button" className="btn" onClick={() => setRejectOpen(false)}>Cancel</button>
              <button type="button" className="btn-danger" disabled={!rejectComment.trim() || busy === 'reject'} onClick={handleReject}>
                {busy === 'reject' ? <span className="spinner" /> : <XCircle width={13} height={13} />} Confirm Reject
              </button>
            </div>
          </div>
        </div>
      )}

      {rerunOpen && (
        <div className="scrim" onClick={() => setRerunOpen(false)}>
          <div className="modal" style={{ width: 'min(440px, 92vw)' }} onClick={(e) => e.stopPropagation()} role="dialog" aria-modal="true" aria-label="Rerun extraction">
            <div className="modal-head">
              <div className="modal-title"><RotateCw width={15} height={15} /> Rerun Extraction</div>
              <button type="button" className="icon-btn" onClick={() => setRerunOpen(false)} aria-label="Close">✕</button>
            </div>
            <div className="modal-body">
              <p style={{ fontSize: 12.5, lineHeight: 1.6 }}>
                Re-run the full pipeline from the beginning? The current result and its corrections stay
                available in <b>History</b>; a new version will be produced when the run completes.
              </p>
            </div>
            <div className="modal-foot">
              <button type="button" className="btn" onClick={() => setRerunOpen(false)}>Cancel</button>
              <button type="button" className="btn-primary" onClick={handleRerun} disabled={busy === 'rerun'}>
                {busy === 'rerun' ? <span className="spinner" /> : <RotateCw width={13} height={13} />} Start Rerun
              </button>
            </div>
          </div>
        </div>
      )}

      {validationIssues && (
        <div className="scrim" onClick={() => setValidationIssues(null)}>
          <div className="modal" style={{ width: 'min(620px, 94vw)' }} onClick={(e) => e.stopPropagation()} role="dialog" aria-modal="true" aria-label="Schema validation failed">
            <div className="modal-head">
              <div className="modal-title"><AlertTriangle width={15} height={15} /> Extraction Failed Schema Validation</div>
              <button type="button" className="icon-btn" onClick={() => setValidationIssues(null)} aria-label="Close">✕</button>
            </div>
            <div className="modal-body" style={{ display: 'flex', flexDirection: 'column', gap: 12 }}>
              <p className="hint">
                The server rejected this save because the edited JSON violates the document schema.
                No new version was created and no concurrent edit occurred — fix the fields below in the
                editor, then save again.
              </p>
              <div className="validation-issue-list">
                {validationIssues.map((issue, i) => (
                  <div key={`${issue.path}-${i}`} className="validation-issue">
                    <div className="vi-path">{issue.path || '/'}</div>
                    <div className="vi-msg">{issue.message}</div>
                  </div>
                ))}
              </div>
            </div>
            <div className="modal-foot">
              <button type="button" className="btn-primary" onClick={() => setValidationIssues(null)}>
                Back to Editor
              </button>
            </div>
          </div>
        </div>
      )}

      {conflictServerResult && (
        <ConflictModal
          serverResult={conflictServerResult}
          busy={conflictBusy}
          error={conflictError}
          onOverwrite={handleOverwrite}
          onReloadServer={() => {
            if (conflictBusy) return
            initDraft(conflictServerResult)
            setConflictServerResult(null)
            setConflictError(null)
            toast.info('Server version loaded', `Now editing v${conflictServerResult.version}.`)
          }}
          onCancel={() => {
            if (conflictBusy) return
            setConflictServerResult(null)
            setConflictError(null)
          }}
        />
      )}
    </header>
  )
}