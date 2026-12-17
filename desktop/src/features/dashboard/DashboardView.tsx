import { useCallback, useEffect, useState, type FC } from 'react'
import type { Platform } from '@/platform'
import { PageEmpty, PageError, PageLoading } from '@/components/PageState'
import { serverErrorText } from '@/shared/serverError'
import { UNKNOWN_SHOP_MONEY, formatShopPrice, loadShopMoney, type ShopMoney } from '@/features/cashier/shopMoney'

/**
 * The workstation dashboard, wired to the shop: KPI cards from
 * GET analytics/dashboard (the same read model the web dashboard uses,
 * 30-day window, tenant timezone and currency) and the latest till
 * receipts from GET pos/receipts. It used to render invented numbers —
 * 4,850 SAR, 38 invoices, a cashier who does not exist — for every shop.
 */

interface DashboardData {
  readonly orders?: {
    readonly currency?: string
    readonly net_revenue?: string
    readonly orders_count?: number
    readonly net_aov?: string
  }
  readonly conversations?: { readonly open?: number; readonly unread?: number }
  readonly customers?: number
  readonly products_active?: number
  readonly low_stock_count?: number
  readonly out_of_stock_count?: number
}

interface ReceiptRow {
  readonly id: string
  readonly number?: string
  readonly kind?: string
  readonly issued_at?: string
  readonly grand_total?: string | null
  readonly customer_name?: string | null
  readonly payment_methods?: readonly string[]
  readonly order_status?: string | null
}

const PAYMENT_LABELS: Record<string, string> = {
  cash: 'نقدي',
  card: 'بطاقة',
  wallet: 'محفظة',
  bank_transfer: 'تحويل بنكي',
  split: 'مجزأ',
}

const cardStyle = {
  padding: '1.25rem',
  border: '1px solid var(--fh-line)',
  borderRadius: 'var(--fh-radius)',
  background: 'var(--fh-surface)',
} as const

export const DashboardView: FC<{
  readonly platform: Platform
  readonly onNavigate?: (tab: 'inventory' | 'inbox' | 'reports' | 'cashier') => void
}> = ({ platform, onNavigate }) => {
  const [data, setData] = useState<DashboardData | null>(null)
  const [receipts, setReceipts] = useState<readonly ReceiptRow[]>([])
  const [shop, setShop] = useState<ShopMoney>(UNKNOWN_SHOP_MONEY)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState<string | null>(null)
  const [asOf, setAsOf] = useState<Date | null>(null)
  const [refreshing, setRefreshing] = useState(false)

  const load = useCallback(async () => {
    try {
      const [dashResult, rowsResult] = await Promise.allSettled([
        platform.http.request<DashboardData>('analytics/dashboard'),
        platform.http.request<ReceiptRow[]>('pos/receipts?limit=8'),
      ])
      if (dashResult.status === 'rejected') throw dashResult.reason
      setData(dashResult.value ?? {})
      setReceipts(
        rowsResult.status === 'fulfilled' && Array.isArray(rowsResult.value) ? rowsResult.value : [],
      )
      // When these numbers were read, shown on the page: a stale figure
      // must never pose as a live one.
      setAsOf(new Date())
      setError(null)
    } catch (e) {
      setError(serverErrorText(e, 'تعذّر قراءة مؤشرات المتجر من الخادم. تحقق من الاتصال ثم أعد المحاولة.'))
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

  if (loading && !data) {
    return (
      <div className="workstation__content">
        <PageLoading label="جارٍ قراءة مؤشرات المتجر…" />
      </div>
    )
  }
  if (error && !data) {
    return (
      <div className="workstation__content">
        <PageError message={error} onRetry={() => { setLoading(true); void load() }} />
      </div>
    )
  }

  const orders = data?.orders ?? {}
  const money: ShopMoney = orders.currency
    ? { ...shop, currency: orders.currency.toUpperCase() }
    : shop
  const lowStock = data?.low_stock_count ?? 0
  const outOfStock = data?.out_of_stock_count ?? 0
  const unread = data?.conversations?.unread ?? 0
  const openConversations = data?.conversations?.open ?? 0

  const actions: readonly { label: string; tab: 'inventory' | 'inbox' }[] = [
    ...(outOfStock > 0
      ? [{ label: `${outOfStock} صنف نفد من المخزون — راجع المخزون واطلب بضاعة`, tab: 'inventory' as const }]
      : []),
    ...(lowStock > 0
      ? [{ label: `${lowStock} صنف تحت حد التنبيه — راجع المخزون قبل أن ينفد`, tab: 'inventory' as const }]
      : []),
    ...(unread > 0
      ? [{ label: `${unread} محادثة غير مقروءة بانتظار الرد`, tab: 'inbox' as const }]
      : []),
  ]

  return (
    <div className="workstation__content">
      {error && <PageError message={error} onRetry={() => { setLoading(true); void load() }} />}
      <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', gap: '1rem', flexWrap: 'wrap' }}>
        <span style={{ fontSize: '0.85rem', color: 'var(--fh-ink-muted)' }} role="status">
          {asOf
            ? `الأرقام كما قرئت من الخادم في ${asOf.toLocaleTimeString('ar-EG', { hour: '2-digit', minute: '2-digit', second: '2-digit' })}`
            : 'جارٍ قراءة الأرقام من الخادم…'}
        </span>
        <button
          type="button"
          className="boot__button"
          disabled={refreshing}
          onClick={() => {
            setRefreshing(true)
            void load().finally(() => setRefreshing(false))
          }}
        >
          {refreshing ? 'جارٍ التحديث…' : 'تحديث الأرقام'}
        </button>
      </div>

      {actions.length > 0 && (
        <div
          style={{
            border: '1px solid var(--fh-line)',
            borderInlineStart: '4px solid var(--fh-danger)',
            borderRadius: 'var(--fh-radius)',
            padding: '1rem 1.25rem',
            background: 'var(--fh-surface)',
          }}
        >
          <h3 style={{ margin: '0 0 0.6rem 0', fontSize: '1rem' }}>يحتاج إجراء</h3>
          <div style={{ display: 'flex', flexDirection: 'column', gap: '0.45rem' }}>
            {actions.map((action) => (
              <button
                key={action.label}
                type="button"
                onClick={() => onNavigate?.(action.tab)}
                style={{
                  textAlign: 'start',
                  background: 'none',
                  border: 'none',
                  padding: 0,
                  color: 'var(--fh-accent)',
                  cursor: onNavigate ? 'pointer' : 'default',
                  fontSize: '0.95rem',
                  fontWeight: 600,
                }}
              >
                {action.label} ←
              </button>
            ))}
          </div>
        </div>
      )}
      <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(220px, 1fr))', gap: '1rem' }}>
        <div
          style={{ ...cardStyle, cursor: onNavigate ? 'pointer' : undefined }}
          role={onNavigate ? 'button' : undefined}
          tabIndex={onNavigate ? 0 : undefined}
          title={onNavigate ? 'فتح التقارير' : undefined}
          onClick={() => onNavigate?.('reports')}
          onKeyDown={(e) => { if (e.key === 'Enter') onNavigate?.('reports') }}
        >
          <div style={{ color: 'var(--fh-ink-muted)', fontSize: '0.875rem' }}>صافي المبيعات (آخر 30 يومًا)</div>
          <div style={{ fontSize: '1.75rem', fontWeight: 700, color: 'var(--fh-accent)', marginTop: '0.5rem' }}>
            {formatShopPrice(orders.net_revenue ?? '0.00', money)}
          </div>
          <div style={{ fontSize: '0.8rem', color: 'var(--fh-ink-muted)', marginTop: '0.25rem' }}>
            متوسط الطلب: {formatShopPrice(orders.net_aov ?? '0.00', money)}
          </div>
        </div>

        <div style={cardStyle}>
          <div style={{ color: 'var(--fh-ink-muted)', fontSize: '0.875rem' }}>عدد الطلبات (آخر 30 يومًا)</div>
          <div style={{ fontSize: '1.75rem', fontWeight: 700, marginTop: '0.5rem' }}>
            {orders.orders_count ?? 0} طلب
          </div>
          <div style={{ fontSize: '0.8rem', color: 'var(--fh-ink-muted)', marginTop: '0.25rem' }}>
            العملاء: {data?.customers ?? 0} — المنتجات النشطة: {data?.products_active ?? 0}
          </div>
        </div>

        <div
          style={{ ...cardStyle, cursor: onNavigate ? 'pointer' : undefined }}
          role={onNavigate ? 'button' : undefined}
          tabIndex={onNavigate ? 0 : undefined}
          title={onNavigate ? 'فتح المخزون' : undefined}
          onClick={() => onNavigate?.('inventory')}
          onKeyDown={(e) => { if (e.key === 'Enter') onNavigate?.('inventory') }}
        >
          <div style={{ color: 'var(--fh-ink-muted)', fontSize: '0.875rem' }}>تنبيهات المخزون</div>
          <div
            style={{
              fontSize: '1.75rem',
              fontWeight: 700,
              color: lowStock + outOfStock > 0 ? 'var(--fh-danger)' : 'var(--fh-accent)',
              marginTop: '0.5rem',
            }}
          >
            {lowStock + outOfStock} صنف
          </div>
          <div style={{ fontSize: '0.8rem', color: 'var(--fh-ink-muted)', marginTop: '0.25rem' }}>
            منخفض: {lowStock} — نفد: {outOfStock}
          </div>
        </div>

        <div
          style={{ ...cardStyle, cursor: onNavigate ? 'pointer' : undefined }}
          role={onNavigate ? 'button' : undefined}
          tabIndex={onNavigate ? 0 : undefined}
          title={onNavigate ? 'فتح صندوق الوارد' : undefined}
          onClick={() => onNavigate?.('inbox')}
          onKeyDown={(e) => { if (e.key === 'Enter') onNavigate?.('inbox') }}
        >
          <div style={{ color: 'var(--fh-ink-muted)', fontSize: '0.875rem' }}>المحادثات</div>
          <div style={{ fontSize: '1.75rem', fontWeight: 700, color: 'var(--fh-accent)', marginTop: '0.5rem' }}>
            {unread} غير مقروءة
          </div>
          <div style={{ fontSize: '0.8rem', color: 'var(--fh-ink-muted)', marginTop: '0.25rem' }}>
            محادثات مفتوحة: {openConversations}
          </div>
        </div>
      </div>

      <div style={{ marginTop: '1rem', border: '1px solid var(--fh-line)', borderRadius: 'var(--fh-radius)', padding: '1.25rem', background: 'var(--fh-surface)' }}>
        <h3 style={{ margin: '0 0 1rem 0', fontSize: '1.1rem' }}>أحدث فواتير الكاشير</h3>
        {receipts.length === 0 ? (
          <PageEmpty message="لا فواتير بعد. ستظهر هنا فواتير الكاشير فور إصدارها." />
        ) : (
          <div className="data-table-container">
            <table className="data-table">
              <thead>
                <tr>
                  <th>رقم الفاتورة</th>
                  <th>الوقت</th>
                  <th>العميل</th>
                  <th>طريقة الدفع</th>
                  <th>الإجمالي</th>
                  <th>الحالة</th>
                </tr>
              </thead>
              <tbody>
                {receipts.map((r) => (
                  <tr key={r.id}>
                    <td style={{ direction: 'ltr', textAlign: 'right' }}>{r.number ?? '—'}</td>
                    <td>
                      {r.issued_at
                        ? new Date(r.issued_at).toLocaleString('ar-EG', {
                            day: '2-digit',
                            month: '2-digit',
                            hour: '2-digit',
                            minute: '2-digit',
                          })
                        : '—'}
                    </td>
                    <td>{r.customer_name ?? 'عميل نقدي'}</td>
                    <td>
                      {(r.payment_methods ?? []).map((m) => PAYMENT_LABELS[m] ?? m).join(' + ') || '—'}
                    </td>
                    <td style={{ fontWeight: 600 }}>
                      {r.grand_total ? formatShopPrice(r.grand_total, money) : '—'}
                    </td>
                    <td>
                      <span className="workstation__badge workstation__badge--online">
                        {r.order_status === 'cancelled'
                          ? 'ملغاة'
                          : r.kind === 'return'
                            ? 'مرتجع'
                            : 'مكتملة'}
                      </span>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </div>
    </div>
  )
}
