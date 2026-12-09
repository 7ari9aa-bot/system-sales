import React from "react";
import { useNavigate } from "react-router-dom";
import { toast } from "sonner";
import { ArrowLeft, ArrowRight, Camera, Check, Images, Minus, Plus, Shirt, Star, Trash2 } from "lucide-react";
import { Button } from "@/cashier/components/ui/button";
import { Input } from "@/cashier/components/ui/input";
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
    hint: "من المخزن مباشرة: اكتب الاسم والسعر، حدّد المقاسات وكمية كل مقاس، وبعدها احفظ.",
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
    saving: "بيحفظ…",
    review: "الذي سيُحفظ",
    addSize: "إضافة مقاس",
    sizePlaceholder: "المقاس",
    errors: {
      name_required: "اكتب اسم المنتج.",
      price_required: "سعر البيع لازم يكون أكبر من صفر.",
      cost_invalid: "سعر التكلفة رقم غير صحيح.",
      sizes_required: "أضف مقاس واحد على الأقل.",
      quantity_required: "حدّد كمية لمقاس واحد على الأقل.",
      quantity_too_large: `الحد الأقصى ${MAX_INTAKE_PIECES} قطعة في إدخال واحد.`,
    },
    photos: "صور المنتج",
    photosHint: `صوّرها بالموبايل — أول صورة هي الغلاف. أقصى عدد ${MAX_INTAKE_PHOTOS} صور.`,
    shoot: "صوّر المنتج",
    fromGallery: "من المعرض",
    removePhoto: "حذف الصورة",
    cover: "خليها الغلاف",
    coverBadge: "الغلاف",
    uploading: "بيرفع الصور…",
    photosFailed: "حُفظ المنتج لكن فشل رفع الصور",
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
      className="mx-auto flex min-h-[100dvh] w-full max-w-md flex-col bg-background pb-24"
    >
      <header className="sticky top-0 z-10 border-b border-border bg-background/95 px-4 py-3 backdrop-blur">
        <div className="flex items-center justify-between gap-[3px]">
          <div className="min-w-0">
            <h1 className="truncate text-[16px] font-semibold">{t.title}</h1>
            <p className="mt-0.5 truncate text-[11.5px] text-muted-foreground">{steps[step]}</p>
          </div>
          <button
            type="button"
            onClick={() => navigate(-1)}
            aria-label={t.back}
            className="grid h-10 w-10 shrink-0 place-items-center rounded-xl text-muted-foreground hover:bg-surface"
          >
            {isAr ? <ArrowRight className="h-5 w-5" /> : <ArrowLeft className="h-5 w-5" />}
          </button>
        </div>
        <ol className="mt-2 flex gap-[3px]" aria-hidden="true">
          {steps.map((label, i) => (
            <li
              key={label}
              className={cn("h-1 flex-1 rounded-full", i <= step ? "bg-primary" : "bg-border")}
            />
          ))}
        </ol>
      </header>

      <div className="flex-1 space-y-[3px] px-4 py-4">
        {step === 0 && (
          <section className="space-y-[3px]" data-testid="product-intake-step-1">
            <p className="text-[12.5px] leading-6 text-muted-foreground">{t.hint}</p>
            <section className="space-y-[3px]" data-testid="product-intake-photos">
              <div className="flex items-baseline justify-between gap-[3px]">
                <span className="text-[12.5px] font-medium">{t.photos}</span>
                <span className="text-[11px] text-muted-foreground">{photos.length}/{MAX_INTAKE_PHOTOS}</span>
              </div>
              <p className="text-[11.5px] leading-5 text-muted-foreground">{t.photosHint}</p>

              {photos.length > 0 && (
                <ul className="grid grid-cols-3 gap-[3px]" data-testid="product-intake-photo-list">
                  {photos.map((file, i) => (
                    <li key={`${file.name}-${file.lastModified}`} className="relative overflow-hidden rounded-xl border border-border bg-surface">
                      <PhotoThumb file={file} />
                      {i === 0 && (
                        <span className="absolute start-1 top-1 rounded-md bg-primary px-1.5 py-0.5 text-[10px] font-medium text-primary-foreground">
                          {t.coverBadge}
                        </span>
                      )}
                      <div className="absolute bottom-1 end-1 flex gap-1">
                        {i > 0 && (
                          <button
                            type="button"
                            onClick={() => setPhotos((cur) => makeCover(cur, i))}
                            aria-label={t.cover}
                            title={t.cover}
                            className="grid h-7 w-7 place-items-center rounded-lg bg-background/90 text-foreground shadow-xs"
                          >
                            <Star className="h-3.5 w-3.5" />
                          </button>
                        )}
                        <button
                          type="button"
                          onClick={() => setPhotos((cur) => removePhoto(cur, i))}
                          aria-label={t.removePhoto}
                          title={t.removePhoto}
                          className="grid h-7 w-7 place-items-center rounded-lg bg-background/90 text-destructive shadow-xs"
                        >
                          <Trash2 className="h-3.5 w-3.5" />
                        </button>
                      </div>
                    </li>
                  ))}
                </ul>
              )}

              <div className="grid grid-cols-2 gap-[3px]">
                <Button
                  type="button"
                  variant="outline"
                  data-testid="product-intake-shoot"
                  onClick={() => cameraRef.current?.click()}
                  className="h-12 gap-[3px] text-[13px]"
                >
                  <Camera className="h-4 w-4" /> {t.shoot}
                </Button>
                <Button
                  type="button"
                  variant="outline"
                  data-testid="product-intake-gallery"
                  onClick={() => galleryRef.current?.click()}
                  className="h-12 gap-[3px] text-[13px]"
                >
                  <Images className="h-4 w-4" /> {t.fromGallery}
                </Button>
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
              {photoError && <p className="text-[11.5px] text-destructive">{photoError}</p>}
            </section>

            <label className="block space-y-[3px]">
              <span className="text-[12.5px] font-medium">{t.name}</span>
              <Input
                data-testid="product-intake-name"
                value={draft.name}
                onChange={(e) => patch({ name: e.target.value })}
                placeholder={t.namePlaceholder}
                autoComplete="off"
                className="h-12 text-[15px]"
              />
            </label>
            <label className="block space-y-[3px]">
              <span className="text-[12.5px] font-medium">{t.price}</span>
              <Input
                data-testid="product-intake-price"
                value={draft.sellPrice}
                onChange={(e) => patch({ sellPrice: e.target.value })}
                inputMode="decimal"
                className="h-12 text-[15px]"
              />
            </label>
            <div className="grid grid-cols-2 gap-[3px]">
              <label className="block space-y-[3px]">
                <span className="text-[12.5px] font-medium">{t.cost}</span>
                <Input
                  value={draft.unitCost}
                  onChange={(e) => patch({ unitCost: e.target.value })}
                  inputMode="decimal"
                  className="h-12 text-[15px]"
                />
              </label>
              <label className="block space-y-[3px]">
                <span className="text-[12.5px] font-medium">{t.threshold}</span>
                <Input
                  value={draft.threshold}
                  onChange={(e) => patch({ threshold: e.target.value })}
                  inputMode="numeric"
                  className="h-12 text-[15px]"
                />
              </label>
            </div>
          </section>
        )}

        {step === 1 && (
          <section className="space-y-[3px]" data-testid="product-intake-step-2">
            <label className="block space-y-[3px]">
              <span className="text-[12.5px] font-medium">{t.sizes}</span>
              <Input
                data-testid="product-intake-sizes"
                value={sizeText}
                onChange={(e) => applySizeText(e.target.value)}
                placeholder="S 2 M 3 L 4"
                className="h-12 text-[15px]"
              />
              <span className="block text-[11px] text-muted-foreground">{t.sizesHint}</span>
            </label>

            <ul className="space-y-[3px]" data-testid="product-intake-rows">
              {draft.rows.map((row) => (
                <li key={row.size} className="flex items-center gap-[3px] rounded-2xl border border-border bg-card px-3 py-2">
                  <span className="min-w-10 text-[14px] font-semibold">{row.size}</span>
                  <div className="ms-auto flex items-center gap-[3px]">
                    <button
                      type="button"
                      aria-label={`${row.size} -`}
                      onClick={() => setRowQty(row.size, row.qty - 1)}
                      className="grid h-9 w-9 place-items-center rounded-xl border border-border"
                    >
                      <Minus className="h-4 w-4" />
                    </button>
                    <Input
                      value={String(row.qty ?? "")}
                      onChange={(e) => setRowQty(row.size, e.target.value)}
                      inputMode="numeric"
                      aria-label={row.size}
                      className="h-9 w-14 text-center text-[14px]"
                    />
                    <button
                      type="button"
                      aria-label={`${row.size} +`}
                      onClick={() => setRowQty(row.size, row.qty + 1)}
                      className="grid h-9 w-9 place-items-center rounded-xl border border-border"
                    >
                      <Plus className="h-4 w-4" />
                    </button>
                  </div>
                  <button
                    type="button"
                    aria-label={`${t.review}: ${row.size}`}
                    onClick={() => patch({ rows: draft.rows.filter((r) => r.size !== row.size) })}
                    className="grid h-9 w-9 place-items-center rounded-xl text-muted-foreground hover:bg-surface"
                  >
                    <Trash2 className="h-4 w-4" />
                  </button>
                </li>
              ))}
            </ul>

            <Button type="button" variant="outline" onClick={addRow} className="h-11 w-full gap-[3px]">
              <Plus className="h-4 w-4" />
              {t.addSize}
            </Button>

            <div className="space-y-[3px]">
              <span className="text-[12.5px] font-medium">{t.colours}</span>
              <div className="flex flex-wrap gap-[3px]">
                {colourChoices.map((colour) => {
                  const active = draft.colours.includes(colour.name);
                  return (
                    <button
                      key={colour.name}
                      type="button"
                      aria-pressed={active}
                      onClick={() => toggleColour(colour.name)}
                      className={cn(
                        "flex items-center gap-[3px] rounded-xl border px-2.5 py-1.5 text-[12.5px]",
                        active ? "border-primary bg-primary/10 text-primary" : "border-border text-muted-foreground",
                      )}
                    >
                      <span
                        className="h-3.5 w-3.5 rounded-full border border-black/10"
                        style={{ background: colourHex(colourChoices, colour.name) }}
                      />
                      {colour.name}
                      {active ? <Check className="h-3.5 w-3.5" /> : null}
                    </button>
                  );
                })}
              </div>
              <span className="block text-[11px] text-muted-foreground">{t.colourHint}</span>
            </div>
          </section>
        )}

        {step === 2 && (
          <section className="space-y-[3px]" data-testid="product-intake-step-3">
            <div className="rounded-2xl border border-border bg-card p-4">
              <div className="flex items-start gap-[3px]">
                <Shirt className="mt-0.5 h-4 w-4 text-primary" />
                <div className="min-w-0">
                  <p className="truncate text-[15px] font-semibold">{draft.name}</p>
                  <p className="mt-0.5 text-[12px] text-muted-foreground">
                    {draft.sellPrice} · {pieces} {t.pieces}
                    {draft.colours.length ? ` · ${draft.colours.join(" / ")}` : ""}
                    {photos.length ? ` · ${photos.length} ${t.photos}` : ""}
                  </p>
                </div>
              </div>
              <ul className="mt-3 grid grid-cols-2 gap-[3px] text-[12.5px]">
                {draft.rows.map((row) => (
                  <li key={row.size} className="flex items-center justify-between rounded-xl bg-surface px-2.5 py-1.5">
                    <span className="font-medium">{row.size}</span>
                    <span className="text-muted-foreground">{row.qty}</span>
                  </li>
                ))}
              </ul>
            </div>
            <label className="block space-y-[3px]">
              <span className="text-[12.5px] font-medium">{t.skuBase}</span>
              <Input
                value={draft.skuBase}
                onChange={(e) => patch({ skuBase: e.target.value })}
                autoComplete="off"
                className="h-12 text-[15px]"
              />
            </label>
          </section>
        )}

        {error ? (
          <p role="alert" data-testid="product-intake-error" className="rounded-xl bg-destructive/10 px-3 py-2 text-[12.5px] text-destructive">
            {error}
          </p>
        ) : null}
      </div>

      <div className="fixed inset-x-0 bottom-0 z-10 border-t border-border bg-background/95 px-4 py-3 backdrop-blur">
        <div className="mx-auto flex max-w-md items-center gap-[3px]">
          {step > 0 ? (
            <Button
              type="button"
              variant="outline"
              onClick={() => {
                setError(null);
                setStep((s) => Math.max(0, s - 1));
              }}
              className="h-12 flex-1"
            >
              {t.back}
            </Button>
          ) : null}
          {step < steps.length - 1 ? (
            <Button type="button" data-testid="product-intake-next" onClick={goNext} className="h-12 flex-1">
              {t.next}
            </Button>
          ) : (
            <Button
              type="button"
              data-testid="product-intake-save"
              onClick={save}
              disabled={create.isPending}
              className="h-12 flex-1"
            >
              {uploading ? t.uploading : create.isPending ? t.saving : t.save}
            </Button>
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
    <div className="aspect-square w-full bg-muted" />
  );
}
