import React, { useState, useEffect } from "react";
import { Link } from "react-router-dom";
import {
  Boxes,
  Search,
  Filter,
  AlertTriangle,
  ArrowUpDown,
  Settings,
  Plus,
  RefreshCw,
  X,
  Check,
  CheckSquare,
} from "lucide-react";
import { apparelInventoryApi } from "../api/inventoryClient";

export default function InventoryBalancesPage() {
  const [balances, setBalances] = useState([]);
  const [warehouses, setWarehouses] = useState([]);
  const [loading, setLoading] = useState(true);

  const [search, setSearch] = useState("");
  const [selectedWh, setSelectedWh] = useState("");
  const [lowStockOnly, setLowStockOnly] = useState(false);
  const [selectedSize, setSelectedSize] = useState("");

  const [adjustModalItem, setAdjustModalItem] = useState(null);
  const [adjustQty, setAdjustQty] = useState("");
  const [adjustType, setAdjustType] = useState("set"); // set | add | subtract
  const [adjustReason, setAdjustReason] = useState("تسوية جردية");
  const [adjusting, setAdjusting] = useState(false);

  const loadData = async () => {
    setLoading(true);
    try {
      const [whRes, balRes] = await Promise.all([
        apparelInventoryApi.getWarehouses(),
        apparelInventoryApi.getBalances({
          q: search,
          warehouse_id: selectedWh || undefined,
          low_stock_only: lowStockOnly || undefined,
          size: selectedSize || undefined,
        }),
      ]);
      setWarehouses(whRes.items || []);
      setBalances(balRes.items || []);
    } catch (err) {
      console.error("Failed to load inventory balances", err);
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    loadData();
  }, [selectedWh, lowStockOnly, selectedSize]);

  const handleSearchSubmit = (e) => {
    e.preventDefault();
    loadData();
  };

  const handleSaveAdjustment = async (e) => {
    e.preventDefault();
    if (!adjustModalItem) return;
    setAdjusting(true);
    try {
      await apparelInventoryApi.adjustStock({
        variant_id: adjustModalItem.variant_id,
        warehouse_id: adjustModalItem.warehouse_id,
        adjustment_type: adjustType,
        quantity: parseInt(adjustQty) || 0,
        reason: adjustReason,
      });
      setAdjustModalItem(null);
      loadData();
    } catch (err) {
      alert("فشل تسوية الرصيد: " + (err.response?.data?.detail || err.message));
    } finally {
      setAdjusting(false);
    }
  };

  const totalPieces = balances.reduce((sum, b) => sum + b.on_hand, 0);
  const lowStockCount = balances.filter((b) => b.is_low_stock).length;

  return (
    <div className="space-y-6 pb-12" dir="rtl">
      {/* الترويسة وأزرار الانتقال */}
      <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-4 border-b border-border pb-5">
        <div>
          <div className="flex items-center gap-2.5">
            <h1 className="text-xl font-black text-foreground tracking-tight">أرصدة مخزون الملابس (Stock Balances)</h1>
            <span className="rounded-full bg-primary/10 px-2.5 py-0.5 text-[11px] font-bold text-primary">
              {totalPieces} قطعة متوفرة
            </span>
            {lowStockCount > 0 && (
              <span className="rounded-full bg-rose-500/10 px-2.5 py-0.5 text-[11px] font-bold text-rose-600 flex items-center gap-1">
                <AlertTriangle className="h-3 w-3" />
                {lowStockCount} مقاس قارب على النفاد
              </span>
            )}
          </div>
          <p className="text-xs text-muted-foreground mt-1">
            متابعة أرصدة كل مقاس ولون بالتفصيل، الأرصدة المحجوزة، وتنبيهات نواقص الملابس.
          </p>
        </div>

        <div className="flex items-center gap-2.5">
          <Link
            to="/apparel/inventory/stocktake"
            className="flex items-center gap-1.5 px-3 py-2 rounded-xl border border-border bg-card text-xs font-semibold text-foreground hover:bg-muted transition-colors"
          >
            <CheckSquare className="h-4 w-4 text-primary" />
            الجرد الفعلي السريع
          </Link>
          <Link
            to="/apparel/inventory/settings"
            className="flex items-center gap-1.5 px-3 py-2 rounded-xl border border-border bg-card text-xs font-semibold text-foreground hover:bg-muted transition-colors"
          >
            <Settings className="h-4 w-4 text-muted-foreground" />
            إعدادات المخزون
          </Link>
        </div>
      </div>

      {/* شريط البحث والفلاتر السريعة */}
      <div className="grid grid-cols-1 sm:grid-cols-12 gap-3">
        <form onSubmit={handleSearchSubmit} className="sm:col-span-5 relative">
          <Search className="absolute right-3.5 top-1/2 -translate-y-1/2 h-4 w-4 text-muted-foreground" />
          <input
            type="text"
            placeholder="بحث بالموديل أو كود الصنف (SKU)..."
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

        <div className="sm:col-span-3">
          <select
            value={selectedWh}
            onChange={(e) => setSelectedWh(e.target.value)}
            className="w-full rounded-xl border border-border bg-card px-3 py-2.5 text-xs font-medium focus:outline-none"
          >
            <option value="">جميع المخازن والفروع</option>
            {warehouses.map((wh) => (
              <option key={wh.id} value={wh.id}>
                {wh.name}
              </option>
            ))}
          </select>
        </div>

        <div className="sm:col-span-2">
          <select
            value={selectedSize}
            onChange={(e) => setSelectedSize(e.target.value)}
            className="w-full rounded-xl border border-border bg-card px-3 py-2.5 text-xs font-medium focus:outline-none"
          >
            <option value="">كل المقاسات</option>
            {["XS", "S", "M", "L", "XL", "XXL", "3XL"].map((sz) => (
              <option key={sz} value={sz}>
                {sz}
              </option>
            ))}
          </select>
        </div>

        <div className="sm:col-span-2 flex items-center">
          <button
            type="button"
            onClick={() => setLowStockOnly(!lowStockOnly)}
            className={`w-full flex items-center justify-center gap-1.5 px-3 py-2.5 rounded-xl border text-xs font-bold transition-all ${
              lowStockOnly
                ? "border-rose-500/50 bg-rose-500/10 text-rose-600 shadow-sm"
                : "border-border bg-card text-muted-foreground hover:bg-muted"
            }`}
          >
            <AlertTriangle className="h-3.5 w-3.5" />
            النواقص فقط
          </button>
        </div>
      </div>

      {/* جدول الأرصدة */}
      {loading ? (
        <div className="flex h-64 items-center justify-center">
          <div className="text-xs text-muted-foreground animate-pulse">جاري تحميل أرصدة المخزون...</div>
        </div>
      ) : balances.length === 0 ? (
        <div className="rounded-2xl border border-dashed border-border p-12 text-center bg-card">
          <Boxes className="h-10 w-10 text-muted-foreground mx-auto mb-3 opacity-40" />
          <h3 className="text-sm font-bold text-foreground">لا توجد أصناف تطابق البحث</h3>
          <p className="text-xs text-muted-foreground mt-1 max-w-sm mx-auto">
            قم بإضافة موديلات في الكتالوج أو تعديل فلاتر البحث الحالية.
          </p>
        </div>
      ) : (
        <div className="rounded-2xl border border-border bg-card overflow-hidden shadow-sm">
          <div className="overflow-x-auto">
            <table className="w-full text-right text-xs">
              <thead className="bg-muted/40 text-muted-foreground font-semibold border-b border-border">
                <tr>
                  <th className="py-3 px-4">الموديل / القطعة</th>
                  <th className="py-3 px-4">المقاس</th>
                  <th className="py-3 px-4">اللون</th>
                  <th className="py-3 px-4">كود الصنف (SKU)</th>
                  <th className="py-3 px-4">المخزن</th>
                  <th className="py-3 px-4">الرصيد الفعلي</th>
                  <th className="py-3 px-4">المحجوز</th>
                  <th className="py-3 px-4">المتاح للبيع</th>
                  <th className="py-3 px-4 text-center">إجراءات</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-border">
                {balances.map((item) => (
                  <tr key={`${item.warehouse_id}-${item.variant_id}`} className="hover:bg-muted/20 transition-colors">
                    <td className="py-3 px-4 font-bold text-foreground">
                      <Link to={`/apparel/catalog/${item.product_id}`} className="hover:text-primary transition-colors">
                        {item.product_title}
                      </Link>
                    </td>
                    <td className="py-3 px-4 font-black text-foreground">{item.size || "—"}</td>
                    <td className="py-3 px-4 font-medium text-foreground">{item.color || "—"}</td>
                    <td className="py-3 px-4 font-mono text-[11px] text-muted-foreground">{item.sku || "—"}</td>
                    <td className="py-3 px-4 text-muted-foreground">{item.warehouse_name}</td>
                    <td className="py-3 px-4 font-bold text-foreground">{item.on_hand}</td>
                    <td className="py-3 px-4 text-muted-foreground">{item.reserved}</td>
                    <td className="py-3 px-4">
                      <span
                        className={`inline-flex items-center gap-1 px-2.5 py-0.5 rounded-full font-bold text-[11px] ${
                          item.is_low_stock
                            ? "bg-rose-500/10 text-rose-600 border border-rose-500/20"
                            : "bg-emerald-500/10 text-emerald-600"
                        }`}
                      >
                        {item.available} قطعة
                        {item.is_low_stock && <AlertTriangle className="h-3 w-3" />}
                      </span>
                    </td>
                    <td className="py-3 px-4 text-center">
                      <button
                        type="button"
                        onClick={() => {
                          setAdjustModalItem(item);
                          setAdjustQty(item.on_hand);
                          setAdjustType("set");
                        }}
                        className="px-2.5 py-1 rounded-lg border border-border bg-background text-[11px] font-semibold text-foreground hover:bg-muted hover:border-primary/50 transition-colors"
                      >
                        تسوية رصيد
                      </button>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      )}

      {/* نافذة تسوية الرصيد المنبثقة */}
      {adjustModalItem && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/50 p-4 backdrop-blur-sm" dir="rtl">
          <form
            onSubmit={handleSaveAdjustment}
            className="w-full max-w-md rounded-2xl border border-border bg-card p-6 shadow-2xl space-y-4"
          >
            <div className="flex items-center justify-between border-b border-border pb-3">
              <h3 className="text-sm font-bold text-foreground">تسوية رصيد المقاس</h3>
              <button
                type="button"
                onClick={() => setAdjustModalItem(null)}
                className="text-muted-foreground hover:bg-muted p-1 rounded-lg"
              >
                <X className="h-4 w-4" />
              </button>
            </div>

            <div className="text-xs space-y-1 bg-muted/30 p-3 rounded-xl border border-border/60">
              <div className="font-bold text-foreground">{adjustModalItem.product_title}</div>
              <div className="text-muted-foreground">
                المقاس: <span className="font-bold text-foreground">{adjustModalItem.size}</span> | اللون:{" "}
                <span className="font-bold text-foreground">{adjustModalItem.color}</span>
              </div>
              <div className="text-muted-foreground">
                الرصيد الفعلي الحالي: <span className="font-bold text-primary">{adjustModalItem.on_hand} قطعة</span>
              </div>
            </div>

            <div className="grid grid-cols-3 gap-2">
              <button
                type="button"
                onClick={() => setAdjustType("set")}
                className={`py-1.5 rounded-lg text-xs font-bold border ${
                  adjustType === "set" ? "border-primary bg-primary text-primary-foreground" : "border-border bg-background"
                }`}
              >
                تحديد الرصيد
              </button>
              <button
                type="button"
                onClick={() => setAdjustType("add")}
                className={`py-1.5 rounded-lg text-xs font-bold border ${
                  adjustType === "add" ? "border-primary bg-primary text-primary-foreground" : "border-border bg-background"
                }`}
              >
                إضافة (+)
              </button>
              <button
                type="button"
                onClick={() => setAdjustType("subtract")}
                className={`py-1.5 rounded-lg text-xs font-bold border ${
                  adjustType === "subtract" ? "border-primary bg-primary text-primary-foreground" : "border-border bg-background"
                }`}
              >
                خصم (-)
              </button>
            </div>

            <div>
              <label className="text-xs font-semibold text-foreground mb-1 block">
                {adjustType === "set" ? "الرصيد الفعلي الجديد" : "الكمية"}
              </label>
              <input
                type="number"
                min="0"
                value={adjustQty}
                onChange={(e) => setAdjustQty(e.target.value)}
                className="w-full rounded-xl border border-border bg-background px-3 py-2 text-xs font-bold text-center text-sm"
                required
              />
            </div>

            <div>
              <label className="text-xs font-semibold text-foreground mb-1 block">سبب التسوية</label>
              <select
                value={adjustReason}
                onChange={(e) => setAdjustReason(e.target.value)}
                className="w-full rounded-xl border border-border bg-background px-3 py-2 text-xs font-medium"
              >
                <option value="تسوية جردية">تسوية جردية دورية</option>
                <option value="تالف / عيب صناعة">تالف / عيب صناعة</option>
                <option value="فروقات جرد فعلي">فروقات جرد فعلي بالباركود</option>
                <option value="استلام بضاعة جديدة">استلام بضاعة جديدة بدون فاتورة</option>
              </select>
            </div>

            <div className="flex items-center justify-end gap-2 pt-3 border-t border-border">
              <button
                type="button"
                onClick={() => setAdjustModalItem(null)}
                className="px-4 py-2 rounded-xl border border-border text-xs font-medium hover:bg-muted"
              >
                إلغاء
              </button>
              <button
                type="submit"
                disabled={adjusting}
                className="px-5 py-2 rounded-xl bg-primary text-primary-foreground text-xs font-bold hover:bg-primary/90 shadow disabled:opacity-50"
              >
                {adjusting ? "جاري الحفظ..." : "تأكيد التسوية"}
              </button>
            </div>
          </form>
        </div>
      )}
    </div>
  );
}
