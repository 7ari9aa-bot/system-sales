/**
 * Redesign routes + redirects — failing-first.
 *
 * The new route tree under /settings, the old→new redirects, and the two stays:
 * /settings/agents and /settings/all are NOT in this module (they stay unchanged in
 * App.jsx). Verified with react-router's own matchRoutes — real matching, including
 * static-beats-param ranking for the einvoice receipts exception — plus a source check
 * that App.jsx actually mounts this module under the redesign layout.
 *
 * Vitest runs in node (no effects), so <Navigate> is verified as the matched route's
 * element rather than by following it in a browser.
 */
import fs from "node:fs";
import path from "node:path";
import React from "react";
import { describe, expect, test } from "vitest";
import { matchRoutes, Navigate } from "react-router-dom";
import {
  redesignRouteObjects,
  redesignLazyPages,
  loadRedesignPageModule,
  SETTINGS_REDESIGN_REDIRECTS,
  REDESIGN_ROUTES,
  REDESIGN_PAGE_MODULES,
} from "./settingsRedesignRoutes";
import SettingsRedesignPlaceholder from "./SettingsRedesignPlaceholder";

const Stub = (text) => () => React.createElement("div", null, text);
const stubPages = {
  shop: Stub("SHOP"),
  branch: Stub("BRANCH"),
  staff: Stub("STAFF"),
  receipt: Stub("RECEIPT"),
  returns: Stub("RETURNS"),
  channels: Stub("CHANNELS"),
  notifications: Stub("NOTIFICATIONS"),
  account: Stub("ACCOUNT"),
  security: Stub("SECURITY"),
  advanced: {
    einvoice: Stub("ADV-EINVOICE"),
    barcode: Stub("ADV-BARCODE"),
    billing: Stub("ADV-BILLING"),
    activity: Stub("ADV-ACTIVITY"),
    api: Stub("ADV-API"),
  },
};

const routes = () => redesignRouteObjects(stubPages);

/** The matched leaf for a path: { path, element } of the last match. */
function matched(pathname) {
  const matches = matchRoutes(routes(), pathname);
  expect(matches, `nothing matched ${pathname}`).not.toBeNull();
  return matches[matches.length - 1].route;
}

function redirectTarget(pathname) {
  const route = matched(pathname);
  expect(route.element.type, `${pathname} should be a redirect`).toBe(Navigate);
  return route.element.props.to;
}

describe("new routes resolve", () => {
  test("every new route matches and renders its page, not a redirect", () => {
    for (const route of REDESIGN_ROUTES) {
      const hit = matched(route);
      expect(hit.element.type).not.toBe(Navigate);
    }
  });

  test("/settings redirects to /settings/shop", () => {
    expect(redirectTarget("/settings")).toBe("/settings/shop");
  });

  test("shop/account function pages mount with their page prop (one function per page)", () => {
    const shopPages = {
      "/settings/shop": "general",
      "/settings/shop/hours": "hours",
      "/settings/shop/branches": "branches",
      "/settings/shop/inventory": "inventory",
      "/settings/shop/purchasing": "purchasing",
      "/settings/shop/catalog": "catalog",
      "/settings/shop/policies": "policies",
      "/settings/shop/approvals": "approvals",
      "/settings/shop/history": "history",
      "/settings/shop/advanced": "advanced",
    };
    for (const [route, page] of Object.entries(shopPages)) {
      expect(matched(route).element.props.page, route).toBe(page);
    }
    const accountPages = {
      "/settings/account": "profile",
      "/settings/account/closure": "closure",
    };
    for (const [route, page] of Object.entries(accountPages)) {
      expect(matched(route).element.props.page, route).toBe(page);
    }
  });

  test("security is its own area; each function route passes its section", () => {
    expect(matched("/settings/security").element.type).not.toBe(Navigate);
    expect(matched("/settings/security/password").element.props.section).toBe("password");
    expect(matched("/settings/channels/manual-connect").element.props.section).toBe("manual");
    expect(matched("/settings/notifications/sounds").element.props.section).toBe("sounds");
    // Function slugs are not swallowed by the :channel deep link.
    expect(matched("/settings/channels/messenger-profile").path).toBe(
      "/settings/channels/messenger-profile"
    );
    expect(matched("/settings/channels/whatsapp").path).toBe("/settings/channels/:channel");
  });

  test("branch detail is a level-3 drill-in under shop", () => {
    const hit = matched("/settings/shop/branches/br-1");
    expect(hit.path).toBe("/settings/shop/branches/:branchId");
    expect(hit.element.type).not.toBe(Navigate);
  });
});

describe("old → new redirects", () => {
  test("every redirect in the brief's table resolves to its target", () => {
    const expected = {
      "/settings/profile": "/settings/account",
      "/settings/workspace": "/settings/shop",
      "/settings/workspace/data": "/settings/shop",
      "/settings/team/members": "/settings/staff",
      "/settings/locations/all-branches": "/settings/shop/branches",
      "/settings/account/security": "/settings/security",
      "/settings/account/devices": "/settings/security/devices",
      "/settings/account/email": "/settings/security/email",
      "/settings/account/security-policies": "/settings/security/policies",
      "/settings/account/privacy": "/settings/security/privacy",
      "/settings/email": "/settings/security/email",
      "/settings/login": "/settings/security/devices",
      "/settings/all": "/settings/shop/advanced",
      "/settings/advanced/activity": "/settings/shop/history",
      "/settings/store/working-hours": "/settings/shop/hours",
      "/settings/billing": "/settings/advanced/billing",
      "/settings/billing/current-plan": "/settings/advanced/billing",
      "/settings/einvoice": "/settings/advanced/einvoice",
      "/settings/einvoice/connection": "/settings/advanced/einvoice",
      "/settings/usage": "/settings/agents",
      "/settings/pos": "/settings/staff",
      "/settings/pos/pos-settings": "/settings/staff",
      "/settings/pos/registers-and-devices": "/settings/advanced/barcode/devices",
      "/settings/pos/devices": "/settings/advanced/barcode/devices",
      "/settings/pos/collection-methods": "/settings/receipt/payments",
      "/settings/pos/shifts": "/settings/staff/shift-cash",
      "/settings/pos/cash-movement": "/settings/staff/shift-cash",
      "/settings/pos/invoices-and-receipts": "/settings/receipt",
      "/settings/pos/print": "/settings/receipt",
      "/settings/pos/shop": "/settings/shop",
      "/settings/pos/policy": "/settings/returns",
      "/settings/pos/einvoice": "/settings/advanced/einvoice",
    };
    for (const [from, to] of Object.entries(expected)) {
      expect(redirectTarget(from), from).toBe(to);
    }
  });

  test("legacy billing pages land on their function page", () => {
    expect(redirectTarget("/settings/billing/invoices")).toBe("/settings/advanced/billing/invoices");
    expect(redirectTarget("/settings/billing/renewal")).toBe("/settings/advanced/billing/renewal");
  });

  test("an unknown sub-address lands on its own area page, not the shop page", () => {
    expect(redirectTarget("/settings/staff/whatever")).toBe("/settings/staff");
    expect(redirectTarget("/settings/receipt/whatever")).toBe("/settings/receipt");
    expect(redirectTarget("/settings/returns/whatever")).toBe("/settings/returns");
    expect(redirectTarget("/settings/advanced/billing/whatever")).toBe("/settings/advanced/billing");
    expect(redirectTarget("/settings/advanced/barcode/whatever")).toBe("/settings/advanced/barcode");
    expect(redirectTarget("/settings/advanced/einvoice/whatever")).toBe("/settings/advanced/einvoice");
  });

  test("a POS sub-route with no clean target falls back to /settings/staff", () => {
    expect(redirectTarget("/settings/pos/whatever-new")).toBe("/settings/staff");
  });

  test("the redirect table data matches the route objects (one source of truth)", () => {
    for (const { from, to } of SETTINGS_REDESIGN_REDIRECTS) {
      expect(redirectTarget(from), from).toBe(to);
    }
  });
});

describe("einvoice receipts queue stays alive, unlisted", () => {
  test("/settings/einvoice/receipts is NOT a redirect — the queue keeps rendering", () => {
    const hit = matched("/settings/einvoice/receipts");
    expect(hit.element.type).not.toBe(Navigate);
  });

  test("other einvoice pages redirect to advanced/einvoice", () => {
    expect(redirectTarget("/settings/einvoice/identity")).toBe("/settings/advanced/einvoice/identity");
    expect(redirectTarget("/settings/einvoice/defaults")).toBe("/settings/advanced/einvoice/defaults");
    expect(redirectTarget("/settings/einvoice/invoice-defaults")).toBe(
      "/settings/advanced/einvoice",
    );
  });
});

describe("every mapped redesign page module is real (UX-pass Part 2 #3)", () => {
  // Regression: REDESIGN_PAGE_MODULES guessed *Page file names that never
  // existed, so the variable import rejected for ALL 12 pages and every
  // owner got the «قيد التجهيز» placeholder on production. The mapping must
  // name files that exist and load to the real page, never the placeholder.
  test("every mapped module file exists on disk", () => {
    for (const [route, fileName] of Object.entries(REDESIGN_PAGE_MODULES)) {
      const file = path.resolve(__dirname, "../../../pages/settings/redesign", `${fileName}.jsx`);
      expect(fs.existsSync(file), `${route} -> ${fileName}.jsx`).toBe(true);
    }
  });

  // Importing all 12 real pages pulls their whole dependency graphs.
  test("every mapped module loads the real page, not the placeholder", async () => {
    const entries = Object.entries(REDESIGN_PAGE_MODULES);
    const mods = await Promise.all(entries.map(([, fileName]) => loadRedesignPageModule(fileName)));
    entries.forEach(([route], i) => {
      const mod = mods[i];
      expect(typeof mod.default, route).toBe("function");
      expect(mod.default, `${route} fell back to the placeholder`).not.toBe(
        SettingsRedesignPlaceholder,
      );
    });
  }, 60000);
});

describe("sibling pages load lazily and tolerate absence", () => {
  test("a genuinely missing module resolves to the placeholder, never throws", async () => {
    const mod = await loadRedesignPageModule("NoSuchSettingsPageXYZ");
    expect(typeof mod.default).toBe("function");
    const { I18nProvider } = await import("@/lib/i18n");
    const { MemoryRouter } = await import("react-router-dom");
    const html = await import("react-dom/server").then((m) =>
      m.renderToStaticMarkup(
        React.createElement(
          I18nProvider,
          { forceLang: "ar" },
          React.createElement(
            MemoryRouter,
            { initialEntries: ["/settings/shop"] },
            React.createElement(mod.default),
          ),
        ),
      ),
    );
    expect(html).toMatch(/غير متاحة الآن/);
    expect(html).not.toMatch(/قيد التجهيز/);
  });

  test("the lazy page map covers every new route's page", () => {
    for (const key of ["shop", "branch", "staff", "receipt", "returns", "channels", "notifications", "account", "security"]) {
      expect(redesignLazyPages[key], key).toBeTruthy();
    }
    for (const key of ["einvoice", "barcode", "billing"]) {
      expect(redesignLazyPages.advanced[key], `advanced/${key}`).toBeTruthy();
    }
  });
});

describe("App.jsx mounts the redesign shell", () => {
  test("App.jsx renders the redesign routes under the redesign layout", () => {
    const app = fs.readFileSync(
      path.resolve(__dirname, "../../../App.jsx"),
      "utf8",
    );
    expect(app).toContain("SettingsRedesignLayout");
    expect(app).toContain("redesignLazyPages");
    // The old 5-group sidebar layout no longer wraps the settings routes.
    expect(app).not.toMatch(/<Route element=\{<SettingsLayout \/>\}>/);
  });

  test("every redirect in the module table is a literal <Route> in App.jsx (anti-drift)", () => {
    const app = fs.readFileSync(
      path.resolve(__dirname, "../../../App.jsx"),
      "utf8",
    );
    // Literal Navigate routes in App.jsx, parsed as (path, to) pairs.
    const literal = new Map(
      [...app.matchAll(/<Route path="([^"]+)" element=\{<Navigate to="([^"]+)" replace \/>\} \/>/g)].map(
        (m) => [m[1], m[2]],
      ),
    );
    for (const { from, to } of SETTINGS_REDESIGN_REDIRECTS) {
      expect(literal.get(from), `App.jsx is missing the ${from} redirect`).toBe(to);
    }
  });

  test("every new route is a literal <Route> in App.jsx (anti-drift)", () => {
    const app = fs.readFileSync(
      path.resolve(__dirname, "../../../App.jsx"),
      "utf8",
    );
    const literalPaths = new Set(
      [...app.matchAll(/<Route path="([^"]+)"/g)].map((m) => m[1]),
    );
    for (const route of REDESIGN_ROUTES) {
      expect(literalPaths.has(route), `App.jsx is missing ${route}`).toBe(true);
    }
    expect(literalPaths.has("/settings/einvoice/receipts")).toBe(true);
  });
});
