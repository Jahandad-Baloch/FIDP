// apps/web/src/components/workspace/DocumentWorkspace.tsx
import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import {
  FileText, Code2, ListFilter, GitBranch, History,
  RefreshCw, AlertCircle, PanelRightOpen, RotateCw,
} from 'lucide-react'
import type { AnyResult, BootstrapResponse, DocumentDetail, HitlPolicy } from '../../lib/contracts'
import {
  getBootstrapCached, getDocumentDetail, getDocumentResult, resumeRun,
} from '../../lib/api'
import { computeReviewItems } from '../../lib/review'
import { toast } from '../../lib/stores/toastStore'
import { useDraftStore } from '../../lib/stores/draftStore'
import { useSelectionStore } from '../../lib/stores/selectionStore'
import { PipelineGraphView } from '../pipeline/PipelineGraphView'
import { PdfViewport } from '../viewer/PdfViewport'
import { MonacoJsonEditor } from '../editor/MonacoJsonEditor'
import { ReviewQueueSidebar } from '../review/ReviewQueueSidebar'
import { HitlToolbar } from '../review/HitlToolbar'
import { WorkspaceHistory } from './WorkspaceHistory'
import { useAuthStore } from '../../lib/stores/authStore'
import './workspace.css'

export type WorkspaceTab = 'document' | 'graph' | 'history'
type ActivePane = 'pdf' | 'editor' | 'review'

interface DocumentWorkspaceProps {
  documentId: string
  tab: WorkspaceTab
  onNavigate: (to: string) => void
}

const MIN_PDF = 320
const MIN_EDITOR = 360
const MIN_SINGLE = 300
const GAP = 6
const REVIEW_W = 300
const REVIEW_MIN = 250

const FALLBACK_POLICY: HitlPolicy = {
  confidence_threshold: 0.85,
  review_unlinked: true,
  review_ambiguous: true,
  review_fuzzy: false,
  review_failed_checks: true,
  auto_approve_when_clean: false,
}

const pretty = (result: AnyResult): string =>
  JSON.stringify(result.extraction ?? {}, null, 2)

export const DocumentWorkspace: React.FC<DocumentWorkspaceProps> = ({
  documentId, tab, onNavigate,
}) => {
  const authUser = useAuthStore((s) => s.user)
  const isViewer = authUser?.role === 'viewer'
  const [docDetail, setDocDetail] = useState<DocumentDetail | null>(null)
  const [result, setResult] = useState<AnyResult | null>(null)
  const [resultError, setResultError] = useState<string | null>(null)
  const [loading, setLoading] = useState(true)
  const [loadFailed, setLoadFailed] = useState(false)
  const [bootstrap, setBootstrap] = useState<BootstrapResponse | null>(null)

  const [splitRatio, setSplitRatio] = useState<number>(() => {
    const stored = Number(localStorage.getItem('fidp_ws_split'))
    return stored >= 20 && stored <= 80 ? stored : 50
  })
  const [isPdfOpen, setIsPdfOpen] = useState(true)
  const [isEditorOpen, setIsEditorOpen] = useState(true)
  const [userReviewOpen, setUserReviewOpen] = useState<boolean | null>(null)
  const [activePane, setActivePane] = useState<ActivePane>('pdf')
  const [dragging, setDragging] = useState(false)
  const [mainWidth, setMainWidth] = useState(0)
  const [rerunning, setRerunning] = useState(false)

  // The editor's raw text is owned here, keyed to the exact result it belongs to.
  const [draftText, setDraftText] = useState<{ resultId: string; text: string } | null>(null)
  const loadedResultIdRef = useRef<string | null>(null)

  const mainRef = useRef<HTMLDivElement | null>(null)
  const isDraggingRef = useRef(false)

  const initDraft = useDraftStore((s) => s.initDraft)
  const setWorkingJsonText = useDraftStore((s) => s.setWorkingJsonText)
  const originalResult = useDraftStore((s) => s.originalResult)
  const dirtyPointers = useDraftStore((s) => s.dirtyPointers)
  const fieldMeta = useDraftStore((s) => s.fieldMeta)
  const nodeIds = useDraftStore((s) => s.nodeIds)
  const provenance = useDraftStore((s) => s.provenance)
  const selectPointer = useSelectionStore((s) => s.selectPointer)
  const clearSelection = useSelectionStore((s) => s.clearSelection)


  // Derive HITL policy directly from bootstrap state
  const hitlPolicy = bootstrap?.settings?.hitl ?? FALLBACK_POLICY

  // Review queue auto-opens by default ONLY when there is something to review
  const autoReviewOpen = useMemo(() => {
    if (!result) return false
    return computeReviewItems(
      {
        field_meta: result.field_meta,
        node_ids: result.node_ids,
        provenance: result.provenance ?? undefined,
        validation: result.validation,
        extraction: result.extraction,
      },
      hitlPolicy,
    ).length > 0
  }, [result, hitlPolicy])

  const isReviewOpen = userReviewOpen ?? autoReviewOpen

  const setIsReviewOpen = useCallback((action: boolean | ((prev: boolean) => boolean)) => {
    setUserReviewOpen((current) => {
      const active = current ?? autoReviewOpen
      return typeof action === 'function' ? action(active) : action
    })
  }, [autoReviewOpen])


  // Layout geometry: every pane is an inline column; nothing overlaps
  const reviewW = mainWidth >= 1180 ? REVIEW_W : REVIEW_MIN
  const reviewSpace = isReviewOpen ? reviewW + GAP : 0
  const canSplit = mainWidth === 0 || mainWidth >= MIN_PDF + MIN_EDITOR + GAP + reviewSpace
  const singleRoom = mainWidth === 0 || mainWidth - reviewSpace >= MIN_SINGLE
  const soloReview = !canSplit && !singleRoom

  // Derived active pane avoids setState cascading render
  const effectiveActivePane: ActivePane = (!soloReview && activePane === 'review') ? 'pdf' : activePane

  const showResizer = canSplit && isPdfOpen && isEditorOpen
  const showInlineReview = isReviewOpen && !soloReview
  const showSoloReview = soloReview && isReviewOpen && effectiveActivePane === 'review'

  // Derived clamped split ratio prevents out-of-bound layouts dynamically
  const clampedSplitRatio = useMemo(() => {
    if (!mainWidth || !canSplit || !isPdfOpen || !isEditorOpen) return splitRatio
    const minPct = (MIN_PDF / mainWidth) * 100
    const maxPct = Math.max(minPct, ((mainWidth - reviewSpace - GAP - MIN_EDITOR) / mainWidth) * 100)
    return Math.min(Math.max(splitRatio, minPct), maxPct)
  }, [mainWidth, canSplit, isPdfOpen, isEditorOpen, reviewSpace, splitRatio])

  // Editor text: user's in-progress draft for this result, else the extraction itself
  const editorText = useMemo(() => {
    if (!result) return ''
    if (draftText && draftText.resultId === result.result_id) return draftText.text
    return pretty(result)
  }, [result, draftText])

  const dirty = useMemo(() => {
    if (dirtyPointers.length > 0) return true
    if (!originalResult) return false
    return (
      JSON.stringify(fieldMeta) !== JSON.stringify(originalResult.field_meta ?? {}) ||
      JSON.stringify(provenance?.links ?? {}) !== JSON.stringify(originalResult.provenance?.links ?? {})
    )
  }, [dirtyPointers, fieldMeta, provenance, originalResult])

  const jsonValid = useMemo(() => {
    if (!editorText) return true
    try { JSON.parse(editorText); return true } catch { return false }
  }, [editorText])

  // livePending depends directly on hitlPolicy (no refs or unnecessary dependencies)
  const livePending = useMemo(() => {
    if (!result) return docDetail?.record.review_summary?.pending ?? 0
    return computeReviewItems(
      {
        field_meta: fieldMeta,
        node_ids: nodeIds,
        provenance: provenance ?? undefined,
        validation: originalResult?.validation,
        extraction: originalResult?.extraction,
      },
      hitlPolicy,
    ).length
  }, [result, fieldMeta, nodeIds, provenance, originalResult, docDetail, hitlPolicy])


  useEffect(() => { clearSelection() }, [clearSelection])

  useEffect(() => {
    getBootstrapCached().then(setBootstrap).catch(() => { /* labels/policy fall back to defaults */ })
  }, [])

  const loadData = useCallback(async () => {
    try {
      const detail = await getDocumentDetail(documentId)
      setDocDetail(detail)
      setLoadFailed(false)
      try {
        const res = await getDocumentResult(documentId)
        setResultError(null)
        // Keep the same reference when nothing changed to avoid re-render churn
        setResult((prev) => (prev?.result_id === res.result_id ? prev : res))
        // Only (re)initialize draft when a new result version arrives
        if (loadedResultIdRef.current !== res.result_id) {
          const isFirstLoad = loadedResultIdRef.current === null
          loadedResultIdRef.current = res.result_id
          initDraft(res)
          if (isFirstLoad) {
            const targetPointer = new URLSearchParams(window.location.search).get('pointer')
            if (targetPointer && res.provenance?.links?.[targetPointer]) {
              const link = res.provenance.links[targetPointer]
              const wordIds = link.spans?.flatMap((s) => s.word_ids) ?? []
              selectPointer(targetPointer, link.node_id ?? null, wordIds, 'review')
            }
          }
        }
      } catch (err) {
        setResultError((err as Error).message || 'Extraction result pending')
        if (loadedResultIdRef.current === null) setResult(null)
      }
    } catch (err) {
      console.error('Failed to load document detail:', err)
      setLoadFailed(true)
    } finally {
      setLoading(false)
    }
  }, [documentId, initDraft, selectPointer])

  // Initial load: scheduled as a microtask to avoid synchronous setState in effect
  useEffect(() => {
    let ignore = false
    void Promise.resolve().then(() => {
      if (!ignore) void loadData()
    })
    return () => {
      ignore = true
    }
  }, [loadData])

  // Live updates: result / status / artifact events for this document
  useEffect(() => {
    const sse = new EventSource('/api/v1/runs/events', { withCredentials: true })
    sse.onmessage = (e) => {
      try {
        const event = JSON.parse(e.data)?.event
        if (
          event &&
          event.document_id === documentId &&
          (event.type === 'result_updated' || event.type === 'document_status' || event.type === 'artifact_ready')
        ) loadData()
      } catch { /* heartbeats */ }
    }
    return () => sse.close()
  }, [documentId, loadData])

  // Polling fallback while actively processing
  useEffect(() => {
    const status = docDetail?.record?.status
    const activelyProcessing = status === 'queued' || status === 'processing' || status === 'uploaded'
    const awaitingFirstResult = !result && !!status && status !== 'failed' && status !== 'cancelled'
    if (activelyProcessing || awaitingFirstResult) {
      const timer = setInterval(loadData, 1500)
      return () => clearInterval(timer)
    }
  }, [result, docDetail?.record?.status, loadData])

  // Measure the actual pane container
  useEffect(() => {
    if (tab !== 'document') return
    const el = mainRef.current
    if (!el) return
    setMainWidth(el.clientWidth)
    const ro = new ResizeObserver((entries) => {
      for (const entry of entries) setMainWidth(entry.contentRect.width)
    })
    ro.observe(el)
    return () => ro.disconnect()
  }, [tab])

  const handleMouseDownDivider = (e: React.MouseEvent) => {
    e.preventDefault()
    isDraggingRef.current = true
    setDragging(true)
    const onMove = (ev: MouseEvent) => {
      if (!isDraggingRef.current || !mainRef.current) return
      const rect = mainRef.current.getBoundingClientRect()
      const reviewNow = isReviewOpen ? reviewW + GAP : 0
      const maxX = rect.width - reviewNow - GAP - MIN_EDITOR
      const x = Math.min(Math.max(ev.clientX - rect.left, MIN_PDF), Math.max(MIN_PDF, maxX))
      setSplitRatio((x / rect.width) * 100)
    }
    const onUp = () => {
      isDraggingRef.current = false
      setDragging(false)
      setSplitRatio((r) => { localStorage.setItem('fidp_ws_split', String(Math.round(r))); return r })
      window.removeEventListener('mousemove', onMove)
      window.removeEventListener('mouseup', onUp)
    }
    window.addEventListener('mousemove', onMove)
    window.addEventListener('mouseup', onUp)
  }

  const focusEditor = useCallback((pointer: string) => {
    if (canSplit) setIsEditorOpen(true)
    else setActivePane('editor')
    const link = provenance?.links?.[pointer]
    selectPointer(pointer, nodeIds[pointer] ?? null, link?.spans?.flatMap((s) => s.word_ids) ?? [], 'review')
  }, [canSplit, provenance, nodeIds, selectPointer])

  const handleRetry = async () => {
    const runId = docDetail?.current_run?.run_id
    if (!runId || rerunning || isViewer) return
    setRerunning(true)
    try {
      await resumeRun(runId, {
        action: 'rerun',
        user_id: authUser?.user_id ?? 'usr_admin_default',
      })
      toast.info('Extraction restarted', 'A new pipeline run has been queued.')
      loadData()
    } catch (err) {
      toast.error('Retry failed', (err as Error).message)
    } finally {
      setRerunning(false)
    }
  }

  if (loading && !docDetail) {
    return (
      <div className="state-screen">
        <div className="spinner spinner-lg" />
        <span>Loading document workspace…</span>
      </div>
    )
  }
  if (loadFailed || !docDetail) {
    return (
      <div className="state-screen">
        <AlertCircle width={28} height={28} color="var(--red)" />
        <h3>Document not found</h3>
        <span className="mono">{documentId}</span>
        <button type="button" className="btn" onClick={() => onNavigate('/queue')}>Back to Document Queue</button>
      </div>
    )
  }

  const record = docDetail.record
  const artifacts = docDetail.artifacts ?? []
  const layoutArtifact = artifacts.find((a) => a.kind === 'layout_index')
  const pdfArtifact = artifacts.find((a) => a.kind === 'source_pdf')
  const pdfUrl = pdfArtifact ? `/api/v1/artifacts/${pdfArtifact.artifact_id}/file` : ''

  const togglePane = (pane: ActivePane) => {
    if (pane === 'review') {
      if (soloReview) { setIsReviewOpen(true); setActivePane('review'); return }
      setIsReviewOpen((v) => !v)
      return
    }
    if (canSplit) {
      if (pane === 'pdf') setIsPdfOpen((v) => !v)
      else setIsEditorOpen((v) => !v)
    } else {
      setActivePane(pane)
    }
  }

  const pdfOn = canSplit ? isPdfOpen : effectiveActivePane === 'pdf'
  const editorOn = canSplit ? isEditorOpen : effectiveActivePane === 'editor'
  const reviewOn = soloReview ? isReviewOpen && effectiveActivePane === 'review' : isReviewOpen

  const renderPdfPane = (style: React.CSSProperties, hideable: boolean) => (
    <section className="pane pane-pdf" style={style}>
      <div className="pane-head">
        <span className="pane-title"><FileText width={12} height={12} /> Source Document</span>
        {hideable && (
          <button type="button" className="pane-hide" onClick={() => setIsPdfOpen(false)}>Hide</button>
        )}
      </div>
      <PdfViewport
        pdfUrl={pdfUrl}
        layoutArtifactId={layoutArtifact?.artifact_id || ''}
        pageCount={record.page_count || 1}
        provenance={provenance || result?.provenance}
      />
    </section>
  )

  const renderEditorPane = (style: React.CSSProperties, hideable: boolean) => (
    <section className="pane pane-editor" style={style}>
      <div className="pane-head">
        <span className="pane-title">
          <Code2 width={12} height={12} />
          Extraction JSON {result ? <span className="ver-chip">v{result.version}</span> : <span className="dim">(processing…)</span>}
          {!jsonValid && <span className="chip chip-red">Invalid JSON</span>}
        </span>
        {hideable && (
          <button type="button" className="pane-hide" onClick={() => setIsEditorOpen(false)}>Hide</button>
        )}
      </div>
      {result ? (
        <MonacoJsonEditor
          readOnly={isViewer}
          value={editorText}
          result={result}
          onChange={(next) => {
            setDraftText({ resultId: result.result_id, text: next })
            setWorkingJsonText(next)
          }}
        />
      ) : (
        <div className="pane-placeholder mono">
          {'{ /* extraction in progress — results appear automatically */ }'}
        </div>
      )}
    </section>
  )

  const renderReview = (solo: boolean) => (
    <div className={`review-slot ${solo ? 'solo' : ''}`} style={solo ? undefined : { flex: `0 0 ${reviewW}px` }}>
      <ReviewQueueSidebar
        policy={bootstrap?.settings?.hitl}
        descriptors={bootstrap?.document_types ?? []}
        onFocusEditor={focusEditor}
        onCollapse={() => {
          if (solo) setActivePane('pdf')
          else setIsReviewOpen(false)
        }}
      />
    </div>
  )

  return (
    <div className={`ws ${dragging ? 'dragging' : ''}`}>
      <HitlToolbar
        record={record}
        currentRunId={docDetail.current_run?.run_id}
        onRefresh={loadData}
        dirty={dirty}
        jsonValid={jsonValid}
      />

      <div className="ws-navbar">
        <div className="ws-tabs" role="tablist" aria-label="Document views">
          <button
            type="button" role="tab" aria-selected={tab === 'document'}
            className={`ws-tab ${tab === 'document' ? 'on' : ''}`}
            onClick={() => onNavigate(`/documents/${documentId}`)}
          >
            <FileText width={13} height={13} /> Document
          </button>
          <button
            type="button" role="tab" aria-selected={tab === 'graph'}
            className={`ws-tab ${tab === 'graph' ? 'on' : ''}`}
            onClick={() => onNavigate(`/documents/${documentId}/graph`)}
          >
            <GitBranch width={13} height={13} /> Pipeline
          </button>
          <button
            type="button" role="tab" aria-selected={tab === 'history'}
            className={`ws-tab ${tab === 'history' ? 'on' : ''}`}
            onClick={() => onNavigate(`/documents/${documentId}/history`)}
          >
            <History width={13} height={13} /> History
          </button>
        </div>

        {tab === 'document' && (
          <div className="ws-viewtools">
            <span className="ws-viewtools-label">Panels</span>
            <button
              type="button"
              className={`view-pill ${pdfOn ? 'on' : ''}`}
              onClick={() => togglePane('pdf')}
              title="Toggle PDF viewport"
            >
              <FileText width={12} height={12} /> PDF
            </button>
            <button
              type="button"
              className={`view-pill ${editorOn ? 'on' : ''}`}
              onClick={() => togglePane('editor')}
              title="Toggle JSON editor"
            >
              <Code2 width={12} height={12} /> JSON
            </button>
            <button
              type="button"
              className={`view-pill ${reviewOn ? 'on' : ''}`}
              onClick={() => togglePane('review')}
              title="Toggle review queue"
            >
              <ListFilter width={12} height={12} /> Review
              {livePending > 0 && <span className="pill-count">{livePending}</span>}
            </button>
            <span className="divider-v" />
            <button type="button" className="icon-btn" onClick={loadData} title="Refresh document data">
              <RefreshCw width={13} height={13} />
            </button>
          </div>
        )}
      </div>

      {record.status === 'failed' && record.error && (
        <div className="ws-errorbar">
          <AlertCircle width={14} height={14} />
          <span><b>Pipeline error [{record.error.code}]:</b> {record.error.message}</span>
          <button
            type="button"
            className="btn btn-xs btn-danger"
            onClick={handleRetry}
            disabled={rerunning || isViewer}
            title={isViewer ? 'Viewer role cannot retry extractions' : undefined}
          >
            {rerunning ? <span className="spinner" /> : <RotateCw width={12} height={12} />} Retry extraction
          </button>
        </div>
      )}

      {tab === 'document' && !result && record.status !== 'failed' && (
        <div className="ws-statusbar">
          <span className="pulse-dot" />
          <span>
            Status <code className="mono">{record.status}</code> — structured extraction will populate automatically.
            {resultError ? ` (${resultError})` : ''}
          </span>
          <button type="button" className="btn btn-xs btn-ghost" onClick={loadData}>Check now</button>
        </div>
      )}

      {tab === 'document' ? (
        <div className={`ws-main ${canSplit ? '' : 'single'}`} ref={mainRef}>
          {canSplit ? (
            <>
              {isPdfOpen && renderPdfPane(
                isEditorOpen
                  ? { flex: `0 0 ${clampedSplitRatio}%`, minWidth: MIN_PDF }
                  : { flex: '1 1 0%', minWidth: 0 },
                true,
              )}
              {!isPdfOpen && (
                <button type="button" className="pane-rail" onClick={() => setIsPdfOpen(true)} title="Show PDF viewport">
                  <FileText width={14} height={14} />
                  <span>Show PDF</span>
                </button>
              )}

              {showResizer && (
                <div
                  className="pane-resizer"
                  onMouseDown={handleMouseDownDivider}
                  role="separator"
                  aria-orientation="vertical"
                  title="Drag to resize PDF / JSON panels"
                />
              )}

              {isEditorOpen && renderEditorPane({ flex: '1 1 0%' }, true)}
              {!isEditorOpen && (
                <button type="button" className="pane-rail" onClick={() => setIsEditorOpen(true)} title="Show JSON editor">
                  <Code2 width={14} height={14} />
                  <span>Show JSON</span>
                </button>
              )}

              {!isPdfOpen && !isEditorOpen && (
                <div className="ws-empty">
                  <p>All panels are hidden.</p>
                  <div style={{ display: 'flex', gap: 8 }}>
                    <button type="button" className="btn" onClick={() => setIsPdfOpen(true)}>Show PDF</button>
                    <button type="button" className="btn" onClick={() => setIsEditorOpen(true)}>Show JSON</button>
                  </div>
                </div>
              )}

              {showInlineReview && renderReview(false)}
              {!isReviewOpen && (
                <button type="button" className="pane-rail review-rail" onClick={() => togglePane('review')} title="Expand review queue">
                  <PanelRightOpen width={14} height={14} />
                  <span>Review{livePending > 0 ? ` (${livePending})` : ''}</span>
                </button>
              )}
            </>
          ) : (
            <>
              {effectiveActivePane === 'pdf' && renderPdfPane({ flex: '1 1 0%', minWidth: 0 }, false)}
              {effectiveActivePane === 'editor' && renderEditorPane({ flex: '1 1 0%', minWidth: 0 }, false)}
              {showSoloReview && renderReview(true)}
              {showInlineReview && effectiveActivePane !== 'review' && renderReview(false)}
            </>
          )}
        </div>
      ) : tab === 'graph' ? (
        <div className="ws-fill">
          <PipelineGraphView
            documentId={documentId}
            currentRunId={docDetail.current_run?.run_id}
            embedded
            onNavigate={onNavigate}
          />
        </div>
      ) : (
        <div className="ws-fill">
          <WorkspaceHistory documentId={documentId} detail={docDetail} onNavigate={onNavigate} />
        </div>
      )}
    </div>
  )
}