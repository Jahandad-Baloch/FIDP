// apps/web/src/components/dialogs/ReasoningModal.tsx

import React, { useEffect, useMemo, useRef, useState } from 'react'
import {
  Brain, Cpu, Clock, X, DollarSign, Search, Copy,
  FileText, Table2, Sigma, Braces, Hash,
} from 'lucide-react'
import { getRunReasoning, type RunReasoning } from '../../lib/api'
import { parseReasoning, type TraceSection } from '../../lib/reasoningFormat'
import { escapeRegExp, fmtCost, fmtMs, fmtNum, tailId } from '../../lib/format'
import { toast } from '../../lib/stores/toastStore'
import './dialogs.css'

interface ReasoningModalProps {
  runId?: string | null
  isOpen: boolean
  onClose: () => void
}

/** Case-insensitive search highlighting that never breaks on regex characters. */
const Hi: React.FC<{ text: string; query: string }> = ({ text, query }) => {
  if (!query.trim()) return <>{text}</>
  const parts = text.split(new RegExp(`(${escapeRegExp(query)})`, 'gi'))
  return (
    <>
      {parts.map((part, i) =>
        part.toLowerCase() === query.toLowerCase()
          ? <mark key={i} className="trace-mark">{part}</mark>
          : <React.Fragment key={i}>{part}</React.Fragment>,
      )}
    </>
  )
}

const SECTION_ICONS = {
  overview: <FileText width={13} height={13} />,
  page: <Table2 width={13} height={13} />,
  totals: <Sigma width={13} height={13} />,
  output: <Braces width={13} height={13} />,
}

const SectionView: React.FC<{ section: TraceSection; query: string }> = ({ section, query }) => (
  <section className="trace-section" id={`trace-${section.id}`}>
    <div className="trace-h">
      <span className="trace-h-icon">{SECTION_ICONS[section.icon]}</span>
      <h4>{section.title}</h4>
      {section.checkCount > 0 && (
        <span className={`trace-count ${section.passCount === section.checkCount ? 'ok' : 'warn'}`}>
          {section.passCount}/{section.checkCount} verified
        </span>
      )}
    </div>

    {section.blocks.map((block, bi) => {
      if (block.type === 'prose') {
        return (
          <div key={bi} className="trace-prose">
            {block.paragraphs.map((p, pi) => <p key={pi}><Hi text={p} query={query} /></p>)}
          </div>
        )
      }
      if (block.type === 'bullets') {
        return (
          <ul key={bi} className="trace-bullets">
            {block.items.map((item, ii) => <li key={ii}><Hi text={item} query={query} /></li>)}
          </ul>
        )
      }
      if (block.type === 'txns') {
        return (
          <div key={bi}>
            {block.rows.length > 0 && (
              <div className="trace-table-wrap">
                <table className="trace-table">
                  <thead>
                    <tr><th>Date</th><th>Description</th><th className="amt">Amount</th><th className="amt">Balance</th><th className="chk-col">Check</th></tr>
                  </thead>
                  <tbody>
                    {block.rows.map((row, ri) => (
                      <tr key={ri} title={row.equation ?? undefined}>
                        <td className="mono txn-date"><Hi text={row.date} query={query} /></td>
                        <td className="txn-desc">
                          <Hi text={row.label} query={query} />
                          {row.merchant && <span className="txn-merchant"><Hi text={row.merchant} query={query} /></span>}
                        </td>
                        <td className={`mono amt ${row.kind === 'DEPOSIT' ? 'amt-in' : 'amt-out'}`}>
                          {row.kind === 'DEPOSIT' ? '+' : row.kind === 'WITHDRAWAL' ? '−' : ''}<Hi text={row.amount} query={query} />
                        </td>
                        <td className="mono amt"><Hi text={row.balance} query={query} /></td>
                        <td className="chk-col">
                          {row.passed === true
                            ? <span className="chk ok" title={row.equation ?? 'Verified'}>✓</span>
                            : row.passed === false
                              ? <span className="chk bad" title={row.equation ?? 'Failed'}>✗</span>
                              : <span className="chk neutral">—</span>}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
                <div className="trace-table-hint">Hover a row to see its balance arithmetic.</div>
              </div>
            )}
            {block.notes.map((note, ni) => (
              <div key={`n${ni}`} className="trace-note"><Hi text={note} query={query} /></div>
            ))}
          </div>
        )
      }
      // totals
      return (
        <div key={bi} className="totals-grid">
          {block.chains.map((chain) => (
            <div key={chain.label} className={`total-card ${chain.matched === true ? 'ok' : chain.matched === false ? 'bad' : ''}`}>
              <div className="total-card-head">
                <span className="total-label">Total {chain.label}</span>
                {chain.matched === true && <span className="chk ok">✓ reconciled</span>}
                {chain.matched === false && <span className="chk bad">✗ mismatch</span>}
              </div>
              <div className={`total-value mono ${chain.label === 'Deposits' ? 'amt-in' : 'amt-out'}`}>
                {chain.value ? <Hi text={`$${chain.value}`} query={query} /> : '—'}
              </div>
              {chain.expression && (
                <details className="sum-chain">
                  <summary>Sum expression ({chain.expression.split('+').length} terms)</summary>
                  <div className="sum-expr mono"><Hi text={chain.expression} query={query} /></div>
                  {chain.steps.length > 0 && (
                    <ol className="sum-steps mono">
                      {chain.steps.map((s, si) => <li key={si}><Hi text={s} query={query} /></li>)}
                    </ol>
                  )}
                </details>
              )}
            </div>
          ))}
        </div>
      )
    })}
  </section>
)

export const ReasoningModal: React.FC<ReasoningModalProps> = ({ runId, isOpen, onClose }) => {
  const [data, setData] = useState<RunReasoning | null>(null)
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [view, setView] = useState<'formatted' | 'raw'>('formatted')
  const [query, setQuery] = useState('')
  const contentRef = useRef<HTMLDivElement | null>(null)

  const activeKey = isOpen ? runId : null
  const [prevActiveKey, setPrevActiveKey] = useState(activeKey)
  if (activeKey !== prevActiveKey) {
    setPrevActiveKey(activeKey)
    if (activeKey) {
      setLoading(true)
      setError(null)
      setData(null)
    }
  }

  useEffect(() => {
    if (!isOpen || !runId) return
    let cancelled = false
    getRunReasoning(runId)
      .then((res) => { if (!cancelled) setData(res) })
      .catch((err) => { if (!cancelled) setError((err as Error).message) })
      .finally(() => { if (!cancelled) setLoading(false) })
    return () => { cancelled = true }
  }, [isOpen, runId])

  useEffect(() => {
    if (!isOpen) return
    const onKey = (e: KeyboardEvent) => { if (e.key === 'Escape') onClose() }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [isOpen, onClose])

  const reasoning = data?.reasoning
  const sections = useMemo(() => parseReasoning(reasoning ?? ''), [reasoning])

  const matchCount = useMemo(() => {
    if (!query.trim() || !reasoning) return 0
    return (reasoning.match(new RegExp(escapeRegExp(query), 'gi')) ?? []).length
  }, [query, reasoning])

  if (!isOpen) return null

  const scrollTo = (id: string) => {
    contentRef.current?.querySelector(`#trace-${id}`)?.scrollIntoView({ behavior: 'smooth', block: 'start' })
  }

  const copyTrace = async () => {
    if (!data?.reasoning) return
    try {
      await navigator.clipboard.writeText(data.reasoning)
      toast.success('Reasoning trace copied', `${fmtNum(data.reasoning.length)} characters on your clipboard.`)
    } catch {
      toast.error('Copy failed', 'Clipboard access was denied by the browser.')
    }
  }

  return (
    <div className="scrim" onClick={onClose}>
      <div
        className="modal reason-modal"
        onClick={(e) => e.stopPropagation()}
        role="dialog" aria-modal="true" aria-label="Model reasoning and audit trace"
      >
        <div className="modal-head">
          <div className="modal-title">
            <Brain width={16} height={16} /> Model Reasoning & Audit Trace
            {runId && <span className="reason-run mono" title={runId}>run_…{tailId(runId, 10)}</span>}
          </div>
          <button type="button" className="icon-btn" onClick={onClose} aria-label="Close reasoning trace">
            <X width={15} height={15} />
          </button>
        </div>

        {loading ? (
          <div className="state-screen" style={{ minHeight: 320 }}>
            <span className="spinner spinner-lg" />
            <span>Fetching execution trace…</span>
          </div>
        ) : error ? (
          <div className="modal-body"><div className="error-banner">{error}</div></div>
        ) : (
          <>
            <div className="reason-metrics">
              <div className="reason-metric">
                <Cpu width={14} height={14} className="rm-ico rm-blue" />
                <div className="rm-text">
                  <span className="rm-label">Model</span>
                  <span className="rm-value mono" title={data?.model}>{data?.model || 'N/A'}</span>
                </div>
              </div>
              <div className="reason-metric">
                <Hash width={14} height={14} className="rm-ico rm-green" />
                <div className="rm-text">
                  <span className="rm-label">Tokens</span>
                  <span className="rm-value mono">
                    {fmtNum(data?.tokens_out)} out · {fmtNum(data?.tokens_in)} in
                    {(data?.tokens_reasoning ?? 0) > 0 && <span className="rm-sub"> ({fmtNum(data?.tokens_reasoning)} reasoning)</span>}
                  </span>
                </div>
              </div>
              <div className="reason-metric">
                <Clock width={14} height={14} className="rm-ico rm-amber" />
                <div className="rm-text">
                  <span className="rm-label">Latency</span>
                  <span className="rm-value mono">{fmtMs(data?.latency_ms)}</span>
                </div>
              </div>
              <div className="reason-metric">
                <DollarSign width={14} height={14} className="rm-ico rm-green" />
                <div className="rm-text">
                  <span className="rm-label">Cost</span>
                  <span className="rm-value mono">{fmtCost(data?.cost_usd)}</span>
                </div>
              </div>
            </div>

            {data?.reasoning ? (
              <>
                <div className="reason-tools">
                  <div className="reason-search">
                    <Search width={13} height={13} />
                    <input
                      type="search" placeholder="Search the trace (amounts, merchants, dates)…"
                      value={query} onChange={(e) => setQuery(e.target.value)} aria-label="Search reasoning trace"
                    />
                    {query.trim() && <span className="reason-search-count mono">{matchCount} match{matchCount === 1 ? '' : 'es'}</span>}
                  </div>
                  <div className="seg" role="tablist" aria-label="Trace rendering mode">
                    <button type="button" className={view === 'formatted' ? 'on' : ''} onClick={() => setView('formatted')}>Formatted</button>
                    <button type="button" className={view === 'raw' ? 'on' : ''} onClick={() => setView('raw')}>Raw</button>
                  </div>
                  <button type="button" className="btn btn-xs" onClick={copyTrace}>
                    <Copy width={12} height={12} /> Copy
                  </button>
                </div>

                <div className="reason-layout">
                  {view === 'formatted' && sections.length > 1 && (
                    <nav className="reason-toc" aria-label="Trace sections">
                      {sections.map((s) => (
                        <button key={s.id} type="button" onClick={() => scrollTo(s.id)}>
                          {SECTION_ICONS[s.icon]}
                          <span className="toc-label">{s.title}</span>
                          {s.checkCount > 0 && <span className="toc-count mono">{s.passCount}/{s.checkCount}</span>}
                        </button>
                      ))}
                    </nav>
                  )}
                  <div className="reason-content" ref={contentRef}>
                    {view === 'formatted' ? (
                      sections.map((s) => <SectionView key={s.id} section={s} query={query} />)
                    ) : (
                      <pre className="trace-raw"><Hi text={data.reasoning} query={query} /></pre>
                    )}
                  </div>
                </div>
              </>
            ) : (
              <div className="reason-empty">
                <Brain width={26} height={26} />
                <h4>No chain-of-thought trace returned</h4>
                <p>
                  The selected provider did not expose reasoning text for this run. Reasoning-capable
                  models (OpenAI o-series, DeepSeek-R1, Claude thinking) populate this audit panel;
                  token and latency accounting above still applies.
                </p>
              </div>
            )}
          </>
        )}

        <div className="modal-foot">
          <button type="button" className="btn" onClick={onClose}>Close</button>
        </div>
      </div>
    </div>
  )
}