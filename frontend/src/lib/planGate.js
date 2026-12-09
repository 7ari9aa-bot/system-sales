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
export const PLAN_COLORS = {
  starter: { bg: "#eef1f4", fg: "#475569", border: "#cbd5e1" },
  basic: { bg: "#e3eefc", fg: "#1d4ed8", border: "#93c5fd" },
  pro: { bg: "#efe7fd", fg: "#6d28d9", border: "#c4b5fd" },
  business: { bg: "#fdf0d5", fg: "#92400e", border: "#fcd34d" },
  enterprise: { bg: "#fde7ef", fg: "#be123c", border: "#fda4af" },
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
    billingUrl: `/settings/advanced/billing${requiredPlan?.code ? `?plan=${encodeURIComponent(requiredPlan.code)}&channel=${encodeURIComponent(channelId)}` : ""}`,
  };
}
