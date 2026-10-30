// apps/web/src/components/viewer/InteractionLayer.tsx
import React, { useMemo, useState } from 'react'
import type { LayoutPageSlice, LayoutWord, ProvenanceMap } from '../../lib/contracts'
import { buildWordIndex, candidatesAtWord } from '../../lib/provenance'
import { useSelectionStore } from '../../lib/stores/selectionStore'

interface InteractionLayerProps {
  pageSlice: LayoutPageSlice
  renderedWidth: number
  renderedHeight: number
  provenance?: ProvenanceMap
}

export const InteractionLayer: React.FC<InteractionLayerProps> = ({
  pageSlice,
  renderedWidth,
  renderedHeight,
  provenance,
}) => {
  const dispatch = useSelectionStore((s) => s.dispatch)
  const [selectedWordIds, setSelectedWordIds] = useState<string[]>([])
  const [isDragging, setIsDragging] = useState(false)

  const scaleX = renderedWidth / (pageSlice.page.width || 1)
  const scaleY = renderedHeight / (pageSlice.page.height || 1)

  const wordIndex = useMemo(() => {
    return buildWordIndex(provenance?.links)
  }, [provenance])

  const handleWordClick = (word: LayoutWord, e: React.MouseEvent) => {
    e.stopPropagation()
    const matchingPointers = candidatesAtWord(wordIndex, word.id)

    const candidateObjects = matchingPointers.map((ptr) => ({
      pointer: ptr,
      nodeId: provenance?.links?.[ptr]?.node_id ?? null,
    }))

    dispatch({
      type: 'clickWords',
      wordIds: [word.id],
      candidates: candidateObjects,
    })
  }

  const handleWordHover = (word: LayoutWord | null) => {
    if (!word) {
      dispatch({ type: 'hover', pointer: null, origin: null })
      return
    }
    const candidates = candidatesAtWord(wordIndex, word.id)
    dispatch({
      type: 'hover',
      pointer: candidates[0] ?? null,
      origin: 'pdf',
    })
  }

  const handleMouseDown = (wordId: string) => {
    setIsDragging(true)
    setSelectedWordIds([wordId])
  }

  const handleMouseEnter = (wordId: string) => {
    if (isDragging && !selectedWordIds.includes(wordId)) {
      setSelectedWordIds((prev) => [...prev, wordId])
    }
  }

  const handleMouseUp = () => {
    if (isDragging) {
      setIsDragging(false)
      if (selectedWordIds.length > 1) {
        dispatch({
          type: 'clickWords',
          wordIds: selectedWordIds,
          candidates: [],
        })
      }
    }
  }

  return (
    <div
      className="interaction-layer"
      onMouseUp={handleMouseUp}
      onMouseLeave={() => handleWordHover(null)}
      style={{
        position: 'absolute',
        top: 0,
        left: 0,
        width: renderedWidth,
        height: renderedHeight,
      }}
    >
      {pageSlice.words.map((w) => {
        const [x0, top, x1, bottom] = w.bbox
        const left = x0 * scaleX
        const t = top * scaleY
        const width = (x1 - x0) * scaleX
        const height = (bottom - top) * scaleY

        return (
          <div
            key={w.id}
            className="word-hitbox"
            data-word-id={w.id}
            data-word-text={w.text}
            style={{
              position: 'absolute',
              left,
              top: t,
              width,
              height,
            }}
            onClick={(e) => handleWordClick(w, e)}
            onMouseEnter={() => {
              handleWordHover(w)
              handleMouseEnter(w.id)
            }}
            onMouseDown={() => handleMouseDown(w.id)}
          />
        )
      })}
    </div>
  )
}