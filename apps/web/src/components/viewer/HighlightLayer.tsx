// apps/web/src/components/viewer/HighlightLayer.tsx

import React, { useMemo } from 'react'
import type { ProvenanceMap } from '../../lib/contracts'
import { toScreenRect } from '../../lib/coordinateTransforms'
import { highlightsFor } from '../../lib/provenance'
import { useSelectionStore } from '../../lib/stores/selectionStore'

interface HighlightLayerProps {
  page: number
  pageWidth: number // PDF points
  pageHeight: number // PDF points
  renderedWidth: number // Canvas pixels
  renderedHeight: number // Canvas pixels
  rotation?: 0 | 90 | 180 | 270
  provenance?: ProvenanceMap
}

export const HighlightLayer: React.FC<HighlightLayerProps> = ({
  page,
  pageWidth,
  pageHeight,
  renderedWidth,
  renderedHeight,
  rotation = 0,
  provenance,
}) => {
  const selection = useSelectionStore()

  const highlights = useMemo(() => {
    if (!provenance?.links) return []
    const all = highlightsFor(selection, provenance.links)
    return all.filter((h) => h.page === page)
  }, [selection, provenance, page])

  // Canonical scale based on unrotated page dimension
  const scale =
    rotation === 90 || rotation === 270
      ? renderedWidth / (pageHeight || 1)
      : renderedWidth / (pageWidth || 1)

  return (
    <svg
      className="highlight-layer"
      style={{
        position: 'absolute',
        top: 0,
        left: 0,
        width: renderedWidth,
        height: renderedHeight,
        pointerEvents: 'none',
      }}
    >
      {highlights.map((h) => {
        // P1-7 FIX: Apply rotation affine transformation
        const { left, top, width, height } = toScreenRect(
          h.rect,
          pageWidth,
          pageHeight,
          rotation,
          scale
        )

        const classes = [
          'pdf-highlight',
          `highlight-${h.kind}`,
          `status-${h.status}`,
          h.pulse ? 'pulse' : '',
        ]
          .filter(Boolean)
          .join(' ')

        return (
          <rect
            key={h.key}
            x={left}
            y={top}
            width={width}
            height={height}
            className={classes}
            data-pointer={h.pointer}
            data-status={h.status}
            data-kind={h.kind}
          />
        )
      })}
    </svg>
  )
}