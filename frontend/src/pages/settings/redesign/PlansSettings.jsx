/**
 * Plans page inside the dashboard (الخطط) — HAMED 2026-12-09: there was no
 * plans page in the dashboard at all, only a current-plan context block.
 *
 * Real data only: GET /billing/subscription (current plan/status/period)
 * + GET /public/markets/{country} via fetchPlanCatalogue (prices, channel
 * entitlements, limits — the same catalogue signup and pricing render).
 * Nothing price-like is hardcoded; a failed catalogue load says so with a
 * retry instead of inventing numbers.
 *
 * Honest upgrade path: a plan the backend reports sellable online
 * (subscription.payment.sellable_plan_codes — Polar configured AND the
 * plan mapped to a Polar product) gets a real checkout button that
 * redirects to Polar's hosted checkout; every other plan keeps the
 * sales-lead request (PlanChangeRequest, POST /public/contact-leads) and
 * the page says so — never a fake "upgrade now" that silently does
 * nothing. Each plan has its own colour (HAMED), the current plan is
 * marked, and locked channels carry a lock.
 */
import React from "react";
import { Check, Lock } from "lucide-react";
import { Link, useNavigate, useSearchParams } from "react-router-dom";
import SettingsSubNav, { useLegacyHashRedirect } from "@/components/settings/redesign/SettingsSubNav";
import { useI18n, useT } from "@/lib/i18n";
import { api } from "@/lib/api";
import { useAuth } from "@/lib/AuthContext";
import SettingsShell from "@/components/settings/SettingsShell";
import { DsButton, Notice, PageState } from "@/components/ds";
import "@/components/ds/ds.css";
import { useSettingsAccess } from "@/components/settings/SettingsAccessContext";
import { activeTenant } from "@/lib/activeTenant";
import { PlanChangeRequest } from "@/components/settings/BillingPanels";
import { formatDay } from "@/components/settings/ui/humanize";
import {
  fetchPlanCatalogue,
  planDisplayName,
  planLimitBullets,
  planPriceLabel,
} from "@/lib/planCatalogue";

/** Per-plan accent (HAMED: each plan its own colour), expressed in ds
 *  semantic tokens so light/dark and the teal identity hold: neutral /
 *  teal action / info / warning / ink. The plan name is always text —
 *  colour is accent only, never the sole distinction. */
export const PLAN_COLORS = {
  starter: "var(--ds-ink-muted)",
  basic: "var(--ds-action)",
  pro: "var(--ds-info)",
  business: "var(--ds-warning)",
  enterprise: "var(--ds-ink)",
};

export const CHANNEL_CODES = ["whatsapp", "messenger", "instagram", "facebook", "telegram", "webchat"];

export function channelIncluded(plan, channel) {
  const channels = plan?.features?.channels;
  if (channels === "*") return true;
  return Array.isArray(channels) && channels.includes(channel);
}

/** A plan is buyable online only when the backend says so (provider
 * configured AND plan mapped to a provider product). Anything else keeps
 * the contact-sales request — never a checkout button that cannot finish. */
export function planSellableOnline(subscription, planCode) {
  const codes = subscription?.payment?.sellable_plan_codes;
  return Array.isArray(codes) && codes.includes(planCode);
}

/** First (cheapest) plan in catalogue order that unlocks a channel. */
export function firstPlanForChannel(plans, channel) {
  return (plans || []).find((plan) => channelIncluded(plan, channel)) || null;
}

export const PLAN_PAGES = [
  { page: "plans", to: "/settings/plan?tab=compare", labelKey: "plans.nav.plans", fallback: "الخطط" },
  { page: "compare", to: "/settings/plan?tab=compare", labelKey: "plans.nav.compare", fallback: "مقارنة الخطط" },
  { page: "request", to: "/settings/plan?tab=compare", labelKey: "plans.nav.request", fallback: "طلب تغيير الخطة" },
];

const PLANS_LEGACY_HASHES = {
  "#plans-request": "/settings/plan?tab=compare",
};

export function PlansSettings({ page = "plans", embedded = false } = {}) {
  useLegacyHashRedirect(page === "plans" ? PLANS_LEGACY_HASHES : null);
  const navigate = useNavigate();
  const [searchParams] = useSearchParams();
  const t = useT();
  const { lang } = useI18n();
  const { user } = useAuth();
  const { access } = useSettingsAccess();
  const [subscription, setSubscription] = React.useState(null);
  const [plans, setPlans] = React.useState(null);
  const [error, setError] = React.useState("");
  const [reloadKey, setReloadKey] = React.useState(0);
  const [checkoutBusy, setCheckoutBusy] = React.useState("");
  const [checkoutError, setCheckoutError] = React.useState("");

  const country = activeTenant(user)?.currency === "SAR" ? "SA" : "EG";
  const isOwner = access?.roleCode === "owner";

  React.useEffect(() => {
    let alive = true;
    setError("");
    Promise.all([
      api("/billing/subscription").catch(() => ({})),
      fetchPlanCatalogue(country),
    ])
      .then(([sub, catalogue]) => {
        if (!alive) return;
        setSubscription(sub || {});
        setPlans(catalogue);
      })
      .catch((err) => alive && setError(err?.message || "load failed"));
    return () => {
      alive = false;
    };
  }, [country, reloadKey]);

  const currentCode = subscription?.plan?.code || null;
  const currentIndex = plans ? plans.findIndex((p) => p.code === currentCode) : -1;

  function requestPlan(plan) {
    navigate(`/settings/plan?tab=compare&plan=${encodeURIComponent(plan.code)}`);
  }

  // Plans buyable online right now, per the backend. Empty = no checkout
  // path configured; the request flow below stays the honest route.
  const hasOnlineSubscription = Boolean(subscription?.provider);

  async function startCheckout(plan) {
    setCheckoutBusy(plan.code);
    setCheckoutError("");
    try {
      const session = await api("/billing/checkout", {
        method: "POST",
        body: { plan_code: plan.code },
      });
      if (session?.url) {
        window.location.assign(session.url);
        return;
      }
      throw new Error("no checkout url");
    } catch {
      setCheckoutBusy("");
      setCheckoutError(t("plans.checkoutError"));
    }
  }

  async function openPortal() {
    setCheckoutBusy("portal");
    setCheckoutError("");
    try {
      const session = await api("/billing/portal", { method: "POST", body: {} });
      if (session?.url) {
        window.location.assign(session.url);
        return;
      }
      throw new Error("no portal url");
    } catch {
      setCheckoutBusy("");
      setCheckoutError(t("plans.checkoutError"));
    }
  }
  // ?plan=<code> arrives from plan cards (request page prefill) and from
  // plan-gate links (plans page: the required plan's card is marked, so
  // a locked-channel click shows exactly which plan opens it). An
  // unknown code is ignored, never echoed into the request form.
  const requestedCode = searchParams.get("plan") || "";
  const requestedPlanRow = plans?.find((plan) => plan.code === requestedCode) || null;
  const requestedPlan = requestedPlanRow?.name || "";

  const current = PLAN_PAGES.find((item) => item.page === page) || PLAN_PAGES[0];
  const body = (
    <>
      {error && (
        <Notice
          tone="danger"
          action={{ label: t("plans.retry"), onClick: () => setReloadKey((n) => n + 1) }}
        >
          {t("plans.loadError")}
        </Notice>
      )}
      {!plans && !error && current.page !== "request" && (
        <PageState kind="loading" title={t("settings.data.loading")} />
      )}
      {plans && plans.length === 0 && current.page !== "request" && (
        <PageState
          kind="empty-first"
          title={t("plans.empty")}
          action={{ label: t("plans.retry"), onClick: () => setReloadKey((n) => n + 1) }}
        />
      )}
      {(plans || current.page === "request") && (
        <>
          {current.page === "plans" && subscription?.status && subscription.status !== "none" && (
            <div data-testid="plans-current" className="flex flex-wrap items-center gap-x-3 gap-y-1 rounded-[var(--ds-radius-lg)] border border-[var(--ds-line)] bg-[var(--ds-surface)] px-3 py-2 text-[13px]">
              <span
                aria-hidden
                className="inline-block h-2.5 w-2.5 rounded-full"
                style={{ background: PLAN_COLORS[currentCode] || PLAN_COLORS.starter }}
              />
              <span className="font-semibold">
                {t("plans.current")}: {currentCode ? planDisplayName(currentCode, lang) : "—"}
              </span>
              <span className="text-muted-foreground">
                {t(`settings.billing.plan.statuses.${subscription.status}`, subscription.status)}
                {subscription.current_period_end ? (
                  <>
                    {" · "}
                    {subscription.status === "trialing" ? t("settings.billing.plan.trialEnds") : t("settings.billing.plan.renews")}
                    {": "}
                    <bdi>{formatDay(subscription.current_period_end, lang)}</bdi>
                  </>
                ) : null}
                {subscription.cancel_at_period_end ? (
                  <>{" · "}{t("plans.cancelAtPeriodEnd")}</>
                ) : null}
              </span>
              {isOwner && hasOnlineSubscription && (
                <DsButton
                  variant="secondary"
                  size="sm"
                  onClick={openPortal}
                  loading={checkoutBusy === "portal"}
                  className="ms-auto"
                >
                  {t("plans.manageBilling")}
                </DsButton>
              )}
            </div>
          )}
          {checkoutError && (
            <Notice tone="danger">{checkoutError}</Notice>
          )}

          {current.page === "plans" && (
          <div data-testid="plans-grid" className="grid gap-5 sm:grid-cols-2 xl:grid-cols-5">
            {plans.map((plan, index) => {
              const color = PLAN_COLORS[plan.code] || PLAN_COLORS.starter;
              const isCurrent = plan.code === currentCode;
              const isRequested = plan.code === requestedCode && !isCurrent;
              const isUpgrade = currentIndex >= 0 && index > currentIndex;
              return (
                <section
                  key={plan.code}
                  data-testid={`plan-card-${plan.code}`}
                  data-requested={isRequested || undefined}
                  className="flex flex-col rounded-[var(--ds-radius-lg)] border border-[var(--ds-line)] bg-[var(--ds-surface)]"
                  style={{
                    borderTop: `4px solid ${color}`,
                    ...(isRequested ? { outline: `2px solid ${color}`, outlineOffset: 2 } : null),
                  }}
                >
                  <div className="flex items-center gap-3 px-3 pt-3">
                    <span aria-hidden className="inline-block h-2.5 w-2.5 rounded-full" style={{ background: color }} />
                    <h2 className="text-[15px] font-bold">{planDisplayName(plan.code, lang)}</h2>
                    {isCurrent && (
                      <span className="ms-auto rounded-full px-2 py-0.5 text-[12px] font-semibold" style={{ background: color, color: "var(--ds-surface)" }}>
                        {t("plans.currentBadge")}
                      </span>
                    )}
                    {isRequested && (
                      <span className="ms-auto rounded-full px-2 py-0.5 text-[12px] font-semibold" style={{ background: color, color: "var(--ds-surface)" }}>
                        {t("plans.requiredBadge", "الخطة المطلوبة")}
                      </span>
                    )}
                  </div>
                  <p className="px-3 pt-1 text-[12px] leading-relaxed text-muted-foreground">
                    {lang === "en" ? plan.description_en : plan.description_ar}
                  </p>
                  <p className="px-3 pt-2 text-[17px] font-bold tabular-nums" style={{ color }}>
                    <bdi>{planPriceLabel(plan, { locale: lang, country })}</bdi>
                  </p>
                  <ul className="flex-1 space-y-1 px-3 py-2 text-[12.5px]">
                    {planLimitBullets(plan.features, lang).map((bullet) => (
                      <li key={bullet} className="flex gap-3">
                        <Check className="mt-0.5 h-3.5 w-3.5 shrink-0" style={{ color }} />
                        <span>{bullet}</span>
                      </li>
                    ))}
                    {CHANNEL_CODES.filter((ch) => !channelIncluded(plan, ch)).map((ch) => (
                      <li key={ch} className="flex gap-3 text-muted-foreground">
                        <Lock className="mt-0.5 h-3.5 w-3.5 shrink-0" />
                        <span>{t(`plans.channel.${ch}`)}</span>
                      </li>
                    ))}
                  </ul>
                  <div className="px-3 pb-3">
                    {isCurrent ? (
                      <DsButton variant="secondary" disabled className="w-full">
                        {t("plans.thisIsYours")}
                      </DsButton>
                    ) : isOwner && planSellableOnline(subscription, plan.code) ? (
                      <DsButton
                        onClick={() => startCheckout(plan)}
                        loading={checkoutBusy === plan.code}
                        className="w-full"
                      >
                        {t("plans.subscribeNow")}
                      </DsButton>
                    ) : (
                      <DsButton onClick={() => requestPlan(plan)} className="w-full">
                        {plan.custom_price
                          ? t("plans.contactSales")
                          : isUpgrade
                            ? t("plans.requestUpgrade")
                            : t("plans.requestChange")}
                      </DsButton>
                    )}
                  </div>
                </section>
              );
            })}
          </div>

          )}
          {current.page === "compare" && (
          <div className="overflow-x-auto rounded-[var(--ds-radius-lg)] border border-[var(--ds-line)] bg-[var(--ds-surface)]">
            <table data-testid="plans-matrix" className="w-full border-collapse text-[12.5px]">
              <thead>
                <tr className="bg-[var(--ds-surface-subtle)]">
                  <th scope="col" className="border-b border-[var(--ds-line)] px-3 py-2 text-start font-semibold">{t("plans.matrix.feature")}</th>
                  {plans.map((plan) => (
                    <th key={plan.code} scope="col" className="border-b border-s border-[var(--ds-line)] px-2 py-2 text-center font-semibold">
                      <span aria-hidden className="me-1 inline-block h-2 w-2 rounded-full" style={{ background: PLAN_COLORS[plan.code] }} />
                      {planDisplayName(plan.code, lang)}
                    </th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {CHANNEL_CODES.map((channel) => (
                  <tr key={channel}>
                    <th scope="row" className="border-b border-[var(--ds-line)] px-3 py-1.5 text-start font-normal">{t(`plans.channel.${channel}`)}</th>
                    {plans.map((plan) => (
                      <td key={plan.code} className="border-b border-s border-[var(--ds-line)] px-2 py-1.5 text-center">
                        {channelIncluded(plan, channel) ? (
                          <Check className="mx-auto h-4 w-4" style={{ color: PLAN_COLORS[plan.code] }} role="img" aria-label={t("plans.included")} />
                        ) : (
                          <Lock className="mx-auto h-3.5 w-3.5 text-muted-foreground" role="img" aria-label={t("plans.locked")} />
                        )}
                      </td>
                    ))}
                  </tr>
                ))}
                {[
                  ["max_users", t("plans.matrix.users")],
                  ["ai_agents", t("plans.matrix.aiAgents")],
                ].map(([key, label]) => (
                  <tr key={key}>
                    <th scope="row" className="border-b border-[var(--ds-line)] px-3 py-1.5 text-start font-normal">{label}</th>
                    {plans.map((plan) => (
                      <td key={plan.code} className="border-b border-s border-[var(--ds-line)] px-2 py-1.5 text-center tabular-nums">
                        {plan.features?.[key] == null ? t("plans.unlimited") : plan.features[key]}
                      </td>
                    ))}
                  </tr>
                ))}
              </tbody>
            </table>
          </div>

          )}
          {current.page === "compare" && (
            <p className="text-[12px] leading-relaxed text-muted-foreground">{t("plans.metaFeesNote")}</p>
          )}
          {current.page === "plans" && (
            <p className="text-[13px] text-muted-foreground">
              {t("plans.compareHint", "لمقارنة القنوات والحدود بين الخطط، افتح")}{" "}
              <Link to="/settings/plan?tab=compare" className="font-medium text-primary hover:underline">
                {t("plans.nav.compare", "مقارنة الخطط")}
              </Link>
              .
            </p>
          )}

          {current.page === "request" && (
          <section id="plans-request" className="rounded-[var(--ds-radius-lg)] border border-[var(--ds-line)] bg-[var(--ds-surface)] px-3 py-3">
            <p className="rounded-[var(--ds-radius-md)] bg-[var(--ds-warning-soft)] px-3 py-2 text-[12.5px] leading-relaxed text-[var(--ds-ink)]">
              {t("plans.honesty")}
            </p>
            {isOwner ? (
              <PlanChangeRequest
                planName={subscription?.plan?.name || null}
                user={user}
                initialRequestedPlan={requestedPlan}
              />
            ) : (
              <p className="py-2 text-[13px] text-muted-foreground">{t("rd.billing.planChange.ownerOnly")}</p>
            )}
          </section>
          )}
        </>
      )}
    </>
  );
  if (embedded) return body;
  return (
    <SettingsShell
      title={t(current.labelKey, current.fallback)}
      subtitle={
        current.page === "compare"
          ? t("plans.compareDesc", "القنوات والحدود في كل خطة، في جدول واحد.")
          : current.page === "request"
            ? t("plans.requestDesc", "اطلب ترقية خطتك أو تغييرها أو إلغاءها من فريق المبيعات.")
            : t("plans.desc")
      }
    >
      <SettingsSubNav
        current={current.to}
        items={PLAN_PAGES.map((item) => ({ to: item.to, label: t(item.labelKey, item.fallback) }))}
      />
      {body}
    </SettingsShell>
  );
}

export default PlansSettings;
