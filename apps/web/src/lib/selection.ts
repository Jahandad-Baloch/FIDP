// apps/web/selection.ts
import { createStore } from 'zustand/vanilla'
import type { Pane, SelectionState } from './types'

export const initialSelection: SelectionState = {
  origin: null, pointer: null, nodeId: null, wordIds: [], candidates: [], cycleIndex: 0,
  hoverPointer: null, hoverOrigin: null,
}

export type SelectionAction =
  | { type: 'select'; pointer: string; nodeId: string | null; wordIds: string[]; origin: Pane }
  | { type: 'clickWords'; wordIds: string[]; candidates: { pointer: string; nodeId: string | null }[] }
  | { type: 'hover'; pointer: string | null; origin: Pane | null }
  | { type: 'clear' }

const sameList = (a: string[], b: string[]) => a.length === b.length && a.every((x, i) => x === b[i])

export function selectionReducer(s: SelectionState, a: SelectionAction): SelectionState {
  switch (a.type) {
    case 'select':
      return { ...s, origin: a.origin, pointer: a.pointer, nodeId: a.nodeId, wordIds: a.wordIds, candidates: [], cycleIndex: 0 }
    case 'clickWords': {
      if (a.candidates.length === 0) // clicked text that belongs to no node: remember the words (manual linking)
        return { ...s, origin: 'pdf', pointer: null, nodeId: null, wordIds: a.wordIds, candidates: [], cycleIndex: 0 }
      const repeat = sameList(s.wordIds, a.wordIds) && sameList(s.candidates.map(c => c.pointer), a.candidates.map(c => c.pointer))
      const idx = repeat ? (s.cycleIndex + 1) % a.candidates.length : 0
      const pick = a.candidates[idx]!
      return { ...s, origin: 'pdf', pointer: pick.pointer, nodeId: pick.nodeId, wordIds: a.wordIds, candidates: a.candidates, cycleIndex: idx }
    }
    case 'hover':
      return { ...s, hoverPointer: a.pointer, hoverOrigin: a.origin }
    case 'clear':
      return { ...initialSelection }
  }
}

/** A pane reveals (scrolls/pulses) only for selections it did not make itself: prevents feedback loops. */
export const shouldReveal = (s: SelectionState, pane: Pane) => s.pointer !== null && s.origin !== pane

export function createSelectionStore() {
  return createStore<SelectionState & { dispatch: (a: SelectionAction) => void }>(set => ({
    ...initialSelection,
    dispatch: a => set(s => selectionReducer(s, a)),
  }))
}
