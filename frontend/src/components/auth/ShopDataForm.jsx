import React from "react";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Store, Building2, Phone, MapPin } from "lucide-react";
import { COUNTRIES } from "@/lib/registerPayload";

const c = (ar, en) => ({ ar, en });
const tx = (copy, locale) => copy[locale];

const BRANCH_OPTIONS = [
  { id: "1", labelAr: "فرع واحد فقط", labelEn: "1 Single Branch" },
  { id: "2-3", labelAr: "2 إلى 3 فروع", labelEn: "2 - 3 Branches" },
  { id: "4-10", labelAr: "4 إلى 10 فروع", labelEn: "4 - 10 Branches" },
  { id: "10+", labelAr: "سلسلة محلات (أكثر من 10 فروع)", labelEn: "Chain (10+ Branches)" },
  { id: "online", labelAr: "متجر أونلاين فقط بدون محل", labelEn: "Online store only" },
];

const SERVICE_MODELS = [
  { id: "dine-in", labelAr: "صالة (أكل داخل المطعم)", labelEn: "Dine-in" },
  { id: "takeaway", labelAr: "تيك أواي", labelEn: "Takeaway" },
  { id: "delivery", labelAr: "توصيل", labelEn: "Delivery" },
  { id: "all", labelAr: "صالة وتيك أواي وتوصيل", labelEn: "Dine-in, takeaway and delivery" },
];

/** One inline Arabic sentence under its field (never a browser bubble). */
function FieldError({ id, message }) {
  if (!message) return null;
  return (
    <p id={id} role="alert" dir="auto" className="text-[12px] leading-relaxed text-destructive">
      {message}
    </p>
  );
}

/**
 * Signup step 3 — shop data. Shared by the signup wizard and + new app:
 * the fields every app collects (shop name, country/city, phone), plus the
 * little each vertical adds (a restaurant counts tables and picks its
 * service model; a pharmacy gives its licence number). Nothing here is
 * asked twice: the owner's name/phone from step 1 are not re-asked.
 */
export default function ShopDataForm({ vertical, values, onChange, locale = "ar", errors = {} }) {
  const set = (patch) => onChange({ ...values, ...patch });
  const isRestaurant = vertical === "restaurant";
  const isPharmacy = vertical === "pharmacy";

  return (
    <div className="space-y-3.5">
      <div className="space-y-1.5">
        <Label htmlFor="shop-name" dir="auto" className="text-xs font-semibold after:ms-1 after:text-destructive after:content-['*']">{tx(c("اسم المحل / البراند التجاري", "Shop / Brand Name"), locale)}</Label>
        <div className="relative">
          <Store className="absolute left-3 top-1/2 -translate-y-1/2 w-4 h-4 text-muted-foreground" aria-hidden="true" />
          <Input id="shop-name" type="text" autoComplete="organization" maxLength={255} placeholder={tx(c("مثال: براند كوتون أو محل الأناقة", "e.g. Cotton Brand"), locale)} value={values.shopName} onChange={(e) => set({ shopName: e.target.value })} className="auth-input pl-9 text-xs sm:text-sm h-10" required aria-required="true" aria-invalid={Boolean(errors.shopName)} aria-describedby={errors.shopName ? "shop-name-error" : undefined} />
        </div>
        <FieldError id="shop-name-error" message={errors.shopName} />
      </div>

      <div className="grid grid-cols-1 min-[420px]:grid-cols-2 gap-3">
        <div className="space-y-1.5">
          <Label htmlFor="country" dir="auto" className="text-xs font-semibold">{tx(c("الدولة والعملة", "Country & Currency"), locale)}</Label>
          <select id="country" value={values.country} onChange={(e) => set({ country: e.target.value })} className="flex h-10 w-full rounded-md border border-input bg-background px-3 py-2 text-xs sm:text-sm">
            {COUNTRIES.map((k) => (<option key={k.code} value={k.code}>{locale === "en" ? k.en : k.ar}</option>))}
          </select>
        </div>
        <div className="space-y-1.5">
          <Label htmlFor="city" dir="auto" className="text-xs font-semibold">{tx(c("المدينة (اختياري)", "City (optional)"), locale)}</Label>
          <div className="relative">
            <MapPin className="absolute left-3 top-1/2 -translate-y-1/2 w-4 h-4 text-muted-foreground" aria-hidden="true" />
            <Input id="city" type="text" autoComplete="address-level2" maxLength={100} placeholder={tx(c("مثال: القاهرة", "e.g. Cairo"), locale)} value={values.city} onChange={(e) => set({ city: e.target.value })} className="auth-input pl-9 text-xs sm:text-sm h-10" />
          </div>
        </div>
      </div>

      <div className="space-y-1.5">
        <Label htmlFor="phone" dir="auto" className="text-xs font-semibold after:ms-1 after:text-destructive after:content-['*']">{tx(c("رقم الهاتف / الواتساب", "Phone / WhatsApp"), locale)}</Label>
        <div className="relative">
          <Phone className="absolute left-3 top-1/2 -translate-y-1/2 w-4 h-4 text-muted-foreground" aria-hidden="true" />
          <Input id="phone" type="tel" inputMode="tel" autoComplete="tel" dir="ltr" placeholder={values.country === "SA" ? "0512345678" : "01012345678"} maxLength={20} value={values.phone} onChange={(e) => set({ phone: e.target.value })} className="auth-input pl-9 text-xs sm:text-sm h-10" required aria-required="true" aria-invalid={Boolean(errors.phone)} aria-describedby={errors.phone ? "phone-error" : undefined} />
        </div>
        <FieldError id="phone-error" message={errors.phone} />
      </div>

      {isRestaurant ? (
        <>
          <div className="grid grid-cols-1 min-[420px]:grid-cols-2 gap-3">
            <div className="space-y-1.5">
              <Label htmlFor="tables" dir="auto" className="text-xs font-semibold">{tx(c("عدد الطاولات (اختياري)", "Number of tables (optional)"), locale)}</Label>
              <Input id="tables" type="number" min="0" max="10000" inputMode="numeric" placeholder="12" value={values.tables} onChange={(e) => set({ tables: e.target.value })} className="auth-input auth-input--plain text-xs sm:text-sm h-10" />
            </div>
            <div className="space-y-1.5">
              <Label htmlFor="service-model" dir="auto" className="text-xs font-semibold">{tx(c("طريقة الخدمة", "Service model"), locale)}</Label>
              <select id="service-model" value={values.serviceModel} onChange={(e) => set({ serviceModel: e.target.value })} className="flex h-10 w-full rounded-md border border-input bg-background px-3 py-2 text-xs sm:text-sm">
                {SERVICE_MODELS.map((m) => (<option key={m.id} value={m.id}>{locale === "en" ? m.labelEn : m.labelAr}</option>))}
              </select>
            </div>
          </div>
        </>
      ) : (
        <div className="space-y-1.5">
          <Label htmlFor="branches" dir="auto" className="text-xs font-semibold flex items-center gap-1.5">
            <Building2 className="w-3.5 h-3.5" />
            <span>{tx(c("عدد الفروع / نقاط البيع", "Number of Branches"), locale)}</span>
          </Label>
          <select id="branches" value={values.branches} onChange={(e) => set({ branches: e.target.value })} className="flex h-10 w-full rounded-md border border-input bg-background px-3 py-2 text-xs sm:text-sm">
            {BRANCH_OPTIONS.map((b) => (<option key={b.id} value={b.id}>{locale === "en" ? b.labelEn : b.labelAr}</option>))}
          </select>
        </div>
      )}

      {isPharmacy && (
        <div className="space-y-1.5">
          <Label htmlFor="licence-number" dir="auto" className="text-xs font-semibold">{tx(c("رقم ترخيص الصيدلية (اختياري)", "Pharmacy licence number (optional)"), locale)}</Label>
          <Input id="licence-number" type="text" autoComplete="off" maxLength={64} value={values.licenceNumber} onChange={(e) => set({ licenceNumber: e.target.value })} className="auth-input auth-input--plain text-xs sm:text-sm h-10" />
        </div>
      )}
    </div>
  );
}
