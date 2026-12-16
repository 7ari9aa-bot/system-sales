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

export function AdvancedBillingSettings({ embedded = false } = {}) {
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

  const body = (
    <>
      {error && <SettingsNotice tone="error">{error}</SettingsNotice>}

      <SectionRail title={t("rd.billing.plan.title")} desc={t("rd.adv.billingPlanDesc")}>
        <div data-testid="rd-billing-plan">
          {rows === null ? (
            <p className="py-2 text-[13px] text-muted-foreground">{error ? t("rd.billing.loadError", "تعذّر تحميل بيانات الخطة.") : t("settings.data.loading")}</p>
          ) : (
            <>
              <div className="rs-row">
                <span className="rs-row-label">
                  <span className="rs-row-label-text" data-testid="rd-billing-plan-name">{rows[0].value}</span>
                  <span className="rs-row-helper">{rows[2].label}</span>
                </span>
                <span className="rs-pill rs-pill-grey">{rows[2].value}</span>
                <span className="text-[16px] font-bold">{rows[1].value}</span>
              </div>
              {rows.slice(3).map((row, index) => (
                <div
                  key={row.label}
                  data-testid={index === rows.length - 4 ? "rd-billing-renewal" : undefined}
                  className="rs-row"
                >
                  <span className="rs-row-label"><span className="rs-row-label-text">{row.label}</span></span>
                  <span className="text-[13px] text-muted-foreground">{row.value}</span>
                </div>
              ))}
            </>
          )}
        </div>
        <div data-testid="rd-billing-payment" className="rs-card-foot" style={{ flexDirection: "column", alignItems: "flex-start", gap: 2 }}>
          <p className="text-[13px] font-medium">{t("rd.billing.payment.title")}</p>
          <p className="mt-0.5 text-[12.5px] leading-relaxed text-muted-foreground">
            {t("rd.billing.payment.desc")}
          </p>
        </div>
        <div className="rs-card-foot">
          <a href="/settings/plan?tab=compare" className="rs-btn rs-btn-primary">{t("billing.upgrade", "ترقية الخطة")}</a>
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


      <SectionRail title={t("rd.billing.invoices.title")} desc={t("rd.adv.billingInvoicesDesc")}>
        <div data-testid="rd-billing-invoices" className="rs-card-pad">
          <InvoicesPanel plain />
        </div>
      </SectionRail>

      <FoldedSection id="billing-plan-change" title={t("rd.billing.planChange.title")} desc={t("rd.adv.billingPlanChangeDesc")}>
        <div className="rs-card-pad">
          <p className="mb-3 rounded-lg bg-[var(--st-warning-soft)] px-3 py-2 text-[12.5px] leading-relaxed text-amber-900">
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
    </>
  );
  if (embedded) return body;
  return (
    <SettingsShell title={t("rd.billing.title")} subtitle={t("rd.billing.desc")}>{body}</SettingsShell>
  );
}

export default AdvancedBillingSettings;
