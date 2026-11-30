import React, { useState, useEffect } from "react";
import { useNavigate, Link } from "react-router-dom";
import { ArrowRight, Save, Shirt, Sparkles, Tag } from "lucide-react";
import { apparelCatalogApi } from "../api/catalogClient";
import SizeColorMatrix from "../components/SizeColorMatrix";

export default function ProductCreatePage() {
  const navigate = useNavigate();

  const [title, setTitle] = useState("");
  const [basePrice, setBasePrice] = useState("");
  const [season, setSeason] = useState("صيف 2026");
  const [material, setMaterial] = useState("قطن 100%");
  const [fit, setFit] = useState("Regular Fit");
  const [description, setDescription] = useState("");
  const [skuPrefix, setSkuPrefix] = useState("");

  const [settings, setSettings] = useState(null);
  const [selectedSizes, setSelectedSizes] = useState(["S", "M", "L", "XL"]);
  const [selectedColors, setSelectedColors] = useState(["أسود", "أبيض", "كحلي"]);

  const [saving, setSaving] = useState(false);
  const [error, setError] = useState(null);

  useEffect(() => {
    async function fetchSettings() {
      try {
        const data = await apparelCatalogApi.getSettings();
        setSettings(data);
        if (data.seasons?.length) setSeason(data.seasons[0]);
        if (data.materials?.length) setMaterial(data.materials[0]);
      } catch (err) {
        console.error("Failed to load settings", err);
      }
    }
    fetchSettings();
  }, []);

  const handleTitleChange = (val) => {
    setTitle(val);
    if (!skuPrefix || skuPrefix.length <= 4) {
      const generated = val.trim().slice(0, 3).toUpperCase();
      if (generated) setSkuPrefix(generated);
    }
  };

  const handleSubmit = async (e) => {
    e.preventDefault();
    if (!title.trim()) {
      setError("يرجى إدخال اسم الموديل");
      return;
    }
    if (!basePrice || parseFloat(basePrice) <= 0) {
      setError("يرجى إدخال سعر بيع صحيح");
      return;
    }

    setSaving(true);
    setError(null);
    try {
      const res = await apparelCatalogApi.createProduct({
        title: title.trim(),
        base_price: parseFloat(basePrice),
        season,
        material,
        fit,
        description,
        sizes: selectedSizes,
        colors: selectedColors,
        sku_prefix: skuPrefix || "APP",
      });
      navigate(`/apparel/catalog/${res.id}`);
    } catch (err) {
      setError(err.response?.data?.detail || err.message || "فشل إنشاء الموديل");
    } finally {
      setSaving(false);
    }
  };

  return (
    <div className="max-w-4xl mx-auto space-y-6 pb-12" dir="rtl">
      {/* الترويسة */}
      <div className="flex items-center justify-between border-b border-border pb-4">
        <div className="flex items-center gap-3">
          <Link
            to="/apparel/catalog"
            className="p-2 rounded-xl border border-border bg-card text-muted-foreground hover:bg-muted"
          >
            <ArrowRight className="h-4 w-4" />
          </Link>
          <div>
            <h1 className="text-xl font-black text-foreground tracking-tight">إضافة موديل ملابس جديد</h1>
            <p className="text-xs text-muted-foreground mt-0.5">
              أدخل بيانات القطعة وحدد المقاسات والألوان لتوليد المصفوفة تلقائياً.
            </p>
          </div>
        </div>

        <button
          type="button"
          onClick={handleSubmit}
          disabled={saving}
          className="flex items-center gap-2 px-5 py-2.5 rounded-xl bg-primary text-primary-foreground text-xs font-bold hover:bg-primary/90 shadow-md transition-all disabled:opacity-50"
        >
          <Save className="h-4 w-4" />
          {saving ? "جاري الحفظ..." : "حفظ الموديل والمصفوفة"}
        </button>
      </div>

      {error && (
        <div className="rounded-xl border border-destructive/20 bg-destructive/10 p-3 text-xs font-semibold text-destructive">
          {error}
        </div>
      )}

      {/* بيانات المنتج الأساسية */}
      <div className="rounded-2xl border border-border bg-card p-6 space-y-5">
        <h2 className="text-sm font-bold text-foreground">بيانات الموديل الأساسية</h2>

        <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
          <div className="sm:col-span-2">
            <label className="text-xs font-semibold text-foreground mb-1 block">
              اسم الموديل / القطعة <span className="text-primary">*</span>
            </label>
            <input
              type="text"
              placeholder="مثال: تيشرت بولو قطن رجالي صيفي"
              value={title}
              onChange={(e) => handleTitleChange(e.target.value)}
              className="w-full rounded-xl border border-border bg-background px-3.5 py-2.5 text-xs font-medium focus:ring-2 focus:ring-primary/20"
              required
            />
          </div>

          <div>
            <label className="text-xs font-semibold text-foreground mb-1 block">
              سعر البيع الأساسي (ج.م) <span className="text-primary">*</span>
            </label>
            <input
              type="number"
              step="0.5"
              min="1"
              placeholder="0.00"
              value={basePrice}
              onChange={(e) => setBasePrice(e.target.value)}
              className="w-full rounded-xl border border-border bg-background px-3.5 py-2.5 text-xs font-bold focus:ring-2 focus:ring-primary/20"
              required
            />
          </div>

          <div>
            <label className="text-xs font-semibold text-foreground mb-1 block">
              بادئة الكود (SKU Prefix)
            </label>
            <input
              type="text"
              placeholder="POLO"
              value={skuPrefix}
              onChange={(e) => setSkuPrefix(e.target.value.toUpperCase())}
              className="w-full rounded-xl border border-border bg-background px-3.5 py-2.5 text-xs font-mono font-bold"
            />
          </div>

          <div>
            <label className="text-xs font-semibold text-foreground mb-1 block">الموسم</label>
            <select
              value={season}
              onChange={(e) => setSeason(e.target.value)}
              className="w-full rounded-xl border border-border bg-background px-3 py-2.5 text-xs font-medium"
            >
              {settings?.seasons?.map((s) => (
                <option key={s} value={s}>
                  {s}
                </option>
              )) || (
                <>
                  <option value="صيف 2026">صيف 2026</option>
                  <option value="شتاء 2026">شتاء 2026</option>
                  <option value="تصفيات">تصفيات</option>
                </>
              )}
            </select>
          </div>

          <div>
            <label className="text-xs font-semibold text-foreground mb-1 block">خامة القماش</label>
            <select
              value={material}
              onChange={(e) => setMaterial(e.target.value)}
              className="w-full rounded-xl border border-border bg-background px-3 py-2.5 text-xs font-medium"
            >
              {settings?.materials?.map((m) => (
                <option key={m} value={m}>
                  {m}
                </option>
              )) || (
                <>
                  <option value="قطن 100%">قطن 100%</option>
                  <option value="كتان">كتان</option>
                  <option value="جينز / دنيم">جينز / دنيم</option>
                  <option value="بوليستر">بوليستر</option>
                </>
              )}
            </select>
          </div>

          <div>
            <label className="text-xs font-semibold text-foreground mb-1 block">القصة (Fit)</label>
            <select
              value={fit}
              onChange={(e) => setFit(e.target.value)}
              className="w-full rounded-xl border border-border bg-background px-3 py-2.5 text-xs font-medium"
            >
              <option value="Regular Fit">Regular Fit (عادي قياسي)</option>
              <option value="Slim Fit">Slim Fit (ضيق)</option>
              <option value="Oversized">Oversized (واسع عصري)</option>
              <option value="Relaxed">Relaxed (مريح)</option>
            </select>
          </div>

          <div className="sm:col-span-2">
            <label className="text-xs font-semibold text-foreground mb-1 block">وصف وتفاصيل القطعة</label>
            <textarea
              rows={2}
              placeholder="تفاصيل إضافية عن نوع القماش، الغسيل، ومميزات القطعة..."
              value={description}
              onChange={(e) => setDescription(e.target.value)}
              className="w-full rounded-xl border border-border bg-background px-3.5 py-2 text-xs font-medium"
            />
          </div>
        </div>
      </div>

      {/* مصفوفة المقاسات والألوان */}
      <SizeColorMatrix
        availableSizes={settings?.available_size_sets?.alpha || ["XS", "S", "M", "L", "XL", "XXL", "3XL"]}
        availableColors={settings?.available_colors || []}
        selectedSizes={selectedSizes}
        setSelectedSizes={setSelectedSizes}
        selectedColors={selectedColors}
        setSelectedColors={setSelectedColors}
        skuPrefix={skuPrefix || "APP"}
        basePrice={parseFloat(basePrice) || 0}
      />
    </div>
  );
}
