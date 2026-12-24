import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import { describe, expect, it, vi } from 'vitest'

import { createNoopPlatform } from '@/platform'
import type { Platform } from '@/platform'
import { DashboardView } from './dashboard/DashboardView'
import { InboxView } from './inbox/InboxView'
import { PurchasingView } from './purchasing/PurchasingView'
import { ReportsView } from './reports/ReportsView'
import { TeamView } from './team/TeamView'
import { CashierView } from './cashier/CashierView'

/**
 * The five workstation pages that used to render invented rows (dashboard,
 * purchasing, reports, team, inbox) plus cashier returns, which used to
 * "find" a fake invoice. These tests pin each page to the server contract
 * it now reads and writes: real rows in, real requests out, failures shown
 * as failures.
 */

type Handler = (endpoint: string, method: string, body: unknown) => unknown

function setup(handler: Handler) {
  const calls: Array<{ endpoint: string; method: string; body?: unknown }> = []
  const request = vi.fn((endpoint: string, opts?: { method?: string; body?: unknown }) => {
    const method = opts?.method ?? 'GET'
    calls.push({ endpoint, method, body: opts?.body })
    try {
      return Promise.resolve(handler(endpoint, method, opts?.body))
    } catch (e) {
      return Promise.reject(e instanceof Error ? e : new Error(String(e)))
    }
  })
  const platform: Platform = {
    ...createNoopPlatform({
      initialSession: {
        token: 'test-token',
        user: { id: 'u1', name: 'حامد', email: 'owner@store.test', role: 'owner', permissions: ['*'] },
        tenant: { id: 't1', name: 'متجر الاختبار', subdomain: 'test', currency: 'EGP' },
        branch: { id: 'b1', name: 'الفرع الرئيسي' },
        register: { id: 'reg-1', name: 'محطة 1' },
      },
    }),
    http: { request: request as Platform['http']['request'] },
  }
  return { platform, calls }
}

const settingsReply = {
  'catalog.default_tax_rate': { value: 14 },
  'einvoice.prices_include_vat': { value: true },
}

describe('<DashboardView> reads the shop', () => {
  it('shows server KPIs and latest receipts, not invented numbers', async () => {
    const { platform } = setup((endpoint) => {
      if (endpoint === 'analytics/dashboard')
        return {
          orders: { currency: 'EGP', net_revenue: '12345.00', orders_count: 42, net_aov: '293.93' },
          conversations: { open: 3, unread: 2 },
          customers: 17,
          products_active: 9,
          low_stock_count: 1,
          out_of_stock_count: 1,
        }
      if (endpoint.startsWith('pos/receipts'))
        return [
          {
            id: 'r1',
            number: 'POS-100',
            kind: 'sale',
            issued_at: '2026-12-15T10:00:00Z',
            grand_total: '450.00',
            customer_name: null,
            payment_methods: ['cash'],
            order_status: 'completed',
          },
        ]
      if (endpoint.startsWith('settings/effective')) return settingsReply
      throw new Error(`unexpected ${endpoint}`)
    })
    render(<DashboardView platform={platform} />)
    await waitFor(() => expect(screen.getByText(/42 طلب/)).toBeTruthy())
    expect(screen.getByText('POS-100')).toBeTruthy()
    expect(screen.getByText(/2 غير مقروءة/)).toBeTruthy()
    expect(screen.queryByText(/4850|٤٬٨٥٠/)).toBeNull()
  })

  it('shows an error with retry instead of sample cards when the server is unreachable', async () => {
    const { platform } = setup(() => {
      throw new Error('network_down')
    })
    render(<DashboardView platform={platform} />)
    await waitFor(() => expect(screen.getByText(/تعذّر قراءة مؤشرات المتجر/)).toBeTruthy())
    expect(screen.getByText('إعادة المحاولة')).toBeTruthy()
  })
})

describe('<InboxView> real conversations', () => {
  const conversations = [
    {
      id: 'c1',
      customer_name: 'سارة محمود',
      channel: 'whatsapp',
      status: 'open',
      unread_count: 1,
      last_message_at: '2026-12-15T10:00:00Z',
      last_message_preview: 'هل المقاس متاح؟',
    },
  ]
  let sent = false

  function inboxSetup(sendFails = false) {
    sent = false
    return setup((endpoint, method) => {
      if (endpoint.startsWith('inbox')) return { items: conversations, next_cursor: null }
      if (endpoint === 'conversations/c1/messages?limit=100')
        return {
          items: [
            { id: 'm1', direction: 'inbound', sender_type: 'customer', body: 'هل المقاس متاح؟', created_at: '2026-12-15T10:00:00Z' },
            ...(sent
              ? [{ id: 'm2', direction: 'outbound', sender_type: 'agent', body: 'نعم متاح', created_at: '2026-12-15T10:01:00Z' }]
              : []),
          ],
        }
      if (endpoint === 'conversations/c1/messages' && method === 'POST') {
        if (sendFails) throw new Error('HTTP Error 409: conversation is closed')
        sent = true
        return { id: 'm2' }
      }
      if (endpoint === 'conversations/c1/read') return { ok: true }
      if (endpoint === 'conversations/c1/close') return { ok: true }
      throw new Error(`unexpected ${endpoint}`)
    })
  }

  it('lists server conversations, opens the thread, marks read, and sends a real reply', async () => {
    const { platform, calls } = inboxSetup()
    render(<InboxView platform={platform} />)
    await waitFor(() => expect(screen.getAllByText('سارة محمود').length).toBeGreaterThan(0))
    expect(screen.getAllByText('WhatsApp').length).toBeGreaterThan(0)
    await waitFor(() =>
      expect(calls.some((c) => c.endpoint === 'conversations/c1/read' && c.method === 'POST')).toBe(true),
    )
    const input = screen.getByPlaceholderText(/اكتب رسالة للعميل/)
    fireEvent.change(input, { target: { value: 'نعم متاح' } })
    fireEvent.click(screen.getByText('إرسال'))
    await waitFor(() => expect(screen.getByText('نعم متاح')).toBeTruthy())
    expect(
      calls.some(
        (c) =>
          c.endpoint === 'conversations/c1/messages' &&
          c.method === 'POST' &&
          (c.body as { body?: string })?.body === 'نعم متاح',
      ),
    ).toBe(true)
    // The invented customers and the decorative AI toggle are gone.
    expect(screen.queryByText('عبدالله السعدي')).toBeNull()
    expect(screen.queryByText(/وكيل الذكاء الاصطناعي \(AI\)/)).toBeNull()
  })

  it('keeps the reply text and shows the refusal when sending fails', async () => {
    const { platform } = inboxSetup(true)
    render(<InboxView platform={platform} />)
    await waitFor(() => expect(screen.getAllByText('سارة محمود').length).toBeGreaterThan(0))
    const input = screen.getByPlaceholderText<HTMLInputElement>(/اكتب رسالة للعميل/)
    fireEvent.change(input, { target: { value: 'رد مهم' } })
    fireEvent.click(screen.getByText('إرسال'))
    await waitFor(() => expect(screen.getByText(/تعذّر إرسال الرسالة/)).toBeTruthy())
    expect(input.value).toBe('رد مهم')
  })
})

describe('<PurchasingView> real suppliers and orders', () => {
  function purchasingSetup() {
    return setup((endpoint, method) => {
      if (endpoint === 'suppliers' && method === 'GET')
        return [
          {
            id: 's1',
            name: 'مورد القماش',
            phone: '01000000000',
            contact_name: 'أحمد',
            status: 'active',
            statement: { balance: '1500.00' },
          },
        ]
      if (endpoint.startsWith('purchase-orders?'))
        return [
          {
            id: 'po1',
            number: 'PO-7',
            supplier_id: 's1',
            order_date: '2026-12-10',
            status: 'draft',
            total: '2000.00',
            paid: '500.00',
            balance: '1500.00',
            payment_status: 'partial',
            lines: [{ variant_id: 'v1', product_name: 'قميص', quantity: 10, unit_cost: '200.00', line_total: '2000.00' }],
          },
        ]
      if (endpoint === 'purchase-orders/po1/receive') return { id: 'po1', status: 'received' }
      if (endpoint === 'supplier-payments') return { id: 'pay1' }
      if (endpoint === 'suppliers' && method === 'POST') return { id: 's2', name: 'مورد جديد' }
      if (endpoint.startsWith('settings/effective')) return settingsReply
      throw new Error(`unexpected ${endpoint}`)
    })
  }

  it('shows server orders and receives goods through the server', async () => {
    const { platform, calls } = purchasingSetup()
    render(<PurchasingView platform={platform} />)
    await waitFor(() => expect(screen.getByText('PO-7')).toBeTruthy())
    expect(screen.getByText('مورد القماش')).toBeTruthy()
    // No approval step: a draft receives directly, with no approve button.
    expect(screen.queryByText('اعتماد')).toBeNull()
    fireEvent.click(screen.getByText('تسجيل الاستلام'))
    await waitFor(() =>
      expect(
        calls.some((c) => c.endpoint === 'purchase-orders/po1/receive' && c.method === 'POST'),
      ).toBe(true),
    )
    await waitFor(() => expect(screen.getByText(/سُجّل استلام البضاعة/)).toBeTruthy())
  })

  it('records a supplier payment with amount and method', async () => {
    const { platform, calls } = purchasingSetup()
    render(<PurchasingView platform={platform} />)
    await waitFor(() => expect(screen.getByText('PO-7')).toBeTruthy())
    fireEvent.click(screen.getByText(/قاعدة الموردين/))
    await waitFor(() => expect(screen.getByText('سداد دفعة')).toBeTruthy())
    fireEvent.click(screen.getByText('سداد دفعة'))
    fireEvent.click(screen.getByText('تأكيد السداد وتحديث الحساب'))
    await waitFor(() =>
      expect(
        calls.some(
          (c) =>
            c.endpoint === 'supplier-payments' &&
            (c.body as { supplier_id?: string; amount?: string; method?: string })?.supplier_id === 's1' &&
            (c.body as { amount?: string })?.amount === '1500.00' &&
            (c.body as { method?: string })?.method === 'cash',
        ),
      ).toBe(true),
    )
  })
})

describe('<ReportsView> real reports', () => {
  it('sends the date range and shows sales-by-day rows with true totals', async () => {
    const { platform, calls } = setup((endpoint) => {
      if (endpoint.startsWith('pos/reports/sales'))
        return [
          { date: '2026-12-15', invoices: 4, pieces: 9, gross: '1000.00', discount: '50.00', returns_count: 1, returns: '100.00', net: '850.00' },
        ]
      if (endpoint === 'pos/stock')
        return [
          { variant_id: 'v1', product_title: 'قميص', sku: 'S1', barcode: '111', price: '450.00', on_hand: 10, reorder_level: 2, avg_cost: '200.00' },
          { variant_id: 'v2', product_title: 'بنطلون', sku: 'S2', barcode: '222', price: '700.00', on_hand: 3, reorder_level: 5, avg_cost: null },
        ]
      if (endpoint.startsWith('pos/sessions'))
        return [
          { id: 'sess-123456', status: 'CLOSED', opening_float: '500.00', opened_at: '2026-12-15T06:00:00Z', closed_at: '2026-12-15T14:00:00Z', closing_balance: '1350.00' },
        ]
      if (endpoint.startsWith('settings/effective')) return settingsReply
      throw new Error(`unexpected ${endpoint}`)
    })
    render(<ReportsView platform={platform} />)
    await waitFor(() => expect(screen.getByText('2026-12-15')).toBeTruthy())
    expect(calls.some((c) => /pos\/reports\/sales\?since=\d{4}-\d{2}-\d{2}&until=\d{4}-\d{2}-\d{2}/.test(c.endpoint))).toBe(true)
    expect(screen.getByText(/4 فاتورة/)).toBeTruthy()
    fireEvent.click(screen.getByText('تقييم المخزون'))
    await waitFor(() => expect(screen.getByText('بلا تكلفة')).toBeTruthy())
    expect(screen.getByText(/1 صنف/)).toBeTruthy()
    fireEvent.click(screen.getByText('تقارير الورديات'))
    await waitFor(() => expect(screen.getByText('مغلقة')).toBeTruthy())
    expect(screen.queryByText(/INV-2026-0891/)).toBeNull()
  })
})

describe('<TeamView> real members, invitations, matrix, activity', () => {
  it('lists members and pending invitations, invites, and shows the matrix', async () => {
    const { platform, calls } = setup((endpoint, method) => {
      if (endpoint === 'users')
        return [
          { id: 'u1', full_name: 'حامد', email: 'owner@store.test', role_code: 'owner' },
          { id: 'u2', full_name: 'منى', email: 'mona@store.test', role_code: 'cashier' },
        ]
      if (endpoint === 'invitations' && method === 'GET')
        return [{ id: 'inv1', email: 'new@store.test', role_code: 'staff', status: 'pending' }]
      if (endpoint === 'roles/matrix')
        return {
          roles: [
            { code: 'owner', name: 'المالك', permissions: ['*'] },
            { code: 'cashier', name: 'كاشير', permissions: ['orders:read'] },
          ],
          permissions: [
            { code: 'orders:read', resource: 'orders', action: 'read' },
            { code: 'settings:write', resource: 'settings', action: 'write' },
          ],
        }
      if (endpoint.startsWith('activity'))
        return { items: [{ event_key: 'e1', kind: 'sale', detail: 'POS-100', amount: '450.00', actor_name: 'منى', occurred_at: '2026-12-15T10:00:00Z' }] }
      if (endpoint === 'tenants/t1/invitations') return { id: 'inv2', email: 'hire@store.test' }
      throw new Error(`unexpected ${endpoint}`)
    })
    render(<TeamView platform={platform} />)
    await waitFor(() => expect(screen.getByText('منى')).toBeTruthy())
    expect(screen.getByText('new@store.test')).toBeTruthy()
    expect(screen.queryByText('سلمان العتيبي')).toBeNull()

    fireEvent.click(screen.getByText('دعوة موظف جديد'))
    fireEvent.change(screen.getByLabelText(/البريد الإلكتروني للموظف/), {
      target: { value: 'hire@store.test' },
    })
    fireEvent.click(screen.getByText('إرسال الدعوة'))
    await waitFor(() =>
      expect(
        calls.some(
          (c) =>
            c.endpoint === 'tenants/t1/invitations' &&
            (c.body as { email?: string; role_code?: string })?.email === 'hire@store.test' &&
            (c.body as { role_code?: string })?.role_code === 'cashier',
        ),
      ).toBe(true),
    )

    fireEvent.click(screen.getByText('مصفوفة الصلاحيات'))
    await waitFor(() => expect(screen.getByText('تعديل الإعدادات')).toBeTruthy())
    fireEvent.click(screen.getByText('سجل النشاط'))
    await waitFor(() => expect(screen.getByText('POS-100')).toBeTruthy())
  })
})

describe('<CashierView> returns are real', () => {
  it('searches the original receipt and settles the return on the open shift', async () => {
    const { platform, calls } = setup((endpoint, method) => {
      if (endpoint.startsWith('pos/stock'))
        return [
          { variant_id: 'v1', product_title: 'قميص', sku: 'S1', barcode: '111', price: '450.00', category: 'ملابس' },
        ]
      if (endpoint.endsWith('/working-session'))
        return { started: true, session: { id: 'sess-1', opened_at: '2026-12-15T06:00:00Z', opening_float: '500.00' } }
      if (endpoint.startsWith('pos/receipts/search'))
        return [
          {
            id: 'r1',
            number: 'POS-100',
            order_id: 'o1',
            grand_total: '900.00',
            customer_name: 'سارة',
            fully_returned: false,
            lines: [{ variant_id: 'v1', title: 'قميص', sku: 'S1', quantity: 2, returned_qty: 0 }],
          },
        ]
      if (endpoint === 'pos/sessions/sess-1/returns' && method === 'POST')
        return { receipt_id: 'ret1', receipt_number: 'POS-RET-5' }
      if (endpoint.startsWith('settings/effective')) return settingsReply
      if (endpoint === 'pos/registers') return [{ id: 'reg-1' }]
      throw new Error(`unexpected ${endpoint}`)
    })
    const { rerender } = render(<CashierView platform={platform} />)
    await waitFor(() => expect(screen.getByText('قميص')).toBeTruthy())
    fireEvent.click(screen.getByText(/↩ مرتجع/))
    await waitFor(() => expect(screen.getByText('مرتجع فاتورة')).toBeTruthy())
    fireEvent.change(screen.getByPlaceholderText(/رقم الفاتورة أو اسم العميل/), {
      target: { value: 'POS-100' },
    })
    fireEvent.click(screen.getByText('بحث'))
    await waitFor(() => expect(screen.getByText(/POS-100/)).toBeTruthy())
    fireEvent.click(screen.getByText(/POS-100/))
    await waitFor(() => expect(screen.getByText(/قابل للإرجاع 2/)).toBeTruthy())
    fireEvent.change(screen.getByLabelText(/كمية إرجاع/), { target: { value: '1' } })
    // Palette above the returns modal: F2 must not execute behind it.
    rerender(<CashierView platform={platform} paletteOpen />)
    fireEvent.keyDown(window, { key: 'F2' })
    expect(calls.some((c) => c.endpoint === 'pos/sessions/sess-1/returns')).toBe(false)
    rerender(<CashierView platform={platform} />)
    // Rapid double F2 submits exactly once (internal busy guard).
    fireEvent.keyDown(window, { key: 'F2' })
    fireEvent.keyDown(window, { key: 'F2' })
    await waitFor(() =>
      expect(
        calls.some(
          (c) =>
            c.endpoint === 'pos/sessions/sess-1/returns' &&
            (c.body as { order_id?: string })?.order_id === 'o1' &&
            JSON.stringify((c.body as { lines?: unknown })?.lines) ===
              JSON.stringify([{ variant_id: 'v1', quantity: 1 }]),
        ),
      ).toBe(true),
    )
    await waitFor(() => expect(screen.getByText(/POS-RET-5/)).toBeTruthy())
    expect(calls.filter((c) => c.endpoint === 'pos/sessions/sess-1/returns')).toHaveLength(1)
  })
})

describe('desktop safe batch: dashboard actions, inbox tools, multi-line orders', () => {
  it('dashboard names what needs action, when numbers were read, and navigates', async () => {
    const { platform } = setup((endpoint) => {
      if (endpoint === 'analytics/dashboard')
        return {
          orders: { currency: 'EGP', net_revenue: '100.00', orders_count: 2, net_aov: '50.00' },
          conversations: { open: 1, unread: 4 },
          customers: 3,
          products_active: 5,
          low_stock_count: 2,
          out_of_stock_count: 1,
        }
      if (endpoint.startsWith('pos/receipts')) return []
      if (endpoint.startsWith('settings/effective')) return settingsReply
      throw new Error(`unexpected ${endpoint}`)
    })
    const onNavigate = vi.fn()
    render(<DashboardView platform={platform} onNavigate={onNavigate} />)
    await waitFor(() => expect(screen.getByText('يحتاج إجراء')).toBeTruthy())
    expect(screen.getByText(/1 صنف نفد من المخزون/)).toBeTruthy()
    expect(screen.getByText(/4 محادثة غير مقروءة بانتظار الرد/)).toBeTruthy()
    expect(screen.getByText(/الأرقام كما قرئت من الخادم في/)).toBeTruthy()
    fireEvent.click(screen.getByText(/4 محادثة غير مقروءة بانتظار الرد/))
    expect(onNavigate).toHaveBeenCalledWith('inbox')
  })

  it('inbox filters by search and sends media through upload then message', async () => {
    const { platform, calls } = setup((endpoint, method) => {
      if (endpoint.startsWith('inbox'))
        return {
          items: [
            {
              id: 'c1',
              customer_name: 'سارة محمود',
              channel: 'whatsapp',
              status: 'open',
              unread_count: 1,
              last_message_preview: 'عايزة مقاس أكبر',
            },
            {
              id: 'c2',
              customer_name: 'عمر خالد',
              channel: 'instagram',
              status: 'open',
              unread_count: 0,
              last_message_preview: 'شكرًا',
            },
          ],
        }
      if (endpoint === 'conversations/c1/messages' && method === 'GET') return { items: [] }
      if (endpoint === 'conversations/c1/read') return { ok: true }
      if (endpoint === 'conversations/c1/messages' && method === 'POST') return { id: 'm9' }
      throw new Error(`unexpected ${endpoint}`)
    })
    const upload = vi.fn(() => Promise.resolve({ media_id: 'media-1' }))
    const withUpload: Platform = {
      ...platform,
      http: { ...platform.http, upload: upload as Platform['http']['upload'] },
    }
    render(<InboxView platform={withUpload} />)
    await waitFor(() => expect(screen.getAllByText('سارة محمود').length).toBeGreaterThan(0))

    fireEvent.change(screen.getByLabelText('بحث في المحادثات'), { target: { value: 'عمر' } })
    // سارة stays in the open thread header; her list row (with its preview) goes.
    await waitFor(() => expect(screen.queryByText('عايزة مقاس أكبر')).toBeNull())
    expect(screen.getByText('عمر خالد')).toBeTruthy()
    fireEvent.change(screen.getByLabelText('بحث في المحادثات'), { target: { value: '' } })
    await waitFor(() => expect(screen.getAllByText('سارة محمود').length).toBeGreaterThan(0))

    const file = new File(['png-bytes'], 'photo.png', { type: 'image/png' })
    fireEvent.change(screen.getByTestId('attach-input'), { target: { files: [file] } })
    await waitFor(() => expect(upload).toHaveBeenCalled())
    await waitFor(() =>
      expect(
        calls.some(
          (c) =>
            c.endpoint === 'conversations/c1/messages' &&
            c.method === 'POST' &&
            (c.body as { media_id?: string })?.media_id === 'media-1',
        ),
      ).toBe(true),
    )
  })

  it('purchase order refuses a silent zero cost and sends every line', async () => {
    const { platform, calls } = setup((endpoint, method) => {
      if (endpoint === 'suppliers')
        return [{ id: 's1', name: 'مورد القماش', statement: { balance: '0.00' } }]
      if (endpoint.startsWith('purchase-orders') && method === 'GET') return []
      if (endpoint === 'pos/stock')
        return [
          { variant_id: 'v1', product_title: 'تيشيرت', sku: 'T1' },
          { variant_id: 'v2', product_title: 'بنطلون', sku: 'P1' },
        ]
      if (endpoint === 'purchase-orders' && method === 'POST') return { id: 'po1' }
      if (endpoint.startsWith('settings/effective')) return settingsReply
      throw new Error(`unexpected ${endpoint}`)
    })
    render(<PurchasingView platform={platform} />)
    await waitFor(() => expect(screen.getByText('أمر شراء جديد')).toBeTruthy())
    fireEvent.click(screen.getByText('أمر شراء جديد'))
    await waitFor(() => expect(screen.getByLabelText('كمية السطر 1')).toBeTruthy())
    fireEvent.change(screen.getByLabelText('كمية السطر 1'), { target: { value: '5' } })
    fireEvent.click(screen.getByText('حفظ أمر الشراء'))
    await waitFor(() => expect(screen.getByText(/لا تُحفظ تكلفة صفر صامتة/)).toBeTruthy())
    expect(calls.some((c) => c.endpoint === 'purchase-orders' && c.method === 'POST')).toBe(false)

    fireEvent.change(screen.getByLabelText('تكلفة السطر 1'), { target: { value: '120' } })
    fireEvent.click(screen.getByText('إضافة سطر آخر'))
    fireEvent.change(screen.getByLabelText('صنف السطر 2'), { target: { value: 'v2' } })
    fireEvent.change(screen.getByLabelText('كمية السطر 2'), { target: { value: '3' } })
    fireEvent.change(screen.getByLabelText('تكلفة السطر 2'), { target: { value: '200' } })
    fireEvent.click(screen.getByText('حفظ أمر الشراء'))
    await waitFor(() =>
      expect(calls.some((c) => c.endpoint === 'purchase-orders' && c.method === 'POST')).toBe(true),
    )
    const po = calls.find((c) => c.endpoint === 'purchase-orders' && c.method === 'POST')!
    expect((po.body as { lines: unknown[] }).lines).toHaveLength(2)
  })
})

describe('<CashierView> exchange settles on the atomic server path', () => {
  it('returns one line, sells the replacement, and collects the difference', async () => {
    const { platform, calls } = setup((endpoint, method) => {
      if (endpoint.startsWith('pos/stock'))
        return [
          { variant_id: 'v1', product_title: 'قميص', sku: 'S1', barcode: '111', price: '450.00', category: 'ملابس' },
          { variant_id: 'v2', product_title: 'هودي', sku: 'H1', barcode: '222', price: '600.00', category: 'ملابس' },
        ]
      if (endpoint.endsWith('/working-session'))
        return { started: true, session: { id: 'sess-1', opened_at: '2026-12-15T06:00:00Z', opening_float: '500.00' } }
      if (endpoint.startsWith('pos/receipts/search'))
        return [
          {
            id: 'r1',
            number: 'POS-100',
            order_id: 'o1',
            grand_total: '450.00',
            customer_name: 'سارة',
            fully_returned: false,
            lines: [
              {
                variant_id: 'v1',
                title: 'قميص',
                sku: 'S1',
                quantity: 1,
                returned_qty: 0,
                unit_price: '450.00',
                discount_pct: '0.00',
              },
            ],
          },
        ]
      if (endpoint === 'pos/sessions/sess-1/exchanges' && method === 'POST')
        return { settlement: { mode: 'collected' } }
      if (endpoint.startsWith('settings/effective')) return settingsReply
      if (endpoint === 'pos/registers') return [{ id: 'reg-1' }]
      throw new Error(`unexpected ${endpoint}`)
    })
    render(<CashierView platform={platform} />)
    await waitFor(() => expect(screen.getByText('قميص')).toBeTruthy())
    fireEvent.click(screen.getByText(/↩ مرتجع/))
    await waitFor(() => expect(screen.getByText('مرتجع فاتورة')).toBeTruthy())
    fireEvent.click(screen.getByText('استبدال بمنتج آخر'))
    fireEvent.change(screen.getByPlaceholderText(/رقم الفاتورة أو اسم العميل/), {
      target: { value: 'POS-100' },
    })
    fireEvent.click(screen.getByText('بحث'))
    await waitFor(() => expect(screen.getByText(/POS-100/)).toBeTruthy())
    fireEvent.click(screen.getByText(/POS-100/))
    await waitFor(() => expect(screen.getByText(/قابل للإرجاع 1/)).toBeTruthy())
    fireEvent.change(screen.getByLabelText(/كمية إرجاع/), { target: { value: '1' } })
    fireEvent.change(screen.getByLabelText('بحث عن المنتج البديل'), { target: { value: 'هودي' } })
    await waitFor(() => expect(screen.getByText(/هودي —/)).toBeTruthy())
    fireEvent.click(screen.getByText(/هودي —/))
    await waitFor(() => expect(screen.getByText(/يدفع العميل/)).toBeTruthy())
    fireEvent.click(screen.getByText('تنفيذ الاستبدال وتسوية الفرق [F2]'))
    await waitFor(() =>
      expect(
        calls.some((c) => c.endpoint === 'pos/sessions/sess-1/exchanges' && c.method === 'POST'),
      ).toBe(true),
    )
    const exchange = calls.find((c) => c.endpoint === 'pos/sessions/sess-1/exchanges')!
    expect(exchange.body).toMatchObject({
      order_id: 'o1',
      return_lines: [{ variant_id: 'v1', quantity: 1 }],
      new_lines: [{ variant_id: 'v2', quantity: 1 }],
      payments: [{ method: 'cash', amount: '150.00' }],
    })
    await waitFor(() => expect(screen.getByText(/نُفّذ الاستبدال على الخادم/)).toBeTruthy())
  })
})
