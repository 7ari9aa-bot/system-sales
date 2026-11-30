import React, { useState, useEffect } from "react";
import { Save, RefreshCw, Truck, RotateCcw, Check, Clock } from "lucide-react";
import { apparelOrdersApi } from "../api/ordersClient";

export default function OrdersSettingsPanel() {
  const [settings, setSettings] = useState(null);
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [saveSuccess, setSaveSuccess] = useState(false);

  useEffect(() => {
    async function load() {
      try {
        const data = await apparelOrdersApi.getSettings();
        setSettings(data);
      } catch (err) {
        console.error("Failed to load orders settings", err);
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
      await apparelOrdersApi.updateSettings(settings);
      setSaveSuccess(true);
      setTimeout(() => setSaveSuccess(false), 3000);
    } catch (err) {
      alert("فشل حفظ إعدادات الطلبات: " + (err.response?.data?.message || err.message));
    } finally {
      setSaving(false);
    }
  };

  if (loading) {
    return (
      <div className="flex h-64 items-center justify-center" dir="rtl">
        <div className="text-xs text-muted-foreground animate-pulse">جاري تحميل إعدادات الطلبات...</div>
      </div>
    );
  }

  return (
    <div className="max-w-4xl mx-auto space-y-6 pb-12" dir="rtl">
      {/* الترويسة */}
      <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-4 border-b border-border pb-5">
        <div>
          <h2 className="text-xl font-black text-foreground tracking-tight">إعدادات طلبات وشحن الملابس (Apparel Orders)</h2>
          <p className="text-xs text-muted-foreground mt-1">
            سياسات الاستبدال والاسترجاع للمقاسات، مصاريف الشحن الإقليمية، وقواعد حجز المقاسات.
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

      {/* سياسات الاستبدال والاسترجاع */}
      <div className="rounded-2xl border border-border bg-card p-5 space-y-4">
        <div className="flex items-center gap-2 text-foreground font-bold text-sm">
          <RotateCcw className="h-4 w-4 text-primary" />
          <span>سياسة استبدال المقاسات والمرتجعات</span>
        </div>

        <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
          <div>
            <label className="text-xs font-semibold text-foreground mb-1 block">مهلة الاستبدال والاسترجاع (بالأيام)</label>
            <input
              type="number"
              min="1"
              max="60"
              value={settings.exchange_window_days || 14}
              onChange={(e) =>
                setSettings({ ...settings, exchange_window_days: parseInt(e.target.value) || 14 })
              }
              className="w-full rounded-xl border border-border bg-background px-3.5 py-2 text-xs font-bold"
            />
          </div>

          <div className="flex items-center justify-between p-3.5 rounded-xl border border-border/80 bg-muted/20">
            <div>
              <div className="text-xs font-bold text-foreground">اشتراط وجود تكت الملابس (Tags Attached)</div>
              <p className="text-[11px] text-muted-foreground mt-0.5">
                رفض الاستبدال أو الاسترجاع إذا تم نزع تكت الملابس الأصلي.
              </p>
            </div>
            <label className="relative inline-flex items-center cursor-pointer">
              <input
                type="checkbox"
                checked={!settings.allow_exchanges_without_tag}
                onChange={(e) =>
                  setSettings({ ...settings, allow_exchanges_without_tag: !e.target.checked })
                }
                className="sr-only peer"
              />
              <div className="w-11 h-6 bg-muted peer-focus:outline-none rounded-full peer peer-checked:after:translate-x-full peer-checked:after:border-white after:content-[''] after:absolute after:top-[2px] after:right-[2px] after:bg-white after:border-gray-300 after:border after:rounded-full after:h-5 after:w-5 after:transition-all peer-checked:bg-primary"></div>
            </label>
          </div>
        </div>
      </div>

      {/* مصاريف الشحن والتوصيل */}
      <div className="rounded-2xl border border-border bg-card p-5 space-y-4">
        <div className="flex items-center gap-2 text-foreground font-bold text-sm">
          <Truck className="h-4 w-4 text-primary" />
          <span>تسعير الشحن والتوصيل لمحافظات مصر</span>
        </div>

        <div className="grid grid-cols-1 sm:grid-cols-3 gap-4">
          <div>
            <label className="text-xs font-semibold text-foreground mb-1 block">القاهرة والجيزة (ج.م)</label>
            <input
              type="number"
              min="0"
              step="5"
              value={settings.cairo_giza_shipping_fee || 40}
              onChange={(e) =>
                setSettings({ ...settings, cairo_giza_shipping_fee: parseFloat(e.target.value) || 0 })
              }
              className="w-full rounded-xl border border-border bg-background px-3.5 py-2 text-xs font-bold"
            />
          </div>
          <div>
            <label className="text-xs font-semibold text-foreground mb-1 block">باقي المحافظات (ج.م)</label>
            <input
              type="number"
              min="0"
              step="5"
              value={settings.provinces_shipping_fee || 65}
              onChange={(e) =>
                setSettings({ ...settings, provinces_shipping_fee: parseFloat(e.target.value) || 0 })
              }
              className="w-full rounded-xl border border-border bg-background px-3.5 py-2 text-xs font-bold"
            />
          </div>
          <div>
            <label className="text-xs font-semibold text-foreground mb-1 block">سعر الشحن الافتراضي (ج.م)</label>
            <input
              type="number"
              min="0"
              step="5"
              value={settings.default_shipping_fee || 50}
              onChange={(e) =>
                setSettings({ ...settings, default_shipping_fee: parseFloat(e.target.value) || 0 })
              }
              className="w-full rounded-xl border border-border bg-background px-3.5 py-2 text-xs font-bold"
            />
          </div>
        </div>
      </div>
    </div>
  );
}
