/** ملاحظات التشخيص (عداد الحزم وحالة السوكت) بتظهر للمالك في شاشة المكالمة، وهي كلام مطوّرين
 *  في وشّه: «صوت المساعد: 412 حزمة» مش معلومة تهمّه. بقت خلف مفتاح VITE_VOICE_DEBUG.
 *
 *  الحالة الحقيقية للمكالمة بتظهر من `state` (بيتهيّأ / أنت تتحدث / انتهت)، فالملاحظات دي
 *  مش بديل عنها — إسكاتها مش بيخفي حاجة محتاجها.
 */
export function voiceDebugEnabled(env) {
  const source = env ?? (typeof import.meta !== "undefined" ? import.meta.env : undefined);
  return Boolean(source && (source.VITE_VOICE_DEBUG === "1" || source.VITE_VOICE_DEBUG === true));
}

export function audioDebugNote(frames, enabled = voiceDebugEnabled()) {
  return enabled ? `صوت المساعد: ${frames} حزمة` : "";
}

export function socketDebugNote(type, code, enabled = voiceDebugEnabled()) {
  if (!enabled) return "";
  if (type === "close") return `قناة الصوت: مغلقة (${code ?? "?"})`;
  return `قناة الصوت: ${type === "open" ? "متصلة" : "غير متاحة"}`;
}
