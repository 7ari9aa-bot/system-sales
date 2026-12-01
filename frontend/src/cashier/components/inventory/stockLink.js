// الرابط من الداشبورد بيوصل للقايمة مفلترة: «مقاسات قاربت على النفاد» بيفتح نفس المقاسات،
// مش شاشة مخزون كاملة يدوّر فيها صاحب المحل تاني. القيم المقبولة هي نفس قيم فلتر الحالة.
export const STOCK_STATUSES = ["in", "low", "out"];

/** الحالة اللي الرابط طلبها، أو "" لو مفيش أو مش معروفة (الفلتر بيبقى على «الكل»). */
export function statusFromSearch(search) {
  const raw = String(search ?? "");
  const query = raw.startsWith("?") ? raw.slice(1) : raw;
  const value = new URLSearchParams(query).get("status") ?? "";
  return STOCK_STATUSES.includes(value) ? value : "";
}
