import React, { useState, useEffect } from "react";
import { Link } from "react-router-dom";
import {
  Plus,
  Search,
  Filter,
  Shirt,
  Printer,
  Boxes,
  Tag,
  Sparkles,
  Settings,
  ChevronLeft,
} from "lucide-react";
import { apparelCatalogApi } from "../api/catalogClient";
import BarcodeGenerator from "../components/BarcodeGenerator";

export default function CatalogListPage() {
  const [products, setProducts] = useState([]);
  const [loading, setLoading] = useState(true);
  const [search, setSearch] = useState("");
  const [seasonFilter, setSeasonFilter] = useState("");
  const [materialFilter, setMaterialFilter] = useState("");

  const [barcodeModalProduct, setBarcodeModalProduct] = useState(null);

  const loadProducts = async () => {
    setLoading(true);
    try {
      const data = await apparelCatalogApi.listProducts({
        q: search,
        season: seasonFilter || undefined,
        material: materialFilter || undefined,
      });
      setProducts(data.items || []);
    } catch (err) {
      console.error("Failed to load products", err);
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    loadProducts();
  }, [seasonFilter, materialFilter]);

  const handleSearchSubmit = (e) => {
    e.preventDefault();
    loadProducts();
  };

  return (
    <div className="space-y-6 pb-12" dir="rtl">
      {/* شريط الإجراءات والترويسة */}
      <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-4 border-b border-border pb-5">
        <div>
          <div className="flex items-center gap-2">
            <h1 className="text-xl font-black text-foreground tracking-tight">كتالوج الملابس (Apparel Catalog)</h1>
            <span className="rounded-full bg-primary/10 px-2.5 py-0.5 text-[11px] font-bold text-primary">
              {products.length} موديل
            </span>
          </div>
          <p className="text-xs text-muted-foreground mt-1">
            إدارة موديلات الملابس، مصفوفات المقاسات والألوان، وتوليد وطباعة الباركودات.
          </p>
        </div>

        <div className="flex items-center gap-2.5">
          <Link
            to="/apparel/catalog/settings"
            className="flex items-center gap-1.5 px-3 py-2 rounded-xl border border-border bg-card text-xs font-semibold text-foreground hover:bg-muted transition-colors"
          >
            <Settings className="h-4 w-4 text-muted-foreground" />
            إعدادات الكتالوج
          </Link>
          <Link
            to="/apparel/catalog/new"
            className="flex items-center gap-2 px-4 py-2 rounded-xl bg-primary text-primary-foreground text-xs font-bold hover:bg-primary/90 shadow-md transition-all"
          >
            <Plus className="h-4 w-4" />
            إضافة موديل ملابس
          </Link>
        </div>
      </div>

      {/* شريط البحث والفلاتر */}
      <div className="grid grid-cols-1 sm:grid-cols-12 gap-3">
        <form onSubmit={handleSearchSubmit} className="sm:col-span-6 relative">
          <Search className="absolute right-3.5 top-1/2 -translate-y-1/2 h-4 w-4 text-muted-foreground" />
          <input
            type="text"
            placeholder="البحث باسم الموديل، كود الصنف (SKU)، أو الباركود..."
            value={search}
            onChange={(e) => setSearch(e.target.value)}
            className="w-full rounded-xl border border-border bg-card pr-10 pl-20 py-2.5 text-xs font-medium placeholder:text-muted-foreground focus:outline-none focus:ring-2 focus:ring-primary/20"
          />
          <button
            type="submit"
            className="absolute left-2 top-1/2 -translate-y-1/2 px-3 py-1 bg-muted hover:bg-muted/80 rounded-lg text-xs font-semibold"
          >
            بحث
          </button>
        </form>

        <div className="sm:col-span-3">
          <select
            value={seasonFilter}
            onChange={(e) => setSeasonFilter(e.target.value)}
            className="w-full rounded-xl border border-border bg-card px-3 py-2.5 text-xs font-medium focus:outline-none"
          >
            <option value="">كل المواسم</option>
            <option value="صيف 2026">صيف 2026</option>
            <option value="شتاء 2026">شتاء 2026</option>
            <option value="ربيع/خريف 2026">ربيع/خريف 2026</option>
            <option value="تصفيات">تصفيات</option>
          </select>
        </div>

        <div className="sm:col-span-3">
          <select
            value={materialFilter}
            onChange={(e) => setMaterialFilter(e.target.value)}
            className="w-full rounded-xl border border-border bg-card px-3 py-2.5 text-xs font-medium focus:outline-none"
          >
            <option value="">كل الخامات</option>
            <option value="قطن 100%">قطن 100%</option>
            <option value="كتان">كتان</option>
            <option value="جينز / دنيم">جينز / دنيم</option>
            <option value="بوليستر">بوليستر</option>
            <option value="صوف">صوف</option>
          </select>
        </div>
      </div>

      {/* قائمة المنتجات */}
      {loading ? (
        <div className="flex h-64 items-center justify-center">
          <div className="text-xs text-muted-foreground animate-pulse">جاري تحميل كتالوج الملابس...</div>
        </div>
      ) : products.length === 0 ? (
        <div className="rounded-2xl border border-dashed border-border p-12 text-center bg-card">
          <Shirt className="h-10 w-10 text-muted-foreground mx-auto mb-3 opacity-40" />
          <h3 className="text-sm font-bold text-foreground">لا توجد موديلات تطابق البحث</h3>
          <p className="text-xs text-muted-foreground mt-1 max-w-sm mx-auto">
            يمكنك إضافة موديل جديد وتوليد مقاساته وألوانه تلقائياً أو تعديل فلاتر البحث.
          </p>
          <Link
            to="/apparel/catalog/new"
            className="inline-flex items-center gap-1.5 mt-4 px-4 py-2 rounded-xl bg-primary text-primary-foreground text-xs font-bold"
          >
            <Plus className="h-3.5 w-3.5" />
            إضافة أول موديل ملابس
          </Link>
        </div>
      ) : (
        <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-4">
          {products.map((item) => (
            <div
              key={item.id}
              className="group rounded-2xl border border-border bg-card p-5 hover:border-primary/50 transition-all flex flex-col justify-between shadow-sm hover:shadow"
            >
              <div className="space-y-3">
                <div className="flex items-start justify-between gap-2">
                  <div className="min-w-0">
                    <span className="text-[10px] font-bold text-primary uppercase tracking-wider">
                      {item.category_name}
                    </span>
                    <h3 className="text-sm font-bold text-foreground truncate mt-0.5 group-hover:text-primary transition-colors">
                      {item.title}
                    </h3>
                  </div>
                  <span className="text-xs font-black text-foreground shrink-0 bg-muted/60 px-2.5 py-1 rounded-lg">
                    {Number(item.base_price).toFixed(2)} ج.م
                  </span>
                </div>

                {/* تفاصيل الخامة والموسم */}
                <div className="flex flex-wrap gap-1.5 text-[11px] text-muted-foreground">
                  {item.season && (
                    <span className="inline-flex items-center gap-1 bg-muted/40 px-2 py-0.5 rounded border border-border/40">
                      <Sparkles className="h-3 w-3 text-amber-500" />
                      {item.season}
                    </span>
                  )}
                  {item.material && (
                    <span className="inline-flex items-center gap-1 bg-muted/40 px-2 py-0.5 rounded border border-border/40">
                      <Shirt className="h-3 w-3 text-blue-500" />
                      {item.material}
                    </span>
                  )}
                </div>

                {/* المقاسات والألوان */}
                <div className="space-y-1.5 pt-1 border-t border-border/40">
                  <div className="flex items-center justify-between text-[11px]">
                    <span className="text-muted-foreground">المقاسات المتاحة:</span>
                    <span className="font-bold text-foreground">
                      {item.sizes?.length ? item.sizes.join(", ") : "—"}
                    </span>
                  </div>
                  <div className="flex items-center justify-between text-[11px]">
                    <span className="text-muted-foreground">الألوان:</span>
                    <span className="font-medium text-foreground">
                      {item.colors?.length ? item.colors.join(" • ") : "—"}
                    </span>
                  </div>
                </div>
              </div>

              {/* ذيل الكارت: الرصيد والإجراءات */}
              <div className="flex items-center justify-between pt-4 mt-4 border-t border-border/60">
                <div className="flex items-center gap-1.5 text-xs">
                  <Boxes className="h-3.5 w-3.5 text-muted-foreground" />
                  <span className="text-muted-foreground">الرصيد:</span>
                  <span className={`font-bold ${item.total_stock > 0 ? "text-emerald-600" : "text-rose-500"}`}>
                    {item.total_stock} قطعة
                  </span>
                </div>

                <div className="flex items-center gap-1.5">
                  <button
                    type="button"
                    onClick={() => setBarcodeModalProduct(item)}
                    title="طباعة باركودات"
                    className="p-1.5 rounded-lg border border-border text-muted-foreground hover:bg-muted hover:text-foreground"
                  >
                    <Printer className="h-3.5 w-3.5" />
                  </button>
                  <Link
                    to={`/apparel/catalog/${item.id}`}
                    className="flex items-center gap-1 text-xs font-bold text-primary hover:underline px-2 py-1 rounded"
                  >
                    التفاصيل
                    <ChevronLeft className="h-3.5 w-3.5" />
                  </Link>
                </div>
              </div>
            </div>
          ))}
        </div>
      )}

      {/* نافذة طباعة الباركودات المنبثقة */}
      {barcodeModalProduct && (
        <BarcodeGenerator
          productId={barcodeModalProduct.id}
          productTitle={barcodeModalProduct.title}
          variants={barcodeModalProduct.sizes || []}
          onClose={() => setBarcodeModalProduct(null)}
        />
      )}
    </div>
  );
}
