import React, { useEffect, useState } from "react";
import { useAuthLocale } from "@/lib/authLocale";
import { useNavigate } from "react-router-dom";
import { Plus, Loader2, CheckCircle2, ArrowLeft, X } from "lucide-react";
import { useAuth } from "@/lib/AuthContext";
import { Button } from "@/components/ui/button";
import AuthLayout from "@/components/AuthLayout";
import VerticalCardGrid from "@/components/auth/VerticalCardGrid";
import ShopDataForm from "@/components/auth/ShopDataForm";
import { fetchVerticalsResult, createApp, verticalName, userApps } from "@/lib/apps";
import { TRIAL_DAYS } from "@/lib/planCatalogue";
import { authErrorText } from "@/lib/errorMessages";
import { fetchPlanPrices, planPriceLine } from "@/lib/planPrices";
import { validateShopDataStep } from "@/lib/signupValidation";

const c = (ar, en) => ({ ar, en });
const tx = (copy, locale) => copy[locale];

/**
 * + new app — from the profile-card app switcher. Re-runs signup steps 2–3 ONLY
 * (choose activity + shop data): no new account, no password, no plan
 * step (a new app starts on the Starter trial — its price is shown
 * before confirming, never a surprise). The new app starts from the clean
 * vertical pack: nothing is copied from the first app.
 */
export default function NewApp() {
  const { switchApp, user } = useAuth();
  const navigate = useNavigate();
  const locale = useAuthLocale();
  const [step, setStep] = useState(2);
  const [verticals, setVerticals] = useState([]);
  const [vertical, setVertical] = useState("");
  const [shopData, setShopData] = useState({
    shopName: "",
    // Inherit the current app's market (tenant currency) instead of always EG.
    country: user?.tenants?.some((t) => t.currency === "SAR") ? "SA" : "EG",
    city: "",
    phone: "",
    branches: "1",
    tables: "",
    serviceModel: "dine-in",
    licenceNumber: "",
  });
  const [error, setError] = useState("");
  // The Starter monthly price for this shop's country — a second app is
  // billed separately, so its price is named before confirming, in money.
  const [planPrices, setPlanPrices] = useState(null);
  const [priceStatus, setPriceStatus] = useState("loading"); // loading|ready|error
  const [priceRetry, setPriceRetry] = useState(0);
  useEffect(() => {
    let alive = true;
    // Clear on country change: the previous country's price must never sit
    // in this country's billing promise, even briefly (A29).
    setPlanPrices(null);
    setPriceStatus("loading");
    fetchPlanPrices(shopData.country).then((prices) => {
      if (!alive) return;
      setPlanPrices(prices);
      setPriceStatus(prices ? "ready" : "error");
    });
    return () => { alive = false; };
  }, [shopData.country, priceRetry]);
  const [createdApp, setCreatedApp] = useState(null);
  const [fieldErrors, setFieldErrors] = useState({});
  const [loading, setLoading] = useState(false);

  const [verticalsStatus, setVerticalsStatus] = useState("loading");
  const [verticalsRetry, setVerticalsRetry] = useState(0);
  useEffect(() => {
    let alive = true;
    setVerticalsStatus("loading");
    fetchVerticalsResult().then(({ verticals: list, source }) => {
      if (!alive) return;
      setVerticals(list);
      setVerticalsStatus(source);
    });
    return () => { alive = false; };
  }, [verticalsRetry]);

  const selectedVertical = verticals.find((v) => v.id === vertical) || null;

  const handleCreate = async (e) => {
    e.preventDefault();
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
    setLoading(true);
    try {
      // A28: if a previous attempt CREATED the app but the switch failed,
      // retry only the switch — creating again would duplicate the app.
      const created = createdApp || await createApp({
        vertical,
        shopName: shopData.shopName,
        country: shopData.country,
        city: shopData.city,
        phone: shopData.phone,
        branches: shopData.branches,
        tables: shopData.tables,
        serviceModel: shopData.serviceModel,
        licenceNumber: shopData.licenceNumber,
        plan: "starter",
      });
      setCreatedApp(created);
      // Enter the new app at once — one click in, never a logout.
      try {
        await switchApp(
          {
            id: created?.workspace_id || created?.tenant_id || created?.id,
            tenant_id: created?.tenant_id || created?.id,
            workspace_id: created?.workspace_id || null,
            name: shopData.shopName.trim(),
            vertical,
          },
          "/dashboard",
        );
      } catch (switchErr) {
        setError(tx(c(
          "تم إنشاء التطبيق، لكن تعذّر الدخول إليه الآن. اضغط الزر مرة أخرى للدخول — لن يُنشأ تطبيق ثانٍ.",
          "The app was created, but entering it failed. Press the button again to enter — no second app will be created.",
        ), locale));
        void switchErr;
      }
    } catch (err) {
      setError(authErrorText(err, c("تعذّر إنشاء التطبيق الآن. حاول مرة أخرى.", "Couldn't create the app right now. Try again."), locale));
    } finally {
      setLoading(false);
    }
  };

  return (
    <AuthLayout
      icon={Plus}
      title={tx(c("تطبيق جديد", "New app"), locale)}
      subtitle={tx(c("تطبيق آخر لنفس حسابك — نشاط جديد وبيانات جديدة.", "Another app for the same account — a new activity with fresh data."), locale)}
    >
      {/* Clear way out on BOTH steps, up front — the only exit used to be a
          footer link below the (long) card grid, so owners read the flow as
          having no back/cancel at all. Disabled while creation is in flight
          so a half-created app is never abandoned mid-request. */}
      <div className="mb-[3px] flex justify-start">
        <Button
          type="button"
          variant="outline"
          className="h-10"
          disabled={loading}
          onClick={() => navigate(userApps(user).length ? "/dashboard" : "/choose-app")}
        >
          <X className="w-4 h-4 ml-1" aria-hidden="true" />
          {userApps(user).length
            ? tx(c("إلغاء والرجوع للوحة التحكم", "Cancel and back to the dashboard"), locale)
            : tx(c("إلغاء والرجوع لاختيار التطبيق", "Cancel and back to app choice"), locale)}
        </Button>
      </div>
      <div className="mb-[3px] flex items-center gap-[3px]" dir={locale === "ar" ? "rtl" : "ltr"} role="list" aria-label={tx(c(`الخطوة ${step - 1} من 2`, `Step ${step - 1} of 2`), locale)}>
        {[2, 3].map((s) => (
          <div key={s} className="flex-1" role="listitem" aria-current={s === step ? "step" : undefined}>
            <div className={`h-1.5 rounded-full ${s <= step ? "bg-primary" : "bg-border"}`} />
            <div className={`mt-1.5 text-[12.5px] ${s === step ? "font-bold text-foreground" : "text-muted-foreground"}`} dir="auto">
              {s === 2 ? tx(c("اختر تطبيقك", "Choose your app"), locale) : tx(c("بيانات المحل", "Your shop"), locale)}
            </div>
          </div>
        ))}
      </div>
      {error && <div className="auth-error mb-[3px]" dir="auto" role="alert">{error}</div>}

      {step === 2 && (
        <div className="space-y-[3px]">
          <VerticalCardGrid verticals={verticals} selectedId={vertical} onSelect={setVertical} locale={locale} loading={verticalsStatus === "loading"} />
          {verticalsStatus === "fallback" && (
            <p className="rounded-xl border border-border bg-muted/50 p-3 text-[12.5px] leading-relaxed text-muted-foreground" role="status" dir="auto">
              {tx(c("تعذّر تحميل قائمة التطبيقات من الخادم — دي الخيارات القياسية، وهنأكد التوفر عند الإنشاء.", "Couldn't load the app list from the server — these are the standard options, and availability is confirmed on creation."), locale)}{" "}
              <button type="button" className="auth-link font-semibold" onClick={() => setVerticalsRetry((n) => n + 1)}>
                {tx(c("حاول مرة أخرى", "Retry"), locale)}
              </button>
            </p>
          )}
          {selectedVertical && (
            <p className="rounded-xl border border-amber-500/25 bg-amber-500/10 p-3 text-[12.5px] leading-relaxed text-amber-700 dark:text-amber-300" role="note" dir="auto">
              {tx(
                c(`يمكنك إضافة تطبيق آخر لاحقًا، لكن هذا التطبيق سيبقى تطبيق ${selectedVertical.name_ar}.`, `You can add another app later, but this app will always stay a ${verticalName(selectedVertical, "en")} app.`),
                locale,
              )}
            </p>
          )}
          <Button type="button" className="auth-btn-primary w-full h-11 text-sm font-bold" disabled={!vertical} onClick={() => setStep(3)}>
            {tx(c("التالي", "Continue"), locale)}
          </Button>
        </div>
      )}

      {step === 3 && (
        <form noValidate onSubmit={handleCreate} className="space-y-[3px]">
          <ShopDataForm vertical={vertical} values={shopData} onChange={(next) => { setShopData(next); setFieldErrors({}); }} locale={locale} errors={fieldErrors} />
          {/* A new app is never a billing surprise: its price is named here,
              before confirming (design §3, §10.4). */}
          <p className="rounded-xl border border-emerald-500/20 bg-emerald-500/10 p-3 text-[12.5px] leading-relaxed text-emerald-700 dark:text-emerald-300" dir="auto">
            {tx(
              c(
                `سيُنشأ هذا التطبيق على باقة البداية — تجربة مجانية ${TRIAL_DAYS} يوماً من غير بطاقة ومفيش خصم تلقائي بعدها. ${priceStatus === "loading" ? "جارٍ تحميل سعره الشهري…" : priceStatus === "error" ? "تعذّر تحميل سعره الآن — راجع صفحة الأسعار قبل التأكيد." : `لو كمّلت، سعره ${planPriceLine(planPrices, "starter", "ar") || "الشهري موجود في صفحة الأسعار"}.`} ويُحاسَب منفصلاً عن تطبيقك الأول.`,
                `This app will be created on the Starter plan — a ${TRIAL_DAYS}-day free trial, no card, no automatic charge after. ${priceStatus === "loading" ? "Loading its monthly price…" : priceStatus === "error" ? "Its price couldn't load right now — check the pricing page before confirming." : `If you continue it costs ${planPriceLine(planPrices, "starter", "en") || "the monthly price on the pricing page"}.`} Billed separately from your first app.`,
              ),
              locale,
            )}
          </p>
          {priceStatus === "error" && (
            <button type="button" className="auth-link text-[12.5px] font-semibold" onClick={() => setPriceRetry((n) => n + 1)}>
              {tx(c("إعادة تحميل السعر", "Reload the price"), locale)}
            </button>
          )}
          <div className="flex gap-[3px]">
            <Button type="button" variant="outline" className="h-11" disabled={Boolean(createdApp)} onClick={() => setStep(2)}>
              <ArrowLeft className="w-4 h-4 ml-1 rtl:rotate-180" aria-hidden="true" />
              {tx(c("رجوع", "Back"), locale)}
            </Button>
            <Button type="submit" className="auth-btn-primary flex-1 h-11 text-sm font-bold" disabled={loading}>
              {loading ? (
                <><Loader2 className="w-4 h-4 mr-2 animate-spin" />{tx(c("جارٍ إنشاء التطبيق...", "Creating the app..."), locale)}</>
              ) : (
                <span className="flex items-center gap-[3px]">
                  <CheckCircle2 className="w-4 h-4" />
                  <span>{createdApp ? tx(c("الدخول إلى التطبيق", "Enter the app"), locale) : tx(c("إنشاء التطبيق", "Create app"), locale)}</span>
                </span>
              )}
            </Button>
          </div>
        </form>
      )}
    </AuthLayout>
  );
}
