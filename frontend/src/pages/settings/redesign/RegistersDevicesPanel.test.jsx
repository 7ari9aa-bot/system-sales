/**
 * Failing-first: RegistersDevicesPanel (W2's re-export, composed into the
 * Advanced barcode page on resume).
 *
 * The panel is a thin re-export of the existing DevicesSection
 * (pos/registers-and-devices) — this test proves the re-export actually
 * resolves to that section (its cashier-profiles heading renders), so a
 * broken copy from W2's branch would fail here instead of silently
 * rendering nothing on the barcode page.
 */
import React from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, test, vi } from "vitest";
import { I18nProvider } from "@/lib/i18n";
import { RegistersDevicesPanel } from "./RegistersDevicesPanel";
import DevicesSection from "../pos/DevicesSection";

vi.mock("@/lib/api", () => ({ getWorkspaceScope: () => ({}),
  api: vi.fn(() => Promise.resolve(null)),
}));

describe("RegistersDevicesPanel", () => {
  test("re-exports DevicesSection", () => {
    expect(RegistersDevicesPanel).toBe(DevicesSection);
  });

  test("renders the cashier-profiles section", () => {
    const html = renderToStaticMarkup(
      <I18nProvider>
        <RegistersDevicesPanel />
      </I18nProvider>
    );
    // The profiles heading (test env renders the English text).
    expect(html).toContain("Cashier profiles");
  });
});
