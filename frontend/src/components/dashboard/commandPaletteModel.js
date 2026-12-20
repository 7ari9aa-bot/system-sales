import { toCashierNav } from "@/cashier/components/layout/navItems";
import { foldedIncludes } from "@/cashier/lib/searchText";
import { hrefForHit } from "./GlobalSearch";

/**
 * The Ctrl+K palette's page/action index: the same destinations the
 * sidebar offers (one source — toCashierNav for the till pages), never
 * a second hand-kept list that drifts. Plan-locked entries keep their
 * lock + plan name and route to the plans page, exactly like the
 * sidebar; apparel-only entries stay apparel-only.
 */
export function palettePages({ t, apparel, marketingGate, isPlatformAdmin }) {
  const pages = [
    { to: "/dashboard", label: t("nav.home") },
    { to: "/inbox", label: t("nav.inbox") },
    { to: "/customers", label: t("nav.customers") },
    ...(apparel ? [{ to: "/orders", label: t("nav.orders", "الطلبات") }] : []),
  ];
  for (const group of toCashierNav()) {
    for (const item of group.items) {
      pages.push({ to: item.to, label: item.labelKey ? t(item.labelKey, item.label) : item.label });
      for (const child of item.children || []) {
        pages.push({
          to: child.to,
          label: child.labelKey ? t(child.labelKey, child.label) : child.label,
        });
      }
    }
  }
  pages.push(
    { to: "/cashier/products/new", label: t("nav.addProduct", "إضافة منتج") },
    { to: "/sales-assistant", label: t("nav.salesAssistant") },
  );
  if (apparel) {
    pages.push(
      marketingGate?.locked
        ? {
            to: marketingGate.billingUrl,
            label: t("nav.brandMarketing", "تسويق البراند"),
            locked: true,
            planLabel: marketingGate.label,
            planColor: marketingGate.color,
          }
        : { to: "/brand-marketing", label: t("nav.brandMarketing", "تسويق البراند") },
    );
  }
  pages.push(
    { to: "/analytics", label: t("nav.analytics") },
    { to: "/analytics/decision", label: t("nav.decisionReport") },
    { to: "/website", label: t("nav.website") },
    { to: "/settings", label: t("nav.settings") },
    { to: "/settings/plan", label: t("nav.usage") },
  );
  if (isPlatformAdmin) pages.push({ to: "/owner", label: t("nav.ownerConsole") });
  return pages;
}

/** Pages matching the typed term, Arabic-folded like the server search. */
export function matchPages(pages, term) {
  const q = String(term ?? "").trim();
  if (!q) return pages;
  return pages.filter((page) => foldedIncludes(page.label, q));
}

export const ENTITY_GROUPS = ["product", "customer", "order", "conversation"];

/**
 * Server hits grouped for display, in shelf-first order. A group is
 * flagged capped only when the server says more hits exist than the
 * per-group cap returned (group_truncated, known by fetching cap+1):
 * a group that exactly fills the cap is complete, and disclosing
 * "first N" for it would be false.
 */
export function groupHits(hits, perGroup) {
  const groups = [];
  for (const type of ENTITY_GROUPS) {
    const items = (hits ?? []).filter((hit) => hit.entity_type === type);
    if (items.length) {
      groups.push({
        type,
        items: items.slice(0, perGroup),
        capped: items.some((hit) => hit.group_truncated),
      });
    }
  }
  return groups;
}

/** Where a palette row goes: a page entry, or a server hit's entity. */
export function hrefForRow(row) {
  if (!row) return "/dashboard";
  if (row.kind === "page") return row.page.to;
  return hrefForHit(row.hit);
}
