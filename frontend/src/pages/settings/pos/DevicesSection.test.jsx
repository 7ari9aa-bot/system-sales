// @vitest-environment jsdom
/**
 * W4 phase 2: the registers-and-devices page renders the profiles and
 * registers the backend reports, edits a profile in place, and creates a
 * profile — after the page moved onto the settings design system (Radix
 * selects, Field labels, SettingsToggle) instead of raw inputs.
 *
 * The page carries two "Name" fields (new profile, new register) and two
 * "Warehouse" selects, so the lookups below index into DOM order: the
 * profiles card precedes the registers card. The Radix warehouse pick is
 * driven with pointerDown + option click, the way the primitive opens.
 */
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

vi.setConfig({ testTimeout: 120000 });

const apiState = vi.hoisted(() => ({ calls: [] }));

const profiles = [
  {
    id: "p1",
    name: "Main",
    code: "MAIN",
    warehouse_id: "w1",
    default_customer_id: "c1",
    max_discount_pct: 10,
    require_customer: false,
    is_active: true,
  },
];

vi.mock("@/lib/api", () => ({ getWorkspaceScope: () => ({}),
  api: vi.fn(async (path, opts = {}) => {
    apiState.calls.push({ path, ...opts });
    if (path === "/pos/profiles") {
      if (opts.method === "POST") return { id: "p2", ...opts.body };
      return [...profiles];
    }
    if (path === "/pos/registers") {
      if (opts.method === "POST") return { id: "r2", ...opts.body };
      return [{ id: "r1", name: "Till 1", code: "T1", warehouse_id: "w1", profile_id: "p1" }];
    }
    if (path === "/warehouses?limit=200") return [{ id: "w1", name: "Main warehouse" }];
    if (path === "/customers?limit=100") return [{ id: "c1", name: "Walk-in" }];
    if (path === "/users") return [{ id: "u1", full_name: "Sara", email: "sara@x.com", role_code: "cashier" }];
    if (path === "/pos/profiles/p1/users") return [{ user_id: "u1", full_name: "Sara" }];
    if (path === "/pos/profiles/p1" && opts.method === "PATCH") return { ...profiles[0], ...opts.body };
    return [];
  }),
}));

const tFn = vi.hoisted(() => (key, fallback) => fallback ?? key);

vi.mock("@/lib/i18n", () => ({
  useT: () => tFn,
  useOptionalT: () => tFn,
  useI18n: () => ({ lang: "ar" }),
}));

import DevicesSection from "./DevicesSection";

// jsdom has no pointer-capture API; Radix Select calls it when the
// trigger opens, so the stubs below keep the interaction testable.
if (typeof window !== "undefined") {
  window.HTMLElement.prototype.hasPointerCapture = () => false;
  window.HTMLElement.prototype.setPointerCapture = () => {};
  window.HTMLElement.prototype.releasePointerCapture = () => {};
  window.HTMLElement.prototype.scrollIntoView = () => {};
}

afterEach(() => {
  cleanup();
  apiState.calls.length = 0;
});

async function loaded() {
  render(<DevicesSection />);
  await waitFor(() => expect(screen.getByText("Cashier profiles")).toBeTruthy());
  await waitFor(() => expect(screen.getByText("Registers")).toBeTruthy());
}

async function pickOption(trigger, optionText) {
  // Radix opens the trigger only for a mouse pointerDown (button 0);
  // jsdom's PointerEvent defaults pointerType to "".
  fireEvent.pointerDown(trigger, { pointerType: "mouse", button: 0 });
  const option = await screen.findByRole("option", { name: optionText });
  fireEvent.click(option);
}

describe("DevicesSection", () => {
  it("lists the profiles and registers the backend reports", async () => {
    await loaded();
    expect(
      screen.getByText((_, el) => el?.textContent === "Main (MAIN)")
    ).toBeTruthy();
    expect(
      screen.getByText((_, el) => el?.textContent === "Till 1 (T1)")
    ).toBeTruthy();
    expect(screen.getByText("Sara")).toBeTruthy();
  });

  it("edits a profile name in place and saves it", async () => {
    await loaded();
    fireEvent.click(screen.getByText("Edit"));
    fireEvent.change(screen.getByDisplayValue("Main"), { target: { value: "Main hall" } });
    fireEvent.click(screen.getByText("Save"));
    await waitFor(() =>
      expect(
        apiState.calls.some(
          (c) => c.path === "/pos/profiles/p1" && c.method === "PATCH" && c.body?.name === "Main hall"
        )
      ).toBe(true)
    );
  });

  it("creates a profile from the new-profile form", async () => {
    await loaded();
    fireEvent.click(screen.getByText("New profile"));
    // The profiles card precedes the registers card, so the first "Name"
    // field and the first "Warehouse" select belong to this form.
    fireEvent.change(screen.getAllByPlaceholderText("Name")[0], { target: { value: "Branch" } });
    fireEvent.change(screen.getAllByPlaceholderText("Code (e.g. MAIN)")[0], {
      target: { value: "BR" },
    });
    await pickOption(screen.getAllByLabelText("Warehouse")[0], "Main warehouse");
    fireEvent.click(screen.getByText("Create profile"));
    await waitFor(() =>
      expect(
        apiState.calls.some(
          (c) =>
            c.path === "/pos/profiles" &&
            c.method === "POST" &&
            c.body?.name === "Branch" &&
            c.body?.code === "BR" &&
            c.body?.warehouse_id === "w1"
        )
      ).toBe(true)
    );
  });
});
