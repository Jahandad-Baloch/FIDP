// apps/web/src/components/queue/DocumentQueueTable.tsx
import React, { useEffect, useState, useCallback } from 'react'
import { executeBulkAction, listDocuments } from '../../lib/api'
import type { BulkAction, DocumentRecord, DocumentStatus } from '../../lib/contracts'
import { BatchUploadModal } from './BatchUploadModal'
import './queue.css'

interface DocumentQueueTableProps {
  onSelectDocument?: (documentId: string) => void
}

const STATUS_FILTERS: Array<{ label: string; value: DocumentStatus | 'all' }> = [
  { label: 'All', value: 'all' },
  { label: 'Queued', value: 'queued' },
  { label: 'Processing', value: 'processing' },
  { label: 'Needs Review', value: 'needs_review' },
  { label: 'Approved', value: 'approved' },
  { label: 'Failed', value: 'failed' },
]

export const DocumentQueueTable: React.FC<DocumentQueueTableProps> = ({ onSelectDocument }) => {
  const [documents, setDocuments] = useState<DocumentRecord[]>([])
  const [totalCount, setTotalCount] = useState<number>(0)
  const [loading, setLoading] = useState<boolean>(true)
  const [activeFilter, setActiveFilter] = useState<DocumentStatus | 'all'>('all')
  const [selectedIds, setSelectedIds] = useState<string[]>([])
  const [page, setPage] = useState<number>(0)
  const [isUploadModalOpen, setIsUploadModalOpen] = useState<boolean>(false)
  const pageSize = 20

  const fetchQueue = useCallback(async () => {
    try {
      setLoading(true)
      const res = await listDocuments({
        status: activeFilter !== 'all' ? [activeFilter] : undefined,
        limit: pageSize,
        offset: page * pageSize,
      })
      setDocuments(res.items)
      setTotalCount(res.total ?? res.items.length)
    } catch (err) {
      console.error('Failed to load queue:', err)
    } finally {
      setLoading(false)
    }
  }, [activeFilter, page])

  useEffect(() => {
    fetchQueue()
  }, [fetchQueue])

// Live Queue Auto-Refresh via global SSE bus
  useEffect(() => {
    const sse = new EventSource('/api/v1/runs/events')
    sse.onmessage = (e) => {
      try {
        const envelope = JSON.parse(e.data)
        const event = envelope.event
        if (event && event.type === 'document_status') {
          setDocuments((prev) =>
            prev.map((doc) =>
              doc.document_id === event.document_id
                ? { ...doc, status: event.status }
                : doc
            )
          )
        }
      } catch {
        // Heartbeat or unparseable event ignored
      }
    }
    return () => sse.close()
  }, [])

  // Active Document Polling Fallback (reconciles status when SSE is unavailable 
  // or in mock test mode)
  useEffect(() => {
    const hasActive = documents.some((d) => d.status === 'queued' || d.status === 'processing')
    if (!hasActive) return

    const interval = setInterval(() => {fetchQueue()}, 1500)

    return () => clearInterval(interval)
  }, [documents, fetchQueue])

  const handleSelectAll = (checked: boolean) => {
    if (checked) {
      setSelectedIds(documents.map((d) => d.document_id))
    } else {
      setSelectedIds([])
    }
  }

  const handleSelectRow = (documentId: string, e: React.MouseEvent) => {
    e.stopPropagation()
    setSelectedIds((prev) =>
      prev.includes(documentId) ? prev.filter((id) => id !== documentId) : [...prev, documentId]
    )
  }

  const handleBulkAction = async (action: BulkAction) => {
    if (selectedIds.length === 0) return
    try {
      await executeBulkAction({
        action,
        document_ids: selectedIds as [string, ...string[]],
      })
      setSelectedIds([])
      fetchQueue()
    } catch (err) {
      alert((err as Error).message)
    }
  }

  const totalPages = Math.ceil(totalCount / pageSize)

  return (
    <div className="queue-container queue-table-container">
      {/* Queue Header */}
      <div className="queue-header">
        <div className="queue-title-area">
          <h2>Document Queue</h2>
          <p>Triage intake, inspect execution status, and review extractions.</p>
        </div>
        <button
          type="button"
          className="btn-upload-primary"
          onClick={() => setIsUploadModalOpen(true)}
        >
          <span>&uarr;</span> Upload Documents
        </button>
      </div>

      {/* Triage & Filter Bar */}
      <div className="queue-filter-bar">
        <div className="filter-chips">
          {STATUS_FILTERS.map((f) => (
            <button
              key={f.value}
              type="button"
              className={`queue-filter-chip ${activeFilter === f.value ? 'active' : ''}`}
              onClick={() => {
                setActiveFilter(f.value)
                setPage(0)
              }}
            >
              {f.label}
            </button>
          ))}
        </div>
      </div>

      {/* Bulk Action Trigger Bar */}
      {selectedIds.length > 0 && (
        <div className="bulk-action-bar">
          <span>{selectedIds.length} document(s) selected</span>
          <div className="bulk-actions-group">
            <button type="button" className="btn-bulk" onClick={() => handleBulkAction('retry' as BulkAction)}>
              Retry
            </button>
            <button type="button" className="btn-bulk" onClick={() => handleBulkAction('cancel' as BulkAction)}>
              Cancel
            </button>
            <button type="button" className="btn-bulk" onClick={() => handleBulkAction('approve' as BulkAction)}>
              Approve
            </button>
            <button type="button" className="btn-bulk btn-bulk-danger" onClick={() => handleBulkAction('delete' as BulkAction)}>
              Delete
            </button>
          </div>
        </div>
      )}

      {/* Queue Data Table */}
      <div className="queue-table-wrapper">
        <table className="queue-table">
          <thead>
            <tr>
              <th style={{ width: '40px' }}>
                <input
                  type="checkbox"
                  checked={documents.length > 0 && selectedIds.length === documents.length}
                  onChange={(e) => handleSelectAll(e.target.checked)}
                />
              </th>
              <th>Filename</th>
              <th>Type</th>
              <th>Status</th>
              <th>Review Summary</th>
              <th>Uploaded At</th>
            </tr>
          </thead>
          <tbody>
            {loading && documents.length === 0 ? (
              <tr>
                <td colSpan={6} style={{ textAlign: 'center', padding: '2rem' }}>
                  Loading queue documents...
                </td>
              </tr>
            ) : documents.length === 0 ? (
              <tr>
                <td colSpan={6} style={{ textAlign: 'center', padding: '2rem', color: '#9ca3af' }}>
                  No documents found in this view.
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
                return (
                  <tr
                    key={doc.document_id}
                    className={`queue-row ${isSelected ? 'selected' : ''}`}
                    onClick={() => {
                      if (onSelectDocument) {
                        onSelectDocument(doc.document_id)
                      } else {
                        window.location.href = `/documents/${doc.document_id}`
                      }
                    }}
                  >
                    <td onClick={(e) => e.stopPropagation()}>
                      <input
                        type="checkbox"
                        checked={isSelected}
                        onChange={(e) => handleSelectRow(doc.document_id, e as any)}
                      />
                    </td>
                    <td>
                      <div className="file-cell">
                        <span className="file-name">{doc.filename}</span>
                        <span className="file-meta">
                          {Math.round(doc.size_bytes / 1024)} KB &middot; {doc.page_count ?? 1} pg
                        </span>
                      </div>
                    </td>
                    <td>
                      <span className="type-badge">
                        {effectiveType}
                      </span>
                    </td>
                    <td>
                      <span className={`status-tag status-${doc.status}`}>
                        {doc.status}
                      </span>
                    </td>
                    <td>
                      <div className="review-summary-chips">
                        {reviewSummary && (reviewSummary.pending ?? 0) > 0 ? (
                          <>
                            <span className="review-chip pending">
                              {reviewSummary.pending} pending
                            </span>
                            {(reviewSummary.failed_checks ?? 0) > 0 && (
                              <span className="review-chip failed-checks">
                                {reviewSummary.failed_checks} checks failed
                              </span>
                            )}
                          </>
                        ) : (
                          <span className="review-chip clean">clean</span>
                        )}
                      </div>
                    </td>
                    <td>
                      {new Date(doc.uploaded_at).toLocaleString()}
                    </td>
                  </tr>
                )
              })
            )}
          </tbody>
        </table>

        {/* Pagination Footer */}
        <div className="queue-pagination">
          <span>Total: {totalCount} document(s)</span>
          <div className="pagination-buttons">
            <button
              type="button"
              disabled={page === 0}
              onClick={() => setPage((p) => Math.max(0, p - 1))}
            >
              Previous
            </button>
            <span>Page {page + 1} of {Math.max(1, totalPages)}</span>
            <button
              type="button"
              disabled={page + 1 >= totalPages}
              onClick={() => setPage((p) => p + 1)}
            >
              Next
            </button>
          </div>
        </div>
      </div>

      {/* Batch Ingestion Dropzone Modal */}
      {isUploadModalOpen && (
        <BatchUploadModal
          onClose={() => setIsUploadModalOpen(false)}
          onUploadSuccess={() => fetchQueue()}
        />
      )}
    </div>
  )
}