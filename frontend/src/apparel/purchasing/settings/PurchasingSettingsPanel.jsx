import React, { useState, useEffect } from "react";
import { Save, Factory, Check, CreditCard, RefreshCw } from "lucide-react";
import { apparelPurchasingApi } from "../api/purchasingClient";

export default function PurchasingSettingsPanel() {
  const [settings, setSettings] = useState(null);
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [saveSuccess, setSaveSuccess] = useState(false);

  useEffect(() => {
    async function load() {
      try {
        const data = await apparelPurchasingApi.getSettings();
        setSettings(data);
      } catch (err) {
        console.error("Failed to load purchasing settings", err);
      } finally {
        setLoading(false);
      }
    }
    load();
  }, []);

  const handleSave = async () => {
    if (!settings) return;
    setSaving(true);
    setSaveSuccess(false);
    try {
      await apparelPurchasingApi.updateSettings(settings);
      setSaveSuccess(true);
      setTimeout(() => setSaveSuccess(false), 3000);
    } catch (err) {
      alert("فشل حفظ إعدادات المشتريات: " + (err.response?.data?.message || err.message));
    } finally {
      setSaving(false);
    }
  };

  if (loading) {
    return (
      <div className="flex h-64 items-center justify-center" dir="rtl">
        <div className="text-xs text-muted-foreground animate-pulse">جاري تحميل إعدادات المشتريات...</div>
      </div>
    );
  }

  return (
    <div className="max-w-4xl mx-auto space-y-6 pb-12" dir="rtl">
      {/* الترويسة */}
      <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-4 border-b border-border pb-5">
        <div>
          <h2 className="text-xl font-black text-foreground tracking-tight">إعدادات مشتريات وتوريد الملابس (Apparel Purchasing)</h2>
          <p className="text-xs text-muted-foreground mt-1">
            شروط الدفع لمصانع وموردي الملابس، سياسات الاستلام المخزني، واحتساب متوسط التكلفة.
          </p>
        </div>
        <button
          type="button"
          onClick={handleSave}
          disabled={saving}
          className="flex items-center justify-center gap-2 px-5 py-2.5 rounded-xl bg-primary text-primary-foreground text-xs font-bold hover:bg-primary/90 shadow transition-all disabled:opacity-50"
        >
          {saving ? (
            "جاري الحفظ..."
          ) : saveSuccess ? (
            <>
              <Check className="h-4 w-4" />
              تم الحفظ بنجاح
            </>
          ) : (
            <>
              <Save className="h-4 w-4" />
              حفظ الإعدادات
            </>
          )}
        </button>
      </div>

      {/* شروط الدفع والتعامل المالي */}
      <div className="rounded-2xl border border-border bg-card p-5 space-y-4">
        <div className="flex items-center gap-2 text-foreground font-bold text-sm">
          <CreditCard className="h-4 w-4 text-primary" />
          <span>شروط الدفع الافتراضية للموردين</span>
        </div>

        <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
          <div>
            <label className="text-xs font-semibold text-foreground mb-1 block">طريقة السداد الافتراضية</label>
            <select
              value={settings.default_payment_terms || "credit"}
              onChange={(e) => setSettings({ ...settings, default_payment_terms: e.target.value })}
              className="w-full rounded-xl border border-border bg-background px-3.5 py-2 text-xs font-medium"
            >
              <option value="credit">آجل (فترة سماح)</option>
              <option value="cash">نقدي عند الاستلام</option>
              <option value="installments">دفعات مجدولة</option>
            </select>
          </div>

          <div className="flex items-center justify-between p-3.5 rounded-xl border border-border/80 bg-muted/20">
            <div>
              <div className="text-xs font-bold text-foreground">تحديث متوسط تكلفة القطعة تلقائياً</div>
              <p className="text-[11px] text-muted-foreground mt-0.5">
                إعادة حساب متوسط التكلفة المرجح (Weighted Average Cost) عند استلام كل شحنة ملابس جديدة.
              </p>
            </div>
            <label className="relative inline-flex items-center cursor-pointer">
              <input
                type="checkbox"
                checked={settings.auto_update_cost_average !== false}
                onChange={(e) => setSettings({ ...settings, auto_update_cost_average: e.target.checked })}
                className="sr-only peer"
              />
              <div className="w-11 h-6 bg-muted peer-focus:outline-none rounded-full peer peer-checked:after:translate-x-full peer-checked:after:border-white after:content-[''] after:absolute after:top-[2px] after:right-[2px] after:bg-white after:border-gray-300 after:border after:rounded-full after:h-5 after:w-5 after:transition-all peer-checked:bg-primary"></div>
            </label>
          </div>
        </div>
      </div>
    </div>
  );
}
