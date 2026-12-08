import React, { useEffect, useState } from "react";
import { useNavigate } from "react-router-dom";
import { Plus, Loader2, CheckCircle2, ArrowLeft, X } from "lucide-react";
import { useAuth } from "@/lib/AuthContext";
import { Button } from "@/components/ui/button";
import AuthLayout from "@/components/AuthLayout";
import VerticalCardGrid from "@/components/auth/VerticalCardGrid";
import ShopDataForm from "@/components/auth/ShopDataForm";
import { fetchVerticals, createApp } from "@/lib/apps";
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
  const { switchApp } = useAuth();
  const navigate = useNavigate();
  const locale = (() => { try { return window.localStorage.getItem("fh_locale") === "en" ? "en" : "ar" } catch { return "ar" } })();
  const [step, setStep] = useState(2);
  const [verticals, setVerticals] = useState([]);
  const [vertical, setVertical] = useState("");
  const [shopData, setShopData] = useState({
    shopName: "",
    country: "EG",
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
  useEffect(() => {
    let alive = true;
    fetchPlanPrices(shopData.country).then((prices) => { if (alive) setPlanPrices(prices); });
    return () => { alive = false; };
  }, [shopData.country]);
  const [fieldErrors, setFieldErrors] = useState({});
  const [loading, setLoading] = useState(false);

  useEffect(() => {
    let alive = true;
    fetchVerticals().then((list) => { if (alive) setVerticals(list); });
    return () => { alive = false; };
  }, []);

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
      const created = await createApp({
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
      // Enter the new app at once — one click in, never a logout.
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
      <div className="mb-4 flex justify-start">
        <Button
          type="button"
          variant="outline"
          className="h-10"
          disabled={loading}
          onClick={() => navigate("/dashboard")}
        >
          <X className="w-4 h-4 ml-1" aria-hidden="true" />
          {tx(c("إلغاء والرجوع للوحة التحكم", "Cancel and back to the dashboard"), locale)}
        </Button>
      </div>
      {error && <div className="auth-error mb-4" dir="auto">{error}</div>}

      {step === 2 && (
        <div className="space-y-3.5">
          <VerticalCardGrid verticals={verticals} selectedId={vertical} onSelect={setVertical} locale={locale} />
          {selectedVertical && (
            <p className="rounded-xl border border-amber-500/25 bg-amber-500/10 p-3 text-[12.5px] leading-relaxed text-amber-700 dark:text-amber-300" role="note" dir="auto">
              {tx(
                c(`يمكنك إضافة تطبيق آخر لاحقًا، لكن هذا التطبيق سيبقى تطبيق ${selectedVertical.name_ar}.`, `You can add another app later, but this app will always stay a ${selectedVertical.name_ar} app.`),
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
        <form noValidate onSubmit={handleCreate} className="space-y-3.5">
          <ShopDataForm vertical={vertical} values={shopData} onChange={(next) => { setShopData(next); setFieldErrors({}); }} locale={locale} errors={fieldErrors} />
          {/* A new app is never a billing surprise: its price is named here,
              before confirming (design §3, §10.4). */}
          <p className="rounded-xl border border-emerald-500/20 bg-emerald-500/10 p-3 text-[12.5px] leading-relaxed text-emerald-700 dark:text-emerald-300" dir="auto">
            {tx(
              c(
                `سيُنشأ هذا التطبيق على باقة Starter — تجربة مجانية 14 يوماً من غير بطاقة ومفيش خصم تلقائي بعدها. لو كمّلت، سعره ${planPriceLine(planPrices, "starter", "ar") || "الشهري موجود في صفحة الأسعار"}، ويُحاسَب منفصلاً عن تطبيقك الأول.`,
                `This app will be created on the Starter plan — a 14-day free trial, no card, no automatic charge after. If you continue it costs ${planPriceLine(planPrices, "starter", "en") || "the monthly price on the pricing page"}, billed separately from your first app.`,
              ),
              locale,
            )}
          </p>
          <div className="flex gap-2">
            <Button type="button" variant="outline" className="h-11" onClick={() => setStep(2)}>
              <ArrowLeft className="w-4 h-4 ml-1 rtl:rotate-180" aria-hidden="true" />
              {tx(c("رجوع", "Back"), locale)}
            </Button>
            <Button type="submit" className="auth-btn-primary flex-1 h-11 text-sm font-bold" disabled={loading}>
              {loading ? (
                <><Loader2 className="w-4 h-4 mr-2 animate-spin" />{tx(c("جارٍ إنشاء التطبيق...", "Creating the app..."), locale)}</>
              ) : (
                <span className="flex items-center gap-2">
                  <CheckCircle2 className="w-4 h-4" />
                  <span>{tx(c("إنشاء التطبيق", "Create app"), locale)}</span>
                </span>
              )}
            </Button>
          </div>
        </form>
      )}
    </AuthLayout>
  );
}
