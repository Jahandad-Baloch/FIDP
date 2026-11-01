// apps/web/src/components/dialogs/ExportModal.tsx
import React, { useState } from 'react'
import { Download, FileSpreadsheet, FileText, AlertCircle, X } from 'lucide-react'
import { requestExport, getExportDownloadUrl } from '../../lib/api'

interface ExportModalProps {
  documentId: string
  currentVersion: number
  documentFilename?: string
  isOpen: boolean
  onClose: () => void
}

export const ExportModal: React.FC<ExportModalProps> = ({
  documentId,
  currentVersion,
  documentFilename,
  isOpen,
  onClose,
}) => {
  const [format, setFormat] = useState<'xlsx' | 'csv' | 'json'>('xlsx')
  const [includeProvenance, setIncludeProvenance] = useState(false)
  const [isLoading, setIsLoading] = useState(false)
  const [error, setError] = useState<string | null>(null)

  if (!isOpen) return null

  const handleDownload = async () => {
    setIsLoading(true)
    setError(null)
    try {
      const exportRecord = await requestExport(documentId, {
        format,
        result_version: currentVersion,
        include_provenance: format === 'json' ? includeProvenance : false,
      })

      // Trigger browser download via native anchor
      const downloadUrl = getExportDownloadUrl(exportRecord.export_id)
      const link = document.createElement('a')
      link.href = downloadUrl
      link.setAttribute('download', `${documentFilename || 'export'}_v${currentVersion}.${format}`)
      document.body.appendChild(link)
      link.click()
      document.body.removeChild(link)

      onClose()
    } catch (err: any) {
      setError(err.message || 'Failed to generate file export')
    } finally {
      setIsLoading(false)
    }
  }

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/60 backdrop-blur-sm p-4">
      <div className="export-modal w-full max-w-md rounded-xl border border-slate-700 bg-slate-900 p-6 shadow-2xl text-slate-100">
        <div className="flex items-center justify-between pb-4 border-b border-slate-800">
          <div className="flex items-center gap-2">
            <FileSpreadsheet className="w-5 h-5 text-indigo-400" />
            <h3 className="text-lg font-semibold">Export Document Data</h3>
          </div>
          <button
            onClick={onClose}
            className="rounded-lg p-1 text-slate-400 hover:bg-slate-800 hover:text-slate-200"
          >
            <X className="w-5 h-5" />
          </button>
        </div>

        <div className="mt-4 space-y-4">
          <div>
            <label className="text-xs font-semibold uppercase tracking-wider text-slate-400">
              Export Format
            </label>
            <div className="grid grid-cols-3 gap-2 mt-2">
              <button
                type="button"
                onClick={() => setFormat('xlsx')}
                className={`flex flex-col items-center justify-center p-3 rounded-lg border text-sm font-medium transition-colors ${
                  format === 'xlsx'
                    ? 'border-indigo-500 bg-indigo-500/10 text-indigo-300'
                    : 'border-slate-800 bg-slate-800/50 text-slate-400 hover:border-slate-700'
                }`}
              >
                <FileSpreadsheet className="w-5 h-5 mb-1" />
                Excel (.xlsx)
              </button>

              <button
                type="button"
                onClick={() => setFormat('csv')}
                className={`flex flex-col items-center justify-center p-3 rounded-lg border text-sm font-medium transition-colors ${
                  format === 'csv'
                    ? 'border-indigo-500 bg-indigo-500/10 text-indigo-300'
                    : 'border-slate-800 bg-slate-800/50 text-slate-400 hover:border-slate-700'
                }`}
              >
                <FileText className="w-5 h-5 mb-1" />
                CSV (.csv)
              </button>

              <button
                type="button"
                onClick={() => setFormat('json')}
                className={`flex flex-col items-center justify-center p-3 rounded-lg border text-sm font-medium transition-colors ${
                  format === 'json'
                    ? 'border-indigo-500 bg-indigo-500/10 text-indigo-300'
                    : 'border-slate-800 bg-slate-800/50 text-slate-400 hover:border-slate-700'
                }`}
              >
                <code className="text-xs font-bold mb-1">{'{}'}</code>
                JSON (.json)
              </button>
            </div>
          </div>

          <div className="rounded-lg bg-slate-800/50 p-3 text-xs text-slate-400 space-y-1">
            <div className="flex justify-between">
              <span>Target Version:</span>
              <span className="font-semibold text-slate-200">v{currentVersion}</span>
            </div>
            {format === 'xlsx' && (
              <p className="text-slate-500 pt-1">
                Generates a multi-sheet workbook containing Summary and Line Items sheets.
              </p>
            )}
            {format === 'csv' && (
              <p className="text-slate-500 pt-1">
                Multi-section CSV formatted with sheet headers and decimal alignment.
              </p>
            )}
          </div>

          {format === 'json' && (
            <label className="flex items-center gap-2 cursor-pointer text-sm text-slate-300 pt-1">
              <input
                type="checkbox"
                checked={includeProvenance}
                onChange={(e) => setIncludeProvenance(e.target.checked)}
                className="rounded border-slate-700 bg-slate-800 text-indigo-500 focus:ring-0"
              />
              <span>Include provenance coordinates & bounding rects</span>
            </label>
          )}

          {error && (
            <div className="flex items-center gap-2 p-3 rounded-lg bg-rose-500/10 border border-rose-500/20 text-rose-400 text-xs">
              <AlertCircle className="w-4 h-4 shrink-0" />
              <span>{error}</span>
            </div>
          )}
        </div>

        <div className="mt-6 flex items-center justify-end gap-3">
          <button
            type="button"
            onClick={onClose}
            className="px-4 py-2 text-sm font-medium text-slate-400 hover:text-slate-200"
          >
            Cancel
          </button>
          <button
            type="button"
            onClick={handleDownload}
            disabled={isLoading}
            className="flex items-center gap-2 px-5 py-2 rounded-lg bg-indigo-600 text-white text-sm font-medium hover:bg-indigo-500 transition-colors disabled:opacity-50"
          >
            {isLoading ? (
              <span className="inline-block animate-spin mr-1">⌛</span>
            ) : (
              <Download className="w-4 h-4" />
            )}
            Download File
          </button>
        </div>
      </div>
    </div>
  )
}