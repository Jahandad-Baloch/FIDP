// apps/web/src/components/auth/LoginPage.tsx

import React, { useState } from 'react'
import { AlertCircle, Lock } from 'lucide-react'
import { getBootstrap, login } from '../../lib/api'
import { useAuthStore } from '../../lib/stores/authStore'
import { toast } from '../../lib/stores/toastStore'
import './login.css'

interface LoginPageProps {
  onSuccess?: () => void
}

export const LoginPage: React.FC<LoginPageProps> = ({ onSuccess }) => {
  const [email, setEmail] = useState('')
  const [password, setPassword] = useState('')
  const [submitting, setSubmitting] = useState(false)
  const [errorMsg, setErrorMsg] = useState<string | null>(null)
  const setUser = useAuthStore((s) => s.setUser)

  const handleSubmit = async (e: React.SyntheticEvent<HTMLFormElement>) => {
    e.preventDefault()
    if (submitting) return
    setErrorMsg(null)
    setSubmitting(true)
    try {
      const tokenRes = await login(email.trim(), password)
      const boot = await getBootstrap()
      setUser(boot.user ?? tokenRes.user, Boolean(boot.features?.sovereign_mode), boot.settings?.llm ?? null)
      toast.success('Signed in', `Welcome back, ${boot.user.display_name}`)
      onSuccess?.()
    } catch (err) {
      setErrorMsg((err as Error).message || 'Invalid credentials.')
    } finally {
      setSubmitting(false)
    }
  }

  return (
    <div className="login-shell">
      <div className="login-card">
        <div className="login-brand">
          <div className="login-brand-mark">F</div>
          <div className="login-brand-text">
            <h1>FIDP Studio</h1>
            <p>Sign in to access financial document workflows</p>
          </div>
        </div>

        {errorMsg && (
          <div className="error-banner" role="alert">
            <AlertCircle width={14} height={14} />
            <span>{errorMsg}</span>
          </div>
        )}

        <form className="login-form" onSubmit={handleSubmit}>
          <div className="field">
            <label htmlFor="login-email">Email</label>
            <input
              id="login-email"
              type="email"
              className="input"
              placeholder="operator@fidp.internal"
              value={email}
              onChange={(e) => setEmail(e.target.value)}
              autoComplete="username"
              required
              autoFocus
            />
          </div>

          <div className="field">
            <label htmlFor="login-password">Password</label>
            <input
              id="login-password"
              type="password"
              className="input"
              placeholder="Enter password"
              value={password}
              onChange={(e) => setPassword(e.target.value)}
              autoComplete="current-password"
              required
            />
          </div>

          <button type="submit" className="btn-primary login-submit" disabled={submitting}>
            {submitting ? <span className="spinner" /> : <Lock width={13} height={13} />}
            {submitting ? 'Signing in…' : 'Sign In'}
          </button>
        </form>
      </div>
    </div>
  )
}