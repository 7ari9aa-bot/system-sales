// wa.me needs full international digits. Stored phones are canonical
// (+20…) when they came through the API, but legacy rows can still hold a
// local spelling ("010…") — stripping non-digits from those produced an
// invalid WhatsApp link (deep-audit B-30). Only spellings whose country is
// unambiguous from the shape are completed (Egyptian 01…, Saudi 05…);
// anything else returns null so the UI hides the action instead of
// inventing a country.
export function whatsappDigits(phone) {
  if (!phone) return null;
  let digits = String(phone).replace(/[^0-9]/g, "");
  if (!digits) return null;
  if (digits.startsWith("00")) digits = digits.slice(2);
  if (digits.startsWith("0")) {
    if (/^01\d{9}$/.test(digits)) return `20${digits.slice(1)}`; // EG mobile
    if (/^05\d{8}$/.test(digits)) return `966${digits.slice(1)}`; // SA mobile
    return null;
  }
  if (/^1\d{9}$/.test(digits)) return `20${digits}`; // EG national, no trunk
  if (/^5\d{8}$/.test(digits)) return `966${digits}`; // SA national, no trunk
  if (digits.length >= 11 && digits.length <= 15) return digits; // already international
  return null;
}

export function whatsappHref(phone) {
  const digits = whatsappDigits(phone);
  return digits ? `https://wa.me/${digits}` : null;
}

export function telHref(phone) {
  if (!phone) return null;
  const cleaned = String(phone).replace(/[^+0-9]/g, "");
  return cleaned.replace(/[^0-9]/g, "").length >= 7 ? `tel:${cleaned}` : null;
}
