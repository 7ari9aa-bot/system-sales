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
import { Loader2 } from "lucide-react";
import { useI18n, useT } from "@/lib/i18n";
import { api, publicApi } from "@/lib/api";
import { useAuth } from "@/lib/AuthContext";
import { SettingCard } from "@/components/settings/SettingsShell";
import { useSettingsAccess } from "@/components/settings/SettingsAccessContext";
import Turnstile, { turnstileEnabled } from "@/components/Turnstile";
import { Badge } from "@/components/dashboard/ui";
import { formatDay, formatMoney, humanizeValue } from "@/components/settings/ui/humanize";

function useJson(path) {
  const [state, setState] = React.useState({ loading: true, data: null, error: "" });
  React.useEffect(() => {
    let alive = true;
    api(path)
      .then((data) => alive && setState({ loading: false, data, error: "" }))
      .catch((e) => alive && setState({ loading: false, data: null, error: e?.message || "" }));
    return () => {
      alive = false;
    };
  }, [path]);
  return state;
}

function Frame({ title, desc, state, children, testId }) {
  const t = useT();
  return (
    <SettingCard title={title} desc={desc}>
      {state.loading ? (
        <div className="flex items-center gap-2 py-4 text-[13px] text-muted-foreground">
          <Loader2 className="h-4 w-4 animate-spin" /> {t("settings.data.loading")}
        </div>
      ) : state.error ? (
        <p role="alert" className="text-[13px] text-destructive">
          {t("settings.data.loadError")}
        </p>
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
          ? "flex items-center justify-between gap-4 py-2.5"
          : "flex items-center justify-between gap-4 border-b border-border py-2.5"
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
  past_due: "error",
  canceled: "muted",
  expired: "muted",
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
  const isAr = lang === "ar";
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
            value={plan ? plan.name : t("settings.billing.plan.unknown")}
          />
          <Row
            label={t("settings.billing.plan.price")}
            value={
              plan
                ? `${formatMoney(plan.price, plan.currency)} / ${plan.interval === "year" ? (isAr ? "سنة" : "year") : isAr ? "شهر" : "month"}`
                : "—"
            }
          />
          <Row
            label={t("settings.billing.plan.status")}
            value={
              <Badge tone={STATUS_TONE[body.status] || "muted"}>
                {t(`settings.billing.plan.statuses.${body.status}`, body.status)}
              </Badge>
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
      <p className="mt-3 border-t border-border pt-3 text-[11.5px] leading-relaxed text-muted-foreground">
        {t("settings.billing.plan.whereToEdit")}{" "}
        {/* The note says the plan limits are counted elsewhere, so it carries the way there:
            billing stays money only, and the numbers have one home. */}
        <Link to="/settings/billing/usage" className="font-medium text-primary hover:underline">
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
function PlanChangeRequest({ planName, user }) {
  const { lang } = useI18n();
  const isAr = lang === "ar";
  const { access } = useSettingsAccess();
  const [requestType, setRequestType] = React.useState("change_plan");
  const [requestedPlan, setRequestedPlan] = React.useState("");
  const [email, setEmail] = React.useState(user?.email || "");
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
      <p className="mt-3 border-t border-border pt-3 text-[11.5px] leading-relaxed text-muted-foreground">
        {isAr
          ? "طلبات تغيير الخطة أو إلغائها للمالك فقط — دور مدير الفوترة لم يُنشأ بعد."
          : "Plan change and cancellation requests are for the store owner only — the billing-manager role does not exist yet."}
      </p>
    );
  }

  async function handleSubmit(event) {
    event.preventDefault();
    setError("");
    if (!/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(email.trim())) {
      setError(isAr ? "أدخل بريدًا صحيحًا." : "Enter a valid email.");
      return;
    }
    if (turnstileEnabled() && !captchaToken) {
      setError(isAr ? "أكمل التحقق الأمني أولاً." : "Complete the security check first.");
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
      setError(
        isAr ? "تعذّر إرسال الطلب. حاول مرة أخرى." : "Could not send the request. Try again."
      );
    } finally {
      setSending(false);
    }
  }

  const inputClass =
    "mt-1 h-9 w-full rounded-lg border border-border bg-background px-3 text-[13px] text-foreground";
  const labelClass = "block text-[12.5px] font-medium text-foreground";

  return (
    <div className="mt-3 border-t border-border pt-3">
      <p className="text-[13px] font-medium text-foreground">
        {isAr ? "طلب تغيير الخطة" : "Request a plan change"}
      </p>
      <p className="mt-1 text-[12px] leading-relaxed text-muted-foreground">
        {isAr
          ? "لا يوجد مسار دفع مضبوط في النظام بعد — تغيير الخطة أو إلغاؤها أو إضافة طريقة دفع تتم عبر فريق المبيعات. أرسل طلباً وسيردّون عليك بالبريد."
          : "No payment path is configured yet — changing or cancelling the plan, or adding a payment method, is handled by the sales team. Send a request and they will reply by email."}
      </p>
      {sent ? (
        <p className="mt-3 text-[13px] text-foreground">
          {isAr
            ? "وصل طلبك — سيتواصل معك فريق المبيعات على بريدك."
            : "Request received — the sales team will reach out by email."}
        </p>
      ) : (
        <form onSubmit={handleSubmit} className="mt-3 space-y-3">
          <label className={labelClass}>
            {isAr ? "نوع الطلب" : "Request type"}
            <select
              className={inputClass}
              value={requestType}
              onChange={(e) => setRequestType(e.target.value)}
            >
              <option value="change_plan">{isAr ? "تغيير الخطة" : "Change plan"}</option>
              <option value="cancel">{isAr ? "إلغاء الخطة" : "Cancel plan"}</option>
              <option value="add_payment_method">
                {isAr ? "إضافة طريقة دفع" : "Add a payment method"}
              </option>
            </select>
          </label>
          {requestType === "change_plan" && (
            <label className={labelClass}>
              {isAr ? "الخطة المطلوبة" : "Requested plan"}
              <select
                className={inputClass}
                value={requestedPlan}
                onChange={(e) => setRequestedPlan(e.target.value)}
              >
                <option value="">{isAr ? "اختر خطة…" : "Choose a plan…"}</option>
                {PLAN_CHANGE_PLANS.map((name) => (
                  <option key={name} value={name}>
                    {name}
                  </option>
                ))}
              </select>
            </label>
          )}
          <label className={labelClass}>
            {isAr ? "البريد" : "Email"}
            <input
              className={inputClass}
              type="email"
              value={email}
              onChange={(e) => setEmail(e.target.value)}
              dir="ltr"
            />
          </label>
          <label className={labelClass}>
            {isAr ? "ملاحظة (اختياري)" : "Note (optional)"}
            <textarea
              className="mt-1 min-h-16 w-full rounded-lg border border-border bg-background px-3 py-2 text-[13px] text-foreground"
              value={message}
              onChange={(e) => setMessage(e.target.value)}
            />
          </label>
          <Turnstile onToken={setCaptchaToken} resetKey={captchaReset} action="plan-change-request" />
          {error && (
            <p role="alert" className="text-[13px] text-destructive">
              {error}
            </p>
          )}
          <button
            type="submit"
            disabled={sending}
            className="h-9 rounded-lg bg-primary px-4 text-[13px] font-medium text-primary-foreground hover:opacity-90 disabled:opacity-50"
          >
            {sending ? (isAr ? "جارٍ الإرسال…" : "Sending…") : isAr ? "إرسال الطلب" : "Send request"}
          </button>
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
  const { lang } = useI18n();
  const isAr = lang === "ar";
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
        <p className="text-[13px] text-muted-foreground">{t("settings.billing.usage.empty")}</p>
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
                            ? "rounded-full bg-destructive/10 px-2 py-0.5 text-[11px] font-medium text-destructive"
                            : "rounded-full bg-amber-500/10 px-2 py-0.5 text-[11px] font-medium text-amber-700 dark:text-amber-400"
                        }
                      >
                        {tone === "at"
                          ? isAr
                            ? "بلغ الحد"
                            : "At limit"
                          : isAr
                            ? "قارب الحد"
                            : "Near limit"}
                      </span>
                    )}
                    <span className="tabular-nums text-muted-foreground">
                      {used.toLocaleString()}
                      {unlimited
                        ? ` / ${isAr ? "بلا حد" : "unlimited"}`
                        : ` / ${limit.toLocaleString()}`}
                    </span>
                  </span>
                </div>
                {!unlimited && (
                  <div className="mt-1.5 h-1.5 overflow-hidden rounded-full bg-surface">
                    <div
                      className={pct >= 100 ? "h-full rounded-full bg-destructive" : "h-full rounded-full bg-primary"}
                      style={{ width: `${pct}%` }}
                    />
                  </div>
                )}
              </li>
            );
          })}
        </ul>
      )}
      <p className="mt-3 border-t border-border pt-3 text-[11.5px] leading-relaxed text-muted-foreground">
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
export function invoiceRow(row, formatDayFn = (iso) => formatDay(iso, "en")) {
  if (!row || typeof row !== "object") return [];
  const pairs = [
    ["number", row.number],
    ["status", row.status == null ? null : humanizeValue(row.status)],
    ["total", row.total == null ? null : formatMoney(row.total, row.currency)],
    ["issued", row.issued_at ? formatDayFn(row.issued_at) : null],
    ["period", row.period_start && row.period_end ? `${formatDayFn(row.period_start)} → ${formatDayFn(row.period_end)}` : null],
  ];
  return pairs.filter(([, value]) => value !== null && value !== undefined && value !== "");
}

export function InvoicesPanel() {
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
    >
      {rows.length === 0 ? (
        <p className="text-[13px] text-muted-foreground">{t("settings.billing.invoices.empty")}</p>
      ) : (
        <ul className="divide-y divide-border">
          {rows.map((row) => (
            <li key={row.id} className="flex flex-wrap gap-x-4 gap-y-1 py-2 text-[12px]">
              {invoiceRow(row, (iso) => formatDay(iso, lang)).map(([label, value]) => (
                <span key={label} className="text-muted-foreground">
                  {t(`settings.billing.invoices.fields.${label}`, label)}:{" "}
                  <span className="text-foreground">{value}</span>
                </span>
              ))}
            </li>
          ))}
        </ul>
      )}
      <p className="mt-3 border-t border-border pt-3 text-[11.5px] leading-relaxed text-muted-foreground">
        {t("settings.billing.invoices.whereToEdit")}
      </p>
    </Frame>
  );
}
