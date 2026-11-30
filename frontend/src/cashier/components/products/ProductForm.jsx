import { useEffect, useState } from "react";
import { Copy, Layers, Plus, Sparkles, Trash2, X } from "lucide-react";
import { toast } from "sonner";
import ProductEditorHero from "@/cashier/components/products/ProductEditorHero";
import ProductBasicsSection from "@/cashier/components/products/ProductBasicsSection";
import ProductPricingSection from "@/cashier/components/products/ProductPricingSection";
import ProductVariantsPicker from "@/cashier/components/products/ProductVariantsPicker";
import ProductSummarySection from "@/cashier/components/products/ProductSummarySection";
import ProductImageCard from "@/cashier/components/products/ProductImageCard";
import VariantsMatrix from "@/cashier/components/products/VariantsMatrix";
import StockDistribution from "@/cashier/components/products/StockDistribution";
import { allocationProblem, withPrimaryWarehouse } from "@/cashier/lib/stockDistribution";
import { variantLimitProblem } from "@/cashier/lib/productLimits";
import { useWarehouses } from "@/cashier/api/useCatalogWrite";
import {
  bindProductImage,
  deleteProductImage,
  reorderProductImages,
} from "@/cashier/api/productImage";
import { useQueryClient } from "@tanstack/react-query";
import { CARD, CARD_PAD, CTA_PRIMARY, DOT, MAIN_COL, SECTION_HEAD, SECTION_HINT, SECTION_TITLE, WRAP } from "@/cashier/components/products/formStyles";
import { useShopOptions } from "@/cashier/api/useShopOptions";
import { useStockMaterials } from "@/cashier/api/useStock";
import { resolveSizePreset } from "@/cashier/lib/shopOptions";
import { resolveSkuBase } from "@/cashier/api/catalogApi";
import { useExistingSkus, useNextSkuBase } from "@/cashier/api/useCatalogWrite";
import { imageProblem, imagesOf } from "@/cashier/api/productImage";
import { initialProductForm } from "@/cashier/components/products/productSeed";
import { MAX_IMAGES_PER_SKU } from "@/cashier/lib/productImageRules";
import { cn } from "@/cashier/lib/utils";

const MAX_PRODUCT_IMAGES = MAX_IMAGES_PER_SKU;

function createEmptyModelItem(index, defaultBrandId = "", defaultPrice = "", defaultCost = "") {
  return {
    id: `m-${Date.now()}-${index}-${Math.random().toString(36).slice(2, 6)}`,
    name: "",
    brandId: defaultBrandId,
    sellPrice: defaultPrice,
    unitCost: defaultCost,
    totalQuantity: "",
    threshold: "",
    colors: [],
    sizes: [],
    rows: [],
    picked: [],
  };
}

// نموذج إضافة / تعديل منتجات موحّد (يدعم الإدخال الفردي والمتعدد حتى 1000 موديل في شاشة واحدة).
export default function ProductForm({
  product,
  seed,
  onSubmit,
  onCancel,
  onPrintLabels,
  isSaving = false,
  uploadProgress = {},
  failedPhotos = 0,
  onRetryFailed,
}) {
  const isEdit = !!product;
  const { data: serverSkuBase } = useNextSkuBase();
  const { data: existingSkus = [] } = useExistingSkus(serverSkuBase === null);

  // المواصفات المشتركة للموديلات
  const [common, setCommon] = useState(() => {
    const base = initialProductForm(product, seed);
    return {
      categoryId: base.categoryId,
      brandId: base.brandId,
      season: base.season,
      targetGender: base.targetGender,
      sizePreset: "clothing",
      warehouseId: "",
    };
  });

  const initialRows = product
    ? product.variants.map((v) => ({
        id: v.id,
        color: v.color,
        size: v.size,
        sku: v.sku,
        barcode: v.barcode,
        sellPrice: v.sellPrice,
        reorderLevel: v.reorderLevel ?? "0",
        stock: 0,
      }))
    : [];

  const initialQty = product?.variants ? String(product.variants.reduce((s, v) => s + Number(v.stock || 0), 0)) : "";

  // قائمة الموديلات التي يتم إدخالها معاً في نفس الصفحة
  const [models, setModels] = useState(() => [
    {
      id: "model-1",
      name: product?.name ?? "",
      brandId: product?.brandId ?? seed?.brandId ?? "",
      sellPrice: product?.sellPrice ?? "",
      unitCost: product?.unitCost ?? "",
      totalQuantity: initialQty,
      threshold: product?.threshold ?? seed?.threshold ?? (product?.variants?.find((v) => v.reorderLevel != null)?.reorderLevel != null ? String(product.variants.find((v) => v.reorderLevel != null).reorderLevel) : ""),
      colors: product?.colors ?? [],
      sizes: product?.sizes ?? [],
      rows: initialRows,
      picked: [],
    },
  ]);
  const [activeIdx, setActiveIdx] = useState(0);

  // الموديل النشط الحالي للتعديل
  const cur = models[activeIdx] ?? models[0];

  const { data: warehouses = [] } = useWarehouses();
  const activeWarehouses = warehouses.filter((w) => w.is_active !== false);
  useEffect(() => {
    if (common.warehouseId || activeWarehouses.length === 0) return;
    setCommon((prev) => ({ ...prev, warehouseId: activeWarehouses[0].id }));
  }, [common.warehouseId, activeWarehouses]);

  const queryClient = useQueryClient();
  const refreshProduct = () => queryClient.invalidateQueries();

  const saved = imagesOf(product);
  const [matrixError, setMatrixError] = useState("");

  const { options: shopOptions } = useShopOptions();
  const { data: materials = [] } = useStockMaterials();
  const presetSizes = shopOptions.sizeSets[resolveSizePreset(shopOptions.sizeSets, common.sizePreset)] ?? [];

  // تحديث بيانات الموديل الحالي أو الخصائص المشتركة
  function patch(fields) {
    const commonKeys = ["categoryId", "season", "targetGender", "warehouseId", "sizePreset"];
    const commonPatch = {};
    const curPatch = {};
    for (const [k, v] of Object.entries(fields)) {
      if (commonKeys.includes(k)) commonPatch[k] = v;
      else curPatch[k] = v;
    }
    if (Object.keys(commonPatch).length > 0) {
      setCommon((prev) => ({ ...prev, ...commonPatch }));
    }
    if (fields.brandId !== undefined) {
      setCommon((prev) => ({ ...prev, brandId: fields.brandId }));
      curPatch.brandId = fields.brandId;
    }
    if (Object.keys(curPatch).length > 0) {
      setModels((prev) =>
        prev.map((m, idx) => (idx === activeIdx ? { ...m, ...curPatch } : m))
      );
    }
  }

  function patchWithThreshold(next) {
    patch(next);
    if (next.threshold === undefined) return;
    const level = String(next.threshold ?? "").trim() === "" ? "0" : String(next.threshold);
    setModels((prev) =>
      prev.map((m, idx) =>
        idx === activeIdx
          ? {
              ...m,
              rows: (m.rows ?? []).map((row) => ({ ...row, reorderLevel: level })),
            }
          : m
      )
    );
  }

  // إضافة موديل جديد (إما فارغ أو نسخة من موديل سابق)
  function addModel(copyFromIndex = null) {
    if (models.length >= 1000) {
      toast.error("الحد الأقصى 1000 موديل في الدفعة الواحدة");
      return;
    }
    const source = copyFromIndex !== null ? models[copyFromIndex] : null;
    const nextItem = source
      ? {
          ...source,
          id: `model-${Date.now()}-${models.length + 1}`,
          name: source.name ? `${source.name} (نسخة)` : "",
          rows: (source.rows ?? []).map((r) => ({ ...r, id: `row-${Date.now()}-${Math.random()}` })),
          picked: [],
        }
      : createEmptyModelItem(models.length, common.brandId, cur.sellPrice, cur.unitCost);

    setModels((prev) => [...prev, nextItem]);
    setActiveIdx(models.length);
    toast.success(`تمت إضافة موديل جديد (${models.length + 1})`);
  }

  function removeModel(index) {
    if (models.length <= 1) return;
    setModels((prev) => prev.filter((_, i) => i !== index));
    if (activeIdx >= index && activeIdx > 0) {
      setActiveIdx((prev) => prev - 1);
    }
    toast.info("تم حذف الموديل");
  }

  function handleSetModelsCount(count) {
    if (count < 1 || count > 1000) return;
    if (count === models.length) return;
    if (count > models.length) {
      const toAdd = count - models.length;
      const added = Array.from({ length: toAdd }, (_, i) =>
        createEmptyModelItem(models.length + i, common.brandId, cur.sellPrice, cur.unitCost)
      );
      setModels((prev) => [...prev, ...added]);
      toast.success(`أصبح لديك الآن ${count} موديلات للإدخال في نفس الصفحة`);
    } else {
      setModels((prev) => prev.slice(0, count));
      if (activeIdx >= count) setActiveIdx(count - 1);
    }
  }

  function toggleColor(name) {
    setModels((prev) =>
      prev.map((m, idx) => {
        if (idx !== activeIdx) return m;
        const exists = m.colors.includes(name);
        return {
          ...m,
          colors: exists ? m.colors.filter((c) => c !== name) : [...m.colors, name],
        };
      })
    );
  }

  function toggleSize(size) {
    setModels((prev) =>
      prev.map((m, idx) => {
        if (idx !== activeIdx) return m;
        const exists = m.sizes.includes(size);
        return {
          ...m,
          sizes: exists ? m.sizes.filter((s) => s !== size) : [...m.sizes, size],
        };
      })
    );
  }

  function pickImages(files) {
    const list = Array.from(files ?? []);
    if (list.length === 0) return;
    const room = MAX_PRODUCT_IMAGES - saved.length - (cur.picked ?? []).length;
    const next = [];
    for (const file of list.slice(0, Math.max(room, 0))) {
      const problem = imageProblem(file);
      if (problem) toast.error(`${file.name}: ${problem}`);
      else next.push({ file, url: URL.createObjectURL(file) });
    }
    if (list.length > room) toast.error(`الحد الأقصى ${MAX_PRODUCT_IMAGES} صور للمنتج`);
    if (next.length) {
      setModels((prev) =>
        prev.map((m, idx) => (idx === activeIdx ? { ...m, picked: [...(m.picked ?? []), ...next] } : m))
      );
    }
  }

  function removePicked(index) {
    setModels((prev) =>
      prev.map((m, idx) => {
        if (idx !== activeIdx) return m;
        const target = m.picked?.[index];
        if (target?.url) URL.revokeObjectURL(target.url);
        return { ...m, picked: (m.picked ?? []).filter((_, i) => i !== index) };
      })
    );
  }

  function generateRows() {
    const problem = variantLimitProblem(cur.colors, cur.sizes);
    if (problem) {
      setMatrixError(problem);
      return;
    }
    setMatrixError("");
    const skuBase = resolveSkuBase({ product, serverBase: serverSkuBase, existingSkus });
    const next = [];
    const totalCount = cur.colors.length * cur.sizes.length;
    const totalQty = Number(cur.totalQuantity) || 0;
    const baseStockPerVariant = totalCount > 0 && totalQty > 0 ? Math.floor(totalQty / totalCount) : 0;
    const remainder = totalCount > 0 && totalQty > 0 ? totalQty % totalCount : 0;

    let idx = 0;
    cur.colors.forEach((color, ci) => {
      cur.sizes.forEach((size, si) => {
        const existing = (cur.rows ?? []).find((r) => r.color === color && r.size === size);
        const assignedStock = existing ? existing.stock : (baseStockPerVariant + (idx < remainder ? 1 : 0));
        next.push(
          existing ?? {
            id: `row-${ci}-${si}`,
            color,
            size,
            sku: `${skuBase}-${String(ci + 1).padStart(2, "0")}${String(si + 1).padStart(2, "0")}`,
            barcode: "",
            sellPrice: cur.sellPrice || 0,
            stock: assignedStock,
            reorderLevel: cur.threshold || "0",
          },
        );
        idx++;
      });
    });

    const actualSum = next.reduce((s, r) => s + Number(r.stock || 0), 0);
    setModels((prev) =>
      prev.map((m, mIdx) =>
        mIdx === activeIdx
          ? {
              ...m,
              rows: next,
              totalQuantity: actualSum > 0 ? String(actualSum) : m.totalQuantity,
            }
          : m
      )
    );
  }

  function handleDistributeQuantity(qty) {
    const count = Number(qty) || 0;
    if (count <= 0 || (cur.rows ?? []).length === 0) return;
    const baseEach = Math.floor(count / cur.rows.length);
    const remainder = count % cur.rows.length;
    setModels((prev) =>
      prev.map((m, mIdx) => {
        if (mIdx !== activeIdx) return m;
        return {
          ...m,
          totalQuantity: String(count),
          rows: (m.rows ?? []).map((r, i) => ({
            ...r,
            stock: baseEach + (i < remainder ? 1 : 0),
          })),
        };
      })
    );
    toast.success(`تم توزيع الـ ${count} قطعة بالتساوي على ${cur.rows.length} تركيبة مقاس × لون`);
  }

  function updateRow(id, fields) {
    setModels((prev) =>
      prev.map((m, mIdx) => {
        if (mIdx !== activeIdx) return m;
        const nextRows = (m.rows ?? []).map((r) => (r.id === id ? { ...r, ...fields } : r));
        const actualSum = nextRows.reduce((s, r) => s + Number(r.stock || 0), 0);
        return {
          ...m,
          rows: nextRows,
          totalQuantity: String(actualSum),
        };
      })
    );
  }

  function removeRow(id) {
    setModels((prev) =>
      prev.map((m, mIdx) =>
        mIdx === activeIdx ? { ...m, rows: (m.rows ?? []).filter((r) => r.id !== id) } : m
      )
    );
  }

  function addRow({ color, size }) {
    if (!color || !size) return;
    const exists = (cur.rows ?? []).some((r) => r.color === color && r.size === size);
    if (exists) {
      toast.error(`التركيبة (${color} × ${size}) موجودة بالفعل في الجدول`);
      return;
    }
    const skuBase = resolveSkuBase({ product, serverBase: serverSkuBase, existingSkus });
    const ci = cur.colors.indexOf(color) >= 0 ? cur.colors.indexOf(color) : cur.colors.length + 1;
    const si = cur.sizes.indexOf(size) >= 0 ? cur.sizes.indexOf(size) : cur.sizes.length + 1;
    const newRow = {
      id: `row-custom-${Date.now()}-${Math.floor(Math.random() * 1000)}`,
      color,
      size,
      sku: `${skuBase}-${String(ci).padStart(2, "0")}${String(si).padStart(2, "0")}`,
      barcode: "",
      sellPrice: cur.sellPrice || 0,
      reorderLevel: cur.threshold || "0",
      stock: 0,
    };
    setModels((prev) =>
      prev.map((m, mIdx) => {
        if (mIdx !== activeIdx) return m;
        const nextColors = m.colors.includes(color) ? m.colors : [...m.colors, color];
        const nextSizes = m.sizes.includes(size) ? m.sizes : [...m.sizes, size];
        return { ...m, rows: [...(m.rows ?? []), newRow], colors: nextColors, sizes: nextSizes };
      })
    );
    toast.success(`تمت إضافة تركيبة (${color} × ${size})`);
  }

  function generateBarcodes() {
    setModels((prev) =>
      prev.map((m, mIdx) => {
        if (mIdx !== activeIdx) return m;
        return {
          ...m,
          rows: (m.rows ?? []).map((r) => (String(r.barcode ?? "").trim() ? r : { ...r, autoBarcode: true })),
        };
      })
    );
  }

  async function handleDeleteSaved(image) {
    try {
      await deleteProductImage(product.id, image.id);
      toast.success("اتحذفت الصورة");
      await refreshProduct();
    } catch (e) {
      toast.error(e?.message ?? "تعذّر حذف الصورة");
    }
  }

  async function handleMoveSaved(image, step) {
    const ids = saved.map((i) => i.id);
    const from = ids.indexOf(image.id);
    const to = from + step;
    if (from < 0 || to < 0 || to >= ids.length) return;
    [ids[from], ids[to]] = [ids[to], ids[from]];
    try {
      await reorderProductImages(product.id, ids);
      await refreshProduct();
    } catch (e) {
      toast.error(e?.message ?? "تعذّر ترتيب الصور");
    }
  }

  async function handleBindSaved(image, variantId) {
    try {
      await bindProductImage(product.id, image.id, variantId);
      toast.success(variantId ? "الصورة اتربطت باللون" : "الصورة رجعت لمعرض المنتج");
      await refreshProduct();
    } catch (e) {
      toast.error(e?.message ?? "تعذّر ربط الصورة");
    }
  }

  const defaultSku = resolveSkuBase({ product, serverBase: serverSkuBase, existingSkus });
  const curRows = cur.rows ?? [];
  const effectiveRows = curRows.length > 0 ? curRows : [
    {
      id: "row-default-single",
      color: "",
      size: "مقاس موحد",
      sku: defaultSku,
      barcode: "",
      sellPrice: cur.sellPrice || 0,
      stock: Number(cur.totalQuantity) || 0,
      reorderLevel: cur.threshold || "0",
      autoBarcode: true,
    }
  ];

  const totalPiecesActive = effectiveRows.reduce((sum, r) => sum + Number(r.stock || 0), 0);

  const totalPiecesAllModels = models.reduce((acc, m) => {
    const pieces = (m.rows?.length > 0 ? m.rows : [{ stock: m.totalQuantity }]).reduce(
      (s, r) => s + Number(r.stock || 0),
      0
    );
    return acc + pieces;
  }, 0);

  // التحقق من إمكانية الحفظ
  const canSaveSingle =
    cur.name.trim().length > 2 &&
    Number(cur.sellPrice) > 0 &&
    effectiveRows.length > 0 &&
    effectiveRows.every((r) => Number(r.sellPrice) > 0) &&
    !allocationProblem(effectiveRows, activeWarehouses, common.warehouseId);

  const canSaveBatch =
    models.length > 1 &&
    models.every((m) => m.name.trim().length > 1 && Number(m.sellPrice) > 0);

  const canSave = models.length === 1 ? canSaveSingle : canSaveBatch;

  // إرسال البيانات للحفظ
  function handleFormSubmit() {
    if (models.length === 1) {
      onSubmit({
        ...common,
        ...cur,
        colors: cur.colors,
        sizes: cur.sizes,
        variants: effectiveRows,
        warehouses: activeWarehouses,
        warehouseId: common.warehouseId,
        imageFiles: (cur.picked ?? []).map((p) => p.file),
      });
      return;
    }

    // إرسال دفعة الموديلات
    const batchModels = models.map((m, idx) => {
      const mSkuBase = resolveSkuBase({ product, serverBase: serverSkuBase, existingSkus });
      const mRows = (m.rows ?? []).length > 0 ? m.rows : [
        {
          id: `row-default-${m.id}`,
          color: "",
          size: "مقاس موحد",
          sku: `${mSkuBase}-${String(idx + 1).padStart(2, "0")}`,
          barcode: "",
          sellPrice: m.sellPrice || 0,
          stock: Number(m.totalQuantity) || 0,
          reorderLevel: m.threshold || "0",
          autoBarcode: true,
        }
      ];
      return {
        ...common,
        name: m.name.trim() || `موديل ${idx + 1}`,
        brandId: m.brandId || common.brandId,
        sellPrice: m.sellPrice,
        unitCost: m.unitCost,
        threshold: m.threshold || "0",
        variants: mRows,
        warehouses: activeWarehouses,
        warehouseId: common.warehouseId,
        imageFiles: (m.picked ?? []).map((p) => p.file),
      };
    });

    onSubmit({ batchModels });
  }

  // كائن form المجمّع لعرضه في الأقسام الحالية
  const formState = {
    ...common,
    ...cur,
    name: cur.name,
    sellPrice: cur.sellPrice,
    unitCost: cur.unitCost,
    totalQuantity: cur.totalQuantity,
    threshold: cur.threshold,
  };

  return (
    <>
      <ProductEditorHero
        title={isEdit ? `تعديل المنتج: ${product.name}` : "إضافة منتجات"}
        subtitle="سجل بيانات الموديلات ومقاساتها وألوانها وسعر البيع والمخزون الافتتاحي. تكلفة الشراء تُحسب من فواتير الشراء."
        sku={product?.sku}
        canPrint={effectiveRows.length > 0}
        onPrintLabels={() => onPrintLabels?.(effectiveRows)}
      />

      <div className={WRAP}>
        {/* شريط التحكم في عدد الموديلات (إدخال فردي أو متعدد من نفس المكان) */}
        {!isEdit && (
          <div className="flex flex-wrap items-center justify-between gap-3 bg-white p-3.5 sm:p-4 rounded-2xl border border-[#e6e1da] shadow-sm animate-up">
            <div className="flex items-center gap-2.5">
              <Layers className="h-5 w-5 text-primary" />
              <span className="text-xs sm:text-sm font-bold text-[#2a2622]">عدد الموديلات المطلوب إدخالها:</span>
              <div className="flex items-center gap-1">
                <input
                  type="number"
                  min={1}
                  max={1000}
                  value={models.length}
                  onChange={(e) => {
                    const val = parseInt(e.target.value, 10);
                    if (!isNaN(val) && val >= 1 && val <= 1000) {
                      handleSetModelsCount(val);
                    }
                  }}
                  className="w-14 h-8 rounded-lg border border-[#d9d4cd] text-center font-bold text-xs bg-background"
                />
                <span className="text-xs text-[#6b6358]">موديل</span>
              </div>
            </div>

            <div className="flex items-center gap-1.5 sm:gap-2">
              <button
                type="button"
                onClick={() => addModel()}
                className="flex items-center gap-1 h-8 px-3 rounded-lg border border-primary/30 bg-primary/10 text-primary text-xs font-bold hover:bg-primary/20 transition-all cursor-pointer"
              >
                <Plus className="h-3.5 w-3.5" />
                <span>+ إضافة موديل آخر</span>
              </button>
              <button
                type="button"
                onClick={() => handleSetModelsCount(1)}
                className={cn("h-8 px-2.5 rounded-lg border text-xs font-bold transition-all cursor-pointer", models.length === 1 ? "border-primary bg-primary text-white" : "border-[#d9d4cd] bg-white text-[#6b6358] hover:bg-[#faf9f7]")}
              >
                موديل واحد
              </button>
              <button
                type="button"
                onClick={() => handleSetModelsCount(5)}
                className={cn("h-8 px-2.5 rounded-lg border text-xs font-bold transition-all cursor-pointer", models.length === 5 ? "border-primary bg-primary text-white" : "border-[#d9d4cd] bg-white text-[#6b6358] hover:bg-[#faf9f7]")}
              >
                5 موديلات
              </button>
              <button
                type="button"
                onClick={() => handleSetModelsCount(10)}
                className={cn("h-8 px-2.5 rounded-lg border text-xs font-bold transition-all cursor-pointer", models.length === 10 ? "border-primary bg-primary text-white" : "border-[#d9d4cd] bg-white text-[#6b6358] hover:bg-[#faf9f7]")}
              >
                10 موديلات
              </button>
              <button
                type="button"
                onClick={() => handleSetModelsCount(20)}
                className={cn("h-8 px-2.5 rounded-lg border text-xs font-bold transition-all cursor-pointer", models.length === 20 ? "border-primary bg-primary text-white" : "border-[#d9d4cd] bg-white text-[#6b6358] hover:bg-[#faf9f7]")}
              >
                20 موديل
              </button>
            </div>
          </div>
        )}

        {/* شريط تبويبات الموديلات عند وجود أكثر من موديل */}
        {!isEdit && models.length > 1 && (
          <div className="flex items-center gap-2 overflow-x-auto pb-1 scrollbar-none animate-up">
            {models.map((m, idx) => {
              const mPieces = (m.rows?.length > 0 ? m.rows : [{ stock: m.totalQuantity }]).reduce((s, r) => s + Number(r.stock || 0), 0);
              const isActive = idx === activeIdx;
              return (
                <div
                  key={m.id}
                  onClick={() => setActiveIdx(idx)}
                  className={cn(
                    "flex items-center gap-2 px-3.5 py-2 rounded-xl text-xs font-bold border transition-all whitespace-nowrap cursor-pointer select-none",
                    isActive
                      ? "bg-[#E8761A] text-white border-[#E8761A] shadow-md scale-[1.02]"
                      : "bg-white text-[#4a4237] border-[#d9d4cd] hover:border-primary/50 hover:bg-[#faf9f7]"
                  )}
                >
                  <span>موديل {idx + 1}: {m.name.trim() || "بدون اسم"}</span>
                  <span className={cn("text-[11px] px-1.5 py-0.5 rounded-full font-mono font-bold", isActive ? "bg-white/25 text-white" : "bg-muted text-muted-foreground")}>
                    {mPieces} قطعة
                  </span>
                  <button
                    type="button"
                    onClick={(e) => {
                      e.stopPropagation();
                      removeModel(idx);
                    }}
                    className={cn("p-0.5 rounded-full transition-colors cursor-pointer", isActive ? "hover:bg-white/20 text-white" : "hover:bg-muted text-muted-foreground")}
                    title="حذف هذا الموديل"
                  >
                    <X className="h-3 w-3" />
                  </button>
                </div>
              );
            })}
            <button
              type="button"
              onClick={() => addModel()}
              className="flex items-center gap-1 px-3 py-2 rounded-xl border border-dashed border-primary text-primary hover:bg-primary/5 text-xs font-bold whitespace-nowrap cursor-pointer"
            >
              <Plus className="h-3.5 w-3.5" />
              <span>+ موديل جديد</span>
            </button>
          </div>
        )}

        {/* الكارت الأول: صور الموديل على اليمين وبيانات الموديل والمواصفات المشتركة على اليسار */}
        <div className={`${CARD} ${CARD_PAD} flex animate-up flex-col gap-4 [animation-delay:.15s]`}>
          <div className="flex items-center justify-between border-b border-[#e6e1da] pb-3 mb-1">
            <div className="flex items-center gap-2">
              <span className={DOT} />
              <h2 className={SECTION_TITLE}>
                {models.length > 1 ? `بيانات الموديل ${activeIdx + 1} من أصل ${models.length}` : "بيانات الموديل"}
              </h2>
            </div>
            {!isEdit && (
              <div className="flex items-center gap-2">
                <button
                  type="button"
                  onClick={() => addModel(activeIdx)}
                  className="flex items-center gap-1.5 text-xs font-bold text-primary hover:underline cursor-pointer"
                  title="إنشاء موديل جديد يحمل نفس تفاصيل هذا الموديل لتغيير الاسم والصور فقط"
                >
                  <Copy className="h-3.5 w-3.5" />
                  <span>تكرار هذا الموديل لموديل جديد</span>
                </button>
                {models.length > 1 && (
                  <button
                    type="button"
                    onClick={() => removeModel(activeIdx)}
                    className="flex items-center gap-1 text-xs font-bold text-destructive hover:underline cursor-pointer"
                  >
                    <Trash2 className="h-3.5 w-3.5" />
                    <span>حذف الموديل الحالي</span>
                  </button>
                )}
              </div>
            )}
          </div>

          <div className="grid grid-cols-1 lg:grid-cols-12 gap-5 items-start">
            {/* صور الموديل النشط على اليمين */}
            <div className="lg:col-span-4 xl:col-span-3 order-1">
              <ProductImageCard
                embedded
                showSaveButtons={false}
                saved={saved}
                picked={cur.picked ?? []}
                maxImages={MAX_PRODUCT_IMAGES}
                onPickImages={pickImages}
                onRemovePicked={removePicked}
                colors={(product?.variants ?? [])
                  .filter((v) => v.color)
                  .map((v) => ({ variantId: v.id, name: v.color }))
                  .filter((c, i, all) => all.findIndex((x) => x.name === c.name) === i)}
                progress={uploadProgress}
                failedCount={failedPhotos}
                onRetryFailed={onRetryFailed}
                onDeleteSaved={product ? handleDeleteSaved : undefined}
                onMoveSaved={product ? handleMoveSaved : undefined}
                onBindSaved={product ? handleBindSaved : undefined}
              />
            </div>

            {/* بيانات الموديل والمواصفات المشتركة */}
            <div className="lg:col-span-8 xl:col-span-9 order-2">
              <ProductBasicsSection
                form={formState}
                onPatch={patch}
                sizePreset={common.sizePreset}
                onSizePresetChange={(v) => {
                  patch({ sizePreset: v });
                  setModels((prev) =>
                    prev.map((m, mIdx) => (mIdx === activeIdx ? { ...m, sizes: [] } : m))
                  );
                }}
              />
            </div>
          </div>
        </div>

        {/* الكارت الثاني: الأسعار والألوان والمقاسات بعرض كامل ومريح */}
        <div className={`${CARD} ${CARD_PAD} flex animate-up flex-col gap-7 [animation-delay:.18s]`}>
          <ProductPricingSection
            form={formState}
            onPatch={patchWithThreshold}
            rowsCount={curRows.length}
            onDistributeQuantity={handleDistributeQuantity}
          />
          <ProductVariantsPicker
            colors={cur.colors ?? []}
            onToggleColor={toggleColor}
            sizes={cur.sizes ?? []}
            onToggleSize={toggleSize}
            presetSizes={presetSizes}
            canGenerate={(cur.colors ?? []).length > 0 && (cur.sizes ?? []).length > 0}
            onGenerate={generateRows}
          />
          <ProductSummarySection rows={effectiveRows} />
        </div>

        {/* الكارت الثالث: جدول التركيبات والمخزون مع إمكانية حذف وإضافة أي تركيبة ومتابعة المقاسات */}
        <div className={`${CARD} ${CARD_PAD} animate-up [animation-delay:.2s]`}>
          <div className={SECTION_HEAD}>
            <span className={DOT} />
            <h2 className={SECTION_TITLE}>جدول التركيبات والمخزون للموديل</h2>
            <span className={SECTION_HINT}>SKU وباركود ورصيد افتتاحي لكل تركيبة لون × مقاس مع إمكانية تخصيص المقاسات المتوفرة فقط</span>
          </div>
          <div className="mt-[18px] space-y-3">
            {activeWarehouses.length > 0 && (
              <label className="flex flex-wrap items-center gap-2 rounded-xl border border-border bg-muted/30 px-3 py-2">
                <span className="text-xs font-semibold text-muted-foreground">المخزن اللي هيستلم الرصيد الافتتاحي</span>
                <select
                  className="h-8 rounded-md border border-input bg-background px-2 text-xs font-semibold"
                  value={common.warehouseId ?? ""}
                  onChange={(e) => {
                    const next = e.target.value;
                    setModels((prev) =>
                      prev.map((m, mIdx) =>
                        mIdx === activeIdx
                          ? { ...m, rows: withPrimaryWarehouse(m.rows ?? [], next) }
                          : m
                      )
                    );
                    patch({ warehouseId: next });
                  }}
                >
                  {activeWarehouses.map((w) => (
                    <option key={w.id} value={w.id}>{w.name}</option>
                  ))}
                </select>
                {activeWarehouses.length === 1 && (
                  <span className="text-[11px] text-muted-foreground">(المحل عنده مخزن واحد — يتضاف غيره من إعدادات المخازن)</span>
                )}
              </label>
            )}
            {matrixError && (
              <p role="alert" className="rounded-xl border border-destructive/40 bg-destructive/10 px-3 py-2 text-sm font-semibold text-destructive">
                {matrixError}
              </p>
            )}
            <VariantsMatrix
              rows={curRows}
              onChange={updateRow}
              onRemoveRow={removeRow}
              onAddRow={addRow}
              onGenerate={generateRows}
              onGenerateBarcodes={generateBarcodes}
              defaultSell={cur.sellPrice}
            />
            <StockDistribution
              rows={effectiveRows}
              warehouses={activeWarehouses}
              primaryId={common.warehouseId}
              onChangeAllocation={(rowId, warehouseId, value) =>
                setModels((prev) =>
                  prev.map((m, mIdx) =>
                    mIdx === activeIdx
                      ? {
                          ...m,
                          rows: (m.rows ?? []).map((r) =>
                            r.id === rowId ? { ...r, alloc: { ...(r.alloc ?? {}), [warehouseId]: value } } : r
                          ),
                        }
                      : m
                  )
                )
              }
              problem={allocationProblem(effectiveRows, activeWarehouses, common.warehouseId)}
            />
          </div>
        </div>

        {/* شريط الحفظ المريح والتنقل الذكي */}
        <div className={`${CARD} p-5 flex flex-wrap items-center justify-between gap-4 border border-[#e6e1da] bg-white sticky bottom-4 z-10 shadow-lg`}>
          <div className="flex items-center gap-3">
            <span className="font-bold text-foreground text-sm">
              {models.length === 1
                ? (cur.name.trim() || "موديل جديد")
                : `إجمالي الدفعة: ${models.length} موديل`}
            </span>
            <span className="text-xs text-muted-foreground">
              {models.length === 1
                ? `(${curRows.length > 0 ? `${curRows.length} تركيبة مقاس × لون` : "موديل قياسي"} — إجمالي ${totalPiecesActive} قطعة)`
                : `(الموديل الحالي: ${totalPiecesActive} قطعة — إجمالي كل الموديلات: ${totalPiecesAllModels} قطعة)`}
            </span>
          </div>
          <div className="flex items-center gap-3">
            <button
              type="button"
              className="h-11 px-5 rounded-xl border border-[#d9d4cd] bg-white text-sm font-semibold text-[#3a342d] hover:bg-[#f6f2ec] transition-colors cursor-pointer"
              onClick={onCancel}
            >
              إلغاء
            </button>
            <button
              type="button"
              className={CTA_PRIMARY}
              style={{ width: "auto", minWidth: "180px" }}
              disabled={!canSave || isSaving}
              aria-busy={isSaving}
              onClick={handleFormSubmit}
            >
              {isSaving
                ? "جاري الحفظ…"
                : isEdit
                  ? "حفظ تعديلات الموديل"
                  : models.length === 1
                    ? `حفظ الموديل (${totalPiecesActive} قطعة)`
                    : `حفظ كل الموديلات (${models.length} موديل - ${totalPiecesAllModels} قطعة)`}
            </button>
          </div>
        </div>
      </div>
    </>
  );
}