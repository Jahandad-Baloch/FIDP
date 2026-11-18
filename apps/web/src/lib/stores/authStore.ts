// apps/web/src/lib/stores/authStore.ts
import { create } from 'zustand'
import type { UserProfile } from '../contracts'

interface AuthStore {
  user: UserProfile | null
  authRequired: boolean
  sovereignMode: boolean
  setUser: (user: UserProfile | null, sovereignMode?: boolean) => void
  setAuthRequired: (required: boolean) => void
  clearAuth: () => void
}

export const useAuthStore = create<AuthStore>((set) => ({
  user: null,
  authRequired: false,
  sovereignMode: false,
  setUser: (user, sovereignMode) =>
    set((state) => ({
      user,
      authRequired: false,
      sovereignMode: sovereignMode ?? state.sovereignMode,
    })),
  setAuthRequired: (authRequired) => set({ authRequired }),
  clearAuth: () => set({ user: null, authRequired: true }),
}))