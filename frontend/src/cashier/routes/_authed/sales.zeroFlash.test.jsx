// @vitest-environment jsdom
/** Speed round 2: sales stat chips must not flash 0 / 0 ج.م while the
 * first sales answer is pending — skeletons until loaded. */
import React from "react";
vi.setConfig({ testTimeout: 20000 });
import { expect, test, vi } from "vitest";
import { render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";

vi.mock("@/lib/i18n", () => ({ useT: () => (k, f) => (typeof f === "string" ? f : f?._fallback ?? k), useOptionalT: () => (k, f) => (typeof f === "string" ? f : f?._fallback ?? k) }));
vi.mock("@/lib/AuthContext", () => ({ useAuth: () => ({ user: { id: "u1", full_name: "مالك" } }) }));
vi.mock("@/cashier/api/useShifts", () => ({
  useShiftList: () => ({ data: [{ id: "s1" }], isLoading: true }),
  useWorkingSession: () => ({ data: null }),
}));
vi.mock("@/cashier/api/usePosSale", () => ({
  useShiftSales: () => ({ data: undefined, isLoading: true, isError: false }),
  useAllShiftSales: () => ({ data: undefined, isLoading: true, isError: false }),
}));
vi.mock("@/cashier/api/posApi", () => ({
  posApi: { listPendingRefunds: async () => [], receipt: async () => ({}) },
  newIntent: () => "intent",
}));

import SalesLogPage from "./sales.index.jsx";

test("pending sales query: five skeleton chips, no zero values", () => {
  const { container } = render(
    <MemoryRouter>
      <SalesLogPage />
    </MemoryRouter>,
  );
  expect(screen.getAllByLabelText("جارٍ تحميل إحصائيات المبيعات")).toHaveLength(5);
  expect(container.textContent).not.toMatch(/0\s*ج\.م/);
  expect(container.textContent).not.toContain("0 فاتورة");
});
