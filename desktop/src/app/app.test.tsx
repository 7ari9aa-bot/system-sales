import { render, screen } from '@testing-library/react'
import { describe, expect, it, vi } from 'vitest'

import { App } from '@/app/App'
import { ErrorBoundary } from '@/app/error-boundary'
import { createNoopPlatform } from '@/platform'
import type { Platform } from '@/platform'

function platformWithBaseUrl(apiBaseUrl: string | null): Platform {
  return createNoopPlatform({ apiBaseUrl })
}

function renderApp(platform: Platform) {
  return render(
    <ErrorBoundary onFatal={vi.fn()}>
      <App platform={platform} />
    </ErrorBoundary>,
  )
}

/**
 * Phase 0 ships no screens, but it ships the states every later screen inherits:
 * loading, configuration-required, and ready. A feature that arrives in Phase 4
 * has to find these already handled, not invent them per screen.
 */
describe('<App> boot states', () => {
  it('waits without guessing while the address is unresolved', () => {
    const never = new Promise<string | null>(() => {})
    const pending: Platform = { ...createNoopPlatform({}), runtime: { apiBaseUrl: () => never } }

    renderApp(pending)

    expect(screen.getByRole('status').textContent).toContain('جارٍ تجهيز')
  })

  it('says what is missing instead of pointing at a host nobody chose', async () => {
    renderApp(platformWithBaseUrl(null))

    expect(await screen.findByText(/لم يُضبط عنوان الخادم/)).toBeTruthy()
    expect(screen.getByText('Fihrist')).toBeTruthy()
  })

  it('refuses an address that would send a bearer over plain http', async () => {
    renderApp(platformWithBaseUrl('http://api.fihrist.app'))

    expect(await screen.findByText(/https/)).toBeTruthy()
    expect(screen.queryByRole('status')).toBeNull()
  })

  it('enters the workstation once the address validates, without printing the raw URL', async () => {
    renderApp(platformWithBaseUrl('https://api.fihrist.app/api/v1/'))

    // The connection badge reports network state; the raw API address is a
    // tooltip, not a permanent green claim of a checked server connection.
    expect(await screen.findByText(/متصل بالشبكة/)).toBeTruthy()
    expect(screen.queryByText(/api\.fihrist\.app/)).toBeNull()
    expect(screen.queryByText(/#42/)).toBeNull()
  })

  it('renders login view when server is configured but session is unauthenticated', async () => {
    const unauthedPlatform = createNoopPlatform({
      apiBaseUrl: 'https://api.fihrist.app/api/v1/',
      initialSession: null,
    })
    renderApp(unauthedPlatform)

    expect(await screen.findByText(/تسجيل الدخول إلى محطة العمل ونقطة البيع/)).toBeTruthy()
    expect(screen.getByLabelText(/البريد الإلكتروني/)).toBeTruthy()
    expect(screen.getByLabelText(/كلمة المرور/)).toBeTruthy()
  })
})
