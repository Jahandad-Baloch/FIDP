// apps/web/src/components/workspace/WorkspaceHistory.tsx
import React, { useEffect, useMemo, useState } from 'react'
import { GitBranch, History, FileArchive, Eye, Brain, Copy, ExternalLink } from 'lucide-react'
import type { AnyResult, DocumentDetail, RunSummary } from '../../lib/contracts'
import { getDocumentRuns, getDocumentResult } from '../../lib/api'
import { toast } from '../../lib/stores/toastStore'
import { fmtKB, fmtMs, fmtWhen, fmtWhenFull, tailId } from '../../lib/format'
import { ReasoningModal } from '../dialogs/ReasoningModal'
import './workspace.css'

interface WorkspaceHistoryProps {
  documentId: string
  detail: DocumentDetail
  onNavigate: (to: string) => void
}

const runDuration = (run: RunSummary): number | null => {
  const nodeMs = (run.nodes ?? []).reduce((acc, n) => acc + (n.metrics?.latency_ms ?? 0), 0)
  if (nodeMs > 0) return nodeMs
  if (run.started_at && run.finished_at) {
    return new Date(run.finished_at).getTime() - new Date(run.started_at).getTime()
  }
  return null
}

export const WorkspaceHistory: React.FC<WorkspaceHistoryProps> = ({
  documentId,
  detail,
  onNavigate,
}) => {
  const [runs, setRuns] = useState<RunSummary[] | null>(null)
  const [runsError, setRunsError] = useState<string | null>(null)
  const maxVersion = detail.record.current_result_version ?? detail.current_result?.version ?? 1
  const [selectedVersion, setSelectedVersion] = useState<number>(maxVersion)
  const [viewing, setViewing] = useState<{ version: number; data: AnyResult } | null>(null)
  const [versionLoading, setVersionLoading] = useState(false)
  const [versionError, setVersionError] = useState<string | null>(null)
  const [reasoningRunId, setReasoningRunId] = useState<string | null>(null)

  useEffect(() => {
    let cancelled = false
    getDocumentRuns(documentId)
      .then((r) => {
        if (!cancelled) {
          setRuns(r)
          setRunsError(null)
        }
      })
      .catch((e) => {
        if (!cancelled) setRunsError((e as Error).message)
      })
    return () => {
      cancelled = true
    }
  }, [documentId])

  // Server-provided version summaries (llm, edits, failed checks). Optional in the
  // generated contract, so guard with ?? [].
  const versionItems = detail.versions ?? []

  // Fallback for older servers that return an empty versions list.
  const versions = useMemo(
    () => Array.from({ length: maxVersion }, (_, i) => maxVersion - i),
    [maxVersion],
  )

  const openVersion = async (version: number) => {
    setVersionLoading(true)
    setVersionError(null)
    try {
      const data = await getDocumentResult(documentId, version)
      setViewing({ version, data })
    } catch (err) {
      setVersionError((err as Error).message)
    } finally {
      setVersionLoading(false)
    }
  }

  const copyViewing = async () => {
    if (!viewing) return
    try {
      await navigator.clipboard.writeText(JSON.stringify(viewing.data.extraction, null, 2))
      toast.success('Extraction copied', `Version v${viewing.version} JSON is on your clipboard.`)
    } catch {
      toast.error('Copy failed', 'Clipboard access was denied by the browser.')
    }
  }

  const artifacts = detail.artifacts ?? []
  const currentRunId = detail.current_run?.run_id

  return (
    <div className="page-scroll">
      <div className="history-wrap">
        <div className="history-grid">
          {/* ---- result versions ---- */}
          <section className="hist-card">
            <div className="hist-card-head">
              <h3>
                <History width={14} height={14} /> Extraction Versions
              </h3>
              <span className="ver-chip">v{maxVersion} current</span>
            </div>
            <div className="hist-card-body">
              <div className="hist-meta-row">
                <span className="k">Filename</span>
                <span className="v" title={detail.record.filename}>
                  {detail.record.filename}
                </span>
              </div>
              <div className="hist-meta-row">
                <span className="k">Uploaded</span>
                <span className="v">{fmtWhenFull(detail.record.uploaded_at)}</span>
              </div>
              <div className="hist-meta-row">
                <span className="k">Approval</span>
                <span className={`chip st-${detail.record.status}`}>{detail.record.status}</span>
              </div>

              {versionItems.length > 0 ? (
                <div className="hist-versions">
                  {versionItems.map((v) => (
                    <div key={v.version} className="hist-run">
                      <div className="hist-run-main">
                        <div className="hist-run-id">
                          <span className="ver-chip">v{v.version}</span>
                          {v.version === maxVersion && (
                            <span className="chip chip-blue">current</span>
                          )}
                          {v.llm && (
                            <span
                              className="chip"
                              style={{ textTransform: 'none' }}
                              title={`${v.llm.provider} · ${v.llm.model}`}
                            >
                              {v.llm.provider} · {v.llm.model.split('/').pop()}
                            </span>
                          )}
                        </div>
                        <div className="hist-run-sub">
                          <span title={fmtWhenFull(v.created_at)}>{fmtWhen(v.created_at)}</span>
                          <span>{v.corrections ?? 0} edits</span>
                          <span className={(v.failed_checks ?? 0) > 0 ? 'rchip failed' : 'rchip clean'}>
                            {v.failed_checks ?? 0} failed checks
                          </span>
                          <span>by {v.created_by}</span>
                        </div>
                      </div>
                      <div className="hist-run-actions">
                        <button
                          type="button"
                          className="icon-btn"
                          title={`View v${v.version} JSON`}
                          disabled={versionLoading}
                          onClick={() => void openVersion(v.version)}
                        >
                          <Eye width={14} height={14} />
                        </button>
                      </div>
                    </div>
                  ))}
                </div>
              ) : (
                <div className="field">
                  <label htmlFor="hist-version">Inspect a saved version</label>
                  <div style={{ display: 'flex', gap: 8 }}>
                    <select
                      id="hist-version"
                      className="input"
                      value={selectedVersion}
                      onChange={(e) => setSelectedVersion(Number(e.target.value))}
                    >
                      {versions.map((v) => (
                        <option key={v} value={v}>
                          v{v}
                          {v === maxVersion ? ' (current)' : ''}
                        </option>
                      ))}
                    </select>
                    <button
                      type="button"
                      className="btn"
                      onClick={() => void openVersion(selectedVersion)}
                      disabled={versionLoading}
                    >
                      {versionLoading ? <span className="spinner" /> : <Eye width={13} height={13} />}{' '}
                      View JSON
                    </button>
                  </div>
                  <span className="hint">
                    Every save creates an immutable version with its corrections and provenance.
                  </span>
                </div>
              )}
              {versionError && <div className="error-banner">{versionError}</div>}
            </div>
          </section>

          {/* ---- pipeline runs ---- */}
          <section className="hist-card">
            <div className="hist-card-head">
              <h3>
                <GitBranch width={14} height={14} /> Pipeline Runs
              </h3>
              {runs && (
                <span className="file-meta">
                  {runs.length} run{runs.length === 1 ? '' : 's'}
                </span>
              )}
            </div>
            {runsError ? (
              <div className="hist-empty">{runsError}</div>
            ) : !runs ? (
              <div className="hist-empty">
                <span className="spinner" /> Loading run lineage…
              </div>
            ) : runs.length === 0 ? (
              <div className="hist-empty">No pipeline runs recorded for this document yet.</div>
            ) : (
              runs.map((run) => {
                const nodes = run.nodes ?? []
                const done = nodes.filter(
                  (n) => n.status === 'succeeded' || n.status === 'skipped',
                ).length
                return (
                  <div key={run.run_id} className="hist-run">
                    <div className="hist-run-main">
                      <div className="hist-run-id">
                        <span
                          className={`chip st-${
                            run.status === 'succeeded'
                              ? 'approved'
                              : run.status === 'failed'
                                ? 'failed'
                                : run.status === 'waiting_human'
                                  ? 'needs_review'
                                  : 'processing'
                          }`}
                        >
                          {run.status}
                        </span>
                        <span className="mono" title={run.run_id}>
                          run_…{tailId(run.run_id, 10)}
                        </span>
                        {run.run_id === currentRunId && <span className="chip chip-blue">current</span>}
                      </div>
                      <div className="hist-run-sub">
                        <span title={fmtWhenFull(run.started_at)}>{fmtWhen(run.started_at)}</span>
                        <span>
                          {done}/{nodes.length || 7} nodes
                        </span>
                        <span className="mono">{fmtMs(runDuration(run))}</span>
                        {run.llm && (
                          <span className="mono" title={`${run.llm.provider} · ${run.llm.model}`}>
                            {run.llm.provider} · {run.llm.model.split('/').pop()}
                          </span>
                        )}
                        <span>by {run.triggered_by ?? 'system'}</span>
                      </div>
                    </div>
                    <div className="hist-run-actions">
                      <button
                        type="button"
                        className="icon-btn"
                        title="Open this run in the pipeline graph"
                        onClick={() =>
                          onNavigate(`/documents/${documentId}/graph?run_id=${run.run_id}`)
                        }
                      >
                        <GitBranch width={14} height={14} />
                      </button>
                      <button
                        type="button"
                        className="icon-btn"
                        title="View model reasoning for this run"
                        onClick={() => setReasoningRunId(run.run_id)}
                      >
                        <Brain width={14} height={14} />
                      </button>
                    </div>
                  </div>
                )
              })
            )}
          </section>
        </div>

        {/* ---- artifacts ---- */}
        <section className="hist-card">
          <div className="hist-card-head">
            <h3>
              <FileArchive width={14} height={14} /> Artifacts
            </h3>
            <span className="file-meta">{artifacts.length} stored</span>
          </div>
          {artifacts.length === 0 ? (
            <div className="hist-empty">No artifacts stored for this document.</div>
          ) : (
            <table className="hist-artifacts">
              <thead>
                <tr>
                  <th>Kind</th>
                  <th>Artifact</th>
                  <th>Size</th>
                  <th>Created</th>
                  <th></th>
                </tr>
              </thead>
              <tbody>
                {artifacts.map((a) => (
                  <tr key={a.artifact_id}>
                    <td>
                      <span className="chip chip-type">{a.kind}</span>
                    </td>
                    <td className="mono" title={a.artifact_id}>
                      …{tailId(a.artifact_id, 12)}
                    </td>
                    <td className="mono">{fmtKB(a.size_bytes)}</td>
                    <td title={fmtWhenFull(a.created_at)}>{fmtWhen(a.created_at)}</td>
                    <td style={{ textAlign: 'right' }}>
                      <a
                        className="btn btn-xs btn-ghost"
                        href={`/api/v1/artifacts/${a.artifact_id}/file`}
                        target="_blank"
                        rel="noopener noreferrer"
                        title="Open artifact file"
                      >
                        <ExternalLink width={12} height={12} /> Open
                      </a>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
        </section>
      </div>

      {/* ---- version JSON viewer ---- */}
      {viewing && (
        <div className="scrim" onClick={() => setViewing(null)}>
          <div
            className="modal"
            style={{ width: 'min(760px, 94vw)' }}
            onClick={(e) => e.stopPropagation()}
            role="dialog"
            aria-modal="true"
            aria-label={`Version v${viewing.version} JSON`}
          >
            <div className="modal-head">
              <div className="modal-title">
                <Eye width={15} height={15} /> Extraction JSON{' '}
                <span className="ver-chip">v{viewing.version}</span>
              </div>
              <div style={{ display: 'flex', gap: 6 }}>
                <button type="button" className="btn btn-xs" onClick={copyViewing}>
                  <Copy width={12} height={12} /> Copy
                </button>
                <button
                  type="button"
                  className="icon-btn"
                  onClick={() => setViewing(null)}
                  aria-label="Close"
                >
                  ✕
                </button>
              </div>
            </div>
            <div className="modal-body">
              <pre className="json-view-pre">{JSON.stringify(viewing.data.extraction, null, 2)}</pre>
            </div>
            <div className="modal-foot">
              <span className="file-meta" style={{ marginRight: 'auto' }}>
                {viewing.data.corrections?.length ?? 0} correction(s) · created{' '}
                {fmtWhenFull(viewing.data.created_at)}
              </span>
              <button type="button" className="btn" onClick={() => setViewing(null)}>
                Close
              </button>
            </div>
          </div>
        </div>
      )}

      <ReasoningModal
        runId={reasoningRunId}
        isOpen={reasoningRunId !== null}
        onClose={() => setReasoningRunId(null)}
      />
    </div>
  )
}