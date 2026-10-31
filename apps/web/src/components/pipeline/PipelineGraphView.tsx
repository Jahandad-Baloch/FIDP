// apps/web/src/components/pipeline/PipelineGraphView.tsx
import React, { useEffect, useMemo, useState, useCallback } from 'react'
import {
  Background,
  Controls,
  MiniMap,
  ReactFlow,
  type Edge,
  type Node,
} from '@xyflow/react'
import '@xyflow/react/dist/style.css'
import { getBootstrap } from '../../lib/api'
import type { NodeEvent, PipelineDefinition, PipelineRun } from '../../lib/contracts'
import { buildFlowGraph } from '../../lib/flowGraph'
import { usePipelineEvents } from '../../lib/usePipelineEvents'
import { PipelineNodeComponent } from './PipelineNodeComponent'
import { RunMetricsPanel } from './RunMetricsPanel'
import './pipeline.css'

interface PipelineGraphViewProps {
  documentId: string
  currentRunId?: string
}

const nodeTypes = {
  pipelineNode: PipelineNodeComponent,
}

export const PipelineGraphView: React.FC<PipelineGraphViewProps> = ({
  documentId,
  currentRunId,
}) => {
  const [pipelineDef, setPipelineDef] = useState<PipelineDefinition | null>(null)
  const [run, setRun] = useState<PipelineRun | null>(null)
  const [loading, setLoading] = useState<boolean>(true)

  // 1. Initial hydration: Load pipeline definition from bootstrap & run details
  useEffect(() => {
    let cancelled = false
    async function loadInitial() {
      try {
        setLoading(true)
        const boot = await getBootstrap()
        if (cancelled) return

        const def =
          boot.pipelines.find((p) => p.document_type === 'bank_statement') ||
          boot.pipelines[0] ||
          null
        setPipelineDef(def)

        // Resolve active run ID from prop, search params, or documentId
        const activeRunId =
          currentRunId ||
          new URLSearchParams(window.location.search).get('run_id') ||
          documentId

        const res = await fetch(`/api/v1/runs/${activeRunId}`)
        if (res.ok && !cancelled) {
          const runData: PipelineRun = await res.json()
          setRun(runData)
        }
      } catch (err) {
        console.error('Failed to load graph data:', err)
      } finally {
        if (!cancelled) setLoading(false)
      }
    }

    loadInitial()
    return () => {
      cancelled = true
    }
  }, [currentRunId, documentId])

  // 2. Real-time SSE Node Update Handshake
  const handleNodeUpdate = useCallback((event: NodeEvent) => {
    setRun((prev) => {
      if (!prev) return prev
      const existingNodes = prev.nodes ?? []
      const idx = existingNodes.findIndex((n) => n.node_id === event.node.node_id)
      let nextNodes = [...existingNodes]
      if (idx >= 0) {
        nextNodes[idx] = event.node
      } else {
        nextNodes.push(event.node)
      }
      return { ...prev, nodes: nextNodes }
    })
  }, [])

  const { isConnected } = usePipelineEvents({
    runId: currentRunId ?? null,
    onNodeUpdate: handleNodeUpdate,
  })

  // 3. Compile Pure Graph Representation using buildFlowGraph
  const { nodes, edges } = useMemo(() => {
    if (!pipelineDef) return { nodes: [], edges: [] }
    return buildFlowGraph(pipelineDef, run)
  }, [pipelineDef, run])

  if (loading) {
    return <div className="loading-screen">Compiling Pipeline DAG...</div>
  }

  return (
    <div className="pipeline-visualizer-container">
      {/* Top Header */}
      <div className="pipeline-header">
        <div className="pipeline-header-title">
          <h3>Pipeline Visualizer &mdash; {documentId}</h3>
        </div>
        <div className="pipeline-header-meta">
          <span>Run: <code>{currentRunId || 'None'}</code></span>
          <span className="live-indicator">
            <span className="live-dot" />
            {isConnected ? 'SSE Connected' : 'Polling Sync'}
          </span>
          <button
            type="button"
            className="btn-secondary"
            onClick={() => window.history.back()}
          >
            &larr; Back to Workspace
          </button>
        </div>
      </div>

      {/* Main Graph Area */}
      <div className="graph-canvas-area">
        <ReactFlow
          nodes={nodes as unknown as Node[]}
          edges={edges as unknown as Edge[]}
          nodeTypes={nodeTypes}
          fitView
          attributionPosition="bottom-left"
        >
          <Background color="#334155" gap={20} size={1} />
          <Controls />
          <MiniMap
            nodeColor={(node: any) => {
              switch (node.data?.status) {
                case 'succeeded': return '#059669'
                case 'running': return '#2563eb'
                case 'waiting_human': return '#d97706'
                case 'failed': return '#dc2626'
                default: return '#475569'
              }
            }}
            maskColor="rgba(15, 23, 42, 0.7)"
          />
        </ReactFlow>

        {/* Floating Execution Metrics Panel */}
        <RunMetricsPanel run={run} />
      </div>
    </div>
  )
}