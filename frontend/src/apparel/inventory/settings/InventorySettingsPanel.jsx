import React, { useState, useEffect } from "react";
import { Save, AlertTriangle, ShieldCheck, Warehouse, Bell, Check } from "lucide-react";
import { apparelInventoryApi } from "../api/inventoryClient";

export default function InventorySettingsPanel() {
  const [settings, setSettings] = useState(null);
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [saveSuccess, setSaveSuccess] = useState(false);

  useEffect(() => {
    async function load() {
      try {
        const data = await apparelInventoryApi.getSettings();
        setSettings(data);
      } catch (err) {
        console.error("Failed to load inventory settings", err);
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
      await apparelInventoryApi.updateSettings(settings);
      setSaveSuccess(true);
      setTimeout(() => setSaveSuccess(false), 3000);
    } catch (err) {
      alert("فشل حفظ إعدادات المخزون: " + (err.response?.data?.message || err.message));
    } finally {
      setSaving(false);
    }
  };

  if (loading) {
    return (
      <div className="flex h-64 items-center justify-center" dir="rtl">
        <div className="text-xs text-muted-foreground animate-pulse">جاري تحميل إعدادات المخزون...</div>
      </div>
    );
  }

  return (
    <div className="max-w-4xl mx-auto space-y-6 pb-12" dir="rtl">
      {/* الترويسة */}
      <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-4 border-b border-border pb-5">
        <div>
          <h2 className="text-xl font-black text-foreground tracking-tight">إعدادات مخزون الملابس (Apparel Inventory)</h2>
          <p className="text-xs text-muted-foreground mt-1">
            سياسات تنبيهات نقص المقاسات، حظر البيع بالسالب، وإدارة المخازن التابعة للمحل.
          </p>
        </div>
        <button
          type="button"
          onClick={handleSave}
          disabled={saving}
          className="flex items-center justify-center gap-2 px-5 py-2.5 rounded-xl bg-primary text-primary-foreground text-xs font-bold hover:bg-primary/90 shadow-md transition-all disabled:opacity-50"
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

      {/* سياسات البيع والحد الأدنى للرصيد */}
      <div className="rounded-2xl border border-border bg-card p-5 space-y-5">
        <div className="flex items-center gap-2 text-foreground font-bold text-sm">
          <AlertTriangle className="h-4 w-4 text-primary" />
          <span>تنبيهات نقص المقاسات والأرصدة الحرجة</span>
        </div>

        <div className="space-y-4">
          <div className="flex items-center justify-between p-4 rounded-xl border border-border/80 bg-muted/20">
            <div>
              <div className="text-xs font-bold text-foreground">الحد الأدنى لتنبيه نقص المقاس</div>
              <p className="text-[11px] text-muted-foreground mt-0.5">
                عند وصول رصيد أي مقاس ولون إلى هذا العدد أو أقل، يظهر تنبيه فوري في الكاشير وقائمة المخزون.
              </p>
            </div>
            <div className="flex items-center gap-2">
              <input
                type="number"
                min="0"
                max="50"
                value={settings.low_stock_threshold_per_size || 2}
                onChange={(e) =>
                  setSettings({
                    ...settings,
                    low_stock_threshold_per_size: Math.max(0, parseInt(e.target.value) || 0),
                  })
                }
                className="w-20 rounded-lg border border-border bg-background px-3 py-1.5 text-xs font-bold text-center"
              />
              <span className="text-xs font-semibold text-muted-foreground">قطعة</span>
            </div>
          </div>

          <div className="flex items-center justify-between p-4 rounded-xl border border-border/80 bg-muted/20">
            <div>
              <div className="text-xs font-bold text-foreground">السماح بالبيع بالسالب (Negative Stock)</div>
              <p className="text-[11px] text-muted-foreground mt-0.5">
                السماح للكاشير بإتمام بيع قطعة ملابس حتى لو كان رصيد المقاس المسجل في النظام صفراً (مفيد عند تأخر الجرد).
              </p>
            </div>
            <label className="relative inline-flex items-center cursor-pointer">
              <input
                type="checkbox"
                checked={settings.allow_negative_stock || false}
                onChange={(e) => setSettings({ ...settings, allow_negative_stock: e.target.checked })}
                className="sr-only peer"
              />
              <div className="w-11 h-6 bg-muted peer-focus:outline-none rounded-full peer peer-checked:after:translate-x-full peer-checked:after:border-white after:content-[''] after:absolute after:top-[2px] after:right-[2px] after:bg-white after:border-gray-300 after:border after:rounded-full after:h-5 after:w-5 after:transition-all peer-checked:bg-primary"></div>
            </label>
          </div>

          <div className="flex items-center justify-between p-4 rounded-xl border border-border/80 bg-muted/20">
            <div>
              <div className="text-xs font-bold text-foreground">عزل المرتجعات المعيبة تلقائياً (Quarantine)</div>
              <p className="text-[11px] text-muted-foreground mt-0.5">
                أي قطعة ملابس يسترجعها العميل بسبب عيب صناعة أو تلف تُنقل مباشرة لقسم الحجز ولا تتاح للبيع.
              </p>
            </div>
            <label className="relative inline-flex items-center cursor-pointer">
              <input
                type="checkbox"
                checked={settings.auto_quarantine_damaged_returns !== false}
                onChange={(e) =>
                  setSettings({ ...settings, auto_quarantine_damaged_returns: e.target.checked })
                }
                className="sr-only peer"
              />
              <div className="w-11 h-6 bg-muted peer-focus:outline-none rounded-full peer peer-checked:after:translate-x-full peer-checked:after:border-white after:content-[''] after:absolute after:top-[2px] after:right-[2px] after:bg-white after:border-gray-300 after:border after:rounded-full after:h-5 after:w-5 after:transition-all peer-checked:bg-primary"></div>
            </label>
          </div>
        </div>
      </div>

      {/* المخزن الافتراضي للاستلام */}
      <div className="rounded-2xl border border-border bg-card p-5 space-y-4">
        <div className="flex items-center gap-2 text-foreground font-bold text-sm">
          <Warehouse className="h-4 w-4 text-primary" />
          <span>المخزن الرئيسي لاستلام فواتير المشتريات</span>
        </div>
        <p className="text-xs text-muted-foreground">
          المخزن الذي تودع فيه شحنات الملابس الواردة من المصانع والموردين افتراضياً.
        </p>
        <div className="max-w-md">
          <input
            type="text"
            value={settings.default_warehouse_code || "WH-MAIN"}
            onChange={(e) => setSettings({ ...settings, default_warehouse_code: e.target.value })}
            className="w-full rounded-xl border border-border bg-background px-3.5 py-2 text-xs font-mono font-bold"
            placeholder="WH-MAIN"
          />
        </div>
      </div>
    </div>
  );
}
