import React, { useState } from "react";
import { Link } from "react-router-dom";
import { useAuth } from "@/lib/AuthContext";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { UserPlus, Mail, Lock, Loader2, Store, User, Phone, Boxes } from "lucide-react";
import AuthLayout from "@/components/AuthLayout";
import Turnstile, { turnstileEnabled } from "@/components/Turnstile";
import { safeReturnTo } from "@/lib/authReturnTo";
import { googleAuthorizeUrl } from "@/lib/googleAuth";
import { COUNTRIES, registerPayload } from "@/lib/registerPayload";
import { SECTOR_APPS, SECTOR_ORDER } from "@/lib/sector-apps";

const c = (ar, en) => ({ ar, en });
const tx = (copy, locale) => copy[locale];

export default function Register() {
  const locale = (() => { try { return window.localStorage.getItem("fh_locale") === "en" ? "en" : "ar" } catch { return "ar" } })();
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [confirmPassword, setConfirmPassword] = useState("");
  // Who the account belongs to: a name and a phone, because that is who support calls.
  const [fullName, setFullName] = useState("");
  const [phone, setPhone] = useState("");
  // Which application the account opens on. Coming from /apps/<sector> it is already decided;
  // chosen here it decides the dashboard, the settings and the features the account gets.
  const [applicationKey, setApplicationKey] = useState(() => {
    try {
      const asked = new URLSearchParams(window.location.search).get("app");
      return SECTOR_APPS[asked]?.status === "live" ? asked : "apparel";
    } catch { return "apparel"; }
  });
  const [shopName, setShopName] = useState("");
  const [country, setCountry] = useState("EG");
  // Three answers the store is built from: how many branches, what kind of shop, and who it
  // dresses. Asked here once, then editable from the business profile.
  const [branchesCount, setBranchesCount] = useState(1);
  const [storeType, setStoreType] = useState("shop");
  const [productFocus, setProductFocus] = useState("mixed");
  const [terms, setTerms] = useState(false);
  const [error, setError] = useState("");
  const { register, login } = useAuth();
  const [loading, setLoading] = useState(false);
  const [captchaToken, setCaptchaToken] = useState(null);
  const [captchaReset, setCaptchaReset] = useState(0);

  const handleSubmit = async (e) => {
    e.preventDefault();
    setError("");
    if (!fullName.trim()) {
      setError(tx(c("اكتب اسمك", "Enter your name"), locale));
      return;
    }
    if (!/^\+?[0-9\s\-()]{7,20}$/.test(phone.trim())) {
      setError(tx(c("اكتب رقم تليفون صحيح", "Enter a valid phone number"), locale));
      return;
    }
    if (!SECTOR_APPS[applicationKey] || SECTOR_APPS[applicationKey].status !== "live") {
      setError(tx(c("التطبيق ده لسه قريباً، اختار تطبيق متاح", "That application is coming soon. Pick one that is available"), locale));
      return;
    }
    if (password !== confirmPassword) {
      setError(tx(c("كلمتا المرور غير متطابقتين", "Passwords do not match"), locale));
      return;
    }
    setLoading(true);
    try {
      await register(registerPayload({
        email, password, captchaToken, shopName, country, terms, fullName, phone, applicationKey,
        branchesCount, storeType, productFocus,
      }));
      await login(email, password);
      window.location.href = safeReturnTo();
    } catch (err) {
      setError(err.message || tx(c("فشل التسجيل", "Registration failed"), locale));
      setCaptchaToken(null); // a token is spent by the attempt that used it
      setCaptchaReset((n) => n + 1);
    } finally {
      setLoading(false);
    }
  };




  return (
    <AuthLayout
      icon={UserPlus}
      title={tx(c("أنشئ حسابك", "Create your account"), locale)}
      subtitle={tx(c("سجّل للبدء مع FIHRIST", "Sign up to get started"), locale)}
      footer={
        <>
          {tx(c("لديك حساب بالفعل؟ ", "Already have an account? "), locale)}
          <Link to={"/login" + (safeReturnTo() !== "/" ? "?returnTo=" + encodeURIComponent(safeReturnTo()) : "")} className="auth-link">{tx(c("تسجيل الدخول", "Log in"), locale)}</Link>
        </>
      }
    >
            <div className="auth-divider"><span>{tx(c("أو", "or"), locale)}</span></div>
      {error && <div className="auth-error" dir="auto">{error}</div>}
      <form onSubmit={handleSubmit} className="space-y-4">
        <div className="space-y-2">
          <Label htmlFor="full-name" dir="auto">{tx(c("الاسم", "Your name"), locale)}</Label>
          <div className="relative">
            <User className="absolute left-3 top-1/2 -translate-y-1/2 w-4 h-4 text-muted-foreground" aria-hidden="true" />
            <Input id="full-name" type="text" autoComplete="name" autoFocus maxLength={255} placeholder={tx(c("اسمك الكامل", "Your full name"), locale)} value={fullName} onChange={(e) => setFullName(e.target.value)} className="pl-10" required />
          </div>
        </div>
        <div className="space-y-2">
          <Label htmlFor="phone" dir="auto">{tx(c("رقم التليفون", "Phone number"), locale)}</Label>
          <div className="relative">
            <Phone className="absolute left-3 top-1/2 -translate-y-1/2 w-4 h-4 text-muted-foreground" aria-hidden="true" />
            <Input id="phone" type="tel" autoComplete="tel" inputMode="tel" maxLength={20} placeholder="01xxxxxxxxx" value={phone} onChange={(e) => setPhone(e.target.value)} className="pl-10" dir="ltr" required />
          </div>
        </div>
        <div className="space-y-2">
          <Label htmlFor="application" dir="auto">{tx(c("نوع النشاط والتطبيق", "Your business and application"), locale)}</Label>
          <div className="relative">
            <Boxes className="absolute left-3 top-1/2 -translate-y-1/2 w-4 h-4 text-muted-foreground" aria-hidden="true" />
            <select id="application" value={applicationKey} onChange={(e) => setApplicationKey(e.target.value)} className="flex h-10 w-full rounded-md border border-input bg-background pl-10 pr-3 py-2 text-sm" required>
              {SECTOR_ORDER.map((key) => {
                const app = SECTOR_APPS[key];
                const label = locale === "en" ? app.name.en : app.name.ar;
                const soon = app.status !== "live";
                return <option key={key} value={key} disabled={soon}>{soon ? `${label} — ${tx(c("قريباً", "coming soon"), locale)}` : label}</option>;
              })}
            </select>
          </div>
          <p className="text-xs text-muted-foreground" dir="auto">
            {tx(c("الحساب بيفتح على التطبيق اللي بتختاره: الداشبورد والإعدادات والمزايا بتاعته.", "The account opens on the application you choose: its dashboard, settings and features."), locale)}
          </p>
        </div>
        <div className="space-y-2">
          <Label htmlFor="email" dir="auto">{tx(c("البريد الإلكتروني", "Email"), locale)}</Label>
          <div className="relative">
            <Mail className="absolute left-3 top-1/2 -translate-y-1/2 w-4 h-4 text-muted-foreground" aria-hidden="true" />
            <Input id="email" type="email" autoComplete="email" autoFocus placeholder="you@example.com" value={email} onChange={(e) => setEmail(e.target.value)} className="auth-input" required />
          </div>
        </div>
        <div className="space-y-2">
          <Label htmlFor="password" dir="auto">{tx(c("كلمة المرور", "Password"), locale)}</Label>
          <div className="relative">
            <Lock className="absolute left-3 top-1/2 -translate-y-1/2 w-4 h-4 text-muted-foreground" aria-hidden="true" />
            <Input id="password" type="password" autoComplete="new-password" placeholder="••••••••" value={password} onChange={(e) => setPassword(e.target.value)} className="auth-input" required />
          </div>
        </div>
        <div className="space-y-2">
          <Label htmlFor="confirm" dir="auto">{tx(c("تأكيد كلمة المرور", "Confirm Password"), locale)}</Label>
          <div className="relative">
            <Lock className="absolute left-3 top-1/2 -translate-y-1/2 w-4 h-4 text-muted-foreground" aria-hidden="true" />
            <Input id="confirm" type="password" autoComplete="new-password" placeholder="••••••••" value={confirmPassword} onChange={(e) => setConfirmPassword(e.target.value)} className="auth-input" required />
          </div>
        </div>
        <div className="space-y-2">
          <Label htmlFor="shop-name" dir="auto">{tx(c("اسم المحل", "Shop name"), locale)}</Label>
          <div className="relative">
            <Store className="absolute left-3 top-1/2 -translate-y-1/2 w-4 h-4 text-muted-foreground" aria-hidden="true" />
            <Input id="shop-name" type="text" autoComplete="organization" maxLength={255} value={shopName} onChange={(e) => setShopName(e.target.value)} className="pl-10" required />
          </div>
        </div>
        <div className="space-y-2">
          <Label htmlFor="country" dir="auto">{tx(c("الدولة", "Country"), locale)}</Label>
          <select id="country" value={country} onChange={(e) => setCountry(e.target.value)} className="flex h-10 w-full rounded-md border border-input bg-background px-3 py-2 text-sm">
            {COUNTRIES.map((k) => (<option key={k.code} value={k.code}>{locale === "en" ? k.en : k.ar}</option>))}
          </select>
        </div>
        <div className="space-y-2">
          <Label htmlFor="store-type" dir="auto">{tx(c("نوع المحل", "Store type"), locale)}</Label>
          <select id="store-type" value={storeType} onChange={(e) => setStoreType(e.target.value)} className="flex h-10 w-full rounded-md border border-input bg-background px-3 py-2 text-sm" required>
            <option value="shop">{tx(c("محل أرضي ببيع مباشر", "A shop on the street"), locale)}</option>
            <option value="multi_branch">{tx(c("أكثر من فرع", "More than one branch"), locale)}</option>
            <option value="online">{tx(c("متجر إلكتروني", "An online store"), locale)}</option>
            <option value="showroom">{tx(c("معرض بمخزن مركزي", "A showroom with a central warehouse"), locale)}</option>
          </select>
        </div>
        <div className="grid grid-cols-2 gap-4">
          <div className="space-y-2">
            <Label htmlFor="branches" dir="auto">{tx(c("عدد الفروع", "Branches"), locale)}</Label>
            <Input id="branches" type="number" inputMode="numeric" min={1} max={50} value={branchesCount} onChange={(e) => setBranchesCount(e.target.value)} required />
          </div>
          <div className="space-y-2">
            <Label htmlFor="product-focus" dir="auto">{tx(c("اللي بتبيعه", "What you sell"), locale)}</Label>
            <select id="product-focus" value={productFocus} onChange={(e) => setProductFocus(e.target.value)} className="flex h-10 w-full rounded-md border border-input bg-background px-3 py-2 text-sm" required>
              <option value="men">{tx(c("رجالي", "Men"), locale)}</option>
              <option value="women">{tx(c("حريمي", "Women"), locale)}</option>
              <option value="kids">{tx(c("أطفال", "Kids"), locale)}</option>
              <option value="mixed">{tx(c("مختلط", "Mixed"), locale)}</option>
            </select>
          </div>
        </div>
        <label className="flex items-start gap-2 text-sm" htmlFor="terms">
          <input id="terms" type="checkbox" checked={terms} onChange={(e) => setTerms(e.target.checked)} className="mt-1" />
          <span dir="auto">{tx(c("أوافق على شروط الاستخدام وسياسة الخصوصية", "I agree to the terms of use and privacy policy"), locale)}</span>
        </label>
        <Turnstile onToken={setCaptchaToken} resetKey={captchaReset} action="register" />
        <Button type="submit" className="auth-btn-primary" disabled={loading || (turnstileEnabled() && !captchaToken)}>
          {loading ? (<><Loader2 className="w-4 h-4 mr-2 animate-spin" />{tx(c("جارٍ الإنشاء...", "Creating account..."), locale)}</>) : tx(c("إنشاء الحساب", "Create account"), locale)}
        </Button>
        <div className="relative my-4">
          <div className="absolute inset-0 flex items-center"><span className="w-full border-t border-border" /></div>
          <div className="relative flex justify-center text-xs"><span className="bg-card px-2 text-muted-foreground">{tx(c("أو", "or"), locale)}</span></div>
        </div>
        <a
          href={googleAuthorizeUrl(safeReturnTo(), undefined, { app: applicationKey, intent: "signup" })}
          className="flex items-center justify-center gap-2 w-full rounded-md border border-border bg-background px-4 py-2 text-sm font-medium transition-colors hover:bg-accent"
        >
          <svg xmlns="http://www.w3.org/2000/svg" width="18" height="18" viewBox="0 0 24 24" className="shrink-0">
            <path fill="#4285F4" d="M22.56 12.25c0-.78-.07-1.53-.2-2.25H12v4.26h5.92c-.26 1.37-1.04 2.53-2.21 3.31v2.77h3.57c2.08-1.92 3.28-4.74 3.28-8.09z"/>
            <path fill="#34A853" d="M12 23c2.97 0 5.46-.98 7.28-2.66l-3.57-2.77c-.98.66-2.23 1.06-3.71 1.06-2.86 0-5.29-1.93-6.16-4.53H2.18v2.84C3.99 20.53 7.7 23 12 23z"/>
            <path fill="#FBBC05" d="M5.84 14.09c-.22-.66-.35-1.36-.35-2.09s.13-1.43.35-2.09V7.07H2.18C1.43 8.55 1 10.22 1 12s.43 3.45 1.18 4.93l2.85-2.22.81-.62z"/>
            <path fill="#EA4335" d="M12 5.38c1.62 0 3.06.56 4.21 1.64l3.15-3.15C17.45 2.09 14.97 1 12 1 7.7 1 3.99 3.47 2.18 7.07l3.66 2.84c.87-2.6 3.3-4.53 6.16-4.53z"/>
          </svg>
          {tx(c("التسجيل بجوجل", "Sign up with Google"), locale)}
        </a>
      </form>
    </AuthLayout>
  );
}