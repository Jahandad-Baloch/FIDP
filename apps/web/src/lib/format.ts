// apps/web/src/lib/format.ts

export const tailId = (id: string, n = 8): string => (id.length > n ? id.slice(-n) : id)

export const fmtKB = (bytes: number): string => `${Math.max(1, Math.round(bytes / 1024))} KB`

export const fmtWhen = (iso?: string | null): string =>
  iso
    ? new Date(iso).toLocaleString(undefined, {
        month: 'short', day: 'numeric', hour: '2-digit', minute: '2-digit',
      })
    : '—'

export const fmtWhenFull = (iso?: string | null): string =>
  iso ? new Date(iso).toLocaleString() : '—'

export const fmtMs = (ms?: number | null): string =>
  ms == null ? '—' : ms >= 1000 ? `${(ms / 1000).toFixed(2)}s` : `${Math.round(ms)}ms`

export const fmtCost = (cost?: number | null): string =>
  cost == null ? 'N/A' : `$${cost.toFixed(4)}`

export const fmtNum = (n?: number | null): string => (n ?? 0).toLocaleString()

export const escapeRegExp = (s: string): string => s.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')