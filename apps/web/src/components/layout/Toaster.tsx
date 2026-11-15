// apps/web/src/components/layout/Toaster.tsx

import React from 'react'
import { CheckCircle2, AlertTriangle, Info, X } from 'lucide-react'
import { useToastStore } from '../../lib/stores/toastStore'

const ICONS = {
  success: <CheckCircle2 className="w-4 h-4" width={16} height={16} />,
  error: <AlertTriangle width={16} height={16} />,
  info: <Info width={16} height={16} />,
}

export const Toaster: React.FC = () => {
  const toasts = useToastStore((s) => s.toasts)
  const dismiss = useToastStore((s) => s.dismiss)
  return (
    <div className="toaster" aria-live="polite" aria-atomic="false">
      {toasts.map((t) => (
        <div key={t.id} className={`toast toast-${t.kind}`} role="status">
          {ICONS[t.kind]}
          <div className="toast-text">
            <div className="toast-title">{t.title}</div>
            {t.message && <div className="toast-msg">{t.message}</div>}
          </div>
          <button type="button" className="icon-btn" onClick={() => dismiss(t.id)} aria-label="Dismiss notification">
            <X width={13} height={13} />
          </button>
        </div>
      ))}
    </div>
  )
}