import { useId, useRef } from "react";
import { saveButtonState } from "@/cashier/lib/saveOnce";
import { ChevronLeft, ChevronRight, Download, ImageOff, Plus, Sparkles, Trash2, X } from "lucide-react";
import { MAX_IMAGES_PER_SKU } from "@/cashier/lib/productImageRules";
import {
  CARD,
  CARD_PAD,
  CTA_ICON,
  CTA_PRIMARY,
  CTA_ROW,
  DROP_ZONE,
  PIC,
  SIDE,
  THUMB,
  THUMBS,
} from "@/cashier/components/products/formStyles";

// عمود صور المنتج: الصورة الرئيسية، الصور المحفوظة في النظام، الصور الجديدة قبل الرفع، وأزرار الحفظ والإلغاء.
// لا توجد صورة افتراضية مزيفة: لو المنتج بلا صور نعرض حالة فارغة صريحة.
export default function ProductImageCard({
  saved = [],
  picked = [],
  maxImages = MAX_IMAGES_PER_SKU,
  onPickImages,
  onRemovePicked,
  // صور محفوظة: حذف، ترتيب، وربط بلون — كلها بتحفظ على السيرفر من غير إعادة رفع.
  colors = [],
  onDeleteSaved,
  onMoveSaved,
  onBindSaved,
  // تقدم الرفع لكل صورة: { [index]: { status, message } }
  progress = {},
  failedCount = 0,
  onRetryFailed,
  canSave,
  isSaving = false,
  onSave,
  onCancel,
  embedded = false,
  showSaveButtons = true,
}) {
  const inputRef = useRef(null);
  // معرّف واحد للتلميح عشان الزرار يوصّله بـaria-describedby (كيبورد وقارئ شاشة).
  const infoId = useId();
  const total = saved.length + picked.length;
  const full = total >= maxImages;
  const openPicker = () => !full && inputRef.current?.click();
  const main = saved[0]?.url ?? picked[0]?.url ?? null;
  const state = saveButtonState({ canSave, isSaving });

  return (
    <div
      className={
        embedded
          ? "flex flex-col gap-[3px] rounded-2xl border p-4 sm:p-5 shadow-sm border-border bg-background"
          : `${CARD} ${CARD_PAD} ${SIDE}`
      }
    >
      <div className="flex items-center justify-between gap-[3px] pb-3 border-b border-border">
        <div className="flex items-center gap-[3px]">
          <span className="h-2 w-2 rounded-full bg-[#C2410C]" />
          <span className="font-heading text-[15px] font-bold text-foreground">صور الموديل</span>
          <div className="relative group/info">
            <button
              type="button"
              aria-describedby={infoId}
              className="flex h-5 w-5 items-center justify-center rounded-full bg-amber-500/15 text-amber-600 hover:bg-amber-500/25 transition-colors cursor-help focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-amber-500 focus-visible:ring-offset-1"
              aria-label="معلومات عن أهمية صور الموديل للذكاء الاصطناعي"
            >
              <Sparkles className="h-3 w-3" />
            </button>
            <div
              id={infoId}
              role="tooltip"
              className="pointer-events-none absolute bottom-full mb-2 start-1/2 -translate-x-1/2 rtl:translate-x-1/2 z-50 w-72 rounded-xl border border-amber-500/30 bg-[#2a2622] p-3 text-xs text-white shadow-xl opacity-0 group-hover/info:opacity-100 group-hover/info:pointer-events-auto group-focus-within/info:opacity-100 group-focus-within/info:pointer-events-auto transition-all duration-200"
            >
              <p className="font-bold text-[12px] text-amber-300 mb-1 flex items-center gap-1">
                <Sparkles className="h-3.5 w-3.5 text-amber-400" /> لماذا تعد صور الموديلات ضرورية؟
              </p>
              <p className="text-[11.5px] leading-relaxed text-zinc-200">
                يستخدم الذكاء الاصطناعي (AI) صور الموديلات للتعرّف البصري عليها ومطابقتها فوراً عندما يرسل العميل صورة في محادثات واتساب أو إنستجرام، ليخبره بتوفر المقاسات والألوان والأسعار بدقة وسرعة دون انتظار.
              </p>
              <div className="absolute top-full start-1/2 -translate-x-1/2 rtl:translate-x-1/2 border-4 border-transparent border-t-[#2a2622]" />
            </div>
          </div>
        </div>
        <span className="num flex items-center gap-1 text-xs font-semibold text-muted-foreground">
          <span>{total}</span>
          <span>من</span>
          <span>{maxImages}</span>
          <span>صور</span>
        </span>
      </div>

      <div className={`${PIC} max-h-[360px]`}>
        {main ? (
          <img src={main} alt="صورة المنتج" className="block h-full w-full object-contain" />
        ) : (
          <div className="flex h-full w-full flex-col items-center justify-center gap-[3px] p-6 text-[13px] text-center text-muted-foreground">
            <ImageOff className="h-8 w-8 text-muted-foreground" />
            <span>لا توجد صورة للموديل بعد</span>
            <span className="text-[11px] text-muted-foreground">اضغط زر الرفع أو اسحب الصور لإضافتها فوراً</span>
          </div>
        )}
      </div>

      <div className={THUMBS}>
        {saved.slice(0, maxImages).map((img, index) => (
          <div key={img.id} className="group relative aspect-square overflow-hidden rounded-xl border border-border">
            <img src={img.url} alt="صورة محفوظة" className="h-full w-full object-cover" />
            {onDeleteSaved && (
              <button
                type="button"
                onClick={() => onDeleteSaved(img)}
                aria-label={`حذف الصورة ${index + 1}`}
                className="absolute end-1 top-1 flex h-6 w-6 items-center justify-center rounded-full bg-card/90 text-[#b3261e] shadow"
              >
                <Trash2 className="h-3.5 w-3.5" />
              </button>
            )}
            {onMoveSaved && index > 0 && (
              <button
                type="button"
                onClick={() => onMoveSaved(img, -1)}
                aria-label={`تحريك الصورة ${index + 1} لليمين`}
                className="absolute bottom-1 end-1 flex h-6 w-6 items-center justify-center rounded-full bg-card/90 text-foreground shadow"
              >
                <ChevronRight className="h-3.5 w-3.5" />
              </button>
            )}
            {onMoveSaved && index < saved.length - 1 && (
              <button
                type="button"
                onClick={() => onMoveSaved(img, 1)}
                aria-label={`تحريك الصورة ${index + 1} لليسار`}
                className="absolute bottom-1 start-1 flex h-6 w-6 items-center justify-center rounded-full bg-card/90 text-foreground shadow"
              >
                <ChevronLeft className="h-3.5 w-3.5" />
              </button>
            )}
            {onBindSaved && colors.length > 0 && (
              <select
                value={img.variantId ?? ""}
                onChange={(e) => onBindSaved(img, e.target.value || null)}
                aria-label={`ربط الصورة ${index + 1} بلون`}
                className="absolute inset-x-1 top-8 rounded-md border border-border bg-card/95 px-1 py-0.5 text-[10px]"
              >
                <option value="">معرض المنتج</option>
                {colors.map((c) => (
                  <option key={c.variantId} value={c.variantId}>{c.name}</option>
                ))}
              </select>
            )}
          </div>
        ))}
        {picked.map((img, i) => (
          <div key={img.url} className="relative aspect-square overflow-hidden rounded-xl border-2 border-[#f5a766]">
            <img src={img.url} alt="صورة جديدة" className="h-full w-full object-cover" />
            {progress[i]?.status && progress[i].status !== "idle" && (
              <span className="absolute inset-x-0 bottom-0 bg-black/70 py-0.5 text-center text-[10px] text-white">
                {progress[i].status === "uploading" ? "جاري الرفع…" : progress[i].status === "done" ? "تم الرفع" : "فشل الرفع"}
              </span>
            )}
            <button
              type="button"
              onClick={() => onRemovePicked?.(i)}
              aria-label="إزالة الصورة"
              className="absolute end-1 top-1 flex h-6 w-6 items-center justify-center rounded-full bg-card/90 text-foreground shadow"
            >
              <X className="h-3.5 w-3.5" />
            </button>
          </div>
        ))}
        {!full && (
          <button type="button" className={THUMB} onClick={openPicker} aria-label="إضافة صورة">
            <Plus className="h-[22px] w-[22px]" />
          </button>
        )}
      </div>

      <button
        type="button"
        className={DROP_ZONE}
        disabled={full}
        onClick={openPicker}
        onDragOver={(e) => e.preventDefault()}
        onDrop={(e) => {
          e.preventDefault();
          if (!full) onPickImages?.(e.dataTransfer?.files);
        }}
      >
        <Download className="h-6 w-6" />
        {full ? `وصلت للحد الأقصى (${maxImages} صور)` : "اسحب الصور هنا أو اضغط للاختيار"}
      </button>

      <input
        ref={inputRef}
        type="file"
        accept="image/jpeg,image/png,image/gif,image/webp,image/bmp"
        multiple
        className="hidden"
        onChange={(e) => {
          onPickImages?.(e.target.files);
          e.target.value = "";
        }}
      />

      {failedCount > 0 && (
        <button type="button" onClick={onRetryFailed} className="text-[12px] font-semibold text-[#b3261e] underline">
          إعادة محاولة {failedCount} صورة فشلت
        </button>
      )}

      {showSaveButtons && (
        <div className={CTA_ROW}>
          <button
            type="button"
            className={CTA_PRIMARY}
            disabled={state.disabled}
            aria-busy={isSaving}
            onClick={onSave}
          >
            {state.label}
          </button>
          <button type="button" className={CTA_ICON} onClick={onCancel} aria-label="إلغاء التعديلات">
            <X className="h-5 w-5" />
          </button>
        </div>
      )}
    </div>
  );
}
