// صور الإدخال السريع: الصورة هي اللي بتبيع في محل ملابس، والموبايل هو الكاميرا.
// المنطق هنا نقي وبلا React عشان يتختبر لوحده: مين بيتقبل، مين بيترفض وليه، الترتيب، والغلاف.
import { imageProblem } from "@/cashier/api/productImage";

/** أقصى عدد صور في إدخال واحد — نفس سقف ما يقبله المحل في شاشة المنتج، مقصوص للموبايل. */
export const MAX_INTAKE_PHOTOS = 5;

const keyOf = (file) => `${file?.name ?? ""}|${file?.size ?? 0}|${file?.lastModified ?? 0}`;

/**
 * ضم ملفات مختارة للي موجود. بترجّع { photos, rejected }:
 *  - المكرر (نفس الاسم والحجم والتاريخ) بيترفض بدل ما يتحمّل مرتين،
 *  - غير الصورة أو الأكبر من السقف بيترفض برسالة من imageProblem،
 *  - الزيادة عن MAX_INTAKE_PHOTOS بتترفض بـ too_many،
 *  - والترتيب: الموجود الأول زي ما هو، والجديد بعده — فأول صورة بتفضل الغلاف.
 */
export function addPhotos(existing, incoming, { max = MAX_INTAKE_PHOTOS } = {}) {
  const photos = [...(existing ?? [])];
  const rejected = [];
  const seen = new Set(photos.map(keyOf));

  for (const file of [...(incoming ?? [])]) {
    if (!file) continue;
    const problem = imageProblem(file);
    if (problem) {
      rejected.push({ name: file.name ?? "", reason: problem });
      continue;
    }
    const key = keyOf(file);
    if (seen.has(key)) {
      rejected.push({ name: file.name ?? "", reason: "duplicate" });
      continue;
    }
    if (photos.length >= max) {
      rejected.push({ name: file.name ?? "", reason: "too_many" });
      continue;
    }
    photos.push(file);
    seen.add(key);
  }

  return { photos, rejected };
}

/** حذف صورة بالترتيب؛ لو الصورة الغلاف اتشالت، اللي بعدها تبقى الغلاف. */
export function removePhoto(photos, index) {
  return [...(photos ?? [])].filter((_, i) => i !== index);
}

/** الصورة اللي المستخدم بيقول عليها «دي الغلاف» بتتقدم للأول، والباقي بترتيبه. */
export function makeCover(photos, index) {
  const list = [...(photos ?? [])];
  if (index <= 0 || index >= list.length) return list;
  const [picked] = list.splice(index, 1);
  return [picked, ...list];
}

/** رسالة الرفض للعرض: من غير تكرار، وباسم الملف عشان صاحب المحل يعرف أنهي صورة. */
export function rejectionMessage(rejected, labels = {}) {
  const items = [...(rejected ?? [])];
  if (!items.length) return null;
  const duplicate = labels.duplicate ?? "الصورة مضافة بالفعل";
  const tooMany = labels.too_many ?? `أقصى عدد ${MAX_INTAKE_PHOTOS} صور`;
  return items
    .map((r) => `${r.name ? `${r.name}: ` : ""}${r.reason === "duplicate" ? duplicate : r.reason === "too_many" ? tooMany : r.reason}`)
    .join(" • ");
}
