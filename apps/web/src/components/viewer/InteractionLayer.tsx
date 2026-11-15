// apps/web/src/components/viewer/InteractionLayer.tsx

import React, { useMemo, useRef, useState } from 'react'
import type { LayoutPageSlice, LayoutWord, ProvenanceMap } from '../../lib/contracts'
import { toScreenRect } from '../../lib/coordinateTransforms'
import { buildWordIndex, candidatesAtWord } from '../../lib/provenance'
import { useSelectionStore } from '../../lib/stores/selectionStore'

interface InteractionLayerProps {
  pageSlice: LayoutPageSlice
  renderedWidth: number
  renderedHeight: number
  rotation?: 0 | 90 | 180 | 270
  provenance?: ProvenanceMap
}

export const InteractionLayer: React.FC<InteractionLayerProps> = ({
  pageSlice,
  renderedWidth,
  renderedHeight,
  rotation = 0,
  provenance,
}) => {
  const dispatch = useSelectionStore((s) => s.dispatch)
  const [selectedWordIds, setSelectedWordIds] = useState<string[]>([])
  const [isDragging, setIsDragging] = useState(false)

  // Refs to suppress trailing native click event after dragging
  const isDragSelectingRef = useRef(false)
  const suppressClickRef = useRef(false)

  const pageWidth = pageSlice.page.width || 1
  const pageHeight = pageSlice.page.height || 1

  const scale =
    rotation === 90 || rotation === 270
      ? renderedWidth / pageHeight
      : renderedWidth / pageWidth

  const wordIndex = useMemo(() => {
    return buildWordIndex(provenance?.links)
  }, [provenance])

  const handleWordClick = (word: LayoutWord, e: React.MouseEvent) => {
    e.stopPropagation()

    // Ignore click if a multi-token drag selection just occurred
    if (suppressClickRef.current) {
      return
    }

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
    isDragSelectingRef.current = false
    setSelectedWordIds([wordId])
  }

  const handleMouseEnter = (wordId: string) => {
    if (isDragging) {
      isDragSelectingRef.current = true
      if (!selectedWordIds.includes(wordId)) {
        setSelectedWordIds((prev) => [...prev, wordId])
      }
    }
  }

  const handleMouseUp = () => {
    if (isDragging) {
      setIsDragging(false)
      // Dispatch multi-word selection and suppress immediate trailing click
      if (isDragSelectingRef.current && selectedWordIds.length > 1) {
        suppressClickRef.current = true
        dispatch({
          type: 'clickWords',
          wordIds: selectedWordIds,
          candidates: [],
        })
        setTimeout(() => {
          suppressClickRef.current = false
        }, 150)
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
        const { left, top, width, height } = toScreenRect(
          w.bbox,
          pageWidth,
          pageHeight,
          rotation,
          scale
        )

        return (
          <div
            key={w.id}
            className="word-hitbox"
            data-word-id={w.id}
            data-word-text={w.text}
            style={{
              position: 'absolute',
              left,
              top,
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