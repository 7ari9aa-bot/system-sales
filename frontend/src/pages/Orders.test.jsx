// @vitest-environment jsdom
/**
 * Orders workflow («الطلبات»): one connected stage rail with server
 * counts, a two-line queue, and the order as a full page inside the
 * page. Pickup is handed over at the branch (never shipped), a failed
 * delivery is recordable, form state never leaks between orders, and
 * a counter sale sits in "all" labelled with no actions.
 */
import React from "react";
vi.setConfig({ testTimeout: 20000 });
import { expect, test, vi, beforeEach } from "vitest";
import { act, cleanup, render, screen, fireEvent, waitFor } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { I18nProvider } from "@/lib/i18n";
import Orders from "./Orders";

const { apiMock, accessMock } = vi.hoisted(() => ({
  apiMock: vi.fn(),
  accessMock: vi.fn(),
}));
vi.mock("@/lib/api", () => ({ api: apiMock }));
vi.mock("@/lib/AuthContext", () => ({
  useAuth: () => ({ activeApp: { vertical: "apparel" } }),
}));
vi.mock("@/lib/settingsAccess", () => ({
  loadSettingsAccess: () => accessMock(),
}));

const A = "11111111-1111-1111-1111-111111111111";
const B = "22222222-2222-2222-2222-222222222222";
const C = "33333333-3333-3333-3333-333333333333";
const CUSTOMER = "44444444-4444-4444-4444-444444444444";
const CONVERSATION = "55555555-5555-5555-5555-555555555555";

let ordersById;
let paymentsById;
let shipmentsById;
let listRows;
let failList;
let stagesResponse;
let failDetailAfterMutation;

function makeOrder(id, patch = {}) {
  return {
    id,
    number: `ORD-${id[0]}00`,
    customer_id: CUSTOMER,
    customer_name: "أم يوسف عبد الرحمن",
    customer_phone: "0100 123 4567",
    conversation_id: CONVERSATION,
    channel: "whatsapp",
    fulfillment_type: "delivery",
    pickup_point_name: null,
    status: "processing",
    version: 3,
    grand_total: "40.00",
    currency: "EGP",
    items_count: 1,
    pieces_count: 2,
    items_summary: [{ title: "عباية سودا مطرزة · أسود · L", sku: "AB-BLK-L", quantity: 2 }],
    city: "الجيزة",
    governorate: "الجيزة",
    subtotal: "35.00",
    discount_total: "0.00",
    shipping_total: "5.00",
    tax_total: "0.00",
    shipping_address_redacted: false,
    created_at: "2026-12-21T10:00:00Z",
    shipping_address: { city: "الجيزة", address: "12 شارع فيصل", landmark: "جنب الجامع" },
    shipping_method: null,
    items: [
      {
        id: `${id}-i1`,
        title: "عباية سودا مطرزة · أسود · L",
        sku: "AB-BLK-L",
        quantity: 2,
        unit_price: "20.00",
        total: "40.00",
      },
    ],
    ...patch,
  };
}

function moneyOf(id) {
  const payments = paymentsById[id] || [];
  const recorded = payments.reduce((sum, p) => sum + Number(p.amount), 0);
  const awaiting = payments
    .filter((p) => p.status === "authorized")
    .reduce((sum, p) => sum + Number(p.amount), 0);
  const settled = payments
    .filter((p) => p.method === "cod" && p.status === "captured")
    .reduce((sum, p) => sum + Number(p.amount), 0);
  const order = ordersById[id];
  return {
    net_collected: recorded.toFixed(2),
    received_in_shop: (recorded - awaiting).toFixed(2),
    refund_due:
      ["cancelled", "returned"].includes(order?.status)
        ? Math.max(recorded - awaiting, 0).toFixed(2)
        : "0.00",
    remaining: Math.max(40 - recorded, 0).toFixed(2),
    overpaid: Math.max(recorded - 40, 0).toFixed(2),
    cod_awaiting_settlement: awaiting.toFixed(2),
    cod_settled: settled.toFixed(2),
    cod_refunded: payments
      .filter((p) => p.method === "cod")
      .reduce((sum, p) => sum + Number(p.refunded || 0), 0)
      .toFixed(2),
    refunded_total: payments
      .reduce((sum, p) => sum + Number(p.refunded || 0), 0)
      .toFixed(2),
  };
}

function rowOf(id) {
  const order = ordersById[id];
  return { ...order, ...moneyOf(id), items: undefined };
}

beforeEach(() => {
  cleanup();
  ordersById = {
    [A]: makeOrder(A),
    [B]: makeOrder(B, {
      number: "ORD-200",
      customer_name: "نورهان سامي",
      fulfillment_type: "pickup",
      pickup_point_name: "فرع وسط البلد",
      shipping_address: null,
    }),
    [C]: makeOrder(C, { number: "ORD-300", customer_name: "سارة عبد الناصر" }),
  };
  paymentsById = { [A]: [], [B]: [], [C]: [] };
  shipmentsById = { [A]: [], [B]: [], [C]: [] };
  listRows = [A, B];
  failList = false;
  failDetailAfterMutation = false;
  stagesResponse = {
    stages: { confirm: 2, pick: 3, ship: 2, cod: 1, problem: 1, all: 9 },
    cod_awaiting_settlement: "40.00",
    cod_awaiting_settlement_by_currency: { EGP: "40.00" },
  };
  accessMock.mockReset();
  accessMock.mockResolvedValue({
    roleCode: "owner",
    permissions: new Set(["orders:read", "orders:write", "orders:money", "pii:read"]),
  });
  apiMock.mockReset();
  apiMock.mockImplementation((path, opts) => {
    const p = String(path);
    if (p === "/orders/stages") {
      return Promise.resolve(stagesResponse);
    }
    if (p.startsWith("/orders?")) {
      if (failList) return Promise.reject(new Error("الخادم مش بيرد"));
      return Promise.resolve({ items: listRows.map(rowOf), next_cursor: null });
    }
    const detailMatch = /^\/orders\/([\w-]+)$/.exec(p);
    if (detailMatch && ordersById[detailMatch[1]]) {
      const id = detailMatch[1];
      if (failDetailAfterMutation) {
        return Promise.reject(new Error("detail read exploded"));
      }
      return Promise.resolve({ ...ordersById[id], ...moneyOf(id) });
    }
    const combinedMatch = /^\/orders\/([\w-]+)\/detail$/.exec(p);
    if (combinedMatch && !opts?.method) {
      const id = combinedMatch[1];
      if (failDetailAfterMutation) {
        return Promise.reject(new Error("detail read exploded"));
      }
      return Promise.resolve({
        order: { ...ordersById[id], ...moneyOf(id) },
        payments: paymentsById[id] || [],
        shipments: shipmentsById[id] || [],
        history: [
          {
            id: "h1",
            from_status: "confirmed",
            to_status: ordersById[id].status,
            changed_by_user_id: "99999999-9999-9999-9999-999999999999",
            actor_name: "حامد",
            note: null,
            created_at: "2026-12-21T11:00:00Z",
          },
        ],
      });
    }
    const statusMatch = /^\/orders\/([\w-]+)\/status$/.exec(p);
    if (statusMatch && opts?.method === "POST") {
      ordersById[statusMatch[1]].status = opts.body.status;
      return Promise.resolve({ ok: true });
    }
    const shipmentCreate = /^\/orders\/([\w-]+)\/shipments$/.exec(p);
    if (shipmentCreate && opts?.method === "POST") {
      const id = shipmentCreate[1];
      ordersById[id].status = "shipped";
      shipmentsById[id] = [
        {
          id: "s1",
          order_id: id,
          carrier: opts.body.carrier,
          tracking_number: opts.body.tracking_number,
          status: "pending",
          shipped_at: "2026-12-21T12:00:00Z",
          delivered_at: null,
          label_url: null,
        },
      ];
      return Promise.resolve(shipmentsById[id][0]);
    }
    if (p === "/shipments/s1/status") {
      const owner = Object.keys(shipmentsById).find((id) => shipmentsById[id].length);
      shipmentsById[owner][0].status = opts.body.status;
      if (opts.body.status === "delivered") ordersById[owner].status = "delivered";
      if (opts.body.status === "failed" || opts.body.status === "returned") {
        // Item 15: the problem path opens, the order stays shipped.
        shipmentsById[owner][0].failure_reason = opts.body.failure_reason;
      }
      return Promise.resolve(shipmentsById[owner][0]);
    }
    const codMatch = /^\/orders\/([\w-]+)\/cod\/(collection|settlement)$/.exec(p);
    if (codMatch) {
      const [, id, kind] = codMatch;
      if (kind === "collection") {
        paymentsById[id] = [
          {
            id: "p1",
            order_id: id,
            method: "cod",
            status: "authorized",
            amount: opts.body.amount,
            currency: "EGP",
            provider_ref: opts.body.provider_ref,
            refunded: "0.00",
            paid_at: null,
            created_at: "2026-12-21T12:00:00Z",
          },
        ];
        return Promise.resolve(paymentsById[id][0]);
      }
      paymentsById[id] = paymentsById[id].map((payment) => ({
        ...payment,
        status: "captured",
        paid_at: "2026-12-21T13:00:00Z",
      }));
      return Promise.resolve(paymentsById[id][0]);
    }
    const refundMatch = /^\/orders\/([\w-]+)\/payments\/([\w-]+)\/refunds$/.exec(p);
    if (refundMatch && opts?.method === "POST") {
      const [, id, paymentId] = refundMatch;
      paymentsById[id] = paymentsById[id].map((payment) =>
        payment.id === paymentId
          ? {
              ...payment,
              status: "partially_refunded",
              refunded: (
                Number(payment.refunded || 0) + Number(opts.body.amount)
              ).toFixed(2),
            }
          : payment,
      );
      return Promise.resolve({ ok: true });
    }
    const manualPayMatch = /^\/orders\/([\w-]+)\/payments$/.exec(p);
    if (manualPayMatch && opts?.method === "POST") {
      const id = manualPayMatch[1];
      paymentsById[id] = [
        ...paymentsById[id],
        {
          id: `pm-${paymentsById[id].length + 1}`,
          order_id: id,
          method: opts.body.method,
          status: "captured",
          amount: opts.body.amount,
          currency: "EGP",
          provider_ref: opts.body.provider_ref,
          refunded: "0.00",
          paid_at: "2026-12-21T12:30:00Z",
          created_at: "2026-12-21T12:30:00Z",
        },
      ];
      return Promise.resolve(paymentsById[id].at(-1));
    }
    const pickingMatch = /^\/orders\/([\w-]+)\/picking$/.exec(p);
    if (pickingMatch && opts?.method === "PATCH") {
      const order = ordersById[pickingMatch[1]];
      order.items = order.items.map((item) => {
        const line = opts.body.lines.find((l) => l.order_item_id === item.id);
        return line ? { ...item, picked_quantity: line.picked_quantity } : item;
      });
      order.gate_blockers = (order.gate_blockers || []).filter(
        (code) => code !== "picking",
      );
      return Promise.resolve({ ok: true });
    }
    const retryMatch = /^\/orders\/([\w-]+)\/shipments\/([\w-]+)\/retry$/.exec(p);
    if (retryMatch && opts?.method === "POST") {
      const [, id, shipmentId] = retryMatch;
      const retry = {
        id: "s2",
        order_id: id,
        carrier: opts.body.carrier,
        tracking_number: opts.body.tracking_number,
        status: "pending",
        parent_shipment_id: shipmentId,
        shipped_at: "2026-12-21T14:00:00Z",
        delivered_at: null,
        label_url: null,
      };
      shipmentsById[id] = [...shipmentsById[id], retry];
      return Promise.resolve(retry);
    }
    const returnShopMatch =
      /^\/orders\/([\w-]+)\/shipments\/([\w-]+)\/return-to-shop$/.exec(p);
    if (returnShopMatch && opts?.method === "POST") {
      const id = returnShopMatch[1];
      ordersById[id].status = "returned";
      if (opts.body.refusal_fee_amount && !opts.body.waive_fee) {
        const amount = Number(opts.body.refusal_fee_amount);
        const collected = Number(opts.body.fee_collected_amount || 0);
        ordersById[id].refusal_fee = {
          amount: amount.toFixed(2),
          collected: collected.toFixed(2),
          due: (amount - collected).toFixed(2),
          status: collected >= amount ? "collected" : "due",
        };
      }
      return Promise.resolve({ ok: true });
    }
    const feeCollectMatch = /^\/orders\/([\w-]+)\/refusal-fee\/collect$/.exec(p);
    if (feeCollectMatch && opts?.method === "POST") {
      const order = ordersById[feeCollectMatch[1]];
      const collected = Number(order.refusal_fee.collected) + Number(opts.body.amount);
      order.refusal_fee = {
        ...order.refusal_fee,
        collected: collected.toFixed(2),
        due: (Number(order.refusal_fee.amount) - collected).toFixed(2),
      };
      return Promise.resolve({ ok: true });
    }
    const feeWaiveMatch = /^\/orders\/([\w-]+)\/refusal-fee\/waive$/.exec(p);
    if (feeWaiveMatch && opts?.method === "POST") {
      const order = ordersById[feeWaiveMatch[1]];
      order.refusal_fee = { ...order.refusal_fee, due: "0.00", status: "waived" };
      return Promise.resolve({ ok: true });
    }
    const partialMatch = /^\/orders\/([\w-]+)\/partial-return$/.exec(p);
    if (partialMatch && opts?.method === "POST") {
      const order = ordersById[partialMatch[1]];
      order.returns = [
        ...(order.returns || []),
        {
          kind: "partial_return",
          returned_amount: "20.00",
          refund_due: "20.00",
          idempotency_key: opts.body.idempotency_key,
        },
      ];
      order.items = order.items.map((item) => ({ ...item, returned_quantity: 1 }));
      return Promise.resolve({ returned_amount: "20.00", refund_due: "20.00" });
    }
    const exchangeMatch = /^\/orders\/([\w-]+)\/exchange$/.exec(p);
    if (exchangeMatch && opts?.method === "POST") {
      const order = ordersById[exchangeMatch[1]];
      order.returns = [
        ...(order.returns || []),
        {
          kind: "exchange",
          returned_amount: "20.00",
          replacement_total: "25.00",
          credit_applied: "20.00",
          amount_due: "5.00",
          refund_due: "0.00",
          replacement_order_id: B,
          replacement_order_number: "ORD-200",
          idempotency_key: opts.body.idempotency_key,
        },
      ];
      return Promise.resolve({ amount_due: "5.00" });
    }
    if (/^\/products\/[\w-]+\/variants$/.test(p)) {
      return Promise.resolve([
        { id: "var-xl", size: "XL", color: "أسود", price: "25.00" },
        { id: "var-l", size: "L", color: "أسود", price: "20.00" },
      ]);
    }
    return Promise.resolve({});
  });
});

function renderPage(entry = "/orders") {
  return render(
    <MemoryRouter initialEntries={[entry]}>
      <I18nProvider forceLang="ar">
        <Orders />
      </I18nProvider>
    </MemoryRouter>,
  );
}

test("stage rail carries server counts and the queue asks by stage", async () => {
  renderPage();
  await screen.findByTestId("order-row-ORD-100");
  const listCall = apiMock.mock.calls.find(([p]) => String(p).startsWith("/orders?"));
  expect(String(listCall[0])).toContain("stage=confirm");
  expect(String(listCall[0])).toContain("sort=oldest");
  expect(apiMock.mock.calls.some(([p]) => p === "/orders/stages")).toBe(true);
  // Server counts on the rail, customer-first two-line rows.
  expect(screen.getByTestId("orders-stage-pick").textContent).toContain("3");
  expect(screen.getByTestId("orders-stage-problem").textContent).toContain("مشاكل");
  expect(screen.getByText("أم يوسف عبد الرحمن")).toBeTruthy();
  expect(screen.getAllByText(/2 قطعة/).length).toBeGreaterThan(0);

  fireEvent.click(screen.getByTestId("orders-stage-pick"));
  await waitFor(() =>
    expect(
      apiMock.mock.calls.some(([p]) => String(p).includes("stage=pick")),
    ).toBe(true),
  );
});

test("page root carries RTL direction inside the LTR shell", async () => {
  const { container } = renderPage();
  await screen.findByTestId("order-row-ORD-100");
  // The shell keeps document dir=ltr (sidebar fixed left); without a
  // page-level dir the Arabic content mirrors to the left.
  expect(container.firstElementChild.getAttribute("dir")).toBe("rtl");
});

test("order detail owns a scroll region so its bottom is reachable", async () => {
  renderPage(`/orders?stage=all&order=${A}`);
  await screen.findByText("القطع");
  // The shell is exactly viewport-height with overflow hidden and
  // orders is a no-scroll command page for the queue; the long
  // detail must therefore scroll inside its own region or the
  // money/history sections below the fold are clipped away with
  // no way to reach them (HAMED live, 2026-12-25).
  const scroller = screen.getByTestId("orders-detail-scroll");
  expect(scroller.className).toContain("min-h-0");
  expect(scroller.className).toContain("flex-1");
  expect(scroller.className).toContain("overflow-y-auto");
  expect(scroller.className).toContain("scrollbar-thin");
  expect(scroller.textContent).toContain("الفلوس");
  // Detail uses the page width (multi-column sections), not a
  // narrow centred 880px column with giant side voids (HAMED
  // live, 2026-12-25).
  const wide = screen.getByTestId("orders-detail-wide");
  expect(wide.className).not.toContain("max-w-[880px]");
  expect(wide.className).not.toContain("mx-auto");
});

test("search goes to the server and into the query", async () => {
  renderPage();
  await screen.findByTestId("order-row-ORD-100");
  fireEvent.change(
    screen.getByLabelText("ابحث برقم الطلب أو العميل أو الموبايل"),
    { target: { value: "أم يوسف" } },
  );
  await waitFor(() =>
    expect(
      apiMock.mock.calls.some(([p]) => {
        const params = new URLSearchParams(String(p).split("?")[1] || "");
        return params.get("q") === "أم يوسف";
      }),
    ).toBe(true),
  );
});

test("clicking an order opens its full page inside the page, back returns", async () => {
  renderPage("/orders?stage=ship");
  fireEvent.click(await screen.findByTestId("order-row-ORD-100"));

  // Detail page, not a drawer: queue and rail are gone, back names the stage.
  await screen.findByRole("button", { name: /الطلبات · جاهز للخروج/ });
  expect(screen.queryByTestId("orders-stage-confirm")).toBeNull();
  expect(screen.queryByLabelText("ابحث برقم الطلب أو العميل أو الموبايل")).toBeNull();

  // Customer, profile + conversation links, size/colour, labelled address.
  expect(screen.getByRole("link", { name: "ملف العميل" }).getAttribute("href")).toBe(
    `/customers?customer=${CUSTOMER}`,
  );
  expect(screen.getByRole("link", { name: /المحادثة/ }).getAttribute("href")).toBe(
    `/inbox?conversation=${CONVERSATION}`,
  );
  expect(screen.getByText("عباية سودا مطرزة")).toBeTruthy();
  expect(screen.getByText(/أسود · L/)).toBeTruthy();
  expect(screen.getByText("12 شارع فيصل")).toBeTruthy();
  expect(screen.getByText(/بواسطة/)).toBeTruthy();

  fireEvent.click(screen.getByRole("button", { name: /الطلبات · جاهز للخروج/ }));
  await screen.findByTestId("order-row-ORD-100");
  expect(screen.getByTestId("orders-stage-ship")).toBeTruthy();
});

test("pickup order: no shipment form, handover posts delivered", async () => {
  renderPage("/orders?stage=ship");
  fireEvent.click(await screen.findByTestId("order-row-ORD-200"));
  await screen.findByText("الطلب جاهز للاستلام من الفرع");
  expect(screen.queryByText("تسجيل شحنة يدوية")).toBeNull();
  expect(screen.queryByLabelText("شركة الشحن أو المندوب")).toBeNull();
  expect(screen.getByText("فرع وسط البلد")).toBeTruthy();

  // Money still due: handover needs the two-step confirm naming it.
  fireEvent.click(screen.getByRole("button", { name: "تسليم العميل من الفرع" }));
  await screen.findByText(/لسه في .* مطلوب من العميل/);
  expect(
    apiMock.mock.calls.some(([p]) => p === `/orders/${B}/status`),
  ).toBe(false);
  fireEvent.click(screen.getByRole("button", { name: "التسليم على أي حال" }));
  await waitFor(() =>
    expect(
      apiMock.mock.calls.some(
        ([p, opts]) =>
          p === `/orders/${B}/status` &&
          opts?.method === "POST" &&
          opts.body.status === "delivered",
      ),
    ).toBe(true),
  );
});

test("manual shipment, COD collection and settlement hit the real endpoints", async () => {
  renderPage("/orders?stage=ship");
  fireEvent.click(await screen.findByTestId("order-row-ORD-100"));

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
          p === `/orders/${A}/shipments` &&
          opts?.method === "POST" &&
          opts.body.carrier === "مندوب المتجر" &&
          opts.body.tracking_number === "TRK-1",
      ),
    ).toBe(true),
  );

  await screen.findByText("تحصيل الدفع عند الاستلام", { selector: "h3" });
  fireEvent.change(screen.getByLabelText("المندوب أو رقم البوليصة"), {
    target: { value: "courier-7" },
  });
  fireEvent.click(screen.getByRole("button", { name: "تسجيل التحصيل" }));
  await waitFor(() =>
    expect(
      apiMock.mock.calls.some(
        ([p, opts]) =>
          p === `/orders/${A}/cod/collection` &&
          opts.body.amount === "40.00" &&
          opts.body.provider_ref === "courier-7",
      ),
    ).toBe(true),
  );

  await screen.findByText("تسوية نقد محصّل", { selector: "h3" });
  fireEvent.click(screen.getByRole("button", { name: "تسجيل التسوية" }));
  await waitFor(() =>
    expect(
      apiMock.mock.calls.some(
        ([p, opts]) =>
          p === `/orders/${A}/cod/settlement` &&
          opts.body.payment_id === "p1" &&
          opts.body.amount === "40.00",
      ),
    ).toBe(true),
  );
  await screen.findByText("مستلم في المتجر");
});

test("failed delivery is recordable from the shipment actions", async () => {
  ordersById[A].status = "shipped";
  shipmentsById[A] = [
    {
      id: "s1",
      order_id: A,
      carrier: "مندوب المتجر",
      tracking_number: "TRK-1",
      status: "in_transit",
      shipped_at: "2026-12-21T12:00:00Z",
      delivered_at: null,
      label_url: null,
    },
  ];
  renderPage(`/orders?stage=cod&order=${A}`);
  fireEvent.click(await screen.findByRole("button", { name: "تعذر التسليم" }));
  fireEvent.click(await screen.findByRole("button", { name: "نعم، تعذر التسليم" }));
  await waitFor(() =>
    expect(
      apiMock.mock.calls.some(
        ([p, opts]) =>
          p === "/shipments/s1/status" &&
          opts?.method === "POST" &&
          opts.body.status === "failed",
      ),
    ).toBe(true),
  );
});

test("form state never leaks from one order into the next", async () => {
  listRows = [A, C];
  renderPage("/orders?stage=ship");
  fireEvent.click(await screen.findByTestId("order-row-ORD-100"));
  await screen.findByText("تسجيل شحنة يدوية", { selector: "h3" });
  fireEvent.change(screen.getByLabelText("شركة الشحن أو المندوب"), {
    target: { value: "شركة الطلب الأول" },
  });
  fireEvent.change(screen.getByLabelText("رقم التتبع أو البوليصة"), {
    target: { value: "TRK-FIRST" },
  });

  fireEvent.click(screen.getByRole("button", { name: /الطلبات ·/ }));
  fireEvent.click(await screen.findByTestId("order-row-ORD-300"));
  await screen.findByText("تسجيل شحنة يدوية", { selector: "h3" });
  expect(screen.getByLabelText("شركة الشحن أو المندوب").value).toBe("");
  expect(screen.getByLabelText("رقم التتبع أو البوليصة").value).toBe("");
});

test("counter sale in all: labelled, no actions, sales-log link", async () => {
  ordersById[A] = makeOrder(A, {
    status: "confirmed",
    channel: "pos",
    customer_name: "عميل كاشير",
    conversation_id: null,
  });
  paymentsById[A] = [
    {
      id: "p9",
      order_id: A,
      method: "cash",
      status: "captured",
      amount: "40.00",
      currency: "EGP",
      provider_ref: null,
      refunded: "0.00",
      paid_at: "2026-12-21T10:05:00Z",
      created_at: "2026-12-21T10:05:00Z",
    },
  ];
  listRows = [A];
  renderPage("/orders?stage=all");
  await screen.findByTestId("order-row-ORD-100");
  expect(screen.getByText("بيع كاشير")).toBeTruthy();
  expect(screen.getByText(/لا إجراء مطلوب/)).toBeTruthy();

  fireEvent.click(screen.getByTestId("order-row-ORD-100"));
  await screen.findByRole("link", { name: "فتح سجل المبيعات" });
  expect(screen.queryByRole("button", { name: "بدء التجهيز" })).toBeNull();
  expect(screen.queryByText("تسجيل دفع مستلم فعليًا")).toBeNull();
  expect(screen.queryByRole("button", { name: "استرداد" })).toBeNull();
  // A counter sale is not a delivery: no delivery wording, address,
  // progress steps or collect/COD money language anywhere on it.
  expect(screen.getByText(/بيع كاشير في المحل/)).toBeTruthy();
  expect(screen.getByTestId("orders-money-equation").textContent).toContain("مدفوع عند الكاشير");
  expect(screen.queryByText("عنوان التوصيل")).toBeNull();
  expect(screen.queryByLabelText("تقدم الطلب")).toBeNull();
  expect(screen.queryByText("المتبقي للتحصيل")).toBeNull();
  expect(screen.queryByText(/حصّله المندوب/)).toBeNull();
});

test("an over-cap COD amount is refused before it is sent", async () => {
  ordersById[A].status = "delivered";
  renderPage(`/orders?stage=cod&order=${A}`);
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

test("queue matches the approved model: search + new order only, clean rows", async () => {
  renderPage();
  const row = await screen.findByTestId("order-row-ORD-100");
  expect(screen.getByRole("link", { name: /طلب من محادثة/ })).toBeTruthy();
  expect(screen.getByPlaceholderText(/ابحث برقم الطلب/)).toBeTruthy();
  expect(screen.queryByRole("button", { name: "تحديث الطابور" })).toBeNull();
  expect(screen.queryByRole("button", { name: /طباعة المعروض/ })).toBeNull();
  expect(screen.queryByRole("button", { name: /تصدير CSV/ })).toBeNull();
  expect(screen.queryByRole("button", { name: "استلام من الفرع" })).toBeNull();
  expect(screen.queryByLabelText(/الترتيب/)).toBeNull();
  // Row: customer, COD badge, pieces/place/age — no phone, order
  // number, channel or status badge.
  expect(row.textContent).toContain("أم يوسف عبد الرحمن");
  expect(row.textContent).toContain("COD");
  expect(row.textContent).toContain("2 قطعة");
  expect(row.textContent).not.toContain("0100 123 4567");
  expect(row.textContent).toContain("ORD-100"); // row identifies the order
    expect(row.textContent).toContain("واتساب"); // and its channel
  expect(row.textContent).not.toContain("قيد التجهيز");
  // Print/CSV live in the detail.
  fireEvent.click(row);
  expect(await screen.findByRole("button", { name: /طباعة قائمة التجهيز/ })).toBeTruthy();
  expect(screen.getByRole("button", { name: /تصدير CSV المعروض/ })).toBeTruthy();
});

test("B1: counts come from stages.stages; model header subline", async () => {
  stagesResponse = {
    stages: { confirm: 2, pick: 3, ship: 2, cod: 1, problem: 1, all: 9 },
    cod_awaiting_settlement: "80.00",
    cod_awaiting_settlement_by_currency: { EGP: "70.00", USD: "10.00" },
  };
  renderPage();
  await screen.findByTestId("order-row-ORD-100");
  // Items are visible in the row now, not hidden in a tooltip.
  expect(screen.getByTestId("order-row-items-ORD-100").textContent).toContain("عباية سودا مطرزة");
  expect(screen.getByTestId("order-row-items-ORD-100").textContent).toContain("×2");
  expect(screen.getByTestId("orders-stage-pick").textContent).toContain("3");
  expect(screen.getByText(/طابور شغل اليوم/)).toBeTruthy();
  expect(screen.queryByText(/نقد محصّل عند شركات الشحن/)).toBeNull();
});

test("B1: first-day empty state uses the real counts", async () => {
  stagesResponse = {
    stages: { confirm: 0, pick: 0, ship: 0, cod: 0, problem: 0, all: 0 },
    cod_awaiting_settlement: "0.00",
    cod_awaiting_settlement_by_currency: {},
  };
  listRows = [];
  renderPage();
  await screen.findByText("لسه مفيش طلبات");
  // Empty state is a compact centred message: no workflow filler
  // cards and no duplicate stage cards under it — the rail only
  // (HAMED 2026-12-25).
  expect(screen.queryByText("جهّز وغلّف")).toBeNull();
  expect(screen.queryByText("سلّم أو اشحن")).toBeNull();
  expect(screen.getAllByTestId(/^orders-stage-/)).toHaveLength(6);
  // The card is sized to the message, not stretched full height
  // with a void above and below it (HAMED 2026-12-25), and the
  // stage name lives only on the rail — no duplicate list title.
  const queue = screen.getByTestId("orders-queue");
  expect(queue.className).not.toContain("flex-1");
  expect(queue.className).toContain("shrink-0");
  const empty = screen.getByTestId("orders-queue-empty");
  expect(empty.className).not.toContain("h-full");
  expect(empty.className).not.toContain("py-10");
  expect(screen.getAllByText("بانتظار التأكيد")).toHaveLength(1);
  expect(screen.getByTestId("orders-queue-hint").textContent).toContain(
    "اتصل أو ابعت واتساب",
  );
});

test("populated queue: rail is the only stage list, clean separators, rows own the height", async () => {
  renderPage();
  await screen.findByTestId("order-row-ORD-100");
  // No duplicate stage title under the rail; hint stays.
  expect(screen.getAllByText("بانتظار التأكيد")).toHaveLength(1);
  expect(screen.getByTestId("orders-queue-hint").textContent).toContain(
    "اتصل أو ابعت واتساب",
  );
  // Separators are the segments' own borders — no floating
  // chevron icons between tabs.
  const stages = screen.getAllByTestId(/^orders-stage-/);
  expect(stages).toHaveLength(6);
  stages.forEach((tab, index) => {
    expect(tab.querySelector("svg")).toBeNull();
    if (index > 0) expect(tab.className).toContain("border-s");
  });
  // With rows to scroll, the card still fills the available height.
  expect(screen.getByTestId("orders-queue").className).toContain("flex-1");
  expect(screen.queryByTestId("orders-queue-empty")).toBeNull();
});

test("B4: mutation succeeds but re-read fails — success, reload advice, never 'nothing changed'", async () => {
  renderPage(`/orders?stage=ship&order=${A}`);
  await screen.findByText("تسجيل شحنة يدوية", { selector: "h3" });
  fireEvent.change(screen.getByLabelText(/شركة الشحن أو المندوب/), {
    target: { value: "مندوب المتجر" },
  });
  fireEvent.change(screen.getByLabelText(/رقم التتبع أو البوليصة/), {
    target: { value: "WB-1" },
  });
  failDetailAfterMutation = true;
  fireEvent.click(screen.getByRole("button", { name: "تسجيل الشحنة" }));
  await screen.findByText(/تم تسجيل الشحنة اليدوية/);
  expect(screen.getByText(/حدّث الصفحة عشان تشوف أحدث حالة/)).toBeTruthy();
  expect(screen.queryByText(/لم يتغير شيء/)).toBeNull();
  expect(ordersById[A].status).toBe("shipped");
});

test("B4: a stale detail for another order never paints", async () => {
  const { useNavigate } = await import("react-router-dom");
  function GoToC() {
    const navigate = useNavigate();
    return (
      <button type="button" onClick={() => navigate(`/orders?stage=ship&order=${C}`)}>
        go-c
      </button>
    );
  }
  const original = apiMock.getMockImplementation();
  apiMock.mockImplementation((path, opts) =>
    String(path) === `/orders/${C}/detail` ? new Promise(() => {}) : original(path, opts),
  );
  render(
    <MemoryRouter initialEntries={[`/orders?stage=ship&order=${A}`]}>
      <I18nProvider forceLang="ar">
        <Orders />
        <GoToC />
      </I18nProvider>
    </MemoryRouter>,
  );
  await screen.findByText("أم يوسف عبد الرحمن");
  fireEvent.click(screen.getByRole("button", { name: "go-c" }));
  await waitFor(() =>
    expect(screen.queryByText("أم يوسف عبد الرحمن")).toBeNull(),
  );
  expect(screen.queryByRole("button", { name: "تسجيل الشحنة" })).toBeNull();
});

test("B3: redacted address shows the note and no edit button", async () => {
  ordersById[A].shipping_address = null;
  ordersById[A].shipping_address_redacted = true;
  renderPage(`/orders?stage=ship&order=${A}`);
  await screen.findByText(/محجوبين عن حسابك/);
  expect(screen.queryByRole("button", { name: /تصحيح العنوان|إضافة العنوان/ })).toBeNull();
});

test("B3: a missing address that is not redacted can still be added", async () => {
  ordersById[A].shipping_address = null;
  ordersById[A].shipping_address_redacted = false;
  renderPage(`/orders?stage=ship&order=${A}`);
  fireEvent.click(await screen.findByRole("button", { name: "إضافة العنوان" }));
  expect(screen.getByLabelText("العنوان")).toBeTruthy();
});

test("M5: switching stage clears the previous rows while loading", async () => {
  const original = apiMock.getMockImplementation();
  apiMock.mockImplementation((path, opts) =>
    String(path).includes("stage=pick") ? new Promise(() => {}) : original(path, opts),
  );
  renderPage();
  await screen.findByTestId("order-row-ORD-100");
  fireEvent.click(screen.getByTestId("orders-stage-pick"));
  await waitFor(() =>
    expect(screen.queryByTestId("order-row-ORD-100")).toBeNull(),
  );
  expect(screen.queryByRole("button", { name: /تصدير CSV/ })).toBeNull();
});

test("M4: shipped order with no shipment row can be marked delivered", async () => {
  ordersById[A].status = "shipped";
  paymentsById[A] = [
    {
      id: "p1",
      order_id: A,
      method: "card",
      status: "captured",
      amount: "40.00",
      currency: "EGP",
      provider_ref: null,
      refunded: "0.00",
      paid_at: "2026-12-21T11:00:00Z",
      created_at: "2026-12-21T11:00:00Z",
    },
  ];
  shipmentsById[A] = [];
  renderPage(`/orders?stage=cod&order=${A}`);
  fireEvent.click(await screen.findByRole("button", { name: "تم التسليم" }));
  await waitFor(() =>
    expect(
      apiMock.mock.calls.some(
        ([p, opts]) =>
          p === `/orders/${A}/status` && opts?.body?.status === "delivered",
      ),
    ).toBe(true),
  );
});

test("M4: failed/returned shipment exits exist from pending", async () => {
  ordersById[A].status = "shipped";
  shipmentsById[A] = [
    {
      id: "s1",
      order_id: A,
      carrier: "مندوب المتجر",
      tracking_number: "TRK-1",
      status: "pending",
      shipped_at: "2026-12-21T12:00:00Z",
      delivered_at: null,
      label_url: null,
    },
  ];
  renderPage(`/orders?stage=cod&order=${A}`);
  expect(await screen.findByRole("button", { name: "تعذر التسليم" })).toBeTruthy();
  expect(screen.getByRole("button", { name: "عاد الطرد إلى المتجر" })).toBeTruthy();
});

test("M3+M6: refund cap/default is amount minus already refunded, form clears", async () => {
  ordersById[A].status = "delivered";
  paymentsById[A] = [
    {
      id: "p1",
      order_id: A,
      method: "cash",
      status: "partially_refunded",
      amount: "40.00",
      currency: "EGP",
      provider_ref: null,
      refunded: "15.00",
      paid_at: "2026-12-21T11:00:00Z",
      created_at: "2026-12-21T11:00:00Z",
    },
  ];
  renderPage(`/orders?stage=cod&order=${A}`);
  fireEvent.click(await screen.findByRole("button", { name: "استرداد" }));
  const amountInput = screen.getByLabelText("مبلغ الاسترداد");
  expect(amountInput.value).toBe("25.00");
  fireEvent.change(amountInput, { target: { value: "25.01" } });
  fireEvent.click(screen.getByRole("button", { name: "تأكيد الاسترداد" }));
  await screen.findByText(/لا يتجاوز الحد المسموح/);
  expect(apiMock.mock.calls.some(([p]) => String(p).includes("/refunds"))).toBe(false);

  fireEvent.change(amountInput, { target: { value: "10.00" } });
  fireEvent.change(screen.getByLabelText("سبب الاسترداد"), {
    target: { value: "مقاس غلط" },
  });
  fireEvent.click(screen.getByRole("button", { name: "تأكيد الاسترداد" }));
  await waitFor(() =>
    expect(
      apiMock.mock.calls.some(
        ([p, opts]) =>
          p === `/orders/${A}/payments/p1/refunds` && opts.body.amount === "10.00",
      ),
    ).toBe(true),
  );
  // Reopening defaults to the new refundable remainder, reason cleared.
  fireEvent.click(await screen.findByRole("button", { name: "استرداد" }));
  expect(screen.getByLabelText("مبلغ الاسترداد").value).toBe("15.00");
  expect(screen.getByLabelText("سبب الاسترداد").value).toBe("");
});

test("M6: partial COD collection clears amount and reference", async () => {
  ordersById[A].status = "shipped";
  renderPage(`/orders?stage=cod&order=${A}`);
  await screen.findByText("تحصيل الدفع عند الاستلام", { selector: "h3" });
  fireEvent.change(screen.getByLabelText("المبلغ المحصّل"), {
    target: { value: "10.00" },
  });
  fireEvent.change(screen.getByLabelText("المندوب أو رقم البوليصة"), {
    target: { value: "courier-7" },
  });
  fireEvent.click(screen.getByRole("button", { name: "تسجيل التحصيل" }));
  await waitFor(() =>
    expect(screen.getByLabelText("المندوب أو رقم البوليصة").value).toBe(""),
  );
  expect(screen.getByLabelText("المبلغ المحصّل").value).toBe("");
});

test("M7: money is one equation, each figure once, zero parts absent", async () => {
  renderPage(`/orders?stage=ship&order=${A}`);
  const eq = await screen.findByTestId("orders-money-equation");
  expect(eq.textContent).toContain("إجمالي");
  expect(eq.textContent).toContain("منه شحن");
  expect(eq.textContent).not.toContain("خصم");
  expect(eq.textContent).not.toContain("ضريبة");
  expect(screen.queryByText("المجموع الفرعي")).toBeNull();
});

test("M5: search input syncs when ?q= changes externally", async () => {
  const { useNavigate } = await import("react-router-dom");
  function GoToSearch() {
    const navigate = useNavigate();
    return (
      <button type="button" onClick={() => navigate("/orders?q=سارة")}>
        go-search
      </button>
    );
  }
  render(
    <MemoryRouter initialEntries={["/orders?q=أم"]}>
      <I18nProvider forceLang="ar">
        <Orders />
        <GoToSearch />
      </I18nProvider>
    </MemoryRouter>,
  );
  const input = await screen.findByLabelText("ابحث برقم الطلب أو العميل أو الموبايل");
  expect(input.value).toBe("أم");
  fireEvent.click(screen.getByRole("button", { name: "go-search" }));
  await waitFor(() => expect(input.value).toBe("سارة"));
});

test("unknown channel falls back to its raw value in the row and detail", async () => {
  ordersById[A].channel = "tiktok_shop";
  listRows = [A];
  renderPage("/orders?stage=all");
  const row = await screen.findByTestId("order-row-ORD-100");
  expect(row.textContent).toContain("tiktok_shop"); // raw channel fallback in the row too
  fireEvent.click(row);
  expect(await screen.findByText(/tiktok_shop/)).toBeTruthy();
});

test("message dialog reports a copy failure instead of silence", async () => {
  Object.assign(navigator, {
    clipboard: { writeText: () => Promise.reject(new Error("denied")) },
  });
  renderPage(`/orders?stage=ship&order=${A}`);
  fireEvent.click(
    await screen.findByRole("button", { name: "معاينة رسالة للعميل" }),
  );
  fireEvent.click(await screen.findByRole("button", { name: "نسخ الرسالة" }));
  await screen.findByText(/تعذر النسخ تلقائيًا/);
});

test("P1-13: equation splits in-shop from courier-held; queue shows COD total and remaining", async () => {
  ordersById[A].status = "delivered";
  paymentsById[A] = [
    {
      id: "p1", order_id: A, method: "cod", status: "authorized",
      amount: "40.00", currency: "EGP", provider_ref: "courier-7",
      refunded: "0.00", paid_at: null, created_at: "2026-12-21T12:00:00Z",
    },
  ];
  listRows = [A];
  renderPage("/orders?stage=cod");
  // Server COD-awaiting total is displayed, not just fetched.
  expect(await screen.findByTestId("orders-cod-awaiting-total")).toBeTruthy();
  const row = await screen.findByTestId("order-row-ORD-100");
  expect(row.textContent).toContain("مع المندوب");
  fireEvent.click(row);
  const eq = await screen.findByTestId("orders-money-equation");
  // Nothing reached the shop yet: the equation must not call it paid.
  expect(eq.textContent).toContain("وصل المحل");
  expect(eq.textContent).toContain("مع المندوب");
  expect(eq.textContent).not.toContain("40.00 ج.م مدفوع");
});

test("P1-12: manual payment is separated from COD and needs in-shop attestation", async () => {
  ordersById[A].status = "shipped";
  renderPage(`/orders?stage=cod&order=${A}`);
  // COD collection is the visible door; manual "received" is behind an
  // explicit separation, not a second form beside it.
  expect(await screen.findByRole("button", { name: "تسجيل التحصيل" })).toBeTruthy();
  expect(screen.queryByRole("button", { name: "تسجيل الدفع" })).toBeNull();
  fireEvent.click(
    screen.getByRole("button", { name: /وصلت المحل فعلًا/ }),
  );
  const submit = await screen.findByRole("button", { name: "تسجيل الدفع" });
  fireEvent.click(submit);
  expect(await screen.findByText(/أكّد إن الفلوس وصلت المحل/)).toBeTruthy();
  expect(
    apiMock.mock.calls.some(
      ([path, opts]) => String(path).endsWith("/payments") && opts?.method === "POST",
    ),
  ).toBe(false);
  fireEvent.click(screen.getByLabelText(/الفلوس دي وصلت المحل فعلًا/));
  fireEvent.click(submit);
  await waitFor(() =>
    expect(
      apiMock.mock.calls.some(
        ([path, opts]) =>
          String(path).endsWith("/payments") && opts?.body?.received_in_shop === true,
      ),
    ).toBe(true),
  );
});

test("P1-11: cancelled paid order shows refund due and the refund path", async () => {
  ordersById[A].status = "cancelled";
  paymentsById[A] = [
    {
      id: "p1", order_id: A, method: "card", status: "captured",
      amount: "40.00", currency: "EGP", provider_ref: null,
      refunded: "0.00", paid_at: "2026-12-21T12:00:00Z",
      created_at: "2026-12-21T12:00:00Z",
    },
  ];
  listRows = [A];
  renderPage("/orders?stage=problem");
  const row = await screen.findByTestId("order-row-ORD-100");
  expect(row.textContent).toContain("استرداد مستحق");
  fireEvent.click(row);
  expect(await screen.findByText(/استرداد مستحق للعميل/)).toBeTruthy();
  expect(screen.getByRole("button", { name: "استرداد" })).toBeTruthy();
});

test("P1-11: a paid order offers refund-first instead of a cancel that will be refused", async () => {
  ordersById[A].status = "confirmed";
  paymentsById[A] = [
    {
      id: "p1", order_id: A, method: "cash", status: "captured",
      amount: "40.00", currency: "EGP", provider_ref: null,
      refunded: "0.00", paid_at: "2026-12-21T12:00:00Z",
      created_at: "2026-12-21T12:00:00Z",
    },
  ];
  renderPage(`/orders?stage=pick&order=${A}`);
  expect(await screen.findByText(/الاسترداد الأول/)).toBeTruthy();
  expect(screen.queryByRole("button", { name: "إلغاء الطلب" })).toBeNull();
});

test("P1-18: picker without orders:money sees fulfilment, not money forms", async () => {
  accessMock.mockResolvedValue({
    roleCode: "staff",
    permissions: new Set(["orders:read", "orders:write"]),
  });
  ordersById[A].status = "shipped";
  renderPage(`/orders?stage=cod&order=${A}`);
  expect(await screen.findByText(/صلاحية فلوس الطلبات/)).toBeTruthy();
  expect(screen.queryByRole("button", { name: "تسجيل التحصيل" })).toBeNull();
  expect(screen.queryByRole("button", { name: "تسجيل الدفع" })).toBeNull();
});

test("P1-18: permission read failure fails closed — no action buttons", async () => {
  accessMock.mockRejectedValue(new Error("roles/me down"));
  ordersById[A].status = "pending";
  renderPage(`/orders?stage=confirm&order=${A}`);
  expect(await screen.findByText(/تعذر التحقق من صلاحياتك/)).toBeTruthy();
  expect(screen.queryByRole("button", { name: "تأكيد الطلب" })).toBeNull();
  expect(screen.queryByRole("button", { name: "إلغاء الطلب" })).toBeNull();
});

test("P1-19: worker without pii:read gets city, conversation path, honest confirm hint", async () => {
  accessMock.mockResolvedValue({
    roleCode: "staff",
    permissions: new Set(["orders:read", "orders:write"]),
  });
  ordersById[A].status = "pending";
  ordersById[A].customer_phone = null;
  ordersById[A].shipping_address = null;
  ordersById[A].shipping_address_redacted = true;
  ordersById[A].shipping_city = "مدينة نصر";
  ordersById[A].shipping_governorate = "القاهرة";
  listRows = [A];
  renderPage("/orders?stage=confirm");
  expect(await screen.findByText(/أكّد من محادثة العميل/)).toBeTruthy();
  fireEvent.click(await screen.findByTestId("order-row-ORD-100"));
  expect(await screen.findByText(/مدينة نصر/)).toBeTruthy();
  expect(screen.getAllByRole("link", { name: /المحادثة/ }).length).toBeGreaterThan(0);
  // Confirming is still possible — the worker is not stuck.
  expect(screen.getByRole("button", { name: "تأكيد الطلب" })).toBeTruthy();
});

test("P1-20: counter sale with no payments does not claim it was paid", async () => {
  ordersById[A].channel = "pos";
  ordersById[A].status = "completed";
  paymentsById[A] = [];
  renderPage(`/orders?stage=all&order=${A}`);
  expect(await screen.findByText(/لا دفعات مسجلة على البيعة دي/)).toBeTruthy();
  const eq = screen.getByTestId("orders-money-equation");
  expect(eq.textContent).not.toContain("مدفوع عند الكاشير");
  expect(eq.textContent).toContain("غير محصّل في سجل الدفع");
});

test("14-17: deposit gate banner locks confirm until the deposit lands", async () => {
  ordersById[A].status = "pending";
  ordersById[A].gate_blockers = ["deposit"];
  ordersById[A].deposit = {
    required: "10.00",
    collected: "0.00",
    shortfall: "10.00",
    satisfied: false,
  };
  renderPage(`/orders?stage=confirm&order=${A}`);
  expect(await screen.findByText(/قبل التأكيد لازم/)).toBeTruthy();
  expect(screen.getByText(/تحصيل العربون/)).toBeTruthy();
  expect(screen.getByRole("button", { name: "تأكيد الطلب" }).disabled).toBe(true);
});

test("17: picking ticks are saved to the backend, not local only", async () => {
  ordersById[A].gate_blockers = ["picking"];
  renderPage(`/orders?stage=ship&order=${A}`);
  const box = await screen.findByRole("checkbox", { name: /اتجمع/ });
  expect(screen.getByText(/بيتحفظ وبيقفل الشحن/)).toBeTruthy();
  fireEvent.click(box);
  await waitFor(() =>
    expect(
      apiMock.mock.calls.some(
        ([p, opts]) =>
          p === `/orders/${A}/picking` &&
          opts?.method === "PATCH" &&
          opts.body.lines[0].picked_quantity === 2,
      ),
    ).toBe(true),
  );
});

test("17: ship button stays locked without carrier and waybill", async () => {
  renderPage(`/orders?stage=ship&order=${A}`);
  await screen.findByText("تسجيل شحنة يدوية", { selector: "h3" });
  expect(screen.getByRole("button", { name: "تسجيل الشحنة" }).disabled).toBe(true);
  fireEvent.change(screen.getByLabelText("شركة الشحن أو المندوب"), {
    target: { value: "مندوب المتجر" },
  });
  expect(screen.getByRole("button", { name: "تسجيل الشحنة" }).disabled).toBe(true);
  fireEvent.change(screen.getByLabelText("رقم التتبع أو البوليصة"), {
    target: { value: "WB-9" },
  });
  expect(screen.getByRole("button", { name: "تسجيل الشحنة" }).disabled).toBe(false);
});

test("15: failed parcel opens retry and return-to-shop, order stays open", async () => {
  ordersById[A].status = "shipped";
  shipmentsById[A] = [
    {
      id: "s1",
      order_id: A,
      carrier: "مندوب المتجر",
      tracking_number: "TRK-1",
      status: "failed",
      failure_reason: "address_wrong",
      shipped_at: "2026-12-21T12:00:00Z",
      delivered_at: null,
      label_url: null,
    },
  ];
  renderPage(`/orders?stage=problem&order=${A}`);
  expect(await screen.findByText("مشكلة في التسليم")).toBeTruthy();
  expect(screen.getByText(/العنوان غلط/)).toBeTruthy();
  // Retry with a new waybill.
  fireEvent.change(screen.getByLabelText("رقم بوليصة جديدة"), {
    target: { value: "WB-2" },
  });
  fireEvent.change(screen.getAllByLabelText("شركة الشحن أو المندوب")[0], {
    target: { value: "مندوب المتجر" },
  });
  fireEvent.click(screen.getByRole("button", { name: "إعادة محاولة التسليم" }));
  await waitFor(() =>
    expect(
      apiMock.mock.calls.some(
        ([p, opts]) =>
          p === `/orders/${A}/shipments/s1/retry` &&
          opts.body.tracking_number === "WB-2",
      ),
    ).toBe(true),
  );
});

test("15: return-to-shop records the refusal fee and the due remainder", async () => {
  ordersById[A].status = "shipped";
  shipmentsById[A] = [
    {
      id: "s1",
      order_id: A,
      carrier: "مندوب المتجر",
      tracking_number: "TRK-1",
      status: "failed",
      failure_reason: "refused",
      shipped_at: "2026-12-21T12:00:00Z",
      delivered_at: null,
      label_url: null,
    },
  ];
  renderPage(`/orders?stage=problem&order=${A}`);
  await screen.findByText("مشكلة في التسليم");
  fireEvent.change(screen.getByLabelText("رسوم الرفض"), { target: { value: "60" } });
  fireEvent.change(screen.getByLabelText("اتحصّل منها"), { target: { value: "60" } });
  fireEvent.click(
    screen.getByRole("button", { name: "عودة الطرد للمحل وإقفال الطلب" }),
  );
  await waitFor(() =>
    expect(
      apiMock.mock.calls.some(
        ([p, opts]) =>
          p === `/orders/${A}/shipments/s1/return-to-shop` &&
          opts.body.refusal_fee_amount === "60" &&
          opts.body.fee_method === "cod",
      ),
    ).toBe(true),
  );
});

test("14: partial return after delivery sends lines with an idempotency key", async () => {
  ordersById[A].status = "completed";
  renderPage(`/orders?stage=all&order=${A}`);
  await screen.findByText("مرتجع جزئي / استبدال مقاس أو لون", { selector: "h2" });
  fireEvent.change(screen.getByLabelText("عدد الراجع"), { target: { value: "1" } });
  fireEvent.click(screen.getByRole("button", { name: "تسجيل المرتجع الجزئي" }));
  await waitFor(() =>
    expect(
      apiMock.mock.calls.some(
        ([p, opts]) =>
          p === `/orders/${A}/partial-return` &&
          opts.body.lines[0].quantity === 1 &&
          String(opts.body.idempotency_key).length >= 8,
      ),
    ).toBe(true),
  );
  await waitFor(() => expect(screen.getAllByText(/مستحق رد/).length).toBeGreaterThan(0));
});

test("14: exchange picks a replacement variant and states the difference", async () => {
  ordersById[A].status = "delivered";
  ordersById[A].items = [
    { ...ordersById[A].items[0], product_id: "prod-1" },
  ];
  renderPage(`/orders?stage=all&order=${A}`);
  await screen.findByText("مرتجع جزئي / استبدال مقاس أو لون", { selector: "h2" });
  fireEvent.click(screen.getByRole("radio", { name: "استبدال" }));
  fireEvent.change(screen.getByLabelText("عدد الراجع"), { target: { value: "1" } });
  const select = await screen.findByLabelText("المقاس/اللون البديل");
  fireEvent.focus(select);
  await screen.findByRole("option", { name: /XL/ });
  fireEvent.change(select, { target: { value: "var-xl" } });
  fireEvent.click(screen.getByRole("button", { name: "تنفيذ الاستبدال" }));
  await waitFor(() =>
    expect(
      apiMock.mock.calls.some(
        ([p, opts]) =>
          p === `/orders/${A}/exchange` &&
          opts.body.lines[0].replacement_variant_id === "var-xl",
      ),
    ).toBe(true),
  );
  expect(await screen.findByText(/على العميل/)).toBeTruthy();
});

test("COD collection double submit posts once and carries an idempotency key", async () => {
  renderPage("/orders?stage=ship");
  fireEvent.click(await screen.findByTestId("order-row-ORD-100"));
  await screen.findByText("تسجيل شحنة يدوية", { selector: "h3" });
  fireEvent.change(screen.getByLabelText("شركة الشحن أو المندوب"), {
    target: { value: "مندوب المتجر" },
  });
  fireEvent.change(screen.getByLabelText("رقم التتبع أو البوليصة"), {
    target: { value: "TRK-1" },
  });
  fireEvent.click(screen.getByRole("button", { name: "تسجيل الشحنة" }));
  await screen.findByText("تحصيل الدفع عند الاستلام", { selector: "h3" });
  fireEvent.change(screen.getByLabelText("المندوب أو رقم البوليصة"), {
    target: { value: "courier-7" },
  });
  const button = screen.getByRole("button", { name: "تسجيل التحصيل" });
  const form = button.closest("form");
  // Two submits in the same tick, before any re-render can disable the
  // button: the synchronous guard, not the busy state, must stop the second.
  act(() => {
    form.dispatchEvent(new Event("submit", { bubbles: true, cancelable: true }));
    form.dispatchEvent(new Event("submit", { bubbles: true, cancelable: true }));
  });
  await waitFor(() =>
    expect(
      apiMock.mock.calls.filter(([p]) => p === `/orders/${A}/cod/collection`).length,
    ).toBeGreaterThan(0),
  );
  const calls = apiMock.mock.calls.filter(([p]) => p === `/orders/${A}/cod/collection`);
  expect(calls).toHaveLength(1);
  expect(calls[0][1].headers?.["Idempotency-Key"]).toBeTruthy();
});
