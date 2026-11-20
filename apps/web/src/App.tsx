// apps/web/src/App.tsx
import { useCallback, useEffect, useRef, useState } from 'react'
import { LoginPage } from './components/auth/LoginPage'
import { DashboardPage } from './components/dashboard/DashboardPage'
import { AppShell } from './components/layout/AppShell'
import { Toaster } from './components/layout/Toaster'
import { DocumentQueueTable } from './components/queue/DocumentQueueTable'
import { SettingsPage } from './components/settings/SettingsPage'
import { DocumentWorkspace, type WorkspaceTab } from './components/workspace/DocumentWorkspace'
import { getBootstrap } from './lib/api'
import { useAuthStore } from './lib/stores/authStore'

type Route =
  | { name: 'dashboard' }
  | { name: 'queue' }
  | { name: 'settings' }
  | { name: 'workspace'; documentId: string; tab: WorkspaceTab }

function parseRoute(path: string): Route {
  const clean = path.split('?')[0] || '/'
  if (clean === '/' || clean === '') return { name: 'dashboard' }
  if (clean.startsWith('/queue')) return { name: 'queue' }
  if (clean.startsWith('/settings')) return { name: 'settings' }
  const m = clean.match(/^\/documents\/([^/?#]+)(?:\/(graph|history))?/)
  if (m) {
    return {
      name: 'workspace',
      documentId: decodeURIComponent(m[1]!),
      tab: m[2] === 'graph' ? 'graph' : m[2] === 'history' ? 'history' : 'document',
    }
  }
  return { name: 'dashboard' }
}

export default function App() {
  const [path, setPath] = useState(window.location.pathname + window.location.search)
  const [navCollapsed, setNavCollapsed] = useState(false)
  const [bootLoading, setBootLoading] = useState(true)
  const prevRouteName = useRef<string | null>(null)

  const authRequired = useAuthStore((s) => s.authRequired)
  const setUser = useAuthStore((s) => s.setUser)

  const hydrateAuth = useCallback(async () => {
    setBootLoading(true)
    try {
      const boot = await getBootstrap()
      setUser(boot.user, Boolean(boot.features?.sovereign_mode))
    } catch {
      // 401 is handled inside apiFetch -> setAuthRequired(true)
    } finally {
      setBootLoading(false)
    }
  }, [setUser])

  useEffect(() => {
    let ignore = false
    getBootstrap()
      .then((boot) => {
        if (!ignore) setUser(boot.user, Boolean(boot.features?.sovereign_mode))
      })
      .catch(() => {
        // 401 is handled inside apiFetch -> setAuthRequired(true)
      })
      .finally(() => {
        if (!ignore) setBootLoading(false)
      })
    return () => {
      ignore = true
    }
  }, [setUser])

  const navigate = useCallback((to: string) => {
    if (window.location.pathname + window.location.search !== to) {
      window.history.pushState({}, '', to)
      setPath(to)
    }
  }, [])

  useEffect(() => {
    const onPop = () => setPath(window.location.pathname + window.location.search)
    window.addEventListener('popstate', onPop)
    return () => window.removeEventListener('popstate', onPop)
  }, [])

  const route = parseRoute(path)
  const activeDocumentId = route.name === 'workspace' ? route.documentId : null

  useEffect(() => {
    if (activeDocumentId) localStorage.setItem('fidp_last_doc_id', activeDocumentId)
  }, [activeDocumentId])

  useEffect(() => {
    if (route.name === 'workspace' && prevRouteName.current !== 'workspace') {
      setNavCollapsed(true)
    }
    prevRouteName.current = route.name
  }, [route.name])

  if (bootLoading && !authRequired) {
    return (
      <div className="state-screen">
        <span className="spinner spinner-lg" />
        <span>Initializing workspace…</span>
      </div>
    )
  }

  if (authRequired) {
    return (
      <>
        <LoginPage onSuccess={hydrateAuth} />
        <Toaster />
      </>
    )
  }

  return (
    <>
      <AppShell
        currentPath={path}
        activeDocumentId={activeDocumentId}
        onNavigate={navigate}
        collapsed={navCollapsed}
        onToggleCollapsed={() => setNavCollapsed((v) => !v)}
      >
        {route.name === 'dashboard' && <DashboardPage onNavigate={navigate} />}
        {route.name === 'queue' && <DocumentQueueTable onNavigate={navigate} />}
        {route.name === 'settings' && <SettingsPage />}
        {route.name === 'workspace' && (
          <DocumentWorkspace
            key={route.documentId}
            documentId={route.documentId}
            tab={route.tab}
            onNavigate={navigate}
          />
        )}
      </AppShell>
      <Toaster />
    </>
  )
}