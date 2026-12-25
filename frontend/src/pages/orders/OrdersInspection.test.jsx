// @vitest-environment jsdom
/**
 * Inspection queue: door-refused pieces wait for shop receipt, then
 * for inspection; both actions post to the order's return endpoints.
 */
import React from "react";
import { expect, test, vi, beforeEach, afterEach } from "vitest";
import { cleanup, render, screen, fireEvent } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { I18nProvider } from "@/lib/i18n";
import { InspectionQueuePanel, returnLineState } from "./OrdersInspection";

const { apiMock } = vi.hoisted(() => ({ apiMock: vi.fn() }));
vi.mock("@/lib/api", () => ({ api: apiMock }));

beforeEach(() => {
  localStorage.setItem("salesos.lang", "ar");
  apiMock.mockReset();
  let queueCalls = 0;
  apiMock.mockImplementation((path, opts) => {
    if (path.startsWith("/orders/returns/inspection-queue")) {
      queueCalls += 1;
      if (queueCalls > 1) return Promise.resolve({ awaiting_receipt: [], awaiting_inspection: [] });
      return Promise.resolve({
        awaiting_receipt: [
          {
            order_id: "o-1",
            order_number: "ORD-1",
            return_id: "r-1",
            title: "فستان",
            quantity: 1,
          },
        ],
        awaiting_inspection: [
          {
            order_id: "o-2",
            order_number: "ORD-2",
            return_id: "r-2",
            order_item_id: "i-2",
            title: "قميص",
            quantity: 2,
          },
        ],
      });
    }
    if (opts?.method === "POST") return Promise.resolve({});
    return Promise.resolve({});
  });
});

afterEach(() => cleanup());

test("queue books receipt and inspection through the return endpoints", async () => {
  render(
    <MemoryRouter>
      <I18nProvider>
        <InspectionQueuePanel canAct refreshKey={0} />
      </I18nProvider>
    </MemoryRouter>
  );
  expect(await screen.findByText(/ORD-1/)).toBeTruthy();
  expect(screen.getByText(/ORD-2/)).toBeTruthy();
  fireEvent.click(screen.getByRole("button", { name: /استلم في المحل/ }));
  expect(
    await screen.findByText(/اتسجل الاستلام|فحص القطع/)
  ).toBeTruthy();
  const receive = apiMock.mock.calls.find(
    ([path, opts]) => path === "/orders/o-1/returns/r-1/receive" && opts?.method === "POST"
  );
  expect(receive).toBeTruthy();
});

test("returnLineState: legacy lines read received, door lines wait", () => {
  expect(returnLineState({ quantity: 2 })).toEqual({
    awaitingReceipt: 0,
    awaitingInspection: 2,
  });
  expect(
    returnLineState({ quantity: 2, received_quantity: 0, condition: "quarantine" })
  ).toEqual({ awaitingReceipt: 2, awaitingInspection: 0 });
  expect(
    returnLineState({
      quantity: 2,
      received_quantity: 2,
      condition: "quarantine",
      inspected_quantity: 1,
    })
  ).toEqual({ awaitingReceipt: 0, awaitingInspection: 1 });
});
