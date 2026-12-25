// @vitest-environment jsdom
/**
 * Inbox tools beside a conversation: a saved reply fills the composer
 * (never sends), the product card needs an explicit confirm, and the
 * consent chip records what staff attest. The rail earns its height
 * with status dots, unread, connected count and open/closed.
 */
import React from "react";
import { MemoryRouter } from "react-router-dom";
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, test, vi } from "vitest";
import { I18nProvider } from "@/lib/i18n";
import { ConsentChip, ProductCardPicker, SavedReplyPicker, filterSavedReplies } from "./InboxTools";
import ChannelSwitcher from "./ChannelSwitcher";

const { apiMock } = vi.hoisted(() => ({ apiMock: vi.fn() }));
vi.mock("@/lib/api", () => ({
  api: apiMock,
  apiUrl: (path) => `/api/v1${path}`,
  getWorkspaceScope: () => ({ workspaceId: null, locationId: null }),
}));

const conversation = { id: "conv-1", customer: "منى", channel: "whatsapp" };

beforeEach(() => {
  localStorage.setItem("salesos.lang", "ar");
  apiMock.mockReset();
  apiMock.mockImplementation((path, opts) => {
    if (path.startsWith("/inbox/saved-replies?")) {
      return Promise.resolve({
        items: [
          { id: "sr-1", title: "الشحن", shortcut: "shipping", body: "الشحن ٦٠ جنيه", channels: [] },
          { id: "sr-2", title: "انستجرام بس", shortcut: null, body: "خاص", channels: ["instagram"] },
        ],
      });
    }
    if (path === "/inbox/saved-replies/sr-1/use") {
      return Promise.resolve({ id: "sr-1", body: "أهلًا منى، الشحن ٦٠ جنيه", usage_count: 3 });
    }
    if (path.startsWith("/products/page")) {
      return Promise.resolve({
        items: [
          {
            id: "p-1",
            title: "فستان صيفي",
            images: [],
            variants: [{ id: "v-1", price: "450", stock: 2, option_values: { size: "M" } }],
          },
        ],
      });
    }
    if (path === "/conversations/conv-1/product-card" && opts?.method === "POST") {
      return Promise.resolve({ id: "m-1" });
    }
    if (path === "/conversations/conv-1/consent" && opts?.method === "POST") {
      return Promise.resolve({ granted: opts.body.granted, status: opts.body.granted ? "granted" : "revoked" });
    }
    if (path === "/conversations/conv-1/consent") {
      return Promise.resolve({ granted: false, status: null });
    }
    if (path === "/inbox/automation") return Promise.resolve({ open_now: true });
    return Promise.resolve({});
  });
});

afterEach(() => cleanup());

const wrap = (node) => render(<I18nProvider>{node}</I18nProvider>);

describe("filterSavedReplies", () => {
  test("channel scope and /shortcut search", () => {
    const items = [
      { title: "أ", shortcut: "ship", body: "x", channels: [] },
      { title: "ب", shortcut: null, body: "y", channels: ["instagram"] },
    ];
    expect(filterSavedReplies(items, "", "whatsapp")).toHaveLength(1);
    expect(filterSavedReplies(items, "/ship", "whatsapp")).toHaveLength(1);
    expect(filterSavedReplies(items, "zzz", "whatsapp")).toHaveLength(0);
  });
});

test("saved reply inserts into the composer, it does not send", async () => {
  const onInsert = vi.fn();
  wrap(<SavedReplyPicker conversation={conversation} channel="whatsapp" onInsert={onInsert} />);
  fireEvent.click(screen.getByTestId("saved-reply-picker"));
  fireEvent.click(await screen.findByText("الشحن"));
  await waitFor(() => expect(onInsert).toHaveBeenCalledWith("أهلًا منى، الشحن ٦٠ جنيه"));
  const posts = apiMock.mock.calls.filter(([, opts]) => opts?.method === "POST");
  expect(posts.map(([path]) => path)).toEqual(["/inbox/saved-replies/sr-1/use"]);
});

test("product card sends only after variant pick + explicit confirm", async () => {
  wrap(<ProductCardPicker conversation={conversation} lang="ar" />);
  fireEvent.click(screen.getByTestId("product-card-picker"));
  fireEvent.change(screen.getByLabelText(/ابحث باسم المنتج/), { target: { value: "فستان" } });
  fireEvent.click(await screen.findByRole("button", { name: /M/ }));
  expect(apiMock.mock.calls.some(([path]) => path.endsWith("/product-card"))).toBe(false);
  fireEvent.click(screen.getByRole("button", { name: "إرسال البطاقة" }));
  expect(await screen.findByText("أُرسلت بطاقة المنتج")).toBeTruthy();
  const post = apiMock.mock.calls.find(([path]) => path.endsWith("/product-card"));
  expect(post[1].body).toMatchObject({ variant_id: "v-1", lang: "ar" });
});

test("consent chip shows none, records a grant with its method", async () => {
  wrap(<ConsentChip conversation={conversation} />);
  expect(await screen.findByText("لا توجد موافقة تسويق مسجلة")).toBeTruthy();
  fireEvent.click(screen.getByTestId("consent-chip"));
  fireEvent.click(screen.getByRole("button", { name: "تسجيل موافقة" }));
  expect(await screen.findByText("موافق على رسائل التسويق")).toBeTruthy();
  const post = apiMock.mock.calls.find(
    ([path, opts]) => path.endsWith("/consent") && opts?.method === "POST"
  );
  expect(post[1].body).toEqual({ granted: true, method: "in_chat" });
});

test("channel rail shows status, unread, connected count, open-now and tools door", async () => {
  const channels = [
    { id: "whatsapp", name: "واتساب", icon: "MessageCircle", connected: true, accent: "#25d366" },
    { id: "instagram", name: "انستجرام", icon: "Instagram", connected: false, accent: "#e1306c" },
  ];
  render(
    <I18nProvider>
      <MemoryRouter>
        <ChannelSwitcher channels={channels} active="whatsapp" unreadByChannel={{ whatsapp: 4 }} onSelect={() => {}} />
      </MemoryRouter>
    </I18nProvider>
  );
  expect(screen.getByTestId("channel-status-whatsapp")).toBeTruthy();
  expect(screen.queryByTestId("channel-status-instagram")).toBeNull();
  expect(screen.getByTestId("rail-connected-count").textContent).toContain("1/2");
  expect(screen.getByTestId("rail-total-unread").textContent).toBe("4");
  expect(await screen.findByTestId("rail-open-now")).toBeTruthy();
  // HAMED 2026-12-24: no settings door in the rail, no beige tint —
  // the rail matches the inbox reference surface.
  expect(screen.queryByTestId("rail-inbox-tools")).toBeNull();
  expect(screen.getByTestId("channel-rail").className).toContain("bg-card");
  expect(screen.getByTestId("channel-rail").className).not.toContain("warm-bg");
});

test("unconnected WhatsApp/Telegram with demo data open as preview; connected count stays honest", async () => {
  const channels = [
    { id: "whatsapp", name: "WhatsApp", icon: "MessageCircle", connected: false, readOnlyPreview: true, accent: "#25d366" },
    { id: "telegram", name: "Telegram", icon: "Send", connected: false, readOnlyPreview: true, accent: "#229ed9" },
    { id: "instagram", name: "Instagram", icon: "Instagram", connected: false, accent: "#e1306c" },
    { id: "messenger", name: "Messenger", icon: "MessagesSquare", connected: true, accent: "#0084ff" },
  ];
  const onSelect = vi.fn();
  render(
    <I18nProvider>
      <MemoryRouter>
        <ChannelSwitcher channels={channels} active="messenger" unreadByChannel={{ whatsapp: 6, telegram: 6 }} onSelect={onSelect} />
      </MemoryRouter>
    </I18nProvider>
  );
  const wa = screen.getByTestId("channel-tile-whatsapp");
  const tg = screen.getByTestId("channel-tile-telegram");
  expect(wa.disabled).toBe(false);
  expect(tg.disabled).toBe(false);
  expect(wa.getAttribute("aria-label")).toContain("غير متصلة");
  expect(wa.getAttribute("aria-label")).toContain("تجريبية");
  // Amber preview dot, never the green connected dot.
  expect(screen.getByTestId("channel-preview-whatsapp")).toBeTruthy();
  expect(screen.getByTestId("channel-preview-telegram")).toBeTruthy();
  expect(screen.queryByTestId("channel-status-whatsapp")).toBeNull();
  expect(screen.queryByTestId("channel-status-telegram")).toBeNull();
  // A disconnected channel without demo data stays locked as before.
  expect(screen.getByTestId("channel-tile-instagram").disabled).toBe(true);
  // Only the truly connected channel counts.
  expect(screen.getByTestId("rail-connected-count").textContent).toContain("1/4");
  fireEvent.click(wa);
  expect(onSelect).toHaveBeenCalledWith("whatsapp");
  fireEvent.click(tg);
  expect(onSelect).toHaveBeenCalledWith("telegram");
});
