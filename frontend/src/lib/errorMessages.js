/**
 * One Arabic sentence per identity error code.
 *
 * The API answers with a stable `code` and a precise English message. The code is
 * the contract; the English is for logs and support, and must never reach a
 * customer's screen in the Arabic locale. Everything a sign-in, sign-up, reset or
 * invitation screen can show lives here so the wording is fixed in one place.
 *
 * Adding a code in `backend/app/modules/identity/errors.py` without adding it
 * here fails `errorMessages.test.js`.
 */

export const AUTH_ERROR_TEXT = {
  invalid_credentials: "كلمة المرور غير صحيحة.",
  account_not_found:
    "لا يوجد حساب بهذا البريد الإلكتروني. تأكد من البريد أو أنشئ حسابًا جديدًا.",
  account_locked:
    "أوقفنا المحاولة مؤقتًا بعد عدة محاولات خاطئة. انتظر قليلًا ثم حاول مرة أخرى.",
  email_not_verified:
    "لم يتم تأكيد بريدك الإلكتروني بعد. أدخل كود التأكيد الذي أرسلناه إلى بريدك ثم حاول مرة أخرى.",
  account_unavailable:
    "هذا الحساب غير متاح حاليًا. لو أنت صاحب المحل، تواصل مع دعم فهرست؛ ولو أنت موظف، اسأل صاحب المحل.",
  reset_token_invalid:
    "رابط إعادة تعيين كلمة المرور غير صالح أو انتهت صلاحيته. اطلب رابطًا جديدًا.",
  // The email-verification LINK is cancelled (design §11): verification is
  // a code now. The old code stays mapped (the backend still pins it at
  // this HEAD) but its sentence is code wording, never link wording.
  verification_token_invalid:
    "كود تأكيد البريد غير صالح أو انتهت صلاحيته. اطلب كودًا جديدًا.",
  verification_code_invalid:
    "كود التأكيد غير صحيح. تأكد من الأرقام وحاول مرة أخرى.",
  verification_code_expired:
    "انتهت صلاحية كود التأكيد. اطلب كودًا جديدًا.",
  verification_code_locked:
    "محاولات كثيرة بكود خاطئ. اطلب كودًا جديدًا بعد قليل.",
  password_too_weak:
    "كلمة المرور غير مقبولة. استخدم اثني عشر حرفًا على الأقل، وتجنّب الكلمات الشائعة أو اسم بريدك.",
  current_password_incorrect: "كلمة المرور الحالية غير صحيحة.",
  captcha_required: "أكمل التحقق الأمني ثم حاول مرة أخرى.",
  rate_limit_exceeded: "المحاولات كثيرة في وقت قصير. انتظر قليلًا ثم حاول مرة أخرى.",
  permission_denied: "هذا الإجراء ليس من صلاحيات حسابك. اسأل صاحب المحل إن كنت تحتاج إليه.",
  validation_error: "البيانات المدخلة غير مكتملة أو غير صحيحة. راجع الحقول ثم حاول.",
  not_found: "لم نجد ما تبحث عنه. حدّث الصفحة ثم حاول مرة أخرى.",
  conflict: "تغيّر شيء في الحساب أثناء عملك. حدّث الصفحة واعرض الوضع الحالي ثم حاول مرة أخرى.",
  timeout: "الاتصال بطيء. تحقق من الشبكة ثم حاول مرة أخرى.",
  network: "تعذّر الوصول إلى الخادم. تحقق من الاتصال ثم حاول مرة أخرى.",
  unauthorized: "انتهت الجلسة. سجّل الدخول من جديد.",
  missing_refresh_cookie:
    "تعذّر تحديد الجهاز الذي أرسل الطلب. أعد تحميل الصفحة ثم حاول مرة أخرى.",
};

/**
 * Codes whose sentence the API composes around a real number or reason, such as
 * "at least 8 characters" when a shop switched the strong policy off, or "too
 * common" when the length was fine. The mapped line above is the safe fallback
 * for an English body; when the API already answered in Arabic it is the only
 * sentence that matches the password the customer actually typed.
 */
const SERVER_PRECISE_CODES = new Set(["password_too_weak", "account_locked"]);

const GENERIC_ARABIC = "تعذّر إتمام العملية الآن. حاول مرة أخرى بعد قليل.";
const ARABIC_LETTER = /[\u0600-\u06FF]/;

/**
 * The sentence to show for a failed auth call.
 *
 * @param {unknown} error  an ApiError from src/lib/api.js (code + message)
 * @param {{ar: string, en: string}} copy  the page's own fallback pair
 * @param {"ar"|"en"} locale
 * @param {Record<string, string>} [overrides]  page-specific Arabic wording for a code
 *   (an invitation's 404 is not a missing record, it is a dead link)
 */
export function authErrorText(error, copy, locale = "ar", overrides = null) {
  const code = error && typeof error === "object" ? error.code : null;
  const message = error && typeof error === "object" ? error.message : null;
  const known = (code && overrides && overrides[code]) || (code ? AUTH_ERROR_TEXT[code] : null);

  if (locale === "en") {
    // Network/timeout messages are composed in Arabic by api.js; never show
    // them on an English page.
    if (code === "network") return "Could not reach the server. Check your connection and try again.";
    if (code === "timeout") return "The connection is slow. Check your network and try again.";
    // English pages keep the server's precise message; it is the fallback pair
    // when the failure never reached the server (offline, aborted).
    return message || (copy && copy.en) || "Something went wrong. Try again.";
  }

  if (
    SERVER_PRECISE_CODES.has(code) &&
    typeof message === "string" &&
    ARABIC_LETTER.test(message)
  ) {
    return message;
  }

  if (known) return known;
  // A message that is already Arabic came from our own UI layer, not the API.
  if (typeof message === "string" && ARABIC_LETTER.test(message)) return message;
  return (copy && copy.ar) || GENERIC_ARABIC;
}
