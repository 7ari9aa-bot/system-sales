import type { FC } from 'react'

/**
 * The three honest states every workstation page owes the shop: still
 * loading, failed to load (with a way to retry), and loaded-but-empty.
 * A page that cannot read the server must look broken, never stocked with
 * sample rows; a page with no rows yet must say so instead of inventing
 * activity. Copy is formal Arabic throughout, per the product rule.
 */
export const PageLoading: FC<{ readonly label?: string }> = ({ label = 'جارٍ التحميل من الخادم…' }) => (
  <div role="status" style={{ padding: '2rem 1rem', textAlign: 'center', color: 'var(--fh-ink-muted)' }}>
    {label}
  </div>
)

export const PageError: FC<{
  readonly message: string
  readonly onRetry?: () => void
}> = ({ message, onRetry }) => (
  <div
    role="alert"
    style={{
      padding: '1rem',
      background: 'rgba(239, 68, 68, 0.08)',
      border: '1px solid #ef4444',
      color: '#991b1b',
      borderRadius: 'var(--fh-radius)',
      display: 'flex',
      justifyContent: 'space-between',
      alignItems: 'center',
      gap: '1rem',
      flexWrap: 'wrap',
    }}
  >
    <span>{message}</span>
    {onRetry && (
      <button type="button" className="boot__button" onClick={onRetry}>
        إعادة المحاولة
      </button>
    )}
  </div>
)

export const PageEmpty: FC<{ readonly message: string }> = ({ message }) => (
  <div style={{ padding: '2rem 1rem', textAlign: 'center', color: 'var(--fh-ink-muted)' }}>{message}</div>
)

export const PageNotice: FC<{ readonly message: string }> = ({ message }) => (
  <div
    role="status"
    style={{
      padding: '0.75rem 1rem',
      background: 'rgba(15, 107, 92, 0.08)',
      border: '1px solid var(--fh-accent)',
      color: 'var(--fh-accent)',
      borderRadius: 'var(--fh-radius)',
      fontWeight: 600,
      fontSize: '0.9rem',
    }}
  >
    {message}
  </div>
)
