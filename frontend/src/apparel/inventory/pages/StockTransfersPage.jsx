import React, { useState, useEffect } from "react";
import { Link } from "react-router-dom";
import { ArrowRight, ArrowLeftRight, Truck, Plus, Boxes } from "lucide-react";
import { apparelInventoryApi } from "../api/inventoryClient";

export default function StockTransfersPage() {
  const [transfers, setTransfers] = useState([]);
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    async function load() {
      try {
        const res = await apparelInventoryApi.getTransfers();
        setTransfers(res.items || []);
      } catch (err) {
        console.error("Failed to load transfers", err);
      } finally {
        setLoading(false);
      }
    }
    load();
  }, []);

  return (
    <div className="max-w-5xl mx-auto space-y-6 pb-12" dir="rtl">
      {/* الترويسة */}
      <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-4 border-b border-border pb-4">
        <div className="flex items-center gap-3">
          <Link
            to="/apparel/inventory"
            className="p-2 rounded-xl border border-border bg-card text-muted-foreground hover:bg-muted"
          >
            <ArrowRight className="h-4 w-4" />
          </Link>
          <div>
            <h1 className="text-xl font-black text-foreground tracking-tight">التحويلات المخزنية (Stock Transfers)</h1>
            <p className="text-xs text-muted-foreground mt-0.5">
              نقل كميات الملابس بين المخزن الرئيسي وفروع ومعارض المحل.
            </p>
          </div>
        </div>
      </div>

      {loading ? (
        <div className="flex h-64 items-center justify-center">
          <div className="text-xs text-muted-foreground animate-pulse">جاري تحميل التحويلات...</div>
        </div>
      ) : transfers.length === 0 ? (
        <div className="rounded-2xl border border-dashed border-border p-12 text-center bg-card">
          <ArrowLeftRight className="h-10 w-10 text-muted-foreground mx-auto mb-3 opacity-40" />
          <h3 className="text-sm font-bold text-foreground">لا توجد تحويلات مخزنية مسجلة حالياً</h3>
          <p className="text-xs text-muted-foreground mt-1 max-w-sm mx-auto">
            تُسجل التحويلات عند نقل بضائع ومقاسات بين المخزن الرئيسي وفروع المحل.
          </p>
        </div>
      ) : (
        <div className="rounded-2xl border border-border bg-card overflow-hidden">
          <table className="w-full text-right text-xs">
            <thead className="bg-muted/40 text-muted-foreground font-semibold border-b border-border">
              <tr>
                <th className="py-2.5 px-4">رقم التحويل</th>
                <th className="py-2.5 px-4">من مخزن</th>
                <th className="py-2.5 px-4">إلى مخزن</th>
                <th className="py-2.5 px-4">عدد الأصناف</th>
                <th className="py-2.5 px-4">الحالة</th>
                <th className="py-2.5 px-4">التاريخ</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-border">
              {transfers.map((t) => (
                <tr key={t.id} className="hover:bg-muted/20 transition-colors">
                  <td className="py-3 px-4 font-bold text-foreground font-mono">{t.transfer_number}</td>
                  <td className="py-3 px-4 text-foreground">{t.from_warehouse}</td>
                  <td className="py-3 px-4 text-foreground">{t.to_warehouse}</td>
                  <td className="py-3 px-4 font-bold text-foreground">{t.item_count} صنف</td>
                  <td className="py-3 px-4">
                    <span className="px-2 py-0.5 rounded-full text-[11px] font-bold bg-primary/10 text-primary">
                      {t.status}
                    </span>
                  </td>
                  <td className="py-3 px-4 text-muted-foreground">{t.created_at?.slice(0, 10)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </div>
  );
}
