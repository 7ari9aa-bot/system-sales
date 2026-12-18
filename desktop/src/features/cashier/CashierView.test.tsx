import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import { describe, expect, it, vi } from 'vitest'

import { CashierView } from './CashierView'
import { createNoopPlatform } from '@/platform'
import type { Platform } from '@/platform'

/**
 * The cashier used to fake its way through every failure: demo products when
 * the stock call failed, a LOCAL- receipt and a cleared cart when the sale
 * never reached the server, a found invoice for any returns input, and a
 * hardware scanner listener reading a field the bridge never sends. These
 * tests pin the honest behavior: server rows only, failure keeps the cart,
 * and the scan contract is detail.value.
 */

const STOCK_ROWS = [
  { variant_id: 'v1', product_title: 'قميص أكسفورد كلاسيك أبيض', sku: 'SHIRT-OX-WHT', barcode: '628100100101', price: '185.00', category: 'ملابس' },
  { variant_id: 'v2', product_title: 'بنطال جينز سليم كحلي', sku: 'JEAN-SLM-NVY', barcode: '628100100102', price: '240.00', category: 'ملابس' },
  { variant_id: 'v3', product_title: 'تي شيرت قطن مصري أسود', sku: 'TSH-CTN-BLK', barcode: '628100100103', price: '95.00', category: 'ملابس' },
  { variant_id: 'v5', product_title: 'عطر فهرس الشرقي 100 مل', sku: 'PRF-FHR-100', barcode: '628100100105', price: '290.00', category: 'عطور' },
]

interface SetupOptions {
  readonly saleFails?: boolean
  readonly stockFails?: boolean
  readonly shiftStarted?: boolean
}

function setup(options: SetupOptions = {}) {
  const openCashDrawer = vi.fn().mockResolvedValue(undefined)
  const printRaw = vi.fn().mockResolvedValue(undefined)
  const calls: Array<{ endpoint: string; method: string }> = []

  const request = vi.fn((endpoint: string, opts?: { method?: string; body?: unknown }) => {
    calls.push({ endpoint, method: opts?.method ?? 'GET' })
    if (endpoint.startsWith('pos/stock')) {
      return options.stockFails
        ? Promise.reject(new Error('network_down'))
        : Promise.resolve(STOCK_ROWS)
    }
    if (endpoint.endsWith('/working-session')) {
      return Promise.resolve(
        options.shiftStarted === false
          ? { started: false, session: null }
          : { started: true, session: { id: 'sess-1', opened_at: '2026-12-15T06:00:00Z', opening_float: '500.00' } },
      )
    }
    if (endpoint.endsWith('/scan')) {
      const value = (opts?.body as { value?: string } | undefined)?.value
      const row = STOCK_ROWS.find((r) => r.barcode === value)
      return row ? Promise.resolve(row) : Promise.reject(new Error('not_found'))
    }
    if (endpoint.endsWith('/sales')) {
      return options.saleFails
        ? Promise.reject(new Error('network_down'))
        : Promise.resolve({ order_id: 'o-1', receipt_number: 'REC-9001', grand_total: '95.00' })
    }
    if (endpoint.startsWith('settings/effective')) {
      return Promise.resolve({
        'catalog.default_tax_rate': { value: 14 },
        'einvoice.prices_include_vat': { value: true },
      })
    }
    if (endpoint === 'pos/registers') return Promise.resolve([{ id: 'reg-1' }])
    return Promise.reject(new Error(`unexpected endpoint ${endpoint}`))
  })

  const platform: Platform = {
    ...createNoopPlatform({
      initialSession: {
        token: 'test-token',
        user: { id: 'u1', name: 'أحمد سالم', email: 'a@store.test', role: 'owner', permissions: ['*'] },
        tenant: { id: 't1', name: 'متجر الاختبار', subdomain: 'test', currency: 'EGP' },
        branch: { id: 'b1', name: 'الفرع الرئيسي' },
        register: { id: 'reg-1', name: 'محطة ١' },
      },
    }),
    http: { request: request as Platform['http']['request'] },
    printer: {
      listPrinters: () => Promise.resolve([{ name: 'Thermal-Receipt-POS' }]),
      printRaw,
      openCashDrawer,
    },
  }

  const utils = render(<CashierView platform={platform} />)
  return { ...utils, platform, openCashDrawer, printRaw, calls }
}

async function ready() {
  await waitFor(() => expect(screen.getByText('قميص أكسفورد كلاسيك أبيض')).toBeTruthy(), { timeout: 5000 })
  await waitFor(() => expect(screen.getByText(/الوردية مفتوحة/)).toBeTruthy(), { timeout: 5000 })
}

describe('<CashierView> POS Cashier Workstation', () => {
  it('renders server products and the real open shift, not demo stock or shift #42', async () => {
    setup()
    await ready()
    expect(screen.getByPlaceholderText(/امسح الباركود أو ابحث/)).toBeTruthy()
    expect(screen.getByText(/السلة فارغة/)).toBeTruthy()
    expect(screen.queryByText(/#42/)).toBeNull()
  })

  it('shows an honest catalog error instead of demo products when stock fails', async () => {
    setup({ stockFails: true })
    await waitFor(() => expect(screen.getByText(/تعذر تحميل المنتجات من الخادم/)).toBeTruthy())
    expect(screen.queryByText('قميص أكسفورد كلاسيك أبيض')).toBeNull()
  })

  it('does not invent an open shift when the server says the day is not started', async () => {
    setup({ shiftStarted: false })
    await waitFor(() => expect(screen.getByText('قميص أكسفورد كلاسيك أبيض')).toBeTruthy())
    expect(screen.getByText('فتح وردية')).toBeTruthy()
    expect(screen.queryByText(/الوردية مفتوحة/)).toBeNull()
  })

  it('adds product to cart, calculates VAT, and updates final total', async () => {
    setup()
    await ready()
    fireEvent.click(screen.getByText('قميص أكسفورد كلاسيك أبيض').closest('.pos-product-card')!)
    expect(screen.getByText('سلة المبيعات (1)')).toBeTruthy()
    expect(screen.getByText(/المجموع الفرعي/)).toBeTruthy()
    expect(screen.getByText(/ضريبة القيمة المضافة/)).toBeTruthy()
    expect(screen.getByText(/الإجمالي النهائي/)).toBeTruthy()
  })

  it('adjusts item quantity in cart with + and - buttons', async () => {
    setup()
    await ready()
    fireEvent.click(screen.getByText('قميص أكسفورد كلاسيك أبيض').closest('.pos-product-card')!)
    fireEvent.click(screen.getByText('+'))
    expect(screen.getByText('سلة المبيعات (2)')).toBeTruthy()
    fireEvent.click(screen.getByText('-'))
    expect(screen.getByText('سلة المبيعات (1)')).toBeTruthy()
    fireEvent.click(screen.getByText('-'))
    expect(screen.getByText(/السلة فارغة/)).toBeTruthy()
  })

  it('allows holding a cart locally and resuming it from the queue', async () => {
    setup()
    await ready()
    fireEvent.click(screen.getByText('بنطال جينز سليم كحلي').closest('.pos-product-card')!)
    fireEvent.click(screen.getByText('تعليق [F4]'))
    expect(screen.getByText(/السلة فارغة/)).toBeTruthy()
    expect(screen.getByText(/عُلّقت السلة وحُفظت على هذه المحطة/)).toBeTruthy()
    fireEvent.click(screen.getByText(/المعلقة \(1\)/))
    expect(screen.getByText(/الفواتير المعلقة في الانتظار/)).toBeTruthy()
    fireEvent.click(screen.getByText('استرجاع للسلة'))
    expect(screen.getByText('سلة المبيعات (1)')).toBeTruthy()
  })

  it('filters product catalog when typing in search input', async () => {
    setup()
    await ready()
    const searchInput = screen.getByPlaceholderText(/امسح الباركود أو ابحث/)
    fireEvent.change(searchInput, { target: { value: 'عطر' } })
    await waitFor(() => expect(screen.queryByText('بنطال جينز سليم كحلي')).toBeNull())
    expect(screen.getByText('عطر فهرس الشرقي 100 مل')).toBeTruthy()
    fireEvent.click(screen.getByText('مسح'))
    await waitFor(() => expect(screen.getByText('بنطال جينز سليم كحلي')).toBeTruthy())
  })

  it('Enter in the search box adds the exact barcode match and clears the field', async () => {
    setup()
    await ready()
    const searchInput = screen.getByPlaceholderText(/امسح الباركود أو ابحث/)
    fireEvent.change(searchInput, { target: { value: '628100100103' } })
    fireEvent.keyDown(searchInput, { key: 'Enter' })
    expect(screen.getByText('سلة المبيعات (1)')).toBeTruthy()
    expect((searchInput as HTMLInputElement).value).toBe('')
  })

  it('Enter with an unknown code adds nothing and says so', async () => {
    setup()
    await ready()
    const searchInput = screen.getByPlaceholderText(/امسح الباركود أو ابحث/)
    fireEvent.change(searchInput, { target: { value: '999999999999' } })
    fireEvent.keyDown(searchInput, { key: 'Enter' })
    await waitFor(() => expect(screen.getByRole('alert').textContent).toContain('لا منتج مطابق'))
    expect(screen.getByText(/السلة فارغة/)).toBeTruthy()
  })

  it('hardware scan event detail.value adds the product (bridge contract)', async () => {
    setup()
    await ready()
    window.dispatchEvent(
      new CustomEvent('fihrist:scan', { detail: { value: '628100100102', durationMs: 240 } }),
    )
    await waitFor(() => expect(screen.getByText('سلة المبيعات (1)')).toBeTruthy())
  })

  it('a scan event without detail.value is ignored, and an unknown barcode errors honestly', async () => {
    setup()
    await ready()
    window.dispatchEvent(new CustomEvent('fihrist:scan', { detail: { code: '628100100102' } }))
    await new Promise((r) => setTimeout(r, 50))
    expect(screen.getByText(/السلة فارغة/)).toBeTruthy()

    window.dispatchEvent(
      new CustomEvent('fihrist:scan', { detail: { value: '000000000000', durationMs: 200 } }),
    )
    await waitFor(() => expect(screen.getByText(/غير موجود في مخزون المتجر/)).toBeTruthy())
    expect(screen.getByText(/السلة فارغة/)).toBeTruthy()
  })

  it('completes cash checkout only after the server returns a receipt number', async () => {
    const { openCashDrawer, printRaw } = setup()
    await ready()
    fireEvent.click(screen.getByText('تي شيرت قطن مصري أسود').closest('.pos-product-card')!)
    fireEvent.click(screen.getByRole('button', { name: /دفع \[F2\]/ }))
    expect(screen.getByText('إتمام الدفع - الفاتورة')).toBeTruthy()
    expect(screen.getByText<HTMLButtonElement>(/Apple Pay — غير مفعّل/).disabled).toBe(true)
    expect(screen.getByText<HTMLButtonElement>(/دفع مجزأ — غير مفعّل/).disabled).toBe(true)

    fireEvent.click(screen.getByText(/💵 نقدي/))
    await waitFor(() => expect(screen.getByText(/حُفظت الفاتورة REC-9001/)).toBeTruthy())
    expect(openCashDrawer).toHaveBeenCalled()
    expect(printRaw).toHaveBeenCalled()
    expect(screen.getByText(/السلة فارغة/)).toBeTruthy()
  })

  it('offline checkout queues honestly: labelled pending, no receipt number invented', async () => {
    const { printRaw } = setup({ saleFails: true })
    await ready()
    fireEvent.click(screen.getByText('تي شيرت قطن مصري أسود').closest('.pos-product-card')!)
    fireEvent.click(screen.getByRole('button', { name: /دفع \[F2\]/ }))
    fireEvent.click(screen.getByText(/💵 نقدي/))

    await waitFor(() => expect(screen.getByText(/البيع معلّق أوفلاين/)).toBeTruthy())
    expect(screen.getByText(/مبيعات معلّقة أوفلاين \(1\)/)).toBeTruthy()
    expect(screen.getByText(/معلّقة — لم تصل الخادم بعد/)).toBeTruthy()
    expect(screen.queryByText(/REC-/)).toBeNull()
    expect(screen.queryByText(/LOCAL-/)).toBeNull()
    // The printed copy is the queued variant: no receipt number on paper.
    const printed = new TextDecoder().decode(printRaw.mock.calls[0]?.[0] as Uint8Array)
    expect(printed).toContain('OFFLINE - QUEUED')
    expect(printed).not.toContain('Receipt:')
  })

  it('amounts and tax come from the shop (EGP, 14%), never SAR/15%', async () => {
    setup()
    await ready()
    fireEvent.click(screen.getByText('تي شيرت قطن مصري أسود').closest('.pos-product-card')!)
    await waitFor(() => expect(screen.getByText(/ضريبة القيمة المضافة \(14%/)).toBeTruthy())
    expect(screen.queryByText(/15%/)).toBeNull()
    expect(document.body.textContent).not.toContain('ر.س')
  })

  it('completes card checkout without pulsing cash drawer', async () => {
    const { openCashDrawer, printRaw } = setup()
    await ready()
    fireEvent.click(screen.getByText('تي شيرت قطن مصري أسود').closest('.pos-product-card')!)
    fireEvent.click(screen.getByRole('button', { name: /دفع \[F2\]/ }))
    fireEvent.click(screen.getByText(/💳 مدى \/ بطاقة/))
    await waitFor(() => expect(screen.getByText(/حُفظت الفاتورة REC-9001/)).toBeTruthy())
    expect(printRaw).toHaveBeenCalled()
    expect(openCashDrawer).not.toHaveBeenCalled()
  })

  it('returns modal searches the server instead of finding a fake invoice', async () => {
    setup()
    await ready()
    fireEvent.click(screen.getByText(/↩ مرتجع/))
    expect(screen.getByText('مرتجع فاتورة')).toBeTruthy()
    expect(screen.getByPlaceholderText(/رقم الفاتورة أو اسم العميل/)).toBeTruthy()
    expect(screen.queryByText(/REC-2026-4201/)).toBeNull()
    expect(screen.queryByText(/المرتجع غير مفعّل/)).toBeNull()
    fireEvent.keyDown(window, { key: 'Escape' })
    expect(screen.queryByText('مرتجع فاتورة')).toBeNull()
  })

  // The F-key map is the web till's, exactly: F2 pays/completes, F4 holds,
  // and no other F-key acts — a cashier switching between web and desktop
  // must never collect payment when they meant to hold the invoice.
  it('F2 opens payment (never holds) and F4 holds the invoice', async () => {
    setup()
    await ready()
    fireEvent.click(screen.getByText('قميص أكسفورد كلاسيك أبيض').closest('.pos-product-card')!)
    fireEvent.keyDown(window, { key: 'F2' })
    expect(screen.getByText('إتمام الدفع - الفاتورة')).toBeTruthy()
    expect(screen.queryByText(/عُلّقت السلة/)).toBeNull()
    fireEvent.keyDown(window, { key: 'Escape' })
    expect(screen.queryByText('إتمام الدفع - الفاتورة')).toBeNull()
    expect(screen.getByText('سلة المبيعات (1)')).toBeTruthy()
    fireEvent.keyDown(window, { key: 'F4' })
    expect(screen.getByText(/السلة فارغة/)).toBeTruthy()
    expect(screen.getByText(/عُلّقت السلة وحُفظت على هذه المحطة/)).toBeTruthy()
    expect(screen.getByText(/المعلقة \(1\)/)).toBeTruthy()
  })

  it('F1, F3 and F9 do nothing, and F2/F4 stay inert on an empty cart', async () => {
    setup()
    await ready()
    fireEvent.keyDown(window, { key: 'F2' })
    expect(screen.queryByText('إتمام الدفع - الفاتورة')).toBeNull()
    fireEvent.keyDown(window, { key: 'F4' })
    expect(screen.queryByText(/الفواتير المعلقة في الانتظار/)).toBeNull()
    fireEvent.click(screen.getByText('قميص أكسفورد كلاسيك أبيض').closest('.pos-product-card')!)
    for (const key of ['F1', 'F3', 'F9']) {
      fireEvent.keyDown(window, { key })
    }
    expect(screen.queryByText('إتمام الدفع - الفاتورة')).toBeNull()
    expect(screen.queryByText('مرتجع فاتورة')).toBeNull()
    expect(screen.queryByText(/إقفال الوردية ومطابقة النقدية/)).toBeNull()
    expect(screen.getByText('سلة المبيعات (1)')).toBeTruthy()
  })

  it('modified chords never act: Ctrl+F2 does not pay, Alt+F4 does not hold', async () => {
    setup()
    await ready()
    fireEvent.click(screen.getByText('قميص أكسفورد كلاسيك أبيض').closest('.pos-product-card')!)
    fireEvent.keyDown(window, { key: 'F2', ctrlKey: true })
    fireEvent.keyDown(window, { key: 'F2', metaKey: true })
    fireEvent.keyDown(window, { key: 'F4', altKey: true })
    fireEvent.keyDown(window, { key: 'F4', shiftKey: true })
    expect(screen.queryByText('إتمام الدفع - الفاتورة')).toBeNull()
    expect(screen.queryByText(/عُلّقت السلة/)).toBeNull()
    expect(screen.getByText('سلة المبيعات (1)')).toBeTruthy()
  })

  it('F2/F4 stay inert while the Ctrl+K palette is open above the till', async () => {
    const { platform, rerender } = setup()
    await ready()
    fireEvent.click(screen.getByText('قميص أكسفورد كلاسيك أبيض').closest('.pos-product-card')!)
    rerender(<CashierView platform={platform} paletteOpen />)
    fireEvent.keyDown(window, { key: 'F4' })
    fireEvent.keyDown(window, { key: 'F2' })
    expect(screen.queryByText(/عُلّقت السلة/)).toBeNull()
    expect(screen.queryByText('إتمام الدفع - الفاتورة')).toBeNull()
    expect(screen.getByText('سلة المبيعات (1)')).toBeTruthy()
    rerender(<CashierView platform={platform} />)
    fireEvent.keyDown(window, { key: 'F4' })
    expect(screen.getByText(/عُلّقت السلة وحُفظت على هذه المحطة/)).toBeTruthy()
  })

  it('F4 does not hold the cart from behind the payment modal', async () => {
    setup()
    await ready()
    fireEvent.click(screen.getByText('قميص أكسفورد كلاسيك أبيض').closest('.pos-product-card')!)
    fireEvent.keyDown(window, { key: 'F2' })
    expect(screen.getByText('إتمام الدفع - الفاتورة')).toBeTruthy()
    fireEvent.keyDown(window, { key: 'F4' })
    expect(screen.queryByText(/عُلّقت السلة/)).toBeNull()
    fireEvent.keyDown(window, { key: 'Escape' })
    expect(screen.getByText('سلة المبيعات (1)')).toBeTruthy()
  })
})
