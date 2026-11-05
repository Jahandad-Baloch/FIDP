// apps/web/src/App.tsx
import React, { useEffect, useState, useCallback, useRef } from 'react'
import {
  PanelRightClose,
  PanelRightOpen,
  Code2,
} from 'lucide-react'
import type { AnyResult, DocumentDetail } from './lib/contracts'
import { getDocumentDetail, getDocumentResult } from './lib/api'
import { useDraftStore } from './lib/stores/draftStore'
import { useSelectionStore } from './lib/stores/selectionStore'
import { AppShell } from './components/layout/AppShell'
import { DocumentQueueTable } from './components/queue/DocumentQueueTable'
import { SettingsPage } from './components/settings/SettingsPage'
import { PipelineGraphView } from './components/pipeline/PipelineGraphView'
import { PdfViewport } from './components/viewer/PdfViewport'
import { MonacoJsonEditor } from './components/editor/MonacoJsonEditor'
import { ReviewQueueSidebar } from './components/review/ReviewQueueSidebar'
import { HitlToolbar } from './components/review/HitlToolbar'
import './App.css'

export default function App() {
  const [currentPath, setCurrentPath] = useState(window.location.pathname)

  const navigate = useCallback((to: string) => {
    if (window.location.pathname !== to) {
      window.history.pushState({}, '', to)
      setCurrentPath(to)
    }
  }, [])

  useEffect(() => {
    const handlePopState = () => setCurrentPath(window.location.pathname)
    window.addEventListener('popstate', handlePopState)
    return () => window.removeEventListener('popstate', handlePopState)
  }, [])

  const docMatch = currentPath.match(/\/documents\/([^/?#]+)/)
  const activeDocumentId = docMatch ? docMatch[1] : null

  return (
    <AppShell
      currentPath={currentPath}
      activeDocumentId={activeDocumentId}
      onNavigate={navigate}
    >
      {renderRoute(currentPath, navigate)}
    </AppShell>
  )
}

function renderRoute(pathname: string, navigate: (to: string) => void) {
  if (pathname === '/queue' || pathname === '/') {
    return <DocumentQueueTable onSelectDocument={(id) => navigate(`/documents/${id}`)} />
  }

  if (pathname === '/settings') {
    return <SettingsPage />
  }

  if (pathname.includes('/graph')) {
    const docId = pathname.split('/documents/')[1]?.split('/')[0] || 'doc_test_statement'
    return <PipelineGraphView documentId={docId} />
  }

  return <DocumentWorkspace pathname={pathname} />
}

function DocumentWorkspace({ pathname }: { pathname: string }) {
  const [docDetail, setDocDetail] = useState<DocumentDetail | null>(null)
  const [result, setResult] = useState<AnyResult | null>(null)
  const [loading, setLoading] = useState(true)

  // Resizable split & collapse layout state
  const [splitRatio, setSplitRatio] = useState<number>(55) // 55% PDF, 45% Editor
  const [isEditorOpen, setIsEditorOpen] = useState<boolean>(true)
  const [isReviewOpen, setIsReviewOpen] = useState<boolean>(true)
  const isDraggingRef = useRef<boolean>(false)

  const { workingJson, initDraft, setWorkingJsonText } = useDraftStore()
  const selectPointer = useSelectionStore((s) => s.selectPointer)
  const documentId = pathname.split('/documents/')[1]?.split('/')[0] || 'doc_test_statement'

  const loadData = useCallback(async () => {
    try {
      setLoading(true)
      const detail = await getDocumentDetail(documentId)
      const res = await getDocumentResult(documentId)
      setDocDetail(detail)
      setResult(res)
      initDraft(res)

      // Query parameter deep link (?pointer=/transactions/0/withdrawal)
      const urlParams = new URLSearchParams(window.location.search)
      const targetPointer = urlParams.get('pointer')
      if (targetPointer && res.provenance?.links?.[targetPointer]) {
        const link = res.provenance.links[targetPointer]
        const wordIds = link.spans?.flatMap((s) => s.word_ids) ?? []
        selectPointer(targetPointer, link.node_id ?? null, wordIds, 'review')
      }
    } catch (err) {
      console.error('Failed to load document:', err)
    } finally {
      setLoading(false)
    }
  }, [documentId, initDraft, selectPointer])

  useEffect(() => {
    loadData()
  }, [loadData])

  // Drag divider mouse handlers
  const handleMouseDownDivider = (e: React.MouseEvent) => {
    e.preventDefault()
    isDraggingRef.current = true

    const handleMouseMove = (moveEvent: MouseEvent) => {
      if (!isDraggingRef.current) return
      const containerWidth = window.innerWidth - (isReviewOpen ? 320 : 0)
      if (containerWidth > 400) {
        const newPct = (moveEvent.clientX / containerWidth) * 100
        setSplitRatio(Math.min(80, Math.max(25, newPct)))
      }
    }

    const handleMouseUp = () => {
      isDraggingRef.current = false
      window.removeEventListener('mousemove', handleMouseMove)
      window.removeEventListener('mouseup', handleMouseUp)
    }

    window.addEventListener('mousemove', handleMouseMove)
    window.addEventListener('mouseup', handleMouseUp)
  }

  if (loading) {
    return <div className="loading-screen">Loading Document Workspace...</div>
  }

  if (!docDetail || !result) {
    return <div className="error-screen">Document or Result not found.</div>
  }

  const artifacts = docDetail.artifacts ?? []
  const layoutArtifact = artifacts.find((a) => a.kind === 'layout_index')
  const pdfArtifact = artifacts.find((a) => a.kind === 'source_pdf')
  const pdfUrl = pdfArtifact ? `/api/v1/artifacts/${pdfArtifact.artifact_id}/file` : ''

  return (
    <div className="workspace-container">
      <HitlToolbar
        record={docDetail.record}
        currentRunId={docDetail.current_run?.run_id}
        onRefresh={loadData}
      />

      <div className="workspace-main">
        {/* PDF Viewport Section */}
        <section
          className="pane pane-pdf"
          style={{ width: isEditorOpen ? `${splitRatio}%` : '100%', flex: 'none' }}
        >
          <PdfViewport
            pdfUrl={pdfUrl}
            layoutArtifactId={layoutArtifact?.artifact_id || ''}
            pageCount={docDetail.record.page_count || 1}
            provenance={result.provenance}
          />
        </section>

        {/* Resizable Divider Handle */}
        {isEditorOpen && (
          <div
            className="pane-resizer"
            onMouseDown={handleMouseDownDivider}
            title="Drag to resize PDF / Editor panels"
          />
        )}

        {/* Monaco JSON Editor Section */}
        {isEditorOpen && (
          <section className="pane pane-editor" style={{ flex: 1 }}>
            <div className="pane-control-bar">
              <span className="flex items-center gap-1.5 text-xs text-slate-300">
                <Code2 className="w-3.5 h-3.5 text-indigo-400" />
                Structured JSON Draft (v{result.version})
              </span>
              <button
                type="button"
                onClick={() => setIsEditorOpen(false)}
                className="collapse-btn"
                title="Collapse JSON Editor"
              >
                Hide Editor
              </button>
            </div>
            <MonacoJsonEditor
              value={JSON.stringify(workingJson, null, 2)}
              result={result}
              onChange={(next) => setWorkingJsonText(next)}
            />
          </section>
        )}

        {/* Collapsed Editor Opener Tab */}
        {!isEditorOpen && (
          <button
            type="button"
            onClick={() => setIsEditorOpen(true)}
            className="collapsed-tab-btn"
            title="Expand JSON Editor"
          >
            <Code2 className="w-4 h-4 mb-1" />
            <span>Show Editor</span>
          </button>
        )}

        {/* Review Queue Sidebar with Collapse Toggle */}
        {isReviewOpen ? (
          <div className="sidebar-wrapper relative flex">
            <button
              type="button"
              onClick={() => setIsReviewOpen(false)}
              className="sidebar-collapse-toggle"
              title="Collapse Review Sidebar"
            >
              <PanelRightClose className="w-4 h-4" />
            </button>
            <ReviewQueueSidebar />
          </div>
        ) : (
          <button
            type="button"
            onClick={() => setIsReviewOpen(true)}
            className="sidebar-expand-toggle"
            title="Expand Review Sidebar"
          >
            <PanelRightOpen className="w-4 h-4 mb-1 text-amber-400" />
            <span className="rotate-text">Review Queue</span>
          </button>
        )}
      </div>
    </div>
  )
}