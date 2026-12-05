// apps/web/src/lib/api.ts
import type {
  AnyResult,
  BootstrapResponse,
  BulkActionRequest,
  BulkActionResponse,
  DashboardSummary,
  DocumentDetail,
  DocumentRecord,
  ExportRecord,
  ExportRequest,
  HitlDecision,
  PagedAuditEvent,
  PagedDocumentRecord,
  PasswordChangeRequest,
  PipelineRun,
  ProviderCredentialCreate,
  ProviderCredentialView,
  RunSummary,
  SaveResultRequest,
  TokenResponse,
  UsageSummary,
  UserSettings,
  UserSettingsPatch,
  UserCreateRequest,
  UserProfile,
  UserUpdateRequest,
  ManualLinkRequest,
  RealignRequest,
  RealignResponse,
  Link,
} from './contracts'

import { useAuthStore } from './stores/authStore'

/** An optimistic-concurrency conflict: the server moved past our base version. */
export class VersionConflictError extends Error {
  public serverVersion: number | null
  constructor(serverVersion: number | null, message?: string) {
    super(message || 'Version conflict detected')
    this.name = 'VersionConflictError'
    this.serverVersion = serverVersion
  }
}

export interface ValidationIssue {
  path: string
  message: string
}

/** The edited payload violates the extraction schema — retrying the same bytes can never succeed. */
export class SchemaValidationError extends Error {
  public issues: ValidationIssue[]
  constructor(message: string, issues: ValidationIssue[]) {
    super(message)
    this.name = 'SchemaValidationError'
    this.issues = issues
  }
}

async function httpError(res: Response, fallback: string): Promise<Error> {
  try {
    const body = await res.json()
    if (body?.detail) {
      const detail = body.detail
      if (typeof detail === 'string') return new Error(detail)
      if (typeof detail?.message === 'string') return new Error(detail.message)
      return new Error(JSON.stringify(detail))
    }
  } catch { /* non-JSON body */ }
  return new Error(`${fallback} (${res.status} ${res.statusText})`)
}

function detailMessage(detail: unknown, fallback: string): string {
  if (typeof detail === 'string') return detail
  if (detail && typeof detail === 'object' && typeof (detail as { message?: unknown }).message === 'string') {
    return (detail as { message: string }).message
  }
  return fallback
}

function normalizeIssues(raw: unknown): ValidationIssue[] {
  if (!Array.isArray(raw)) return []
  const out: ValidationIssue[] = []
  for (const item of raw) {
    if (!item || typeof item !== 'object') continue
    const rec = item as { path?: unknown; loc?: unknown; message?: unknown; msg?: unknown }
    const path =
      typeof rec.path === 'string'
        ? rec.path
        : Array.isArray(rec.loc)
          ? '/' + rec.loc.map((p) => String(p)).join('/')
          : '/'
    const message =
      typeof rec.message === 'string' ? rec.message : typeof rec.msg === 'string' ? rec.msg : 'Invalid value'
    out.push({ path, message })
  }
  return out
}

let bootstrapPromise: Promise<BootstrapResponse> | null = null
/** Cached bootstrap for read-only consumers (workspace, graph). Settings refetches fresh. */

let bearerToken: string | null = null

export function setAccessToken(token: string | null): void {
  bearerToken = token
}

export function resetBootstrapCache(): void {
  bootstrapPromise = null
}

async function apiFetch(input: RequestInfo | URL, init: RequestInit = {}): Promise<Response> {
  const headers = new Headers(init.headers)
  if (bearerToken && !headers.has('Authorization')) {
    headers.set('Authorization', `Bearer ${bearerToken}`)
  }
  const res = await fetch(input, {
    ...init,
    headers,
    credentials: 'include',
  })
  const url = typeof input === 'string' ? input : input.toString()
  if (res.status === 401 && !url.includes('/api/v1/auth/login')) {
    bearerToken = null
    bootstrapPromise = null
    useAuthStore.getState().clearAuth()
  }
  return res
}

export function getBootstrapCached(): Promise<BootstrapResponse> {
  bootstrapPromise ??= getBootstrap()
  return bootstrapPromise
}

export async function getBootstrap(): Promise<BootstrapResponse> {
  const res = await apiFetch('/api/v1/bootstrap')
  if (!res.ok) throw await httpError(res, 'Bootstrap failed')
  return res.json()
}

export async function getDashboardSummary(): Promise<DashboardSummary> {
  const res = await apiFetch('/api/v1/dashboard')
  if (!res.ok) throw await httpError(res, 'Dashboard failed')
  return res.json()
}

export async function getUsageSummary(): Promise<UsageSummary> {
  const res = await apiFetch('/api/v1/usage')
  if (!res.ok) throw await httpError(res, 'Usage summary failed')
  return res.json()
}

export async function listAuditEvents(): Promise<PagedAuditEvent> {
  const res = await apiFetch('/api/v1/audit')
  if (!res.ok) throw await httpError(res, 'Audit event failed')
  return res.json()
}

export async function listDocuments(query: {
  status?: string[]
  document_type?: string
  limit?: number
  offset?: number
} = {}): Promise<PagedDocumentRecord> {
  const params = new URLSearchParams()
  if (query.status) for (const s of query.status) params.append('status', s)
  if (query.document_type) params.append('document_type', query.document_type)
  if (query.limit) params.append('limit', String(query.limit))
  if (query.offset) params.append('offset', String(query.offset))
  const res = await apiFetch(`/api/v1/documents?${params.toString()}`)
  if (!res.ok) throw await httpError(res, 'Failed to list documents')
  return res.json()
}

export async function uploadDocument(
  file: File,
  requestedType: string = 'auto',
  priority: number = 0,
  processingMode: 'realtime' | 'batch' = 'realtime',
  options?: { onDuplicate?: 'dedupe' | 'rerun'; provider?: string; model?: string; batchId?: string },
): Promise<DocumentRecord> {
  const formData = new FormData()
  formData.append('file', file)
  formData.append('requested_type', requestedType)
  formData.append('priority', String(priority))
  formData.append('processing_mode', processingMode)
  if (options?.onDuplicate) formData.append('on_duplicate', options.onDuplicate)
  if (options?.provider && options?.model) {
    formData.append('provider', options.provider)
    formData.append('model', options.model)
  }
  if (options?.batchId) formData.append('batch_id', options.batchId)
  const res = await apiFetch('/api/v1/documents', { method: 'POST', body: formData })
  if (!res.ok) throw await httpError(res, 'Upload failed')
  return res.json()
}

export async function executeBulkAction(req: BulkActionRequest): Promise<BulkActionResponse> {
  const res = await apiFetch('/api/v1/documents/bulk', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(req),
  })
  if (!res.ok) throw await httpError(res, 'Bulk action failed')
  return res.json()
}

export async function getDocumentDetail(documentId: string): Promise<DocumentDetail> {
  const res = await apiFetch(`/api/v1/documents/${documentId}`)
  if (!res.ok) throw await httpError(res, 'Failed to load document')
  return res.json()
}

export async function getDocumentResult(documentId: string, version?: number): Promise<AnyResult> {
  const url = version
    ? `/api/v1/documents/${documentId}/result?version=${version}`
    : `/api/v1/documents/${documentId}/result`
  const res = await apiFetch(url)
  if (!res.ok) throw await httpError(res, 'Failed to load result')
  return res.json()
}

export async function saveDocumentResult(
  documentId: string,
  request: SaveResultRequest,
): Promise<AnyResult> {
  const res = await apiFetch(`/api/v1/documents/${documentId}/result`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(request),
  })
  if (res.ok) return res.json()

  const body = await res.json().catch(() => null)
  const detail = body?.detail
  const code = detail && typeof detail === 'object' ? (detail as { code?: unknown }).code : undefined

  if (res.status === 409) {
    const message = detailMessage(detail, 'The server rejected this save.')
    // Structured conflict, or legacy string conflict — only these open the conflict dialog.
    if (code === 'version_conflict' || (code === undefined && /version conflict/i.test(message))) {
      const serverVersion =
        detail && typeof detail === 'object' && typeof (detail as { server_version?: unknown }).server_version === 'number'
          ? (detail as { server_version: number }).server_version
          : null
      throw new VersionConflictError(serverVersion, message)
    }
    // Any other 409 (illegal transition, missing result, legacy validation-as-409)
    // is a plain rejection — never a version conflict.
    throw new Error(message)
  }

  if (res.status === 422) {
    if (code === 'schema_invalid') {
      throw new SchemaValidationError(
        detailMessage(detail, 'Edited JSON failed schema validation.'),
        normalizeIssues((detail as { errors?: unknown }).errors),
      )
    }
    if (Array.isArray(detail)) {
      throw new SchemaValidationError('The request failed validation.', normalizeIssues(detail))
    }
    throw new Error(detailMessage(detail, `Save failed (${res.status})`))
  }

  throw new Error(detailMessage(detail, `Save failed (${res.status} ${res.statusText})`))
}

export async function resumeRun(runId: string, decision: HitlDecision): Promise<{ status: string }> {
  const res = await apiFetch(`/api/v1/runs/${runId}/resume`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(decision),
  })
  if (!res.ok) throw await httpError(res, 'Failed to resume run')
  return res.json()
}

export async function getPipelineRun(runId: string): Promise<PipelineRun> {
  const res = await apiFetch(`/api/v1/runs/${runId}`)
  if (!res.ok) throw await httpError(res, 'Failed to load run')
  return res.json()
}

export async function getDocumentRuns(documentId: string): Promise<RunSummary[]> {
  const res = await apiFetch(`/api/v1/documents/${documentId}/runs`)
  if (!res.ok) throw await httpError(res, 'Failed to load run history')
  return res.json()
}

export interface RunReasoning {
  run_id: string
  model: string
  reasoning: string | null
  latency_ms: number
  tokens_in: number
  tokens_out: number
  tokens_reasoning?: number
  cost_usd: number | null
}

export async function getRunReasoning(runId: string): Promise<RunReasoning | null> {
  const res = await apiFetch(`/api/v1/runs/${runId}/reasoning`)
  if (res.status === 404) return null
  if (!res.ok) throw await httpError(res, 'Failed to load reasoning trace')
  return res.json()
}

export async function getUserSettings(): Promise<UserSettings> {
  const res = await apiFetch('/api/v1/settings')
  if (!res.ok) throw await httpError(res, 'Failed to fetch settings')
  return res.json()
}

export async function patchUserSettings(patch: UserSettingsPatch): Promise<UserSettings> {
  const res = await apiFetch('/api/v1/settings', {
    method: 'PATCH',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(patch),
  })
  if (!res.ok) throw await httpError(res, 'Failed to update settings')
  return res.json()
}

export async function listCredentials(): Promise<ProviderCredentialView[]> {
  const res = await apiFetch('/api/v1/settings/credentials')
  if (!res.ok) throw await httpError(res, 'Failed to fetch credentials')
  return res.json()
}

export async function createCredential(cred: ProviderCredentialCreate): Promise<ProviderCredentialView> {
  const res = await apiFetch('/api/v1/settings/credentials', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(cred),
  })
  if (!res.ok) throw await httpError(res, 'Failed to create credential')
  return res.json()
}

export async function deleteCredential(credentialId: string): Promise<void> {
  const res = await apiFetch(`/api/v1/settings/credentials/${credentialId}`, { method: 'DELETE' })
  if (!res.ok) throw await httpError(res, 'Failed to delete credential')
}

export async function requestExport(
  documentId: string,
  request: Omit<ExportRequest, 'document_id'>,
): Promise<ExportRecord> {
  const res = await apiFetch(`/api/v1/documents/${documentId}/export`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ document_id: documentId, ...request }),
  })
  if (!res.ok) throw await httpError(res, 'Export failed')
  return res.json()
}

export function getExportDownloadUrl(exportId: string): string {
  return `/api/v1/exports/${exportId}/download`
}

export async function realignDocumentField(
  documentId: string,
  req: RealignRequest,
): Promise<RealignResponse> {
  const res = await apiFetch(`/api/v1/documents/${documentId}/realign`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(req),
  })
  if (!res.ok) throw await httpError(res, 'Realignment failed')
  return res.json()
}

export async function createManualLink(
  documentId: string,
  req: ManualLinkRequest,
): Promise<Link> {
  const res = await apiFetch(`/api/v1/documents/${documentId}/manual-link`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(req),
  })
  if (!res.ok) throw await httpError(res, 'Manual link failed')
  return res.json()
}

export async function login(email: string, password: string): Promise<TokenResponse> {
  const res = await apiFetch('/api/v1/auth/login', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ email, password }),
  })
  if (!res.ok) throw await httpError(res, 'Sign in failed')
  const data = (await res.json()) as TokenResponse
  setAccessToken(data.access_token)
  resetBootstrapCache()
  return data
}

export async function logout(): Promise<void> {
  try {
    await apiFetch('/api/v1/auth/logout', { method: 'POST' })
  } finally {
    setAccessToken(null)
    resetBootstrapCache()
    useAuthStore.getState().clearAuth()
  }
}

export async function changePassword(req: PasswordChangeRequest): Promise<void> {
  const res = await apiFetch('/api/v1/auth/change-password', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(req),
  })
  if (!res.ok) throw await httpError(res, 'Password change failed')
}

export async function listUsers(): Promise<UserProfile[]> {
  const res = await apiFetch('/api/v1/users')
  if (!res.ok) throw await httpError(res, 'Failed to list users')
  return res.json()
}

export async function createUser(req: UserCreateRequest): Promise<UserProfile> {
  const res = await apiFetch('/api/v1/users', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(req),
  })
  if (!res.ok) throw await httpError(res, 'Failed to create user')
  return res.json()
}

export async function updateUser(userId: string, req: UserUpdateRequest): Promise<UserProfile> {
  const res = await apiFetch(`/api/v1/users/${userId}`, {
    method: 'PATCH',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(req),
  })
  if (!res.ok) throw await httpError(res, 'Failed to update user')
  return res.json()
}