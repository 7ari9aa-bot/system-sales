import { useNavigate } from "react-router-dom";
import { useRef, useState } from "react";
import { toast } from "sonner";
import { Layers, Shirt } from "lucide-react";
import ProductForm from "@/cashier/components/products/ProductForm";
import BatchProductIntake from "@/cashier/components/products/BatchProductIntake";
import { nextProductSeed } from "@/cashier/components/products/productSeed";
import BarcodeLabelsDialog from "@/cashier/components/products/BarcodeLabelsDialog";
import { GLOW, PAGE } from "@/cashier/components/products/formStyles";
import { useCreateProduct, useUpdateProduct } from "@/cashier/api/useCatalogWrite";
import { retryFailedImages, uploadProductImages } from "@/cashier/api/productImage";
import { createSaveGuard } from "@/cashier/lib/saveOnce";
import { cn } from "@/cashier/lib/utils";

// شاشة إضافة / تعديل منتج (تُستخدم من مسار الإضافة ومسار التعديل).
export default function ProductEditor({ product }) {
  const navigate = useNavigate();
  const [mode, setMode] = useState("single");
  const [labels, setLabels] = useState(null);
  const [formKey, setFormKey] = useState(0);
  // بيانات المحل اللي بتتكرر (موسم/فئة/ماركة/خامة) بتفضل في النموذج بعد الحفظ، فإدخال الموديل اللي بعده
  // ما بيحتاجش يختارها من الأول. اللي بيخص المنتج نفسه بيتفضّى.
  const [seed, setSeed] = useState(null);
  const isEdit = !!product;
  const create = useCreateProduct();
  const update = useUpdateProduct(product?.id);

  // الإضافة تُحفظ في الباك (منتج + تركيبات + باركود + رصيد افتتاحي) ثم يتفعّل المنتج ليظهر في شاشة البيع.
  // التعديل يُرسل الفرق فقط (بيانات المنتج وسعر/كود/باركود كل تركيبة وتركيبات جديدة). الرصيد يتغيّر بالجرد وحركات المخزون.
  // المنتج اتحفظ خلاص، فأي صورة تفشل ما تلغيش الحفظ: نرفع الباقي ونقول بالاسم أنهي صورة ما اترفعتش.
  // تقدم الرفع لكل صورة: الشاشة بتعرض "جاري الرفع/تم/فشل" لكل صورة، والفاشل بيتعاد لوحده.
  const [uploadProgress, setUploadProgress] = useState({});
  const [failedPhotos, setFailedPhotos] = useState([]);

  async function uploadPhotos(productId, files) {
    if (!files?.length) return true;
    if (!productId) {
      toast.error("المنتج اتحفظ لكن الصور ما اترفعتش (تعذّر تحديد المنتج). افتح المنتج وأضفها من التعديل.");
      return false;
    }
    setUploadProgress({});
    const { failed } = await uploadProductImages(productId, files, {
      onProgress: (index, state) => setUploadProgress((prev) => ({ ...prev, [index]: state })),
    });
    setFailedPhotos(failed);
    if (failed.length === 0) return true;
    toast.error(`المنتج اتحفظ لكن ${failed.length} صورة ما اترفعتش: ${failed.map((f) => `${f.name} (${f.message})`).join("، ")}`);
    return false;
  }

  // ضغطة تانية أثناء الحفظ بترجّع نفس الطلب بدل ما تعمل منتج تاني بنفس الاسم.
  const saveGuard = useRef(null);
  if (saveGuard.current === null) saveGuard.current = createSaveGuard((values) => save(values));
  const isSaving = create.isPending || update.isPending;

  function handleSubmit(values) {
    return saveGuard.current(values);
  }

  async function save(values) {
    try {
      if (!isEdit) {
        const created = await create.mutateAsync({ name: values.name, description: values.description, categoryId: values.categoryId, brandId: values.brandId, season: values.season, material: values.material, threshold: values.threshold, variants: values.variants, warehouses: values.warehouses, warehouseId: values.warehouseId });
        const photosOk = await uploadPhotos(created?.product?.id, values.imageFiles);
        if (photosOk) toast.success("تم حفظ المنتج في النظام وهو متاح الآن في شاشة البيع — وحُفظ الموسم والفئة والماركة والخامة للمنتج التالي");
        // التوزيع على مخازن تانية بيتم بعد الحفظ؛ اللي فشل بيتقال بالاسم بدل ما يضيع في صمت.
        const split = created?.distribution;
        if (split?.planned?.length) {
          const failed = split.failed ?? [];
          if (failed.length) {
            toast.error(`المنتج اتحفظ لكن ${failed.length} توزيع مخزن ما اتسجلش: ${failed.map((f) => `${f.warehouseName} ${f.quantity}`).join("، ")}. سجّلها من شاشة المخزون.`);
          } else {
            toast.success(`الرصيد الافتتاحي اتوزّع على ${new Set(split.planned.map((m) => m.warehouseName)).size + 1} مخازن`);
          }
        }
        setSeed(nextProductSeed(values));
        setFormKey((k) => k + 1);
        return;
      }
      const { changed } = await update.mutateAsync({ before: product, after: values, warehouseId: values.warehouseId });
      const hasPhotos = values.imageFiles?.length > 0;
      const photosOk = await uploadPhotos(product.id, values.imageFiles);
      if (photosOk) toast.success(changed || hasPhotos ? "تم حفظ تعديلات المنتج" : "لا توجد تعديلات لحفظها");
      navigate("/cashier/products");
    } catch (e) {
      toast.error(e?.message ?? "تعذّر حفظ المنتج");
    }
  }

  function handleCancel() {
    if (isEdit) navigate("/cashier/products");
    else setFormKey((k) => k + 1);
  }

  return (
    <div className={PAGE}>
      <div className={GLOW} />

      {!isEdit && (
        <div className="relative z-10 mx-auto max-w-[1650px] px-2 sm:px-4 lg:px-6 mb-3 mt-[-22px]">
          <div className="flex flex-col items-center justify-center gap-1.5">
            <div className="inline-flex items-center rounded-2xl border-2 border-[#e6e1da] bg-white p-1.5 shadow-md">
              <button
                type="button"
                onClick={() => setMode("single")}
                className={cn(
                  "flex items-center gap-2 rounded-xl px-4 py-2 sm:px-6 sm:py-2.5 text-xs sm:text-sm font-bold transition-all cursor-pointer",
                  mode === "single"
                    ? "bg-[#E8761A] text-white shadow-sm"
                    : "text-[#6b6358] hover:text-[#2a2622] hover:bg-[#faf9f7]"
                )}
              >
                <Shirt className="h-4 w-4" />
                <span>إدخال فردي (موديل واحد بعدد القطع والمقاسات)</span>
              </button>

              <button
                type="button"
                onClick={() => setMode("batch")}
                className={cn(
                  "flex items-center gap-2 rounded-xl px-4 py-2 sm:px-6 sm:py-2.5 text-xs sm:text-sm font-bold transition-all cursor-pointer",
                  mode === "batch"
                    ? "bg-[#E8761A] text-white shadow-sm"
                    : "text-[#6b6358] hover:text-[#2a2622] hover:bg-[#faf9f7]"
                )}
              >
                <Layers className="h-4 w-4" />
                <span>إدخال متعدد (دفعة موديلات حتى 1,000 موديل)</span>
              </button>
            </div>
            <p className="text-[12px] text-[#8a8277]">
              {mode === "single"
                ? "إدخال موديل واحد محدد، تحديد عدد القطع الإجمالي، وتوزيعها على المقاسات."
                : "إدخال دفعات وفواتير البضاعة الكبيرة حتى 1000 موديل بنفس الفئة والمقاسات معاً."}
            </p>
          </div>
        </div>
      )}

      {!isEdit && mode === "batch" ? (
        <BatchProductIntake onSwitchToSingle={() => setMode("single")} />
      ) : (
        <ProductForm
          key={formKey}
          product={product}
          seed={seed}
          onCancel={handleCancel}
          onPrintLabels={(rows) => setLabels({ rows, name: product?.name ?? "منتج جديد" })}
          onSubmit={handleSubmit}
          isSaving={isSaving}
          uploadProgress={uploadProgress}
          failedPhotos={failedPhotos.length}
          onSwitchToBatch={() => setMode("batch")}
          onRetryFailed={async () => {
            const id = product?.id;
            if (!id) return;
            setUploadProgress({});
            const { failed } = await retryFailedImages(id, failedPhotos, {
              onProgress: (index, state) => setUploadProgress((prev) => ({ ...prev, [index]: state })),
            });
            setFailedPhotos(failed);
            if (failed.length === 0) toast.success("كل الصور اترفعت");
          }}
        />
      )}

      <BarcodeLabelsDialog open={!!labels} onOpenChange={(o) => !o && setLabels(null)} rows={labels?.rows ?? []} productName={labels?.name ?? ""} />
    </div>
  );
}