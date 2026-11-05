// apps/web/src/lib/api.ts
import type {
  AnyResult,
  BootstrapResponse,
  BulkActionRequest,
  BulkActionResponse,
  DocumentDetail,
  DocumentRecord,
  ExportRecord,
  ExportRequest,
  HitlDecision,
  PagedDocumentRecord,
  ProviderCredentialCreate,
  ProviderCredentialView,
  SaveResultRequest,
  UserSettings,
  UserSettingsPatch,
  ManualLinkRequest,
  RealignRequest,
  RealignResponse,
  Link,
} from './contracts'

export class VersionConflictError extends Error {
  public serverVersion: number

  constructor(serverVersion: number) {
    super('Version Conflict Detected')
    this.name = 'VersionConflictError'
    this.serverVersion = serverVersion
  }
}

export async function getBootstrap(): Promise<BootstrapResponse> {
  const res = await fetch('/api/v1/bootstrap')
  if (!res.ok) throw new Error(`Bootstrap failed: ${res.statusText}`)
  return res.json()
}

export async function listDocuments(query: {
  status?: string[]
  document_type?: string
  limit?: number
  offset?: number
} = {}): Promise<PagedDocumentRecord> {
  const params = new URLSearchParams()
  if (query.status && query.status.length > 0) {
    for (const s of query.status) params.append('status', s)
  }
  if (query.document_type) params.append('document_type', query.document_type)
  if (query.limit) params.append('limit', String(query.limit))
  if (query.offset) params.append('offset', String(query.offset))

  const res = await fetch(`/api/v1/documents?${params.toString()}`)
  if (!res.ok) throw new Error(`Failed to list documents: ${res.statusText}`)
  return res.json()
}

export async function uploadDocument(
  file: File,
  requestedType: string = 'auto',
  priority: number = 0
): Promise<DocumentRecord> {
  const formData = new FormData()
  formData.append('file', file)
  formData.append('requested_type', requestedType)
  formData.append('priority', String(priority))

  const res = await fetch('/api/v1/documents', {
    method: 'POST',
    body: formData,
  })
  if (!res.ok) {
    const errText = await res.text()
    throw new Error(`Upload failed: ${errText || res.statusText}`)
  }
  return res.json()
}

export async function executeBulkAction(req: BulkActionRequest): Promise<BulkActionResponse> {
  const res = await fetch('/api/v1/documents/bulk', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(req),
  })
  if (!res.ok) throw new Error(`Bulk action failed: ${res.statusText}`)
  return res.json()
}

export async function getDocumentDetail(documentId: string): Promise<DocumentDetail> {
  const res = await fetch(`/api/v1/documents/${documentId}`)
  if (!res.ok) throw new Error(`Failed to load document: ${res.statusText}`)
  return res.json()
}

export async function getDocumentResult(documentId: string, version?: number): Promise<AnyResult> {
  const url = version
    ? `/api/v1/documents/${documentId}/result?version=${version}`
    : `/api/v1/documents/${documentId}/result`
  const res = await fetch(url)
  if (!res.ok) throw new Error(`Failed to load result: ${res.statusText}`)
  return res.json()
}

export async function saveDocumentResult(
  documentId: string,
  request: SaveResultRequest
): Promise<AnyResult> {
  const res = await fetch(`/api/v1/documents/${documentId}/result`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(request),
  })

  if (res.status === 409) {
    throw new VersionConflictError(request.base_version)
  }
  if (!res.ok) {
    throw new Error(`Save failed: ${res.statusText}`)
  }
  return res.json()
}

export async function resumeRun(runId: string, decision: HitlDecision): Promise<{ status: string }> {
  const res = await fetch(`/api/v1/runs/${runId}/resume`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(decision),
  })
  if (!res.ok) throw new Error(`Failed to resume run: ${res.statusText}`)
  return res.json()
}

export async function getUserSettings(): Promise<UserSettings> {
  const res = await fetch('/api/v1/settings')
  if (!res.ok) throw new Error(`Failed to fetch settings: ${res.statusText}`)
  return res.json()
}

export async function patchUserSettings(patch: UserSettingsPatch): Promise<UserSettings> {
  const res = await fetch('/api/v1/settings', {
    method: 'PATCH',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(patch),
  })
  if (!res.ok) throw new Error(`Failed to update settings: ${res.statusText}`)
  return res.json()
}

export async function listCredentials(): Promise<ProviderCredentialView[]> {
  const res = await fetch('/api/v1/settings/credentials')
  if (!res.ok) throw new Error(`Failed to fetch credentials: ${res.statusText}`)
  return res.json()
}

export async function createCredential(cred: ProviderCredentialCreate): Promise<ProviderCredentialView> {
  const res = await fetch('/api/v1/settings/credentials', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(cred),
  })
  if (!res.ok) {
    const err = await res.json().catch(() => ({}))
    throw new Error(err.detail || `Failed to create credential: ${res.statusText}`)
  }
  return res.json()
}

export async function deleteCredential(credentialId: string): Promise<void> {
  const res = await fetch(`/api/v1/settings/credentials/${credentialId}`, {
    method: 'DELETE',
  })
  if (!res.ok) throw new Error(`Failed to delete credential: ${res.statusText}`)
}

export async function requestExport(
  documentId: string,
  request: Omit<ExportRequest, 'document_id'>
): Promise<ExportRecord> {
  const res = await fetch(`/api/v1/documents/${documentId}/export`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({
      document_id: documentId,
      ...request,
    }),
  })
  if (!res.ok) {
    const err = await res.json().catch(() => ({}))
    throw new Error(err.detail || `Export failed: ${res.statusText}`)
  }
  return res.json()
}

export function getExportDownloadUrl(exportId: string): string {
  return `/api/v1/exports/${exportId}/download`
}


export async function realignDocumentField(
  documentId: string,
  req: RealignRequest
): Promise<RealignResponse> {
  const res = await fetch(`/api/v1/documents/${documentId}/realign`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(req),
  })
  if (!res.ok) throw new Error(`Realignment failed: ${res.statusText}`)
  return res.json()
}

export async function createManualLink(
  documentId: string,
  req: ManualLinkRequest
): Promise<Link> {
  const res = await fetch(`/api/v1/documents/${documentId}/manual-link`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(req),
  })
  if (!res.ok) throw new Error(`Manual link failed: ${res.statusText}`)
  return res.json()
}