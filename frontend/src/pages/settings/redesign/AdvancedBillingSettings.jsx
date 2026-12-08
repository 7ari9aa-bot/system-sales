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
import { useT } from "@/lib/i18n";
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

  const rows = subscription ? planContextRows(subscription, t, "ar") : null;

  return (
    <SettingsShell title={t("rd.billing.title")} subtitle={t("rd.billing.desc")}>
      {error && <SettingsNotice tone="error">{error}</SettingsNotice>}

      <div className="rs-settings-columns">
      <section>
      <div className="mb-1 text-[13px] font-semibold">{t("rd.billing.plan.title")}</div>
      <div data-testid="rd-billing-plan" className="border-b border-border">
        {rows === null ? (
          <p className="py-4 text-[13px] text-muted-foreground">{t("settings.data.loading")}</p>
        ) : (
          rows.map((row, index) => (
            <div
              key={row.label}
              data-testid={index === rows.length - 1 ? "rd-billing-renewal" : undefined}
              className={`flex items-baseline justify-between gap-3 py-2 ${index < rows.length - 1 ? "border-b border-border" : ""}`}
            >
              <span className="text-[13.5px]">{row.label}</span>
              <span className="text-right text-[13px] text-muted-foreground">{row.value}</span>
            </div>
          ))
        )}
      </div>

      <div data-testid="rd-billing-payment" className="mt-3 rounded-lg bg-muted/50 px-3 py-2.5">
        <p className="text-[13px] font-medium">{t("rd.billing.payment.title")}</p>
        <p className="mt-0.5 text-[12px] leading-relaxed text-muted-foreground">
          {t("rd.billing.payment.desc")}
        </p>
      </div>
      </section>

      <section>
      <div className="mb-1 text-[13px] font-semibold">{t("rd.billing.invoices.title")}</div>
      <div data-testid="rd-billing-invoices">
        <InvoicesPanel />
      </div>
      </section>

      <section>
      <div className="mb-1 text-[13px] font-semibold">{t("rd.billing.planChange.title")}</div>
      <p className="mb-3 rounded-lg bg-amber-50 px-3 py-2 text-[12px] leading-relaxed text-amber-900">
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
      </section>
      </div>
    </SettingsShell>
  );
}

export default AdvancedBillingSettings;
