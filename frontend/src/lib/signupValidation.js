/**
 * Inline validation for signup steps 1 and 3 — one Arabic sentence per
 * field, shown under the field itself. The forms carry `noValidate`, so the
 * browser's own bubble ("Please fill out this field.", in the browser's
 * language, not the shop's) never appears. Optional fields (full name,
 * city) are labelled «اختياري» in the UI and are not validated here.
 */
import { validatePhone } from "./phoneValidation";

const c = (ar, en) => ({ ar, en });
const tx = (copy, locale) => copy[locale];

/** Step 1 — who are you. Returns {field: message} for the invalid fields. */
export function validateIdentityStep({ email, password, confirmPassword }, locale = "ar") {
  const errors = {};
  const mail = String(email ?? "").trim();
  if (!mail) {
    errors.email = tx(c("أدخل البريد الإلكتروني.", "Enter your email address."), locale);
  } else if (!/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(mail)) {
    errors.email = tx(
      c("أدخل بريدًا إلكترونيًا صحيحًا، مثال: you@example.com", "Enter a valid email address, e.g. you@example.com"),
      locale,
    );
  }
  if (!password) {
    errors.password = tx(c("أدخل كلمة المرور.", "Enter a password."), locale);
  } else if (password.length < 12) {
    // The server requires 12 characters (password_too_weak): say so here,
    // under the field, before the round trip.
    errors.password = tx(
      c("كلمة المرور 12 حرفاً على الأقل — اختر كلمة أطول.", "Your password must be at least 12 characters."),
      locale,
    );
  }
  if (!confirmPassword) {
    errors.confirmPassword = tx(c("أدخل تأكيد كلمة المرور.", "Confirm your password."), locale);
  } else if (password && password !== confirmPassword) {
    errors.confirmPassword = tx(c("كلمتا المرور غير متطابقتين.", "Passwords do not match."), locale);
  }
  return errors;
}

/** Step 3 — shop data. Returns {field: message} for the invalid fields. */
export function validateShopDataStep({ shopName, phone, country }, locale = "ar") {
  const errors = {};
  if (!String(shopName ?? "").trim()) {
    errors.shopName = tx(c("أدخل اسم المحل / البراند التجاري.", "Enter your shop / brand name."), locale);
  }
  const checked = validatePhone(phone, country, locale);
  if (!checked.ok) errors.phone = checked.error;
  return errors;
}
