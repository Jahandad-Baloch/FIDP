// apps/web/src/components/dashboard/DashboardPage.tsx
import React, { useCallback, useEffect, useMemo, useState } from 'react'
import {
  Activity,
  AlertTriangle,
  ArrowRight,
  BarChart3,
  Clock,
  FileSearch,
  GitBranch,
  History,
  RotateCw,
  ShieldAlert,
} from 'lucide-react'
import { executeBulkAction, getDashboardSummary } from '../../lib/api'
import type { DashboardSummary } from '../../lib/contracts'
import { fmtCost, fmtMs, fmtNum, fmtWhen, tailId } from '../../lib/format'
import { useAuthStore } from '../../lib/stores/authStore'
import { toast } from '../../lib/stores/toastStore'
import './dashboard.css'

interface DashboardPageProps {
  onNavigate: (to: string) => void
}

export const DashboardPage: React.FC<DashboardPageProps> = ({ onNavigate }) => {
  const [summary, setSummary] = useState<DashboardSummary | null>(null)
  const [loading, setLoading] = useState(true)
  const [retryingId, setRetryingId] = useState<string | null>(null)
  const user = useAuthStore((s) => s.user)
  const isViewer = user?.role === 'viewer'

  const fetchSummary = useCallback(async () => {
    try {
      const data = await getDashboardSummary()
      setSummary(data)
    } catch (err) {
      toast.error('Failed to load dashboard', (err as Error).message)
    } finally {
      setLoading(false)
    }
  }, [])

  useEffect(() => {
    let ignore = false
    getDashboardSummary()
      .then((data) => {
        if (!ignore) setSummary(data)
      })
      .catch((err) => {
        if (!ignore) toast.error('Failed to load dashboard', (err as Error).message)
      })
      .finally(() => {
        if (!ignore) setLoading(false)
      })
    return () => {
      ignore = true
    }
  }, [])

  // useEffect(() => {
  //   fetchSummary()
  // }, [fetchSummary])

  useEffect(() => {
    const sse = new EventSource('/api/v1/runs/events', { withCredentials: true })
    sse.onmessage = (e) => {
      try {
        const ev = JSON.parse(e.data)?.event
        if (ev?.type === 'document_status' || ev?.type === 'result_updated') {
          fetchSummary()
        }
      } catch {
        /* heartbeat */
      }
    }
    return () => sse.close()
  }, [fetchSummary])

  const dailyUsage = useMemo(() => {
    const byDay = new Map<string, { day: string; cost: number; tokens: number }>()
    for (const rec of summary?.usage_7d?.by_day_model ?? []) {
      const cur = byDay.get(rec.day) ?? { day: rec.day, cost: 0, tokens: 0 }
      cur.cost += rec.cost_usd ?? 0
      cur.tokens += (rec.tokens_in ?? 0) + (rec.tokens_out ?? 0)
      byDay.set(rec.day, cur)
    }
    return Array.from(byDay.values()).sort((a, b) => a.day.localeCompare(b.day))
  }, [summary?.usage_7d?.by_day_model])

  const handleRetry = async (docId: string) => {
    if (isViewer || retryingId) return
    setRetryingId(docId)
    try {
      await executeBulkAction({ action: 'retry', document_ids: [docId] })
      toast.info('Retry queued', docId)
      fetchSummary()
    } catch (err) {
      toast.error('Retry failed', (err as Error).message)
    } finally {
      setRetryingId(null)
    }
  }

  if (loading && !summary) {
    return (
      <div className="state-screen">
        <span className="spinner spinner-lg" />
        <span>Loading operations telemetry…</span>
      </div>
    )
  }

  if (!summary) {
    return (
      <div className="state-screen">
        <h3>Dashboard unavailable</h3>
        <button type="button" className="btn" onClick={fetchSummary}>
          Retry
        </button>
      </div>
    )
  }

  const nextReviewDoc = (summary.attention_documents ?? []).find(
    (d) => d.status === 'needs_review',
  )
  const maxStageP95 = Math.max(...(summary.stage_latencies ?? []).map((s) => s.p95_ms), 1)
  const maxDailyCost = Math.max(...dailyUsage.map((d) => d.cost), 0.0001)
  const maxDailyTokens = Math.max(...dailyUsage.map((d) => d.tokens), 1)
  const workerAge = summary.worker_heartbeat_age_s
  const workerHealthy = workerAge != null && workerAge < 30

  return (
    <div className="page-scroll">
      <div className="dash-wrap">
        <div className="dash-head">
          <div>
            <h1>Operations &amp; Analytics Dashboard</h1>
            <p>Live document throughput, straight-through rate, LLM cost, and HITL triage.</p>
          </div>
          <div className="dash-head-actions">
            {nextReviewDoc && (
              <button
                type="button"
                className="btn-primary"
                onClick={() => onNavigate(`/documents/${nextReviewDoc.document_id}`)}
              >
                Review Next Document <ArrowRight width={13} height={13} />
              </button>
            )}
            <button type="button" className="btn" onClick={() => onNavigate('/queue')}>
              Open Queue
            </button>
          </div>
        </div>

        {/* Zone 1: KPI Strip */}
        <section className="kpi-strip" aria-label="Key performance indicators">
          <div className="kpi-card">
            <span className="kpi-label">Total Processed</span>
            <span className="kpi-val mono">{fmtNum(summary.total_documents)}</span>
            <div className="kpi-sub">
              <span>{fmtNum(summary.processed_24h)} in last 24h</span>
            </div>
          </div>

          <div className="kpi-card">
            <span className="kpi-label">STP Rate</span>
            <span className="kpi-val mono" style={{ color: 'var(--green)' }}>
              {(summary.stp_rate * 100).toFixed(1)}%
            </span>
            <div className="kpi-sub">
              <span>Approved with zero edits</span>
            </div>
          </div>

          <div className="kpi-card">
            <span className="kpi-label">Pending Review</span>
            <span className="kpi-val mono" style={{ color: 'var(--brass-hi)' }}>
              {fmtNum(summary.pending_review_count)}
            </span>
            <div className="kpi-sub">
              <span>{nextReviewDoc ? 'Ready for triage' : 'Backlog clear'}</span>
            </div>
          </div>

          <div className="kpi-card">
            <span className="kpi-label">Failed Documents</span>
            <span
              className="kpi-val mono"
              style={{ color: summary.failed_count > 0 ? 'var(--danger-text)' : 'var(--hi)' }}
            >
              {fmtNum(summary.failed_count)}
            </span>
            <div className="kpi-sub">
              <span>Requires retry or inspection</span>
            </div>
          </div>

          <div className="kpi-card">
            <span className="kpi-label">Queue &amp; Worker</span>
            <span className="kpi-val mono">{fmtNum(summary.queue_depth)}</span>
            <div className="kpi-sub">
              <span>Queued / running jobs</span>
              <span className={`chip ${workerHealthy ? 'chip-green' : 'chip-amber'}`}>
                {workerAge == null ? 'No heartbeat' : workerHealthy ? `Worker ${workerAge}s` : `Stale ${workerAge}s`}
              </span>
            </div>
          </div>
        </section>

        <div className="dash-grid">
          {/* Zone 2: Needs Attention Feed */}
          <section className="dash-card">
            <div className="dash-card-head">
              <h3>
                <AlertTriangle width={14} height={14} /> Needs Attention
              </h3>
              <span className="file-meta">
                {(summary.attention_documents ?? []).length} prioritized
              </span>
            </div>
            <div className="dash-card-body">
              {(summary.attention_documents ?? []).length === 0 ? (
                <div className="rq-empty" style={{ padding: '20px 8px' }}>
                  ✓ No documents currently awaiting review or recovery.
                </div>
              ) : (
                <div className="attn-list">
                  {(summary.attention_documents ?? []).map((doc) => (
                    <div key={doc.document_id} className="attn-row">
                      <div className="attn-main">
                        <div className="attn-title">
                          <span className="attn-name" title={doc.filename}>
                            {doc.filename}
                          </span>
                          <span className={`chip st-${doc.status}`}>
                            {(doc.status ?? '').replace('_', ' ')}
                          </span>
                        </div>
                        {doc.status === 'failed' && doc.error ? (
                          <span className="attn-err" title={doc.error.message}>
                            [{doc.error.code}] {doc.error.message}
                          </span>
                        ) : (
                          <span className="file-meta">
                            {doc.review_summary?.pending ?? 0} pending field(s) · uploaded{' '}
                            {fmtWhen(doc.uploaded_at)}
                          </span>
                        )}
                      </div>
                      <div className="attn-actions">
                        <button
                          type="button"
                          className="icon-btn"
                          title="Review document"
                          onClick={() => onNavigate(`/documents/${doc.document_id}`)}
                        >
                          <FileSearch width={14} height={14} />
                        </button>
                        <button
                          type="button"
                          className="icon-btn"
                          title="Inspect DAG"
                          onClick={() => onNavigate(`/documents/${doc.document_id}/graph`)}
                        >
                          <GitBranch width={14} height={14} />
                        </button>
                        {doc.status === 'failed' && (
                          <button
                            type="button"
                            className="icon-btn"
                            title={isViewer ? 'Viewer cannot retry' : 'Retry failed run'}
                            disabled={isViewer || retryingId === doc.document_id}
                            onClick={() => handleRetry(doc.document_id)}
                          >
                            <RotateCw width={14} height={14} />
                          </button>
                        )}
                      </div>
                    </div>
                  ))}
                </div>
              )}
            </div>
          </section>

          {/* Zone 3: LLM Cost & Stage Latency Analytics */}
          <section className="dash-card">
            <div className="dash-card-head">
              <h3>
                <BarChart3 width={14} height={14} /> 7-Day LLM Spend &amp; Stage Latency
              </h3>
              <span className="ver-chip">
                {fmtCost(summary.usage_7d?.total_cost_usd ?? 0)} ·{' '}
                {fmtNum(summary.usage_7d?.total_tokens ?? 0)} tok
              </span>
            </div>
            <div className="dash-card-body">
              {dailyUsage.length === 0 ? (
                <div className="hint">No LLM calls recorded in the last 7 days.</div>
              ) : (
                <svg className="svg-chart" viewBox="0 0 420 130" role="img" aria-label="7-day LLM cost chart">
                  {dailyUsage.map((d, i) => {
                    const slotW = 420 / dailyUsage.length
                    const barW = Math.min(34, slotW * 0.55)
                    const x = i * slotW + (slotW - barW) / 2
                    const ratio = d.cost > 0 ? d.cost / maxDailyCost : d.tokens / maxDailyTokens
                    const barH = Math.max(4, Math.round(ratio * 88))
                    const y = 102 - barH
                    return (
                      <g key={d.day}>
                        <rect
                          x={x}
                          y={y}
                          width={barW}
                          height={barH}
                          rx={4}
                          fill="var(--brass)"
                          opacity={0.85}
                        >
                          <title>{`${d.day}: ${fmtCost(d.cost)} (${fmtNum(d.tokens)} tokens)`}</title>
                        </rect>
                        <text
                          x={x + barW / 2}
                          y={120}
                          textAnchor="middle"
                          fontSize="10"
                          fill="var(--dim)"
                        >
                          {d.day.slice(5)}
                        </text>
                      </g>
                    )
                  })}
                </svg>
              )}

              <div className="divider-v" style={{ width: '100%', height: 1 }} />

              <div className="latency-list">
                {(summary.stage_latencies ?? []).length === 0 ? (
                  <div className="hint">No stage timing telemetry recorded yet.</div>
                ) : (
                  (summary.stage_latencies ?? []).map((st) => (
                    <div key={st.kind} className="latency-row">
                      <span className="mono" style={{ color: 'var(--hi)' }}>
                        {st.kind}
                      </span>
                      <div className="latency-track">
                        <div
                          className="latency-fill"
                          style={{ width: `${Math.max(4, Math.round((st.p95_ms / maxStageP95) * 100))}%` }}
                        />
                      </div>
                      <span className="mono" style={{ textAlign: 'right', color: 'var(--dim)' }}>
                        {fmtMs(st.median_ms)} / {fmtMs(st.p95_ms)}
                      </span>
                    </div>
                  ))
                )}
              </div>
            </div>
          </section>

          {/* Zone 4: Quality & Correction Hotspots */}
          <section className="dash-card">
            <div className="dash-card-head">
              <h3>
                <ShieldAlert width={14} height={14} /> Correction Hotspots &amp; Status Mix
              </h3>
              <span className="file-meta">Top human-edited pointers</span>
            </div>
            <div className="dash-card-body">
              <div className="status-legend">
                {(summary.status_counts ?? []).map((sc) => (
                  <span key={sc.status} className={`chip st-${sc.status}`}>
                    {sc.status.replace('_', ' ')}: {sc.count}
                  </span>
                ))}
              </div>
              <div className="hotspot-list">
                {(summary.top_edited_fields ?? []).length === 0 ? (
                  <div className="hint">No reviewer corrections recorded yet.</div>
                ) : (
                  (summary.top_edited_fields ?? []).map((h) => (
                    <div key={h.pointer_pattern} className="hotspot-row">
                      <code className="mono" style={{ color: 'var(--blue-hi)' }}>
                        {h.pointer_pattern}
                      </code>
                      <span className="chip chip-amber">{h.edits} edits</span>
                    </div>
                  ))
                )}
              </div>
            </div>
          </section>

          {/* Zone 5: Recent Audit Activity */}
          <section className="dash-card">
            <div className="dash-card-head">
              <h3>
                <History width={14} height={14} /> Recent Audit Activity
              </h3>
              <Activity width={13} height={13} color="var(--dim)" />
            </div>
            <div className="dash-card-body">
              {(summary.recent_audit ?? []).length === 0 ? (
                <div className="hint">No audit events recorded yet.</div>
              ) : (
                <div className="audit-list">
                  {(summary.recent_audit ?? []).map((ev) => (
                    <div key={ev.event_id} className="audit-row">
                      <div style={{ display: 'flex', alignItems: 'center', gap: 8, minWidth: 0 }}>
                        <span className="chip">{ev.kind}</span>
                        <span className="mono" style={{ color: 'var(--dim)' }}>
                          {tailId(ev.user_id, 10)}
                        </span>
                        {ev.document_id && (
                          <button
                            type="button"
                            className="linklike mono"
                            onClick={() => onNavigate(`/documents/${ev.document_id}`)}
                          >
                            …{tailId(ev.document_id, 10)}
                          </button>
                        )}
                      </div>
                      <span className="file-meta mono" style={{ display: 'inline-flex', alignItems: 'center', gap: 4 }}>
                        <Clock width={11} height={11} /> {fmtWhen(ev.created_at)}
                      </span>
                    </div>
                  ))}
                </div>
              )}
            </div>
          </section>
        </div>
      </div>
    </div>
  )
}