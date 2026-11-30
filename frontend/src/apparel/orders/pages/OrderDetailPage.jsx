import React, { useState, useEffect } from "react";
import { useParams, Link } from "react-router-dom";
import {
  ArrowRight,
  ShoppingBag,
  User,
  Truck,
  RotateCcw,
  CheckCircle,
  Clock,
  Printer,
} from "lucide-react";
import { apparelOrdersApi } from "../api/ordersClient";

export default function OrderDetailPage() {
  const { orderId } = useParams();
  const [order, setOrder] = useState(null);
  const [loading, setLoading] = useState(true);
  const [updating, setUpdating] = useState(false);

  const loadOrder = async () => {
    setLoading(true);
    try {
      const data = await apparelOrdersApi.getOrderDetail(orderId);
      setOrder(data);
    } catch (err) {
      console.error("Failed to load order", err);
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    loadOrder();
  }, [orderId]);

  const handleStatusChange = async (newStatus) => {
    setUpdating(true);
    try {
      await apparelOrdersApi.updateOrderStatus(orderId, { status: newStatus });
      loadOrder();
    } catch (err) {
      alert("فشل تحديث الحالة: " + err.message);
    } finally {
      setUpdating(false);
    }
  };

  if (loading) {
    return (
      <div className="flex h-64 items-center justify-center" dir="rtl">
        <div className="text-xs text-muted-foreground animate-pulse">جاري تحميل تفاصيل الفاتورة...</div>
      </div>
    );
  }

  if (!order) {
    return (
      <div className="text-center py-12" dir="rtl">
        <h3 className="text-sm font-bold text-foreground">الطلب غير موجود</h3>
        <Link to="/apparel/orders" className="text-xs text-primary underline mt-2 block">
          العودة لقائمة الطلبات
        </Link>
      </div>
    );
  }

  return (
    <div className="max-w-4xl mx-auto space-y-6 pb-12" dir="rtl">
      {/* الترويسة وأزرار الإجراءات */}
      <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-4 border-b border-border pb-4">
        <div className="flex items-center gap-3">
          <Link
            to="/apparel/orders"
            className="p-2 rounded-xl border border-border bg-card text-muted-foreground hover:bg-muted"
          >
            <ArrowRight className="h-4 w-4" />
          </Link>
          <div>
            <div className="flex items-center gap-2">
              <h1 className="text-xl font-black text-foreground tracking-tight font-mono">{order.number}</h1>
              <span className="px-2.5 py-0.5 rounded-full text-[11px] font-bold bg-primary/10 text-primary">
                {order.status}
              </span>
            </div>
            <div className="text-xs text-muted-foreground mt-0.5">
              القناة: {order.channel} • التاريخ: {order.placed_at ? order.placed_at.slice(0, 16).replace("T", " ") : "—"}
            </div>
          </div>
        </div>

        <div className="flex items-center gap-2">
          {order.status !== "shipped" && order.status !== "completed" && (
            <button
              type="button"
              onClick={() => handleStatusChange("shipped")}
              disabled={updating}
              className="flex items-center gap-1.5 px-3.5 py-2 rounded-xl bg-primary text-primary-foreground text-xs font-bold hover:bg-primary/90 shadow transition-all disabled:opacity-50"
            >
              <Truck className="h-4 w-4" />
              تحديث كـ مشحون
            </button>
          )}
          {order.status !== "completed" && (
            <button
              type="button"
              onClick={() => handleStatusChange("completed")}
              disabled={updating}
              className="flex items-center gap-1.5 px-3.5 py-2 rounded-xl bg-emerald-600 text-white text-xs font-bold hover:bg-emerald-700 shadow transition-all disabled:opacity-50"
            >
              <CheckCircle className="h-4 w-4" />
              تم التسليم / مكتمل
            </button>
          )}
        </div>
      </div>

      {/* بطاقة العميل */}
      <div className="rounded-2xl border border-border bg-card p-4 flex items-center justify-between">
        <div className="flex items-center gap-3">
          <div className="h-10 w-10 rounded-xl bg-primary/10 flex items-center justify-center text-primary font-bold">
            <User className="h-5 w-5" />
          </div>
          <div>
            <div className="text-xs font-bold text-foreground">{order.customer_name}</div>
            <div className="text-[11px] text-muted-foreground font-mono">{order.customer_phone || "لا يوجد هاتف"}</div>
          </div>
        </div>
        <div className="text-xs text-muted-foreground">
          العملة: <span className="font-bold text-foreground">{order.currency}</span>
        </div>
      </div>

      {/* جدول بنود قطع الملابس */}
      <div className="rounded-2xl border border-border bg-card overflow-hidden">
        <div className="p-4 border-b border-border">
          <h2 className="text-xs font-bold text-foreground">قطع الملابس المطلوبة ({order.items?.length || 0})</h2>
        </div>
        <table className="w-full text-right text-xs">
          <thead className="bg-muted/40 text-muted-foreground font-semibold border-b border-border">
            <tr>
              <th className="py-2.5 px-4">الموديل / القطعة</th>
              <th className="py-2.5 px-4">المقاس</th>
              <th className="py-2.5 px-4">اللون</th>
              <th className="py-2.5 px-4">الكمية</th>
              <th className="py-2.5 px-4">سعر القطعة</th>
              <th className="py-2.5 px-4">الإجمالي</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-border">
            {order.items?.map((item) => (
              <tr key={item.id} className="hover:bg-muted/20">
                <td className="py-3 px-4 font-bold text-foreground">{item.title}</td>
                <td className="py-3 px-4 font-black text-foreground">{item.size || "—"}</td>
                <td className="py-3 px-4 font-medium text-foreground">{item.color || "—"}</td>
                <td className="py-3 px-4 font-bold text-foreground">{item.quantity}</td>
                <td className="py-3 px-4 text-muted-foreground">{item.unit_price.toFixed(2)} ج.م</td>
                <td className="py-3 px-4 font-black text-foreground">{item.total.toFixed(2)} ج.م</td>
              </tr>
            ))}
          </tbody>
        </table>

        {/* ملخص الحسابات */}
        <div className="bg-muted/20 p-4 border-t border-border flex justify-end">
          <div className="w-64 space-y-1.5 text-xs">
            <div className="flex justify-between text-muted-foreground">
              <span>المجموع الفرعي:</span>
              <span className="font-bold text-foreground">{order.subtotal.toFixed(2)} ج.م</span>
            </div>
            {order.discount_total > 0 && (
              <div className="flex justify-between text-emerald-600">
                <span>الخصم:</span>
                <span className="font-bold">-{order.discount_total.toFixed(2)} ج.م</span>
              </div>
            )}
            {order.shipping_total > 0 && (
              <div className="flex justify-between text-muted-foreground">
                <span>مصاريف الشحن:</span>
                <span className="font-bold text-foreground">+{order.shipping_total.toFixed(2)} ج.م</span>
              </div>
            )}
            <div className="flex justify-between text-sm font-black text-foreground pt-2 border-t border-border/80">
              <span>الإجمالي الكلي:</span>
              <span className="text-primary">{order.grand_total.toFixed(2)} ج.م</span>
            </div>
          </div>
        </div>
      </div>
    </div>
  );
}
