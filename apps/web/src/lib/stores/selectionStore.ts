// apps/web/src/lib/stores/selectionStore.ts
import { create } from 'zustand'
import {
  initialSelection,
  selectionReducer,
  type SelectionAction,
} from '../selection'
import type { SelectionState } from '../types'

export interface SelectionStore extends SelectionState {
  dispatch: (action: SelectionAction) => void
  selectPointer: (pointer: string, nodeId: string | null, wordIds?: string[], origin?: 'pdf' | 'json' | 'review') => void
  clearSelection: () => void
}

export const useSelectionStore = create<SelectionStore>((set) => ({
  ...initialSelection,
  dispatch: (action: SelectionAction) =>
    set((state) => selectionReducer(state, action)),
  selectPointer: (pointer, nodeId, wordIds = [], origin = 'json') =>
    set((state) =>
      selectionReducer(state, {
        type: 'select',
        pointer,
        nodeId,
        wordIds,
        origin,
      })
    ),
  clearSelection: () =>
    set((state) => selectionReducer(state, { type: 'clear' })),
}))