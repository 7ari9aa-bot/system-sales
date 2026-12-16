import { planDisplayName } from "@/lib/planCatalogue";

/**
 * Plan gating for channels (HAMED 2026-12-09): a channel the current plan
 * does not include is shown with a lock + the name of the plan that opens
 * it, each plan in its own colour, and its connect button goes to the
 * plans/billing page instead of starting OAuth or showing an error.
 *
 * Truth comes from GET /billing/subscription: plan.features.channels is
 * the current allowlist and channel_plans maps each channel to the lowest
 * plan that includes it (computed server-side from the live catalogue).
 * Unknown data never locks: the backend entitlement gate still refuses a
 * real connect, so a failed subscription read degrades to today's flow
 * instead of locking a paying owner out of their own channels.
 */

// One colour per plan, used by every locked badge so the owner learns the
// ladder by colour + name together (name always in text, never colour-only).
// Foregrounds match PlansSettings' plan colours, so a lock badge and the
// plans page name the same plan in the same colour.
export const PLAN_COLORS = {
  starter: { bg: "#eef1f4", fg: "#64748b", border: "#cbd5e1" },
  basic: { bg: "#e0f2f1", fg: "#0f766e", border: "#5eead4" },
  pro: { bg: "#efe7fd", fg: "#7c3aed", border: "#c4b5fd" },
  business: { bg: "#fdf0d5", fg: "#b45309", border: "#fcd34d" },
  enterprise: { bg: "#e3eaf3", fg: "#1e3a5f", border: "#93b4d8" },
};

export function planColor(code) {
  return PLAN_COLORS[code] || PLAN_COLORS.starter;
}

/** Is `channelId` outside the subscription plan's channel allowlist? */
export function channelLocked(subscription, channelId) {
  const channels = subscription?.plan?.features?.channels;
  if (channels == null || channels === "*") return false;
  if (!Array.isArray(channels)) return false;
  return !channels.includes(channelId);
}

/**
 * The gate for one channel row: { locked, requiredPlan, label, color,
 * billingUrl } — requiredPlan is {code, name} from the server map.
 */
export function channelPlanGate(subscription, channelId, locale = "ar") {
  const locked = channelLocked(subscription, channelId);
  const requiredPlan = subscription?.channel_plans?.[channelId] || null;
  return {
    locked,
    requiredPlan,
    label: requiredPlan ? planDisplayName(requiredPlan.code, locale) : "",
    color: planColor(requiredPlan?.code),
    billingUrl: `/settings/plan?tab=compare${requiredPlan?.code ? `&plan=${encodeURIComponent(requiredPlan.code)}&channel=${encodeURIComponent(channelId)}` : ""}`,
  };
}

export const BRAND_MARKETING_APPLICATION = "growth.marketing";

/**
 * The gate for a plan-sold application (Brand Marketing first): actual
 * entitlement comes from subscription.entitled_applications — the same
 * plan inclusions + bought add-ons + workspace scope the backend gate
 * reads — and application_plans names the lowest plan that opens it.
 * Unknown entitlement data never locks in the UI; the backend still
 * refuses the real API, so a failed subscription read cannot lock a
 * paying owner out, while a known starter/pro shop sees the lock and
 * goes to the plans page instead of eating a 403.
 */
export function applicationPlanGate(subscription, applicationKey, locale = "ar") {
  const entitled = subscription?.entitled_applications;
  const known = Array.isArray(entitled);
  const locked = known && !entitled.includes(applicationKey);
  const requiredPlan =
    subscription?.application_plans?.[applicationKey] ||
    (locked && applicationKey === BRAND_MARKETING_APPLICATION
      ? { code: "business", name: "Business" }
      : null);
  return {
    known,
    locked,
    requiredPlan,
    label: requiredPlan ? planDisplayName(requiredPlan.code, locale) : "",
    color: planColor(requiredPlan?.code),
    billingUrl: `/settings/plan?tab=compare${requiredPlan?.code ? `&plan=${encodeURIComponent(requiredPlan.code)}` : ""}`,
  };
}
