/**
 * Advanced — plan & billing (الخطة والفوترة), owner-only.
 *
 * Current plan + renewal + payment method are read-only context blocks at
 * the top (allowed read-only): there is NO plan-change, cancel or payment
 * endpoint — the plan-change form creates a SALES LEAD
 * (POST /public/contact-leads, kind contact_sales, topic billing) and the
 * page says so in plain language. The four fully read-only billing pages
 * (billing/usage, billing/invoices, billing/billing-details, /settings/usage)
 * are DROPPED; the invoices list lives here and has NO download button —
 * there is no download URL or endpoint (GET /billing/invoices returns rows
 * only).
 */
import React from "react";
import { useI18n, useT } from "@/lib/i18n";
import { api } from "@/lib/api";
import SettingsShell from "@/components/settings/SettingsShell";
import { SettingsNotice } from "@/components/settings/ui";
import { useSettingsAccess } from "@/components/settings/SettingsAccessContext";
import {
  InvoicesPanel,
  PlanChangeRequest,
  renewalValue,
} from "@/components/settings/BillingPanels";
import { formatMoney, formatDay } from "@/components/settings/ui/humanize";
import { planNameFor } from "@/lib/planCatalogue";
import { useAuth } from "@/lib/AuthContext";
import { SectionRail, FoldedSection } from "@/components/settings/redesign/SettingsPrimitives";
import ApprovalPolicySection from "@/components/settings/redesign/ApprovalPolicySection";
import { useRegistryAutosave } from "./useRegistryAutosave";

const monthName = (monthIndex, lang) =>
  new Intl.DateTimeFormat(lang === "ar" ? "ar-EG-u-nu-latn" : "en-GB", { month: "long", timeZone: "UTC" }).format(
    new Date(Date.UTC(2026, monthIndex, 1)),
  );

/** The plan-context rows from a GET /billing/subscription response, in
 * display order — the same shape SubscriptionPanel reads (body.plan.name /
 * price / currency / interval, body.current_period_end, body.auto_renew).
 * Pure, so the rendering is testable without a browser. */
export function planContextRows(subscription, t, lang) {
  const isAr = lang === "ar";
  const plan = subscription?.plan || null;
  const periodEnd = subscription?.current_period_end
    ? formatDay(subscription.current_period_end, isAr ? "ar" : "en")
    : "—";
  return [
    { label: t("settings.billing.plan.name"), value: plan ? planNameFor(plan, lang) : t("settings.billing.plan.unknown") },
    {
      label: t("settings.billing.plan.price"),
      value: plan
        ? Number(plan.price) === 0
          ? t("rd.billing.free")
          : `${formatMoney(plan.price, plan.currency, lang)} / ${plan.interval === "year" ? t("settings.billing.plan.year") : t("settings.billing.plan.month")}`
        : "—",
    },
    {
      label: t("settings.billing.plan.status"),
      value: subscription?.status
        ? t(`settings.billing.plan.statuses.${subscription.status}`, subscription.status)
        : "—",
    },
    {
      label: subscription?.status === "trialing"
        ? t("settings.billing.plan.trialEnds")
        : t("settings.billing.plan.renews"),
      value: periodEnd,
    },
    {
      label: t("settings.billing.plan.renewal"),
      value: renewalValue({
        status: subscription?.status,
        autoRenew: subscription?.auto_renew,
        t,
      }),
    },
  ];
}

export function AdvancedBillingSettings() {
  const t = useT();
  const { lang } = useI18n();
  const { access } = useSettingsAccess();
  const { user } = useAuth();
  const [subscription, setSubscription] = React.useState(null);
  const [error, setError] = React.useState("");

  const isOwner = access?.roleCode === "owner";

  React.useEffect(() => {
    let alive = true;
    api("/billing/subscription")
      .then((data) => {
        if (alive) setSubscription(data || {});
      })
      .catch((err) => {
        if (alive) setError(err?.message || "");
      });
    return () => {
      alive = false;
    };
  }, []);

  const rows = subscription ? planContextRows(subscription, t, lang) : null;
  const fiscal = useRegistryAutosave(["organization.fiscal_year_start_month"]);
  const fiscalMonth = Number(fiscal.values["organization.fiscal_year_start_month"] ?? 1);

  return (
    <SettingsShell title={t("rd.billing.title")} subtitle={t("rd.billing.desc")}>
      {error && <SettingsNotice tone="error">{error}</SettingsNotice>}

      <SectionRail title={t("rd.billing.plan.title")} desc={t("rd.adv.billingPlanDesc")}>
        <div data-testid="rd-billing-plan" className="px-4 py-3">
          {rows === null ? (
            <p className="py-2 text-[13px] text-muted-foreground">{t("settings.data.loading")}</p>
          ) : (
            <>
              <div className="flex flex-wrap items-baseline gap-x-3 gap-y-1 pb-2">
                <span className="text-[22px] font-bold leading-8" data-testid="rd-billing-plan-name">{rows[0].value}</span>
                <span className="text-[14px] font-semibold text-primary">{rows[1].value}</span>
                <span className="rounded-full bg-muted px-2.5 py-0.5 text-[12px] font-medium">{rows[2].value}</span>
              </div>
              {rows.slice(3).map((row, index) => (
                <div
                  key={row.label}
                  data-testid={index === rows.length - 4 ? "rd-billing-renewal" : undefined}
                  className="grid items-center gap-x-6 border-t border-border py-2 min-h-[46px] sm:grid-cols-[minmax(180px,300px)_auto] sm:justify-start"
                >
                  <span className="text-[14px] font-medium">{row.label}</span>
                  <span className="text-[13px] text-muted-foreground">{row.value}</span>
                </div>
              ))}
            </>
          )}
        </div>
        <div data-testid="rd-billing-payment" className="border-t border-border px-4 py-3">
          <p className="text-[13px] font-medium">{t("rd.billing.payment.title")}</p>
          <p className="mt-0.5 text-[12.5px] leading-relaxed text-muted-foreground">
            {t("rd.billing.payment.desc")}
          </p>
        </div>
      </SectionRail>

      <FoldedSection title={t("rd.adv.billingRenewalTitle")} desc={t("rd.adv.billingRenewalDesc")}>
        <ApprovalPolicySection
          testId="rd-billing-policies"
          fields={[
            { key: "billing.auto_renew", type: "bool", default: false, label: t("rd.adv.billingAutoRenew"), desc: t("rd.adv.billingAutoRenewDesc") },
            { key: "billing.notify_before_renewal_days", type: "number", default: 7, min: 0, max: 30, unit: t("rd.adv.unitDays"), label: t("rd.adv.billingNotify"), desc: t("rd.adv.billingNotifyDesc") },
          ]}
        />
      </FoldedSection>

      <SectionRail title={t("rd.adv.fiscalTitle")} desc={t("rd.adv.fiscalDesc")}>
        <div className="grid items-center gap-x-6 gap-y-1 px-4 py-2 min-h-[46px] sm:grid-cols-[minmax(180px,300px)_minmax(0,420px)] sm:justify-start">
          <label htmlFor="rd-fiscal-month" className="text-[14px] font-medium">{t("rd.adv.fiscalStart")}</label>
          <select
            id="rd-fiscal-month"
            data-testid="rd-fiscal-month"
            value={String(fiscalMonth)}
            disabled={fiscal.loading || Boolean(fiscal.savingKey)}
            onChange={(e) => void fiscal.saveKey("organization.fiscal_year_start_month", Number(e.target.value)).catch(() => {})}
            className="h-9 rounded-lg border border-border bg-background px-3 text-[14px]"
          >
            {Array.from({ length: 12 }, (_, i) => (
              <option key={i + 1} value={String(i + 1)}>{monthName(i, lang)}</option>
            ))}
          </select>
        </div>
        {fiscal.error && <SettingsNotice tone="error" className="mx-4 mb-3">{fiscal.error}</SettingsNotice>}
      </SectionRail>

      <SectionRail title={t("rd.billing.invoices.title")} desc={t("rd.adv.billingInvoicesDesc")}>
        <div data-testid="rd-billing-invoices" className="px-4 py-2">
          <InvoicesPanel plain />
        </div>
      </SectionRail>

      <FoldedSection title={t("rd.billing.planChange.title")} desc={t("rd.adv.billingPlanChangeDesc")}>
        <div className="px-4 py-3">
          <p className="mb-3 rounded-lg bg-amber-50 px-3 py-2 text-[12.5px] leading-relaxed text-amber-900">
            {t("rd.billing.planChange.honesty")}
          </p>
          {isOwner ? (
            <div data-testid="rd-billing-plan-change">
              <PlanChangeRequest
                planName={subscription?.plan?.name || subscription?.plan_name}
                user={user}
              />
            </div>
          ) : (
            <p className="py-2 text-[13px] text-muted-foreground">{t("rd.billing.planChange.ownerOnly")}</p>
          )}
        </div>
      </FoldedSection>
    </SettingsShell>
  );
}

export default AdvancedBillingSettings;
