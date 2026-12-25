// One definition of "top customer" (B-28), mirroring the backend constant
// VIP_LIFETIME_VALUE_THRESHOLD in customers/services/customer.py. The list,
// the segment filter (server-side) and the drawer badge must agree; the
// drawer used to add "or >= 3 orders" so the same person differed by screen.
export const VIP_LIFETIME_VALUE_THRESHOLD = 1000;

export function isTopCustomer(lifetimeValue) {
  return (Number(lifetimeValue) || 0) >= VIP_LIFETIME_VALUE_THRESHOLD;
}

// Consistent initials everywhere (B-45): first letters of the first two
// words, code-point safe so emoji/surrogate names do not break.
export function customerInitials(name) {
  // A leading bracketed tag ("[تجريبي] ملك أحمد") is a label, not part of the
  // person: initials come from the real name's first two letter-words, never
  // "[م". Punctuation/emoji-only words are skipped the same way.
  const words = String(name || "")
    .replace(/^\s*[\[(][^\])]*[\])]\s*/, "")
    .trim()
    .split(/\s+/)
    .map((word) => word.replace(/^[^\p{L}\p{N}]+/u, ""))
    .filter((word) => /^[\p{L}\p{N}]/u.test(word));
  if (!words.length) return "—";
  return words
    .slice(0, 2)
    .map((word) => [...word][0])
    .join("")
    .toUpperCase();
}
