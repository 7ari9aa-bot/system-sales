import React from "react";
import { Link, useNavigate, useSearchParams } from "react-router-dom";
import { PackagePlus, Palette, MessageCircle, KeyRound, Receipt, ArrowLeft } from "lucide-react";
import { resolveReturnTo } from "@/lib/authReturnTo";

const c = (ar, en) => ({ ar, en });
const tx = (copy, locale) => copy[locale];

/**
 * Signup step 5 — the post-login setup checklist (design §2). AFTER login,
 * not during signup: cards with a time estimate per step. Every card is a
 * real destination, never a dead end. Skippable — the dashboard is always
 * one click away.
 */
const STEPS = [
  { id: "products", icon: PackagePlus, minutesAr: "5 دقائق", minutesEn: "5 min", title: { ar: "أضف أول 5 منتجات", en: "Add your first 5 products" }, desc: { ar: "بمقاساتها وألوانها وأسعارها", en: "With their sizes, colours and prices" }, to: "/cashier/products/new" },
  { id: "identity", icon: Palette, minutesAr: "5 دقائق", minutesEn: "5 min", title: { ar: "هوية المحل", en: "Shop identity" }, desc: { ar: "الشعار والألوان التي تظهر في الفواتير", en: "The logo and colours on your receipts" }, to: "/settings/store/brand-identity" },
  { id: "whatsapp", icon: MessageCircle, minutesAr: "5 دقائق", minutesEn: "5 min", title: { ar: "اربط واتساب", en: "Connect WhatsApp" }, desc: { ar: "ليصل طلبك لعملائك حيث هم", en: "So orders reach your customers where they are" }, to: "/settings/channels/whatsapp" },
  { id: "pin", icon: KeyRound, minutesAr: "3 دقائق", minutesEn: "3 min", title: { ar: "رقم الكاشير السري", en: "Cashier PIN" }, desc: { ar: "ليفتح كل كاشير ورديته برقمه", en: "So each cashier opens their shift with a PIN" }, to: "/settings/pos/pos-settings" },
  { id: "receipt", icon: Receipt, minutesAr: "5 دقائق", minutesEn: "5 min", title: { ar: "جرّب فاتورة", en: "Try a receipt" }, desc: { ar: "بع منتجاً واحداً وشاهد الفاتورة والمخزون", en: "Sell one product and see the receipt and stock move" }, to: "/cashier/pos" },
];

export default function SetupChecklist() {
  const navigate = useNavigate();
  const [searchParams] = useSearchParams();
  const returnTo = resolveReturnTo(searchParams.get("returnTo"));
  const locale = (() => { try { return window.localStorage.getItem("fh_locale") === "en" ? "en" : "ar" } catch { return "ar" } })();

  return (
    <div className="mx-auto w-full max-w-2xl px-4 py-8">
      <h1 className="text-xl font-bold" dir="auto">{tx(c("جهّز متجرك", "Set up your shop"), locale)}</h1>
      <p className="mt-1 text-sm text-muted-foreground" dir="auto">
        {tx(c("حسابك جاهز. خمس خطوات قصيرة — حوالي 20 دقيقة — وتكون جاهزاً للبيع.", "Your account is ready. Five short steps — about 20 minutes — and you're ready to sell."), locale)}
      </p>
      <div className="mt-6 space-y-2.5">
        {STEPS.map((step) => {
          const Icon = step.icon;
          return (
            <Link
              key={step.id}
              to={step.to}
              className="flex items-center gap-3 rounded-2xl border border-border bg-card px-4 py-3.5 transition-colors hover:border-primary hover:bg-primary/5"
            >
              <span className="grid h-10 w-10 shrink-0 place-items-center rounded-full bg-primary/10 text-primary" aria-hidden="true">
                <Icon className="h-5 w-5" />
              </span>
              <span className="min-w-0 flex-1">
                <span className="block truncate text-sm font-bold" dir="auto">{tx(step.title, locale)}</span>
                <span className="block truncate text-[12px] text-muted-foreground" dir="auto">{tx(step.desc, locale)}</span>
              </span>
              <span className="shrink-0 rounded-full bg-muted px-2.5 py-1 text-[11.5px] font-medium text-muted-foreground" dir="auto">
                {locale === "en" ? step.minutesEn : step.minutesAr}
              </span>
              <ArrowLeft className="h-4 w-4 shrink-0 text-muted-foreground rtl:rotate-180" aria-hidden="true" />
            </Link>
          );
        })}
      </div>
      <button
        type="button"
        onClick={() => navigate(returnTo)}
        className="mt-6 w-full rounded-xl border border-border bg-background px-4 py-3 text-sm font-medium transition-colors hover:bg-accent"
      >
        {tx(c("تخطَّ الآن — سأجهّزها لاحقاً", "Skip for now — I'll set it up later"), locale)}
      </button>
    </div>
  );
}
