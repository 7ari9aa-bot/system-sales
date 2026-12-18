import { useEffect, useMemo, useRef, useState, type FC } from 'react'
import { ShellIcon, type ShellIconName } from './icons'

/**
 * Ctrl+K: every workstation destination and the cashier's standing actions
 * from one keyboard-first list — type to filter, arrows to move, Enter to
 * go, Escape to close. The till already speaks F2/F4, as on the web; this is the
 * same idea for the whole shell, so a cashier never hunts the sidebar
 * with a customer waiting.
 *
 * Actions are only the ones the shell can truly perform: switching tabs.
 * Cashier actions keep their web F-keys (F2 pay, F4 hold) inside the
 * cashier screen, where their state lives — the palette takes you there
 * and names the key, it does not fake the action from outside.
 */

export interface PaletteCommand {
  readonly id: string
  readonly label: string
  readonly hint?: string
  readonly icon: ShellIconName
  readonly run: () => void
}

export const CommandPalette: FC<{
  readonly commands: readonly PaletteCommand[]
  readonly onClose: () => void
}> = ({ commands, onClose }) => {
  const [query, setQuery] = useState('')
  const [highlight, setHighlight] = useState(0)
  const inputRef = useRef<HTMLInputElement>(null)

  useEffect(() => {
    inputRef.current?.focus()
  }, [])

  // Escape belongs to the palette layer wherever focus sits inside it
  // (search input, an option button, the card): capture it before any
  // window handler beneath the palette — the cashier modal, the account
  // menu — can see it, so one Escape closes only the top layer and
  // never leaks through to what is behind it.
  useEffect(() => {
    const onKeyDown = (e: KeyboardEvent): void => {
      if (e.key !== 'Escape') return
      e.preventDefault()
      e.stopPropagation()
      onClose()
    }
    window.addEventListener('keydown', onKeyDown, true)
    return () => window.removeEventListener('keydown', onKeyDown, true)
  }, [onClose])

  const visible = useMemo(() => {
    const q = query.trim().toLowerCase()
    if (!q) return commands
    return commands.filter(
      (command) =>
        command.label.toLowerCase().includes(q) ||
        (command.hint ?? '').toLowerCase().includes(q),
    )
  }, [commands, query])

  const runHighlighted = (): void => {
    const command = visible[highlight]
    if (!command) return
    onClose()
    command.run()
  }

  return (
    // Layer order, top to bottom: palette (1200) above the account menu
    // (1100) above the cashier modal (.modal-overlay's 1000). The shared
    // overlay class stays at the modal layer for every other dialog; the
    // palette alone is raised, so the menu can never paint or take clicks
    // above the palette's dimmed backdrop.
    <div
      className="modal-overlay"
      style={{ zIndex: 1200 }}
      role="dialog"
      aria-modal="true"
      aria-label="لوحة الأوامر"
      onClick={onClose}
    >
      <div
        className="modal-card"
        style={{ maxWidth: '520px', width: '100%', alignSelf: 'flex-start', marginTop: '12vh' }}
        onClick={(e) => e.stopPropagation()}
      >
        <div style={{ padding: '0.85rem 1rem', borderBottom: '1px solid var(--fh-line)' }}>
          <input
            ref={inputRef}
            type="text"
            className="pos-search-input"
            style={{ width: '100%', boxSizing: 'border-box' }}
            placeholder="ابحث عن صفحة أو إجراء…"
            aria-label="بحث في الأوامر"
            value={query}
            onChange={(e) => { setQuery(e.target.value); setHighlight(0) }}
            onKeyDown={(e) => {
              if (e.key === 'ArrowDown') {
                e.preventDefault()
                setHighlight((h) => Math.min(h + 1, Math.max(visible.length - 1, 0)))
              } else if (e.key === 'ArrowUp') {
                e.preventDefault()
                setHighlight((h) => Math.max(h - 1, 0))
              } else if (e.key === 'Enter') {
                e.preventDefault()
                runHighlighted()
              }
            }}
          />
        </div>
        <div role="listbox" aria-label="الأوامر المتاحة" style={{ maxHeight: '50vh', overflowY: 'auto', padding: '0.4rem' }}>
          {visible.length === 0 ? (
            <div style={{ padding: '1rem', color: 'var(--fh-ink-muted)', textAlign: 'center' }}>
              لا أمر مطابق لهذا البحث.
            </div>
          ) : (
            visible.map((command, index) => (
              <button
                key={command.id}
                type="button"
                role="option"
                aria-selected={index === highlight}
                onMouseEnter={() => setHighlight(index)}
                onClick={() => {
                  onClose()
                  command.run()
                }}
                style={{
                  display: 'flex',
                  alignItems: 'center',
                  gap: '0.65rem',
                  width: '100%',
                  padding: '0.6rem 0.75rem',
                  border: 'none',
                  borderRadius: 'var(--fh-radius)',
                  background: index === highlight ? 'rgba(15, 107, 92, 0.1)' : 'transparent',
                  color: 'var(--fh-ink)',
                  cursor: 'pointer',
                  fontSize: '0.95rem',
                  textAlign: 'start',
                }}
              >
                <ShellIcon name={command.icon} />
                <span style={{ flex: 1 }}>{command.label}</span>
                {command.hint && (
                  <span style={{ fontSize: '0.78rem', color: 'var(--fh-ink-muted)' }}>{command.hint}</span>
                )}
              </button>
            ))
          )}
        </div>
        <div
          style={{
            padding: '0.55rem 1rem',
            borderTop: '1px solid var(--fh-line)',
            fontSize: '0.78rem',
            color: 'var(--fh-ink-muted)',
            display: 'flex',
            gap: '1rem',
          }}
        >
          <span>الأسهم للتنقل</span>
          <span>Enter للفتح</span>
          <span>Esc للإغلاق</span>
        </div>
      </div>
    </div>
  )
}
