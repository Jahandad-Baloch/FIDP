// apps/web/src/lib/types.ts
// Client-only models (Zustand slices, derived view models). Never sent to the server.
import type {
  Candidate,
  Correction,
  DocumentListQuery,
  ExportColumnMapping,
  ExportFormat,
  LinkStatus,
  SseEnvelope,
} from './contracts'

export type { ReasoningEffort } from './schemas'

export type Pane = 'pdf' | 'json' | 'review'
export type Rect = [number, number, number, number] // [x0, top, x1, bottom], PDF points, top-left origin

/** Single source of truth for cross-pane sync. Both panes subscribe; neither owns it. */
export interface SelectionState {
  origin: Pane | null            // who made the selection (that pane must not scroll in response)
  pointer: string | null
  nodeId: string | null
  wordIds: string[]
  candidates: { pointer: string; nodeId: string | null }[]  // PDF click matched several nodes
  cycleIndex: number
  hoverPointer: string | null
  hoverOrigin: Pane | null
}

export type JsonPatchOp =
  | { op: 'replace' | 'add'; path: string; value: unknown }
  | { op: 'remove'; path: string }
  | { op: 'move'; path: string; from: string }

export interface UndoEntry {
  id: string
  label: string
  patch: JsonPatchOp[]
  inverse: JsonPatchOp[]
  at: number
}

export interface EditorDraft {
  baseVersion: number            // result version this draft started from (optimistic concurrency)
  workingJson: unknown
  dirtyPointers: string[]        // synchronized via remapPointers on array mutations
  undo: UndoEntry[]
  redo: UndoEntry[]
  schemaErrors: { pointer: string; message: string }[]
  alignmentPending: string[]     // pointers awaiting local re-alignment (also synchronized via remapPointers)
  corrections: Correction[]
}

export interface ViewerState {
  page: number
  zoom: number
  rotation: 0 | 90 | 180 | 270
  visibleStatuses: Record<LinkStatus, boolean>
  showFurniture: boolean
}

export interface ManualLinkDraft {
  page: number
  wordIds: string[]
  targetPointer: string | null
}

export interface PanelLayout {
  splitRatio: number
  jsonOpen: boolean
  reviewOpen: boolean
}

export interface QueueView {
  filters: Partial<DocumentListQuery>
  selectedIds: string[]
}

export interface UploadItem {
  localId: string
  name: string
  size: number
  type: string
  status: 'pending' | 'uploading' | 'done' | 'error' | 'rejected'
  progress: number               // 0..1
  documentId?: string
  error?: string
}

export interface SseConnectionState {
  status: 'connecting' | 'open' | 'retrying' | 'closed'
  lastEventId: string | null
  lastSequence: number
  retryCount: number
}

export interface ExportDialogState {
  format: ExportFormat
  version: 'current' | number
  includeProvenance: boolean
  mapping: ExportColumnMapping | null     // null = the document type's default mapping
  phase: 'idle' | 'submitting' | 'polling' | 'done' | 'error'
  exportId?: string
  error?: string
}

export interface ToastMessage {
  id: string
  level: 'info' | 'success' | 'warning' | 'error'
  text: string
}

// ---- derived view models ----
export type HighlightKind = 'selected' | 'hover' | 'row' | 'context' | 'candidate'

export interface HighlightRect {
  key: string
  page: number
  rect: Rect
  kind: HighlightKind
  status: LinkStatus
  pointer: string
  pulse: boolean                 // true when the highlight was revealed from another pane
  candidateIndex?: number        // distinguishes which alternative candidate group this rect belongs to
}

export interface PointerRange { offset: number; length: number }
export interface PointerRangeIndex {
  values: Map<string, PointerRange>   // whole value
  keys: Map<string, PointerRange>     // property name (gutter badges anchor here)
}

export interface WordIndex { byWord: Map<string, string[]> } // word id -> pointers that cite it

// ---- React Flow ----
export interface FlowNodeData {
  label: string
  kind: string
  status: string
  attempt: number
  latencyMs: number | null
  error: string | null
}
export interface FlowEdgeData { condition: string | null; backEdge: boolean; state: 'idle' | 'active' | 'done' }
export interface FlowNode { id: string; type: 'pipelineNode'; position: { x: number; y: number }; data: FlowNodeData }
export interface FlowEdge { id: string; source: string; target: string; label?: string; animated: boolean; data: FlowEdgeData }

export type { Candidate, SseEnvelope }