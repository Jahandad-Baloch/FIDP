// apps/web/src/components/dialogs/ExportModal.tsx

import React, { useEffect, useState } from 'react'
import {
  Download,
  FileSpreadsheet,
  FileText,
  Braces,
  AlertCircle,
  X,
  CheckCircle2,
  ShieldCheck,
  Package,
} from 'lucide-react'
import { requestExport, getExportDownloadUrl } from '../../lib/api'
import type { ExportProfile } from '../../lib/contracts'
import { exportFormSchema } from '../../lib/schemas'
import { toast } from '../../lib/stores/toastStore'
import './dialogs.css'

interface ExportModalProps {
  documentId: string
  currentVersion: number
  documentFilename?: string
  isOpen: boolean
  onClose: () => void
}

type Fmt = 'xlsx' | 'csv' | 'json'

const FORMATS: Array<{
  key: Fmt
  name: string
  ext: string
  desc: string
  tone: string
  icon: (active: boolean) => React.ReactNode
}> = [
  {
    key: 'xlsx',
    name: 'Excel Workbook',
    ext: '.XLSX',
    desc: 'Multi-sheet ledger',
    tone: 'green',
    icon: (a) => (
      <FileSpreadsheet className={`w-5 h-5 ${a ? 'fmt-ico-on' : ''}`} width={20} height={20} />
    ),
  },
  {
    key: 'csv',
    name: 'Delimited CSV',
    ext: '.CSV',
    desc: 'Flat table format',
    tone: 'blue',
    icon: (a) => (
      <FileText className={`w-5 h-5 ${a ? 'fmt-ico-on' : ''}`} width={20} height={20} />
    ),
  },
  {
    key: 'json',
    name: 'Structured JSON',
    ext: '.JSON',
    desc: 'ERP payload or audit archive',
    tone: 'brass',
    icon: (a) => (
      <Braces className={`w-5 h-5 ${a ? 'fmt-ico-on' : ''}`} width={20} height={20} />
    ),
  },
]

const JSON_PROFILES: Array<{
  key: ExportProfile
  title: string
  desc: string
  tone: string
  icon: React.ReactNode
}> = [
  {
    key: 'clean',
    title: 'Payload Only (Clean ERP)',
    desc: 'Domain extraction and document summary only; ideal for SAP/NetSuite/webhooks.',
    tone: 'brass',
    icon: <Package className="w-4 h-4" width={16} height={16} />,
  },
  {
    key: 'audit',
    title: 'Full Audit Archive',
    desc: 'Includes validation checks, human edit changelog, approvals, and optional PDF coordinates.',
    tone: 'blue',
    icon: <ShieldCheck className="w-4 h-4" width={16} height={16} />,
  },
]

export const ExportModal: React.FC<ExportModalProps> = ({
  documentId,
  currentVersion,
  documentFilename,
  isOpen,
  onClose,
}) => {
  const [format, setFormat] = useState<Fmt>('xlsx')
  const [profile, setProfile] = useState<ExportProfile>('clean')
  const [includeProvenance, setIncludeProvenance] = useState(false)
  const [isLoading, setIsLoading] = useState(false)
  const [error, setError] = useState<string | null>(null)

  useEffect(() => {
    if (!isOpen) return
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape' && !isLoading) onClose()
    }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [isOpen, isLoading, onClose])

  if (!isOpen) return null

  const effectiveProfile: ExportProfile = format === 'json' ? profile : 'clean'
  const effectiveProvenance = format === 'json' && profile === 'audit' ? includeProvenance : false

  const handleDownload = async () => {
    setError(null)
    const parsed = exportFormSchema.safeParse({
      format,
      profile: effectiveProfile,
      result_version: currentVersion,
      include_provenance: effectiveProvenance,
    })
    if (!parsed.success) {
      setError(parsed.error.issues[0]?.message || 'Invalid export options')
      return
    }

    setIsLoading(true)
    try {
      const exportRecord = await requestExport(documentId, {
        format: parsed.data.format,
        profile: parsed.data.profile,
        result_version: parsed.data.result_version,
        include_provenance: parsed.data.include_provenance,
      })
      const link = document.createElement('a')
      link.href = getExportDownloadUrl(exportRecord.export_id)
      link.setAttribute('download', `${documentFilename || 'export'}_v${currentVersion}.${format}`)
      document.body.appendChild(link)
      link.click()
      document.body.removeChild(link)
      toast.success(
        'Export ready',
        `${format.toUpperCase()}${format === 'json' ? ` (${profile})` : ''} · v${currentVersion} downloading.`,
      )
      onClose()
    } catch (err) {
      setError((err as Error).message || 'Failed to generate file export')
    } finally {
      setIsLoading(false)
    }
  }

  return (
    <div className="scrim" onClick={() => !isLoading && onClose()}>
      <div
        className="modal export-modal"
        onClick={(e) => e.stopPropagation()}
        role="dialog"
        aria-modal="true"
        aria-label="Export document data"
      >
        <div className="modal-head">
          <div className="modal-title">
            <Download width={15} height={15} /> Export Document Data
          </div>
          <button type="button" className="icon-btn" onClick={onClose} aria-label="Close export dialog">
            <X width={15} height={15} />
          </button>
        </div>

        <div className="modal-body" style={{ display: 'flex', flexDirection: 'column', gap: 14 }}>
          <div>
            <div className="export-label">Export format</div>
            <div className="fmt-grid" role="radiogroup" aria-label="Export format">
              {FORMATS.map((f) => {
                const active = format === f.key
                return (
                  <button
                    key={f.key}
                    type="button"
                    role="radio"
                    aria-checked={active}
                    className={`fmt-card fmt-${f.tone} ${active ? 'on' : ''}`}
                    onClick={() => setFormat(f.key)}
                  >
                    <div className="fmt-top">
                      <span className="fmt-ico">{f.icon(active)}</span>
                      <span className="fmt-ext mono">{f.ext}</span>
                    </div>
                    <div className="fmt-name">{f.name}</div>
                    <div className="fmt-desc">{f.desc}</div>
                    {active && <CheckCircle2 width={14} height={14} className="fmt-check" />}
                  </button>
                )
              })}
            </div>
          </div>

          {format === 'json' && (
            <div>
              <div className="export-label">JSON profile</div>
              <div
                className="fmt-grid"
                style={{ gridTemplateColumns: 'repeat(2, 1fr)' }}
                role="radiogroup"
                aria-label="JSON export profile"
              >
                {JSON_PROFILES.map((p) => {
                  const active = profile === p.key
                  return (
                    <button
                      key={p.key}
                      type="button"
                      role="radio"
                      aria-checked={active}
                      className={`fmt-card fmt-${p.tone} ${active ? 'on' : ''}`}
                      onClick={() => {
                        setProfile(p.key)
                        if (p.key === 'clean') setIncludeProvenance(false)
                      }}
                    >
                      <div className="fmt-top">
                        <span className="fmt-ico">{p.icon}</span>
                      </div>
                      <div className="fmt-name">{p.title}</div>
                      <div className="fmt-desc">{p.desc}</div>
                      {active && <CheckCircle2 width={14} height={14} className="fmt-check" />}
                    </button>
                  )
                })}
              </div>
            </div>
          )}

          <div className="export-meta">
            <div className="export-meta-row">
              <span>Target version</span>
              <span className="ver-chip">v{currentVersion}</span>
            </div>
            <p className="hint">
              {format === 'xlsx' &&
                'Generates a multi-sheet workbook containing Summary and Line Items sheets with aligned decimal columns.'}
              {format === 'csv' &&
                'Multi-section CSV formatted with sheet headers and decimal alignment.'}
              {format === 'json' &&
                profile === 'clean' &&
                'Strips internal pipeline metadata, validation, and provenance — outputs clean document_info and extraction for ERP ingestion.'}
              {format === 'json' &&
                profile === 'audit' &&
                'Outputs the complete ExtractionResult compliance envelope including validation checks, corrections, and approval records.'}
            </p>
          </div>

          {format === 'json' && profile === 'audit' && (
            <label className="prov-toggle">
              <input
                type="checkbox"
                checked={includeProvenance}
                onChange={(e) => setIncludeProvenance(e.target.checked)}
              />
              <span>Include provenance coordinates &amp; bounding rects</span>
            </label>
          )}

          {error && (
            <div className="error-banner">
              <AlertCircle width={14} height={14} />
              <span>{error}</span>
            </div>
          )}
        </div>

        <div className="modal-foot">
          <button type="button" className="btn" onClick={onClose} disabled={isLoading}>
            Cancel
          </button>
          <button type="button" className="btn-primary" onClick={handleDownload} disabled={isLoading}>
            {isLoading ? <span className="spinner" /> : <Download width={13} height={13} />}
            {isLoading ? 'Generating…' : 'Download File'}
          </button>
        </div>
      </div>
    </div>
  )
}