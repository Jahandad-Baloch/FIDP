// apps/web/src/components/layout/AppShell.tsx
import React, { useEffect, useState } from 'react'
import type { HealthStatus } from '../../lib/contracts'
import './layout.css'

interface AppShellProps {
  currentPath: string
  activeDocumentId?: string | null
  onNavigate: (to: string) => void
  children: React.ReactNode
}

export const AppShell: React.FC<AppShellProps> = ({
  currentPath,
  activeDocumentId,
  onNavigate,
  children,
}) => {
  const [health, setHealth] = useState<HealthStatus | null>(null)

  // System Health Polling (GET /api/health)
  useEffect(() => {
    let cancelled = false

    async function pollHealth() {
      try {
        const res = await fetch('/api/health')
        if (res.ok && !cancelled) {
          const data: HealthStatus = await res.json()
          setHealth(data)
        } else if (!cancelled) {
          setHealth({ status: 'degraded', version: '0.1.0', database: false })
        }
      } catch {
        if (!cancelled) {
          setHealth({ status: 'down', version: '0.1.0', database: false })
        }
      }
    }

    pollHealth()
    const interval = setInterval(pollHealth, 10_000)
    return () => {
      cancelled = true
      clearInterval(interval)
    }
  }, [])

  const docId = activeDocumentId || 'doc_test_statement'
  const isQueue = currentPath === '/queue' || currentPath === '/'
  const isSettings = currentPath === '/settings'
  const isGraph = currentPath.includes('/graph')
  const isWorkspace = currentPath.startsWith('/documents/') && !isGraph

  return (
    <div className="app-shell">
      {/* Primary Sidebar */}
      <aside className="app-sidebar">
        <div className="sidebar-brand">
          <div className="brand-logo">F</div>
          <span className="brand-title">FIDP Studio</span>
        </div>

        <nav className="sidebar-nav">
          <button
            type="button"
            className={`nav-link ${isQueue ? 'active' : ''}`}
            onClick={() => onNavigate('/queue')}
          >
            <span className="nav-icon">&equiv;</span>
            <span>Document Queue</span>
          </button>

          <button
            type="button"
            className={`nav-link ${isWorkspace ? 'active' : ''}`}
            onClick={() => onNavigate(`/documents/${docId}`)}
          >
            <span className="nav-icon">&boxbox;</span>
            <span>Review Workspace</span>
          </button>

          <button
            type="button"
            className={`nav-link ${isGraph ? 'active' : ''}`}
            onClick={() => onNavigate(`/documents/${docId}/graph`)}
          >
            <span className="nav-icon">&cirbot;</span>
            <span>Pipeline DAG</span>
          </button>

          <button
            type="button"
            className={`nav-link ${isSettings ? 'active' : ''}`}
            onClick={() => onNavigate('/settings')}
          >
            <span className="nav-icon">&sung;</span>
            <span>Settings</span>
          </button>
        </nav>
      </aside>

      {/* Main Execution Stage */}
      <div className="app-stage">
        <header className="app-topbar">
          <div className="topbar-breadcrumbs">
            <span>FIDP</span>
            <span>/</span>
            <span className="breadcrumb-active">
              {isQueue && 'Document Queue'}
              {isWorkspace && `Workspace (${docId})`}
              {isGraph && `Pipeline DAG (${docId})`}
              {isSettings && 'Settings'}
            </span>
          </div>

          <div className="topbar-right">
            {health && (
              <div
                className={`health-status-badge status-${health.status}`}
                title={`Database: ${health.database ? 'connected' : 'disconnected'} | Queue depth: ${health.queue_depth ?? 0}`}
              >
                <span className="health-dot" />
                <span>API: {health.status}</span>
              </div>
            )}
          </div>
        </header>

        <main className="app-content">
          {children}
        </main>
      </div>
    </div>
  )
}