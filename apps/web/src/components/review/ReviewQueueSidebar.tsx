// apps/web/src/components/review/ReviewQueueSidebar.tsx
import React, { useEffect, useMemo, useState, useCallback, useRef } from 'react'
import { AlertCircle, ListFilter, PanelRightClose } from 'lucide-react'
import type { DocumentTypeDescriptor, HitlPolicy } from '../../lib/contracts'
import { computeReviewItems, summarize, type ReviewItem, type ReviewReason } from '../../lib/review'
import { useDraftStore } from '../../lib/stores/draftStore'
import { useSelectionStore } from '../../lib/stores/selectionStore'
import './review.css'

interface ReviewQueueSidebarProps {
  policy?: HitlPolicy
  descriptors?: DocumentTypeDescriptor[]
  onFocusEditor?: (pointer: string) => void
  onCollapse?: () => void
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
  descriptors = [],
  onFocusEditor,
  onCollapse,
}) => {
  const { fieldMeta, nodeIds, provenance, originalResult, confirmField, resolveAmbiguity } = useDraftStore()
  const selection = useSelectionStore()
  const selectPointer = useSelectionStore((s) => s.selectPointer)
  const [filterReason, setFilterReason] = useState<ReviewReason | 'all'>('all')
  const listRef = useRef<HTMLDivElement | null>(null)

  const activeDescriptor = useMemo(() => {
    if (!originalResult?.document_type || !descriptors.length) return null
    return descriptors.find((d) => d.type === originalResult.document_type) ?? null
  }, [originalResult?.document_type, descriptors])

  const getFieldLabel = useCallback((pointer: string): string => {
    if (!activeDescriptor?.field_labels) return pointer
    if (activeDescriptor.field_labels[pointer]) return activeDescriptor.field_labels[pointer]
    for (const [pattern, label] of Object.entries(activeDescriptor.field_labels)) {
      const regex = new RegExp('^' + pattern.replace(/\*/g, '[^/]+') + '$')
      if (regex.test(pointer)) return label
    }
    return pointer
  }, [activeDescriptor])

  const reviewItems = useMemo(() => computeReviewItems(
    {
      field_meta: fieldMeta,
      node_ids: nodeIds,
      provenance: provenance || undefined,
      validation: originalResult?.validation,
      extraction: originalResult?.extraction,
    },
    policy,
  ), [fieldMeta, nodeIds, provenance, originalResult?.validation, originalResult?.extraction, policy])

  const summary = useMemo(() => summarize(reviewItems), [reviewItems])

  const failedChecks = useMemo(
    () => originalResult?.validation?.checks?.filter((c) => c.status === 'failed') || [],
    [originalResult?.validation?.checks],
  )

  const filteredItems = useMemo(() => {
    if (filterReason === 'all') return reviewItems
    return reviewItems.filter((item) => item.reasons.includes(filterReason))
  }, [reviewItems, filterReason])

  const activeIndex = useMemo(() => {
    if (!selection.pointer) return -1
    return filteredItems.findIndex((it) => it.pointer === selection.pointer)
  }, [filteredItems, selection.pointer])

  const handleSelectItem = useCallback((item: ReviewItem) => {
    const link = provenance?.links?.[item.pointer]
    const wordIds = link?.spans?.flatMap((s) => s.word_ids) ?? []
    selectPointer(item.pointer, item.node_id, wordIds, 'review')
  }, [provenance, selectPointer])

  const handlePointerJump = useCallback((pointer: string) => {
    const link = provenance?.links?.[pointer]
    const wordIds = link?.spans?.flatMap((s) => s.word_ids) ?? []
    selectPointer(pointer, nodeIds[pointer] ?? null, wordIds, 'review')
  }, [provenance, nodeIds, selectPointer])

  useEffect(() => {
    if (!selection.pointer || !listRef.current) return
    const el = listRef.current.querySelector(`[data-ptr="${CSS.escape(selection.pointer)}"]`)
    el?.scrollIntoView({ block: 'nearest' })
  }, [selection.pointer])

  useEffect(() => {
    const handleKeyDown = (e: KeyboardEvent) => {
      const target = e.target as HTMLElement
      if (
        ['INPUT', 'TEXTAREA', 'SELECT'].includes(target.tagName) ||
        target.isContentEditable ||
        target.closest('.monaco-editor') ||
        document.querySelector('.scrim')
      ) return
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
        if (selection.pointer) { e.preventDefault(); confirmField(selection.pointer) }
      } else if (e.key === 'e' || e.key === 'E') {
        if (selection.pointer) { e.preventDefault(); onFocusEditor?.(selection.pointer) }
      } else if (['1', '2', '3', '4'].includes(e.key)) {
        if (selection.pointer) resolveAmbiguity(selection.pointer, parseInt(e.key, 10) - 1)
      }
    }
    window.addEventListener('keydown', handleKeyDown)
    return () => window.removeEventListener('keydown', handleKeyDown)
  }, [activeIndex, filteredItems, selection.pointer, confirmField, handleSelectItem, onFocusEditor, resolveAmbiguity])

  return (
    <aside className="rq" aria-label="Review queue">
      <div className="rq-head">
        <h3><ListFilter width={13} height={13} /> Review Queue</h3>
        <div className="rq-head-right">
          <span className={`pending-pill ${summary.pending === 0 ? 'zero' : ''}`}>{summary.pending} pending</span>
          {onCollapse && (
            <button type="button" className="icon-btn" onClick={onCollapse} title="Hide review queue" aria-label="Hide review queue">
              <PanelRightClose width={14} height={14} />
            </button>
          )}
        </div>
      </div>
      {activeDescriptor && (
        <div className="rq-type">Type: <b>{activeDescriptor.label}</b></div>
      )}

      {failedChecks.length > 0 && (
        <div className="rq-alerts">
          <div className="rq-alerts-title"><AlertCircle width={12} height={12} /> Validation issues ({failedChecks.length})</div>
          {failedChecks.map((check) => (
            <div key={check.id} className="rq-alert">
              <div className="rq-alert-msg">{check.message}</div>
              {check.pointers && check.pointers.length > 0 && (
                <div className="rq-alert-ptrs">
                  {check.pointers.map((ptr) => (
                    <button key={ptr} type="button" className="link-chip" onClick={() => handlePointerJump(ptr)} title={`Jump to ${ptr}`}>
                      {getFieldLabel(ptr)}
                    </button>
                  ))}
                </div>
              )}
            </div>
          ))}
        </div>
      )}

      <div className="rq-filters">
        <button type="button" className={`fchip ${filterReason === 'all' ? 'on' : ''}`} onClick={() => setFilterReason('all')}>
          All ({summary.pending})
        </button>
        {summary.low_confidence > 0 && (
          <button type="button" className={`fchip ${filterReason === 'low_confidence' ? 'on' : ''}`} onClick={() => setFilterReason('low_confidence')}>
            Confidence ({summary.low_confidence})
          </button>
        )}
        {summary.ambiguous > 0 && (
          <button type="button" className={`fchip ${filterReason === 'ambiguous' ? 'on' : ''}`} onClick={() => setFilterReason('ambiguous')}>
            Ambiguous ({summary.ambiguous})
          </button>
        )}
        {summary.unlinked > 0 && (
          <button type="button" className={`fchip ${filterReason === 'unlinked' ? 'on' : ''}`} onClick={() => setFilterReason('unlinked')}>
            Unlinked ({summary.unlinked})
          </button>
        )}
        {summary.failed_checks > 0 && (
          <button type="button" className={`fchip ${filterReason === 'failed_check' ? 'on' : ''}`} onClick={() => setFilterReason('failed_check')}>
            Errors ({summary.failed_checks})
          </button>
        )}
      </div>

      <div className="rq-list" ref={listRef}>
        {filteredItems.length === 0 ? (
          <div className="rq-empty">✓ All fields reconciled and confirmed.</div>
        ) : (
          filteredItems.map((item) => {
            const isSelected = item.pointer === selection.pointer
            const meta = fieldMeta[item.pointer]
            const link = provenance?.links?.[item.pointer]
            return (
              <div
                key={item.pointer}
                className={`rq-card ${isSelected ? 'sel' : ''}`}
                data-ptr={item.pointer}
                data-testid={`review-card-${item.pointer}`}
                onClick={() => handleSelectItem(item)}
              >
                <div className="rq-card-top">
                  <span className="rq-label" title={item.pointer}>{getFieldLabel(item.pointer)}</span>
                  <button
                    type="button" className="btn-confirm" title="Confirm value (C)"
                    onClick={(e) => { e.stopPropagation(); confirmField(item.pointer) }}
                  >
                    Confirm
                  </button>
                </div>
                <div className="rq-pointer">{item.pointer}</div>
                <div className="rq-reasons">
                  {item.reasons.map((r) => (
                    <span key={r} className={`rbadge rb-${r}`}>{r.replace(/_/g, ' ')}</span>
                  ))}
                  {meta?.confidence != null && (
                    <span className="conf-tag">{(meta.confidence * 100).toFixed(0)}%</span>
                  )}
                </div>
                {link?.status === 'ambiguous' && link.candidates && link.candidates.length > 0 && (
                  <div className="rq-cands">
                    <span className="rq-cands-title">Ambiguity candidates (press 1–4):</span>
                    <div className="rq-cands-btns">
                      {link.candidates.map((cand, idx) => (
                        <button
                          key={idx} type="button" className="cand-btn"
                          onClick={(e) => { e.stopPropagation(); resolveAmbiguity(item.pointer, idx) }}
                        >
                          Choice {idx + 1} · {((cand.score ?? 0) * 100).toFixed(0)}%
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

      <div className="rq-foot">
        <span><span className="kbd">J</span>/<span className="kbd">K</span> navigate</span>
        <span><span className="kbd">C</span> confirm</span>
        <span><span className="kbd">E</span> editor</span>
        <span><span className="kbd">1-4</span> pick</span>
      </div>
    </aside>
  )
}