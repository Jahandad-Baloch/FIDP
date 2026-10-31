// apps/web/src/components/pipeline/PipelineNodeComponent.tsx
import React, { memo } from 'react'
import { Handle, Position } from '@xyflow/react'
import type { FlowNodeData } from '../../lib/types'
import './pipeline.css'

interface PipelineNodeComponentProps {
  id: string
  data: FlowNodeData
}

export const PipelineNodeComponent: React.FC<PipelineNodeComponentProps> = memo(({ data }) => {
  const { label, kind, status, attempt, latencyMs, error } = data

  return (
    <div className={`pipeline-node-wrapper status-${status}`}>
      {/* Target input handle for DAG directed edges */}
      <Handle type="target" position={Position.Left} />

      <div className="node-top-bar">
        <span className="node-title">{label}</span>
        <span className={`status-badge ${status}`}>
          {status}
        </span>
      </div>

      <div className="node-meta">
        <span>kind: {kind}</span>
        {latencyMs != null && (
          <span className="node-latency">{latencyMs}ms</span>
        )}
      </div>

      {attempt > 1 && (
        <div className="node-meta" style={{ marginTop: '0.2rem' }}>
          <span>Attempt #{attempt}</span>
        </div>
      )}

      {error && (
        <div className="node-error-banner">
          <span><b>Error:</b> {error}</span>
        </div>
      )}

      {/* Source output handle for forward edges and conditional back-edges */}
      <Handle type="source" position={Position.Right} />
    </div>
  )
})

PipelineNodeComponent.displayName = 'PipelineNodeComponent'