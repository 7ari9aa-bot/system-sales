/**
 * منطق إدخال المنتج من الموبايل — كله دوال نقية بلا React عشان يتختبر لوحده.
 *
 * الفرق عن شاشة الديسكتوب مش شكلي بس: على الموبايل صاحب المحل واقف في المخزن بمجموعة
 * مقاسات في إيده، فالمدخل الطبيعي هو «مقاس وكميته» مرة واحدة، مش جدول لون × مقاس يتعبّى
 * خلية خلية. هنا المقاسات والكميات بتتكتب في سطر واحد أو تتظبط بالزرار، واللون اختياري،
 * والـSKU بيتولد من الأساس بنفس صيغة نموذج المنتج (base-ccss) عشان النظام يفضل متسق.
 */

/** أقصى عدد قطع في إدخال واحد: حماية من لصق كمية غلط (١٠٠٠٠ بدل ١٠٠). */
export const MAX_INTAKE_PIECES = 5000;

/** أقصى عدد مقاسات في المنتج الواحد. */
export const MAX_SIZES = 24;

/**
 * «S 2, M 3» أو «S M L» أو «S:2 M:3» -> [{size, qty}].
 * المقاس بلا كمية بياخد ١ (أو الصفر لو الكمية الافتراضية صفر)، والتكرار بيتحسب مرة واحدة
 * بآخر كمية مكتوبة عشان «M 2 M 3» ما يطلعش مقاسين M.
 */
export function parseSizeRun(text, { defaultQty = 1 } = {}) {
  const raw = String(text ?? "").trim();
  if (!raw) return [];
  // المسافات والفواصل بتقسم، والرقم اللي جاي لوحده بيخص المقاس اللي قبله («S 2»)،
  // والرقم الملزوق بالمقاس بيخصه هو («S:2» أو «S2»).
  const tokens = raw.split(/[\s,،;|]+/).filter(Boolean);
  const bySize = new Map();
  let lastSize = null;
  for (const token of tokens) {
    if (/^\d+$/.test(token)) {
      if (lastSize !== null) bySize.set(lastSize, Math.max(0, Math.floor(Number(token))));
      continue;
    }
    const match = token.match(/^(.+?)[:×x*=\-]?(\d+)?$/i);
    if (!match) continue;
    const size = match[1].trim();
    if (!size) continue;
    const qty = match[2] === undefined ? Number(defaultQty) || 0 : Number(match[2]);
    bySize.set(size, Math.max(0, Math.floor(qty)));
    lastSize = size;
  }
  return [...bySize.entries()]
    .slice(0, MAX_SIZES)
    .map(([size, qty]) => ({ size, qty }));
}

/** إجمالي القطع في المسودة. */
export function totalPieces(draft) {
  return (draft?.rows ?? []).reduce((sum, row) => sum + (Number(row.qty) || 0), 0);
}

/** صيغة الـSKU: أساس المنتج + رقم اللون + رقم المقاس، زي نموذج الديسكتوب بالظبط. */
export function variantSku(skuBase, colourIndex, sizeIndex) {
  const base = String(skuBase ?? "").trim() || "SKU";
  return `${base}-${String(colourIndex).padStart(2, "0")}${String(sizeIndex).padStart(2, "0")}`;
}

/**
 * الصفوف -> تركيبات جاهزة للحفظ. اللون الفاضي معناه «بدون لون»، والمقاس الفاضي «مقاس موحد»،
 * فمنتج بلا تفاصيل لسه بيتحفظ بتركيبة واحدة بدل ما يترفض.
 */
export function buildVariants(draft) {
  const rows = (draft?.rows ?? []).filter((row) => String(row.size ?? "").trim() || Number(row.qty) > 0);
  const colours = (draft?.colours ?? []).filter((c) => String(c ?? "").trim());
  const colourList = colours.length ? colours : [""];
  const skuBase = draft?.skuBase ?? "";
  const price = Number(draft?.sellPrice) || 0;
  const reorder = String(Number(draft?.threshold) || 0);
  const variants = [];
  colourList.forEach((colour, ci) => {
    rows.forEach((row, si) => {
      variants.push({
        id: `intake-${ci + 1}-${si + 1}`,
        color: colour,
        size: String(row.size ?? "").trim() || "مقاس موحد",
        sku: variantSku(skuBase, ci + 1, si + 1),
        barcode: "",
        sellPrice: price,
        stock: Math.max(0, Math.floor(Number(row.qty) || 0)),
        reorderLevel: reorder,
        autoBarcode: true,
      });
    });
  });
  return variants;
}

/**
 * التحقق قبل أي حفظ. بيرجّع أخطاء بمفاتيح (مش نصوص) عشان الشاشة تترجمها،
 * وأول خطأ هو اللي بيتقال للمستخدم.
 */
export function validateIntake(draft) {
  const errors = {};
  const name = String(draft?.name ?? "").trim();
  if (!name) errors.name = "name_required";
  const price = Number(draft?.sellPrice);
  if (!Number.isFinite(price) || price <= 0) errors.sellPrice = "price_required";
  const cost = draft?.unitCost === "" || draft?.unitCost === undefined ? null : Number(draft.unitCost);
  if (cost !== null && (!Number.isFinite(cost) || cost < 0)) errors.unitCost = "cost_invalid";
  const pieces = totalPieces(draft);
  if (!(draft?.rows ?? []).length) errors.rows = "sizes_required";
  else if (pieces <= 0) errors.rows = "quantity_required";
  else if (pieces > MAX_INTAKE_PIECES) errors.rows = "quantity_too_large";
  return { ok: Object.keys(errors).length === 0, errors };
}

/**
 * مفتاح أول خطأ يمنع الانتقال من الخطوة دي. كل خطوة بتفحص اللي بتجمعه بس:
 * السعر قبل المقاسات، والكميات قبل المراجعة — فاللي بيوصل للمراجعة يبقى جاهز للحفظ.
 */
export function stepErrorKey(draft, step) {
  const { errors } = validateIntake(draft);
  const relevant = step === 0 ? ["name", "sellPrice", "unitCost"] : ["rows"];
  return relevant.map((key) => errors[key]).find(Boolean) ?? null;
}

/** المسودة -> جسم الطلب اللي بيتبعت لنفس مسار حفظ المنتج في الديسكتوب. */
export function buildIntakePayload(draft, { idempotencyKey } = {}) {
  const variants = buildVariants(draft);
  const cost = draft?.unitCost === "" || draft?.unitCost === undefined ? null : Number(draft.unitCost);
  return {
    name: String(draft?.name ?? "").trim(),
    description: String(draft?.description ?? "").trim(),
    categoryId: draft?.categoryId || undefined,
    brandId: draft?.brandId || undefined,
    season: draft?.season || undefined,
    material: draft?.material || undefined,
    threshold: String(Number(draft?.threshold) || 0),
    unitCost: cost,
    targetGender: draft?.targetGender || undefined,
    variants,
    warehouses: [],
    warehouseId: draft?.warehouseId || "",
    // مفتاح ثابت للسؤال/المنتج ده: إعادة المحاولة بعد انقطاع شبكة على الموبايل
    // لازم تكون نفس المنتج مش منتج تاني.
    idempotencyKey: idempotencyKey || draft?.idempotencyKey || undefined,
  };
}

/**
 * وين يروح زرار «إضافة منتج»: على الموبايل لإدخال سريع بعرض الشاشة، وعلى الديسكتوب
 * للنموذج الكامل. نفس المنتج ونفس مسار الحفظ، الفرق في الشكل اللي يناسب الجهاز.
 */
export function newProductHref(isMobile) {
  return isMobile ? "/products/intake" : "/cashier/products/new";
}

/** مسودة فاضية للمنتج الجديد. */
export function emptyIntakeDraft() {
  return {
    name: "",
    description: "",
    sellPrice: "",
    unitCost: "",
    threshold: "",
    skuBase: "",
    colours: [],
    rows: [],
    categoryId: "",
    brandId: "",
    season: "",
    material: "",
    targetGender: "",
    warehouseId: "",
    idempotencyKey: "",
  };
}
