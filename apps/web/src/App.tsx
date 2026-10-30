// apps/web/src/App.tsx
import { useEffect, useState } from 'react'
import type { AnyResult, DocumentDetail } from './lib/contracts'
import { getDocumentDetail, getDocumentResult } from './lib/api'
import { useDraftStore } from './lib/stores/draftStore'
import { PdfViewport } from './components/viewer/PdfViewport'
import { MonacoJsonEditor } from './components/editor/MonacoJsonEditor'
import { ReviewQueueSidebar } from './components/review/ReviewQueueSidebar'
import { HitlToolbar } from './components/review/HitlToolbar'
import './App.css'

export default function App() {
  const [docDetail, setDocDetail] = useState<DocumentDetail | null>(null)
  const [result, setResult] = useState<AnyResult | null>(null)
  const [loading, setLoading] = useState(true)

  const { workingJson, initDraft, setWorkingJsonText } = useDraftStore()

  // Extract document ID from pathname or fallback to default
  const documentId = window.location.pathname.split('/documents/')[1] || 'doc_test_statement'

  const loadData = async () => {
    try {
      setLoading(true)
      const detail = await getDocumentDetail(documentId)
      const res = await getDocumentResult(documentId)
      setDocDetail(detail)
      setResult(res)
      initDraft(res)
    } catch (err) {
      console.error('Failed to load document:', err)
    } finally {
      setLoading(false)
    }
  }

  useEffect(() => {
    loadData()
  }, [documentId])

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
        {/* Left Pane: PDF Viewer with Canvas & Highlight Layers */}
        <section className="pane pane-pdf">
          <PdfViewport
            pdfUrl={pdfUrl}
            layoutArtifactId={layoutArtifact?.artifact_id || ''}
            pageCount={docDetail.record.page_count || 1}
            provenance={result.provenance}
          />
        </section>

        {/* Center Pane: Monaco JSON Editor */}
        <section className="pane pane-editor">
          <MonacoJsonEditor
            value={JSON.stringify(workingJson, null, 2)}
            result={result}
            onChange={(next) => setWorkingJsonText(next)}
          />
        </section>

        {/* Right Pane: Review Queue Sidebar */}
        <ReviewQueueSidebar />
      </div>
    </div>
  )
}