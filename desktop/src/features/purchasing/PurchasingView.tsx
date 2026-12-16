import { useCallback, useEffect, useState, type FC } from 'react'
import type { Platform } from '@/platform'
import { PageEmpty, PageError, PageLoading, PageNotice } from '@/components/PageState'
import { serverErrorText } from '@/shared/serverError'
import {
  UNKNOWN_SHOP_MONEY,
  centsToDecimal,
  formatShopCents,
  formatShopPrice,
  loadShopMoney,
  type ShopMoney,
} from '@/features/cashier/shopMoney'
import { decimalToCents } from '@/shared/cents'

/**
 * Purchasing, wired to the shop: GET suppliers (with the server's own
 * statement balance), GET purchase-orders, POST suppliers, POST
 * purchase-orders (line = a real catalog variant from pos/stock, never a
 * typed name the server cannot stock), POST …/approve, POST …/receive,
 * POST …/cancel, POST supplier-payments. It used to keep three invented
 * Saudi suppliers and two orders in local state that evaporated on tab
 * switch, in SAR for every shop.
 */

export interface Supplier {
  readonly id: string
  readonly name: string
  readonly phone?: string | null
  readonly contact_name?: string | null
  readonly status?: string
  readonly statement?: { readonly balance?: string } | null
}

export interface PurchaseOrderLine {
  readonly variant_id: string
  readonly product_name?: string | null
  readonly quantity: number
  readonly unit_cost: string
  readonly line_total: string
}

export interface PurchaseOrder {
  readonly id: string
  readonly number: string
  readonly supplier_id: string
  readonly order_date: string
  readonly status: string
  readonly total: string
  readonly paid: string
  readonly balance: string
  readonly payment_status: string
  readonly lines: readonly PurchaseOrderLine[]
}

interface StockRow {
  readonly variant_id?: string
  readonly id?: string
  readonly product_title?: string
  readonly name?: string
  readonly sku?: string
}

const STATUS_LABELS: Record<string, string> = {
  draft: 'مسودة',
  approved: 'معتمد',
  sent: 'مرسل إلى المورد',
  partially_received: 'مستلم جزئيًا',
  received: 'مستلم',
  cancelled: 'ملغي',
}

const PAYMENT_STATUS_LABELS: Record<string, string> = {
  unpaid: 'غير مسدد',
  partial: 'مسدد جزئيًا',
  partially_paid: 'مسدد جزئيًا',
  paid: 'مسدد',
}

const labelStyle = { display: 'block', marginBottom: '0.25rem', fontSize: '0.85rem', fontWeight: 600 } as const
const closeButtonStyle = { background: 'none', border: 'none', fontSize: '1.25rem', cursor: 'pointer' } as const

export const PurchasingView: FC<{ readonly platform: Platform }> = ({ platform }) => {
  const [activeTab, setActiveTab] = useState<'orders' | 'suppliers'>('orders')
  const [orders, setOrders] = useState<readonly PurchaseOrder[]>([])
  const [suppliers, setSuppliers] = useState<readonly Supplier[]>([])
  const [shop, setShop] = useState<ShopMoney>(UNKNOWN_SHOP_MONEY)
  const [search, setSearch] = useState('')
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState<string | null>(null)
  const [notice, setNotice] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)

  const [isNewPoOpen, setIsNewPoOpen] = useState(false)
  const [isNewSupplierOpen, setIsNewSupplierOpen] = useState(false)
  const [isPaymentOpen, setIsPaymentOpen] = useState(false)
  const [selectedSupplierForPayment, setSelectedSupplierForPayment] = useState<Supplier | null>(null)
  const [paymentAmount, setPaymentAmount] = useState('')
  const [paymentMethod, setPaymentMethod] = useState<'cash' | 'card' | 'wallet' | 'bank_transfer'>('cash')

  const [newPoSupplierId, setNewPoSupplierId] = useState('')
  const [stockRows, setStockRows] = useState<readonly StockRow[]>([])
  const [poLines, setPoLines] = useState<
    readonly { variantId: string; quantity: string; unitCost: string }[]
  >([{ variantId: '', quantity: '', unitCost: '' }])
  const [poError, setPoError] = useState<string | null>(null)

  const [newSupName, setNewSupName] = useState('')
  const [newSupPhone, setNewSupPhone] = useState('')
  const [newSupContact, setNewSupContact] = useState('')

  const load = useCallback(async () => {
    try {
      const [supplierRows, orderRows] = await Promise.all([
        platform.http.request<Supplier[]>('suppliers'),
        platform.http.request<PurchaseOrder[]>('purchase-orders?limit=100'),
      ])
      setSuppliers(Array.isArray(supplierRows) ? supplierRows : [])
      setOrders(Array.isArray(orderRows) ? orderRows : [])
      setError(null)
    } catch (e) {
      setError(serverErrorText(e, 'تعذّر قراءة المشتريات والموردين من الخادم. تحقق من الاتصال ثم أعد المحاولة.'))
    } finally {
      setLoading(false)
    }
  }, [platform.http])

  useEffect(() => {
    const timer = setTimeout(() => void load(), 0)
    return () => clearTimeout(timer)
  }, [load])

  useEffect(() => {
    void loadShopMoney(platform).then(setShop).catch(() => {})
  }, [platform])

  const supplierName = (id: string): string =>
    suppliers.find((s) => s.id === id)?.name ?? '—'

  async function run(action: () => Promise<void>, done: string): Promise<boolean> {
    setBusy(true)
    setError(null)
    try {
      await action()
      setNotice(done)
      await load()
      return true
    } catch (e) {
      setError(serverErrorText(e, 'تعذّر تنفيذ العملية على الخادم. لم يُحفظ شيء.'))
      return false
    } finally {
      setBusy(false)
    }
  }

  const openNewPo = async (): Promise<void> => {
    setIsNewPoOpen(true)
    setNewPoSupplierId((prev) => prev || suppliers[0]?.id || '')
    try {
      const rows = await platform.http.request<StockRow[]>('pos/stock')
      const list = Array.isArray(rows) ? rows : []
      setStockRows(list)
      setPoLines((prev) =>
        prev.map((line, index) =>
          index === 0 && !line.variantId
            ? { ...line, variantId: String(list[0]?.variant_id ?? list[0]?.id ?? '') }
            : line,
        ),
      )
    } catch (e) {
      setError(serverErrorText(e, 'تعذّر قراءة أصناف المخزون لاختيار صنف أمر الشراء.'))
    }
  }

  const handleCreatePo = async (): Promise<void> => {
    if (!newPoSupplierId) return
    // Every line is explicit: a quantity the merchant typed and a cost
    // they typed. An empty cost used to become a silent 0.
    for (const [index, line] of poLines.entries()) {
      const qty = Number(line.quantity)
      if (!line.variantId) {
        setPoError(`السطر ${index + 1}: اختر الصنف.`)
        return
      }
      if (!Number.isInteger(qty) || qty < 1) {
        setPoError(`السطر ${index + 1}: الكمية يجب أن تكون عددًا صحيحًا لا يقل عن 1.`)
        return
      }
      if (!line.unitCost.trim() || decimalToCents(line.unitCost) === null || decimalToCents(line.unitCost)! < 0n) {
        setPoError(`السطر ${index + 1}: اكتب تكلفة الوحدة كما اتفقت مع المورد — لا تُحفظ تكلفة صفر صامتة.`)
        return
      }
    }
    setPoError(null)
    const ok = await run(
      async () => {
        await platform.http.request('purchase-orders', {
          method: 'POST',
          body: {
            supplier_id: newPoSupplierId,
            lines: poLines.map((line) => ({
              variant_id: line.variantId,
              quantity: String(Number(line.quantity)),
              unit_cost: centsToDecimal(decimalToCents(line.unitCost) ?? 0n),
            })),
          },
        })
      },
      'حُفظ أمر الشراء على الخادم مسودةً لا تحرك مخزونًا قبل الاستلام.',
    )
    if (ok) {
      setIsNewPoOpen(false)
      setPoLines([{ variantId: '', quantity: '', unitCost: '' }])
    }
  }

  const poTotalCents = poLines.reduce((sum, line) => {
    const qty = Number(line.quantity)
    const cost = decimalToCents(line.unitCost)
    return Number.isInteger(qty) && qty > 0 && cost !== null
      ? sum + cost * BigInt(qty)
      : sum
  }, 0n)

  const handleCreateSupplier = async (): Promise<void> => {
    if (!newSupName.trim()) return
    const ok = await run(
      async () => {
        await platform.http.request('suppliers', {
          method: 'POST',
          body: {
            name: newSupName.trim(),
            phone: newSupPhone.trim() || null,
            contact_name: newSupContact.trim() || null,
          },
        })
      },
      'حُفظ المورد على الخادم.',
    )
    if (ok) {
      setIsNewSupplierOpen(false)
      setNewSupName('')
      setNewSupPhone('')
      setNewSupContact('')
    }
  }

  const handleRecordPayment = async (): Promise<void> => {
    if (!selectedSupplierForPayment || !paymentAmount.trim()) return
    const ok = await run(
      async () => {
        await platform.http.request('supplier-payments', {
          method: 'POST',
          body: {
            supplier_id: selectedSupplierForPayment.id,
            amount: paymentAmount.trim(),
            method: paymentMethod,
          },
        })
      },
      'سُجّلت الدفعة على الخادم وحُدّث رصيد المورد.',
    )
    if (ok) {
      setIsPaymentOpen(false)
      setSelectedSupplierForPayment(null)
      setPaymentAmount('')
    }
  }

  const filteredOrders = orders.filter((o) => {
    const q = search.trim().toLowerCase()
    if (!q) return true
    return o.number.toLowerCase().includes(q) || supplierName(o.supplier_id).toLowerCase().includes(q)
  })

  const filteredSuppliers = suppliers.filter((s) => {
    const q = search.trim().toLowerCase()
    if (!q) return true
    return (
      s.name.toLowerCase().includes(q) ||
      (s.phone ?? '').includes(q) ||
      (s.contact_name ?? '').toLowerCase().includes(q)
    )
  })

  if (loading && orders.length === 0 && suppliers.length === 0) {
    return (
      <div className="workstation__content">
        <PageLoading label="جارٍ قراءة المشتريات والموردين…" />
      </div>
    )
  }

  return (
    <div className="workstation__content">
      {error && <PageError message={error} onRetry={() => { setLoading(true); void load() }} />}
      {notice && !error && <PageNotice message={notice} />}
      <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', gap: '1rem', flexWrap: 'wrap' }}>
        <div style={{ display: 'flex', gap: '0.5rem' }}>
          <button
            type="button"
            className={`boot__button ${activeTab === 'orders' ? '' : 'boot__button--secondary'}`}
            style={{ background: activeTab === 'orders' ? 'var(--fh-accent)' : 'transparent', color: activeTab === 'orders' ? '#fff' : 'var(--fh-ink)' }}
            onClick={() => setActiveTab('orders')}
          >
            أوامر الشراء ({orders.length})
          </button>
          <button
            type="button"
            className={`boot__button ${activeTab === 'suppliers' ? '' : 'boot__button--secondary'}`}
            style={{ background: activeTab === 'suppliers' ? 'var(--fh-accent)' : 'transparent', color: activeTab === 'suppliers' ? '#fff' : 'var(--fh-ink)' }}
            onClick={() => setActiveTab('suppliers')}
          >
            قاعدة الموردين ({suppliers.length})
          </button>
        </div>
        <div style={{ display: 'flex', gap: '0.75rem' }}>
          <button type="button" className="boot__button" onClick={() => void openNewPo()}>
            أمر شراء جديد
          </button>
          <button type="button" className="boot__button" onClick={() => setIsNewSupplierOpen(true)}>
            إضافة مورد
          </button>
        </div>
      </div>

      <div>
        <input
          type="text"
          className="pos-search-input"
          placeholder={activeTab === 'orders' ? 'بحث برقم أمر الشراء أو اسم المورد…' : 'بحث في الموردين بالاسم أو رقم الهاتف…'}
          value={search}
          onChange={(e) => setSearch(e.target.value)}
          style={{ width: '100%', boxSizing: 'border-box' }}
        />
      </div>

      {activeTab === 'orders' &&
        (filteredOrders.length === 0 ? (
          <PageEmpty message="لا أوامر شراء بعد. أنشئ أول أمر شراء من زر «أمر شراء جديد»." />
        ) : (
          <div className="data-table-container">
            <table className="data-table">
              <thead>
                <tr>
                  <th>رقم الطلب</th>
                  <th>المورد</th>
                  <th>التاريخ</th>
                  <th>عدد الأصناف</th>
                  <th>إجمالي القيمة</th>
                  <th>حالة الاستلام</th>
                  <th>حالة السداد</th>
                  <th>إجراءات</th>
                </tr>
              </thead>
              <tbody>
                {filteredOrders.map((po) => {
                  const totalItems = po.lines.reduce((sum, line) => sum + line.quantity, 0)
                  return (
                    <tr key={po.id}>
                      <td style={{ fontWeight: 700, fontFamily: 'monospace' }}>{po.number}</td>
                      <td>{supplierName(po.supplier_id)}</td>
                      <td style={{ color: 'var(--fh-ink-muted)', fontSize: '0.85rem' }}>{po.order_date}</td>
                      <td>
                        {totalItems} قطعة ({po.lines.length} أصناف)
                      </td>
                      <td style={{ fontWeight: 600 }}>{formatShopPrice(po.total, shop)}</td>
                      <td>
                        <span className="workstation__badge workstation__badge--online">
                          {STATUS_LABELS[po.status] ?? po.status}
                        </span>
                      </td>
                      <td>{PAYMENT_STATUS_LABELS[po.payment_status] ?? po.payment_status}</td>
                      <td>
                        <div style={{ display: 'flex', gap: '0.4rem', flexWrap: 'wrap' }}>
                          {po.status === 'draft' && (
                            <button
                              type="button"
                              className="boot__button"
                              disabled={busy}
                              onClick={() =>
                                void run(
                                  async () => {
                                    await platform.http.request(`purchase-orders/${po.id}/approve`, { method: 'POST' })
                                  },
                                  'اعتُمد أمر الشراء على الخادم.',
                                )
                              }
                            >
                              اعتماد
                            </button>
                          )}
                          {(po.status === 'approved' || po.status === 'sent' || po.status === 'partially_received') && (
                            <button
                              type="button"
                              className="boot__button"
                              disabled={busy}
                              onClick={() =>
                                void run(
                                  async () => {
                                    await platform.http.request(`purchase-orders/${po.id}/receive`, { method: 'POST' })
                                  },
                                  'سُجّل استلام البضاعة على الخادم ودخلت المخزون.',
                                )
                              }
                            >
                              تسجيل الاستلام
                            </button>
                          )}
                          {po.status !== 'received' && po.status !== 'cancelled' && (
                            <button
                              type="button"
                              className="boot__button"
                              style={{ background: '#64748b' }}
                              disabled={busy}
                              onClick={() =>
                                void run(
                                  async () => {
                                    await platform.http.request(`purchase-orders/${po.id}/cancel`, { method: 'POST' })
                                  },
                                  'أُلغي أمر الشراء على الخادم.',
                                )
                              }
                            >
                              إلغاء
                            </button>
                          )}
                          {po.status === 'received' && (
                            <span style={{ fontSize: '0.85rem', color: '#16a34a' }}>مكتمل</span>
                          )}
                        </div>
                      </td>
                    </tr>
                  )
                })}
              </tbody>
            </table>
          </div>
        ))}

      {activeTab === 'suppliers' &&
        (filteredSuppliers.length === 0 ? (
          <PageEmpty message="لا موردون بعد. أضف أول مورد من زر «إضافة مورد»." />
        ) : (
          <div className="data-table-container">
            <table className="data-table">
              <thead>
                <tr>
                  <th>اسم الشركة / المورد</th>
                  <th>رقم الهاتف</th>
                  <th>مسؤول التواصل</th>
                  <th>الرصيد المستحق</th>
                  <th>إجراءات</th>
                </tr>
              </thead>
              <tbody>
                {filteredSuppliers.map((s) => {
                  const balance = s.statement?.balance
                  const hasDues = balance !== undefined && Number(balance) > 0
                  return (
                    <tr key={s.id}>
                      <td style={{ fontWeight: 600 }}>{s.name}</td>
                      <td style={{ direction: 'ltr', textAlign: 'right' }}>{s.phone ?? '—'}</td>
                      <td>{s.contact_name ?? '—'}</td>
                      <td style={{ fontWeight: 700, color: hasDues ? '#dc2626' : '#16a34a' }}>
                        {balance === undefined ? '—' : formatShopPrice(balance, shop)}
                      </td>
                      <td>
                        {hasDues ? (
                          <button
                            type="button"
                            className="boot__button"
                            style={{ padding: '0.35rem 0.75rem', fontSize: '0.85rem', background: '#0f766e' }}
                            onClick={() => {
                              setSelectedSupplierForPayment(s)
                              setPaymentAmount(balance ?? '')
                              setIsPaymentOpen(true)
                            }}
                          >
                            سداد دفعة
                          </button>
                        ) : (
                          <span style={{ fontSize: '0.85rem', color: 'var(--fh-ink-muted)' }}>لا توجد مستحقات</span>
                        )}
                      </td>
                    </tr>
                  )
                })}
              </tbody>
            </table>
          </div>
        ))}

      {isNewPoOpen && (
        <div className="modal-overlay">
          <div className="modal-card">
            <div className="modal-header">
              <h3 style={{ margin: 0, fontSize: '1.15rem' }}>إنشاء أمر شراء بضاعة</h3>
              <button type="button" onClick={() => setIsNewPoOpen(false)} style={closeButtonStyle}>
                ✕
              </button>
            </div>
            <div className="modal-body" style={{ display: 'flex', flexDirection: 'column', gap: '1rem' }}>
              <div>
                <label style={labelStyle}>المورد</label>
                <select
                  className="pos-search-input"
                  value={newPoSupplierId}
                  onChange={(e) => setNewPoSupplierId(e.target.value)}
                  style={{ width: '100%', boxSizing: 'border-box' }}
                >
                  {suppliers.length === 0 && <option value="">لا موردون — أضف موردًا أولًا</option>}
                  {suppliers.map((s) => (
                    <option key={s.id} value={s.id}>
                      {s.name}
                    </option>
                  ))}
                </select>
              </div>
              {poError && (
                <div role="alert" style={{ background: 'rgba(239,68,68,0.08)', border: '1px solid #ef4444', color: '#991b1b', padding: '0.75rem 1rem', borderRadius: 'var(--fh-radius)' }}>
                  {poError}
                </div>
              )}
              {poLines.map((line, index) => (
                <div
                  key={index}
                  style={{ border: '1px solid var(--fh-line)', borderRadius: 'var(--fh-radius)', padding: '0.85rem', display: 'flex', flexDirection: 'column', gap: '0.6rem' }}
                >
                  <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
                    <strong style={{ fontSize: '0.9rem' }}>سطر {index + 1}</strong>
                    {poLines.length > 1 && (
                      <button
                        type="button"
                        className="boot__button"
                        style={{ background: 'var(--fh-danger)', padding: '0.25rem 0.65rem', fontSize: '0.82rem' }}
                        onClick={() => setPoLines((prev) => prev.filter((_, i) => i !== index))}
                      >
                        حذف السطر
                      </button>
                    )}
                  </div>
                  <div>
                    <label style={labelStyle}>الصنف من مخزون المتجر</label>
                    <select
                      className="pos-search-input"
                      aria-label={`صنف السطر ${index + 1}`}
                      value={line.variantId}
                      onChange={(e) =>
                        setPoLines((prev) =>
                          prev.map((l, i) => (i === index ? { ...l, variantId: e.target.value } : l)),
                        )
                      }
                      style={{ width: '100%', boxSizing: 'border-box' }}
                    >
                      <option value="">اختر الصنف</option>
                      {stockRows.map((row) => {
                        const id = String(row.variant_id ?? row.id ?? '')
                        return (
                          <option key={id} value={id}>
                            {row.product_title ?? row.name ?? id}
                            {row.sku ? ` — ${row.sku}` : ''}
                          </option>
                        )
                      })}
                    </select>
                  </div>
                  <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: '0.75rem' }}>
                    <div>
                      <label style={labelStyle}>الكمية المطلوبة</label>
                      <input
                        type="number"
                        min={1}
                        className="pos-search-input"
                        aria-label={`كمية السطر ${index + 1}`}
                        placeholder="اكتب الكمية"
                        value={line.quantity}
                        onChange={(e) =>
                          setPoLines((prev) =>
                            prev.map((l, i) => (i === index ? { ...l, quantity: e.target.value } : l)),
                          )
                        }
                        style={{ width: '100%', boxSizing: 'border-box' }}
                      />
                    </div>
                    <div>
                      <label style={labelStyle}>تكلفة الوحدة عند المورد</label>
                      <input
                        type="text"
                        inputMode="decimal"
                        className="pos-search-input"
                        aria-label={`تكلفة السطر ${index + 1}`}
                        placeholder="اكتب التكلفة"
                        value={line.unitCost}
                        onChange={(e) =>
                          setPoLines((prev) =>
                            prev.map((l, i) => (i === index ? { ...l, unitCost: e.target.value } : l)),
                          )
                        }
                        style={{ width: '100%', boxSizing: 'border-box' }}
                      />
                    </div>
                  </div>
                </div>
              ))}
              <button
                type="button"
                className="boot__button"
                style={{ background: 'var(--fh-ink-muted)', alignSelf: 'flex-start' }}
                onClick={() =>
                  setPoLines((prev) => [...prev, { variantId: '', quantity: '', unitCost: '' }])
                }
              >
                إضافة سطر آخر
              </button>
              <div style={{ padding: '0.75rem', background: 'rgba(0,0,0,0.03)', borderRadius: 'var(--fh-radius)' }}>
                <strong>إجمالي الأمر: </strong>
                <span>{formatShopCents(poTotalCents, shop)}</span>
                <span style={{ display: 'block', fontSize: '0.82rem', color: 'var(--fh-ink-muted)', marginTop: '0.25rem' }}>
                  الأمر مسودة لا تحرك مخزونًا؛ الكمية تدخل المخزون عند الاستلام فقط.
                </span>
              </div>
            </div>
            <div className="modal-footer">
              <button type="button" className="boot__button" style={{ background: '#64748b' }} onClick={() => setIsNewPoOpen(false)}>
                إلغاء
              </button>
              <button
                type="button"
                className="boot__button"
                disabled={busy || !newPoSupplierId}
                onClick={() => void handleCreatePo()}
              >
                حفظ أمر الشراء
              </button>
            </div>
          </div>
        </div>
      )}

      {isNewSupplierOpen && (
        <div className="modal-overlay">
          <div className="modal-card">
            <div className="modal-header">
              <h3 style={{ margin: 0, fontSize: '1.15rem' }}>إضافة مورد جديد</h3>
              <button type="button" onClick={() => setIsNewSupplierOpen(false)} style={closeButtonStyle}>
                ✕
              </button>
            </div>
            <div className="modal-body" style={{ display: 'flex', flexDirection: 'column', gap: '1rem' }}>
              <div>
                <label style={labelStyle}>اسم المورد / المنشأة</label>
                <input
                  type="text"
                  className="pos-search-input"
                  placeholder="مثال: شركة التوزيع الحديثة"
                  value={newSupName}
                  onChange={(e) => setNewSupName(e.target.value)}
                  style={{ width: '100%', boxSizing: 'border-box' }}
                />
              </div>
              <div>
                <label style={labelStyle}>رقم الهاتف</label>
                <input
                  type="text"
                  className="pos-search-input"
                  placeholder="رقم هاتف المورد"
                  value={newSupPhone}
                  onChange={(e) => setNewSupPhone(e.target.value)}
                  style={{ width: '100%', boxSizing: 'border-box' }}
                />
              </div>
              <div>
                <label style={labelStyle}>مسؤول المبيعات / التواصل</label>
                <input
                  type="text"
                  className="pos-search-input"
                  placeholder="الاسم"
                  value={newSupContact}
                  onChange={(e) => setNewSupContact(e.target.value)}
                  style={{ width: '100%', boxSizing: 'border-box' }}
                />
              </div>
            </div>
            <div className="modal-footer">
              <button type="button" className="boot__button" style={{ background: '#64748b' }} onClick={() => setIsNewSupplierOpen(false)}>
                إلغاء
              </button>
              <button type="button" className="boot__button" disabled={busy || !newSupName.trim()} onClick={() => void handleCreateSupplier()}>
                حفظ المورد
              </button>
            </div>
          </div>
        </div>
      )}

      {isPaymentOpen && selectedSupplierForPayment && (
        <div className="modal-overlay">
          <div className="modal-card">
            <div className="modal-header">
              <h3 style={{ margin: 0, fontSize: '1.15rem' }}>تسجيل سداد دفعة للمورد</h3>
              <button type="button" onClick={() => setIsPaymentOpen(false)} style={closeButtonStyle}>
                ✕
              </button>
            </div>
            <div className="modal-body" style={{ display: 'flex', flexDirection: 'column', gap: '1rem' }}>
              <div>
                <strong>المورد: </strong> {selectedSupplierForPayment.name}
              </div>
              <div>
                <strong>الرصيد القائم: </strong>
                {selectedSupplierForPayment.statement?.balance
                  ? formatShopPrice(selectedSupplierForPayment.statement.balance, shop)
                  : '—'}
              </div>
              <div>
                <label style={labelStyle}>مبلغ الدفعة المسددة</label>
                <input
                  type="text"
                  inputMode="decimal"
                  className="pos-search-input"
                  value={paymentAmount}
                  onChange={(e) => setPaymentAmount(e.target.value)}
                  style={{ width: '100%', boxSizing: 'border-box' }}
                />
              </div>
              <div>
                <label style={labelStyle}>طريقة السداد</label>
                <select
                  className="pos-search-input"
                  value={paymentMethod}
                  onChange={(e) => setPaymentMethod(e.target.value as typeof paymentMethod)}
                  style={{ width: '100%', boxSizing: 'border-box' }}
                >
                  <option value="cash">نقدي</option>
                  <option value="card">بطاقة</option>
                  <option value="wallet">محفظة</option>
                  <option value="bank_transfer">تحويل بنكي</option>
                </select>
              </div>
            </div>
            <div className="modal-footer">
              <button type="button" className="boot__button" style={{ background: '#64748b' }} onClick={() => setIsPaymentOpen(false)}>
                إلغاء
              </button>
              <button type="button" className="boot__button" disabled={busy || !paymentAmount.trim()} onClick={() => void handleRecordPayment()}>
                تأكيد السداد وتحديث الحساب
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  )
}
