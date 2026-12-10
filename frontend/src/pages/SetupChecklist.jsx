import React, { useEffect, useState } from "react";
import { Link, useNavigate, useSearchParams } from "react-router-dom";
import { PackagePlus, Palette, MessageCircle, KeyRound, Receipt, ArrowRight, CheckCircle2 } from "lucide-react";
import { resolveReturnTo } from "@/lib/authReturnTo";
import { useAuthLocale } from "@/lib/authLocale";
import useSalesStats from "@/hooks/useSalesStats";
import { useRealChannels } from "@/hooks/useRealData";
import { managerPins } from "@/cashier/api/managerPins";

const c = (ar, en) => ({ ar, en });
const tx = (copy, locale) => copy[locale];

/**
 * Signup step 5 — the post-login setup checklist (design §2). AFTER login,
 * not during signup. Completion is READ from the real system (deep-audit
 * A30 — it used to be a static list that never checked anything): products
 * and first sale from the dashboard read model, WhatsApp from the channel
 * list, owner PIN from the PIN status. Identity/receipt details have no
 * honest done-signal, so that step never claims completion. Unknown (still
 * loading / read failed) renders as not-done, never as done.
 */
const STEPS = [
  { id: "products", icon: PackagePlus, minutesAr: "5 دقائق", minutesEn: "5 min", title: { ar: "أضف أول 5 منتجات", en: "Add your first 5 products" }, desc: { ar: "بمقاساتها وألوانها وأسعارها", en: "With their sizes, colours and prices" }, to: "/cashier/products/new" },
  { id: "identity", icon: Palette, minutesAr: "دقيقتان", minutesEn: "2 min", title: { ar: "بيانات المحل والفاتورة", en: "Shop & receipt details" }, desc: { ar: "اسم المحل ورقم التليفون كما يظهران في الفاتورة", en: "Your shop name and phone as they appear on the receipt" }, to: "/settings/shop" },
  { id: "whatsapp", icon: MessageCircle, minutesAr: "5 دقائق", minutesEn: "5 min", title: { ar: "اربط واتساب", en: "Connect WhatsApp" }, desc: { ar: "عشان رسائل عملائك توصلك هنا جنب منتجاتك ومبيعاتك", en: "So customer messages arrive here, next to your products and sales" }, to: "/settings/channels" },
  { id: "pin", icon: KeyRound, minutesAr: "دقيقة واحدة", minutesEn: "1 min", title: { ar: "الرقم السري للمالك", en: "Owner PIN" }, desc: { ar: "رقمك أنت — توافق بيه على الخصم الكبير أو المرتجع من غير ما تسجّل دخول", en: "Your own number — approve a big discount or return without signing in" }, to: "/settings/staff#staff-pin-section" },
  { id: "receipt", icon: Receipt, minutesAr: "5 دقائق", minutesEn: "5 min", title: { ar: "جرّب فاتورة", en: "Try a receipt" }, desc: { ar: "بع منتجاً واحداً وشاهد الفاتورة والمخزون", en: "Sell one product and see the receipt and stock move" }, to: "/cashier/pos" },
];

export default function SetupChecklist() {
  const navigate = useNavigate();
  const [searchParams] = useSearchParams();
  const returnTo = resolveReturnTo(searchParams.get("returnTo"));
  const locale = useAuthLocale();
  const live = useSalesStats();
  const { channels } = useRealChannels();
  const [hasPin, setHasPin] = useState(null);
  useEffect(() => {
    let alive = true;
    managerPins.getMe()
      .then((res) => alive && setHasPin(Boolean(res?.has_pin)))
      .catch(() => alive && setHasPin(null));
    return () => { alive = false; };
  }, []);

  const done = {
    products: (live?.activeProducts ?? 0) >= 5,
    identity: false,
    whatsapp: Boolean(channels?.some((ch) => ch.id === "whatsapp" && ch.connected)),
    pin: hasPin === true,
    receipt: (live?.orders ?? 0) > 0,
  };
  const doneCount = STEPS.filter((s) => done[s.id]).length;
  const withReturn = (to) =>
    returnTo === "/dashboard" ? to : `${to}${to.includes("?") ? "&" : "?"}returnTo=${encodeURIComponent(returnTo)}`;

  return (
    <div className="w-full px-4 py-3">
      <h1 className="text-xl font-bold" dir="auto">{tx(c("جهّز متجرك", "Set up your shop"), locale)}</h1>
      <p className="mt-1 text-sm text-muted-foreground" dir="auto">
        {tx(c("حسابك جاهز. خمس خطوات قصيرة — حوالي 18 دقيقة — وتكون جاهزاً للبيع. تقدر تعملها بأي ترتيب، أو تتخطاها وترجع لها من الإعدادات.", "Your account is ready. Five short steps — about 18 minutes — in any order, or skip and come back from Settings."), locale)}
      </p>
      <p className="mt-4 text-[12.5px] font-medium text-muted-foreground" role="status" dir="auto">
        {tx(c(`أنجزت ${doneCount} من ${STEPS.length} خطوات`, `${doneCount} of ${STEPS.length} steps done`), locale)}
      </p>
      <div className="mt-4 h-1.5 overflow-hidden rounded-full bg-muted" role="progressbar" aria-valuenow={doneCount} aria-valuemin={0} aria-valuemax={STEPS.length} aria-label={tx(c("تقدم التجهيز", "Setup progress"), locale)}>
        <div className="h-full rounded-full bg-primary transition-all" style={{ width: `${(doneCount / STEPS.length) * 100}%` }} />
      </div>
      <div className="mt-4 grid gap-3 lg:grid-cols-2">
        {STEPS.map((step) => {
          const Icon = step.icon;
          const isDone = done[step.id];
          return (
            <Link
              key={step.id}
              to={withReturn(step.to)}
              aria-label={`${tx(step.title, locale)}${isDone ? tx(c(" — تم", " — done"), locale) : ""}`}
              className="flex items-center gap-3 rounded-2xl border border-border rounded-2xl border border-border bg-card shadow-card px-4 py-3.5 transition-colors hover:border-primary hover:bg-primary/5"
            >
              <span className={`grid h-10 w-10 shrink-0 place-items-center rounded-full ${isDone ? "bg-emerald-500/10 text-emerald-600" : "bg-primary/10 text-primary"}`} aria-hidden="true">
                {isDone ? <CheckCircle2 className="h-5 w-5" /> : <Icon className="h-5 w-5" />}
              </span>
              <span className="min-w-0 flex-1">
                <span className="block text-sm font-bold" dir="auto">{tx(step.title, locale)}</span>
                <span className="block text-[12px] leading-relaxed text-muted-foreground" dir="auto">{tx(step.desc, locale)}</span>
              </span>
              <span className="shrink-0 rounded-full bg-muted px-2.5 py-1 text-[11.5px] font-medium text-muted-foreground" dir="auto">
                {isDone ? tx(c("تم", "Done"), locale) : locale === "en" ? step.minutesEn : step.minutesAr}
              </span>
              <ArrowRight className={`h-4 w-4 shrink-0 text-muted-foreground ${locale === "ar" ? "rotate-180" : ""}`} aria-hidden="true" />
            </Link>
          );
        })}
      </div>
      <div className="mt-4 flex flex-col gap-3 sm:flex-row">
        <button
          type="button"
          onClick={() => navigate(returnTo)}
          className="flex-1 rounded-xl bg-primary px-4 py-3 text-sm font-bold text-primary-foreground transition-opacity hover:opacity-90"
        >
          {tx(c("الذهاب إلى لوحة التحكم", "Go to the dashboard"), locale)}
        </button>
        <button
          type="button"
          onClick={() => navigate(returnTo)}
          className="flex-1 rounded-xl border border-border bg-background px-4 py-3 text-sm font-medium transition-colors hover:bg-accent"
        >
          {tx(c("تخطَّ الآن — سأجهّزها لاحقاً", "Skip for now — I'll set it up later"), locale)}
        </button>
      </div>
    </div>
  );
}
