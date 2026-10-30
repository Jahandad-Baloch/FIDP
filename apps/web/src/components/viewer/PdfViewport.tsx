// apps/web/src/components/viewer/PdfViewport.tsx
import React, { useEffect, useRef, useState, useCallback } from 'react'
import * as pdfjsLib from 'pdfjs-dist'
import type { LayoutPageSlice, ProvenanceMap } from '../../lib/contracts'
import { HighlightLayer } from './HighlightLayer'
import { InteractionLayer } from './InteractionLayer'
import './viewer.css'

// Set worker source for pdfjs-dist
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
  zoom?: number
  rotation?: 0 | 90 | 180 | 270
  onPageChange?: (page: number) => void
}

export const PdfViewport: React.FC<PdfViewportProps> = ({
  pdfUrl,
  layoutArtifactId,
  pageCount,
  provenance,
  activePage = 1,
  zoom = 1.0,
  rotation = 0,
  onPageChange,
}) => {
  const [pdfDoc, setPdfDoc] = useState<pdfjsLib.PDFDocumentProxy | null>(null)
  const [currentPage, setCurrentPage] = useState<number>(activePage)
  const [pageSlice, setPageSlice] = useState<LayoutPageSlice | null>(null)
  const [pageSize, setPageSize] = useState<{ width: number; height: number }>({ width: 0, height: 0 })
  const [loading, setLoading] = useState<boolean>(true)

  const canvasRef = useRef<HTMLCanvasElement | null>(null)
  const renderTaskRef = useRef<pdfjsLib.RenderTask | null>(null)

  // 1. Load PDF document using object param
  useEffect(() => {
    let cancelled = false
    setLoading(true)

    pdfjsLib.getDocument({ url: pdfUrl }).promise.then(
      (doc) => {
        if (!cancelled) {
          setPdfDoc(doc)
          setLoading(false)
        }
      },
      (err: unknown) => {
        if (!cancelled) {
          console.error('Error loading PDF document:', err)
          setLoading(false)
        }
      }
    )

    return () => {
      cancelled = true
    }
  }, [pdfUrl])

  // 2. Fetch LayoutPageSlice on active page change
  const fetchLayoutPageSlice = useCallback(async (page: number) => {
    try {
      const res = await fetch(`/api/v1/artifacts/${layoutArtifactId}/layout?page=${page}`)
      if (res.ok) {
        const slice: LayoutPageSlice = await res.json()
        setPageSlice(slice)
      }
    } catch (err) {
      console.error(`Failed to fetch layout slice for page ${page}:`, err)
    }
  }, [layoutArtifactId])

  useEffect(() => {
    fetchLayoutPageSlice(currentPage)
  }, [currentPage, fetchLayoutPageSlice])

  // 3. Render Canvas with high-DPI scaling and compliant RenderParameters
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
    <div className="pdf-viewport-container">
      <div className="pdf-toolbar">
        <button type="button" onClick={handlePagePrev} disabled={currentPage <= 1}>
          Prev
        </button>
        <span className="page-indicator">
          Page {currentPage} of {pageCount}
        </span>
        <button type="button" onClick={handlePageNext} disabled={currentPage >= pageCount}>
          Next
        </button>
      </div>

      <div className="pdf-viewport">
        {loading && <div className="pdf-loading-overlay">Loading document...</div>}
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
      </div>
    </div>
  )
}