import React, { useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { useAuth } from "@/lib/AuthContext";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { UserPlus, Mail, Lock, Loader2, Store, User, Phone, Shirt, CheckCircle2, Building2 } from "lucide-react";
import AuthLayout from "@/components/AuthLayout";
import Turnstile, { turnstileEnabled } from "@/components/Turnstile";
import { safeReturnTo } from "@/lib/authReturnTo";
import { googleAuthorizeUrl, googleErrorMessage } from "@/lib/googleAuth";
import { COUNTRIES, registerPayload } from "@/lib/registerPayload";
import { authErrorText } from "@/lib/errorMessages";

const c = (ar, en) => ({ ar, en });
const tx = (copy, locale) => copy[locale];

const SECTORS = [
  { id: "apparel", labelAr: "قطاع الملابس والأزياء والأحذية", labelEn: "Apparel, Fashion & Footwear", live: true },
  { id: "retail", labelAr: "تجارة وتجزئة عامة", labelEn: "General Retail", live: true },
  { id: "restaurants", labelAr: "مطاعم وكافيهات (قريباً)", labelEn: "Restaurants & Cafes (Soon)", live: false },
  { id: "pharmacies", labelAr: "صيدليات ومستلزمات طبية (قريباً)", labelEn: "Pharmacies & Healthcare (Soon)", live: false },
];

const BRANCH_OPTIONS = [
  { id: "1", labelAr: "فرع واحد فقط", labelEn: "1 Single Branch" },
  { id: "2-3", labelAr: "2 إلى 3 فروع", labelEn: "2 - 3 Branches" },
  { id: "4-10", labelAr: "4 إلى 10 فروع", labelEn: "4 - 10 Branches" },
  { id: "10+", labelAr: "سلسلة محلات (أكثر من 10 فروع)", labelEn: "Chain (10+ Branches)" },
  { id: "online", labelAr: "متجر أونلاين فقط بدون محل", labelEn: "Online store only" },
];

// The plan names the pricing page links with (/register?plan=<code>) — the
// same catalogue the seed carries (provision.py PLANS) and the pricing page
// falls back to. Unknown codes show no banner: a stale link registers on
// starter exactly as before.
const PLAN_NAMES = {
  starter: "Starter",
  basic: "Basic",
  pro: "Pro",
  business: "Business",
  enterprise: "Enterprise",
};

export default function Register() {
  const [searchParams] = useSearchParams();
  const sectorFromUrl = searchParams.get("sector") || searchParams.get("app") || "apparel";
  // F16: the pricing plan the visitor picked (?plan=<code>). Carried through
  // registerPayload to the tenant's trial; the server resolves it.
  const planFromUrl = searchParams.get("plan") || "";

  const locale = (() => { try { return window.localStorage.getItem("fh_locale") === "en" ? "en" : "ar" } catch { return "ar" } })();
  const [fullName, setFullName] = useState("");
  const [phone, setPhone] = useState("");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [confirmPassword, setConfirmPassword] = useState("");
  const [shopName, setShopName] = useState("");
  const [sector, setSector] = useState(sectorFromUrl);
  const [branches, setBranches] = useState("1");
  const [country, setCountry] = useState("EG");
  const [terms, setTerms] = useState(false);
  const { register, login } = useAuth();
  const [loading, setLoading] = useState(false);
  // Round 5, UX-M3: a Google sign-up refused for want of a store name
  // lands back HERE (?error=google_store_name_required) with the
  // readable message, instead of on /login where the name cannot be
  // supplied at all.
  const [error, setError] = useState(() => googleErrorMessage(window.location.search, locale));
  const [captchaToken, setCaptchaToken] = useState(null);
  const [captchaReset, setCaptchaReset] = useState(0);

  const handleGoogleSignup = (e) => {
    e.preventDefault();
    // The store name travels with the Google round trip (signed OAuth state)
    // so the new account's store is named after it. A Google sign-up with no
    // store name is refused server-side rather than named after the email,
    // so the name is asked for here, on this page, before leaving for Google.
    if (!shopName.trim()) {
      setError(tx(c("أدخل اسم المحل / البراند التجاري أولاً قبل التسجيل بجوجل", "Enter your shop / brand name first to sign up with Google"), locale));
      document.getElementById("shop-name")?.focus();
      return;
    }
    // No scope clearing here: the click proves nothing — the sign-in may
    // still fail at Google, and clearing now would wipe a legitimate
    // remembered workspace on a mere cancelled attempt. The backend's
    // callback redirect carries google_signed_in=1 on success, and
    // AuthContext clears the scope once, after that session is confirmed.
    window.location.href = googleAuthorizeUrl(safeReturnTo(), undefined, shopName);
  };

  const handleSubmit = async (e) => {
    e.preventDefault();
    setError("");
    // Round 5, UX-L3: check the shop name here, with the specific
    // message, instead of relying on the HTML `required` bubble (which
    // says nothing useful) or the server's generic 422 wording.
    if (!shopName.trim()) {
      setError(tx(c("أدخل اسم المحل / البراند التجاري", "Enter your shop / brand name"), locale));
      document.getElementById("shop-name")?.focus();
      return;
    }
    if (password !== confirmPassword) {
      setError(tx(c("كلمتا المرور غير متطابقتين", "Passwords do not match"), locale));
      return;
    }
    if (!phone.trim()) {
      setError(tx(c("يرجى إدخال رقم الهاتف / الواتساب للتواصل وتفعيل الحساب", "Please enter your phone/WhatsApp number"), locale));
      return;
    }
    // F18: a not-yet-live sector cannot be picked in the list, but the URL
    // can still carry one (?sector=restaurants) — refuse it here with the
    // waitlist pointer instead of registering into an apparel-only dashboard.
    if (!SECTORS.some((s) => s.id === sector && s.live)) {
      setError(tx(c("هذا القطاع قريباً — سجّل بريدك في قائمة الانتظار من صفحة تواصل مع المبيعات.", "This sector is coming soon — leave your email on the waitlist from the contact sales page."), locale));
      return;
    }
    setLoading(true);
    try {
      localStorage.setItem("fihrist_active_sector", sector);
      await register(registerPayload({ email, password, captchaToken, shopName, country, terms, fullName, phone, sector, branches, plan: planFromUrl }));
      await login(email, password);
      window.location.href = safeReturnTo();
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
          <Link to={"/login" + (safeReturnTo() !== "/" ? "?returnTo=" + encodeURIComponent(safeReturnTo()) : "")} className="auth-link">{tx(c("تسجيل الدخول", "Log in"), locale)}</Link>
        </>
      }
    >
      {/* Selected Application Banner */}
      {sector === "apparel" && (
        <div className="mb-4 p-3.5 rounded-xl border border-blue-500/20 bg-blue-500/10 flex items-center justify-between text-xs">
          <div className="flex items-center gap-2 font-semibold text-blue-600 dark:text-blue-400">
            <Shirt className="w-4 h-4 shrink-0" />
            <span>{tx(c("التطبيق المحدد: قطاع الملابس والأزياء 👔", "Selected App: Apparel & Fashion 👔"), locale)}</span>
          </div>
          <span className="text-[11px] text-blue-600/80 bg-blue-500/15 px-2 py-0.5 rounded-full font-medium">
            {tx(c("جاهز للتشغيل", "Ready to Run"), locale)}
          </span>
        </div>
      )}

      {error && <div className="auth-error mb-4" dir="auto">{error}</div>}

      {/* MEDIUM-2: the plan the pricing page sent (?plan=<code>), named so the
          visitor knows what the free trial will be on. Enterprise is
          contact-sales, so it says so and names the starter it starts on. */}
      {PLAN_NAMES[planFromUrl] && (
        <div className="mb-4 p-3.5 rounded-xl border border-emerald-500/20 bg-emerald-500/10 flex items-center justify-between gap-2 text-xs">
          <span className="font-semibold text-emerald-600 dark:text-emerald-400">
            {planFromUrl === "enterprise"
              ? tx(c("باقة Enterprise تتم عبر المبيعات — ستبدأ على Starter", "The Enterprise plan goes through Sales — you'll start on Starter"), locale)
              : tx(c(`ستبدأ بالباقة ${PLAN_NAMES[planFromUrl]} — تجربة مجانية`, `You'll start on the ${PLAN_NAMES[planFromUrl]} plan — free trial`), locale)}
          </span>
          <Link to="/pricing" className="shrink-0 text-[11px] text-emerald-600/80 bg-emerald-500/15 px-2 py-0.5 rounded-full font-medium">
            {tx(c("تغيير الباقة", "Change plan"), locale)}
          </Link>
        </div>
      )}

      <form onSubmit={handleSubmit} className="space-y-3.5">
        {/* Full Name */}
        <div className="space-y-1.5">
          <Label htmlFor="full-name" dir="auto" className="text-xs font-semibold">{tx(c("اسم العميل / صاحب النشاط", "Full Name"), locale)}</Label>
          <div className="relative">
            <User className="absolute left-3 top-1/2 -translate-y-1/2 w-4 h-4 text-muted-foreground" aria-hidden="true" />
            <Input id="full-name" type="text" autoComplete="name" autoFocus placeholder={tx(c("مثال: أحمد محمود", "e.g. Ahmed Mahmoud"), locale)} value={fullName} onChange={(e) => setFullName(e.target.value)} className="auth-input pl-9 text-xs sm:text-sm h-10" required />
          </div>
        </div>

        {/* Phone / WhatsApp */}
        <div className="space-y-1.5">
          <Label htmlFor="phone" dir="auto" className="text-xs font-semibold">{tx(c("رقم الهاتف / الواتساب", "Phone / WhatsApp"), locale)}</Label>
          <div className="relative">
            <Phone className="absolute left-3 top-1/2 -translate-y-1/2 w-4 h-4 text-muted-foreground" aria-hidden="true" />
            <Input id="phone" type="tel" autoComplete="tel" placeholder={tx(c("مثال: 01012345678", "e.g. +20 1012345678"), locale)} value={phone} onChange={(e) => setPhone(e.target.value)} className="auth-input pl-9 text-xs sm:text-sm h-10" required />
          </div>
        </div>

        {/* Email */}
        <div className="space-y-1.5">
          <Label htmlFor="email" dir="auto" className="text-xs font-semibold">{tx(c("البريد الإلكتروني", "Email"), locale)}</Label>
          <div className="relative">
            <Mail className="absolute left-3 top-1/2 -translate-y-1/2 w-4 h-4 text-muted-foreground" aria-hidden="true" />
            <Input id="email" type="email" autoComplete="email" placeholder="you@example.com" value={email} onChange={(e) => setEmail(e.target.value)} className="auth-input pl-9 text-xs sm:text-sm h-10" required />
          </div>
        </div>

        {/* Shop Name */}
        <div className="space-y-1.5">
          <Label htmlFor="shop-name" dir="auto" className="text-xs font-semibold">{tx(c("اسم المحل / البراند التجاري", "Shop / Brand Name"), locale)}</Label>
          <div className="relative">
            <Store className="absolute left-3 top-1/2 -translate-y-1/2 w-4 h-4 text-muted-foreground" aria-hidden="true" />
            <Input id="shop-name" type="text" autoComplete="organization" maxLength={255} placeholder={tx(c("مثال: براند كوتون أو محل الأناقة", "e.g. Cotton Brand"), locale)} value={shopName} onChange={(e) => setShopName(e.target.value)} className="auth-input pl-9 text-xs sm:text-sm h-10" required />
          </div>
        </div>

        {/* Sector / Application Selector */}
        <div className="space-y-1.5">
          <Label htmlFor="sector" dir="auto" className="text-xs font-semibold">{tx(c("القطاع / التطبيق المختار", "Business Sector / App"), locale)}</Label>
          <select id="sector" value={sector} onChange={(e) => setSector(e.target.value)} className="flex h-10 w-full rounded-md border border-input bg-background px-3 py-2 text-xs sm:text-sm">
            {SECTORS.map((s) => (
              <option key={s.id} value={s.id} disabled={!s.live}>
                {locale === "en" ? s.labelEn : s.labelAr}
              </option>
            ))}
          </select>
          <p className="text-[11px] text-muted-foreground">
            {tx(c("قطاعك غير متاح بعد؟ تواصل معنا من صفحة المبيعات وسنخبرك عند الإطلاق.", "Your sector isn't live yet? Reach us from the sales page and we'll tell you at launch."), locale)}{" "}
            <Link to="/contact-sales?topic=waitlist" className="auth-link">{tx(c("تواصل مع المبيعات", "Contact sales"), locale)}</Link>
          </p>
        </div>

        {/* Number of branches */}
        <div className="space-y-1.5">
          <Label htmlFor="branches" dir="auto" className="text-xs font-semibold flex items-center gap-1.5">
            <Building2 className="w-3.5 h-3.5" />
            <span>{tx(c("عدد الفروع / نقاط البيع", "Number of Branches"), locale)}</span>
          </Label>
          <select id="branches" value={branches} onChange={(e) => setBranches(e.target.value)} className="flex h-10 w-full rounded-md border border-input bg-background px-3 py-2 text-xs sm:text-sm">
            {BRANCH_OPTIONS.map((b) => (
              <option key={b.id} value={b.id}>
                {locale === "en" ? b.labelEn : b.labelAr}
              </option>
            ))}
          </select>
        </div>

        {/* Country */}
        <div className="space-y-1.5">
          <Label htmlFor="country" dir="auto" className="text-xs font-semibold">{tx(c("الدولة والعملة", "Country & Currency"), locale)}</Label>
          <select id="country" value={country} onChange={(e) => setCountry(e.target.value)} className="flex h-10 w-full rounded-md border border-input bg-background px-3 py-2 text-xs sm:text-sm">
            {COUNTRIES.map((k) => (<option key={k.code} value={k.code}>{locale === "en" ? k.en : k.ar}</option>))}
          </select>
        </div>

        {/* Password */}
        <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
          <div className="space-y-1.5">
            <Label htmlFor="password" dir="auto" className="text-xs font-semibold">{tx(c("كلمة المرور", "Password"), locale)}</Label>
            <div className="relative">
              <Lock className="absolute left-3 top-1/2 -translate-y-1/2 w-4 h-4 text-muted-foreground" aria-hidden="true" />
              <Input id="password" type="password" autoComplete="new-password" placeholder="••••••••" value={password} onChange={(e) => setPassword(e.target.value)} className="auth-input pl-9 text-xs sm:text-sm h-10" required />
            </div>
          </div>
          <div className="space-y-1.5">
            <Label htmlFor="confirm" dir="auto" className="text-xs font-semibold">{tx(c("تأكيد كلمة المرور", "Confirm Password"), locale)}</Label>
            <div className="relative">
              <Lock className="absolute left-3 top-1/2 -translate-y-1/2 w-4 h-4 text-muted-foreground" aria-hidden="true" />
              <Input id="confirm" type="password" autoComplete="new-password" placeholder="••••••••" value={confirmPassword} onChange={(e) => setConfirmPassword(e.target.value)} className="auth-input pl-9 text-xs sm:text-sm h-10" required />
            </div>
          </div>
        </div>

        <label className="flex items-start gap-2 text-xs pt-1" htmlFor="terms">
          <input id="terms" type="checkbox" checked={terms} onChange={(e) => setTerms(e.target.checked)} className="mt-0.5" />
          <span dir="auto">{tx(c("أوافق على شروط الاستخدام وسياسة الخصوصية", "I agree to the terms of use and privacy policy"), locale)}</span>
        </label>

        <Turnstile onToken={setCaptchaToken} resetKey={captchaReset} action="register" />

        <Button type="submit" className="auth-btn-primary w-full h-11 text-sm font-bold mt-2" disabled={loading || (turnstileEnabled() && !captchaToken)}>
          {loading ? (
            <><Loader2 className="w-4 h-4 mr-2 animate-spin" />{tx(c("جارٍ إنشاء الحساب وتفعيل النظام...", "Creating account & activating app..."), locale)}</>
          ) : (
            <span className="flex items-center gap-2">
              <CheckCircle2 className="w-4 h-4" />
              <span>{tx(c("إنشاء الحساب وبدء التشغيل", "Create Account & Start"), locale)}</span>
            </span>
          )}
        </Button>

        <div className="relative my-3">
          <div className="absolute inset-0 flex items-center"><span className="w-full border-t border-border" /></div>
          <div className="relative flex justify-center text-xs"><span className="bg-card px-2 text-muted-foreground">{tx(c("أو", "or"), locale)}</span></div>
        </div>

        <a
          href={googleAuthorizeUrl(safeReturnTo(), undefined, shopName)}
          onClick={handleGoogleSignup}
          className="flex items-center justify-center gap-2 w-full rounded-md border border-border bg-background px-4 py-2.5 text-xs sm:text-sm font-medium transition-colors hover:bg-accent"
        >
          <svg xmlns="http://www.w3.org/2000/svg" width="18" height="18" viewBox="0 0 24 24" className="shrink-0">
            <path fill="#4285F4" d="M22.56 12.25c0-.78-.07-1.53-.2-2.25H12v4.26h5.92c-.26 1.37-1.04 2.53-2.21 3.31v2.77h3.57c2.08-1.92 3.28-4.74 3.28-8.09z"/>
            <path fill="#34A853" d="M12 23c2.97 0 5.46-.98 7.28-2.66l-3.57-2.77c-.98.66-2.23 1.06-3.71 1.06-2.86 0-5.29-1.93-6.16-4.53H2.18v2.84C3.99 20.53 7.7 23 12 23z"/>
            <path fill="#FBBC05" d="M5.84 14.09c-.22-.66-.35-1.36-.35-2.09s.13-1.43.35-2.09V7.07H2.18C1.43 8.55 1 10.22 1 12s.43 3.45 1.18 4.93l2.85-2.22.81-.62z"/>
            <path fill="#EA4335" d="M12 5.38c1.62 0 3.06.56 4.21 1.64l3.15-3.15C17.45 2.09 14.97 1 12 1 7.7 1 3.99 3.47 2.18 7.07l3.66 2.84c.87-2.6 3.3-4.53 6.16-4.53z"/>
          </svg>
          {tx(c("التسجيل السريع بجوجل", "Sign up with Google"), locale)}
        </a>
      </form>
    </AuthLayout>
  );
}