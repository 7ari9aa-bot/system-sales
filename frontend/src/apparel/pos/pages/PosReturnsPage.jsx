import React, { useState } from "react";
import { Link } from "react-router-dom";
import { RotateCcw, ArrowRight, Search, CheckCircle2, AlertCircle, ShoppingBag } from "lucide-react";
import { processReturnOrExchange } from "../api/posClient";

export default function PosReturnsPage() {
  const [invoiceId, setInvoiceId] = useState("");
  const [reason, setReason] = useState("مقاس غير مناسب");
  const [actionLoading, setActionLoading] = useState(false);
  const [result, setResult] = useState(null);
  const [error, setError] = useState(null);

  async function handleReturnSubmit(e) {
    e.preventDefault();
    if (!invoiceId.trim()) return;

    setActionLoading(true);
    setError(null);
    setResult(null);

    try {
      const res = await processReturnOrExchange({
        originalInvoiceId: invoiceId.trim(),
        reason,
      });
      setResult(res || { success: true, message: "تمت معالجة المرتجع بنجاح" });
    } catch (err) {
      setError(err?.message || "تعذر العثور على الفاتورة أو معالجة المرتجع");
    } finally {
      setActionLoading(false);
    }
  }

  return (
    <div className="max-w-4xl mx-auto p-4 space-y-6" dir="rtl">
      {/* رأس الصفحة */}
      <div className="flex items-center justify-between border-b pb-4">
        <div className="flex items-center gap-3">
          <Link
            to="/apparel/pos"
            className="p-2 border rounded-lg hover:bg-accent transition text-muted-foreground"
          >
            <ArrowRight className="w-4 h-4" />
          </Link>
          <div>
            <h1 className="text-xl font-bold">مرتجعات واستبدال الملابس</h1>
            <p className="text-xs text-muted-foreground">
              استبدال مقاس أو لون قطعة، أو استرجاع نقدي بناءً على سياسة المحل
            </p>
          </div>
        </div>

        <Link
          to="/apparel/pos"
          className="bg-primary text-primary-foreground text-xs px-3.5 py-2 rounded-lg font-medium hover:bg-primary/90 transition shadow-sm"
        >
          العودة لشاشة البيع
        </Link>
      </div>

      {result && (
        <div className="p-4 bg-emerald-500/10 border border-emerald-500/20 text-emerald-700 dark:text-emerald-300 rounded-xl text-sm flex items-center gap-2">
          <CheckCircle2 className="w-5 h-5 shrink-0" />
          <span>{result.message || "تمت معالجة طلب الاسترجاع بنجاح!"}</span>
        </div>
      )}

      {error && (
        <div className="p-4 bg-destructive/10 border border-destructive/20 text-destructive rounded-xl text-sm flex items-center gap-2">
          <AlertCircle className="w-5 h-5 shrink-0" />
          <span>{error}</span>
        </div>
      )}

      {/* نموذج البحث ومعالجة المرتجع */}
      <div className="bg-card border rounded-xl p-5 shadow-sm space-y-4">
        <div className="flex items-center gap-2 font-bold text-base border-b pb-2">
          <RotateCcw className="w-5 h-5 text-primary" />
          <h2>بيانات الفاتورة الأصلية للملابس</h2>
        </div>

        <form onSubmit={handleReturnSubmit} className="space-y-4">
          <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
            <div className="space-y-2">
              <label className="text-sm font-medium">رقم الفاتورة الأصلية أو كود الإيصال *</label>
              <div className="relative">
                <Search className="w-4 h-4 absolute right-3 top-1/2 -translate-y-1/2 text-muted-foreground" />
                <input
                  type="text"
                  required
                  value={invoiceId}
                  onChange={(e) => setInvoiceId(e.target.value)}
                  placeholder="مثال: INV-10025 أو مسح باركود الفاتورة..."
                  className="w-full border rounded-lg pr-9 pl-3 py-2 text-sm bg-background font-mono"
                />
              </div>
            </div>

            <div className="space-y-2">
              <label className="text-sm font-medium">سبب الاستبدال أو الاسترجاع</label>
              <select
                value={reason}
                onChange={(e) => setReason(e.target.value)}
                className="w-full border rounded-lg px-3 py-2 text-sm bg-background"
              >
                <option value="مقاس غير مناسب">مقاس غير مناسب (تبديل مقاس)</option>
                <option value="طلب لون آخر">طلب لون آخر لنفس الموديل</option>
                <option value="عيب صناعة">عيب صناعة في القطعة</option>
                <option value="رغبة العميل">رغبة العميل في استرجاع نقدي</option>
                <option value="أخرى">سبب آخر</option>
              </select>
            </div>
          </div>

          <div className="flex justify-end pt-2">
            <button
              type="submit"
              disabled={actionLoading}
              className="bg-primary text-primary-foreground font-bold px-6 py-2.5 rounded-lg text-sm hover:bg-primary/90 transition shadow-sm disabled:opacity-50"
            >
              {actionLoading ? "جاري المعالجة..." : "بحث ومعالجة الاسترجاع"}
            </button>
          </div>
        </form>
      </div>

      {/* تذكير بسياسة المتجر */}
      <div className="p-4 bg-muted/20 border rounded-xl text-xs text-muted-foreground space-y-1">
        <span className="font-bold text-foreground">تنبيه شروط الاسترجاع:</span>
        <p>يجب التأكد من وجود تكت السعر على قطعة الملابس، عدم وجود أي تلف، وإبراز أصل الفاتورة.</p>
      </div>
    </div>
  );
}
