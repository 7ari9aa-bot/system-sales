import { useEffect, useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { Loader2, Store, Phone, Store as StoreIcon } from "lucide-react";

import AuthLayout from "@/components/AuthLayout";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { api } from "@/lib/api";
import { COUNTRIES } from "@/lib/registerPayload";

/**
 * The rest of a Google signup.
 *
 * Google proves the mailbox; it knows nothing about the shop. So pressing "continue with Google"
 * on an address we have never seen no longer opens a store nobody described: it comes here with a
 * short-lived ticket, and this screen asks the same questions the email form asks. The server
 * refuses the whole thing if the ticket expired or the address registered meanwhile, and says so
 * in words this screen can show.
 */

const copy = (ar, en, locale) => (locale === "en" ? en : ar);

export default function RegisterComplete() {
  const locale = (() => {
    try {
      return window.localStorage.getItem("fh_locale") === "en" ? "en" : "ar";
    } catch {
      return "ar";
    }
  })();
  const [params] = useSearchParams();
  const ticket = params.get("ticket") || "";

  const [fullName, setFullName] = useState("");
  const [phone, setPhone] = useState("");
  const [shopName, setShopName] = useState("");
  const [country, setCountry] = useState("EG");
  const [branchesCount, setBranchesCount] = useState(1);
  const [storeType, setStoreType] = useState("shop");
  const [productFocus, setProductFocus] = useState("mixed");
  const [terms, setTerms] = useState(false);
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(false);
  const [expired, setExpired] = useState(!ticket);

  useEffect(() => {
    if (!ticket) setExpired(true);
  }, [ticket]);

  const handleSubmit = async (e) => {
    e.preventDefault();
    setError("");
    if (!fullName.trim()) {
      setError(copy("اكتب اسمك", "Enter your name", locale));
      return;
    }
    if (!/^\+?[0-9\s\-()]{7,20}$/.test(phone.trim())) {
      setError(copy("اكتب رقم تليفون صحيح", "Enter a valid phone number", locale));
      return;
    }
    if (!terms) {
      setError(copy("لازم توافق على الشروط", "You need to accept the terms", locale));
      return;
    }
    setLoading(true);
    try {
      const data = await api("/auth/google/complete", {
        method: "POST",
        body: {
          ticket,
          full_name: fullName.trim(),
          phone: phone.replace(/[^0-9+]/g, ""),
          shop_name: shopName.trim(),
          country_code: country,
          terms_accepted: true,
          branches_count: Number.parseInt(branchesCount, 10) || 1,
          store_type: storeType,
          product_focus: productFocus,
        },
      });
      // The server set the session cookies on the way out, so the dashboard opens straight away.
      window.location.href = data?.return_to || "/dashboard";
    } catch (err) {
      if (err?.status === 409) {
        setError(copy("الإيميل ده عليه حساب بالفعل — ادخل بجوجل من صفحة الدخول", "That email already has an account — sign in with Google instead", locale));
      } else if (err?.status === 400) {
        setExpired(true);
      } else {
        setError(err?.message || copy("تعذّر إكمال التسجيل، جرّب تاني", "Could not finish the signup, please try again", locale));
      }
    } finally {
      setLoading(false);
    }
  };

  if (expired) {
    return (
      <AuthLayout
        icon={StoreIcon}
        title={copy("انتهت صلاحية المحاولة", "That attempt expired", locale)}
        subtitle={copy("المحاولة بتخلص بعد نص ساعة", "An attempt lasts 30 minutes", locale)}
        footer={<Link to="/register" className="auth-link">{copy("سجّل من جديد", "Start again", locale)}</Link>}
      >
        <div className="space-y-4 text-center">
          <p className="text-sm text-muted-foreground" dir="auto">
            {copy(
              "المحاولة بتخلص بعد نص ساعة. اضغط تسجيل من جديد وهترجع لنفس المكان.",
              "An attempt lasts 30 minutes. Start again and you will come back to the same place.",
              locale,
            )}
          </p>
        </div>
      </AuthLayout>
    );
  }

  return (
    <AuthLayout
      icon={StoreIcon}
      title={copy("فاضل بيانات المحل", "One step left: your shop", locale)}
      subtitle={copy(
        "جوجل أكّد إيميلك. الباقي بسيط: اسمك، ورقمك، والمحل نفسه.",
        "Google confirmed your email. What is left is simple: your name, your phone, and the shop.",
        locale,
      )}
    >
      <form onSubmit={handleSubmit} className="space-y-4">

        <div className="space-y-2">
          <Label htmlFor="full-name" dir="auto">{copy("اسمك", "Your name", locale)}</Label>
          <Input id="full-name" value={fullName} onChange={(e) => setFullName(e.target.value)} required />
        </div>

        <div className="space-y-2">
          <Label htmlFor="phone" dir="auto">{copy("رقم التليفون", "Phone number", locale)}</Label>
          <div className="relative">
            <Phone className="absolute left-3 top-1/2 -translate-y-1/2 w-4 h-4 text-muted-foreground" aria-hidden="true" />
            <Input id="phone" type="tel" inputMode="tel" placeholder="01xxxxxxxxx" value={phone} onChange={(e) => setPhone(e.target.value)} className="pl-10" dir="ltr" required />
          </div>
        </div>

        <div className="space-y-2">
          <Label htmlFor="shop-name" dir="auto">{copy("اسم المحل", "Shop name", locale)}</Label>
          <div className="relative">
            <Store className="absolute left-3 top-1/2 -translate-y-1/2 w-4 h-4 text-muted-foreground" aria-hidden="true" />
            <Input id="shop-name" value={shopName} onChange={(e) => setShopName(e.target.value)} className="pl-10" required />
          </div>
        </div>

        <div className="space-y-2">
          <Label htmlFor="country" dir="auto">{copy("السوق", "Market", locale)}</Label>
          <select id="country" value={country} onChange={(e) => setCountry(e.target.value)} className="flex h-10 w-full rounded-md border border-input bg-background px-3 py-2 text-sm">
            {COUNTRIES.map((k) => (
              <option key={k.code} value={k.code}>{locale === "en" ? k.en : k.ar}</option>
            ))}
          </select>
        </div>

        <div className="space-y-2">
          <Label htmlFor="store-type" dir="auto">{copy("نوع المحل", "Store type", locale)}</Label>
          <select id="store-type" value={storeType} onChange={(e) => setStoreType(e.target.value)} className="flex h-10 w-full rounded-md border border-input bg-background px-3 py-2 text-sm">
            <option value="shop">{copy("محل أرضي ببيع مباشر", "A shop on the street", locale)}</option>
            <option value="multi_branch">{copy("أكثر من فرع", "More than one branch", locale)}</option>
            <option value="online">{copy("متجر إلكتروني", "An online store", locale)}</option>
            <option value="showroom">{copy("معرض بمخزن مركزي", "A showroom with a central warehouse", locale)}</option>
          </select>
        </div>

        <div className="grid grid-cols-2 gap-4">
          <div className="space-y-2">
            <Label htmlFor="branches" dir="auto">{copy("عدد الفروع", "Branches", locale)}</Label>
            <Input id="branches" type="number" min={1} max={50} value={branchesCount} onChange={(e) => setBranchesCount(e.target.value)} required />
          </div>
          <div className="space-y-2">
            <Label htmlFor="product-focus" dir="auto">{copy("اللي بتبيعه", "What you sell", locale)}</Label>
            <select id="product-focus" value={productFocus} onChange={(e) => setProductFocus(e.target.value)} className="flex h-10 w-full rounded-md border border-input bg-background px-3 py-2 text-sm">
              <option value="men">{copy("رجالي", "Men", locale)}</option>
              <option value="women">{copy("حريمي", "Women", locale)}</option>
              <option value="kids">{copy("أطفال", "Kids", locale)}</option>
              <option value="mixed">{copy("مختلط", "Mixed", locale)}</option>
            </select>
          </div>
        </div>

        <label className="flex items-start gap-2 text-sm" htmlFor="terms">
          <input id="terms" type="checkbox" checked={terms} onChange={(e) => setTerms(e.target.checked)} className="mt-1" />
          <span dir="auto">{copy("أوافق على شروط الاستخدام وسياسة الخصوصية", "I agree to the terms of use and privacy policy", locale)}</span>
        </label>

        {error && <p className="text-sm text-destructive" role="alert" dir="auto">{error}</p>}

        <Button type="submit" className="auth-btn-primary w-full" disabled={loading}>
          {loading ? (
            <>
              <Loader2 className="w-4 h-4 mr-2 animate-spin" />
              {copy("بنفتح متجرك...", "Opening your store...", locale)}
            </>
          ) : (
            copy("افتح متجري", "Open my store", locale)
          )}
        </Button>
      </form>
    </AuthLayout>
  );
}
