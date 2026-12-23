/**
 * Advanced — plan & billing (الخطة والفوترة), owner-only.
 *
 * One function, one page (HAMED 2026-12-16): this address is the current
 * plan only; invoices and renewal policies have their own pages under
 * /settings/plan/*, and the plan-change request lives once,
 * on /settings/plan?tab=compare (it creates a SALES LEAD — there is NO
 * plan-change, cancel or payment endpoint). The invoices list has NO
 * download button — there is no download URL or endpoint
 * (GET /billing/invoices returns rows only).
 */
import React from "react";
import { useI18n, useT } from "@/lib/i18n";
import { api } from "@/lib/api";
import SettingsShell from "@/components/settings/SettingsShell";
import { Notice, PageState, StatusBadge } from "@/components/ds";
import "@/components/ds/ds.css";
import { InvoicesPanel, currentPlanPriceLabel, renewalValue } from "@/components/settings/BillingPanels";
import { formatDay } from "@/components/settings/ui/humanize";
import { planNameFor } from "@/lib/planCatalogue";
import { SectionRail } from "@/components/settings/redesign/SettingsPrimitives";
import SettingsSubNav, { useLegacyHashRedirect } from "@/components/settings/redesign/SettingsSubNav";
import { Link } from "react-router-dom";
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
      // Guarded: the legacy USD plan row never renders as a price.
      value: currentPlanPriceLabel(plan, t, lang),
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

export const BILLING_PAGES = [
  { page: "billing", to: "/settings/plan", labelKey: "rd.billing.nav.billing", fallback: "الخطة الحالية" },
  { page: "invoices", to: "/settings/plan", labelKey: "rd.billing.invoices.title", fallback: "فواتير الاشتراك" },
  { page: "renewal", to: "/settings/plan", labelKey: "rd.adv.billingRenewalTitle", fallback: "سياسات التجديد" },
  { page: "plans", to: "/settings/plan?tab=compare", labelKey: "plans.nav.plans", fallback: "الخطط" },
];

const BILLING_LEGACY_HASHES = {
  // The plan-change form's one home is now /settings/plan?tab=compare.
  "#billing-plan-change": "/settings/plan?tab=compare",
};

export function AdvancedBillingSettings({ page = "billing", embedded = false } = {}) {
  useLegacyHashRedirect(page === "billing" ? BILLING_LEGACY_HASHES : null);
  const t = useT();
  const { lang } = useI18n();
  const [subscription, setSubscription] = React.useState(null);
  const [error, setError] = React.useState("");
  const [reloadKey, setReloadKey] = React.useState(0);

  // Invoices and renewal are independent pages: they neither fetch the
  // subscription nor inherit its error banner.
  React.useEffect(() => {
    if (page !== "billing") return undefined;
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
  }, [page, reloadKey]);

  const rows = subscription ? planContextRows(subscription, t, lang) : null;

  const current = BILLING_PAGES.find((item) => item.page === page) || BILLING_PAGES[0];
  const body = (
    <>
      {current.page === "billing" && error && (
        <Notice
          tone="danger"
          action={{ label: t("common.retry"), onClick: () => setReloadKey((n) => n + 1) }}
        >
          {t("rd.billing.loadError", "تعذّر تحميل بيانات الخطة.")}
        </Notice>
      )}

      {current.page === "billing" && (
      <SectionRail title={t("rd.billing.plan.title")} desc={t("rd.adv.billingPlanDesc")}>
        <div data-testid="rd-billing-plan">
          {rows === null ? (
            error ? null : <PageState kind="loading" title={t("settings.data.loading")} />
          ) : (
            <>
              <div className="rs-row">
                <span className="rs-row-label">
                  <span className="rs-row-label-text" data-testid="rd-billing-plan-name">{rows[0].value}</span>
                  <span className="rs-row-helper">{rows[2].label}</span>
                </span>
                <StatusBadge tone={subscription?.status === "active" ? "success" : subscription?.status === "trialing" ? "warning" : subscription?.status === "past_due" ? "danger" : "neutral"}>{rows[2].value}</StatusBadge>
                <span className="text-[16px] font-bold tabular-nums"><bdi>{rows[1].value}</bdi></span>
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
          <Link to="/settings/plan?tab=compare" className="ds-btn ds-btn--primary">{t("billing.upgrade", "ترقية الخطة")}</Link>
          <Link to="/settings/plan?tab=compare" className="ds-btn ds-btn--secondary">{t("rd.billing.planChange.title")}</Link>
        </div>
      </SectionRail>
      )}

      {current.page === "renewal" && (
      <SectionRail title={t("rd.adv.billingRenewalTitle")} desc={t("rd.adv.billingRenewalDesc")}>
        <ApprovalPolicySection
          testId="rd-billing-policies"
          fields={[
            { key: "billing.auto_renew", type: "bool", default: false, label: t("rd.adv.billingAutoRenew"), desc: t("rd.adv.billingAutoRenewDesc") },
            { key: "billing.notify_before_renewal_days", type: "number", default: 7, min: 0, max: 30, unit: t("rd.adv.unitDays"), label: t("rd.adv.billingNotify"), desc: t("rd.adv.billingNotifyDesc") },
          ]}
        />
      </SectionRail>
      )}

      {current.page === "invoices" && (
      <SectionRail title={t("rd.billing.invoices.title")} desc={t("rd.adv.billingInvoicesDesc")}>
        <div data-testid="rd-billing-invoices" className="rs-card-pad">
          <InvoicesPanel plain />
        </div>
      </SectionRail>
      )}

    </>
  );
  if (embedded) return body;
  return (
    <SettingsShell
      title={current.page === "billing" ? t("rd.billing.title") : t(current.labelKey, current.fallback)}
      subtitle={
        current.page === "invoices"
          ? t("rd.adv.billingInvoicesDesc")
          : current.page === "renewal"
            ? t("rd.adv.billingRenewalDesc")
            : t("rd.billing.desc")
      }
    >
      <SettingsSubNav
        current={current.to}
        items={BILLING_PAGES.map((item) => ({ to: item.to, label: t(item.labelKey, item.fallback) }))}
      />
      {body}
    </SettingsShell>
  );
}

export default AdvancedBillingSettings;
