// apps/web/src/components/viewer/HighlightLayer.tsx
import React, { useMemo } from 'react'
import type { ProvenanceMap } from '../../lib/contracts'
import { highlightsFor } from '../../lib/provenance'
import { useSelectionStore } from '../../lib/stores/selectionStore'

interface HighlightLayerProps {
  page: number
  pageWidth: number // PDF points
  pageHeight: number // PDF points
  renderedWidth: number // Canvas pixels
  renderedHeight: number // Canvas pixels
  provenance?: ProvenanceMap
}

export const HighlightLayer: React.FC<HighlightLayerProps> = ({
  page,
  pageWidth,
  pageHeight,
  renderedWidth,
  renderedHeight,
  provenance,
}) => {
  const selection = useSelectionStore()

  // Compute active highlights for this selection and provenance map
  const highlights = useMemo(() => {
    if (!provenance?.links) return []
    const all = highlightsFor(selection, provenance.links)
    return all.filter((h) => h.page === page)
  }, [selection, provenance, page])

  // Coordinate projection scaling factors: PDF points -> Viewport Pixels
  const scaleX = renderedWidth / (pageWidth || 1)
  const scaleY = renderedHeight / (pageHeight || 1)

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
        const [x0, top, x1, bottom] = h.rect
        const x = x0 * scaleX
        const y = top * scaleY
        const width = (x1 - x0) * scaleX
        const height = (bottom - top) * scaleY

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
            x={x}
            y={y}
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