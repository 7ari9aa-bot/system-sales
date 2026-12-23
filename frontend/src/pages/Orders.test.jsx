// @vitest-environment jsdom
/**
 * Orders action queue («يحتاج إجراء»): the list is the server's oldest-
 * first multi-status queue, the detail works preparation, manual
 * shipment and manual COD collection/settlement through the real
 * endpoints, and amounts are capped before they are sent.
 */
import React from "react";
vi.setConfig({ testTimeout: 20000 });
import { expect, test, vi, beforeEach } from "vitest";
import { cleanup, render, screen, fireEvent, waitFor } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { I18nProvider } from "@/lib/i18n";
import Orders from "./Orders";

const { apiMock } = vi.hoisted(() => ({ apiMock: vi.fn() }));
vi.mock("@/lib/api", () => ({ api: apiMock }));
vi.mock("@/lib/AuthContext", () => ({
  useAuth: () => ({ activeApp: { vertical: "apparel" } }),
}));
vi.mock("@/lib/settingsAccess", () => ({
  loadSettingsAccess: () =>
    Promise.resolve({ roleCode: "owner", permissions: new Set(["orders:write"]) }),
}));

const ORDER_ID = "11111111-1111-1111-1111-111111111111";
let orderStatus = "processing";
let payments = [];

function listRow() {
  return {
    id: ORDER_ID,
    number: "ORD-100",
    customer_id: "22222222-2222-2222-2222-222222222222",
    status: orderStatus,
    version: 3,
    grand_total: "40.00",
    currency: "EGP",
    net_collected: payments.reduce(
      (sum, payment) => sum + Number(payment.amount),
      0,
    ).toFixed(2),
    remaining: (
      40 - payments.reduce((sum, payment) => sum + Number(payment.amount), 0)
    ).toFixed(2),
    cod_awaiting_settlement: payments
      .filter((payment) => payment.status === "authorized")
      .reduce((sum, payment) => sum + Number(payment.amount), 0)
      .toFixed(2),
    cod_settled: "0.00",
    placed_at: "2026-12-18T10:00:00Z",
    created_at: "2026-12-18T10:00:00Z",
  };
}

beforeEach(() => {
  cleanup();
  orderStatus = "processing";
  payments = [];
  apiMock.mockReset();
  apiMock.mockImplementation((path, opts) => {
    const p = String(path);
    if (p.startsWith("/orders?")) {
      return Promise.resolve({ items: [listRow()], next_cursor: null });
    }
    if (p === `/orders/${ORDER_ID}`) {
      const row = listRow();
      return Promise.resolve({
        id: ORDER_ID,
        number: "ORD-100",
        status: orderStatus,
        version: 3,
        grand_total: "40.00",
        currency: "EGP",
        net_collected: row.net_collected,
        refunded_total: "0.00",
        shipping_address: { city: "القاهرة" },
        shipping_method: null,
        items: [
          { id: "i1", title: "قميص", sku: "SH-1", quantity: 1, unit_price: "40.00", total: "40.00" },
        ],
      });
    }
    if (p === `/orders/${ORDER_ID}/payments` && !opts?.method) {
      return Promise.resolve(payments);
    }
    if (p === `/orders/${ORDER_ID}/shipments` && !opts?.method) {
      return Promise.resolve(
        orderStatus === "shipped" || orderStatus === "delivered"
          ? [
              {
                id: "s1",
                order_id: ORDER_ID,
                carrier: "مندوب المتجر",
                tracking_number: "TRK-1",
                status: orderStatus === "delivered" ? "delivered" : "in_transit",
                shipped_at: "2026-12-18T11:00:00Z",
                delivered_at: null,
                label_url: null,
              },
            ]
          : [],
      );
    }
    if (p === `/orders/${ORDER_ID}/status-history`) return Promise.resolve([]);
    if (p === `/orders/${ORDER_ID}/shipments` && opts?.method === "POST") {
      orderStatus = "shipped";
      return Promise.resolve({ id: "s1", status: "pending" });
    }
    if (p === "/shipments/s1/status") {
      orderStatus = "delivered";
      return Promise.resolve({ id: "s1", status: "delivered" });
    }
    if (p === `/orders/${ORDER_ID}/cod/collection`) {
      payments = [
        {
          id: "p1",
          order_id: ORDER_ID,
          method: "cod",
          status: "authorized",
          amount: opts.body.amount,
          currency: "EGP",
          provider: "manual_cod",
          provider_ref: opts.body.provider_ref,
          paid_at: null,
          created_at: "2026-12-18T12:00:00Z",
        },
      ];
      return Promise.resolve(payments[0]);
    }
    if (p === `/orders/${ORDER_ID}/cod/settlement`) {
      payments = payments.map((payment) => ({
        ...payment,
        status: "captured",
        paid_at: "2026-12-18T13:00:00Z",
      }));
      return Promise.resolve(payments[0]);
    }
    return Promise.resolve({});
  });
});

function renderPage(entry = "/orders", lang = "ar") {
  return render(
    <MemoryRouter initialEntries={[entry]}>
      <I18nProvider forceLang={lang}>
        <Orders />
      </I18nProvider>
    </MemoryRouter>,
  );
}

test("queue asks the server for the action statuses, oldest first", async () => {
  renderPage();
  await screen.findByTestId("order-row-ORD-100");
  const listCall = apiMock.mock.calls.find(([p]) => String(p).startsWith("/orders?"));
  expect(String(listCall[0])).toContain(
    "status=pending%2Cconfirmed%2Cprocessing%2Cshipped%2Cdelivered%2Ccompleted",
  );
  expect(String(listCall[0])).toContain("sort=oldest");
  // Counter sales are excluded by the server query, not hidden here:
  // a fetched page of them must never crowd out an online order.
  expect(String(listCall[0])).toContain("exclude_channel=pos");
  expect(screen.getByText("تسجيل شحنة يدوية")).toBeTruthy();
});

test("the all tab keeps counter sales, labelled, with no queue action", async () => {
  const base = apiMock.getMockImplementation();
  apiMock.mockImplementation((path, opts) => {
    if (String(path).startsWith("/orders?")) {
      return Promise.resolve({
        items: [
          {
            id: ORDER_ID,
            number: "ORD-100",
            customer_id: "22222222-2222-2222-2222-222222222222",
            status: "confirmed",
            channel: "pos",
            version: 3,
            grand_total: "110.00",
            currency: "EGP",
            net_collected: "110.00",
            remaining: "0.00",
            cod_awaiting_settlement: "0.00",
            cod_settled: "0.00",
            placed_at: "2026-12-08T10:00:00Z",
            created_at: "2026-12-08T10:00:00Z",
          },
        ],
        next_cursor: null,
      });
    }
    return base(path, opts);
  });
  renderPage("/orders?tab=all");
  await screen.findByTestId("order-row-ORD-100");
  const listCall = apiMock.mock.calls.find(([p]) => String(p).startsWith("/orders?"));
  expect(String(listCall[0])).not.toContain("exclude_channel");
  expect(screen.getByText("بيع كاشير")).toBeTruthy();
  expect(screen.getByText("لا إجراء مطلوب")).toBeTruthy();
  expect(screen.queryByText("بدء التجهيز")).toBeNull();
});

test("manual shipment, COD collection and settlement hit the real endpoints", async () => {
  renderPage();
  fireEvent.click(await screen.findByTestId("order-row-ORD-100"));

  // Preparation done -> manual shipment form.
  await screen.findByText("تسجيل شحنة يدوية", { selector: "h3" });
  fireEvent.change(screen.getByLabelText("شركة الشحن أو المندوب"), {
    target: { value: "مندوب المتجر" },
  });
  fireEvent.change(screen.getByLabelText("رقم التتبع أو البوليصة"), {
    target: { value: "TRK-1" },
  });
  fireEvent.click(screen.getByRole("button", { name: "تسجيل الشحنة" }));
  await waitFor(() =>
    expect(
      apiMock.mock.calls.some(
        ([p, opts]) =>
          p === `/orders/${ORDER_ID}/shipments` &&
          opts?.method === "POST" &&
          opts.body.carrier === "مندوب المتجر" &&
          opts.body.tracking_number === "TRK-1",
      ),
    ).toBe(true),
  );

  // Shipped -> COD collection capped at the remaining 40.
  await screen.findByText("تحصيل الدفع عند الاستلام", { selector: "h3" });
  fireEvent.change(screen.getByLabelText("المندوب أو رقم البوليصة"), {
    target: { value: "courier-7" },
  });
  fireEvent.click(screen.getByRole("button", { name: "تسجيل التحصيل" }));
  await waitFor(() =>
    expect(
      apiMock.mock.calls.some(
        ([p, opts]) =>
          p === `/orders/${ORDER_ID}/cod/collection` &&
          opts.body.amount === "40.00" &&
          opts.body.provider_ref === "courier-7",
      ),
    ).toBe(true),
  );

  // Collected -> settlement form, then the ledger says received.
  await screen.findByText("تسوية نقد محصّل", { selector: "h3" });
  fireEvent.click(screen.getByRole("button", { name: "تسجيل التسوية" }));
  await waitFor(() =>
    expect(
      apiMock.mock.calls.some(
        ([p, opts]) =>
          p === `/orders/${ORDER_ID}/cod/settlement` &&
          opts.body.payment_id === "p1" &&
          opts.body.amount === "40.00",
      ),
    ).toBe(true),
  );
  await screen.findByText("مستلم في المتجر");
});

test("an over-cap COD amount is refused before it is sent", async () => {
  orderStatus = "delivered";
  renderPage(`/orders?order=${ORDER_ID}`);
  await screen.findByText("تحصيل الدفع عند الاستلام", { selector: "h3" });
  fireEvent.change(screen.getByLabelText("المبلغ المحصّل"), {
    target: { value: "40.01" },
  });
  fireEvent.click(screen.getByRole("button", { name: "تسجيل التحصيل" }));
  await screen.findByText(/لا يتجاوز الحد المسموح/);
  expect(
    apiMock.mock.calls.some(([p]) => String(p).includes("/cod/collection")),
  ).toBe(false);
});

test("the panel title follows the tab, and the all-tab empty state is not 'needs action'", async () => {
  const base = apiMock.getMockImplementation();
  apiMock.mockImplementation((path, opts) => {
    if (String(path).startsWith("/orders?")) {
      return Promise.resolve({ items: [], next_cursor: null });
    }
    return base(path, opts);
  });
  renderPage("/orders?tab=all");
  const heading = await screen.findByRole("heading", { level: 1 });
  expect(heading.textContent).toContain("الكل");
  expect(heading.textContent).not.toContain("يحتاج إجراء");
  await screen.findByText("لا طلبات هنا بعد");
  expect(screen.queryByText("لا طلبات تحتاج إجراء هنا")).toBeNull();
});

test("a 'paid via cash' history note renders mapped, a staff note verbatim", async () => {
  const base = apiMock.getMockImplementation();
  apiMock.mockImplementation((path, opts) => {
    if (String(path).endsWith("/status-history")) {
      return Promise.resolve([
        { id: "h1", to_status: "confirmed", note: "paid via cash", created_at: "2026-12-18T10:05:00Z" },
        { id: "h2", to_status: "processing", note: "العميل طلب التأجيل", created_at: "2026-12-18T10:06:00Z" },
      ]);
    }
    return base(path, opts);
  });
  renderPage(`/orders?order=${ORDER_ID}`);
  await screen.findByText(/تم الدفع — نقدًا/);
  expect(screen.queryByText(/paid via cash/)).toBeNull();
  expect(screen.getByText(/العميل طلب التأجيل/)).toBeTruthy();
});

test("english: title follows the tab and the paid note is labelled, not raw", async () => {
  const base = apiMock.getMockImplementation();
  apiMock.mockImplementation((path, opts) => {
    if (String(path).endsWith("/status-history")) {
      return Promise.resolve([
        { id: "h1", to_status: "confirmed", note: "paid via cash", created_at: "2026-12-18T10:05:00Z" },
      ]);
    }
    return base(path, opts);
  });
  renderPage(`/orders?tab=all&order=${ORDER_ID}`, "en");
  const heading = await screen.findByRole("heading", { level: 1 });
  expect(heading.textContent).toContain("All");
  expect(heading.textContent).not.toContain("needs action");
  await screen.findByText(/Paid — Cash/);
  expect(screen.queryByText(/paid via cash/)).toBeNull();
});
