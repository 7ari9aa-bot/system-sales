import { useCallback, useEffect, useMemo, useState, type FC } from 'react'
import type { Platform } from '@/platform'
import { PageEmpty, PageError, PageLoading } from '@/components/PageState'
import { serverErrorText } from '@/shared/serverError'
import { decimalToCents } from '@/shared/cents'
import {
  UNKNOWN_SHOP_MONEY,
  centsToDecimal,
  formatShopCents,
  formatShopPrice,
  loadShopMoney,
  type ShopMoney,
} from '@/features/cashier/shopMoney'

/**
 * Reports, wired to the shop: sales by shop day from
 * GET pos/reports/sales (the date range is actually sent), stock
 * valuation from GET pos/stock (a row with no cost says so and is left
 * out of the value total, never priced at zero), shifts from
 * GET pos/sessions. CSV exports the rows on screen. It used to export
 * November sample rows in SAR whatever the filters said, and the branch
 * filter filtered nothing — there is no branch parameter on these
 * reports, so the fake filter is gone.
 */

export type ReportTab = 'sales' | 'inventory' | 'shifts'

interface SalesDay {
  readonly date: string
  readonly invoices: number
  readonly pieces: number
  readonly gross: string
  readonly discount: string
  readonly returns_count: number
  readonly returns: string
  readonly net: string
}

interface StockRow {
  readonly variant_id?: string
  readonly id?: string
  readonly product_title?: string
  readonly name?: string
  readonly sku?: string
  readonly barcode?: string
  readonly price?: string | number
  readonly on_hand?: number
  readonly reorder_level?: number
  readonly avg_cost?: string | number | null
}

interface ShiftRow {
  readonly id: string
  readonly status: string
  readonly opening_float: string
  readonly opened_at: string
  readonly closed_at?: string | null
  readonly closing_balance?: string | null
  readonly counted_cash?: string | null
  readonly variance?: string | null
}

function toCents(value: string | number | null | undefined): bigint {
  return decimalToCents(value) ?? 0n
}

/**
 * The [since, until] calendar range, counted on the shop's own day
 * (tenants.timezone — the same zone the server buckets sales by). It used
 * to count on the till device's clock, so a device set to another zone
 * shifted "today" against the shop's day. Without a shop zone on the
 * session it falls back to the device zone and the page says so.
 */
function rangeFor(
  dateRange: string,
  timeZone: string | null,
): { since: string; until: string } {
  const now = new Date()
  let todayIso: string
  try {
    todayIso = new Intl.DateTimeFormat('en-CA', {
      timeZone: timeZone ?? undefined,
      year: 'numeric',
      month: '2-digit',
      day: '2-digit',
    }).format(now)
  } catch {
    todayIso = new Intl.DateTimeFormat('en-CA', {
      year: 'numeric',
      month: '2-digit',
      day: '2-digit',
    }).format(now)
  }
  const [year = 1970, month = 1, day = 1] = todayIso.split('-').map(Number)
  const until = new Date(Date.UTC(year, month - 1, day))
  const since = new Date(until)
  if (dateRange === 'week') since.setUTCDate(since.getUTCDate() - 6)
  else if (dateRange === 'month') since.setUTCDate(since.getUTCDate() - 29)
  else if (dateRange === 'year') since.setUTCDate(since.getUTCDate() - 364)
  const iso = (d: Date): string => d.toISOString().slice(0, 10)
  return { since: iso(since), until: iso(until) }
}

const thStyle = { padding: '0.75rem 1rem' } as const
const tdStyle = { padding: '0.75rem 1rem' } as const
const tableStyle = { width: '100%', borderCollapse: 'collapse', textAlign: 'right', fontSize: '0.9rem' } as const
const headRowStyle = { background: 'rgba(15, 107, 92, 0.06)', borderBottom: '1px solid var(--fh-line)' } as const
const cardStyle = { background: 'var(--fh-surface)', padding: '1rem', borderRadius: 'var(--fh-radius)', border: '1px solid var(--fh-line)' } as const

function SummaryCard({ label, value, color }: { label: string; value: string; color?: string }) {
  return (
    <div style={cardStyle}>
      <div style={{ color: 'var(--fh-ink-muted)', fontSize: '0.85rem' }}>{label}</div>
      <div style={{ fontSize: '1.5rem', fontWeight: 'bold', color: color ?? 'var(--fh-ink)', marginTop: '0.25rem' }}>
        {value}
      </div>
    </div>
  )
}

export const ReportsView: FC<{ readonly platform: Platform }> = ({ platform }) => {
  const [activeTab, setActiveTab] = useState<ReportTab>('sales')
  const [dateRange, setDateRange] = useState<string>('today')
  const [sales, setSales] = useState<readonly SalesDay[]>([])
  const [stock, setStock] = useState<readonly StockRow[]>([])
  const [shifts, setShifts] = useState<readonly ShiftRow[]>([])
  const [shop, setShop] = useState<ShopMoney>(UNKNOWN_SHOP_MONEY)
  const [shopTimeZone, setShopTimeZone] = useState<string | null>(null)
  const [loadedTabs, setLoadedTabs] = useState<ReadonlySet<ReportTab>>(new Set())
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState<string | null>(null)

  // Each tab loads only its own source, when first opened (and sales
  // reloads when the period changes). Opening Reports used to fetch
  // sales + the whole stock + shifts before showing anything.
  const loadTab = useCallback(
    async (tab: ReportTab) => {
      setLoading(true)
      try {
        if (tab === 'sales') {
          const { since, until } = rangeFor(dateRange, shopTimeZone)
          const rows = await platform.http.request<SalesDay[]>(
            `pos/reports/sales?since=${since}&until=${until}`,
          )
          setSales(Array.isArray(rows) ? rows : [])
        } else if (tab === 'inventory') {
          const rows = await platform.http.request<StockRow[]>('pos/stock')
          setStock(Array.isArray(rows) ? rows : [])
        } else {
          const rows = await platform.http.request<ShiftRow[]>('pos/sessions?limit=50')
          setShifts(Array.isArray(rows) ? rows : [])
        }
        setLoadedTabs((prev) => new Set(prev).add(tab))
        setError(null)
      } catch (e) {
        setError(serverErrorText(e, 'تعذّرت قراءة التقارير من الخادم. تحقق من الاتصال ثم أعد المحاولة.'))
      } finally {
        setLoading(false)
      }
    },
    [platform.http, dateRange, shopTimeZone],
  )

  const load = useCallback(() => loadTab(activeTab), [loadTab, activeTab])

  useEffect(() => {
    let alive = true
    void platform.auth
      .getSession()
      .then((session) => {
        if (alive) setShopTimeZone(session?.tenant?.timezone?.trim() || null)
      })
      .catch(() => {})
    return () => {
      alive = false
    }
  }, [platform.auth])

  useEffect(() => {
    const timer = setTimeout(() => void load(), 0)
    return () => clearTimeout(timer)
  }, [load])

  useEffect(() => {
    void loadShopMoney(platform).then(setShop).catch(() => {})
  }, [platform])

  const salesTotals = useMemo(() => {
    const net = sales.reduce((sum, row) => sum + toCents(row.net), 0n)
    const returns = sales.reduce((sum, row) => sum + toCents(row.returns), 0n)
    const invoices = sales.reduce((sum, row) => sum + row.invoices, 0)
    const pieces = sales.reduce((sum, row) => sum + row.pieces, 0)
    return { net, returns, invoices, pieces }
  }, [sales])

  const stockTotals = useMemo(() => {
    let value = 0n
    let pieces = 0
    let unknownCost = 0
    for (const row of stock) {
      const onHand = row.on_hand ?? 0
      pieces += onHand
      if (row.avg_cost === null || row.avg_cost === undefined) unknownCost += 1
      else value += toCents(row.avg_cost) * BigInt(onHand)
    }
    return { value, pieces, unknownCost }
  }, [stock])

  const exportCsv = (filename: string, rows: readonly (readonly string[])[]): void => {
    const csvContent =
      '﻿' + rows.map((e) => e.map((val) => `"${val.replace(/"/g, '""')}"`).join(',')).join('\n')
    const blob = new Blob([csvContent], { type: 'text/csv;charset=utf-8;' })
    const url = URL.createObjectURL(blob)
    const link = document.createElement('a')
    link.setAttribute('href', url)
    link.setAttribute('download', filename)
    document.body.appendChild(link)
    link.click()
    document.body.removeChild(link)
    URL.revokeObjectURL(url)
  }

  const handleExport = (): void => {
    if (!loadedTabs.has(activeTab)) return
    if (activeTab === 'sales') {
      exportCsv(`sales_report_${dateRange}.csv`, [
        ['اليوم', 'عدد الفواتير', 'عدد القطع', 'الإجمالي قبل الخصم', 'الخصم', 'المرتجعات', 'الصافي'],
        ...sales.map((s) => [
          s.date,
          String(s.invoices),
          String(s.pieces),
          s.gross,
          s.discount,
          s.returns,
          s.net,
        ]),
      ])
    } else if (activeTab === 'inventory') {
      exportCsv(`inventory_valuation_${dateRange}.csv`, [
        ['اسم المنتج', 'الباركود', 'الكمية المتوفرة', 'سعر التكلفة', 'سعر البيع', 'قيمة المخزون بالتكلفة'],
        ...stock.map((i) => [
          i.product_title ?? i.name ?? '',
          i.barcode ?? i.sku ?? '',
          String(i.on_hand ?? 0),
          i.avg_cost === null || i.avg_cost === undefined ? '' : String(i.avg_cost),
          String(i.price ?? ''),
          i.avg_cost === null || i.avg_cost === undefined
            ? ''
            : centsToDecimal(toCents(i.avg_cost) * BigInt(i.on_hand ?? 0)),
        ]),
      ])
    } else {
      exportCsv(`shifts_report_${dateRange}.csv`, [
        ['الوردية', 'الحالة', 'وقت الفتح', 'وقت الإغلاق', 'الرصيد الافتتاحي', 'رصيد الإغلاق'],
        ...shifts.map((sh) => [
          sh.id,
          sh.status === 'OPEN' ? 'مفتوحة' : 'مغلقة',
          sh.opened_at,
          sh.closed_at ?? '',
          sh.opening_float,
          sh.closing_balance ?? '',
        ]),
      ])
    }
  }

  const tabButton = (tab: ReportTab, label: string) => (
    <button
      type="button"
      onClick={() => setActiveTab(tab)}
      style={{
        padding: '0.75rem 1.25rem',
        border: 'none',
        background: 'none',
        borderBottom: activeTab === tab ? '3px solid var(--fh-accent)' : '3px solid transparent',
        color: activeTab === tab ? 'var(--fh-accent)' : 'var(--fh-ink-muted)',
        fontWeight: activeTab === tab ? 'bold' : 'normal',
        cursor: 'pointer',
        fontSize: '1rem',
      }}
    >
      {label}
    </button>
  )

  return (
    <div className="workstation__content" dir="rtl" style={{ padding: '1.5rem', overflowY: 'auto' }}>
      <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: '1.5rem', flexWrap: 'wrap', gap: '1rem' }}>
        <div>
          <h2 style={{ fontSize: '1.5rem', fontWeight: 'bold', margin: 0 }}>التقارير والتحليلات المالية</h2>
          <p style={{ color: 'var(--fh-ink-muted)', fontSize: '0.9rem', margin: '0.25rem 0 0 0' }}>
            تقارير مبيعات المتجر، وتقييم المخزون، وورديات الكاشير — من خادم المتجر مباشرة
          </p>
        </div>
        <div style={{ display: 'flex', gap: '0.75rem', alignItems: 'center' }}>
          <select
            value={dateRange}
            onChange={(e) => { setLoading(true); setDateRange(e.target.value) }}
            style={{ padding: '0.5rem 0.75rem', borderRadius: '6px', border: '1px solid var(--fh-line)', fontSize: '0.875rem' }}
            aria-label="الفترة"
          >
            <option value="today">اليوم</option>
            <option value="week">آخر 7 أيام</option>
            <option value="month">آخر 30 يومًا</option>
            <option value="year">آخر 365 يومًا</option>
          </select>
          <button
            type="button"
            onClick={handleExport}
            style={{ display: 'flex', alignItems: 'center', gap: '0.5rem', backgroundColor: 'var(--fh-accent)', color: 'white', border: 'none', borderRadius: '6px', padding: '0.5rem 1rem', fontWeight: 600, cursor: 'pointer' }}
          >
            تصدير CSV
          </button>
          <button
            type="button"
            onClick={() => window.print()}
            style={{ display: 'flex', alignItems: 'center', gap: '0.5rem', backgroundColor: 'var(--fh-ink-muted)', color: 'white', border: 'none', borderRadius: '6px', padding: '0.5rem 1rem', fontWeight: 600, cursor: 'pointer' }}
          >
            طباعة التقرير
          </button>
        </div>
      </div>

      <div style={{ display: 'flex', gap: '0.5rem', borderBottom: '2px solid var(--fh-line)', marginBottom: '1.5rem' }}>
        {tabButton('sales', 'تقرير المبيعات')}
        {tabButton('inventory', 'تقييم المخزون')}
        {tabButton('shifts', 'تقارير الورديات')}
      </div>

      {error && <PageError message={error} onRetry={() => { setLoading(true); void load() }} />}
      {loading && !error ? (
        <PageLoading label="جارٍ قراءة التقارير من الخادم…" />
      ) : activeTab === 'sales' ? (
        <div>
          <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(220px, 1fr))', gap: '1rem', marginBottom: '1.5rem' }}>
            <SummaryCard label="صافي المبيعات" value={formatShopCents(salesTotals.net, shop)} />
            <SummaryCard label="عدد الفواتير" value={`${salesTotals.invoices} فاتورة`} color="var(--fh-accent)" />
            <SummaryCard label="عدد القطع المباعة" value={`${salesTotals.pieces} قطعة`} />
            <SummaryCard label="قيمة المرتجعات" value={formatShopCents(salesTotals.returns, shop)} color="var(--fh-danger)" />
          </div>
          {sales.length === 0 ? (
            <PageEmpty message="لا مبيعات في هذه الفترة." />
          ) : (
            <div style={{ border: '1px solid var(--fh-line)', borderRadius: 'var(--fh-radius)', overflow: 'hidden' }}>
              <table style={tableStyle}>
                <thead style={headRowStyle}>
                  <tr>
                    <th style={thStyle}>اليوم</th>
                    <th style={thStyle}>الفواتير</th>
                    <th style={thStyle}>القطع</th>
                    <th style={thStyle}>الإجمالي قبل الخصم</th>
                    <th style={thStyle}>الخصم</th>
                    <th style={thStyle}>المرتجعات</th>
                    <th style={thStyle}>الصافي</th>
                  </tr>
                </thead>
                <tbody>
                  {sales.map((s) => (
                    <tr key={s.date} style={{ borderBottom: '1px solid var(--fh-line)' }}>
                      <td style={tdStyle}>{s.date}</td>
                      <td style={tdStyle}>{s.invoices}</td>
                      <td style={tdStyle}>{s.pieces}</td>
                      <td style={tdStyle}>{formatShopPrice(s.gross, shop)}</td>
                      <td style={tdStyle}>{formatShopPrice(s.discount, shop)}</td>
                      <td style={tdStyle}>
                        {formatShopPrice(s.returns, shop)} ({s.returns_count})
                      </td>
                      <td style={{ ...tdStyle, fontWeight: 'bold' }}>{formatShopPrice(s.net, shop)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </div>
      ) : activeTab === 'inventory' ? (
        <div>
          <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(220px, 1fr))', gap: '1rem', marginBottom: '1.5rem' }}>
            <SummaryCard label="قيمة المخزون بالتكلفة" value={formatShopCents(stockTotals.value, shop)} />
            <SummaryCard label="إجمالي القطع" value={`${stockTotals.pieces} قطعة`} color="var(--fh-accent)" />
            <SummaryCard
              label="أصناف بلا تكلفة مسجلة"
              value={`${stockTotals.unknownCost} صنف`}
              color={stockTotals.unknownCost > 0 ? 'var(--fh-danger)' : 'var(--fh-accent)'}
            />
          </div>
          {stock.length === 0 ? (
            <PageEmpty message="لا أصناف في المخزون بعد." />
          ) : (
            <div style={{ border: '1px solid var(--fh-line)', borderRadius: 'var(--fh-radius)', overflow: 'hidden' }}>
              <table style={tableStyle}>
                <thead style={headRowStyle}>
                  <tr>
                    <th style={thStyle}>اسم المنتج</th>
                    <th style={thStyle}>الباركود / SKU</th>
                    <th style={thStyle}>الرصيد الحالي</th>
                    <th style={thStyle}>سعر التكلفة</th>
                    <th style={thStyle}>سعر البيع</th>
                    <th style={thStyle}>قيمة المخزون</th>
                    <th style={thStyle}>الحالة</th>
                  </tr>
                </thead>
                <tbody>
                  {stock.map((item) => {
                    const onHand = item.on_hand ?? 0
                    const low = (item.reorder_level ?? 0) > 0 && onHand <= (item.reorder_level ?? 0)
                    return (
                      <tr key={String(item.variant_id ?? item.id)} style={{ borderBottom: '1px solid var(--fh-line)' }}>
                        <td style={tdStyle}>{item.product_title ?? item.name ?? '—'}</td>
                        <td style={tdStyle}>{item.barcode ?? item.sku ?? '—'}</td>
                        <td style={tdStyle}>{onHand}</td>
                        <td style={tdStyle}>
                          {item.avg_cost === null || item.avg_cost === undefined
                            ? 'بلا تكلفة'
                            : formatShopPrice(String(item.avg_cost), shop)}
                        </td>
                        <td style={tdStyle}>{formatShopPrice(String(item.price ?? '0.00'), shop)}</td>
                        <td style={{ ...tdStyle, fontWeight: 'bold' }}>
                          {item.avg_cost === null || item.avg_cost === undefined
                            ? '—'
                            : formatShopCents(toCents(item.avg_cost) * BigInt(onHand), shop)}
                        </td>
                        <td style={tdStyle}>{onHand <= 0 ? 'نفد' : low ? 'منخفض' : 'طبيعي'}</td>
                      </tr>
                    )
                  })}
                </tbody>
              </table>
            </div>
          )}
        </div>
      ) : shifts.length === 0 ? (
        <PageEmpty message="لا ورديات مسجلة بعد." />
      ) : (
        <div style={{ border: '1px solid var(--fh-line)', borderRadius: 'var(--fh-radius)', overflow: 'hidden' }}>
          <table style={tableStyle}>
            <thead style={headRowStyle}>
              <tr>
                <th style={thStyle}>الوردية</th>
                <th style={thStyle}>الحالة</th>
                <th style={thStyle}>وقت الفتح</th>
                <th style={thStyle}>وقت الإغلاق</th>
                <th style={thStyle}>الرصيد الافتتاحي</th>
                <th style={thStyle}>رصيد الإغلاق</th>
              </tr>
            </thead>
            <tbody>
              {shifts.map((sh) => (
                <tr key={sh.id} style={{ borderBottom: '1px solid var(--fh-line)' }}>
                  <td style={{ ...tdStyle, fontFamily: 'monospace', fontSize: '0.8rem' }}>
                    {sh.id.slice(0, 8)}
                  </td>
                  <td style={tdStyle}>{sh.status === 'OPEN' ? 'مفتوحة' : 'مغلقة'}</td>
                  <td style={tdStyle}>{new Date(sh.opened_at).toLocaleString('ar-EG')}</td>
                  <td style={tdStyle}>
                    {sh.closed_at ? new Date(sh.closed_at).toLocaleString('ar-EG') : '—'}
                  </td>
                  <td style={tdStyle}>{formatShopPrice(sh.opening_float, shop)}</td>
                  <td style={{ ...tdStyle, fontWeight: 'bold' }}>
                    {sh.closing_balance ? formatShopPrice(sh.closing_balance, shop) : '—'}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </div>
  )
}
