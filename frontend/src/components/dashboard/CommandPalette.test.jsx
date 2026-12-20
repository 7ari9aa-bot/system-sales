// @vitest-environment jsdom
/**
 * Ctrl+K palette: keyboard-first open/close, grouped server results,
 * honest empty/error states, plan-locked entry routing to plans.
 */
import React from "react";
import { afterEach, beforeEach, describe, expect, test, vi } from "vitest";
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter, Route, Routes, useLocation } from "react-router-dom";
import { I18nProvider } from "@/lib/i18n";
import CommandPalette from "./CommandPalette";

const { apiMock, gateMock } = vi.hoisted(() => ({ apiMock: vi.fn(), gateMock: vi.fn() }));
vi.mock("@/lib/api", () => ({ api: apiMock }));
vi.mock("@/lib/AuthContext", () => ({
  useAuth: () => ({
    user: { is_platform_admin: false },
    activeApp: { vertical: "apparel", workspace_id: "ws-1" },
  }),
}));
vi.mock("@/hooks/useApplicationPlanGate", () => ({ default: gateMock }));

function LocationProbe() {
  const { pathname, search } = useLocation();
  return <div data-testid="location">{pathname + search}</div>;
}

function renderPalette() {
  return render(
    <I18nProvider forceLang="ar">
      <MemoryRouter initialEntries={["/dashboard"]}>
        <CommandPalette />
        <LocationProbe />
        <Routes>
          <Route path="*" element={null} />
        </Routes>
      </MemoryRouter>
    </I18nProvider>,
  );
}

function openPalette() {
  // Arabic keyboard layout: the physical K key reports key «ن»; only
  // event.code identifies it.
  fireEvent.keyDown(window, { key: "ن", code: "KeyK", ctrlKey: true });
}

beforeEach(() => {
  apiMock.mockReset();
  gateMock.mockReturnValue({ locked: false, label: "", color: null, billingUrl: "/settings/plan" });
  Element.prototype.scrollIntoView = vi.fn();
});
afterEach(() => cleanup());

describe("CommandPalette", () => {
  test("Ctrl+K opens with pages only (no invented recents), Esc closes", async () => {
    renderPalette();
    openPalette();
    expect(await screen.findByPlaceholderText(/ابحث عن منتج/)).toBeTruthy();
    expect(screen.getByText("الصفحات والإجراءات")).toBeTruthy();
    expect(apiMock).not.toHaveBeenCalled();
    fireEvent.keyDown(document, { key: "Escape" });
    await waitFor(() => expect(screen.queryByPlaceholderText(/ابحث عن منتج/)).toBeNull());
  });

  test("typing searches the server and groups hits with type labels", async () => {
    apiMock.mockResolvedValue([
      { entity_type: "product", entity_id: "p1", title: "حقيبة جلد", snippet: "SKU-1 · بيج" },
      { entity_type: "order", entity_id: "o1", title: "ORD-002999", snippet: "حقيبة الشتاء" },
      { entity_type: "conversation", entity_id: "c1", title: "حقيبة الشتاء", snippet: "whatsapp" },
    ]);
    renderPalette();
    openPalette();
    const input = await screen.findByPlaceholderText(/ابحث عن منتج/);
    fireEvent.change(input, { target: { value: "حقيبه" } });
    expect(await screen.findByText("حقيبة جلد")).toBeTruthy();
    expect(screen.getByText("المنتجات")).toBeTruthy();
    expect(screen.getByText("الطلبات والفواتير")).toBeTruthy();
    expect(screen.getByText("المحادثات")).toBeTruthy();
    expect(screen.getByText("واتساب")).toBeTruthy();
    expect(apiMock).toHaveBeenCalledWith(
      expect.stringContaining("/search?q="),
      expect.objectContaining({ signal: expect.anything() }),
    );
    expect(apiMock.mock.calls[0][0]).toContain("per_group=5");

    // Enter on the highlighted row navigates (first row = matching page
    // or first hit); clicking the order opens that order.
    fireEvent.click(screen.getByText("ORD-002999"));
    await waitFor(() =>
      expect(screen.getByTestId("location").textContent).toBe("/orders?order=o1"),
    );
  });

  test("arrow keys move the highlight and Enter opens the row", async () => {
    apiMock.mockResolvedValue([
      { entity_type: "customer", entity_id: "cu1", title: "سارة خالد", snippet: null },
      { entity_type: "customer", entity_id: "cu2", title: "سارة منى", snippet: null },
    ]);
    renderPalette();
    openPalette();
    const input = await screen.findByPlaceholderText(/ابحث عن منتج/);
    fireEvent.change(input, { target: { value: "سارة" } });
    expect(await screen.findByText("سارة خالد")).toBeTruthy();
    // Pages matching «سارة» are none, so the first customer is
    // highlighted; ArrowDown must actually move to the second.
    fireEvent.keyDown(input, { key: "ArrowDown" });
    fireEvent.keyDown(input, { key: "Enter" });
    await waitFor(() =>
      expect(screen.getByTestId("location").textContent).toBe("/customers?customer=cu2"),
    );
  });

  test("Cmd+K by physical code opens too; input is capped at the server limit", async () => {
    renderPalette();
    fireEvent.keyDown(window, { key: "ن", code: "KeyK", metaKey: true });
    const input = await screen.findByPlaceholderText(/ابحث عن منتج/);
    expect(input.maxLength).toBe(200);
  });

  test("stale hits stay with a busy indicator; errors are friendly, never raw", async () => {
    apiMock.mockResolvedValueOnce([
      { entity_type: "customer", entity_id: "cu1", title: "سارة خالد", snippet: null },
    ]);
    renderPalette();
    openPalette();
    const input = await screen.findByPlaceholderText(/ابحث عن منتج/);
    fireEvent.change(input, { target: { value: "سارة" } });
    expect(await screen.findByText("سارة خالد")).toBeTruthy();

    let rejectSearch;
    apiMock.mockImplementationOnce(
      () =>
        new Promise((_resolve, reject) => {
          rejectSearch = reject;
        }),
    );
    fireEvent.change(input, { target: { value: "سارة خ" } });
    // Previous hits remain visible while the new search runs, and the
    // busy state is announced instead of silently stale results.
    expect(await screen.findByRole("status")).toBeTruthy();
    expect(screen.getByText("سارة خالد")).toBeTruthy();
    await waitFor(() => expect(apiMock.mock.calls.length).toBe(2));

    rejectSearch(new Error("422: q String should have at most 200 characters"));
    expect(await screen.findByRole("alert")).toBeTruthy();
    expect(screen.getByText(/تعذّر البحث الآن/)).toBeTruthy();
    expect(screen.queryByText(/422/)).toBeNull();
  });

  test("empty results say so honestly; a failed search offers retry", async () => {
    apiMock.mockResolvedValue([]);
    renderPalette();
    openPalette();
    const input = await screen.findByPlaceholderText(/ابحث عن منتج/);
    fireEvent.change(input, { target: { value: "zzzz" } });
    expect(await screen.findByText("لا توجد نتائج مطابقة.")).toBeTruthy();

    apiMock.mockRejectedValue(new Error("تعذّر البحث الآن."));
    fireEvent.change(input, { target: { value: "yyyy" } });
    expect(await screen.findByRole("alert")).toBeTruthy();
    expect(screen.getByText(/حاول مرة أخرى/)).toBeTruthy();
  });

  test("plan-locked marketing entry shows lock + plan and routes to plans", async () => {
    gateMock.mockReturnValue({
      locked: true,
      label: "الأعمال",
      color: { bg: "#fdf0d5", fg: "#b45309", border: "#fcd34d" },
      billingUrl: "/settings/plan?tab=compare&plan=business",
    });
    renderPalette();
    openPalette();
    const input = await screen.findByPlaceholderText(/ابحث عن منتج/);
    fireEvent.change(input, { target: { value: "تسويق" } });
    const locked = await screen.findByTestId("palette-page-locked");
    expect(locked.textContent).toContain("الأعمال");
    fireEvent.click(locked);
    await waitFor(() =>
      expect(screen.getByTestId("location").textContent).toContain("/settings/plan"),
    );
  });

  test("Enter on the locked entry routes to plans, not the locked page", async () => {
    gateMock.mockReturnValue({
      locked: true,
      label: "الأعمال",
      color: { bg: "#fdf0d5", fg: "#b45309", border: "#fcd34d" },
      billingUrl: "/settings/plan?tab=compare&plan=business",
    });
    apiMock.mockResolvedValue([]);
    renderPalette();
    openPalette();
    const input = await screen.findByPlaceholderText(/ابحث عن منتج/);
    fireEvent.change(input, { target: { value: "تسويق" } });
    expect(await screen.findByTestId("palette-page-locked")).toBeTruthy();
    fireEvent.keyDown(input, { key: "Enter" });
    await waitFor(() =>
      expect(screen.getByTestId("location").textContent).toContain("/settings/plan"),
    );
  });
});
