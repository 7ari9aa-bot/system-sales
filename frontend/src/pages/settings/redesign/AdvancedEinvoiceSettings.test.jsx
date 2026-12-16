/**
 * Failing-first: Advanced — e-invoicing (الـفوترة الإلكترونية).
 *
 * One home for e-invoicing: connection status + one-step connect
 * (einvoice.eta_enabled) + VAT-registered toggle (business_profiles
 * vat_status via PUT /taxation/profile) + invoice defaults (6 keys) +
 * einvoice.warn_hours_before_deadline moved here from the receipts queue.
 * The receipts queue itself stays at /settings/einvoice/receipts, unlisted,
 * linked as «قائمة الإيصالات». Tax treatment lives on W2's receipt page,
 * not here.
 */
import React from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { MemoryRouter } from "react-router-dom";
import { describe, expect, test, vi, beforeEach } from "vitest";
import { I18nProvider } from "@/lib/i18n";
import AdvancedEinvoiceSettings, { saveVatStatus } from "./AdvancedEinvoiceSettings";

let registryState;
vi.mock("./useRegistryAutosave", () => ({
  useRegistryAutosave: () => registryState,
}));

beforeEach(() => {
  registryState = {
    values: {
      "einvoice.eta_enabled": false,
      "einvoice.prices_include_vat": true,
      "einvoice.vat_category": "taxable",
      "einvoice.default_payment_method": "C",
      "einvoice.split_payment_rule": "largest",
      "einvoice.unit_code": "EA",
      "einvoice.delivery_mode": "FC",
      "einvoice.warn_hours_before_deadline": 24,
    },
    loading: false,
    error: "",
    savedKey: "",
    savingKey: "",
    saveKey: vi.fn(() => Promise.resolve()),
    setLocal: vi.fn(),
  };
});

vi.mock("@/lib/api", () => ({ getWorkspaceScope: () => ({}),
  api: vi.fn((path) => {
    if (path === "/taxation/profile") return Promise.resolve({ vat_status: "not_registered" });
    if (path === "/einvoice/devices") return Promise.resolve({ items: [] });
    return Promise.resolve(null);
  }),
}));

const render = (page) =>
  renderToStaticMarkup(
    <MemoryRouter>
      <I18nProvider>
        <AdvancedEinvoiceSettings page={page} />
      </I18nProvider>
    </MemoryRouter>
  );

describe("AdvancedEinvoiceSettings (redesign)", () => {
  test("renders connection status + one-step connect", () => {
    const html = render();
    expect(html).toContain('data-testid="rd-einvoice-connect"');
    expect(html).toContain('data-testid="rd-einvoice-status"');
  });

  test("renders the VAT-registered toggle", () => {
    const html = render();
    expect(html).toContain('data-testid="rd-einvoice-vat"');
  });

  test("renders the six invoice-default controls on their own page", () => {
    const html = render("defaults");
    expect(html).toContain('data-testid="rd-einvoice-prices_include_vat"');
    expect(html).toContain('data-testid="rd-einvoice-vat_category"');
    expect(html).toContain('data-testid="rd-einvoice-default_payment_method"');
    expect(html).toContain('data-testid="rd-einvoice-split_payment_rule"');
    expect(html).toContain('data-testid="rd-einvoice-unit_code"');
    expect(html).toContain('data-testid="rd-einvoice-delivery_mode"');
  });

  test("renders warn-hours on the defaults page", () => {
    const html = render("defaults");
    expect(html).toContain('data-testid="rd-einvoice-warn_hours"');
  });

  test("identity, defaults and receipts each have their own page, linked from connection", () => {
    const html = renderToStaticMarkup(
      <MemoryRouter>
        <I18nProvider forceLang="ar">
          <AdvancedEinvoiceSettings />
        </I18nProvider>
      </MemoryRouter>
    );
    expect(html).toContain('href="/settings/advanced/einvoice/identity"');
    expect(html).toContain('href="/settings/advanced/einvoice/defaults"');
    expect(html).toContain('href="/settings/advanced/einvoice/receipts"');
    // Not stacked on the connection page.
    expect(html).not.toContain('data-testid="rd-einvoice-receipts"');
    expect(html).not.toContain('data-testid="rd-einvoice-settings_confirmed"');
    expect(render("defaults")).toContain('data-testid="rd-einvoice-settings_confirmed"');
    expect(render("receipts")).toContain('data-testid="rd-einvoice-receipts"');
  });
});

describe("saveVatStatus", () => {
  test("PUTs vat_status to /taxation/profile", async () => {
    const api = vi.fn(() => Promise.resolve({}));
    await saveVatStatus(api, "registered");
    expect(api).toHaveBeenCalledWith("/taxation/profile", {
      method: "PUT",
      body: { vat_status: "registered" },
    });
    await saveVatStatus(api, "not_registered");
    expect(api).toHaveBeenCalledWith("/taxation/profile", {
      method: "PUT",
      body: { vat_status: "not_registered" },
    });
  });

  test("refuses any other value — the profile only knows two states", async () => {
    const api = vi.fn(() => Promise.resolve({}));
    await expect(saveVatStatus(api, "maybe")).rejects.toThrow();
    expect(api).not.toHaveBeenCalled();
  });
});
