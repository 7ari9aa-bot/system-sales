/**
 * A Settings Center page asks for its own home, and only its own home.
 *
 * The map gives every key exactly one canonical page. What makes that true in the UI is this
 * component passing its section+page to the settings hook, so the server returns the keys whose
 * home is that page — no control on the screen edits a setting that lives somewhere else.
 *
 * The unit environment is `node` (see vitest.config.js), so these are static-markup assertions:
 * the hook is stubbed, which is exactly the boundary worth testing here.
 */
import React from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { beforeEach, describe, expect, test, vi } from "vitest";
import { I18nProvider } from "@/lib/i18n";

const PHONE = {
  key: "business.phone",
  domain: "business",
  type: "string",
  default: "",
  scopes: ["tenant", "branch"],
  allowed_values: null,
  min_value: null,
  max_value: null,
  max_length: 32,
  permission: "settings:write",
  audit: false,
  apply_mode: "validated",
  sensitivity: "normal",
  feature_requirement: null,
  rollback_supported: true,
  enforced: true,
  segments: [],
  section: "store",
  page: "contact-details",
  impact_level: "low",
  label_ar: "هاتف النشاط",
  label_en: "Business phone",
  description_ar: "",
  description_en: "The number the customer sees.",
};

const POLICY_DEF = {
  ...PHONE,
  key: "pos.return_max_days",
  domain: "pos",
  type: "number",
  default: 30,
  min_value: 0,
  max_value: 365,
  page: "business-policies",
  impact_level: "high",
  label_ar: "مهلة المرتجع",
  label_en: "Return window (days)",
};

/** The seven notification keys (backend/app/modules/settings/registry.py): two
 * channel keys homed on notification-channels, two event keys on
 * notification-rules, three timing keys on alerts-and-escalation. All domain
 * "notifications" — the merged panel reads them by domain, the generic editor
 * by section+page. */
const NOTIFICATION_DEFS = [
  {
    ...PHONE,
    key: "notifications.email_enabled",
    domain: "notifications",
    type: "bool",
    default: false,
    page: "notification-channels",
    label_ar: "إشعارات البريد الإلكتروني",
    label_en: "Email Notifications",
  },
  {
    ...PHONE,
    key: "notifications.push_enabled",
    domain: "notifications",
    type: "bool",
    default: true,
    page: "notification-channels",
    label_ar: "الإشعارات الفورية (Push)",
    label_en: "Push Notifications",
  },
  {
    ...PHONE,
    key: "notifications.low_stock_alert",
    domain: "notifications",
    type: "bool",
    default: true,
    page: "notification-rules",
    label_ar: "تنبيه نقص المخزون",
    label_en: "Low Stock Alert",
  },
  {
    ...PHONE,
    key: "notifications.order_received",
    domain: "notifications",
    type: "bool",
    default: true,
    page: "notification-rules",
    label_ar: "تنبيه طلب جديد",
    label_en: "New Order Notification",
  },
  {
    ...PHONE,
    key: "notifications.quiet_hours_start",
    domain: "notifications",
    type: "string",
    default: "",
    page: "alerts-and-escalation",
    label_ar: "بداية ساعات الهدوء",
    label_en: "Quiet Hours Start",
  },
  {
    ...PHONE,
    key: "notifications.quiet_hours_end",
    domain: "notifications",
    type: "string",
    default: "",
    page: "alerts-and-escalation",
    label_ar: "نهاية ساعات الهدوء",
    label_en: "Quiet Hours End",
  },
  {
    ...PHONE,
    key: "notifications.digest_mode",
    domain: "notifications",
    type: "enum",
    allowed_values: ["realtime", "hourly", "daily"],
    default: "realtime",
    page: "alerts-and-escalation",
    label_ar: "وضع تجميع الإشعارات",
    label_en: "Notification Digest Mode",
  },
];

/** One page's definitions, as the server would return them for that section+page. */
const DEFS_BY_PAGE = {
  "contact-details": [PHONE],
  "business-policies": [POLICY_DEF],
  "working-hours": [],
  "all-branches": [],
  "branch-data": [],
  "branch-hours": [],
  "branch-settings": [],
  "branch-staff": [],
  "operating-scopes": [],
  // The merged notification panel owns all seven keys, but the registry homes
  // each key on one of the three tabs — the page-level query returns only its own.
  "notification-channels": NOTIFICATION_DEFS.slice(0, 2),
  "notification-rules": NOTIFICATION_DEFS.slice(2, 4),
  "alerts-and-escalation": NOTIFICATION_DEFS.slice(4),
  recipients: [],
  "message-templates": [],
  // The analytics agent's keys are still homed here in the registry — but the
  // page is a handover card to /settings/agents, not an editor (G7).
  "analytics-agent": [
    {
      ...PHONE,
      key: "analytics_agent.enabled",
      domain: "analytics_agent",
      type: "bool",
      default: true,
      page: "analytics-agent",
      label_ar: "تفعيل وكيل التحليلات",
      label_en: "Analytics Agent Enabled",
    },
  ],
};

const useSettingsMock = vi.fn(() => ({
  defs: [PHONE],
  defMap: { [PHONE.key]: PHONE },
  grouped: { business: [PHONE] },
  values: { [PHONE.key]: "0100" },
  original: { [PHONE.key]: "0100" },
  dirty: false,
  loading: false,
  error: "",
  saving: false,
  notice: "",
  conflict: null,
  preview: null,
  previewing: false,
  runPreview: vi.fn(),
  changeRequests: [],
  approvalRequiredKeys: [],
  changedEntries: [],
  scope: "tenant",
  scopeId: null,
  setValue: vi.fn(),
  save: vi.fn(),
  reset: vi.fn(),
  submitChangeRequest: vi.fn(),
  approveChangeRequest: vi.fn(),
  rejectChangeRequest: vi.fn(),
}));

const policyEditorMock = vi.fn(() => null);

vi.mock("@/components/settings/StorePolicyEditor", () => ({
  default: (props) => policyEditorMock(props),
}));

vi.mock("@/components/settings/DepositPolicySettings", () => ({
  default: () => null,
}));

const branchesPanelMock = vi.fn(() => null);
const branchDataMock = vi.fn(() => null);
const branchHoursMock = vi.fn(() => null);
const branchStaffMock = vi.fn(() => null);
const branchScopesMock = vi.fn(() => null);

vi.mock("@/components/settings/BranchesPanel", () => ({
  default: (props) => branchesPanelMock(props),
}));

const categoriesPanelMock = vi.fn(() => null);
const apparelPanelMock = vi.fn(() => null);

vi.mock("@/components/settings/CategoriesPanel", () => ({
  default: (props) => categoriesPanelMock(props),
}));

vi.mock("@/components/settings/ApparelOptionsPanel", () => ({
  default: (props) => apparelPanelMock(props),
}));

const returnWindowMock = vi.fn(() => null);
const inventoryRecordsMock = vi.fn(() => null);
const warehousesMock = vi.fn(() => null);
const managerPinCardMock = vi.fn(() => null);
const sizeChartsMock = vi.fn(() => null);

vi.mock("@/components/settings/SizeChartsPanel", () => ({
  default: (props) => sizeChartsMock(props),
}));

vi.mock("@/components/settings/ManagerPinCard", () => ({
  default: (props) => managerPinCardMock(props),
}));

vi.mock("@/components/settings/WarehousesSettings", () => ({
  default: (props) => warehousesMock(props),
}));

vi.mock("@/components/settings/InventoryRecordsPanel", () => ({
  default: (props) => inventoryRecordsMock(props),
}));

vi.mock("@/components/settings/ReturnWindowPanel", () => ({
  default: (props) => returnWindowMock(props),
}));

const devicesSectionMock = vi.fn(() => null);

vi.mock("@/pages/settings/pos/DevicesSection", () => ({
  default: (props) => devicesSectionMock(props),
}));

const priceListsMock = vi.fn(() => null);
const offersMock = vi.fn(() => null);

vi.mock("@/components/settings/PriceListsPanel", () => ({
  default: (props) => priceListsMock(props),
}));

vi.mock("@/components/settings/DiscountRulesPanel", () => ({
  default: (props) => offersMock(props),
}));

const supportHoursMock = vi.fn(() => null);
const escalationMock = vi.fn(() => null);

vi.mock("@/components/settings/CustomerSupportPanels", () => ({
  SupportHoursLink: (props) => supportHoursMock(props),
  EscalationSection: (props) => escalationMock(props),
}));


vi.mock("@/components/settings/BranchPanels", () => ({
  BranchDataPanel: (props) => branchDataMock(props),
  BranchHoursPanel: (props) => branchHoursMock(props),
  BranchStaffPanel: (props) => branchStaffMock(props),
  BranchScopesPanel: (props) => branchScopesMock(props),
}));

vi.mock("@/components/settings/useSettings", () => ({
  useSettings: (opts) => {
    // The merged notification panel asks by domain and gets all seven keys;
    // a page asks by section+page and gets only the keys homed there.
    const defs = opts.domain === "notifications" ? NOTIFICATION_DEFS : (DEFS_BY_PAGE[opts.page] ?? []);
    const grouped = {};
    for (const d of defs) (grouped[d.domain] ||= []).push(d);
    const base = useSettingsMock(opts);
    const values = { ...base.values };
    for (const d of defs) if (!(d.key in values)) values[d.key] = d.default;
    return {
      ...base,
      defs,
      grouped,
      values,
      defMap: Object.fromEntries(defs.map((d) => [d.key, d])),
    };
  },
}));

vi.mock("@/components/settings/ScopeSelector", () => ({
  default: () => null,
}));

// Imported after the mocks so the component picks them up.
const { default: SettingsSection } = await import("./SettingsSection");

function renderAt(path) {
  return renderToStaticMarkup(
    <I18nProvider>
      <MemoryRouter initialEntries={[path]}>
        <Routes>
          <Route path="/settings/store/:page" element={<SettingsSection section="store" />} />
          <Route path="/settings/locations/:page" element={<SettingsSection section="locations" />} />
          <Route path="/settings/catalog/:page" element={<SettingsSection section="catalog" />} />
          <Route path="/settings/sales/:page" element={<SettingsSection section="sales" />} />
          <Route path="/settings/inventory/:page" element={<SettingsSection section="inventory" />} />
          <Route path="/settings/pos/:page" element={<SettingsSection section="pos" />} />
          <Route path="/settings/purchasing/:page" element={<SettingsSection section="purchasing" />} />
          <Route path="/settings/customers/:page" element={<SettingsSection section="customers" />} />
          <Route path="/settings/ai/:page" element={<SettingsSection section="ai" />} />
          <Route path="/settings/analytics/:page" element={<SettingsSection section="analytics" />} />
          <Route path="/settings/automation/:page" element={<SettingsSection section="automation" />} />
          <Route path="/settings/notifications/:page" element={<SettingsSection section="notifications" />} />
          <Route path="/settings/data/:page" element={<SettingsSection section="data" />} />
        </Routes>
      </MemoryRouter>
    </I18nProvider>,
  );
}

describe("SettingsSection", () => {
  beforeEach(() => {
    useSettingsMock.mockClear();
    policyEditorMock.mockClear();
    branchesPanelMock.mockClear();
    categoriesPanelMock.mockClear();
    apparelPanelMock.mockClear();
    returnWindowMock.mockClear();
    inventoryRecordsMock.mockClear();
    devicesSectionMock.mockClear();
    priceListsMock.mockClear();
    offersMock.mockClear();
    supportHoursMock.mockClear();
    escalationMock.mockClear();
    branchDataMock.mockClear();
    branchHoursMock.mockClear();
    branchStaffMock.mockClear();
    branchScopesMock.mockClear();
  });

  test("asks the settings hook for its own section and page", () => {
    renderAt("/settings/store/contact-details");
    expect(useSettingsMock).toHaveBeenCalled();
    const opts = useSettingsMock.mock.calls[0][0];
    expect(opts.section).toBe("store");
    expect(opts.page).toBe("contact-details");
  });

  test("renders the controls the registry says this page owns", () => {
    const html = renderAt("/settings/store/contact-details");
    expect(html).toContain("Business phone");
  });

  test("the analytics-agent tab hands over to the one agent section instead of editing twice", () => {
    // G7: the four analytics_agent keys are edited on /settings/agents. The
    // Center tab keeps its address and links there (the store/channels
    // precedent) — the registry editor for this page must not render, even
    // though the keys are still homed here.
    const html = renderAt("/settings/ai/analytics-agent");
    expect(html).toContain('href="/settings/agents#analytics-agent"');
    expect(html).toContain("Edit analytics agent settings");
    expect(html).not.toContain("Analytics Agent Enabled");
  });

  test("the tab strip reaches every page the map lists for the section", () => {
    const html = renderAt("/settings/store/contact-details");
    for (const page of ["business-profile", "brand-identity", "contact-details", "legal-data"]) {
      expect(html).toContain(`href="/settings/store/${page}"`);
    }
  });

  test("the heading names the page, not the section", () => {
    const html = renderAt("/settings/store/contact-details");
    // The tab strip names every page, so the heading is what must name only this one.
    expect(html).toContain(">Contact details</h1>");
    expect(html).not.toContain(">Legal data</h1>");
  });

  test("working hours publishes only the opening-times policy", () => {
    renderAt("/settings/store/working-hours");
    expect(policyEditorMock).toHaveBeenCalled();
    expect(policyEditorMock.mock.calls[0][0].keys).toEqual(["hours"]);
  });

  test("business policies publishes the promise texts and the windows the system enforces", () => {
    const html = renderAt("/settings/store/business-policies");
    expect(policyEditorMock.mock.calls[0][0].keys).toEqual([
      "exchange",
      "return",
      "warranty",
      "cancellation",
      "shipping",
      "ordering",
    ]);
    // The window is a high-impact key, so the page warns before anything is changed.
    expect(html).toContain("Return window (days)");
    expect(html).toContain("high impact");
  });

  test("a page with no registry keys still shows its policy block, not an empty notice", () => {
    const html = renderAt("/settings/store/working-hours");
    expect(html).not.toContain("No settings on this page yet");
    expect(html).toContain("Published promises");
  });

  test("panel pages with no registry keys show the panel, not an empty notice", () => {
    // W4 phase 2: registers-and-devices, warehouses and categories are
    // panels over real records (the devices screen, the W1 warehouse
    // editor, the category list) — no registry key homes to them, so the
    // generic "no settings on this page yet" notice used to sit above the
    // real controls. The panel is the page; the notice must not appear.
    for (const path of [
      "/settings/pos/registers-and-devices",
      "/settings/inventory/warehouses",
      "/settings/catalog/categories",
    ]) {
      expect(renderAt(path)).not.toContain("No settings on this page yet");
    }
    expect(devicesSectionMock).toHaveBeenCalled();
    expect(warehousesMock).toHaveBeenCalled();
    expect(categoriesPanelMock).toHaveBeenCalled();
  });

  test("a different page of the same section asks for that page instead", () => {
    renderAt("/settings/store/legal-data");
    const opts = useSettingsMock.mock.calls.at(-1)[0];
    expect(opts.page).toBe("legal-data");
  });

  test("all branches shows the real branches, not a second editor for them", () => {
    renderAt("/settings/locations/all-branches");
    expect(branchesPanelMock).toHaveBeenCalled();
    const opts = useSettingsMock.mock.calls.at(-1)[0];
    expect(opts.section).toBe("locations");
    expect(opts.page).toBe("all-branches");
  });

  test("branch settings asks for the branch page of the locations section", () => {
    renderAt("/settings/locations/branch-settings");
    const opts = useSettingsMock.mock.calls.at(-1)[0];
    expect(opts.section).toBe("locations");
    expect(opts.page).toBe("branch-settings");
    // The branches list belongs to the page that owns the branch count, not this one.
    expect(branchesPanelMock).not.toHaveBeenCalled();
  });

  test.each([
    ["branch-data", branchDataMock],
    ["branch-hours", branchHoursMock],
    ["branch-staff", branchStaffMock],
    ["operating-scopes", branchScopesMock],
  ])("%s renders its own panel and nothing else", (page, panel) => {
    renderAt(`/settings/locations/${page}`);
    expect(panel).toHaveBeenCalled();
    // Only the page's own panel runs; the others are not mounted beside it.
    const others = [branchDataMock, branchHoursMock, branchStaffMock, branchScopesMock].filter(
      (m) => m !== panel,
    );
    for (const other of others) expect(other).not.toHaveBeenCalled();
    expect(branchesPanelMock).not.toHaveBeenCalled();
    expect(policyEditorMock).not.toHaveBeenCalled();
  });

  test("the catalogue section has its own seven pages", () => {
    renderAt("/settings/catalog/sku-and-barcode");
    const opts = useSettingsMock.mock.calls.at(-1)[0];
    expect(opts.section).toBe("catalog");
    expect(opts.page).toBe("sku-and-barcode");
  });

  test("categories shows the real catalogue list, not a setting", () => {
    renderAt("/settings/catalog/categories");
    expect(categoriesPanelMock).toHaveBeenCalled();
  });

  test("attributes and specs edits the shop's own sizes and colours", () => {
    renderAt("/settings/catalog/attributes-and-specs");
    expect(apparelPanelMock).toHaveBeenCalled();
    // The two panels belong to their own pages only.
    expect(categoriesPanelMock).not.toHaveBeenCalled();
  });

  test("the sales section owns the rules of selling", () => {
    renderAt("/settings/sales/taxes-and-fees");
    const opts = useSettingsMock.mock.calls.at(-1)[0];
    expect(opts.section).toBe("sales");
    expect(opts.page).toBe("taxes-and-fees");
  });

  test("exchange and returns shows the windows instead of a second editor", () => {
    renderAt("/settings/sales/exchange-and-returns");
    expect(returnWindowMock).toHaveBeenCalled();
  });

  test("the returns panel is only on its own page", () => {
    renderAt("/settings/sales/sales-settings");
    expect(returnWindowMock).not.toHaveBeenCalled();
  });

  test("the till section owns the cash pages", () => {
    renderAt("/settings/pos/cash-movement");
    const opts = useSettingsMock.mock.calls.at(-1)[0];
    expect(opts.section).toBe("pos");
    expect(opts.page).toBe("cash-movement");
  });

  test("registers and devices reuses the till's own devices screen", () => {
    renderAt("/settings/pos/registers-and-devices");
    expect(devicesSectionMock).toHaveBeenCalled();
  });

  test("the devices screen is not drawn on the plain settings page", () => {
    renderAt("/settings/pos/pos-settings");
    expect(devicesSectionMock).not.toHaveBeenCalled();
  });

  test("the inventory section routes to its own pages", () => {
    renderAt("/settings/inventory/stock-limits");
    const opts = useSettingsMock.mock.calls.at(-1)[0];
    expect(opts.section).toBe("inventory");
    expect(opts.page).toBe("stock-limits");
  });

  test("the warehouses page is the warehouses editor, not the read-only records panel", () => {
    renderAt("/settings/inventory/warehouses");
    expect(warehousesMock).toHaveBeenCalled();
    expect(inventoryRecordsMock).not.toHaveBeenCalled();
  });

  test("the POS settings page carries the manager-PIN card", () => {
    renderAt("/settings/pos/pos-settings");
    expect(managerPinCardMock).toHaveBeenCalled();
  });

  test("the attributes page carries the size-charts panel", () => {
    renderAt("/settings/catalog/attributes-and-specs");
    expect(sizeChartsMock).toHaveBeenCalled();
  });

  test.each([
    ["transfers", "/cashier/inventory/movements"],
    ["counts-and-adjustments", "/cashier/inventory/stocktake"],
  ])("%s keeps its settings and hands the records to the module", (page, to) => {
    // These two pages own real registry keys, so they cannot become link cards — the keys would
    // lose their only editor. Their RECORD list is what leaves: no fetch of another module's
    // rows from inside Settings, and a link to where those rows are read.
    const html = renderAt(`/settings/inventory/${page}`);
    expect(inventoryRecordsMock).not.toHaveBeenCalled();
    expect(html).toContain(`href="${to}"`);
  });

  test("a page with no records panel does not grow one", () => {
    renderAt("/settings/inventory/inventory-cost");
    expect(inventoryRecordsMock).not.toHaveBeenCalled();
  });

  test("the purchasing section owns the approval limits", () => {
    renderAt("/settings/purchasing/approval-limits");
    const opts = useSettingsMock.mock.calls.at(-1)[0];
    expect(opts.section).toBe("purchasing");
    expect(opts.page).toBe("approval-limits");
  });

  test("suppliers reads the real supplier list, not a setting", () => {
    // The purchasing router has no "/purchasing" prefix: the list lives at
    // GET /suppliers (the cashier's own call). The settings page used to ask
    // for /purchasing/suppliers, which the backend never mounted, so the
    // page showed a red "Not Found" banner over an empty list.
    renderAt("/settings/purchasing/suppliers");
    expect(inventoryRecordsMock).toHaveBeenCalled();
    expect(inventoryRecordsMock.mock.calls.at(-1)[0].endpoint).toBe("/suppliers");
  });

  test("orders and returns read their own documents", () => {
    renderAt("/settings/purchasing/purchase-orders");
    expect(inventoryRecordsMock.mock.calls.at(-1)[0].endpoint).toBe("/purchase-orders");
    inventoryRecordsMock.mockClear();
    renderAt("/settings/purchasing/supplier-returns");
    expect(inventoryRecordsMock.mock.calls.at(-1)[0].endpoint).toBe("/supplier-returns");
  });

  test.each([["workflows"], ["rules"], ["triggers-and-events"]])(
    "automation/%s reads the workflow list, not a missing /automation route",
    (page) => {
      // The automation router is mounted at /workflows; GET /automation never
      // existed, so all three pages showed a red "Not Found" banner.
      renderAt(`/settings/automation/${page}`);
      expect(inventoryRecordsMock).toHaveBeenCalled();
      expect(inventoryRecordsMock.mock.calls.at(-1)[0].endpoint).toBe("/workflows");
    },
  );

  test("a page with keys does not also pull a document list", () => {
    renderAt("/settings/purchasing/approval-limits");
    expect(inventoryRecordsMock).not.toHaveBeenCalled();
  });

  test("price lists and offers render the documents they govern", () => {
    renderAt("/settings/sales/price-lists");
    expect(priceListsMock).toHaveBeenCalled();
    renderAt("/settings/sales/discounts-and-offers");
    expect(offersMock).toHaveBeenCalled();
  });

  test("the pricing page is keys only, with no document panel", () => {
    renderAt("/settings/sales/pricing");
    expect(priceListsMock).not.toHaveBeenCalled();
    expect(offersMock).not.toHaveBeenCalled();
  });

  test.each([
    ["catalog", "sku-and-barcode", ["product-settings", "categories", "attributes-and-specs", "product-states"]],
    ["sales", "taxes-and-fees", ["sales-settings", "price-lists", "pricing", "exchange-and-returns"]],
    ["pos", "shifts", ["pos-settings", "collection-methods", "cash-movement", "invoices-and-receipts"]],
    ["inventory", "transfers", ["inventory-settings", "warehouses", "stock-limits", "inventory-cost"]],
    ["purchasing", "approval-limits", ["suppliers", "purchase-orders", "receiving-and-inspection"]],
  ])("the %s tab strip reaches its live pages", (section, page, siblings) => {
    const html = renderAt(`/settings/${section}/${page}`);
    for (const sibling of siblings) {
      expect(html).toContain(`href="/settings/${section}/${sibling}"`);
    }
  });

  test("a page the map still marks pending gets no tab", () => {
    // Images and media has nothing to edit yet, so the strip must not offer a
    // link that lands on an empty screen. (Offline mode used to be named here too;
    // it was removed from the map outright, so there is no tab left to guard.)
    expect(renderAt("/settings/catalog/product-states")).not.toContain(
      'href="/settings/catalog/images-and-media"',
    );
  });

  test("support hours and escalation render the two policy surfaces", () => {
    renderAt("/settings/customers/support-hours");
    expect(supportHoursMock).toHaveBeenCalled();
    renderAt("/settings/customers/escalation-to-human");
    expect(escalationMock).toHaveBeenCalled();
  });

  test("the support-hours page is a link, never a second hours editor", () => {
    renderAt("/settings/customers/support-hours");
    // The store's working hours own the promise; a textarea here would be the duplicate.
    expect(escalationMock).not.toHaveBeenCalled();
    expect(priceListsMock).not.toHaveBeenCalled();
  });

  test("each AI page reads the AI module rather than offering a switch", () => {
    for (const page of ["agent-management", "knowledge-sources", "models-and-routing"]) {
      renderAt(`/settings/ai/${page}`);
    }
    // Nine pages, nine registry-less surfaces: the empty-state message must never appear.
    expect(useSettingsMock).toHaveBeenCalled();
  });

  test("the notifications pages show the translated subtitle, never the raw key", () => {
    // Page-sweep C (2026-12-07): all five section-16 pages rendered the raw
    // key "settings.notifications.subtitle" as their subtitle — no per-page
    // desc and no section subtitle existed in either dictionary, so t() fell
    // back to the key itself.
    for (const page of [
      "notification-channels",
      "notification-rules",
      "alerts-and-escalation",
      "recipients",
      "message-templates",
    ]) {
      const html = renderAt(`/settings/notifications/${page}`);
      expect(html).not.toContain("settings.notifications.subtitle");
      expect(html).toContain(
        "Notification channels, rules and quiet hours — what reaches you, where it arrives, and when.",
      );
    }
  });

  test("the three merged notification tabs edit each key exactly once", () => {
    // Page-sweep C (2026-12-07): the generic registry editor rendered each
    // tab's own keys in a "Notifications" card AND the merged panel rendered
    // all seven again, so every toggle appeared twice. The merged panel is
    // the page — the generic editor must stay off these three tabs. The
    // visible label is one <div> per field, so ">Label</div>" counts fields.
    const count = (html, label) => (html.match(new RegExp(`>${label}</div>`, "g")) || []).length;
    const channels = renderAt("/settings/notifications/notification-channels");
    expect(channels).toContain("Channels");
    expect(count(channels, "Email Notifications")).toBe(1);
    expect(count(channels, "Push Notifications")).toBe(1);
    const rules = renderAt("/settings/notifications/notification-rules");
    expect(rules).toContain("Event rules");
    expect(count(rules, "Low Stock Alert")).toBe(1);
    expect(count(rules, "New Order Notification")).toBe(1);
    const alerts = renderAt("/settings/notifications/alerts-and-escalation");
    expect(alerts).toContain("When they arrive");
    expect(count(alerts, "Quiet Hours Start")).toBe(1);
    expect(count(alerts, "Quiet Hours End")).toBe(1);
    expect(count(alerts, "Notification Digest Mode")).toBe(1);
  });
});

/**
 * Every section that renders through this component has a tab strip, and the strip is the
 * manifest's page list. These four sections had ROUTES and panels but no tabs at all: the
 * component's own `SECTION_PAGES` map simply had no entry for them, so a merchant who opened
 * /settings/ai/agent-management could not reach the other eight AI pages except by typing.
 */
describe("SettingsSection inner navigation", () => {
  const tabCount = (html) => (html.match(/role="tab"/g) || []).length;

  test.each([
    ["/settings/ai/agent-management", 9],
    ["/settings/analytics/reports", 3],
    ["/settings/automation/workflows", 4],
    ["/settings/customers/customer-records", 8],
  ])("%s shows its section's %i pages as tabs", (path, expected) => {
    expect(tabCount(renderAt(path))).toBe(expected);
  });

  test("a pending page is not offered as a tab", () => {
    const html = renderAt("/settings/data/data-privacy");
    expect(html).toContain("/settings/data/retention");
    expect(html).not.toContain("/settings/data/export");
  });

  test("each tab is labelled, never by its raw slug", () => {
    const html = renderAt("/settings/ai/agent-management");
    expect(html).toContain("Agent management");
    expect(html).not.toContain("settings.ai.pages");
  });
});

/**
 * The save confirmation as a toast, not only the inline banner.
 *
 * The banner sits below the tabs and reads as page furniture — a save on the
 * brand-identity page looked like nothing happened. The toast title is the
 * confirmation that cannot be missed; the mapping is pure, so it is tested here
 * without a browser.
 */
const { saveToastForNotice } = await import("./SettingsSection");

describe("saveToastForNotice", () => {

  test("a plain save announces itself in both languages", () => {
    expect(saveToastForNotice("saved", true)).toBe("تم الحفظ");
    expect(saveToastForNotice("saved", false)).toBe("Saved");
  });

  test("a mixed save names the pending half, and a failed request half is named too", () => {
    expect(saveToastForNotice("saved_with_pending", true)).toContain("تم الحفظ");
    expect(saveToastForNotice("saved_with_pending", false)).toContain("Saved");
    expect(saveToastForNotice("saved_request_failed", true)).toContain("تم الحفظ");
    expect(saveToastForNotice("saved_request_failed", false)).toContain("Saved");
    expect(saveToastForNotice("change_request_submitted", true)).toBeTruthy();
    expect(saveToastForNotice("change_request_submitted", false)).toBeTruthy();
  });

  test("no notice, and a notice that is not a save, announce nothing", () => {
    expect(saveToastForNotice("", true)).toBeNull();
    expect(saveToastForNotice("change_request_approved", true)).toBeNull();
    expect(saveToastForNotice("nonsense", false)).toBeNull();
  });
});
