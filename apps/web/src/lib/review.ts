// apps/web/src/lib/review.ts
// TypeScript mirror of packages/core/src/fidp_core/review.py. Parity is enforced by
// review.parity.test.ts against a golden fixture generated from the Python implementation.
import type { AnyResult, HitlPolicy } from './contracts'

export type ReviewReason = 'low_confidence' | 'unlinked' | 'ambiguous' | 'fuzzy' | 'failed_check' | 'always_review'
export interface ReviewItem { pointer: string; node_id: string | null; reasons: ReviewReason[] }
export type ReviewInput = Pick<AnyResult, 'field_meta' | 'node_ids' | 'provenance' | 'validation'>

/** '*' matches exactly one path segment: '/transactions/*\/balance' matches '/transactions/3/balance'. */
export function pointerMatches(pattern: string, pointer: string): boolean {
  const a = pattern.split('/'), b = pointer.split('/')
  return a.length === b.length && a.every((seg, i) => seg === '*' ? (b[i] ?? '') !== '' : seg === b[i])
}

export function thresholdFor(policy: HitlPolicy, pointer: string): number {
  for (const [pat, thr] of Object.entries(policy.per_field_thresholds ?? {})) {
    if (pointerMatches(pat, pointer)) return thr
  }
  return policy.confidence_threshold ?? 0.85
}

const settled = (state: string | undefined) => state === 'confirmed' || state === 'edited'

export function computeReviewItems(result: ReviewInput, policy: HitlPolicy): ReviewItem[] {
  const reasons = new Map<string, Set<ReviewReason>>()
  const add = (ptr: string, why: ReviewReason) => {
    const set = reasons.get(ptr) ?? new Set<ReviewReason>()
    set.add(why)
    reasons.set(ptr, set)
  }

  const fieldMeta = result.field_meta ?? {}
  const links = result.provenance?.links ?? {}
  const nodeIds = result.node_ids ?? {}
  const alwaysReview = policy.always_review ?? []

  for (const [ptr, meta] of Object.entries(fieldMeta)) {
    if (settled(meta.review_state)) continue
    if (meta.confidence != null && meta.confidence < thresholdFor(policy, ptr)) {
      add(ptr, 'low_confidence')
    }
    const status = links[ptr]?.status ?? 'unlinked'
    if (status === 'unlinked' && policy.review_unlinked) add(ptr, 'unlinked')
    else if (status === 'ambiguous' && policy.review_ambiguous) add(ptr, 'ambiguous')
    else if (status === 'fuzzy' && policy.review_fuzzy) add(ptr, 'fuzzy')
    if (alwaysReview.some(p => pointerMatches(p, ptr))) add(ptr, 'always_review')
  }

  if (policy.review_failed_checks) {
    const checks = result.validation?.checks ?? []
    for (const check of checks) {
      if (check.status === 'failed') {
        for (const ptr of check.pointers ?? []) {
          if (settled(fieldMeta[ptr]?.review_state)) continue
          add(ptr, 'failed_check')
        }
      }
    }
  }

  return [...reasons.keys()].sort().map(ptr => ({
    pointer: ptr,
    node_id: nodeIds[ptr] ?? null,
    reasons: [...reasons.get(ptr)!].sort(),
  }))
}

export function summarize(items: ReviewItem[]) {
  const n = (r: ReviewReason) => items.filter(i => i.reasons.includes(r)).length
  return {
    pending: items.length,
    low_confidence: n('low_confidence'),
    ambiguous: n('ambiguous'),
    fuzzy: n('fuzzy'),
    unlinked: n('unlinked'),
    failed_checks: n('failed_check'),
    always_review: n('always_review'),
  }
}