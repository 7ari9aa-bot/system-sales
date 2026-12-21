// @vitest-environment jsdom
/**
 * Customer-value pages: server figures only, gift code shown once, the
 * profile hidden without personalization consent, RFM honest when empty.
 */
import React from "react";
import { expect, test, vi, beforeEach } from "vitest";
import { cleanup, render, screen, fireEvent } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { I18nProvider } from "@/lib/i18n";
import StoreCredit from "./StoreCredit";
import GiftCards from "./GiftCards";
import LoyaltyRfm from "./LoyaltyRfm";
import ConsentCentre from "./ConsentCentre";
import { setShopCurrency } from "@/cashier/lib/format";

const { apiMock } = vi.hoisted(() => ({ apiMock: vi.fn() }));
vi.mock("@/lib/api", () => ({
  getWorkspaceScope: () => ({}),
  api: apiMock,
  apiCached: apiMock,
  peekCache: () => null,
}));

beforeEach(() => {
  cleanup();
  apiMock.mockReset();
  apiMock.mockImplementation((path, opts) => {
    const p = String(path);
    if (p.startsWith("/customer-value/store-credit/accounts")) {
      return Promise.resolve({
        accounts: [],
        liability: [{ currency: "EGP", total_balance: "124.50", accounts: 1 }],
      });
    }
    if (p.startsWith("/customer-value/gift-cards") && !opts?.method) {
      return Promise.resolve({ cards: [] });
    }
    if (p === "/customer-value/gift-cards" && opts?.method === "POST") {
      return Promise.resolve({ id: "g-1", code: "ABCD-EFGH-JKMN-PQRS", code_last4: "PQRS" });
    }
    if (p === "/customer-value/loyalty/program") return Promise.resolve({ program: null });
    if (p.startsWith("/customer-value/rfm")) {
      return Promise.resolve({ days: 365, currency: "EGP", customers: [], segments: {} });
    }
    if (p.startsWith("/customers?")) {
      return Promise.resolve({ items: [{ id: "c-1", name: "منى أحمد", phone: "0100" }] });
    }
    if (p === "/customer-value/consents/customers/c-1") {
      return Promise.resolve({
        customer_id: "c-1",
        purposes: [
          { purpose: "marketing", granted: false, channels: [] },
          { purpose: "personalization", granted: false, channels: [] },
        ],
        preference: null,
      });
    }
    return Promise.resolve({});
  });
});

function renderPage(Page, path) {
  return render(
    <I18nProvider forceLang="ar">
      <MemoryRouter initialEntries={[path]}>
        <Page />
      </MemoryRouter>
    </I18nProvider>
  );
}

test("store credit page shows the server liability and the function nav", async () => {
  renderPage(StoreCredit, "/value/credit");
  await screen.findByText(/124\.50 EGP/);
  expect(screen.getByText("بطاقات الهدايا")).toBeTruthy();
  expect(screen.getByText("إرجاع دون فاتورة")).toBeTruthy();
});

test("gift card code is shown once after issuing", async () => {
  renderPage(GiftCards, "/value/gift");
  await screen.findByText("لا توجد بطاقات هدايا بعد.");
  fireEvent.change(screen.getByLabelText("القيمة"), { target: { value: "300" } });
  fireEvent.click(screen.getByText("إصدار البطاقة"));
  await screen.findByDisplayValue("ABCD-EFGH-JKMN-PQRS");
});

test("loyalty page is honest when there are no orders to classify", async () => {
  renderPage(LoyaltyRfm, "/value/loyalty");
  await screen.findByText(/لا توجد طلبات مكتملة/);
});

test("consent centre hides the profile without personalization consent", async () => {
  renderPage(ConsentCentre, "/value/consents");
  fireEvent.change(screen.getByLabelText("ابحث عن عميل"), { target: { value: "منى" } });
  fireEvent.click(await screen.findByText("منى أحمد"));
  await screen.findByText(/لا توجد موافقة تخصيص سارية/);
  expect(screen.queryByText("حفظ الملف")).toBeNull();
});

test("gift issue retry reuses one idempotency key and sends the shop currency", async () => {
  setShopCurrency("SAR");
  const posts = [];
  apiMock.mockImplementation((path, opts) => {
    const p = String(path);
    if (p.startsWith("/customer-value/gift-cards") && !opts?.method) {
      return Promise.resolve({ cards: [] });
    }
    if (p === "/customer-value/gift-cards" && opts?.method === "POST") {
      posts.push(JSON.parse(opts.body));
      if (posts.length === 1) return Promise.reject(new Error("انقطع الاتصال"));
      return Promise.resolve({ id: "g-2", code: "WXYZ-2345-6789-ABCD", code_last4: "ABCD" });
    }
    return Promise.resolve({});
  });
  renderPage(GiftCards, "/value/gift");
  await screen.findByText("لا توجد بطاقات هدايا بعد.");
  fireEvent.change(screen.getByLabelText("القيمة"), { target: { value: "300" } });
  fireEvent.click(screen.getByText("إصدار البطاقة"));
  await screen.findByText("انقطع الاتصال");
  fireEvent.click(screen.getByText("إصدار البطاقة"));
  await screen.findByDisplayValue("WXYZ-2345-6789-ABCD");
  expect(posts).toHaveLength(2);
  expect(posts[0].idempotency_key).toBeTruthy();
  expect(posts[1].idempotency_key).toBe(posts[0].idempotency_key);
  expect(posts[0].currency).toBe("SAR");
  setShopCurrency("");
});

test("loyalty rules cannot be saved over defaults when the load fails", async () => {
  apiMock.mockImplementation((path) => {
    const p = String(path);
    if (p === "/customer-value/loyalty/program") {
      return Promise.reject(new Error("انقطع الاتصال"));
    }
    if (p.startsWith("/customer-value/rfm")) {
      return Promise.resolve({ days: 365, currency: "EGP", customers: [], segments: {} });
    }
    return Promise.resolve({});
  });
  renderPage(LoyaltyRfm, "/value/loyalty");
  await screen.findByText(/لم تُحمّل القواعد المحفوظة/);
  expect(screen.getByText("حفظ القواعد").disabled).toBe(true);
  expect(screen.getByText("إعادة المحاولة")).toBeTruthy();
});

test("gift issue key survives editing the amount away and back", async () => {
  const posts = [];
  apiMock.mockImplementation((path, opts) => {
    const p = String(path);
    if (p.startsWith("/customer-value/gift-cards") && !opts?.method) {
      return Promise.resolve({ cards: [] });
    }
    if (p === "/customer-value/gift-cards" && opts?.method === "POST") {
      posts.push(JSON.parse(opts.body));
      if (posts.length === 1) return Promise.reject(new Error("انقطع الاتصال"));
      return Promise.resolve({ id: "g-3", code: null, code_last4: "PQRS", replayed: true });
    }
    return Promise.resolve({});
  });
  renderPage(GiftCards, "/value/gift");
  await screen.findByText("لا توجد بطاقات هدايا بعد.");
  const amount = screen.getByLabelText("القيمة");
  fireEvent.change(amount, { target: { value: "300" } });
  fireEvent.click(screen.getByText("إصدار البطاقة"));
  await screen.findByText("انقطع الاتصال");
  // Edit away and back to the same value: still the same attempt.
  fireEvent.change(amount, { target: { value: "250" } });
  fireEvent.change(amount, { target: { value: "300" } });
  fireEvent.click(screen.getByText("إصدار البطاقة"));
  await screen.findByText("أُصدرت هذه البطاقة من قبل");
  expect(posts).toHaveLength(2);
  expect(posts[1].idempotency_key).toBe(posts[0].idempotency_key);
});

test("voiding a gift card asks first and does nothing when refused", async () => {
  const calls = [];
  apiMock.mockImplementation((path, opts) => {
    const p = String(path);
    calls.push([p, opts?.method]);
    if (p.startsWith("/customer-value/gift-cards") && !opts?.method) {
      return Promise.resolve({
        cards: [
          { id: "g-9", code_last4: "PQRS", balance: "120.00", currency: "EGP", status: "active", recipient_name: "" },
        ],
      });
    }
    return Promise.resolve({});
  });
  const confirmSpy = vi.fn(() => false);
  vi.stubGlobal("confirm", confirmSpy);
  renderPage(GiftCards, "/value/gift");
  await screen.findByText(/PQRS/);
  fireEvent.click(screen.getByText("إلغاء"));
  expect(confirmSpy).toHaveBeenCalledTimes(1);
  expect(calls.some(([p]) => p.includes("/void"))).toBe(false);
  vi.unstubAllGlobals();
});

test("gift card list says how many of how many and loads the rest", async () => {
  const card = (id, last4) => ({
    id, code_last4: last4, balance: "10.00", currency: "EGP", status: "active", recipient_name: "",
  });
  apiMock.mockImplementation((path, opts) => {
    const p = String(path);
    if (p.startsWith("/customer-value/gift-cards") && !opts?.method) {
      if (p.includes("offset=1")) {
        return Promise.resolve({ cards: [card("g-2", "WXYZ")], total_cards: 2 });
      }
      return Promise.resolve({ cards: [card("g-1", "PQRS")], total_cards: 2 });
    }
    return Promise.resolve({});
  });
  renderPage(GiftCards, "/value/gift");
  await screen.findByText(/يُعرض 1 من 2 بطاقة/);
  fireEvent.click(screen.getByText("تحميل المزيد"));
  await screen.findByText(/WXYZ/);
  expect(screen.queryByText("تحميل المزيد")).toBeNull();
});
