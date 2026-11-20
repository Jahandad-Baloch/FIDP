// apps/web/src/components/settings/UsersManager.tsx
import React, { useEffect, useState } from 'react'
import { UserPlus } from 'lucide-react'
import { createUser, listUsers, updateUser } from '../../lib/api'
import type { Role, UserProfile } from '../../lib/contracts'
import { useAuthStore } from '../../lib/stores/authStore'
import { toast } from '../../lib/stores/toastStore'
import './settings.css'

export const UsersManager: React.FC = () => {
  const currentUser = useAuthStore((s) => s.user)
  const [users, setUsers] = useState<UserProfile[]>([])
  const [loading, setLoading] = useState(true)
  const [errorMsg, setErrorMsg] = useState<string | null>(null)
  const [isModalOpen, setIsModalOpen] = useState(false)

  const [displayName, setDisplayName] = useState('')
  const [email, setEmail] = useState('')
  const [password, setPassword] = useState('')
  const [role, setRole] = useState<Role>('reviewer')
  const [orgId, setOrgId] = useState('')
  const [formError, setFormError] = useState<string | null>(null)
  const [submitting, setSubmitting] = useState(false)

  // Asynchronous initial load on mount without cascading setState
  useEffect(() => {
    let ignore = false
    listUsers()
      .then((data) => {
        if (!ignore) {
          setUsers(data)
          setErrorMsg(null)
        }
      })
      .catch((err) => {
        if (!ignore) setErrorMsg((err as Error).message)
      })
      .finally(() => {
        if (!ignore) setLoading(false)
      })
    return () => {
      ignore = true
    }
  }, [])


  const handleCreate = async (e: React.SyntheticEvent<HTMLFormElement>) => {
    e.preventDefault()
    setFormError(null)
    if (password.length < 8) {
      setFormError('Password must be at least 8 characters.')
      return
    }
    try {
      setSubmitting(true)
      const created = await createUser({
        display_name: displayName.trim(),
        email: email.trim().toLowerCase(),
        password,
        role,
        org_id: orgId.trim() || null,
      })
      setUsers((prev) => [...prev, created])
      setDisplayName('')
      setEmail('')
      setPassword('')
      setRole('reviewer')
      setOrgId('')
      setIsModalOpen(false)
      toast.success('User created', `${created.display_name} (${created.role ?? 'reviewer'})`)
    } catch (err) {
      setFormError((err as Error).message)
    } finally {
      setSubmitting(false)
    }
  }

  const handleRoleChange = async (target: UserProfile, nextRole: Role) => {
    try {
      const updated = await updateUser(target.user_id, { role: nextRole })
      setUsers((prev) => prev.map((u) => (u.user_id === target.user_id ? updated : u)))
      toast.success('Role updated', `${updated.display_name} → ${nextRole}`)
    } catch (err) {
      toast.error('Failed to update role', (err as Error).message)
    }
  }

  const handleToggleActive = async (target: UserProfile) => {
    const nextActive = !(target.active ?? true)
    try {
      const updated = await updateUser(target.user_id, { active: nextActive })
      setUsers((prev) => prev.map((u) => (u.user_id === target.user_id ? updated : u)))
      toast.info(
        nextActive ? 'Account activated' : 'Account deactivated',
        updated.display_name,
      )
    } catch (err) {
      toast.error('Failed to update status', (err as Error).message)
    }
  }

  return (
    <section className="settings-section">
      <div className="section-title">
        <div>
          <h3>Users & Role-Based Access Control</h3>
          <span className="form-hint">
            Manage server user profiles, team organization scope, and RBAC roles.
          </span>
        </div>
        <button type="button" className="btn-primary" onClick={() => setIsModalOpen(true)}>
          <UserPlus width={13} height={13} /> Add User
        </button>
      </div>

      {errorMsg && <div className="error-banner">{errorMsg}</div>}

      <table className="credentials-table">
        <thead>
          <tr>
            <th>User</th>
            <th>Email</th>
            <th>Org Scope</th>
            <th>Role</th>
            <th>Status</th>
            <th>Actions</th>
          </tr>
        </thead>
        <tbody>
          {loading ? (
            <tr>
              <td colSpan={6} style={{ textAlign: 'center', color: 'var(--faint)', padding: 20 }}>
                <span className="spinner" /> Loading users…
              </td>
            </tr>
          ) : users.length === 0 ? (
            <tr>
              <td colSpan={6} style={{ textAlign: 'center', color: 'var(--faint)', padding: 20 }}>
                No user accounts found.
              </td>
            </tr>
          ) : (
            users.map((u) => {
              const isActive = u.active ?? true
              const isSelf = currentUser?.user_id === u.user_id
              return (
                <tr key={u.user_id} className="credential-row">
                  <td>
                    <b style={{ color: 'var(--hi)' }}>{u.display_name}</b>
                    <div className="file-meta mono">{u.user_id}</div>
                  </td>
                  <td>{u.email || <span className="dim">—</span>}</td>
                  <td>
                    {u.org_id ? (
                      <span className="credential-mask">{u.org_id}</span>
                    ) : (
                      <span className="dim">personal</span>
                    )}
                  </td>
                  <td>
                    <select
                      className="input"
                      style={{ width: 120, padding: '4px 8px' }}
                      aria-label={`Role for ${u.display_name}`}
                      value={u.role ?? 'reviewer'}
                      onChange={(e) => handleRoleChange(u, e.target.value as Role)}
                    >
                      <option value="admin">admin</option>
                      <option value="reviewer">reviewer</option>
                      <option value="viewer">viewer</option>
                    </select>
                  </td>
                  <td>
                    <span className={`chip ${isActive ? 'chip-green' : 'chip-red'}`}>
                      {isActive ? 'active' : 'disabled'}
                    </span>
                  </td>
                  <td>
                    <button
                      type="button"
                      className={isActive ? 'btn-danger-outline' : 'btn btn-xs'}
                      disabled={isSelf && isActive}
                      title={isSelf && isActive ? 'Cannot deactivate your own active account' : undefined}
                      onClick={() => handleToggleActive(u)}
                    >
                      {isActive ? 'Deactivate' : 'Activate'}
                    </button>
                  </td>
                </tr>
              )
            })
          )}
        </tbody>
      </table>

      {isModalOpen && (
        <div className="upload-modal-overlay" onClick={() => !submitting && setIsModalOpen(false)}>
          <div
            className="upload-modal"
            onClick={(e) => e.stopPropagation()}
            role="dialog"
            aria-modal="true"
            aria-label="Create user profile"
          >
            <div className="upload-modal-header">
              <h3>Create User Profile</h3>
              <button
                type="button"
                className="icon-btn"
                onClick={() => setIsModalOpen(false)}
                aria-label="Close"
              >
                ✕
              </button>
            </div>
            {formError && <div className="error-banner">{formError}</div>}
            <form onSubmit={handleCreate} style={{ display: 'flex', flexDirection: 'column', gap: 14 }}>
              <div className="form-group">
                <label htmlFor="new-user-name">Display Name</label>
                <input
                  id="new-user-name"
                  type="text"
                  placeholder="Jane Reviewer"
                  value={displayName}
                  onChange={(e) => setDisplayName(e.target.value)}
                  required
                />
              </div>
              <div className="form-group">
                <label htmlFor="new-user-email">Email</label>
                <input
                  id="new-user-email"
                  type="email"
                  placeholder="jane@company.com"
                  value={email}
                  onChange={(e) => setEmail(e.target.value)}
                  required
                />
              </div>
              <div className="form-group">
                <label htmlFor="new-user-password">Temporary Password</label>
                <input
                  id="new-user-password"
                  type="password"
                  placeholder="Minimum 8 characters"
                  value={password}
                  onChange={(e) => setPassword(e.target.value)}
                  minLength={8}
                  required
                />
              </div>
              <div className="form-grid">
                <div className="form-group">
                  <label htmlFor="new-user-role">Role</label>
                  <select
                    id="new-user-role"
                    value={role}
                    onChange={(e) => setRole(e.target.value as Role)}
                  >
                    <option value="reviewer">Reviewer (edit & approve)</option>
                    <option value="viewer">Viewer (read-only)</option>
                    <option value="admin">Admin (full control)</option>
                  </select>
                </div>
                <div className="form-group">
                  <label htmlFor="new-user-org">Org ID (optional)</label>
                  <input
                    id="new-user-org"
                    type="text"
                    placeholder="e.g. org_finance_team"
                    value={orgId}
                    onChange={(e) => setOrgId(e.target.value)}
                  />
                </div>
              </div>
              <div className="upload-modal-actions">
                <button
                  type="button"
                  className="btn"
                  onClick={() => setIsModalOpen(false)}
                  disabled={submitting}
                >
                  Cancel
                </button>
                <button type="submit" className="btn-primary" disabled={submitting}>
                  {submitting ? <span className="spinner" /> : null}
                  {submitting ? 'Creating…' : 'Create User'}
                </button>
              </div>
            </form>
          </div>
        </div>
      )}
    </section>
  )
}