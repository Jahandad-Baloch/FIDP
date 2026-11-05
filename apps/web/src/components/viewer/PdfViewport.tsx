// apps/web/src/components/viewer/PdfViewport.tsx
import React, { useEffect, useRef, useState, useCallback } from 'react'
import * as pdfjsLib from 'pdfjs-dist'
import {
  ZoomIn,
  ZoomOut,
  RotateCw,
  Maximize2,
  RefreshCw,
  AlertTriangle,
} from 'lucide-react'
import type { LayoutPageSlice, ProvenanceMap } from '../../lib/contracts'
import { HighlightLayer } from './HighlightLayer'
import { InteractionLayer } from './InteractionLayer'
import { ManualLinkDialog } from './ManualLinkDialog'
import { useSelectionStore } from '../../lib/stores/selectionStore'
import './viewer.css'

pdfjsLib.GlobalWorkerOptions.workerSrc = new URL(
  'pdfjs-dist/build/pdf.worker.min.mjs',
  import.meta.url
).toString()

interface PdfViewportProps {
  pdfUrl: string
  layoutArtifactId: string
  pageCount: number
  provenance?: ProvenanceMap
  activePage?: number
  onPageChange?: (page: number) => void
}

export const PdfViewport: React.FC<PdfViewportProps> = ({
  pdfUrl,
  layoutArtifactId,
  pageCount,
  provenance,
  activePage = 1,
  onPageChange,
}) => {
  const [pdfDoc, setPdfDoc] = useState<pdfjsLib.PDFDocumentProxy | null>(null)
  const [currentPage, setCurrentPage] = useState<number>(activePage)
  const [pageSlice, setPageSlice] = useState<LayoutPageSlice | null>(null)
  const [pageSize, setPageSize] = useState<{ width: number; height: number }>({ width: 0, height: 0 })
  const [loading, setLoading] = useState<boolean>(true)
  const [errorMessage, setErrorMessage] = useState<string | null>(null)

  // Interactive zoom & rotation state
  const [zoom, setZoom] = useState<number>(1.0)
  const [rotation, setRotation] = useState<0 | 90 | 180 | 270>(0)

  const canvasRef = useRef<HTMLCanvasElement | null>(null)
  const containerRef = useRef<HTMLDivElement | null>(null)
  const renderTaskRef = useRef<pdfjsLib.RenderTask | null>(null)

  // Selection & Manual Link modal state
  const selection = useSelectionStore()
  const isManualLinkOpen = selection.origin === 'pdf' && selection.wordIds.length > 0 && !selection.pointer

  // 1. Load PDF document
  const loadDocument = useCallback(() => {
    if (!pdfUrl) return
    let cancelled = false
    setLoading(true)
    setErrorMessage(null)

    pdfjsLib.getDocument({ url: pdfUrl }).promise.then(
      (doc) => {
        if (!cancelled) {
          setPdfDoc(doc)
          setLoading(false)
        }
      },
      (err: unknown) => {
        if (!cancelled) {
          setErrorMessage(
            (err as Error)?.message || 'Failed to download or parse PDF document.'
          )
          setLoading(false)
        }
      }
    )

    return () => {
      cancelled = true
    }
  }, [pdfUrl])

  useEffect(() => {
    const cleanup = loadDocument()
    return () => cleanup?.()
  }, [loadDocument])

  // 2. Fetch LayoutPageSlice on page change
  const fetchLayoutPageSlice = useCallback(async (page: number) => {
    if (!layoutArtifactId) return
    try {
      const res = await fetch(`/api/v1/artifacts/${layoutArtifactId}/layout?page=${page}`)
      if (res.ok) {
        const slice: LayoutPageSlice = await res.json()
        setPageSlice(slice)
      }
    } catch (err) {
      console.warn(`Failed to fetch layout slice for page ${page}:`, err)
    }
  }, [layoutArtifactId])

  useEffect(() => {
    fetchLayoutPageSlice(currentPage)
  }, [currentPage, fetchLayoutPageSlice])

  // 3. Render Canvas with High-DPI Scaling & Transform
  useEffect(() => {
    if (!pdfDoc || !canvasRef.current) return

    let cancelled = false
    if (renderTaskRef.current) {
      renderTaskRef.current.cancel()
    }

    pdfDoc.getPage(currentPage).then((page) => {
      if (cancelled || !canvasRef.current) return

      const viewport = page.getViewport({ scale: zoom, rotation })
      const canvas = canvasRef.current
      const ctx = canvas.getContext('2d')
      if (!ctx) return

      const dpr = window.devicePixelRatio || 1
      canvas.width = Math.floor(viewport.width * dpr)
      canvas.height = Math.floor(viewport.height * dpr)
      canvas.style.width = `${viewport.width}px`
      canvas.style.height = `${viewport.height}px`

      setPageSize({ width: viewport.width, height: viewport.height })

      ctx.setTransform(dpr, 0, 0, dpr, 0, 0)
      ctx.clearRect(0, 0, viewport.width, viewport.height)

      const renderContext = {
        canvasContext: ctx,
        viewport,
        canvas,
      }

      const task = page.render(renderContext)
      renderTaskRef.current = task

      task.promise.catch((err: any) => {
        if (err?.name !== 'RenderingCancelledException') {
          console.error('PDF render error:', err)
        }
      })
    })

    return () => {
      cancelled = true
      if (renderTaskRef.current) {
        renderTaskRef.current.cancel()
      }
    }
  }, [pdfDoc, currentPage, zoom, rotation])

  // Toolbar Actions
  const handleZoomIn = () => setZoom((z) => Math.min(3.0, +(z + 0.2).toFixed(2)))
  const handleZoomOut = () => setZoom((z) => Math.max(0.5, +(z - 0.2).toFixed(2)))
  const handleResetZoom = () => setZoom(1.0)
  const handleRotate = () => setRotation((r) => ((r + 90) % 360) as 0 | 90 | 180 | 270)

  const handleFitWidth = () => {
    if (!containerRef.current || !pageSlice) return
    const containerWidth = containerRef.current.clientWidth - 48
    const pagePtWidth = rotation === 90 || rotation === 270 ? pageSlice.page.height : pageSlice.page.width
    if (pagePtWidth > 0) {
      setZoom(+(containerWidth / pagePtWidth).toFixed(2))
    }
  }

  const handlePagePrev = () => {
    if (currentPage > 1) {
      const p = currentPage - 1
      setCurrentPage(p)
      onPageChange?.(p)
    }
  }

  const handlePageNext = () => {
    if (currentPage < pageCount) {
      const p = currentPage + 1
      setCurrentPage(p)
      onPageChange?.(p)
    }
  }

  return (
    <div className="pdf-viewport-container" ref={containerRef}>
      {/* Viewport Toolbar */}
      <div className="pdf-toolbar">
        <div className="toolbar-group">
          <button type="button" onClick={handlePagePrev} disabled={currentPage <= 1}>
            Prev
          </button>
          <span className="page-indicator">
            {currentPage} / {pageCount || 1}
          </span>
          <button type="button" onClick={handlePageNext} disabled={currentPage >= pageCount}>
            Next
          </button>
        </div>

        <div className="toolbar-separator" />

        <div className="toolbar-group">
          <button type="button" onClick={handleZoomOut} title="Zoom Out (-20%)">
            <ZoomOut className="w-3.5 h-3.5" />
          </button>
          <button type="button" onClick={handleResetZoom} className="zoom-label" title="Reset Zoom">
            {Math.round(zoom * 100)}%
          </button>
          <button type="button" onClick={handleZoomIn} title="Zoom In (+20%)">
            <ZoomIn className="w-3.5 h-3.5" />
          </button>
          <button type="button" onClick={handleFitWidth} title="Fit to Container Width">
            <Maximize2 className="w-3.5 h-3.5" />
          </button>
        </div>

        <div className="toolbar-separator" />

        <div className="toolbar-group">
          <button type="button" onClick={handleRotate} title={`Rotate 90° (Current: ${rotation}°)`}>
            <RotateCw className="w-3.5 h-3.5" />
          </button>
        </div>
      </div>

      {/* Main Document Canvas Viewport */}
      <div className="pdf-viewport">
        {loading && <div className="pdf-loading-overlay">Rendering Document...</div>}

        {errorMessage && (
          <div className="pdf-error-container">
            <AlertTriangle className="w-8 h-8 text-rose-500 mb-2" />
            <div className="font-semibold text-rose-300">Document Display Error</div>
            <p className="text-xs text-slate-400 mt-1 max-w-sm text-center">{errorMessage}</p>
            <button type="button" onClick={loadDocument} className="retry-btn mt-3">
              <RefreshCw className="w-3 h-3 mr-1 inline" /> Retry
            </button>
          </div>
        )}

        {!errorMessage && (
          <div
            className="canvas-wrapper"
            style={{ width: pageSize.width, height: pageSize.height }}
          >
            <canvas ref={canvasRef} className="pdf-canvas" />

            {pageSlice && (
              <HighlightLayer
                page={currentPage}
                pageWidth={pageSlice.page.width}
                pageHeight={pageSlice.page.height}
                renderedWidth={pageSize.width}
                renderedHeight={pageSize.height}
                provenance={provenance}
              />
            )}

            {pageSlice && (
              <InteractionLayer
                pageSlice={pageSlice}
                renderedWidth={pageSize.width}
                renderedHeight={pageSize.height}
                provenance={provenance}
              />
            )}
          </div>
        )}
      </div>

      {/* Manual Link Modal Trigger */}
      {isManualLinkOpen && (
        <ManualLinkDialog
          page={currentPage}
          wordIds={selection.wordIds}
          pageSlice={pageSlice}
          onClose={() => useSelectionStore.getState().clearSelection()}
        />
      )}
    </div>
  )
}