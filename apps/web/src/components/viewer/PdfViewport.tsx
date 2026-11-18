// apps/web/src/components/viewer/PdfViewport.tsx

import React, { useEffect, useRef, useState, useCallback } from 'react'
import * as pdfjsLib from 'pdfjs-dist'
import { ZoomIn, ZoomOut, RotateCw, Maximize2, RefreshCw, AlertTriangle } from 'lucide-react'
import type { LayoutPageSlice, ProvenanceMap } from '../../lib/contracts'
import { toScreenRect } from '../../lib/coordinateTransforms'
import { shouldReveal } from '../../lib/selection'
import { HighlightLayer } from './HighlightLayer'
import { InteractionLayer } from './InteractionLayer'
import { ManualLinkDialog } from './ManualLinkDialog'
import { useSelectionStore } from '../../lib/stores/selectionStore'
import './viewer.css'

pdfjsLib.GlobalWorkerOptions.workerSrc = new URL(
  'pdfjs-dist/build/pdf.worker.min.mjs',
  import.meta.url,
).toString()

interface PdfViewportProps {
  pdfUrl: string
  layoutArtifactId: string
  pageCount: number
  provenance?: ProvenanceMap
  activePage?: number
  onPageChange?: (page: number) => void
}

const clampZoom = (z: number) => Math.min(3, Math.max(0.4, z))

export const PdfViewport: React.FC<PdfViewportProps> = ({
  pdfUrl, layoutArtifactId, pageCount, provenance, activePage = 1, onPageChange,
}) => {
  const [pdfDoc, setPdfDoc] = useState<pdfjsLib.PDFDocumentProxy | null>(null)
  const [currentPage, setCurrentPage] = useState<number>(activePage)
  const [pageSlice, setPageSlice] = useState<LayoutPageSlice | null>(null)
  const [pageSize, setPageSize] = useState({ width: 0, height: 0 })
  const [loading, setLoading] = useState(true)
  const [errorMessage, setErrorMessage] = useState<string | null>(null)
  const [zoom, setZoom] = useState(1.0)
  const [rotation, setRotation] = useState<0 | 90 | 180 | 270>(0)

  const canvasRef = useRef<HTMLCanvasElement | null>(null)
  const containerRef = useRef<HTMLDivElement | null>(null)
  const viewportRef = useRef<HTMLDivElement | null>(null)
  const wrapperRef = useRef<HTMLDivElement | null>(null)
  const renderTaskRef = useRef<pdfjsLib.RenderTask | null>(null)
  const pdfDocRef = useRef<pdfjsLib.PDFDocumentProxy | null>(null)
  const fitModeRef = useRef(true)

  const selection = useSelectionStore()
  const isManualLinkOpen = selection.origin === 'pdf' && selection.wordIds.length > 0 && !selection.pointer

  const loadDocument = useCallback(() => {
    if (!pdfUrl) { setLoading(false); return }
    let cancelled = false
    setLoading(true)
    setErrorMessage(null)
    pdfjsLib.getDocument({ url: pdfUrl, withCredentials: true }).promise.then(
      (doc) => {
        if (cancelled) { doc.cleanup(); return }
        pdfDocRef.current?.cleanup()
        pdfDocRef.current = doc
        setPdfDoc(doc)
        setLoading(false)
      },
      (err: unknown) => {
        if (!cancelled) {
          setErrorMessage((err as Error)?.message || 'Failed to download or parse the PDF document.')
          setLoading(false)
        }
      },
    )
    return () => { cancelled = true }
  }, [pdfUrl])

  useEffect(() => {
    const cleanup = loadDocument()
    return () => cleanup?.()
  }, [loadDocument])

  useEffect(() => () => { pdfDocRef.current?.cleanup(); pdfDocRef.current = null }, [])

  // Jump to the page of the selected field.
  useEffect(() => {
    if (!selection.pointer || !provenance?.links) return
    const link = provenance.links[selection.pointer]
    const targetPage = link?.spans?.[0]?.page
    if (targetPage && targetPage !== currentPage) {
      setCurrentPage(targetPage)
      onPageChange?.(targetPage)
    }
  }, [selection.pointer, provenance, currentPage, onPageChange])

  const fetchLayoutPageSlice = useCallback(async (page: number) => {
    if (!layoutArtifactId) return
    try {
      const res = await fetch(`/api/v1/artifacts/${layoutArtifactId}/layout?page=${page}`)
      if (res.ok) setPageSlice((await res.json()) as LayoutPageSlice)
    } catch (err) {
      console.warn(`Failed to fetch layout slice for page ${page}:`, err)
    }
  }, [layoutArtifactId])

  useEffect(() => { fetchLayoutPageSlice(currentPage) }, [currentPage, fetchLayoutPageSlice])

  const totalPages = Math.max(pdfDoc?.numPages || 1, pageCount || 1, pageSlice?.page.page || 1)

  // Render canvas.
  useEffect(() => {
    if (!pdfDoc || !canvasRef.current) return
    let cancelled = false
    renderTaskRef.current?.cancel()
    const targetPage = Math.min(Math.max(1, currentPage), pdfDoc.numPages)
    pdfDoc.getPage(targetPage).then((page) => {
      if (cancelled || !canvasRef.current) return
      const viewport = page.getViewport({ scale: zoom, rotation })
      const canvas = canvasRef.current
      const ctx = canvas.getContext('2d')
      if (!ctx) return
      const dpr = Math.min(window.devicePixelRatio || 1, 2)
      canvas.width = Math.floor(viewport.width * dpr)
      canvas.height = Math.floor(viewport.height * dpr)
      canvas.style.width = `${viewport.width}px`
      canvas.style.height = `${viewport.height}px`
      setPageSize({ width: viewport.width, height: viewport.height })
      ctx.setTransform(dpr, 0, 0, dpr, 0, 0)
      ctx.clearRect(0, 0, viewport.width, viewport.height)
      const task = page.render({ canvasContext: ctx, viewport, canvas })
      renderTaskRef.current = task
      task.promise.catch((err: { name?: string }) => {
        if (err?.name !== 'RenderingCancelledException') console.error('PDF render error:', err)
      })
    })
    return () => { cancelled = true; renderTaskRef.current?.cancel() }
  }, [pdfDoc, currentPage, zoom, rotation])

  // Fit-to-width, re-applied on pane resize only while the user hasn't zoomed manually.
  const computeFit = useCallback(() => {
    const el = containerRef.current
    if (!el || !pageSlice) return
    const available = el.clientWidth - 48
    const ptWidth = rotation === 90 || rotation === 270 ? pageSlice.page.height : pageSlice.page.width
    if (ptWidth > 0 && available > 120) {
      setZoom(clampZoom(+(available / ptWidth).toFixed(2)))
    }
  }, [pageSlice, rotation])

  useEffect(() => { if (fitModeRef.current) computeFit() }, [computeFit])

  useEffect(() => {
    const el = containerRef.current
    if (!el) return
    const ro = new ResizeObserver(() => { if (fitModeRef.current) computeFit() })
    ro.observe(el)
    return () => ro.disconnect()
  }, [computeFit])

  // ---- Reveal: scroll the highlighted words into the visible area when the
  // selection came from the JSON editor or review queue (never when the user
  // clicked inside the PDF itself). Centers the union bbox at ~42% height.
  useEffect(() => {
    if (loading || !shouldReveal(selection, 'pdf') || !selection.pointer) return
    const link = provenance?.links?.[selection.pointer]
    const spans = link?.spans?.filter((s) => s.page === currentPage) ?? []
    if (!spans.length || !pageSlice || pageSlice.page.page !== currentPage) return
    const viewport = viewportRef.current
    const wrapper = wrapperRef.current
    if (!viewport || !wrapper || renderedWidth <= 0) return

    const rotated = rotation === 90 || rotation === 270
    const pageW = pageSlice.page.width || 1
    const pageH = pageSlice.page.height || 1
    const scale = renderedWidth / (rotated ? pageH : pageW)

    let left = Infinity, top = Infinity, right = -Infinity, bottom = -Infinity
    for (const span of spans) {
      for (const rect of span.rects ?? []) {
        const r = toScreenRect(rect, pageW, pageH, rotation, scale)
        left = Math.min(left, r.left)
        top = Math.min(top, r.top)
        right = Math.max(right, r.left + r.width)
        bottom = Math.max(bottom, r.top + r.height)
      }
    }
    if (!Number.isFinite(left)) return

    const cx = wrapper.offsetLeft + left + (right - left) / 2
    const cy = wrapper.offsetTop + top + (bottom - top) / 2
    const reduceMotion = window.matchMedia('(prefers-reduced-motion: reduce)').matches
    viewport.scrollTo({
      top: Math.max(0, cy - viewport.clientHeight * 0.42),
      left: Math.max(0, cx - viewport.clientWidth / 2),
      behavior: reduceMotion ? 'auto' : 'smooth',
    })
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [selection.pointer, selection.origin, provenance, currentPage, pageSlice, pageSize.width, pageSize.height, rotation, loading])

  const handleZoomIn = () => { fitModeRef.current = false; setZoom((z) => clampZoom(+(z + 0.2).toFixed(2))) }
  const handleZoomOut = () => { fitModeRef.current = false; setZoom((z) => clampZoom(+(z - 0.2).toFixed(2))) }
  const handleResetZoom = () => { fitModeRef.current = false; setZoom(1.0) }
  const handleFitWidth = () => { fitModeRef.current = true; computeFit() }
  const handleRotate = () => setRotation((r) => ((r + 90) % 360) as 0 | 90 | 180 | 270)

  const handlePagePrev = () => {
    if (currentPage > 1) { const p = currentPage - 1; setCurrentPage(p); onPageChange?.(p) }
  }
  const handlePageNext = () => {
    if (currentPage < totalPages) { const p = currentPage + 1; setCurrentPage(p); onPageChange?.(p) }
  }
  const handlePageSelect = (p: number) => { setCurrentPage(p); onPageChange?.(p) }

  const rotated = rotation === 90 || rotation === 270
  const defaultW = pageSlice ? (rotated ? pageSlice.page.height : pageSlice.page.width) : 612
  const defaultH = pageSlice ? (rotated ? pageSlice.page.width : pageSlice.page.height) : 792
  const renderedWidth = pageSize.width > 0 ? pageSize.width : Math.round(defaultW * zoom)
  const renderedHeight = pageSize.height > 0 ? pageSize.height : Math.round(defaultH * zoom)

  return (
    <div className="pdf-viewport-container" ref={containerRef}>
      <div className="pdf-toolbar">
        <div className="toolbar-group">
          <button type="button" onClick={handlePagePrev} disabled={currentPage <= 1}>Prev</button>
          <select
            value={currentPage}
            onChange={(e) => handlePageSelect(Number(e.target.value))}
            className="page-select"
            aria-label="Select page"
          >
            {Array.from({ length: totalPages }, (_, i) => i + 1).map((p) => (
              <option key={p} value={p}>Page {p} / {totalPages}</option>
            ))}
          </select>
          <button type="button" onClick={handlePageNext} disabled={currentPage >= totalPages}>Next</button>
        </div>
        <div className="toolbar-separator" />
        <div className="toolbar-group">
          <button type="button" onClick={handleZoomOut} title="Zoom out (−20%)"><ZoomOut width={13} height={13} /></button>
          <button type="button" onClick={handleResetZoom} className="zoom-label" title="Reset zoom to 100%">
            {Math.round(zoom * 100)}%
          </button>
          <button type="button" onClick={handleZoomIn} title="Zoom in (+20%)"><ZoomIn width={13} height={13} /></button>
          <button type="button" onClick={handleFitWidth} title="Fit to panel width"><Maximize2 width={13} height={13} /></button>
        </div>
        <div className="toolbar-separator" />
        <div className="toolbar-group">
          <button type="button" onClick={handleRotate} title={`Rotate 90° (current ${rotation}°)`}>
            <RotateCw width={13} height={13} />
          </button>
          {rotation !== 0 && <span className="rotation-tag mono">{rotation}°</span>}
        </div>
      </div>

      <div className="pdf-viewport" ref={viewportRef}>
        {loading && (
          <div className="pdf-loading-overlay">
            <span className="spinner spinner-lg" />
            <span>Rendering document…</span>
          </div>
        )}
        {errorMessage && (
          <div className="pdf-error-container">
            <AlertTriangle width={28} height={28} color="var(--red)" />
            <div className="pdf-error-title">Document display error</div>
            <p className="pdf-error-msg">{errorMessage}</p>
            <button type="button" onClick={loadDocument} className="btn">
              <RefreshCw width={12} height={12} /> Retry
            </button>
          </div>
        )}
        {!errorMessage && !loading && (
          <div className="canvas-wrapper" ref={wrapperRef} style={{ width: renderedWidth, height: renderedHeight }}>
            <canvas ref={canvasRef} className="pdf-canvas" />
            {pageSlice && (
              <HighlightLayer
                page={currentPage}
                pageWidth={pageSlice.page.width}
                pageHeight={pageSlice.page.height}
                renderedWidth={renderedWidth}
                renderedHeight={renderedHeight}
                rotation={rotation}
                provenance={provenance}
              />
            )}
            {pageSlice && (
              <InteractionLayer
                pageSlice={pageSlice}
                renderedWidth={renderedWidth}
                renderedHeight={renderedHeight}
                rotation={rotation}
                provenance={provenance}
              />
            )}
          </div>
        )}
        {!errorMessage && loading && (
          <div className="canvas-wrapper" style={{ width: renderedWidth, height: renderedHeight, opacity: 0.25 }}>
            <canvas ref={canvasRef} className="pdf-canvas" />
          </div>
        )}
      </div>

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