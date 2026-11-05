// apps/web/src/components/viewer/ManualLinkDialog.tsx
import React, { useMemo, useState } from 'react'
import type { LayoutPageSlice, LayoutWord } from '../../lib/contracts'
import { useDraftStore } from '../../lib/stores/draftStore'
import { useSelectionStore } from '../../lib/stores/selectionStore'
import type { Rect } from '../../lib/types'
import './viewer.css'

interface ManualLinkDialogProps {
  page: number
  wordIds: string[]
  pageSlice?: LayoutPageSlice | null
  onClose: () => void
}

export const ManualLinkDialog: React.FC<ManualLinkDialogProps> = ({
  page,
  wordIds,
  pageSlice,
  onClose,
}) => {
  const { fieldMeta, nodeIds, applyManualLink } = useDraftStore()
  const clearSelection = useSelectionStore((s) => s.clearSelection)
  const [searchTerm, setSearchTerm] = useState('')

  // Compute physical line union bounding boxes so SVG highlights render accurately
  const computedRects = useMemo((): Rect[] => {
    if (!pageSlice?.words?.length || !wordIds.length) return []
    const selectedWords = pageSlice.words.filter((w) => wordIds.includes(w.id))
    if (!selectedWords.length) return []

    const byLine = new Map<string, LayoutWord[]>()
    selectedWords.forEach((w) => {
      const lineKey = w.line || `p${page}_default`
      const list = byLine.get(lineKey) || []
      list.push(w)
      byLine.set(lineKey, list)
    })

    return Array.from(byLine.values()).map((ws) => [
      Math.min(...ws.map((w) => w.bbox[0])),
      Math.min(...ws.map((w) => w.bbox[1])),
      Math.max(...ws.map((w) => w.bbox[2])),
      Math.max(...ws.map((w) => w.bbox[3])),
    ])
  }, [pageSlice, wordIds, page])

  // Gather candidate field pointers that are available
  const availablePointers = Object.keys(nodeIds).filter((ptr) =>
    ptr.toLowerCase().includes(searchTerm.toLowerCase())
  )

  const handleLinkTo = (pointer: string) => {
    applyManualLink(pointer, wordIds, page, computedRects)
    clearSelection()
    onClose()
  }

  return (
    <div className="manual-link-overlay" onClick={onClose}>
      <div className="manual-link-modal" onClick={(e) => e.stopPropagation()}>
        <div className="modal-header">
          <h4>Link Selected Words to Field</h4>
          <button type="button" className="close-btn" onClick={onClose}>
            &times;
          </button>
        </div>
        <p className="modal-desc">
          Linking <b>{wordIds.length} words</b> on Page {page} to JSON extraction.
        </p>

        <input
          type="search"
          placeholder="Filter field pointer (e.g. /opening_balance)..."
          className="pointer-search-input"
          value={searchTerm}
          onChange={(e) => setSearchTerm(e.target.value)}
          autoFocus
        />

        <div className="pointer-list">
          {availablePointers.length === 0 ? (
            <div className="no-matches">No matching fields found.</div>
          ) : (
            availablePointers.map((ptr) => (
              <button
                key={ptr}
                type="button"
                className="pointer-option-btn"
                onClick={() => handleLinkTo(ptr)}
              >
                <span>{ptr}</span>
                <span className="badge-state">
                  {fieldMeta[ptr]?.review_state || 'pending'}
                </span>
              </button>
            ))
          )}
        </div>
      </div>
    </div>
  )
}