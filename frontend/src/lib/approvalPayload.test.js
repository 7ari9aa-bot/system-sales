import { describe, expect, it } from 'vitest'
import { approvalPayloadLines } from './approvalPayload'

// The translation function the helper receives: keys it knows map to the
// Arabic copy; anything else echoes the key (so a missing i18n key is visible
// instead of silently blank).
const t = (key) => ({
  'ai.approvals.payload.customer': 'العميل',
  'ai.approvals.payload.amount': 'المبلغ',
  'ai.approvals.payload.order': 'الطلب',
  'ai.approvals.payload.product': 'المنتج',
  'ai.approvals.payload.quantity': 'الكمية',
  'ai.approvals.payload.reason': 'السبب',
  'ai.approvals.payload.discount': 'الخصم',
  'ai.approvals.risk.HIGH': 'عالية الخطورة',
  'ai.approvals.risk.MEDIUM': 'متوسطة الخطورة',
  'ai.approvals.risk.LOW': 'منخفضة الخطورة',
  'ai.approvals.entity.order': 'طلب',
  'ai.approvals.entity.customer': 'عميل',
  'ai.approvals.action.approve': 'اعتماد',
  'ai.approvals.action.reject': 'رفض',
})[key] ?? key

describe('approvalPayloadLines', () => {
  it('translates known keys and currency-formats amounts', () => {
    const rows = approvalPayloadLines(
      { customer_id: 'c-1', amount_egp: 125.5, order_id: 'o-9' },
      t,
    )
    expect(rows.map((r) => r.label)).toEqual(['العميل', 'المبلغ', 'الطلب'])
    expect(rows[0].display).toBe('c-1')
    // Currency-formatted, not the raw number: a currency marker plus the
    // figure. (In the browser the marker is ج.م; in the node test env Intl
    // falls back to the EGP code — both are the formatter's output, not raw.)
    expect(rows[1].display).toMatch(/EGP|ج\.م/)
    expect(rows[1].display).not.toBe('125.5')
    expect(rows[2].display).toBe('o-9')
  })

  it('drops rows whose value is a bare UUID', () => {
    const rows = approvalPayloadLines(
      { customer_id: '550e8400-e29b-41d4-a716-446655440000', reason: 'out of stock' },
      t,
    )
    expect(rows).toHaveLength(1)
    expect(rows[0].label).toBe('السبب')
  })

  it('humanises unknown keys instead of showing raw snake_case', () => {
    const rows = approvalPayloadLines({ some_custom_flag: 'yes' }, t)
    expect(rows).toHaveLength(1)
    expect(rows[0].label).toBe('Some Custom Flag')
  })

  it('renders nested objects as a key:value sub-list, not JSON', () => {
    const rows = approvalPayloadLines(
      { order: { id: 'o-1', total_egp: 40 } },
      t,
    )
    expect(rows).toHaveLength(1)
    expect(rows[0].display).toBeNull()
    expect(rows[0].children).toHaveLength(2)
    expect(rows[0].children[0]).toEqual({ key: 'id', label: 'Id', display: 'o-1' })
    expect(rows[0].children[1].label).toBe('Total Egp')
    expect(rows[0].children[1].display).toMatch(/EGP|ج\.م/)
    expect(JSON.stringify(rows)).not.toContain('{"id"')
  })

  it('joins arrays of scalars and drops nulls to —', () => {
    const rows = approvalPayloadLines(
      { product_id: ['p-1', 'p-2'], quantity: null },
      t,
    )
    expect(rows[0].display).toBe('p-1، p-2')
    expect(rows[1].display).toBe('—')
  })
})
