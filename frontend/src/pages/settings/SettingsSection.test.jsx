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


/** One page's definitions, as the server would return them for that section+page. */
const DEFS_BY_PAGE = {
  "contact-details": [PHONE],
  "business-policies": [POLICY_DEF],
  "working-hours": [],
  "all-branches": [],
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

vi.mock("@/components/settings/BranchesPanel", () => ({
  default: (props) => branchesPanelMock(props),
}));




const managerPinCardMock = vi.fn(() => null);


vi.mock("@/components/settings/ManagerPinCard", () => ({
  default: (props) => managerPinCardMock(props),
}));




const devicesSectionMock = vi.fn(() => null);

vi.mock("@/pages/settings/pos/DevicesSection", () => ({
  default: (props) => devicesSectionMock(props),
}));








// The billing panels read the signed-in account (owner vs billing manager),
// so the render needs an auth context even though this file tests the strip.
vi.mock("@/lib/AuthContext", () => ({
  useAuth: () => ({
    user: {
      id: "u1",
      tenant_id: "t1",
      tenants: [{ id: "t1", name: "Cairo Shop", slug: "cairo-shop", role_code: "owner" }],
    },
    refreshUser: vi.fn(),
  }),
}));

vi.mock("@/components/settings/useSettings", () => ({
  useSettings: (opts) => {
    // A page asks by section+page and gets only the keys homed there.
    const defs = DEFS_BY_PAGE[opts.page] ?? [];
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
          <Route path="/settings/pos/:page" element={<SettingsSection section="pos" />} />
          <Route path="/settings/billing/:page" element={<SettingsSection section="billing" />} />
          <Route path="/settings/einvoice/:page" element={<SettingsSection section="einvoice" />} />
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
    devicesSectionMock.mockClear();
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


  test("the tab strip reaches every page the map lists for the section", () => {
    const html = renderAt("/settings/store/contact-details");
    for (const page of ["brand-identity", "contact-details", "working-hours", "business-policies"]) {
      expect(html).toContain(`href="/settings/store/${page}"`);
    }
    // The business-profile and legal-data pages are gone (2026-12-07).
    expect(html).not.toContain("/settings/store/business-profile");
    expect(html).not.toContain("/settings/store/legal-data");
  });

  test("the heading names the page, not the section", () => {
    const html = renderAt("/settings/store/contact-details");
    // The tab strip names every page, so the heading is what must name only this one.
    expect(html).toContain(">Contact details</h1>");
    expect(html).not.toContain(">Brand identity</h1>");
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
    // W4 phase 2: registers-and-devices is a panel over real records (the
    // devices screen) — no registry key homes to it, so the generic
    // "no settings on this page yet" notice used to sit above the real
    // controls. The panel is the page; the notice must not appear. The
    // warehouses and categories panels are gone with their sections.
    expect(renderAt("/settings/pos/registers-and-devices")).not.toContain(
      "No settings on this page yet",
    );
    expect(devicesSectionMock).toHaveBeenCalled();
  });

  test("all branches is the one consolidated locations page", () => {
    // The branch-data / branch-hours / branch-staff pages are gone: their
    // panels render as sections of the all-branches page (BranchesPanel),
    // and the operating-scopes page is gone outright.
    const html = renderAt("/settings/locations/all-branches");
    expect(branchesPanelMock).toHaveBeenCalled();
    expect(html).not.toContain("/settings/locations/branch-data");
    expect(html).not.toContain("/settings/locations/branch-hours");
    expect(html).not.toContain("/settings/locations/branch-staff");
    expect(html).not.toContain("/settings/locations/operating-scopes");
  });

  test("a different page of the same section asks for that page instead", () => {
    renderAt("/settings/store/brand-identity");
    const opts = useSettingsMock.mock.calls.at(-1)[0];
    expect(opts.page).toBe("brand-identity");
  });

  test("all branches shows the real branches, not a second editor for them", () => {
    renderAt("/settings/locations/all-branches");
    expect(branchesPanelMock).toHaveBeenCalled();
    const opts = useSettingsMock.mock.calls.at(-1)[0];
    expect(opts.section).toBe("locations");
    expect(opts.page).toBe("all-branches");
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



  test("the POS settings page carries the manager-PIN card", () => {
    renderAt("/settings/pos/pos-settings");
    expect(managerPinCardMock).toHaveBeenCalled();
  });








  test("a page the map still marks pending gets no tab", () => {
    // Payment methods and renewal-and-upgrade have nothing to edit yet, so
    // the strip must not offer a link that lands on an empty screen.
    const html = renderAt("/settings/billing/current-plan");
    expect(html).not.toContain('href="/settings/billing/payment-methods"');
    expect(html).not.toContain('href="/settings/billing/renewal-and-upgrade"');
  });





});

/**
 * Every section that renders through this component has a tab strip, and the strip is the
 * manifest's page list. These sections had ROUTES and panels but no tabs at all: the
 * component's own `SECTION_PAGES` map simply had no entry for them, so a merchant who opened
 * one page could not reach the section's other pages except by typing.
 */
describe("SettingsSection inner navigation", () => {
  const tabCount = (html) => (html.match(/role="tab"/g) || []).length;

  test.each([
    ["/settings/store/brand-identity", 4],
    ["/settings/pos/shifts", 6],
    ["/settings/billing/current-plan", 4],
    ["/settings/einvoice/connection", 4],
  ])("%s shows its section's %i pages as tabs", (path, expected) => {
    expect(tabCount(renderAt(path))).toBe(expected);
  });

  test("a one-page section shows no tab strip", () => {
    expect(tabCount(renderAt("/settings/locations/all-branches"))).toBe(0);
  });

  test("a pending page is not offered as a tab", () => {
    const html = renderAt("/settings/billing/current-plan");
    expect(html).toContain("/settings/billing/usage");
    expect(html).not.toContain("/settings/billing/payment-methods");
  });

  test("each tab is labelled, never by its raw slug", () => {
    const html = renderAt("/settings/store/brand-identity");
    expect(html).toContain("Brand identity");
    expect(html).not.toContain("settings.store.pages");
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
