import React, { useState, useEffect } from "react";
import { Link } from "react-router-dom";
import { Clock, ArrowRight, Banknote, ShieldAlert, CheckCircle2, AlertCircle, History } from "lucide-react";
import { fetchCurrentShift, openShift, closeShift } from "../api/posClient";

export default function PosShiftsPage() {
  const [shift, setShift] = useState(null);
  const [loading, setLoading] = useState(true);
  const [actionLoading, setActionLoading] = useState(false);
  const [error, setError] = useState(null);
  const [success, setSuccess] = useState(null);

  // حقول فتح الوردية
  const [startingCash, setStartingCash] = useState(200);
  const [openNotes, setOpenNotes] = useState("");

  // حقول إغلاق الوردية
  const [actualCash, setActualCash] = useState(0);
  const [closeNotes, setCloseNotes] = useState("");

  useEffect(() => {
    loadCurrentShift();
  }, []);

  async function loadCurrentShift() {
    setLoading(true);
    setError(null);
    try {
      const data = await fetchCurrentShift();
      setShift(data);
      if (data?.expected_cash) {
        setActualCash(data.expected_cash);
      }
    } catch {
      setShift(null);
    } finally {
      setLoading(false);
    }
  }

  async function handleOpenShift(e) {
    e.preventDefault();
    setActionLoading(true);
    setError(null);
    setSuccess(null);
    try {
      const res = await openShift({
        startingCash: Number(startingCash || 0),
        notes: openNotes,
      });
      setSuccess("تم فتح الوردية بنجاح!");
      setShift(res);
    } catch (err) {
      setError(err?.message || "تعذر فتح الوردية");
    } finally {
      setActionLoading(false);
    }
  }

  async function handleCloseShift(e) {
    e.preventDefault();
    if (!window.confirm("هل أنت متأكد من إغلاق الوردية وتسليم النقدية الحالية؟")) return;

    setActionLoading(true);
    setError(null);
    setSuccess(null);
    try {
      await closeShift({
        actualCash: Number(actualCash || 0),
        notes: closeNotes,
      });
      setSuccess("تم إغلاق الوردية وطباعة التقرير بنجاح!");
      setShift(null);
    } catch (err) {
      setError(err?.message || "تعذر إغلاق الوردية");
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
            <h1 className="text-xl font-bold">ورديات وخزينة الكاشير</h1>
            <p className="text-xs text-muted-foreground">
              متابعة عهدة الكاشير النقدية، المبيعات أثناء الوردية، وإغلاق وتسليم الدرج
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

      {success && (
        <div className="p-3 bg-emerald-500/10 border border-emerald-500/20 text-emerald-700 dark:text-emerald-300 rounded-lg text-sm flex items-center gap-2">
          <CheckCircle2 className="w-4 h-4" />
          <span>{success}</span>
        </div>
      )}

      {error && (
        <div className="p-3 bg-destructive/10 border border-destructive/20 text-destructive rounded-lg text-sm flex items-center gap-2">
          <AlertCircle className="w-4 h-4" />
          <span>{error}</span>
        </div>
      )}

      {loading ? (
        <div className="text-center py-12 text-sm text-muted-foreground">جاري فحص حالة الوردية...</div>
      ) : shift ? (
        /* في حالة وجود وردية نشطة مفتوحة */
        <div className="space-y-6">
          <div className="bg-card border rounded-xl p-5 shadow-sm space-y-4">
            <div className="flex justify-between items-center border-b pb-3">
              <div className="flex items-center gap-2">
                <span className="w-2.5 h-2.5 rounded-full bg-emerald-500 animate-pulse" />
                <h2 className="font-bold text-base">الوردية الحالية مفتوحة #{shift.id}</h2>
              </div>
              <span className="text-xs text-muted-foreground">
                بدأت في: {shift.opened_at ? new Date(shift.opened_at).toLocaleTimeString("ar-EG") : "اليوم"}
              </span>
            </div>

            <div className="grid grid-cols-2 md:grid-cols-4 gap-4 pt-2">
              <div className="bg-muted/20 border rounded-lg p-3 text-center">
                <div className="text-xs text-muted-foreground mb-1">عهدة البداية</div>
                <div className="text-base font-bold">{shift.starting_cash || 0} ج.م</div>
              </div>

              <div className="bg-muted/20 border rounded-lg p-3 text-center">
                <div className="text-xs text-muted-foreground mb-1">مبيعات الكاش (النقدي)</div>
                <div className="text-base font-bold text-emerald-600">
                  {shift.cash_sales || 0} ج.م
                </div>
              </div>

              <div className="bg-muted/20 border rounded-lg p-3 text-center">
                <div className="text-xs text-muted-foreground mb-1">مبيعات الشبكة (الفيزا)</div>
                <div className="text-base font-bold text-primary">
                  {shift.card_sales || 0} ج.م
                </div>
              </div>

              <div className="bg-muted/20 border rounded-lg p-3 text-center">
                <div className="text-xs text-muted-foreground mb-1">المتوقع في الدرج</div>
                <div className="text-base font-bold text-foreground">
                  {(Number(shift.starting_cash || 0) + Number(shift.cash_sales || 0)).toFixed(2)} ج.م
                </div>
              </div>
            </div>
          </div>

          {/* نموذج إغلاق الوردية */}
          <div className="bg-card border rounded-xl p-5 shadow-sm space-y-4">
            <div className="flex items-center gap-2 font-bold text-base border-b pb-2">
              <Banknote className="w-5 h-5 text-destructive" />
              <h3>إغلاق الوردية وتسليم النقدية</h3>
            </div>

            <form onSubmit={handleCloseShift} className="space-y-4">
              <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
                <div className="space-y-2">
                  <label className="text-sm font-medium">
                    المبلغ النقدي الفعلي الموجود بالدرج (ج.م) *
                  </label>
                  <input
                    type="number"
                    step="0.01"
                    min="0"
                    required
                    value={actualCash}
                    onChange={(e) => setActualCash(e.target.value)}
                    className="w-full border rounded-lg px-3 py-2 text-sm bg-background font-bold text-lg"
                  />
                  <p className="text-xs text-muted-foreground">
                    قم بعدّ النقود الموجودة في الدرج وأدخل الرقم بدقة.
                  </p>
                </div>

                <div className="space-y-2">
                  <label className="text-sm font-medium">ملاحظات التسليم أو العجز/الزيادة</label>
                  <textarea
                    rows="2"
                    value={closeNotes}
                    onChange={(e) => setCloseNotes(e.target.value)}
                    placeholder="أي ملاحظات حول الوردية أو تسليم الشيفت..."
                    className="w-full border rounded-lg p-2.5 text-sm bg-background"
                  />
                </div>
              </div>

              <div className="flex justify-end pt-2">
                <button
                  type="submit"
                  disabled={actionLoading}
                  className="bg-destructive text-destructive-foreground font-bold px-6 py-2.5 rounded-lg text-sm hover:bg-destructive/90 transition shadow-sm disabled:opacity-50"
                >
                  {actionLoading ? "جاري الإغلاق..." : "تأكيد إغلاق الوردية"}
                </button>
              </div>
            </form>
          </div>
        </div>
      ) : (
        /* في حالة عدم وجود وردية مفتوحة: نموذج فتح وردية جديدة */
        <div className="bg-card border rounded-xl p-6 shadow-sm space-y-5">
          <div className="flex items-center gap-2 font-bold text-base border-b pb-3">
            <Clock className="w-5 h-5 text-primary" />
            <h2>فتح وردية كاشير جديدة</h2>
          </div>

          <form onSubmit={handleOpenShift} className="space-y-4">
            <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
              <div className="space-y-2">
                <label className="text-sm font-medium">
                  عهدة البداية النقدية (الرصيد الافتتاحي بالدرج) *
                </label>
                <input
                  type="number"
                  step="0.01"
                  min="0"
                  required
                  value={startingCash}
                  onChange={(e) => setStartingCash(e.target.value)}
                  className="w-full border rounded-lg px-3 py-2 text-sm bg-background font-bold text-lg"
                />
                <p className="text-xs text-muted-foreground">
                  المبلغ النقدي المسلَّم في الدرج قبل بدء البيع (الفكة).
                </p>
              </div>

              <div className="space-y-2">
                <label className="text-sm font-medium">ملاحظات فتح الوردية</label>
                <input
                  type="text"
                  value={openNotes}
                  onChange={(e) => setOpenNotes(e.target.value)}
                  placeholder="مثال: وردية صباحية - كاشير 1"
                  className="w-full border rounded-lg px-3 py-2 text-sm bg-background"
                />
              </div>
            </div>

            <div className="flex justify-end pt-3">
              <button
                type="submit"
                disabled={actionLoading}
                className="bg-primary text-primary-foreground font-bold px-6 py-2.5 rounded-lg text-sm hover:bg-primary/90 transition shadow-sm disabled:opacity-50"
              >
                {actionLoading ? "جاري فتح الوردية..." : "بدء الوردية والبيع"}
              </button>
            </div>
          </form>
        </div>
      )}
    </div>
  );
}
