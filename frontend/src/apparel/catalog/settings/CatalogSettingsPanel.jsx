import React, { useState, useEffect } from "react";
import { Save, Plus, Trash2, Palette, Ruler, Tag, Sparkles, Check } from "lucide-react";
import { apparelCatalogApi } from "../api/catalogClient";

export default function CatalogSettingsPanel() {
  const [settings, setSettings] = useState(null);
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [saveSuccess, setSaveSuccess] = useState(false);

  const [newColorName, setNewColorName] = useState("");
  const [newColorHex, setNewColorHex] = useState("#000000");

  const [newSeason, setNewSeason] = useState("");
  const [newMaterial, setNewMaterial] = useState("");

  useEffect(() => {
    async function load() {
      try {
        const data = await apparelCatalogApi.getSettings();
        setSettings(data);
      } catch (err) {
        console.error("Failed to load catalog settings", err);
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
      await apparelCatalogApi.updateSettings(settings);
      setSaveSuccess(true);
      setTimeout(() => setSaveSuccess(false), 3000);
    } catch (err) {
      alert("فشل حفظ الإعدادات: " + (err.response?.data?.message || err.message));
    } finally {
      setSaving(false);
    }
  };

  const addColor = () => {
    if (!newColorName.trim()) return;
    const colors = [...(settings.available_colors || [])];
    colors.push({ name: newColorName.trim(), hex: newColorHex });
    setSettings({ ...settings, available_colors: colors });
    setNewColorName("");
    setNewColorHex("#000000");
  };

  const removeColor = (idx) => {
    const colors = settings.available_colors.filter((_, i) => i !== idx);
    setSettings({ ...settings, available_colors: colors });
  };

  const addSeason = () => {
    if (!newSeason.trim()) return;
    const list = [...(settings.seasons || [])];
    if (!list.includes(newSeason.trim())) {
      list.push(newSeason.trim());
      setSettings({ ...settings, seasons: list });
    }
    setNewSeason("");
  };

  const removeSeason = (seasonName) => {
    const list = settings.seasons.filter((s) => s !== seasonName);
    setSettings({ ...settings, seasons: list });
  };

  const addMaterial = () => {
    if (!newMaterial.trim()) return;
    const list = [...(settings.materials || [])];
    if (!list.includes(newMaterial.trim())) {
      list.push(newMaterial.trim());
      setSettings({ ...settings, materials: list });
    }
    setNewMaterial("");
  };

  const removeMaterial = (materialName) => {
    const list = settings.materials.filter((m) => m !== materialName);
    setSettings({ ...settings, materials: list });
  };

  if (loading) {
    return (
      <div className="flex h-64 items-center justify-center" dir="rtl">
        <div className="text-sm text-muted-foreground animate-pulse">جاري تحميل إعدادات كتالوج الملابس...</div>
      </div>
    );
  }

  return (
    <div className="max-w-4xl mx-auto space-y-6 pb-12" dir="rtl">
      {/* رأس الصفحة */}
      <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-4 border-b border-border pb-5">
        <div>
          <h2 className="text-xl font-black text-foreground tracking-tight">إعدادات كتالوج الملابس (Apparel Catalog)</h2>
          <p className="text-xs text-muted-foreground mt-1">
            التحكم الكامل في معايير المقاسات، لوحات الألوان، خامات الأقمشة، والمواسم المعتمدة لقطاع الملابس.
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

      {/* صيغة الـ SKU والباركود */}
      <div className="rounded-2xl border border-border bg-card p-5 space-y-4">
        <div className="flex items-center gap-2.5 text-foreground font-bold text-sm">
          <Tag className="h-4 w-4 text-primary" />
          <span>توليد أكواد الأصناف (SKU & Barcode Formula)</span>
        </div>
        <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
          <div>
            <label className="text-xs font-semibold text-foreground mb-1 block">بادئة الكود (SKU Prefix)</label>
            <input
              type="text"
              value={settings.sku_prefix_format || "APP"}
              onChange={(e) => setSettings({ ...settings, sku_prefix_format: e.target.value.toUpperCase() })}
              className="w-full rounded-xl border border-border bg-background px-3.5 py-2 text-xs font-mono font-bold"
              placeholder="APP"
            />
          </div>
          <div>
            <label className="text-xs font-semibold text-foreground mb-1 block">الفاصل بين المقاس واللون</label>
            <input
              type="text"
              value={settings.sku_separator || "-"}
              onChange={(e) => setSettings({ ...settings, sku_separator: e.target.value })}
              className="w-full rounded-xl border border-border bg-background px-3.5 py-2 text-xs font-mono font-bold"
              placeholder="-"
            />
          </div>
        </div>
        <div className="rounded-lg bg-muted/30 p-3 text-xs text-muted-foreground flex items-center justify-between">
          <span>شكل الكود التلقائي:</span>
          <span className="font-mono font-bold text-primary">
            {settings.sku_prefix_format || "APP"}
            {settings.sku_separator || "-"}BLK{settings.sku_separator || "-"}L
          </span>
        </div>
      </div>

      {/* إدارة الألوان المعتمدة */}
      <div className="rounded-2xl border border-border bg-card p-5 space-y-4">
        <div className="flex items-center gap-2.5 text-foreground font-bold text-sm">
          <Palette className="h-4 w-4 text-primary" />
          <span>لوحة الألوان الأساسية للملابس</span>
        </div>
        <p className="text-xs text-muted-foreground">
          الألوان المتاحة عند إضافة أي منتج ملابس جديد لتوليد مصفوفة الألوان.
        </p>

        {/* إضافة لون جديد */}
        <div className="flex flex-wrap items-center gap-3 bg-muted/30 p-3 rounded-xl border border-border/60">
          <input
            type="text"
            placeholder="اسم اللون (مثلاً: زيتي غامق)"
            value={newColorName}
            onChange={(e) => setNewColorName(e.target.value)}
            className="flex-1 min-w-[160px] rounded-lg border border-border bg-background px-3 py-1.5 text-xs font-medium"
          />
          <div className="flex items-center gap-2 border border-border bg-background rounded-lg px-2.5 py-1">
            <span className="text-[11px] text-muted-foreground">كود اللون:</span>
            <input
              type="color"
              value={newColorHex}
              onChange={(e) => setNewColorHex(e.target.value)}
              className="h-6 w-6 cursor-pointer rounded border-0 bg-transparent p-0"
            />
            <span className="text-xs font-mono">{newColorHex}</span>
          </div>
          <button
            type="button"
            onClick={addColor}
            className="flex items-center gap-1.5 px-3.5 py-1.5 rounded-lg bg-primary text-primary-foreground text-xs font-bold hover:bg-primary/90"
          >
            <Plus className="h-3.5 w-3.5" />
            إضافة اللون
          </button>
        </div>

        {/* عرض قائمة الألوان */}
        <div className="grid grid-cols-2 sm:grid-cols-3 md:grid-cols-4 gap-2.5">
          {settings.available_colors?.map((col, idx) => (
            <div
              key={idx}
              className="flex items-center justify-between p-2.5 rounded-xl border border-border bg-background hover:border-primary/40 transition-all"
            >
              <div className="flex items-center gap-2.5 min-w-0">
                <span
                  className="h-4 w-4 rounded-full border border-black/20 shrink-0"
                  style={{ backgroundColor: col.hex }}
                />
                <span className="text-xs font-medium text-foreground truncate">{col.name}</span>
              </div>
              <button
                type="button"
                onClick={() => removeColor(idx)}
                className="text-muted-foreground hover:text-destructive p-1 rounded transition-colors"
              >
                <Trash2 className="h-3.5 w-3.5" />
              </button>
            </div>
          ))}
        </div>
      </div>

      {/* المواسم والخامات */}
      <div className="grid grid-cols-1 md:grid-cols-2 gap-6">
        {/* المواسم */}
        <div className="rounded-2xl border border-border bg-card p-5 space-y-4">
          <div className="flex items-center gap-2 text-foreground font-bold text-sm">
            <Sparkles className="h-4 w-4 text-primary" />
            <span>مواسم الأزياء (Seasons)</span>
          </div>
          <div className="flex gap-2">
            <input
              type="text"
              placeholder="موسم جديد (مثال: شتاء 2027)"
              value={newSeason}
              onChange={(e) => setNewSeason(e.target.value)}
              className="flex-1 rounded-lg border border-border bg-background px-3 py-1.5 text-xs font-medium"
            />
            <button
              type="button"
              onClick={addSeason}
              className="px-3 py-1.5 rounded-lg bg-secondary text-secondary-foreground text-xs font-bold hover:bg-secondary/80"
            >
              إضافة
            </button>
          </div>
          <div className="flex flex-wrap gap-2">
            {settings.seasons?.map((s) => (
              <span
                key={s}
                className="inline-flex items-center gap-1.5 px-3 py-1 rounded-lg border border-border bg-muted/40 text-xs font-medium text-foreground"
              >
                {s}
                <button
                  type="button"
                  onClick={() => removeSeason(s)}
                  className="text-muted-foreground hover:text-destructive"
                >
                  <Trash2 className="h-3 w-3" />
                </button>
              </span>
            ))}
          </div>
        </div>

        {/* خامات الأقمشة */}
        <div className="rounded-2xl border border-border bg-card p-5 space-y-4">
          <div className="flex items-center gap-2 text-foreground font-bold text-sm">
            <Ruler className="h-4 w-4 text-primary" />
            <span>خامات الأقمشة (Fabrics / Materials)</span>
          </div>
          <div className="flex gap-2">
            <input
              type="text"
              placeholder="خامة جديدة (مثال: بوبلين قطن)"
              value={newMaterial}
              onChange={(e) => setNewMaterial(e.target.value)}
              className="flex-1 rounded-lg border border-border bg-background px-3 py-1.5 text-xs font-medium"
            />
            <button
              type="button"
              onClick={addMaterial}
              className="px-3 py-1.5 rounded-lg bg-secondary text-secondary-foreground text-xs font-bold hover:bg-secondary/80"
            >
              إضافة
            </button>
          </div>
          <div className="flex flex-wrap gap-2">
            {settings.materials?.map((m) => (
              <span
                key={m}
                className="inline-flex items-center gap-1.5 px-3 py-1 rounded-lg border border-border bg-muted/40 text-xs font-medium text-foreground"
              >
                {m}
                <button
                  type="button"
                  onClick={() => removeMaterial(m)}
                  className="text-muted-foreground hover:text-destructive"
                >
                  <Trash2 className="h-3 w-3" />
                </button>
              </span>
            ))}
          </div>
        </div>
      </div>
    </div>
  );
}
