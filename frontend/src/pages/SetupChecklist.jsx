import React, { useEffect, useState } from "react";
import { Link, useNavigate, useSearchParams } from "react-router-dom";
import { PackagePlus, Palette, MessageCircle, KeyRound, Receipt, ArrowRight, CheckCircle2 } from "lucide-react";
import { resolveReturnTo } from "@/lib/authReturnTo";
import { useAuthLocale } from "@/lib/authLocale";
import useSalesStats from "@/hooks/useSalesStats";
import { useRealChannels } from "@/hooks/useRealData";
import { managerPins } from "@/cashier/api/managerPins";
import { api } from "@/lib/api";

const c = (ar, en) => ({ ar, en });
const tx = (copy, locale) => copy[locale];

/**
 * Signup step 5 — the post-login setup checklist (design §2). AFTER login,
 * not during signup. Completion is READ from the real system (deep-audit
 * A30 — it used to be a static list that never checked anything): products
 * and first sale from the dashboard read model, WhatsApp from the channel
 * list, owner PIN from the PIN status, and shop identity from the same
 * registry keys the receipt prints (business.trade_name + business.phone,
 * editable in /settings/shop — the step completes when both are set).
 * Unknown (still loading / read failed) renders as not-done, never as done.
 *
 * WhatsApp linking is currently blocked on Meta's side (Embedded Signup /
 * business verification), so that step is honest about it — «قريبًا» — and
 * EXCLUDED from the progress count until linking actually opens: a
 * checklist whose ceiling is unreachable teaches the owner the system
 * does not notice their work. The step still links to channels, where
 * Messenger/Instagram connect today. Remove `blocked` when Meta opens.
 */
const STEPS = [
  { id: "products", icon: PackagePlus, minutesAr: "5 دقائق", minutesEn: "5 min", title: { ar: "أضف أول 5 منتجات", en: "Add your first 5 products" }, desc: { ar: "بمقاساتها وألوانها وأسعارها", en: "With their sizes, colours and prices" }, to: "/cashier/products/new" },
  { id: "identity", icon: Palette, minutesAr: "دقيقتان", minutesEn: "2 min", title: { ar: "بيانات المتجر والفاتورة", en: "Shop & receipt details" }, desc: { ar: "اسم المتجر ورقم الهاتف كما يظهران في الفاتورة", en: "Your shop name and phone as they appear on the receipt" }, to: "/settings/shop" },
  { id: "whatsapp", icon: MessageCircle, blocked: true, title: { ar: "اربط واتساب — قريبًا", en: "Connect WhatsApp — coming soon" }, desc: { ar: "ربط واتساب ما زال يُجهَّز من جانب Meta وغير متاح الآن. ابدأ بماسنجر وإنستجرام من صفحة القنوات، وسنفعّل واتساب بمجرد أن يُفتح.", en: "WhatsApp linking is still being set up on Meta's side and is not available yet. Start with Messenger and Instagram from the channels page; WhatsApp switches on as soon as it opens." }, to: "/settings/channels" },
  { id: "pin", icon: KeyRound, minutesAr: "دقيقة واحدة", minutesEn: "1 min", title: { ar: "الرقم السري للمالك", en: "Owner PIN" }, desc: { ar: "رقمك أنت — توافق به على الخصم الكبير أو المرتجع دون تسجيل الدخول", en: "Your own number — approve a big discount or return without signing in" }, to: "/settings/staff#staff-pin-section" },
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
  const [identityDone, setIdentityDone] = useState(false);
  useEffect(() => {
    let alive = true;
    managerPins.getMe()
      .then((res) => alive && setHasPin(Boolean(res?.has_pin)))
      .catch(() => alive && setHasPin(null));
    // The receipt's own identity keys: name + phone as they print.
    Promise.resolve()
      .then(() => api("/settings/effective?keys=business.trade_name,business.phone"))
      .then((eff) => {
        if (!alive) return;
        const name = eff?.["business.trade_name"]?.value;
        const phone = eff?.["business.phone"]?.value;
        setIdentityDone(Boolean(String(name || "").trim() && String(phone || "").trim()));
      })
      .catch(() => alive && setIdentityDone(false));
    return () => { alive = false; };
  }, []);

  const done = {
    products: (live?.activeProducts ?? 0) >= 5,
    identity: identityDone,
    whatsapp: Boolean(channels?.some((ch) => ch.id === "whatsapp" && ch.connected)),
    pin: hasPin === true,
    receipt: (live?.orders ?? 0) > 0,
  };
  // Blocked steps (WhatsApp while Meta linking is closed) never count:
  // the progress ceiling must be reachable by work the owner can do.
  const countable = STEPS.filter((s) => !s.blocked || done[s.id]);
  const doneCount = countable.filter((s) => done[s.id]).length;
  const allDone = doneCount === countable.length;
  const withReturn = (to) =>
    returnTo === "/dashboard" ? to : `${to}${to.includes("?") ? "&" : "?"}returnTo=${encodeURIComponent(returnTo)}`;

  return (
    <div className="w-full px-4 py-3">
      <h1 className="text-xl font-bold" dir="auto">{tx(c("جهّز متجرك", "Set up your shop"), locale)}</h1>
      <p className="mt-1 text-sm text-muted-foreground" dir="auto">
        {tx(c("حسابك جاهز. خطوات قصيرة — نحو 13 دقيقة — وتكون جاهزًا للبيع. يمكنك إنجازها بأي ترتيب، أو تخطّيها والعودة إليها من إعدادات المتجر.", "Your account is ready. A few short steps — about 13 minutes — in any order, or skip and come back from shop settings."), locale)}
      </p>
      <p className="mt-4 text-[12.5px] font-medium text-muted-foreground" role="status" dir="auto">
        {allDone
          ? tx(c("أنهيت تجهيز متجرك — جاهز للبيع.", "Your shop is set up — ready to sell."), locale)
          : tx(c(`أنجزت ${doneCount} من ${countable.length} خطوات`, `${doneCount} of ${countable.length} steps done`), locale)}
      </p>
      <div className="mt-4 h-1.5 overflow-hidden rounded-full bg-muted" role="progressbar" aria-valuenow={doneCount} aria-valuemin={0} aria-valuemax={countable.length} aria-label={tx(c("تقدم التجهيز", "Setup progress"), locale)}>
        <div className="h-full rounded-full bg-primary transition-all" style={{ width: `${countable.length ? (doneCount / countable.length) * 100 : 100}%` }} />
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
              className="flex items-center gap-3 rounded-2xl border border-border bg-card shadow-card px-4 py-3.5 transition-colors hover:border-primary hover:bg-primary/5"
            >
              <span className={`grid h-10 w-10 shrink-0 place-items-center rounded-full ${isDone ? "bg-emerald-500/10 text-emerald-600" : "bg-primary/10 text-primary"}`} aria-hidden="true">
                {isDone ? <CheckCircle2 className="h-5 w-5" /> : <Icon className="h-5 w-5" />}
              </span>
              <span className="min-w-0 flex-1">
                <span className="block text-sm font-bold" dir="auto">{tx(step.title, locale)}</span>
                <span className="block text-[12px] leading-relaxed text-muted-foreground" dir="auto">{tx(step.desc, locale)}</span>
              </span>
              <span className="shrink-0 rounded-full bg-muted px-2.5 py-1 text-[11.5px] font-medium text-muted-foreground" dir="auto">
                {isDone ? tx(c("تم", "Done"), locale) : step.blocked ? tx(c("قريبًا", "Soon"), locale) : locale === "en" ? step.minutesEn : step.minutesAr}
              </span>
              <ArrowRight className={`h-4 w-4 shrink-0 text-muted-foreground ${locale === "ar" ? "rotate-180" : ""}`} aria-hidden="true" />
            </Link>
          );
        })}
      </div>
      <div className="mt-4">
        <button
          type="button"
          onClick={() => navigate(returnTo)}
          className="w-full rounded-xl bg-primary px-4 py-3 text-sm font-bold text-primary-foreground transition-opacity hover:opacity-90"
        >
          {allDone
            ? tx(c("الذهاب إلى لوحة التحكم", "Go to the dashboard"), locale)
            : tx(c("تخطَّ الآن — سأجهّزها لاحقًا من إعدادات المتجر", "Skip for now — I'll set it up later from shop settings"), locale)}
        </button>
      </div>
    </div>
  );
}
