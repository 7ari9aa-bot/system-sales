/**
 * دفعات الموردين — the money already paid to suppliers, from `GET /purchasing/supplier-payments`.
 *
 * A supplier payment settles what the shop owes; the ledger entry is posted by the backend when
 * the payment is recorded, so this page is a register, not a second place to book money.
 */
import { useCallback, useEffect, useState } from "react";
import { RefreshCw, Wallet } from "lucide-react";
import { api } from "@/lib/api";

const METHOD_AR = {
  cash: "نقدي",
  bank: "بنكي",
  transfer: "تحويل",
  card: "بطاقة",
  cheque: "شيك",
};

export default function SupplierPaymentsPage() {
  const [rows, setRows] = useState([]);
  const [loading, setLoading] = useState(true);
  const [failed, setFailed] = useState(false);

  const load = useCallback(async () => {
    setLoading(true);
    setFailed(false);
    try {
      const data = await api("/purchasing/supplier-payments?limit=100");
      setRows(Array.isArray(data) ? data : (data?.items ?? []));
    } catch {
      setFailed(true);
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    load();
  }, [load]);

  return (
    <div className="mx-auto max-w-5xl p-4" dir="rtl">
      <header className="mb-4 flex items-center justify-between">
        <div>
          <h1 className="text-lg font-bold text-[#3B3A36]">دفعات الموردين</h1>
          <p className="mt-1 text-[12px] text-[#7A766C]">
            كل مبلغ اتدفع لمورد، بطريقته وتاريخه. كل دفعة بتسدد ذمم المورد في الدفتر.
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
          مقدرناش نقرا دفعات الموردين.
        </p>
      )}
      {!loading && !failed && rows.length === 0 && (
        <p className="rounded-xl border border-[#EBE7DF] bg-white p-4 text-[12px] text-[#7A766C]">
          مفيش دفعات مسجّلة للموردين لسه.
        </p>
      )}

      {rows.length > 0 && (
        <div className="overflow-hidden rounded-xl border border-[#EBE7DF] bg-white">
          <table className="w-full text-[12px]">
            <thead className="bg-[#FBFAF7] text-[11px] text-[#7A766C]">
              <tr>
                <th className="px-3 py-2 text-right">المورد</th>
                <th className="px-3 py-2 text-right">المبلغ</th>
                <th className="px-3 py-2 text-right">الطريقة</th>
                <th className="px-3 py-2 text-right">التاريخ</th>
              </tr>
            </thead>
            <tbody>
              {rows.map((p) => (
                <tr key={p.id} className="border-t border-[#F1EDE6]">
                  <td className="px-3 py-2 font-medium text-[#3B3A36]">
                    <span className="inline-flex items-center gap-1.5">
                      <Wallet className="h-3.5 w-3.5 text-[#E8761A]" />
                      {p.supplier_name || p.supplier_id || "—"}
                    </span>
                  </td>
                  <td className="px-3 py-2 text-[#3B3A36]">
                    {p.amount} {p.currency || ""}
                  </td>
                  <td className="px-3 py-2 text-[#3B3A36]">{METHOD_AR[p.method] || p.method || "—"}</td>
                  <td className="px-3 py-2 text-[#7A766C]">
                    {p.paid_at ? String(p.paid_at).slice(0, 10) : p.payment_date || "—"}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </div>
  );
}
