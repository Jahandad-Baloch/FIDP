// apps/web/src/components/pipeline/RunMetricsPanel.tsx
import React from 'react'
import type { PipelineRun } from '../../lib/contracts'
import './pipeline.css'

interface RunMetricsPanelProps {
  run: PipelineRun | null
  onClose?: () => void
}

export const RunMetricsPanel: React.FC<RunMetricsPanelProps> = ({ run, onClose }) => {
  if (!run) return null

  const nodes = run.nodes ?? []
  let totalTokensIn = 0
  let totalTokensOut = 0
  let totalLatency = 0

  nodes.forEach((n) => {
    if (n.metrics) {
      totalTokensIn += n.metrics.tokens_in ?? 0
      totalTokensOut += n.metrics.tokens_out ?? 0
      totalLatency += n.metrics.latency_ms ?? 0
    }
  })

  // Estimated Cost based on standard GPT-4o-mini catalog baseline ($0.15/1M in, $0.60/1M out)
  const cost = ((totalTokensIn * 0.15 + totalTokensOut * 0.60) / 1_000_000).toFixed(5)
  const maxNodeLatency = Math.max(...nodes.map((n) => n.metrics?.latency_ms ?? 0), 1)

  return (
    <aside className="run-metrics-panel">
      <div className="metrics-panel-header">
        <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', width: '100%' }}>
          <h4>Run Metrics & Cost</h4>
          {onClose && (
            <button
              type="button"
              onClick={onClose}
              style={{
                background: 'transparent',
                border: 'none',
                color: '#94a3b8',
                cursor: 'pointer',
                fontSize: '16px',
                padding: '0 4px',
                lineHeight: 1,
              }}
              title="Close Metrics Panel"
            >
              &times;
            </button>
          )}
        </div>
        <span className="file-meta">Run: {run.run_id.slice(-8)}</span>
      </div>

      <div className="metrics-grid">
        <div className="metric-card">
          <span className="metric-label">Tokens In</span>
          <span className="metric-val">{totalTokensIn.toLocaleString()}</span>
        </div>
        <div className="metric-card">
          <span className="metric-label">Tokens Out</span>
          <span className="metric-val">{totalTokensOut.toLocaleString()}</span>
        </div>
        <div className="metric-card">
          <span className="metric-label">Total Latency</span>
          <span className="metric-val">{(totalLatency / 1000).toFixed(2)}s</span>
        </div>
        <div className="metric-card">
          <span className="metric-label">Est. Cost</span>
          <span className="metric-val">${cost}</span>
        </div>
      </div>

      <h5 style={{ margin: '0.5rem 0 0.35rem', fontSize: '0.78rem', color: '#94a3b8' }}>
        Node Latencies
      </h5>
      <div className="node-timings-list">
        {nodes.map((n) => {
          const lat = n.metrics?.latency_ms ?? 0
          const pct = Math.round((lat / maxNodeLatency) * 100)
          return (
            <div key={n.node_id} className="node-timing-item">
              <span style={{ width: '85px', overflow: 'hidden', textOverflow: 'ellipsis' }}>
                {n.node_id}
              </span>
              <div className="latency-bar-container">
                <div className="latency-bar" style={{ width: `${pct}%` }} />
              </div>
              <span style={{ width: '45px', textAlign: 'right' }}>{lat}ms</span>
            </div>
          )
        })}
      </div>
    </aside>
  )
}