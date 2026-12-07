import {
  Bell,
  Bot,
  Building2,
  Landmark,
  MapPin,
  MessageSquare,
  ScanLine,
  ShieldCheck,
  Store,
  User,
  Users,
  Wallet,
} from "lucide-react";

/**
 * THE Settings Center manifest — the one place that says what the Center contains.
 *
 * Before this file the structure lived in four unrelated places that could each drift on
 * their own: this sidebar (`SettingsLayout`), the section tabs (`SettingsSection`'s
 * `SECTION_PAGES`), the router (`App.jsx`), and `docs/settings/center-map.md`. Adding a
 * section meant remembering all four, and the result was sections that existed in the
 * router but could not be reached from the navigation at all (team, customers, analytics,
 * automation, workspace notifications, data).
 *
 * The split of responsibility is deliberate and must stay:
 *
 *   - the BACKEND registry says what a setting IS (key, type, default, scopes, permissions,
 *     how a change is applied, which section+page owns it);
 *   - this manifest says how the Center is NAVIGATED (groups, sections, their landing route,
 *     who may see them).
 *
 * Neither may grow the other's job. A page's settings come from the registry; the entry that
 * leads to it comes from here. `settingsManifest.test.js` pins the parts a human forgets:
 * five groups, ten sections, unique routes, every route registered in `App.jsx`, and every
 * label present in both languages.
 *
 * Group and section numbering follows `docs/settings/center-map.md`. When the map and this
 * file disagree, the map is the specification and this file is the bug.
 */

/** Five navigation groups. A group is a heading, never a page. */
export const SETTINGS_GROUP_KEYS = [
  "settings.group.admin",
  "settings.group.business",
  "settings.group.commerce",
  "settings.group.intelligence",
  "settings.group.advanced",
];

/**
 * The ten sections, in map order.
 *
 * `scope` is the map's §4.1 grouping, one of "personal" | "workspace" | "store":
 * the scope badge in the settings header reads it, so every section says which
 * level it configures. Personal is section 01 only; workspace is the org/billing
 * boundary (workspace, team, channels, security, billing, developers); the rest
 * is the store's day-to-day operation. A section's scope is a property of the
 * section, not a second list kept beside it.
 *
 * `to` is the section's LANDING page — the first page that is real today, never a route that
 * only redirects. `pages` lists the pages the section owns (only the live ones: a page the map
 * marks pending has nothing to edit and must not be a tab).
 */
export const SETTINGS_SECTIONS = [
  {
    id: "01",
    // Personal screens: they edit the signed-in person, not the shop, so no settings grant
    // gates them. A staff member with no settings code at all still changes their own password.
    personal: true,
    slug: "profile",
    scope: "personal",
    labelKey: "settings.nav.profile",
    to: "/settings",
    icon: User,
    end: true,
    pages: ["profile", "sign-in", "personal-security"],
  },
  {
    id: "02",
    slug: "workspace",
    scope: "workspace",
    labelKey: "settings.nav.workspace",
    to: "/settings/workspace",
    icon: Store,
    pages: ["data"],
  },
  {
    id: "03",
    slug: "team",
    scope: "workspace",
    labelKey: "settings.nav.team",
    to: "/settings/team/members",
    icon: Users,
    pages: ["members"],
  },
  {
    id: "04",
    slug: "store",
    scope: "store",
    labelKey: "settings.nav.store",
    to: "/settings/store/brand-identity",
    icon: Building2,
    pages: [
      "brand-identity",
      "contact-details",
      "working-hours",
      "business-policies",
    ],
  },
  {
    id: "05",
    slug: "locations",
    scope: "store",
    labelKey: "settings.nav.locations",
    to: "/settings/locations/all-branches",
    icon: MapPin,
    pages: ["all-branches"],
  },
  {
    // The ETA section (HAMED, 2026-12-06): e-invoicing is its own section, not a
    // subsection buried under Taxes & Fees. It sits next to sales in the commerce
    // group because it is the store's sales/tax area, and it carries the number 21:
    // the map's sections 01–20 keep their numbers, so nothing else renumbers.
    id: "21",
    slug: "einvoice",
    scope: "store",
    labelKey: "settings.nav.einvoice",
    to: "/settings/einvoice/connection",
    icon: Landmark,
    pages: ["connection", "identity", "invoice-defaults", "receipts"],
  },
  {
    id: "08",
    slug: "pos",
    scope: "store",
    labelKey: "settings.nav.pos",
    to: "/settings/pos/pos-settings",
    icon: ScanLine,
    pages: [
      "pos-settings",
      "registers-and-devices",
      "collection-methods",
      "shifts",
      "cash-movement",
      "invoices-and-receipts",
    ],
  },
  {
    id: "12",
    slug: "channels",
    scope: "workspace",
    labelKey: "settings.nav.channels",
    to: "/settings/channels",
    icon: MessageSquare,
    // Workspace scope (map §4.1 section 9): a channel belongs to the
    // organisation, not to one store — so the section lives under Workspace
    // → Integrations in the admin group, with a link left in the store section.
    pages: [
      "connected-channels",
      "whatsapp",
      "facebook",
      "instagram",
      "telegram",
      "webchat",
      "data-sync",
      "external-integrations",
      "connection-health",
    ],
  },
  {
    id: "19",
    slug: "billing",
    scope: "workspace",
    labelKey: "settings.nav.billing",
    to: "/settings/billing/current-plan",
    icon: Wallet,
    // Gated by ROLE, not just by the settings grant: only the owner and the
    // billing manager see the billing section (sidebar and direct address —
    // SettingsLayout enforces `section.roles` the same way it does for
    // section 20). The section's own grant is `billing:read`, not
    // `settings:read`: a billing manager holds no settings code at all, and
    // a manager who may read settings still does not see the bill. The
    // server still gates every billing write on `billing:write` and leaves
    // billing READS open to every member, so a suspended workspace can still
    // read its own bill.
    roles: ["owner", "billing_manager"],
    permission: "billing:read",
    pages: ["current-plan", "usage", "invoices", "billing-details"],
  },
];

/**
 * Section 01 is the signed-in person, so its pages are navigation targets of their own:
 * a cashier looks for "my password" without knowing that "My account" is a section. Every
 * other section is one entry that lands on its first real page, and the section's own tabs
 * carry the rest — that is how the Center stays ten sections instead of thirty siblings.
 * (Phase 2: /settings/login used to be a sibling here; it is a section of the security
 * page now, so the entry is gone and the security entry is where "my password" lands.)
 */
export const ACCOUNT_PAGE_ITEMS = [
  { to: "/settings", icon: User, labelKey: "settings.nav.profile", end: true, personal: true },
  { to: "/settings/security", icon: ShieldCheck, labelKey: "settings.nav.security", personal: true },
  { to: "/settings/notifications", icon: Bell, labelKey: "settings.nav.notifications", personal: true },
];

const byId = (id) => SETTINGS_SECTIONS.find((section) => section.id === id);

/** The sidebar, generated. Group headings are the map's five; items are sections (01 expands). */
export const SETTINGS_NAV_GROUPS = [
  { key: "settings.group.admin", items: [...ACCOUNT_PAGE_ITEMS, byId("02"), byId("03"), byId("12")] },
  { key: "settings.group.business", items: [byId("04"), byId("05")] },
  {
    key: "settings.group.commerce",
    items: [byId("21"), byId("08")],
  },
  {
    key: "settings.group.intelligence",
    // The AI screen is one page for both agents and the AI settings (2026-12-07 merge):
    // /settings/agents holds the agent editor (voices, Publish, budget caps) and the
    // customer-agent registry settings; the nine /settings/ai/:page governance views are
    // gone. The AI console (/settings/ai) is the module's console, not a settings page,
    // and stays reachable by address.
    items: [
      { to: "/settings/agents", icon: Bot, labelKey: "settings.nav.aiAgents" },
    ],
  },
  { key: "settings.group.advanced", items: [byId("19")] },
];

/** Every route the Center links to, in one list — the set the router must be able to serve. */
export const SETTINGS_NAV_ROUTES = SETTINGS_NAV_GROUPS.flatMap((group) =>
  group.items.map((item) => item.to)
);

/**
 * Legacy addresses that must keep working but must NOT be a second front door.
 *
 * `/settings/members` was the old combined members-and-invitations screen while
 * `/settings/team/*` holds the six real pages. Two editors of the same thing is exactly what
 * the Center exists to prevent, so the old address forwards to the section and the sidebar
 * only ever points at the section.
 */
export const SETTINGS_LEGACY_REDIRECTS = [
  { from: "/settings/members", to: "/settings/team/members" },
];

/**
 * Screens that stay reachable by address but are NOT a section, with the reason — so the next
 * person does not "fix" their absence from the sidebar by adding a twenty-second entry.
 */
export const SETTINGS_UNLISTED_SCREENS = [
  {
    to: "/settings/all",
    why: "The unified editor that lists every key at once. It is a working screen, not a place in the map: the map's nine sections are how a person is meant to arrive.",
  },
];

/**
 * Where a page's own label comes from, when the page does not follow the section convention.
 *
 * The convention is `settings.<section>.pages.<page>.title`. Six groups cannot follow it and
 * never could, because their labels were written before the Center had sections: the two
 * hand-built wrappers (workspace, team) name their tabs `workspace.tab.*` / `team.tab.*`, and
 * the channel pages were named after their endpoints in camelCase. The
 * override map is the whole list, so "which pages have a label nobody can find" is answerable
 * by reading one object instead of grepping four components.
 */
const PAGE_LABEL_OVERRIDES = {
  "workspace/data": "workspace.tab.data",
  "team/members": "team.tab.members",
  "channels/connected-channels": "settings.channels.pages.connected-channels.title",
  "channels/whatsapp": "settings.channels.pages.whatsapp.title",
  "channels/facebook": "settings.channels.pages.facebook.title",
  "channels/instagram": "settings.channels.pages.instagram.title",
  "channels/telegram": "settings.channels.pages.telegram.title",
  "channels/webchat": "settings.channels.pages.webchat.title",
  "channels/data-sync": "settings.channels.dataSync.title",
  "channels/external-integrations": "settings.channels.external.title",
  "channels/connection-health": "settings.channels.health.title",
};

/** The section whose route segment is `slug`, or undefined. */
export function sectionBySlug(slug) {
  return SETTINGS_SECTIONS.find((section) => section.slug === slug);
}

/**
 * The pages of a section, as navigation entries: `{ slug, labelKey }`.
 *
 * This is the ONLY answer to "which tabs does this section have". `SettingsSection` used to
 * keep its own `SECTION_PAGES` copy, which is how the AI section ended up with four manifest
 * pages, nine real routes and no tabs at all.
 */
export function sectionPages(slug) {
  const section = sectionBySlug(slug);
  if (!section) return [];
  return section.pages.map((page) => ({
    slug: page,
    labelKey: PAGE_LABEL_OVERRIDES[`${slug}/${page}`] ?? `settings.${slug}.pages.${page}.title`,
  }));
}

/** The route of one page inside a section. */
export function pagePath(slug, page) {
  return `/settings/${slug}/${page}`;
}

/** Every page route the Center can open, section by section — the router's must-serve set. */
export const SETTINGS_PAGE_ROUTES = SETTINGS_SECTIONS.filter(
  (section) => section.id !== "01" && section.pages.length > 0
).flatMap((section) => section.pages.map((page) => pagePath(section.slug, page)));

/**
 * The section a pathname belongs to, for the route guard.
 *
 * The account pages (`/settings/profile`, `/settings/sign-in`, …) are section 01 and answer `null`
 * from `permission`-gated lookups only because they are personal screens, never shop settings.
 */
export function sectionByPath(pathname) {
  const path = (pathname || "").replace(/\/+$/, "");
  // The personal addresses are checked FIRST, because one of them is also a section slug:
  // /settings/security is the person's own password screen. A slug-prefix match alone
  // would put a staff member's own security page behind a settings grant they do not hold.
  const personal = ACCOUNT_PAGE_ITEMS.find((item) => (item.end ? path === item.to : path === item.to));
  if (personal) return byId("01");
  const candidates = SETTINGS_SECTIONS.filter(
    (section) =>
      section.id !== "01" &&
      (path === `/settings/${section.slug}` || path.startsWith(`/settings/${section.slug}/`))
  );
  if (candidates.length === 0) return null;
  return candidates.sort((a, b) => b.slug.length - a.slug.length)[0];
}

/**
 * Where a page's real screen lives, when it is not the Center.
 *
 * The Settings Center configures how the system works. A screen whose job is to show RECORDS
 * (a supplier list, a purchase order, an inbox, a report, a run log) belongs to the module that
 * owns those rows: duplicating it here gave two editors for one table, and the copy in Settings
 * was always the staler one. The page keeps its address as a short link, so a bookmark still
 * lands somewhere true.
 *
 * Returns `null` for a page the Center itself renders.
 */
export function pageLink(section, page) {
  if (!section || !page) return null;
  return section.links?.[page] || null;
}

/** Every module link in the Center, for the tests and the generated docs. */
export function allPageLinks() {
  return SETTINGS_SECTIONS.flatMap((section) =>
    Object.entries(section.links || {}).map(([page, to]) => ({
      sectionId: section.id,
      sectionSlug: section.slug,
      page,
      to,
    }))
  );
}
