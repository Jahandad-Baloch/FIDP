// apps/web/src/components/pipeline/PipelineGraphView.tsx

import React, { useEffect, useMemo, useState, useCallback } from 'react'
import { Background, Controls, MiniMap, ReactFlow, type Edge, type Node } from '@xyflow/react'
import '@xyflow/react/dist/style.css'
import { ArrowLeft, Activity } from 'lucide-react'
import { getBootstrapCached, getDocumentDetail, getDocumentRuns, getPipelineRun } from '../../lib/api'
import type { NodeEvent, PipelineDefinition, PipelineRun, RunStatusEvent } from '../../lib/contracts'
import { buildFlowGraph } from '../../lib/flowGraph'
import { usePipelineEvents } from '../../lib/usePipelineEvents'
import { tailId } from '../../lib/format'
import { useThemeStore } from '../../lib/stores/themeStore'
import { PipelineNodeComponent } from './PipelineNodeComponent'
import { RunMetricsPanel } from './RunMetricsPanel'
import './pipeline.css'

interface PipelineGraphViewProps {
  documentId: string
  currentRunId?: string
  embedded?: boolean
  onNavigate?: (to: string) => void
}

const nodeTypes = { pipelineNode: PipelineNodeComponent }

export const PipelineGraphView: React.FC<PipelineGraphViewProps> = ({
  documentId, currentRunId, embedded = false, onNavigate,
}) => {
  const [pipelineDef, setPipelineDef] = useState<PipelineDefinition | null>(null)
  const [run, setRun] = useState<PipelineRun | null>(null)
  const [activeRunId, setActiveRunId] = useState<string | null>(currentRunId || null)
  const [loading, setLoading] = useState(true)
  const [showMetrics, setShowMetrics] = useState(false)
  const theme = useThemeStore((s) => s.theme)

  useEffect(() => {
    let cancelled = false
    async function loadInitial() {
      try {
        setLoading(true)
        const boot = await getBootstrapCached()
        if (cancelled) return

        let targetRunId =
          currentRunId || new URLSearchParams(window.location.search).get('run_id')

        if (!targetRunId && documentId) {
          try {
            const detail = await getDocumentDetail(documentId)
            targetRunId = detail.current_run?.run_id || detail.record.current_run_id || null
          } catch { /* fall through to run list */ }
          if (!targetRunId) {
            try {
              const runs = await getDocumentRuns(documentId)
              if (runs.length > 0) targetRunId = runs[0]!.run_id
            } catch { /* definition-only view */ }
          }
        }
        if (cancelled) return
        setActiveRunId(targetRunId || null)

        if (targetRunId) {
          const runData = await getPipelineRun(targetRunId)
          if (cancelled) return
          setRun(runData)
          setPipelineDef(
            boot.pipelines.find((p) => p.document_type === runData.config.document_type)
            || boot.pipelines[0] || null,
          )
        } else {
          setRun(null)
          setPipelineDef(boot.pipelines[0] || null)
        }
      } catch (err) {
        console.error('Failed to load graph data:', err)
      } finally {
        if (!cancelled) setLoading(false)
      }
    }
    loadInitial()
    return () => { cancelled = true }
  }, [currentRunId, documentId])

  const handleNodeUpdate = useCallback((event: NodeEvent) => {
    setRun((prev) => {
      if (!prev) return prev
      const existing = prev.nodes ?? []
      const idx = existing.findIndex((n) => n.node_id === event.node.node_id)
      const nextNodes = [...existing]
      if (idx >= 0) nextNodes[idx] = event.node
      else nextNodes.push(event.node)
      return { ...prev, nodes: nextNodes }
    })
  }, [])

  const handleRunStatus = useCallback((event: RunStatusEvent) => {
    setRun((prev) => (prev ? { ...prev, status: event.status } : prev))
  }, [])

  const { isConnected } = usePipelineEvents({
    runId: activeRunId,
    onNodeUpdate: handleNodeUpdate,
    onRunStatus: handleRunStatus,
  })

  const { nodes, edges } = useMemo(() => {
    if (!pipelineDef) return { nodes: [], edges: [] }
    return buildFlowGraph(pipelineDef, run)
  }, [pipelineDef, run])

  if (loading) {
    return <div className="state-screen"><span className="spinner spinner-lg" /><span>Compiling pipeline DAG…</span></div>
  }

  return (
    <div className="pipeline-visualizer-container">
      <div className={`pipeline-header ${embedded ? 'embedded' : ''}`}>
        <div className="pipeline-header-title">
          <Activity width={14} height={14} className="pipeline-ico" />
          <h3>Pipeline Execution</h3>
          {!embedded && <span className="pipeline-doc mono" title={documentId}>{documentId}</span>}
        </div>
        <div className="pipeline-header-meta">
          <span className="pipeline-run-chip mono" title={activeRunId ?? undefined}>
            run_…{activeRunId ? tailId(activeRunId, 10) : 'none'}
          </span>
          <span className={`live-indicator ${isConnected ? '' : 'offline'}`}>
            <span className="live-dot" />
            {isConnected ? 'SSE live' : 'Polling sync'}
          </span>
          {!embedded && onNavigate && (
            <button type="button" className="btn btn-xs" onClick={() => onNavigate(`/documents/${documentId}`)}>
              <ArrowLeft width={12} height={12} /> Document
            </button>
          )}
          <button
            type="button"
            className={`btn btn-xs ${showMetrics ? 'is-saved' : ''}`}
            onClick={() => setShowMetrics(!showMetrics)}
          >
            {showMetrics ? 'Hide Metrics' : 'Metrics & Cost'}
          </button>
        </div>
      </div>

      <div className="graph-canvas-area">
        {!activeRunId && (
          <div className="graph-notice">No pipeline run recorded yet — showing the static pipeline definition.</div>
        )}
        <ReactFlow
          nodes={nodes as unknown as Node[]}
          edges={edges as unknown as Edge[]}
          nodeTypes={nodeTypes}
          fitView
          fitViewOptions={{ padding: 0.2, minZoom: 0.7, maxZoom: 1.1 }}
          attributionPosition="bottom-left"
        >
          <Background color={theme === 'light' ? '#c7d0dd' : '#243044'} gap={20} size={1} />
          <Controls />
          <MiniMap
            nodeColor={(node: Node) => {
              const status = (node.data as { status?: string } | undefined)?.status
              switch (status) {
                case 'succeeded': return '#41c980'
                case 'running': return '#5b8def'
                case 'waiting_human': return '#e3a83e'
                case 'failed': return '#e5534b'
                default: return '#8494ac'
              }
            }}
            maskColor={theme === 'light' ? 'rgba(238, 241, 246, 0.75)' : 'rgba(10, 14, 20, 0.72)'}
          />
        </ReactFlow>
        {showMetrics && <RunMetricsPanel run={run} onClose={() => setShowMetrics(false)} />}
      </div>
    </div>
  )
}