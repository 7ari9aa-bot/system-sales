import { useNavigate } from "react-router-dom";
import { useRef, useState } from "react";
import { toast } from "sonner";
import ProductForm from "@/cashier/components/products/ProductForm";
import { nextProductSeed } from "@/cashier/components/products/productSeed";
import BarcodeLabelsDialog from "@/cashier/components/products/BarcodeLabelsDialog";
import { GLOW, PAGE } from "@/cashier/components/products/formStyles";
import { useCreateProduct, useUpdateProduct } from "@/cashier/api/useCatalogWrite";
import { retryFailedImages, uploadProductImages } from "@/cashier/api/productImage";
import { createSaveGuard } from "@/cashier/lib/saveOnce";
import { PRODUCTS_WRITE, mayWrite, usePermissions } from "@/cashier/lib/usePermissions";

// شاشة إضافة / تعديل منتجات (تؤدي الإدخال الفردي والمتعدد من شاشة واحدة).
export default function ProductEditor({ product }) {
  const navigate = useNavigate();
  const [labels, setLabels] = useState(null);
  const [formKey, setFormKey] = useState(0);
  // بيانات المحل اللي بتتكرر (موسم/فئة/ماركة/خامة) بتفضل في النموذج بعد الحفظ، فإدخال الموديل اللي بعده
  // ما بيحتاجش يختارها من الأول. اللي بيخص المنتج نفسه بيتفضّى.
  const [seed, setSeed] = useState(null);
  const isEdit = !!product;
  const create = useCreateProduct();
  const update = useUpdateProduct(product?.id);
  // الحفظ محتاج products:write — نفس الكود اللي الخادم بيطلبه على كل مسار كتابة في الكتالوج.
  // الموظف اللي معاه قراءة بس بيشوف الشاشة ويقراها، بدل ما يملا النموذج كله وياخد 403 في الآخر.
  const access = usePermissions();
  const canWrite = mayWrite(access, PRODUCTS_WRITE);

  // الإضافة تُحفظ في الباك (منتج + تركيبات + باركود + رصيد افتتاحي) ثم يتفعّل المنتج ليظهر في شاشة البيع.
  // التعديل يُرسل الفرق فقط (بيانات المنتج وسعر/كود/باركود كل تركيبة وتركيبات جديدة). الرصيد يتغيّر بالجرد وحركات المخزون.
  // حُفظ المنتج خلاص، فأي صورة تفشل ما تلغيش الحفظ: نرفع الباقي ونقول بالاسم أنهي صورة لم تُرفع.
  // تقدم الرفع لكل صورة: الشاشة بتعرض "جاري الرفع/تم/فشل" لكل صورة، والفاشل بيتعاد لوحده.
  const [uploadProgress, setUploadProgress] = useState({});
  const [failedPhotos, setFailedPhotos] = useState([]);
  // The product just created in add mode: retrying failed photos used to read
  // product?.id (undefined here) and silently do nothing.
  const [createdProductId, setCreatedProductId] = useState(null);

  async function uploadPhotos(productId, files) {
    if (!files?.length) return true;
    if (!productId) {
      toast.error("حُفظ المنتج لكن الصور لم تُرفع (تعذّر تحديد المنتج). افتح المنتج وأضفها من التعديل.");
      return false;
    }
    setUploadProgress({});
    const { failed } = await uploadProductImages(productId, files, {
      onProgress: (index, state) => setUploadProgress((prev) => ({ ...prev, [index]: state })),
    });
    setFailedPhotos(failed);
    if (failed.length === 0) return true;
    toast.error(`حُفظ المنتج لكن ${failed.length} صورة لم تُرفع: ${failed.map((f) => `${f.name} (${f.message})`).join("، ")}`);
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
    if (!canWrite) {
      toast.error("اطلب من صاحب المحل يفتح لك صلاحية إضافة وتعديل المنتجات.");
      return;
    }
    try {
      if (Array.isArray(values?.batchModels) && values.batchModels.length > 0) {
        const models = values.batchModels;
        let createdCount = 0;
        let totalPieces = 0;
        for (const m of models) {
          // استكمال من حيث توقف: تخطي الموديلات المحفوظة مسبقاً بنجاح
          if (m.status === "done" && m.createdProductId) {
            createdCount++;
            totalPieces += (m.variants ?? []).reduce((sum, v) => sum + Number(v.stock || 0), 0);
            continue;
          }

          // مفتاح عدم التكرار Idempotency-Key
          const idempotencyKey = m.idempotencyKey || `intake-${m.id || Date.now()}-${encodeURIComponent(m.name)}`;

          try {
            values.onModelStatusChange?.(m.id, { status: "saving", errorMsg: null });
            const created = await create.mutateAsync({
              name: m.name,
              description: m.description || "",
              categoryId: m.categoryId,
              brandId: m.brandId,
              season: m.season,
              material: m.material || "",
              threshold: m.threshold || "0",
              unitCost: m.unitCost,
              targetGender: m.targetGender,
              variants: m.variants,
              warehouses: m.warehouses,
              warehouseId: m.warehouseId,
              idempotencyKey,
            });

            // رفع صور الموديل مع رصد الأخطاء لكل موديل على حدة
            if (m.imageFiles?.length) {
              const { failed } = await uploadProductImages(created?.product?.id, m.imageFiles);
              if (failed.length) {
                values.onModelStatusChange?.(m.id, { failedPhotos: failed });
                toast.warning(`حُفظ الموديل (${m.name}) لكن تعذّر رفع ${failed.length} صورة`);
              }
            }

            // تنبيهات فشل توزيع المخزون
            const split = created?.distribution;
            if (split?.failed?.length) {
              values.onModelStatusChange?.(m.id, { failedDistribution: split.failed });
              toast.warning(`حُفظ الموديل (${m.name}) لكن تعذّر توزيع رصيد المخازن: ${split.failed.map((f) => `${f.warehouseName}: ${f.message}`).join("، ")}`);
            }

            createdCount++;
            totalPieces += (m.variants ?? []).reduce((sum, v) => sum + Number(v.stock || 0), 0);
            values.onModelStatusChange?.(m.id, { status: "done", createdProductId: created?.product?.id, errorMsg: null });
          } catch (modelErr) {
            values.onModelStatusChange?.(m.id, { status: "error", errorMsg: modelErr?.message ?? String(modelErr) });
            toast.error(`توقف الحفظ عند موديل (${m.name}): ${modelErr?.message ?? "خطأ في الحفظ"}. تم حفظ ${createdCount} موديل بنجاح ويمكنك إكمال الباقي.`);
            return;
          }
        }
        toast.success(`تم حفظ الدفعة بنجاح! تم إنشاء ${createdCount} موديل (${totalPieces} قطعة) في النظام.`);
        values.onBatchComplete?.();
        setSeed(nextProductSeed(models[0]));
        setFormKey((k) => k + 1);
        return;
      }

      if (!isEdit) {
        const idempotencyKey = values.idempotencyKey || `intake-single-${Date.now()}-${encodeURIComponent(values.name)}`;
        const created = await create.mutateAsync({
          name: values.name,
          description: values.description,
          categoryId: values.categoryId,
          brandId: values.brandId,
          season: values.season,
          material: values.material,
          threshold: values.threshold,
          unitCost: values.unitCost,
          targetGender: values.targetGender,
          variants: values.variants,
          warehouses: values.warehouses,
          warehouseId: values.warehouseId,
          idempotencyKey,
        });
        setCreatedProductId(created?.product?.id ?? null);
        const photosOk = await uploadPhotos(created?.product?.id, values.imageFiles);
        if (photosOk) {
          // جسر ما بعد التعريف: المنتج اتعرّف، والكمية مكانها المشتريات —
          // الزر يفتح «وصلت بضاعة» على مصفوفة المنتج ده نفسه.
          const pieces = (values.variants ?? []).reduce((sum, v) => sum + Number(v.stock || 0), 0);
          toast.success(
            pieces > 0
              ? "تم حفظ المنتج ورصيده الافتتاحي في النظام — وحُفظ الموسم والفئة والماركة للمنتج التالي"
              : "اتعرّف المنتج من غير كمية. سجّل اللي وصل من المشتريات «وصلت بضاعة».",
            created?.product?.id
              ? {
                  action: {
                    label: "تسجيل وصول بضاعة",
                    onClick: () => navigate(`/cashier/purchases?product=${encodeURIComponent(created.product.id)}`),
                  },
                }
              : undefined,
          );
        }
        // التوزيع على مخازن تانية بيتم بعد الحفظ؛ اللي فشل بيتقال بالاسم بدل ما يضيع في صمت.
        const split = created?.distribution;
        if (split?.planned?.length) {
          const failed = split.failed ?? [];
          if (failed.length) {
            toast.error(`حُفظ المنتج لكن ${failed.length} توزيع مخزن لم يُسجَّل: ${failed.map((f) => `${f.warehouseName} ${f.quantity}`).join("، ")}. سجّلها من شاشة المخزون.`);
          } else {
            toast.success(`الرصيد الافتتاحي اتوزّع على ${new Set(split.planned.map((m) => m.warehouseName)).size + 1} مخازن`);
          }
        }
        values.onBatchComplete?.();
        setSeed(nextProductSeed(values));
        setFormKey((k) => k + 1);
        return;
      }
      const { changed } = await update.mutateAsync({
        before: product,
        after: {
          ...values,
          unitCost: values.unitCost,
          targetGender: values.targetGender,
        },
        warehouseId: values.warehouseId,
      });
      const hasPhotos = values.imageFiles?.length > 0;
      const photosOk = await uploadPhotos(product.id, values.imageFiles);
      if (photosOk) {
        toast.success(changed || hasPhotos ? "تم حفظ تعديلات المنتج" : "لا توجد تعديلات لحفظها");
        navigate("/cashier/products");
      }
      // Photos failed: stay here so «إعادة رفع الصور» is reachable instead of
      // abandoning the failure state by navigating away.
    } catch (e) {
      toast.error(e?.message ?? "تعذّر حفظ المنتج");
    }
  }

  function handleCancel() {
    // One misclick used to wipe the whole intake (batch models + photos).
    if (!window.confirm("إلغاء النموذج؟ كل اللي كتبته هيتمسح ومش هيتحفظ.")) return;
    if (isEdit) navigate("/cashier/products");
    else setFormKey((k) => k + 1);
  }

  return (
    <div className={PAGE}>
      <div className={GLOW} />

      <ProductForm
        key={formKey}
        product={product}
        seed={seed}
        onCancel={handleCancel}
        onPrintLabels={(rows) => setLabels({ rows, name: product?.name ?? "منتج جديد" })}
        onSubmit={handleSubmit}
        canWrite={canWrite}
        isSaving={isSaving}
        uploadProgress={uploadProgress}
        failedPhotos={failedPhotos.length}
        onRetryFailed={async () => {
          const id = product?.id ?? createdProductId;
          if (!id) {
            toast.error("تعذّر تحديد المنتج لإعادة رفع الصور. افتح المنتج وأضفها من التعديل.");
            return;
          }
          setUploadProgress({});
          const { failed } = await retryFailedImages(id, failedPhotos, {
            onProgress: (index, state) => setUploadProgress((prev) => ({ ...prev, [index]: state })),
          });
          setFailedPhotos(failed);
          if (failed.length === 0) toast.success("رُفعت كل الصور");
        }}
      />

      <BarcodeLabelsDialog open={!!labels} onOpenChange={(o) => !o && setLabels(null)} rows={labels?.rows ?? []} productName={labels?.name ?? ""} />
    </div>
  );
}