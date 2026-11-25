// apps/web/src/lib/stores/draftStore.ts
import { create } from 'zustand'
import { realignDocumentField } from '../api'
import type {
  AnyResult,
  Correction,
  FieldMeta,
  Link,
  ProvenanceMap,
} from '../contracts'
import { remapPointers, remapRecord, type ArrayOp } from '../rekey'
import type { EditorDraft, Rect, UndoEntry } from '../types'
import { useAuthStore } from './authStore'

interface DraftStore extends EditorDraft {
  documentId: string | null
  fieldMeta: Record<string, FieldMeta>
  nodeIds: Record<string, string>
  provenance: ProvenanceMap | null
  originalResult: AnyResult | null

  // Actions
  initDraft: (result: AnyResult) => void
  setWorkingJsonText: (jsonText: string) => void
  updateValue: (pointer: string, nextValue: unknown, reason?: string) => void
  triggerRealignment: (pointer: string, nextValue: unknown) => Promise<void>
  mutateArray: (op: ArrayOp) => void
  confirmField: (pointer: string) => void
  resolveAmbiguity: (pointer: string, candidateIndex: number) => void
  applyManualLink: (pointer: string, wordIds: string[], page: number, rects?: Rect[]) => void
  undoAction: () => void
  redoAction: () => void
  resetDraft: () => void
}

function getByPointer(obj: any, pointer: string): any {
  if (!pointer || pointer === '/') return obj
  const parts = pointer.split('/').slice(1)
  let cur = obj
  for (const part of parts) {
    const key = part.replace(/~1/g, '/').replace(/~0/g, '~')
    if (cur == null) return undefined
    cur = cur[key]
  }
  return cur
}

function setByPointer(obj: any, pointer: string, value: unknown): any {
  const root = JSON.parse(JSON.stringify(obj))
  const parts = pointer.split('/').slice(1)
  let cur = root
  for (let i = 0; i < parts.length - 1; i++) {
    const key = parts[i]!.replace(/~1/g, '/').replace(/~0/g, '~')
    if (cur[key] == null) {
      cur[key] = /^\d+$/.test(parts[i + 1]!) ? [] : {}
    }
    cur = cur[key]
  }
  const lastKey = parts[parts.length - 1]!.replace(/~1/g, '/').replace(/~0/g, '~')
  cur[lastKey] = value
  return root
}

// Key debounce timers by pointer so rapid multi-field edits are never dropped
const realignDebounceTimers = new Map<string, ReturnType<typeof setTimeout>>()

/** Traverses nested JSON objects and returns map of { pointer: stringifiedValue }. */
function extractLeafValues(obj: unknown, base = ''): Map<string, string> {
  const leaves = new Map<string, string>()
  if (obj === null || obj === undefined || typeof obj !== 'object') {
    leaves.set(base, String(obj))
    return leaves
  }
  if (Array.isArray(obj)) {
    obj.forEach((v, idx) => {
      const childLeaves = extractLeafValues(v, `${base}/${idx}`)
      childLeaves.forEach((val, k) => leaves.set(k, val))
    })
    return leaves
  }
  Object.entries(obj as Record<string, unknown>).forEach(([k, v]) => {
    const escaped = k.replace(/~/g, '~0').replace(/\//g, '~1')
    const childLeaves = extractLeafValues(v, `${base}/${escaped}`)
    childLeaves.forEach((val, leafKey) => leaves.set(leafKey, val))
  })
  return leaves
}

const newCorrectionId = () => `c_${Date.now()}_${Math.random().toString(36).slice(2, 7)}`
const newNodeId = () =>
  `n_${(Math.random().toString(16).slice(2) + Math.random().toString(16).slice(2) + '00000000').slice(0, 10)}`

/**
 * One correction per field per draft session.
 *
 * Corrections are append-only rows with globally unique ids. Typing a value
 * character-by-character must not emit one row per keystroke, and corrections
 * inherited from the loaded version must never be rewritten — they are already
 * persisted. The first edit of a field records the original value; later edits of
 * the same field update that session entry's `new` value in place.
 */
function upsertCorrection(
  list: Correction[],
  persistedIds: Set<string>,
  pointer: string,
  nodeId: string,
  oldValue: unknown,
  newValue: unknown,
  reason: string,
): Correction[] {
  const next = [...list]
  for (let i = next.length - 1; i >= 0; i--) {
    const c = next[i]!
    if (c.pointer === pointer && !persistedIds.has(c.id)) {
      next[i] = { ...c, node_id: nodeId, new: newValue, at: new Date().toISOString() }
      return next
    }
  }
  next.push({
    id: newCorrectionId(),
    pointer,
    node_id: nodeId,
    op: 'replace',
    old: oldValue,
    new: newValue,
    user_id: useAuthStore.getState().user?.user_id ?? 'usr_admin_default',
    at: new Date().toISOString(),
    reason,
  })
  return next
}

export const useDraftStore = create<DraftStore>((set, get) => ({
  documentId: null,
  baseVersion: 1,
  workingJson: {},
  dirtyPointers: [],
  undo: [],
  redo: [],
  schemaErrors: [],
  alignmentPending: [],
  corrections: [],
  fieldMeta: {},
  nodeIds: {},
  provenance: null,
  originalResult: null,

  initDraft: (result: AnyResult) => {
    set({
      documentId: result.document_id,
      baseVersion: result.version,
      workingJson: JSON.parse(JSON.stringify(result.extraction)),
      dirtyPointers: [],
      undo: [],
      redo: [],
      schemaErrors: [],
      alignmentPending: [],
      corrections: [...(result.corrections ?? [])],
      fieldMeta: { ...(result.field_meta ?? {}) },
      nodeIds: { ...(result.node_ids ?? {}) },
      provenance: result.provenance ? JSON.parse(JSON.stringify(result.provenance)) : null,
      originalResult: result,
    })
  },

  // Detect direct edits in Monaco, record one correction per field, and re-align
  setWorkingJsonText: (jsonText: string) => {
    try {
      const parsed = JSON.parse(jsonText)
      const state = get()
      const oldLeaves = extractLeafValues(state.workingJson)
      const newLeaves = extractLeafValues(parsed)

      const changedPointers: string[] = []
      const nextFieldMeta = { ...state.fieldMeta }
      const nextNodeIds = { ...state.nodeIds }
      const persistedIds = new Set((state.originalResult?.corrections ?? []).map((c) => c.id))
      let nextCorrections = state.corrections

      newLeaves.forEach((nextVal, ptr) => {
        const prevVal = oldLeaves.get(ptr)
        if (prevVal !== undefined && prevVal !== nextVal) {
          changedPointers.push(ptr)
          const nodeId = nextNodeIds[ptr] || newNodeId()
          nextNodeIds[ptr] = nodeId
          nextCorrections = upsertCorrection(
            nextCorrections,
            persistedIds,
            ptr,
            nodeId,
            prevVal,
            nextVal,
            'Monaco editor direct JSON edit',
          )
          nextFieldMeta[ptr] = {
            ...(nextFieldMeta[ptr] || { node_id: nodeId }),
            review_state: 'edited',
            source: 'manual',
            confidence: 1.0,
          }
        }
      })

      set({
        workingJson: parsed,
        fieldMeta: nextFieldMeta,
        nodeIds: nextNodeIds,
        dirtyPointers: Array.from(new Set([...state.dirtyPointers, ...changedPointers])),
        alignmentPending: Array.from(new Set([...state.alignmentPending, ...changedPointers])),
        corrections: nextCorrections,
      })

      // Trigger debounced realignment for changed fields
      changedPointers.forEach((ptr) => {
        const existingTimer = realignDebounceTimers.get(ptr)
        if (existingTimer) clearTimeout(existingTimer)
        const timer = setTimeout(() => {
          realignDebounceTimers.delete(ptr)
          const leafVal = getByPointer(parsed, ptr)
          get().triggerRealignment(ptr, leafVal)
        }, 400)
        realignDebounceTimers.set(ptr, timer)
      })
    } catch {
      // Keep working text even if temporarily malformed during typing
    }
  },

  updateValue: (pointer: string, nextValue: unknown, reason?: string) => {
    const state = get()
    const prevValue = getByPointer(state.workingJson, pointer)
    if (prevValue === nextValue) return

    const nextJson = setByPointer(state.workingJson, pointer, nextValue)
    const nodeId = state.nodeIds[pointer] || newNodeId()
    const persistedIds = new Set((state.originalResult?.corrections ?? []).map((c) => c.id))
    const nextCorrections = upsertCorrection(
      state.corrections,
      persistedIds,
      pointer,
      nodeId,
      prevValue,
      nextValue,
      reason || 'Reviewer manual edit',
    )

    const undoEntry: UndoEntry = {
      id: newCorrectionId(),
      label: `Edit ${pointer}`,
      patch: [{ op: 'replace', path: pointer, value: nextValue }],
      inverse: [{ op: 'replace', path: pointer, value: prevValue }],
      at: Date.now(),
    }

    const updatedMeta: FieldMeta = {
      ...(state.fieldMeta[pointer] || { node_id: nodeId }),
      review_state: 'edited',
      source: 'manual',
      confidence: 1.0,
    }

    set({
      workingJson: nextJson,
      dirtyPointers: Array.from(new Set([...state.dirtyPointers, pointer])),
      alignmentPending: Array.from(new Set([...state.alignmentPending, pointer])),
      corrections: nextCorrections,
      fieldMeta: { ...state.fieldMeta, [pointer]: updatedMeta },
      nodeIds: { ...state.nodeIds, [pointer]: nodeId },
      undo: [...state.undo, undoEntry],
      redo: [],
    })

    const existingTimer = realignDebounceTimers.get(pointer)
    if (existingTimer) clearTimeout(existingTimer)
    const timer = setTimeout(() => {
      realignDebounceTimers.delete(pointer)
      get().triggerRealignment(pointer, nextValue)
    }, 350)
    realignDebounceTimers.set(pointer, timer)
  },

  triggerRealignment: async (pointer: string, nextValue: unknown) => {
    const state = get()
    if (!state.documentId) return
    const prevLink = state.provenance?.links?.[pointer] ?? null
    try {
      const res = await realignDocumentField(state.documentId, {
        pointer,
        value: nextValue,
        prev_link: prevLink,
      })
      if (res && res.link) {
        set((curr) => {
          const canonicalNodeId = curr.nodeIds[pointer] || res.link.node_id
          const syncedLink: Link = { ...res.link, node_id: canonicalNodeId }
          const existingMeta = curr.fieldMeta[pointer]
          return {
            nodeIds: {
              ...curr.nodeIds,
              [pointer]: canonicalNodeId,
            },
            fieldMeta: existingMeta
              ? {
                  ...curr.fieldMeta,
                  [pointer]: { ...existingMeta, node_id: canonicalNodeId },
                }
              : curr.fieldMeta,
            provenance: {
              ...(curr.provenance || {}),
              links: {
                ...(curr.provenance?.links || {}),
                [pointer]: syncedLink,
              },
            },
            alignmentPending: curr.alignmentPending.filter((p) => p !== pointer),
          }
        })
      }
    } catch (err) {
      console.warn(`Dynamic realignment skipped for ${pointer}:`, err)
    }
  },

  applyManualLink: (pointer: string, wordIds: string[], page: number, rects: Rect[] = []) => {
    const state = get()
    const nodeId = state.nodeIds[pointer] || newNodeId()

    // Ensure non-empty rects satisfy the Pydantic Link contract and render SVG highlights
    const safeRects: Rect[] = rects.length > 0 ? rects : [[0, 0, 10, 10]]
    const manualLink: Link = {
      node_id: nodeId,
      status: 'manual',
      confidence: 1.0,
      method: 'manual',
      spans: [{ page, word_ids: wordIds, rects: safeRects }],
    }

    set({
      provenance: {
        ...(state.provenance || {}),
        links: {
          ...(state.provenance?.links || {}),
          [pointer]: manualLink,
        },
      },
      nodeIds: { ...state.nodeIds, [pointer]: nodeId },
      fieldMeta: {
        ...state.fieldMeta,
        [pointer]: {
          ...(state.fieldMeta[pointer] || { node_id: nodeId }),
          review_state: 'confirmed',
          source: 'manual',
          confidence: 1.0,
        },
      },
    })
  },

  mutateArray: (op: ArrayOp) => {
    const state = get()
    const targetArr = getByPointer(state.workingJson, op.array)
    if (!Array.isArray(targetArr)) return

    const nextArr = [...targetArr]
    if (op.kind === 'remove') {
      nextArr.splice(op.index, 1)
    } else if (op.kind === 'insert') {
      nextArr.splice(op.index, 0, {})
    } else if (op.kind === 'move') {
      const [item] = nextArr.splice(op.from, 1)
      if (item !== undefined) nextArr.splice(op.to, 0, item)
    }

    const nextJson = setByPointer(state.workingJson, op.array, nextArr)
    const remappedMeta = remapRecord(state.fieldMeta, op)
    const remappedNodeIds = remapRecord(state.nodeIds, op)
    const remappedDirty = remapPointers(state.dirtyPointers, op)
    const remappedPending = remapPointers(state.alignmentPending, op)

    let remappedProv = state.provenance
    if (state.provenance?.links) {
      remappedProv = {
        ...state.provenance,
        links: remapRecord(state.provenance.links, op),
      }
    }

    set({
      workingJson: nextJson,
      fieldMeta: remappedMeta,
      nodeIds: remappedNodeIds,
      dirtyPointers: remappedDirty,
      alignmentPending: remappedPending,
      provenance: remappedProv,
      undo: [
        ...state.undo,
        {
          id: `arr_${Date.now()}`,
          label: `Array ${op.kind} on ${op.array}`,
          patch: [],
          inverse: [],
          at: Date.now(),
        },
      ],
      redo: [],
    })
  },

  confirmField: (pointer: string) => {
    const state = get()
    const meta = state.fieldMeta[pointer]
    const nodeId = state.nodeIds[pointer] || meta?.node_id || newNodeId()
    set({
      fieldMeta: {
        ...state.fieldMeta,
        [pointer]: {
          ...(meta || { node_id: nodeId }),
          node_id: nodeId,
          review_state: 'confirmed',
        },
      },
      nodeIds: { ...state.nodeIds, [pointer]: nodeId },
    })
  },

  resolveAmbiguity: (pointer: string, candidateIndex: number) => {
    const state = get()
    const link = state.provenance?.links?.[pointer]
    if (!link || link.status !== 'ambiguous' || !link.candidates?.[candidateIndex]) return
    const chosen = link.candidates[candidateIndex]!
    const updatedLink: Link = {
      ...link,
      status: 'fuzzy',
      confidence: chosen.score ?? 0.85,
      spans: chosen.spans,
      candidates: [],
      note: `Resolved ambiguous candidate index ${candidateIndex}`,
    }
    set({
      provenance: {
        ...state.provenance!,
        links: {
          ...state.provenance!.links,
          [pointer]: updatedLink,
        },
      },
    })
  },

  undoAction: () => {
    const state = get()
    if (state.undo.length === 0) return
    const entry = state.undo[state.undo.length - 1]!
    let nextJson = state.workingJson
    for (const inv of entry.inverse) {
      if (inv.op === 'replace') {
        nextJson = setByPointer(nextJson, inv.path, inv.value)
      }
    }
    set({
      workingJson: nextJson,
      undo: state.undo.slice(0, -1),
      redo: [...state.redo, entry],
    })
  },

  redoAction: () => {
    const state = get()
    if (state.redo.length === 0) return
    const entry = state.redo[state.redo.length - 1]!
    let nextJson = state.workingJson
    for (const p of entry.patch) {
      if (p.op === 'replace') {
        nextJson = setByPointer(nextJson, p.path, p.value)
      }
    }
    set({
      workingJson: nextJson,
      undo: [...state.undo, entry],
      redo: state.redo.slice(0, -1),
    })
  },

  resetDraft: () => {
    const original = get().originalResult
    if (original) get().initDraft(original)
  },
}))