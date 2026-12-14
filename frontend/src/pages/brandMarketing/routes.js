/**
 * Brand Marketing workspace routing (approved prototype, 2026-12-14).
 * Chat is home; every other surface is an independent page. Legacy tab
 * addresses redirect to their page; unknown segments are a real
 * not-found inside the shell (never a silent fallback tab).
 */

export const BM_PAGES = [
  "chat", "review", "scheduling", "studio", "library", "brand",
  "insights", "accounts", "settings", "campaigns", "channels", "overview",
];

const LEGACY = {
  approval: "review",
  week: "scheduling",
  "week-plan": "scheduling",
  "brand-brain": "brand",
};

/**
 * Resolve /brand-marketing/* to a page.
 * Returns { page, threadId?, campaignId?, redirect?, context? }.
 * redirect is a full path the shell should Navigate to (replace).
 */
export function resolveBrandMarketingRoute(pathname, search = "") {
  const params = new URLSearchParams(search || "");
  const rest = (pathname || "").replace(/^\/brand-marketing\/?/, "");
  const segments = rest.split("/").filter(Boolean).map(decodeURIComponent);

  // Legacy ?tab= deep links (old one-screen workspace).
  const tab = params.get("tab");
  if (segments.length === 0 && tab) {
    const page = LEGACY[tab] || (BM_PAGES.includes(tab) ? tab : null);
    if (page) return { page, redirect: `/brand-marketing/${page === "chat" ? "chat" : page}` };
    return { page: "not-found" };
  }

  // Selected-element deep link: open chat with that context chip.
  const kind = params.get("selected_kind");
  const id = params.get("selected_id");
  const context = kind && id
    ? { kind, id, label: params.get("selected_label") || null }
    : null;

  if (segments.length === 0) return { page: "chat", threadId: null, context };

  const [head, tail] = segments;
  if (LEGACY[head]) {
    return { page: LEGACY[head], redirect: `/brand-marketing/${LEGACY[head]}` };
  }
  if (head === "chat") {
    if (segments.length === 1) return { page: "chat", threadId: null, context };
    if (segments.length === 2) return { page: "chat", threadId: tail, context };
    return { page: "not-found" };
  }
  if (head === "campaigns") {
    if (segments.length === 1) return { page: "campaigns" };
    if (segments.length === 2) return { page: "campaigns", campaignId: tail };
    return { page: "not-found" };
  }
  if (BM_PAGES.includes(head) && segments.length === 1) return { page: head };
  return { page: "not-found" };
}

export const bmPath = (page) =>
  page === "chat" ? "/brand-marketing/chat" : `/brand-marketing/${page}`;
