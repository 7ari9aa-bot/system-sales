import { useEffect, useMemo, useRef, useState } from "react";
import { useNavigate } from "react-router-dom";
import { toast } from "sonner";
import {
  AlertCircle,
  Check,
  ChevronDown,
  Copy,
  ImageOff,
  Layers,
  Package,
  Plus,
  RefreshCw,
  Sparkles,
  Trash2,
  Truck,
  Upload,
  Wand2,
  X,
} from "lucide-react";
import { Button } from "@/cashier/components/ui/button";
import { Input } from "@/cashier/components/ui/input";
import FormField from "@/cashier/components/products/FormField";
import NamedPicker from "@/cashier/components/products/NamedPicker";
import SeasonPicker from "@/cashier/components/products/SeasonPicker";
import {
  useBrands,
  useCategories,
  useCreateBrand,
  useCreateCategory,
  useWarehouses,
} from "@/cashier/api/useCatalogWrite";
import { useSuppliers } from "@/cashier/api/usePurchasing";
import { useShopOptions } from "@/cashier/api/useShopOptions";
import { catalogApi } from "@/cashier/api/catalogApi";
import { createIntentStore } from "@/cashier/api/intentStore";
import { uploadProductImages } from "@/cashier/api/productImage";
import { resolveSizePreset, sizePresetChoices } from "@/cashier/lib/shopOptions";
import { colorHex } from "@/cashier/lib/uiConstants";
import { cn } from "@/cashier/lib/utils";
import { useAuth } from "@/lib/AuthContext";
import { TABLE_SCROLL_MAX_HEIGHT_PX, TableFillerRows } from "@/lib/tableDensity";
import { CARD, CARD_PAD, INPUT, PRIMARY_BTN, SELECT_TRIGGER, SWATCH_DOT } from "@/cashier/components/products/formStyles";

const MAX_MODELS_CAP = 1000;

function loadBatchDraft(key) {
  try {
    const raw = localStorage.getItem(key);
    if (!raw) return null;
    return JSON.parse(raw);
  } catch {
    return null;
  }
}

function createEmptyModel(index, defaultBrandId = "", defaultSellPrice = "", defaultCost = "", defaultSizes = []) {
  return {
    id: `batch-item-${Date.now()}-${index}-${Math.random().toString(36).slice(2, 6)}`,
    name: "",
    brandId: defaultBrandId,
    sellPrice: defaultSellPrice,
    costPrice: defaultCost,
    colors: [],
    // توزيع المقاسات: { [sizeName]: quantity }
    sizeStock: Object.fromEntries(defaultSizes.map((s) => [s, 0])),
    // مصفوفة تفصيلية للكميات لكل تركيبة (لون × مقاس): { [color]: { [size]: quantity } }
    colorMatrix: {},
    imageFile: null,
    imageUrl: null,
    // حالة حفظ هذا الموديل بالذات لمنع التكرار عند إعادة المحاولة
    status: "idle", // "idle" | "saving" | "done" | "error"
    createdProductId: null,
    errorMsg: null,
  };
}

export default function BatchProductIntake({ onSwitchToSingle }) {
  const navigate = useNavigate();
  const { options: shopOptions } = useShopOptions();
  const categories = useCategories();
  const brands = useBrands();
  const suppliers = useSuppliers();
  const { data: warehouses = [] } = useWarehouses();
  const createCategory = useCreateCategory();
  const createBrand = useCreateBrand();

  const activeWarehouses = warehouses.filter((w) => w.is_active !== false);
  const sizeChoices = sizePresetChoices(shopOptions.sizeSets);

  // استرجاع المسودة المعزولة حسب حساب المتجر والمستخدم
  const { user } = useAuth();
  const draftKey = `fihrist_batch_intake_draft_${user?.tenant_id || "v1"}`;
  const draft = useMemo(() => loadBatchDraft(draftKey), [draftKey]);
  const [hasDraft, setHasDraft] = useState(() => Boolean(draft && Array.isArray(draft.models) && draft.models.length > 0));

  // إعدادات الدفعة المشتركة
  const [batchCategory, setBatchCategory] = useState(() => draft?.batchCategory ?? "");
  const [batchSupplier, setBatchSupplier] = useState(() => draft?.batchSupplier ?? "");
  const [batchSizePreset, setBatchSizePreset] = useState(() => draft?.batchSizePreset ?? "clothing");
  const [batchSeason, setBatchSeason] = useState(() => draft?.batchSeason ?? "صيف 2026");
  const [batchBrand, setBatchBrand] = useState(() => draft?.batchBrand ?? "");
  const [batchDefaultSell, setBatchDefaultSell] = useState(() => draft?.batchDefaultSell ?? "350");
  const [batchDefaultCost, setBatchDefaultCost] = useState(() => draft?.batchDefaultCost ?? "200");
  const [targetCount, setTargetCount] = useState(() => draft?.targetCount ?? 5);
  const [warehouseId, setWarehouseId] = useState(() => draft?.warehouseId || (activeWarehouses[0]?.id || ""));

  // المقاسات المتاحة لنظام المقاسات المختار
  const currentSizes = useMemo(() => {
    const key = resolveSizePreset(shopOptions.sizeSets, batchSizePreset);
    return shopOptions.sizeSets[key] ?? [];
  }, [shopOptions.sizeSets, batchSizePreset]);

  // قائمة الموديلات في الدفعة
  const [models, setModels] = useState(() => {
    if (draft?.models?.length) {
      return draft.models;
    }
    return Array.from({ length: 5 }, (_, i) =>
      createEmptyModel(i, "", "350", "200", currentSizes)
    );
  });

  // حالة الحفظ والتقدم
  const [isSaving, setIsSaving] = useState(false);
  const batchIntentsRef = useRef(null);
  if (!batchIntentsRef.current) batchIntentsRef.current = createIntentStore(undefined, { namespace: "batch-intake" });
  const [saveProgress, setSaveProgress] = useState({ current: 0, total: 0 });

  // حفظ مسودة العمل تلقائيًا حتى لا يفقد التاجر بياناته إذا أغلق المتصفح
  useEffect(() => {
    const timer = setTimeout(() => {
      try {
        const serializableModels = models.map((m) => ({
          id: m.id,
          name: m.name,
          brandId: m.brandId,
          sellPrice: m.sellPrice,
          costPrice: m.costPrice,
          colors: m.colors,
          sizeStock: m.sizeStock,
          colorMatrix: m.colorMatrix || {},
          status: m.status || "idle",
          createdProductId: m.createdProductId || null,
          errorMsg: m.errorMsg || null,
          imageUrl: typeof m.imageUrl === "string" && m.imageUrl.startsWith("http") ? m.imageUrl : null,
        }));
        const payload = {
          batchCategory,
          batchSupplier,
          batchSizePreset,
          batchSeason,
          batchBrand,
          batchDefaultSell,
          batchDefaultCost,
          warehouseId,
          targetCount: models.length,
          models: serializableModels,
          updatedAt: Date.now(),
        };
        localStorage.setItem(draftKey, JSON.stringify(payload));
        setHasDraft(true);
      } catch (e) {
        console.warn("Failed to autosave batch draft:", e);
      }
    }, 600);
    return () => clearTimeout(timer);
  }, [
    draftKey,
    batchCategory,
    batchSupplier,
    batchSizePreset,
    batchSeason,
    batchBrand,
    batchDefaultSell,
    batchDefaultCost,
    warehouseId,
    models,
  ]);

  // مسح المسودة وبدء دفعة جديدة
  function handleClearDraft() {
    try {
      localStorage.removeItem(draftKey);
    } catch {}
    setHasDraft(false);
    setModels(Array.from({ length: 5 }, (_, i) => createEmptyModel(i, batchBrand, batchDefaultSell, batchDefaultCost, currentSizes)));
    setTargetCount(5);
    toast.success("تم مسح المسودة وبدء دفعة جديدة فارغة");
  }

  // تحديث عدد الموديلات المطلوبة
  function handleSetCount(count) {
    const num = Math.min(Math.max(1, Number(count) || 1), MAX_MODELS_CAP);
    setTargetCount(num);
    setModels((prev) => {
      if (prev.length === num) return prev;
      if (prev.length < num) {
        const extra = Array.from({ length: num - prev.length }, (_, i) =>
          createEmptyModel(prev.length + i, batchBrand, batchDefaultSell, batchDefaultCost, currentSizes)
        );
        return [...prev, ...extra];
      }
      return prev.slice(0, num);
    });
  }

  // إضافة موديل واحد إضافي
  function handleAddOneModel() {
    if (models.length >= MAX_MODELS_CAP) {
      toast.error(`الحد الأقصى للدفعة الواحدة هو ${MAX_MODELS_CAP} موديل.`);
      return;
    }
    const nextIdx = models.length;
    setTargetCount(nextIdx + 1);
    setModels((prev) => [
      ...prev,
      createEmptyModel(nextIdx, batchBrand, batchDefaultSell, batchDefaultCost, currentSizes),
    ]);
  }

  // حذف موديل محدد
  function handleRemoveModel(id) {
    if (models.length <= 1) {
      toast.error("يجب الإبقاء على موديل واحد على الأقل في الدفعة");
      return;
    }
    setModels((prev) => prev.filter((m) => m.id !== id));
    setTargetCount((prev) => Math.max(1, prev - 1));
  }

  // تعديل حقل في موديل معين
  function updateModel(id, patch) {
    setModels((prev) => prev.map((m) => (m.id === id ? { ...m, ...patch } : m)));
  }

  // نسخ بيانات الموديل السابق
  function handleCopyPrevious(index) {
    if (index === 0) return;
    const prev = models[index - 1];
    updateModel(models[index].id, {
      brandId: prev.brandId,
      sellPrice: prev.sellPrice,
      costPrice: prev.costPrice,
      colors: [...prev.colors],
      sizeStock: { ...prev.sizeStock },
      colorMatrix: JSON.parse(JSON.stringify(prev.colorMatrix || {})),
    });
    toast.success(`تم نسخ بيانات الموديل رقم ${index} إلى الموديل رقم ${index + 1}`);
  }

  // تكرار هذا الموديل بالكامل لإنشاء موديل شبيه فوراً مع الحفاظ على مصفوفة الكميات
  function handleDuplicateModel(index) {
    if (models.length >= MAX_MODELS_CAP) {
      toast.error(`الحد الأقصى للدفعة الواحدة هو ${MAX_MODELS_CAP} موديل.`);
      return;
    }
    const current = models[index];
    const clone = {
      ...createEmptyModel(index + 1, current.brandId, current.sellPrice, current.costPrice, currentSizes),
      name: current.name ? `${current.name} (نسخة)` : "",
      brandId: current.brandId,
      sellPrice: current.sellPrice,
      costPrice: current.costPrice,
      colors: [...current.colors],
      sizeStock: { ...current.sizeStock },
      colorMatrix: JSON.parse(JSON.stringify(current.colorMatrix || {})),
    };
    setModels((prev) => {
      const next = [...prev];
      next.splice(index + 1, 0, clone);
      return next;
    });
    setTargetCount((prev) => prev + 1);
    toast.success(`تم إنشاء نسخة مكررة من الموديل رقم ${index + 1}`);
  }

  // تعديل كمية خلية واحدة في مصفوفة (اللون × المقاس) لموديل
  function updateCellQuantity(modelId, color, size, qty) {
    const num = Math.max(0, parseInt(qty, 10) || 0);
    setModels((prev) =>
      prev.map((m) => {
        if (m.id !== modelId) return m;
        const nextMatrix = { ...(m.colorMatrix || {}) };
        nextMatrix[color] = {
          ...(nextMatrix[color] || m.sizeStock || {}),
          [size]: num,
        };
        return { ...m, colorMatrix: nextMatrix };
      })
    );
  }

  // تطبيق سيريا / دستة متساوية على كل المقاسات والألوان في موديل
  function handleApplyPack(id, qtyPerSize) {
    const num = Math.max(0, parseInt(qtyPerSize, 10) || 0);
    const nextStock = Object.fromEntries(currentSizes.map((s) => [s, num]));
    setModels((prev) =>
      prev.map((m) => {
        if (m.id !== id) return m;
        const nextMatrix = {};
        const colors = m.colors.length > 0 ? m.colors : ["أساسي"];
        colors.forEach((c) => {
          nextMatrix[c] = Object.fromEntries(currentSizes.map((s) => [s, num]));
        });
        return { ...m, sizeStock: nextStock, colorMatrix: nextMatrix };
      })
    );
  }

  // تغيير صورة موديل
  function handlePickImage(id, file) {
    if (!file) return;
    const url = URL.createObjectURL(file);
    updateModel(id, { imageFile: file, imageUrl: url });
  }

  // إجمالي الإحصائيات الحية
  const stats = useMemo(() => {
    let pieces = 0;
    let validModels = 0;
    let savedModels = 0;
    for (const m of models) {
      if (m.status === "done") savedModels += 1;
      if (m.name.trim().length >= 2) validModels += 1;
      const colors = m.colors.length > 0 ? m.colors : ["أساسي"];
      for (const col of colors) {
        for (const s of currentSizes) {
          pieces += Number(m.colorMatrix?.[col]?.[s] ?? m.sizeStock?.[s] ?? 0);
        }
      }
    }
    return { pieces, validModels, savedModels, totalModels: models.length };
  }, [models, currentSizes]);

  // تنفيذ حفظ الدفعة
  async function handleSaveBatch() {
    if (isSaving) return;
    const targetWarehouse = warehouseId || activeWarehouses[0]?.id;
    if (!targetWarehouse) {
      toast.error("يرجى اختيار مخزن لاستلام رصيد الدفعة الافتتاحي");
      return;
    }

    // التحقق من تسمية الموديلات التي لم تُحفظ بعد
    const unSavedModels = models.filter((m) => m.status !== "done");
    if (unSavedModels.length === 0) {
      toast.success("جميع الموديلات في هذه الدفعة محفوظة بالفعل!");
      return;
    }

    const unNamed = unSavedModels.filter((m) => m.name.trim().length < 2);
    if (unNamed.length > 0) {
      toast.error(`هناك ${unNamed.length} موديل بدون اسم أو اسمه قصير جداً. يرجى تسمية جميع الموديلات.`);
      return;
    }

    // سعر بيع مخترع (كان البديل الصامت 100) يبيع الموديل بسعر لم يكتبه
    // التاجر. بلا سعر = خطأ بالاسم قبل أي حفظ، مش رقم من عندنا.
    const unPriced = unSavedModels.filter(
      (m) => !(Number(m.sellPrice) > 0) && !(Number(batchDefaultSell) > 0),
    );
    if (unPriced.length > 0) {
      toast.error(`هناك ${unPriced.length} موديل بدون سعر بيع (${unPriced.map((m) => m.name).join("، ")}). اكتب السعر أو السعر الافتراضي للدفعة.`);
      return;
    }

    setIsSaving(true);
    setSaveProgress({ current: 0, total: models.length });

    let createdCount = 0;
    const errors = [];

    for (let i = 0; i < models.length; i++) {
      const item = models[i];
      // تخطي الموديلات المحفوظة سابقاً لضمان عدم التكرار (Idempotency)
      if (item.status === "done") {
        createdCount += 1;
        continue;
      }

      setSaveProgress({ current: i + 1, total: models.length });
      updateModel(item.id, { status: "saving", errorMsg: null });

      try {
        // توليد تركيبات المقاسات والألوان لهذا الموديل بمصفوفة الكميات الفعلية
        const colors = item.colors.length > 0 ? item.colors : ["أساسي"];
        const variants = [];

        colors.forEach((col, ci) => {
          currentSizes.forEach((sz, si) => {
            const stockQty = Number(
              item.colorMatrix?.[col]?.[sz] ?? item.sizeStock?.[sz] ?? 0
            );
            variants.push({
              id: `row-${ci}-${si}`,
              color: col === "أساسي" ? "" : col,
              size: sz,
              sellPrice: Number(item.sellPrice) || Number(batchDefaultSell),
              costPrice: Number(item.costPrice) || Number(batchDefaultCost) || undefined,
              unitCost: Number(item.costPrice) || Number(batchDefaultCost) || undefined,
              stock: stockQty,
              autoBarcode: true,
            });
          });
        });

        const payloadForIntent = {
          name: item.name.trim(),
          variants: variants.map((v) => [v.color, v.size, v.sellPrice, v.stock]),
          warehouseId: targetWarehouse,
        };
        const intent = batchIntentsRef.current.take(item.id, payloadForIntent);
        const res = await catalogApi.createProduct(
          {
            name: item.name.trim(),
            categoryId: batchCategory || undefined,
            brandId: item.brandId || batchBrand || undefined,
            season: batchSeason || undefined,
            unitCost: item.costPrice || batchDefaultCost || undefined,
            description: batchSupplier
              ? `توريد من المورد: ${suppliers.data?.find((s) => s.id === batchSupplier)?.name || batchSupplier}`
              : "",
            variants,
          },
          { warehouseId: targetWarehouse, slugToken: intent.key, idempotencyKey: intent.key }
        );
        batchIntentsRef.current.done(item.id);

        const newProductId = res?.product?.id;
        if (newProductId && item.imageFile) {
          const { failed } = await uploadProductImages(newProductId, [item.imageFile]);
          if (failed?.length) {
            // الصورة بند من الحفظ: فشلها يتقال بالاسم، مش يتبتلع والموديل
            // يتعلم «تم» كأن كل حاجة وصلت.
            errors.push(`${item.name}: حُفظ الموديل لكن تعذّر رفع صورته`);
            toast.warning(`حُفظ موديل (${item.name}) لكن تعذّر رفع صورته — ارفعها من صفحة المنتج.`);
          }
        }

        updateModel(item.id, {
          status: "done",
          createdProductId: newProductId,
          errorMsg: null,
        });
        createdCount += 1;
      } catch (err) {
        const msg = err?.message || "تعذر الحفظ";
        updateModel(item.id, { status: "error", errorMsg: msg });
        errors.push(`${item.name}: ${msg}`);
      }
    }

    setIsSaving(false);

    if (createdCount === models.length) {
      try {
        localStorage.removeItem(draftKey);
      } catch {}
      setHasDraft(false);
      toast.success(`تم حفظ الدفعة بنجاح! تم إنشاء ${createdCount} موديل ببروفايلات وباركودات مستقلة.`);
      navigate("/cashier/products");
    } else {
      toast.error(
        `تم حفظ ${createdCount} من ${models.length} موديل. الأخطاء: ${errors.slice(0, 3).join("، ")}`
      );
    }
  }

  return (
    <div className="relative z-[3] mt-[-10px] flex flex-col gap-3 px-2 sm:px-4 lg:px-6 pb-16 w-full max-w-[1650px] mx-auto animate-up">
      {/* تنبيه استعادة المسودة التلقائية */}
      {hasDraft && (
        <div className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-emerald-200 bg-emerald-50 px-3.5 py-2 text-xs text-emerald-900 shadow-xs animate-in fade-in duration-300">
          <div className="flex items-center gap-3">
            <Check className="h-4 w-4 text-emerald-600 shrink-0" />
            <span className="font-semibold">المسودة محفوظة تلقائيًا في متصفحك: لن تضيع بياناتك حتى لو أغلقت الصفحة.</span>
          </div>
          <button
            type="button"
            onClick={handleClearDraft}
            className="text-xs font-bold text-emerald-800 underline hover:text-destructive transition-colors cursor-pointer"
          >
            مسح المسودة والبدء من جديد
          </button>
        </div>
      )}

      {/* شريط رأس وضع التوريد السريع والتبديل */}
      <div className="flex flex-wrap items-center justify-between gap-3 rounded-2xl border border-primary/30 bg-primary/5 p-4 shadow-sm">
        <div className="flex items-center gap-3">
          <div className="flex h-11 w-11 shrink-0 items-center justify-center rounded-xl bg-primary text-white shadow">
            <Layers className="h-6 w-6" />
          </div>
          <div>
            <h1 className="font-heading text-lg sm:text-xl font-bold text-foreground flex items-center gap-3">
              توريد دفعة موديلات سريعة (إدخال متعدد)
              <span className="rounded-full bg-primary/20 text-primary px-2.5 py-0.5 text-xs font-semibold">
                حتى {MAX_MODELS_CAP} موديل
              </span>
            </h1>
            <p className="text-xs text-muted-foreground mt-0.5">
              مناسب للبضاعة المستلمة من الموردين: أدخل عشرات الموديلات من نفس النوع في 5 دقائق مع تخصيص مقاسات وألوان كل موديل دون تكرار.
            </p>
          </div>
        </div>

        <div className="flex items-center gap-3">
          <Button
            type="button"
            variant="outline"
            size="sm"
            onClick={onSwitchToSingle}
            className="text-xs font-bold gap-3"
          >
            التبديل إلى موديل فردي مفصل
          </Button>
        </div>
      </div>

      {/* الكارت 1: إعدادات الدفعة المشتركة */}
      <div className={`${CARD} ${CARD_PAD} flex flex-col gap-3`}>
        <div className="flex flex-wrap items-center justify-between gap-3 pb-3 border-b border-border">
          <div className="flex items-center gap-3">
            <span className="h-2 w-2 rounded-full bg-[#C2410C]" />
            <h2 className="font-heading text-base font-bold text-foreground">بيانات الدفعة المشتركة (تُطبّق على كل الموديلات)</h2>
          </div>
          <span className="text-xs text-muted-foreground">تحدد مرة واحدة ولا تحتاج لتكرارها في كل موديل</span>
        </div>

        <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
          <FormField label="فئة البضاعة (النوع الموحد)">
            <NamedPicker
              items={categories.data ?? []}
              loading={categories.isLoading}
              value={batchCategory}
              onChange={setBatchCategory}
              onCreate={(name) => createCategory.mutateAsync(name)}
              noneLabel="اختر نوع الموديلات (مثل: بناطيل)"
              addLabel="+ فئة جديدة"
              placeholder="اسم الفئة"
            />
          </FormField>

          <FormField label="المورد (مصدر البضاعة والفاتورة)">
            <select
              value={batchSupplier}
              onChange={(e) => setBatchSupplier(e.target.value)}
              className={SELECT_TRIGGER}
            >
              <option value="">بدون مورد محدد</option>
              {(suppliers.data ?? []).map((s) => (
                <option key={s.id} value={s.id}>{s.name}</option>
              ))}
            </select>
          </FormField>

          <FormField label="نظام المقاسات المشترك للدفعة">
            <select
              value={batchSizePreset}
              onChange={(e) => setBatchSizePreset(e.target.value)}
              className={SELECT_TRIGGER}
            >
              {sizeChoices.map((p) => (
                <option key={p.key} value={p.key}>{p.label}</option>
              ))}
            </select>
          </FormField>

          <FormField label="الموسم">
            <SeasonPicker
              value={batchSeason}
              onChange={setBatchSeason}
              placeholder="اختر موسم الدفعة"
            />
          </FormField>

          <FormField label="العلامة / الشركة الافتراضية">
            <NamedPicker
              items={brands.data ?? []}
              loading={brands.isLoading}
              value={batchBrand}
              onChange={setBatchBrand}
              onCreate={(name) => createBrand.mutateAsync(name)}
              noneLabel="بدون علامة افتراضية"
              addLabel="+ علامة جديدة"
              placeholder="اسم العلامة"
            />
          </FormField>

          <FormField label="سعر البيع المقترح للموديل">
            <Input
              type="number"
              value={batchDefaultSell}
              onChange={(e) => setBatchDefaultSell(e.target.value)}
              className={INPUT}
              placeholder="مثال: 350"
            />
          </FormField>

          <FormField label="المخزن المستلم للرصيد">
            <select
              value={warehouseId}
              onChange={(e) => setWarehouseId(e.target.value)}
              className={SELECT_TRIGGER}
            >
              {activeWarehouses.map((w) => (
                <option key={w.id} value={w.id}>{w.name}</option>
              ))}
            </select>
          </FormField>

          <div className="flex flex-col gap-3">
            <span className="text-[13px] font-semibold text-muted-foreground">عدد الموديلات في هذه الدفعة</span>
            <div className="flex items-center gap-3">
              <Input
                type="number"
                min={1}
                max={MAX_MODELS_CAP}
                value={targetCount}
                onChange={(e) => handleSetCount(e.target.value)}
                className="h-[46px] w-24 text-center font-bold"
              />
              <div className="flex flex-wrap gap-1">
                {[5, 10, 20, 50].map((n) => (
                  <button
                    key={n}
                    type="button"
                    onClick={() => handleSetCount(n)}
                    className={cn(
                      "h-[46px] px-2.5 rounded-xl border text-xs font-semibold transition-colors",
                      targetCount === n ? "bg-primary text-white border-primary" : "bg-muted/40 hover:bg-muted text-foreground"
                    )}
                  >
                    {n}
                  </button>
                ))}
              </div>
            </div>
          </div>
        </div>
      </div>

      {/* الكارت 2: كروت الموديلات الحية المتزامنة */}
      <div className="flex flex-col gap-3">
        <div className="flex flex-wrap items-center justify-between gap-3 px-1">
          <div className="flex items-center gap-3">
            <Package className="h-5 w-5 text-primary" />
            <h3 className="font-heading text-base font-bold text-foreground">
              المعاينة الحية للموديلات ({models.length} موديل جاهز للإدخال)
            </h3>
          </div>
          <Button
            type="button"
            variant="outline"
            size="sm"
            onClick={handleAddOneModel}
            className="gap-3 font-bold text-xs"
          >
            <Plus className="h-4 w-4 text-primary" />
            + إضافة موديل آخر للدفعة
          </Button>
        </div>

        <div className="grid grid-cols-1 gap-3">
          {models.map((item, index) => {
            const itemTotalPieces = currentSizes.reduce((sum, s) => sum + Number(item.sizeStock[s] || 0), 0);

            return (
              <div
                key={item.id}
                className="rounded-2xl border border-border rounded-2xl border border-border bg-card shadow-card p-4 sm:p-5 shadow-sm transition-all hover:border-primary/50 relative"
              >
                {/* رأس كارت الموديل */}
                <div className="flex flex-wrap items-center justify-between gap-3 pb-3 mb-4 border-b border-border">
                  <div className="flex items-center gap-3">
                    <span className="flex h-7 w-7 items-center justify-center rounded-lg bg-primary/10 text-primary font-bold text-xs">
                      #{index + 1}
                    </span>
                    <span className="font-bold text-sm text-foreground">
                      {item.name.trim() || `موديل جديد رقم ${index + 1}`}
                    </span>
                    {item.status === "done" && (
                      <span className="inline-flex items-center gap-1 rounded-full bg-emerald-100 text-emerald-800 px-2 py-0.5 text-xs font-bold">
                        <Check className="h-3 w-3 text-emerald-600" /> تم الحفظ بنجاح
                      </span>
                    )}
                    {item.status === "error" && (
                      <span className="inline-flex items-center gap-1 rounded-full bg-rose-100 text-rose-800 px-2 py-0.5 text-xs font-bold" title={item.errorMsg}>
                        <AlertCircle className="h-3 w-3 text-rose-600" /> فشل: {item.errorMsg}
                      </span>
                    )}
                    <span className="text-xs text-muted-foreground">
                      ({itemTotalPieces} قطعة — {item.colors.length || "بدون"} ألوان)
                    </span>
                  </div>

                  <div className="flex items-center gap-3">
                    <button
                      type="button"
                      onClick={() => handleDuplicateModel(index)}
                      className="inline-flex h-8 items-center gap-3 rounded-lg border border-primary/30 bg-primary/10 px-2.5 text-xs font-semibold text-primary hover:bg-primary/20 transition-colors"
                      title="تكرار هذا الموديل بالكامل لإنشاء موديل شبيه"
                    >
                      <Copy className="h-3.5 w-3.5" />
                      تكرار الموديل
                    </button>
                    {index > 0 && (
                      <button
                        type="button"
                        onClick={() => handleCopyPrevious(index)}
                        className="inline-flex h-8 items-center gap-3 rounded-lg border border-border bg-muted/40 px-2.5 text-xs font-semibold text-muted-foreground hover:bg-muted hover:text-foreground transition-colors"
                        title="نسخ نفس ألوان ومقاسات وأسعار الموديل السابق"
                      >
                        <RefreshCw className="h-3.5 w-3.5" />
                        نسخ بيانات السابق
                      </button>
                    )}
                    <button
                      type="button"
                      onClick={() => handleRemoveModel(item.id)}
                      className="flex h-8 w-8 items-center justify-center rounded-lg text-muted-foreground hover:bg-destructive/10 hover:text-destructive transition-colors"
                      title="حذف هذا الموديل من الدفعة"
                    >
                      <Trash2 className="h-4 w-4" />
                    </button>
                  </div>
                </div>

                {/* جسم الموديل: الصورة على اليمين والحقول والمقاسات على اليسار */}
                <div className="grid grid-cols-1 lg:grid-cols-12 gap-3 items-start">
                  {/* رفع صورة الموديل السريعة (يمين في RTL) */}
                  <div className="lg:col-span-3">
                    <label className="flex flex-col items-center justify-center aspect-[4/3] rounded-xl border-2 border-dashed border-border bg-background hover:border-primary cursor-pointer overflow-hidden relative group transition-colors">
                      {item.imageUrl ? (
                        <>
                          <img src={item.imageUrl} alt="صورة الموديل" className="h-full w-full object-cover" />
                          <div className="absolute inset-0 bg-black/40 opacity-0 group-hover:opacity-100 flex items-center justify-center text-white text-xs font-bold transition-opacity">
                            تغيير الصورة
                          </div>
                        </>
                      ) : (
                        <div className="flex flex-col items-center justify-center gap-3 text-center p-3 text-muted-foreground">
                          <Upload className="h-6 w-6 text-primary" />
                          <span className="text-xs font-semibold text-foreground">صورة الموديل</span>
                          <span className="text-[10.5px]">اسحب أو اضغط للاختيار</span>
                        </div>
                      )}
                      <input
                        type="file"
                        accept="image/*"
                        className="hidden"
                        onChange={(e) => handlePickImage(item.id, e.target.files?.[0])}
                      />
                    </label>
                  </div>

                  {/* بيانات الموديل والتفاصيل */}
                  <div className="lg:col-span-9 flex flex-col gap-3">
                    <div className="grid gap-3 sm:grid-cols-4">
                      <div className="flex flex-col gap-1 sm:col-span-2">
                        <span className="text-xs font-semibold text-foreground">اسم أو كود الموديل *</span>
                        <Input
                          value={item.name}
                          onChange={(e) => updateModel(item.id, { name: e.target.value })}
                          placeholder="مثال: بنطلون جينز وايد ليج كود 402"
                          className="h-10 text-sm"
                          disabled={item.status === "done"}
                        />
                      </div>

                      <div className="flex flex-col gap-1">
                        <span className="text-xs font-semibold text-foreground">سعر البيع (ج.م)</span>
                        <Input
                          type="number"
                          value={item.sellPrice}
                          onChange={(e) => updateModel(item.id, { sellPrice: e.target.value })}
                          placeholder={batchDefaultSell}
                          className="h-10 text-sm"
                          disabled={item.status === "done"}
                        />
                      </div>

                      <div className="flex flex-col gap-1">
                        <span className="text-xs font-semibold text-foreground">سعر التكلفة (ج.م)</span>
                        <Input
                          type="number"
                          value={item.costPrice}
                          onChange={(e) => updateModel(item.id, { costPrice: e.target.value })}
                          placeholder={batchDefaultCost}
                          className="h-10 text-sm"
                          disabled={item.status === "done"}
                        />
                      </div>
                    </div>

                    {/* الألوان المتوفرة لهذا الموديل */}
                    <div className="flex flex-col gap-3">
                      <span className="text-xs font-semibold text-foreground">الألوان المتوفرة في هذا الموديل:</span>
                      <div className="flex flex-wrap gap-3">
                        {shopOptions.colours.map((c) => {
                          const on = item.colors.includes(c.name);
                          return (
                            <button
                              key={c.name}
                              type="button"
                              onClick={() => {
                                const next = on
                                  ? item.colors.filter((x) => x !== c.name)
                                  : [...item.colors, c.name];
                                updateModel(item.id, { colors: next });
                              }}
                              className={cn(
                                "flex items-center gap-3 rounded-lg border px-2 py-1 text-xs font-semibold transition-all",
                                on ? "bg-primary/10 border-primary text-primary ring-1 ring-primary" : "bg-muted/30 border-border text-foreground hover:bg-muted"
                              )}
                            >
                              <span className="h-3 w-3 rounded-full border border-black/10" style={{ backgroundColor: c.hex ?? "#ccc" }} />
                              {c.name}
                            </button>
                          );
                        })}
                      </div>
                    </div>

                    {/* المقاسات والكميات */}
                    <div className="flex flex-col gap-3 bg-muted/20 p-2.5 rounded-xl border border-border/60">
                      <div className="flex flex-wrap items-center justify-between gap-3">
                        <span className="text-xs font-semibold text-foreground">توزيع الكميات على المقاسات:</span>
                        <div className="flex items-center gap-1">
                          <span className="text-[11px] text-muted-foreground">توزيع سيريا متساوية:</span>
                          {[1, 2, 3, 5, 10].map((q) => (
                            <button
                              key={q}
                              type="button"
                              onClick={() => handleApplyPack(item.id, q)}
                              className="h-5 px-1.5 rounded border border-border bg-card text-[10px] font-bold hover:bg-primary/10 hover:text-primary transition-colors"
                              title={`تحديد ${q} قطعة لكل مقاس`}
                            >
                              {q}
                            </button>
                          ))}
                        </div>
                      </div>

                      <div className="flex flex-wrap gap-3 pt-1">
                        {currentSizes.map((sz) => (
                          <label key={sz} className="flex flex-col items-center gap-1 rounded-2xl border border-border bg-card shadow-card px-2 py-1.5 rounded-lg border border-border shadow-xs">
                            <span className="text-[11px] font-bold text-foreground">{sz}</span>
                            <input
                              type="number"
                              min={0}
                              value={item.sizeStock[sz] ?? 0}
                              onChange={(e) => {
                                const val = Number(e.target.value) || 0;
                                updateModel(item.id, {
                                  sizeStock: { ...item.sizeStock, [sz]: val },
                                });
                              }}
                              className="h-7 w-14 text-center rounded border border-input text-xs font-bold"
                            />
                          </label>
                        ))}
                      </div>

                      {/* مصفوفة تفصيل الكميات لكل لون ومقاس عند وجود أكثر من لون */}
                      {item.colors.length > 1 && (
                        <div className="mt-3 flex flex-col gap-3 rounded-xl border border-primary/20 bg-primary/5 p-3">
                          <div className="flex flex-wrap items-center justify-between gap-1">
                            <span className="text-xs font-bold text-foreground">
                              مصفوفة تفصيل الكميات لكل لون ومقاس (Color × Size Matrix):
                            </span>
                            <span className="text-[11px] text-muted-foreground">
                              خصص كمية كل مقاس للون المستقل
                            </span>
                          </div>

                          <div className="overflow-auto scroll-slim" style={{ maxHeight: TABLE_SCROLL_MAX_HEIGHT_PX }}>
                            <table className="w-full text-center text-xs">
                              <thead className="sticky top-0 z-10 bg-card">
                                <tr className="border-b border-border/60 text-muted-foreground">
                                  <th scope="col" className="num h-8 w-10 px-2.5 py-0 text-center font-semibold">م</th>
                                  <th className="h-8 px-2.5 py-0 text-right">اللون</th>
                                  {currentSizes.map((sz) => (
                                    <th key={sz} className="h-8 px-2.5 py-0">{sz}</th>
                                  ))}
                                  <th className="h-8 px-2.5 py-0 text-primary font-bold">المجموع</th>
                                </tr>
                              </thead>
                              <tbody className="divide-y divide-border/40">
                                {item.colors.map((col, index) => {
                                  const colPieces = currentSizes.reduce(
                                    (acc, sz) => acc + Number(item.colorMatrix?.[col]?.[sz] ?? item.sizeStock?.[sz] ?? 0),
                                    0
                                  );
                                  return (
                                    <tr key={col}>
                                      <td className="num h-[34px] px-2.5 py-0 text-center text-xs text-muted-foreground">{index + 1}</td>
                                      <td className="h-[34px] px-2.5 py-0 text-right font-semibold text-foreground">
                                        <span className="flex items-center gap-3">
                                        <span
                                          className="h-2.5 w-2.5 rounded-full border border-black/10 shrink-0"
                                          style={{ backgroundColor: shopOptions.colours.find((c) => c.name === col)?.hex ?? "#888" }}
                                        />
                                        <span>{col}</span>
                                        </span>
                                      </td>
                                      {currentSizes.map((sz) => (
                                        <td key={sz} className="h-[34px] px-2.5 py-0">
                                          <input
                                            type="number"
                                            min={0}
                                            value={item.colorMatrix?.[col]?.[sz] ?? item.sizeStock?.[sz] ?? 0}
                                            onChange={(e) => updateCellQuantity(item.id, col, sz, e.target.value)}
                                            className="h-7 w-12 rounded border border-border bg-card text-center text-xs font-semibold focus:border-primary focus:outline-none"
                                            disabled={item.status === "done"}
                                          />
                                        </td>
                                      ))}
                                      <td className="h-[34px] px-2.5 py-0 font-bold text-primary tabular-nums"> {colPieces} </td> </tr> ); })} <TableFillerRows rowCount={item.colors.length} columns={currentSizes.length + 2} ariaHidden /> </tbody> </table> </div> </div> )} </div> </div> </div> </div> ); })} </div> </div> {/* شريط الإجراءات السفلي المريح */} <div className={`${CARD} p-4 sm:p-5 flex flex-wrap items-center justify-between gap-3 border border-[#e6e1da] bg-card sticky bottom-4 z-20 shadow-xl`}> <div className="flex flex-wrap items-center gap-3">
          <div className="flex items-center gap-3">
            <span className="font-bold text-foreground text-sm sm:text-base">ملخص الدفعة:</span>
            <span className="rounded-lg bg-primary/10 px-2.5 py-1 text-xs font-bold text-primary">
              {stats.validModels} من {stats.totalModels} موديل جاهز
            </span>
          </div>
          <span className="text-xs text-muted-foreground">
            إجمالي البضاعة: <strong>{stats.pieces}</strong> قطعة
          </span>
          {batchSupplier && (
            <span className="text-xs text-muted-foreground flex items-center gap-1">
              <Truck className="h-3.5 w-3.5 text-primary" />
              المورد: {suppliers.data?.find((s) => s.id === batchSupplier)?.name}
            </span>
          )}
        </div>

        <div className="flex items-center gap-3">
          <button
            type="button"
            onClick={onSwitchToSingle}
            className="h-11 px-4 rounded-xl border border-border bg-card text-xs sm:text-sm font-semibold text-foreground hover:bg-muted"
          >
            إلغاء
          </button>
          <button
            type="button"
            className={PRIMARY_BTN}
            disabled={isSaving || stats.validModels === 0 || (stats.savedModels === models.length && models.length > 0)}
            onClick={handleSaveBatch}
            style={{ width: "auto", minWidth: "200px" }}
          >
            {isSaving ? (
              <span className="flex items-center gap-3">
                <RefreshCw className="h-4 w-4 animate-spin" />
                جاري حفظ موديل {saveProgress.current} من {saveProgress.total}…
              </span>
            ) : stats.savedModels > 0 && stats.savedModels < models.length ? (
              <span className="flex items-center gap-3">
                <Sparkles className="h-4 w-4" />
                متابعة حفظ المتبقي ({models.length - stats.savedModels} موديل)
              </span>
            ) : stats.savedModels === models.length && models.length > 0 ? (
              <span className="flex items-center gap-3 text-white">
                <Check className="h-4 w-4" />
                تم حفظ جميع الموديلات ({models.length})
              </span>
            ) : (
              <span className="flex items-center gap-3">
                <Check className="h-4 w-4" />
                حفظ وتوليد الدفعة ({models.length} موديل — {stats.pieces} قطعة)
              </span>
            )}
          </button>
        </div>
      </div>
    </div>
  );
}
