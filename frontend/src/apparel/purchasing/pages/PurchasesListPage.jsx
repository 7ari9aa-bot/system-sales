import React, { useState, useEffect } from "react";
import { Link } from "react-router-dom";
import {
  FileText,
  Plus,
  Truck,
  CheckCircle,
  Factory,
  Settings,
  ChevronLeft,
} from "lucide-react";
import { apparelPurchasingApi } from "../api/purchasingClient";

export default function PurchasesListPage() {
  const [orders, setOrders] = useState([]);
  const [loading, setLoading] = useState(true);
  const [receivingId, setReceivingId] = useState(null);

  const loadOrders = async () => {
    setLoading(true);
    try {
      const data = await apparelPurchasingApi.listOrders();
      setOrders(data.items || []);
    } catch (err) {
      console.error("Failed to load purchase orders", err);
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    loadOrders();
  }, []);

  const handleReceive = async (poId) => {
    if (!window.confirm("هل أنت متأكد من استلام هذه الشحنة وإضافتها لأرصدة المخزون؟")) return;
    setReceivingId(poId);
    try {
      await apparelPurchasingApi.receiveOrder(poId);
      loadOrders();
    } catch (err) {
      alert("فشل استلام الشحنة: " + (err.response?.data?.detail || err.message));
    } finally {
      setReceivingId(null);
    }
  };

  return (
    <div className="space-y-6 pb-12" dir="rtl">
      {/* الترويسة */}
      <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-4 border-b border-border pb-5">
        <div>
          <div className="flex items-center gap-2.5">
            <h1 className="text-xl font-black text-foreground tracking-tight">أوامر توريد ومشتريات الملابس (Purchases)</h1>
            <span className="rounded-full bg-primary/10 px-2.5 py-0.5 text-[11px] font-bold text-primary">
              {orders.length} أمر توريد
            </span>
          </div>
          <p className="text-xs text-muted-foreground mt-1">
            إدارة فواتير التوريد من المصانع وورش الملابس، واستلام الشحنات لزيادة أرصدة المخزون.
          </p>
        </div>

        <div className="flex items-center gap-2.5">
          <Link
            to="/apparel/purchasing/suppliers"
            className="flex items-center gap-1.5 px-3 py-2 rounded-xl border border-border bg-card text-xs font-semibold text-foreground hover:bg-muted transition-colors"
          >
            <Factory className="h-4 w-4 text-primary" />
            المصانع والموردين
          </Link>
          <Link
            to="/apparel/purchasing/settings"
            className="flex items-center gap-1.5 px-3 py-2 rounded-xl border border-border bg-card text-xs font-semibold text-foreground hover:bg-muted transition-colors"
          >
            <Settings className="h-4 w-4 text-muted-foreground" />
            إعدادات التوريد
          </Link>
          <Link
            to="/apparel/purchasing/new"
            className="flex items-center gap-2 px-4 py-2 rounded-xl bg-primary text-primary-foreground text-xs font-bold hover:bg-primary/90 shadow transition-all"
          >
            <Plus className="h-4 w-4" />
            أمر توريد جديد
          </Link>
        </div>
      </div>

      {/* قائمة أوامر الشراء */}
      {loading ? (
        <div className="flex h-64 items-center justify-center">
          <div className="text-xs text-muted-foreground animate-pulse">جاري تحميل أوامر التوريد...</div>
        </div>
      ) : orders.length === 0 ? (
        <div className="rounded-2xl border border-dashed border-border p-12 text-center bg-card">
          <Truck className="h-10 w-10 text-muted-foreground mx-auto mb-3 opacity-40" />
          <h3 className="text-sm font-bold text-foreground">لا توجد أوامر توريد مسجلة</h3>
          <p className="text-xs text-muted-foreground mt-1 max-w-sm mx-auto">
            قم بإنشاء أمر توريد بضاعة جديدة من المصانع لاستلام المقاسات وتغذية المخزون.
          </p>
          <Link
            to="/apparel/purchasing/new"
            className="inline-flex items-center gap-1.5 mt-4 px-4 py-2 rounded-xl bg-primary text-primary-foreground text-xs font-bold"
          >
            <Plus className="h-3.5 w-3.5" />
            إنشاء أول أمر توريد
          </Link>
        </div>
      ) : (
        <div className="rounded-2xl border border-border bg-card overflow-hidden shadow-sm">
          <table className="w-full text-right text-xs">
            <thead className="bg-muted/40 text-muted-foreground font-semibold border-b border-border">
              <tr>
                <th className="py-3 px-4">رقم الأمر</th>
                <th className="py-3 px-4">المصنع / المورد</th>
                <th className="py-3 px-4">مخزن الاستلام</th>
                <th className="py-3 px-4">التاريخ</th>
                <th className="py-3 px-4">عدد البنود</th>
                <th className="py-3 px-4">الإجمالي</th>
                <th className="py-3 px-4">الحالة</th>
                <th className="py-3 px-4 text-center">إجراءات</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-border">
              {orders.map((po) => (
                <tr key={po.id} className="hover:bg-muted/20 transition-colors">
                  <td className="py-3 px-4 font-mono font-bold text-primary">{po.number}</td>
                  <td className="py-3 px-4 font-bold text-foreground">{po.supplier_name}</td>
                  <td className="py-3 px-4 text-muted-foreground">{po.warehouse_name}</td>
                  <td className="py-3 px-4 text-muted-foreground">{po.order_date}</td>
                  <td className="py-3 px-4 font-medium text-foreground">{po.lines_count} صنف</td>
                  <td className="py-3 px-4 font-black text-foreground">{po.total.toFixed(2)} ج.م</td>
                  <td className="py-3 px-4">
                    <span
                      className={`inline-block px-2.5 py-0.5 rounded-full font-bold text-[11px] ${
                        po.status === "received"
                          ? "bg-emerald-500/10 text-emerald-600"
                          : "bg-amber-500/10 text-amber-600"
                      }`}
                    >
                      {po.status === "received" ? "تم الاستلام والمطابقة" : "معتمد / قيد التوريد"}
                    </span>
                  </td>
                  <td className="py-3 px-4 text-center">
                    {po.status !== "received" ? (
                      <button
                        type="button"
                        onClick={() => handleReceive(po.id)}
                        disabled={receivingId === po.id}
                        className="px-3 py-1 rounded-lg bg-emerald-600 text-white text-[11px] font-bold hover:bg-emerald-700 shadow disabled:opacity-50"
                      >
                        {receivingId === po.id ? "جاري الاستلام..." : "استلام البضاعة"}
                      </button>
                    ) : (
                      <span className="text-muted-foreground text-[11px] flex items-center justify-center gap-1">
                        <CheckCircle className="h-3.5 w-3.5 text-emerald-600" />
                        تمت الإضافة للمخزون
                      </span>
                    )}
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
