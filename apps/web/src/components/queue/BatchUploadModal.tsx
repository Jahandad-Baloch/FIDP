// apps/web/src/components/queue/BatchUploadModal.tsx
import React, { useRef, useState } from 'react'
import { getBootstrap, uploadDocument } from '../../lib/api'
import type { BootstrapResponse, LlmProvider, UploadLimits } from '../../lib/contracts'
import { makeUploadFormSchema } from '../../lib/schemas'
import { useAuthStore } from '../../lib/stores/authStore'
import { toast } from '../../lib/stores/toastStore'
import type { UploadItem } from '../../lib/types'
import './queue.css'

interface BatchUploadModalProps {
  limits?: UploadLimits
  onClose: () => void
  onUploadSuccess: () => void
}

const BATCH_CAPABLE: LlmProvider[] = ['openai', 'anthropic', 'google']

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

  // Duplicate handling + per-upload model override
  const [rerunOnDuplicate, setRerunOnDuplicate] = useState(false)
  const [duplicates, setDuplicates] = useState<string[]>([])
  const [overrideEnabled, setOverrideEnabled] = useState(false)
  const [overrideProvider, setOverrideProvider] = useState<LlmProvider | null>(null)
  const [overrideModel, setOverrideModel] = useState('')
  const [catalog, setCatalog] = useState<BootstrapResponse | null>(null)
  const activeLlm = useAuthStore((s) => s.activeLlm)

  const fileInputRef = useRef<HTMLInputElement | null>(null)
  const uploadSchema = makeUploadFormSchema(limits)

  // Providers with a vault credential, plus the active default (env-var/local providers).
  // Fall back to the catalog when no credentials exist yet so the override is never empty.
  const providerOptions: LlmProvider[] = (() => {
    if (!catalog) return []
    const set = new Set<LlmProvider>((catalog.credentials ?? []).map((c) => c.provider))
    if (activeLlm) set.add(activeLlm.provider)
    if (set.size === 0) for (const m of catalog.models) set.add(m.provider)
    return Array.from(set)
  })()
  const modelOptions = catalog?.models.filter((m) => m.provider === overrideProvider) ?? []

  const enableOverride = async (enabled: boolean) => {
    setOverrideEnabled(enabled)
    if (!enabled || catalog) return
    try {
      const boot = await getBootstrap()
      setCatalog(boot)
      const providers = new Set<LlmProvider>((boot.credentials ?? []).map((c) => c.provider))
      if (activeLlm) providers.add(activeLlm.provider)
      if (providers.size === 0) for (const m of boot.models) providers.add(m.provider)
      const initial =
        activeLlm && providers.has(activeLlm.provider)
          ? activeLlm.provider
          : ([...providers][0] ?? null)
      setOverrideProvider(initial)
      setOverrideModel(
        activeLlm && initial === activeLlm.provider
          ? activeLlm.model
          : (boot.models.find((m) => m.provider === initial)?.model ?? ''),
      )
    } catch (err) {
      toast.error('Failed to load model catalog', (err as Error).message)
      setOverrideEnabled(false)
    }
  }

  // Re-enabling rerun re-queues the skipped duplicates so "Start Processing" retries them.
  const toggleRerun = (checked: boolean) => {
    setRerunOnDuplicate(checked)
    if (checked && duplicates.length > 0) {
      setItems((prev) =>
        prev.map((it) =>
          duplicates.includes(it.state.name)
            ? { ...it, state: { ...it.state, status: 'pending' as const, progress: 0 } }
            : it,
        ),
      )
      setDuplicates([])
    }
  }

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
    if (overrideEnabled && (!overrideProvider || !overrideModel.trim())) {
      setErrorBanner('Select a provider and model for the override, or disable it.')
      return
    }
    setIsUploading(true)
    setErrorBanner(null)
    let hasErrors = false
    const dupNames: string[] = []

    for (let i = 0; i < items.length; i++) {
      const current = items[i]!
      if (current.state.status === 'done') continue
      setItems((prev) =>
        prev.map((it, idx) =>
          idx === i ? { ...it, state: { ...it.state, status: 'uploading', progress: 50 } } : it,
        ),
      )
      try {
        const doc = await uploadDocument(current.file, requestedType, priority, processingMode, {
          onDuplicate: rerunOnDuplicate ? 'rerun' : 'dedupe',
          provider: overrideEnabled && overrideProvider ? overrideProvider : undefined,
          model: overrideEnabled && overrideModel.trim() ? overrideModel.trim() : undefined,
        })
        // Fresh uploads and reruns come back QUEUED; anything else was deduplicated.
        if (doc.status !== 'queued') dupNames.push(current.state.name)
          setItems((prev) =>
          prev.map((it, idx) =>
            idx === i
              ? { ...it, state: { ...it.state, status: 'done', progress: 100, documentId: doc.document_id } }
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
    setDuplicates(dupNames)
    if (dupNames.length > 0) {
      toast.success(
        'Duplicate PDF detected',
        `${dupNames.length} file(s) already exist — opened existing record(s). Enable "Re-run" to reprocess.`,
      )
    }
    if (!hasErrors) {
      onUploadSuccess()
      if (dupNames.length === 0) onClose() // stay open so the operator can act on duplicates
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

        {duplicates.length > 0 && (
          <div className="error-banner" role="status">
            Duplicate PDF detected: {duplicates.join(', ')} — opened existing record(s). Enable
            re-run below and press Start Processing to reprocess.
          </div>
        )}

        <div className="upload-form-options" style={{ gridTemplateColumns: '1fr' }}>
          <div className="upload-option">
            <label style={{ display: 'flex', gap: 8, alignItems: 'center' }}>
              <input
                type="checkbox"
                checked={rerunOnDuplicate}
                disabled={isUploading}
                onChange={(e) => toggleRerun(e.target.checked)}
              />
              Re-run automatically if identical PDF already exists
            </label>
            <span className="form-hint">
              {activeLlm ? (
                <>
                  Default model:{' '}
                  <b>
                    {activeLlm.provider} · {activeLlm.model}
                  </b>
                </>
              ) : (
                'Default model: server settings'
              )}
            </span>
          </div>

          <div className="upload-option">
            <label style={{ display: 'flex', gap: 8, alignItems: 'center' }}>
              <input
                type="checkbox"
                checked={overrideEnabled}
                disabled={isUploading}
                onChange={(e) => void enableOverride(e.target.checked)}
              />
              Override model for this upload
            </label>
            {overrideEnabled && overrideProvider && (
              <>
                <div style={{ display: 'grid', gridTemplateColumns: '1fr 2fr', gap: 8, marginTop: 8 }}>
                  <select
                    value={overrideProvider}
                    disabled={isUploading}
                    onChange={(e) => {
                      const p = e.target.value as LlmProvider
                      setOverrideProvider(p)
                      setOverrideModel(catalog?.models.find((m) => m.provider === p)?.model ?? '')
                    }}
                  >
                    {providerOptions.map((p) => (
                      <option key={p} value={p}>
                        {p}
                      </option>
                    ))}
                  </select>
                  {modelOptions.length > 0 ? (
                    <select
                      value={overrideModel}
                      disabled={isUploading}
                      onChange={(e) => setOverrideModel(e.target.value)}
                    >
                      {!modelOptions.some((m) => m.model === overrideModel) && overrideModel && (
                        <option value={overrideModel}>{overrideModel}</option>
                      )}
                      {modelOptions.map((m) => (
                        <option key={m.model} value={m.model}>
                          {m.display_name}
                        </option>
                      ))}
                    </select>
                  ) : (
                    <input
                      type="text"
                      value={overrideModel}
                      placeholder="model id"
                      disabled={isUploading}
                      onChange={(e) => setOverrideModel(e.target.value)}
                    />
                  )}
                </div>
                {processingMode === 'batch' && !BATCH_CAPABLE.includes(overrideProvider) && (
                  <span className="form-hint">
                    Batch API supports OpenAI, Anthropic and Google only — this upload will be
                    rejected. Switch to Standard Intake or pick a batch-capable provider.
                  </span>
                )}
              </>
            )}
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