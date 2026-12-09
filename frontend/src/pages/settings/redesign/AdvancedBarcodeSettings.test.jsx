/**
 * Failing-first: Advanced — barcode (الباركود والطابعة).
 *
 * Only what the backend has: barcode format (print.barcode_format) and
 * auto-generating a barcode for a new product (catalog.barcode_auto_generate).
 * Label size, show-price-on-label and auto-print-label have NO backend key
 * or endpoint, so they are NOT rendered — a control with no reader is a dead
 * control. Registers/devices compose here via W2's RegistersDevicesPanel
 * (re-export of the existing DevicesSection), rendered inline below the
 * barcode rows.
 */
import React from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { MemoryRouter } from "react-router-dom";
import { describe, expect, test, vi, beforeEach } from "vitest";
import { I18nProvider } from "@/lib/i18n";
import AdvancedBarcodeSettings from "./AdvancedBarcodeSettings";

let registryState;
vi.mock("./useRegistryAutosave", () => ({
  useRegistryAutosave: () => registryState,
}));

beforeEach(() => {
  registryState = {
    values: { "catalog.barcode_auto_generate": false },
    loading: false,
    loaded: true,
    error: "",
    savedKey: "",
    savingKey: "",
    saveKey: vi.fn(() => Promise.resolve()),
    setLocal: vi.fn(),
  };
});

vi.mock("@/lib/api", () => ({
  api: vi.fn(() => Promise.resolve(null)),
}));

const render = () =>
  renderToStaticMarkup(
    <MemoryRouter>
      <I18nProvider forceLang="ar">
        <AdvancedBarcodeSettings />
      </I18nProvider>
    </MemoryRouter>
  );

describe("barcode format control removed", () => {
  test("print.barcode_format has no consumer — no format control is sold", () => {
    expect(render()).not.toContain('data-testid="rd-barcode-format"');
  });
});

describe("AdvancedBarcodeSettings (redesign)", () => {
  test("renders auto-generate", () => {
    const html = render();
    expect(html).toContain('data-testid="rd-barcode-auto_generate"');
  });

  test("registers/devices creation is folded inline (no link to the old route)", () => {
    const html = render();
    expect(html).toContain("أجهزة الكاشير");
    // FoldedSection mounts the panel only when opened.
    expect(html).not.toContain('data-testid="rd-barcode-registers"');
    expect(html).not.toContain('href="/settings/pos/registers-and-devices"');
  });

  test("NO label-size / show-price / auto-print controls (no backend for them)", () => {
    const html = render();
    expect(html).not.toContain('data-testid="rd-barcode-label_size"');
    expect(html).not.toContain('data-testid="rd-barcode-show_price"');
    expect(html).not.toContain('data-testid="rd-barcode-auto_print"');
  });
});
