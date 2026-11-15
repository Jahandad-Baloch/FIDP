// apps/web/src/App.tsx

import { useCallback, useEffect, useRef, useState } from 'react'
import { AppShell } from './components/layout/AppShell'
import { Toaster } from './components/layout/Toaster'
import { DocumentQueueTable } from './components/queue/DocumentQueueTable'
import { SettingsPage } from './components/settings/SettingsPage'
import { DocumentWorkspace, type WorkspaceTab } from './components/workspace/DocumentWorkspace'

type Route =
  | { name: 'queue' }
  | { name: 'settings' }
  | { name: 'workspace'; documentId: string; tab: WorkspaceTab }

function parseRoute(path: string): Route {
  if (path.startsWith('/settings')) return { name: 'settings' }
  const m = path.match(/^\/documents\/([^/?#]+)(?:\/(graph|history))?/)
  if (m) {
    return {
      name: 'workspace',
      documentId: decodeURIComponent(m[1]!),
      tab: m[2] === 'graph' ? 'graph' : m[2] === 'history' ? 'history' : 'document',
    }
  }
  return { name: 'queue' }
}

export default function App() {
  const [path, setPath] = useState(window.location.pathname + window.location.search)
  const [navCollapsed, setNavCollapsed] = useState(false)
  const prevRouteName = useRef<string | null>(null)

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

  // Entering the workspace from outside auto-collapses the navigation rail.
  // It then only changes when the user toggles it — tab switches inside the
  // workspace never re-collapse it.
  useEffect(() => {
    if (route.name === 'workspace' && prevRouteName.current !== 'workspace') {
      setNavCollapsed(true)
    }
    prevRouteName.current = route.name
  }, [route.name])

  return (
    <>
      <AppShell
        currentPath={path}
        activeDocumentId={activeDocumentId}
        onNavigate={navigate}
        collapsed={navCollapsed}
        onToggleCollapsed={() => setNavCollapsed((v) => !v)}
      >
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