/**
 * Return-reason labels, one home for every surface that shows a reason.
 *
 * The stored values are codes for the built-ins (the registry default is
 * ["size", "defect", "changed_mind", "wrong_item"] and the code is what is
 * recorded on each returned item), so the code stays internal and every
 * owner/cashier surface — settings chips, the till's reason picker, reports —
 * reads the Arabic label from here. A reason the owner typed themselves is
 * already their own words and passes through unchanged.
 */
export const RETURN_REASON_LABELS = Object.freeze({
  size: "المقاس",
  defect: "عيب في القطعة",
  changed_mind: "غيّر العميل رأيه",
  wrong_item: "قطعة خطأ",
});

/** English labels for the built-ins; owner-typed reasons pass through. */
export const RETURN_REASON_LABELS_EN = Object.freeze({
  size: "Size",
  defect: "Item defect",
  changed_mind: "Customer changed their mind",
  wrong_item: "Wrong item",
});

export function returnReasonLabel(reason, lang = "ar") {
  const labels = lang === "en" ? RETURN_REASON_LABELS_EN : RETURN_REASON_LABELS;
  return labels[reason] ?? reason;
}
