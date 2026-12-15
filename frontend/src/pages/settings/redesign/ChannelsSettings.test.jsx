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
  createWebchatChannel,
  loadMessengerGreeting,
  manualConnectPayload,
  messengerProfilePayload,
  parseMessengerProfile,
  saveMessengerGreeting,
} from "./ChannelsSettings";

let CHANNELS = [
  { id: "whatsapp", connected: true, status: "connected", integrationId: "i-wa", credentialsVerified: true, displayName: "WhatsApp" },
  { id: "messenger", connected: true, status: "connected", integrationId: "i-ms", credentialsVerified: true, displayName: "Messenger" },
  { id: "instagram", connected: false, status: "disconnected", integrationId: null, displayName: "Instagram" },
  { id: "telegram", connected: false, status: "disconnected", integrationId: null, displayName: "Telegram" },
  { id: "webchat", connected: false, status: "not_connected", integrationId: null, displayName: "Webchat", publicKey: null },
  { id: "facebook", connected: false, status: "not_connected", integrationId: null, displayName: "Facebook" },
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
    whatsappMethod: "coexistence",
    setWhatsappMethod: vi.fn(),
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

  test("unconnected WhatsApp offers both journeys: existing Business app number and standard Cloud API", () => {
    const original = CHANNELS;
    CHANNELS = CHANNELS.map((channel) =>
      channel.id === "whatsapp"
        ? { ...channel, connected: false, status: "not_connected", integrationId: null }
        : channel
    );
    try {
      const html = render();
      expect(html).toContain('data-testid="whatsapp-method"');
      expect(html).toContain('value="coexistence"');
      expect(html).toContain('value="cloud_api"');
      expect(html).toContain("My current WhatsApp Business app number");
      expect(html).toContain("A new number, or one not registered on WhatsApp");
      expect(html).toContain('data-testid="whatsapp-coexistence-note"');
      // Choosing the standard path swaps the note for that path's warning.
      connectState = baseConnectState({ whatsappMethod: "cloud_api" });
      const standardHtml = render();
      expect(standardHtml).toContain('data-testid="whatsapp-cloud-api-note"');
      expect(standardHtml).toContain("cannot use this path");
    } finally {
      CHANNELS = original;
    }
  });

  test("connected channels offer إدارة (disconnect folded inside), unconnected ones offer Connect", () => {
    const html = render();
    expect(html).toContain('data-testid="rd-manage-whatsapp"');
    expect(html).toContain('data-testid="rd-manage-messenger"');
    expect(html).toMatch(/إدارة|Manage/);
    expect(html).toContain('data-testid="rd-connect-instagram"');
    expect(html).toContain('data-testid="rd-connect-telegram"');
  });

  test("manual Meta credentials live in one folded advanced section, not in the rows", () => {
    const html = render();
    expect(html).toContain('data-testid="rd-manual-meta"');
    // One folded row (title once), not a rail + details card; the form
    // stays mounted hidden so search landing can find its controls.
    expect(html).toContain("rs-folded-section");
    expect(html).toContain('aria-expanded="false"');
    expect(html).not.toContain("<details");
    expect(html).toContain("hidden");
    // Default manual channel is Facebook: its two fields, inside the fold.
    expect(html).toContain('name="page_id"');
    expect(html).toContain('name="page_access_token"');
    expect(html).toContain('data-testid="rd-manual-channel"');
  });

  test("all six channels render; Facebook is labelled posts/comments, not DMs", () => {
    const html = renderToStaticMarkup(
      <MemoryRouter><I18nProvider forceLang="ar"><ChannelsSettings /></I18nProvider></MemoryRouter>
    );
    for (const id of ["facebook", "messenger", "whatsapp", "instagram", "telegram", "webchat"]) {
      expect(html).toContain(`data-testid="rd-channel-${id}"`);
    }
    expect(html).toContain("منشورات وتعليقات صفحتك");
    expect(html).toContain("مش رسائل خاصة");
    expect(html).not.toContain("رسائل صفحتك على فيسبوك توصل هنا");
  });

  test("webchat without a key offers creation; the missing embed widget is honest", () => {
    const html = renderToStaticMarkup(
      <MemoryRouter><I18nProvider forceLang="ar"><ChannelsSettings /></I18nProvider></MemoryRouter>
    );
    expect(html).toContain('data-testid="rd-connect-webchat"');
    expect(html).toContain('data-testid="rd-webchat-widget-note"');
    expect(html).toContain("ويدجت التضمين");
  });

  test("messenger extras + instagram ice-breakers + whatsapp templates/flows are surfaced", () => {
    const html = render();
    expect(html).toContain('data-testid="rd-messenger-extras"');
    expect(html).toContain('data-testid="rd-ms-get-started"');
    expect(html).toContain('data-testid="rd-ms-ice-breakers"');
    expect(html).toContain('data-testid="rd-ms-menu"');
    expect(html).toContain('href="/instagram/settings"');
    expect(html).toContain('data-testid="rd-wa-templates-flows"');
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
    // 2 disconnected channels in the fixture -> exactly 2 badges saying it
    // (their status is "disconnected", which reads as needs-attention).
    expect(html.split("محتاج تدخّل منك").length - 1).toBe(2);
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

describe("webchat creation + manual payloads (audit fixes)", () => {
  test("createWebchatChannel POSTs the generic connect the backend mints a key from", async () => {
    const api = vi.fn(() => Promise.resolve({ provider: "webchat" }));
    await createWebchatChannel(api);
    expect(api).toHaveBeenCalledWith("/integrations/connect", {
      method: "POST",
      body: { provider: "webchat", credentials: {}, config: {} },
    });
  });

  test("manualConnectPayload matches each backend channel spec", () => {
    expect(manualConnectPayload("facebook", { page_id: " 123 ", page_access_token: " tok " })).toEqual({
      provider: "facebook",
      credentials: { page_access_token: "tok" },
      config: { page_id: "123" },
    });
    expect(manualConnectPayload("messenger", { api_key: " tok " })).toEqual({
      provider: "messenger",
      credentials: { api_key: "tok" },
      config: {},
    });
    expect(manualConnectPayload("instagram", { account_id: " 1784 ", api_key: " tok " })).toEqual({
      provider: "instagram",
      credentials: { api_key: "tok" },
      config: { account_id: "1784" },
    });
    // WhatsApp has no manual door (Embedded Signup only) — never a payload.
    expect(manualConnectPayload("whatsapp", { api_key: "x" })).toBeNull();
  });

  test("messenger profile parse + payloads match Meta shapes the router validates", () => {
    const parsed = parseMessengerProfile({
      settings: {
        greeting: [{ locale: "default", text: "أهلاً" }],
        get_started: { payload: "GET_STARTED" },
        ice_breakers: [{ locale: "default", call_to_actions: [{ question: "الأسعار؟", payload: "ICE_1" }] }],
        persistent_menu: [{ locale: "default", call_to_actions: [{ type: "postback", title: "المنتجات", payload: "MENU_1" }] }],
      },
    });
    expect(parsed).toEqual({
      greeting: "أهلاً",
      getStarted: true,
      iceBreakers: ["الأسعار؟"],
      menuTitles: ["المنتجات"],
    });
    expect(messengerProfilePayload("ice_breakers", ["أ؟", "ب؟"])).toEqual({
      questions: [
        { question: "أ؟", payload: "ICE_1" },
        { question: "ب؟", payload: "ICE_2" },
      ],
      locale: "default",
    });
    expect(messengerProfilePayload("persistent_menu", ["المنتجات"])).toEqual({
      items: [{ type: "postback", title: "المنتجات", payload: "MENU_1" }],
      locale: "default",
      composer_input_disabled: false,
    });
    expect(messengerProfilePayload("get_started", true)).toEqual({ payload: "GET_STARTED" });
  });
});

describe("plan-gated channels (HAMED 2026-12-09)", () => {
  const starter = {
    plan: { code: "starter", features: { channels: ["whatsapp", "webchat"] } },
    channel_plans: {
      telegram: { code: "basic", name: "Basic" },
      facebook: { code: "pro", name: "Pro" },
      instagram: { code: "pro", name: "Pro" },
    },
  };
  const renderLocked = () =>
    renderToStaticMarkup(
      <MemoryRouter>
        <I18nProvider>
          <ChannelsSettings subscription={starter} />
        </I18nProvider>
      </MemoryRouter>
    );

  test("locked channels show lock + required plan name in that plan's colour", () => {
    const html = renderLocked();
    expect(html).toContain('data-testid="rd-plan-lock-facebook"');
    expect(html).toContain('data-testid="rd-plan-lock-telegram"');
    expect(html).toMatch(/الاحترافية|Available on the Pro plan/);
    expect(html).toMatch(/الأساسية|Available on the Basic plan/);
    // distinct plan colours: pro violet vs basic teal (PlansSettings colours)
    expect(html).toContain("#7c3aed");
    expect(html).toContain("#0f766e");
    // included + connected channels carry no lock
    expect(html).not.toContain('data-testid="rd-plan-lock-whatsapp"');
    expect(html).not.toContain('data-testid="rd-plan-lock-messenger"');
  });

  test("locked connect button is marked for billing redirect, not OAuth", () => {
    const html = renderLocked();
    expect(html).toContain('data-plan-locked="pro"');
    expect(html).toContain('data-plan-locked="basic"');
  });
});
