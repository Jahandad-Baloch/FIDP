// apps/web/src/lib/stores/authStore.ts
import { create } from 'zustand'
import type { LlmSelection, UserProfile } from '../contracts'

interface AuthStore {
  user: UserProfile | null
  authRequired: boolean
  sovereignMode: boolean
  activeLlm: LlmSelection | null
  setUser: (user: UserProfile | null, sovereignMode?: boolean, activeLlm?: LlmSelection | null) => void
  setActiveLlm: (llm: LlmSelection | null) => void
  setAuthRequired: (required: boolean) => void
  clearAuth: () => void
}

export const useAuthStore = create<AuthStore>((set) => ({
  user: null,
  authRequired: false,
  sovereignMode: false,
  activeLlm: null,
  setUser: (user, sovereignMode, activeLlm) =>
    set((state) => ({
      user,
      authRequired: false,
      sovereignMode: sovereignMode ?? state.sovereignMode,
      activeLlm: activeLlm !== undefined ? activeLlm : state.activeLlm,
    })),
  setActiveLlm: (activeLlm) => set({ activeLlm }),
  setAuthRequired: (authRequired) => set({ authRequired }),
  clearAuth: () => set({ user: null, authRequired: true }),
}))