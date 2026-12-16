import { useEffect, useMemo, useState } from "react";
import { Copy, Layers, Plus, RotateCw, Sparkles, Trash2, X } from "lucide-react";
import { toast } from "sonner";
import ProductEditorHero from "@/cashier/components/products/ProductEditorHero";
import ConfirmDialog from "@/cashier/components/ui-kit/ConfirmDialog";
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
  retryFailedImages,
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
import { useOptionalAuth } from "@/lib/AuthContext";
import { cn } from "@/cashier/lib/utils";

const MAX_PRODUCT_IMAGES = MAX_IMAGES_PER_SKU;
// مفتاح المسودة الافتراضي — بيتكمّل بمعرّف المتجر والمستخدم في الكومبوننت
const DRAFT_STORAGE_KEY_PREFIX = "fihrist_product_intake_draft_v3";

// عدّاد تصاعدي لأرقام الموديلات: لا يتراجع عند حذف موديل من المنتصف، فيمنع تكرار أكواد SKU.
let _modelCounter = 0;

function createEmptyModelItem(index, defaultBrandId = "", defaultPrice = "", defaultCost = "") {
  _modelCounter++;
  return {
    id: `m-${Date.now()}-${index}-${Math.random().toString(36).slice(2, 6)}`,
    modelNumber: _modelCounter,
    name: "",
    brandId: defaultBrandId,
    sellPrice: defaultPrice,
    unitCost: defaultCost,
    totalQuantity: "",
    threshold: "",
    colors: [],
    sizes: [],
    // The third variant axis (G12): the merchant names it (length, fit,
    // pack) and picks its values. Empty means the garment is size x colour.
    thirdAxis: "",
    thirds: [],
    rows: [],
    picked: [],
    status: "idle", // "idle" | "saving" | "done" | "error"
    createdProductId: null,
    errorMsg: null,
    failedPhotos: [],
    failedDistribution: [],
    idempotencyKey: `intake-key-${Date.now()}-${_modelCounter}-${Math.random().toString(36).slice(2, 8)}`,
  };
}

function loadSavedDraft(draftKey) {
  try {
    const raw = localStorage.getItem(draftKey);
    if (!raw) return null;
    return JSON.parse(raw);
  } catch {
    return null;
  }
}

/** هل النموذج فيه بيانات فعلية (اسم/سعر/تركيبات) ولّا فاضي تماماً؟ المسودة الفاضية ما بتتحفظش. */
export function isFormDirty(commonData, modelsData) {
  if (!modelsData?.length) return false;
  return modelsData.some(
    (m) =>
      (m.name ?? "").trim().length > 0 ||
      Number(m.sellPrice) > 0 ||
      Number(m.unitCost) > 0 ||
      Number(m.threshold) > 0 ||
      (m.rows ?? []).length > 0 ||
      (m.colors ?? []).length > 0 ||
      (m.sizes ?? []).length > 0 ||
      (m.thirds ?? []).length > 0 ||
      Boolean(String(m.thirdAxis ?? "").trim()) ||
      Number(m.totalQuantity) > 0
  );
}

function saveDraftToStorage(draftKey, commonData, modelsData) {
  try {
    // لو النموذج فاضي خالص (التاجر لسه ما دخلش حاجة) مش بنحفظ مسودة فاضية
    if (!isFormDirty(commonData, modelsData)) {
      localStorage.removeItem(draftKey);
      return;
    }
    const sanitizedModels = modelsData.map((m) => ({
      id: m.id,
      modelNumber: m.modelNumber,
      name: m.name,
      brandId: m.brandId,
      sellPrice: m.sellPrice,
      unitCost: m.unitCost,
      totalQuantity: m.totalQuantity,
      threshold: m.threshold,
      colors: m.colors,
      sizes: m.sizes,
      rows: m.rows,
      status: m.status,
      createdProductId: m.createdProductId,
      errorMsg: m.errorMsg,
      idempotencyKey: m.idempotencyKey,
    }));
    localStorage.setItem(
      draftKey,
      JSON.stringify({ common: commonData, models: sanitizedModels, savedAt: Date.now() })
    );
  } catch {}
}

function clearDraftStorage(draftKey) {
  try {
    localStorage.removeItem(draftKey);
  } catch {}
}

function validateBatchModels(modelsList, warehouses, primaryWarehouseId, baseSku) {
  const allSkus = new Set();
  const allBarcodes = new Set();

  for (let i = 0; i < modelsList.length; i++) {
    const m = modelsList[i];
    // تخطي الموديلات المحفوظة مسبقاً بنجاح
    if (m.status === "done" && m.createdProductId) continue;

    const mName = m.name?.trim() || `موديل ${i + 1}`;
    if (!m.name || m.name.trim().length < 2) {
      return `الموديل ${i + 1} ينقصه اسم الموديل (3 أحرف على الأقل)`;
    }
    if (!m.sellPrice || Number(m.sellPrice) <= 0) {
      return `الموديل ${i + 1} (${mName}): سعر البيع يجب أن يكون أكبر من صفر`;
    }

    const mSkuPrefix = modelsList.length > 1 ? `${baseSku}-M${String(m.modelNumber ?? (i + 1)).padStart(2, "0")}` : baseSku;
    const rowsToCheck = (m.rows ?? []).length > 0 ? m.rows : [
      {
        id: `row-default-${m.id}`,
        color: "",
        size: "مقاس موحد",
        sku: `${mSkuPrefix}-01`,
        barcode: "",
        sellPrice: m.sellPrice || 0,
        stock: Number(m.totalQuantity) || 0,
        reorderLevel: m.threshold || "0",
        autoBarcode: true,
      }
    ];

    for (const r of rowsToCheck) {
      if (!r.sellPrice || Number(r.sellPrice) <= 0) {
        return `الموديل ${i + 1} (${mName}): التركيبة (${r.color || "افتراضي"} × ${r.size}) سعر بيعها غير صالح`;
      }
      const sku = String(r.sku || "").trim();
      if (sku) {
        if (allSkus.has(sku)) {
          return `كود الصنف (${sku}) مكرر في أكثر من موديل بالدفعة (${mName})`;
        }
        allSkus.add(sku);
      }
      const barcode = String(r.barcode || "").trim();
      if (barcode) {
        if (allBarcodes.has(barcode)) {
          return `الباركود (${barcode}) مكرر في أكثر من موديل بالدفعة (${mName})`;
        }
        allBarcodes.add(barcode);
      }
    }

    const allocProb = allocationProblem(rowsToCheck, warehouses, primaryWarehouseId);
    if (allocProb) {
      return `الموديل ${i + 1} (${mName}): مشكلة في توزيع المخزون: ${allocProb}`;
    }
  }

  return null;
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
  canWrite = true,
}) {
  const isEdit = !!product;
  const auth = useOptionalAuth();
  const user = auth?.user ?? null;
  // مفتاح المسودة معزول بالمتجر والمستخدم: كل موظف في كل متجر شايف مسوداته بس
  const draftKey = `${DRAFT_STORAGE_KEY_PREFIX}_${user?.tenant_id || "t0"}_${user?.id || "u0"}`;
  const { data: serverSkuBase } = useNextSkuBase();
  const { data: existingSkus = [] } = useExistingSkus(serverSkuBase === null);

  const savedDraft = useMemo(() => (!isEdit && !product ? loadSavedDraft(draftKey) : null), [isEdit, product, draftKey]);
  const [hasDraftNotice, setHasDraftNotice] = useState(() => Boolean(savedDraft && Array.isArray(savedDraft.models) && savedDraft.models.length > 0));

  // المواصفات المشتركة للموديلات
  const [common, setCommon] = useState(() => {
    if (savedDraft?.common) return savedDraft.common;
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
        third: v.third ?? "",
        thirdAxis: v.thirdAxis ?? "",
        reorderLevel: v.reorderLevel ?? "0",
        // الرصيد الحقيقي من الخادم، مش صفر: التعديل كان بيفتح على
        // «عدد القطع 0» والمنتج عنده رصيد في المخزون (finding 5).
        stock: v.stock ?? null,
      }))
    : [];

  // Edit: عدد القطع is the real stock summed over variants. Unknown stock
  // (the stock read failed) stays empty — a made-up 0 told the owner a
  // 100-piece product had none.
  const initialQty = product?.variants
    ? (product.variants.every((v) => v.stock != null)
        ? String(product.variants.reduce((s, v) => s + Number(v.stock || 0), 0))
        : "")
    : "";

  // قائمة الموديلات التي يتم إدخالها معاً في نفس الصفحة
  const [models, setModels] = useState(() => {
    if (savedDraft?.models && savedDraft.models.length > 0) {
      return savedDraft.models.map((m, i) => ({
        ...createEmptyModelItem(i),
        ...m,
        picked: [],
      }));
    }
    return [
      {
        id: "model-1",
        name: product?.name ?? "",
        brandId: product?.brandId ?? seed?.brandId ?? "",
        sellPrice: product?.sellPrice ?? "",
        unitCost: product?.unitCost ?? "",
        costLocked: Boolean(product?.costLocked),
        totalQuantity: initialQty,
        threshold: product?.threshold ?? seed?.threshold ?? (product?.variants?.find((v) => v.reorderLevel != null)?.reorderLevel != null ? String(product.variants.find((v) => v.reorderLevel != null).reorderLevel) : ""),
        colors: product?.colors ?? [],
        sizes: product?.sizes ?? [],
        thirdAxis: product?.thirdAxis ?? "",
        thirds: product?.thirds ?? [],
        rows: initialRows,
        picked: [],
        status: "idle",
        createdProductId: null,
        errorMsg: null,
        failedPhotos: [],
        idempotencyKey: `intake-single-${Date.now()}`,
      },
    ];
  });
  const [activeIdx, setActiveIdx] = useState(0);
  const [pendingModelsCount, setPendingModelsCount] = useState(null);

  // الحفظ التلقائي للمسودة في localStorage (معزول بالمتجر والمستخدم)
  useEffect(() => {
    if (isEdit) return;
    saveDraftToStorage(draftKey, common, models);
  }, [common, models, isEdit, draftKey]);

  // الموديل النشط الحالي للتعديل
  const cur = models[activeIdx] ?? models[0];
  const isCurLocked = !isEdit && cur?.status === "done" && !!cur?.createdProductId;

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
    if (next.sellPrice !== undefined) {
      // سعر البيع اللي فوق هو الافتراضي للتركيبات: لما يتغيّر، التركيبات اللي لسه
      // على السعر القديم بتتبعه — وإلا التركيبة اللي اتولدت وسعر الموديل كان فاضي
      // بتفضل بسعر صفر للأبد، وزر الحفظ بيفضل معطّل من غير أي تفسير. التركيبة
      // اللي التاجر عدّل سعرها لوحدها (سعرها مختلف عن القديم) بتفضل زي ما هي.
      const prevPrice = Number(cur.sellPrice) || 0;
      const nextPrice = Number(next.sellPrice) || 0;
      if (prevPrice !== nextPrice) {
        setModels((prev) =>
          prev.map((m, idx) =>
            idx === activeIdx
              ? {
                  ...m,
                  rows: (m.rows ?? []).map((row) =>
                    (Number(row.sellPrice) || 0) === prevPrice
                      ? { ...row, sellPrice: next.sellPrice }
                      : row
                  ),
                }
              : m
          )
        );
      }
    }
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

  // إضافة موديل جديد (إما فارغ أو نسخة من موديل سابق مع توليد أكواد وتفريغ الباركودات)
  function addModel(copyFromIndex = null) {
    if (models.length >= 100) {
      toast.error("الحد الأقصى 100 موديل في الدفعة الواحدة");
      return;
    }
    const source = copyFromIndex !== null ? models[copyFromIndex] : null;
    _modelCounter++;
    const modelNum = _modelCounter;
    const rawSkuBase = resolveSkuBase({ product, serverBase: serverSkuBase, existingSkus });
    const newSkuBase = `${rawSkuBase}-M${String(modelNum).padStart(2, "0")}`;

    const nextItem = source
      ? {
          ...source,
          id: `model-${Date.now()}-${modelNum}`,
          modelNumber: modelNum,
          name: source.name ? `${source.name} (نسخة)` : "",
          rows: (source.rows ?? []).map((r, ri) => ({
            ...r,
            id: `row-${Date.now()}-${ri}-${Math.random().toString(36).slice(2, 6)}`,
            sku: `${newSkuBase}-${String(ri + 1).padStart(2, "0")}`,
            barcode: "",
            autoBarcode: true,
          })),
          picked: [],
          status: "idle",
          createdProductId: null,
          errorMsg: null,
          failedPhotos: [],
          failedDistribution: [],
          idempotencyKey: `intake-key-${Date.now()}-${modelNum}-${Math.random().toString(36).slice(2, 8)}`,
        }
      : createEmptyModelItem(models.length, common.brandId, cur.sellPrice, cur.unitCost);

    setModels((prev) => [...prev, nextItem]);
    setActiveIdx(models.length);
    toast.success(`تمت إضافة موديل جديد (${models.length + 1})`);
  }

  function removeModel(index) {
    if (models.length <= 1) return;
    const target = models[index];
    if (target?.status === "done" && target?.createdProductId) {
      toast.warning("هذا الموديل تم حفظه بالفعل في قاعدة البيانات ولا يمكن حذفه من مسودة الإدخال.");
      return;
    }
    setModels((prev) => prev.filter((_, i) => i !== index));
    if (activeIdx >= index && activeIdx > 0) {
      setActiveIdx((prev) => prev - 1);
    }
    toast.info("تم حذف الموديل");
  }

  function modelHasWork(m) {
    return Boolean(
      m?.name?.trim() || m?.rows?.length || m?.picked?.length || m?.colors?.length || m?.sizes?.length,
    );
  }

  function handleSetModelsCount(count, confirmed = false) {
    if (count < 1 || count > 100) return;
    if (count === models.length) return;
    // Shrinking past models the owner already filled would silently throw
    // that work away (deep-audit D-13/D-14): confirm first.
    if (count < models.length && !confirmed && models.slice(count).some(modelHasWork)) {
      setPendingModelsCount(count);
      return;
    }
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
    // نفس اللون بمسافات أو حالة أحرف مختلفة مش لونين: الإلغاء بيمسح كل صوره
    // وتركيباته، والإضافة ما بتكررش لون موجود أصلاً.
    const key = (value) => String(value ?? "").trim().replace(/\s+/g, " ").toLowerCase();
    setModels((prev) =>
      prev.map((m, idx) => {
        if (idx !== activeIdx) return m;
        const exists = m.colors.some((c) => key(c) === key(name));
        // إلغاء لون بيمسح تركيباته من الجدول: الجدول لازم يعكس الاختيار الحالي،
        // مش يفضل فيه 4 تركيبات والاختيار بقى (0 لون × 0 مقاس).
        const nextRows = exists ? (m.rows ?? []).filter((r) => key(r.color) !== key(name)) : (m.rows ?? []);
        return {
          ...m,
          colors: exists ? m.colors.filter((c) => key(c) !== key(name)) : [...m.colors, name],
          rows: nextRows,
        };
      })
    );
  }

  function toggleSize(size) {
    setModels((prev) =>
      prev.map((m, idx) => {
        if (idx !== activeIdx) return m;
        const exists = m.sizes.includes(size);
        const nextRows = exists ? (m.rows ?? []).filter((r) => r.size !== size) : (m.rows ?? []);
        return {
          ...m,
          sizes: exists ? m.sizes.filter((s) => s !== size) : [...m.sizes, size],
          rows: nextRows,
        };
      })
    );
  }

  // The third axis (G12): unpicking a value drops its rows, like a colour
  // or a size; renaming the axis keeps the values, they just read under
  // the new name.
  function toggleThird(value) {
    setModels((prev) =>
      prev.map((m, idx) => {
        if (idx !== activeIdx) return m;
        const thirds = m.thirds ?? [];
        const exists = thirds.includes(value);
        const nextRows = exists ? (m.rows ?? []).filter((r) => r.third !== value) : (m.rows ?? []);
        return {
          ...m,
          thirds: exists ? thirds.filter((t) => t !== value) : [...thirds, value],
          rows: nextRows,
        };
      })
    );
  }

  function setThirdAxis(name) {
    setModels((prev) =>
      prev.map((m, idx) =>
        idx !== activeIdx
          ? m
          : { ...m, thirdAxis: name, rows: (m.rows ?? []).map((r) => ({ ...r, thirdAxis: name })) }
      )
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
    const problem = variantLimitProblem(cur.colors, cur.sizes, cur.thirds ?? []);
    if (problem) {
      setMatrixError(problem);
      return;
    }
    setMatrixError("");
    const rawSkuBase = resolveSkuBase({ product, serverBase: serverSkuBase, existingSkus });
    const skuBase = models.length > 1 ? `${rawSkuBase}-M${String(cur.modelNumber ?? (activeIdx + 1)).padStart(2, "0")}` : rawSkuBase;
    // One third-axis value or none: without a third axis the garment
    // builds exactly as before (a single pass with third null).
    const thirds = (cur.thirds ?? []).length ? cur.thirds : [null];
    const next = [];
    const totalCount = cur.colors.length * cur.sizes.length * thirds.length;
    // Edit: the total is existing stock, not an opening balance to spread
    // over newly generated combinations (that would invent opening stock
    // for a new size/colour). New rows start at 0; the matrix input is
    // where an opening balance for a genuinely new combination is typed.
    const totalQty = isEdit ? 0 : Number(cur.totalQuantity) || 0;
    const baseStockPerVariant = totalCount > 0 && totalQty > 0 ? Math.floor(totalQty / totalCount) : 0;
    const remainder = totalCount > 0 && totalQty > 0 ? totalQty % totalCount : 0;

    let idx = 0;
    cur.colors.forEach((color, ci) => {
      cur.sizes.forEach((size, si) => {
        thirds.forEach((third, ti) => {
        const existing = (cur.rows ?? []).find(
          (r) => r.color === color && r.size === size && (r.third ?? null) === third
        );
        const assignedStock = existing ? existing.stock : (baseStockPerVariant + (idx < remainder ? 1 : 0));
        // التركيبة اللي اتولدت قبل ما يتكتب سعر (سعرها صفر) بتاخد سعر الموديل
        // الحالي عند إعادة التوليد — وإلا بتفضل بلا سعر للأبد، وإعادة التوليد
        // نفسها ما كانتش بتصلّحها لأنها كانت بتعيد استخدام الصف القديم كما هو.
        // التركيبة اللي لها سعر صحيح بتفضل زي ما هي.
        const nextRow = existing
          ? {
              ...existing,
              sellPrice: Number(existing.sellPrice) > 0 ? existing.sellPrice : cur.sellPrice || 0,
            }
          : {
              id: `row-${ci}-${si}-${ti}`,
              color,
              size,
              third: third ?? "",
              thirdAxis: third == null ? "" : cur.thirdAxis ?? "",
              sku: `${skuBase}-${String(ci + 1).padStart(2, "0")}${String(si + 1).padStart(2, "0")}${third == null ? "" : String(ti + 1).padStart(2, "0")}`,
              barcode: "",
              sellPrice: cur.sellPrice || 0,
              stock: assignedStock,
              reorderLevel: cur.threshold || "0",
            };
        next.push(nextRow);
        idx++;
        });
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
    // Saved stock changes by count/movements, never by redistributing here:
    // planProductEdit sends no stock for existing variants, so distributing
    // in edit mode was a silent no-op on save.
    if (isEdit) return;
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
          // Unknown saved stock (null) must not collapse the total to the
          // sum of the known rows.
          totalQuantity: nextRows.some((r) => r.stock == null) ? m.totalQuantity : String(actualSum),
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

  // A hand-added combination carries the third value too (G12, W4 phase 2):
  // the matrix offers the third input exactly when the product has a named
  // axis, and the row keeps it — otherwise a custom row on a three-axis
  // product silently lost the axis. The SKU fragment mirrors generateRows:
  // the third value's 1-based index among the axis values.
  function addRow({ color, size, third: thirdValue }) {
    if (!color || !size) return;
    const third = String(thirdValue ?? "").trim();
    const axisName = String(cur.thirdAxis ?? "").trim();
    if (axisName && !third) return;
    const exists = (cur.rows ?? []).some(
      (r) => r.color === color && r.size === size && (r.third ?? "") === third
    );
    if (exists) {
      toast.error(`التركيبة (${color} × ${size}${third ? ` × ${third}` : ""}) موجودة بالفعل في الجدول`);
      return;
    }
    const rawSkuBase = resolveSkuBase({ product, serverBase: serverSkuBase, existingSkus });
    const skuBase = models.length > 1 ? `${rawSkuBase}-M${String(cur.modelNumber ?? (activeIdx + 1)).padStart(2, "0")}` : rawSkuBase;
    const ci = cur.colors.indexOf(color) >= 0 ? cur.colors.indexOf(color) : cur.colors.length + 1;
    const si = cur.sizes.indexOf(size) >= 0 ? cur.sizes.indexOf(size) : cur.sizes.length + 1;
    const thirds = cur.thirds ?? [];
    const ti = third ? (thirds.indexOf(third) >= 0 ? thirds.indexOf(third) + 1 : thirds.length + 1) : null;
    const newRow = {
      id: `row-custom-${Date.now()}-${Math.floor(Math.random() * 1000)}`,
      color,
      size,
      third,
      thirdAxis: third ? axisName : "",
      sku: `${skuBase}-${String(ci).padStart(2, "0")}${String(si).padStart(2, "0")}${ti == null ? "" : String(ti).padStart(2, "0")}`,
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
        const nextThirds =
          third && !(m.thirds ?? []).includes(third) ? [...(m.thirds ?? []), third] : (m.thirds ?? []);
        return { ...m, rows: [...(m.rows ?? []), newRow], colors: nextColors, sizes: nextSizes, thirds: nextThirds };
      })
    );
    toast.success(`تمت إضافة تركيبة (${color} × ${size}${third ? ` × ${third}` : ""})`);
  }

  function generateBarcodes() {
    // التوليد نفسه بيحصل عند الحفظ (الخادم بيولّد باركود لأي تركيبة معلّمة
    // autoBarcode وبلا باركود)، فالضغطة هنا بتعلّم الصفوف بس — ولازم تتقال
    // للتاجر، لأنها قبل كده كانت ساكتة تماماً فبانت كأنها ما عملتش حاجة.
    const marked = (cur.rows ?? []).filter((r) => !String(r.barcode ?? "").trim()).length;
    setModels((prev) =>
      prev.map((m, mIdx) => {
        if (mIdx !== activeIdx) return m;
        return {
          ...m,
          rows: (m.rows ?? []).map((r) => (String(r.barcode ?? "").trim() ? r : { ...r, autoBarcode: true })),
        };
      })
    );
    if (marked === 0) toast.info("كل التركيبات لها باركود بالفعل");
    else toast.success(`سيتم توليد باركود تلقائيًا عند الحفظ لـ ${marked} تركيبة`);
  }

  async function handleDeleteSaved(image) {
    try {
      await deleteProductImage(product.id, image.id);
      toast.success("حُذفت الصورة");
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
      toast.success(variantId ? "رُبطت الصورة باللون" : "عادت الصورة إلى معرض المنتج");
      await refreshProduct();
    } catch (e) {
      toast.error(e?.message ?? "تعذّر ربط الصورة");
    }
  }

  const rawSkuBase = resolveSkuBase({ product, serverBase: serverSkuBase, existingSkus });
  const curSkuBase = models.length > 1 ? `${rawSkuBase}-M${String(cur.modelNumber ?? (activeIdx + 1)).padStart(2, "0")}` : rawSkuBase;
  const curRows = cur.rows ?? [];
  const effectiveRows = curRows.length > 0 ? curRows : [
    {
      id: "row-default-single",
      color: "",
      size: "مقاس موحد",
      sku: curSkuBase,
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

  const pendingModels = models.filter((m) => !(m.status === "done" && m.createdProductId));
  const doneCount = models.filter((m) => m.status === "done" && m.createdProductId).length;
  const isPartialBatch = models.length > 1 && doneCount > 0 && doneCount < models.length;

  const canSaveBatch =
    models.length > 1 &&
    pendingModels.length > 0 &&
    pendingModels.every((m) => m.name.trim().length > 2 && Number(m.sellPrice) > 0);

  const canSave = models.length === 1 ? canSaveSingle : canSaveBatch;

  // ليه زر الحفظ معطّل؟ نفس شروط canSave بس كرسائل — الزر المعطّل من غير تفسير
  // هو اللي خلّى منتج صحيح يبان مستحيل حفظه. بتظهر بس بعد ما التاجر يبدأ يملا
  // النموذج، عشان النموذج الفاضي ما يفتحش على «خطأ».
  const saveBlockers =
    models.length === 1
      ? [
          cur.name.trim().length === 0
            ? "اكتب اسم الموديل (3 أحرف على الأقل)"
            : cur.name.trim().length <= 2
              ? "اسم الموديل قصير (3 أحرف على الأقل)"
              : null,
          !(Number(cur.sellPrice) > 0) ? "اكتب سعر البيع (أكبر من صفر)" : null,
          Number(cur.sellPrice) > 0 && effectiveRows.some((r) => !(Number(r.sellPrice) > 0))
            ? "بعض التركيبات بلا سعر بيع — عدّل سعر الموديل أو سعر التركيبة نفسها"
            : null,
          allocationProblem(effectiveRows, activeWarehouses, common.warehouseId) || null,
        ].filter(Boolean)
      : pendingModels.flatMap((m) => {
          // A name carrying « or » would break the quoted label around it.
          const label = m.name.trim().replace(/[«»]/g, "") || "بدون اسم";
          return [
            m.name.trim().length <= 2 ? `الموديل «${label}» ينقصه اسم (3 أحرف على الأقل)` : null,
            !(Number(m.sellPrice) > 0) ? `الموديل «${label}» ينقصه سعر بيع` : null,
          ];
        }).filter(Boolean);

  // إرسال البيانات للحفظ
  function handleFormSubmit() {
    if (models.length === 1) {
      onSubmit({
        ...common,
        ...cur,
        targetGender: common.targetGender,
        unitCost: cur.unitCost,
        colors: cur.colors,
        sizes: cur.sizes,
        variants: effectiveRows,
        warehouses: activeWarehouses,
        warehouseId: common.warehouseId,
        idempotencyKey: cur.idempotencyKey,
        imageFiles: (cur.picked ?? []).map((p) => p.file),
        // الإضافة الفردية كمان لازم تمسح المسودة بعد نجاح الحفظ
        onBatchComplete: () => {
          clearDraftStorage(draftKey);
          setHasDraftNotice(false);
        },
      });
      return;
    }

    // التحقق الشامل قبل بدء الحفظ الجماعي
    const validationError = validateBatchModels(models, activeWarehouses, common.warehouseId, rawSkuBase);
    if (validationError) {
      toast.error(validationError);
      return;
    }

    // إرسال دفعة الموديلات مع معالجة الاستكمال وعدم التكرار
    const batchModels = models.map((m, idx) => {
      // modelNumber ثابت ولا يتأثر بحذف موديل من المنتصف — يمنع تكرار أكواد SKU
      const mSkuBase = `${rawSkuBase}-M${String(m.modelNumber ?? (idx + 1)).padStart(2, "0")}`;
      const mRows = (m.rows ?? []).length > 0 ? m.rows : [
        {
          id: `row-default-${m.id}`,
          color: "",
          size: "مقاس موحد",
          sku: `${mSkuBase}-01`,
          barcode: "",
          sellPrice: m.sellPrice || 0,
          stock: Number(m.totalQuantity) || 0,
          reorderLevel: m.threshold || "0",
          autoBarcode: true,
        }
      ];
      return {
        ...common,
        id: m.id,
        name: m.name.trim() || `موديل ${idx + 1}`,
        brandId: m.brandId || common.brandId,
        sellPrice: m.sellPrice,
        unitCost: m.unitCost,
        threshold: m.threshold || "0",
        targetGender: common.targetGender,
        status: m.status,
        createdProductId: m.createdProductId,
        idempotencyKey: m.idempotencyKey,
        variants: mRows,
        warehouses: activeWarehouses,
        warehouseId: common.warehouseId,
        imageFiles: (m.picked ?? []).map((p) => p.file),
      };
    });

    onSubmit({
      batchModels,
      onModelStatusChange: (modelId, statusPatch) => {
        setModels((prev) =>
          prev.map((m) => (m.id === modelId ? { ...m, ...statusPatch } : m))
        );
      },
      onBatchComplete: () => {
        clearDraftStorage(draftKey);
        setHasDraftNotice(false);
      },
    });
  }

  // كائن form المجمّع لعرضه في الأقسام الحالية
  const formState = {
    ...common,
    ...cur,
    name: cur.name,
    sellPrice: cur.sellPrice,
    unitCost: cur.unitCost,
    costLocked: Boolean(cur.costLocked),
    totalQuantity: cur.totalQuantity,
    threshold: cur.threshold,
  };

  return (
    <>
      <ProductEditorHero
        title={isEdit ? `تعديل المنتج: ${product.name}` : "إضافة منتج"}
        subtitle="منتج جديد = تعريف فقط: الاسم والصورة وسعر البيع والألوان × المقاسات، وصفر كمية مسموح. تُسجَّل الكميات من المشتريات «وصلت بضاعة»، وأي رصيد افتتاحي هنا يصبح حركة مسجلة."
        sku={product?.sku}
        canPrint={effectiveRows.length > 0}
        onPrintLabels={() => onPrintLabels?.(effectiveRows)}
      />

      <div className={WRAP}>
        {/* تنبيه وجود مسودة محفوظة تلقائياً */}
        {!isEdit && hasDraftNotice && (
          <div className="flex flex-wrap items-center justify-between gap-3 bg-amber-50 border border-amber-200 rounded-2xl p-3.5 text-xs font-semibold text-amber-900 animate-up mb-2">
            <div className="flex items-center gap-3">
              <Sparkles className="h-4 w-4 text-amber-600" />
              <span>توجد مسودة محفوظة تلقائيًا تضم ({models.length}) موديل من جلسة إدخال سابقة.</span>
            </div>
            <div className="flex items-center gap-3">
              <button
                type="button"
                onClick={() => {
                  clearDraftStorage(draftKey);
                  setHasDraftNotice(false);
                  setModels([createEmptyModelItem(0, common.brandId)]);
                  setActiveIdx(0);
                  toast.info("تم مسح المسودة والبدء من جديد");
                }}
                className="px-3 py-1 rounded-lg border border-amber-300 bg-card text-amber-800 hover:bg-amber-100 cursor-pointer font-bold"
              >
                مسح المسودة والبدء من جديد
              </button>
            </div>
          </div>
        )}

        {/* شريط التحكم في عدد الموديلات (إدخال فردي أو متعدد من نفس المكان) */}
        {!isEdit && (
          <div className="flex flex-wrap items-center justify-between gap-3 p-3.5 sm:p-4 rounded-2xl border shadow-sm animate-up bg-card border-border">
            <div className="flex items-center gap-3">
              <Layers className="h-5 w-5 text-primary" />
              <span className="text-xs sm:text-sm font-bold text-foreground">عدد الموديلات المطلوب إدخالها:</span>
              <div className="flex items-center gap-1">
                <input
                  type="number"
                  min={1}
                  max={100}
                  aria-label="عدد الموديلات"
                  value={models.length}
                  onChange={(e) => {
                    const val = parseInt(e.target.value, 10);
                    if (!isNaN(val) && val >= 1 && val <= 100) {
                      handleSetModelsCount(val);
                    }
                  }}
                  className="w-14 h-8 rounded-lg border border-border text-center font-bold text-xs bg-background"
                />
                <span className="text-xs text-muted-foreground">موديل</span>
              </div>
            </div>

            <div className="flex items-center gap-3 sm:gap-3">
              <button
                type="button"
                onClick={() => addModel()}
                className="flex items-center gap-1 min-h-9 px-3 rounded-lg border border-primary/30 bg-primary/10 text-primary text-xs font-bold hover:bg-primary/20 transition-all cursor-pointer"
              >
                <Plus className="h-3.5 w-3.5" />
                <span>إضافة موديل آخر</span>
              </button>
              <button
                type="button"
                onClick={() => handleSetModelsCount(1)}
                className={cn("min-h-9 px-2.5 rounded-lg border text-xs font-bold transition-all cursor-pointer", models.length === 1 ? "border-primary bg-primary text-white" : "border-border bg-card text-muted-foreground hover:bg-background")}
              >
                موديل واحد
              </button>
              <button
                type="button"
                onClick={() => handleSetModelsCount(5)}
                className={cn("min-h-9 px-2.5 rounded-lg border text-xs font-bold transition-all cursor-pointer", models.length === 5 ? "border-primary bg-primary text-white" : "border-border bg-card text-muted-foreground hover:bg-background")}
              >
                5 موديلات
              </button>
              <button
                type="button"
                onClick={() => handleSetModelsCount(10)}
                className={cn("min-h-9 px-2.5 rounded-lg border text-xs font-bold transition-all cursor-pointer", models.length === 10 ? "border-primary bg-primary text-white" : "border-border bg-card text-muted-foreground hover:bg-background")}
              >
                10 موديلات
              </button>
              <button
                type="button"
                onClick={() => handleSetModelsCount(20)}
                className={cn("min-h-9 px-2.5 rounded-lg border text-xs font-bold transition-all cursor-pointer", models.length === 20 ? "border-primary bg-primary text-white" : "border-border bg-card text-muted-foreground hover:bg-background")}
              >
                20 موديل
              </button>
            </div>
          </div>
        )}

        {/* شريط تبويبات الموديلات عند وجود أكثر من موديل مع إبراز حالة الحفظ */}
        {!isEdit && models.length > 1 && (
          <div className="flex items-center gap-3 overflow-x-auto pb-1 scrollbar-none animate-up">
            {models.map((m, idx) => {
              const mPieces = (m.rows?.length > 0 ? m.rows : [{ stock: m.totalQuantity }]).reduce((s, r) => s + Number(r.stock || 0), 0);
              const isActive = idx === activeIdx;
              const isDone = m.status === "done" && m.createdProductId;
              const isError = m.status === "error";

              return (
                <div
                  key={m.id}
                  onClick={() => setActiveIdx(idx)}
                  className={cn(
                    "flex items-center gap-3 px-3.5 py-2 rounded-xl text-xs font-bold border transition-all whitespace-nowrap cursor-pointer select-none",
                    isActive
                      ? "bg-[#A94C08] text-white border-primary shadow-md scale-[1.02]"
                      : isDone
                        ? "bg-emerald-50 text-emerald-800 border-emerald-300 hover:bg-emerald-100"
                        : isError
                          ? "bg-rose-50 text-rose-800 border-rose-300 hover:bg-rose-100"
                          : "bg-card text-[#4a4237] border-border hover:border-primary/50 hover:bg-background"
                  )}
                >
                  {isDone && <span className="text-[11px] font-bold">✓</span>}
                  {isError && <span className="text-[11px] font-bold">⚠️</span>}
                  <span>موديل {idx + 1}: {m.name.trim() || "بدون اسم"}</span>
                  <span className={cn("text-[11px] px-1.5 py-0.5 rounded-full font-mono font-bold", isActive ? "bg-white/25 text-white" : "bg-muted text-muted-foreground")}>
                    {mPieces} قطعة
                  </span>
                  {!isDone && (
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
                  )}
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
        <div className={`${CARD} ${CARD_PAD} flex animate-up flex-col gap-3 [animation-delay:.15s]`}>
          <div className="flex items-center justify-between pb-3 mb-1 border-b border-border">
            <div className="flex items-center gap-3">
              <span className={DOT} />
              <h2 className={SECTION_TITLE}>
                {models.length > 1 ? `بيانات الموديل ${activeIdx + 1} من أصل ${models.length}` : "بيانات الموديل"}
              </h2>
            </div>
            {!isEdit && (
              <div className="flex items-center gap-3">
                <button
                  type="button"
                  onClick={() => addModel(activeIdx)}
                  className="flex items-center gap-3 text-xs font-bold text-primary hover:underline cursor-pointer"
                  title="إنشاء موديل جديد يحمل نفس تفاصيل هذا الموديل مع توليد أكواد جديدة لتغيير الاسم والصور فقط"
                >
                  <Copy className="h-3.5 w-3.5" />
                  <span>تكرار هذا الموديل لموديل جديد</span>
                </button>
                {models.length > 1 && !isCurLocked && (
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

          {/* حالة الموديل النشط: محفوظ بنجاح / خطأ / صور معلقة */}
          {cur.status === "done" && cur.createdProductId && (
            <div className="bg-emerald-50 border border-emerald-300 text-emerald-900 rounded-xl p-3 text-xs font-bold flex flex-wrap items-center justify-between gap-3 animate-up">
              <div className="flex items-center gap-3">
                <span>✓ تم حفظ هذا الموديل بنجاح وهو متاح الآن في البيع</span>
                <span className="text-[11px] bg-emerald-200 text-emerald-900 px-2 py-0.5 rounded-full font-bold">مقفل — لا يقبل التعديل</span>
              </div>
              <a
                href={`/cashier/products?search=${encodeURIComponent(cur.name || "")}`}
                target="_blank"
                rel="noreferrer"
                className="underline text-emerald-800 hover:text-emerald-950 font-bold"
              >
                عرض في شاشة المنتجات ↗
              </a>
            </div>
          )}

          {cur.status === "error" && cur.errorMsg && (
            <div className="bg-destructive/10 border border-destructive/30 text-destructive rounded-xl p-3 text-xs font-bold flex items-center justify-between animate-up">
              <span>⚠️ تعذّر حفظ هذا الموديل: {cur.errorMsg}</span>
            </div>
          )}

          {cur.failedPhotos?.length > 0 && (
            <div className="bg-amber-50 border border-amber-300 text-amber-900 rounded-xl p-3 text-xs font-bold flex flex-wrap items-center justify-between gap-3 animate-up">
              <span>⚠️ تعذّر رفع {cur.failedPhotos.length} صورة لهذا الموديل</span>
              <button
                type="button"
                onClick={async () => {
                  if (!cur.createdProductId) return;
                  const { failed } = await retryFailedImages(cur.createdProductId, cur.failedPhotos);
                  setModels((prev) =>
                    prev.map((m, idx) => (idx === activeIdx ? { ...m, failedPhotos: failed } : m))
                  );
                  if (failed.length === 0) toast.success("تم رفع كل الصور المتبقية بنجاح");
                  else toast.warning(`متبقي ${failed.length} صورة لم تُرفع`);
                }}
                className="px-3 py-1 rounded bg-amber-600 text-white text-xs hover:bg-amber-700 cursor-pointer font-bold flex items-center gap-1"
              >
                <RotateCw className="h-3 w-3" />
                <span>إعادة محاولة رفع الصور</span>
              </button>
            </div>
          )}

          {/* أخطاء توزيع مخزون المخازن الإضافية مع إمكانية إعادة المحاولة */}
          {cur.failedDistribution?.length > 0 && (
            <div className="bg-orange-50 border border-orange-300 text-orange-900 rounded-xl p-3 text-xs font-bold flex flex-wrap items-center justify-between gap-3 animate-up">
              <span>⚠️ تعذّر توزيع رصيد {cur.failedDistribution.length} مخزن إضافي</span>
              <button
                type="button"
                onClick={async () => {
                  if (!cur.createdProductId) return;
                  const { catalogApi } = await import("@/cashier/api/catalogApi");
                  const stillFailed = [];
                  for (const move of cur.failedDistribution) {
                    try {
                      await catalogApi.moveStock({
                        variantId: move.variantId,
                        warehouseId: move.warehouseId,
                        direction: "in",
                        quantity: move.quantity,
                        reason: "adjustment",
                      });
                    } catch (e) {
                      stillFailed.push({ ...move, message: e?.message ?? String(e) });
                    }
                  }
                  setModels((prev) =>
                    prev.map((m, idx) => (idx === activeIdx ? { ...m, failedDistribution: stillFailed } : m))
                  );
                  if (stillFailed.length === 0) toast.success("تم توزيع كل الرصيد المتبقي بنجاح");
                  else toast.warning(`متبقي ${stillFailed.length} حركة مخزون لم تُنفَّذ`);
                }}
                className="px-3 py-1 rounded bg-orange-600 text-white text-xs hover:bg-orange-700 cursor-pointer font-bold flex items-center gap-1"
              >
                <RotateCw className="h-3 w-3" />
                <span>إعادة محاولة توزيع المخزون</span>
              </button>
            </div>
          )}

          <div className="grid grid-cols-1 lg:grid-cols-12 gap-3 items-start">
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
              <fieldset disabled={isCurLocked} className={isCurLocked ? "opacity-75 pointer-events-none select-none" : ""}>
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
              </fieldset>
            </div>
          </div>
        </div>

        {/* الكارت الثاني: الأسعار والألوان والمقاسات بعرض كامل ومريح */}
        <div className={`${CARD} ${CARD_PAD} flex animate-up flex-col gap-3 [animation-delay:.18s]`}>
          <fieldset disabled={isCurLocked} className={cn("space-y-4", isCurLocked ? "opacity-75 pointer-events-none select-none" : "")}>
            <ProductPricingSection
              form={formState}
              onPatch={patchWithThreshold}
              rowsCount={curRows.length}
              onDistributeQuantity={handleDistributeQuantity}
              quantityReadOnly={isEdit}
            />
            <ProductVariantsPicker
              colors={cur.colors ?? []}
              onToggleColor={toggleColor}
              sizes={cur.sizes ?? []}
              onToggleSize={toggleSize}
              presetSizes={presetSizes}
              thirdAxis={cur.thirdAxis ?? ""}
              onThirdAxisChange={setThirdAxis}
              thirds={cur.thirds ?? []}
              onToggleThird={toggleThird}
              canGenerate={(cur.colors ?? []).length > 0 && (cur.sizes ?? []).length > 0}
              onGenerate={generateRows}
            />
            <ProductSummarySection rows={effectiveRows} variantCount={curRows.length} />
          </fieldset>
        </div>

        {/* الكارت الثالث: جدول التركيبات والمخزون مع إمكانية حذف وإضافة أي تركيبة ومتابعة المقاسات */}
        <div className={`${CARD} ${CARD_PAD} animate-up [animation-delay:.2s]`}>
          <div className={SECTION_HEAD}>
            <span className={DOT} />
            <h2 className={SECTION_TITLE}>جدول التركيبات والمخزون للموديل</h2>
            <span className={SECTION_HINT}>كود صنف وباركود ورصيد افتتاحي لكل تركيبة لون × مقاس{cur.thirdAxis ? ` × ${cur.thirdAxis}` : ""} مع إمكانية تخصيص المقاسات المتوفرة فقط</span>
          </div>
          <fieldset disabled={isCurLocked} className={cn("mt-[18px] space-y-4", isCurLocked ? "opacity-75 pointer-events-none select-none" : "")}>
            {/* المخزن يظهر بس لما فيه رصيد افتتاحي فعلًا: تعريف منتج بصفر كمية مش محتاج مخزن. */}
            {activeWarehouses.length > 0 && (isEdit || totalPiecesActive > 0) && (
              <label className="flex flex-wrap items-center gap-3 rounded-xl border border-border bg-muted/30 px-3 py-2">
                <span className="text-xs font-semibold text-muted-foreground">المخزن الذي سيستلم الرصيد الافتتاحي</span>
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
                  <span className="text-[11px] text-muted-foreground">(لدى المتجر مخزن واحد — يُضاف غيره من إعدادات المخازن)</span>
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
              thirdAxis={cur.thirdAxis ?? ""}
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
          </fieldset>
        </div>

        {/* ليه زر الحفظ معطّل؟ بيظهر بس بعد ما التاجر يبدأ يملا النموذج. */}
        {!canSave && canWrite && !isSaving && saveBlockers.length > 0 && isFormDirty(common, models) && (
          <p role="alert" className="rounded-xl border border-amber-300 bg-amber-50 px-3 py-2 text-xs font-semibold text-amber-900 animate-up">
            لا يمكن الحفظ بعد: {saveBlockers.join("؛ ")}. </p> )} {/* شريط الحفظ المريح والتنقل الذكي مع دعم الاستكمال من حيث توقف */} <div className={`${CARD} p-5 flex flex-wrap items-center justify-between gap-3 border border-[#e6e1da] bg-white sticky bottom-4 z-10 shadow-lg`}> <div className="flex items-center gap-3">
            <span className="font-bold text-foreground text-sm">
              {models.length === 1
                ? (cur.name.trim() || "موديل جديد")
                : `إجمالي الدفعة: ${models.length} موديل`}
            </span>
            <span className="text-xs text-muted-foreground">
              {models.length === 1
                ? totalPiecesActive > 0
                  ? `(${curRows.length > 0 ? `${curRows.length} تركيبة مقاس × لون` : "موديل قياسي"} — إجمالي ${totalPiecesActive} قطعة)`
                  : `(${curRows.length > 0 ? `${curRows.length} تركيبة مقاس × لون` : "موديل قياسي"} — تعريف دون كمية)`
                : isPartialBatch
                  ? `(تم حفظ ${doneCount} من ${models.length} موديل — متبقي ${models.length - doneCount})`
                  : `(الموديل الحالي: ${totalPiecesActive} قطعة — إجمالي كل الموديلات: ${totalPiecesAllModels} قطعة)`}
            </span>
          </div>
          <div className="flex items-center gap-3">
            {!canWrite && (
              <span className="text-xs font-semibold text-muted-foreground" data-testid="product-form-readonly">
                اطلب من صاحب المتجر منحك صلاحية تعديل المنتجات (products:write) — النموذج للعرض فقط.
              </span>
            )}
            <button
              type="button"
              className="h-11 px-5 rounded-xl border border-border bg-card text-sm font-semibold text-foreground hover:bg-[#f6f2ec] transition-colors cursor-pointer"
              onClick={onCancel}
            >
              إلغاء
            </button>
            <button
              type="button"
              className={CTA_PRIMARY}
              style={{ width: "auto", minWidth: "180px" }}
              disabled={!canSave || isSaving || !canWrite}
              aria-busy={isSaving}
              onClick={handleFormSubmit}
            >
              {isSaving
                ? "جارٍ الحفظ…"
                : isEdit
                  ? "حفظ تعديلات الموديل"
                  : isPartialBatch
                    ? `متابعة حفظ باقي الموديلات (${models.length - doneCount} متبقي)`
                    : models.length === 1
                      ? totalPiecesActive > 0
                        ? `حفظ الموديل (${totalPiecesActive} قطعة رصيد افتتاحي)`
                        : "حفظ تعريف المنتج (دون كمية)"
                      : `حفظ كل الموديلات (${models.length} موديل - ${totalPiecesAllModels} قطعة)`}
            </button>
          </div>
        </div>
      </div>
      <ConfirmDialog
        open={pendingModelsCount !== null}
        onOpenChange={(open) => !open && setPendingModelsCount(null)}
        title="تقليل عدد الموديلات؟"
        description={
          pendingModelsCount !== null
            ? `الموديلات من ${pendingModelsCount + 1} إلى ${models.length} فيها بيانات مُدخلة وستُمسح من المسودة. هل أنت متأكد؟`
            : ""
        }
        confirmLabel="نعم، قلّل وامسح"
        tone="danger"
        onConfirm={() => {
          const count = pendingModelsCount;
          setPendingModelsCount(null);
          if (count !== null) handleSetModelsCount(count, true);
        }}
      />
    </>
  );
}