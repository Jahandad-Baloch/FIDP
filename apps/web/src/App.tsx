// apps/web/src/App.tsx
import { useEffect, useState, useCallback } from 'react'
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

  // Extract active document ID if on a document route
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

      // Deep Link Pointer Resolution (?pointer=/transactions/0/withdrawal)
      const urlParams = new URLSearchParams(window.location.search)
      const targetPointer = urlParams.get('pointer')
      if (targetPointer && res.provenance?.links?.[targetPointer]) {
        const link = res.provenance.links[targetPointer]
        const wordIds = link.spans?.flatMap((s) => s.word_ids) ?? []
        // Pass 'review' origin so Monaco editor recognizes external navigation and reveals the line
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
        <section className="pane pane-pdf">
          <PdfViewport
            pdfUrl={pdfUrl}
            layoutArtifactId={layoutArtifact?.artifact_id || ''}
            pageCount={docDetail.record.page_count || 1}
            provenance={result.provenance}
          />
        </section>

        <section className="pane pane-editor">
          <MonacoJsonEditor
            value={JSON.stringify(workingJson, null, 2)}
            result={result}
            onChange={(next) => setWorkingJsonText(next)}
          />
        </section>

        <ReviewQueueSidebar />
      </div>
    </div>
  )
}