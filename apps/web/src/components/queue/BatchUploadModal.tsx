// apps/web/src/components/queue/BatchUploadModal.tsx
import React, { useRef, useState } from 'react'
import { uploadDocument } from '../../lib/api'
import type { UploadLimits } from '../../lib/contracts'
import { makeUploadFormSchema } from '../../lib/schemas'
import type { UploadItem } from '../../lib/types'
import './queue.css'

interface BatchUploadModalProps {
  limits?: UploadLimits
  onClose: () => void
  onUploadSuccess: () => void
}

export const BatchUploadModal: React.FC<BatchUploadModalProps> = ({
  limits = { max_size_bytes: 25 * 1024 * 1024, max_batch: 20, allowed_mime_types: ['application/pdf'] },
  onClose,
  onUploadSuccess,
}) => {
  const [items, setItems] = useState<Array<{ file: File; state: UploadItem }>>([])
  const [requestedType, setRequestedType] = useState<'auto' | 'bank_statement' | 'invoice'>('auto')
  const [processingMode, setProcessingMode] = useState<'realtime' | 'batch'>('realtime')
  const [priority, setPriority] = useState<number>(0)
  const [isUploading, setIsUploading] = useState<boolean>(false)
  const [errorBanner, setErrorBanner] = useState<string | null>(null)
  const [isDragActive, setIsDragActive] = useState<boolean>(false)

  const fileInputRef = useRef<HTMLInputElement | null>(null)
  const uploadSchema = makeUploadFormSchema(limits)

  const addFiles = (selectedFiles: FileList | File[]) => {
    setErrorBanner(null)
    const fileArray = Array.from(selectedFiles)
    const validationFiles = fileArray.map((f) => ({
      name: f.name,
      size: f.size,
      type: f.type || 'application/pdf',
    }))

    const validation = uploadSchema.safeParse({
      files: validationFiles,
      requested_type: requestedType,
      priority,
    })

    if (!validation.success) {
      setErrorBanner(validation.error.issues[0]?.message || 'Invalid files selected.')
      return
    }

    const nextItems = fileArray.map((file) => ({
      file,
      state: {
        localId: `up_${Math.random().toString(36).substring(2, 9)}`,
        name: file.name,
        size: file.size,
        type: file.type || 'application/pdf',
        status: 'pending' as const,
        progress: 0,
      },
    }))
    setItems((prev) => [...prev, ...nextItems])
  }

  const handleStartProcessing = async () => {
    if (items.length === 0 || isUploading) return
    setIsUploading(true)
    setErrorBanner(null)

    let hasErrors = false

    for (let i = 0; i < items.length; i++) {
      const current = items[i]!
      if (current.state.status === 'done') continue

      setItems((prev) =>
        prev.map((it, idx) =>
          idx === i ? { ...it, state: { ...it.state, status: 'uploading', progress: 50 } } : it,
        ),
      )

      try {
        const doc = await uploadDocument(current.file, requestedType, priority, processingMode)
        setItems((prev) =>
          prev.map((it, idx) =>
            idx === i
              ? {
                  ...it,
                  state: {
                    ...it.state,
                    status: 'done',
                    progress: 100,
                    documentId: doc.document_id,
                  },
                }
              : it,
          ),
        )
      } catch (err) {
        hasErrors = true
        setErrorBanner((err as Error).message)
        setItems((prev) =>
          prev.map((it, idx) =>
            idx === i
              ? { ...it, state: { ...it.state, status: 'error', error: (err as Error).message } }
              : it,
          ),
        )
      }
    }

    setIsUploading(false)
    if (!hasErrors) {
      onUploadSuccess()
      onClose()
    }
  }

  return (
    <div className="upload-modal-overlay">
      <div className="upload-modal upload-dialog">
        <div className="upload-modal-header">
          <h3>Batch Ingestion Dropzone</h3>
          <button type="button" className="btn-secondary" onClick={onClose} disabled={isUploading}>
            &times;
          </button>
        </div>

        {errorBanner && <div className="error-banner">{errorBanner}</div>}

        <div
          className={`dropzone-area ${isDragActive ? 'drag-active' : ''}`}
          onClick={() => fileInputRef.current?.click()}
          onDragOver={(e) => {
            e.preventDefault()
            setIsDragActive(true)
          }}
          onDragLeave={() => setIsDragActive(false)}
          onDrop={(e) => {
            e.preventDefault()
            setIsDragActive(false)
            if (e.dataTransfer.files) addFiles(e.dataTransfer.files)
          }}
        >
          <input
            ref={fileInputRef}
            type="file"
            multiple
            accept="application/pdf"
            style={{ display: 'none' }}
            onChange={(e) => {
              if (e.target.files) addFiles(e.target.files)
            }}
          />
          <div className="dropzone-prompt">
            <p>
              Drag &amp; drop PDF files here, or <b>browse</b>
            </p>
            <span className="dropzone-limits">
              Max {limits.max_batch} files &middot; Up to{' '}
              {Math.round((limits.max_size_bytes || 25000000) / 1024 / 1024)}MB each
            </span>
          </div>
        </div>

        {items.length > 0 && (
          <div className="upload-file-list">
            {items.map(({ state }) => (
              <div key={state.localId} className="upload-file-item">
                <div className="upload-file-info">
                  <span className="file-name">{state.name}</span>
                  <span className={`upload-status status-${state.status}`}>
                    {state.status === 'uploading' ? `${state.progress}%` : state.status}
                  </span>
                </div>
                <div className="upload-progress-bar">
                  <div className="upload-progress-fill" style={{ width: `${state.progress}%` }} />
                </div>
              </div>
            ))}
          </div>
        )}

        <div className="upload-form-options" style={{ gridTemplateColumns: '1fr' }}>
          <div className="upload-option">
            <label>Intake Processing Mode</label>
            <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: 8 }}>
              <button
                type="button"
                className={`fmt-card ${processingMode === 'realtime' ? 'on fmt-blue' : ''}`}
                disabled={isUploading}
                onClick={() => setProcessingMode('realtime')}
              >
                <div className="fmt-name">Standard Intake (Immediate)</div>
                <div className="fmt-desc">Real-time extraction via active provider.</div>
              </button>
              <button
                type="button"
                className={`fmt-card ${processingMode === 'batch' ? 'on fmt-brass' : ''}`}
                disabled={isUploading}
                onClick={() => setProcessingMode('batch')}
              >
                <div className="fmt-name">Bulk Import (Batch API · 50% Off)</div>
                <div className="fmt-desc">
                  Processed asynchronously; results appear in queue once provider batch settles.
                </div>
              </button>
            </div>
          </div>
        </div>

        <div className="upload-form-options">
          <div className="upload-option">
            <label htmlFor="doctype-select">Document Type</label>
            <select
              id="doctype-select"
              data-testid="requested-type-select"
              value={requestedType}
              onChange={(e) =>
                setRequestedType(e.target.value as 'auto' | 'bank_statement' | 'invoice')
              }
              disabled={isUploading}
            >
              <option value="auto">Auto-Detect</option>
              <option value="bank_statement">Bank Statement</option>
              <option value="invoice">Invoice</option>
            </select>
          </div>

          <div className="upload-option">
            <label htmlFor="priority-slider">Processing Priority ({priority})</label>
            <input
              id="priority-slider"
              type="range"
              min="0"
              max="10"
              value={priority}
              onChange={(e) => setPriority(parseInt(e.target.value, 10))}
              disabled={isUploading}
            />
          </div>
        </div>

        <div className="upload-modal-actions">
          <button type="button" className="btn-secondary" onClick={onClose} disabled={isUploading}>
            Cancel
          </button>
          <button
            type="button"
            className="btn-primary"
            onClick={handleStartProcessing}
            disabled={items.length === 0 || isUploading}
          >
            {isUploading ? 'Uploading...' : 'Start Processing'}
          </button>
        </div>
      </div>
    </div>
  )
}