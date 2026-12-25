// @vitest-environment jsdom
/**
 * Consent switches fail closed (item 9): a failed fetch means the
 * state is UNKNOWN — switches disabled with an honest error and a
 * retry, never silently all-off and toggleable.
 */
import React from "react";
vi.setConfig({ testTimeout: 20000 });
import { expect, test, vi, beforeEach } from "vitest";
import { cleanup, render, screen, fireEvent } from "@testing-library/react";
import { I18nProvider } from "@/lib/i18n";
import CustomerProfileExtras from "./CustomerProfileExtras";

const { apiMock } = vi.hoisted(() => ({ apiMock: vi.fn() }));
vi.mock("@/lib/api", () => ({ api: apiMock }));

beforeEach(() => {
  cleanup();
  apiMock.mockReset();
});

function renderExtras() {
  return render(
    <I18nProvider forceLang="ar">
      <CustomerProfileExtras customerId="c-1" profileExtra={{}} addresses={[]} canWrite />
    </I18nProvider>,
  );
}

test("consent fetch failure: switches disabled, unknown, retry recovers", async () => {
  let attempt = 0;
  apiMock.mockImplementation((path) => {
    if (String(path).startsWith("/privacy/consents")) {
      attempt += 1;
      if (attempt === 1) return Promise.reject(new Error("الخادم مش بيرد"));
      return Promise.resolve([
        { id: "k-1", channel: "whatsapp", purpose: "marketing", status: "granted" },
      ]);
    }
    return Promise.reject(new Error(`unexpected ${path}`));
  });
  renderExtras();

  expect(await screen.findByText("الخادم مش بيرد")).toBeTruthy();
  const switches = screen.getAllByRole("switch");
  expect(switches.length).toBe(2) // only gate-enforced switches (marketing + ai_processing);
  for (const sw of switches) expect(sw.disabled).toBe(true);
  expect(screen.getAllByText(/غير معروف/).length).toBeGreaterThan(0);

  fireEvent.click(screen.getByRole("button", { name: "إعادة المحاولة" }));

  const service = await screen.findByRole("switch", { name: /عروض وتسويق/ });
  await vi.waitFor(() => expect(service.disabled).toBe(false));
  expect(service.getAttribute("aria-checked")).toBe("true");
});

test("consent loads granted state and toggles through the API", async () => {
  apiMock.mockImplementation((path, opts = {}) => {
    const p = String(path);
    if (p.startsWith("/privacy/consents") && !opts.method) {
      return Promise.resolve([
        { id: "k-1", channel: "whatsapp", purpose: "marketing", status: "granted" },
      ]);
    }
    if (p === "/privacy/consents/k-1/revoke") return Promise.resolve({});
    return Promise.reject(new Error(`unexpected ${p}`));
  });
  renderExtras();
  const marketing = await screen.findByRole("switch", { name: "واتساب — عروض وتسويق" });
  await vi.waitFor(() => expect(marketing.disabled).toBe(false));
  expect(marketing.getAttribute("aria-checked")).toBe("true");
  fireEvent.click(marketing);
  await vi.waitFor(() => {
    expect(apiMock.mock.calls.some(([p]) => String(p).includes("/revoke"))).toBe(true);
  });
});
