import { useCallback, useEffect, useMemo, useRef, useState, type FC } from 'react'
import type { AuthSession, Platform } from '@/platform'
import { ErrorBoundary } from '@/app/error-boundary'
import { DashboardView } from '@/features/dashboard/DashboardView'
import { CashierView } from '@/features/cashier/CashierView'
import { InventoryView } from '@/features/inventory/InventoryView'
import { PurchasingView } from '@/features/purchasing/PurchasingView'
import { ReportsView } from '@/features/reports/ReportsView'
import { TeamView } from '@/features/team/TeamView'
import { InboxView } from '@/features/inbox/InboxView'
import { SettingsView } from '@/features/settings/SettingsView'
import { loadWorkstationPrefs, saveWorkstationPrefs } from '@/shared/workstationPrefs'
import { CommandPalette, type PaletteCommand } from './CommandPalette'
import { ShellIcon, type ShellIconName } from './icons'

export type WorkstationTab =
  | 'dashboard'
  | 'cashier'
  | 'inventory'
  | 'purchasing'
  | 'reports'
  | 'team'
  | 'inbox'
  | 'settings'

interface NavItem {
  readonly tab: WorkstationTab
  readonly label: string
  readonly title: string
  readonly icon: ShellIconName
  /**
   * The permission code the server actually enforces for this page's reads
   * (provision.py). The shell used to gate on invented codes
   * (`dashboard:read`, `team:manage`, `inbox:read`…) that no role holds, so
   * every non-owner was locked out of pages the server would have served.
   * Null = always shown: the cashier is the workstation's reason to exist,
   * and Settings must stay reachable to fix the server address/printer.
   */
  readonly permission: string | null
}

const NAV: readonly NavItem[] = [
  { tab: 'cashier', label: 'نقطة البيع (الكاشير)', title: 'نقطة البيع والكاشير', icon: 'cashier', permission: null },
  { tab: 'dashboard', label: 'لوحة التحكم', title: 'لوحة التحكم والمؤشرات', icon: 'dashboard', permission: 'analytics:read' },
  { tab: 'inventory', label: 'إدارة المخزون', title: 'المخزون والجرد الدوري', icon: 'inventory', permission: 'inventory:read' },
  { tab: 'purchasing', label: 'المشتريات والموردون', title: 'المشتريات وإدارة الموردين', icon: 'purchasing', permission: 'purchasing:read' },
  { tab: 'reports', label: 'التقارير والتحليلات', title: 'التقارير المالية والتحليلات', icon: 'reports', permission: 'orders:read' },
  { tab: 'team', label: 'الموظفون والصلاحيات', title: 'إدارة الموظفين وفريق العمل', icon: 'team', permission: 'settings:read' },
  { tab: 'inbox', label: 'صندوق الوارد الموحد', title: 'صندوق الوارد وخدمة العملاء', icon: 'inbox', permission: 'conversations:read' },
  { tab: 'settings', label: 'الإعدادات والأجهزة', title: 'إعدادات المنظومة والمحطة', icon: 'settings', permission: null },
]

const isTab = (value: string | undefined): value is WorkstationTab =>
  NAV.some((item) => item.tab === value)

export const AppShell: FC<{
  readonly platform: Platform
  readonly session?: AuthSession | null
  readonly onLogout?: () => void
  readonly apiBaseUrl: string
  readonly onSaveUrl: (url: string) => void
}> = ({ platform, session, onLogout, apiBaseUrl, onSaveUrl }) => {
  const [activeTab, setActiveTab] = useState<WorkstationTab>('cashier')
  const [paletteOpen, setPaletteOpen] = useState(false)
  const [accountOpen, setAccountOpen] = useState(false)
  const [unread, setUnread] = useState<number | null>(null)
  const [queuedSales, setQueuedSales] = useState(0)
  const accountRef = useRef<HTMLDivElement>(null)

  // The badge reports the machine's network state and nothing more. It used
  // to render a permanent green "متصل: <raw API URL>" — claiming a live
  // server connection nobody had checked, offline included.
  const [isOnline, setIsOnline] = useState<boolean>(
    typeof navigator === 'undefined' ? true : navigator.onLine,
  )
  useEffect(() => {
    const goOnline = (): void => setIsOnline(true)
    const goOffline = (): void => setIsOnline(false)
    window.addEventListener('online', goOnline)
    window.addEventListener('offline', goOffline)
    return () => {
      window.removeEventListener('online', goOnline)
      window.removeEventListener('offline', goOffline)
    }
  }, [])

  // No session (or a session without codes) means no grants, never all of
  // them: `permissions ?? ['*']` used to open every page to a missing
  // session. The codes themselves come from the server (GET roles/me at
  // login), so an admin without purchasing:read simply does not see
  // purchasing — the same answer the server would give.
  const permissions = useMemo(() => session?.user?.permissions ?? [], [session])
  const hasPerm = useCallback(
    (perm: string | null): boolean =>
      perm === null || permissions.includes('*') || permissions.includes(perm),
    [permissions],
  )
  const visibleNav = useMemo(() => NAV.filter((item) => hasPerm(item.permission)), [hasPerm])

  const goTo = useCallback(
    (tab: WorkstationTab): void => {
      setActiveTab(tab)
      setAccountOpen(false)
      void saveWorkstationPrefs(platform, { lastTab: tab }).catch(() => {})
    },
    [platform],
  )

  // Reopen where the cashier left off — if that page is still theirs.
  useEffect(() => {
    let alive = true
    void loadWorkstationPrefs(platform).then((prefs) => {
      if (!alive || !isTab(prefs.lastTab)) return
      const item = NAV.find((nav) => nav.tab === prefs.lastTab)
      if (item && hasPerm(item.permission)) setActiveTab(item.tab)
    })
    return () => {
      alive = false
    }
    // Once at mount; permission changes arrive with a fresh session mount.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [platform])

  // Inbox unread, from the same read model the inbox page uses. A failed
  // read keeps the last known count instead of claiming zero.
  const canReadInbox = hasPerm('conversations:read')
  useEffect(() => {
    if (!canReadInbox) return
    let alive = true
    const read = async (): Promise<void> => {
      try {
        const res = await platform.http.request<{
          items?: readonly { unread_count?: number }[]
        }>('inbox?limit=50')
        if (!alive || !Array.isArray(res?.items)) return
        setUnread(res.items.reduce<number>((sum: number, item: { unread_count?: number }) => sum + (item.unread_count ?? 0), 0))
      } catch {
        // Keep the last known badge; the inbox page itself reports errors.
      }
    }
    void read()
    const timer = setInterval(() => void read(), 60_000)
    return () => {
      alive = false
      clearInterval(timer)
    }
  }, [platform.http, canReadInbox, activeTab])

  // Queued offline sales, counted from the durable outbox document itself:
  // the shell must say a sale has not reached the server even when the
  // cashier is looking at another page.
  useEffect(() => {
    let alive = true
    const read = async (): Promise<void> => {
      try {
        const raw = await platform.storage.read('outbox.json')
        if (!alive) return
        if (!raw) {
          setQueuedSales(0)
          return
        }
        const parsed: unknown = JSON.parse(raw)
        const entries =
          parsed && typeof parsed === 'object'
            ? (parsed as { entries?: unknown }).entries
            : null
        setQueuedSales(Array.isArray(entries) ? entries.length : 0)
      } catch {
        // An unreadable outbox is the cashier screen's error to surface.
      }
    }
    void read()
    const timer = setInterval(() => void read(), 15_000)
    return () => {
      alive = false
      clearInterval(timer)
    }
  }, [platform.storage, activeTab])

  // Ctrl+K palette + Alt+1…8 direct navigation, shell-wide.
  useEffect(() => {
    const onKeyDown = (e: KeyboardEvent): void => {
      // e.code is the physical key: on an Arabic layout Ctrl+K
      // reports key «ن», so key === 'k' never fired there.
      if ((e.ctrlKey || e.metaKey) && (e.code === 'KeyK' || e.key.toLowerCase() === 'k')) {
        e.preventDefault()
        setPaletteOpen((open) => !open)
        return
      }
      if (e.altKey && /^[1-8]$/.test(e.key)) {
        const item = visibleNav[Number(e.key) - 1]
        if (item) {
          e.preventDefault()
          goTo(item.tab)
        }
      }
    }
    window.addEventListener('keydown', onKeyDown)
    return () => window.removeEventListener('keydown', onKeyDown)
  }, [visibleNav, goTo])

  useEffect(() => {
    // Layer order: palette (zIndex 1200) above account menu (1100) above
    // the cashier modal (.modal-overlay's 1000) — one Escape or one click
    // closes only the top layer the user sees. While the palette is open
    // it owns both, so the menu stands down entirely: no Escape capture
    // (a listener registered earlier would fire first and close the menu
    // from behind the palette) and no outside-mousedown (a press inside
    // the palette card would close the menu underneath it, and a press on
    // its overlay would close both layers at once). Closing the palette
    // re-runs this effect and re-arms the menu. With no palette, the menu
    // is the top layer, so it captures Escape and stops it before the
    // cashier's window handler can also close the modal beneath it.
    if (!accountOpen || paletteOpen) return
    const onPointerDown = (e: MouseEvent): void => {
      if (accountRef.current && !accountRef.current.contains(e.target as Node)) {
        setAccountOpen(false)
      }
    }
    window.addEventListener('mousedown', onPointerDown)
    const onKeyDown = (e: KeyboardEvent): void => {
      if (e.key !== 'Escape') return
      e.preventDefault()
      e.stopPropagation()
      setAccountOpen(false)
    }
    window.addEventListener('keydown', onKeyDown, true)
    return () => {
      window.removeEventListener('mousedown', onPointerDown)
      window.removeEventListener('keydown', onKeyDown, true)
    }
  }, [accountOpen, paletteOpen])

  const commands: readonly PaletteCommand[] = useMemo(
    () => [
      ...visibleNav.map((item, index) => ({
        id: `go-${item.tab}`,
        label: item.label,
        hint: `Alt+${index + 1}`,
        icon: item.icon,
        run: () => goTo(item.tab),
      })),
      {
        id: 'cashier-pay',
        label: 'الكاشير: إتمام الدفع',
        hint: 'F2 داخل الكاشير',
        icon: 'cashier' as const,
        run: () => goTo('cashier'),
      },
      {
        id: 'cashier-held',
        label: 'الكاشير: تعليق الفاتورة',
        hint: 'F4 داخل الكاشير',
        icon: 'cashier' as const,
        run: () => goTo('cashier'),
      },
      {
        id: 'cashier-return',
        label: 'الكاشير: مرتجع أو استبدال',
        icon: 'cashier' as const,
        run: () => goTo('cashier'),
      },
      {
        id: 'cashier-shift',
        label: 'الكاشير: إدارة الوردية',
        icon: 'cashier' as const,
        run: () => goTo('cashier'),
      },
    ],
    [visibleNav, goTo],
  )

  const activeItem = NAV.find((item) => item.tab === activeTab) ?? NAV[0]!

  return (
    <div className="workstation" dir="rtl">
      <aside className="workstation__sidebar">
        <div className="workstation__brand">
          <div className="workstation__brand-title">فهرس FIHRIST</div>
          <span style={{ fontSize: '0.7rem', color: '#94a3b8' }}>محطة العمل</span>
        </div>

        <nav className="workstation__nav" aria-label="التنقل الرئيسي">
          {visibleNav.map((item) => (
            <button
              key={item.tab}
              type="button"
              className={`workstation__nav-item ${activeTab === item.tab ? 'workstation__nav-item--active' : ''}`}
              style={item.tab === 'settings' ? { marginTop: 'auto' } : undefined}
              aria-current={activeTab === item.tab ? 'page' : undefined}
              onClick={() => goTo(item.tab)}
            >
              <ShellIcon name={item.icon} />
              <span style={{ flex: 1 }}>{item.label}</span>
              {item.tab === 'inbox' && unread !== null && unread > 0 && (
                <span
                  aria-label={`${unread} محادثة غير مقروءة`}
                  style={{
                    background: '#dc2626',
                    color: '#fff',
                    fontSize: '0.72rem',
                    fontWeight: 700,
                    padding: '0.05rem 0.45rem',
                    borderRadius: '999px',
                  }}
                >
                  {unread}
                </span>
              )}
            </button>
          ))}
        </nav>
      </aside>

      <main className="workstation__main">
        <header className="workstation__topbar">
          <div>
            <h1 className="workstation__topbar-title">{activeItem.title}</h1>
            <div style={{ fontSize: '0.75rem', color: 'var(--fh-ink-muted)' }}>
              المتجر: <strong>{session?.tenant?.name ?? '—'}</strong>
              {session?.branch?.name ? (
                <>
                  {' '}| الفرع: <strong>{session.branch.name}</strong>
                </>
              ) : null}
              {' '}| المستخدم: <strong>{session?.user?.name ?? '—'}</strong>
            </div>
          </div>

          <div className="workstation__topbar-actions">
            <button
              type="button"
              onClick={() => setPaletteOpen(true)}
              title="لوحة الأوامر (Ctrl+K)"
              style={{
                display: 'inline-flex',
                alignItems: 'center',
                gap: '0.4rem',
                padding: '0.35rem 0.65rem',
                border: '1px solid var(--fh-line)',
                borderRadius: 'var(--fh-radius)',
                background: 'var(--fh-surface)',
                color: 'var(--fh-ink-muted)',
                cursor: 'pointer',
                fontSize: '0.8rem',
              }}
            >
              <ShellIcon name="command" size={15} />
              بحث وأوامر
              <span dir="ltr" style={{ fontSize: '0.72rem' }}>Ctrl+K</span>
            </button>
            {queuedSales > 0 && (
              <button
                type="button"
                className="workstation__badge workstation__badge--offline"
                style={{ border: 'none', cursor: 'pointer', font: 'inherit', fontSize: '0.8rem' }}
                title="مبيعات محفوظة على هذا الجهاز ولم تصل الخادم بعد — افتح الكاشير لمتابعة المزامنة"
                onClick={() => goTo('cashier')}
              >
                {queuedSales} بيع معلّق لم يصل الخادم
              </button>
            )}
            <span
              className={`workstation__badge ${isOnline ? 'workstation__badge--online' : 'workstation__badge--offline'}`}
              title={apiBaseUrl}
              role="status"
            >
              {isOnline ? '● متصل بالشبكة' : '● غير متصل بالشبكة'}
            </span>

            <div ref={accountRef} style={{ position: 'relative' }}>
              <button
                type="button"
                aria-haspopup="menu"
                aria-expanded={accountOpen}
                onClick={() => setAccountOpen((open) => !open)}
                style={{
                  display: 'inline-flex',
                  alignItems: 'center',
                  gap: '0.45rem',
                  padding: '0.35rem 0.65rem',
                  border: '1px solid var(--fh-line)',
                  borderRadius: '999px',
                  background: 'var(--fh-surface)',
                  color: 'var(--fh-ink)',
                  cursor: 'pointer',
                  fontSize: '0.85rem',
                  fontWeight: 600,
                }}
              >
                {session?.user?.name ?? 'الحساب'}
                <span aria-hidden="true" style={{ fontSize: '0.65rem' }}>▾</span>
              </button>
              {accountOpen && (
                <div
                  role="menu"
                  style={{
                    position: 'absolute',
                    insetInlineEnd: 0,
                    top: 'calc(100% + 0.4rem)',
                    minWidth: '230px',
                    background: 'var(--fh-surface)',
                    border: '1px solid var(--fh-line)',
                    borderRadius: 'var(--fh-radius)',
                    boxShadow: '0 10px 25px rgba(0,0,0,0.15)',
                    padding: '0.5rem',
                    zIndex: 1100,
                  }}
                >
                  <div style={{ padding: '0.4rem 0.6rem', borderBottom: '1px solid var(--fh-line)', marginBottom: '0.4rem' }}>
                    <div style={{ fontWeight: 700, fontSize: '0.9rem' }}>{session?.user?.name ?? '—'}</div>
                    <div style={{ fontSize: '0.78rem', color: 'var(--fh-ink-muted)', direction: 'ltr', textAlign: 'end' }}>
                      {session?.user?.email ?? ''}
                    </div>
                    <div style={{ fontSize: '0.78rem', color: 'var(--fh-ink-muted)' }}>
                      {session?.tenant?.name ?? ''}
                    </div>
                  </div>
                  <button
                    type="button"
                    role="menuitem"
                    className="workstation__nav-item"
                    style={{ color: 'var(--fh-ink)' }}
                    onClick={() => goTo('settings')}
                  >
                    <ShellIcon name="settings" />
                    <span>الإعدادات والأجهزة</span>
                  </button>
                  {onLogout && (
                    <button
                      type="button"
                      role="menuitem"
                      className="workstation__nav-item"
                      style={{ color: 'var(--fh-danger)' }}
                      onClick={() => {
                        setAccountOpen(false)
                        onLogout()
                      }}
                    >
                      <ShellIcon name="logout" />
                      <span>تسجيل الخروج</span>
                    </button>
                  )}
                </div>
              )}
            </div>
          </div>
        </header>

        <div style={{ flex: 1, minHeight: 0, overflow: 'hidden', display: 'flex', flexDirection: 'column' }}>
          {/* One boundary per page: a broken reports table must not take
              the till down with it. */}
          <ErrorBoundary key={activeTab} onFatal={() => {}}>
            {activeTab === 'cashier' && (
              <CashierView platform={platform} paletteOpen={paletteOpen} accountMenuOpen={accountOpen} />
            )}
            {activeTab === 'dashboard' && (
              <DashboardView platform={platform} onNavigate={goTo} />
            )}
            {activeTab === 'inventory' && <InventoryView platform={platform} />}
            {activeTab === 'purchasing' && <PurchasingView platform={platform} />}
            {activeTab === 'reports' && <ReportsView platform={platform} />}
            {activeTab === 'team' && <TeamView platform={platform} />}
            {activeTab === 'inbox' && <InboxView platform={platform} />}
            {activeTab === 'settings' && (
              <SettingsView
                platform={platform}
                currentApiUrl={apiBaseUrl}
                onSaveUrl={onSaveUrl}
              />
            )}
          </ErrorBoundary>
        </div>
      </main>

      {paletteOpen && (
        <CommandPalette commands={commands} onClose={() => setPaletteOpen(false)} />
      )}
    </div>
  )
}
