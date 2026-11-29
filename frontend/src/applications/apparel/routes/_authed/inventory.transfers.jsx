/**
 * التحويلات بين المخازن — the transfer documents the inventory module already keeps.
 *
 * Read from `GET /inventory/transfers`. A transfer is a document with its own status; the page
 * shows what the server says about each one and never computes a status of its own.
 */
import { useCallback, useEffect, useState } from "react";
import { ArrowLeftRight, RefreshCw } from "lucide-react";
import { api } from "@/lib/api";

const STATUS_AR = {
  draft: "مسودة",
  pending: "مستنية",
  in_transit: "في الطريق",
  received: "اتستلمت",
  cancelled: "ملغية",
};

export default function InventoryTransfersPage() {
  const [rows, setRows] = useState([]);
  const [loading, setLoading] = useState(true);
  const [failed, setFailed] = useState(false);

  const load = useCallback(async () => {
    setLoading(true);
    setFailed(false);
    try {
      const data = await api("/inventory/transfers?limit=100");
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
          <h1 className="text-lg font-bold text-[#3B3A36]">التحويلات بين المخازن</h1>
          <p className="mt-1 text-[12px] text-[#7A766C]">
            كل تحويل بضاعة بين مخازنك وحالته زي ما السيرفر مسجلها.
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
          مقدرناش نقرا التحويلات من السيرفر.
        </p>
      )}
      {!loading && !failed && rows.length === 0 && (
        <p className="rounded-xl border border-[#EBE7DF] bg-white p-4 text-[12px] text-[#7A766C]">
          مفيش تحويلات مسجّلة. التحويل بيتعمل لما تبعت بضاعة من مخزن لمخزن تاني.
        </p>
      )}

      {rows.length > 0 && (
        <div className="overflow-hidden rounded-xl border border-[#EBE7DF] bg-white">
          <table className="w-full text-[12px]">
            <thead className="bg-[#FBFAF7] text-[11px] text-[#7A766C]">
              <tr>
                <th className="px-3 py-2 text-right">رقم التحويل</th>
                <th className="px-3 py-2 text-right">من</th>
                <th className="px-3 py-2 text-right">إلى</th>
                <th className="px-3 py-2 text-right">الحالة</th>
              </tr>
            </thead>
            <tbody>
              {rows.map((t) => (
                <tr key={t.id} className="border-t border-[#F1EDE6]">
                  <td className="px-3 py-2 font-medium text-[#3B3A36]">
                    <span className="inline-flex items-center gap-1.5">
                      <ArrowLeftRight className="h-3.5 w-3.5 text-[#E8761A]" />
                      {t.number || t.code || t.id}
                    </span>
                  </td>
                  <td className="px-3 py-2 text-[#3B3A36]">{t.from_warehouse_name || t.source_warehouse_id || "—"}</td>
                  <td className="px-3 py-2 text-[#3B3A36]">{t.to_warehouse_name || t.target_warehouse_id || "—"}</td>
                  <td className="px-3 py-2 text-[#3B3A36]">{STATUS_AR[t.status] || t.status || "—"}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </div>
  );
}
