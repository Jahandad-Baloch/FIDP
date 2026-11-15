// apps/web/src/components/settings/SettingsPage.tsx

import React, { useEffect, useState, useCallback } from 'react'
import { Cpu, Key, ShieldCheck } from 'lucide-react'
import { getBootstrap } from '../../lib/api'
import type { BootstrapResponse } from '../../lib/contracts'
import { CredentialsManager } from './CredentialsManager'
import { HitlPolicyForm } from './HitlPolicyForm'
import { ModelSettingsForm } from './ModelSettingsForm'
import './settings.css'

type SettingsTab = 'credentials' | 'models' | 'hitl'

const TABS: Array<{ id: SettingsTab; label: string; icon: React.ReactNode }> = [
  { id: 'credentials', label: 'Credentials Vault', icon: <Key width={14} height={14} /> },
  { id: 'models', label: 'Inference & Models', icon: <Cpu width={14} height={14} /> },
  { id: 'hitl', label: 'Review Policy (HITL)', icon: <ShieldCheck width={14} height={14} /> },
]

export const SettingsPage: React.FC = () => {
  const [bootstrap, setBootstrap] = useState<BootstrapResponse | null>(null)
  const [loading, setLoading] = useState(true)
  const [activeTab, setActiveTab] = useState<SettingsTab>(() => {
    const tab = new URLSearchParams(window.location.search).get('tab')
    return tab === 'models' || tab === 'hitl' || tab === 'credentials' ? tab : 'credentials'
  })

  const selectTab = (tab: SettingsTab) => {
    setActiveTab(tab)
    const url = new URL(window.location.href)
    url.searchParams.set('tab', tab)
    window.history.replaceState({}, '', url.toString())
  }

  const loadData = useCallback(async (isInitial = false) => {
    try {
      if (isInitial) setLoading(true)
      setBootstrap(await getBootstrap())
    } catch (err) {
      console.error('Failed to load settings:', err)
    } finally {
      if (isInitial) setLoading(false)
    }
  }, [])

  useEffect(() => { loadData(true) }, [loadData])

  if (loading) {
    return <div className="state-screen"><span className="spinner spinner-lg" /><span>Loading system configuration…</span></div>
  }
  if (!bootstrap) {
    return (
      <div className="state-screen">
        <h3>Failed to load system settings</h3>
        <button type="button" className="btn" onClick={() => loadData(true)}>Retry</button>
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

        <div className="settings-tabs" role="tablist" aria-label="Settings sections">
          {TABS.map((t) => (
            <button
              key={t.id}
              type="button"
              role="tab"
              aria-selected={activeTab === t.id}
              className={`settings-tab ${activeTab === t.id ? 'on' : ''}`}
              onClick={() => selectTab(t.id)}
            >
              {t.icon} {t.label}
            </button>
          ))}
        </div>

        <div className="settings-content" role="tabpanel">
          {activeTab === 'credentials' && (
            <CredentialsManager credentials={bootstrap.credentials || []} onRefresh={() => loadData(false)} />
          )}
          {activeTab === 'models' && (
            <ModelSettingsForm
              settings={bootstrap.settings}
              models={bootstrap.models}
              credentials={bootstrap.credentials || []}
              onRefresh={() => loadData(false)}
            />
          )}
          {activeTab === 'hitl' && (
            <HitlPolicyForm settings={bootstrap.settings} onRefresh={() => loadData(false)} />
          )}
        </div>
      </div>
    </div>
  )
}