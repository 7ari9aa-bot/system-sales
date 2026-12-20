import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import { describe, expect, it, vi } from 'vitest'

import { AppShell } from './AppShell'
import { createNoopPlatform } from '@/platform'
import type { AuthSession, Platform } from '@/platform'

/**
 * The shell used to gate navigation on invented permission codes and open
 * every page when the session was missing. These tests pin the real
 * codes, the command palette, the badges, and last-tab restore.
 */

function sessionWith(permissions: string[]): AuthSession {
  return {
    token: 't',
    user: { id: 'u1', name: 'منى', email: 'mona@store.test', role: 'cashier', permissions },
    tenant: { id: 't1', name: 'متجر الأمل', subdomain: 'amal' },
  }
}

function setup(permissions: string[], backing = new Map<string, string>(), tillReady = false) {
  const platform: Platform = {
    ...createNoopPlatform({ storageBacking: backing }),
    http: {
      request: vi.fn((endpoint: string) => {
        if (endpoint.startsWith('inbox')) {
          return Promise.resolve({
            items: [{ id: 'c1', channel: 'whatsapp', unread_count: 3 }],
          })
        }
        if (tillReady && endpoint.startsWith('pos/stock')) {
          return Promise.resolve([
            {
              variant_id: 'v1',
              product_title: 'قميص أكسفورد كلاسيك أبيض',
              sku: 'SHIRT-OX-WHT',
              barcode: '628100100101',
              price: '185.00',
              category: 'ملابس',
            },
          ])
        }
        if (tillReady && endpoint === 'pos/registers') {
          return Promise.resolve([{ id: 'reg-1' }])
        }
        if (tillReady && endpoint.endsWith('/working-session')) {
          return Promise.resolve({
            started: true,
            session: { id: 'sess-1', opened_at: '2026-12-15T06:00:00Z', opening_float: '500.00' },
          })
        }
        return Promise.resolve({ items: [] })
      }) as Platform['http']['request'],
    },
  }
  const utils = render(
    <AppShell
      platform={platform}
      session={sessionWith(permissions)}
      onLogout={vi.fn()}
      apiBaseUrl="https://api.store.test"
      onSaveUrl={vi.fn()}
    />,
  )
  return { ...utils, platform, backing }
}

describe('<AppShell> navigation follows real server permissions', () => {
  it('shows only the pages a cashier grant covers, plus cashier and settings', async () => {
    setup(['orders:read', 'orders:write', 'inventory:read', 'conversations:read', 'analytics:read'])
    expect(screen.getByText('نقطة البيع (الكاشير)')).toBeTruthy()
    expect(screen.getByText('لوحة التحكم')).toBeTruthy()
    expect(screen.getByText('إدارة المخزون')).toBeTruthy()
    expect(screen.getByText('صندوق الوارد الموحد')).toBeTruthy()
    expect(screen.getByText('التقارير والتحليلات')).toBeTruthy()
    // No purchasing:read / settings:read in the grant: no such pages.
    expect(screen.queryByText('المشتريات والموردون')).toBeNull()
    expect(screen.queryByText('الموظفون والصلاحيات')).toBeNull()
    expect(screen.getByText('الإعدادات والأجهزة')).toBeTruthy()
    // Unread badge from the inbox read model.
    await waitFor(() => expect(screen.getByLabelText('3 محادثة غير مقروءة')).toBeTruthy())
  })

  it('opens the command palette with Ctrl+K and navigates by keyboard', async () => {
    setup(['analytics:read', 'inventory:read'])
    // Arabic layout: physical K reports key «ن»; event.code identifies it.
    fireEvent.keyDown(window, { key: 'ن', code: 'KeyK', ctrlKey: true })
    const input = await screen.findByLabelText('بحث في الأوامر')
    fireEvent.change(input, { target: { value: 'مخزون' } })
    fireEvent.keyDown(input, { key: 'Enter' })
    await waitFor(() =>
      expect(screen.getByRole('heading', { name: 'المخزون والجرد الدوري' })).toBeTruthy(),
    )
  })

  it('Escape closes the palette only, not the cashier modal beneath it', async () => {
    setup([])
    fireEvent.click(await screen.findByText(/↩ مرتجع/))
    expect(await screen.findByText('مرتجع فاتورة')).toBeTruthy()
    fireEvent.keyDown(window, { key: 'k', ctrlKey: true })
    const input = await screen.findByLabelText('بحث في الأوامر')
    fireEvent.keyDown(input, { key: 'Escape' })
    await waitFor(() => expect(screen.queryByLabelText('بحث في الأوامر')).toBeNull())
    expect(screen.getByText('مرتجع فاتورة')).toBeTruthy()
    fireEvent.keyDown(window, { key: 'Escape' })
    await waitFor(() => expect(screen.queryByText('مرتجع فاتورة')).toBeNull())
  })

  it('Escape closes the palette from any focus inside it, leaking to nothing beneath', async () => {
    setup([])
    fireEvent.click(await screen.findByText(/↩ مرتجع/))
    expect(await screen.findByText('مرتجع فاتورة')).toBeTruthy()
    fireEvent.click(screen.getByRole('button', { name: /منى/ }))
    expect(screen.getByRole('menu')).toBeTruthy()
    fireEvent.keyDown(window, { key: 'k', ctrlKey: true })
    await screen.findByLabelText('بحث في الأوامر')
    // Focus sits on an option (Tab/click), not the search input: Escape
    // must still close the top layer only — not the cashier modal, and
    // not the account menu behind the palette.
    const option = screen.getAllByRole('option')[0] as HTMLElement
    option.focus()
    fireEvent.keyDown(option, { key: 'Escape' })
    await waitFor(() => expect(screen.queryByLabelText('بحث في الأوامر')).toBeNull())
    expect(screen.getByText('مرتجع فاتورة')).toBeTruthy()
    expect(screen.getByRole('menu')).toBeTruthy()
    // Next Escape closes the account menu only; the one after, the modal.
    fireEvent.keyDown(window, { key: 'Escape' })
    await waitFor(() => expect(screen.queryByRole('menu')).toBeNull())
    expect(screen.getByText('مرتجع فاتورة')).toBeTruthy()
    fireEvent.keyDown(window, { key: 'Escape' })
    await waitFor(() => expect(screen.queryByText('مرتجع فاتورة')).toBeNull())
  })

  it('Escape closes the account menu only, not the payment modal beneath it', async () => {
    setup([], new Map(), true)
    fireEvent.click((await screen.findByText('قميص أكسفورد كلاسيك أبيض')).closest('.pos-product-card')!)
    await waitFor(() => expect(screen.getByText(/الوردية مفتوحة/)).toBeTruthy())
    fireEvent.keyDown(window, { key: 'F2' })
    expect(screen.getByText('إتمام الدفع - الفاتورة')).toBeTruthy()
    fireEvent.click(screen.getByRole('button', { name: /منى/ }))
    expect(screen.getByRole('menu')).toBeTruthy()
    fireEvent.keyDown(window, { key: 'Escape' })
    await waitFor(() => expect(screen.queryByRole('menu')).toBeNull())
    expect(screen.getByText('إتمام الدفع - الفاتورة')).toBeTruthy()
    fireEvent.keyDown(window, { key: 'Escape' })
    await waitFor(() => expect(screen.queryByText('إتمام الدفع - الفاتورة')).toBeNull())
    expect(screen.getByText('سلة المبيعات (1)')).toBeTruthy()
  })

  it('Escape closes the account menu only, keeping returns state beneath it', async () => {
    setup([])
    fireEvent.click(await screen.findByText(/↩ مرتجع/))
    expect(await screen.findByText('مرتجع فاتورة')).toBeTruthy()
    const search = screen.getByPlaceholderText(/رقم الفاتورة أو اسم العميل/)
    fireEvent.change(search, { target: { value: 'REC-123' } })
    fireEvent.click(screen.getByRole('button', { name: /منى/ }))
    expect(screen.getByRole('menu')).toBeTruthy()
    fireEvent.keyDown(window, { key: 'Escape' })
    await waitFor(() => expect(screen.queryByRole('menu')).toBeNull())
    expect(screen.getByText('مرتجع فاتورة')).toBeTruthy()
    expect(screen.getByDisplayValue('REC-123')).toBeTruthy()
    fireEvent.keyDown(window, { key: 'Escape' })
    await waitFor(() => expect(screen.queryByText('مرتجع فاتورة')).toBeNull())
  })

  it('F2/F4 stay inert while the account menu is open above the till', async () => {
    setup([], new Map(), true)
    fireEvent.click((await screen.findByText('قميص أكسفورد كلاسيك أبيض')).closest('.pos-product-card')!)
    await waitFor(() => expect(screen.getByText(/الوردية مفتوحة/)).toBeTruthy())
    fireEvent.click(screen.getByRole('button', { name: /منى/ }))
    expect(screen.getByRole('menu')).toBeTruthy()
    fireEvent.keyDown(window, { key: 'F2' })
    fireEvent.keyDown(window, { key: 'F4' })
    expect(screen.queryByText('إتمام الدفع - الفاتورة')).toBeNull()
    expect(screen.queryByText(/عُلّقت السلة/)).toBeNull()
    expect(screen.getByText('سلة المبيعات (1)')).toBeTruthy()
    expect(screen.getByRole('menu')).toBeTruthy()
    // Once the menu closes the same key works again.
    fireEvent.keyDown(window, { key: 'Escape' })
    await waitFor(() => expect(screen.queryByRole('menu')).toBeNull())
    fireEvent.keyDown(window, { key: 'F2' })
    expect(screen.getByText('إتمام الدفع - الفاتورة')).toBeTruthy()
  })

  it('a click inside the palette card does not close the account menu beneath it', async () => {
    setup([])
    fireEvent.click(screen.getByRole('button', { name: /منى/ }))
    expect(screen.getByRole('menu')).toBeTruthy()
    fireEvent.keyDown(window, { key: 'k', ctrlKey: true })
    const input = await screen.findByLabelText('بحث في الأوامر')
    // Pressing inside the top layer must not reach the menu underneath:
    // the palette stays, and so does the menu behind it.
    fireEvent.mouseDown(input)
    expect(screen.getByLabelText('بحث في الأوامر')).toBeTruthy()
    expect(screen.getByRole('menu')).toBeTruthy()
    // Closing the palette re-arms the menu: the next outside press
    // closes the menu, one layer at a time.
    fireEvent.keyDown(input, { key: 'Escape' })
    await waitFor(() => expect(screen.queryByLabelText('بحث في الأوامر')).toBeNull())
    expect(screen.getByRole('menu')).toBeTruthy()
    fireEvent.mouseDown(document.body)
    await waitFor(() => expect(screen.queryByRole('menu')).toBeNull())
  })

  it('an overlay click closes the palette only; the next outside click closes the menu', async () => {
    setup([])
    fireEvent.click(screen.getByRole('button', { name: /منى/ }))
    const menu = screen.getByRole('menu')
    fireEvent.keyDown(window, { key: 'k', ctrlKey: true })
    const palette = await screen.findByRole('dialog', { name: 'لوحة الأوامر' })
    // The palette is the top layer visually too: it must paint (and
    // take clicks) above the account menu, never under it.
    expect(Number(palette.style.zIndex)).toBeGreaterThan(Number(menu.style.zIndex))
    // One full click on the dimmed overlay closes the palette alone —
    // mousedown must not also close the menu beneath it.
    fireEvent.mouseDown(palette)
    fireEvent.click(palette)
    await waitFor(() => expect(screen.queryByRole('dialog', { name: 'لوحة الأوامر' })).toBeNull())
    expect(screen.getByRole('menu')).toBeTruthy()
    fireEvent.mouseDown(document.body)
    await waitFor(() => expect(screen.queryByRole('menu')).toBeNull())
  })

  it('restores the last tab from workstation preferences', async () => {
    const backing = new Map<string, string>([
      ['workstation.json', JSON.stringify({ lastTab: 'dashboard' })],
    ])
    setup(['analytics:read'], backing)
    await waitFor(() =>
      expect(screen.getByRole('heading', { name: 'لوحة التحكم والمؤشرات' })).toBeTruthy(),
    )
  })

  it('announces queued offline sales in the shell', async () => {
    const backing = new Map<string, string>([
      [
        'outbox.json',
        JSON.stringify({
          version: 1,
          entries: [{ id: 'e1' }, { id: 'e2' }],
        }),
      ],
    ])
    setup([], backing)
    await waitFor(() => expect(screen.getByText('2 بيع معلّق لم يصل الخادم')).toBeTruthy())
  })

  it('keeps logout inside the account menu, not as a permanent red button', async () => {
    setup([])
    expect(screen.queryByText('تسجيل الخروج')).toBeNull()
    fireEvent.click(screen.getByRole('button', { name: /منى/ }))
    expect(await screen.findByText('تسجيل الخروج')).toBeTruthy()
  })
})
