import React, { useState, useEffect } from "react";
import { Link } from "react-router-dom";
import {
  ShoppingBag,
  Search,
  Filter,
  CheckCircle,
  Truck,
  RotateCcw,
  Settings,
  ChevronLeft,
} from "lucide-react";
import { apparelOrdersApi } from "../api/ordersClient";

const STATUS_MAP = {
  completed: { label: "مكتمل", color: "bg-emerald-500/10 text-emerald-600" },
  fulfilled: { label: "تم الشحن والتسليم", color: "bg-emerald-500/10 text-emerald-600" },
  shipped: { label: "جاري الشحن", color: "bg-blue-500/10 text-blue-600" },
  processing: { label: "قيد التجهيز", color: "bg-amber-500/10 text-amber-600" },
  confirmed: { label: "مؤكد", color: "bg-purple-500/10 text-purple-600" },
  pending: { label: "معلق / جديد", color: "bg-muted text-muted-foreground" },
  cancelled: { label: "ملغي", color: "bg-rose-500/10 text-rose-600" },
  refunded: { label: "مسترجع", color: "bg-rose-500/10 text-rose-600" },
};

export default function OrdersListPage() {
  const [orders, setOrders] = useState([]);
  const [loading, setLoading] = useState(true);
  const [search, setSearch] = useState("");
  const [statusFilter, setStatusFilter] = useState("");

  const loadOrders = async () => {
    setLoading(true);
    try {
      const data = await apparelOrdersApi.listOrders({
        q: search,
        status: statusFilter || undefined,
      });
      setOrders(data.items || []);
    } catch (err) {
      console.error("Failed to load orders", err);
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    loadOrders();
  }, [statusFilter]);

  const handleSearchSubmit = (e) => {
    e.preventDefault();
    loadOrders();
  };

  return (
    <div className="space-y-6 pb-12" dir="rtl">
      {/* الترويسة */}
      <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-4 border-b border-border pb-5">
        <div>
          <div className="flex items-center gap-2.5">
            <h1 className="text-xl font-black text-foreground tracking-tight">طلبات ومبيعات الملابس (Apparel Orders)</h1>
            <span className="rounded-full bg-primary/10 px-2.5 py-0.5 text-[11px] font-bold text-primary">
              {orders.length} طلب
            </span>
          </div>
          <p className="text-xs text-muted-foreground mt-1">
            سجل فواتير البيع وأوردرات الأونلاين ومتابعة حالات الشحن والتجهيز.
          </p>
        </div>

        <div className="flex items-center gap-2.5">
          <Link
            to="/apparel/orders/settings"
            className="flex items-center gap-1.5 px-3 py-2 rounded-xl border border-border bg-card text-xs font-semibold text-foreground hover:bg-muted transition-colors"
          >
            <Settings className="h-4 w-4 text-muted-foreground" />
            إعدادات الطلبات والشحن
          </Link>
        </div>
      </div>

      {/* شريط البحث والفلاتر */}
      <div className="grid grid-cols-1 sm:grid-cols-12 gap-3">
        <form onSubmit={handleSearchSubmit} className="sm:col-span-8 relative">
          <Search className="absolute right-3.5 top-1/2 -translate-y-1/2 h-4 w-4 text-muted-foreground" />
          <input
            type="text"
            placeholder="بحث برقم الطلب، اسم العميل، أو رقم الهاتف..."
            value={search}
            onChange={(e) => setSearch(e.target.value)}
            className="w-full rounded-xl border border-border bg-card pr-10 pl-20 py-2.5 text-xs font-medium placeholder:text-muted-foreground focus:outline-none focus:ring-2 focus:ring-primary/20"
          />
          <button
            type="submit"
            className="absolute left-2 top-1/2 -translate-y-1/2 px-3 py-1 bg-muted hover:bg-muted/80 rounded-lg text-xs font-semibold"
          >
            بحث
          </button>
        </form>

        <div className="sm:col-span-4">
          <select
            value={statusFilter}
            onChange={(e) => setStatusFilter(e.target.value)}
            className="w-full rounded-xl border border-border bg-card px-3 py-2.5 text-xs font-medium focus:outline-none"
          >
            <option value="">جميع الحالات</option>
            <option value="completed">مكتمل</option>
            <option value="shipped">جاري الشحن</option>
            <option value="processing">قيد التجهيز</option>
            <option value="pending">معلق</option>
            <option value="cancelled">ملغي</option>
          </select>
        </div>
      </div>

      {/* قائمة الطلبات */}
      {loading ? (
        <div className="flex h-64 items-center justify-center">
          <div className="text-xs text-muted-foreground animate-pulse">جاري تحميل الطلبات...</div>
        </div>
      ) : orders.length === 0 ? (
        <div className="rounded-2xl border border-dashed border-border p-12 text-center bg-card">
          <ShoppingBag className="h-10 w-10 text-muted-foreground mx-auto mb-3 opacity-40" />
          <h3 className="text-sm font-bold text-foreground">لا توجد طلبات مسجلة تطابق البحث</h3>
          <p className="text-xs text-muted-foreground mt-1 max-w-sm mx-auto">
            تظهر هنا جميع المبيعات المنفذة عبر الكاشير، الواتساب، أو المتجر الإلكتروني.
          </p>
        </div>
      ) : (
        <div className="rounded-2xl border border-border bg-card overflow-hidden shadow-sm">
          <table className="w-full text-right text-xs">
            <thead className="bg-muted/40 text-muted-foreground font-semibold border-b border-border">
              <tr>
                <th className="py-3 px-4">رقم الطلب</th>
                <th className="py-3 px-4">العميل</th>
                <th className="py-3 px-4">القناة</th>
                <th className="py-3 px-4">عدد القطع</th>
                <th className="py-3 px-4">الإجمالي</th>
                <th className="py-3 px-4">الحالة</th>
                <th className="py-3 px-4">التاريخ</th>
                <th className="py-3 px-4 text-center">التفاصيل</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-border">
              {orders.map((order) => {
                const badge = STATUS_MAP[order.status] || {
                  label: order.status,
                  color: "bg-muted text-foreground",
                };
                return (
                  <tr key={order.id} className="hover:bg-muted/20 transition-colors">
                    <td className="py-3 px-4 font-mono font-bold text-primary">{order.number}</td>
                    <td className="py-3 px-4">
                      <div className="font-bold text-foreground">{order.customer_name}</div>
                      {order.customer_phone && (
                        <div className="text-[11px] text-muted-foreground font-mono">{order.customer_phone}</div>
                      )}
                    </td>
                    <td className="py-3 px-4 text-muted-foreground font-medium">{order.channel}</td>
                    <td className="py-3 px-4 font-bold text-foreground">{order.items_count} قطعة</td>
                    <td className="py-3 px-4 font-black text-foreground">{order.grand_total.toFixed(2)} ج.م</td>
                    <td className="py-3 px-4">
                      <span className={`inline-block px-2.5 py-0.5 rounded-full font-bold text-[11px] ${badge.color}`}>
                        {badge.label}
                      </span>
                    </td>
                    <td className="py-3 px-4 text-muted-foreground text-[11px]">
                      {order.placed_at ? order.placed_at.slice(0, 16).replace("T", " ") : "—"}
                    </td>
                    <td className="py-3 px-4 text-center">
                      <Link
                        to={`/apparel/orders/${order.id}`}
                        className="inline-flex items-center gap-1 px-2.5 py-1 rounded-lg border border-border text-[11px] font-semibold text-primary hover:bg-primary/10 transition-colors"
                      >
                        عرض
                        <ChevronLeft className="h-3.5 w-3.5" />
                      </Link>
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      )}
    </div>
  );
}
