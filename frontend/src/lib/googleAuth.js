// Google sign-in helpers shared by Login and Register: ONE place builds the
// authorize link and ONE place turns the backend's ?error= code into words.
import { currentVisitorId } from "@/lib/visitorId";

/** /api/v1/auth/google/authorize with where to land and which visitor this is.
 *  The visitor id is only attached when the tracker already created one (never
 *  invented here), mirroring email signup. `shopName` is the store/brand name
 *  the person typed on the sign-up page: it travels in the signed OAuth state
 *  so the callback can name the new account's store after it — Shopify and
 *  Slack both require the store/workspace name at signup instead of deriving
 *  one from the email, and a Google sign-up with no store name is refused.
 *  `extra` carries the signup choices made before the round-trip (the app
 *  card, the plan, the country) so the callback creates the right app
 *  instead of dropping them — the old code lost the sector here. */
export function googleAuthorizeUrl(returnTo = "/dashboard", visitorId = currentVisitorId(), shopName = "", extra = {}) {
  const params = new URLSearchParams();
  if (returnTo && returnTo !== "/dashboard" && returnTo !== "/") params.set("returnTo", returnTo);
  if (visitorId) params.set("visitor_id", visitorId);
  const name = typeof shopName === "string" ? shopName.trim() : "";
  if (name) params.set("shop_name", name.slice(0, 255));
  for (const [key, value] of [["sector", extra?.sector], ["plan", extra?.plan], ["country", extra?.country]]) {
    if (typeof value === "string" && value.trim()) params.set(key, value.trim());
  }
  const qs = params.toString();
  return `/api/v1/auth/google/authorize${qs ? `?${qs}` : ""}`;
}

/** The one-time proof the backend's callback redirect carries on success:
 *  `google_signed_in=1` on the landing URL. AuthContext consumes it once
 *  on mount and clears the stored workspace scope only after the session
 *  it proves is confirmed — the scope belonged to whoever signed in last,
 *  and the Google path never runs AuthContext login/verifyMfa/register.
 *  A returning session lands with no marker and keeps its remembered
 *  workspace; a failed Google attempt never carries one. */
export const GOOGLE_SIGNED_IN_PARAM = "google_signed_in";

/** Consume the Google sign-in marker from the landing URL, once.
 *  Returns true only when the marker is present with value "1", and
 *  strips it (keeping any other query and the hash) so a reload or a
 *  later visit never replays the clear. `search` is explicit in tests;
 *  the browser call passes nothing and reads window.location.search. */
export function consumeGoogleSignInMarker(search) {
  const query = search ?? (typeof window !== "undefined" ? window.location.search : "");
  const params = new URLSearchParams(query);
  if (params.get(GOOGLE_SIGNED_IN_PARAM) !== "1") return false;
  params.delete(GOOGLE_SIGNED_IN_PARAM);
  if (typeof window !== "undefined" && window.history?.replaceState) {
    const qs = params.toString();
    const url = `${window.location.pathname}${qs ? `?${qs}` : ""}${window.location.hash}`;
    window.history.replaceState(null, "", url);
  }
  return true;
}

const MESSAGES = {
  google_denied: ["تم إلغاء تسجيل الدخول بجوجل", "Google sign-in was cancelled"],
  google_invalid_state: ["انتهت صلاحية المحاولة، حاول مرة أخرى", "That attempt expired, please try again"],
  google_not_configured: ["تسجيل الدخول بجوجل غير متاح حالياً", "Google sign-in is not available right now"],
  google_token_exchange: ["تعذّر الاتصال بجوجل، حاول مرة أخرى", "Could not reach Google, please try again"],
  google_no_token: ["تعذّر الاتصال بجوجل، حاول مرة أخرى", "Could not reach Google, please try again"],
  google_profile: ["تعذّر قراءة بيانات حسابك من جوجل", "Could not read your Google profile"],
  google_no_email: ["حساب جوجل هذا لا يحتوي على بريد إلكتروني", "This Google account has no email address"],
  google_email_unverified: [
    "بريدك غير مؤكد. أكّده من رسالة التفعيل أو سجّل الدخول بكلمة المرور",
    "Your email is not verified. Confirm it from the activation email or sign in with your password",
  ],
  google_mfa_required: [
    "حسابك محمي بالتحقق بخطوتين. سجّل الدخول بالبريد وكلمة المرور",
    "Your account uses two-step verification. Sign in with your email and password",
  ],
  google_account_unavailable: ["هذا الحساب غير متاح لتسجيل الدخول حالياً", "This account cannot sign in right now"],
  google_store_name_required: [
    "لإنشاء حساب جديد بجوجل أدخل اسم المحل / البراند من صفحة التسجيل أولاً",
    "To create a new account with Google, enter your shop / brand name on the sign-up page first",
  ],
  google_failed: ["حدثت مشكلة في تسجيل الدخول بجوجل، جرّب مرة أخرى بعد قليل", "Something went wrong signing in with Google, please try again shortly"],
};

/** The readable message for a ?error=google_* code, or "" when it is not ours. */
export function googleErrorMessage(search = window.location.search, locale = "ar") {
  const code = new URLSearchParams(search).get("error");
  const pair = code && MESSAGES[code];
  if (!pair) return "";
  return pair[locale === "en" ? 1 : 0];
}
