// apps/web/src/components/viewer/ManualLinkDialog.tsx
import React, { useState } from 'react'
import { useDraftStore } from '../../lib/stores/draftStore'
import { useSelectionStore } from '../../lib/stores/selectionStore'
import './review.css'

interface ManualLinkDialogProps {
  page: number
  wordIds: string[]
  onClose: () => void
}

export const ManualLinkDialog: React.FC<ManualLinkDialogProps> = ({ page, wordIds, onClose }) => {
  const { fieldMeta, nodeIds, applyManualLink } = useDraftStore()
  const clearSelection = useSelectionStore((s) => s.clearSelection)
  const [searchTerm, setSearchTerm] = useState('')

  // Gather candidate field pointers that are unlinked or available
  const availablePointers = Object.keys(nodeIds).filter((ptr) =>
    ptr.toLowerCase().includes(searchTerm.toLowerCase())
  )

  const handleLinkTo = (pointer: string) => {
    applyManualLink(pointer, wordIds, page)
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
                <span className="badge-state">{fieldMeta[ptr]?.review_state || 'pending'}</span>
              </button>
            ))
          )}
        </div>
      </div>
    </div>
  )
}