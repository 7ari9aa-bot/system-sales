// تعديل سعر ورصيد مقاس واحد من نفس شاشة المخزون، على الموبايل والديسكتوب.
//
// الشاشة كانت بتوريك الأرقام وخلاص: تغيير سعر أو تصحيح رصيد كان لازم يمرّ على نموذج المنتج
// الكامل (مصمّم للديسكتوب) أو على الجرد الفعلي. هنا المنطق نقي وبلا React، فالقرارات القابلة
// للخطأ (السعر مش رقم، الرصيد كسر، مفيش تغيير، تصفير الرصيد) ليها اختبارات قبل أي طلب.
//
// المسارات هي نفس مسارات الديسكتوب بالحرف: PATCH /variants/{id} للسعر، POST /inventory/movements
// للرصيد، POST /products/{id}/archive للأرشفة. مفيش مسار تاني بيتبني للموبايل.

/** الرصيد في الخادم بيتغيّر بحركة مخزون، و«adjust» معناها «خلّي الرصيد كذا» مش «زوّد كذا». */
export const STOCK_DIRECTION = { set: "adjust", out: "out" };

/** قيم الحقول كما بيكتبها صاحب المحل، لكل مقاس. */
export function draftFromVariants(variants) {
  const draft = {};
  for (const v of variants ?? []) {
    draft[v.id] = { price: String(v.sellPrice ?? v.price ?? ""), stock: String(v.stock ?? 0) };
  }
  return draft;
}

/** سعر مكتوب → رقم صالح، أو null لو فاضي/مش رقم/أقل من أو يساوي صفر. */
export function parsePrice(text) {
  const raw = String(text ?? "").trim();
  if (!raw) return null;
  const n = Number(raw.replace(/,/g, ""));
  if (!Number.isFinite(n) || n <= 0) return null;
  return Math.round(n * 100) / 100;
}

/** رصيد مكتوب → عدد صحيح 0 أو أكثر، أو null. */
export function parseStock(text) {
  const raw = String(text ?? "").trim();
  if (!raw) return null;
  if (!/^\d+$/.test(raw)) return null;
  return Number(raw);
}

/**
 * حركة الرصيد اللي بتوصل للرقم الجديد، أو null لو مفيش تغيير.
 *
 * «adjust» بتضع الرصيد على الرقم، والخادم بيرفض صفر لكل الحركات، فالتصفير بيتعمل بحركة صرف
 * بكامل المتاح — نفس اللي الجرد بيعمله (countToMovement).
 */
export function stockMove(current, next) {
  const from = Number(current) || 0;
  if (!Number.isInteger(next) || next < 0) return null;
  if (next === from) return null;
  if (next === 0) {
    if (from <= 0) return null;
    return { direction: STOCK_DIRECTION.out, quantity: from };
  }
  return { direction: STOCK_DIRECTION.set, quantity: next };
}

/**
 * الفرق بين المسودة والحقيقة: اللي هيتغير بس، وأخطاء مكتوبة باسم المقاس وسببه.
 *
 * «مفيش تغيير» مش خطأ: صاحب المحل ممكن يفتح، يبص، ويقفل. لكن سعر مش رقم أو رصيد بكسر
 * بيتوقفوا قبل أي طلب، لأن الحفظ الناقص أسوأ من عدم الحفظ.
 */
export function planQuickEdit(variants, draft) {
  const priceChanges = [];
  const stockMoves = [];
  const errors = [];

  for (const v of variants ?? []) {
    const label = [v.color, v.size].filter(Boolean).join(" / ") || v.sku || "مقاس";
    const row = draft?.[v.id] ?? {};

    if (row.price !== undefined) {
      const next = parsePrice(row.price);
      if (next === null) errors.push({ variantId: v.id, field: "price", message: `${label}: يجب أن يكون السعر رقمًا أكبر من صفر` });
      else if (Math.abs(next - Number(v.sellPrice ?? v.price ?? 0)) >= 0.005) priceChanges.push({ variantId: v.id, price: next });
    }

    if (row.stock !== undefined) {
      const next = parseStock(row.stock);
      if (next === null) errors.push({ variantId: v.id, field: "stock", message: `${label}: يجب أن يكون الرصيد عددًا صحيحًا 0 أو أكثر` });
      else {
        const move = stockMove(v.stock, next);
        if (move) stockMoves.push({ variantId: v.id, ...move });
      }
    }
  }

  return { priceChanges, stockMoves, errors, empty: priceChanges.length === 0 && stockMoves.length === 0 };
}
