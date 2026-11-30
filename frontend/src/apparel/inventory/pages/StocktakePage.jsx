import React, { useState, useEffect, useRef } from "react";
import { Link } from "react-router-dom";
import {
  ArrowRight,
  Barcode,
  CheckCircle,
  AlertTriangle,
  Save,
  RotateCcw,
  Boxes,
} from "lucide-react";
import { apparelInventoryApi } from "../api/inventoryClient";

export default function StocktakePage() {
  const [barcodeInput, setBarcodeInput] = useState("");
  const [balances, setBalances] = useState([]);
  const [countedMap, setCountedMap] = useState({});
  const [loading, setLoading] = useState(true);
  const [submitting, setSubmitting] = useState(false);
  const [successMessage, setSuccessMessage] = useState(null);

  const barcodeRef = useRef(null);

  useEffect(() => {
    async function load() {
      try {
        const res = await apparelInventoryApi.getBalances();
        setBalances(res.items || []);
        // Initialize counted with on_hand
        const initial = {};
        (res.items || []).forEach((item) => {
          initial[item.variant_id] = item.on_hand;
        });
        setCountedMap(initial);
      } catch (err) {
        console.error("Failed to load balances", err);
      } finally {
        setLoading(false);
      }
    }
    load();
  }, []);

  const handleScan = (e) => {
    e.preventDefault();
    const code = barcodeInput.trim();
    if (!code) return;

    // Find matching item by SKU or barcode
    const match = balances.find(
      (b) => b.sku?.toUpperCase() === code.toUpperCase() || b.barcode === code
    );

    if (match) {
      setCountedMap((prev) => ({
        ...prev,
        [match.variant_id]: (prev[match.variant_id] || 0) + 1,
      }));
      setBarcodeInput("");
    } else {
      alert("الباركود غير موجود في كتالوج المقاسات الحالي");
      setBarcodeInput("");
    }
    barcodeRef.current?.focus();
  };

  const handleApplyDiscrepancies = async () => {
    setSubmitting(true);
    setSuccessMessage(null);
    try {
      // Find variants with differences
      const diffs = balances.filter(
        (b) => (countedMap[b.variant_id] ?? b.on_hand) !== b.on_hand
      );

      for (const item of diffs) {
        const newQty = countedMap[item.variant_id] ?? item.on_hand;
        await apparelInventoryApi.adjustStock({
          variant_id: item.variant_id,
          warehouse_id: item.warehouse_id,
          adjustment_type: "set",
          quantity: newQty,
          reason: "فروقات جرد فعلي بالباركود",
        });
      }

      setSuccessMessage(`تم تطبيق فروقات الجرد لـ ${diffs.length} مقاس بنجاح.`);
      // Reload
      const res = await apparelInventoryApi.getBalances();
      setBalances(res.items || []);
    } catch (err) {
      alert("فشل تطبيق نتائج الجرد: " + err.message);
    } finally {
      setSubmitting(false);
    }
  };

  if (loading) {
    return (
      <div className="flex h-64 items-center justify-center" dir="rtl">
        <div className="text-xs text-muted-foreground animate-pulse">جاري تحميل بيانات الجرد...</div>
      </div>
    );
  }

  const discrepancyCount = balances.filter(
    (b) => (countedMap[b.variant_id] ?? b.on_hand) !== b.on_hand
  ).length;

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
            <h1 className="text-xl font-black text-foreground tracking-tight">الجرد الفعلي لقطع الملابس (Stocktake)</h1>
            <p className="text-xs text-muted-foreground mt-0.5">
              مسح باركودات القطع بواسطة الماسح الضوئي وتسجيل الفروقات مباشرة.
            </p>
          </div>
        </div>

        <button
          type="button"
          onClick={handleApplyDiscrepancies}
          disabled={submitting || discrepancyCount === 0}
          className="flex items-center gap-2 px-5 py-2.5 rounded-xl bg-primary text-primary-foreground text-xs font-bold hover:bg-primary/90 shadow transition-all disabled:opacity-50"
        >
          <Save className="h-4 w-4" />
          {submitting ? "جاري التطبيق..." : `تطبيق نتائج الجرد (${discrepancyCount} فارق)`}
        </button>
      </div>

      {successMessage && (
        <div className="rounded-xl border border-emerald-500/20 bg-emerald-500/10 p-3 text-xs font-bold text-emerald-600 flex items-center gap-2">
          <CheckCircle className="h-4 w-4" />
          {successMessage}
        </div>
      )}

      {/* مدخل الباركود السريع */}
      <div className="rounded-2xl border border-primary/30 bg-primary/5 p-5">
        <form onSubmit={handleScan} className="flex gap-3">
          <div className="relative flex-1">
            <Barcode className="absolute right-3.5 top-1/2 -translate-y-1/2 h-5 w-5 text-primary" />
            <input
              ref={barcodeRef}
              type="text"
              autoFocus
              placeholder="امسح باركود القطعة بالماسح أو اكتب الكود واضغط Enter..."
              value={barcodeInput}
              onChange={(e) => setBarcodeInput(e.target.value)}
              className="w-full rounded-xl border border-border bg-background pr-11 pl-4 py-3 text-sm font-bold font-mono focus:outline-none focus:ring-2 focus:ring-primary"
            />
          </div>
          <button
            type="submit"
            className="px-6 py-3 rounded-xl bg-primary text-primary-foreground text-xs font-bold hover:bg-primary/90 shadow"
          >
            مسح قطعة (+1)
          </button>
        </form>
      </div>

      {/* جدول الجرد والمقارنة */}
      <div className="rounded-2xl border border-border bg-card overflow-hidden">
        <div className="p-4 border-b border-border flex items-center justify-between">
          <span className="text-xs font-bold text-foreground">قائمة المقاسات تحت الجرد ({balances.length})</span>
          <span className="text-xs text-muted-foreground font-medium">
            عدد الفروقات: <span className="font-bold text-primary">{discrepancyCount}</span>
          </span>
        </div>

        <div className="overflow-x-auto">
          <table className="w-full text-right text-xs">
            <thead className="bg-muted/40 text-muted-foreground font-semibold border-b border-border">
              <tr>
                <th className="py-2.5 px-4">الموديل</th>
                <th className="py-2.5 px-4">المقاس</th>
                <th className="py-2.5 px-4">اللون</th>
                <th className="py-2.5 px-4">الرصيد الدفتري</th>
                <th className="py-2.5 px-4">الرصيد الفعلي المعدود</th>
                <th className="py-2.5 px-4">الفارق</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-border">
              {balances.map((item) => {
                const counted = countedMap[item.variant_id] ?? item.on_hand;
                const diff = counted - item.on_hand;
                return (
                  <tr
                    key={item.variant_id}
                    className={`transition-colors ${diff !== 0 ? "bg-amber-500/5 font-semibold" : "hover:bg-muted/20"}`}
                  >
                    <td className="py-3 px-4 font-bold text-foreground">{item.product_title}</td>
                    <td className="py-3 px-4 font-black text-foreground">{item.size}</td>
                    <td className="py-3 px-4 font-medium text-foreground">{item.color}</td>
                    <td className="py-3 px-4 font-bold text-foreground">{item.on_hand}</td>
                    <td className="py-3 px-4">
                      <input
                        type="number"
                        min="0"
                        value={counted}
                        onChange={(e) =>
                          setCountedMap({
                            ...countedMap,
                            [item.variant_id]: Math.max(0, parseInt(e.target.value) || 0),
                          })
                        }
                        className="w-20 rounded-lg border border-border bg-background px-2 py-1 text-xs font-bold text-center"
                      />
                    </td>
                    <td className="py-3 px-4">
                      {diff === 0 ? (
                        <span className="text-muted-foreground font-normal">مطابق (0)</span>
                      ) : diff > 0 ? (
                        <span className="font-bold text-emerald-600">زيادة (+{diff})</span>
                      ) : (
                        <span className="font-bold text-rose-600">عجز ({diff})</span>
                      )}
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      </div>
    </div>
  );
}
