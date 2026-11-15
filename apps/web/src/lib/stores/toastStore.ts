// apps/web/src/lib/stores/toastStore.ts

import { create } from 'zustand'

export type ToastKind = 'success' | 'error' | 'info'
export interface Toast { id: number; kind: ToastKind; title: string; message?: string }

interface ToastStore {
  toasts: Toast[]
  push: (kind: ToastKind, title: string, message?: string) => void
  dismiss: (id: number) => void
}

let seq = 0

export const useToastStore = create<ToastStore>((set) => ({
  toasts: [],
  push: (kind, title, message) => {
    const id = ++seq
    set((s) => ({ toasts: [...s.toasts.slice(-3), { id, kind, title, message }] }))
    window.setTimeout(
      () => set((s) => ({ toasts: s.toasts.filter((t) => t.id !== id) })),
      kind === 'error' ? 6000 : 3800,
    )
  },
  dismiss: (id) => set((s) => ({ toasts: s.toasts.filter((t) => t.id !== id) })),
}))

export const toast = {
  success: (title: string, message?: string) => useToastStore.getState().push('success', title, message),
  error: (title: string, message?: string) => useToastStore.getState().push('error', title, message),
  info: (title: string, message?: string) => useToastStore.getState().push('info', title, message),
}