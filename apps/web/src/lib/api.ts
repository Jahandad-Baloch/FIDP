// apps/web/src/lib/api.ts
import type { AnyResult, DocumentDetail, HitlDecision, SaveResultRequest } from './contracts'

export class VersionConflictError extends Error {
  public serverVersion: number

  constructor(serverVersion: number) {
    super('Version Conflict Detected')
    this.name = 'VersionConflictError'
    this.serverVersion = serverVersion
  }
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