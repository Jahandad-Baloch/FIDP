// apps/web/src/components/review/ReviewQueueSidebar.tsx
import React, { useEffect, useMemo, useState, useCallback } from 'react'
import type { HitlPolicy } from '../../lib/contracts'
import { computeReviewItems, summarize, type ReviewItem, type ReviewReason } from '../../lib/review'
import { useDraftStore } from '../../lib/stores/draftStore'
import { useSelectionStore } from '../../lib/stores/selectionStore'
import './review.css'

interface ReviewQueueSidebarProps {
  policy?: HitlPolicy
  onFocusEditor?: (pointer: string) => void
}

const DEFAULT_POLICY: HitlPolicy = {
  confidence_threshold: 0.85,
  review_unlinked: true,
  review_ambiguous: true,
  review_fuzzy: false,
  review_failed_checks: true,
  auto_approve_when_clean: false,
}

export const ReviewQueueSidebar: React.FC<ReviewQueueSidebarProps> = ({
  policy = DEFAULT_POLICY,
  onFocusEditor,
}) => {
  const { fieldMeta, nodeIds, provenance, originalResult, confirmField, resolveAmbiguity } =
    useDraftStore()
  const selection = useSelectionStore()
  const selectPointer = useSelectionStore((s) => s.selectPointer)
  const [filterReason, setFilterReason] = useState<ReviewReason | 'all'>('all')

  // Compute items using pure TypeScript parity engine
  const reviewItems = useMemo(() => {
    return computeReviewItems(
      {
        field_meta: fieldMeta,
        node_ids: nodeIds,
        provenance: provenance || undefined,
        validation: originalResult?.validation,
      },
      policy
    )
  }, [fieldMeta, nodeIds, provenance, originalResult?.validation, policy])

  const summary = useMemo(() => summarize(reviewItems), [reviewItems])

  const filteredItems = useMemo(() => {
    if (filterReason === 'all') return reviewItems
    return reviewItems.filter((item) => item.reasons.includes(filterReason))
  }, [reviewItems, filterReason])

  const activeIndex = useMemo(() => {
    if (!selection.pointer) return -1
    return filteredItems.findIndex((it) => it.pointer === selection.pointer)
  }, [filteredItems, selection.pointer])

  // Select item in both PDF and Editor
  const handleSelectItem = useCallback((item: ReviewItem) => {
    const link = provenance?.links?.[item.pointer]
    const wordIds = link?.spans?.flatMap((s) => s.word_ids) ?? []
    selectPointer(item.pointer, item.node_id, wordIds, 'review')
  }, [provenance, selectPointer])

  // Keyboard navigation shortcuts: J, K, C, E, 1..4
  useEffect(() => {
    const handleKeyDown = (e: KeyboardEvent) => {
      const target = e.target as HTMLElement
      if (['INPUT', 'TEXTAREA'].includes(target.tagName) || target.isContentEditable) return
      if (filteredItems.length === 0) return

      if (e.key === 'j' || e.key === 'J') {
        e.preventDefault()
        const next = activeIndex === -1 ? 0 : Math.min(filteredItems.length - 1, activeIndex + 1)
        if (filteredItems[next]) handleSelectItem(filteredItems[next])
      } else if (e.key === 'k' || e.key === 'K') {
        e.preventDefault()
        const prev = activeIndex === -1 ? filteredItems.length - 1 : Math.max(0, activeIndex - 1)
        if (filteredItems[prev]) handleSelectItem(filteredItems[prev])
      } else if (e.key === 'c' || e.key === 'C') {
        if (selection.pointer) {
          e.preventDefault()
          confirmField(selection.pointer)
        }
      } else if (e.key === 'e' || e.key === 'E') {
        if (selection.pointer) {
          e.preventDefault()
          onFocusEditor?.(selection.pointer)
        }
      } else if (['1', '2', '3', '4'].includes(e.key)) {
        if (selection.pointer) {
          const candIdx = parseInt(e.key, 10) - 1
          resolveAmbiguity(selection.pointer, candIdx)
        }
      }
    }

    window.addEventListener('keydown', handleKeyDown)
    return () => window.removeEventListener('keydown', handleKeyDown)
  }, [activeIndex, filteredItems, selection.pointer, confirmField, handleSelectItem, onFocusEditor, resolveAmbiguity])

  return (
    <aside className="review-sidebar">
      <div className="review-sidebar-header">
        <h3>Review Queue</h3>
        <span className="pending-pill">{summary.pending} pending</span>
      </div>

      {/* Triage filter pills */}
      <div className="review-filter-bar">
        <button
          type="button"
          className={`filter-chip ${filterReason === 'all' ? 'active' : ''}`}
          onClick={() => setFilterReason('all')}
        >
          All ({summary.pending})
        </button>
        {summary.low_confidence > 0 && (
          <button
            type="button"
            className={`filter-chip low_confidence ${filterReason === 'low_confidence' ? 'active' : ''}`}
            onClick={() => setFilterReason('low_confidence')}
          >
            Confidence ({summary.low_confidence})
          </button>
        )}
        {summary.ambiguous > 0 && (
          <button
            type="button"
            className={`filter-chip ambiguous ${filterReason === 'ambiguous' ? 'active' : ''}`}
            onClick={() => setFilterReason('ambiguous')}
          >
            Ambiguous ({summary.ambiguous})
          </button>
        )}
        {summary.unlinked > 0 && (
          <button
            type="button"
            className={`filter-chip unlinked ${filterReason === 'unlinked' ? 'active' : ''}`}
            onClick={() => setFilterReason('unlinked')}
          >
            Unlinked ({summary.unlinked})
          </button>
        )}
        {summary.failed_checks > 0 && (
          <button
            type="button"
            className={`filter-chip failed_check ${filterReason === 'failed_check' ? 'active' : ''}`}
            onClick={() => setFilterReason('failed_check')}
          >
            Check Errors ({summary.failed_checks})
          </button>
        )}
      </div>

      <div className="review-items-list">
        {filteredItems.length === 0 ? (
          <div className="review-empty-state">All fields reconciled and confirmed.</div>
        ) : (
          filteredItems.map((item) => {
            const isSelected = item.pointer === selection.pointer
            const meta = fieldMeta[item.pointer]
            const link = provenance?.links?.[item.pointer]

            return (
              <div
                key={item.pointer}
                className={`review-card ${isSelected ? 'selected' : ''}`}
                data-testid={`review-card-${item.pointer}`}
                onClick={() => handleSelectItem(item)}
              >
                <div className="card-top">
                  <span className="card-pointer" title={item.pointer}>
                    {item.pointer}
                  </span>
                  <button
                    type="button"
                    className="confirm-btn"
                    title="Confirm value (C)"
                    onClick={(e) => {
                      e.stopPropagation()
                      confirmField(item.pointer)
                    }}
                  >
                    Confirm
                  </button>
                </div>

                <div className="card-reasons">
                  {item.reasons.map((r) => (
                    <span key={r} className={`reason-badge badge-${r}`}>
                      {r.replace('_', ' ')}
                    </span>
                  ))}
                  {meta?.confidence != null && (
                    <span className="confidence-tag">
                      conf: {(meta.confidence * 100).toFixed(0)}%
                    </span>
                  )}
                </div>

                {/* Candidate picker for ambiguous items */}
                {link?.status === 'ambiguous' && link.candidates && link.candidates.length > 0 && (
                  <div className="candidate-picker">
                    <span className="candidate-title">Ambiguity Candidates (Press 1..4):</span>
                    <div className="candidate-buttons">
                      {link.candidates.map((cand, idx) => (
                        <button
                          key={idx}
                          type="button"
                          className="candidate-choice-btn"
                          onClick={(e) => {
                            e.stopPropagation()
                            resolveAmbiguity(item.pointer, idx)
                          }}
                        >
                          Choice {idx + 1} ({((cand.score ?? 0) * 100).toFixed(0)}%)
                        </button>
                      ))}
                    </div>
                  </div>
                )}
              </div>
            )
          })
        )}
      </div>

      <div className="keyboard-shortcuts-footer">
        <span><b>J</b>/<b>K</b> Navigate</span>
        <span><b>C</b> Confirm</span>
        <span><b>E</b> Focus Editor</span>
        <span><b>1..4</b> Pick</span>
      </div>
    </aside>
  )
}