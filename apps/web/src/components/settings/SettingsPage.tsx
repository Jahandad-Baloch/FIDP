// apps/web/src/components/settings/SettingsPage.tsx
import React, { useEffect, useState, useCallback, useMemo } from 'react'
import { Cpu, Key, ShieldCheck, Users } from 'lucide-react'
import { getBootstrap } from '../../lib/api'
import type { BootstrapResponse } from '../../lib/contracts'
import { useAuthStore } from '../../lib/stores/authStore'
import { CredentialsManager } from './CredentialsManager'
import { HitlPolicyForm } from './HitlPolicyForm'
import { ModelSettingsForm } from './ModelSettingsForm'
import { UsersManager } from './UsersManager'
import './settings.css'

type SettingsTab = 'credentials' | 'models' | 'hitl' | 'users'

export const SettingsPage: React.FC = () => {
  const [bootstrap, setBootstrap] = useState<BootstrapResponse | null>(null)
  const [loading, setLoading] = useState(true)
  const setUser = useAuthStore((s) => s.setUser)
  const isAdmin = (bootstrap?.user.role ?? 'admin') === 'admin'

  const tabs = useMemo(() => {
    const all: Array<{ id: SettingsTab; label: string; icon: React.ReactNode; adminOnly?: boolean }> = [
      { id: 'credentials', label: 'Credentials Vault', icon: <Key width={14} height={14} />, adminOnly: true },
      { id: 'models', label: 'Inference & Models', icon: <Cpu width={14} height={14} /> },
      { id: 'hitl', label: 'Review Policy (HITL)', icon: <ShieldCheck width={14} height={14} /> },
      { id: 'users', label: 'Users & Roles', icon: <Users width={14} height={14} />, adminOnly: true },
    ]
    return isAdmin ? all : all.filter((t) => !t.adminOnly)
  }, [isAdmin])

  const [activeTab, setActiveTab] = useState<SettingsTab>(() => {
    const tab = new URLSearchParams(window.location.search).get('tab')
    if (tab === 'models' || tab === 'hitl' || tab === 'credentials' || tab === 'users') return tab
    return 'credentials'
  })

  const effectiveActiveTab: SettingsTab =
    bootstrap && !isAdmin && (activeTab === 'credentials' || activeTab === 'users')
      ? 'models'
      : activeTab

  const selectTab = (tab: SettingsTab) => {
    setActiveTab(tab)
    const url = new URL(window.location.href)
    url.searchParams.set('tab', tab)
    window.history.replaceState({}, '', url.toString())
  }

  const loadData = useCallback(async () => {
    try {
      const boot = await getBootstrap()
      setBootstrap(boot)
      setUser(boot.user, Boolean(boot.features?.sovereign_mode))
    } catch (err) {
      console.error('Failed to load settings:', err)
    } finally {
      setLoading(false)
    }
  }, [setUser])

  useEffect(() => {
    let ignore = false
    getBootstrap()
      .then((boot) => {
        if (!ignore) {
          setBootstrap(boot)
          setUser(boot.user, Boolean(boot.features?.sovereign_mode))
        }
      })
      .catch((err) => {
        console.error('Failed to load settings:', err)
      })
      .finally(() => {
        if (!ignore) setLoading(false)
      })
    return () => {
      ignore = true
    }
  }, [setUser])

  if (loading) {
    return <div className="state-screen"><span className="spinner spinner-lg" /><span>Loading system configuration…</span></div>
  }
  if (!bootstrap) {
    return (
      <div className="state-screen">
        <h3>Failed to load system settings</h3>
        <button type="button" className="btn" onClick={() => loadData()}>Retry</button>
      </div>
    )
  }

  return (
    <div className="page-scroll">
      <div className="settings-wrap">
        <div className="settings-header">
          <h1>System Settings</h1>
          <p>Configure model endpoints, manage encrypted API keys, and define human-in-the-loop triage policies.</p>
        </div>

        {!isAdmin && (
          <div className="error-banner" style={{ background: 'var(--amber-dim)', borderColor: 'rgba(227,168,62,0.4)', color: 'var(--brass-hi)' }}>
            <span>Signed in as <b>{bootstrap.user.role}</b>. Global LLM and HITL policy changes require an administrator.</span>
          </div>
        )}

        <div className="settings-tabs" role="tablist" aria-label="Settings sections">
          {tabs.map((t) => (
            <button
              key={t.id}
              type="button"
              role="tab"
              aria-selected={effectiveActiveTab === t.id}
              className={`settings-tab ${effectiveActiveTab === t.id ? 'on' : ''}`}
              onClick={() => selectTab(t.id)}
            >
              {t.icon} {t.label}
            </button>
          ))}
        </div>

        <div className="settings-content" role="tabpanel">
          {effectiveActiveTab === 'credentials' && isAdmin && (
            <CredentialsManager credentials={bootstrap.credentials || []} onRefresh={() => loadData()} />
          )}
          {activeTab === 'models' && (
            <ModelSettingsForm
              settings={bootstrap.settings}
              models={bootstrap.models}
              credentials={bootstrap.credentials || []}
              onRefresh={() => loadData()}
            />
          )}
          {activeTab === 'hitl' && (
            <HitlPolicyForm settings={bootstrap.settings} onRefresh={() => loadData()} />
          )}
          {activeTab === 'users' && isAdmin && <UsersManager />}
        </div>
      </div>
    </div>
  )
}