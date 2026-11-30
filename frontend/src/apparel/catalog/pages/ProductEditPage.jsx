import React, { useState, useEffect } from "react";
import { useParams, Link, useNavigate } from "react-router-dom";
import {
  ArrowRight,
  Printer,
  Trash2,
  Save,
  Shirt,
  Sparkles,
  Boxes,
  Tag,
  Check,
  Plus,
} from "lucide-react";
import { apparelCatalogApi } from "../api/catalogClient";
import BarcodeGenerator from "../components/BarcodeGenerator";

export default function ProductEditPage() {
  const { productId } = useParams();
  const navigate = useNavigate();

  const [product, setProduct] = useState(null);
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [savedSuccess, setSavedSuccess] = useState(false);

  const [title, setTitle] = useState("");
  const [season, setSeason] = useState("");
  const [material, setMaterial] = useState("");
  const [description, setDescription] = useState("");

  const [barcodeModalOpen, setBarcodeModalOpen] = useState(false);

  const loadProduct = async () => {
    setLoading(true);
    try {
      const data = await apparelCatalogApi.getProductDetail(productId);
      setProduct(data);
      setTitle(data.title || "");
      setSeason(data.season || "");
      setMaterial(data.material || "");
      setDescription(data.description || "");
    } catch (err) {
      console.error("Failed to load product", err);
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    loadProduct();
  }, [productId]);

  const handleSave = async (e) => {
    e.preventDefault();
    setSaving(true);
    setSavedSuccess(false);
    try {
      await apparelCatalogApi.updateProduct(productId, {
        title,
        season,
        material,
        description,
      });
      setSavedSuccess(true);
      setTimeout(() => setSavedSuccess(false), 3000);
    } catch (err) {
      alert("فشل تحديث بيانات الموديل: " + (err.response?.data?.message || err.message));
    } finally {
      setSaving(false);
    }
  };

  const handleArchive = async () => {
    if (!window.confirm("هل أنت متأكد من أرشفة هذا الموديل؟")) return;
    try {
      await apparelCatalogApi.archiveProduct(productId);
      navigate("/apparel/catalog");
    } catch (err) {
      alert("فشل أرشفة الموديل");
    }
  };

  if (loading) {
    return (
      <div className="flex h-64 items-center justify-center" dir="rtl">
        <div className="text-xs text-muted-foreground animate-pulse">جاري تحميل بيانات الموديل...</div>
      </div>
    );
  }

  if (!product) {
    return (
      <div className="text-center py-12" dir="rtl">
        <h3 className="text-sm font-bold text-foreground">الموديل غير موجود</h3>
        <Link to="/apparel/catalog" className="text-xs text-primary underline mt-2 block">
          العودة للكتالوج
        </Link>
      </div>
    );
  }

  const totalStock = product.variants?.reduce((sum, v) => sum + (v.stock_quantity || 0), 0) || 0;

  return (
    <div className="max-w-5xl mx-auto space-y-6 pb-12" dir="rtl">
      {/* الترويسة وأزرار الإجراءات */}
      <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-4 border-b border-border pb-4">
        <div className="flex items-center gap-3">
          <Link
            to="/apparel/catalog"
            className="p-2 rounded-xl border border-border bg-card text-muted-foreground hover:bg-muted"
          >
            <ArrowRight className="h-4 w-4" />
          </Link>
          <div>
            <h1 className="text-xl font-black text-foreground tracking-tight">{product.title}</h1>
            <div className="flex items-center gap-3 text-xs text-muted-foreground mt-0.5">
              <span>الفئة: {product.category_name || "ملابس"}</span>
              <span>•</span>
              <span className="font-bold text-emerald-600">إجمالي الرصيد: {totalStock} قطعة</span>
            </div>
          </div>
        </div>

        <div className="flex items-center gap-2">
          <button
            type="button"
            onClick={() => setBarcodeModalOpen(true)}
            className="flex items-center gap-1.5 px-3.5 py-2 rounded-xl border border-border bg-card text-xs font-semibold text-foreground hover:bg-muted transition-colors"
          >
            <Printer className="h-4 w-4 text-primary" />
            طباعة الباركودات
          </button>
          <button
            type="button"
            onClick={handleArchive}
            className="p-2 rounded-xl border border-destructive/20 text-destructive hover:bg-destructive/10"
            title="أرشفة الموديل"
          >
            <Trash2 className="h-4 w-4" />
          </button>
        </div>
      </div>

      {/* نموذج تعديل البيانات الأساسية */}
      <form onSubmit={handleSave} className="rounded-2xl border border-border bg-card p-5 space-y-4">
        <div className="flex items-center justify-between">
          <h2 className="text-sm font-bold text-foreground">بيانات القطعة والموسم</h2>
          <button
            type="submit"
            disabled={saving}
            className="flex items-center gap-1.5 px-4 py-1.5 rounded-lg bg-primary text-primary-foreground text-xs font-bold hover:bg-primary/90 transition-all disabled:opacity-50"
          >
            {savedSuccess ? (
              <>
                <Check className="h-3.5 w-3.5" />
                تم التحديث
              </>
            ) : (
              <>
                <Save className="h-3.5 w-3.5" />
                حفظ التعديلات
              </>
            )}
          </button>
        </div>

        <div className="grid grid-cols-1 sm:grid-cols-3 gap-3">
          <div className="sm:col-span-3">
            <label className="text-xs font-semibold text-foreground mb-1 block">اسم الموديل</label>
            <input
              type="text"
              value={title}
              onChange={(e) => setTitle(e.target.value)}
              className="w-full rounded-xl border border-border bg-background px-3 py-2 text-xs font-medium"
            />
          </div>
          <div>
            <label className="text-xs font-semibold text-foreground mb-1 block">الموسم</label>
            <input
              type="text"
              value={season}
              onChange={(e) => setSeason(e.target.value)}
              className="w-full rounded-xl border border-border bg-background px-3 py-2 text-xs font-medium"
            />
          </div>
          <div>
            <label className="text-xs font-semibold text-foreground mb-1 block">خامة القماش</label>
            <input
              type="text"
              value={material}
              onChange={(e) => setMaterial(e.target.value)}
              className="w-full rounded-xl border border-border bg-background px-3 py-2 text-xs font-medium"
            />
          </div>
          <div>
            <label className="text-xs font-semibold text-foreground mb-1 block">الوصف</label>
            <input
              type="text"
              value={description}
              onChange={(e) => setDescription(e.target.value)}
              className="w-full rounded-xl border border-border bg-background px-3 py-2 text-xs font-medium"
            />
          </div>
        </div>
      </form>

      {/* جدول متغيرات المقاس واللون */}
      <div className="rounded-2xl border border-border bg-card overflow-hidden">
        <div className="p-4 border-b border-border flex items-center justify-between">
          <div>
            <h3 className="text-sm font-bold text-foreground">
              مصفوفة المتغيرات ({product.variants?.length || 0} مقاس ولون)
            </h3>
            <p className="text-xs text-muted-foreground mt-0.5">
              بيانات كل مقاس ولون وكود الصنف والباركود ورصيد المخزون الفعلي.
            </p>
          </div>
        </div>

        <div className="overflow-x-auto">
          <table className="w-full text-right text-xs">
            <thead className="bg-muted/40 text-muted-foreground font-semibold border-b border-border">
              <tr>
                <th className="py-2.5 px-4">المقاس</th>
                <th className="py-2.5 px-4">اللون</th>
                <th className="py-2.5 px-4">كود الصنف (SKU)</th>
                <th className="py-2.5 px-4">السعر</th>
                <th className="py-2.5 px-4">الرصيد الفعلي</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-border">
              {product.variants?.map((v) => (
                <tr key={v.id} className="hover:bg-muted/20 transition-colors">
                  <td className="py-3 px-4 font-bold text-foreground">{v.size || "—"}</td>
                  <td className="py-3 px-4 font-medium text-foreground">{v.color || "—"}</td>
                  <td className="py-3 px-4 font-mono text-[11px] text-primary">{v.sku || "—"}</td>
                  <td className="py-3 px-4 font-bold text-foreground">{Number(v.price).toFixed(2)} ج.م</td>
                  <td className="py-3 px-4">
                    <span
                      className={`inline-block px-2 py-0.5 rounded-full font-bold text-[11px] ${
                        v.stock_quantity > 0
                          ? "bg-emerald-500/10 text-emerald-600"
                          : "bg-rose-500/10 text-rose-600"
                      }`}
                    >
                      {v.stock_quantity} قطعة
                    </span>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </div>

      {barcodeModalOpen && (
        <BarcodeGenerator
          productId={product.id}
          productTitle={product.title}
          variants={product.variants || []}
          onClose={() => setBarcodeModalOpen(false)}
        />
      )}
    </div>
  );
}
