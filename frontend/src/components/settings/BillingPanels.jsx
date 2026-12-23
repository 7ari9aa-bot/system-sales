/** Section 19 — Plan & billing, over the billing module's own rows.
 *
 * The rule this section is built to: a page shows a number only if the server produced it,
 * and a page offers a control only if something reads it. That is why "payment methods" and
 * "renewal and upgrade" are notes rather than buttons — there is no stored payment
 * instrument and no checkout path until a payment provider is configured, and a dead button
 * is worse than an honest paragraph.
 *
 * What IS real:
 * - `GET /billing/subscription` now carries its plan (code, name, price, currency, interval)
 *   and the period bounds, because "which plan am I on" has to have one answer.
 * - `GET /billing/usage/summary` reports the same numbers the entitlement gate refuses on.
 * - `GET /billing/invoices` lists the tenant's invoices, frozen period snapshots included.
 * - `billing.auto_renew` and `billing.notify_before_renewal_days` are
 *   registry keys the trial-expiry service reads, and their home is `billing/current-plan`.
 *   The currency the service quotes is `tenants.currency` — there is no `billing.currency`
 *   key any more (Phase 2 removed it: a second currency that drifted from the trading
 *   currency every money reader uses).
 * - There is no payment path yet, so a plan change / cancel / payment-method request is a
 *   `contact_sales` lead on the `billing` topic (`POST /public/contact-leads`), triaged by
 *   the team — an honest request form, never a fake checkout. Owner-only: the
 *   `billing_manager` role does not exist yet (Phase 3 creates it).
 */
import React from "react";
import { Link } from "react-router-dom";
import { useI18n, useT } from "@/lib/i18n";
import { api, publicApi } from "@/lib/api";
import { useAuth } from "@/lib/AuthContext";
import { SettingCard } from "@/components/settings/SettingsShell";
import { useSettingsAccess } from "@/components/settings/SettingsAccessContext";
import Turnstile, { turnstileEnabled } from "@/components/Turnstile";
import { DsButton, Notice, PageState, StatusBadge } from "@/components/ds";
import "@/components/ds/ds.css";
import { formatDay, formatMoney, humanizeValue } from "@/components/settings/ui/humanize";
import { planDisplayName, planNameFor } from "@/lib/planCatalogue";
import { Field, SettingsTextInput, SettingsTextarea } from "@/components/settings/ui";

function useJson(path) {
  const [state, setState] = React.useState({ loading: true, data: null, error: "" });
  const [reloadKey, setReloadKey] = React.useState(0);
  React.useEffect(() => {
    let alive = true;
    setState((cur) => ({ ...cur, loading: true, error: "" }));
    api(path)
      .then((data) => alive && setState({ loading: false, data, error: "" }))
      .catch((e) => alive && setState({ loading: false, data: null, error: e?.message || "load failed" }));
    return () => {
      alive = false;
    };
  }, [path, reloadKey]);
  return { ...state, retry: () => setReloadKey((n) => n + 1) };
}

/**
 * The current plan's price, display-guarded. GET /billing/subscription
 * still carries the legacy plan row, whose price/currency in production
 * is the old USD 10/25/49 — the same defect the markets catalogue fix
 * removes server-side. A USD row is never a price this shop pays (plans
 * are priced per country in EGP/SAR/…), so it renders as "—" rather
 * than a wrong number; the compare tab's catalogue is the price source.
 * No price is ever invented here. Pure, tested.
 */
export function currentPlanPriceLabel(plan, t, lang) {
  if (!plan) return "—";
  const price = Number(plan.price);
  if (!Number.isFinite(price)) return "—";
  if (price === 0) return t("rd.billing.free");
  const currency = String(plan.currency || "").trim().toUpperCase();
  if (!currency || currency === "USD") return "—";
  return `${formatMoney(plan.price, currency, lang)} / ${plan.interval === "year" ? t("settings.billing.plan.year") : t("settings.billing.plan.month")}`;
}

function Frame({ title, desc, state, children, testId, plain }) {
  const t = useT();
  return (
    <SettingCard title={plain ? undefined : title} desc={plain ? undefined : desc} plain={plain}>
      {state.loading && !state.data ? (
        <PageState kind="loading" title={t("settings.data.loading")} />
      ) : state.error && !state.data ? (
        <Notice
          tone="danger"
          action={{ label: t("common.retry"), onClick: state.retry }}
        >
          {t("settings.data.loadError")}
        </Notice>
      ) : (
        <div data-testid={testId}>{children}</div>
      )}
    </SettingCard>
  );
}

function Row({ label, value, last = false }) {
  return (
    <div
      className={
        last
          ? "grid items-center gap-x-6 py-2.5 sm:grid-cols-[minmax(180px,300px)_auto] sm:justify-start"
          : "grid items-center gap-x-6 border-b border-border py-2.5 sm:grid-cols-[minmax(180px,300px)_auto] sm:justify-start"
      }
    >
      <span className="text-[12.5px] text-muted-foreground">{label}</span>
      <span className="text-[13px] font-medium">{value}</span>
    </div>
  );
}

const STATUS_TONE = {
  active: "success",
  trialing: "warning",
  past_due: "danger",
  canceled: "neutral",
  expired: "neutral",
};

/**
 * The renewal row, by status AND by the auto-renew toggle — never by status
 * alone. A trial with auto-renew ON converts instead of locking (the registry
 * default is True, and the trial-expiry sweep honours it), so it reads
 * "auto-renews"; only a trial with the toggle OFF reads "trial ends — no
 * auto-charge". The old row said the latter for every trial, next to an ON
 * toggle, which is the contradiction the UX pass found.
 */
export function renewalValue({ status, autoRenew, t }) {
  if (status === "trialing") {
    return autoRenew
      ? t("settings.billing.plan.autoRenews")
      : t("settings.billing.plan.trialNoCharge");
  }
  // D17 (round 2): the dead cancel_at_period_end flag is gone — no route
  // ever wrote it, there is no cancel flow. A subscription whose status IS
  // canceled ends at period end; a live one follows the auto-renew toggle.
  if (status === "canceled") return t("settings.billing.plan.endsAtPeriodEnd");
  if (status === "active" && autoRenew) return t("settings.billing.plan.autoRenews");
  return "—";
}

/**
 * Metered-feature keys are code, not copy ("ai_agents 0/1" on an Arabic
 * screen is UX N8). The map lives here, not in the i18n dictionaries: the
 * dictionaries are the UX round's active files. An unknown key still shows
 * its key rather than a blank.
 */
const FEATURE_LABELS = {
  max_users: { ar: "المستخدمون (المقاعد)", en: "Users (seats)" },
  ai_agents: { ar: "وكلاء الذكاء الاصطناعي", en: "AI agents" },
  ai_tokens: { ar: "رموز الذكاء الاصطناعي", en: "AI tokens" },
  messages_outbound: { ar: "الرسائل الصادرة", en: "Outbound messages" },
  messages: { ar: "الرسائل", en: "Messages" },
  orders: { ar: "الطلبات", en: "Orders" },
};

export function featureLabel(feature, isAr) {
  const entry = FEATURE_LABELS[feature];
  if (!entry) return feature;
  return isAr ? entry.ar : entry.en;
}

/** Read-only near-limit signal from the same numbers the gate refuses on. */
export function usageTone({ used, limit, isUnlimited }) {
  if (isUnlimited || limit == null || limit <= 0) return null;
  const pct = (Number(used) || 0) / Number(limit) * 100;
  if (pct >= 100) return "at";
  if (pct >= 80) return "near";
  return null;
}

export const PLAN_CHANGE_REQUEST_TYPES = ["change_plan", "cancel", "add_payment_method"];
export const PLAN_CHANGE_PLANS = ["Starter", "Basic", "Pro", "Business", "Enterprise"];

/**
 * The body a plan-change / cancel / payment-method request sends to
 * `POST /public/contact-leads`: kind `contact_sales`, topic `billing`, and a
 * message that carries the current plan, the request, and the owner's note —
 * so admin triage (`GET /admin/contact-leads`) can act without asking what
 * the tenant is on. No checkout language anywhere: there is no payment path
 * to promise.
 */
export function buildPlanChangeLead({
  requestType,
  requestedPlan,
  currentPlan,
  message,
  email,
  name,
  locale,
}) {
  const lines = [`Current plan: ${currentPlan || "unknown"}`, `Request: ${requestType}`];
  if (requestType === "change_plan" && requestedPlan) {
    lines.push(`Requested plan: ${requestedPlan}`);
  }
  const note = (message || "").trim();
  if (note) lines.push("", note);
  return {
    kind: "contact_sales",
    topic: "billing",
    email: (email || "").trim(),
    name: (name || "").trim() || undefined,
    message: lines.join("\n"),
    locale: locale || undefined,
  };
}

export function SubscriptionPanel() {
  const t = useT();
  const { lang } = useI18n();
  const { user } = useAuth();
  const state = useJson("/billing/subscription");
  const body = state.data || {};
  const plan = body.plan;

  return (
    <Frame
      title={t("settings.billing.plan.title")}
      desc={t("settings.billing.plan.desc")}
      state={state}
      testId="subscription-panel"
    >
      {body.status === "none" || !body.status ? (
        <p className="text-[13px] text-muted-foreground">{t("settings.billing.plan.none")}</p>
      ) : (
        <>
          <Row
            label={t("settings.billing.plan.name")}
            value={plan ? planNameFor(plan, lang) : t("settings.billing.plan.unknown")}
          />
          <Row
            label={t("settings.billing.plan.price")}
            value={<bdi className="tabular-nums">{currentPlanPriceLabel(plan, t, lang)}</bdi>}
          />
          <Row
            label={t("settings.billing.plan.status")}
            value={
              <StatusBadge tone={STATUS_TONE[body.status] || "neutral"}>
                {t(`settings.billing.plan.statuses.${body.status}`, body.status)}
              </StatusBadge>
            }
          />
          <Row
            label={
              body.status === "trialing"
                ? t("settings.billing.plan.trialEnds")
                : t("settings.billing.plan.renews")
            }
            value={body.current_period_end ? formatDay(body.current_period_end, lang) : "—"}
          />
          {/* The renewal row is by status, not by a cancel flag: trials
              never auto-renew (an expired trial locks the tenant), so
              a trial says so plainly; a live plan auto-renews only when the
              tenant explicitly opted into billing.auto_renew — no stored
              choice reads as off, which is the same rule the trial-expiry
              sweep enforces, so the toggle below and this row can never
              disagree about whether renewal is on. A canceled plan ends at
              period end (D17: the dead cancel_at_period_end flag is gone). */}
          <Row
            label={t("settings.billing.plan.renewal")}
            value={renewalValue({
              status: body.status,
              autoRenew: body.auto_renew,
              t,
            })}
            last
          />
        </>
      )}
      <PlanChangeRequest planName={plan?.name || null} user={user} />
      <p className="mt-3 border-t border-border pt-3 text-[12px] leading-relaxed text-muted-foreground">
        {t("settings.billing.plan.whereToEdit")}{" "}
        {/* The note says the plan limits are counted elsewhere, so it carries the way there:
            billing stays money only, and the numbers have one home. */}
        <Link to="/settings/usage" className="font-medium text-primary hover:underline">
          {t("settings.billing.plan.usageLink")}
        </Link>
      </p>
    </Frame>
  );
}

/**
 * Plan change / cancel / payment-method request — owner only.
 *
 * No payment provider is configured, so there is no checkout to offer and no
 * plan-change write to call. The form sends a `contact_sales` lead on the
 * `billing` topic to the public intake (the same endpoint the contact-sales
 * page uses, with the same Turnstile rule), and the team handles it. The
 * `billing_manager` role does not exist yet — Phase 3 creates it — so the
 * gate is the owner role alone, and anyone else sees why, not a dead button.
 */
export function PlanChangeRequest({ planName, user, initialRequestedPlan = "" }) {
  const t = useT();
  const { lang } = useI18n();
  const { access } = useSettingsAccess();
  const [requestType, setRequestType] = React.useState("change_plan");
  const [requestedPlan, setRequestedPlan] = React.useState(initialRequestedPlan);
  React.useEffect(() => { if (initialRequestedPlan) setRequestedPlan(initialRequestedPlan); }, [initialRequestedPlan]);
  const [email, setEmail] = React.useState(user?.email || "");
  // Prefill from the account once it loads (the field used to sit empty
  // next to a known account email); never overwrite what the owner typed.
  React.useEffect(() => {
    if (user?.email) setEmail((cur) => cur || user.email);
  }, [user?.email]);
  const [message, setMessage] = React.useState("");
  const [sending, setSending] = React.useState(false);
  const [sent, setSent] = React.useState(false);
  const [error, setError] = React.useState("");
  const [captchaToken, setCaptchaToken] = React.useState(null);
  const [captchaReset, setCaptchaReset] = React.useState(0);

  // The grant is still loading: say nothing yet, rather than flashing the
  // wrong gate to the owner for a frame.
  if (!access) return null;
  if (access.roleCode !== "owner") {
    return (
      <p className="mt-3 border-t border-border pt-3 text-[12px] leading-relaxed text-muted-foreground">
        {t("settings.billing.planChange.ownerOnly")}
      </p>
    );
  }

  async function handleSubmit(event) {
    event.preventDefault();
    setError("");
    if (!/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(email.trim())) {
      setError(t("settings.billing.planChange.invalidEmail"));
      return;
    }
    if (turnstileEnabled() && !captchaToken) {
      setError(t("settings.billing.planChange.captchaRequired"));
      return;
    }
    setSending(true);
    try {
      await publicApi("/public/contact-leads", {
        method: "POST",
        body: {
          ...buildPlanChangeLead({
            requestType,
            requestedPlan,
            currentPlan: planName,
            message,
            email,
            name: user?.full_name || null,
            locale: lang,
          }),
          captcha_token: captchaToken || undefined,
          source_url: typeof window !== "undefined" ? window.location.href : undefined,
        },
      });
      setSent(true);
    } catch {
      setCaptchaReset((n) => n + 1);
      setError(t("settings.billing.planChange.sendFailed"));
    } finally {
      setSending(false);
    }
  }

  const inputClass = "ds-input mt-1";

  return (
    <div className="mt-3 border-t border-border pt-3">
      <p className="text-[13px] font-medium text-foreground">
        {t("settings.billing.planChange.title")}
      </p>
      <p className="mt-1 text-[12px] leading-relaxed text-muted-foreground">
        {t("settings.billing.planChange.desc")}
      </p>
      {sent ? (
        <Notice tone="success">{t("settings.billing.planChange.sent")}</Notice>
      ) : (
        <form onSubmit={handleSubmit} className="mt-3 space-y-3">
          <Field label={t("settings.billing.planChange.type")}>
            <select
              className={inputClass}
              value={requestType}
              onChange={(e) => setRequestType(e.target.value)}
            >
              <option value="change_plan">{t("settings.billing.planChange.type.change")}</option>
              <option value="cancel">{t("settings.billing.planChange.type.cancel")}</option>
              <option value="add_payment_method">
                {t("settings.billing.planChange.type.payment")}
              </option>
            </select>
          </Field>
          {requestType === "change_plan" && (
            <Field label={t("settings.billing.planChange.requestedPlan")}>
              <select
                className={inputClass}
                value={requestedPlan}
                onChange={(e) => setRequestedPlan(e.target.value)}
              >
                <option value="">{t("settings.billing.planChange.choosePlan")}</option>
                {PLAN_CHANGE_PLANS.map((name) => {
                  const isCurrent = planName && name.toLowerCase() === String(planName).toLowerCase();
                  return (
                    <option key={name} value={name} disabled={Boolean(isCurrent)}>
                      {planDisplayName(name.toLowerCase(), lang)}
                      {isCurrent ? ` (${t("plans.currentBadge")})` : ""}
                    </option>
                  );
                })}
              </select>
            </Field>
          )}
          <Field label={t("settings.billing.planChange.email")}>
            <SettingsTextInput
              width="full"
              type="email"
              value={email}
              onChange={(e) => setEmail(e.target.value)}
              dir="ltr"
            />
          </Field>
          <Field label={t("settings.billing.planChange.note")}>
            <SettingsTextarea
              className="min-h-16"
              value={message}
              onChange={(e) => setMessage(e.target.value)}
            />
          </Field>
          <Turnstile onToken={setCaptchaToken} resetKey={captchaReset} action="plan-change-request" />
          {error && <Notice tone="danger">{error}</Notice>}
          <DsButton type="submit" loading={sending}>
            {sending ? t("settings.billing.planChange.sending") : t("settings.billing.planChange.send")}
          </DsButton>
        </form>
      )}
    </div>
  );
}

/** Metered features against their limits, from the numbers the gate itself uses. */

/**
 * The label for one metered feature.
 *
 * `GET /billing/usage/summary` returns the entitlement's feature code ("ai_agents",
 * "max_users") and the page used to print the code itself. The labels live in the i18n
 * dicts under `settings.billing.usage.features.<code>`; an unknown feature falls back
 * to its code, so a new metered feature never renders blank. Pure so the mapping is
 * testable without a browser.
 */
export function usageFeatureLabel(feature, t) {
  return t(`settings.billing.usage.features.${feature}`, feature);
}

export function PlanUsagePanel() {
  const t = useT();
  const state = useJson("/billing/usage/summary");
  const rows = Array.isArray(state.data?.items) ? state.data.items : [];

  return (
    <Frame
      title={t("settings.billing.usage.title")}
      desc={t("settings.billing.usage.desc")}
      state={state}
      testId="plan-usage"
    >
      {rows.length === 0 ? (
        <PageState kind="empty-first" title={t("settings.billing.usage.empty")} />
      ) : (
        <ul className="divide-y divide-border">
          {rows.map((row) => {
            const unlimited = Boolean(row.is_unlimited) || row.limit == null;
            const used = Number(row.used) || 0;
            const limit = Number(row.limit) || 0;
            const pct = unlimited || limit <= 0 ? 0 : Math.min(100, (used / limit) * 100);
            const tone = usageTone({ used, limit, isUnlimited: unlimited });
            return (
              <li key={row.feature} className="py-2.5">
                <div className="flex items-center justify-between gap-3 text-[12.5px]">
                  <span>{usageFeatureLabel(row.feature, t)}</span>
                  <span className="flex items-center gap-2">
                    {tone && (
                      <span
                        className={
                          tone === "at"
                            ? "rounded-full bg-[var(--ds-danger-soft)] px-2 py-0.5 text-[12px] font-medium text-[var(--ds-danger)]"
                            : "rounded-full bg-[var(--ds-warning-soft)] px-2 py-0.5 text-[12px] font-medium text-[var(--ds-warning)]"
                        }
                      >
                        {tone === "at"
                          ? t("settings.billing.usage.atLimit")
                          : t("settings.billing.usage.nearLimit")}
                      </span>
                    )}
                    <span className="tabular-nums text-muted-foreground">
                      {used.toLocaleString()}
                      {unlimited
                        ? ` / ${t("settings.billing.usage.unlimited")}`
                        : ` / ${limit.toLocaleString()}`}
                    </span>
                  </span>
                </div>
                {!unlimited && (
                  <div
                    className="mt-1.5 h-1.5 overflow-hidden rounded-full bg-[var(--ds-neutral-soft)]"
                    role="progressbar"
                    aria-label={usageFeatureLabel(row.feature, t)}
                    aria-valuemin={0}
                    aria-valuemax={limit}
                    aria-valuenow={Math.min(used, limit)}
                  >
                    <div
                      className={pct >= 100 ? "h-full rounded-full bg-[var(--ds-danger)]" : "h-full rounded-full bg-[var(--ds-action)]"}
                      style={{ width: `${pct}%` }}
                    />
                  </div>
                )}
              </li>
            );
          })}
        </ul>
      )}
      <p className="mt-3 border-t border-border pt-3 text-[12px] leading-relaxed text-muted-foreground">
        {t("settings.billing.usage.whereToEdit")}{" "}
        {/* The AI-consumption page lives at /settings/usage and is linked here directly (Phase
            1, D8): the billing section already pointed at it through the /usage redirect, and
            the redirect stays for the dashboard cards that use it. */}
        <Link className="underline" to="/settings/usage">
          {t("settings.billing.usage.aiConsumption")}
        </Link>
      </p>
    </Frame>
  );
}

/** One invoice row, humanised. Kept pure so the money formatting is testable.
 *
 * Dates render in the UI language (formatDay): the market locale (regional.js
 * pins en-GB for EG/SA) made an Arabic screen say "6 Dec 2026". The caller
 * passes its own day formatter; the default is English, for the tests.
 */
export function invoiceRow(row, formatDayFn = (iso) => formatDay(iso, "en"), lang = "en") {
  if (!row || typeof row !== "object") return [];
  const pairs = [
    ["number", row.number],
    ["status", row.status == null ? null : humanizeValue(row.status)],
    ["total", row.total == null ? null : formatMoney(row.total, row.currency, lang)],
    ["issued", row.issued_at ? formatDayFn(row.issued_at) : null],
    ["period", row.period_start && row.period_end ? `${formatDayFn(row.period_start)} → ${formatDayFn(row.period_end)}` : null],
  ];
  return pairs.filter(([, value]) => value !== null && value !== undefined && value !== "");
}

export function InvoicesPanel({ plain = false } = {}) {
  const t = useT();
  const { lang } = useI18n();
  const state = useJson("/billing/invoices");
  const rows = Array.isArray(state.data?.items) ? state.data.items : [];

  return (
    <Frame
      title={t("settings.billing.invoices.title")}
      desc={t("settings.billing.invoices.desc")}
      state={state}
      testId="invoices-panel"
      plain={plain}
    >
      {rows.length === 0 ? (
        <PageState kind="empty-first" title={t("settings.billing.invoices.empty")} />
      ) : (
        <ul className="divide-y divide-border">
          {rows.map((row) => (
            <li key={row.id} className="flex flex-wrap gap-x-4 gap-y-1 py-2 text-[12px]">
              {invoiceRow(row, (iso) => formatDay(iso, lang), lang).map(([label, value]) => (
                <span key={label} className="text-muted-foreground">
                  {t(`settings.billing.invoices.fields.${label}`, label)}:{" "}
                  <span className="text-foreground">{value}</span>
                </span>
              ))}
            </li>
          ))}
        </ul>
      )}
      <p className="mt-3 border-t border-border pt-3 text-[12px] leading-relaxed text-muted-foreground">
        {t("settings.billing.invoices.whereToEdit")}
      </p>
    </Frame>
  );
}
