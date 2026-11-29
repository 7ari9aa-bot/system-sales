/**
 * استلام البضاعة — what is still on its way from a supplier, and the receipts already recorded.
 *
 * Two endpoints, both real: `GET /purchasing/purchase-orders` for the open orders and
 * `GET /purchasing/purchase-orders/{id}/receipts` for what came in against each one. The goods
 * receipt has no list endpoint of its own (recorded as a backend gap), so a receipt is always
 * shown against the order it belongs to instead of invented on its own.
 */
import { useCallback, useEffect, useState } from "react";
import { PackageCheck, RefreshCw } from "lucide-react";
import { api } from "@/lib/api";

const STATUS_AR = {
  draft: "مسودة",
  pending_approval: "مستني موافقة",
  approved: "معتمد",
  ordered: "اتطلب",
  partially_received: "استلام جزئي",
  received: "اتستلم",
  cancelled: "ملغي",
};

export default function PurchasesReceivingPage() {
  const [orders, setOrders] = useState([]);
  const [receipts, setReceipts] = useState({});
  const [open, setOpen] = useState(null);
  const [loading, setLoading] = useState(true);
  const [failed, setFailed] = useState(false);

  const load = useCallback(async () => {
    setLoading(true);
    setFailed(false);
    try {
      const data = await api("/purchasing/purchase-orders?limit=100");
      setOrders(Array.isArray(data) ? data : (data?.items ?? []));
    } catch {
      setFailed(true);
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    load();
  }, [load]);

  const showReceipts = async (order) => {
    if (open === order.id) {
      setOpen(null);
      return;
    }
    setOpen(order.id);
    if (receipts[order.id]) return;
    const rows = await api(`/purchasing/purchase-orders/${order.id}/receipts`).catch(() => null);
    setReceipts((prev) => ({ ...prev, [order.id]: Array.isArray(rows) ? rows : null }));
  };

  return (
    <div className="mx-auto max-w-5xl p-4" dir="rtl">
      <header className="mb-4 flex items-center justify-between">
        <div>
          <h1 className="text-lg font-bold text-[#3B3A36]">استلام البضاعة</h1>
          <p className="mt-1 text-[12px] text-[#7A766C]">
            أوامر الشراء المفتوحة، وكل استلام مسجّل على الأمر. اضغط على الأمر تشوف استلاماته.
          </p>
        </div>
        <button
          onClick={load}
          className="flex items-center gap-1.5 rounded-lg border border-[#EBE7DF] bg-white px-3 py-2 text-[12px] font-medium text-[#3B3A36]"
        >
          <RefreshCw className="h-4 w-4" /> تحديث
        </button>
      </header>

      {loading && <p className="text-[12px] text-[#7A766C]">جاري التحميل…</p>}
      {failed && !loading && (
        <p className="rounded-xl border border-[#F3D6D1] bg-[#FDF3F1] p-3 text-[12px] text-[#C0392B]">
          مقدرناش نقرا أوامر الشراء من السيرفر.
        </p>
      )}
      {!loading && !failed && orders.length === 0 && (
        <p className="rounded-xl border border-[#EBE7DF] bg-white p-4 text-[12px] text-[#7A766C]">
          مفيش أوامر شراء. اعمل أمر شراء من صفحة المشتريات الأول.
        </p>
      )}

      <div className="space-y-2">
        {orders.map((o) => (
          <div key={o.id} className="rounded-xl border border-[#EBE7DF] bg-white">
            <button
              onClick={() => showReceipts(o)}
              className="flex w-full items-center justify-between px-4 py-3 text-right"
            >
              <span className="inline-flex items-center gap-2 text-sm font-bold text-[#3B3A36]">
                <PackageCheck className="h-4 w-4 text-[#E8761A]" />
                {o.number || o.code || o.id}
              </span>
              <span className="text-[11px] text-[#7A766C]">
                {STATUS_AR[o.status] || o.status || "—"}
                {o.supplier_name ? ` · ${o.supplier_name}` : ""}
              </span>
            </button>
            {open === o.id && (
              <div className="border-t border-[#F1EDE6] px-4 py-3">
                {receipts[o.id] === undefined && (
                  <p className="text-[11px] text-[#7A766C]">جاري تحميل الاستلامات…</p>
                )}
                {receipts[o.id] === null && (
                  <p className="text-[11px] text-[#7A766C]">مقدرناش نقرا استلامات الأمر ده.</p>
                )}
                {Array.isArray(receipts[o.id]) && receipts[o.id].length === 0 && (
                  <p className="text-[11px] text-[#7A766C]">مفيش استلام مسجّل على الأمر ده لسه.</p>
                )}
                {Array.isArray(receipts[o.id]) &&
                  receipts[o.id].map((r) => (
                    <div
                      key={r.id}
                      className="mb-1.5 rounded-lg border border-[#EBE7DF] bg-[#FBFAF7] px-2.5 py-1.5 text-[11px] text-[#3B3A36]"
                    >
                      {r.number || r.id} · {STATUS_AR[r.status] || r.status || "—"}
                    </div>
                  ))}
              </div>
            )}
          </div>
        ))}
      </div>
    </div>
  );
}
