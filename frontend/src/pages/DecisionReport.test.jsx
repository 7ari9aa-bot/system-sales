// @vitest-environment jsdom
/**
 * Decision report page: owner numbers with their as_of, actions first,
 * and unavailable figures stated instead of invented.
 */
import React from "react";
import { expect, test, vi, beforeEach } from "vitest";
import { cleanup, render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { I18nProvider } from "@/lib/i18n";
import DecisionReport from "./DecisionReport";

const { apiMock } = vi.hoisted(() => ({ apiMock: vi.fn() }));
vi.mock("@/lib/api", () => ({
  apiCached: apiMock,
  isWorkspaceUnavailableError: () => false,
}));

const envelope = (value, extra = {}) => ({
  value,
  basis_ar: "بعد المرتجعات",
  warnings: [],
  freshness: { tier: "live", as_of: "2026-12-20T03:00:00+00:00" },
  ...extra,
});

const payload = {
  as_of: "2026-12-20T03:00:00+00:00",
  timezone: "Africa/Cairo",
  currency: "EGP",
  registry_version: "5",
  period: { since: "2026-11-20T00:00:00+00:00", until: "2026-12-20T03:00:00+00:00", code: "30d" },
  comparison: { since: "2026-10-21T00:00:00+00:00", until: "2026-11-20T00:00:00+00:00", code: "previous_period" },
  actions: [
    { code: "stockout_open", severity: "high", count: 1, grain: "branch_shelf", href: "/cashier/inventory" },
    { code: "low_stock", severity: "medium", count: 25, grain: "branch_shelf", href: "/cashier/inventory" },
  ],
  headline: {
    net_sales: envelope("1200.00"),
    orders_count: envelope(4),
    aov: envelope("300.00"),
    period_over_period: envelope(null, { delta: "200.00" }),
  },
  margin: {
    current: envelope("25.0"),
    previous: envelope("30.0"),
    delta_pp: "-5.0",
    direction: "down",
  },
  stock: {
    health: {
      low_stock_count: 2,
      out_of_stock_count: 1,
      healthy_count: 9,
      low_stock_threshold: 3,
      as_of: "2026-12-20T03:00:00+00:00",
    },
    stockout: envelope(1, {
      open_count: 1,
      closed_in_period: 2,
      closed_avg_duration_hours: "10.5",
      zero_without_episode: 0,
      demand_during_stockout: null,
      rows: [
        {
          episode_id: "e-1",
          variant_id: "v-1",
          warehouse_id: "w-1",
          product_title: "قميص",
          variant_title: "M",
          sku: "SKU-1",
          warehouse_name: "الفرع الرئيسي",
          opened_at: "2026-12-19T03:00:00+00:00",
          cause: "opening_stock",
          duration_hours: "24.0",
        },
      ],
    }),
    low_stock_rows: [
      {
        variant_id: "v-2",
        warehouse_id: "w-1",
        variant_label: "بنطلون — L",
        warehouse_name: "الفرع الرئيسي",
        available: 1,
        reorder_level: 5,
        deficit: 4,
      },
    ],
    low_stock_rows_total: 25,
    low_stock_grain: "branch_shelf",
    inventory_value: {
      status: "ok",
      value: "5000.00",
      units: 40,
      unpriced_units: 3,
      basis_ar: "قيمة المخزون بسعر التكلفة",
      reason_ar: null,
      as_of: "2026-12-20T03:00:00+00:00",
    },
  },
  dead_stock: envelope("800.00", { n: 7, rows: [] }),
  demand_during_stockout: { status: "unavailable", value: null, reason_ar: "غير مسجلة" },
};

beforeEach(() => {
  cleanup();
  apiMock.mockReset();
  apiMock.mockResolvedValue(payload);
});

function renderPage() {
  return render(
    <MemoryRouter initialEntries={["/analytics/decision?period=30d"]}>
      <I18nProvider forceLang="ar">
        <DecisionReport />
      </I18nProvider>
    </MemoryRouter>,
  );
}

test("actions first, stockout row with duration, demand stated unavailable", async () => {
  renderPage();
  expect(await screen.findByText("تقرير القرار")).toBeTruthy();
  expect(await screen.findByText(/الأرقام حتى/)).toBeTruthy();
  expect(screen.getByText(/صنف نافد في فرع ما/)).toBeTruthy();
  expect(screen.getByText("قميص")).toBeTruthy();
  expect(screen.getByText(/24\.0 ساعة/)).toBeTruthy();
  expect(screen.getByText("رصيد افتتاحي")).toBeTruthy();
  expect(screen.getByText(/طلبات العملاء أثناء النفاد غير مسجلة/)).toBeTruthy();
  expect(screen.getByText("بنطلون — L")).toBeTruthy();
  // Branch-shelf grain labelled, and the truncated table states its total.
  expect(screen.getByText(/25 رف فرع قارب على النفاد/)).toBeTruthy();
  expect(screen.getByText(/يُعرض 1 من 25/)).toBeTruthy();
  // The comparison percentage is withheld by the owner gate: the
  // difference shows with the reason, never a browser-computed %.
  expect(screen.getByText(/النسبة غير معروضة لقلة عدد الطلبات/)).toBeTruthy();
  expect(apiMock).toHaveBeenCalledWith(
    expect.stringContaining("/analytics/decision-report?period=30d"),
    expect.anything(),
  );
});
