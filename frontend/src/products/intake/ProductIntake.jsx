import React from "react";
import { useNavigate } from "react-router-dom";
import { toast } from "sonner";
import { ArrowLeft, ArrowRight, Camera, Check, Images, Minus, Plus, Shirt, Star, Trash2 } from "lucide-react";
import { Card, DsButton, DsInput, IconButton, Notice } from "@/components/ds";
import "@/components/ds/ds.css";
import { useCreateProduct } from "@/cashier/api/useCatalogWrite";
import { uploadProductImages } from "@/cashier/api/productImage";
import { useShopOptions } from "@/cashier/api/useShopOptions";
import { useI18n } from "@/lib/i18n";
import { colourHex } from "@/cashier/lib/shopOptions";
import { cn } from "@/cashier/lib/utils";
import {
  MAX_INTAKE_PIECES,
  buildIntakePayload,
  emptyIntakeDraft,
  parseSizeRun,
  stepErrorKey,
  totalPieces,
  validateIntake,
} from "./intakeDraft";
import { MAX_INTAKE_PHOTOS, addPhotos, makeCover, rejectionMessage, removePhoto } from "./intakePhotos";

/**
 * إدخال منتج من الموبايل — الشاشة اللي صاحب المحل بيفتحها وهو واقف في المخزن.
 *
 * ثلاث خطوات بس، كل خطوة على شاشة واحدة بعرض الموبايل: الاسم والسعر، ثم المقاسات والكميات
 * واللون، ثم مراجعة وحفظ. مفيش جدول لون × مقاس، ومفيش أعمدة مخازن — اللي بيتحفظ هو نفس
 * منتج الديسكتوب بنفس الجسم، فالحفظ بيمشي على نفس مسار `useCreateProduct` ونفس التوزيع.
 *
 * الخطوات مقصودة: الشاشة الواحدة الطويلة على الموبايل بتخلي الحفظ بعيد عن الإبهام،
 * والشريط السفلي الثابت بيخلي «التالي» في مكانه طول الوقت.
 */

const STEP_TITLES = {
  ar: ["الاسم والسعر", "المقاسات والكميات", "مراجعة وحفظ"],
  en: ["Name and price", "Sizes and pieces", "Review and save"],
};

const LABELS = {
  ar: {
    title: "إدخال منتج سريع",
    hint: "من المخزن مباشرة: اكتب الاسم والسعر، وحدّد المقاسات وكمية كل مقاس، ثم احفظ.",
    name: "اسم المنتج",
    namePlaceholder: "مثال: قميص كتان",
    price: "سعر البيع",
    cost: "سعر التكلفة (اختياري)",
    threshold: "حد التنبيه (اختياري)",
    sizes: "المقاسات والكميات",
    sizesHint: "اكتبها في سطر: S 2 M 3 L 4 — أو استخدم أزرار المقاسات.",
    colours: "الألوان (اختياري)",
    colourHint: "إذا كان المنتج بلون واحد فاتركها فارغة.",
    skuBase: "كود المنتج الأساسي (اختياري)",
    pieces: "قطعة",
    next: "التالي",
    back: "رجوع",
    save: "حفظ المنتج",
    saving: "جارٍ الحفظ…",
    review: "الذي سيُحفظ",
    addSize: "إضافة مقاس",
    sizePlaceholder: "المقاس",
    errors: {
      name_required: "اكتب اسم المنتج.",
      price_required: "يجب أن يكون سعر البيع أكبر من صفر.",
      cost_invalid: "سعر التكلفة رقم غير صحيح.",
      sizes_required: "أضف مقاسًا واحدًا على الأقل.",
      quantity_required: "حدّد كمية لمقاس واحد على الأقل.",
      quantity_too_large: `الحد الأقصى ${MAX_INTAKE_PIECES} قطعة في إدخال واحد.`,
    },
    photos: "صور المنتج",
    photosHint: `صوّرها بالموبايل — أول صورة هي الغلاف. أقصى عدد ${MAX_INTAKE_PHOTOS} صور.`,
    shoot: "صوّر المنتج",
    fromGallery: "من المعرض",
    removePhoto: "حذف الصورة",
    cover: "اجعلها الغلاف",
    coverBadge: "الغلاف",
    uploading: "جارٍ رفع الصور…",
    photosFailed: "حُفظ المنتج لكن فشل رفع الصور",
    noSizes: "لا توجد مقاسات بعد — اكتبها في السطر أعلاه أو أضف مقاسًا.",
    saved: "تم حفظ المنتج وهو متاح الآن في شاشة البيع",
    saveFailed: "تعذّر حفظ المنتج",
  },
  en: {
    title: "Quick product intake",
    hint: "Straight from the stockroom: name and price, sizes and pieces, then save.",
    name: "Product name",
    namePlaceholder: "e.g. linen shirt",
    price: "Sell price",
    cost: "Unit cost (optional)",
    threshold: "Low-stock alert (optional)",
    sizes: "Sizes and pieces",
    sizesHint: "Type them on one line: S 2 M 3 L 4 — or use the size buttons.",
    colours: "Colours (optional)",
    colourHint: "Leave empty for a single-colour product.",
    skuBase: "Base SKU (optional)",
    pieces: "pcs",
    next: "Next",
    back: "Back",
    save: "Save product",
    saving: "Saving…",
    review: "What gets saved",
    addSize: "Add size",
    sizePlaceholder: "Size",
    errors: {
      name_required: "Enter the product name.",
      price_required: "The sell price must be greater than zero.",
      cost_invalid: "That unit cost is not a number.",
      sizes_required: "Add at least one size.",
      quantity_required: "Set a quantity for at least one size.",
      quantity_too_large: `At most ${MAX_INTAKE_PIECES} pieces per intake.`,
    },
    photos: "Product photos",
    photosHint: `Shoot them on the phone — the first one is the cover. Up to ${MAX_INTAKE_PHOTOS}.`,
    shoot: "Take a photo",
    fromGallery: "From gallery",
    removePhoto: "Remove photo",
    cover: "Make it the cover",
    coverBadge: "Cover",
    uploading: "Uploading photos…",
    photosFailed: "Product saved, but some photos failed",
    noSizes: "No sizes yet — type them on the line above or add a size.",
    saved: "Product saved and sellable right away",
    saveFailed: "Could not save the product",
  },
};

/** مفتاح الإرسال: واحد للمنتج ده لحد ما يتحفظ، فإعادة المحاولة بعد انقطاع ما تعملش منتج تاني. */
function newIntakeKey() {
  return `intake-${Date.now()}-${Math.random().toString(36).slice(2, 8)}`;
}

export default function ProductIntake() {
  const navigate = useNavigate();
  const { lang } = useI18n();
  const isAr = lang !== "en";
  const t = isAr ? LABELS.ar : LABELS.en;
  const steps = isAr ? STEP_TITLES.ar : STEP_TITLES.en;
  const { options } = useShopOptions();
  const create = useCreateProduct();

  const [step, setStep] = React.useState(0);
  const [draft, setDraft] = React.useState(() => ({ ...emptyIntakeDraft(), idempotencyKey: newIntakeKey() }));
  const [sizeText, setSizeText] = React.useState("");
  const [error, setError] = React.useState(null);
  const [photos, setPhotos] = React.useState([]);
  const [photoError, setPhotoError] = React.useState(null);
  const [uploading, setUploading] = React.useState(false);
  const cameraRef = React.useRef(null);
  const galleryRef = React.useRef(null);

  const takePhotos = (fileList) => {
    const { photos: next, rejected } = addPhotos(photos, fileList);
    setPhotos(next);
    setPhotoError(
      rejectionMessage(rejected, {
        duplicate: isAr ? "الصورة مضافة بالفعل" : "Already added",
        too_many: isAr ? `أقصى عدد ${MAX_INTAKE_PHOTOS} صور` : `Up to ${MAX_INTAKE_PHOTOS} photos`,
      })
    );
  };

  const patch = (next) => setDraft((cur) => ({ ...cur, ...next }));
  const pieces = totalPieces(draft);
  const colourChoices = options?.colours ?? [];

  const applySizeText = (text) => {
    setSizeText(text);
    const parsed = parseSizeRun(text);
    if (parsed.length) patch({ rows: parsed });
  };

  const setRowQty = (size, qty) => {
    const clean = Math.max(0, Math.floor(Number(qty) || 0));
    setDraft((cur) => ({ ...cur, rows: cur.rows.map((row) => (row.size === size ? { ...row, qty: clean } : row)) }));
  };

  const addRow = () => {
    setDraft((cur) => {
      const label = t.sizePlaceholder;
      const exists = cur.rows.some((row) => row.size === label);
      return { ...cur, rows: [...cur.rows, { size: exists ? `${label} ${cur.rows.length + 1}` : label, qty: 1 }] };
    });
  };

  const toggleColour = (name) => {
    setDraft((cur) => {
      const has = cur.colours.includes(name);
      return { ...cur, colours: has ? cur.colours.filter((c) => c !== name) : [...cur.colours, name] };
    });
  };

  const goNext = () => {
    const failure = stepErrorKey(draft, step);
    if (failure) {
      setError(t.errors[failure] ?? failure);
      return;
    }
    setError(null);
    setStep((s) => Math.min(s + 1, steps.length - 1));
  };

  const save = async () => {
    const check = validateIntake(draft);
    if (!check.ok) {
      const first = Object.values(check.errors)[0];
      setError(t.errors[first] ?? first);
      return;
    }
    setError(null);
    try {
      const payload = buildIntakePayload(draft, { idempotencyKey: draft.idempotencyKey });
      const created = await create.mutateAsync(payload);
      // المنتج اتحفظ خلاص: صورة فشلت بتتنبّه بالاسم ومش بترجّع الحفظ فاشل.
      const productId = created?.product?.id;
      if (photos.length && productId) {
        setUploading(true);
        const { failed } = await uploadProductImages(productId, photos).catch((imgErr) => ({ failed: [{ message: imgErr?.message }] }));
        setUploading(false);
        if (failed?.length) toast.warning(`${t.photosFailed}: ${failed.map((f) => f.message).join("، ")}`);
      }
      toast.success(t.saved);
      navigate("/cashier/products");
    } catch (e) {
      setError(e?.message ?? t.saveFailed);
    }
  };

  return (
    <div
      data-testid="product-intake"
      dir={isAr ? "rtl" : "ltr"}
      data-density="work"
      className="mx-auto flex min-h-[100dvh] w-full max-w-md flex-col pb-24 text-[var(--ds-ink)]"
    >
      <header className="sticky top-0 z-10 border-b border-[var(--ds-line)] px-4 py-3 backdrop-blur [background:color-mix(in_srgb,var(--ds-canvas)_92%,transparent)]">
        <div className="flex items-center justify-between gap-3">
          <div className="min-w-0">
            <h1 className="truncate text-[16px] font-semibold">{t.title}</h1>
            <p className="mt-0.5 truncate text-[11.5px] text-[var(--ds-ink-muted)]">{steps[step]}</p>
          </div>
          <IconButton label={t.back} onClick={() => navigate(-1)} className="shrink-0">
            {isAr ? <ArrowRight className="h-5 w-5" aria-hidden /> : <ArrowLeft className="h-5 w-5" aria-hidden />}
          </IconButton>
        </div>
        <ol className="mt-2 flex gap-3" aria-hidden="true">
          {steps.map((label, i) => (
            <li
              key={label}
              className={cn("h-1 flex-1 rounded-full", i <= step ? "bg-[var(--ds-action)]" : "bg-[var(--ds-line)]")}
            />
          ))}
        </ol>
      </header>

      <div className="flex-1 space-y-4 px-4 py-4">
        {step === 0 && (
          <section className="space-y-4" data-testid="product-intake-step-1">
            <p className="text-[12.5px] leading-6 text-[var(--ds-ink-muted)]">{t.hint}</p>
            <section className="space-y-4" data-testid="product-intake-photos">
              <div className="flex items-baseline justify-between gap-3">
                <span className="text-[12.5px] font-medium">{t.photos}</span>
                <span className="text-[11px] tabular-nums text-[var(--ds-ink-muted)]">{photos.length}/{MAX_INTAKE_PHOTOS}</span>
              </div>
              <p className="text-[11.5px] leading-5 text-[var(--ds-ink-muted)]">{t.photosHint}</p>

              {photos.length > 0 && (
                <ul className="grid grid-cols-3 gap-3" data-testid="product-intake-photo-list">
                  {photos.map((file, i) => (
                    <li key={`${file.name}-${file.lastModified}`} className="relative overflow-hidden rounded-[var(--ds-radius-lg)] border border-[var(--ds-line)] bg-[var(--ds-surface-subtle)]">
                      <PhotoThumb file={file} />
                      {i === 0 && (
                        <span className="absolute start-1 top-1 rounded-[var(--ds-radius-sm)] bg-[var(--ds-action)] px-1.5 py-0.5 text-[11px] font-medium text-[var(--ds-action-ink)]">
                          {t.coverBadge}
                        </span>
                      )}
                      <div className="absolute bottom-1 end-1 flex gap-1">
                        {i > 0 && (
                          <IconButton
                            label={t.cover}
                            size="sm"
                            onClick={() => setPhotos((cur) => makeCover(cur, i))}
                            style={{ background: "var(--ds-surface)" }} className="shadow-[var(--ds-shadow-float)]"
                          >
                            <Star className="h-3.5 w-3.5" aria-hidden />
                          </IconButton>
                        )}
                        <IconButton
                          label={t.removePhoto}
                          size="sm"
                          onClick={() => setPhotos((cur) => removePhoto(cur, i))}
                          style={{ background: "var(--ds-surface)", color: "var(--ds-danger)" }} className="shadow-[var(--ds-shadow-float)]"
                        >
                          <Trash2 className="h-3.5 w-3.5" aria-hidden />
                        </IconButton>
                      </div>
                    </li>
                  ))}
                </ul>
              )}

              <div className="grid grid-cols-2 gap-3">
                <DsButton
                  type="button"
                  variant="secondary" size="lg"
                  data-testid="product-intake-shoot"
                  onClick={() => cameraRef.current?.click()}
                  className="text-[13px]"
                >
                  <Camera className="h-4 w-4" aria-hidden /> {t.shoot}
                </DsButton>
                <DsButton
                  type="button"
                  variant="secondary" size="lg"
                  data-testid="product-intake-gallery"
                  onClick={() => galleryRef.current?.click()}
                  className="text-[13px]"
                >
                  <Images className="h-4 w-4" aria-hidden /> {t.fromGallery}
                </DsButton>
              </div>

              {/* capture=environment بيفتح الكاميرا الخلفية على الموبايل، وبيسيب المعرض للاختيار المتعدد. */}
              <input
                ref={cameraRef}
                type="file"
                accept="image/*"
                capture="environment"
                data-testid="product-intake-camera-input"
                className="hidden"
                onChange={(e) => {
                  takePhotos(e.target.files);
                  e.target.value = "";
                }}
              />
              <input
                ref={galleryRef}
                type="file"
                accept="image/*"
                multiple
                data-testid="product-intake-gallery-input"
                className="hidden"
                onChange={(e) => {
                  takePhotos(e.target.files);
                  e.target.value = "";
                }}
              />
              {photoError && <p role="alert" className="text-[12px] text-[var(--ds-danger)]">{photoError}</p>}
            </section>

            <label className="block space-y-1.5">
              <span className="text-[12.5px] font-medium">{t.name}</span>
              <DsInput
                data-testid="product-intake-name"
                value={draft.name}
                onChange={(e) => patch({ name: e.target.value })}
                placeholder={t.namePlaceholder}
                autoComplete="off"
                style={{ minHeight: 48, fontSize: 15 }} className="tabular-nums"
              />
            </label>
            <label className="block space-y-1.5">
              <span className="text-[12.5px] font-medium">{t.price}</span>
              <DsInput
                data-testid="product-intake-price"
                value={draft.sellPrice}
                onChange={(e) => patch({ sellPrice: e.target.value })}
                inputMode="decimal"
                style={{ minHeight: 48, fontSize: 15 }} className="tabular-nums"
              />
            </label>
            <div className="grid grid-cols-2 gap-3">
              <label className="block space-y-1.5">
                <span className="text-[12.5px] font-medium">{t.cost}</span>
                <DsInput
                  value={draft.unitCost}
                  onChange={(e) => patch({ unitCost: e.target.value })}
                  inputMode="decimal"
                  style={{ minHeight: 48, fontSize: 15 }} className="tabular-nums"
                />
              </label>
              <label className="block space-y-1.5">
                <span className="text-[12.5px] font-medium">{t.threshold}</span>
                <DsInput
                  value={draft.threshold}
                  onChange={(e) => patch({ threshold: e.target.value })}
                  inputMode="numeric"
                  style={{ minHeight: 48, fontSize: 15 }} className="tabular-nums"
                />
              </label>
            </div>
          </section>
        )}

        {step === 1 && (
          <section className="space-y-4" data-testid="product-intake-step-2">
            <label className="block space-y-1.5">
              <span className="text-[12.5px] font-medium">{t.sizes}</span>
              <DsInput
                data-testid="product-intake-sizes"
                value={sizeText}
                onChange={(e) => applySizeText(e.target.value)}
                placeholder="S 2 M 3 L 4"
                style={{ minHeight: 48, fontSize: 15 }} className="tabular-nums"
              />
              <span className="block text-[11px] text-[var(--ds-ink-muted)]">{t.sizesHint}</span>
            </label>

            {draft.rows.length === 0 && (
              <p role="status" className="rounded-[var(--ds-radius-lg)] border border-dashed border-[var(--ds-line-strong)] px-3 py-3 text-center text-[12.5px] text-[var(--ds-ink-muted)]">
                {t.noSizes}
              </p>
            )}
            <ul className="space-y-2" data-testid="product-intake-rows">
              {draft.rows.map((row) => (
                <li key={row.size} className="flex items-center gap-3 rounded-[var(--ds-card-radius)] border border-[var(--ds-line)] bg-[var(--ds-surface)] px-3 py-2">
                  <span className="min-w-10 text-[14px] font-semibold"><bdi>{row.size}</bdi></span>
                  <div className="ms-auto flex items-center gap-2">
                    <IconButton
                      label={`${row.size} -`}
                      variant="secondary"
                      size="sm"
                      onClick={() => setRowQty(row.size, row.qty - 1)}
                    >
                      <Minus className="h-4 w-4" aria-hidden />
                    </IconButton>
                    <DsInput
                      value={String(row.qty ?? "")}
                      onChange={(e) => setRowQty(row.size, e.target.value)}
                      inputMode="numeric"
                      aria-label={row.size}
                      style={{ width: 56 }} className="text-center tabular-nums"
                    />
                    <IconButton
                      label={`${row.size} +`}
                      variant="secondary"
                      size="sm"
                      onClick={() => setRowQty(row.size, row.qty + 1)}
                    >
                      <Plus className="h-4 w-4" aria-hidden />
                    </IconButton>
                  </div>
                  <IconButton
                    label={`${t.review}: ${row.size}`}
                    size="sm"
                    onClick={() => patch({ rows: draft.rows.filter((r) => r.size !== row.size) })}
                  >
                    <Trash2 className="h-4 w-4" aria-hidden />
                  </IconButton>
                </li>
              ))}
            </ul>

            <DsButton variant="secondary" size="lg" onClick={addRow} className="w-full">
              <Plus className="h-4 w-4" aria-hidden />
              {t.addSize}
            </DsButton>

            <div className="space-y-4">
              <span className="text-[12.5px] font-medium">{t.colours}</span>
              <div className="flex flex-wrap gap-3">
                {colourChoices.map((colour) => {
                  const active = draft.colours.includes(colour.name);
                  return (
                    <DsButton
                      key={colour.name}
                      size="sm"
                      variant={active ? "primary" : "secondary"}
                      aria-pressed={active}
                      onClick={() => toggleColour(colour.name)}
                      style={{ borderRadius: "var(--ds-radius-pill)" }}
                    >
                      <span
                        aria-hidden
                        className="h-3.5 w-3.5 rounded-full border border-[var(--ds-line-strong)]"
                        style={{ background: colourHex(colourChoices, colour.name) }}
                      />
                      {colour.name}
                      {active ? <Check className="h-3.5 w-3.5" aria-hidden /> : null}
                    </DsButton>
                  );
                })}
              </div>
              <span className="block text-[11px] text-[var(--ds-ink-muted)]">{t.colourHint}</span>
            </div>
          </section>
        )}

        {step === 2 && (
          <section className="space-y-4" data-testid="product-intake-step-3">
            <Card style={{ padding: 16 }}>
              <div className="flex items-start gap-3">
                <Shirt className="mt-0.5 h-4 w-4 text-[var(--ds-action-soft-ink)]" aria-hidden />
                <div className="min-w-0">
                  <p className="truncate text-[15px] font-semibold"><bdi>{draft.name}</bdi></p>
                  <p className="mt-0.5 text-[12px] tabular-nums text-[var(--ds-ink-muted)]">
                    {draft.sellPrice} · {pieces} {t.pieces}
                    {draft.colours.length ? ` · ${draft.colours.join(" / ")}` : ""}
                    {photos.length ? ` · ${photos.length} ${t.photos}` : ""}
                  </p>
                </div>
              </div>
              <ul className="mt-3 grid grid-cols-2 gap-3 text-[12.5px]">
                {draft.rows.map((row) => (
                  <li key={row.size} className="flex items-center justify-between rounded-[var(--ds-radius-md)] bg-[var(--ds-surface-subtle)] px-2.5 py-1.5 tabular-nums">
                    <span className="font-medium"><bdi>{row.size}</bdi></span>
                    <span className="text-[var(--ds-ink-muted)]">{row.qty}</span>
                  </li>
                ))}
              </ul>
            </Card>
            <label className="block space-y-1.5">
              <span className="text-[12.5px] font-medium">{t.skuBase}</span>
              <DsInput
                value={draft.skuBase}
                onChange={(e) => patch({ skuBase: e.target.value })}
                autoComplete="off"
                style={{ minHeight: 48, fontSize: 15 }} className="tabular-nums"
              />
            </label>
          </section>
        )}

        {error ? (
          <div data-testid="product-intake-error">
            <Notice tone="danger">{error}</Notice>
          </div>
        ) : null}
      </div>

      <div className="fixed inset-x-0 bottom-0 z-10 border-t border-[var(--ds-line)] px-4 py-3 backdrop-blur [background:color-mix(in_srgb,var(--ds-canvas)_92%,transparent)]">
        <div className="mx-auto flex max-w-md items-center gap-3">
          {step > 0 ? (
            <DsButton
              variant="secondary" size="lg"
              onClick={() => {
                setError(null);
                setStep((s) => Math.max(0, s - 1));
              }}
              size="lg" className="flex-1"
            >
              {t.back}
            </DsButton>
          ) : null}
          {step < steps.length - 1 ? (
            <DsButton data-testid="product-intake-next" onClick={goNext} size="lg" className="flex-1">
              {t.next}
            </DsButton>
          ) : (
            <DsButton
              data-testid="product-intake-save"
              onClick={save}
              disabled={create.isPending || uploading}
              loading={create.isPending || uploading}
              size="lg" className="flex-1"
            >
              {uploading ? t.uploading : create.isPending ? t.saving : t.save}
            </DsButton>
          )}
        </div>
      </div>
    </div>
  );
}

/** معاينة الصورة من الملف نفسه (object URL) مع تنضيف الرابط لما تتشال — بلا رفع قبل الحفظ. */
function PhotoThumb({ file }) {
  const [url, setUrl] = React.useState(null);
  React.useEffect(() => {
    const made = URL.createObjectURL(file);
    setUrl(made);
    return () => URL.revokeObjectURL(made);
  }, [file]);
  return url ? (
    <img src={url} alt={file.name} className="aspect-square w-full object-cover" />
  ) : (
    <div className="aspect-square w-full bg-[var(--ds-neutral-soft)]" />
  );
}
