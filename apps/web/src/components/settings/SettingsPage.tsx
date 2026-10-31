// apps/web/src/components/settings/SettingsPage.tsx
import React, { useEffect, useState, useCallback } from 'react'
import { getBootstrap } from '../../lib/api'
import type { BootstrapResponse } from '../../lib/contracts'
import { CredentialsManager } from './CredentialsManager'
import { HitlPolicyForm } from './HitlPolicyForm'
import { ModelSettingsForm } from './ModelSettingsForm'
import './settings.css'

export const SettingsPage: React.FC = () => {
  const [bootstrap, setBootstrap] = useState<BootstrapResponse | null>(null)
  const [loading, setLoading] = useState(true)

  // Only set loading to true on initial mount so background refreshes never destroy the DOM
  const loadData = useCallback(async (isInitial = false) => {
    try {
      if (isInitial) setLoading(true)
      const data = await getBootstrap()
      setBootstrap(data)
    } catch (err) {
      console.error('Failed to load settings:', err)
    } finally {
      if (isInitial) setLoading(false)
    }
  }, [])

  useEffect(() => {
    loadData(true)
  }, [loadData])

  if (loading) {
    return <div className="loading-screen">Loading Settings...</div>
  }

  if (!bootstrap) {
    return <div className="error-screen">Failed to load system settings.</div>
  }

  return (
    <div className="settings-container">
      <div className="settings-header">
        <h1>Settings</h1>
        <p>Manage model credentials, provider endpoints, and Human-in-the-Loop review rules.</p>
      </div>

      <CredentialsManager
        credentials={bootstrap.credentials || []}
        onRefresh={() => loadData(false)}
      />

      <ModelSettingsForm
        settings={bootstrap.settings}
        models={bootstrap.models}
        credentials={bootstrap.credentials || []}
        onRefresh={() => loadData(false)}
      />

      <HitlPolicyForm
        settings={bootstrap.settings}
        onRefresh={() => loadData(false)}
      />
    </div>
  )
}