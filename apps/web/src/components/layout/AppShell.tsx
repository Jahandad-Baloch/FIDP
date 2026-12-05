// apps/web/src/components/layout/AppShell.tsx
import React, { useEffect, useState } from 'react'
import {
  LayoutDashboard,
  Layers,
  FileText,
  GitBranch,
  History,
  Settings,
  PanelLeftClose,
  PanelLeftOpen,
  Sun,
  Moon,
  LogOut,
} from 'lucide-react'
import type { HealthStatus } from '../../lib/contracts'
import { tailId } from '../../lib/format'
import { useThemeStore } from '../../lib/stores/themeStore'
import { logout } from '../../lib/api'
import { useAuthStore } from '../../lib/stores/authStore'
import './layout.css'

interface AppShellProps {
  currentPath: string
  activeDocumentId?: string | null
  onNavigate: (to: string) => void
  collapsed: boolean
  onToggleCollapsed: () => void
  children: React.ReactNode
}

export const AppShell: React.FC<AppShellProps> = ({
  currentPath,
  activeDocumentId,
  onNavigate,
  collapsed,
  onToggleCollapsed,
  children,
}) => {
  const [health, setHealth] = useState<HealthStatus | null>(null)
  const theme = useThemeStore((s) => s.theme)
  const toggleTheme = useThemeStore((s) => s.toggle)
  const user = useAuthStore((s) => s.user)
  const sovereignMode = useAuthStore((s) => s.sovereignMode)
  const activeLlm = useAuthStore((s) => s.activeLlm)

  useEffect(() => {
    let cancelled = false
    async function pollHealth() {
      try {
        const res = await fetch('/api/health', { credentials: 'include' })
        if (res.ok && !cancelled) setHealth((await res.json()) as HealthStatus)
      } catch {
        if (!cancelled) setHealth({ status: 'down', version: '0.1.0', database: false })
      }
    }
    pollHealth()
    const interval = setInterval(pollHealth, 10_000)
    return () => {
      cancelled = true
      clearInterval(interval)
    }
  }, [])

  const cleanPath = currentPath.split('?')[0] || '/'
  const isDashboard = cleanPath === '/' || cleanPath === ''
  const isQueue = cleanPath.startsWith('/queue')
  const isSettings = cleanPath.startsWith('/settings')
  const isGraph = cleanPath.includes('/graph')
  const isHistory = cleanPath.includes('/history')
  const isWorkspace = cleanPath.startsWith('/documents/') && !isGraph && !isHistory
  const docId = activeDocumentId ?? null

  const docLink = (tab: '' | '/graph' | '/history') =>
    docId ? `/documents/${docId}${tab}` : '/queue'

  const sectionLabel = isDashboard
    ? 'Operations Dashboard'
    : isQueue
      ? 'Document Queue'
      : isSettings
        ? 'Settings'
        : isGraph
          ? 'Pipeline Execution'
          : isHistory
            ? 'Document History'
            : 'Review Workspace'

  return (
    <div className="app-shell">
      <aside className={`app-sidebar ${collapsed ? 'collapsed' : ''}`}>
        <div className="sidebar-brand">
          <div className="brand-wrapper">
            <div className="brand-logo">F</div>
            {!collapsed && <span className="brand-title">FIDP Studio</span>}
          </div>
          {!collapsed && (
            <button
              type="button"
              className="icon-btn"
              onClick={onToggleCollapsed}
              title="Collapse navigation"
              aria-label="Collapse navigation"
            >
              <PanelLeftClose width={16} height={16} />
            </button>
          )}
        </div>

        {collapsed && (
          <div className="sidebar-collapse-row">
            <button
              type="button"
              className="icon-btn"
              onClick={onToggleCollapsed}
              title="Expand navigation"
              aria-label="Expand navigation"
            >
              <PanelLeftOpen width={16} height={16} />
            </button>
          </div>
        )}

        <nav className="sidebar-nav">
          <button
            type="button"
            className={`nav-link ${isDashboard ? 'active' : ''}`}
            onClick={() => onNavigate('/')}
            title="Operations Dashboard"
            aria-current={isDashboard ? 'page' : undefined}
          >
            <LayoutDashboard width={16} height={16} className="nav-ico" />
            {!collapsed && <span>Dashboard</span>}
          </button>
          <button
            type="button"
            className={`nav-link ${isQueue ? 'active' : ''}`}
            onClick={() => onNavigate('/queue')}
            title="Document Queue"
            aria-current={isQueue ? 'page' : undefined}
          >
            <Layers width={16} height={16} className="nav-ico" />
            {!collapsed && <span>Document Queue</span>}
          </button>
          <button
            type="button"
            className={`nav-link ${isSettings ? 'active' : ''}`}
            onClick={() => onNavigate('/settings')}
            title="Settings"
            aria-current={isSettings ? 'page' : undefined}
          >
            <Settings width={16} height={16} className="nav-ico" />
            {!collapsed && <span>Settings</span>}
          </button>

          <div className="nav-group">
            {!collapsed && <div className="nav-group-label">Document</div>}
            {docId && !collapsed && (
              <div className="nav-doc-chip mono" title={docId}>
                …{tailId(docId, 12)}
              </div>
            )}
            <button
              type="button"
              className={`nav-link ${isWorkspace ? 'active' : ''}`}
              disabled={!docId}
              onClick={() => onNavigate(docLink(''))}
              title={docId ? 'Review Workspace' : 'Open a document from the queue first'}
              aria-current={isWorkspace ? 'page' : undefined}
            >
              <FileText width={16} height={16} className="nav-ico" />
              {!collapsed && <span>Review Workspace</span>}
            </button>
            <button
              type="button"
              className={`nav-link ${isGraph ? 'active' : ''}`}
              disabled={!docId}
              onClick={() => onNavigate(docLink('/graph'))}
              title={docId ? 'Pipeline Execution Graph' : 'Open a document from the queue first'}
              aria-current={isGraph ? 'page' : undefined}
            >
              <GitBranch width={16} height={16} className="nav-ico" />
              {!collapsed && <span>Pipeline DAG</span>}
            </button>
            <button
              type="button"
              className={`nav-link ${isHistory ? 'active' : ''}`}
              disabled={!docId}
              onClick={() => onNavigate(docLink('/history'))}
              title={docId ? 'Document History' : 'Open a document from the queue first'}
              aria-current={isHistory ? 'page' : undefined}
            >
              <History width={16} height={16} className="nav-ico" />
              {!collapsed && <span>History</span>}
            </button>
          </div>
        </nav>

        {!collapsed && (
          <div className="sidebar-foot">
            <span className="mono">self-hosted · v{health?.version ?? '0.1.0'}</span>
          </div>
        )}
      </aside>

      <div className="app-stage">
        <header className="app-topbar">
          <div className="topbar-breadcrumbs">
            <span className="crumb-root">FIDP</span>
            <span className="crumb-sep">/</span>
            <span className="crumb-active">{sectionLabel}</span>
            {docId && (
              <>
                <span className="crumb-sep">/</span>
                <span className="crumb-doc mono" title={docId}>
                  {docId}
                </span>
              </>
            )}
          </div>
          <div className="topbar-right">
            {user && (
              <div style={{ display: 'inline-flex', alignItems: 'center', gap: 8 }}>
                <span className="dim" style={{ fontSize: 12, fontWeight: 600 }}>
                  {user.display_name}
                </span>
                <span className="chip">{user.role ?? 'admin'}</span>
                <button
                  type="button"
                  className="btn btn-xs btn-ghost"
                  onClick={() => logout()}
                  title="Sign out"
                >
                  <LogOut width={12} height={12} /> Sign Out
                </button>
              </div>
            )}
            {activeLlm && (
              <button
                type="button"
                className="chip chip-blue"
                style={{ cursor: 'pointer', textTransform: 'none' }}
                onClick={() => onNavigate('/settings?tab=models')}
                title="Active default LLM provider & model (click to change)"
              >
                LLM: {activeLlm.provider} · {activeLlm.model.split('/').pop()}
              </button>
            )}
            {sovereignMode && (
              <span className="chip chip-green" title="Egress allowlist & strict token auth enforced">
                Sovereign AI
              </span>
            )}
            <button
              type="button"
              className="icon-btn theme-toggle"
              onClick={toggleTheme}
              title={theme === 'dark' ? 'Switch to light theme' : 'Switch to dark theme'}
              aria-label="Toggle color theme"
              aria-pressed={theme === 'light'}
            >
              {theme === 'dark' ? <Sun width={15} height={15} /> : <Moon width={15} height={15} />}
            </button>
            {health && (health.queue_depth ?? 0) > 0 && (
              <span className="chip chip-amber" title="Jobs waiting in the work queue">
                Q&nbsp;{health.queue_depth}
              </span>
            )}
            {health && (
              <span className={`health-badge status-${health.status}`}>
                <span className="health-dot" />
                API:&nbsp;{health.status}
              </span>
            )}
          </div>
        </header>
        <main className="app-content">{children}</main>
      </div>
    </div>
  )
}