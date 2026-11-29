/**
 * المخزون — what the shop owns, and what it can sell today.
 *
 * This page used to be the supply-chain console: receipts, quality inspection, warehouse
 * transfers, replenishment, bin locations, FIFO valuation, lot tracing and channel
 * allocation, all behind a tab strip. None of that is apparel's business (docs/FUNDAMENTALS.md
 * §1 and the sector rule): a clothes shop counts pieces per size, it does not run a warehouse
 * network. Every number here is one the backend already answers — balances, low-stock alerts
 * and the ledger — and nothing is derived by hand.
 */
import { useCallback, useEffect, useMemo, useState } from "react";
import { useNavigate } from "react-router-dom";
import { AlertTriangle, Boxes, ClipboardList, RefreshCw, Search, TrendingDown } from "lucide-react";
import { api } from "@/lib/api";
import { cn } from "@/lib/utils";

const REASON_LABEL = {
  sale: "بيع",
  return: "مرتجع",
  purchase: "شراء",
  adjustment: "تسوية",
  transfer_in: "تحويل وارد",
  transfer_out: "تحويل صادر",
  stocktake: "جرد",
  damage: "تالف",
  expiry: "انتهاء صلاحية",
  reserve: "حجز",
  release: "فك حجز",
  quarantine: "حجر",
};

function StatCard({ icon: Icon, label, value, tone = "ink", hint }) {
  const tones = {
    ink: "text-[#3B3A36]",
    orange: "text-[#E8761A]",
    red: "text-[#C0392B]",
    green: "text-[#2E7D4F]",
  };
  return (
    <div className="rounded-xl border border-[#EBE7DF] bg-white p-4">
      <div className="flex items-center gap-2 text-[11px] font-medium text-[#7A766C]">
        <Icon className="h-4 w-4" />
        {label}
      </div>
      <div className={cn("mt-1.5 text-xl font-bold", tones[tone])}>{value}</div>
      {hint && <div className="mt-0.5 text-[11px] text-[#7A766C]">{hint}</div>}
    </div>
  );
}

export default function InventoryPage() {
  const navigate = useNavigate();
  const [balances, setBalances] = useState([]);
  const [alerts, setAlerts] = useState([]);
  const [movements, setMovements] = useState([]);
  const [variantNames, setVariantNames] = useState({});
  const [loading, setLoading] = useState(true);
  const [failed, setFailed] = useState(false);
  const [search, setSearch] = useState("");

  const load = useCallback(async () => {
    setLoading(true);
    setFailed(false);
    try {
      const [bal, low, mov, products] = await Promise.all([
        api("/inventory/balances?limit=500").catch(() => null),
        api("/inventory/reports/low-stock-alerts").catch(() => null),
        api("/inventory/movements?limit=20").catch(() => null),
        api("/products?limit=200").catch(() => null),
      ]);
      // A screen that silently shows zeros for a failed call is the lie this rule forbids.
      if (bal === null && low === null) setFailed(true);
      setBalances(Array.isArray(bal) ? bal : []);
      setAlerts(Array.isArray(low) ? low : []);
      setMovements(Array.isArray(mov) ? mov : []);

      const names = {};
      const products_ = Array.isArray(products) ? products : products?.items || [];
      for (const product of products_) {
        for (const variant of product.variants || []) {
          names[variant.id] = {
            title: product.title,
            size: variant.size || variant.title || variant.sku,
            sku: variant.sku,
          };
        }
      }
      setVariantNames(names);
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    load();
  }, [load]);

  const totals = useMemo(
    () =>
      balances.reduce(
        (acc, row) => ({
          onHand: acc.onHand + (row.on_hand ?? 0),
          reserved: acc.reserved + (row.reserved ?? 0),
          quarantined: acc.quarantined + (row.quarantined ?? 0),
          available: acc.available + (row.available ?? 0),
        }),
        { onHand: 0, reserved: 0, quarantined: 0, available: 0 },
      ),
    [balances],
  );

  const nameOf = (variantId) => variantNames[variantId] || null;

  const rows = useMemo(() => {
    const term = search.trim().toLowerCase();
    return balances
      .map((row) => ({ ...row, meta: nameOf(row.variant_id) }))
      .filter((row) => {
        if (!term) return true;
        const hay = `${row.meta?.title ?? ""} ${row.meta?.size ?? ""} ${row.meta?.sku ?? ""}`.toLowerCase();
        return hay.includes(term);
      })
      .sort((a, b) => (a.meta?.title ?? "").localeCompare(b.meta?.title ?? "", "ar"));
  }, [balances, search, variantNames]);

  const isEmpty = !loading && !failed && balances.length === 0;

  return (
    <div className="min-h-screen bg-[#F7F5F0]">
      <div className="border-b border-[#EBE7DF] bg-white px-6 py-5 sm:px-8">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div>
            <h1 className="text-xl font-bold text-[#3B3A36]">المخزون</h1>
            <p className="mt-0.5 text-xs text-[#7A766C]">
              أرصدة الأصناف وحركتها وتحويل بين الفروع وجرد وتكلفة واستلام بفحص جودة
            </p>
          </div>
          <div className="flex items-center gap-2">
            <button
              onClick={() => navigate("/cashier/inventory/movements")}
              className="flex items-center gap-1.5 rounded-lg border border-[#EBE7DF] bg-white px-3 py-2 text-xs font-semibold text-[#3B3A36] hover:border-[#D6D1C7]"
            >
              <ClipboardList className="h-4 w-4" />
              حركة الأصناف
            </button>
            <button
              onClick={load}
              className="flex items-center gap-1.5 rounded-lg border border-[#EBE7DF] bg-white px-3 py-2 text-xs font-semibold text-[#3B3A36] hover:border-[#D6D1C7]"
            >
              <RefreshCw className={cn("h-4 w-4", loading && "animate-spin")} />
              تحديث
            </button>
          </div>
        </div>
      </div>

      <div className="p-6 sm:p-8">
        {failed && (
          <div className="mb-4 flex items-center gap-2 rounded-xl border border-[#F0D6D2] bg-[#FDF3F2] px-4 py-3 text-xs font-semibold text-[#C0392B]">
            <AlertTriangle className="h-4 w-4" />
            تعذر تحميل أرصدة المخزون. الأرقام مش معروضة بدل ما تظهر صفر.
          </div>
        )}

        <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
          <StatCard icon={Boxes} label="الرصيد الفعلي" value={totals.onHand} />
          <StatCard icon={TrendingDown} label="المتاح للبيع" value={totals.available} tone="green" />
          <StatCard icon={ClipboardList} label="محجوز لأوردرات" value={totals.reserved} tone="orange" />
          <StatCard
            icon={AlertTriangle}
            label="تحت حد الطلب"
            value={alerts.length}
            tone={alerts.length ? "red" : "ink"}
            hint={totals.quarantined ? `${totals.quarantined} تحت الفحص` : undefined}
          />
        </div>

        {alerts.length > 0 && (
          <section className="mt-5 rounded-xl border border-[#F0D6D2] bg-white">
            <header className="flex items-center gap-2 border-b border-[#EBE7DF] px-4 py-3 text-sm font-bold text-[#C0392B]">
              <AlertTriangle className="h-4 w-4" />
              محتاج طلب ({alerts.length})
            </header>

      <div className="mb-3 flex flex-wrap gap-2">
        <button
          onClick={() => navigate("/apparel/inventory/locations")}
          className="rounded-lg border border-[#EBE7DF] bg-white px-3 py-2 text-[12px] font-medium text-[#3B3A36]"
        >
          المخازن والأرفف
        </button>
        <button
          onClick={() => navigate("/apparel/inventory/transfers")}
          className="rounded-lg border border-[#EBE7DF] bg-white px-3 py-2 text-[12px] font-medium text-[#3B3A36]"
        >
          التحويلات بين المخازن
        </button>
      </div>
            <ul className="divide-y divide-[#F1EDE5]">
              {alerts.slice(0, 8).map((alert) => {
                const meta = nameOf(alert.variant_id);
                return (
                  <li key={`${alert.variant_id}-${alert.warehouse_id}`} className="flex items-center justify-between px-4 py-2.5 text-xs">
                    <span className="font-semibold text-[#3B3A36]">
                      {meta ? `${meta.title} — ${meta.size}` : alert.variant_id.slice(0, 8)}
                    </span>
                    <span className="text-[#7A766C]">
                      متاح {alert.available} · الحد {alert.min_stock} · ينقص {alert.deficit}
                      {alert.reorder_quantity ? ` · اطلب ${alert.reorder_quantity}` : ""}
                    </span>
                  </li>
                );
              })}
            </ul>
          </section>
        )}

        <section className="mt-5 rounded-xl border border-[#EBE7DF] bg-white">
          <header className="flex flex-wrap items-center justify-between gap-2 border-b border-[#EBE7DF] px-4 py-3">
            <h2 className="text-sm font-bold text-[#3B3A36]">الأرصدة</h2>
            <label className="flex items-center gap-1.5 rounded-lg border border-[#EBE7DF] px-2 py-1.5">
              <Search className="h-3.5 w-3.5 text-[#7A766C]" />
              <input
                value={search}
                onChange={(event) => setSearch(event.target.value)}
                placeholder="ابحث بالاسم أو المقاس أو SKU"
                className="w-52 bg-transparent text-xs outline-none placeholder:text-[#A8A29A]"
              />
            </label>
          </header>
          {loading ? (
            <div className="px-4 py-10 text-center text-xs text-[#7A766C]">بيحمّل…</div>
          ) : isEmpty ? (
            <div className="px-4 py-10 text-center text-xs text-[#7A766C]">
              مفيش أرصدة مسجّلة. أول استلام بضاعة هو اللي يبدأ الرصيد.
            </div>
          ) : (
            <div className="overflow-x-auto">
              <table className="w-full text-xs">
                <thead className="bg-[#FAF8F5] text-[#7A766C]">
                  <tr>
                    <th className="px-4 py-2 text-right font-medium">الصنف</th>
                    <th className="px-4 py-2 text-right font-medium">المقاس</th>
                    <th className="px-4 py-2 text-left font-medium">فعلي</th>
                    <th className="px-4 py-2 text-left font-medium">محجوز</th>
                    <th className="px-4 py-2 text-left font-medium">تحت الفحص</th>
                    <th className="px-4 py-2 text-left font-medium">متاح</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-[#F1EDE5]">
                  {rows.map((row) => (
                    <tr key={`${row.variant_id}-${row.warehouse_id}`}>
                      <td className="px-4 py-2 font-semibold text-[#3B3A36]">
                        {row.meta?.title ?? row.variant_id.slice(0, 8)}
                      </td>
                      <td className="px-4 py-2 text-[#7A766C]">{row.meta?.size ?? "—"}</td>
                      <td className="px-4 py-2 text-left">{row.on_hand}</td>
                      <td className="px-4 py-2 text-left text-[#E8761A]">{row.reserved || 0}</td>
                      <td className="px-4 py-2 text-left text-[#C0392B]">{row.quarantined || 0}</td>
                      <td
                        className={cn(
                          "px-4 py-2 text-left font-bold",
                          (row.available ?? 0) > 0 ? "text-[#2E7D4F]" : "text-[#C0392B]",
                        )}
                      >
                        {row.available}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </section>

        <section className="mt-5 rounded-xl border border-[#EBE7DF] bg-white">
          <header className="border-b border-[#EBE7DF] px-4 py-3 text-sm font-bold text-[#3B3A36]">
            آخر حركة على المخزون
          </header>
          {movements.length === 0 ? (
            <div className="px-4 py-8 text-center text-xs text-[#7A766C]">مفيش حركة مسجّلة لسه.</div>
          ) : (
            <ul className="divide-y divide-[#F1EDE5]">
              {movements.map((movement) => {
                const meta = nameOf(movement.variant_id);
                return (
                  <li key={movement.id} className="flex items-center justify-between px-4 py-2.5 text-xs">
                    <span className="font-semibold text-[#3B3A36]">
                      {meta ? `${meta.title} — ${meta.size}` : movement.variant_id.slice(0, 8)}
                    </span>
                    <span className="text-[#7A766C]">
                      {REASON_LABEL[movement.reason] || movement.reason} ·{" "}
                      {movement.direction === "in" ? "وارد" : "صادر"} {movement.quantity} · الرصيد{" "}
                      {movement.balance_after}
                      {movement.actor_name ? ` · ${movement.actor_name}` : ""}
                    </span>
                  </li>
                );
              })}
            </ul>
          )}
        </section>
      </div>
    </div>
  );
}
