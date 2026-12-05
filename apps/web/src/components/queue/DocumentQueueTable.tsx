// apps/web/src/components/queue/DocumentQueueTable.tsx

import React, { useEffect, useState, useCallback } from 'react'
import { FileSearch, GitBranch, Download, Upload, History, Inbox } from 'lucide-react'
import { executeBulkAction, listDocuments } from '../../lib/api'
import type { BulkAction, DocumentRecord, DocumentStatus } from '../../lib/contracts'
import { toast } from '../../lib/stores/toastStore'
import { fmtKB, fmtWhen, fmtWhenFull } from '../../lib/format'
import { BatchUploadModal } from './BatchUploadModal'
import { useAuthStore } from '../../lib/stores/authStore'
import { ExportModal } from '../dialogs/ExportModal'
import './queue.css'

interface DocumentQueueTableProps {
  onNavigate: (to: string) => void
}

const STATUS_FILTERS: Array<{ label: string; value: DocumentStatus | 'all' }> = [
  { label: 'All', value: 'all' },
  { label: 'Queued', value: 'queued' },
  { label: 'Processing', value: 'processing' },
  { label: 'Needs Review', value: 'needs_review' },
  { label: 'Approved', value: 'approved' },
  { label: 'Failed', value: 'failed' },
]

export const DocumentQueueTable: React.FC<DocumentQueueTableProps> = ({ onNavigate }) => {
  const user = useAuthStore((s) => s.user)
  const isViewer = user?.role === 'viewer'
  const [documents, setDocuments] = useState<DocumentRecord[]>([])
  const [totalCount, setTotalCount] = useState(0)
  const [loading, setLoading] = useState(true)
  const [activeFilter, setActiveFilter] = useState<DocumentStatus | 'all'>('all')
  const [selectedIds, setSelectedIds] = useState<string[]>([])
  const [page, setPage] = useState(0)
  const [isUploadModalOpen, setIsUploadModalOpen] = useState(false)
  const [exportTarget, setExportTarget] = useState<{ id: string; version: number; filename: string } | null>(null)
  const [lastDocId] = useState<string | null>(() => localStorage.getItem('fidp_last_doc_id'))
  const pageSize = 20

  const fetchQueue = useCallback(async () => {
    try {
      const res = await listDocuments({
        status: activeFilter !== 'all' ? [activeFilter] : undefined,
        limit: pageSize,
        offset: page * pageSize,
      })
      setDocuments(res.items)
      setTotalCount(res.total ?? res.items.length)
    } catch (err) {
      toast.error('Failed to load queue', (err as Error).message)
    } finally {
      setLoading(false)
    }
  }, [activeFilter, page])

  useEffect(() => {
    let ignore = false
    listDocuments({
      status: activeFilter !== 'all' ? [activeFilter] : undefined,
      limit: pageSize,
      offset: page * pageSize,
    })
      .then((res) => {
        if (!ignore) {
          setDocuments(res.items)
          setTotalCount(res.total ?? res.items.length)
        }
      })
      .catch((err) => {
        if (!ignore) toast.error('Failed to load queue', (err as Error).message)
      })
      .finally(() => {
        if (!ignore) setLoading(false)
      })
    return () => {
      ignore = true
    }
  }, [activeFilter, page])

  useEffect(() => {
    const sse = new EventSource('/api/v1/runs/events', { withCredentials: true })
    sse.onmessage = (e) => {
      try {
        const event = JSON.parse(e.data)?.event
        if (event?.type === 'document_status') {
          setDocuments((prev) => prev.map((doc) =>
            doc.document_id === event.document_id ? { ...doc, status: event.status } : doc,
          ))
        }
      } catch { /* heartbeats */ }
    }
    return () => sse.close()
  }, [])

  useEffect(() => {
    const hasActive = documents.some((d) => d.status === 'queued' || d.status === 'processing')
    if (!hasActive) return
    const interval = setInterval(fetchQueue, 1500)
    return () => clearInterval(interval)
  }, [documents, fetchQueue])

  const handleSelectAll = (checked: boolean) => {
    setSelectedIds(checked ? documents.map((d) => d.document_id) : [])
  }
  const handleSelectRow = (documentId: string) => {
    setSelectedIds((prev) =>
      prev.includes(documentId) ? prev.filter((id) => id !== documentId) : [...prev, documentId],
    )
  }
  const handleBulkAction = async (action: BulkAction) => {
    if (selectedIds.length === 0) return
    try {
      const res = await executeBulkAction({ action, document_ids: selectedIds as [string, ...string[]] })
      const failed = res.results.filter((r) => !r.ok).length
      setSelectedIds([])
      fetchQueue()
      if (failed > 0) toast.error(`${action} completed with errors`, `${failed} of ${res.results.length} document(s) failed.`)
      else toast.success(`${action[0]!.toUpperCase()}${action.slice(1)} applied`, `${res.results.length} document(s) updated.`)
    } catch (err) {
      toast.error('Bulk action failed', (err as Error).message)
    }
  }

  const totalPages = Math.max(1, Math.ceil(totalCount / pageSize))

  return (
    <div className="queue-page">
      <div className="queue-header">
        <div className="queue-title-area">
          <h2>Document Queue</h2>
          <p>Triage intake, inspect execution status, and review extractions.</p>
        </div>
        <div style={{ display: 'flex', gap: 8, alignItems: 'center' }}>
          {lastDocId && (
            <button
              type="button" className="btn btn-ghost"
              onClick={() => onNavigate(`/documents/${lastDocId}`)}
              title={`Resume ${lastDocId}`}
            >
              <History width={13} height={13} /> Resume last
            </button>
          )}
          {!isViewer && (
            <button type="button" className="btn-primary" onClick={() => setIsUploadModalOpen(true)}>
              <Upload width={13} height={13} /> Upload Documents
            </button>
          )}
        </div>
      </div>

      <div className="queue-filter-bar">
        <div className="filter-chips">
          {STATUS_FILTERS.map((f) => (
            <button
              key={f.value} type="button"
              className={`queue-filter-chip ${activeFilter === f.value ? 'active' : ''}`}
              onClick={() => { setActiveFilter(f.value); setPage(0) }}
            >
              {f.label}
            </button>
          ))}
        </div>
        <span className="file-meta">{totalCount} document{totalCount === 1 ? '' : 's'}</span>
      </div>

      {!isViewer && selectedIds.length > 0 && (
        <div className="bulk-action-bar">
          <span><b>{selectedIds.length}</b> selected</span>
          <div className="bulk-actions-group">
            <button type="button" className="btn-bulk" onClick={() => handleBulkAction('retry')}>Retry</button>
            <button type="button" className="btn-bulk" onClick={() => handleBulkAction('cancel')}>Cancel</button>
            <button type="button" className="btn-bulk" onClick={() => handleBulkAction('approve')}>Approve</button>
            <button type="button" className="btn-bulk btn-bulk-danger" onClick={() => handleBulkAction('delete')}>Delete</button>
          </div>
        </div>
      )}

      <div className="queue-table-wrap">
        <table className="queue-table">
          <thead>
            <tr>
              <th style={{ width: 36 }}>
                <input
                  type="checkbox"
                  aria-label="Select all documents"
                  checked={documents.length > 0 && selectedIds.length === documents.length}
                  onChange={(e) => handleSelectAll(e.target.checked)}
                />
              </th>
              <th>Filename</th>
              <th>Type</th>
              <th>Status</th>
              <th>Review</th>
              <th>Uploaded</th>
              <th style={{ width: 118 }}>Actions</th>
            </tr>
          </thead>
          <tbody>
            {loading && documents.length === 0 ? (
              <tr><td colSpan={7} className="queue-cell-empty"><span className="spinner" /> Loading queue…</td></tr>
            ) : documents.length === 0 ? (
              <tr>
                <td colSpan={7} className="queue-cell-empty">
                  <Inbox width={22} height={22} />
                  <span>No documents in this view. Upload a PDF to begin.</span>
                </td>
              </tr>
            ) : (
              documents.map((doc) => {
                const isSelected = selectedIds.includes(doc.document_id)
                const reviewSummary = doc.review_summary
                const effectiveType =
                  doc.requested_type && doc.requested_type !== 'auto'
                    ? doc.requested_type
                    : doc.detected_type?.type || 'auto'
                const canExport = doc.current_result_version != null
                return (
                  <tr
                    key={doc.document_id}
                    className={`queue-row ${isSelected ? 'selected' : ''}`}
                    onClick={() => onNavigate(`/documents/${doc.document_id}`)}
                  >
                    <td onClick={(e) => e.stopPropagation()}>
                      <input
                        type="checkbox" aria-label={`Select ${doc.filename}`}
                        checked={isSelected}
                        onChange={() => handleSelectRow(doc.document_id)}
                      />
                    </td>
                    <td>
                      <div className="file-cell">
                        <span className="file-name" title={doc.document_id}>{doc.filename}</span>
                        <span className="file-meta">{fmtKB(doc.size_bytes)} · {doc.page_count ?? 1} pg</span>
                      </div>
                    </td>
                    <td>
                      <div style={{ display: 'flex', flexDirection: 'column', gap: 3 }}>
                        <span className="chip chip-type">{effectiveType.replace('_', ' ')}</span>
                        {doc.llm && (
                          <span className="file-meta mono" title={`${doc.llm.provider} · ${doc.llm.model}`}>
                            {doc.llm.provider} · {doc.llm.model.split('/').pop()}
                          </span>
                        )}
                      </div>
                    </td>
                    <td><span className={`chip st-${doc.status}`}>{(doc.status ?? '').replace('_', ' ')}</span></td>
                    <td>
                      <div className="review-summary-chips">
                        {doc.status === 'failed' ? (
                          <span className="rchip failed" title={doc.error?.message || 'Processing failed'}>
                            {doc.error?.code ? `[${doc.error.code}] ` : ''}
                            {doc.error?.message
                              ? doc.error.message.length > 36 ? `${doc.error.message.slice(0, 36)}…` : doc.error.message
                              : 'Pipeline failed'}
                          </span>
                        ) : reviewSummary && (reviewSummary.pending ?? 0) > 0 ? (
                          <>
                            <span className="rchip pending">{reviewSummary.pending} pending</span>
                            {(reviewSummary.failed_checks ?? 0) > 0 && (
                              <span className="rchip failed">{reviewSummary.failed_checks} checks failed</span>
                            )}
                          </>
                        ) : (
                          <span className="rchip clean">clean</span>
                        )}
                      </div>
                    </td>
                    <td className="mono queue-when" title={fmtWhenFull(doc.uploaded_at)}>{fmtWhen(doc.uploaded_at)}</td>
                    <td onClick={(e) => e.stopPropagation()}>
                      <div className="row-actions">
                        <button
                          type="button" className="icon-btn" title="Review — open document workspace"
                          onClick={() => onNavigate(`/documents/${doc.document_id}`)}
                        >
                          <FileSearch width={14} height={14} />
                        </button>
                        <button
                          type="button" className="icon-btn" title="Inspect DAG — open pipeline execution graph"
                          onClick={() => onNavigate(`/documents/${doc.document_id}/graph`)}
                        >
                          <GitBranch width={14} height={14} />
                        </button>
                        <button
                          type="button" className="icon-btn"
                          title={canExport ? `Export v${doc.current_result_version}` : 'No extraction result to export yet'}
                          disabled={!canExport}
                          onClick={() => setExportTarget({
                            id: doc.document_id,
                            version: doc.current_result_version!,
                            filename: doc.filename,
                          })}
                        >
                          <Download width={14} height={14} />
                        </button>
                      </div>
                    </td>
                  </tr>
                )
              })
            )}
          </tbody>
        </table>
      </div>

      <div className="queue-pagination">
        <span>Total: {totalCount} document(s)</span>
        <div className="pagination-buttons">
          <button type="button" className="btn btn-xs" disabled={page === 0} onClick={() => setPage((p) => Math.max(0, p - 1))}>
            Previous
          </button>
          <span className="mono">Page {page + 1} / {totalPages}</span>
          <button type="button" className="btn btn-xs" disabled={page + 1 >= totalPages} onClick={() => setPage((p) => p + 1)}>
            Next
          </button>
        </div>
      </div>

      {isUploadModalOpen && (
        <BatchUploadModal
          onClose={() => setIsUploadModalOpen(false)}
          onUploadSuccess={() => { fetchQueue(); toast.success('Batch uploaded', 'Documents queued for processing.') }}
        />
      )}

      {exportTarget && (
        <ExportModal
          documentId={exportTarget.id}
          currentVersion={exportTarget.version}
          documentFilename={exportTarget.filename}
          isOpen
          onClose={() => setExportTarget(null)}
        />
      )}
    </div>
  )
}