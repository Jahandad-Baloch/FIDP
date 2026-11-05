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

let realignDebounceTimer: ReturnType<typeof setTimeout> | null = null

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

  setWorkingJsonText: (jsonText: string) => {
    try {
      const parsed = JSON.parse(jsonText)
      set({ workingJson: parsed })
    } catch {
      // Keep working text even if temporarily malformed
    }
  },

  updateValue: (pointer: string, nextValue: unknown, reason?: string) => {
    const state = get()
    const prevValue = getByPointer(state.workingJson, pointer)
    if (prevValue === nextValue) return

    const nextJson = setByPointer(state.workingJson, pointer, nextValue)
    const nodeId = state.nodeIds[pointer] || `n_${Math.random().toString(16).slice(2, 10)}`

    const correction: Correction = {
      id: `c_${Date.now()}_${Math.random().toString(36).slice(2, 7)}`,
      pointer,
      node_id: nodeId,
      op: 'replace',
      old: prevValue,
      new: nextValue,
      user_id: 'usr_current',
      at: new Date().toISOString(),
      reason: reason || 'Reviewer manual edit',
    }

    const undoEntry: UndoEntry = {
      id: correction.id,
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
      corrections: [...state.corrections, correction],
      fieldMeta: { ...state.fieldMeta, [pointer]: updatedMeta },
      nodeIds: { ...state.nodeIds, [pointer]: nodeId },
      undo: [...state.undo, undoEntry],
      redo: [],
    })

    // Debounced trigger for local realignment
    if (realignDebounceTimer) clearTimeout(realignDebounceTimer)
    realignDebounceTimer = setTimeout(() => {
      get().triggerRealignment(pointer, nextValue)
    }, 350)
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
        set((curr) => ({
          provenance: {
            ...(curr.provenance || {}),
            links: {
              ...(curr.provenance?.links || {}),
              [pointer]: res.link,
            },
          },
          alignmentPending: curr.alignmentPending.filter((p) => p !== pointer),
        }))
      }
    } catch (err) {
      console.warn(`Dynamic realignment skipped for ${pointer}:`, err)
    }
  },

  applyManualLink: (pointer: string, wordIds: string[], page: number, rects: Rect[] = []) => {
    const state = get()
    const nodeId = state.nodeIds[pointer] || `n_${Math.random().toString(16).slice(2, 10)}`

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
    const nodeId = state.nodeIds[pointer] || meta?.node_id || `n_${Math.random().toString(16).slice(2, 10)}`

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