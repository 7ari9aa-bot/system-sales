import React, { useState, useEffect } from "react";
import { Printer, Receipt, ShieldAlert, Clock, Save, RefreshCw } from "lucide-react";
import { fetchPosSettings, updatePosSettings } from "../api/posClient";

export default function PosSettingsPanel() {
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [savedSuccess, setSavedSuccess] = useState(false);
  const [error, setError] = useState(null);

  // إعدادات الكاشير لقطاع الملابس
  const [settings, setSettings] = useState({
    // 1. الطابعة والإيصال
    printer_type: "thermal_80mm",
    auto_print_receipt: true,
    shop_display_name: "",
    receipt_header_note: "أهلاً بكم في متجرنا",
    receipt_footer_note: "شكراً لزيارتكم - نتمنى لكم يوماً سعيداً",
    show_tax_number: true,
    tax_number: "",

    // 2. سياسة الاستبدال والاسترجاع للملابس
    return_policy_enabled: true,
    return_days_limit: 14,
    exchange_days_limit: 30,
    policy_notice_text: "الاستبدال والاسترجاع خلال 14 يوماً مع وجود بطاقة السعر (التكت) والفاتورة الأصلية. الملابس الداخلية ومستحضرات العناية غير قابلة للاسترجاع.",

    // 3. ضوابط الكاشير والخصم
    allow_manual_discount: true,
    max_discount_percentage: 15,
    allow_price_override: false,
    require_shift_starting_cash: true,
    blind_shift_closing: true, // إغلاق أعمى: الكاشير لا يرى المتوقع حتى يعد النقدية الفعلية منعاً للتلاعب
  });

  useEffect(() => {
    loadSettings();
  }, []);

  async function loadSettings() {
    setLoading(true);
    setError(null);
    try {
      const data = await fetchPosSettings();
      if (data && typeof data === "object") {
        setSettings((prev) => ({ ...prev, ...data }));
      }
    } catch (err) {
      // استخدام القيم الافتراضية إذا لم تكن الإعدادات محفوظة مسبقاً
      console.warn("Could not load remote POS settings, using defaults:", err);
    } finally {
      setLoading(false);
    }
  }

  async function handleSave(e) {
    e.preventDefault();
    setSaving(true);
    setError(null);
    setSavedSuccess(false);
    try {
      await updatePosSettings(settings);
      setSavedSuccess(true);
      setTimeout(() => setSavedSuccess(false), 3000);
    } catch (err) {
      setError(err?.message || "حدث خطأ أثناء حفظ الإعدادات");
    } finally {
      setSaving(false);
    }
  }

  if (loading) {
    return (
      <div className="flex items-center justify-center p-12 text-sm text-muted-foreground gap-2">
        <RefreshCw className="w-4 h-4 animate-spin" />
        <span>جاري تحميل إعدادات الكاشير...</span>
      </div>
    );
  }

  return (
    <div className="max-w-4xl mx-auto space-y-6 p-4" dir="rtl">
      <div className="flex items-center justify-between border-b pb-4">
        <div>
          <h2 className="text-xl font-bold tracking-tight">إعدادات الكاشير ونقاط البيع</h2>
          <p className="text-sm text-muted-foreground">
            التحكم الكامل في سلوك الكاشير، الفواتير، سياسة استبدال الملابس، والورديات
          </p>
        </div>
        <button
          onClick={handleSave}
          disabled={saving}
          className="flex items-center gap-2 bg-primary text-primary-foreground px-4 py-2 rounded-lg font-medium text-sm hover:bg-primary/90 transition shadow-sm disabled:opacity-50"
        >
          {saving ? <RefreshCw className="w-4 h-4 animate-spin" /> : <Save className="w-4 h-4" />}
          <span>{saving ? "جاري الحفظ..." : "حفظ الإعدادات"}</span>
        </button>
      </div>

      {savedSuccess && (
        <div className="p-3 bg-emerald-500/10 border border-emerald-500/20 text-emerald-700 dark:text-emerald-300 rounded-lg text-sm">
          تم حفظ إعدادات الكاشير بنجاح!
        </div>
      )}

      {error && (
        <div className="p-3 bg-destructive/10 border border-destructive/20 text-destructive rounded-lg text-sm">
          {error}
        </div>
      )}

      <form onSubmit={handleSave} className="space-y-6">
        {/* قسم 1: إعدادات الطابعة والفاتورة */}
        <div className="bg-card border rounded-xl p-5 shadow-sm space-y-4">
          <div className="flex items-center gap-2 text-base font-semibold pb-2 border-b">
            <Printer className="w-5 h-5 text-primary" />
            <h3>الطابعة وتنسيق الفاتورة الحرارية</h3>
          </div>

          <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
            <div className="space-y-2">
              <label className="text-sm font-medium">نوع ورق الطابعة</label>
              <select
                value={settings.printer_type}
                onChange={(e) => setSettings({ ...settings, printer_type: e.target.value })}
                className="w-full border rounded-lg px-3 py-2 text-sm bg-background"
              >
                <option value="thermal_80mm">طابعة حرارية عريضة (80mm) - الأفضل للملابس</option>
                <option value="thermal_58mm">طابعة حرارية صغيرة (58mm)</option>
                <option value="standard_a4">ورق قياسي A4</option>
              </select>
            </div>

            <div className="space-y-2">
              <label className="text-sm font-medium">اسم المتجر في رأس الفاتورة</label>
              <input
                type="text"
                value={settings.shop_display_name}
                onChange={(e) => setSettings({ ...settings, shop_display_name: e.target.value })}
                placeholder="مثال: متجر الأناقة للملابس"
                className="w-full border rounded-lg px-3 py-2 text-sm bg-background"
              />
            </div>

            <div className="space-y-2">
              <label className="text-sm font-medium">رسالة رأس الفاتورة (Header)</label>
              <input
                type="text"
                value={settings.receipt_header_note}
                onChange={(e) => setSettings({ ...settings, receipt_header_note: e.target.value })}
                className="w-full border rounded-lg px-3 py-2 text-sm bg-background"
              />
            </div>

            <div className="space-y-2">
              <label className="text-sm font-medium">رسالة تذييل الفاتورة (Footer)</label>
              <input
                type="text"
                value={settings.receipt_footer_note}
                onChange={(e) => setSettings({ ...settings, receipt_footer_note: e.target.value })}
                className="w-full border rounded-lg px-3 py-2 text-sm bg-background"
              />
            </div>
          </div>

          <div className="flex items-center gap-2 pt-2">
            <input
              type="checkbox"
              id="auto_print"
              checked={settings.auto_print_receipt}
              onChange={(e) => setSettings({ ...settings, auto_print_receipt: e.target.checked })}
              className="rounded border-gray-300 text-primary focus:ring-primary w-4 h-4"
            />
            <label htmlFor="auto_print" className="text-sm font-medium cursor-pointer">
              طباعة الإيصال تلقائياً فور تأكيد البيع
            </label>
          </div>
        </div>

        {/* قسم 2: سياسة استرجاع واستبدال الملابس */}
        <div className="bg-card border rounded-xl p-5 shadow-sm space-y-4">
          <div className="flex items-center gap-2 text-base font-semibold pb-2 border-b">
            <Receipt className="w-5 h-5 text-primary" />
            <h3>سياسة استبدال واسترجاع الملابس</h3>
          </div>

          <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
            <div className="space-y-2">
              <label className="text-sm font-medium">مهلة الاسترجاع النقدي (بالأيام)</label>
              <input
                type="number"
                min="0"
                max="90"
                value={settings.return_days_limit}
                onChange={(e) => setSettings({ ...settings, return_days_limit: Number(e.target.value) })}
                className="w-full border rounded-lg px-3 py-2 text-sm bg-background"
              />
            </div>

            <div className="space-y-2">
              <label className="text-sm font-medium">مهلة استبدال المقاس أو الموديل (بالأيام)</label>
              <input
                type="number"
                min="0"
                max="90"
                value={settings.exchange_days_limit}
                onChange={(e) => setSettings({ ...settings, exchange_days_limit: Number(e.target.value) })}
                className="w-full border rounded-lg px-3 py-2 text-sm bg-background"
              />
            </div>
          </div>

          <div className="space-y-2">
            <label className="text-sm font-medium">نص شروط الاسترجاع المطبوع أسفل الفاتورة</label>
            <textarea
              rows="3"
              value={settings.policy_notice_text}
              onChange={(e) => setSettings({ ...settings, policy_notice_text: e.target.value })}
              className="w-full border rounded-lg p-3 text-sm bg-background"
            />
          </div>
        </div>

        {/* قسم 3: ضوابط الكاشير والورديات */}
        <div className="bg-card border rounded-xl p-5 shadow-sm space-y-4">
          <div className="flex items-center gap-2 text-base font-semibold pb-2 border-b">
            <ShieldAlert className="w-5 h-5 text-primary" />
            <h3>ضوابط الكاشير والخصم والورديات</h3>
          </div>

          <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
            <div className="space-y-2">
              <label className="text-sm font-medium">الحد الأقصى لنسبة الخصم اليدوي المسموحة للكاشير (%)</label>
              <input
                type="number"
                min="0"
                max="100"
                value={settings.max_discount_percentage}
                onChange={(e) => setSettings({ ...settings, max_discount_percentage: Number(e.target.value) })}
                className="w-full border rounded-lg px-3 py-2 text-sm bg-background"
              />
              <p className="text-xs text-muted-foreground">أي خصم يتجاوز هذه النسبة سيتطلب موافقة المشرف.</p>
            </div>

            <div className="space-y-3 pt-6">
              <div className="flex items-center gap-2">
                <input
                  type="checkbox"
                  id="req_cash"
                  checked={settings.require_shift_starting_cash}
                  onChange={(e) => setSettings({ ...settings, require_shift_starting_cash: e.target.checked })}
                  className="rounded border-gray-300 text-primary w-4 h-4"
                />
                <label htmlFor="req_cash" className="text-sm font-medium cursor-pointer">
                  إلزام الكاشير بإدخال رصيد عهدة أولي عند فتح الوردية
                </label>
              </div>

              <div className="flex items-center gap-2">
                <input
                  type="checkbox"
                  id="blind_close"
                  checked={settings.blind_shift_closing}
                  onChange={(e) => setSettings({ ...settings, blind_shift_closing: e.target.checked })}
                  className="rounded border-gray-300 text-primary w-4 h-4"
                />
                <label htmlFor="blind_close" className="text-sm font-medium cursor-pointer">
                  إغلاق أعمى للوردية (عدم إظهار المبلغ المتوقع للكاشير حتى يعد النقدية بنفسه)
                </label>
              </div>
            </div>
          </div>
        </div>
      </form>
    </div>
  );
}
