import React, { useEffect, useRef, useState } from "react";
import { useAuthLocale } from "@/lib/authLocale";
import { Link, useNavigate, useSearchParams } from "react-router-dom";
import { useAuth } from "@/lib/AuthContext";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { UserPlus, Mail, Lock, Loader2, User, CheckCircle2, ArrowLeft, Eye, EyeOff } from "lucide-react";
import AuthLayout from "@/components/AuthLayout";
import Turnstile, { turnstileEnabled } from "@/components/Turnstile";
import VerticalCardGrid from "@/components/auth/VerticalCardGrid";
import PlanChoice from "@/components/auth/PlanChoice";
import { PLAN_CODES, fetchPlanCatalogue, legalUrls } from "@/lib/planCatalogue";
import ShopDataForm from "@/components/auth/ShopDataForm";
import { safeReturnTo } from "@/lib/authReturnTo";
import { googleAuthorizeUrl, googleErrorMessage } from "@/lib/googleAuth";
import { COUNTRIES, registerPayload } from "@/lib/registerPayload";
import { fetchVerticalsResult, isVerticalAvailable, normaliseVerticalId, verticalName } from "@/lib/apps";
import { authErrorText } from "@/lib/errorMessages";
import { validateIdentityStep, validateShopDataStep } from "@/lib/signupValidation";

const c = (ar, en) => ({ ar, en });
const tx = (copy, locale) => copy[locale];

/** One inline Arabic sentence under its field (never a browser bubble). */
function FieldError({ id, message }) {
  if (!message) return null;
  return (
    <p id={id} role="alert" dir="auto" className="text-[12px] leading-relaxed text-destructive">
      {message}
    </p>
  );
}

/** Google "G" button, shared by step 1 (start) and step 4 (finish). */
function GoogleButton({ onClick, label }) {
  return (
    <button type="button" onClick={onClick} className="flex items-center justify-center gap-2 w-full rounded-md border border-border bg-background px-4 py-2.5 text-xs sm:text-sm font-medium transition-colors hover:bg-accent">
      <svg xmlns="http://www.w3.org/2000/svg" width="18" height="18" viewBox="0 0 24 24" className="shrink-0" aria-hidden="true">
        <path fill="#4285F4" d="M22.56 12.25c0-.78-.07-1.53-.2-2.25H12v4.26h5.92c-.26 1.37-1.04 2.53-2.21 3.31v2.77h3.57c2.08-1.92 3.28-4.74 3.28-8.09z"/>
        <path fill="#34A853" d="M12 23c2.97 0 5.46-.98 7.28-2.66l-3.57-2.77c-.98.66-2.23 1.06-3.71 1.06-2.86 0-5.29-1.93-6.16-4.53H2.18v2.84C3.99 20.53 7.7 23 12 23z"/>
        <path fill="#FBBC05" d="M5.84 14.09c-.22-.66-.35-1.36-.35-2.09s.13-1.43.35-2.09V7.07H2.18C1.43 8.55 1 10.22 1 12s.43 3.45 1.18 4.93l2.85-2.22.81-.62z"/>
        <path fill="#EA4335" d="M12 5.38c1.62 0 3.06.56 4.21 1.64l3.15-3.15C17.45 2.09 14.97 1 12 1 7.7 1 3.99 3.47 2.18 7.07l3.66 2.84c.87-2.6 3.3-4.53 6.16-4.53z"/>
      </svg>
      {label}
    </button>
  );
}

// Plan codes the pricing page links with (/register?plan=<code>). Display
// data (names/prices/limits/descriptions) comes from the public catalogue
// via lib/planCatalogue — never a second hardcoded copy here. Unknown
// codes register on starter exactly as before.

// Wizard draft (deep-audit A06): refresh / browser-back / switching to the
// email app must not restart signup. sessionStorage (tab-scoped, gone when
// the tab closes), NEVER the password, terms or captcha token.
const DRAFT_KEY = "fihrist:register-draft";
function readDraft() {
  try {
    const raw = window.sessionStorage.getItem(DRAFT_KEY);
    const draft = raw ? JSON.parse(raw) : null;
    return draft && typeof draft === "object" ? draft : {};
  } catch {
    return {};
  }
}

const STEP_TITLES = [
  { ar: "من أنت؟", en: "Who are you?" },
  { ar: "اختر تطبيقك", en: "Choose your app" },
  { ar: "بيانات المحل", en: "Your shop" },
  { ar: "اختر الباقة", en: "Choose your plan" },
];

export default function Register() {
  const [searchParams] = useSearchParams();
  const navigate = useNavigate();
  const sectorFromUrl = searchParams.get("sector") || searchParams.get("app") || "";
  const planFromUrl = searchParams.get("plan") || "";
  const billingFromUrl = searchParams.get("billing") === "year" ? "year" : "month";
  const countryFromUrl = searchParams.get("country") || "";

  const locale = useAuthLocale();
  const [draft] = useState(readDraft);
  const [step, setStep] = useState(() => {
    const fromHash = Number(new URLSearchParams(window.location.hash.slice(1)).get("step"));
    if (fromHash >= 1 && fromHash <= 4) return fromHash;
    return draft.step >= 1 && draft.step <= 4 ? draft.step : 1;
  });

  // Step 1 — who are you. Google is offered HERE, first screen (Slack/
  // Stripe pattern: social option visible at entry, never buried at the
  // end of a wizard); choosing it skips the password fields and walks
  // the same app/shop/plan steps, because a new Google account still
  // needs a shop name + terms before the OAuth round trip (the backend
  // refuses to name a store after the email). viaGoogle remembers the
  // chosen path across refresh (draft) so step 4 finishes with Google.
  const [viaGoogle, setViaGoogle] = useState(Boolean(draft.viaGoogle));
  const [fullName, setFullName] = useState(draft.fullName || "");
  const [email, setEmail] = useState(draft.email || "");
  const [password, setPassword] = useState("");
  const [confirmPassword, setConfirmPassword] = useState("");
  const [showPassword, setShowPassword] = useState(false);
  const [showConfirmPassword, setShowConfirmPassword] = useState(false);
  // Per-field Arabic errors for steps 1 and 3 (inline, under the field).
  const [fieldErrors, setFieldErrors] = useState({});
  const clearFieldError = (field) =>
    setFieldErrors((prev) => (prev[field] ? { ...prev, [field]: undefined } : prev));

  // Step 2 — the app card. NO default: nothing is pre-selected, the
  // customer must click the card themselves (design §2, §6.4).
  const [verticals, setVerticals] = useState([]);
  const [verticalsStatus, setVerticalsStatus] = useState("loading"); // loading|server|fallback
  const [verticalsRetry, setVerticalsRetry] = useState(0);
  const [vertical, setVertical] = useState(draft.vertical || "");
  useEffect(() => {
    let alive = true;
    setVerticalsStatus("loading");
    fetchVerticalsResult().then(({ verticals: list, source }) => {
      if (!alive) return;
      setVerticals(list);
      setVerticalsStatus(source);
      const fromUrl = normaliseVerticalId(sectorFromUrl);
      const match = list.find((v) => v.id === fromUrl && isVerticalAvailable(v));
      if (match) setVertical(match.id);
      // A restored choice the server no longer offers is dropped, not
      // carried to a submit-time rejection.
      setVertical((current) =>
        current && !list.some((v) => v.id === current && isVerticalAvailable(v)) ? "" : current,
      );
    });
    return () => { alive = false; };
  }, [sectorFromUrl, verticalsRetry]);

  // Step 3 — shop data, varying by the chosen app.
  const [shopData, setShopData] = useState({
    shopName: draft.shopData?.shopName || "",
    country: COUNTRIES.some((k) => k.code === countryFromUrl)
      ? countryFromUrl
      : draft.shopData?.country || "EG",
    city: draft.shopData?.city || "",
    phone: draft.shopData?.phone || "",
    branches: draft.shopData?.branches || "1",
    tables: draft.shopData?.tables || "",
    serviceModel: draft.shopData?.serviceModel || "dine-in",
    licenceNumber: draft.shopData?.licenceNumber || "",
  });

  // Step 4 — plan (shown AFTER the customer sees what they get, not before).
  const [plan, setPlan] = useState(PLAN_CODES.includes(planFromUrl) ? planFromUrl : draft.plan || "starter");
  const [terms, setTerms] = useState(false);
  // Plan catalogue for the shop country (finding 4): fetched when the
  // plan step is reached, refetched if the country changed on step 3.
  // Failure never blocks signup — PlanChoice keeps names selectable.
  const [planCatalogue, setPlanCatalogue] = useState(null);
  const [planStatus, setPlanStatus] = useState("idle"); // idle|loading|ready|error
  const [planRetry, setPlanRetry] = useState(0);
  useEffect(() => {
    if (step !== 4) return undefined;
    let alive = true;
    setPlanStatus("loading");
    fetchPlanCatalogue(shopData.country)
      .then((plans) => { if (alive) { setPlanCatalogue(plans); setPlanStatus("ready"); } })
      .catch(() => { if (alive) setPlanStatus("error"); });
    return () => { alive = false; };
  }, [step, shopData.country, planRetry]);
  const legal = legalUrls(shopData.country, locale);
  const { register } = useAuth();
  const [loading, setLoading] = useState(false);
  // Round 5, UX-M3: a Google sign-up refused for want of a store name
  // lands back HERE (?error=google_store_name_required) with the
  // readable message, instead of on /login where the name cannot be
  // supplied at all.
  const [error, setError] = useState(() => googleErrorMessage(window.location.search, locale));
  const errorRef = useRef(null);
  useEffect(() => {
    if (error) errorRef.current?.focus();
  }, [error]);
  const [captchaToken, setCaptchaToken] = useState(null);
  const [captchaReset, setCaptchaReset] = useState(0);

  useEffect(() => {
    try {
      window.sessionStorage.setItem(
        DRAFT_KEY,
        JSON.stringify({ step, fullName, email, vertical, shopData, plan, viaGoogle }),
      );
    } catch { /* private mode: the wizard still works in-memory */ }
    const url = new URL(window.location.href);
    url.hash = `step=${step}`;
    window.history.replaceState(window.history.state, "", url);
  }, [step, fullName, email, vertical, shopData, plan, viaGoogle]);

  const selectedVertical = verticals.find((v) => v.id === vertical) || null;
  // After the code is verified the owner lands on the setup checklist
  // (step 5); a deep link they came with survives through it.
  const setupDestination = (() => {
    const back = safeReturnTo();
    return back === "/dashboard" ? "/setup" : `/setup?returnTo=${encodeURIComponent(back)}`;
  })();

  const handleGoogleSignup = (e) => {
    e.preventDefault();
    // Google creates the same account, so it needs the same agreement the
    // form enforces — the checkbox is not decoration for one path only.
    if (!terms) {
      setError(tx(c("وافق على شروط الاستخدام وسياسة الخصوصية أولاً", "Please agree to the terms of use and privacy policy first"), locale));
      return;
    }
    // The store name travels with the Google round trip (signed OAuth state)
    // so the new account's store is named after it. A Google sign-up with no
    // store name is refused server-side rather than named after the email,
    // so the name is asked for on step 3 before leaving for Google.
    if (!shopData.shopName.trim()) {
      setError(tx(c("أدخل اسم المحل / البراند التجاري أولاً قبل التسجيل بجوجل", "Enter your shop / brand name first to sign up with Google"), locale));
      setStep(3);
      return;
    }
    // No scope clearing here: the click proves nothing — the sign-in may
    // still fail at Google, and clearing now would wipe a legitimate
    // remembered workspace on a mere cancelled attempt. The backend's
    // callback redirect carries google_signed_in=1 on success, and
    // AuthContext clears the scope once, after that session is confirmed.
    window.location.href = googleAuthorizeUrl(setupDestination, undefined, shopData.shopName, {
      sector: vertical,
      plan,
      country: shopData.country,
    });
  };

  const nextFromIdentity = () => {
    setViaGoogle(false);
    setError("");
    const errors = validateIdentityStep({ email, password, confirmPassword }, locale);
    setFieldErrors(errors);
    const firstInvalid = ["email", "password", "confirmPassword"].find((f) => errors[f]);
    if (firstInvalid) {
      document.getElementById(firstInvalid === "confirmPassword" ? "confirm" : firstInvalid)?.focus();
      return;
    }
    setStep(2);
  };

  const nextFromShopData = () => {
    setError("");
    const errors = validateShopDataStep(
      { shopName: shopData.shopName, phone: shopData.phone, country: shopData.country },
      locale,
    );
    setFieldErrors(errors);
    if (errors.shopName) {
      document.getElementById("shop-name")?.focus();
      return;
    }
    if (errors.phone) {
      document.getElementById("phone")?.focus();
      return;
    }
    setStep(4);
  };

  const handleSubmit = async (e) => {
    e.preventDefault();
    setError("");
    // The terms are enforced HERE, client-side: an unticked signup never
    // reaches the server (the old form sent terms_accepted only when
    // ticked and never checked the box at all).
    if (!terms) {
      setError(tx(c("وافق على شروط الاستخدام وسياسة الخصوصية أولاً", "Please agree to the terms of use and privacy policy first"), locale));
      return;
    }
    setLoading(true);
    try {
      await register(registerPayload({
        email, password, captchaToken,
        shopName: shopData.shopName, country: shopData.country, terms,
        fullName, phone: shopData.phone, sector: vertical, branches: shopData.branches,
        plan, city: shopData.city, tables: shopData.tables,
        serviceModel: shopData.serviceModel, licenceNumber: shopData.licenceNumber,
      }));
      // Step 1 ends with a verification CODE on the email (design §11):
      // the account is created, the code is sent, and the owner types it
      // on the next screen instead of auto-landing on the dashboard
      // unverified. `sent=1` tells that screen the code is already on its way.
      try { window.sessionStorage.removeItem(DRAFT_KEY); } catch { /* noop */ }
      navigate(`/verify-email?email=${encodeURIComponent(email.trim())}&sent=1&returnTo=${encodeURIComponent(setupDestination)}`);
    } catch (err) {
      setError(authErrorText(err, c("فشل التسجيل", "Registration failed"), locale));
      setCaptchaToken(null);
      setCaptchaReset((n) => n + 1);
    } finally {
      setLoading(false);
    }
  };

  return (
    <AuthLayout
      icon={UserPlus}
      title={tx(c("أنشئ حساب متجرك", "Create your store account"), locale)}
      subtitle={tx(c("سجّل بياناتك لتفعيل تطبيق قطاعك والبدء فوراً", "Register to activate your industry app"), locale)}
      footer={
        <>
          {tx(c("لديك حساب بالفعل؟ ", "Already have an account? "), locale)}
          <Link to={"/login" + (safeReturnTo() !== "/dashboard" ? "?returnTo=" + encodeURIComponent(safeReturnTo()) : "")} className="auth-link">{tx(c("تسجيل الدخول", "Log in"), locale)}</Link>
        </>
      }
    >
      {/* Progress: 4 steps, under 5 minutes. Step 5 (setup checklist) runs after login. */}
      {/* AuthLayout pins the document to LTR, so the indicator must state its
          own direction: Arabic reads step 1 from the right. */}
      <div className="mb-4 flex items-center gap-1.5" dir={locale === "ar" ? "rtl" : "ltr"} role="list" aria-label={tx(c(`الخطوة ${step} من 4`, `Step ${step} of 4`), locale)}>
        <span className="sr-only">{tx(c(`الخطوة ${step} من 4: ${tx(STEP_TITLES[step - 1], locale)}`, `Step ${step} of 4: ${tx(STEP_TITLES[step - 1], locale)}`), locale)}</span>
        {STEP_TITLES.map((title, i) => (
          <div key={i} className="flex-1" role="listitem" aria-current={i + 1 === step ? "step" : undefined}>
            <div className={`h-1.5 rounded-full ${i + 1 <= step ? "bg-primary" : "bg-border"}`} />
            <div className={`mt-1.5 text-[12.5px] leading-snug ${i + 1 === step ? "font-bold text-foreground" : "text-muted-foreground"}`} dir="auto">
              {tx(title, locale)}
            </div>
          </div>
        ))}
      </div>

      {error && (
        <div id="register-error" className="auth-error mb-4" dir="auto" role="alert" tabIndex={-1} ref={errorRef}>
          {error}
        </div>
      )}

      {step === 1 && (
        <>
        <GoogleButton
          label={tx(c("التسجيل بجوجل", "Sign up with Google"), locale)}
          onClick={() => { setError(""); setViaGoogle(true); setStep(2); }}
        />
        <p className="mt-1.5 text-[11px] text-center text-muted-foreground" dir="auto">
          {tx(c("هنسألك عن تطبيقك واسم محلك وباقتك، وبعدها تكمل بجوجل من غير كلمة مرور.", "We'll ask for your app, shop name and plan, then you finish with Google — no password."), locale)}
        </p>
        <div className="relative my-3">
          <div className="absolute inset-0 flex items-center"><span className="w-full border-t border-border" /></div>
          <div className="relative flex justify-center text-xs"><span className="rounded-2xl border border-border bg-card shadow-card px-2 text-muted-foreground">{tx(c("أو بالبريد الإلكتروني", "or with email"), locale)}</span></div>
        </div>
        <form noValidate onSubmit={(e) => { e.preventDefault(); nextFromIdentity(); }} className="space-y-3.5">
          <div className="space-y-1.5">
            <Label htmlFor="full-name" dir="auto" className="text-xs font-semibold">{tx(c("اسمك (اختياري)", "Your name (optional)"), locale)}</Label>
            <div className="relative">
              <User className="absolute left-3 top-1/2 -translate-y-1/2 w-4 h-4 text-muted-foreground" aria-hidden="true" />
              <Input id="full-name" type="text" autoComplete="name" autoFocus placeholder={tx(c("مثال: أحمد محمود", "e.g. Ahmed Mahmoud"), locale)} value={fullName} onChange={(e) => setFullName(e.target.value)} className="auth-input pl-9 text-xs sm:text-sm h-10" />
            </div>
          </div>
          <div className="space-y-1.5">
            <Label htmlFor="email" dir="auto" className="text-xs font-semibold after:ms-1 after:text-destructive after:content-['*']">{tx(c("البريد الإلكتروني", "Email"), locale)}</Label>
            <div className="relative">
              <Mail className="absolute left-3 top-1/2 -translate-y-1/2 w-4 h-4 text-muted-foreground" aria-hidden="true" />
              <Input id="email" type="email" autoComplete="email" placeholder="you@example.com" value={email} onChange={(e) => { setEmail(e.target.value); clearFieldError("email"); }} className="auth-input pl-9 text-xs sm:text-sm h-10" required aria-required="true" aria-invalid={Boolean(fieldErrors.email)} aria-describedby={fieldErrors.email ? "email-error" : undefined} />
            </div>
            <FieldError id="email-error" message={fieldErrors.email} />
          </div>
          {/* Stacked in reading order: side-by-side password/confirm read
              backwards in Arabic and squeezed both fields. */}
          <div className="space-y-1.5">
            <Label htmlFor="password" dir="auto" className="text-xs font-semibold after:ms-1 after:text-destructive after:content-['*']">{tx(c("كلمة المرور", "Password"), locale)}</Label>
            <div className="relative">
              <Lock className="absolute left-3 top-1/2 -translate-y-1/2 w-4 h-4 text-muted-foreground" aria-hidden="true" />
              <Input id="password" type={showPassword ? "text" : "password"} autoComplete="new-password" placeholder="••••••••" value={password} onChange={(e) => { setPassword(e.target.value); clearFieldError("password"); }} className="auth-input pl-9 pr-10 text-xs sm:text-sm h-10" required aria-required="true" aria-invalid={Boolean(fieldErrors.password)} aria-describedby={fieldErrors.password ? "password-error" : "password-hint"} />
              <button type="button" onClick={() => setShowPassword((v) => !v)} aria-label={tx(showPassword ? c("إخفاء كلمة المرور", "Hide password") : c("إظهار كلمة المرور", "Show password"), locale)} aria-pressed={showPassword} className="absolute right-2 top-1/2 -translate-y-1/2 grid h-8 w-8 place-items-center rounded-md text-muted-foreground hover:text-foreground">
                {showPassword ? <EyeOff className="w-4 h-4" aria-hidden="true" /> : <Eye className="w-4 h-4" aria-hidden="true" />}
              </button>
            </div>
            {fieldErrors.password ? (
              <FieldError id="password-error" message={fieldErrors.password} />
            ) : (
              <p id="password-hint" className="text-[11px] text-muted-foreground">{tx(c("12 حرفاً على الأقل", "At least 12 characters"), locale)}</p>
            )}
          </div>
          <div className="space-y-1.5">
            <Label htmlFor="confirm" dir="auto" className="text-xs font-semibold after:ms-1 after:text-destructive after:content-['*']">{tx(c("تأكيد كلمة المرور", "Confirm Password"), locale)}</Label>
            <div className="relative">
              <Lock className="absolute left-3 top-1/2 -translate-y-1/2 w-4 h-4 text-muted-foreground" aria-hidden="true" />
              <Input id="confirm" type={showConfirmPassword ? "text" : "password"} autoComplete="new-password" placeholder="••••••••" value={confirmPassword} onChange={(e) => { setConfirmPassword(e.target.value); clearFieldError("confirmPassword"); }} className="auth-input pl-9 pr-10 text-xs sm:text-sm h-10" required aria-required="true" aria-invalid={Boolean(fieldErrors.confirmPassword)} aria-describedby={fieldErrors.confirmPassword ? "confirm-error" : undefined} />
              <button type="button" onClick={() => setShowConfirmPassword((v) => !v)} aria-label={tx(showConfirmPassword ? c("إخفاء كلمة المرور", "Hide password") : c("إظهار كلمة المرور", "Show password"), locale)} aria-pressed={showConfirmPassword} className="absolute right-2 top-1/2 -translate-y-1/2 grid h-8 w-8 place-items-center rounded-md text-muted-foreground hover:text-foreground">
                {showConfirmPassword ? <EyeOff className="w-4 h-4" aria-hidden="true" /> : <Eye className="w-4 h-4" aria-hidden="true" />}
              </button>
            </div>
            <FieldError id="confirm-error" message={fieldErrors.confirmPassword} />
          </div>
          <Button type="submit" className="auth-btn-primary w-full h-11 text-sm font-bold mt-2">
            {tx(c("التالي", "Continue"), locale)}
          </Button>
        </form>
        </>
      )}

      {step === 2 && (
        <div className="space-y-3.5">
          <VerticalCardGrid verticals={verticals} selectedId={vertical} onSelect={setVertical} locale={locale} loading={verticalsStatus === "loading"} />
          {verticalsStatus === "fallback" && (
            <p className="rounded-xl border border-border bg-muted/50 p-3 text-[12.5px] leading-relaxed text-muted-foreground" role="status" dir="auto">
              {tx(c("تعذّر تحميل قائمة التطبيقات من الخادم — هذه هي الخيارات القياسية، وسنؤكد التوفر عند إنشاء الحساب.", "Couldn't load the app list from the server — these are the standard options, and availability is confirmed when the account is created."), locale)}{" "}
              <button type="button" className="auth-link font-semibold" onClick={() => setVerticalsRetry((n) => n + 1)}>
                {tx(c("حاول مرة أخرى", "Retry"), locale)}
              </button>
            </p>
          )}
          {/* §1 rule 1, before confirming: one vertical per app, forever.
              A second app is always possible — this one never changes. */}
          {selectedVertical && (
            <p className="rounded-xl border border-amber-500/25 bg-amber-500/10 p-3 text-[12.5px] leading-relaxed text-amber-700 dark:text-amber-300" role="note" dir="auto">
              {tx(
                c(`يمكنك إضافة تطبيق آخر لاحقًا، لكن هذا التطبيق سيبقى تطبيق ${selectedVertical.name_ar}.`, `You can add another app later, but this app will always stay a ${verticalName(selectedVertical, "en")} app.`),
                locale,
              )}
            </p>
          )}
          <div className="flex gap-2">
            <Button type="button" variant="outline" className="h-11" onClick={() => setStep(1)}>
              <ArrowLeft className="w-4 h-4 ml-1 rtl:rotate-180" aria-hidden="true" />
              {tx(c("رجوع", "Back"), locale)}
            </Button>
            <Button type="button" className="auth-btn-primary flex-1 h-11 text-sm font-bold" disabled={!vertical} onClick={() => setStep(3)}>
              {tx(c("التالي", "Continue"), locale)}
            </Button>
          </div>
        </div>
      )}

      {step === 3 && (
        <form noValidate onSubmit={(e) => { e.preventDefault(); nextFromShopData(); }} className="space-y-3.5">
          <ShopDataForm vertical={vertical} values={shopData} onChange={(next) => { setShopData(next); clearFieldError("shopName"); clearFieldError("phone"); }} locale={locale} errors={fieldErrors} />
          <div className="flex gap-2">
            <Button type="button" variant="outline" className="h-11" onClick={() => setStep(2)}>
              <ArrowLeft className="w-4 h-4 ml-1 rtl:rotate-180" aria-hidden="true" />
              {tx(c("رجوع", "Back"), locale)}
            </Button>
            <Button type="submit" className="auth-btn-primary flex-1 h-11 text-sm font-bold">
              {tx(c("التالي", "Continue"), locale)}
            </Button>
          </div>
        </form>
      )}

      {step === 4 && (
        <form onSubmit={handleSubmit} className="space-y-3.5">
          <PlanChoice
            plans={planCatalogue}
            status={planStatus === "idle" ? "loading" : planStatus}
            selected={plan}
            onSelect={setPlan}
            locale={locale}
            country={shopData.country}
            onRetry={() => setPlanRetry((n) => n + 1)}
          />
          {billingFromUrl === "year" && (
            <p className="text-xs text-muted-foreground" dir="auto">
              {tx(c("اخترت الدفع السنوي في صفحة الأسعار. التجربة المجانية تبدأ الآن، واختيار الدفع السنوي يتم عند أول دفعة بعد التجربة.", "You chose annual billing on the pricing page. Your free trial starts now; annual billing is selected at your first payment after the trial."), locale)}
            </p>
          )}

          <div className="flex items-start gap-2 text-xs pt-1">
            <input id="terms" type="checkbox" checked={terms} onChange={(e) => setTerms(e.target.checked)} className="mt-0.5 h-5 w-5 shrink-0" aria-describedby={error ? "register-error" : undefined} />
            <label htmlFor="terms" dir="auto">
              {tx(c("أوافق على ", "I agree to the "), locale)}
              <a href={legal.terms} target="_blank" rel="noopener noreferrer" className="auth-link font-semibold" onClick={(e) => e.stopPropagation()}>
                {tx(c("شروط الاستخدام", "terms of use"), locale)}
              </a>
              {tx(c(" و", " and "), locale)}
              <a href={legal.privacy} target="_blank" rel="noopener noreferrer" className="auth-link font-semibold" onClick={(e) => e.stopPropagation()}>
                {tx(c("سياسة الخصوصية", "privacy policy"), locale)}
              </a>
            </label>
          </div>

          <Turnstile onToken={setCaptchaToken} resetKey={captchaReset} action="register" />
          {turnstileEnabled() && !captchaToken && (
            <p className="text-[11.5px] text-muted-foreground" role="status" dir="auto">
              {tx(c("أكمل التحقق الأمني أعلاه ليعمل زر إنشاء الحساب. إن لم يظهر التحقق، فحدّث الصفحة.", "Complete the security check above to enable account creation. If it doesn't appear, refresh the page."), locale)}
            </p>
          )}

          <div className="flex gap-2">
            <Button type="button" variant="outline" className="h-11" onClick={() => setStep(3)}>
              <ArrowLeft className="w-4 h-4 ml-1 rtl:rotate-180" aria-hidden="true" />
              {tx(c("رجوع", "Back"), locale)}
            </Button>
            {!viaGoogle && (
            <Button type="submit" className="auth-btn-primary flex-1 h-11 text-sm font-bold" disabled={loading || (turnstileEnabled() && !captchaToken)}>
              {loading ? (
                <><Loader2 className="w-4 h-4 mr-2 animate-spin" />{tx(c("جارٍ إنشاء الحساب وتفعيل النظام...", "Creating account & activating app..."), locale)}</>
              ) : (
                <span className="flex items-center gap-2">
                  <CheckCircle2 className="w-4 h-4" />
                  <span>{tx(c("إنشاء الحساب وبدء التشغيل", "Create Account & Start"), locale)}</span>
                </span>
              )}
            </Button>
            )}
          </div>

          {!viaGoogle && (
          <div className="relative my-3">
            <div className="absolute inset-0 flex items-center"><span className="w-full border-t border-border" /></div>
            <div className="relative flex justify-center text-xs"><span className="rounded-2xl border border-border bg-card shadow-card px-2 text-muted-foreground">{tx(c("أو", "or"), locale)}</span></div>
          </div>
          )}

          <GoogleButton
            label={tx(c("التسجيل السريع بجوجل", "Sign up with Google"), locale)}
            onClick={handleGoogleSignup}
          />
          <p className="text-[11px] text-center text-muted-foreground" dir="auto">
            {tx(c("التسجيل بجوجل ينشئ حسابك بنفس التطبيق والباقة المختارين أعلاه.", "Signing up with Google creates your account with the app and plan chosen above."), locale)}
          </p>
        </form>
      )}
    </AuthLayout>
  );
}
