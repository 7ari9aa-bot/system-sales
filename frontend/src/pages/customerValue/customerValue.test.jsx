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
    if (p === "/customer-value/store-credit/accounts") {
      return Promise.resolve({
        accounts: [],
        liability: [{ currency: "EGP", total_balance: "124.50", accounts: 1 }],
      });
    }
    if (p === "/customer-value/gift-cards" && !opts?.method) {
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
  renderPage(StoreCredit, "/customer-value/store-credit");
  await screen.findByText(/124\.50 EGP/);
  expect(screen.getByText("بطاقات الهدايا")).toBeTruthy();
  expect(screen.getByText("إرجاع دون فاتورة")).toBeTruthy();
});

test("gift card code is shown once after issuing", async () => {
  renderPage(GiftCards, "/customer-value/gift-cards");
  await screen.findByText("لا توجد بطاقات هدايا بعد.");
  fireEvent.change(screen.getByLabelText("القيمة"), { target: { value: "300" } });
  fireEvent.click(screen.getByText("إصدار البطاقة"));
  await screen.findByDisplayValue("ABCD-EFGH-JKMN-PQRS");
});

test("loyalty page is honest when there are no orders to classify", async () => {
  renderPage(LoyaltyRfm, "/customer-value/loyalty");
  await screen.findByText(/لا توجد طلبات مكتملة/);
});

test("consent centre hides the profile without personalization consent", async () => {
  renderPage(ConsentCentre, "/customer-value/consents");
  fireEvent.change(screen.getByLabelText("ابحث عن عميل"), { target: { value: "منى" } });
  fireEvent.click(await screen.findByText("منى أحمد"));
  await screen.findByText(/لا توجد موافقة تخصيص سارية/);
  expect(screen.queryByText("حفظ الملف")).toBeNull();
});
