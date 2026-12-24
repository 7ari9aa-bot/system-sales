/**
 * Failing-first: Advanced — barcode (الباركود والطابعة).
 *
 * Only what the backend has: barcode format (print.barcode_format), the
 * label size and show-price choices label printing opens on
 * (print.label_size, print.label_show_price — read by receipt_settings and
 * saved back by the label dialogs), and auto-generating a barcode for a new
 * product (catalog.barcode_auto_generate). Auto-print-label has NO backend
 * key or endpoint, so it is NOT rendered — a control with no reader is a
 * dead control. Registers/devices compose here via W2's RegistersDevicesPanel
 * (re-export of the existing DevicesSection), rendered inline below the
 * barcode rows.
 */
import React from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { MemoryRouter } from "react-router-dom";
import { describe, expect, test, vi, beforeEach } from "vitest";
import { I18nProvider } from "@/lib/i18n";
import AdvancedBarcodeSettings, { BARCODE_FORMATS } from "./AdvancedBarcodeSettings";

let registryState;
vi.mock("./useRegistryAutosave", () => ({
  useRegistryAutosave: () => registryState,
}));

beforeEach(() => {
  registryState = {
    values: { "print.barcode_format": "code128", "catalog.barcode_auto_generate": false },
    loading: false,
    loaded: true,
    error: "",
    savedKey: "",
    savingKey: "",
    saveKey: vi.fn(() => Promise.resolve()),
    setLocal: vi.fn(),
  };
});

vi.mock("@/lib/api", () => ({ getWorkspaceScope: () => ({}),
  api: vi.fn(() => Promise.resolve(null)),
}));

const render = (page) =>
  renderToStaticMarkup(
    <MemoryRouter>
      <I18nProvider forceLang="ar">
        <AdvancedBarcodeSettings page={page} />
      </I18nProvider>
    </MemoryRouter>
  );

describe("barcode formats", () => {
  test("the four real formats, matching the registry's allowed values", () => {
    expect(BARCODE_FORMATS.map((f) => f.value)).toEqual(["code128", "ean13", "upc_a", "qr"]);
  });
  test("format control restored — label printing consumes print.barcode_format", () => {
    expect(render()).toContain('data-testid="rd-barcode-format"');
  });
});

describe("AdvancedBarcodeSettings (redesign)", () => {
  test("renders barcode format + auto-generate", () => {
    const html = render();
    expect(html).toContain('data-testid="rd-barcode-auto_generate"');
  });

  test("registers/devices have their own page, linked from barcode", () => {
    const html = render();
    expect(html).toContain('href="/settings/advanced/barcode/devices"');
    expect(html).not.toContain('data-testid="rd-barcode-registers"');
    expect(html).not.toContain('href="/settings/pos/registers-and-devices"');
    expect(render("devices")).toContain('data-testid="rd-barcode-registers"');
  });

  test("label-size + show-price controls render (real registry keys); no auto-print control", () => {
    const html = render();
    expect(html).toContain('data-testid="rd-barcode-label-size"');
    expect(html).toContain('value="38x25"');
    expect(html).toContain('value="50x30"');
    expect(html).toContain('value="a4"');
    expect(html).toContain('data-testid="rd-barcode-label-show-price"');
    expect(html).not.toContain('data-testid="rd-barcode-auto_print"');
  });
});
