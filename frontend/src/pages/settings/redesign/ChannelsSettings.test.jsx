/**
 * Failing-first: the redesign channels page.
 *
 * What must hold:
 * - WhatsApp / Messenger / Instagram rows with connection state + a working
 *   Connect/Disconnect (the OAuth flow exactly as-is, via useChannelConnect).
 * - The 5 DEAD manual credential fields are gone: Facebook Page ID + token,
 *   Instagram account ID + token, Messenger token — the manual form could
 *   never open for those channels. Telegram token + Webchat key stay (live).
 * - Greeting is the Messenger greeting only (PUT /messenger/profile/greeting):
 *   there is no general greeting/away/quick-replies backend, so no dead rows
 *   for them.
 */
import React from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { MemoryRouter } from "react-router-dom";
import { describe, expect, test, vi, beforeEach } from "vitest";
import { I18nProvider } from "@/lib/i18n";
import ChannelsSettings, {
  loadMessengerGreeting,
  saveMessengerGreeting,
} from "./ChannelsSettings";

const CHANNELS = [
  { id: "whatsapp", connected: true, status: "connected", integrationId: "i-wa", credentialsVerified: true, displayName: "WhatsApp" },
  { id: "messenger", connected: true, status: "connected", integrationId: "i-ms", credentialsVerified: true, displayName: "Messenger" },
  { id: "instagram", connected: false, status: "disconnected", integrationId: null, displayName: "Instagram" },
  { id: "telegram", connected: false, status: "disconnected", integrationId: null, displayName: "Telegram" },
  { id: "webchat", connected: false, status: "disconnected", integrationId: null, displayName: "Webchat", publicKey: "pk_test_123" },
];

let connectState;
vi.mock("@/hooks/useRealData", () => ({
  useRealChannels: () => ({
    channels: CHANNELS,
    loading: false,
    error: "",
    reload: vi.fn(() => Promise.resolve()),
  }),
}));
vi.mock("@/pages/settings/channels/useChannelConnect", () => ({
  useChannelConnect: () => connectState,
}));
vi.mock("@/lib/api", () => ({
  api: vi.fn(() => Promise.resolve(null)),
}));

function baseConnectState(overrides = {}) {
  return {
    metaConnecting: "",
    instagramMethod: "login",
    setInstagramMethod: vi.fn(),
    connectingMs: 0,
    whatsappSdkLoading: false,
    pageChoice: null,
    pageChoiceBusy: false,
    pageChoiceError: "",
    choosePage: vi.fn(),
    cancelPageChoice: vi.fn(),
    notice: "",
    setNotice: vi.fn(),
    formError: "",
    setFormError: vi.fn(),
    handleConnect: vi.fn(),
    ...overrides,
  };
}

beforeEach(() => {
  connectState = baseConnectState();
});

const render = () =>
  renderToStaticMarkup(
    <MemoryRouter>
      <I18nProvider>
        <ChannelsSettings />
      </I18nProvider>
    </MemoryRouter>
  );

describe("ChannelsSettings (redesign)", () => {
  test("renders one row per channel with its connection state", () => {
    const html = render();
    for (const channel of CHANNELS) {
      expect(html).toContain(`data-testid="rd-channel-${channel.id}"`);
    }
    expect(html).toMatch(/متصل|connected/i);
  });

  test("connected channels offer Disconnect, unconnected ones offer Connect", () => {
    const html = render();
    expect(html).toContain('data-testid="rd-disconnect-whatsapp"');
    expect(html).toContain('data-testid="rd-disconnect-messenger"');
    expect(html).toContain('data-testid="rd-connect-instagram"');
    expect(html).toContain('data-testid="rd-connect-telegram"');
  });

  test("the 5 dead manual credential fields never render", () => {
    const html = render();
    expect(html).not.toContain('name="page_id"');
    expect(html).not.toContain('name="page_access_token"');
    expect(html).not.toContain('name="account_id"');
    // The messenger token field shared the api_key name with nothing else live;
    // telegram's live field is bot_token, webchat's key is read-only.
    expect(html).not.toContain("page_access_token");
    expect(html).not.toContain("account_id");
  });

  test("the live Telegram token form opens from the Telegram row (and only its field)", () => {
    const html = renderToStaticMarkup(
      <MemoryRouter>
        <I18nProvider>
          <ChannelsSettings openChannel="telegram" />
        </I18nProvider>
      </MemoryRouter>
    );
    expect(html).toContain('name="bot_token"');
    expect(html).not.toContain('name="page_id"');
    expect(html).not.toContain('name="page_access_token"');
    expect(html).not.toContain('name="account_id"');
  });

  test("the Messenger greeting section is present (the only real greeting)", () => {
    const html = render();
    expect(html).toContain('data-testid="rd-greeting-text"');
    // Autosaves on blur (quiet "✓ تم الحفظ") — no save button for a
    // low-stakes text field, per the second research §4.5.
    expect(html).not.toContain('data-testid="rd-greeting-save"');
    expect(html).toMatch(/ماسنجر|Messenger/);
  });

  test("no WhatsApp greeting, away message or quick-replies controls exist", () => {
    const html = render();
    expect(html).not.toContain('data-testid="rd-away-text"');
    expect(html).not.toContain('data-testid="rd-quick-add"');
    expect(html).not.toContain('data-testid="rd-greeting-auto"');
  });

  // Settings-quality D22/D24: status said once (badge), every channel gets a
  // plain-Arabic one-liner, one Instagram spelling, honest quick-replies note.
  test("connection status appears once per channel, with an explanation line", () => {
    const html = renderToStaticMarkup(
      <MemoryRouter><I18nProvider forceLang="ar"><ChannelsSettings /></I18nProvider></MemoryRouter>
    );
    // 3 disconnected channels in the fixture -> exactly 3 badges saying it
    // (their status is "disconnected", which reads as needs-attention).
    expect(html.split("محتاج تدخّل منك").length - 1).toBe(3);
    expect(html).toContain("رسائل عملاءك على ماسنجر توصل هنا");
    expect(html).toContain("رسائل عملاءك على إنستجرام توصل هنا");
    expect(html).not.toContain("إنستغرام");
  });

  test("quick replies are explained honestly, not faked as a control", () => {
    const html = renderToStaticMarkup(
      <MemoryRouter><I18nProvider forceLang="ar"><ChannelsSettings /></I18nProvider></MemoryRouter>
    );
    expect(html).toContain('data-testid="rd-quick-replies-note"');
    expect(html).toContain("الردود السريعة");
    expect(html).not.toContain('data-testid="rd-quick-add"');
  });

  test("greeting placeholder is visually distinct from real content", () => {
    const html = render();
    expect(html).toContain("placeholder:italic");
    expect(html).toContain("0/160");
  });
});

describe("messenger greeting helpers", () => {
  test("loadMessengerGreeting reads Meta's stored greeting (array shape)", async () => {
    const api = vi.fn(() =>
      Promise.resolve({ settings: { greeting: [{ locale: "default", text: "أهلاً بيك" }] } })
    );
    await expect(loadMessengerGreeting(api)).resolves.toBe("أهلاً بيك");
    expect(api).toHaveBeenCalledWith("/messenger/profile");
  });

  test("loadMessengerGreeting tolerates the object shape and an empty profile", async () => {
    const api = vi.fn(() =>
      Promise.resolve({ settings: { greeting: { text: "hi" } } })
    );
    await expect(loadMessengerGreeting(api)).resolves.toBe("hi");
    const empty = vi.fn(() => Promise.resolve({ settings: {} }));
    await expect(loadMessengerGreeting(empty)).resolves.toBe("");
  });

  test("a Messenger that is not connected surfaces the failure, it is not swallowed", async () => {
    const api = vi.fn(() => Promise.reject(new Error("Messenger is not connected")));
    await expect(loadMessengerGreeting(api)).rejects.toThrow("Messenger is not connected");
  });

  test("saveMessengerGreeting PUTs the greeting (Meta's 160-char limit is the server's)", async () => {
    const api = vi.fn(() => Promise.resolve({}));
    await saveMessengerGreeting(api, "أهلاً بيك في محلنا");
    expect(api).toHaveBeenCalledWith("/messenger/profile/greeting", {
      method: "PUT",
      body: { text: "أهلاً بيك في محلنا", locale: "default" },
    });
  });
});
